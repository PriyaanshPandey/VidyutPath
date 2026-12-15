#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

KEEP="${1:-7}"
BACKUP_DIR="${2:-data_lake/backups}"

python3 -m pipeline.backup --dir "$BACKUP_DIR" --keep "$KEEP"
