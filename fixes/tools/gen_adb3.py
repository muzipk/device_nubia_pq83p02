import struct, os, hashlib, subprocess
import lz4.block

BASE = '/home/user/Doubao/chats/38460817345988098/'
D = BASE + 'out/build/'
SRC_CPIO = D + 'ramdisk_v7.cpio'
RC = BASE + 'tools/pbrp_rc/'
TMP_RAW = '/tmp/rec_adb3_raw.img'
OUT_IMG = D + 'recovery_twrp_adb3.img'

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
print('pbrp usb.rc', len(usb))
n0 = usb.count('${sys.usb.controller}') + usb.count('${ro.boot.usbcontroller}')
usb = usb.replace('${sys.usb.controller}', 'a600000.dwc3')
usb = usb.replace('${ro.boot.usbcontroller}', 'a600000.dwc3')
# 早早就把 controller 定死，避免 ro.boot.usbcontroller 缺失
usb = usb.replace('on early-fs\n    setprop sys.usb.configfs 0',
                  'on early-fs\n    setprop sys.usb.configfs 0\n    setprop sys.usb.controller a600000.dwc3')
print('substituted', n0, 'controller refs; head:', repr(usb[:120]))
names['init.recovery.usb.rc']['data'] = usb.encode()

p = names['prop.default']
txt = p['data'].decode('utf-8')
if 'ro.adb.secure' not in txt:
    txt = txt.replace('ro.debuggable=1', 'ro.debuggable=1\nro.adb.secure=0\nro.adb.secure.recovery=0\n', 1)
p['data'] = txt.encode('utf-8')
print('prop has ro.adb.secure=0:', 'ro.adb.secure=0' in txt)

def put(name, data, mode=0o100644):
    if name in names:
        names[name]['data'] = data
    else:
        ents.insert(len(ents)-1, dict(name=name, ino=9100+len(ents), mode=mode, uid=0, gid=0,
                                      nlink=1, mtime=0, devmaj=0, devmin=0, rdevmaj=0,
                                      rdevmin=0, data=data))

put('system/etc/ld.config.txt', LD_CONFIG)
put('system/etc/passwd', PASSWD)
put('system/etc/group', GROUP)
put('system/etc/ueventd.rc', open(RC + 'ueventd.rc', 'rb').read())
print('ueventd.rc from pbrp', len(names['system/etc/ueventd.rc']['data']))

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
print('avbtool rc', r.returncode, r.stdout[-400:], r.stderr[-400:])
os.replace(TMP_RAW, OUT_IMG)
print('wrote', OUT_IMG, os.path.getsize(OUT_IMG), hashlib.md5(open(OUT_IMG,'rb').read()).hexdigest())
