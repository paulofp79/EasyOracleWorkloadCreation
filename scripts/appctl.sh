#!/usr/bin/env bash
# Start, stop, restart and check Easy Oracle Workload Creation.
#
#   scripts/appctl.sh start | stop | restart | status | logs   [options]
#
#   --force           stop/restart even while a run is in progress (it is stopped and marked cancelled)
#   --mode MODE       service: systemd unit pdb-orchestrator (installed by scripts/install-service.sh)
#                     process: a background process of the current user, PID file and log file below
#                     default: service if the unit is installed, otherwise process
#   --env-file FILE   process mode: read KEY=VALUE settings (ORCH_HOST, ORCH_PORT, PATH, ...) from FILE,
#                     same format as /etc/pdb-orchestrator/orchestrator.env. Default: that file when it
#                     is readable, else only the current environment.
#   --timeout SEC     seconds to wait for start or stop (default 30)
#
# Process mode files (in the directory of the database, default ~/.pdb-orchestrator):
#   app.pid   PID of the running app        app.log   its output (appended)
#
# Stopping the app stops a run in progress: it sends TERM to the run's sqlplus / oewizard / charbench
# processes and marks the run cancelled. So stop and restart refuse while a run is active, unless --force.
# Exit status: 0 ok; 1 failed; 2 usage error; 3 refused (run in progress); status: 3 = not running.
set -Eeuo pipefail

SERVICE=pdb-orchestrator
UNIT_FILE="/etc/systemd/system/$SERVICE.service"
DEFAULT_ENV_FILE=/etc/pdb-orchestrator/orchestrator.env

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$APP_DIR/backend"
PY=""
for cand in "$APP_DIR/venv/bin/python" "$APP_DIR/.venv/bin/python"; do
  [[ -x "$cand" ]] && { PY="$cand"; break; }
done

usage() { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; }
die() { echo "appctl: $1" >&2; exit "${2:-1}"; }

ACTION="${1:-}"
[[ -n "$ACTION" ]] || { usage; exit 2; }
shift
FORCE=false
MODE=""
ENV_FILE=""
ENV_FILE_GIVEN=false
TIMEOUT=30
while (( $# )); do
  case "$1" in
    --force) FORCE=true; shift ;;
    --mode) MODE="${2:-}"; shift 2 || die "--mode needs a value" 2 ;;
    --env-file) ENV_FILE="${2:-}"; ENV_FILE_GIVEN=true; shift 2 || die "--env-file needs a value" 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 || die "--timeout needs a value" 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option $1 (try --help)" 2 ;;
  esac
done
case "$ACTION" in start|stop|restart|status|logs) ;; -h|--help|help) usage; exit 0 ;;
  *) die "unknown command '$ACTION' (start, stop, restart, status, logs)" 2 ;; esac
if ! [[ "$TIMEOUT" =~ ^[0-9]+$ ]] || (( TIMEOUT == 0 )); then die "invalid --timeout $TIMEOUT" 2; fi

if [[ -z "$MODE" ]]; then
  if [[ -f "$UNIT_FILE" ]] && command -v systemctl >/dev/null; then MODE=service; else MODE=process; fi
fi
[[ "$MODE" == service || "$MODE" == process ]] || die "--mode must be service or process" 2

# ---- settings ---------------------------------------------------------------------------------
# Lines KEY=VALUE as systemd reads them: no shell expansion, comments and blank lines ignored.
load_env_file() {
  local file="$1" line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#"${line%%[![:space:]]*}"}"
    [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
    key="${line%%=*}"; val="${line#*=}"
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    if [[ "$val" == \"*\" || "$val" == \'*\' ]]; then val="${val:1:${#val}-2}"; fi
    export "$key=$val"
  done < "$file"
}
if [[ "$MODE" == process ]]; then
  if $ENV_FILE_GIVEN; then
    [[ -r "$ENV_FILE" ]] || die "cannot read $ENV_FILE" 2
    load_env_file "$ENV_FILE"
  elif [[ -r "$DEFAULT_ENV_FILE" ]]; then
    ENV_FILE="$DEFAULT_ENV_FILE"
    load_env_file "$ENV_FILE"
  fi
fi
[[ -n "$PY" ]] || die "no virtualenv in $APP_DIR (venv/ or .venv/): run scripts/install.sh first"

# Database path, URL and active runs, as the app itself computes them (same environment).
app_info() {
  (cd "$BACKEND" && "$PY" - "$@" <<'PYEOF'
import sqlite3, sys
from app.config import load_settings
s = load_settings()
what = sys.argv[1]
if what == "db":
    print(s.db_path)
elif what == "url":
    host = s.host if s.host not in ("0.0.0.0", "::") else "127.0.0.1"
    host = f"[{host}]" if ":" in host else host
    print(f"{'https' if s.tls else 'http'}://{host}:{s.port}")
elif what == "runs":
    try:
        con = sqlite3.connect(f"file:{s.db_path}?mode=ro", uri=True, timeout=5)
        rows = con.execute("SELECT id, type FROM runs WHERE status = 'running' ORDER BY created_at").fetchall()
    except sqlite3.Error:
        rows = []
    print("\n".join(f"{r[0]} ({r[1]})" for r in rows))
PYEOF
  )
}

# Service mode reads the service's own settings: run the helper with the env file when readable.
service_info() {
  if [[ -r "$DEFAULT_ENV_FILE" ]]; then
    (load_env_file "$DEFAULT_ENV_FILE"; app_info "$@")
  else
    app_info "$@"
  fi
}
info() { if [[ "$MODE" == service ]]; then service_info "$@"; else app_info "$@"; fi; }

STATE_DIR="$(dirname "$(info db)")"
URL="$(info url)"
PID_FILE="$STATE_DIR/app.pid"
LOG_FILE="$STATE_DIR/app.log"

# ---- helpers ----------------------------------------------------------------------------------
indent() { local l; while IFS= read -r l; do printf '  %s\n' "$l"; done; }

# PID from the PID file, only if that process is still this app (guards against PID reuse).
running_pid() {
  [[ -f "$PID_FILE" ]] || return 1
  local pid
  pid="$(tr -dc '0-9' < "$PID_FILE")"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null || return 1
  [[ -r "/proc/$pid/cmdline" ]] && ! tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q -- "-m app" && return 1
  echo "$pid"
}

service_active() { systemctl is-active --quiet "$SERVICE"; }

is_running() {
  if [[ "$MODE" == service ]]; then service_active; else running_pid >/dev/null; fi
}

health() { curl -fsS -k --max-time 3 "$URL/api/health" >/dev/null 2>&1; }

# Use sudo for systemctl when not root (it may ask for a password).
sctl() {
  if [[ $EUID -eq 0 ]]; then systemctl "$@"; else sudo systemctl "$@"; fi
}

check_no_active_run() {
  $FORCE && return 0
  is_running || return 0
  local runs
  runs="$(info runs)"
  [[ -z "$runs" ]] && return 0
  echo "appctl: a run is in progress; stopping the app would stop it and mark it cancelled:" >&2
  indent <<<"$runs" >&2
  echo "Wait for it to finish (or stop it in the UI), or use --force." >&2
  exit 3
}

wait_healthy() {
  local i
  for (( i = 0; i < TIMEOUT; i++ )); do
    health && return 0
    if [[ "$MODE" == process ]] && ! running_pid >/dev/null; then return 1; fi
    if [[ "$MODE" == service ]] && ! service_active && (( i > 2 )); then return 1; fi
    sleep 1
  done
  return 1
}

# ---- actions ----------------------------------------------------------------------------------
do_start() {
  if [[ "$MODE" == service ]]; then
    if service_active; then echo "Already running (service $SERVICE)."; return 0; fi
    sctl start "$SERVICE"
  else
    local pid
    if pid="$(running_pid)"; then echo "Already running (pid $pid)."; return 0; fi
    [[ $EUID -ne 0 ]] || die "do not run the app as root; start it as the app user (e.g. oracle)" 2
    if [[ ! -d "$STATE_DIR" ]]; then mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR"; fi
    : >> "$LOG_FILE"; chmod 600 "$LOG_FILE"
    printf '\n==== %s start (%s)%s\n' "$(date '+%F %T')" "$(id -un)" \
      "${ENV_FILE:+, settings from $ENV_FILE}" >> "$LOG_FILE"
    # Own session (setsid): not tied to this terminal, and its process group can be killed as a whole.
    (cd "$BACKEND" && umask 077 && exec setsid "$PY" -m app >> "$LOG_FILE" 2>&1 < /dev/null) &
    echo $! > "$PID_FILE"
    chmod 600 "$PID_FILE"
  fi
  if wait_healthy; then
    echo "Started: $URL$( [[ "$MODE" == process ]] && echo " (pid $(running_pid), log $LOG_FILE)")"
  else
    echo "appctl: the app did not come up within ${TIMEOUT}s." >&2
    if [[ "$MODE" == process ]]; then
      echo "Last lines of $LOG_FILE:" >&2; tail -n 15 "$LOG_FILE" >&2
      running_pid >/dev/null || rm -f "$PID_FILE"
    else
      echo "See: journalctl -u $SERVICE -n 50" >&2
    fi
    return 1
  fi
}

do_stop() {
  check_no_active_run
  if [[ "$MODE" == service ]]; then
    if ! service_active; then echo "Not running (service $SERVICE)."; return 0; fi
    sctl stop "$SERVICE"
    echo "Stopped (service $SERVICE)."
    return 0
  fi
  local pid i
  if ! pid="$(running_pid)"; then
    rm -f "$PID_FILE"
    echo "Not running."
    return 0
  fi
  # TERM to the app only: it stops a run's process groups itself (TERM, KILL after 2 s).
  kill -TERM "$pid" 2>/dev/null || true
  for (( i = 0; i < TIMEOUT; i++ )); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$pid" 2>/dev/null; then
    echo "appctl: still running after ${TIMEOUT}s; killing process group $pid." >&2
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
    sleep 1
  fi
  rm -f "$PID_FILE"
  echo "Stopped (pid $pid)."
}

do_status() {
  local url="$URL" runs
  if [[ "$MODE" == service ]]; then
    if service_active; then
      echo "Running (service $SERVICE): $url"
    else
      echo "Not running (service $SERVICE)."
      systemctl --no-pager --lines=0 status "$SERVICE" 2>/dev/null | sed -n '1,3p' || true
      return 3
    fi
  else
    local pid
    if pid="$(running_pid)"; then
      echo "Running (pid $pid): $url"
      echo "Log: $LOG_FILE"
    else
      echo "Not running."
      [[ -f "$PID_FILE" ]] && echo "(stale PID file $PID_FILE)"
      return 3
    fi
  fi
  if health; then echo "Health: OK"; else echo "Health: not answering on $url/api/health"; fi
  runs="$(info runs)"
  if [[ -n "$runs" ]]; then echo "Runs in progress:"; indent <<<"$runs"; else echo "Runs in progress: none"; fi
}

do_logs() {
  if [[ "$MODE" == service ]]; then
    exec journalctl -u "$SERVICE" -f -n 50
  fi
  [[ -f "$LOG_FILE" ]] || die "no log yet ($LOG_FILE)"
  exec tail -n 50 -F "$LOG_FILE"
}

case "$ACTION" in
  start) do_start ;;
  stop) do_stop ;;
  restart)
    check_no_active_run
    FORCE=true do_stop
    do_start ;;
  status) do_status ;;
  logs) do_logs ;;
esac
