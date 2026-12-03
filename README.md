<div align="center">

# 📷 OnePlus Camera for crDroid

**The stock OnePlus 15 camera on official crDroid 13 (and LineageOS 24).**

![Device](https://img.shields.io/badge/OnePlus_15-infiniti-F5010C?style=for-the-badge)
![ROM](https://img.shields.io/badge/crDroid-13-6A1B9A?style=for-the-badge)
![ROM](https://img.shields.io/badge/LineageOS-24-167C80?style=for-the-badge)

</div>

A fork of [nikolastama/oplus-camera-los](https://github.com/nikolastama/oplus-camera-los) that also runs on crDroid 13. It is a systemless KernelSU module that brings the OnePlus camera app (from ColorOS 11.C.80, the firmware LineageOS and crDroid take their camera blobs from), with OnePlus's full image processing. Remove the module and everything it added is gone.

- OnePlus HDR and multi-frame processing
- All rear lenses, portrait, video and front camera
- Your gallery and other camera apps keep working
- On crDroid, Aperture is hidden so every camera intent opens the OnePlus camera

## Requirements

OnePlus 15 (`infiniti`) · official crDroid 13 (`ro.crdroid.version` 17.x) or LineageOS 24, both with ColorOS 11.C.80 blobs · KernelSU or KernelSU-Next · a metamodule: [meta-overlayfs](https://github.com/KernelSU-Modules-Repo/meta-overlayfs/releases/tag/v1.3.1) or NoMount

Tested on a CPH2747 with crDroid `v13.1-20261126`, KernelSU-Next v3.4.2 and NoMount.

## Install

1. Install a metamodule (meta-overlayfs or NoMount) in KernelSU → Modules, then reboot.
2. On crDroid, use a zip whose stub classes have been relocated for your ROM (see [Building](#building)). The plain upstream zip crashes on crDroid.
3. Install the zip in KernelSU → Modules, then reboot.
4. In KernelSU → Superuser, open the ⋮ menu and turn on **Show system apps**. Open **Camera** and turn **Umount modules** off. Do the same for your launcher if *Umount modules by default* is on.

**Update:** install the new zip over the old one. **Remove:** delete the module and reboot.

Problems? Press the module's **Action** button to save a debug bundle, then see [Troubleshooting](docs/TROUBLESHOOTING.md).

## What this fork changes

| Problem on crDroid 13 | Fix |
|---|---|
| Installer refused to run: crDroid has no `ro.lineage.build.version` | Version check accepts LineageOS 24.* or crDroid 17.* |
| Camera crashed at start: crDroid puts `oplus-fwk.jar` on the boot classpath, and 196 of its classes shadow the module's stubs | `tools/relocate_shims` renames the shadowed classes in the stubs, SDK jars and APK, then re-signs the APK |
| The OnePlus layer's HealthMonitor killed the camera provider after other apps' sessions (e.g. the Settings QR scanner) | `AllowOplusHealthMoniterAbort` set to `FALSE` by a same-length byte edit at install time |
| Aperture stayed the default camera | Aperture is hidden on crDroid |
| Reinstalling under NoMount: the second odm mount shows the module's own files, so they were taken as the ROM originals | Installer detects this and falls back to the installed copy of the ROM file |

Details and logs: [docs/CRDROID.md](docs/CRDROID.md).

## Building

Build the module zip as upstream does ([Building](docs/BUILDING.md)). For crDroid, relocate the shadowed stub classes against your ROM's `oplus-fwk.jar` (pull it from the phone or extract it from the ROM's system image):

```sh
python3 tools/relocate_shims/relocate.py \
  --module oplus-camera-los-v0.39-crdroid.zip \
  --oplus-fwk oplus-fwk.jar \
  --out oplus-camera-los-v0.39-crdroid-relocated.zip \
  --keystore release.jks --ks-pass-file ks.pass --ks-alias opluscam \
  --tools ~/tools
```

Needs `javac`, plus `zipalign` and `apksigner` on `PATH`; `--tools` must contain `smali-dexlib2-3.0.10.jar`, `guava-31.1-android.jar` and `failureaccess-1.0.1.jar`. The script checks that no original type reference is left and that the zip entries were updated. Re-run it whenever crDroid updates `oplus-fwk.jar`.

## Docs

[crDroid notes](docs/CRDROID.md) · [Install](docs/INSTALL.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Architecture](docs/ARCHITECTURE.md) · [Patches](docs/PATCHES.md) · [Building](docs/BUILDING.md) · [Changelog](docs/CHANGELOG.md) · [Security](SECURITY.md)

## License

Scripts, tools and docs: [Apache 2.0](LICENSE). The OnePlus camera app and libraries in the release zip belong to OnePlus/OPPO (from ColorOS `CPH2745_17.0.1.201(EX01)`, 11.C.80) and are not part of this repository.

Based on [oplus-camera-los](https://github.com/nikolastama/oplus-camera-los) by **Nikola**, itself based on the OP15InfinityX camera port. crDroid support by **nebuloss**. Thanks to LineageOS, crDroid and the KernelSU developers.
