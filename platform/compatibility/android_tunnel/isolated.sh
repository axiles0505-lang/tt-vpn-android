#!/usr/bin/env bash
set -euo pipefail
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$JAVA_HOME/bin:$PATH"
python3 -B -c 'from exercise import isolated; isolated()'
trap 'adb emu kill >/dev/null 2>&1 || true; adb kill-server || true' EXIT
bash ../../qa/start_avd.sh
python3 -Bu exercise.py "$RUNNER_TEMP/companion" "$RUNNER_TEMP/tt-probe/probe.apk"
