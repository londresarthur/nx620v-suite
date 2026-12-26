/*
 * nx_speedd v3 — Servidor TCP/UDP/HTTP estado-da-arte em RAM para NX620v (MT6890 ARM64)
 *
 * Otimizações específicas para MT6890 (4× Cortex-A55 @ 2.0 GHz, Linux 4.19.205, MT7915):
 *   - TCP_DL zero-copy via sendfile() a partir de memfd/tmpfs de 4 MiB pré-aquecido
 *     (modos selecionáveis: sf [padrão], zc [MSG_ZEROCOPY], copy [send]).
 *   - TCP_UL zero-copy via recv(..., MSG_TRUNC) com fallback automático para buffer 512 KiB.
 *   - UDP_DL multi-thread (1..4 workers em portas base_port+w), connect() para cache de rota,
 *     sendmmsg() em lotes de 64 datagramas, SO_NO_CHECK (pula checksum SW em rai0) e sonda
 *     opcional de UDP_SEGMENT (GSO).
 *   - UDP_UL multi-thread com recvmmsg() em lotes de 64 datagramas.
 *   - Afinidade de CPU (sched_setaffinity) priorizando CPU 1, 2, 3 (preserva CPU 0 para IRQ 10
 *     do rádio MT7915) e relógio CLOCK_MONOTONIC_COARSE (vDSO sem syscall).
 *   - 100% compatível com o protocolo legado HTTP/TCP/UDP do web/backend/speedtest_service.py.
 *
 * Compilação reproduzível (ARM64 estático, Cortex-A55 / ARMv8.2):
 *   zig cc -target aarch64-linux-musl -mcpu=cortex_a55 -O3 -s -static -Wall -Werror \
 *          -o web/backend/bin/nx_speedd tools/nx_speedd/nx_speedd.c -lpthread
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/sendfile.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#ifndef SO_ZEROCOPY
#define SO_ZEROCOPY 60
#endif
#ifndef MSG_ZEROCOPY
#define MSG_ZEROCOPY 0x4000000
#endif
#ifndef UDP_SEGMENT
#define UDP_SEGMENT 103
#endif
#ifndef SOL_UDP
#define SOL_UDP IPPROTO_UDP
#endif
#ifndef SO_NO_CHECK
#define SO_NO_CHECK 11
#endif
#ifndef __NR_memfd_create
#define __NR_memfd_create 279
#endif

#define TX_FILE_SIZE (4 * 1024 * 1024)
#define BUF_SIZE     (512 * 1024)
#define SOCK_BUF     (8 * 1024 * 1024)
#define UDP_BATCH    64
#define MAX_WORKERS  4

#define UDP_FLAG_NOCHECK 1
#define UDP_FLAG_GSO     2

static uint8_t g_tx_buf[BUF_SIZE] __attribute__((aligned(64)));
static int g_tx_memfd = -1;
static int g_ncpus = 1;
static int g_irq_cpu = 0;
static int g_pin_order[4] = {1, 2, 3, 0};
static volatile sig_atomic_t g_stop = 0;
static volatile int g_active_conns = 0;
static volatile uint32_t g_worker_rr = 0;
static char g_bind_ip[64] = "0.0.0.0";

static void on_sig(int sig) {
    (void)sig;
    g_stop = 1;
}

static inline uint64_t now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_COARSE, &ts);
    return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)(ts.tv_nsec / 1000ULL);
}

static inline uint64_t now_us_precise(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)(ts.tv_nsec / 1000ULL);
}

static void pin_worker_cpu(int slot) {
    if (g_ncpus <= 1) return;
    int cpu = (g_ncpus >= 4) ? g_pin_order[(unsigned)slot & 3u] : (slot % g_ncpus);
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(cpu, &set);
    pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
}

static int detect_wifi_irq_cpu(void) {
    FILE *fp = fopen("/proc/interrupts", "r");
    if (!fp) return 0;
    char line[256];
    int irq_num = -1;
    while (fgets(line, sizeof(line), fp)) {
        if (strstr(line, "0000:01:00.0") || strstr(line, "mt7915")) {
            irq_num = atoi(line);
            break;
        }
    }
    fclose(fp);
    if (irq_num < 0) return 0;
    char path[96];
    snprintf(path, sizeof(path), "/proc/irq/%d/effective_affinity", irq_num);
    fp = fopen(path, "r");
    if (!fp) return 0;
    unsigned int mask = 1;
    if (fscanf(fp, "%x", &mask) != 1) mask = 1;
    fclose(fp);
    for (int c = 0; c < 4; c++) {
        if (mask & (1u << c)) return c;
    }
    return 0;
}

static void init_tx_store(void) {
    /* Escape inherited Dropbear CPU affinity mask (e.g. 0-2) to unlock all online ARM64 cores */
    long nconf = sysconf(_SC_NPROCESSORS_CONF);
    if (nconf < 1 || nconf > 64) nconf = 4;
    cpu_set_t all;
    CPU_ZERO(&all);
    for (int c = 0; c < (int)nconf; c++) CPU_SET(c, &all);
    (void)sched_setaffinity(0, sizeof(all), &all);

    g_ncpus = (int)nconf;
    g_irq_cpu = detect_wifi_irq_cpu();
    if (g_ncpus >= 4) {
        int idx = 0;
        for (int c = 0; c < 4; c++) {
            if (c != g_irq_cpu) g_pin_order[idx++] = c;
        }
        g_pin_order[3] = g_irq_cpu;
    }

    uint32_t x = 0x12345678u;
    for (size_t i = 0; i < BUF_SIZE; i += 4) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        memcpy(g_tx_buf + i, &x, 4);
    }

    int fd = (int)syscall(__NR_memfd_create, "nx_speedd_tx", 0);
    if (fd < 0) {
        char tmpl[] = "/var/tmp/.nx_speedd_tx_XXXXXX";
        fd = mkstemp(tmpl);
        if (fd >= 0) unlink(tmpl);
    }
    if (fd >= 0) {
        size_t rem = TX_FILE_SIZE;
        while (rem > 0) {
            size_t chunk = rem > BUF_SIZE ? BUF_SIZE : rem;
            ssize_t w = write(fd, g_tx_buf, chunk);
            if (w <= 0) {
                close(fd);
                fd = -1;
                break;
            }
            rem -= (size_t)w;
        }
        g_tx_memfd = fd;
    }
}

static ssize_t send_all(int fd, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t sent = 0;
    while (sent < len && !g_stop) {
        ssize_t n = send(fd, p + sent, len - sent, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        sent += (size_t)n;
    }
    return (ssize_t)sent;
}

static void drain_errqueue(int fd) {
    char cbuf[128];
    struct msghdr msg;
    memset(&msg, 0, sizeof(msg));
    msg.msg_control = cbuf;
    msg.msg_controllen = sizeof(cbuf);
    while (recvmsg(fd, &msg, MSG_ERRQUEUE | MSG_DONTWAIT) >= 0) {
        /* drain completion notifications */
    }
}

static void run_tcp_dl_stream(int fd, int secs, const char *mode) {
    int slot = (int)__sync_fetch_and_add(&g_worker_rr, 1);
    pin_worker_cpu(slot);

    int use_sf = (g_tx_memfd >= 0 && (!mode || mode[0] == '\0' || strcmp(mode, "sf") == 0));
    int use_zc = (mode && strcmp(mode, "zc") == 0);
    if (use_zc) {
        int one = 1;
        if (setsockopt(fd, SOL_SOCKET, SO_ZEROCOPY, &one, sizeof(one)) != 0) {
            use_zc = 0;
            use_sf = (g_tx_memfd >= 0);
        }
    }

    uint64_t end_us = now_us() + (uint64_t)secs * 1000000ULL;
    if (use_sf) {
        off_t off = 0;
        while (!g_stop && now_us() < end_us) {
            if (off >= (off_t)TX_FILE_SIZE) off = 0;
            size_t cnt = (size_t)((off_t)TX_FILE_SIZE - off);
            ssize_t r = sendfile(fd, g_tx_memfd, &off, cnt);
            if (r < 0) {
                if (errno == EINTR) continue;
                if (errno == EINVAL || errno == ENOSYS) {
                    use_sf = 0;
                    break;
                }
                return;
            }
            if (r == 0) off = 0;
        }
        if (use_sf) return;
    }

    if (use_zc) {
        uint32_t iter = 0;
        while (!g_stop && now_us() < end_us) {
            ssize_t r = send(fd, g_tx_buf, BUF_SIZE, MSG_NOSIGNAL | MSG_ZEROCOPY);
            if (r < 0) {
                if (errno == EINTR) continue;
                if (errno == ENOBUFS) {
                    drain_errqueue(fd);
                    continue;
                }
                break;
            }
            if ((++iter & 15u) == 0u) drain_errqueue(fd);
        }
        drain_errqueue(fd);
        return;
    }

    while (!g_stop && now_us() < end_us) {
        if (send_all(fd, g_tx_buf, BUF_SIZE) < 0) break;
    }
}

struct udp_worker_cfg {
    int idx;
    int ufd;
    int secs;
    int target_mbps;
    int pkt_bytes;
    int flags;
    struct sockaddr_in peer;
    uint64_t sent_pkts;
    uint64_t sent_bytes;
    uint64_t enobufs;
    uint64_t elapsed_us;
};

static void *udp_dl_worker(void *arg) {
    struct udp_worker_cfg *w = (struct udp_worker_cfg *)arg;
    pin_worker_cpu(w->idx);

    if (w->flags & UDP_FLAG_NOCHECK) {
        int one = 1;
        setsockopt(w->ufd, SOL_SOCKET, SO_NO_CHECK, &one, sizeof(one));
    }

    /* connect() caches dst_entry in socket -> skips routing lookup on every send */
    (void)connect(w->ufd, (struct sockaddr *)&w->peer, sizeof(w->peer));

    /* Optional UDP_SEGMENT (GSO) probe when explicitly requested */
    int use_gso = 0;
    if (w->flags & UDP_FLAG_GSO) {
        int gso_sz = w->pkt_bytes;
        if (setsockopt(w->ufd, SOL_UDP, UDP_SEGMENT, &gso_sz, sizeof(gso_sz)) == 0) {
            use_gso = 1;
        }
    }

    if (use_gso) {
        size_t gso_pkts = 44; /* 44 * 1440 = 63360 <= 65507 */
        if (gso_pkts * (size_t)w->pkt_bytes > 64000) {
            gso_pkts = 64000 / (size_t)w->pkt_bytes;
        }
        size_t gso_len = gso_pkts * (size_t)w->pkt_bytes;
        uint8_t *gbuf = (uint8_t *)malloc(gso_len);
        if (gbuf) {
            memcpy(gbuf, g_tx_buf, gso_len);
            uint64_t t0 = now_us_precise();
            uint64_t end_us = t0 + (uint64_t)w->secs * 1000000ULL;
            uint64_t seq = 0, sbytes = 0, enob = 0;
            double us_per_pkt = (w->target_mbps > 0) ? ((double)w->pkt_bytes * 8.0 / (double)w->target_mbps) : 0.0;
            int gso_failed = 0;
            while (!g_stop) {
                uint64_t now = now_us();
                if (now >= end_us) break;
                if (us_per_pkt > 0.0) {
                    uint64_t due = t0 + (uint64_t)((double)seq * us_per_pkt);
                    if (now < due) {
                        uint64_t diff = due - now;
                        if (diff > 500ULL) usleep((useconds_t)(diff - 200ULL));
                        continue;
                    }
                }
                for (size_t k = 0; k < gso_pkts; k++) {
                    uint64_t pseq = seq + k;
                    memcpy(gbuf + k * (size_t)w->pkt_bytes, &pseq, 8);
                }
                ssize_t sr = send(w->ufd, gbuf, gso_len, MSG_NOSIGNAL);
                if (sr > 0) {
                    seq += gso_pkts;
                    sbytes += (uint64_t)sr;
                } else if (errno == ENOBUFS || errno == EAGAIN || errno == EWOULDBLOCK) {
                    enob++;
                    usleep(20);
                } else {
                    gso_failed = 1;
                    break;
                }
            }
            free(gbuf);
            if (!gso_failed || seq > 0) {
                w->sent_pkts = seq;
                w->sent_bytes = sbytes;
                w->enobufs = enob;
                w->elapsed_us = now_us_precise() - t0;
                return NULL;
            }
            /* Disable GSO and fall through to sendmmsg */
            int zero = 0;
            setsockopt(w->ufd, SOL_UDP, UDP_SEGMENT, &zero, sizeof(zero));
        }
    }

    uint8_t *pool = (uint8_t *)malloc((size_t)UDP_BATCH * (size_t)w->pkt_bytes);
    struct iovec iovs[UDP_BATCH];
    struct mmsghdr msgs[UDP_BATCH];
    if (!pool) return NULL;
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < UDP_BATCH; i++) {
        uint8_t *p = pool + (size_t)i * (size_t)w->pkt_bytes;
        memcpy(p, g_tx_buf, (size_t)w->pkt_bytes);
        iovs[i].iov_base = p;
        iovs[i].iov_len = (size_t)w->pkt_bytes;
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    uint64_t t0 = now_us_precise();
    uint64_t end_us = t0 + (uint64_t)w->secs * 1000000ULL;
    uint64_t seq = 0, sbytes = 0, enob = 0;
    double us_per_pkt = (w->target_mbps > 0) ? ((double)w->pkt_bytes * 8.0 / (double)w->target_mbps) : 0.0;

    while (!g_stop) {
        uint64_t now = now_us();
        if (now >= end_us) break;
        if (us_per_pkt > 0.0) {
            uint64_t due = t0 + (uint64_t)((double)seq * us_per_pkt);
            if (now < due) {
                uint64_t diff = due - now;
                if (diff > 500ULL) usleep((useconds_t)(diff - 200ULL));
                continue;
            }
        }
        for (int i = 0; i < UDP_BATCH; i++) {
            uint64_t pseq = seq + (uint64_t)i;
            uint8_t *p = pool + (size_t)i * (size_t)w->pkt_bytes;
            memcpy(p, &pseq, 8);
            memcpy(p + 8, &now, 8);
        }
        int sent = sendmmsg(w->ufd, msgs, UDP_BATCH, MSG_NOSIGNAL);
        if (sent > 0) {
            seq += (uint64_t)sent;
            sbytes += (uint64_t)sent * (uint64_t)w->pkt_bytes;
        } else if (errno == ENOBUFS || errno == EAGAIN || errno == EWOULDBLOCK) {
            enob++;
            usleep(20);
        } else if (errno != EINTR) {
            break;
        }
    }

    w->sent_pkts = seq;
    w->sent_bytes = sbytes;
    w->enobufs = enob;
    w->elapsed_us = now_us_precise() - t0;
    free(pool);
    return NULL;
}

static void *udp_ul_worker(void *arg) {
    struct udp_worker_cfg *w = (struct udp_worker_cfg *)arg;
    pin_worker_cpu(w->idx);

    uint8_t *pool = (uint8_t *)malloc((size_t)UDP_BATCH * 2048u);
    struct iovec iovs[UDP_BATCH];
    struct mmsghdr msgs[UDP_BATCH];
    if (!pool) return NULL;
    memset(msgs, 0, sizeof(msgs));
    for (int i = 0; i < UDP_BATCH; i++) {
        iovs[i].iov_base = pool + (size_t)i * 2048u;
        iovs[i].iov_len = 2048u;
        msgs[i].msg_hdr.msg_iov = &iovs[i];
        msgs[i].msg_hdr.msg_iovlen = 1;
    }

    uint64_t t0 = now_us_precise();
    uint64_t end_us = t0 + (uint64_t)w->secs * 1000000ULL + 400000ULL;
    uint64_t pkts = 0, bytes = 0;
    while (!g_stop && now_us() < end_us) {
        struct timespec ts = {0, 200000000L}; /* 200 ms */
        int n = recvmmsg(w->ufd, msgs, UDP_BATCH, MSG_WAITFORONE, &ts);
        if (n > 0) {
            pkts += (uint64_t)n;
            for (int i = 0; i < n; i++) bytes += (uint64_t)msgs[i].msg_len;
        } else if (n < 0 && errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK) {
            break;
        }
    }
    w->sent_pkts = pkts;
    w->sent_bytes = bytes;
    w->elapsed_us = now_us_precise() - t0;
    free(pool);
    return NULL;
}

static void handle_info(int fd) {
    int zc_ok = 0, gso_ok = 0, nc_ok = 0;
    int one = 1, gso = 1440;
    int ts = socket(AF_INET, SOCK_STREAM, 0);
    if (ts >= 0) {
        zc_ok = (setsockopt(ts, SOL_SOCKET, SO_ZEROCOPY, &one, sizeof(one)) == 0);
        close(ts);
    }
    int us = socket(AF_INET, SOCK_DGRAM, 0);
    if (us >= 0) {
        gso_ok = (setsockopt(us, SOL_UDP, UDP_SEGMENT, &gso, sizeof(gso)) == 0);
        nc_ok = (setsockopt(us, SOL_SOCKET, SO_NO_CHECK, &one, sizeof(one)) == 0);
        close(us);
    }
    char out[256];
    int len = snprintf(out, sizeof(out),
                       "{\"version\":3,\"ncpus\":%d,\"irq_cpu\":%d,\"memfd_ok\":%d,\"so_zerocopy_ok\":%d,"
                       "\"udp_gso_ok\":%d,\"so_no_check_ok\":%d,\"tx_file_kb\":%d}\n",
                       g_ncpus, g_irq_cpu, (g_tx_memfd >= 0), zc_ok, gso_ok, nc_ok, TX_FILE_SIZE / 1024);
    send_all(fd, out, (size_t)len);
}

static void *handle_client(void *arg) {
    int fd = *(int *)arg;
    free(arg);
    __sync_add_and_fetch(&g_active_conns, 1);

    int sbuf = SOCK_BUF;
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &sbuf, sizeof(sbuf));
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &sbuf, sizeof(sbuf));

    struct timeval rto = {15, 0};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &rto, sizeof(rto));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &rto, sizeof(rto));

    char hdr[4096];
    ssize_t n = recv(fd, hdr, sizeof(hdr) - 1, 0);
    if (n <= 0) {
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }
    hdr[n] = '\0';

    if (strncmp(hdr, "INFO", 4) == 0) {
        handle_info(fd);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "DL", 2) == 0) {
        int secs = 5;
        char mode[16] = "sf";
        if (n > 2) {
            sscanf(hdr + 2, "%d %15s", &secs, mode);
            if (secs < 1) secs = 1;
            if (secs > 60) secs = 60;
        }
        run_tcp_dl_stream(fd, secs, mode);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "UDP_DL ", 7) == 0) {
        int secs = 10, target_mbps = 0, pkt_bytes = 1440, base_port = 5202;
        int workers = 1, flags = UDP_FLAG_NOCHECK;
        int parsed = sscanf(hdr + 7, "%d %d %d %d %d %d",
                            &secs, &target_mbps, &pkt_bytes, &base_port, &workers, &flags);
        if (parsed < 5) workers = 1;
        if (parsed < 6) flags = UDP_FLAG_NOCHECK;
        if (secs < 1) secs = 1;
        if (secs > 60) secs = 60;
        if (target_mbps < 0) target_mbps = 0;
        if (target_mbps > 12000) target_mbps = 12000;
        if (pkt_bytes < 64) pkt_bytes = 64;
        if (pkt_bytes > 1472) pkt_bytes = 1472;
        if (base_port < 1024 || base_port > 65000) base_port = 5202;
        if (workers < 1) workers = 1;
        if (workers > MAX_WORKERS) workers = MAX_WORKERS;

        struct sockaddr_in peer;
        socklen_t plen = sizeof(peer);
        if (getpeername(fd, (struct sockaddr *)&peer, &plen) != 0) {
            close(fd);
            __sync_sub_and_fetch(&g_active_conns, 1);
            return NULL;
        }

        struct udp_worker_cfg wcfg[MAX_WORKERS];
        memset(wcfg, 0, sizeof(wcfg));
        int ok_cnt = 0;
        for (int i = 0; i < workers; i++) {
            int ufd = socket(AF_INET, SOCK_DGRAM, 0);
            if (ufd < 0) break;
            int one_u = 1;
            int sbuf_u = SOCK_BUF;
            setsockopt(ufd, SOL_SOCKET, SO_REUSEADDR, &one_u, sizeof(one_u));
            setsockopt(ufd, SOL_SOCKET, SO_SNDBUF, &sbuf_u, sizeof(sbuf_u));
            struct timeval urto = {3, 0};
            setsockopt(ufd, SOL_SOCKET, SO_RCVTIMEO, &urto, sizeof(urto));
            struct sockaddr_in laddr;
            memset(&laddr, 0, sizeof(laddr));
            laddr.sin_family = AF_INET;
            laddr.sin_port = htons((uint16_t)(base_port + i));
            if (inet_pton(AF_INET, g_bind_ip, &laddr.sin_addr) != 1 ||
                bind(ufd, (struct sockaddr *)&laddr, sizeof(laddr)) != 0) {
                close(ufd);
                break;
            }
            wcfg[i].idx = i;
            wcfg[i].ufd = ufd;
            wcfg[i].secs = secs;
            wcfg[i].target_mbps = (target_mbps > 0) ? ((target_mbps + workers - 1) / workers) : 0;
            wcfg[i].pkt_bytes = pkt_bytes;
            wcfg[i].flags = flags;
            wcfg[i].peer = peer;
            wcfg[i].peer.sin_port = htons((uint16_t)(base_port + i));
            ok_cnt++;
        }
        if (ok_cnt != workers) {
            for (int i = 0; i < ok_cnt; i++) close(wcfg[i].ufd);
            send_all(fd, "ERR bind\n", 9);
            close(fd);
            __sync_sub_and_fetch(&g_active_conns, 1);
            return NULL;
        }

        char rdy[64];
        int rlen = snprintf(rdy, sizeof(rdy), "READY %d\n", workers);
        send_all(fd, rdy, (size_t)rlen);

        /* Receive outbound HI punch from each client worker socket */
        for (int i = 0; i < workers; i++) {
            struct sockaddr_in ppeer;
            socklen_t pplen = sizeof(ppeer);
            uint8_t hi[16];
            ssize_t hr = recvfrom(wcfg[i].ufd, hi, sizeof(hi), 0, (struct sockaddr *)&ppeer, &pplen);
            if (hr > 0 && ppeer.sin_addr.s_addr == peer.sin_addr.s_addr) {
                wcfg[i].peer = ppeer;
            }
        }

        pthread_t th[MAX_WORKERS];
        for (int i = 0; i < workers; i++) {
            pthread_create(&th[i], NULL, udp_dl_worker, &wcfg[i]);
        }
        uint64_t tot_pkts = 0, tot_bytes = 0, tot_enob = 0, max_us = 1;
        for (int i = 0; i < workers; i++) {
            pthread_join(th[i], NULL);
            close(wcfg[i].ufd);
            tot_pkts += wcfg[i].sent_pkts;
            tot_bytes += wcfg[i].sent_bytes;
            tot_enob += wcfg[i].enobufs;
            if (wcfg[i].elapsed_us > max_us) max_us = wcfg[i].elapsed_us;
        }

        char done_msg[160];
        int dlen = snprintf(done_msg, sizeof(done_msg), "DONE %llu %llu %llu %llu\n",
                            (unsigned long long)tot_pkts,
                            (unsigned long long)tot_bytes,
                            (unsigned long long)max_us,
                            (unsigned long long)tot_enob);
        send_all(fd, done_msg, (size_t)dlen);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "UDP_UL ", 7) == 0) {
        int secs = 10, pkt_bytes = 1440, base_port = 5202, workers = 1;
        sscanf(hdr + 7, "%d %d %d %d", &secs, &pkt_bytes, &base_port, &workers);
        if (secs < 1) secs = 1;
        if (secs > 60) secs = 60;
        if (base_port < 1024 || base_port > 65000) base_port = 5202;
        if (workers < 1) workers = 1;
        if (workers > MAX_WORKERS) workers = MAX_WORKERS;

        struct udp_worker_cfg wcfg[MAX_WORKERS];
        memset(wcfg, 0, sizeof(wcfg));
        int ok_cnt = 0;
        for (int i = 0; i < workers; i++) {
            int ufd = socket(AF_INET, SOCK_DGRAM, 0);
            if (ufd < 0) break;
            int one_u = 1;
            int rbuf_u = SOCK_BUF;
            setsockopt(ufd, SOL_SOCKET, SO_REUSEADDR, &one_u, sizeof(one_u));
            setsockopt(ufd, SOL_SOCKET, SO_RCVBUF, &rbuf_u, sizeof(rbuf_u));
            struct sockaddr_in laddr;
            memset(&laddr, 0, sizeof(laddr));
            laddr.sin_family = AF_INET;
            laddr.sin_port = htons((uint16_t)(base_port + i));
            if (inet_pton(AF_INET, g_bind_ip, &laddr.sin_addr) != 1 ||
                bind(ufd, (struct sockaddr *)&laddr, sizeof(laddr)) != 0) {
                close(ufd);
                break;
            }
            wcfg[i].idx = i;
            wcfg[i].ufd = ufd;
            wcfg[i].secs = secs;
            wcfg[i].pkt_bytes = pkt_bytes;
            ok_cnt++;
        }
        if (ok_cnt != workers) {
            for (int i = 0; i < ok_cnt; i++) close(wcfg[i].ufd);
            send_all(fd, "ERR bind\n", 9);
            close(fd);
            __sync_sub_and_fetch(&g_active_conns, 1);
            return NULL;
        }
        pthread_t th[MAX_WORKERS];
        for (int i = 0; i < workers; i++) {
            pthread_create(&th[i], NULL, udp_ul_worker, &wcfg[i]);
        }
        char rdy[64];
        int rlen = snprintf(rdy, sizeof(rdy), "READY %d\n", workers);
        send_all(fd, rdy, (size_t)rlen);

        uint64_t tot_pkts = 0, tot_bytes = 0, max_us = 1;
        for (int i = 0; i < workers; i++) {
            pthread_join(th[i], NULL);
            close(wcfg[i].ufd);
            tot_pkts += wcfg[i].sent_pkts;
            tot_bytes += wcfg[i].sent_bytes;
            if (wcfg[i].elapsed_us > max_us) max_us = wcfg[i].elapsed_us;
        }
        char done_msg[160];
        int dlen = snprintf(done_msg, sizeof(done_msg), "DONE %llu %llu %llu\n",
                            (unsigned long long)tot_pkts,
                            (unsigned long long)tot_bytes,
                            (unsigned long long)max_us);
        send_all(fd, done_msg, (size_t)dlen);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "UL", 2) == 0) {
        int slot = (int)__sync_fetch_and_add(&g_worker_rr, 1);
        pin_worker_cpu(slot);
        uint64_t t0 = now_us_precise();
        uint64_t total = 0;
        char *nl = strchr(hdr, '\n');
        if (nl) {
            size_t extra = (size_t)(hdr + n - (nl + 1));
            total += extra;
        }
        /* Zero-copy TCP discard via MSG_TRUNC (Linux 3.5+), fallback to malloc buffer */
        uint8_t *rbuf = NULL;
        int use_trunc = 1;
        while (!g_stop) {
            ssize_t r;
            if (use_trunc) {
                r = recv(fd, NULL, BUF_SIZE, MSG_TRUNC);
                if (r < 0 && (errno == EINVAL || errno == EFAULT)) {
                    use_trunc = 0;
                    rbuf = (uint8_t *)malloc(BUF_SIZE);
                    if (!rbuf) break;
                    continue;
                }
            } else {
                r = recv(fd, rbuf, BUF_SIZE, 0);
            }
            if (r < 0) {
                if (errno == EINTR) continue;
                break;
            }
            if (r == 0) break;
            total += (uint64_t)r;
        }
        if (rbuf) free(rbuf);
        uint64_t ms = (now_us_precise() - t0) / 1000ULL;
        char resp[128];
        int rlen = snprintf(resp, sizeof(resp), "OK %llu %llu\n",
                            (unsigned long long)total, (unsigned long long)ms);
        send_all(fd, resp, (size_t)rlen);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "OPTIONS ", 8) == 0) {
        const char *opt =
            "HTTP/1.1 204 No Content\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
            "Access-Control-Allow-Headers: Content-Type\r\n"
            "Connection: close\r\n\r\n";
        send_all(fd, opt, strlen(opt));
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "GET /ping", 9) == 0) {
        int one = 1;
        setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
        const char *ok =
            "HTTP/1.1 200 OK\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Content-Type: text/plain\r\n"
            "Content-Length: 5\r\n"
            "Connection: close\r\n\r\npong\n";
        send_all(fd, ok, strlen(ok));
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "GET /dl", 7) == 0) {
        uint64_t mb = 100;
        char *q = strstr(hdr, "mb=");
        if (q) {
            long v = atol(q + 3);
            if (v >= 1 && v <= 2048) mb = (uint64_t)v;
        }
        uint64_t total_bytes = mb * 1024ULL * 1024ULL;
        char hbuf[256];
        int hlen = snprintf(
            hbuf, sizeof(hbuf),
            "HTTP/1.1 200 OK\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Cache-Control: no-store\r\n"
            "Content-Type: application/octet-stream\r\n"
            "Content-Length: %llu\r\n"
            "Connection: close\r\n\r\n",
            (unsigned long long)total_bytes);
        if (send_all(fd, hbuf, (size_t)hlen) >= 0) {
            int slot = (int)__sync_fetch_and_add(&g_worker_rr, 1);
            pin_worker_cpu(slot);
            uint64_t rem = total_bytes;
            off_t off = 0;
            while (rem > 0 && !g_stop) {
                if (g_tx_memfd >= 0) {
                    if (off >= (off_t)TX_FILE_SIZE) off = 0;
                    size_t avail = (size_t)((off_t)TX_FILE_SIZE - off);
                    size_t chunk = rem > avail ? avail : (size_t)rem;
                    ssize_t r = sendfile(fd, g_tx_memfd, &off, chunk);
                    if (r < 0) {
                        if (errno == EINTR) continue;
                        break;
                    }
                    if (r == 0) break;
                    rem -= (uint64_t)r;
                } else {
                    size_t chunk = rem > BUF_SIZE ? BUF_SIZE : (size_t)rem;
                    if (send_all(fd, g_tx_buf, chunk) < 0) break;
                    rem -= chunk;
                }
            }
        }
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "POST /ul", 8) == 0) {
        uint64_t clen = 0;
        char *cl = strcasestr(hdr, "Content-Length:");
        if (cl) clen = (uint64_t)strtoull(cl + 15, NULL, 10);
        char *body = strstr(hdr, "\r\n\r\n");
        uint64_t got = 0;
        if (body) {
            body += 4;
            got = (uint64_t)(hdr + n - body);
        }
        uint64_t t0 = now_us_precise();
        uint8_t *rbuf = NULL;
        int use_trunc = 1;
        while (!g_stop && (clen == 0 || got < clen)) {
            ssize_t r;
            if (use_trunc) {
                r = recv(fd, NULL, BUF_SIZE, MSG_TRUNC);
                if (r < 0 && (errno == EINVAL || errno == EFAULT)) {
                    use_trunc = 0;
                    rbuf = (uint8_t *)malloc(BUF_SIZE);
                    if (!rbuf) break;
                    continue;
                }
            } else {
                r = recv(fd, rbuf, BUF_SIZE, 0);
            }
            if (r <= 0) break;
            got += (uint64_t)r;
        }
        if (rbuf) free(rbuf);
        uint64_t ms = (now_us_precise() - t0) / 1000ULL;
        char body_json[128];
        int blen = snprintf(body_json, sizeof(body_json),
                            "{\"bytes\":%llu,\"ms\":%llu}\n",
                            (unsigned long long)got, (unsigned long long)ms);
        char hbuf[256];
        int hlen = snprintf(
            hbuf, sizeof(hbuf),
            "HTTP/1.1 200 OK\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Content-Type: application/json\r\n"
            "Content-Length: %d\r\n"
            "Connection: close\r\n\r\n",
            blen);
        send_all(fd, hbuf, (size_t)hlen);
        send_all(fd, body_json, (size_t)blen);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    close(fd);
    __sync_sub_and_fetch(&g_active_conns, 1);
    return NULL;
}

int main(int argc, char **argv) {
    int port = 5201;
    const char *bind_ip = "0.0.0.0";
    int idle_timeout = 180;

    if (argc >= 2 && argv[1][0]) port = atoi(argv[1]);
    if (argc >= 3 && argv[2][0]) bind_ip = argv[2];
    if (argc >= 4 && argv[3][0]) idle_timeout = atoi(argv[3]);
    if (port <= 0 || port > 65535) port = 5201;
    if (idle_timeout < 15) idle_timeout = 15;
    if (idle_timeout > 7200) idle_timeout = 7200;

    snprintf(g_bind_ip, sizeof(g_bind_ip), "%s", bind_ip);

    signal(SIGPIPE, SIG_IGN);
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);

    init_tx_store();

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    if (srv < 0) {
        perror("socket");
        return 1;
    }

    int one = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, bind_ip, &addr.sin_addr) != 1) {
        fprintf(stderr, "invalid bind_ip: %s\n", bind_ip);
        close(srv);
        return 2;
    }

    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("bind");
        close(srv);
        return 3;
    }
    if (listen(srv, 64) < 0) {
        perror("listen");
        close(srv);
        return 4;
    }

    printf("nx_speedd v3 listening on %s:%d (cpus=%d memfd=%d idle=%ds)\n",
           bind_ip, port, g_ncpus, (g_tx_memfd >= 0), idle_timeout);
    fflush(stdout);

    uint64_t last_activity = now_us();
    while (!g_stop) {
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(srv, &rfds);
        struct timeval tv = {2, 0};
        int r = select(srv + 1, &rfds, NULL, NULL, &tv);
        if (r > 0 && FD_ISSET(srv, &rfds)) {
            int cfd = accept(srv, NULL, NULL);
            if (cfd >= 0) {
                last_activity = now_us();
                int *pfd = (int *)malloc(sizeof(int));
                if (pfd) {
                    *pfd = cfd;
                    pthread_t th;
                    pthread_attr_t attr;
                    pthread_attr_init(&attr);
                    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
                    if (pthread_create(&th, &attr, handle_client, pfd) != 0) {
                        free(pfd);
                        close(cfd);
                    }
                    pthread_attr_destroy(&attr);
                } else {
                    close(cfd);
                }
            }
        } else if (r == 0) {
            if (g_active_conns > 0) {
                last_activity = now_us();
            } else if ((now_us() - last_activity) >= (uint64_t)idle_timeout * 1000000ULL) {
                break;
            }
        }
    }

    close(srv);
    if (g_tx_memfd >= 0) close(g_tx_memfd);
    return 0;
}
