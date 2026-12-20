#!/usr/bin/env bash
set -euo pipefail
[[ "$(grep -Ec '^Cap(Inh|Prm|Eff|Amb):[[:space:]]+0+$' /proc/self/status)" == 4 ]]
[[ -z "$(ip -4 route show default)" && -z "$(ip -6 route show default)" ]]
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$JAVA_HOME/bin:$PATH"
python3 -B -c 'from exercise import modem_loopback; modem_loopback()'
trap 'adb emu kill >/dev/null 2>&1 || true; adb kill-server || true' EXIT
# Use the same disposable emulator home as start_avd.sh. Request the
# virtual modem even when it is off in the image's guest feature defaults.
mkdir -p "$RUNNER_TEMP/tt-android"
printf 'ModemSimulator = on\n' > "$RUNNER_TEMP/tt-android/advancedFeatures.ini"
bash ../../qa/start_avd.sh
avd="$RUNNER_TEMP/tt-android/avd/tt_smoke.avd"
image="$ANDROID_HOME/system-images/android-35/google_apis/x86_64"
for location in "$image/data/misc" "$avd"; do
  if [[ -s "$location/modem_simulator/iccprofile_for_sim0.xml" ]]; then
    echo 'Emulated SIM profile present'
  else
    echo 'Emulated SIM profile missing'
  fi
done
grep -Ei '^ModemSimulator *= *(on|off|default)$' "$image/advancedFeatures.ini" || true
grep -Eo 'Android emulator version [0-9.]+' "$RUNNER_TEMP/avd.log" | head -1 || true
python3 -Bu exercise.py "$RUNNER_TEMP/companion" "$RUNNER_TEMP/tt-probe/probe.apk"
