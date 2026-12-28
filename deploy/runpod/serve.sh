#!/usr/bin/env bash
# Run the whole VTAgent service on a RunPod pod, reachable in a browser:
#   - PostgreSQL;
#   - Qdrant and the two vLLM servers (start.sh);
#   - the web UI, built here;
#   - the API on port 8080, and the ingest worker.
# Run setup.sh once first.
#
#   ADMIN_EMAIL=you@example.vn ORG_NAME="Vĩnh Tâm" bash deploy/runpod/serve.sh   # first time: creates the organisation
#   bash deploy/runpod/serve.sh                                                 # later: (re)starts everything
#   bash deploy/runpod/serve.sh stop                                            # stops the API and the worker
#
# Before you start, add 8080 to the pod's "Expose HTTP Ports". The app is then at
# https://<pod id>-8080.proxy.runpod.net. That address is public, and anyone may sign up and use it (ALLOW_SIGNUP=false
# closes signing up). Upload only documents that may leave the company (public or synthetic ones).
#
# The limits that protect it are settings (config.py), with these defaults:
#   - 5 wrong passwords lock an email for 7 minutes, and 20 lock a client address;
#   - each person may have 2 questions running at once, and the server 8 in all on a 48 GB card (4 on 24 GB);
#     anyone beyond that is told the system is overloaded;
#   - uploads are at most 50 MB and must really be PDF or DOCX;
#   - each organisation stores at most 500 MB of files, and the server 10 GB in all.
# The API and the worker run as the unprivileged user "vtagent": a flaw in a file parser does not give away the pod.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=deploy/runpod/config.sh
source "$REPO/deploy/runpod/config.sh"
cd "$REPO"
API_PORT="${API_PORT:-8080}"

stop_app() {
  for name in api worker; do
    if [ -f "$W/run/$name.pid" ] && kill "$(cat "$W/run/$name.pid")" 2> /dev/null; then echo "stopped $name"; fi
    rm -f "$W/run/$name.pid"
  done
}
if [ "${1:-}" = stop ]; then stop_app; exit 0; fi

# PostgreSQL. It is installed with apt, because the pod's own disk is reset when the pod stops. Its data and
# password live on the volume.
if ! ls /usr/lib/postgresql/*/bin/initdb > /dev/null 2>&1; then
  echo "installing PostgreSQL"
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq postgresql > /dev/null
fi
PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -n 1)"
PGDATA="$W/pgdata"
mkdir -p "$W/secrets" && chmod 700 "$W/secrets"
if [ ! -f "$W/secrets/pg_password" ]; then
  (umask 077 && head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$W/secrets/pg_password")
fi
PG_PASSWORD="$(cat "$W/secrets/pg_password")"
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  mkdir -p "$PGDATA" && chown postgres:postgres "$PGDATA" && chmod 700 "$PGDATA"
  pwfile="$(mktemp)" && echo "$PG_PASSWORD" > "$pwfile" && chown postgres "$pwfile"
  su postgres -c "'$PGBIN/initdb' -D '$PGDATA' -U vtagent --auth=scram-sha-256 --pwfile='$pwfile'" > /dev/null
  rm -f "$pwfile"
fi
if ! "$PGBIN/pg_isready" -q -h 127.0.0.1 -p 5432; then
  touch "$W/logs/postgres.log" && chown postgres "$W/logs/postgres.log"
  su postgres -c "'$PGBIN/pg_ctl' -D '$PGDATA' -l '$W/logs/postgres.log' -o '-c listen_addresses=127.0.0.1 -p 5432' -w start" > /dev/null
  echo "postgres ready"
fi
export PGPASSWORD="$PG_PASSWORD"
if ! "$PGBIN/psql" -h 127.0.0.1 -U vtagent -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'vtagent'" | grep -q 1; then
  "$PGBIN/createdb" -h 127.0.0.1 -U vtagent vtagent
fi
unset PGPASSWORD

# The models.
bash "$REPO/deploy/runpod/start.sh"

# The web UI, rebuilt when its sources changed since the last build.
if [ ! -f web/dist/index.html ] || [ -n "$(find web/src web/index.html web/package.json -newer web/dist/index.html | head -n 1)" ]; then
  echo "building the web UI"
  export PATH="$W/node/bin:$PATH" COREPACK_HOME="$W/corepack" COREPACK_ENABLE_DOWNLOAD_PROMPT=0
  corepack enable --install-directory "$W/node/bin"
  (cd web && pnpm install --frozen-lockfile --silent && pnpm build > "$W/logs/web-build.log")
fi

# The service's own settings. Its collection is apart from the benchmark's.
export HF_HUB_OFFLINE=1
export VTAGENT_DATABASE_URL="postgresql://vtagent:$PG_PASSWORD@127.0.0.1:5432/vtagent"
export VTAGENT_DATA_DIR="$W/service"
export VTAGENT_BLOB_ROOT="$W/service/blobs"
export VTAGENT_COLLECTION=vtagent_service
export VTAGENT_ALLOW_SIGNUP="${ALLOW_SIGNUP:-true}"
if [ -n "${RUNPOD_POD_ID:-}" ]; then
  export VTAGENT_PUBLIC_BASE_URL="https://$RUNPOD_POD_ID-$API_PORT.proxy.runpod.net"
else
  export VTAGENT_PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-http://127.0.0.1:$API_PORT}"
fi

# The API and the worker, restarted so they run the code as it is now, as the user "vtagent". It may write only its
# own data and logs; it reads the code, the environment and the models.
id vtagent > /dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin vtagent
mkdir -p "$VTAGENT_DATA_DIR/home" "$VTAGENT_BLOB_ROOT"
chown -R vtagent:vtagent "$VTAGENT_DATA_DIR"
touch "$W/logs/api.log" "$W/logs/worker.log" && chown vtagent "$W/logs/api.log" "$W/logs/worker.log"
AS_VTAGENT=(env HOME="$VTAGENT_DATA_DIR/home" setpriv --reuid=vtagent --regid=vtagent --init-groups)  # exec, same pid
stop_app
# Only RunPod's proxy reaches port 8080, so the client address it forwards can be trusted.
nohup "${AS_VTAGENT[@]}" "$PY" main_api.py serve --host 0.0.0.0 --port "$API_PORT" --forwarded-allow-ips '*' \
  >> "$W/logs/api.log" 2>&1 &
echo $! > "$W/run/api.pid"
nohup "${AS_VTAGENT[@]}" "$PY" main_worker.py >> "$W/logs/worker.log" 2>&1 &
echo $! > "$W/run/worker.pid"
for _ in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:$API_PORT/api/v1/auth/providers" > /dev/null; then break; fi
  if ! kill -0 "$(cat "$W/run/api.pid")" 2> /dev/null; then echo "the API stopped; last lines of its log:"; tail -n 30 "$W/logs/api.log"; exit 1; fi
  sleep 2
done

# The first organisation and its administrator. The script asks for the administrator's password.
if [ -n "${ADMIN_EMAIL:-}" ]; then
  "${AS_VTAGENT[@]}" "$PY" main_api.py create-tenant "${ORG_ID:-demo}" "${ORG_NAME:-Demo}" "$ADMIN_EMAIL" \
    || echo "organisation not created (it may exist already)"
fi

echo
echo "VTAgent is up: $VTAGENT_PUBLIC_BASE_URL"
echo "  logs: $W/logs/api.log, $W/logs/worker.log    stop: bash deploy/runpod/serve.sh stop"
echo "  anyone can sign up at $VTAGENT_PUBLIC_BASE_URL/signup (ALLOW_SIGNUP=false closes it)"
