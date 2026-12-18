#!/usr/bin/env bash
# Retry the download before boot only. Never replay a device action or a
# failed verification. sdkmanager still selects and verifies the SDK image.
set -euo pipefail
: "${RUNNER_TEMP:?Missing temporary directory}"
log="$RUNNER_TEMP/sdk.log"
for attempt in 1 2 3; do
  if sdkmanager --install 'emulator' 'platform-tools' \
        'system-images;android-35;google_apis;x86_64' >"$log" 2>&1; then
    exit 0
  else
    status=$?
  fi
  if (( attempt == 3 )) || ! grep -Eiq 'Premature EOF|Connection reset|Read timed out|Connect timed out' "$log"; then
    echo "Android SDK installation failed on attempt $attempt (status $status)" >&2
    exit "$status"
  fi
  echo "Android SDK transfer interrupted on attempt $attempt, retrying" >&2
  sleep "$((attempt * 5))"
done
