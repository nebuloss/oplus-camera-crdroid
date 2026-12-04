#!/usr/bin/env python3
"""Apply the shim patches (crDroid support) to a module zip built without them.

    python3 tools/shim_zip.py --module oplus-camera-los-v0.39.zip --out oplus-camera-los-v0.39-shim.zip \\
        --apktool apktool.jar --signer uber-apk-signer.jar \\
        --keystore keys/oplus-camera-module.jks --ks-alias opluscam

For a release made before the build renamed the classes in tools/shim_classes.txt (upstream's
v0.39, for example). It decodes the stubs jar, both SDK jars and the app from the zip, runs the
same stubs_shim_copies and shim_rename as tools/build_module.py, rebuilds them, signs the app
with the given key (password in OPLUS_CAMERA_KS_PASS) and writes a copy of the zip with those
four files replaced. Every other file is copied as it is.

The app gets a new signature: installing over a module signed with a different key needs the
old module removed first.
"""

import argparse
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_module as B  # noqa: E402
import patches as P  # noqa: E402

FW = 'system/system_ext/framework/'
APK = 'system/system_ext/priv-app/OplusCamera/OplusCamera.apk'
TARGETS = {
    FW + 'oplus-camera-stubs.jar': [P.stubs_shim_copies],
    FW + 'com.oplus.camera.unit.sdk.jar': [P.shim_rename],
    FW + 'com.oplus.camera.unit.sdk.adapter.jar': [P.shim_rename],
    APK: [P.shim_rename],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--module', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--apktool', required=True)
    ap.add_argument('--signer', required=True, help='uber-apk-signer jar')
    ap.add_argument('--keystore', required=True)
    ap.add_argument('--ks-alias', default='opluscam')
    ap.add_argument('--ks-pass', default=os.environ.get('OPLUS_CAMERA_KS_PASS'), help=argparse.SUPPRESS)
    args = ap.parse_args()
    if not args.ks_pass:
        ap.error('set the keystore password in OPLUS_CAMERA_KS_PASS')
    args.skip = set()
    if args.out.resolve() == args.module.resolve():
        ap.error('--out must be a new file')

    with tempfile.TemporaryDirectory(prefix='shim-zip-') as td:
        work = Path(td)
        new = {}
        with zipfile.ZipFile(args.module) as z:
            names = set(z.namelist())
            for rel, fns in TARGETS.items():
                if rel not in names:
                    raise SystemExit(f'not in the module zip: {rel}')
                name = Path(rel).name
                print(f'- {name}')
                src = work / 'in' / name
                src.parent.mkdir(parents=True, exist_ok=True)
                with z.open(rel) as a, src.open('wb') as b:
                    shutil.copyfileobj(a, b, 2**24)
                built = work / 'out' / name
                built.parent.mkdir(parents=True, exist_ok=True)
                if rel == APK:
                    unsigned = work / 'OplusCamera-unsigned.apk'
                    B.apktool_patch(args, src, work / 'dec' / name, fns, unsigned)
                    B.sign_apk(args, unsigned, work / 'signed', built)
                else:
                    B.apktool_patch(args, src, work / 'dec' / name, fns, built)
                shutil.rmtree(work / 'dec' / name)
                new[rel] = built

            print(f'- writing {args.out}')
            with zipfile.ZipFile(args.out, 'w') as out:
                for info in z.infolist():
                    copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                    copy.external_attr = info.external_attr
                    copy.compress_type = info.compress_type
                    if copy.compress_type == zipfile.ZIP_DEFLATED:
                        copy.compress_level = 9
                    src = new[info.filename].open('rb') if info.filename in new else z.open(info)
                    with src, out.open(copy, 'w') as dst:
                        shutil.copyfileobj(src, dst, 2**24)
    print(f'done: {args.out}')


if __name__ == '__main__':
    main()
