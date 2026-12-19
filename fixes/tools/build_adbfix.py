import struct, os, sys
import lz4.block

BASE = '/home/user/Doubao/chats/38460817345988098/'
SRC_IMG = BASE + 'out/build/recovery_twrp_14.1_v7.img'
SRC_CPIO = BASE + 'out/build/ramdisk_v7.cpio'
OUT = BASE + 'out/build/recovery_twrp_adb.img'

MASK = 0o7777

def parse_cpio(d):
    off = 0
    out = []
    while off < len(d):
        if d[off:off+6] not in (b'070701', b'070702'):
            raise SystemExit(f'bad magic at {off}')
        f = [int(d[off+6+i*8:off+14+i*8], 16) for i in range(13)]
        ino, mode, uid, gid, nlink, mtime, fsize = f[0], f[1], f[2], f[3], f[4], f[5], f[6]
        devmaj, devmin, rdevmaj, rdevmin, namesize, chk = f[7], f[8], f[9], f[10], f[11], f[12]
        ns = off + 110
        name = d[ns:ns+namesize-1].decode('utf-8', 'replace')
        ds = (ns + namesize + 3) // 4 * 4
        data = d[ds:ds+fsize]
        out.append(dict(name=name, ino=ino, mode=mode, uid=uid, gid=gid, nlink=nlink,
                        mtime=mtime, devmaj=devmaj, devmin=devmin, rdevmaj=rdevmaj,
                        rdevmin=rdevmin, data=data))
        if name == 'TRAILER!!!':
            break
        off = (ds + fsize + 3) // 4 * 4
    return out

def build_cpio(entries):
    buf = bytearray()
    for e in entries:
        nm = e['name'].encode() + b'\0'
        data = e['data']
        hdr = b'070701'
        fields = [e['ino'], e['mode'], e['uid'], e['gid'], e['nlink'], e['mtime'],
                  len(data), e['devmaj'], e['devmin'], e['rdevmaj'], e['rdevmin'],
                  len(nm), 0]
        for v in fields:
            hdr += b'%08X' % (v & 0xFFFFFFFF)
        buf += hdr + nm
        while len(buf) % 4:
            buf += b'\0'
        buf += data
        while len(buf) % 4:
            buf += b'\0'
    return bytes(buf)

def lz4_legacy(raw, chunk=8388608):
    out = bytearray(struct.pack('<I', 0x184C2102))
    for i in range(0, len(raw), chunk):
        blk = raw[i:i+chunk]
        c = lz4.block.compress(blk, mode='high_compression', compression=12, store_size=False)
        out += struct.pack('<I', len(c)) + c
    out += struct.pack('<I', 0)
    return bytes(out)

ents = parse_cpio(open(SRC_CPIO, 'rb').read())
print('entries', len(ents))

target = None
for e in ents:
    if e['name'] == 'prop.default':
        target = e
        break
assert target is not None
txt = target['data'].decode('utf-8')
add = 'ro.adb.secure=0\nro.adb.secure.recovery=0\n'
if 'ro.adb.secure' not in txt:
    txt = txt.replace('ro.debuggable=1', 'ro.debuggable=1\n' + add, 1)
    if 'ro.adb.secure' not in txt:
        txt = txt + '\n' + add
print('prop patched:', 'ro.adb.secure=0' in txt, 'len', len(txt))
target['data'] = txt.encode('utf-8')

newcpio = build_cpio(ents)
print('new cpio', len(newcpio))
payload = lz4_legacy(newcpio)
print('payload', len(payload), payload[:4].hex())
assert payload[:4] == bytes.fromhex('02214c18')

img = open(SRC_IMG, 'rb').read()
hdr = bytearray(img[0:4096])
vb_off = struct.unpack_from('>Q', img[-64:], 20)[0]
vb_sz = struct.unpack_from('>Q', img[-64:], 28)[0]
vbmeta = img[vb_off:vb_off+vb_sz]
print('vbmeta off', vb_off, 'size', vb_sz, vbmeta[:4])

struct.pack_into('<I', hdr, 8, 0)
struct.pack_into('<I', hdr, 12, len(payload))
assert 4096 + len(payload) <= vb_off, (4096+len(payload), vb_off)

out = bytearray(104857600)
out[0:4096] = hdr
out[4096:4096+len(payload)] = payload
out[vb_off:vb_off+vb_sz] = vbmeta
# footer
ft = bytearray(64)
ft[0:4] = b'AVBf'
struct.pack_into('>II', ft, 4, 1, 0)
struct.pack_into('>Q', ft, 12, vb_off)
struct.pack_into('>Q', ft, 20, vb_off)
struct.pack_into('>Q', ft, 28, vb_sz)
out[-64:] = ft
open(OUT, 'wb').write(bytes(out))

import hashlib
print('wrote', OUT, os.path.getsize(OUT), 'md5', hashlib.md5(out).hexdigest())
