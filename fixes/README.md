# pq83p02 自建 TWRP：实机修复集（adb3 → adb13）

本目录记录并复现从 CI 产物（`workflow run 50303316858`，`twrp-14.1` success）到实机可用的
**自建 TWRP 3.7.1_14-87** 的全部后处理修复。所有修复均在「CI 产出的 ramdisk + PBRP 的 boot header /
vbmeta / AVB footer 外壳」上重打包（100 MiB，AVB signed），不依赖移植版 PBRP 本体。

最终可用版本：**adb13**，备份见本仓库 Release `twrp-adb13`。

## 修复清单

| 版本 | 问题 | 修复方案 | 代码 |
|---|---|---|---|
| adb3/4 | 触摸不工作、adb 起不来 | `init.recovery.usb.rc` 固定 `sys.usb.controller=a600000.dwc3`、configfs=1；`prop.default` 加 `ro.adb.secure=0`；补 `system/etc/ld.config.txt`、`passwd`、`group`、`ueventd.rc`；把 `novatek_ts_fw.bin`（245760B）同时放到 `system/etc/firmware/` 与 `vendor/firmware/` 并修正 cpio 父目录顺序 | `tools/gen_adb3.py`、`tools/gen_adb4.py` |
| adb5 | 自动熄屏 | `.twrps`（根目录 `/.twrps`，TWRP 在 settings path 未初始化时读相对路径）写入 `tw_screen_timeout_secs=0`、`tw_no_screen_timeout=1`、`tw_brightness=512` | `tools/gen_adb5.py` |
| adb6 | 冷启动触摸丢失（`/dev/input` mtime 同秒竞态，`ev_init` 只开到 event0..6） | `init.recovery.usb.rc` 定义 `service twrp_input_fix`（`on boot` 启动），`/twrp_input_fix.sh` 在开机 8s/14s 两次 `toybox touch /dev/input`，使 TWRP 重扫输入设备 | `tools/gen_adb6.py` |
| adb8 | 冷启动仍无触摸：init 拒绝启动服务，dmesg `has incorrect label or no domain transition from u:r:init:s0` | 给 `twrp_input_fix` 加 `seclabel u:r:recovery:s0`（恢复模式 init 强制要求 seclabel） | `tools/gen_adb8.py` |
| adb7 | 官方主题字体小/缩放怪/无中文 | 注入竖屏主题 `twres/ui.xml`（portrait_hdpi）、`portrait.xml`、57 张图片、`zh_CN.xml`、`DroidSansFallback.ttf`；`.twrps` 加 `tw_language=zh_CN` | `tools/gen_adb7.py`、`theme_portrait/` |
| adb9/9b | ① CPU 0.0°C ② 时间 1970 ③ 无电量显示 | 见下节 | `tools/gen_adb9.py`、`scripts/`、`health/` |
| adb10/11c | 电量动态刷新 + ADC 校准 | health 服务重启刷新；QBG ADC +476mV；新 SOC 曲线 | `tools/gen_adb10.py`、`tools/gen_adb11c.py` |
| adb13 | TWRP「重启系统」仍回到 TWRP（无法进 Android 桌面） | 根因：`misc` 分区 offset 0 残留 BCB `boot-recovery`，但 `twrp.fstab` 缺少 `/misc` 条目，TWRP 启动/重启时日志报 `failed to find /misc partition`，无法清 BCB，ABL 看到 BCB 又进 recovery。在 fstab 加 `/dev/block/by-name/misc /misc emmc defaults defaults` 后，TWRP 启动自动清前 2048B BCB（offset 32768 的 ZTE 私有 15B 保留），重启正常进入 Android 15 | `twrp.fstab`、`tools/gen_adb13.py` |
| adb12 | 分区挂载大量红字：mapper/system_ext 等 No such file、by-name/metadata/userdata Block device required、无法挂载存储、找不到 /system_root | 修正 `twrp.fstab` 列顺序（fs_mgr `<src> <mnt_point>`），logical+slotselect 解析到 `/dev/block/mapper/*_a`；`/system_root` 作为 system 挂载点；init early-init 补 `/dev/block/bootdevice/by-name -> /dev/block/by-name` 软链，让 vendor fstab 的 `/dev/block/bootdevice/by-name/userdata` 可挂载；数据分区 f2fs 正常挂载 | `twrp.fstab`、`recovery/root/init.recovery.qcom.rc`、`tools/gen_adb12.py` |

## adb9b 三项修复细节

1. **CPU 温度**：`recovery` 硬编码读 `/sys/class/thermal/thermal_zone0/temp`，本机 zone0=`socd` 恒 0。
   开机钩子扫描 `thermal_zone*/type` 找 `cpuss-0`（或含 cpu/cpuss 的 zone），
   `toybox mount --bind $zone/temp /sys/class/thermal/thermal_zone0/temp`，实测 26–30°C 实时刷新。
2. **时间**：RTC（rtc-pm8xxx）起始计数约 19xxxx 秒（1970-01-03），`hwclock -w` ENODEV 不可写；
   但 RTC 跨重启连续走时。方案：开机钩子动态查找 metadata 分区（遍历 `/sys/class/block/sd*/uevent`
   匹配 `PARTNAME=metadata`——UFS LUN 枚举顺序会变，出现过 `sda10`/`sdb10`，不能写死）→
   `mount -t f2fs -o rw $dev /metadata` → 若 RTC < 1704067200 且存在 `/metadata/twrp_time_offset`，
   则 `toybox date -u -s @$((RTC+OFF))`。后台每 10s 若检测到系统时间已有效而 RTC 仍为 1970，
   把 `NOW-RTC` 写回该文件持久化（11 字节，仅写 metadata 分区）。`.twrps` 追加
   `tw_time_zone=CST-8`、`tw_time_zone_guisel=CST-8;CST,M3.2.0,M11.1.0`、`tw_time_zone_guioffset=0`、
   `tw_time_zone_guidst=0`、`tw_military_time=1`（24 小时制）。首次无 offset 时需 adb 设一次时间。
3. **电量**：TWRP `GetBatteryInfo()` 走 AIDL `android.hardware.health.IHealth/default`（先
   `AServiceManager_isDeclared`，再 HIDL）。原 ramdisk 缺 `system/bin/bootstrap/linker64` → servicemanager
   无法 exec；补上后放入原厂 recovery 的 `android.hardware.health-service.qti_recovery`（AIDL V2）+
   VINTF 清单（`system/etc/vintf/manifest.xml` 与 `manifest/android.hardware.health-service.qti.xml`）+
   原厂 `android.hardware.health-V2-ndk.so`（私有目录 `system/etc/healthlib64/`，通过
   `/twrp_health.sh` 设 `LD_LIBRARY_PATH` 后 exec，避免覆盖 TWRP 自带 lib64）。本机无 battery
   power_supply 节点（只有 `policy`，ADSP/充电驱动未注册电池），钩子读 `vbat` thermal zone（mV），
   按分段曲线 3400mV→0% … 4400mV→100% 估算容量，在 `/tmp/fake_ps/battery/` 建
   `type=Battery,present=1,status=Discharging,capacity,voltage_now(µV),temp=300` 并
   `bind mount /tmp/fake_ps /sys/class/power_supply`，每 10s 刷新。
   局限：电量为电压估算近似值，非库仑计真值；状态固定放电，无充电 `+`。

## 构建方法

```bash
# 依赖：python3 + lz4（pip install lz4），以及 CI run 50303316858 twrp-14.1 的原始 ramdisk.cpio
# 以及解包 PBRP/自制 v7 得到的 ramdisk_v7.cpio、recovery_twrp_14.1_v7.img（仅取前 4096B boot header）
export PQ_BASE=/path/to/workspace/          # 目录下放 out/build/ramdisk_v7.cpio、out/theme_portrait、out/pbrp_parts/novatek_ts_fw.bin、out/adb9_src/*
python3 fixes/tools/gen_adb9.py             # -> out/build/recovery_twrp_adb9b.img (100 MiB, AVB signed)
```

`gen_adb9.py` 默认 `BASE=/home/user/Doubao/chats/38460817345988098/`（原工作机路径），可用环境变量
`PQ_BASE` 覆盖。签名使用测试密钥 `keys/avb4096.pem`（仅用于本机测试 AVB footer，非生产密钥）。

## 刷机 / 兜底

```powershell
adb reboot bootloader
fastboot flash recovery_a D:\pq_flash\recovery_twrp_adb9b.img
fastboot flash misc D:\pq_flash\misc_bootrecovery.img
fastboot set_active a
fastboot reboot        # 因 misc BCB=boot-recovery，重启直接进 recovery
```

失败兜底：`fastboot set_active a; fastboot reboot`，刷回已验证 PBRP `recovery_touch_avb.img` 到 `recovery_a`。
**严禁触碰** modemst1/modemst2/fsg/fsc/ztecfg/persist 分区。

## 实机验证（adb9b，serial PDNT010000001690）

- adb 在线；`/tmp/recovery.log` 两次 `I:Reloading input devices`；中文竖屏。
- `thermal_zone0/temp` 26400–29900 实时；`battery/capacity=15`、`voltage_now=3637000`、`status=Discharging`。
- dmesg：`android.hardware.health-service.qti_recovery: default: Hal init done`、
  `healthd: battery l=15 v=3637 t=30.0 h=1 st=3 chg=`；servicemanager 每秒
  `Found android.hardware.health.IHealth/default in framework VINTF manifest`。
- 冷启动后系统时间 2026-12-19 12:53 UTC（北京时间 20:53 CST，24 小时制），`/metadata/twrp_time_offset=1797487954`。

## 目录

- `tools/`：各版本重打包脚本（`gen_adb3..9.py`）、PBRP rc 覆盖（`pbrp_rc/`）、`avbtool.py` 等。
- `theme_portrait/`：竖屏中文主题素材（ui.xml / portrait.xml / images / languages / fonts）。
- `health/`：原厂 recovery 的 health HAL 服务与 `android.hardware.health-V2-ndk.so`。
- `firmware/novatek_ts_fw.bin`：Novatek 触摸固件（245760B）。
- `scripts/`：从 `gen_adb9.py` 抽出的开机钩子 `/twrp_input_fix.sh` 与 `/twrp_health.sh`。
- `docs/`：历史构建结论与早期补丁。
- `keys/avb4096.pem`：本地测试签名密钥。
## adb10：电池动态刷新 + 充电状态（2026-12-19）

- health HAL 启动时只采样一次 `power_supply` 并缓存；实验改 fake battery 为 42/Charging 后等待 666s dmesg 无新行，
  而 `toolbox setprop ctl.stop twrp_health; sleep 1; ctl.start twrp_health` 会立即重采样（dmesg 出现
  `healthd: battery l=42 v=4100 t=30.0 h=1 st=2 chg=`），且 TWRP 每秒重新查询不受影响。
- `/twrp_input_fix.sh` 改为：电压读 IIO PM8550B QBG `in_voltage_pm8550b_vbat_sns_qbg_input`（µV，thermal vbat 回退），
  充电状态按 `in_current_pm8550b_iin_fb_input` ≥ 100 mA 判 Charging（接电脑实测 448–451 mA）；
  后台每 10s 更新 fake battery，容量/状态变化且距上次重启 ≥30s 时重启 `twrp_health` 服务刷新。
- 实机：`healthd: battery l=13 v=3617 t=30.0 h=1 st=2 chg=`；fake battery 13 / Charging / 3617709 µV；
  时间、CPU 温度、adb 均正常。镜像 md5 `26869af72c0940a1db6a47560c892536`，重打包脚本 `tools/gen_adb10.py`。
- 局限：百分比仍为电压分段曲线估算（非库仑计）；充电状态基于输入电流阈值。

## adb11c：电量校准（2026-12-19）

- 对照 Android NebulaAIOS（临时 `misc_clearbcb.img` 启动）的真实 fuel gauge：capacity 77→79%、`voltage_now/voltage_ocv` 4.169→4.210V、充电 0.85–0.88A、`charge_full=8862mAh`、`charge_full_design=10100mAh`、`voltage_max=4.45V`；同时读 PM8550B QBG `in_voltage_pm8550b_vbat_sns_qbg_input` 为 3.692–3.732V，29 点采样差值均值 476.2mV（±5mV）。recovery 低电流 raw ADC 3.617–3.665V 加 476mV 即 4.09–4.14V。
- adb11c 修复：`V_batt = avg(3 次×间隔 1s 的 vbat_sns_qbg) + 476000µV`；重定 OCV→SOC 表：`3400:0 3500:5 3600:12 3700:22 3800:35 3900:50 4000:65 4090:76 4140:79 4200:83 4300:90 4400:96 4450:100`（四舍五入）；容量变化需连续 2 轮确认且距上次重启 ≥2 轮才重启 health 服务，抑制 ADC 噪声抖动。
- 验证：系统 79% 时 TWRP `healthd: battery l=78 v=4119 t=30.0 h=1 st=2 chg=`、fake battery 78/Charging/4120570µV，误差 1%；时间/CPU 温度/adb 正常。镜像 md5 `e3d30c9b1133482aba4eed04b094e8f9`，脚本 `tools/gen_adb11c.py`。
- 说明：ADC 瞬时噪声 ±10–25mV（约 ±1%），百分比仍为电压法估算；校准过程未触碰受保护分区，`misc` 已恢复 `misc_bootrecovery.img`。


## adb12：修复分区挂载 / ADB Sideload 页大量红字（2026-12-19）

- 现象：进入 ADB Sideload 页红字刷屏：`挂载 "/dev/block/mapper/system_ext" 失败 (No such file or directory)`（vendor/product/odm 同），
  `挂载 "/dev/block/by-name/metadata|userdata" 失败 (Block device required)`，`/metadata` 失败，`无法挂载存储`，`找不到分区路径 "/system_root"`。
- 根因 1：设备树 `twrp.fstab` 前两列写反了。TWRP/fs_mgr 要 `<src> <mnt_point> <type> <mnt_flags> <fs_mgr_flags>`，
  原文件写成 `<mount_point> <src>`，TWRP 把 `/dev/block/by-name/metadata`、`userdata` 当成 mount point 建了目录，
  反而遮住了 ueventd 的 by-name 软链；并把动态分区名当成设备名。真实逻辑分区已映射为 `/dev/block/mapper/system_a` 等（带 `_a` 后缀），
  必须 `slotselect,logical` 才会解析。system 是 EROFS，挂载点应为 `/system_root`。
- 根因 2：TWRP 还会读 vendor ramdisk `/first_stage_ramdisk/fstab.qcom` 生成 `/etc/additional.fstab`，其中 userdata 路径是
  `/dev/block/bootdevice/by-name/userdata`；本机 recovery 无 `/dev/block/bootdevice` 软链，导致 `/data` 挂载 `Invalid argument`。
  在 `init.recovery.qcom.rc` 的 `on early-init` 先 `mkdir /dev/block`（init 的 mkdir 不递归），再建
  `/dev/block/bootdevice/by-name -> /dev/block/by-name` 软链即可（不触碰任何分区内容）。
- 实机验证（先 `/system_root -> /dev/block/dm-2` EROFS 785MB，再 /data、/metadata）：
  - `/dev/block/by-name/metadata -> sda10`、`userdata -> sda12`，`/dev/block/bootdevice/by-name` 软链存在；
  - `/data`（/dev/block/sda12 f2fs，227GB）挂载成功，`/sdcard` 可列出 DCIM/Download 等目录，MTP 添加 Internal Storage；
  - `/metadata`（/dev/block/sda10 f2fs）挂载成功；`/system_root` 识别为 dm-2（785MB 已用）；recovery.log 无挂载失败；
  - 电量 77% / Charging、CPU 31.1°C、时间 2026-12-19 22:12 CST（偏移文件仍有效）、触摸固件 `nvt_update_firmware success` 正常。
- 镜像：`recovery_twrp_adb12.img`，md5 `eb618d81871921f128b4e59101f41703`，sha256 见 `sha256sums-adb12.txt`；脚本 `tools/gen_adb12.py`。
- 注：改动仅涉及 ramdisk fstab/init rc，未触碰 modemst1/modemst2/fsg/fsc/ztecfg/persist 等分区。

## adb13：修复「重启系统」仍回到 TWRP（清 BCB）

- 现象：TWRP 中点击「重启系统」后没有进入 Android 桌面，仍回到 TWRP。
- 根因：`/dev/block/by-name/misc`（sda3，2MB）offset 0 残留 `boot-recovery\0...`（BCB）；`twrp.fstab` 没有 `/misc` 条目，
  TWRP 日志 `I:failed to find /misc partition`，不能清除 BCB。重启后 ABL 读到 BCB 又选择 recovery，形成循环。
- 修复：4 个 fstab 副本（`etc/twrp.fstab`、`etc/recovery.fstab`、`system/etc/recovery.fstab`、`twrp.fstab`）增加
  `/dev/block/by-name/misc /misc emmc defaults defaults`。其余 adb12/11c 修复不变。
- 实机验证（PDNT010000001690，adb13 刷入 recovery_a，slot a）：
  - TWRP 日志出现 `I:Processing '/misc'`、`/misc | /dev/block/sda3 | Size: 2MB`，`failed to find /misc partition` 消失；
  - `/misc` 前 2048B 已清零，offset 32768 私有 15B（`02 b0 0a 74 56 ...`）保持原样；
  - 从 TWRP 重启后成功进入 Android 15：`adb devices` 变为 `device product:CN_PQ83P02`，`sys.boot_completed=1`，前台 `com.android.launcher/.Launcher`。
- 镜像：`recovery_twrp_adb13.img`，md5 `1b6da93c32cf3dc668547b2fb14d90b8`，sha256 见 `sha256sums-adb13.txt`；脚本 `tools/gen_adb13.py`。
- 注：仅改 ramdisk fstab，未触碰 modemst1/modemst2/fsg/fsc/ztecfg/persist 等分区。
