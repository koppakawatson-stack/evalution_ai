#!/bin/sh
# Automated PostgreSQL + pgvector backup script
set -eu

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
mkdir -p "$BACKUP_DIR"

PGHOST="${PGHOST:-localhost}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-evaluator_user}"
PGDATABASE="${PGDATABASE:-evaluator_db}"

OUT_FILE="$BACKUP_DIR/evaluator_db_${TIMESTAMP}.sql.gz"
pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$PGDATABASE" | gzip > "$OUT_FILE"

echo "Backup written to $OUT_FILE"
# Retain last 14 backups
ls -tp "$BACKUP_DIR"/evaluator_db_*.sql.gz | tail -n +15 | xargs -I {} rm -- {} 2>/dev/null || true
