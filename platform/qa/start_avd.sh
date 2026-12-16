#!/usr/bin/env bash
# Start one isolated CI device. avdmanager and emulator can otherwise choose
# different default configuration directories on the same hosted runner.
set -euo pipefail
: "${RUNNER_TEMP:?Missing temporary directory}" "${ANDROID_HOME:?Missing Android SDK}"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
export ANDROID_USER_HOME="$RUNNER_TEMP/tt-android"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
mkdir -p "$ANDROID_AVD_HOME"
device=tt_smoke
image='system-images;android-35;google_apis;x86_64'
storage="$ANDROID_AVD_HOME/$device.avd"
ini="$ANDROID_AVD_HOME/$device.ini"
printf 'no\n' | avdmanager create avd --name "$device" --path "$storage" --package "$image" --device pixel_4
if [[ ! -s "$storage/config.ini" ]]; then
  echo 'avdmanager did not create an Android device configuration' >&2
  exit 1
fi
# Some Android command-line releases store the pointer under XDG_CONFIG_HOME
# even with an explicit data directory. Only point to the device just created.
if [[ ! -s "$ini" ]]; then
  printf 'avd.ini.encoding=UTF-8\npath=%s\ntarget=android-35\n' "$storage" > "$ini"
fi
if ! emulator -list-avds | grep -Fx "$device"; then
  echo 'The emulator cannot locate the isolated test device' >&2
  exit 1
fi
adb start-server
emulator -avd "$device" -no-window -no-audio -no-snapshot -no-boot-anim \
    -gpu swiftshader -cores 2 -memory 3072 > "$RUNNER_TEMP/avd.log" 2>&1 &
pid=$!
for _ in {1..120}; do
  if ! kill -0 "$pid" 2>/dev/null; then
    echo 'Emulator exited before boot' >&2
    tail -30 "$RUNNER_TEMP/avd.log"
    exit 1
  fi
  if [[ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
    adb shell input keyevent 82
    adb shell wm dismiss-keyguard
    adb shell getprop ro.product.cpu.abilist
    exit 0
  fi
  sleep 2
done
tail -30 "$RUNNER_TEMP/avd.log"
exit 1
