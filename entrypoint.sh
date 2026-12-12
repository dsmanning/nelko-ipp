#!/bin/sh
set -eu
model=${NELKO_MODEL:-pm230}
case "$model" in
  pm230|pm270) ;;
  *) echo "ERROR: unsupported printer model: $model" >&2; exit 1 ;;
esac
pm230-print --check-output
address=${IPP_ADDRESS:?set IPP_ADDRESS to the Docker host LAN IPv4 address}
port=${IPP_PORT:-631}
python -c 'import ipaddress, sys; ipaddress.IPv4Address(sys.argv[1]); port = int(sys.argv[2]); assert 1 <= port <= 65535' "$address" "$port"
mkdir -p /tmp/ipp-config/print
cp "/etc/nelko/$model.conf" "/tmp/ipp-config/print/$model.conf"
if [ "$model" = pm270 ]; then
    # Keep the queue identity stable across container rebuilds.
    python - "$address" "$port" >> /tmp/ipp-config/print/pm270.conf <<'PYUUID'
import sys
import uuid

uri = f"ipp://{sys.argv[1]}:{int(sys.argv[2])}/ipp/print/pm270"
print("Attr uri printer-uuid", uuid.uuid5(uuid.NAMESPACE_URL, uri).urn)
PYUUID
fi
cat > /tmp/ipp-config/system.conf <<CONFIG
Listen $address:$port
DefaultPrinter $model
LogLevel Info
LogFile stderr
Encryption Never
CONFIG
if [ "$model" = pm270 ] && [ -z "${NELKO_CAPTURE_DIR:-}" ] && [ "${PM270_KEEPALIVE:-0}" = 1 ]; then
    (
        while sleep 60; do
            timeout -k 1 10 python -c 'from nelko_ipp.output import keepalive; keepalive()' ||
                echo "PM270 idle check failed" >&2
        done
    ) &
fi
exec /usr/local/bin/ippserver --no-dns-sd --no-web-forms -C /tmp/ipp-config
