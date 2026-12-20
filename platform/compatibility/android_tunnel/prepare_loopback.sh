#!/usr/bin/env bash
# Only in the disposable systemd network namespace. The Android emulator
# connects to its virtual modem over loopback with AI_ADDRCONFIG. With
# just 127.0.0.1 and ::1 glibc can reject both literal addresses.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ "$GITHUB_ACTIONS" == true && "$TT_TUNNEL_AVD" == tt_smoke && "$EUID" != 0 ]]
[[ "$(ip -o link show | cut -d: -f2)" == ' lo' ]]
[[ -z "$(ip -4 route show default)" && -z "$(ip -6 route show default)" ]]
ip -4 address add 192.0.2.1/32 dev lo noprefixroute
ip -6 address add 2001:db8::1/128 dev lo nodad noprefixroute
# Drop the temporary capability before loading any project or SDK code.
exec setpriv --inh-caps=-all --ambient-caps=-all --no-new-privs /bin/bash isolated.sh
