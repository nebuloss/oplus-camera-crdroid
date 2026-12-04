# Building the module

## You need

- Linux (or WSL) with `python3`, `java` (17+), `readelf`, `zip`. Windows works too (Git Bash, a `readelf` on `PATH`); the tools write LF line endings there as well.
- [apktool](https://apktool.org) 2.12 (`apktool.jar`; tested with 2.12.1). apktool 3.x builds the app's resources differently (other XML encoding, `.9.png` file names), so the APK no longer matches the released one.
- [uber-apk-signer](https://github.com/patrickfav/uber-apk-signer) 1.3.0 (`uber-apk-signer.jar`)
- [erofs-utils](https://github.com/erofs/erofs-utils) 1.8+ (`mkfs.erofs` on `PATH`, or `--mkfs-erofs <path>`) for the image of the camera app's files. It must be built with Android support (`--fs-config-file`); Debian's package isn't. AOSP's prebuilt is (`prebuilts/kernel-build-tools/linux-x86/bin/mkfs.erofs` in a kernel tree, 1.8.3), and gives an image with the same files, labels and modes as the release.
- the signing keystore (not in the repo). Keep using the same key: a different key means the old app must be removed before the new one installs.
- the extracted ColorOS firmware for the OnePlus 15 the LineageOS build takes its blobs from (`CPH2745_11.C.80`, ColorOS `CPH2745_17.0.1.201(EX01)`): the `my_product`, `odm`, `system_ext` and `system` partitions, extracted with their SELinux labels. `extract.erofs` (erofs-utils) writes them to `<partition>/config/<partition>_file_contexts`; the build needs `odm/config/odm_file_contexts` to label the camera app's files. Any payload dumper that extracts the images works.

  The global package `CPH2747_17.0.1.201(EX01)` (`CPH2747_11.C.80_1800_202610290518`, sha256 `2e9d528f6a7d0e77ce55ed60c15186d6671a686a59e3a6a3c52d240af50e5cce`) has the same camera files: the checksums in REVERTING.md match, and `tools/check_firmware.py` reports every patch OK. Without `extract.erofs`, mount each image read-only (`mount -o loop,ro`), copy it, and write the odm labels from the mounted files' `security.selinux` attributes, one `/path label` line each, with dots escaped (`/lib64/libAlgoProcess\.so u:object_r:same_process_hal_file:s0`).
- optional: `clang` + `lld` to rebuild the wrapper (`tools/oemwrap/build.sh`)

## Build

```sh
python3 tools/build_module.py \
  --dump /path/to/firmware/fs \
  --out out \
  --apktool /path/to/apktool.jar \
  --signer /path/to/uber-apk-signer-1.3.0.jar \
  --keystore /path/to/oplus-camera-module.jks --ks-alias opluscam
```

The keystore password comes from the environment variable `OPLUS_CAMERA_KS_PASS` (for example `read -rs OPLUS_CAMERA_KS_PASS; export OPLUS_CAMERA_KS_PASS`), so it doesn't end up in your shell history. `--out` may be an existing folder: only the build's own `work/` and `module/` inside it are replaced.

The result is `out/oplus-camera-los-<version>.zip`, with `out/MANIFEST.sha256` listing every file in it.

What the script does:

1. Copies the module scripts (`module/`) and our config files (`overlay/`).
2. Copies the firmware libraries and configs listed in `tools/selection.json` and `EXTRA_COPIES`, and puts the camera app's own libraries, models and configs on `/odm` that LineageOS no longer ships into the read-only erofs image `blobs.img` with their odm labels (`tools/app_blobs.txt`, with LineageOS's former fixups and the P010 fix, `tools/app_blobs.py`), then patches the APS client. Making the image takes minutes, so the build keeps the last one in `<out>/cache` and reuses it while its inputs are unchanged (the source files, `tools/app_blobs.txt`, `tools/app_blobs.py` and `mkfs.erofs`); delete that folder to force a new one. The image stores identical data once, which keeps the zip under GitHub's 2 GiB limit for a release file but makes `mkfs.erofs` run on one thread; `--no-dedupe` makes it on all cores in about half the time, for test builds (the zip is about 0.2 GB larger).
3. Adds the wrapper of the OnePlus camera layer (the installer makes the private copies of LineageOS's layer).
4. Decodes, patches and rebuilds both SDK jars and the stubs jar.
5. Decodes, patches, rebuilds and signs the app. Its native libraries are extracted from the stock APK into `priv-app/OplusCamera/lib/arm64`.
6. Verifies: no `/vendor` files, script syntax, checksums. Then zips.

## crDroid: the shim class list

The build renames the stubs classes a ROM's boot classpath also has (`tools/shim_classes.txt`, see PATCHES.md, `stubs_shim_copies`). When crDroid ships a new `oplus-fwk.jar` (from the phone: `adb pull /system/framework/oplus-fwk.jar`), check the list against it, and remake it if classes are missing:

```sh
python3 tools/shim_classes.py --oplus-fwk oplus-fwk.jar --check
python3 tools/shim_classes.py --oplus-fwk oplus-fwk.jar
```

To support several ROMs, pass one `--oplus-fwk` per ROM.

A zip built without the renaming (upstream's v0.39, for example) can get it afterwards: `tools/shim_zip.py` runs the same patches on the stubs jar, the SDK jars and the app inside the zip, signs the app with your key (password in `OPLUS_CAMERA_KS_PASS`, as for the build) and writes a new zip:

```sh
python3 tools/shim_zip.py --module oplus-camera-los-v0.39.zip --out oplus-camera-los-v0.39-shim.zip \
  --apktool apktool.jar --signer uber-apk-signer-1.3.0.jar --keystore my.jks --ks-alias opluscam
```

## Leaving changes out

`--list-patches` shows every patch. `--skip <name>` leaves one out, and `--enable-component <class>` keeps a disabled component enabled. Details: REVERTING.md.

## Checks without firmware

`python3 -m unittest discover -s tests` and `sh tests/test_common.sh` run the patches against the recorded `diffs/`, the module's shared shell functions on a simulated metamodule copy, the build script's options and zip writer, and (with clang/lld 18.1.3) rebuild the wrapper and compare it with `prebuilt/`. GitHub runs them, plus `black`/`ruff` and a syntax check of every script, on each push (`.github/workflows/checks.yml`).

## Reproducibility

Built from the same firmware, every file matches the released module byte for byte, except the APK and the two SDK jars. Those three have identical contents and differ only in zip metadata and the signature. The module zip itself is written with fixed timestamps and order, so the same files always give the same zip.
