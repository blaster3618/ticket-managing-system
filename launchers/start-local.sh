#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
python=.venv/bin/python
if [ ! -x "$python" ] || [ ! -f .local/dev-env.sh ]; then
    echo 'Native setup is missing. Follow docs/native-install.md.' >&2
    exit 1
fi
. ./.local/dev-env.sh
export DJANGO_SETTINGS_MODULE=config.pilot DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
export PRIVATE_ATTACHMENT_ROOT="$PWD/private-attachments" PGCONNECT_TIMEOUT=5
set --
case "${PORTAL_LAN_HOST:-}" in
    '') ;;
    *[!a-zA-Z0-9.-]*) echo 'Use a LAN IPv4 address or hostname without a scheme or port.' >&2; exit 1 ;;
    *) export DJANGO_ALLOWED_HOSTS="$DJANGO_ALLOWED_HOSTS,$PORTAL_LAN_HOST"
       set -- --lan ;;
esac
"$python" manage.py check
"$python" manage.py migrate --check || { echo 'Check the database connection and apply pending migrations before starting.' >&2; exit 1; }
"$python" scripts/weekly_backup.py --runtime . --check-config
echo 'Starting Ticket Support System at http://127.0.0.1:8080/ (Ctrl+C to stop)'
if [ "$#" -gt 0 ]; then echo "Same-network devices: http://$PORTAL_LAN_HOST:8080/"; fi
"$python" -u scripts/local_runtime.py --runtime . --parent-pid "$$" "$@"
exit $?
