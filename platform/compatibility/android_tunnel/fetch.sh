#!/usr/bin/env bash
# Never substitute the most recent successful build of a different version.
set -euo pipefail
sha=$(git log -1 --format=%H -- ../../client ../../../.github/workflows/android-smart-routing.yml)
[[ "$sha" =~ ^[0-9a-f]{40}$ ]]
echo "Required Android revision $sha"
for _ in {1..100}; do
  run=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs?head_sha=$sha&per_page=30" --jq \
    '[.workflow_runs[] | select(.path==".github/workflows/android-smart-routing.yml" and .head_branch=="tt-vpn-android-rc" and .event=="push")] | first | select(.!=null) | [.id,.status,.conclusion] | @tsv')
  if [[ -n "$run" ]]; then
    read -r id status result <<< "$run"
    if [[ "$status" == completed ]]; then
      test "$result" = success
      echo "Using preview run $id"
      gh run download "$id" --repo "$GITHUB_REPOSITORY" -n tt-vpn-android-x64-emulator-only -D "$RUNNER_TEMP/companion"
      break
    fi
  fi
  sleep 20
done
app=$(PYTHONPATH=../../qa python3 -B -c 'import android_smoke; print(android_smoke.APP)')
[[ "$app" =~ ^com\.ttvpn\.platform\.preview([0-9]+)$ ]]
slot="${BASH_REMATCH[1]}"
cd "$RUNNER_TEMP/companion"
apk=build/app/outputs/flutter-apk/app-release.apk
grep -Ex '[0-9a-f]{64}  build/app/outputs/flutter-apk/app-release[.]apk' emulator.sha256 | sha256sum --check --strict -
tools="$ANDROID_HOME/build-tools/35.0.0"
"$tools/apksigner" verify --verbose --print-certs "$apk"
"$tools/aapt" dump badging "$apk" > metadata.txt
grep -F "package: name='$app' versionCode='$slot' " metadata.txt
grep -Fx "application-label:'TT VPN Test $slot'" metadata.txt
grep -E "^native-code: 'x86_64'[[:space:]]*$" metadata.txt
