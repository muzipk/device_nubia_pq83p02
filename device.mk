$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit.mk)
# full_base.mk 已移除：recovery 镜像不需要整套系统 framework 包集，
# 它会触发 soong 解析全量 framework 桩库（裁剪树链不全时 from-text panic）。

PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/twrp.fstab:recovery/root/twrp.fstab \
    $(LOCAL_PATH)/recovery/root/init.recovery.qcom.rc:recovery/root/init.recovery.qcom.rc
# recovery ramdisk 必需：动态链接器与基本 shell/adb 服务程序
PRODUCT_PACKAGES += \
    linker \
    sh \
    toybox

# v98: TWRP fastbootd 及 mock HAL（TW_INCLUDE_FASTBOOTD）
PRODUCT_PACKAGES += \
    fastbootd \
    android.hardware.fastboot@1.0-impl-mock
