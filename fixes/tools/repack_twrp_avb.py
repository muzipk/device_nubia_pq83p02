#!/usr/bin/env python3
"""
把自建 TWRP ramdisk(cpio) 注入 Novatek 触摸固件，按 PBRP 的 AVB 布局重打包成
recovery 分区镜像（104,857,600 B），供 ZTE ABL 通过 avb_slot_verify。

布局（与 Windows D:\\pq_flash\\build_twrp_lz4.py / build_avb.py 已验证配方一致）：
  [0,4096)                 PBRP boot header v4（kernel_size=0, ramdisk_size=新payload, sig=0）
  [4096, 4096+payload)     新 ramdisk（gzip）
  [VB_OFF, VB_OFF+2432)    PBRP 内置 vbmeta 块（AVB0, 原样拷贝）
  [end-64, end)            AVB footer: AVBf + 1.0 + original_image_size=VB_OFF
                           + vbmeta_offset=VB_OFF + vbmeta_size=2432
  其余补 0 到 104,857,600

用法：
  python3 repack_twrp_avb.py --cpio recovery_ramdisk.cpio --out recovery_twrp_12.1.img
"""
import argparse, gzip, io, os, struct, sys

NEWC = b"070701"


def parse_cpio(data):
    """return (entries, trailer_offset)  entries: list of (name, mode, data)"""
    off = 0
    entries = []
    n = len(data)
    while off + 110 <= n:
        if data[off:off + 6] != NEWC:
            raise SystemExit(f"bad cpio magic at {off}: {data[off:off+6]!r}")
        f = [int(data[off + 6 + i * 8: off + 14 + i * 8], 16) for i in range(13)]
        (ino, mode, uid, gid, nlink, mtime, size,
         devmaj, devmin, rdevmaj, rdevmin, namesize, chksum) = f
        name_start = off + 110
        name = data[name_start:name_start + namesize - 1].decode('utf-8', 'replace')
        data_start = (name_start + namesize + 3) & ~3
        fdata = data[data_start:data_start + size]
        entry_end = (data_start + size + 3) & ~3
        if name == 'TRAILER!!!':
            return entries, off
        entries.append((name, mode, fdata))
        off = entry_end
    raise SystemExit("no TRAILER found")


def newc_entry(name, mode, data, ino):
    nb = name.encode() + b"\0"
    hdr = b"070701" + b"".join(
        b"%08X" % v for v in (
            ino, mode, 0, 0, 1, 0, len(data),
            0, 0, 0, 0, len(nb), 0))
    out = hdr + nb
    out += b"\0" * ((4 - len(out) % 4) % 4)
    out += data
    out += b"\0" * ((4 - len(data) % 4) % 4)
    return out


def add_firmware(cpio_bytes, fw_bytes, fw_name="novatek_ts_fw.bin"):
    entries, _ = parse_cpio(cpio_bytes)
    names = {e[0] for e in entries}
    # 注意：ramdisk 顶层的 /etc 是 init 用 symlink 指向 /system/etc 的，
    # 若在 cpio 里创建顶层 etc/ 目录会顶掉这个 symlink，导致 /etc/recovery.fstab 等全部消失。
    # 因此固件必须写进真实的 system/etc/firmware。
    target = "system/etc/firmware/" + fw_name
    kept = [e for e in entries
            if e[0] not in (target, "system/etc/firmware", "etc/firmware", "etc")]
    out = io.BytesIO()
    ino = 300000
    for name, mode, fdata in kept:
        out.write(newc_entry(name, mode, fdata, ino)); ino += 1
    out.write(newc_entry("system/etc/firmware", 0o40755, b"", ino)); ino += 1
    out.write(newc_entry(target, 0o100644, fw_bytes, ino)); ino += 1
    out.write(newc_entry("TRAILER!!!", 0, b"", ino))
    # 补齐到 512 字节边界（mkbootfs 习惯）
    raw = out.getvalue()
    pad = (-len(raw)) % 512
    return raw + b"\0" * pad


def replace_entry(cpio_bytes, name, newdata, mode=0o100644):
    """替换（或追加）cpio 中某个条目，保留其余条目与原 mode。"""
    entries, _ = parse_cpio(cpio_bytes)
    out = io.BytesIO()
    ino, hit = 400000, False
    for n, m, d in entries:
        if n == name:
            out.write(newc_entry(n, m if (m & 0o170000) else mode, newdata, ino))
            hit = True
        else:
            out.write(newc_entry(n, m, d, ino))
        ino += 1
    if hit:
        print(f"  * replaced {name} ({len(newdata)} B)")
    else:
        out.write(newc_entry(name, mode, newdata, ino)); ino += 1
        print(f"  + appended {name} ({len(newdata)} B)")
    out.write(newc_entry("TRAILER!!!", 0, b"", ino))
    raw = out.getvalue()
    return raw + b"\0" * ((-len(raw)) % 512)


def lz4_legacy_bytes(raw, block=8 * 1024 * 1024, level=12):
    """生成 LZ4 legacy 帧（魔数 0x184C2102），与 PBRP/原厂 recovery 的格式一致。"""
    import lz4.block
    out = bytearray(b"\x02\x21\x4c\x18")
    for i in range(0, len(raw), block):
        chunk = raw[i:i + block]
        c = lz4.block.compress(chunk, mode='high_compression',
                               compression=level, store_size=False)
        out += struct.pack('<I', len(c)) + c
    out += b"\0\0\0\0"
    return bytes(out)


def lz4_legacy_unpack(buf, block=8 * 1024 * 1024):
    """校验用：解回原始数据（legacy 块本身不带原始长度，用 block 作缓冲上限）。"""
    import lz4.block
    assert buf[:4] == b"\x02\x21\x4c\x18", buf[:4]
    off, parts = 4, []
    while True:
        n = struct.unpack_from('<I', buf, off)[0]
        off += 4
        if n == 0:
            break
        parts.append(lz4.block.decompress(buf[off:off + n], uncompressed_size=block))
        off += n
    return b"".join(parts)


def gzip_bytes(raw, level=9):
    bio = io.BytesIO()
    with gzip.GzipFile(fileobj=bio, mode='wb', compresslevel=level, mtime=0) as g:
        g.write(raw)
    return bio.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cpio', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fw', default='../out/pbrp_parts/novatek_ts_fw.bin')
    ap.add_argument('--header', default='../out/pbrp_parts/pbrp_hdr4096.bin')
    ap.add_argument('--vbmeta', default='../out/pbrp_parts/pbrp_vbmeta2432.bin')
    ap.add_argument('--vb-offset', type=lambda x: int(x, 0), default=62025728)
    ap.add_argument('--size', type=lambda x: int(x, 0), default=104857600)
    ap.add_argument('--no-gzip', action='store_true', help='payload 不压缩（调试用）')
    ap.add_argument('--lz4', action='store_true',
                    help='payload 用 LZ4 legacy 帧（与 PBRP/原厂一致）')
    ap.add_argument('--usb-rc', default=None,
                    help='用该文件覆盖 ramdisk 里的 init.recovery.usb.rc（configfs 版）')
    ap.add_argument('--cmdline', default=None,
                    help='写入 boot header cmdline（v4: 偏移 44，最长 1536），用于覆盖内核参数')
    ap.add_argument('--no-fw', action='store_true',
                    help='输入 cpio 已自带固件（含自建 etc/），跳过 add_firmware')
    a = ap.parse_args()

    cpio = open(a.cpio, 'rb').read()
    hdr = bytearray(open(a.header, 'rb').read())
    vb = open(a.vbmeta, 'rb').read()
    assert len(hdr) == 4096 and len(vb) == 2432, (len(hdr), len(vb))
    assert vb[:4] == b'AVB0', vb[:4]
    assert hdr[:8] == b'ANDROID!', hdr[:8]

    raw = cpio if a.no_fw else add_firmware(cpio, open(a.fw, 'rb').read())
    if a.usb_rc:
        raw = replace_entry(raw, "init.recovery.usb.rc", open(a.usb_rc, 'rb').read())
    if a.lz4:
        payload = lz4_legacy_bytes(raw)
        assert lz4_legacy_unpack(payload) == raw, "lz4 round-trip mismatch"
        print("payload mode: lz4-legacy (round-trip verified)")
    else:
        payload = raw if a.no_gzip else gzip_bytes(raw)
    print(f"cpio={len(cpio)} -> with-fw={len(raw)} payload={len(payload)}")

    if 4096 + len(payload) > a.vb_offset:
        raise SystemExit(f"payload too big: {4096+len(payload)} > vbmeta offset {a.vb_offset}")

    # header: kernel_size=0, ramdisk_size=payload, signature_size=0
    struct.pack_into('<I', hdr, 8, 0)
    struct.pack_into('<I', hdr, 12, len(payload))
    struct.pack_into('<I', hdr, 1580, 0)
    if a.cmdline:
        cb = a.cmdline.encode()
        assert len(cb) < 1536, len(cb)
        hdr[44:44 + 1536] = cb + b'\0' * (1536 - len(cb))
        print(f"cmdline: {a.cmdline}")

    img = bytearray(a.size)
    img[0:4096] = hdr
    img[4096:4096 + len(payload)] = payload
    img[a.vb_offset:a.vb_offset + 2432] = vb
    footer = (b'AVBf' + struct.pack('>II', 1, 0)
              + struct.pack('>Q', a.vb_offset)
              + struct.pack('>Q', a.vb_offset)
              + struct.pack('>Q', 2432)
              + b'\0' * 28)
    assert len(footer) == 64
    img[a.size - 64:] = footer
    open(a.out, 'wb').write(img)
    print(f"wrote {a.out} {len(img)} bytes; vbmeta@{a.vb_offset}; footer ok")


if __name__ == '__main__':
    main()
