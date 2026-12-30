#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
addresses=''
PORTAL_BIND_ADDRESS=127.0.0.1
PORTAL_HOSTS=localhost,127.0.0.1
case "$#:${1:-}" in
  0:) ;;
  1:--lan)
    PORTAL_BIND_ADDRESS=0.0.0.0
    PORTAL_HOSTS="$PORTAL_HOSTS,$(hostname)"
    case "$(uname -s)" in
      Darwin)
        interface=$(route -n get default 2>/dev/null | awk '/interface:/{print $2; exit}')
        if [ -n "$interface" ]; then addresses=$(ipconfig getifaddr "$interface" 2>/dev/null || true); fi
        ;;
      Linux)
        interface=$(ip -4 route show default 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="dev") {print $(i+1);exit}}')
        if [ -n "$interface" ]; then addresses=$(ip -o -4 addr show dev "$interface" scope global | awk '{split($4,a,"/");print a[1]}'); fi
        ;;
    esac
    for address in $addresses; do PORTAL_HOSTS="$PORTAL_HOSTS,$address"; done
    ;;
  *) echo 'Usage: start-portable.sh [--lan]' >&2; exit 1 ;;
esac
export PORTAL_HOSTS PORTAL_BIND_ADDRESS
port=${PORTAL_PORT:-8080}
docker info --format '{{.ServerVersion}}'
docker compose run --build --rm setup
docker compose up --build --wait --wait-timeout 120
printf 'This computer: http://127.0.0.1:%s/\n' "$port"
for address in $addresses; do printf 'Same-network devices: http://%s:%s/\n' "$address" "$port"; done
printf 'For a new portal, choose Create first administrator on the host and use the code in .portable/first-admin.txt.\n'
printf 'Stop safely: docker compose down (do not add --volumes).\n'
