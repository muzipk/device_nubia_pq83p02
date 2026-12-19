import struct, hashlib, subprocess, os, shutil

D = '/home/user/Doubao/chats/38460817345988098/out/build/'
T = '/home/user/Doubao/chats/38460817345988098/tools/'
PART = '/home/user/Doubao/chats/38460817345988098/out/build/'

# ---------- 1) 裁出 raw recovery（header + payload） ----------
img = open(D + 'recovery_twrp_adb.img', 'rb').read()
ks = struct.unpack_from('<I', img, 8)[0]
rs = struct.unpack_from('<I', img, 12)[0]
raw_len = 4096 + ks + rs
raw = img[:raw_len]
print('raw recovery len', raw_len, 'ks', ks, 'rs', rs, 'magic', raw[:8])
open('/tmp/rec_raw.img', 'wb').write(raw)

# ---------- 2) avbtool 签 recovery ----------
out_rec = D + 'recovery_twrp_adb_avb.img'
cmd = ['python3', T + 'avbtool.py', 'add_hash_footer',
       '--image', '/tmp/rec_raw.img',
       '--partition_name', 'recovery',
       '--partition_size', str(104857600),
       '--key', D + 'avb4096.pem',
       '--algorithm', 'SHA256_RSA4096',
       '--rollback_index', '1',
       '--output', out_rec]
r = subprocess.run(cmd, capture_output=True, text=True)
print('avbtool rc', r.returncode)
print(r.stdout[-2000:], r.stderr[-2000:])

# ---------- 3) vbmeta：chain boot + chain recovery 都换成自签 key ----------
src = D + 'vbmeta_stock.img'
pub_new = open(D + 'avb4096.pub', 'rb').read()
assert len(pub_new) == 1032
d = bytearray(open(src, 'rb').read())
auth = struct.unpack_from('>Q', d, 12)[0]
aux = struct.unpack_from('>Q', d, 20)[0]
abase = 256 + auth
HASH_ABS, SIG_ABS = 256, 288
pub_old = bytes(d[abase+6000:abase+6000+1032])
print('old pubkey sha1', hashlib.sha1(pub_old).hexdigest())

pos = []
i = -1
while True:
    i = bytes(d).find(pub_old, i+1)
    if i < 0:
        break
    pos.append(i)
print('copies at', pos)

chain_boot = None
chain_rec = None
for p in pos:
    if p >= 4 and bytes(d[p-4:p]) == b'boot':
        chain_boot = p
    if p >= 8 and bytes(d[p-8:p]) == b'recovery':
        chain_rec = p
print('chain boot @', chain_boot, 'chain recovery @', chain_rec)
assert chain_boot and chain_rec

d[chain_boot:chain_boot+1032] = pub_new
d[chain_rec:chain_rec+1032] = pub_new
d[abase+6000:abase+6000+1032] = pub_new

blob = bytes(d[0:256]) + bytes(d[abase:abase+aux])
d[HASH_ABS:HASH_ABS+32] = hashlib.sha256(blob).digest()
open('/tmp/blob2.bin', 'wb').write(blob)

r = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', D + 'avb4096.pem',
                    '-out', '/tmp/sig2.bin', '/tmp/blob2.bin'],
                   capture_output=True, text=True)
print('sign rc', r.returncode, r.stderr.strip())
sig = open('/tmp/sig2.bin', 'rb').read()
assert len(sig) == 512
d[SIG_ABS:SIG_ABS+512] = sig[::-1]
out_vb = D + 'vbmeta_bothself.img'
open(out_vb, 'wb').write(bytes(d))
print('wrote', out_vb, os.path.getsize(out_vb), 'md5', hashlib.md5(bytes(d)).hexdigest())

subprocess.run(['openssl', 'rsa', '-in', D + 'avb4096.pem', '-pubout', '-out', '/tmp/pub2.pem'],
               check=True, capture_output=True)
v = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', '/tmp/pub2.pem',
                    '-signature', '/tmp/sig2.bin', '/tmp/blob2.bin'],
                   capture_output=True, text=True)
print('verify:', v.stdout.strip(), v.stderr.strip())

for f in (out_rec, out_vb):
    if os.path.exists(f):
        print(f, os.path.getsize(f), hashlib.md5(open(f, 'rb').read()).hexdigest())
