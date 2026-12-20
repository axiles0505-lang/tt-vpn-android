#!/usr/bin/env bash
set -euo pipefail
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$JAVA_HOME/bin:$PATH"
python3 -B -c 'from exercise import isolated; isolated()'
trap 'adb emu kill >/dev/null 2>&1 || true; adb kill-server || true' EXIT
bash ../../qa/start_avd.sh
grep -Ei '^(hw.gsmModem|hw.telephony|hw.radio|hw.device.name) *=' \
  "$RUNNER_TEMP/tt-android/avd/tt_smoke.avd/hardware-qemu.ini" || true
grep -Ei '^(ModemSimulator|.*Telephony|.*Cellular) *=' "$ANDROID_HOME/emulator/lib/advancedFeatures.ini" || true
grep -Eo 'Android emulator version [0-9.]+' "$RUNNER_TEMP/avd.log" | head -1 || true
python3 -Bu exercise.py "$RUNNER_TEMP/companion" "$RUNNER_TEMP/tt-probe/probe.apk"
