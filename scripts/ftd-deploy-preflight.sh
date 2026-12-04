#!/usr/bin/env bash
# Read-only FTD deployment preflight. No secrets or database contents printed.
set -euo pipefail
TARGET="${FTD_INSTALL_DIR:-/srv/ftd/management}"
SERVICE="${FTD_SERVICE:-ftd-management}"
echo "FTD_DEPLOY_PREFLIGHT"
echo "ACCOUNT=$(id -un)"
if [ -d "$TARGET" ]; then echo "INSTALL_DIR=FOUND"; else echo "INSTALL_DIR=MISSING"; fi
if [ -w "$TARGET" ]; then echo "INSTALL_WRITE=YES"; else echo "INSTALL_WRITE=NO"; fi
if command -v systemctl >/dev/null 2>&1 && systemctl cat "$SERVICE" >/dev/null 2>&1; then
  echo "SERVICE=FOUND"
else
  echo "SERVICE=NOT_VERIFIED"
fi
if command -v sudo >/dev/null 2>&1 && sudo -n -l "/bin/systemctl restart $SERVICE" >/dev/null 2>&1; then
  echo "SERVICE_RESTART_PERMISSION=YES"
else
  echo "SERVICE_RESTART_PERMISSION=NOT_VERIFIED"
fi
if [ -n "${FTD_DB:-}" ] && [ -f "$FTD_DB" ]; then
  echo "DATABASE=FOUND"
  if command -v sqlite3 >/dev/null 2>&1; then
    echo "SQLITE_BACKUP_TOOL=AVAILABLE"
  else
    echo "SQLITE_BACKUP_TOOL=NOT_VERIFIED"
  fi
else
  echo "DATABASE=NOT_VERIFIED"
fi
echo "PREFLIGHT_READ_ONLY=COMPLETE"
