#!/usr/bin/env bash
# Offsite backup: run on the Mac mini (not on the VPS). Pulls the site's data
# volume from the VPS over SSH into dated snapshots, so a lost VPS does not
# take the backups with it.
#
# Each run creates SNAPSHOTS/YYYY-MM-DD/. Files that did not change are
# hard-linked to the previous snapshot, so every snapshot is a complete copy
# of the volume but only changed files use new disk space.
#
# The live app.db is NOT copied: copying a SQLite file while it is being
# written can produce a corrupt copy. The database comes from the dated copies
# that scripts/backup.sh makes on the VPS each night (backups/YYYY-MM-DD/app.db),
# and this script fails if the newest of those is stale or damaged.
#
# Settings are read from ~/.config/life-backup.env (see docs/deploy.md):
#   LIFE_BACKUP_SOURCE   required, e.g. root@<server-ip>:/var/lib/dokploy/volumes/life-data/
#   LIFE_BACKUP_DEST     where snapshots are kept   (default ~/Backups/life)
#   LIFE_BACKUP_SSH_KEY  private key to connect with (default: ssh's own choice)
#   HEARTBEAT_URL        fetched after a fully successful run (optional)
#   KEEP_DAILY           newest snapshots to keep    (default 30)
#   KEEP_MONTHLY         months to keep one snapshot for (default 12)
#   MAX_DB_AGE_DAYS      fail if the newest database copy is older (default 2)
#
# Exit status is non-zero when anything is wrong, and the heartbeat is only
# sent on success, so a missed heartbeat means "look at the log".
set -euo pipefail

CONFIG="${LIFE_BACKUP_CONFIG:-$HOME/.config/life-backup.env}"
if [ -f "$CONFIG" ]; then
    # shellcheck disable=SC1090
    . "$CONFIG"
fi

SOURCE="${LIFE_BACKUP_SOURCE:-}"
DEST="${LIFE_BACKUP_DEST:-$HOME/Backups/life}"
KEEP_DAILY="${KEEP_DAILY:-30}"
KEEP_MONTHLY="${KEEP_MONTHLY:-12}"
MAX_DB_AGE_DAYS="${MAX_DB_AGE_DAYS:-2}"
# LIFE_BACKUP_DATE overrides the snapshot date; it exists for testing only.
TODAY="${LIFE_BACKUP_DATE:-$(date +%Y-%m-%d)}"

DATE_GLOB='[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
SNAPSHOTS="$DEST/snapshots"
LOCK="$DEST/.lock"

log()  { echo "$(date '+%Y-%m-%dT%H:%M:%S%z') $*"; }
fail() { log "ERROR: $*"; exit 1; }

days_ago() {   # ISO date N days before TODAY; BSD date (macOS) first, then GNU
    date -j -v-"$1"d -f %Y-%m-%d "$TODAY" +%Y-%m-%d 2>/dev/null \
        || date -d "$TODAY - $1 days" +%Y-%m-%d
}

list_snapshots() {   # oldest first
    find "$SNAPSHOTS" -mindepth 1 -maxdepth 1 -type d -name "$DATE_GLOB" -exec basename {} \; | sort
}

[ -n "$SOURCE" ] || fail "LIFE_BACKUP_SOURCE is not set (expected in $CONFIG)"
case "$SOURCE" in */) ;; *) SOURCE="$SOURCE/" ;; esac   # copy the directory's contents

mkdir -p "$SNAPSHOTS"
if ! mkdir "$LOCK" 2>/dev/null; then
    fail "another run holds $LOCK (remove it if no backup is running)"
fi
PARTIAL="$SNAPSHOTS/.partial-$TODAY"
trap 'rm -rf "$LOCK"' EXIT

# --- pull --------------------------------------------------------------------
PREVIOUS="$(list_snapshots | grep -v "^$TODAY\$" | tail -n 1 || true)"
FINAL="$SNAPSHOTS/$TODAY"

RSYNC_ARGS=(-a --delete --timeout=120
    --exclude=/app.db --exclude=/app.db-wal --exclude=/app.db-shm --exclude=/app.db-journal
    # live posts and blog images are pulled directly, so skip the VPS's own copies of them
    --exclude="/backups/*/posts/" --exclude="/backups/*/blog-images/")
if [ -n "$PREVIOUS" ]; then
    RSYNC_ARGS+=(--link-dest="$SNAPSHOTS/$PREVIOUS")
fi
if [ -n "${LIFE_BACKUP_SSH_KEY:-}" ]; then
    RSYNC_ARGS+=(-e "ssh -i $LIFE_BACKUP_SSH_KEY -o BatchMode=yes -o ConnectTimeout=30")
else
    RSYNC_ARGS+=(-e "ssh -o BatchMode=yes -o ConnectTimeout=30")
fi

# A second run on the same day refreshes that day's snapshot in place.
if [ -d "$FINAL" ] && [ ! -d "$PARTIAL" ]; then
    mv "$FINAL" "$PARTIAL"
fi
mkdir -p "$PARTIAL"

log "pulling $SOURCE (previous snapshot: ${PREVIOUS:-none})"
status=0
rsync "${RSYNC_ARGS[@]}" "$SOURCE" "$PARTIAL/" || status=$?
# 24 = some files vanished while copying (e.g. the VPS pruned an old backup): fine.
if [ "$status" -ne 0 ] && [ "$status" -ne 24 ]; then
    fail "rsync exited with status $status; partial copy left in $PARTIAL"
fi
mv "$PARTIAL" "$FINAL"
log "snapshot written: $FINAL"

# --- check the database copy -------------------------------------------------
# From here on a failure keeps the snapshot (the files are still worth having)
# but exits non-zero and skips the heartbeat.
NEWEST_DB_DAY="$(find "$FINAL/backups" -mindepth 2 -maxdepth 2 -name app.db 2>/dev/null \
    | sed 's|.*/backups/\([^/]*\)/app.db$|\1|' | grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' | sort | tail -n 1 || true)"
[ -n "$NEWEST_DB_DAY" ] || fail "no backups/<date>/app.db in the snapshot: is the nightly backup cron running on the VPS?"

CUTOFF="$(days_ago "$MAX_DB_AGE_DAYS")"
if [ "$NEWEST_DB_DAY" \< "$CUTOFF" ]; then
    fail "newest database copy is from $NEWEST_DB_DAY (older than $MAX_DB_AGE_DAYS days): the nightly backup on the VPS has stopped"
fi

DB="$FINAL/backups/$NEWEST_DB_DAY/app.db"
if command -v sqlite3 >/dev/null 2>&1; then
    # Check a temporary copy: the snapshot file may be hard-linked into other snapshots.
    TMP_DB="$(mktemp)"
    cp "$DB" "$TMP_DB"
    check="$(sqlite3 "$TMP_DB" 'PRAGMA integrity_check;' 2>&1 || true)"
    rm -f "$TMP_DB"
    [ "$check" = "ok" ] || fail "database copy $DB failed its integrity check: $check"
    log "database copy from $NEWEST_DB_DAY passed its integrity check"
else
    log "WARNING: sqlite3 not found, database copy from $NEWEST_DB_DAY not checked"
fi

ln -sfn "snapshots/$TODAY" "$DEST/latest"

# --- prune -------------------------------------------------------------------
# Keep the newest KEEP_DAILY snapshots, plus the first snapshot of each of the
# last KEEP_MONTHLY months that have one.
ALL="$(list_snapshots)"
KEEP="$( { echo "$ALL" | tail -n "$KEEP_DAILY"
           echo "$ALL" | awk '{ m = substr($0, 1, 7) } !(m in seen) { seen[m] = 1; print }' | tail -n "$KEEP_MONTHLY"
         } | sort -u)"
for snap in $ALL; do
    if ! echo "$KEEP" | grep -qx "$snap"; then
        rm -rf "${SNAPSHOTS:?}/$snap"
        log "pruned $snap"
    fi
done

# --- report ------------------------------------------------------------------
if [ -n "${HEARTBEAT_URL:-}" ]; then
    curl -fsS -m 20 --retry 3 -o /dev/null "$HEARTBEAT_URL" || fail "backup succeeded but the heartbeat could not be sent"
fi
log "backup complete: $(echo "$KEEP" | wc -l | tr -d ' ') snapshots kept, $(du -sh "$DEST" | cut -f1) on disk"
