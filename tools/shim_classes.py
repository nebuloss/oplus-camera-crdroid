#!/usr/bin/env python3
"""Make tools/shim_classes.txt: the stubs classes a ROM's boot classpath shadows.

    python3 tools/shim_classes.py --oplus-fwk oplus-fwk.jar [--oplus-fwk other.jar] [--check]

A ROM that puts its own oplus-fwk.jar on the boot classpath (crDroid 13 does, LineageOS 24
doesn't) wins over the module's stubs library for every class both define, and the camera then
runs the ROM's version. The build renames those classes (patches.shim_rename and
stubs_shim_copies), so the list holds every class of the stubs jar (prebuilt/oplus-camera-stubs.jar
plus tools/smali-stubs/fwk) that one of the given jars defines, with its nest mates (Outer and
Outer$*), which have to move with it. Pass one --oplus-fwk per ROM to support; --check only
compares and fails if the committed list misses a class.
"""

import argparse
import hashlib
import re
import struct
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import patches as P  # noqa: E402

STUBS_JAR = REPO / 'prebuilt/oplus-camera-stubs.jar'
HEADER = '''# Stubs classes renamed under com/oplus/camera/los/shim/ (tools/patches.py, shim_rename and
# stubs_shim_copies): the ones a ROM's boot-classpath oplus-fwk.jar also defines, with their nest
# mates. Made by tools/shim_classes.py from:
'''


def _uleb(buf, off):
    result = shift = 0
    while True:
        byte = buf[off]
        off += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, off


def dex_classes(data):
    """Names (android/os/Foo) of the classes a dex file defines."""
    sids_off = struct.unpack_from('<I', data, 0x3C)[0]
    tids_off = struct.unpack_from('<I', data, 0x44)[0]
    count, defs_off = struct.unpack_from('<II', data, 0x60)
    out = set()
    for i in range(count):
        tidx = struct.unpack_from('<I', data, defs_off + 32 * i)[0]
        sidx = struct.unpack_from('<I', data, tids_off + 4 * tidx)[0]
        off = struct.unpack_from('<I', data, sids_off + 4 * sidx)[0]
        _, off = _uleb(data, off)
        out.add(data[off : data.index(b'\0', off)].decode('utf-8', 'replace')[1:-1])
    return out


def jar_classes(path):
    with zipfile.ZipFile(path) as z:
        out = set()
        for n in z.namelist():
            if re.fullmatch(r'classes\d*\.dex', n):
                out |= dex_classes(z.read(n))
        return out


def stubs_classes():
    names = jar_classes(STUBS_JAR)
    for f in (P.SMALI_STUBS_DIR / 'fwk').rglob('*.smali'):
        names.add(f.relative_to(P.SMALI_STUBS_DIR / 'fwk').with_suffix('').as_posix())
    return names


def shadowed(stubs, roms):
    hit = set()
    for rom in roms:
        hit |= stubs & rom
    outers = {n.split('$')[0] for n in hit}
    return sorted(n for n in stubs if n.split('$')[0] in outers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--oplus-fwk', action='append', required=True, type=Path)
    ap.add_argument('--check', action='store_true', help='only compare with tools/shim_classes.txt')
    args = ap.parse_args()
    names = shadowed(stubs_classes(), [jar_classes(j) for j in args.oplus_fwk])
    if args.check:
        missing = sorted(set(names) - set(P.shim_classes()))
        print(f'{len(names)} classes shadowed, {len(missing)} missing from tools/shim_classes.txt')
        for n in missing:
            print('  ', n)
        sys.exit(1 if missing else 0)
    src = ''.join(
        f'#   {j.name} sha256 {hashlib.sha256(j.read_bytes()).hexdigest()}\n' for j in args.oplus_fwk
    )
    P.SHIM_LIST.write_text(HEADER + src + ''.join(n + '\n' for n in names), newline='\n')
    print(f'{len(names)} classes written to {P.SHIM_LIST.relative_to(REPO)}')


if __name__ == '__main__':
    main()
