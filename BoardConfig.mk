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
# 内核（GKI / vendor_boot 机型）
# ---------------------------------------------------------------
BOARD_KERNEL_CMDLINE := console=ttyMSM0,115200n8 androidboot.hardware=qcom
BOARD_KERNEL_PAGESIZE := 4096
BOARD_BOOT_HEADER_VERSION := 4
BOARD_KERNEL_IMAGE_NAME := Image.gz
TARGET_PREBUILT_KERNEL := $(DEVICE_PATH)/Image.gz
BOARD_MKBOOTIMG_ARGS := --header_version $(BOARD_BOOT_HEADER_VERSION)
# A13+ GKI 机型：recovery 资源放进 vendor_boot
# 实机有独立 recovery_a/recovery_b（各 0x6400000=100MB），TWRP 必须打进 recovery 分区，
# 不能塞进 vendor_boot 第一段（会把 first-stage init/内核模块顶掉，导致无法开机、
# fastbootd 也起不来）。以下三项对应真机真实布局。
BOARD_MOVE_RECOVERY_RESOURCES_TO_VENDOR_BOOT := false
BOARD_USES_RECOVERY_AS_BOOT := false

# ---------------------------------------------------------------
# 分区尺寸
# ---------------------------------------------------------------
BOARD_FLASH_BLOCK_SIZE := 131072
BOARD_BOOTIMAGE_PARTITION_SIZE := 100663296
BOARD_RECOVERYIMAGE_PARTITION_SIZE := 104857600

# ---------------------------------------------------------------
# A/B + 动态分区
# 修复：原文件 vbmeta_system 后缺少续行反斜杠，
# 导致 "vendor_boot \" 变成独立非法行，编译直接报 missing separator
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

# metadata 分区声明：不解密版也必须声明，否则 /data 挂载不稳、MTP 共享存储失败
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
TARGET_RECOVERY_PIXEL_FORMAT := "RGBX_8888"
TW_BRIGHTNESS_PATH := "/sys/class/backlight/panel0-backlight/brightness"
TW_MAX_BRIGHTNESS := 2047
TW_DEFAULT_BRIGHTNESS := 512
TW_CUSTOM_BATTERY_PATH := "/sys/class/power_supply/battery"

# ---------------------------------------------------------------
# fstab / 存储
# ---------------------------------------------------------------
TARGET_RECOVERY_FSTAB := $(DEVICE_PATH)/twrp.fstab
# 无独立 sdcard 分区，/sdcard 走 /data/media
RECOVERY_SDCARD_ON_DATA := true
BOARD_ROOT_EXTRA_SYMLINKS :=

# ---------------------------------------------------------------
# MTP（v87 修复项）
# 说明：TW_INCLUDE_MTP 在 TWRP 14.1 中不存在（旧版本设备树的写法）。
# MTP 由 libtwrpmtp-ffs 默认编入，只有显式设置 TW_EXCLUDE_MTP := true 才会被关闭。
# 这里绝不能出现 TW_EXCLUDE_MTP，并显式指定 MTP 设备节点。
# ---------------------------------------------------------------
TW_MTP_DEVICE := "/dev/mtp"

# ---------------------------------------------------------------
# 其它
# ---------------------------------------------------------------
TARGET_OTA_ASSERT_DEVICE := pq83p02
TW_DEVICE_VERSION := 87
TW_EXCLUDE_TWRPAPP := true
TW_INCLUDE_REPACKTOOLS := true
TW_USE_NEW_MINADBD := true
