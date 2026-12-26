/*
 * nx_precal_bridge.c — Stage 2/3 RAM-only MCU bridge for TP-Link NX620v (MT7915E2)
 *
 * ZERO writes to flash/MTD/UBI/eFuse. Uses ONLY kernel symbols present in
 * target unit's mt_wifi.ko __versions table (100% portable via build_kmod.py).
 *
 * Supported one-shot commands (via module param `cmd=...`):
 *   - ping_temp   : calls MtCmdGetThermalSensorResult(pAd, 0, 0, &val)
 *   - ping_extcmd : sends EXT_CMD 0x2c via AndesAlloc/Init/Append + chip_cmd_tx
 *                   with our own custom rsp_handler callback
 *   - extcmd      : sends arbitrary EXT_CMD (`ecid`, `flags`, `rsp_len`, `tmo_ms`,
 *                   payload read from `in_file` in /tmp, optional response dumped
 *                   to `out_file` in /tmp)
 *   - rftest      : calls MtCmdRfTestSwitchMode(pAd, mode, 0, 8)
 *   - docal       : calls MtCmdDoCalibration(pAd, func_idx, func_data, band_idx)
 *   - set_e2p62   : updates ONLY in-RAM pAd->EEPROMImage[0x62] (never flash!)
 */

#include <stdint.h>
#include <stddef.h>

extern char __this_module[];
extern char init_net[];
extern const char param_ops_charp[];

extern int printk(const char *fmt, ...);
extern void *dev_get_by_name(void *net, const char *name);
extern unsigned long simple_strtoul(const char *cp, char **endp, unsigned int base);
extern int strcmp(const char *cs, const char *ct);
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
NX_MOD_PARAM_STR(cmd, "ping_temp");
NX_MOD_PARAM_STR(a_put_dev, "0");
NX_MOD_PARAM_STR(a_get_priv, "0");
NX_MOD_PARAM_STR(a_alloc_msg, "0");
NX_MOD_PARAM_STR(a_init_msg, "0");
NX_MOD_PARAM_STR(a_append_msg, "0");
NX_MOD_PARAM_STR(a_chip_tx, "0");
NX_MOD_PARAM_STR(a_rftest, "0");
NX_MOD_PARAM_STR(a_docal, "0");
NX_MOD_PARAM_STR(a_temp, "0");
NX_MOD_PARAM_STR(a_evt_cb, "0");
NX_MOD_PARAM_STR(p_ecid, "2c");
NX_MOD_PARAM_STR(p_flags, "07");
NX_MOD_PARAM_STR(p_rsplen, "8");
NX_MOD_PARAM_STR(p_tmo, "5000");
NX_MOD_PARAM_STR(p_arg0, "0");
NX_MOD_PARAM_STR(p_arg1, "0");
NX_MOD_PARAM_STR(p_arg2, "0");
NX_MOD_PARAM_STR(in_file, "");
NX_MOD_PARAM_STR(out_file, "");

/* Exact 32-byte struct cmd_msg_attr decoded from AndesInitCmdMsg (0x1cf174) */
struct nx_cmd_msg_attr {
    uint16_t mcu_dest;        /* +0x00: 0 = HOST2N9 */
    uint8_t  cmd_type;        /* +0x02: 0xed = CMD_TYPE_EXT_CID */
    uint8_t  ext_cmd_type;    /* +0x03: EXT_CMD_ID */
    uint8_t  ctrl_flags;      /* +0x04: 0x07=GET|RSP|WAIT, 0x0f=SET|RSP|WAIT, 0x09=SET_NOWAIT */
    uint8_t  pad05;           /* +0x05 */
    uint16_t rsp_expect_size; /* +0x06 */
    uint16_t timeout_ms;      /* +0x08 */
    uint8_t  pad0a[6];        /* +0x0a..0x0f */
    void    *rsp_buf;         /* +0x10 */
    void   (*rsp_handler)(void *msg, char *data, uint16_t len); /* +0x18 */
} __attribute__((packed));

typedef void  (*fn_put_dev_t)(void *dev);
typedef void *(*fn_get_priv_t)(void *dev);
typedef void *(*fn_alloc_msg_t)(void *pAd, uint32_t len);
typedef void  (*fn_init_msg_t)(void *msg, struct nx_cmd_msg_attr *attr);
typedef void  (*fn_append_msg_t)(void *msg, const void *buf, uint32_t len);
typedef int32_t (*fn_chip_tx_t)(void *pAd, void *msg);
typedef int32_t (*fn_rftest_t)(void *pAd, uint32_t mode, uint8_t icap_len, uint16_t rsp_len);
typedef int32_t (*fn_docal_t)(void *pAd, uint32_t func_idx, uint32_t func_data, uint8_t band_idx);
typedef int32_t (*fn_temp_t)(void *pAd, uint8_t action, uint8_t band_idx, uint32_t *out);
typedef int32_t (*fn_evt_rftest_cb_t)(void *wlan, void *opbuf, uint32_t mode, void *data, uint32_t len);

/* Capture state for EXT_EVENT 0x04 Pre-Cal dump (used ONLY during cmd=prek_capture) */
static volatile int g_cap_active = 0;
static volatile int32_t g_cap_inflight = 0;
static uint8_t *g_cap_buf = NULL;
static uint32_t g_cap_max = 0;
static volatile uint32_t g_cap_pos = 0;
static volatile uint32_t g_cap_pkts = 0;
static uint32_t g_cap_item = 0;
static fn_evt_rftest_cb_t g_orig_evt_cb = NULL;

static int32_t nx_rftest_capture_cb(void *wlan, void *opbuf, uint32_t mode, void *data, uint32_t len) {
    int32_t ret = 0;
    __atomic_add_fetch(&g_cap_inflight, 1, __ATOMIC_SEQ_CST);
    if (g_cap_active && g_cap_buf && data && len >= 16) {
        const uint32_t *w = (const uint32_t *)data;
        uint32_t ev_type  = w[0];
        uint32_t byte_len = w[1];
        uint32_t cal_item = w[3];
        if (ev_type == 1U && cal_item == g_cap_item && byte_len >= 8U) {
            uint32_t pay_bytes = byte_len - 8U;
            if (pay_bytes > len - 16U) pay_bytes = len - 16U;
            uint32_t pos = g_cap_pos;
            if (pos + pay_bytes <= g_cap_max) {
                memcpy(g_cap_buf + pos, (const uint8_t *)data + 16U, pay_bytes);
                g_cap_pos = pos + pay_bytes;
            }
            g_cap_pkts++;
            if (g_cap_pkts <= 2U || (g_cap_pkts % 50U) == 0U) {
                printk("[nx_precal_bridge] cap_cb pkt=%u item=0x%08x pay=%u total=%u\n",
                       g_cap_pkts, cal_item, pay_bytes, g_cap_pos);
            }
            __atomic_sub_fetch(&g_cap_inflight, 1, __ATOMIC_SEQ_CST);
            return 0;
        }
    }
    if (g_orig_evt_cb) {
        ret = g_orig_evt_cb(wlan, opbuf, mode, data, len);
    }
    __atomic_sub_fetch(&g_cap_inflight, 1, __ATOMIC_SEQ_CST);
    return ret;
}

/*
 * Static (non-stack) MCU response capture buffer (.bss).
 * Never point attr.rsp_buf to a stack variable: if chip_cmd_tx() times out and
 * a delayed MCU response arrives later, a stack pointer would corrupt kernel stack.
 */
struct nx_rsp_capture {
    uint8_t *buf;
    uint32_t cap;
    uint32_t got_len;
    uint32_t calls;
    uint32_t gen;
};

static struct nx_rsp_capture g_rsp_cap;
static uint8_t g_rsp_buf[4096];
static volatile int g_rsp_active = 0;
static volatile int32_t g_rsp_inflight = 0;
static volatile uint32_t g_rsp_gen = 0;

static int is_kptr(uint64_t addr) {
    return addr >= 0xffffff0000000000ULL;
}

static int is_err_ptr(const void *ptr) {
    return (unsigned long)ptr >= (unsigned long)(-4095L);
}

static uint64_t parse_hex(const char *s) {
    if (!s || !s[0]) return 0;
    return (uint64_t)simple_strtoul(s, NULL, 16);
}

static uint64_t parse_dec(const char *s) {
    if (!s || !s[0]) return 0;
    return (uint64_t)simple_strtoul(s, NULL, 10);
}

static void nx_generic_rsp_cb(void *msg, char *data, uint16_t len) {
    __atomic_add_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
    if (!g_rsp_active) {
        __atomic_sub_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
        return;
    }
    struct nx_rsp_capture *cap = *(struct nx_rsp_capture **)((uint8_t *)msg + 0x10);
    if (!cap || cap != &g_rsp_cap || cap->gen != g_rsp_gen) {
        __atomic_sub_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
        return;
    }
    cap->calls++;
    cap->got_len = len;
    if (cap->buf && data && len > 0) {
        uint32_t n = (len < cap->cap) ? (uint32_t)len : cap->cap;
        memcpy(cap->buf, data, n);
    }
    if (data && len >= 4) {
        uint32_t w0 = 0, w1 = 0;
        memcpy(&w0, data, 4);
        if (len >= 8) memcpy(&w1, data + 4, 4);
        printk("[nx_precal_bridge] rsp_cb: len=%u w0=0x%08x w1=0x%08x\n",
               (unsigned)len, w0, w1);
    } else {
        printk("[nx_precal_bridge] rsp_cb: len=%u\n", (unsigned)len);
    }
    __atomic_sub_fetch(&g_rsp_inflight, 1, __ATOMIC_SEQ_CST);
}

static int send_raw_extcmd(
    void *pAd,
    fn_alloc_msg_t alloc_fn,
    fn_init_msg_t init_fn,
    fn_append_msg_t append_fn,
    fn_chip_tx_t tx_fn,
    uint8_t ecid,
    uint8_t flags,
    uint16_t rsp_expect,
    uint16_t tmo_ms,
    const uint8_t *payload,
    uint32_t payload_len,
    uint8_t *rsp_out,
    uint32_t rsp_cap,
    uint32_t *rsp_got
) {
    void *msg = alloc_fn(pAd, payload_len);
    if (!msg) {
        printk("[nx_precal_bridge] ERR: AndesAllocCmdMsg(%u) returned NULL\n", payload_len);
        return -12;
    }

    int want_rsp = (rsp_out && rsp_cap > 0) ? 1 : 0;
    uint32_t use_cap = (rsp_cap > sizeof(g_rsp_buf)) ? (uint32_t)sizeof(g_rsp_buf) : rsp_cap;

    g_rsp_active = 0;
    __sync_synchronize();
    uint32_t gen = __atomic_add_fetch(&g_rsp_gen, 1U, __ATOMIC_SEQ_CST);
    memset(&g_rsp_cap, 0, sizeof(g_rsp_cap));
    if (want_rsp) {
        memset(g_rsp_buf, 0, use_cap);
        g_rsp_cap.buf = g_rsp_buf;
        g_rsp_cap.cap = use_cap;
        g_rsp_cap.gen = gen;
    }

    struct nx_cmd_msg_attr attr;
    memset(&attr, 0, sizeof(attr));
    attr.mcu_dest = 0;
    attr.cmd_type = 0xed;
    attr.ext_cmd_type = ecid;
    attr.ctrl_flags = flags;
    attr.rsp_expect_size = rsp_expect;
    attr.timeout_ms = tmo_ms;
    attr.rsp_buf = want_rsp ? &g_rsp_cap : NULL;
    attr.rsp_handler = want_rsp ? nx_generic_rsp_cb : NULL;

    init_fn(msg, &attr);
    if (payload && payload_len > 0) {
        append_fn(msg, payload, payload_len);
    }
    __sync_synchronize();
    if (want_rsp) {
        g_rsp_active = 1;
        __sync_synchronize();
    }

    int32_t ret = tx_fn(pAd, msg);

    g_rsp_active = 0;
    __sync_synchronize();
    uint32_t drain_ms = 0;
    while (__atomic_load_n(&g_rsp_inflight, __ATOMIC_SEQ_CST) > 0 && drain_ms < 1000U) {
        msleep(10U);
        drain_ms += 10U;
    }

    if (ret != 0) {
        /* Guard against late MCU response arriving after timeout before module unload */
        printk("[nx_precal_bridge] NX_BRIDGE_MCU_TIMEOUT ecid=0x%02x ret=%d (draining 3000ms)\n",
               ecid, ret);
        msleep(3000U);
    }

    uint32_t got = g_rsp_cap.got_len;
    uint32_t calls = g_rsp_cap.calls;
    if (want_rsp && got > 0) {
        uint32_t copy_n = (got < use_cap) ? got : use_cap;
        memcpy(rsp_out, g_rsp_buf, copy_n);
    }
    if (rsp_got) *rsp_got = got;
    printk("[nx_precal_bridge] extcmd ecid=0x%02x flags=0x%02x plen=%u ret=%d rsp_calls=%u rsp_len=%u\n",
           ecid, flags, payload_len, ret, calls, got);
    return ret;
}

static int write_tmp_file(const char *path, const uint8_t *buf, uint32_t len) {
    if (!path || !path[0]) return 0;
    /* Safety guard: ONLY allow /tmp/ paths! */
    if (path[0] != '/' || path[1] != 't' || path[2] != 'm' || path[3] != 'p' || path[4] != '/') {
        printk("[nx_precal_bridge] ABORT: out_file must be under /tmp/\n");
        return -13;
    }
    void *f = filp_open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (!f || is_err_ptr(f)) {
        printk("[nx_precal_bridge] ERR: filp_open(%s) failed\n", path);
        return -5;
    }
    long long pos = 0;
    long wr = kernel_write(f, buf, len, &pos);
    filp_close(f, NULL);
    printk("[nx_precal_bridge] wrote %ld/%u bytes to %s\n", wr, len, path);
    return (wr == (long)len) ? 0 : -5;
}

static int read_tmp_file(const char *path, uint8_t *buf, uint32_t max_len, uint32_t *out_len) {
    *out_len = 0;
    if (!path || !path[0]) return 0;
    if (path[0] != '/' || path[1] != 't' || path[2] != 'm' || path[3] != 'p' || path[4] != '/') {
        printk("[nx_precal_bridge] ABORT: in_file must be under /tmp/\n");
        return -13;
    }
    void *f = filp_open(path, O_RDONLY, 0);
    if (!f || is_err_ptr(f)) {
        printk("[nx_precal_bridge] ERR: filp_open(%s) read failed\n", path);
        return -2;
    }
    long long pos = 0;
    long rd = kernel_read(f, buf, max_len, &pos);
    filp_close(f, NULL);
    if (rd < 0) return -5;
    *out_len = (uint32_t)rd;
    return 0;
}

int init_module(void) {
    uint64_t p_put_dev   = parse_hex(a_put_dev);
    uint64_t p_get_priv  = parse_hex(a_get_priv);
    uint64_t p_alloc_msg = parse_hex(a_alloc_msg);
    uint64_t p_init_msg  = parse_hex(a_init_msg);
    uint64_t p_app_msg   = parse_hex(a_append_msg);
    uint64_t p_chip_tx   = parse_hex(a_chip_tx);
    uint64_t p_rftest    = parse_hex(a_rftest);
    uint64_t p_docal     = parse_hex(a_docal);
    uint64_t p_temp      = parse_hex(a_temp);
    uint64_t p_evt_cb    = parse_hex(a_evt_cb);

    if (!is_kptr(p_put_dev) || !is_kptr(p_get_priv)) {
        printk("[nx_precal_bridge] ABORT: missing core syms\n");
        return -22;
    }

    void *dev = dev_get_by_name(init_net, iface ? iface : "rai0");
    if (!dev) {
        printk("[nx_precal_bridge] ABORT: iface '%s' not found\n", iface ? iface : "rai0");
        return -19;
    }

    fn_get_priv_t get_priv = (fn_get_priv_t)(uintptr_t)p_get_priv;
    fn_put_dev_t  put_dev  = (fn_put_dev_t)(uintptr_t)p_put_dev;
    void *pAd = get_priv(dev);
    if (!is_kptr((uint64_t)(uintptr_t)pAd)) {
        put_dev(dev);
        return -19;
    }

    uint32_t chip_id = *(const uint32_t *)((const uint8_t *)pAd + (0x1e0U << 12) + 0x2340U) & 0xffffU;
    if (chip_id != 0x7915U) {
        printk("[nx_precal_bridge] ABORT: chip_id=0x%04x != 0x7915\n", chip_id);
        put_dev(dev);
        return -19;
    }

    const char *c = cmd ? cmd : "ping_temp";
    int rc = 0;

    if (strcmp(c, "ping_temp") == 0) {
        if (!is_kptr(p_temp)) { rc = -22; goto out; }
        fn_temp_t fn_temp = (fn_temp_t)(uintptr_t)p_temp;
        uint32_t val = 0;
        int32_t r = fn_temp(pAd, 0, 0, &val);
        printk("[nx_precal_bridge] NX_BRIDGE_PING_TEMP ret=%d temp=%uC (raw=0x%08x)\n", r, val, val);
    } else if (strcmp(c, "ping_extcmd") == 0) {
        if (!is_kptr(p_alloc_msg) || !is_kptr(p_init_msg) || !is_kptr(p_app_msg) || !is_kptr(p_chip_tx)) {
            rc = -22; goto out;
        }
        uint8_t pl[8];
        uint8_t rsp[64];
        uint32_t got = 0;
        memset(pl, 0, sizeof(pl));
        memset(rsp, 0, sizeof(rsp));
        int r = send_raw_extcmd(
            pAd,
            (fn_alloc_msg_t)(uintptr_t)p_alloc_msg,
            (fn_init_msg_t)(uintptr_t)p_init_msg,
            (fn_append_msg_t)(uintptr_t)p_app_msg,
            (fn_chip_tx_t)(uintptr_t)p_chip_tx,
            0x2c, 0x07, 8, 5000,
            pl, sizeof(pl),
            rsp, sizeof(rsp), &got
        );
        uint32_t w0 = 0, w1 = 0;
        memcpy(&w0, rsp, 4);
        memcpy(&w1, rsp + 4, 4);
        printk("[nx_precal_bridge] NX_BRIDGE_PING_EXTCMD ret=%d got=%u w0=0x%08x w1=0x%08x (temp=%uC)\n",
               r, got, w0, w1, w1);
    } else if (strcmp(c, "extcmd") == 0) {
        if (!is_kptr(p_alloc_msg) || !is_kptr(p_init_msg) || !is_kptr(p_app_msg) || !is_kptr(p_chip_tx)) {
            rc = -22; goto out;
        }
        uint8_t ecid   = (uint8_t)parse_hex(p_ecid);
        uint8_t flags  = (uint8_t)parse_hex(p_flags);
        uint16_t rlen  = (uint16_t)parse_dec(p_rsplen);
        uint16_t tmo   = (uint16_t)parse_dec(p_tmo);
        uint8_t *in_buf  = (uint8_t *)vmalloc(4096);
        uint8_t *rsp_buf = (uint8_t *)vmalloc(4096);
        if (!in_buf || !rsp_buf) {
            if (in_buf) vfree(in_buf);
            if (rsp_buf) vfree(rsp_buf);
            rc = -12;
            goto out;
        }
        memset(in_buf, 0, 4096);
        memset(rsp_buf, 0, 4096);
        uint32_t in_len = 0, got = 0;
        if (in_file && in_file[0]) {
            rc = read_tmp_file(in_file, in_buf, 4096, &in_len);
            if (rc != 0) {
                vfree(in_buf);
                vfree(rsp_buf);
                goto out;
            }
        }
        int r = send_raw_extcmd(
            pAd,
            (fn_alloc_msg_t)(uintptr_t)p_alloc_msg,
            (fn_init_msg_t)(uintptr_t)p_init_msg,
            (fn_append_msg_t)(uintptr_t)p_app_msg,
            (fn_chip_tx_t)(uintptr_t)p_chip_tx,
            ecid, flags, rlen, tmo,
            in_buf, in_len,
            (rlen > 0) ? rsp_buf : NULL, (rlen > 0) ? 4096 : 0, &got
        );
        if (got > 0 && out_file && out_file[0]) {
            write_tmp_file(out_file, rsp_buf, got);
        }
        printk("[nx_precal_bridge] NX_BRIDGE_EXTCMD_DONE ecid=0x%02x ret=%d in=%u got=%u\n",
               ecid, r, in_len, got);
        vfree(in_buf);
        vfree(rsp_buf);
    } else if (strcmp(c, "rftest") == 0) {
        if (!is_kptr(p_rftest)) { rc = -22; goto out; }
        fn_rftest_t fn_rf = (fn_rftest_t)(uintptr_t)p_rftest;
        uint32_t mode = (uint32_t)parse_dec(p_arg0);
        int32_t r = fn_rf(pAd, mode, 0, 8);
        printk("[nx_precal_bridge] NX_BRIDGE_RFTEST mode=%u ret=%d\n", mode, r);
    } else if (strcmp(c, "docal") == 0) {
        if (!is_kptr(p_docal)) { rc = -22; goto out; }
        fn_docal_t fn_dc = (fn_docal_t)(uintptr_t)p_docal;
        uint32_t fidx  = (uint32_t)parse_hex(p_arg0);
        uint32_t fdata = (uint32_t)parse_hex(p_arg1);
        uint8_t  bidx  = (uint8_t)parse_dec(p_arg2);
        int32_t r = fn_dc(pAd, fidx, fdata, bidx);
        printk("[nx_precal_bridge] NX_BRIDGE_DOCAL fidx=0x%x fdata=0x%x band=%u ret=%d\n",
               fidx, fdata, bidx, r);
    } else if (strcmp(c, "inspect_ts") == 0) {
        void *ts = *(void * const *)((const uint8_t *)pAd + (0xb10U << 12) + 0x5ec0U);
        void *ops = is_kptr((uint64_t)(uintptr_t)ts) ? *(void * const *)((const uint8_t *)ts + 0x2190U) : NULL;
        void *cb  = is_kptr((uint64_t)(uintptr_t)ops) ? *(void * const *)((const uint8_t *)ops + 0x278U) : NULL;
        printk("[nx_precal_bridge] NX_BRIDGE_INSPECT_TS ts=%p ops=%p cb=%p expect=%p match=%d\n",
               ts, ops, cb, (void *)(uintptr_t)p_evt_cb, (cb == (void *)(uintptr_t)p_evt_cb) ? 1 : 0);
    } else if (strcmp(c, "prek_capture") == 0) {
        if (!is_kptr(p_docal) || !is_kptr(p_evt_cb)) { rc = -22; goto out; }
        void *ts  = *(void * const *)((const uint8_t *)pAd + (0xb10U << 12) + 0x5ec0U);
        void *ops = is_kptr((uint64_t)(uintptr_t)ts) ? *(void * const *)((const uint8_t *)ts + 0x2190U) : NULL;
        if (!is_kptr((uint64_t)(uintptr_t)ops)) {
            printk("[nx_precal_bridge] ABORT: invalid test_serv/ops ptr\n");
            rc = -19;
            goto out;
        }
        fn_evt_rftest_cb_t *cb_slot = (fn_evt_rftest_cb_t *)((uint8_t *)ops + 0x278U);
        if (*cb_slot != (fn_evt_rftest_cb_t)(uintptr_t)p_evt_cb) {
            printk("[nx_precal_bridge] ABORT: ops+0x278=%p != mt_op_evt_rf_test_cb=%p\n",
                   *cb_slot, (void *)(uintptr_t)p_evt_cb);
            rc = -22;
            goto out;
        }
        uint32_t cal_item = (uint32_t)parse_hex(p_arg0);
        uint8_t  bidx     = (uint8_t)parse_dec(p_arg1);
        uint32_t exp_len  = (uint32_t)parse_dec(p_arg2);
        if (exp_len == 0 || exp_len > 65536U) exp_len = 65536U;

        uint8_t *buf = (uint8_t *)vmalloc(65536U);
        if (!buf) { rc = -12; goto out; }
        memset(buf, 0, 65536U);

        g_orig_evt_cb = *cb_slot;
        g_cap_buf     = buf;
        g_cap_max     = 65536U;
        g_cap_pos     = 0;
        g_cap_pkts    = 0;
        g_cap_item    = cal_item;
        __sync_synchronize();
        g_cap_active  = 1;
        *cb_slot      = nx_rftest_capture_cb;
        __sync_synchronize();

        fn_docal_t fn_dc = (fn_docal_t)(uintptr_t)p_docal;
        int32_t r = fn_dc(pAd, 1U, cal_item, bidx);

        /* Wait up to 4000ms for all asynchronous EXT_EVENT 0x04 chunks to arrive */
        uint32_t waited = 0, last_pos = 0, idle_ms = 0;
        while (waited < 4000U) {
            uint32_t cur = g_cap_pos;
            if (cur >= exp_len) break;
            if (cur > 0 && cur == last_pos) {
                idle_ms += 20U;
                if (idle_ms >= 400U) break;
            } else {
                last_pos = cur;
                idle_ms = 0;
            }
            msleep(20U);
            waited += 20U;
        }

        /* Restore original callback and drain ALL in-flight callbacks BEFORE freeing buffer */
        g_cap_active = 0;
        *cb_slot = g_orig_evt_cb;
        __sync_synchronize();
        uint32_t drain_ms = 0;
        while (__atomic_load_n(&g_cap_inflight, __ATOMIC_SEQ_CST) > 0 && drain_ms < 2000U) {
            msleep(10U);
            drain_ms += 10U;
        }
        msleep(50U);

        uint32_t got = g_cap_pos;
        uint32_t pkts = g_cap_pkts;
        int32_t leftover = __atomic_load_n(&g_cap_inflight, __ATOMIC_SEQ_CST);
        g_cap_buf = NULL;
        g_orig_evt_cb = NULL;

        if (got > 0 && out_file && out_file[0]) {
            write_tmp_file(out_file, buf, got);
        }
        vfree(buf);
        printk("[nx_precal_bridge] NX_BRIDGE_PREK_CAP item=0x%08x band=%u ret=%d pkts=%u bytes=%u/%u inflight=%d\n",
               cal_item, bidx, r, pkts, got, exp_len, leftover);
    } else if (strcmp(c, "upload_dpd") == 0) {
        if (!is_kptr(p_alloc_msg) || !is_kptr(p_init_msg) || !is_kptr(p_app_msg) || !is_kptr(p_chip_tx)) {
            rc = -22; goto out;
        }
        uint8_t dpd_band = (uint8_t)parse_dec(p_arg0); /* 0=5G Sx[0] (0xe0002c10), 1=5G Sx[1] (0xe0002400) */
        uint8_t *buf = (uint8_t *)vmalloc(4096U);
        uint8_t *pkt = (uint8_t *)vmalloc(1040U);
        if (!buf || !pkt) {
            if (buf) vfree(buf);
            if (pkt) vfree(pkt);
            rc = -12; goto out;
        }
        uint32_t in_len = 0;
        rc = read_tmp_file(in_file, buf, 4096U, &in_len);
        if (rc == 0 && in_len >= 2048U) {
            int32_t r0 = 0, r1 = 0;
            uint32_t got0 = 0, got1 = 0;
            uint8_t rsp[32];
            for (uint8_t idx = 0; idx < 2U; idx++) {
                memset(pkt, 0, 1040U);
                pkt[0] = 0;        /* dir */
                pkt[1] = 1;        /* valid */
                pkt[6] = 0;        /* action */
                pkt[7] = idx;      /* idx: 0=first 1024 B, 1=second 1024 B of 4x452 B block */
                pkt[8] = dpd_band; /* 0=5G Sx[0] (0xe0002c10), 1=5G Sx[1] (0xe0002400) */
                uint32_t clen = 1024U;
                memcpy(pkt + 12U, &clen, 4U);
                memcpy(pkt + 16U, buf + (uint32_t)idx * 1024U, 1024U);
                int32_t r = send_raw_extcmd(
                    pAd,
                    (fn_alloc_msg_t)(uintptr_t)p_alloc_msg,
                    (fn_init_msg_t)(uintptr_t)p_init_msg,
                    (fn_append_msg_t)(uintptr_t)p_app_msg,
                    (fn_chip_tx_t)(uintptr_t)p_chip_tx,
                    0xac, 0x0f, 0, 5000,
                    pkt, 1040U,
                    rsp, sizeof(rsp), (idx == 0) ? &got0 : &got1
                );
                if (idx == 0) r0 = r; else r1 = r;
            }
            printk("[nx_precal_bridge] NX_BRIDGE_UPLOAD_DPD band=%u bytes=%u r0=%d r1=%d\n",
                   dpd_band, in_len, r0, r1);
        } else {
            printk("[nx_precal_bridge] ERR: upload_dpd rc=%d in_len=%u\n", rc, in_len);
            if (rc == 0) rc = -22;
        }
        vfree(pkt);
        vfree(buf);
    } else if (strcmp(c, "set_e2p62") == 0) {
        uint8_t *e2p = *(uint8_t * const *)((const uint8_t *)pAd + (0x1e0U << 12) + 0x23d8U);
        if (is_kptr((uint64_t)(uintptr_t)e2p)) {
            uint8_t oldv = e2p[0x62];
            uint8_t newv = (uint8_t)parse_hex(p_arg0);
            e2p[0x62] = newv;
            printk("[nx_precal_bridge] NX_BRIDGE_E2P62 0x%02x -> 0x%02x (RAM only)\n", oldv, e2p[0x62]);
        }
    } else {
        printk("[nx_precal_bridge] unknown cmd '%s'\n", c);
        rc = -22;
    }

out:
    put_dev(dev);
    return rc;
}

void cleanup_module(void) {
    printk("[nx_precal_bridge] NX_BRIDGE_UNLOADED\n");
}
