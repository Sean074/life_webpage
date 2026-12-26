#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${SCRIPT_DIR}/../data"
DB="$DATA_DIR/app.db"

mkdir -p "$DATA_DIR"

sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/001_library.sql"
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/002_users.sql"
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/003_gallery.sql"

# 004 uses ALTER TABLE ADD COLUMN, which has no IF NOT EXISTS in SQLite.
# Skip if the column already exists.
if ! sqlite3 "$DB" "PRAGMA table_info(gallery_images);" | grep -q "^[0-9]*|rotation|"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/004_gallery_rotation.sql"
fi

sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/005_wealth.sql"
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/006_health.sql"
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/007_expenses.sql"

# 008 uses ALTER TABLE ADD COLUMN — guard for idempotency
if ! sqlite3 "$DB" "PRAGMA table_info(users);" | grep -q "totp_secret"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/008_2fa.sql"
fi

# 009 uses ALTER TABLE ADD COLUMN — guard for idempotency
if ! sqlite3 "$DB" "PRAGMA table_info(users);" | grep -q "session_version"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/009_session_version.sql"
fi

# 010 uses ALTER TABLE ADD COLUMN — guard for idempotency
if ! sqlite3 "$DB" "PRAGMA table_info(health_records);" | grep -q "tv_hours"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/010_health_tv_hours.sql"
fi

sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/011_backup_codes.sql"

# 012 drops the retired Library tables (see docs/library_paperless.md).
# 001 is CREATE TABLE IF NOT EXISTS, so create-then-drop is idempotent.
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/012_drop_library.sql"

# 013 uses ALTER TABLE ADD COLUMN — guard for idempotency. Running it once also
# means categories re-activated later are not hidden again on the next deploy.
if ! sqlite3 "$DB" "PRAGMA table_info(expense_categories);" | grep -q "discretionary"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/013_today_budget.sql"
fi

sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/014_today_todos.sql"
sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/015_wealth_snapshots.sql"

# 016 uses ALTER TABLE ADD COLUMN — guard for idempotency
if ! sqlite3 "$DB" "PRAGMA table_info(wealth_projection_params);" | grep -q "|cash_return_rate|"; then
    sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/016_wealth_cash_pension_tax.sql"
fi

sqlite3 "$DB" < "$SCRIPT_DIR/../migrations/017_workouts.sql"

echo "Database initialisation complete."
