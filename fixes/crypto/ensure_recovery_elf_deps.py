#!/usr/bin/env python3
"""Stage every DT_NEEDED shared library of ELFs in recovery/root.

The TWRP crypto build links several module-SDK / prebuilt libraries (e.g.
android.system.keystore2-V4-ndk, libresetprop, confirmationui, suspend,
aaid_aidl) into recovery and keystore2, but TWRP_REQUIRED_MODULES does not
install all of them into recovery/root.  Without them the runtime linker
refuses to start recovery/keystore2.

Search the product out tree for arm64 ELF candidates and copy any missing
library into recovery/root/system/lib64, iterating until the DT_NEEDED
closure is complete.  With --check, do not modify anything and exit 1 if
any dependency is unresolved.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

NEEDED_RE = re.compile(r"\(NEEDED\).*\[(.+?)\]")


def is_arm64_elf(path):
    try:
        with open(path, "rb") as f:
            h = f.read(20)
    except OSError:
        return False
    return (
        len(h) >= 20
        and h[:4] == b"\x7fELF"
        and h[4] == 2  # ELFCLASS64
        and h[5] == 1  # little endian
        and int.from_bytes(h[18:20], "little") == 183  # EM_AARCH64
    )


def read_needed(path):
    try:
        r = subprocess.run(
            ["readelf", "-d", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
    except FileNotFoundError:
        raise SystemExit("ERROR: readelf not found in PATH")
    if r.returncode != 0:
        return []
    return [m.group(1) for line in r.stdout.splitlines() for m in [NEEDED_RE.search(line)] if m]


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: ensure_recovery_elf_deps.py <product_out> [--check]")
    checkout_only = "--check" in sys.argv[2:]
    p = Path(sys.argv[1]).resolve()
    root = p / "recovery" / "root"
    dest_dir = root / "system" / "lib64"
    if not root.is_dir():
        raise SystemExit("ERROR: %s missing" % root)

    # Index arm64 .so candidates. Installed product lib dirs have priority 2,
    # build intermediates under obj/SHARED_LIBRARIES have priority 1.
    installed_dirs = [
        p / "system" / "lib64",
        p / "system_ext" / "lib64",
        p / "vendor" / "lib64",
        p / "odm" / "lib64",
        p / "product" / "lib64",
        p / "system" / "lib",
        p / "vendor" / "lib",
    ]
    obj_dir = p / "obj" / "SHARED_LIBRARIES"
    candidates = {}  # soname -> (priority, path)

    def scan_dir(base, priority):
        if not base.is_dir():
            return
        for dp, _, files in os.walk(base, followlinks=False):
            for fn in files:
                if ".so" not in fn:
                    continue
                fp = Path(dp) / fn
                if not fp.is_file() or not is_arm64_elf(fp):
                    continue
                old = candidates.get(fn)
                if old is None or priority > old[0]:
                    candidates[fn] = (priority, fp)

    for d in installed_dirs:
        scan_dir(d, 2)
    scan_dir(obj_dir, 1)
    print("ensure_elf_deps: indexed %d arm64 .so candidates" % len(candidates))

    # Existing library basenames anywhere in recovery root count as present.
    have = set()
    for dp, _, files in os.walk(root, followlinks=False):
        for fn in files:
            if ".so" in fn:
                have.add(fn)
    print("ensure_elf_deps: present .so basenames in recovery/root: %d" % len(have))

    # Walk all ELF files already in recovery root; process newly copied libs too.
    queue = []
    for dp, _, files in os.walk(root, followlinks=False):
        for fn in files:
            fp = Path(dp) / fn
            if fp.is_file() and is_arm64_elf(fp):
                queue.append(fp)
    seen = set()
    missing = []
    copied = 0
    scanned = 0

    while queue:
        fp = queue.pop(0)
        key = str(fp)
        if key in seen:
            continue
        seen.add(key)
        scanned += 1
        for lib in read_needed(fp):
            if lib in have:
                continue
            cand = candidates.get(lib)
            rel_elf = fp.relative_to(root)
            if cand is None:
                missing.append((str(rel_elf), lib))
                print("MISS_ELF_DEP %s needs %s (no arm64 candidate)" % (rel_elf, lib))
                continue
            if checkout_only:
                missing.append((str(rel_elf), lib))
                print("CHECK_MISS %s needs %s (candidate %s)" % (rel_elf, lib, cand[1]))
                continue
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / lib
            shutil.copyfile(cand[1], dest)
            os.chmod(dest, 0o644)
            have.add(lib)
            copied += 1
            print(
                "INJ_ELF_DEP %s <- %s size=%d (needed by %s)"
                % (lib, cand[1], dest.stat().st_size, rel_elf)
            )
            if is_arm64_elf(dest):
                queue.append(dest)

    print(
        "ensure_elf_deps: scanned=%d copied=%d unresolved=%d check=%s"
        % (scanned, copied, len(missing), checkout_only)
    )
    if missing:
        for elf, lib in missing:
            print("UNRESOLVED %s -> %s" % (elf, lib))
        raise SystemExit(1)


if __name__ == "__main__":
    main()