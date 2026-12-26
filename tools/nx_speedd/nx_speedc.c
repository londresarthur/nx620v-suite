/*
 * nx_speedc v3 — Cliente nativo TCP/UDP multi-thread (Windows x86_64 + Linux ARM64)
 *
 * Suporta:
 *   - TCP multi-stream DL/UL (modos sf/zc/copy) com descarte de warm-up (--warmup)
 *   - UDP multi-worker DL/UL (1..4 sockets/threads paralelos, SO_NO_CHECK, GSO opcional)
 *   - INFO (inspeciona capacidades do nx_speedd v3)
 *   - Bind estrito em interface específica (--bind 192.168.1.2)
 *
 * Compilação reproduzível:
 *   Windows: zig cc -target x86_64-windows-gnu -O3 -s -Wall -Werror -o tools/nx_speedd/nx_speedc.exe tools/nx_speedd/nx_speedc.c -lws2_32
 *   ARM64:   zig cc -target aarch64-linux-musl -mcpu=cortex_a55 -O3 -s -static -Wall -Werror -o tools/nx_speedd/nx_speedc_arm64 tools/nx_speedd/nx_speedc.c -lpthread
 */
#ifndef _WIN32
#define _GNU_SOURCE
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET sock_t;
#define SOCK_INVALID INVALID_SOCKET
#define sock_close closesocket
static uint64_t now_us(void) {
    static LARGE_INTEGER freq = {0};
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    LARGE_INTEGER cnt;
    QueryPerformanceCounter(&cnt);
    return (uint64_t)((cnt.QuadPart * 1000000ULL) / (uint64_t)freq.QuadPart);
}
#else
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
typedef int sock_t;
#define SOCK_INVALID (-1)
#define sock_close close
static uint64_t now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)(ts.tv_nsec / 1000ULL);
}
#endif

#define BUF_SIZE     (512 * 1024)
#define TCP_SOCK_BUF (4 * 1024 * 1024)
#define UDP_SOCK_BUF (16 * 1024 * 1024)
#define MAX_UDP_W    4

struct cfg_t {
    const char *mode;
    const char *tx_mode;
    const char *host;
    const char *bind_ip;
    int port;
    int udp_port;
    int streams;
    int workers;
    int secs;
    int warmup;
    int target_mbps;
    int pkt_bytes;
    int udp_flags;
};

struct tcp_worker_arg {
    struct cfg_t cfg;
    uint64_t t_start_us;
    uint64_t t_warmup_end_us;
    uint64_t t_end_us;
    uint64_t steady_bytes;
    uint64_t total_bytes;
    int err;
};

static sock_t connect_tcp(const struct cfg_t *cfg) {
    sock_t fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd == SOCK_INVALID) return SOCK_INVALID;

    int sbuf = TCP_SOCK_BUF;
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, (const char *)&sbuf, sizeof(sbuf));
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, (const char *)&sbuf, sizeof(sbuf));
#ifdef _WIN32
    DWORD to_ms = 12000;
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, (const char *)&to_ms, sizeof(to_ms));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, (const char *)&to_ms, sizeof(to_ms));
#else
    struct timeval tv = {12, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
#endif

    if (cfg->bind_ip && cfg->bind_ip[0]) {
        struct sockaddr_in baddr;
        memset(&baddr, 0, sizeof(baddr));
        baddr.sin_family = AF_INET;
        baddr.sin_port = 0;
        if (inet_pton(AF_INET, cfg->bind_ip, &baddr.sin_addr) != 1 ||
            bind(fd, (struct sockaddr *)&baddr, sizeof(baddr)) != 0) {
            sock_close(fd);
            return SOCK_INVALID;
        }
    }

    struct sockaddr_in saddr;
    memset(&saddr, 0, sizeof(saddr));
    saddr.sin_family = AF_INET;
    saddr.sin_port = htons((uint16_t)cfg->port);
    if (inet_pton(AF_INET, cfg->host, &saddr.sin_addr) != 1 ||
        connect(fd, (struct sockaddr *)&saddr, sizeof(saddr)) != 0) {
        sock_close(fd);
        return SOCK_INVALID;
    }
    return fd;
}

#ifdef _WIN32
static DWORD WINAPI tcp_worker(LPVOID argp) {
#else
static void *tcp_worker(void *argp) {
#endif
    struct tcp_worker_arg *wa = (struct tcp_worker_arg *)argp;
    uint8_t *buf = (uint8_t *)malloc(BUF_SIZE);
    if (!buf) {
        wa->err = 1;
        return 0;
    }
    memset(buf, 0x5a, BUF_SIZE);

    sock_t fd = connect_tcp(&wa->cfg);
    if (fd == SOCK_INVALID) {
        wa->err = 1;
        free(buf);
        return 0;
    }

    int total_secs = wa->cfg.secs + wa->cfg.warmup;
    if (strcmp(wa->cfg.mode, "tcp_dl") == 0) {
        char req[64];
        int rlen = snprintf(req, sizeof(req), "DL %d %s\n", total_secs, wa->cfg.tx_mode);
        if (send(fd, req, rlen, 0) != rlen) {
            wa->err = 1;
            sock_close(fd);
            free(buf);
            return 0;
        }
        uint32_t iter = 0;
        uint64_t now = now_us();
        for (;;) {
            int r = recv(fd, (char *)buf, BUF_SIZE, 0);
            if (r <= 0) break;
            if ((iter++ & 7u) == 0u) now = now_us();
            wa->total_bytes += (uint64_t)r;
            if (now >= wa->t_warmup_end_us && now <= wa->t_end_us) {
                wa->steady_bytes += (uint64_t)r;
            }
            if (now >= wa->t_end_us + 500000ULL) break;
        }
    } else {
        const char *req = "UL\n";
        if (send(fd, req, 3, 0) != 3) {
            wa->err = 1;
            sock_close(fd);
            free(buf);
            return 0;
        }
        uint32_t iter = 0;
        uint64_t now = now_us();
        while (now < wa->t_end_us) {
            int s = send(fd, (const char *)buf, BUF_SIZE, 0);
            if (s <= 0) {
                wa->err = 1;
                break;
            }
            if ((iter++ & 3u) == 0u) now = now_us();
            wa->total_bytes += (uint64_t)s;
            if (now >= wa->t_warmup_end_us) {
                wa->steady_bytes += (uint64_t)s;
            }
        }
#ifdef _WIN32
        shutdown(fd, SD_SEND);
#else
        shutdown(fd, SHUT_WR);
#endif
        char resp[128];
        recv(fd, resp, sizeof(resp) - 1, 0);
    }

    sock_close(fd);
    free(buf);
    return 0;
}

static int run_tcp(const struct cfg_t *cfg) {
    int n = cfg->streams;
    if (n < 1) n = 1;
    if (n > 32) n = 32;

    struct tcp_worker_arg args[32];
    memset(args, 0, sizeof(args));
    uint64_t t0 = now_us();
    uint64_t tw = t0 + (uint64_t)cfg->warmup * 1000000ULL;
    uint64_t te = tw + (uint64_t)cfg->secs * 1000000ULL;

#ifdef _WIN32
    HANDLE th[32];
    for (int i = 0; i < n; i++) {
        args[i].cfg = *cfg;
        args[i].t_start_us = t0;
        args[i].t_warmup_end_us = tw;
        args[i].t_end_us = te;
        th[i] = CreateThread(NULL, 0, tcp_worker, &args[i], 0, NULL);
    }
    WaitForMultipleObjects((DWORD)n, th, TRUE, INFINITE);
    for (int i = 0; i < n; i++) CloseHandle(th[i]);
#else
    pthread_t th[32];
    for (int i = 0; i < n; i++) {
        args[i].cfg = *cfg;
        args[i].t_start_us = t0;
        args[i].t_warmup_end_us = tw;
        args[i].t_end_us = te;
        pthread_create(&th[i], NULL, tcp_worker, &args[i]);
    }
    for (int i = 0; i < n; i++) pthread_join(th[i], NULL);
#endif

    uint64_t t_done = now_us();
    uint64_t steady_bytes = 0, total_bytes = 0;
    int errs = 0;
    for (int i = 0; i < n; i++) {
        steady_bytes += args[i].steady_bytes;
        total_bytes += args[i].total_bytes;
        errs += args[i].err;
    }
    uint64_t t_eff = (t_done < te) ? t_done : te;
    double steady_secs = (t_eff > tw) ? ((double)(t_eff - tw) / 1e6) : (double)cfg->secs;
    if (steady_secs <= 0.05) steady_secs = (double)cfg->secs;
    double mbps = ((double)steady_bytes * 8.0) / (steady_secs * 1e6);

    printf("{\"mode\":\"%s\",\"tx_mode\":\"%s\",\"streams\":%d,\"secs\":%d,\"warmup\":%d,"
           "\"steady_secs\":%.3f,\"steady_bytes\":%llu,\"total_bytes\":%llu,"
           "\"mbps\":%.2f,\"errs\":%d}\n",
           cfg->mode, cfg->tx_mode, n, cfg->secs, cfg->warmup,
           steady_secs,
           (unsigned long long)steady_bytes,
           (unsigned long long)total_bytes,
           mbps, errs);
    return (errs == n) ? 1 : 0;
}

struct udp_rx_arg {
    sock_t ufd;
    uint64_t tw;
    uint64_t te;
    uint64_t steady_bytes;
    uint64_t steady_pkts;
    uint64_t total_pkts;
    uint64_t first_seq;
    uint64_t last_seq;
};

#ifdef _WIN32
static DWORD WINAPI udp_rx_worker(LPVOID argp) {
    struct udp_rx_arg *wa = (struct udp_rx_arg *)argp;
    uint8_t pkt[2048];
    uint32_t iter = 0;
    uint64_t now = now_us();
    wa->first_seq = UINT64_MAX;
    wa->last_seq = 0;

    while (now < wa->te + 600000ULL) {
        int r = recv(wa->ufd, (char *)pkt, sizeof(pkt), 0);
        if (r <= 0) {
            now = now_us();
            if (now >= wa->te) break;
            continue;
        }
        if ((iter++ & 31u) == 0u) now = now_us();
        wa->total_pkts++;
        if (now >= wa->tw && now <= wa->te + 200000ULL) {
            wa->steady_pkts++;
            wa->steady_bytes += (uint64_t)r;
            if (r >= 8) {
                uint64_t seq = 0;
                memcpy(&seq, pkt, 8);
                if (wa->first_seq == UINT64_MAX) wa->first_seq = seq;
                if (seq > wa->last_seq) wa->last_seq = seq;
            }
        }
    }
    return 0;
}
#else
static void *udp_rx_worker(void *argp) {
    struct udp_rx_arg *wa = (struct udp_rx_arg *)argp;
    enum { RX_BATCH = 64 };
    uint8_t *pool = (uint8_t *)malloc((size_t)RX_BATCH * 2048u);
    struct iovec iovs[RX_BATCH];
    struct mmsghdr msgs[RX_BATCH];
    if (!pool) return 0;
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < RX_BATCH; i++) {
        iovs[i].iov_base = pool + (size_t)i * 2048u;
        iovs[i].iov_len = 2048u;
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }
    uint64_t now = now_us();
    wa->first_seq = UINT64_MAX;
    wa->last_seq = 0;
    while (now < wa->te + 600000ULL) {
        struct timespec ts = {0, 200000000L};
        int n = recvmmsg(wa->ufd, msgs, RX_BATCH, MSG_WAITFORONE, &ts);
        now = now_us();
        if (n <= 0) {
            if (now >= wa->te) break;
            continue;
        }
        wa->total_pkts += (uint64_t)n;
        if (now >= wa->tw && now <= wa->te + 200000ULL) {
            wa->steady_pkts += (uint64_t)n;
            for (int i = 0; i < n; i++) {
                unsigned int r = msgs[i].msg_len;
                wa->steady_bytes += (uint64_t)r;
                if (r >= 8) {
                    uint64_t seq = 0;
                    memcpy(&seq, pool + (size_t)i * 2048u, 8);
                    if (wa->first_seq == UINT64_MAX) wa->first_seq = seq;
                    if (seq > wa->last_seq) wa->last_seq = seq;
                }
            }
        }
    }
    free(pool);
    return 0;
}
#endif

static int run_udp_dl(const struct cfg_t *cfg) {
    int w = cfg->workers;
    if (w < 1) w = 1;
    if (w > MAX_UDP_W) w = MAX_UDP_W;

    sock_t ufds[MAX_UDP_W];
    for (int i = 0; i < w; i++) {
        ufds[i] = socket(AF_INET, SOCK_DGRAM, 0);
        if (ufds[i] == SOCK_INVALID) {
            for (int j = 0; j < i; j++) sock_close(ufds[j]);
            return 1;
        }
        int rbuf = UDP_SOCK_BUF;
        setsockopt(ufds[i], SOL_SOCKET, SO_RCVBUF, (const char *)&rbuf, sizeof(rbuf));
#ifdef _WIN32
        DWORD to_ms = 300;
        setsockopt(ufds[i], SOL_SOCKET, SO_RCVTIMEO, (const char *)&to_ms, sizeof(to_ms));
#else
        struct timeval tv = {0, 300000};
        setsockopt(ufds[i], SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
#endif
        struct sockaddr_in uaddr;
        memset(&uaddr, 0, sizeof(uaddr));
        uaddr.sin_family = AF_INET;
        uaddr.sin_port = 0;
        if (cfg->bind_ip && cfg->bind_ip[0]) {
            inet_pton(AF_INET, cfg->bind_ip, &uaddr.sin_addr);
        } else {
            uaddr.sin_addr.s_addr = htonl(INADDR_ANY);
        }
        if (bind(ufds[i], (struct sockaddr *)&uaddr, sizeof(uaddr)) != 0) {
            for (int j = 0; j <= i; j++) sock_close(ufds[j]);
            return 1;
        }
    }

    sock_t cfd = connect_tcp(cfg);
    if (cfd == SOCK_INVALID) {
        for (int i = 0; i < w; i++) sock_close(ufds[i]);
        return 1;
    }

    int total_secs = cfg->secs + cfg->warmup;
    char req[160];
    int rlen = snprintf(req, sizeof(req), "UDP_DL %d %d %d %d %d %d\n",
                        total_secs, cfg->target_mbps, cfg->pkt_bytes,
                        cfg->udp_port, w, cfg->udp_flags);
    send(cfd, req, rlen, 0);

    char line[160];
    int rn = recv(cfd, line, sizeof(line) - 1, 0);
    if (rn <= 0 || strncmp(line, "READY", 5) != 0) {
        fprintf(stderr, "server did not reply READY\n");
        sock_close(cfd);
        for (int i = 0; i < w; i++) sock_close(ufds[i]);
        return 1;
    }

    /* Send outbound HI punch from each UDP worker socket to server:udp_port+i */
    for (int i = 0; i < w; i++) {
        struct sockaddr_in saddr;
        memset(&saddr, 0, sizeof(saddr));
        saddr.sin_family = AF_INET;
        saddr.sin_port = htons((uint16_t)(cfg->udp_port + i));
        inet_pton(AF_INET, cfg->host, &saddr.sin_addr);
        sendto(ufds[i], "HI", 2, 0, (struct sockaddr *)&saddr, sizeof(saddr));
    }

    uint64_t t0 = now_us();
    uint64_t tw = t0 + (uint64_t)cfg->warmup * 1000000ULL;
    uint64_t te = tw + (uint64_t)cfg->secs * 1000000ULL;

    struct udp_rx_arg wargs[MAX_UDP_W];
    memset(wargs, 0, sizeof(wargs));
#ifdef _WIN32
    HANDLE th[MAX_UDP_W];
    for (int i = 0; i < w; i++) {
        wargs[i].ufd = ufds[i];
        wargs[i].tw = tw;
        wargs[i].te = te;
        th[i] = CreateThread(NULL, 0, udp_rx_worker, &wargs[i], 0, NULL);
    }
    WaitForMultipleObjects((DWORD)w, th, TRUE, INFINITE);
    for (int i = 0; i < w; i++) CloseHandle(th[i]);
#else
    pthread_t th[MAX_UDP_W];
    for (int i = 0; i < w; i++) {
        wargs[i].ufd = ufds[i];
        wargs[i].tw = tw;
        wargs[i].te = te;
        pthread_create(&th[i], NULL, udp_rx_worker, &wargs[i]);
    }
    for (int i = 0; i < w; i++) pthread_join(th[i], NULL);
#endif

    unsigned long long srv_pkts = 0, srv_bytes = 0, srv_us = 0, srv_enob = 0;
    memset(line, 0, sizeof(line));
    rn = recv(cfd, line, sizeof(line) - 1, 0);
    if (rn > 0) {
        sscanf(line, "DONE %llu %llu %llu %llu", &srv_pkts, &srv_bytes, &srv_us, &srv_enob);
    }

    sock_close(cfd);
    for (int i = 0; i < w; i++) sock_close(ufds[i]);

    uint64_t steady_bytes = 0, steady_pkts = 0, total_pkts = 0, expected_steady = 0;
    for (int i = 0; i < w; i++) {
        steady_bytes += wargs[i].steady_bytes;
        steady_pkts += wargs[i].steady_pkts;
        total_pkts += wargs[i].total_pkts;
        if (wargs[i].first_seq != UINT64_MAX && wargs[i].last_seq >= wargs[i].first_seq) {
            expected_steady += (wargs[i].last_seq - wargs[i].first_seq + 1ULL);
        }
    }

    double steady_secs = (double)cfg->secs;
    double mbps = ((double)steady_bytes * 8.0) / (steady_secs * 1e6);
    double srv_mbps = (srv_us > 0) ? (((double)srv_bytes * 8.0) / (double)srv_us) : 0.0;
    double loss_pct = 0.0;
    if (srv_pkts > 0 && total_pkts <= srv_pkts) {
        loss_pct = 100.0 * (double)(srv_pkts - total_pkts) / (double)srv_pkts;
    } else if (expected_steady > 0 && steady_pkts <= expected_steady) {
        loss_pct = 100.0 * (double)(expected_steady - steady_pkts) / (double)expected_steady;
    }

    printf("{\"mode\":\"udp_dl\",\"workers\":%d,\"udp_flags\":%d,\"secs\":%d,\"warmup\":%d,"
           "\"target_mbps\":%d,\"pkt_bytes\":%d,\"mbps\":%.2f,\"srv_mbps\":%.2f,"
           "\"steady_bytes\":%llu,\"steady_pkts\":%llu,\"rx_total_pkts\":%llu,"
           "\"srv_pkts\":%llu,\"srv_enobufs\":%llu,\"loss_pct\":%.2f}\n",
           w, cfg->udp_flags, cfg->secs, cfg->warmup, cfg->target_mbps, cfg->pkt_bytes,
           mbps, srv_mbps,
           (unsigned long long)steady_bytes,
           (unsigned long long)steady_pkts,
           (unsigned long long)total_pkts,
           srv_pkts, srv_enob, loss_pct);
    return (total_pkts == 0) ? 1 : 0;
}

static int run_info(const struct cfg_t *cfg) {
    sock_t cfd = connect_tcp(cfg);
    if (cfd == SOCK_INVALID) return 1;
    send(cfd, "INFO\n", 5, 0);
    char buf[512];
    int r = recv(cfd, buf, sizeof(buf) - 1, 0);
    sock_close(cfd);
    if (r <= 0) return 1;
    buf[r] = '\0';
    fputs(buf, stdout);
    return 0;
}

int main(int argc, char **argv) {
    struct cfg_t cfg;
    cfg.mode = "tcp_dl";
    cfg.tx_mode = "sf";
    cfg.host = "192.168.1.1";
    cfg.bind_ip = "";
    cfg.port = 5201;
    cfg.udp_port = 5202;
    cfg.streams = 8;
    cfg.workers = 3;
    cfg.secs = 10;
    cfg.warmup = 2;
    cfg.target_mbps = 0;
    cfg.pkt_bytes = 1440;
    cfg.udp_flags = 1; /* SO_NO_CHECK enabled by default */

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) cfg.mode = argv[++i];
        else if (strcmp(argv[i], "--tx-mode") == 0 && i + 1 < argc) cfg.tx_mode = argv[++i];
        else if (strcmp(argv[i], "--host") == 0 && i + 1 < argc) cfg.host = argv[++i];
        else if (strcmp(argv[i], "--bind") == 0 && i + 1 < argc) cfg.bind_ip = argv[++i];
        else if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) cfg.port = atoi(argv[++i]);
        else if (strcmp(argv[i], "--udp-port") == 0 && i + 1 < argc) cfg.udp_port = atoi(argv[++i]);
        else if (strcmp(argv[i], "--streams") == 0 && i + 1 < argc) cfg.streams = atoi(argv[++i]);
        else if (strcmp(argv[i], "--workers") == 0 && i + 1 < argc) cfg.workers = atoi(argv[++i]);
        else if (strcmp(argv[i], "--secs") == 0 && i + 1 < argc) cfg.secs = atoi(argv[++i]);
        else if (strcmp(argv[i], "--warmup") == 0 && i + 1 < argc) cfg.warmup = atoi(argv[++i]);
        else if (strcmp(argv[i], "--target-mbps") == 0 && i + 1 < argc) cfg.target_mbps = atoi(argv[++i]);
        else if (strcmp(argv[i], "--pkt-bytes") == 0 && i + 1 < argc) cfg.pkt_bytes = atoi(argv[++i]);
        else if (strcmp(argv[i], "--udp-flags") == 0 && i + 1 < argc) cfg.udp_flags = atoi(argv[++i]);
        else if (strcmp(argv[i], "--gso") == 0) cfg.udp_flags |= 2;
        else if (strcmp(argv[i], "--with-csum") == 0) cfg.udp_flags &= ~1;
    }

#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
        fprintf(stderr, "WSAStartup failed\n");
        return 1;
    }
#endif

    int rc = 1;
    if (strcmp(cfg.mode, "info") == 0) {
        rc = run_info(&cfg);
    } else if (strcmp(cfg.mode, "udp_dl") == 0) {
        rc = run_udp_dl(&cfg);
    } else {
        rc = run_tcp(&cfg);
    }

#ifdef _WIN32
    WSACleanup();
#endif
    return rc;
}
