#!/usr/bin/env bash
# Builds s9capture.apk from source using the Android SDK build-tools + Liberica JDK.
set -euo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'

HERE="C:/Users/dungl/OneDrive/Desktop/Development/tools2/s9tool/s9tool/tools/s9capture"
SDK="C:/Users/dungl/AppData/Local/Android/Sdk"
BT="$SDK/build-tools/35.0.0"
ANDROID_JAR="$SDK/platforms/android-36/android.jar"
JDK="C:/Users/dungl/OneDrive/Desktop/Development/tools2/.pchanger-java11/PFiles/BellSoft/LibericaJDK-11-Full"
export JAVA_HOME="$JDK"
export PATH="$JDK/bin:$PATH"

OUT="$HERE/build"
rm -rf "$OUT"; mkdir -p "$OUT/classes" "$OUT/dex"

echo "[1/6] aapt2 link (manifest -> base.apk)"
"$BT/aapt2.exe" link -I "$ANDROID_JAR" --manifest "$HERE/AndroidManifest.xml" \
    --min-sdk-version 24 --target-sdk-version 32 -o "$OUT/base.apk"

echo "[2/6] javac"
"$JDK/bin/javac.exe" -classpath "$ANDROID_JAR" -d "$OUT/classes" \
    "$HERE/src/vn/local/s9capture/MainActivity.java"

echo "[3/6] d8 (classes -> dex)"
"$BT/d8.bat" --min-api 24 --lib "$ANDROID_JAR" --output "$OUT/dex" \
    "$OUT/classes/vn/local/s9capture/"*.class

echo "[4/6] add classes.dex into apk"
( cd "$OUT/dex" && "$JDK/bin/jar.exe" uf "$OUT/base.apk" classes.dex )

echo "[5/6] zipalign"
"$BT/zipalign.exe" -f 4 "$OUT/base.apk" "$OUT/aligned.apk"

echo "[6/6] sign"
KS="$HERE/debug.keystore"
if [ ! -f "$KS" ]; then
    "$JDK/bin/keytool.exe" -genkeypair -keystore "$KS" -storepass android -keypass android \
        -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=S9Capture,O=s9tool"
fi
"$BT/apksigner.bat" sign --ks "$KS" --ks-pass pass:android --key-pass pass:android \
    --min-sdk-version 24 --out "$OUT/s9capture.apk" "$OUT/aligned.apk"

echo "DONE: $OUT/s9capture.apk"
