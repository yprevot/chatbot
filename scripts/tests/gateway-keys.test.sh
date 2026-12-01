#!/usr/bin/env bash
# ============================================================================
#  Regresion de scripts/gateway-keys.sh con un gateway de mentira.
#
#      bash scripts/tests/gateway-keys.test.sh        (o:  make test-scripts)
#
#  Caso que cubre: .env con claves que el gateway NO reconoce (base recreada).
#  El script emitia UNA clave por pasada, porque el backup de dentro del bucle
#  se tragaba el stdin con los servicios restantes. Aqui el backup es un stub
#  que lee todo su stdin: si el bucle vuelve a depender de stdin, esto falla.
#
#  No toca el .env, la base ni el stack reales: todo vive en un directorio
#  temporal.
# ============================================================================
set -uo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
T="$(mktemp -d)"
PIDS=""
cleanup() { [ -n "$PIDS" ] && kill $PIDS 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT

mkdir -p "$T/scripts"
cp "$SRC/scripts/gateway-keys.sh" "$SRC/scripts/lib.sh" "$T/scripts/"
printf '#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n' > "$T/scripts/backup.sh"   # el stub que se traga stdin

PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"

cat > "$T/fake_gateway.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
VALID, N = set(), [0]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/health/liveliness": return self._send(200, {"ok": True})
        tok = self.headers.get("Authorization", "").removeprefix("Bearer ")
        self._send(200 if tok in VALID else 401, {"data": []})
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); self.rfile.read(n)
        if self.path == "/key/generate":
            N[0] += 1; k = f"sk-fake-{N[0]}"; VALID.add(k); return self._send(200, {"key": k})
        self._send(200, {})
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
python3 "$T/fake_gateway.py" "$PORT" & PIDS="$!"; disown
for _ in $(seq 1 30); do curl -sf "http://127.0.0.1:$PORT/health/liveliness" >/dev/null && break; sleep 0.2; done

cat > "$T/.env" <<ENV
LITELLM_MASTER_KEY=sk-master-fake
LITELLM_PORT=$PORT
LITELLM_KEY_ORCHESTRATOR=sk-vieja-1
LITELLM_KEY_POLICIES=sk-vieja-2
LITELLM_KEY_TESTER=sk-vieja-3
ENV

fallos=0
check() { if eval "$2"; then echo "  PASS  $1"; else echo "  FAIL  $1"; fallos=$((fallos+1)); fi; }

( cd "$T" && bash scripts/gateway-keys.sh > "$T/pasada1.txt" 2>&1 ); rc=$?
check "la pasada termina con codigo 0"                          "[ $rc -eq 0 ]"
for v in ORCHESTRATOR POLICIES TESTER; do
  check "UNA sola pasada reemite LITELLM_KEY_$v" \
        "grep -q '^LITELLM_KEY_$v=sk-fake-' '$T/.env'"
done

( cd "$T" && bash scripts/gateway-keys.sh > "$T/pasada2.txt" 2>&1 )
check "la segunda pasada es idempotente (no reemite nada)" "! grep -q 'se reemite' '$T/pasada2.txt'"

echo
[ "$fallos" -eq 0 ] && echo "gateway-keys: OK" || { echo "gateway-keys: $fallos FALLO(S)"; sed 's/^/  | /' "$T/pasada1.txt"; exit 1; }
