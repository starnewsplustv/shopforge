# ShopForge Viewer for Android (offline)

- `shopforge-viewer-offline.html`: the ShopForge 3D model viewer as one file with three.js 0.187.0
  (the version apps/web pins) inside. Nothing loads from the internet. Opens in any phone browser.
- `android/`: a small WebView app that shows that page full screen from its assets.
  `android/assets/index.html` is a copy of the page above.
- `tools/build_offline.py`: rebuilds the page from the viewer source and the unpacked three npm package.
- `tools/three-LICENSE.txt`: three.js MIT license.

## Build and install (on the PC the phone is paired with)

```
cd android
python build_apk.py
adb install -r build/shopforge-viewer.apk
```

`build_apk.py` uses aapt2, d8, zipalign and apksigner from the newest build-tools, the newest
platform's android.jar, and javac/keytool from JDK 17. No Gradle. It makes a debug keystore beside
itself on first run and signs with it. App id: com.lawless.shopforge.viewer, min Android 7.0 (API 24).

Test parts only (synthetic plate and drip pan); no client data.
