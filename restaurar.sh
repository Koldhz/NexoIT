#!/usr/bin/env bash
# Recupera um arquivo .nexobak em outra instalação Linux RC7 ou posterior.
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 && "$3" == "--confirm" ]] || { echo "Uso: sudo bash restaurar.sh ARQUIVO.nexobak CHAVE_ORIGINAL.key --confirm"; exit 1; }
if [[ ${NEXOIT_RESTORE_LOCK_HELD:-0} != 1 ]]; then
    exec 9>/run/lock/nexoit-maintenance.lock
    flock -n 9 || { echo "Outra operação de manutenção em andamento."; exit 1; }
fi
backup_file=$(realpath -- "$1")
key_file=$(realpath -- "$2")
[[ -f "$backup_file" && -f "$key_file" && -f /opt/nexoit/.env ]] || { echo "Arquivos ou instalação não encontrados."; exit 1; }
cd /opt/nexoit
[[ $(stat -c '%s' "$backup_file") -le 377487360 ]] || { echo "Arquivo acima do limite de restauração."; exit 1; }
stamp=$(date -u +%Y%m%d-%H%M%S)-$$
candidate="restore-$stamp.sqlite3"
previous="/app/data/backups/before-restore-$stamp.sqlite3"
install -d -m 0700 /var/backups/nexoit
safe=$(mktemp -d /var/backups/nexoit/restore-before.XXXXXX)
trap 'echo "Restauração interrompida. Backup anterior e configuração: $safe. Não apague os volumes." >&2' ERR
echo "[1/4] Validando a cópia criptografada (sem alterar o banco atual)..."
{ printf '%s\n' "$(cat "$key_file")"; cat -- "$backup_file"; } | docker compose exec -T panel-web python /app/scripts/restore_snapshot.py prepare "$candidate"
echo "[2/4] Salvando banco e configuração da máquina de destino..."
docker compose exec -T panel-web python manage.py backup --output "$previous"
docker compose exec -T panel-web python -c 'import sqlite3,sys; c=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True); assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]' "$previous"
docker compose cp "panel-web:$previous" "$safe/nexoit.sqlite3"
install -m 0600 .env "$safe/.env"
rollback() {
    trap - ERR
    set +e
    echo "Falha ao aplicar a restauração; tentando recuperar o banco anterior."
    docker compose stop proxy panel-sync panel-web
    install -m 0600 "$safe/.env" .env
    if docker compose run --rm -T --no-deps --entrypoint python panel-web /app/scripts/restore_snapshot.py rollback "$(basename "$previous")" &&
       docker compose up -d --wait --wait-timeout 300 --force-recreate && systemctl start nexoit.service; then
        echo "Banco anterior recuperado."
    else
        echo "Recuperação automática não confirmada. Backup preservado em $safe." >&2
    fi
    exit 1
}
trap rollback ERR
echo "[3/4] Parando o painel para substituir o banco com segurança..."
systemctl stop nexoit.service
docker compose stop proxy panel-sync panel-web
docker compose run --rm -T --no-deps --entrypoint python panel-web /app/scripts/restore_snapshot.py apply "$candidate"
# Somente a chave original muda; IP, origens HTTPS e demais opções do destino ficam intactos.
python3 - "$key_file" <<'PY'
import os, re, sys, tempfile
from pathlib import Path
key=Path(sys.argv[1]).read_text(encoding='ascii').strip()
if not re.fullmatch(r'[A-Za-z0-9_-]{50,256}',key):
    raise SystemExit('Chave inválida.')
path=Path('.env')
text=path.read_text(encoding='utf-8')
text,count=re.subn(r'^SECRET_KEY=.*$',lambda _: 'SECRET_KEY='+key,text,flags=re.M)
if count != 1:
    raise SystemExit('Configuração de chave inválida.')
fd,tmp=tempfile.mkstemp(prefix='.env-restore-',dir='.')
with os.fdopen(fd,'w',encoding='utf-8') as file:
    file.write(text); file.flush(); os.fsync(file.fileno())
os.replace(tmp,path)
PY
echo "[4/4] Iniciando a instalação restaurada..."
docker compose up -d --wait --wait-timeout 300 --force-recreate
systemctl start nexoit.service
bash scripts/verify_https.sh
trap - ERR
printf '\nRestauração concluída. Backup anterior: %s\n' "$safe"
echo "Entre com a conta e MFA da origem. Revise os conectores e reautorize o destino na nuvem."
