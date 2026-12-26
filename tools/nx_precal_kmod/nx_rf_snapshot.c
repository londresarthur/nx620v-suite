/*
 * nx_rf_snapshot.c — Strictly READ-ONLY batch register & EEPROM snapshot module
 * for TP-Link NX620v (MT7915E2 + MT7975, Linux 4.19.205 AArch64, zero-SDK).
 *
 * ZERO writes to hardware registers, DLM, flash, MTD, UBI, or eFuse.
 * All file I/O is strictly confined to /tmp/.
 * Uses ONLY static .bss MCU response buffers (never stack) with atomic drain.
 *
 * Input request file (`in_file=/tmp/rf_snap_req.bin`):
 *   struct snap_req_hdr {
 *       uint32_t magic;      // 0x5152584E ("NXRQ")
 *       uint32_t version;    // 1
 *       uint32_t mac_count;  // <= 512 (32-bit addresses via EXT_CMD 0x0E)
 *       uint32_t rf_count;   // <= 512 ({u32 wf_idx, u32 reg_ofs} via EXT_CMD 0x02)
 *       uint32_t dump_e2p;   // 1 = copy read-only pAd->EEPROMImage[0..0x0E00]
 *       uint32_t rsv;
 *   };
 *   Followed by:
 *     uint32_t mac_addrs[mac_count];
 *     struct { uint32_t wf; uint32_t reg; } rf_reqs[rf_count];
 *
 * Output file (`out_file=/tmp/rf_snap_out.bin`):
 *   struct snap_out_hdr {
 *       uint32_t magic;      // 0x4652584E ("NXRF")
 *       uint32_t version;    // 1
 *       uint32_t chip_id;    // 0x7915
 *       uint32_t mac_count;
 *       uint32_t rf_count;
 *       uint32_t e2p_len;    // 0 or 3584 (0x0E00)
 *       uint32_t timeouts;   // count of MCU timeouts encountered
 *       uint32_t rsv;
 *   };
 *   Followed by:
 *     struct snap_mac_entry { uint32_t addr, w0, w1, w2; int32_t rc; uint32_t rsp_len; }[mac_count];
 *     struct snap_rf_entry  { uint32_t wf, reg, w0, w1, w2; int32_t rc; uint32_t rsp_len; }[rf_count];
 *     uint8_t e2p[e2p_len];
 */

#include <stdint.h>
#include <stddef.h>

extern char __this_module[];
extern char init_net[];
extern const char param_ops_charp[];

extern int printk(const char *fmt, ...);
extern void *dev_get_by_name(void *net, const char *name);
extern unsigned long simple_strtoul(const char *cp, char **endp, unsigned int base);
extern void *memcpy(void *dest, const void *src, size_t count);
extern void *memset(void *s, int c, size_t count);
extern void *vmalloc(unsigned long size);
extern void vfree(const void *addr);
extern void msleep(unsigned int msecs);
extern void *filp_open(const char *filename, int flags, unsigned short mode);
extern int filp_close(void *filp, void *id);
extern long kernel_read(void *file, void *buf, size_t count, long long *pos);
extern long kernel_write(void *file, const void *buf, size_t count, long long *pos);

#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT  0100
#define O_TRUNC  01000

#define SNAP_REQ_MAGIC 0x5152584EU
#define SNAP_OUT_MAGIC 0x4652584EU
#define MAX_MAC_REGS   512U
#define MAX_RF_REGS    512U
#define E2P_DUMP_LEN   0x0E00U

struct nx_kernel_param {
    const char *name;
    void *mod;
    const void *ops;
    uint16_t perm;
    int8_t level;
    uint8_t flags;
    uint32_t pad;
    void *arg;
} __attribute__((packed));

#define NX_MOD_PARAM_STR(pname, defval)                                         \
    static char *pname = (defval);                                              \
    static const char __pname_##pname[] = #pname;                               \
    static const struct nx_kernel_param __param_##pname                         \
        __attribute__((section("__param"), used, aligned(8))) = {               \
        .name = __pname_##pname,                                                \
        .mod = __this_module,                                                   \
        .ops = param_ops_charp,                                                 \
        .perm = 0,                                                              \
        .level = -1,                                                            \
        .flags = 0,                                                             \
        .pad = 0,                                                               \
        .arg = &pname,                                                          \
    }

NX_MOD_PARAM_STR(iface, "rai0");
NX_MOD_PARAM_STR(a_put_dev, "0");
NX_MOD_PARAM_STR(a_get_priv, "0");
NX_MOD_PARAM_STR(a_alloc_msg, "0");
NX_MOD_PARAM_STR(a_init_msg, "0");
NX_MOD_PARAM_STR(a_append_msg, "0");
NX_MOD_PARAM_STR(a_chip_tx, "0");
NX_MOD_PARAM_STR(a_mac_read, "0");
NX_MOD_PARAM_STR(in_file, "/tmp/rf_snap_req.bin");
NX_MOD_PARAM_STR(out_file, "/tmp/rf_snap_out.bin");

struct nx_cmd_msg_attr {
    uint16_t mcu_dest;
    uint8_t  cmd_type;
    uint8_t  ext_cmd_type;
    uint8_t  ctrl_flags;
    uint8_t  pad05;
    uint16_t rsp_expect_size;
    uint16_t timeout_ms;
    uint8_t  pad0a[6];
    void    *rsp_buf;
    void   (*rsp_handler)(void *msg, char *data, uint16_t len);
} __attribute__((packed));

typedef void    (*fn_put_dev_t)(void *dev);
typedef void   *(*fn_get_priv_t)(void *dev);
typedef void   *(*fn_alloc_msg_t)(void *pAd, uint32_t len);
typedef void    (*fn_init_msg_t)(void *msg, struct nx_cmd_msg_attr *attr);
typedef void    (*fn_append_msg_t)(void *msg, const void *buf, uint32_t len);
typedef int32_t (*fn_chip_tx_t)(void *pAd, void *msg);
typedef void    (*fn_mac_io_read32_t)(void *hdev_ctrl, uint32_t addr, uint32_t *val);

struct snap_req_hdr {
    uint32_t magic;
    uint32_t version;
    uint32_t mac_count;
    uint32_t rf_count;
    uint32_t dump_e2p;
    uint32_t rsv;
} __attribute__((packed));

struct snap_rf_req {
    uint32_t wf;
    uint32_t reg;
} __attribute__((packed));

struct snap_out_hdr {
    uint32_t magic;
    uint32_t version;
    uint32_t chip_id;
    uint32_t mac_count;
    uint32_t rf_count;
    uint32_t e2p_len;
    uint32_t timeouts;
    uint32_t rsv;
} __attribute__((packed));

struct snap_mac_entry {
    uint32_t addr;
    uint32_t w0;
    uint32_t w1;
    uint32_t w2;
    int32_t  rc;
    uint32_t rsp_len;
} __attribute__((packed));

struct snap_rf_entry {
    uint32_t wf;
    uint32_t reg;
    uint32_t w0;
    uint32_t w1;
    uint32_t w2;
    int32_t  rc;
    uint32_t rsp_len;
} __attribute__((packed));

struct nx_rsp_capture {
    uint8_t *buf;
    uint32_t cap;
    uint32_t got_len;
    uint32_t gen;
};

static struct nx_rsp_capture g_rsp_cap;
static uint8_t g_rsp_buf[64];
static volatile int g_rsp_active = 0;
static volatile int32_t g_rsp_inflight = 0;
static volatile uint32_t g_rsp_gen = 0;

static int is_kptr(uint64_t addr) { return addr >= 0xffffff0000000000ULL; }
static int is_err_ptr(const void *ptr) { return (unsigned long)ptr >= (unsigned long)(-4095L); }
static uint64_t parse_hex(const char *s) { return (s && s[0]) ? (uint64_t)simple_strtoul(s, NULL, 16) : 0ULL; }

static int is_tmp_path(const char *path) {
    return path && path[0] == '/' && path[1] == 't' && path[2] == 'm' && path[3] == 'p' && path[4] == '/';
}

/* Refuse clear-on-read WF_MIB range (0x820ED000..0x820EDFFF and Band 1 0x820FD000..0x820FDFFF) */
static int is_blocked_clear_on_read(uint32_t addr) {
    if ((addr & 0xFFFFF000U) == 0x820ED000U) return 1;
    if ((addr & 0xFFFFF000U) == 0x820FD000U) return 1;
    return 0;
}

static void nx_snap_rsp_cb(void *msg, char *data, uint16_t len) {
    __atomic_add_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
    if (!g_rsp_active) {
        __atomic_sub_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
        return;
    }
    struct nx_rsp_capture *cap = *(struct nx_rsp_capture **)((uint8_t *)msg + 0x10);
    if (cap == &g_rsp_cap && cap->gen == g_rsp_gen && data && len > 0) {
        cap->got_len = len;
        uint32_t n = (len < cap->cap) ? (uint32_t)len : cap->cap;
        memcpy(cap->buf, data, n);
    }
    __atomic_sub_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
}

static int32_t send_ro_extcmd(
    void *pAd,
    fn_alloc_msg_t alloc_fn,
    fn_init_msg_t init_fn,
    fn_append_msg_t append_fn,
    fn_chip_tx_t tx_fn,
    uint8_t ecid,
    const uint8_t *payload,
    uint32_t payload_len,
    uint32_t *w0,
    uint32_t *w1,
    uint32_t *w2,
    uint32_t *got_out
) {
    *w0 = 0; *w1 = 0; *w2 = 0; *got_out = 0;
    void *msg = alloc_fn(pAd, payload_len);
    if (!msg) return -12;

    g_rsp_active = 0;
    __sync_synchronize();
    uint32_t gen = __atomic_add_fetch(&g_rsp_gen, 1U, __ATOMIC_SEQ_CST);
    memset(&g_rsp_cap, 0, sizeof(g_rsp_cap));
    memset(g_rsp_buf, 0, sizeof(g_rsp_buf));
    g_rsp_cap.buf = g_rsp_buf;
    g_rsp_cap.cap = (uint32_t)sizeof(g_rsp_buf);
    g_rsp_cap.gen = gen;

    struct nx_cmd_msg_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.mcu_dest = 0;
    attr.cmd_type = 0xed;
    attr.ext_cmd_type = ecid;
    attr.ctrl_flags = 0x07; /* GET | NEED_RSP | NEED_WAIT */
    attr.rsp_expect_size = (ecid == 0x0e) ? 0 : 12;
    attr.timeout_ms = 2000;
    attr.rsp_buf = &g_rsp_cap;
    attr.rsp_handler = nx_snap_rsp_cb;

    init_fn(msg, &attr);
    append_fn(msg, payload, payload_len);
    __sync_synchronize();
    g_rsp_active = 1;
    __sync_synchronize();

    int32_t ret = tx_fn(pAd, msg);

    g_rsp_active = 0;
    __sync_synchronize();
    uint32_t drain_ms = 0;
    while (__atomic_load_n(&g_rsp_inflight, __ATOMIC_SEQ_CST) > 0 && drain_ms < 500U) {
        msleep(10U);
        drain_ms += 10U;
    }

    uint32_t got = g_rsp_cap.got_len;
    *got_out = got;
    uint32_t base = (ecid == 0x0e && got >= 32U) ? 20U : 0U;
    if (got >= base + 4U)  memcpy(w0, g_rsp_buf + base + 0U, 4U);
    if (got >= base + 8U)  memcpy(w1, g_rsp_buf + base + 4U, 4U);
    if (got >= base + 12U) memcpy(w2, g_rsp_buf + base + 8U, 4U);
    return ret;
}

int init_module(void) {
    uint64_t p_put_dev   = parse_hex(a_put_dev);
    uint64_t p_get_priv  = parse_hex(a_get_priv);
    uint64_t p_alloc_msg = parse_hex(a_alloc_msg);
    uint64_t p_init_msg  = parse_hex(a_init_msg);
    uint64_t p_app_msg   = parse_hex(a_append_msg);
    uint64_t p_chip_tx   = parse_hex(a_chip_tx);
    uint64_t p_mac_read  = parse_hex(a_mac_read);

    if (!is_kptr(p_put_dev) || !is_kptr(p_get_priv) || !is_kptr(p_alloc_msg) ||
        !is_kptr(p_init_msg) || !is_kptr(p_app_msg) || !is_kptr(p_chip_tx) || !is_kptr(p_mac_read)) {
        printk("[nx_rf_snapshot] ABORT: missing ksyms\n");
        return -22;
    }
    if (!is_tmp_path(in_file) || !is_tmp_path(out_file)) {
        printk("[nx_rf_snapshot] ABORT: in_file/out_file must be under /tmp/\n");
        return -13;
    }

    void *dev = dev_get_by_name(init_net, iface ? iface : "rai0");
    if (!dev) return -19;

    fn_get_priv_t   get_priv  = (fn_get_priv_t)(uintptr_t)p_get_priv;
    fn_put_dev_t    put_dev   = (fn_put_dev_t)(uintptr_t)p_put_dev;
    fn_alloc_msg_t  alloc_fn  = (fn_alloc_msg_t)(uintptr_t)p_alloc_msg;
    fn_init_msg_t   init_fn   = (fn_init_msg_t)(uintptr_t)p_init_msg;
    fn_append_msg_t     append_fn = (fn_append_msg_t)(uintptr_t)p_app_msg;
    fn_chip_tx_t        tx_fn     = (fn_chip_tx_t)(uintptr_t)p_chip_tx;
    fn_mac_io_read32_t  mac_read  = (fn_mac_io_read32_t)(uintptr_t)p_mac_read;

    int rc = 0;
    uint8_t *req_buf = NULL;
    uint8_t *out_buf = NULL;

    void *pAd = get_priv(dev);
    if (!is_kptr((uint64_t)(uintptr_t)pAd)) { rc = -19; goto out; }
    uint32_t chip_id = *(const uint32_t *)((const uint8_t *)pAd + (0x1e0U << 12) + 0x2340U) & 0xffffU;
    if (chip_id != 0x7915U) {
        printk("[nx_rf_snapshot] ABORT: chip_id=0x%04x != 0x7915\n", chip_id);
        rc = -19;
        goto out;
    }

    uint32_t req_cap = (uint32_t)sizeof(struct snap_req_hdr) + MAX_MAC_REGS * 4U + MAX_RF_REGS * 8U;
    req_buf = (uint8_t *)vmalloc(req_cap);
    if (!req_buf) { rc = -12; goto out; }
    memset(req_buf, 0, req_cap);

    void *rf = filp_open(in_file, O_RDONLY, 0);
    if (!rf || is_err_ptr(rf)) { rc = -2; goto out; }
    long long rpos = 0;
    long rlen = kernel_read(rf, req_buf, req_cap, &rpos);
    filp_close(rf, NULL);
    if (rlen < (long)sizeof(struct snap_req_hdr)) { rc = -22; goto out; }

    struct snap_req_hdr rhdr;
    memcpy(&rhdr, req_buf, sizeof(rhdr));
    if (rhdr.magic != SNAP_REQ_MAGIC || rhdr.version != 1U ||
        rhdr.mac_count > MAX_MAC_REGS || rhdr.rf_count > MAX_RF_REGS) {
        printk("[nx_rf_snapshot] ABORT: invalid req header magic=0x%08x\n", rhdr.magic);
        rc = -22;
        goto out;
    }
    uint32_t need_in = (uint32_t)sizeof(rhdr) + rhdr.mac_count * 4U + rhdr.rf_count * 8U;
    if ((uint32_t)rlen < need_in) { rc = -22; goto out; }

    uint32_t e2p_len = rhdr.dump_e2p ? E2P_DUMP_LEN : 0U;
    uint32_t out_sz = (uint32_t)sizeof(struct snap_out_hdr) +
                      rhdr.mac_count * (uint32_t)sizeof(struct snap_mac_entry) +
                      rhdr.rf_count  * (uint32_t)sizeof(struct snap_rf_entry) +
                      e2p_len;
    out_buf = (uint8_t *)vmalloc(out_sz);
    if (!out_buf) { rc = -12; goto out; }
    memset(out_buf, 0, out_sz);

    const uint32_t *mac_reqs = (const uint32_t *)(req_buf + sizeof(rhdr));
    const struct snap_rf_req *rf_reqs = (const struct snap_rf_req *)(req_buf + sizeof(rhdr) + rhdr.mac_count * 4U);

    struct snap_mac_entry *mac_out = (struct snap_mac_entry *)(out_buf + sizeof(struct snap_out_hdr));
    struct snap_rf_entry  *rf_out  = (struct snap_rf_entry  *)((uint8_t *)mac_out + rhdr.mac_count * sizeof(struct snap_mac_entry));
    uint8_t *e2p_out = (uint8_t *)rf_out + rhdr.rf_count * sizeof(struct snap_rf_entry);

    void *hdev_ctrl = *(void * const *)((const uint8_t *)pAd + (0xb30U << 12) + 0xac8U);
    if (!is_kptr((uint64_t)(uintptr_t)hdev_ctrl)) {
        printk("[nx_rf_snapshot] ABORT: invalid hdev_ctrl=%p\n", hdev_ctrl);
        rc = -19;
        goto out;
    }

    uint32_t timeouts = 0;
    for (uint32_t i = 0; i < rhdr.mac_count; i++) {
        uint32_t addr = mac_reqs[i];
        mac_out[i].addr = addr;
        if (is_blocked_clear_on_read(addr)) {
            mac_out[i].rc = -1; /* Refused: clear-on-read WF_MIB */
            continue;
        }
        uint32_t val = 0U;
        mac_read(hdev_ctrl, addr, &val);
        mac_out[i].w0 = addr;
        mac_out[i].w1 = val;
        mac_out[i].w2 = 0U;
        mac_out[i].rsp_len = 8U;
        mac_out[i].rc = 0;
    }

    if (timeouts < 2U) {
        for (uint32_t i = 0; i < rhdr.rf_count; i++) {
            uint32_t wf  = rf_reqs[i].wf;
            uint32_t reg = rf_reqs[i].reg;
            rf_out[i].wf  = wf;
            rf_out[i].reg = reg;
            uint32_t pl[3] = { wf, reg, 0U };
            int32_t r = send_ro_extcmd(
                pAd, alloc_fn, init_fn, append_fn, tx_fn,
                0x02, (const uint8_t *)pl, 12U,
                &rf_out[i].w0, &rf_out[i].w1, &rf_out[i].w2, &rf_out[i].rsp_len
            );
            rf_out[i].rc = r;
            if (r != 0) {
                timeouts++;
                if (timeouts >= 2U) {
                    printk("[nx_rf_snapshot] NX_SNAP_MCU_TIMEOUT aborting remaining rf reads at i=%u wf=%u reg=0x%x\n", i, wf, reg);
                    msleep(3000U);
                    break;
                }
            }
        }
    }

    if (e2p_len > 0U) {
        const uint8_t *e2p = *(const uint8_t * const *)((const uint8_t *)pAd + (0x1e0U << 12) + 0x23d8U);
        if (is_kptr((uint64_t)(uintptr_t)e2p)) {
            memcpy(e2p_out, e2p, e2p_len);
        } else {
            e2p_len = 0U;
        }
    }

    struct snap_out_hdr ohdr = {
        .magic = SNAP_OUT_MAGIC,
        .version = 1U,
        .chip_id = chip_id,
        .mac_count = rhdr.mac_count,
        .rf_count = rhdr.rf_count,
        .e2p_len = e2p_len,
        .timeouts = timeouts,
        .rsv = 0U,
    };
    memcpy(out_buf, &ohdr, sizeof(ohdr));

    void *wf_f = filp_open(out_file, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (!wf_f || is_err_ptr(wf_f)) { rc = -5; goto out; }
    long long wpos = 0;
    long wlen = kernel_write(wf_f, out_buf, out_sz, &wpos);
    filp_close(wf_f, NULL);
    printk("[nx_rf_snapshot] NX_SNAP_DONE mac=%u rf=%u e2p=%u timeouts=%u wrote=%ld/%u\n",
           rhdr.mac_count, rhdr.rf_count, e2p_len, timeouts, wlen, out_sz);
    if (wlen != (long)out_sz) rc = -5;

out:
    if (out_buf) vfree(out_buf);
    if (req_buf) vfree(req_buf);
    put_dev(dev);
    return rc;
}

void cleanup_module(void) {
    printk("[nx_rf_snapshot] NX_SNAP_UNLOADED\n");
}
