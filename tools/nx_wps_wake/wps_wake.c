/*
 * wps_wake.c - Minimal out-of-tree Linux 4.19.205 aarch64 module
 * Enables hardware wakeup on WPS_KEY (IRQ 134 / mt-eint 7 / gpio-19) in RAM only.
 */

extern int irq_set_irq_wake(unsigned int irq, unsigned int on);
extern int printk(const char *fmt, ...);

static unsigned int wps_irq = 134;

int __attribute__((section(".init.text"), used)) init_module(void) {
    int ret = irq_set_irq_wake(wps_irq, 1);
    printk("\001" "6wps_wake: enable_irq_wake(%u) = %d\n", wps_irq, ret);
    return ret;
}

void __attribute__((section(".exit.text"), used)) cleanup_module(void) {
    int ret = irq_set_irq_wake(wps_irq, 0);
    printk("\001" "6wps_wake: disable_irq_wake(%u) = %d\n", wps_irq, ret);
}

struct nx_module_layout {
    unsigned char pad0[0x18];
    char name[56];
    unsigned char pad1[0x170 - 0x18 - 56];
    int (*init)(void);
    unsigned char pad2[0x318 - 0x170 - 8];
    void (*exit)(void);
    unsigned char pad3[0x380 - 0x318 - 8];
};

__attribute__((section(".gnu.linkonce.this_module"), aligned(64), used))
struct nx_module_layout __this_module = {
    .name = "wps_wake",
    .init = init_module,
    .exit = cleanup_module,
};

struct modversion_info {
    unsigned long crc;
    char name[56];
};

__attribute__((section("__versions"), aligned(8), used))
static const struct modversion_info ____versions[] = {
    { 0x37269833UL, "module_layout" },
    { 0xce2840e7UL, "irq_set_irq_wake" },
    { 0x7c32d0f0UL, "printk" },
};

__attribute__((section(".modinfo"), aligned(1), used))
static const char __modinfo_license[] = "license=GPL v2";
__attribute__((section(".modinfo"), aligned(1), used))
static const char __modinfo_desc[] = "description=Enable S3 wakeup on WPS_KEY IRQ";
__attribute__((section(".modinfo"), aligned(1), used))
static const char __modinfo_depends[] = "depends=";
__attribute__((section(".modinfo"), aligned(1), used))
static const char __modinfo_name[] = "name=wps_wake";
__attribute__((section(".modinfo"), aligned(1), used))
static const char __modinfo_vermagic[] = "vermagic=4.19.205 SMP mod_unload modversions aarch64";
