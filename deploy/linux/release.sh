#!/bin/sh
# Run with sudo from a trusted release. Only switch between schema-compatible versions.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
base=/opt/ticket-portal
conf=/etc/ticket-portal
unit=ticket-portal.service

fail() { echo "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail 'Run as root.'
exec 9>"$conf/release.lock"
flock -n 9 || fail 'Another release switch is in progress.'
[ -L "$base/current" ] || fail 'Missing current release link.'
[ ! -e "$base/previous" ] || [ -L "$base/previous" ] || fail 'Expected a previous release link.'
current=$(readlink -e "$base/current")
case "$#:${1:-}" in
    2:update)
        case "$2" in ''|.*|*[!A-Za-z0-9_.-]*) fail 'Invalid release name.' ;; esac
        target=$base/releases/$2 ;;
    1:rollback)
        [ -L "$base/previous" ] || fail 'No saved release for rollback.'
        target=$(readlink -e "$base/previous") ;;
    *) fail 'Usage: release.sh update VERSION | release.sh rollback' ;;
esac
[ "$target" != "$current" ] || fail 'Release is already active.'
for release in "$current" "$target"; do
    [ "$(dirname "$release")" = "$base/releases" ] && [ -x "$release/.venv/bin/python" ] ||
        fail 'Expected a prepared release under the releases directory.'
done
unsafe=$(find "$base" "$base/releases" "$current" "$target" -maxdepth 0 \
    \( ! -type d -o ! -user root -o -perm /022 \) -print)
[ -z "$unsafe" ] || fail 'Require real root-owned directories without group or public write access.'

portal() (
    cd "$1" || exit 1
    shift
    runuser -u ticket-portal -- .venv/bin/python -B -m deploy.production --config "$conf/production.env" "$@"
)

portal "$target" verify
# Keep the boot guard in place on any failure before the switch completes.
touch "$conf/maintenance"
systemctl stop "$unit"
portal "$current" backup
portal "$target" publish
stage=$(mktemp -d "$base/.switch.XXXXXXXX")
ln -s "$current" "$stage/previous"
ln -s "$target" "$stage/current"
mv -Tf "$stage/previous" "$base/previous"
mv -Tf "$stage/current" "$base/current"
rmdir "$stage"

since=$(date +%s)
rm "$conf/maintenance"
status=0
if systemctl start "$unit"; then
    portal "$target" check --since "$since" || status=$?
    case "$status" in
        0) exit 0 ;;
        75) echo 'Backup in progress. Check health again after maintenance.' >&2; exit 75 ;;
    esac
fi
touch "$conf/maintenance"
systemctl stop "$unit"
fail 'Release failed health checks. Inspect the logs and use rollback to restore the previous release.'
