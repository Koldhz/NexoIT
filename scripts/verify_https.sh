#!/usr/bin/env bash
# Verifica HTTPS com o certificado certo, incluindo domínio público sem CA local.
set -euo pipefail
cd /opt/nexoit
host=$(sed -n 's/^PANEL_HOST=//p' .env)
port=$(sed -n 's/^PANEL_PORT=//p' .env)
bind=$(sed -n 's/^BIND_IP=//p' .env)
profile=$(sed -n 's/^CADDY_CONFIG=//p' .env)
cert=$(mktemp)
trap 'rm -f -- "$cert"' EXIT
for count in $(seq 1 45); do
    if [[ $profile == Caddyfile.public ]]; then
        if curl --noproxy '*' --resolve "$host:$port:$bind" --fail --silent --max-time 5 "https://$host:$port/health/" >/dev/null; then
            docker compose exec -T panel-web python -c 'import os; from pathlib import Path; (Path(os.environ["DATA_DIR"])/"agent-ca.crt").unlink(missing_ok=True)'
            exit 0
        fi
    elif docker compose exec -T proxy cat /data/caddy/pki/authorities/local/root.crt > "$cert" 2>/dev/null && openssl x509 -in "$cert" -noout >/dev/null 2>&1 &&
        curl --noproxy '*' --cacert "$cert" --resolve "$host:$port:$bind" --fail --silent --max-time 5 "https://$host:$port/health/" >/dev/null; then
        install -m 0644 "$cert" NexoIT-CA.crt
        # Export only the verified public CA, never the proxy private keys.
        docker compose exec -T panel-web python -c 'import os,sys,ssl; from pathlib import Path; p=Path(os.environ["DATA_DIR"])/"agent-ca.crt"; data=sys.stdin.buffer.read(65537); assert 0<len(data)<=65536; ssl.PEM_cert_to_DER_cert(data.decode("ascii")); tmp=p.with_suffix(".tmp"); tmp.write_bytes(data); tmp.replace(p)' < "$cert"
        openssl x509 -in "$cert" -noout -fingerprint -sha256
        exit 0
    fi
    sleep 2
done
echo "HTTPS não validado. Confira DNS, portas e logs do proxy." >&2
exit 1
