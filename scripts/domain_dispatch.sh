#!/usr/bin/env bash
# Called only by the maintenance dispatcher while FD 9 holds its host lock.
set -Eeuo pipefail
umask 077
cd /opt/nexoit
job=$(docker compose exec -T panel-web python manage.py domain_queue poll 2>/dev/null) || exit 0
[[ -n "$job" ]] || exit 0
[[ "$job" =~ ^([0-9a-f]{32})[[:space:]]([a-z0-9.-]{1,253})$ ]] || exit 1
id=${BASH_REMATCH[1]}
domain=${BASH_REMATCH[2]}
status=failed
if NEXOIT_DOMAIN_LOCK_HELD=1 bash /opt/nexoit/configurar-dominio.sh "$domain"; then status=success; fi
if ! docker compose exec -T panel-web python manage.py domain_queue "$status" "$id"; then
    docker compose run --rm -T --no-deps --entrypoint python panel-web manage.py domain_queue "$status" "$id"
fi
echo "Configuração de domínio: $status"
