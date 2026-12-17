# device_nubia_pq83p02

努比亚 Pad Pro（NT01 / pq83p02，SM8650-P / pineapple，Android 15，GKI 6.1.145）的 TWRP 设备树，
GitHub Actions 云编译，产物 `recovery-pq83p02.img`（另有 boot / vendor_boot）。

## 两个已知坑（已修）

### 1. 花屏：单 plane 跨双 mixer 只扫出顶部约 148 行

这块屏是 1800×2880、双 DSI + 双 layer mixer（内核 dmesg：`lm: 2 comp_enc: 2`）+ DSC。
原厂 recovery 在同一内核上的配置是：同一 CRTC 挂**两块 plane**（各 900 宽，左 `src_x=0`、
右 `src_x=900`，`plane_mask=3`，fb 格式 `XB24`）。

TWRP 自带的 minui legacy 路径只调 `drmModeSetCrtc`、从不显式下发 plane，硬件把一块 1800 宽的
SSPP 跨两个 mixer 使用时只输出头部约 148 行，其余区域是开机 logo 的残留显存 —— 就是满屏浅灰
竖条纹。主题、分辨率、位图都改不动它。

修法：`patches/graphics_drm.cpp` 覆盖 `bootable/recovery/minuitwrp/graphics_drm.cpp`，CRTC 配好后
显式下发左右两块 plane（实机真值 plane 91 / 126），每帧同时重绑。
`TARGET_RECOVERY_PIXEL_FORMAT` 必须保持 `RGBX_8888`（映射成 `DRM_FORMAT_XBGR8888`，即 `XB24`）。

### 2. adb 连不上：configfs 没打开 + adbd 变体塞错

- TWRP 的 `bootable/recovery/etc/init.rc` 在 early-init 把 `sys.usb.configfs` 置 0，走 legacy
  `/sys/class/android_usb`。GKI 6.1 内核没有这个通路，gadget 建不起来，adbd 拿不到 UDC，
  电脑侧完全枚举不到设备。
  修法：`recovery/root/init.recovery.qcom.rc` 置 `sys.usb.configfs=1`、
  `sys.usb.controller=a600000.dwc3`（来自 `vendor_dtb` 的 `dwc3@a600000`）。
- `bootable/recovery/Android.mk` 无条件定义 `TW_USE_NEW_MINADBD`，进程内 adb 被编译掉，adb 只能
  来自 init 的 `service adbd /system/bin/adbd`；ramdisk 里没有这个文件就永远没有 adb。CI 里必须从
  `recovery/root/system/bin/adbd`（recovery 变体）取，不能用 `system/bin/adbd`（依赖 system 分区的
  libssl/libcrypto，exec 直接失败）。

## 刷入后怎么验证

```bash
adb devices                          # 应出现 recovery 设备
adb shell getprop sys.usb.configfs   # 1
adb shell ls /sys/class/udc          # a600000.dwc3
```

屏幕应整屏铺满 TWRP 界面（1800×2880），不再是顶部一条 + 灰条纹。
