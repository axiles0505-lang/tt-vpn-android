#!/usr/bin/env bash
# CI-only: use systemd PID 1 on a disposable GitHub-hosted VM, never on a pilot host.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $(id -u) != 0 ]]
[[ $(cat /proc/1/comm) == systemd ]]
archive=$(realpath "$1")
venv=$(realpath "$2")
root=$(sudo mktemp -d /run/tt-pilot-ci-XXXXXXXX)
name=${root##*/}
unit=$name.service
unitfile=/run/systemd/system/$unit
state=/var/lib/$name
sudo chown "$(id -u):$(id -g)" "$root"
[[ ! -e "$unitfile" && ! -e "$state" ]]
cleanup() {
  if [[ -f "$unitfile" ]]; then
    sudo systemctl stop "$unit" || true
    sudo systemctl clean --what=state "$unit" || true
    sudo rm -f -- "$unitfile"
    sudo systemctl daemon-reload
  fi
  find "$root" -mindepth 1 -delete
  sudo rmdir "$root"
}
trap cleanup EXIT
umask 077
tar -xf "$archive" -C "$root" --no-same-owner
(cd "$root" && sha256sum --strict --check SHA256SUMS)
cp -a "$venv" "$root/venv"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=tt-pilot-backend.internal \
  -addext subjectAltName=DNS:tt-pilot-backend.internal -keyout "$root/backend-key.pem" \
  -out "$root/backend-chain.pem" >/dev/null 2>&1
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
# Only install a unique temporary unit under /run. Preserve the shipped sandbox
# and StateDirectory initialization. Package paths cannot depend on the CI user's home.
sed -e "s|/opt/tt-vpn-pilot|$root|g" -e "s|/etc/tt-vpn-pilot|$root|g" \
    -e "s|/var/lib/tt-vpn-pilot|$state|g" -e "s|^StateDirectory=tt-vpn-pilot$|StateDirectory=$name|" \
    -e "s|^User=tt-vpn-pilot$|User=$(id -un)|" -e "s|^Group=tt-vpn-pilot$|Group=$(id -gn)|" \
    -e "/^ExecStart=/s|$| --port $port|" "$root/platform/billing/tt-vpn-private-pilot.service" > "$root/$unit"
sudo systemd-analyze verify "$root/$unit"
sudo install -m 0644 "$root/$unit" "$unitfile"
sudo systemctl daemon-reload
sudo systemctl start "$unit"
url="https://tt-pilot-backend.internal:$port/pilot/"
curl --fail --silent --show-error --retry 8 --retry-connrefused --retry-max-time 15 \
  --max-time 3 --noproxy '*' --cacert "$root/backend-chain.pem" \
  --resolve "tt-pilot-backend.internal:$port:127.0.0.1" \
  -H 'Host: pilot.example.invalid' "$url" > "$root/result.html"
grep -q '<html' "$root/result.html"
[[ $(stat -c '%u:%a' "$state") == "$(id -u):700" ]]
[[ $(stat -c '%u:%a' "$state/private-pilot.sqlite") == "$(id -u):600" ]]
sudo systemctl is-active --quiet "$unit"
echo 'PASS: fresh systemd-managed website served /pilot/ and created service-owned 0700 state / 0600 database'
