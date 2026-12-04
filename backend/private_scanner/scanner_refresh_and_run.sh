#!/bin/sh
# Start the service even during a transient CDN outage; uploads remain blocked
# by the existing scanner freshness and verdict checks until signatures recover.
set -eu
config="$(mktemp /tmp/krafzen-freshclam.XXXXXX)"
chmod 600 "$config"
cat >"$config" <<'EOF'
DatabaseDirectory /var/lib/clamav
DatabaseMirror database.clamav.net
Checks 6
ConnectTimeout 20
ReceiveTimeout 60
EOF
refresh() {
    timeout 120 freshclam --config-file="$config" --stdout || {
        echo "ClamAV refresh unavailable; file processing remains fail-closed until a valid scan is possible." >&2
    }
}
# Freshclam runs as the same non-root owner of the database directory.
refresh
(
    while sleep 14400; do refresh; done
) &
updater=$!
trap 'kill "$updater" 2>/dev/null || true; rm -f "$config"' EXIT
# Run in the foreground as a supervised child and forward shutdown.
"$@" &
child=$!
trap 'kill -TERM "$child" "$updater" 2>/dev/null || true' TERM INT
wait "$child"
