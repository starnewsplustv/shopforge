"""Build ShopForge Viewer as a debug-signed APK with the Android SDK tools directly (no Gradle).

Run from this folder:  python build_apk.py
Needs: JDK 17 (javac, keytool), Android SDK with build-tools (aapt2, d8, zipalign,
apksigner) and a platform android.jar. The SDK is found from ANDROID_HOME,
ANDROID_SDK_ROOT, %LOCALAPPDATA%\\Android\\Sdk or ~/Android/Sdk.
Output: build/shopforge-viewer.apk
"""
import os, pathlib, shutil, subprocess, sys, zipfile

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "build"
WIN = os.name == "nt"


def sdk_root():
    for c in (os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),
              os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk")):
        if c and pathlib.Path(c, "build-tools").is_dir():
            return pathlib.Path(c)
    sys.exit("Android SDK not found: set ANDROID_HOME")


def newest(folder, prefix=""):
    def key(p):
        return [int(x) if x.isdigit() else 0 for x in p.name.replace(prefix, "").replace("-", ".").split(".")]
    items = sorted((p for p in folder.iterdir() if p.name.startswith(prefix)), key=key)
    if not items:
        sys.exit(f"nothing under {folder}")
    return items[-1]


def tool(folder, name):
    for ext in ((".exe", ".bat", "") if WIN else ("",)):
        p = folder / (name + ext)
        if p.exists():
            return str(p)
    sys.exit(f"{name} not found in {folder}")


def jdk(name):
    home = os.environ.get("JAVA_HOME")
    if home:
        p = pathlib.Path(home, "bin", name + (".exe" if WIN else ""))
        if p.exists():
            return str(p)
    p = shutil.which(name)
    if not p:
        sys.exit(f"{name} not found: put JDK 17's bin on PATH or set JAVA_HOME")
    return p


def run(*cmd):
    print(">", " ".join(map(str, cmd)))
    subprocess.run([str(c) for c in cmd], check=True)


sdk = sdk_root()
bt = newest(sdk / "build-tools")
jar = newest(sdk / "platforms", "android-") / "android.jar"
print("build-tools", bt.name, "| platform", jar.parent.name)

if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "classes").mkdir(parents=True)
(OUT / "dex").mkdir()

run(tool(bt, "aapt2"), "link", "-o", OUT / "base.apk", "--manifest", HERE / "AndroidManifest.xml",
    "-I", jar, "-A", HERE / "assets", "--min-sdk-version", "24", "--target-sdk-version", "35",
    "--version-code", "1", "--version-name", "0.1")
run(jdk("javac"), "--release", "11", "-classpath", jar, "-d", OUT / "classes",
    *sorted((HERE / "src").rglob("*.java")))
run(tool(bt, "d8"), "--release", "--min-api", "24", "--lib", jar, "--output", OUT / "dex",
    *sorted((OUT / "classes").rglob("*.class")))
with zipfile.ZipFile(OUT / "base.apk", "a", zipfile.ZIP_DEFLATED) as z:
    z.write(OUT / "dex" / "classes.dex", "classes.dex")
run(tool(bt, "zipalign"), "-f", "-p", "4", OUT / "base.apk", OUT / "aligned.apk")

ks = HERE / "debug.keystore"
if not ks.exists():
    run(jdk("keytool"), "-genkeypair", "-keystore", ks, "-storepass", "android", "-keypass", "android",
        "-alias", "androiddebugkey", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
        "-dname", "CN=Android Debug,O=Android,C=US")
apk = OUT / "shopforge-viewer.apk"
run(tool(bt, "apksigner"), "sign", "--ks", ks, "--ks-pass", "pass:android", "--key-pass", "pass:android",
    "--out", apk, OUT / "aligned.apk")
run(tool(bt, "apksigner"), "verify", apk)
print("\nBuilt", apk)
print("Install:  adb install -r", apk)
