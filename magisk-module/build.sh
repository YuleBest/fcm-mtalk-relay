#!/bin/sh
# Build a flashable Magisk/KernelSU module zip with your relay server's IP.
# Usage: ./build.sh <your-server-ip>
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: $0 <your-server-ip>" >&2
    exit 1
fi
IP="$1"
cd "$(dirname "$0")"

OUT="fcm-mtalk-relay-hosts.zip"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

cp -r module.prop system META-INF "$TMP/"
sed -i "s/YOUR_SERVER_IP/$IP/g" "$TMP/system/etc/hosts"

rm -f "$OUT"
(cd "$TMP" && zip -qr "$OLDPWD/$OUT" module.prop system META-INF)
echo "built $OUT pointing mtalk*.google.com -> $IP"
echo "Flash it in Magisk/KernelSU, reboot, then check push with VPN off."
