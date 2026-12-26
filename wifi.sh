#!/bin/sh
set -eu
cd "$(dirname "$0")"
case "${1:-on}" in
  off)
    docker compose -f docker-compose.yml up -d --wait
    echo "Resolve is available only on this Mac at http://localhost:3000"
    exit 0
    ;;
  on) ;;
  *) echo 'Usage: ./wifi.sh [on|off]' >&2; exit 2 ;;
esac
device=$(networksetup -listallhardwareports | awk '/Hardware Port: Wi-Fi/{getline;print $2;exit}')
RESOLVE_WIFI_IP=$(ipconfig getifaddr "${device:-en0}" || true)
case "$RESOLVE_WIFI_IP" in
  10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
  *) echo 'Connect to a trusted Wi-Fi network with a private IPv4 address.' >&2; exit 1 ;;
esac
export RESOLVE_WIFI_IP
docker compose -f docker-compose.yml -f compose.lan.yml up -d --wait
echo "Open http://$RESOLVE_WIFI_IP:3000/login on the same trusted Wi-Fi."
