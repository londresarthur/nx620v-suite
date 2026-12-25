/*
 * nx_speedd — Servidor TCP/HTTP leve em RAM para Speedtest LAN (PC <-> NX620v)
 *
 * Uso:
 *   nx_speedd [porta] [bind_ip] [idle_timeout_s]
 *   Ex.: /var/tmp/nx_speedd 5201 192.168.1.1 120
 *
 * Segurança:
 *   - Aceita `bind_ip` explícito para escutar exclusivamente na interface LAN
 *     (nunca exposto na WAN).
 *   - Encerra automaticamente após `idle_timeout_s` segundos sem conexões ativas
 *     (padrão: 180 s), garantindo que o daemon nunca fique órfão na RAM.
 *
 * Protocolo TCP bruto:
 *   - "DL <segundos>\n" -> envia rajada binária por <segundos> (1..30, padrão 5)
 *   - "UL\n"            -> drena até FIN do cliente e responde "OK <bytes> <ms>\n"
 *
 * Protocolo HTTP/1.1 (com CORS):
 *   - GET /ping         -> 200 OK "pong\n"
 *   - GET /dl?mb=<N>    -> 200 OK stream de N MiB (1..2048, padrão 100)
 *   - POST /ul          -> drena Content-Length e retorna {"bytes":...,"ms":...}
 *
 * Compilação reproduzível (ARM64 estático, zero dependências no roteador):
 *   zig cc -target aarch64-linux-musl -O2 -s -static -o nx_speedd nx_speedd.c -lpthread
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#define BUF_SIZE (256 * 1024)
#define SOCK_BUF (1024 * 1024)

static uint8_t g_tx_buf[BUF_SIZE];
static volatile sig_atomic_t g_stop = 0;
static volatile int g_active_conns = 0;

static void on_sig(int sig) {
    (void)sig;
    g_stop = 1;
}

static void init_tx_buf(void) {
    uint32_t x = 0x12345678u;
    for (size_t i = 0; i < BUF_SIZE; i += 4) {
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        memcpy(g_tx_buf + i, &x, 4);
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

static uint64_t now_us(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (uint64_t)tv.tv_sec * 1000000ULL + (uint64_t)tv.tv_usec;
}

static void *handle_client(void *arg) {
    int fd = *(int *)arg;
    free(arg);
    __sync_add_and_fetch(&g_active_conns, 1);

    int one = 1;
    int sbuf = SOCK_BUF;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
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

    if (strncmp(hdr, "DL", 2) == 0) {
        int secs = 5;
        if (n > 3) {
            int v = atoi(hdr + 2);
            if (v >= 1 && v <= 30) secs = v;
        }
        uint64_t end_us = now_us() + (uint64_t)secs * 1000000ULL;
        while (!g_stop && now_us() < end_us) {
            if (send_all(fd, g_tx_buf, BUF_SIZE) < 0) break;
        }
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    if (strncmp(hdr, "UL", 2) == 0) {
        uint8_t *rbuf = (uint8_t *)malloc(BUF_SIZE);
        if (!rbuf) {
            close(fd);
            __sync_sub_and_fetch(&g_active_conns, 1);
            return NULL;
        }
        uint64_t t0 = now_us();
        uint64_t total = 0;
        char *nl = strchr(hdr, '\n');
        if (nl) {
            size_t extra = (size_t)(hdr + n - (nl + 1));
            total += extra;
        }
        while (!g_stop) {
            ssize_t r = recv(fd, rbuf, BUF_SIZE, 0);
            if (r <= 0) break;
            total += (uint64_t)r;
        }
        uint64_t ms = (now_us() - t0) / 1000ULL;
        char resp[128];
        int rlen = snprintf(resp, sizeof(resp), "OK %llu %llu\n",
                            (unsigned long long)total, (unsigned long long)ms);
        send_all(fd, resp, (size_t)rlen);
        free(rbuf);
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
            uint64_t rem = total_bytes;
            while (rem > 0 && !g_stop) {
                size_t chunk = rem > BUF_SIZE ? BUF_SIZE : (size_t)rem;
                if (send_all(fd, g_tx_buf, chunk) < 0) break;
                rem -= chunk;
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
        uint8_t *rbuf = (uint8_t *)malloc(BUF_SIZE);
        uint64_t t0 = now_us();
        if (rbuf) {
            while (!g_stop && (clen == 0 || got < clen)) {
                ssize_t r = recv(fd, rbuf, BUF_SIZE, 0);
                if (r <= 0) break;
                got += (uint64_t)r;
            }
            free(rbuf);
        }
        uint64_t ms = (now_us() - t0) / 1000ULL;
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
            "Connection: close\r\n\r\n%s",
            blen, body_json);
        send_all(fd, hbuf, (size_t)hlen);
        close(fd);
        __sync_sub_and_fetch(&g_active_conns, 1);
        return NULL;
    }

    const char *nf = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
    send_all(fd, nf, strlen(nf));
    close(fd);
    __sync_sub_and_fetch(&g_active_conns, 1);
    return NULL;
}

int main(int argc, char **argv) {
    int port = 5201;
    const char *bind_ip = "0.0.0.0";
    int idle_timeout = 180;

    if (argc >= 2 && atoi(argv[1]) > 0) port = atoi(argv[1]);
    if (argc >= 3 && argv[2][0] != '\0') bind_ip = argv[2];
    if (argc >= 4 && atoi(argv[3]) > 0) idle_timeout = atoi(argv[3]);

    signal(SIGPIPE, SIG_IGN);
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    init_tx_buf();

    int sfd = socket(AF_INET, SOCK_STREAM, 0);
    if (sfd < 0) {
        perror("socket");
        return 1;
    }
    int one = 1;
    setsockopt(sfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    if (inet_pton(AF_INET, bind_ip, &addr.sin_addr) != 1) {
        fprintf(stderr, "invalid bind_ip: %s\n", bind_ip);
        close(sfd);
        return 1;
    }

    if (bind(sfd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("bind");
        close(sfd);
        return 1;
    }
    if (listen(sfd, 64) < 0) {
        perror("listen");
        close(sfd);
        return 1;
    }

    fprintf(stderr, "nx_speedd listening on %s:%d (idle=%ds)\n", bind_ip, port, idle_timeout);
    uint64_t last_activity_us = now_us();

    while (!g_stop) {
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(sfd, &rfds);
        struct timeval tv = {1, 0};
        int ready = select(sfd + 1, &rfds, NULL, NULL, &tv);
        if (ready < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (ready == 0) {
            if (__sync_add_and_fetch(&g_active_conns, 0) > 0) {
                last_activity_us = now_us();
            } else if ((now_us() - last_activity_us) >= (uint64_t)idle_timeout * 1000000ULL) {
                fprintf(stderr, "nx_speedd idle timeout (%ds), exiting\n", idle_timeout);
                break;
            }
            continue;
        }
        int cfd = accept(sfd, NULL, NULL);
        if (cfd < 0) {
            if (errno == EINTR) continue;
            break;
        }
        last_activity_us = now_us();
        int *pfd = (int *)malloc(sizeof(int));
        if (!pfd) {
            close(cfd);
            continue;
        }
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
    }
    close(sfd);
    return 0;
}
