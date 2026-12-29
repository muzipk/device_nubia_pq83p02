DEVICE_PATH := device/nubia/pq83p02

# ---------------------------------------------------------------
# 架构 / 平台
# ---------------------------------------------------------------
TARGET_ARCH := arm64
TARGET_ARCH_VARIANT := armv8-a
TARGET_CPU_ABI := arm64-v8a
TARGET_CPU_VARIANT := kryo
TARGET_BOARD_PLATFORM := pineapple
TARGET_BOOTLOADER_BOARD_NAME := pineapple
TARGET_NO_BOOTLOADER := true

# ---------------------------------------------------------------
# 内核（GKI / vendor_boot 机型�?
# ---------------------------------------------------------------
BOARD_KERNEL_CMDLINE := console=ttyMSM0,115200n8 androidboot.hardware=qcom
BOARD_KERNEL_PAGESIZE := 4096
BOARD_BOOT_HEADER_VERSION := 4
BOARD_KERNEL_IMAGE_NAME := Image.gz
TARGET_PREBUILT_KERNEL := $(DEVICE_PATH)/Image.gz
BOARD_MKBOOTIMG_ARGS := --header_version $(BOARD_BOOT_HEADER_VERSION)
# A13+ GKI 默认把 recovery 资源拆到 vendor_boot，会让 recovery.img 里的 ramdisk 残缺；
# 本机 vendor_boot 是厂商定制版（替换即黑屏），所以必须自带完整 ramdisk。
# BOARD_MOVE_RECOVERY_RESOURCES_TO_VENDOR_BOOT := true

# ---------------------------------------------------------------
# 分区尺寸
# ---------------------------------------------------------------
BOARD_FLASH_BLOCK_SIZE := 131072
BOARD_BOOTIMAGE_PARTITION_SIZE := 100663296
BOARD_RECOVERYIMAGE_PARTITION_SIZE := 100663296

# ---------------------------------------------------------------
# A/B + 动态分�?
# 修复：原文件 vbmeta_system 后缺少续行反斜杠�?
# 导致 "vendor_boot \" 变成独立非法行，编译直接�?missing separator
# ---------------------------------------------------------------
AB_OTA_UPDATER := true
AB_OTA_PARTITIONS += \
    boot \
    dtbo \
    system \
    system_ext \
    product \
    vendor \
    vendor_dlkm \
    vbmeta \
    vbmeta_system \
    vendor_boot

# metadata 分区声明：不解密版也必须声明，否�?/data 挂载不稳、MTP 共享存储失败
BOARD_USES_METADATA_PARTITION := true

# ---------------------------------------------------------------
# 文件系统
# ---------------------------------------------------------------
TARGET_USERIMAGES_USE_EXT4 := true
TARGET_USERIMAGES_USE_F2FS := true
TARGET_USES_MKE2FS := true

# ---------------------------------------------------------------
# TWRP 界面
# ---------------------------------------------------------------
TW_THEME := landscape_hdpi
TARGET_SCREEN_WIDTH := 1800
TARGET_SCREEN_HEIGHT := 2880
# 必须保持 RGBX（不带 alpha）：Soong 会把它映射成
# -DRECOVERY_RGBX → drmModeAddFB2 的 DRM_FORMAT_XBGR8888（即 XB24），
# 与原厂 recovery 完全一致。改成 RGBA/ABGR 会带 alpha，这块面板会花屏。
TARGET_RECOVERY_PIXEL_FORMAT := "RGBX_8888"
TW_BRIGHTNESS_PATH := "/sys/class/backlight/panel0-backlight/brightness"
TW_MAX_BRIGHTNESS := 2047
TW_DEFAULT_BRIGHTNESS := 512
TW_CUSTOM_BATTERY_PATH := "/sys/class/power_supply/battery"

# ---------------------------------------------------------------
# fstab / 存储
# ---------------------------------------------------------------
TARGET_RECOVERY_FSTAB := $(DEVICE_PATH)/twrp.fstab
# 无独�?sdcard 分区�?sdcard �?/data/media
RECOVERY_SDCARD_ON_DATA := true
BOARD_ROOT_EXTRA_SYMLINKS :=

# ---------------------------------------------------------------

# ---------------------------------------------------------------
# adb17 / v88: FBE + metadata encryption decryption
# ---------------------------------------------------------------
TW_INCLUDE_CRYPTO := true
TW_INCLUDE_CRYPTO_FBE := true
TW_INCLUDE_FBE_METADATA_DECRYPT := true
TW_USE_FSCRYPT_POLICY := 2

# MTP（v87 修复项）
# 说明：TW_INCLUDE_MTP �?TWRP 14.1 中不存在（旧版本设备树的写法）�?
# MTP �?libtwrpmtp-ffs 默认编入，只有显式设�?TW_EXCLUDE_MTP := true 才会被关闭�?
# 这里绝不能出�?TW_EXCLUDE_MTP，并显式指定 MTP 设备节点�?
# ---------------------------------------------------------------
TW_MTP_DEVICE := "/dev/mtp"

# ---------------------------------------------------------------
# 其它
# ---------------------------------------------------------------
TARGET_OTA_ASSERT_DEVICE := pq83p02
TW_DEVICE_VERSION := 98
TW_EXCLUDE_TWRPAPP := true
TW_INCLUDE_REPACKTOOLS := true
# 注意：这个开关对 twrp-14.1 是空操作。bootable/recovery/Android.mk 无条件
# LOCAL_CFLAGS += -DTW_USE_NEW_MINADBD，于是 twrp.cpp 里的进程内 adb_main 被 #ifdef 掉，
# adb 只能来自 init.rc 的 `service adbd /system/bin/adbd`：
# ramdisk 里没有这个可执行文件，就永远不会有 adb。
TW_USE_NEW_MINADBD := true

# v98: 启用 fastbootd 菜单入口，并编译 AOSP Android 14 匹配的 fastbootd
TW_INCLUDE_FASTBOOTD := true
