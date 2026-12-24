#!/usr/bin/env bash
# ResearchOS: run the whole application locally with one command.
#
#   ./scripts/local.sh doctor    check prerequisites and configuration (prints no secret values)
#   ./scripts/local.sh start     start Postgres, the API, the agent worker and the website
#   ./scripts/local.sh status    show what is running
#   ./scripts/local.sh logs [api|worker|frontend]   follow a log
#   ./scripts/local.sh stop      stop the API, worker and website (the database keeps running)
#   ./scripts/local.sh stop --all   also stop the database container (data is kept in it)
#
# FRONTEND_MODE=prod ./scripts/local.sh start   serves an optimised build (faster pages for a demo).
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="$ROOT/.local"
LOGS="$STATE/logs"
DB_CONTAINER=researchos-testdb
DB_PORT=${TEST_DB_PORT:-54329}
API_PORT=8000
WEB_PORT=3000
mkdir -p "$LOGS"

green() { printf '\033[32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[33m%s\033[0m\n' "$*"; }
red() { printf '\033[31m%s\033[0m\n' "$*"; }

port_pid() { lsof -nP -t -iTCP:"$1" -sTCP:LISTEN 2>/dev/null | head -1; }
pid_alive() { [[ -f "$STATE/$1.pid" ]] && kill -0 "$(cat "$STATE/$1.pid")" 2>/dev/null; }
# A variable counts as set when its line has a non-empty value. Values are never printed.
env_has() { grep -Eq "^$2=.+" "$1" 2>/dev/null; }

doctor() {
  local fail=0
  echo "ResearchOS local check"
  for tool in docker node npm uv lsof curl; do
    if command -v "$tool" >/dev/null; then green "  ok   $tool"; else red "  FAIL $tool is not installed"; fail=1; fi
  done
  if docker info >/dev/null 2>&1; then green "  ok   Docker is running"; else red "  FAIL Docker Desktop is not running"; fail=1; fi
  if [[ "$(uname)" == "Darwin" ]]; then
    if brew list pango >/dev/null 2>&1; then green "  ok   pango (PDF export)"; else yellow "  warn pango missing: brew install pango (needed for PDF export)"; fi
  fi

  local be="$ROOT/backend/.env" fe="$ROOT/frontend/.env.local"
  if [[ -f "$be" ]]; then
    green "  ok   backend/.env exists"
    for v in DATABASE_URL CLERK_ISSUER; do
      if env_has "$be" "$v"; then green "  ok   $v is set"; else red "  FAIL $v is missing in backend/.env"; fail=1; fi
    done
    if env_has "$be" GROQ_API_KEY || env_has "$be" GEMINI_API_KEY; then
      green "  ok   an LLM key is set (GROQ_API_KEY and/or GEMINI_API_KEY)"
    else
      yellow "  warn no GROQ_API_KEY or GEMINI_API_KEY: agents and KB answers will not run"
    fi
    for v in GROQ_API_KEY GEMINI_API_KEY; do env_has "$be" "$v" || yellow "  warn $v is not set (provider fallback unavailable)"; done
    if env_has "$be" E2B_API_KEY; then green "  ok   E2B_API_KEY is set (experiments)"; else yellow "  warn E2B_API_KEY is not set: experiments cannot run"; fi
  else
    red "  FAIL backend/.env is missing (cp backend/.env.example backend/.env)"; fail=1
  fi
  if [[ -f "$fe" ]]; then
    green "  ok   frontend/.env.local exists"
    for v in NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY CLERK_SECRET_KEY NEXT_PUBLIC_API_URL; do
      if env_has "$fe" "$v"; then green "  ok   $v is set"; else red "  FAIL $v is missing in frontend/.env.local"; fail=1; fi
    done
  else
    red "  FAIL frontend/.env.local is missing (cp frontend/.env.example frontend/.env.local)"; fail=1
  fi
  [[ -d "$ROOT/backend/.venv" ]] && green "  ok   backend dependencies installed" || yellow "  warn run: (cd backend && uv sync)"
  [[ -d "$ROOT/frontend/node_modules" ]] && green "  ok   frontend dependencies installed" || yellow "  warn run: (cd frontend && npm install)"

  if docker ps --format '{{.Names}}' | grep -qx "$DB_CONTAINER"; then
    local chunks
    chunks=$(docker exec "$DB_CONTAINER" psql -U postgres -d researchos_dev -tAc "select count(*) from kb_chunks" 2>/dev/null || echo "")
    if [[ -n "$chunks" && "$chunks" -gt 0 ]]; then green "  ok   database up, knowledge base has $chunks chunks"
    elif [[ -n "$chunks" ]]; then yellow "  warn knowledge base is empty: (cd backend && uv run python -m app.rag.ingest)"
    else yellow "  warn database container is up but researchos_dev is missing (start creates it)"; fi
  else
    yellow "  info database container not running (start launches it)"
  fi
  [[ $fail -eq 0 ]] && green "Ready." || red "Fix the FAIL lines above, then run: ./scripts/local.sh start"
  return $fail
}

wait_http() { # url, seconds
  for _ in $(seq 1 "$2"); do curl -fs -m 3 -o /dev/null "$1" && return 0; sleep 1; done; return 1
}

launch() { # name, port (or "-"), command...
  local name=$1 port=$2; shift 2
  if pid_alive "$name"; then yellow "  $name already running (pid $(cat "$STATE/$name.pid"))"; return 0; fi
  if [[ "$port" != "-" && -n "$(port_pid "$port")" ]]; then
    yellow "  port $port is already in use (pid $(port_pid "$port")): assuming $name is running elsewhere"; return 0
  fi
  # Own process group, so stop can end the whole tree (uv/npm and their children).
  set -m
  nohup "$@" >"$LOGS/$name.log" 2>&1 &
  echo $! >"$STATE/$name.pid"
  set +m
  green "  started $name (pid $!, log .local/logs/$name.log)"
}

start() {
  doctor >/dev/null || { doctor; exit 1; }
  echo "==> Database"
  (cd "$ROOT/backend" && ./scripts/dev-db.sh | tail -1 | sed 's/:postgres@/:***@/')

  echo "==> API (http://localhost:$API_PORT)"
  launch api "$API_PORT" bash -c "cd '$ROOT/backend' && exec uv run uvicorn app.main:create_app --factory --port $API_PORT"
  wait_http "http://localhost:$API_PORT/health/ready" 90 && green "  API ready" || { red "  API did not become ready; see .local/logs/api.log"; exit 1; }

  echo "==> Agent worker"
  launch worker - bash -c "cd '$ROOT/backend' && exec uv run python -m app.worker"
  for _ in $(seq 1 60); do grep -q " ready (model" "$LOGS/worker.log" 2>/dev/null && break; sleep 1; done
  grep -q " ready (model" "$LOGS/worker.log" 2>/dev/null && green "  worker ready" || yellow "  worker still starting; check: ./scripts/local.sh logs worker"

  echo "==> Website (http://localhost:$WEB_PORT)"
  if [[ "${FRONTEND_MODE:-dev}" == "prod" ]]; then
    launch frontend "$WEB_PORT" bash -c "cd '$ROOT/frontend' && npm run build && exec npm run start -- -p $WEB_PORT"
    wait_secs=300
  else
    launch frontend "$WEB_PORT" bash -c "cd '$ROOT/frontend' && exec npm run dev -- -p $WEB_PORT"
    wait_secs=120
  fi
  wait_http "http://localhost:$WEB_PORT/" "$wait_secs" && green "  website ready" || yellow "  website still starting; check: ./scripts/local.sh logs frontend"
  echo
  green "ResearchOS is running: open http://localhost:$WEB_PORT"
}

stop_one() {
  local name=$1
  if pid_alive "$name"; then
    local pid; pid=$(cat "$STATE/$name.pid")
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    # the worker finishes its current step on SIGTERM; an interrupted job is reclaimed later
    for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    kill -0 "$pid" 2>/dev/null && kill -KILL -- "-$pid" 2>/dev/null
    green "  stopped $name"
  else
    echo "  $name: not started by this script"
  fi
  rm -f "$STATE/$name.pid"
}

stop() {
  for n in frontend worker api; do stop_one "$n"; done
  if [[ "${1:-}" == "--all" ]]; then docker stop "$DB_CONTAINER" >/dev/null 2>&1 && green "  stopped database container (data kept)"; fi
}

status() {
  local line
  if docker ps --format '{{.Names}}' | grep -qx "$DB_CONTAINER"; then green "  database   up (127.0.0.1:$DB_PORT)"; else red "  database   down"; fi
  line=$(curl -fs -m 3 "http://localhost:$API_PORT/health/ready" 2>/dev/null) && green "  api        up  $line" || red "  api        down"
  if pid_alive worker || pgrep -f "app.worker" >/dev/null; then green "  worker     up"; else red "  worker     down"; fi
  curl -fs -m 5 -o /dev/null "http://localhost:$WEB_PORT/" && green "  website    up  (http://localhost:$WEB_PORT)" || red "  website    down"
}

case "${1:-}" in
  doctor) doctor ;;
  start) start ;;
  stop) stop "${2:-}" ;;
  restart) stop; start ;;
  status) status ;;
  logs) tail -n 50 -f "$LOGS/${2:-api}.log" ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
