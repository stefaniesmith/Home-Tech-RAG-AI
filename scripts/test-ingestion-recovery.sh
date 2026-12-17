#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$root"
project="hometech-recovery-$(date +%s)-$$"
compose() { docker compose -p "$project" -f compose.recovery.yml "$@"; }
cleanup() {
  status=$?
  trap - EXIT HUP INT TERM
  if [ "$status" -ne 0 ]; then
    compose ps -a || true
    compose logs --no-color --tail=100 || true
  fi
  if compose down --volumes --remove-orphans --rmi local; then
    :
  else
    cleanup_status=$?
    printf 'Recovery project cleanup failed (exit %s).\n' "$cleanup_status" >&2
    if [ "$status" -eq 0 ]; then
      status=$cleanup_status
    fi
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
compose build
compose up -d api worker worker-peer
compose run --rm runner
