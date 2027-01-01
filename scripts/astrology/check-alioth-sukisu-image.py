#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Offline checks for the alioth SukiSU Nova + SUSFS + KPM kernel Image."""
import hashlib
import struct
import sys
import zlib
from pathlib import Path

REQUIRED = (
    'MACH_XIAOMI_ALIOTH',
    'KSU',
    'KSU_SUSFS',
    'KSU_SUSFS_INLINE_HOOK',
    'KSU_SUSFS_SUS_PATH',
    'KSU_SUSFS_SUS_MOUNT',
    'KSU_SUSFS_SUS_KSTAT',
    'KSU_SUSFS_SPOOF_UNAME',
    'KSU_SUSFS_OPEN_REDIRECT',
    'KSU_SUSFS_SUS_MAP',
    'KSU_SUSFS_PRIORITY_UID_FILTER',
    'KPM',
    'KSU_HEURISTIC_IN_TREE_BUILD',
    'KSU_LSM_SECURITY_HOOKS',
    'KALLSYMS',
    'KALLSYMS_ALL',
    'THINLTO',
    'CFI_CLANG',
    'SECURITY_SELINUX',
    'STACKPROTECTOR_STRONG',
)
FORBIDDEN = (
    'KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS',
)


def check(ok, message):
    if not ok:
        raise SystemExit('check failed: ' + message)


def main():
    if len(sys.argv) != 3:
        raise SystemExit('Usage: check-alioth-sukisu-image.py Image .config')
    image = Path(sys.argv[1]).read_bytes()
    config = Path(sys.argv[2]).read_bytes()
    lines = set(config.splitlines())

    check(len(image) >= 64 and image[56:60] == b'ARM\x64', 'not an uncompressed ARM64 Image')
    offset, size, flags = struct.unpack_from('<QQQ', image, 8)
    check(size >= len(image), 'image_size smaller than file')
    check(not flags & 1, 'big-endian image')
    check(b'Linux version 4.19.325-cip136-st20-Astrology ' in image, 'release string mismatch')
    check(b'r596125' in image and b'clang version 22.0.2' in image, 'toolchain mismatch')
    check(b'v2.4.0' in image, 'SUSFS v2.4.0 marker missing')
    check(b'extension/kpm' in image, 'KPM code marker missing (CONFIG_KPM not compiled in)')
    check(b'__arm64_sys_truncate' in image, 'KPM bridge syscall name missing')
    check(b'v3.0.0-alioth-sel1' in image, 'sel1 version marker missing')
    check(b'selinux status lock backport' in image, 'SELinux status lock test backport marker missing')

    mark = b'IKCFG_ST\x1f\x8b\x08'
    i = image.find(mark)
    check(i >= 0, 'no embedded IKCONFIG')
    gz = zlib.decompressobj(wbits=31)
    actual = gz.decompress(image[i + 8:i + 2097160], 8 * 1024 * 1024)
    check(gz.eof and gz.unused_data.startswith(b'IKCFG_ED'), 'invalid IKCONFIG stream')
    check(actual == config, 'embedded config differs from build config')

    for name in REQUIRED:
        check(('CONFIG_' + name + '=y').encode() in lines, 'missing CONFIG_' + name + '=y')
    for name in FORBIDDEN:
        check(('CONFIG_' + name + '=y').encode() not in lines, 'CONFIG_' + name + ' must be off')
    check(b'CONFIG_LOCALVERSION="-Astrology"' in lines, 'unexpected CONFIG_LOCALVERSION')
    check(b'CONFIG_FRAME_WARN=4096' in lines, 'unexpected CONFIG_FRAME_WARN')
    check(b'CONFIG_LTO_CLANG=y' in lines, 'CONFIG_LTO_CLANG missing')
    check(b'CONFIG_JUMP_LABEL=y' in lines, 'CONFIG_JUMP_LABEL missing')

    print(f'ARM64 LE OK, {len(image)} bytes, image_size={size}, text_offset={offset:#x}')
    print('embedded .config matches, sha256(image)=' + hashlib.sha256(image).hexdigest())


if __name__ == '__main__':
    main()
