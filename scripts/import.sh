#!/bin/sh
# Run the IPB import: starts the import database, waits until it's ready,
# runs the import, then stops the database again.
#
#   cd ~/forums
#   ./scripts/import.sh                    # everything except copying files
#   ./scripts/import.sh members events     # only these steps
#
# Steps: groups members forums topics posts edits polls attachments messages pages
#        gallery downloads emoticons events reactions motd follows ignored reads moderation
#        donations files recount
# Checking every upload takes a while, so the "files" step only runs when you
# name it, and then it reads /ipb-uploads (and /ipb-downloads for the
# Downloads add-on).
#
# Settings, read from .env (or the environment). IPB_PREFIX and OLD_URLS can
# also be set in the admin (Site settings); .env wins when both are set:
#   IPB_PREFIX=ipb_      IPB's table prefix (sql_tbl_prefix in conf_global.php)
#   OLD_URLS="https://example.com/forums http://example.com/forums"
#                        the old forum's addresses, so links to it inside posts
#                        point at the new forum
#   IPB_ADDONS="gallery pages downloads"
#                        IPB add-on apps to import (default: all of them; one
#                        that isn't installed is skipped anyway). "none" skips all.
#                        The Gallery and Downloads also follow the admin's
#                        Optional sections page (import or not, copy files or
#                        leave them in IPB's folder).
#   IPB_ADDON_FILES="gallery pages downloads"
#                        add-ons whose files the "files" step copies (default:
#                        the same as IPB_ADDONS). "none" copies only forum files.
set -eu

cd "$(dirname "$0")/.."
COMPOSE="${COMPOSE:-podman compose -f compose.prod.yaml}"

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nIMPORT STOPPED: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || fail "run this as the user that runs the forum, not root."
[ -f .env ] || fail "no .env file here. Run this from the forums folder (cd ~/forums)."

env_value() { sed -n "s/^$1=//p" .env | tail -n 1 | sed 's/^"\(.*\)"$/\1/'; }
OLD_URLS="${OLD_URLS:-$(env_value OLD_URLS)}"
IPB_PREFIX="${IPB_PREFIX:-$(env_value IPB_PREFIX)}"
IPB_ADDONS="${IPB_ADDONS:-$(env_value IPB_ADDONS)}"
IPB_ADDON_FILES="${IPB_ADDON_FILES:-$(env_value IPB_ADDON_FILES)}"

# podman needs the mounted folders to exist (either may be a link).
for d in ipb-uploads ipb-downloads; do [ -e "$d" ] || [ -L "$d" ] || mkdir "$d"; done

say "Starting the IPB import database"
$COMPOSE --profile import up -d ipb-db

say "Waiting for it to be ready (loading a new dump can take several minutes)"
i=0
# Over TCP, so it only answers once the dump has loaded and the real server is up.
until $COMPOSE --profile import exec -T ipb-db mariadb-admin ping -h 127.0.0.1 -uipb -pipb --silent >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -lt 240 ] || fail "the import database isn't ready after 20 minutes. Check: $COMPOSE --profile import logs --tail 30 ipb-db"
  sleep 5
done
echo "Ready."

args=""
[ -z "$IPB_PREFIX" ] || args="--prefix $IPB_PREFIX"
for url in $OLD_URLS; do args="$args --old-url $url"; done
# "none" becomes an empty list; unset leaves the importer's default (all).
addon_list() { [ "$1" = none ] || printf '%s' "$1"; }
[ -z "$IPB_ADDONS" ] || args="$args --addons $(addon_list "$IPB_ADDONS")"
[ -z "$IPB_ADDON_FILES" ] || args="$args --addon-files $(addon_list "$IPB_ADDON_FILES")"
if [ "$#" -gt 0 ]; then
  args="$args --only $*"
  case " $* " in *" files "*) args="$args --uploads /ipb-uploads --downloads /ipb-downloads" ;; esac
else
  args="$args --only groups members forums topics posts edits polls attachments messages pages gallery downloads emoticons events reactions motd follows ignored reads moderation donations recount"
fi

say "Importing"
status=0
# shellcheck disable=SC2086
$COMPOSE exec -T web python manage.py import_ipb $args || status=$?

# Once IPB's smileys have been swapped for Noto Emoji, re-importing would bring
# the old pictures back, so swap them again.
if [ "$status" -eq 0 ] && [ -d data/media/emoticons-replaced ]; then
  say "Swapping emoticons for Noto Emoji again"
  $COMPOSE exec -T web python manage.py swap_emoticons --apply || status=$?
fi

say "Stopping the IPB import database"
$COMPOSE --profile import stop ipb-db

[ "$status" -eq 0 ] || fail "the import reported an error (see above)."
say "Done."
