# nx_wps_wake (`wps_wake.ko`)

Minimal out-of-tree Linux `4.19.205 aarch64` kernel module that calls `irq_set_irq_wake(134, 1)` on load (arming the physical `WPS_KEY` / `mt-eint 7` / `gpio-19` button as an S3 wakeup source) and `irq_set_irq_wake(134, 0)` on unload.

Loaded exclusively from `/tmp/wps_wake.ko` in RAM by `nx-router` — never touches system partitions.

## Build (Android NDK LLVM)

```sh
clang --target=aarch64-linux-gnu -mcmodel=small -ffreestanding -fno-stack-protector -O2 -c wps_wake.c -o wps_wake.o
ld.lld -r -T module.lds wps_wake.o -o ../../nx-router/assets/bin/wps_wake.ko
```
