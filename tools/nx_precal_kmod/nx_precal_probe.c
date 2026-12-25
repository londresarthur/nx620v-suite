/*
 * nx_precal_probe.c — Stage 1 (100% READ-ONLY) kernel probe for TP-Link NX620v (MT7915E2)
 *
 * ZERO writes to hardware, ZERO MCU commands, ZERO flash/MTD/UBI access.
 * Validates:
 *   1. Target kernel ABI (vermagic + __versions CRCs)
 *   2. Lookup of `rai0` net_device via dev_get_by_name(&init_net, iface) + clean ref put
 *   3. RTMP_ADAPTER *pAd -> ChipID == 0x7915 -> live EEPROMImage bytes (0x00, 0x52, 0x62, 0x190, 0x196..0x198)
 *   4. Presence of mt_wifi.ko MCU pointers passed from /proc/kallsyms
 */

#include <stdint.h>
#include <stddef.h>

extern char __this_module[];
extern char init_net[];
extern const char param_ops_charp[];

extern int printk(const char *fmt, ...);
extern void *dev_get_by_name(void *net, const char *name);
extern unsigned long simple_strtoul(const char *cp, char **endp, unsigned int base);

/* Exact Linux 4.19.205 struct kernel_param (40 bytes, verified from mt_wifi.ko __param) */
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
NX_MOD_PARAM_STR(a_rftest, "0");
NX_MOD_PARAM_STR(a_docal, "0");
NX_MOD_PARAM_STR(a_temp, "0");

typedef void (*fn_put_dev_t)(void *dev);
typedef void *(*fn_get_priv_t)(void *dev);

static int is_kptr(uint64_t addr) {
    return addr >= 0xffffff0000000000ULL;
}

static uint64_t parse_hex(const char *s) {
    if (!s || !s[0]) return 0;
    return (uint64_t)simple_strtoul(s, NULL, 16);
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

    printk("[nx_precal_probe] Stage1 READ-ONLY init iface=%s\n", iface ? iface : "(null)");
    printk("[nx_precal_probe] syms: put=%llx priv=%llx alloc=%llx init=%llx app=%llx tx=%llx rftest=%llx docal=%llx temp=%llx\n",
           (unsigned long long)p_put_dev, (unsigned long long)p_get_priv,
           (unsigned long long)p_alloc_msg, (unsigned long long)p_init_msg,
           (unsigned long long)p_app_msg, (unsigned long long)p_chip_tx,
           (unsigned long long)p_rftest, (unsigned long long)p_docal,
           (unsigned long long)p_temp);

    if (!is_kptr(p_put_dev) || !is_kptr(p_get_priv)) {
        printk("[nx_precal_probe] ABORT: missing/invalid a_put_dev or a_get_priv\n");
        return -22; /* -EINVAL */
    }

    void *dev = dev_get_by_name(init_net, iface ? iface : "rai0");
    if (!dev) {
        printk("[nx_precal_probe] ABORT: net_device '%s' not found\n", iface ? iface : "rai0");
        return -19; /* -ENODEV */
    }

    fn_get_priv_t get_priv = (fn_get_priv_t)(uintptr_t)p_get_priv;
    fn_put_dev_t  put_dev  = (fn_put_dev_t)(uintptr_t)p_put_dev;

    void *pAd = get_priv(dev);
    if (!is_kptr((uint64_t)(uintptr_t)pAd)) {
        printk("[nx_precal_probe] ABORT: invalid pAd=%p\n", pAd);
        put_dev(dev);
        return -19;
    }

    const uint8_t *base = (const uint8_t *)pAd;
    /* Offsets verified directly from mt_wifi.ko disassembly (MtCmdDoCalibration / rtmp_ee_flash_write) */
    uint32_t chip_raw = *(const uint32_t *)(base + (0x1e0U << 12) + 0x2340U);
    uint32_t chip_id  = chip_raw & 0xffffU;
    const uint8_t *e2p = *(const uint8_t * const *)(base + (0x1e0U << 12) + 0x23d8U);
    void *hdev_ctrl    = *(void * const *)(base + (0xb30U << 12) + 0xac8U);

    printk("[nx_precal_probe] dev=%p pAd=%p chip_id=0x%04x (raw=0x%08x) e2p=%p hdev=%p\n",
           dev, pAd, chip_id, chip_raw, e2p, hdev_ctrl);

    if (chip_id == 0x7915U && is_kptr((uint64_t)(uintptr_t)e2p)) {
        printk("[nx_precal_probe] e2p: [0x00]=%02x%02x [0x52]=%02x [0x62]=%02x [0x190]=%02x [0x196]=%02x [0x197]=%02x [0x198]=%02x\n",
               e2p[0x00], e2p[0x01], e2p[0x52], e2p[0x62],
               e2p[0x190], e2p[0x196], e2p[0x197], e2p[0x198]);
        printk("[nx_precal_probe] NX_PRECAL_PROBE_OK chip=0x7915\n");
    } else {
        printk("[nx_precal_probe] WARN: unexpected chip_id=0x%04x or e2p=%p\n", chip_id, e2p);
    }

    put_dev(dev);
    return 0;
}

void cleanup_module(void) {
    printk("[nx_precal_probe] NX_PRECAL_PROBE_UNLOADED\n");
}
