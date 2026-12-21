#!/usr/bin/env bash
# One disposable, testOnly app. Its signing material never leaves RUNNER_TEMP.
set -euo pipefail
umask 077
dir="$RUNNER_TEMP/tt-probe"
mkdir "$dir" "$dir/dex" "$dir/classes"
tools="$ANDROID_HOME/build-tools/35.0.0"
api="$ANDROID_HOME/platforms/android-35/android.jar"
# javac needs the JDK's LambdaMetafactory. android.jar provides the Android
# types on the class path, then d8 handles the lambda for the target runtime.
javac --release 8 -classpath "$api" -d "$dir/classes" Probe.java Takeover.java Widgets.java
"$tools/d8" --min-api 31 --lib "$api" --output "$dir/dex" "$dir/classes/com/ttvpn/tunnelprobe/"*.class
"$tools/aapt2" link -I "$api" --manifest AndroidManifest.xml -o "$dir/raw.apk"
(cd "$dir/dex"; zip -q -0 ../raw.apk classes.dex)
"$tools/zipalign" -f 4 "$dir/raw.apk" "$dir/aligned.apk"
export PROBE_PASS
PROBE_PASS=$(openssl rand -hex 20)
trap 'rm -f "$dir/throwaway.p12"; unset PROBE_PASS' EXIT
keytool -genkeypair -keystore "$dir/throwaway.p12" -storetype PKCS12 \
    -storepass:env PROBE_PASS -keyalg RSA -keysize 2048 -validity 1 -alias probe \
    -dname "CN=Disposable CI probe" -noprompt
"$tools/apksigner" sign --ks "$dir/throwaway.p12" --ks-pass env:PROBE_PASS \
    --out "$dir/probe.apk" "$dir/aligned.apk"
"$tools/apksigner" verify "$dir/probe.apk"
