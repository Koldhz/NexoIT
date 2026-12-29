#!/usr/bin/env bash
# Executor do host: aceita somente uma solicitação confirmada, com ID estritamente validado.
set -Eeuo pipefail
umask 077
cd /opt/nexoit
exec 9>/run/lock/nexoit-maintenance.lock
flock -n 9 || exit 0
job=$(docker compose exec -T panel-web python manage.py restore_queue poll 2>/dev/null) || exit 0
if [[ -z "$job" ]]; then
    bash /opt/nexoit/scripts/domain_dispatch.sh
    exit 0
fi
[[ "$job" =~ ^[0-9a-f]{32}$ ]] || { echo "Solicitação inválida."; exit 1; }
install -d -m 0700 /var/backups/nexoit
tmp=$(mktemp -d /var/backups/nexoit/restore-request.XXXXXX)
key=$(mktemp /run/nexoit-restore-key.XXXXXX)
trap 'rm -f -- "$tmp/backup.nexobak" "$key"; rmdir -- "$tmp" 2>/dev/null || true' EXIT
status=failed
if docker compose exec -T panel-web python manage.py restore_queue export-backup "$job" > "$tmp/backup.nexobak" &&
   docker compose exec -T panel-web python manage.py restore_queue export-key "$job" > "$key" &&
   NEXOIT_RESTORE_LOCK_HELD=1 bash /opt/nexoit/restaurar.sh "$tmp/backup.nexobak" "$key" --confirm; then
    status=success
fi
# Não depende do banco restaurado: o status e o payload ficam no volume compartilhado.
if ! docker compose exec -T panel-web python manage.py restore_queue "$status" "$job"; then
    docker compose run --rm -T --no-deps --entrypoint python panel-web manage.py restore_queue "$status" "$job"
fi
echo "Restauração $status ($job)."
