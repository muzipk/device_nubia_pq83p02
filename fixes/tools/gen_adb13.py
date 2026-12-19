import struct, os, hashlib, subprocess
import lz4.block

BASE = '/home/user/Doubao/chats/38460817345988098/'
D = BASE + 'out/build/'
SRC_CPIO = D + 'ramdisk_v7.cpio'
RC = BASE + 'tools/pbrp_rc/'
TMP_RAW = '/tmp/rec_adb13_raw.img'
OUT_IMG = D + 'recovery_twrp_adb13.img'

LD_CONFIG = b"""dir.recovery=/system/bin

[recovery]
namespace.default.isolated=false
namespace.default.search.paths=/system/${LIB}
namespace.default.permitted.paths=/system/${LIB}
"""
PASSWD = b"""root:x:0:0::/:/system/bin/sh
system:x:1000:1000::/:/system/bin/sh
shell:x:2000:2000::/:/system/bin/sh
"""
GROUP = b"""root:x:0:
system:x:1000:
shell:x:2000:
input:x:1004:
sdcard_rw:x:1015:
"""

def parse(d):
    off = 0; out = []
    while off < len(d):
        if d[off:off+6] not in (b'070701', b'070702'):
            raise SystemExit('bad magic %d' % off)
        f = [int(d[off+6+i*8:off+14+i*8], 16) for i in range(13)]
        fsize = f[6]; namesize = f[11]
        ns = off + 110
        name = d[ns:ns+namesize-1].decode('utf-8', 'replace')
        ds = (ns + namesize + 3) // 4 * 4
        out.append(dict(name=name, ino=f[0], mode=f[1], uid=f[2], gid=f[3], nlink=f[4],
                        mtime=f[5], devmaj=f[7], devmin=f[8], rdevmaj=f[9], rdevmin=f[10],
                        data=d[ds:ds+fsize]))
        if name == 'TRAILER!!!':
            break
        off = (ds + fsize + 3) // 4 * 4
    return out

def build(ents):
    buf = bytearray()
    for e in ents:
        nm = e['name'].encode() + b'\0'
        data = e['data']
        hdr = b'070701'
        for v in [e['ino'], e['mode'], e['uid'], e['gid'], e['nlink'], e['mtime'],
                  len(data), e['devmaj'], e['devmin'], e['rdevmaj'], e['rdevmin'],
                  len(nm), 0]:
            hdr += b'%08X' % (v & 0xFFFFFFFF)
        buf += hdr + nm
        while len(buf) % 4: buf += b'\0'
        buf += data
        while len(buf) % 4: buf += b'\0'
    return bytes(buf)

def lz4_legacy(raw, chunk=8388608):
    out = bytearray(struct.pack('<I', 0x184C2102))
    for i in range(0, len(raw), chunk):
        c = lz4.block.compress(raw[i:i+chunk], mode='high_compression', compression=12, store_size=False)
        out += struct.pack('<I', len(c)) + c
    out += struct.pack('<I', 0)
    return bytes(out)

ents = parse(open(SRC_CPIO, 'rb').read())
print('entries', len(ents))
names = {e['name']: e for e in ents}

usb = open(RC + 'init.recovery.usb.rc', 'rb').read().decode()
usb = usb.replace('${sys.usb.controller}', 'a600000.dwc3').replace('${ro.boot.usbcontroller}', 'a600000.dwc3')
usb = usb.replace('on early-fs\n    setprop sys.usb.configfs 0',
                  'on early-fs\n    setprop sys.usb.configfs 0\n    setprop sys.usb.controller a600000.dwc3')
names['init.recovery.usb.rc']['data'] = usb.encode()

p = names['prop.default']
txt = p['data'].decode('utf-8')
if 'ro.adb.secure' not in txt:
    txt = txt.replace('ro.debuggable=1', 'ro.debuggable=1\nro.adb.secure=0\nro.adb.secure.recovery=0\n', 1)
p['data'] = txt.encode('utf-8')

def put(name, data, mode=0o100644):
    if name in names:
        names[name]['data'] = data
    else:
        e = dict(name=name, ino=9100+len(ents), mode=mode, uid=0, gid=0, nlink=1, mtime=0,
                 devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=data)
        ents.insert(len(ents)-1, e)
        names[name] = e

put('system/etc/ld.config.txt', LD_CONFIG)
put('system/etc/passwd', PASSWD)
put('system/etc/group', GROUP)
put('system/etc/ueventd.rc', open(RC + 'ueventd.rc', 'rb').read())

# ===== adb13: add /misc entry so TWRP clears BCB boot-recovery before reboot =====
# ===== adb12: fix twrp.fstab (was reversed <mnt_point> <src>; TWRP expects fs_mgr <src> <mnt_point> <type> <flags>) =====
FSTAB = """# <src> <mnt_point> <type> <mnt_flags> <fs_mgr_flags>
system     /system_root erofs ro wait,slotselect,logical
system_ext /system_ext erofs ro wait,slotselect,logical
vendor     /vendor     erofs ro wait,slotselect,logical
product    /product    erofs ro wait,slotselect,logical
odm        /odm        erofs ro wait,slotselect,logical
/dev/block/by-name/boot     /boot     emmc defaults slotselect
/dev/block/by-name/dtbo     /dtbo     emmc defaults slotselect
/dev/block/by-name/recovery /recovery emmc defaults slotselect
/dev/block/by-name/misc     /misc     emmc defaults defaults
/dev/block/by-name/metadata /metadata f2fs noatime,nosuid,nodev,discard wait
/dev/block/by-name/userdata /data     f2fs noatime,nosuid,nodev,discard,reserve_root=32768,resgid=1065,fsync_mode=nobarrier wait
"""
for fn in ('etc/recovery.fstab', 'etc/twrp.fstab', 'system/etc/recovery.fstab', 'twrp.fstab'):
    names[fn]['data'] = FSTAB.encode()
print('adb13: fstab fixed + misc entry in', 4, 'files')
# adb12: stock vendor fstab references /dev/block/bootdevice/by-name/userdata;
# create the classic bootdevice/by-name symlink before recovery starts.
_rc = names['init.recovery.qcom.rc']['data'].decode()
if '/dev/block/bootdevice' not in _rc:
    assert 'on early-init\n' in _rc
    _rc = _rc.replace('on early-init\n',
        'on early-init\n    mkdir /dev/block 0755 root root\n    mkdir /dev/block/bootdevice 0755 root root\n    symlink /dev/block/by-name /dev/block/bootdevice/by-name\n', 1)
    names['init.recovery.qcom.rc']['data'] = _rc.encode()
print('adb12: bootdevice symlink in init.recovery.qcom.rc')

# ===== 固件条目移出头部位置 =====
FW = open(BASE + 'out/pbrp_parts/novatek_ts_fw.bin', 'rb').read()
bad = {'system/etc/firmware', 'system/etc/firmware/novatek_ts_fw.bin',
       'vendor/firmware', 'vendor/firmware/novatek_ts_fw.bin'}
ents = [e for e in ents if e['name'] not in bad]
names = {e['name']: e for e in ents}
ino = 9300
for d in ['system/etc/firmware', 'vendor/firmware']:
    ents.insert(len(ents)-1, dict(name=d, ino=ino, mode=0o040755, uid=0, gid=0, nlink=2,
                                  mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=b'')); ino += 1
    ents.insert(len(ents)-1, dict(name=d+'/novatek_ts_fw.bin', ino=ino, mode=0o100644, uid=0, gid=0,
                                  nlink=1, mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=FW)); ino += 1
seen = set(); miss = []
for i, e in enumerate(ents):
    n = e['name']
    if n == 'TRAILER!!!': continue
    if '/' in n:
        par = n.rsplit('/', 1)[0]
        if par not in seen: miss.append((i, n, par))
    seen.add(n)
print('missing-parent entries:', miss)
print('entries now', len(ents), 'fw count', sum(1 for e in ents if e['name'].endswith('novatek_ts_fw.bin')))

# ===== adb9: .twrps = 原有 4 项 + 时区 CST-8 + 24 小时制 =====
import struct as _st, hashlib as _hl
_tw = _st.pack('<I', 0x00010010)
for _k, _v in [('tw_screen_timeout_secs', '0'), ('tw_no_screen_timeout', '1'), ('tw_brightness', '512'), ('tw_language', 'zh_CN'),
               ('tw_time_zone', 'CST-8'), ('tw_time_zone_guisel', 'CST-8;CST,M3.2.0,M11.1.0'), ('tw_time_zone_guioffset', '0'), ('tw_time_zone_guidst', '0'),
               ('tw_military_time', '1')]:
    _nb = _k.encode() + b'\0'; _vb = _v.encode() + b'\0'
    _tw += _st.pack('<H', len(_nb)) + _nb + _st.pack('<H', len(_vb)) + _vb
print('twrps', len(_tw), _hl.md5(_tw).hexdigest())
assert _hl.md5(_tw).hexdigest() == '12620218135b534809bea69611538af8', 'twrps bytes mismatch'
assert '.twrps' not in names
ents.insert(len(ents)-1, dict(name='.twrps', ino=9400, mode=0o100644, uid=0, gid=0, nlink=1,
                              mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=_tw))
print('added .twrps, entries', len(ents))

# ===== adb9: boot hook = 冷启动触摸重扫 + CPU 温度 bind + RTC 时间恢复/持久化 + 假电池 + 启动 health HAL =====
UC_HOOK = """

service twrp_health /system/bin/sh /twrp_health.sh
    disabled
    seclabel u:r:recovery:s0

service twrp_input_fix /system/bin/sh /twrp_input_fix.sh
    oneshot
    seclabel u:r:recovery:s0

on boot
    start twrp_input_fix
"""
_usb = names['init.recovery.usb.rc']['data'].decode()
assert 'twrp_input_fix' not in _usb
names['init.recovery.usb.rc']['data'] = (_usb + UC_HOOK).encode()

FIXSH = r'''#!/system/bin/sh
# adb12 TWRP boot hook: adb11c + fixed fstab handled in ramdisk overlay
T=/system/bin/toybox
D=/system/bin
FL=/tmp/fake_ps/battery
OFFFILE=/metadata/twrp_time_offset
IIO=/sys/bus/iio/devices/iio:device0

$T sleep 8

# --- CPU temperature: bind a real CPU thermal zone over thermal_zone0/temp
CPUZ=
for z in /sys/class/thermal/thermal_zone*; do
  t=$($T cat $z/type 2>/dev/null)
  case "$t" in
    cpuss-0|cpu-0-0|cpu-0|cpu-0-0-0) CPUZ=$z; break;;
  esac
done
if [ -z "$CPUZ" ]; then
  for z in /sys/class/thermal/thermal_zone*; do
    t=$($T cat $z/type 2>/dev/null)
    case "$t" in *cpu*|*cpuss*) CPUZ=$z; break;; esac
  done
fi
if [ -n "$CPUZ" ] && [ "$CPUZ" != /sys/class/thermal/thermal_zone0 ]; then
  $T mount --bind $CPUZ/temp /sys/class/thermal/thermal_zone0/temp 2>/dev/null
fi

# --- time: locate metadata partition dynamically (UFS LUN enumeration order can change across boots),
#     mount it f2fs, and apply saved RTC->real offset if RTC itself is not valid
META=
MOUNTED=
find_meta() {
  for p in /sys/class/block/sd*; do
    if $T grep -q "^PARTNAME=metadata$" $p/uevent 2>/dev/null; then
      b=${p##*/}
      if [ -b /dev/block/$b ]; then META=/dev/block/$b; return 0; fi
    fi
  done
  return 1
}
ensure_meta() {
  $T grep -q " /metadata " /proc/mounts 2>/dev/null && return 0
  $T mkdir -p /metadata 2>/dev/null
  if [ -z "$META" ]; then find_meta || return 1; fi
  $T mount -t f2fs -o rw $META /metadata 2>/dev/null
  $T grep -q " /metadata " /proc/mounts 2>/dev/null
}
apply_time() {
  RTC=$($T cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null | $T head -n 1)
  RTC=${RTC%%[!0-9]*}
  if [ -n "$RTC" ] && [ "$RTC" -lt 1704067200 ] && [ -f $OFFFILE ]; then
    OFF=$($T cat $OFFFILE 2>/dev/null | $T head -n 1)
    OFF=${OFF%%[!0-9]*}
    if [ -n "$OFF" ]; then
      NEW=$((RTC + OFF))
      if [ "$NEW" -ge 1704067200 ] && [ "$NEW" -lt 2000000000 ]; then
        $T date -u -s @$NEW >/dev/null 2>&1
      fi
    fi
  fi
}
i=0
while [ $i -lt 12 ]; do
  if ensure_meta; then MOUNTED=1; break; fi
  $T sleep 1
  i=$((i+1))
done
if [ -n "$MOUNTED" ]; then apply_time; fi

# --- fake battery power_supply from vbat thermal zone (mV)
VZ=
for z in /sys/class/thermal/thermal_zone*; do
  t=$($T cat $z/type 2>/dev/null)
  if [ "$t" = "vbat" ]; then VZ=$z; break; fi
done
$T mkdir -p /tmp/fake_ps/battery
echo Battery > $FL/type
echo 1 > $FL/present
echo Discharging > $FL/status
echo 100 > $FL/capacity
echo 3600000 > $FL/voltage_now
echo 300 > $FL/temp
if ! $T grep -q " /sys/class/power_supply " /proc/mounts 2>/dev/null; then
  $T mount --bind /tmp/fake_ps /sys/class/power_supply 2>/dev/null
fi

read_uv() {
  # adb11 calibration: raw PM8550B QBG vadc reads ~476 mV below the real battery voltage
  # (verified against Android power_supply battery/voltage_now while charging 0.85-0.88A:
  #  ADC 3.692-3.732 V vs voltage_now 4.169-4.210 V, diff 476+-2 mV). Average 3 reads.
  s=0
  n=0
  for k in 1 2 3; do
    v=$($T cat $IIO/in_voltage_pm8550b_vbat_sns_qbg_input 2>/dev/null)
    case "$v" in ''|*[!0-9]*) ;; *) s=$((s + v)); n=$((n + 1));; esac
    if [ "$k" -lt 3 ]; then $T sleep 1; fi
  done
  if [ "$n" -gt 0 ]; then
    echo $((s / n + 476000))
    return
  fi
  v=$($T cat $VZ/temp 2>/dev/null)
  case "$v" in ''|*[!0-9]*) echo 4000000; return;; esac
  echo $((v * 1000 + 476000))
}

capof() {
  $D/awk -v uv="$1" 'BEGIN{
    v = uv / 1000;
    split("3400 3500 3600 3700 3800 3900 4000 4090 4140 4200 4300 4400 4450", vs, " ");
    split("0 5 12 22 35 50 65 76 79 83 90 96 100", pc, " ");
    n = 13;
    if (v <= vs[1]) { print 0; exit }
    if (v >= vs[n]) { print 100; exit }
    for (i = 1; i < n; i++) if (v <= vs[i+1]) { printf "%.0f\n", pc[i] + (pc[i+1] - pc[i]) * (v - vs[i]) / (vs[i+1] - vs[i]); exit }
    print 50;
  }'
}

CUR_C=15
CUR_ST=Discharging
update_batt() {
  uv=$(read_uv)
  case "$uv" in ''|*[!0-9]*) uv=4000000;; esac
  c=$(capof "$uv")
  case "$c" in ''|*[!0-9]*) c=50;; esac
  iin=$($T cat $IIO/in_current_pm8550b_iin_fb_input 2>/dev/null)
  case "$iin" in ''|*[!0-9]*) iin=0;; esac
  if [ "$iin" -ge 100000 ]; then st=Charging; else st=Discharging; fi
  CUR_C=$c
  CUR_ST=$st
  echo "$c" > $FL/capacity
  echo "$st" > $FL/status
  echo "$uv" > $FL/voltage_now
  echo 300 > $FL/temp
}
LAST_C=
LAST_ST=
SINCE_RESTART=0
PEND_C=
PEND_ST=
PEND_N=0
restart_health() {
  $D/toolbox setprop ctl.stop twrp_health >/dev/null 2>&1
  $T sleep 1
  $D/toolbox setprop ctl.start twrp_health >/dev/null 2>&1
}
update_batt
LAST_C=$CUR_C
LAST_ST=$CUR_ST

# --- input rescan (same timing as adb8)
$T touch /dev/input
$T sleep 6
$T touch /dev/input

# --- start health HAL (after fake battery is in place and servicemanager is up)
if [ -z "$($T pidof servicemanager 2>/dev/null)" ]; then
  $D/toolbox setprop ctl.start servicemanager >/dev/null 2>&1
fi
$T sleep 1
$D/toolbox setprop ctl.start twrp_health >/dev/null 2>&1

# --- background loop: refresh fake battery & persist RTC->real time offset once clock is valid
while true; do
  $T sleep 10
  SINCE_RESTART=$((SINCE_RESTART+1))
  update_batt
  if [ "$CUR_C" = "$LAST_C" ] && [ "$CUR_ST" = "$LAST_ST" ]; then
    PEND_C=
    PEND_ST=
    PEND_N=0
  else
    if [ "$CUR_C" = "$PEND_C" ] && [ "$CUR_ST" = "$PEND_ST" ]; then
      PEND_N=$((PEND_N + 1))
    else
      PEND_C=$CUR_C
      PEND_ST=$CUR_ST
      PEND_N=1
    fi
    if [ "$PEND_N" -ge 2 ] && [ "$SINCE_RESTART" -ge 2 ]; then
      LAST_C=$CUR_C
      LAST_ST=$CUR_ST
      SINCE_RESTART=0
      PEND_C=
      PEND_ST=
      PEND_N=0
      restart_health
    fi
  fi
  if $T grep -q " /metadata " /proc/mounts 2>/dev/null; then
    MOUNTED=1
  else
    MOUNTED=
    if ensure_meta; then
      MOUNTED=1
      apply_time
    fi
  fi
  RTC=$($T cat /sys/class/rtc/rtc0/since_epoch 2>/dev/null | $T head -n 1)
  RTC=${RTC%%[!0-9]*}
  NOW=$($T date -u +%s 2>/dev/null)
  NOW=${NOW%%[!0-9]*}
  if [ -n "$RTC" ] && [ -n "$NOW" ]; then
    if [ "$RTC" -lt 1704067200 ] && [ "$NOW" -ge 1704067200 ] && [ "$NOW" -lt 2000000000 ]; then
      NOFF=$((NOW - RTC))
      if [ -n "$MOUNTED" ]; then
        OLD=$($T cat $OFFFILE 2>/dev/null | $T head -n 1)
        if [ "$OLD" != "$NOFF" ]; then
          echo "$NOFF" > $OFFFILE
        fi
      fi
    elif [ "$RTC" -ge 1704067200 ] && [ -n "$MOUNTED" ]; then
      if [ -f $OFFFILE ]; then $T rm -f $OFFFILE 2>/dev/null; fi
    fi
  fi
done
'''
assert 'twrp_input_fix.sh' not in names
ents.insert(len(ents)-1, dict(name='twrp_input_fix.sh', ino=9410, mode=0o100755, uid=0, gid=0, nlink=1,
                              mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=FIXSH.encode('utf-8')))
print('added twrp_input_fix.sh hook; entries', len(ents))

HEALTHSH = """#!/system/bin/sh
T=/system/bin/toybox
i=0
while [ $i -lt 60 ]; do
  if [ -n "$($T pidof servicemanager 2>/dev/null)" ]; then break; fi
  $T sleep 1
  i=$((i+1))
done
$T sleep 1
export LD_LIBRARY_PATH=/system/etc/healthlib64:/system/lib64
exec /system/bin/hw/android.hardware.health-service.qti_recovery
"""
ents.insert(len(ents)-1, dict(name='twrp_health.sh', ino=9411, mode=0o100755, uid=0, gid=0, nlink=1,
                              mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=HEALTHSH.encode('utf-8')))
print('added twrp_health.sh; entries', len(ents))

# ===== adb9: health HAL 运行时素材 =====
HS = BASE + 'out/adb9_src/'
HSBIN = open(HS + 'health-service.qti_recovery', 'rb').read()
HSLIB = open(HS + 'android.hardware.health-V2-ndk.so', 'rb').read()
assert len(HSBIN) == 112152 and len(HSLIB) == 97424
MANIFEST = b'''<manifest version="1.0" type="device">
    <hal format="aidl">
        <name>android.hardware.health</name>
        <version>2</version>
        <fqname>IHealth/default</fqname>
    </hal>
</manifest>
'''
assert len(MANIFEST) == 201
_ino = 9500
def _add(name, data=b'', mode=0o100644):
    global _ino
    assert name not in names, name
    ents.insert(len(ents)-1, dict(name=name, ino=_ino, mode=mode, uid=0, gid=0, nlink=1, mtime=0,
                                  devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=data))
    names[name] = ents[-2]
    _ino += 1
_add('system/bin/bootstrap', b'', 0o040755)
_add('system/bin/bootstrap/linker64', names['system/bin/linker64']['data'], 0o100755)
_add('system/bin/hw', b'', 0o040755)
_add('system/bin/hw/android.hardware.health-service.qti_recovery', HSBIN, 0o100755)
_add('system/etc/vintf', b'', 0o040755)
_add('system/etc/vintf/manifest', b'', 0o040755)
_add('system/etc/vintf/manifest.xml', MANIFEST, 0o100644)
_add('system/etc/vintf/manifest/android.hardware.health-service.qti.xml', MANIFEST, 0o100644)
_add('system/etc/healthlib64', b'', 0o040755)
_add('system/etc/healthlib64/android.hardware.health-V2-ndk.so', HSLIB, 0o100644)
print('added health HAL pieces; entries', len(ents))

# ===== adb7: 竖屏主题 portrait_hdpi + 中文简体语言包 + CJK 字体 =====
TP = BASE + 'out/theme_portrait/'
def rd(p): return open(TP + p, 'rb').read()
names['twres/ui.xml']['data'] = rd('ui.xml')
print('twres/ui.xml -> portrait', len(names['twres/ui.xml']['data']))
put('twres/portrait.xml', rd('portrait.xml'))
_cnt = 0
for _f in sorted(os.listdir(TP + 'images')):
    if _f.endswith('.png'):
        put('twres/images/' + _f, rd('images/' + _f)); _cnt += 1
put('twres/languages/zh_CN.xml', rd('languages/zh_CN.xml'))
put('twres/fonts/DroidSansFallback.ttf', rd('fonts/DroidSansFallback.ttf'))
print('theme: images put', _cnt, 'total entries', len(ents))

# 父目录顺序复查
_seen = set(); _miss = []
for _i, _e in enumerate(ents):
    _n = _e['name']
    if _n == 'TRAILER!!!': continue
    if '/' in _n:
        _p = _n.rsplit('/', 1)[0]
        if _p not in _seen: _miss.append((_i, _n, _p))
    _seen.add(_n)
print('missing-parent check:', _miss)
assert not _miss
raw_cpio = build(ents)
print('cpio', len(raw_cpio))
payload = lz4_legacy(raw_cpio)
print('payload', len(payload), payload[:4].hex())

hdr = bytearray(open(D + 'recovery_twrp_14.1_v7.img', 'rb').read()[0:4096])
struct.pack_into('<I', hdr, 8, 0)
struct.pack_into('<I', hdr, 12, len(payload))
struct.pack_into('<I', hdr, 1580, 0)
raw = bytes(hdr) + payload
open(TMP_RAW, 'wb').write(raw)
print('raw', len(raw))

r = subprocess.run(['python3', BASE + 'tools/avbtool.py', 'add_hash_footer',
                    '--image', TMP_RAW,
                    '--partition_name', 'recovery',
                    '--partition_size', '104857600',
                    '--key', D + 'avb4096.pem',
                    '--algorithm', 'SHA256_RSA4096',
                    '--rollback_index', '1'],
                   capture_output=True, text=True)
print('avbtool rc', r.returncode, r.stdout[-300:], r.stderr[-300:])
import shutil
shutil.copyfile(TMP_RAW, OUT_IMG)
print('wrote', OUT_IMG, os.path.getsize(OUT_IMG), hashlib.md5(open(OUT_IMG, 'rb').read()).hexdigest())