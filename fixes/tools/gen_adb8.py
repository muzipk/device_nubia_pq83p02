import struct, os, hashlib, subprocess
import lz4.block

BASE = '/home/user/Doubao/chats/38460817345988098/'
D = BASE + 'out/build/'
SRC_CPIO = D + 'ramdisk_v7.cpio'
RC = BASE + 'tools/pbrp_rc/'
TMP_RAW = '/tmp/rec_adb8_raw.img'
OUT_IMG = D + 'recovery_twrp_adb8.img'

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

# ===== 关键修复：把 3 份固件条目移出 "父目录尚未出现" 的头部位置 =====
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
# 验证：所有条目的父目录都已在它之前出现
seen = set(); miss = []
for i,e in enumerate(ents):
    n = e['name']
    if n == 'TRAILER!!!': continue
    if '/' in n:
        par = n.rsplit('/',1)[0]
        if par not in seen: miss.append((i,n,par))
    seen.add(n)
print('missing-parent entries:', miss)
print('entries now', len(ents), 'fw count', sum(1 for e in ents if e['name'].endswith('novatek_ts_fw.bin')))


# ===== adb5: 把关闭屏幕超时的 .twrps 烘进 ramdisk 根目录（TWRP 在 tw_settings_path 未初始化时会读相对路径 ".twrps" → /.twrps）=====
import struct as _st, hashlib as _hl
_tw = _st.pack('<I', 0x00010010)
for _k, _v in [('tw_screen_timeout_secs', '0'), ('tw_no_screen_timeout', '1'), ('tw_brightness', '512'), ('tw_language', 'zh_CN')]:
    _nb = _k.encode() + b'\0'; _vb = _v.encode() + b'\0'
    _tw += _st.pack('<H', len(_nb)) + _nb + _st.pack('<H', len(_vb)) + _vb
print('twrps', len(_tw), _hl.md5(_tw).hexdigest())
assert _hl.md5(_tw).hexdigest() == '6b4210827822d00e49d14baaadd2cdf1', 'twrps bytes mismatch'
assert '.twrps' not in names
ents.insert(len(ents)-1, dict(name='.twrps', ino=9400, mode=0o100644, uid=0, gid=0, nlink=1,
                              mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=_tw))
print('added .twrps, entries', len(ents))


# ===== adb6/adb8: 修复冷启动触摸丢失（adb8 补 seclabel u:r:recovery:s0，否则 init 拒绝启动服务）（/dev/input mtime 同秒竞态，ev_init 只开到 event0..6）=====
# 开机 8 秒后 touch /dev/input，使 TWRP 的 ev_get 检测到 mtime 变化并 Reloading input devices 重扫 event7/8
UC_HOOK = """

service twrp_input_fix /system/bin/sh /twrp_input_fix.sh
    oneshot
    seclabel u:r:recovery:s0

on boot
    start twrp_input_fix
"""
_usb = names['init.recovery.usb.rc']['data'].decode()
assert 'twrp_input_fix' not in _usb
names['init.recovery.usb.rc']['data'] = (_usb + UC_HOOK).encode()
FIXSH = b"#!/system/bin/sh\n/system/bin/toybox sleep 8\n/system/bin/toybox touch /dev/input\n/system/bin/toybox sleep 6\n/system/bin/toybox touch /dev/input\n"
assert 'twrp_input_fix.sh' not in names
ents.insert(len(ents)-1, dict(name='twrp_input_fix.sh', ino=9410, mode=0o100755, uid=0, gid=0, nlink=1,
                              mtime=0, devmaj=0, devmin=0, rdevmaj=0, rdevmin=0, data=FIXSH))
print('added twrp_input_fix hook; entries', len(ents))



# ===== adb7: 竖屏主题 portrait_hdpi + 中文简体语言包 + CJK 字体（解决字体小/缩放怪/无中文）=====
TP = BASE + 'out/theme_portrait/'
def rd(p): return open(TP + p, 'rb').read()
names['twres/ui.xml']['data'] = rd('ui.xml')
print('twres/ui.xml -> portrait', len(names['twres/ui.xml']['data']))
put('twres/portrait.xml', rd('portrait.xml'))
import os as _os
_cnt = 0
for _f in sorted(_os.listdir(TP + 'images')):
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
print('wrote', OUT_IMG, os.path.getsize(OUT_IMG), hashlib.md5(open(OUT_IMG,'rb').read()).hexdigest())
