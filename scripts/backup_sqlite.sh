#!/usr/bin/env bash
# Safe SQLite snapshot using the online `.backup` API (consistent even while the
# app is writing). Writes backups/prebuy-<timestamp>.db and keeps the last 14.
set -euo pipefail

cd "$(dirname "$0")/.."
DB="${DB_PATH:-data/prebuy.db}"

if [ ! -f "$DB" ]; then
  echo "backup_sqlite: no database at $DB — nothing to back up"
  exit 0
fi

mkdir -p backups
STAMP="$(date +%Y-%m-%d-%H%M%S)"
OUT="backups/prebuy-${STAMP}.db"

sqlite3 "$DB" ".backup '${OUT}'"
echo "backup_sqlite: $DB -> $OUT"

# Retain only the 14 most recent snapshots.
ls -1t backups/prebuy-*.db 2>/dev/null | tail -n +15 | xargs -r rm -f
echo "backup_sqlite: retained $(ls -1 backups/prebuy-*.db 2>/dev/null | wc -l | tr -d ' ') snapshot(s)"
