# crDroid 13 notes

Everything this fork changes, and why. Tested on:
- OnePlus 15 CPH2747, crDroid `v13.1-20261126` (Android 17, `CP2A.260605.016`);
- KernelSU-Next v3.4.2 with the NoMount metamodule;
- 3 Dec 2026.

## crDroid vs LineageOS 24, camera-wise

- **Blobs:** crDroid's infiniti trees are LineageOS 24's. `proprietary-files.txt` of
  `crdroidandroid/android_device_oneplus_{infiniti,sm8850-common}` @ 17.0 is identical to
  LineageOS `lineage-24.0` (0 differing lines). The blobs come from the same TheMuppets
  `lineage-24.0` repos.
- **Installer prerequisites:** all present on crDroid 13.1:
  - `/odm/lib64/hw/camera.oemlayer.v2.so`, `camera.qcom.core.so`, `libdscaalgo.so`;
  - `ro.hardware.camera=oemlayer.v2`.
- **Byte edits:** all five installer edits (offline camera service, HW config,
  `libEIS`, layer, UI library) find their bytes exactly once.

## 1. Version check

crDroid sets `ro.lineage.device=infiniti` and `ro.crdroid.version=17.0`, but no
`ro.lineage.build.version`.
- `customize.sh` now accepts `LineageOS 24.*` or `crDroid 17.*`.
- It still aborts on LineageOS 23, crDroid 12 and other devices.

## 2. Boot-classpath shadowing (the crash)

**What crDroid does differently.** crDroid adds `/system/framework/oplus-fwk.jar` to
`BOOTCLASSPATH` (237 classes). LineageOS doesn't.

**Why that breaks the module.** The module's shared library `oplus.camera.stubs`
defines 519 classes. 196 of them have the same names as classes in crDroid's
oplus-fwk, and 194 of those differ. Boot classes always win, so the app gets
crDroid's versions:
- `android.os.OplusSystemProperties` reads the real (unset) property instead of
  answering through `LosProps`:
  ```
  RuntimeException: ensureCaptureDeferPropEnable, current device support defer job,
  please set ro.oplus.camera.defercap.support to 1
  ```
- `android.app.OplusActivityManager` lacks a method the module's version has:
  ```
  NoSuchMethodError: No virtual method registerComplexSceneObserver(Landroid/os/Bundle;
  Lcom/oplus/osense/complexscene/OplusComplexSceneObserver;)Z in class Landroid/app/OplusActivityManager;
  ```

**Fix:** `tools/relocate_shims/relocate.py`. It runs on a built module zip:
1. It intersects the stubs' classes with the ROM's `oplus-fwk.jar`.
2. It renames each shadowed class to `Lcom/oplus/camera/los/shim/<original>`.
   `DexRelocate.java` does this with a dexlib2 type rewriter, so every type
   reference is rewritten: class definitions, fields, methods, signatures and
   array element types. Strings are not touched, so AIDL/HIDL interface
   descriptors and reflection names are unchanged.
3. It rewrites the stubs jar, both SDK jars and the APK. For v0.39 that is
   109,713 + 1,284 + 654 references, and 26 of the APK's 36 dex files.
4. It checks that no dex still references an original type.
5. It re-signs the APK (zipalign, apksigner).

Classes the ROM does not have are left alone and resolve to the stubs as before.

## 3. Aperture replaced

crDroid ships Aperture in `/product`. Without changes the phone would have two
camera apps.
- The installer sets KernelSU's `REMOVE` for these three paths:
  - `app/Aperture`;
  - `app/ApertureLensLauncher`;
  - `overlay/ApertureFrameworksBaseOverlay.apk`. This overlay sets
    `config_defaultQrCodeComponent` to Aperture's QR activity.
- Each path becomes an overlayfs whiteout while the module is enabled.
- On crDroid they are added even when the path is already hidden by a running copy
  of the module, for updates.
- Nothing in crDroid pins Aperture: SystemUI's `config_cameraGesturePackage` is
  empty. So the OnePlus camera becomes the resolver for:
  - the launcher icon;
  - the power-button double press;
  - the lockscreen shortcut (`STILL_IMAGE_CAMERA_SECURE`);
  - `IMAGE_CAPTURE` and `VIDEO_CAPTURE`.

## 4. HealthMonitor abort off

**Symptom:** after the Settings QR scanner (a camera API1 client, routed by the
wrapper straight to Qualcomm's HAL) had used the camera, the OnePlus layer's
HealthMonitor aborted the camera provider:

```
pid: 1848, name: OplusHMonitor  >>> /vendor/bin/hw/vendor.qti.camera.provider-service_64 <<<
Abort message: 'inuse 0x42 rgltr_enabled 13 (retries:3)'
  OemLayer::HealthMonitor::CameraExtensionMonitorCheck(int)  camera.oemlayer.healthmonitor.so
```

**Fix:** the installer's existing `CameraHWConfiguration.config` copy also gets
`AllowOplusHealthMoniterAbort = FALSE`.
- It is a same-length edit: one space fewer before `=`.
- It is applied as a second `patch_copy` segment of the face-detection fix, so
  `refresh_fixes` keeps it after ROM updates.
- The monitor still runs and logs. It just no longer kills the provider.

## 5. Updates under NoMount

**Problem:** `rom_src` reads the ROM's own `/odm` file from a second read-only
mount of the odm device. Under the NoMount metamodule that mount shows the
module's files too. On an update the layer copy was then made from the
module's wrapper, so the camera layer was left unwrapped ("LineageOS's camera
layer could not be read").

**Fix:** if the second mount's file is byte-identical to the installed module's
copy, `rom_src` falls through to the installed module's saved copy of the ROM
file. That fallback already existed for when no second mount is possible.

## Not camera, but seen on the same phone

The lockscreen PIN is rejected for about a minute after every boot on crDroid 13.1.
- **Cause:** the eSE is not working on this firmware ("secure element reader eSE
  not found"). NXP's StrongBox HAL then fails keystore2's shared-secret negotiation
  60 times before falling back, and Gatekeeper cannot verify until it does.
- **Relation to this module:** none.
- **Workaround:** a separate tiny module uses those 60 attempts up at
  `post-fs-data`.
