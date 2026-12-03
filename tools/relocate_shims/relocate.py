#!/usr/bin/env python3
"""Make the oplus-camera-los module's framework shims win over crDroid's oplus-fwk.

crDroid 13 puts /system/framework/oplus-fwk.jar on the BOOTCLASSPATH. The camera
module ships its own versions of 196 of those classes in oplus-camera-stubs.jar
(OplusSystemProperties routing through LosProps, OplusActivityManager with the
methods the camera calls, ...). Boot classes always win over a shared library, so
on crDroid the app silently gets crDroid's versions and crashes:

  - ensureCaptureDeferPropEnable ... please set ro.oplus.camera.defercap.support to 1
  - NoSuchMethodError: registerComplexSceneObserver(...) in OplusActivityManager

This tool renames every stubs class that also exists in the ROM's oplus-fwk.jar
(Landroid/os/OplusSystemProperties; -> Lcom/oplus/camera/los/shim/android/os/...)
and rewrites all type references in the stubs jar, the two camera SDK jars and the
camera APK. Strings (AIDL/HIDL descriptors, reflection names) are left alone.
The APK is re-signed with our key.

Usage:
  relocate.py --module in.zip --oplus-fwk oplus-fwk.jar --out out.zip \
              --keystore ks.jks --ks-pass-file pass.txt [--tools ~/tools]
"""

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

PREFIX = "Lcom/oplus/camera/los/shim/"
APK = "system/system_ext/priv-app/OplusCamera/OplusCamera.apk"
JARS = [
    "system/system_ext/framework/oplus-camera-stubs.jar",
    "system/system_ext/framework/com.oplus.camera.unit.sdk.jar",
    "system/system_ext/framework/com.oplus.camera.unit.sdk.adapter.jar",
]
SIG_FILES = (".SF", ".RSA", ".DSA", ".EC", "MANIFEST.MF")


def uleb(buf, off):
    result = shift = 0
    while True:
        byte = buf[off]
        off += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, off


def dex_strings(data, idx_list):
    sids_off = struct.unpack_from("<I", data, 0x3C)[0]
    out = []
    for i in idx_list:
        o = struct.unpack_from("<I", data, sids_off + 4 * i)[0]
        _, o = uleb(data, o)
        out.append(data[o : data.index(b"\0", o)].decode("utf-8", "replace"))
    return out


def dex_class_defs(data):
    tids_off = struct.unpack_from("<I", data, 0x44)[0]
    cdefs, coff = struct.unpack_from("<II", data, 0x60)
    tidx = [struct.unpack_from("<I", data, coff + 32 * i)[0] for i in range(cdefs)]
    sidx = [struct.unpack_from("<I", data, tids_off + 4 * t)[0] for t in tidx]
    return set(dex_strings(data, sidx))


def dex_types(data):
    ntypes, tids_off = struct.unpack_from("<II", data, 0x40)
    sidx = [struct.unpack_from("<I", data, tids_off + 4 * i)[0] for i in range(ntypes)]
    return set(dex_strings(data, sidx))


def dex_entries(zf):
    return [n for n in zf.namelist() if n.startswith("classes") and n.endswith(".dex")]


def jar_classes(path):
    with zipfile.ZipFile(path) as zf:
        out = set()
        for name in dex_entries(zf):
            out |= dex_class_defs(zf.read(name))
        return out


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def relocate_dex(java_cp, mapfile, src, dst):
    r = subprocess.run(
        ["java", "-cp", java_cp, "DexRelocate", mapfile, src, dst], capture_output=True, text=True
    )
    if r.returncode == 3:
        return False
    if r.returncode != 0:
        sys.exit(f"DexRelocate failed on {src}:\n{r.stdout}{r.stderr}")
    print("   ", r.stdout.strip().replace(src, os.path.basename(src)))
    return True


def rewrite_archive(java_cp, mapfile, src, dst, work, drop_signature):
    """Copy src to dst, replacing every dex that referenced a mapped type."""
    changed = 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for info in zin.infolist():
            if drop_signature and info.filename.startswith("META-INF/") and info.filename.endswith(SIG_FILES):
                continue
            data = zin.read(info.filename)
            if info.filename.startswith("classes") and info.filename.endswith(".dex"):
                i = os.path.join(work, "in.dex")
                o = os.path.join(work, "out.dex")
                with open(i, "wb") as f:
                    f.write(data)
                if relocate_dex(java_cp, mapfile, i, o):
                    with open(o, "rb") as f:
                        data = f.read()
                    changed += 1
            new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new.compress_type = info.compress_type
            new.external_attr = info.external_attr
            zout.writestr(new, data)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", required=True)
    ap.add_argument("--oplus-fwk", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--keystore", required=True)
    ap.add_argument("--ks-pass-file", required=True)
    ap.add_argument("--ks-alias", default="opluscam")
    ap.add_argument("--tools", default=os.path.expanduser("~/tools"))
    args = ap.parse_args()
    for k in ("module", "oplus_fwk", "out", "keystore", "ks_pass_file", "tools"):
        setattr(args, k, os.path.abspath(getattr(args, k)))

    here = os.path.dirname(os.path.abspath(__file__))
    tools = args.tools
    java_cp = ":".join(
        [
            os.path.join(tools, j)
            for j in ("smali-dexlib2-3.0.10.jar", "guava-31.1-android.jar", "failureaccess-1.0.1.jar")
        ]
    )
    classes_dir = tempfile.mkdtemp(prefix="dexrelocate-")
    run(["javac", "-cp", java_cp, "-d", classes_dir, os.path.join(here, "DexRelocate.java")])
    java_cp = classes_dir + ":" + java_cp

    work = tempfile.mkdtemp(prefix="oplus-relocate-")
    try:
        with zipfile.ZipFile(args.module) as mz:
            for p in [APK] + JARS:
                mz.extract(p, work)

        stubs = jar_classes(os.path.join(work, JARS[0]))
        rom = jar_classes(args.oplus_fwk)
        shadowed = sorted(stubs & rom)
        print(
            f"- stubs classes: {len(stubs)}, ROM oplus-fwk classes: {len(rom)}, " f"shadowed: {len(shadowed)}"
        )
        if not shadowed:
            sys.exit("nothing to relocate: this ROM does not shadow the module's shims")
        mapping = {c: PREFIX + c[1:] for c in shadowed}
        mapfile = os.path.join(work, "relocate.map")
        with open(mapfile, "w") as f:
            for old, new in mapping.items():
                f.write(f"{old} {new}\n")

        outdir = os.path.join(work, "new")
        for p in JARS:
            print(f"- {os.path.basename(p)}")
            dst = os.path.join(outdir, p)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            rewrite_archive(java_cp, mapfile, os.path.join(work, p), dst, work, False)

        print(f"- {os.path.basename(APK)}")
        unsigned = os.path.join(work, "unsigned.apk")
        aligned = os.path.join(work, "aligned.apk")
        n = rewrite_archive(java_cp, mapfile, os.path.join(work, APK), unsigned, work, True)
        print(f"   {n} dex files changed")
        run(["zipalign", "-f", "-p", "4", unsigned, aligned])
        apk_out = os.path.join(outdir, APK)
        os.makedirs(os.path.dirname(apk_out), exist_ok=True)
        run(
            [
                "apksigner",
                "sign",
                "--ks",
                args.keystore,
                "--ks-key-alias",
                args.ks_alias,
                "--ks-pass",
                f"file:{args.ks_pass_file}",
                "--out",
                apk_out,
                aligned,
            ]
        )
        run(["apksigner", "verify", apk_out], stdout=subprocess.DEVNULL)

        # No old reference to a shadowed type may survive anywhere.
        leftovers = 0
        for p in [APK] + JARS:
            with zipfile.ZipFile(os.path.join(outdir, p)) as zf:
                for name in dex_entries(zf):
                    bad = dex_types(zf.read(name)) & set(mapping)
                    if bad:
                        leftovers += len(bad)
                        print(f"! {p}!{name} still references {sorted(bad)[:3]}")
        if leftovers:
            sys.exit("relocation incomplete")
        print("- verified: no references to shadowed types left")

        tmp_out = args.out + ".tmp"
        shutil.copyfile(args.module, tmp_out)
        run(["zip", "-q", tmp_out] + [APK] + JARS, cwd=outdir)
        with zipfile.ZipFile(tmp_out) as zf:
            for p in [APK] + JARS:
                with open(os.path.join(outdir, p), "rb") as f:
                    if zf.read(p) != f.read():
                        sys.exit(f"{p} was not updated in {tmp_out}")
        os.replace(tmp_out, args.out)
        print(f"- wrote {args.out}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(classes_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
