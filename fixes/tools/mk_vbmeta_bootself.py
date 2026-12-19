import struct, hashlib, subprocess, os

D = '/home/user/Doubao/chats/38460817345988098/out/build/'
src = D + 'vbmeta_stock.img'
pub_new = open(D + 'avb4096.pub', 'rb').read()
assert len(pub_new) == 1032

d = bytearray(open(src, 'rb').read())
auth = struct.unpack_from('>Q', d, 12)[0]      # 576
aux  = struct.unpack_from('>Q', d, 20)[0]      # 7040
abase = 256 + auth                             # 832
HASH_ABS = 256      # hash_offset=0 相对 auth block 起点(256)
SIG_ABS  = 288      # sig_offset=32
pub_old = bytes(d[abase+6000:abase+6000+1032])
print("old top pubkey sha1", hashlib.sha1(pub_old).hexdigest())
print("new pubkey      sha1", hashlib.sha1(pub_new).hexdigest())

# 定位 chain boot / recovery 的公钥副本
pos = []
i = -1
while True:
    i = bytes(d).find(pub_old, i+1)
    if i < 0: break
    pos.append(i)
print("old pubkey copies at", pos)

# chain boot 副本 = 紧跟在 b'boot' 之后的那个（928）；recovery 在 2060
chain_boot_off = None
for p in pos:
    if p >= 8 and bytes(d[p-4:p]) == b'boot':
        chain_boot_off = p
print("chain boot pubkey offset =", chain_boot_off)
assert chain_boot_off == 928

d[chain_boot_off:chain_boot_off+1032] = pub_new      # chain boot -> 我们的 key
d[abase+6000:abase+6000+1032] = pub_new              # 顶层公钥 = 我们的 key

blob = bytes(d[0:256]) + bytes(d[abase:abase+aux])
h = hashlib.sha256(blob).digest()
d[HASH_ABS:HASH_ABS+32] = h
open('/tmp/blob_new.bin','wb').write(blob)

r = subprocess.run(['openssl','dgst','-sha256','-sign', D+'avb4096.pem',
                    '-out','/tmp/sig_be.bin','/tmp/blob_new.bin'],
                   capture_output=True, text=True)
print("openssl rc", r.returncode, r.stderr.strip())
sig_be = open('/tmp/sig_be.bin','rb').read()
print("sig len", len(sig_be))
assert len(sig_be) == 512
d[SIG_ABS:SIG_ABS+512] = sig_be[::-1]   # AVB 存小端

out = D + 'vbmeta_bootself.img'
open(out,'wb').write(bytes(d))
print("wrote", out, os.path.getsize(out))

# 用公钥验证（大端原件）
subprocess.run(['openssl','rsa','-in',D+'avb4096.pem','-pubout','-out','/tmp/pub.pem'],check=True,capture_output=True)
v = subprocess.run(['openssl','dgst','-sha256','-verify','/tmp/pub.pem',
                    '-signature','/tmp/sig_be.bin','/tmp/blob_new.bin'],
                   capture_output=True, text=True)
print("verify:", v.stdout.strip(), v.stderr.strip())
