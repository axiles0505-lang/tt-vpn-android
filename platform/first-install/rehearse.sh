#!/bin/bash
# Disposable CI ONLY. Synthetic trust bundle scoped to the installer's mount namespace.
set -euo pipefail
[[ "$GITHUB_ACTIONS:$RUNNER_ENVIRONMENT" == "true:github-hosted" && $(id -u) != 0 && $(cat /proc/1/comm) == systemd ]]
k=$(realpath "$1"); h=probe.tt-pilot-ci.net; x=$(mktemp -d)
p=(/usr/bin/python3 -I -B "$k/first_start.py"); out="$x/layout"
"${p[@]}" prepare --approved-host "$h" --new-dir "$out"
[[ $(cat "$out/SOURCE_COMMIT") == c91fe69ef1a169548ce86d105b6907049cb47071 ]]
(cd "$out" && sha256sum --strict -c SHA256SUMS)
grep -Fq " --origin https://$h " "$out/tt-vpn-private-pilot.service"
if "${p[@]}" prepare --approved-host "$h" --new-dir "$out"; then exit 1; fi
if "${p[@]}" prepare --approved-host 'x.invalid;bad' --new-dir "$x/never"; then exit 1; fi
[[ ! -e "$x/never" ]]
cp -a "$k" "$x/tampered"; printf X >> "$x/tampered/"*.tar
if python3 -I -B "$x/tampered/first_start.py" prepare --approved-host "$h" --new-dir "$x/bad"; then exit 1; fi
[[ ! -e "$x/bad" ]]
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends nginx python3-venv
# Hosted image makes /opt group-writable for tool caches; model a fresh Ubuntu
# directory on this disposable CI VM, never weaken the installer's ownership rule.
sudo chown root:root /opt; sudo chmod 0755 /opt
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin tt-vpn-pilot
live=/etc/letsencrypt/live/$h
sudo mkdir -p "$live"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=isolated-CI-CA -addext basicConstraints=critical,CA:TRUE \
   -keyout "$x/ca.key" -out "$x/ca.pem" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$h" -keyout "$x/leaf.key" -out "$x/leaf.csr" >/dev/null 2>&1
printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$h" > "$x/extensions"
openssl x509 -req -in "$x/leaf.csr" -CA "$x/ca.pem" -CAkey "$x/ca.key" -CAcreateserial -days 1 \
   -extfile "$x/extensions" -out "$x/leaf.pem"
cat "$x/leaf.pem" "$x/ca.pem" > "$x/chain.pem"
sudo install -m 0644 "$x/chain.pem" "$live/fullchain.pem"
sudo install -m 0600 "$x/leaf.key" "$live/privkey.pem"
if sudo "${p[@]}" install-stopped --approved-host "$h"; then exit 1; fi
[[ ! -e /opt/tt-vpn-pilot && ! -e /etc/tt-vpn-pilot ]]
# No test CA added to host trust; bind it only for one isolated process group.
sudo unshare --mount --propagation private /bin/bash -euc \
  'mount --bind "$1" /etc/ssl/certs/ca-certificates.crt; shift; exec "$@"' sh "$x/ca.pem" "${p[@]}" install-stopped --approved-host "$h"
[[ -f /etc/systemd/system/tt-vpn-private-pilot.service && ! -e /etc/nginx/conf.d/tt-vpn-private-pilot.conf ]]
! systemctl is-active --quiet tt-vpn-private-pilot.service
[[ ! -e /var/lib/tt-vpn-pilot ]]
if sudo "${p[@]}" install-stopped --approved-host "$h"; then exit 1; fi
sudo systemctl daemon-reload; sudo systemctl start tt-vpn-private-pilot
# The package's real edge configuration, with ONLY listen address changed for loopback.
sed 's/listen 443 ssl;/listen 127.0.0.1:18443 ssl;/' /opt/tt-vpn-pilot/edge.conf > "$x/edge.conf"
printf 'pid %s/edge.pid; error_log stderr; events {} http { include %s/edge.conf; }\n' "$x" "$x" > "$x/nginx.conf"
sudo nginx -t -c "$x/nginx.conf"; sudo nginx -c "$x/nginx.conf"
url="https://$h:18443"; cu=(curl --noproxy '*' --cacert "$x/ca.pem" --resolve "$h:18443:127.0.0.1" --max-time 3 -sS)
for n in {1..20}; do
  if "${cu[@]}" -f -H "Host: $h" "$url/pilot/" > "$x/actual" && grep -q '<html' "$x/actual"; then break; fi; sleep 1
done
grep -q '<html' "$x/actual"
[[ $("${cu[@]}" -H "Host: $h" -o /dev/null -w '%{http_code}' "$url/v1/me/checkout") == 404 ]]
[[ $("${cu[@]}" -H "Host: other.tt-pilot-ci.net" -o /dev/null -w '%{http_code}' "$url/pilot/") == 421 ]]
[[ $(sudo stat -c '%U:%a' /var/lib/tt-vpn-pilot/private-pilot.sqlite) == tt-vpn-pilot:600 ]]
sudo nginx -c "$x/nginx.conf" -s quit
sudo systemctl stop tt-vpn-private-pilot
echo 'PASS: offline first install / repeat refusal / unsigned trust rejected / real service and TLS edge returned site only on loopback'
