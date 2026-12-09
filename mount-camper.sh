#!/usr/bin/env bash
# Run this ON THE POD. Mounts the ODROID's ~/Camper into the workspace folder
# over Tailscale, so the coding agent edits the real repo.
set -e
ODROID_TS="${ODROID_TS:?Set ODROID_TS to the ODROID tailscale IP, e.g. ODROID_TS=100.x.y.z ./mount-camper.sh}"
MNT="$(dirname "$0")/workspace"

command -v sshfs >/dev/null || { apt-get update && apt-get install -y sshfs; }
mkdir -p "$MNT"

# unmount a stale mount if present
fusermount -u "$MNT" 2>/dev/null || true

sshfs "morris@${ODROID_TS}:/home/morris/Camper" "$MNT" \
  -o reconnect,ServerAliveInterval=15,ServerAliveCountMax=3,allow_other

echo "Mounted ODROID ~/Camper -> $MNT"
ls "$MNT"
