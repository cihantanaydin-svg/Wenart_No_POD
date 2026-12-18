#!/usr/bin/env bash
# Boot of every WenArt v2 pod (decoded from W2_BOOT by the container command, see scripts/pod.py).
# The watchdogs are armed first, so the pod stops itself whatever happens later:
#   - after W2_MAX_MINUTES;
#   - after 20 minutes with no authenticated request (pod_recv.py touches $W2_HOME/last_request).
# A stop is retried until the API confirms it (stop_pod is v1's, scripts/pod_entry.sh).
# Env (set by pod.py): W2_TOKEN W2_MAX_MINUTES W2_BOOT W2_RECV HF_TOKEN
# Env (set by RunPod): RUNPOD_POD_ID RUNPOD_API_KEY (pod-scoped)
set -u
export W2_HOME="${W2_HOME:-/opt/wenart2}"
MAX_S=$(( ${W2_MAX_MINUTES:-90} * 60 ))
IDLE_S="${W2_IDLE_S:-1200}"
RECV="${W2_RECV_PATH:-/tmp/pod_recv.py}"
mkdir -p "$W2_HOME"
LOG="$W2_HOME/boot.log"
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
log() { echo "[$(ts)] boot: $*" | tee -a "$LOG"; }

# stop_pod never gives up and never returns before the API confirms EXITED/TERMINATED.
stop_pod() {
  set +e
  local reason=$1 n=0 code status
  log "stopping pod ${RUNPOD_POD_ID:-?} ($reason)"
  sync 2>/dev/null
  while true; do
    n=$((n + 1))
    if command -v runpodctl >/dev/null 2>&1; then
      runpodctl pod stop "${RUNPOD_POD_ID:-}" >/dev/null 2>&1 && log "runpodctl stop sent"
    fi
    code=$(curl -sS -m 30 -o /dev/null -w '%{http_code}' -X POST \
      "https://api.runpod.io/v2/pods/${RUNPOD_POD_ID:-}/action" \
      -H "Authorization: Bearer ${RUNPOD_API_KEY:-}" -H "Content-Type: application/json" \
      -H "User-Agent: wenart2-pod/0.1" -d '{"action":"stop"}' 2>/dev/null)
    log "REST stop attempt $n -> HTTP ${code:-none}"
    sleep 5
    status=$(curl -sS -m 30 "https://api.runpod.io/v2/pods/${RUNPOD_POD_ID:-}" \
      -H "Authorization: Bearer ${RUNPOD_API_KEY:-}" -H "User-Agent: wenart2-pod/0.1" 2>/dev/null \
      | python3 -c 'import json,sys; print(json.load(sys.stdin).get("status",""))' 2>/dev/null)
    log "pod status now: ${status:-unknown}"
    case "$status" in EXITED|TERMINATED) return 0 ;; esac
    sleep $(( n < 6 ? n * 10 : 60 ))
  done
}

touch "$W2_HOME/last_request"
( sleep "$MAX_S"; stop_pod "watchdog: ${W2_MAX_MINUTES:-90} min reached" ) &
( while sleep 30; do
    age=$(( $(date +%s) - $(stat -c %Y "$W2_HOME/last_request" 2>/dev/null || date +%s) ))
    if [ "$age" -gt "$IDLE_S" ]; then stop_pod "no request for ${age}s"; break; fi
  done ) &
log "watchdogs armed: max ${MAX_S}s, idle ${IDLE_S}s"

if [ ! -f "$RECV" ]; then
  mkdir -p "$(dirname "$RECV")"
  echo "${W2_RECV:-}" | base64 -d > "$RECV"
fi
# the door; if it ever dies, bring it back (the watchdogs stay armed)
while true; do
  python3 "$RECV" >> "$LOG" 2>&1
  log "pod_recv.py exited ($?); restarting in 3 s"
  sleep 3
done
