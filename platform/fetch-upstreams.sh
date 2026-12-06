#!/usr/bin/env bash
# Fetch reference sources only; no build, install or deployment.
set -euo pipefail

root="${1:-$PWD/platform-workspace}"
mkdir -p "$root"
root="$(cd "$root" && pwd)"

fetch_source() {
  local name="$1" url="$2" revision="$3"
  local dest="$root/$name"
  if [[ ! -e "$dest" ]]; then
    git init "$dest"
    git -C "$dest" remote add origin "$url"
  fi
  [[ -d "$dest/.git" ]] || { echo "Not a Git checkout: $dest" >&2; return 1; }
  [[ "$(git -C "$dest" remote get-url origin)" == "$url" ]] || { echo "Unexpected remote: $dest" >&2; return 1; }
  [[ -z "$(git -C "$dest" status --porcelain)" ]] || { echo "Local changes present: $dest" >&2; return 1; }
  git -C "$dest" fetch --depth 1 origin "$revision"
  [[ "$(git -C "$dest" rev-parse FETCH_HEAD)" == "$revision" ]] || { echo "Revision mismatch" >&2; return 1; }
  git -C "$dest" checkout --detach "$revision"
  printf '%s %s\n' "$name" "$(git -C "$dest" rev-parse HEAD)"
}

fetch_source karing https://github.com/KaringX/karing.git abe1aad041e4e7188816b6f8be8ed63c057a55e7
fetch_source remnawave https://github.com/remnawave/panel.git 4bb843e754d7084633ce603061c3821b73d81de3
fetch_source remnashop https://github.com/remnashop/remnashop.git 8a1c0301cacce0f59d8b8c81dd50e870d2fd37bb

echo "Source checkout complete. Do not deploy before dependency and licensing review."
