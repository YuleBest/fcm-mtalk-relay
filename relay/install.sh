#!/bin/sh
# Install the FCM mtalk relay on a systemd Linux server. Run as root.
# Usage: sudo ./install.sh [allow-cidr ...]
#   e.g. sudo ./install.sh 203.0.113.0/24
set -eu

cd "$(dirname "$0")"

install -d /opt/fcm-relay
install -m 0755 fcm-relay.py /opt/fcm-relay/fcm-relay.py
install -m 0644 fcm-relay.service /etc/systemd/system/fcm-relay.service

if [ "$#" -gt 0 ]; then
    allow=$(printf '%s,' "$@" | sed 's/,$//')
    sed -i "s|^# Environment=FCM_RELAY_ALLOW=.*|Environment=FCM_RELAY_ALLOW=$allow|" \
        /etc/systemd/system/fcm-relay.service
    echo "allowlist set to: $allow"
fi

systemctl daemon-reload
systemctl enable --now fcm-relay
systemctl --no-pager status fcm-relay | head -5
echo
echo "Done. Remember to open TCP 5228-5230 in your cloud security group / firewall."
echo "Logs: journalctl -u fcm-relay -f"
