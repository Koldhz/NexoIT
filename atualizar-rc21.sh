#!/usr/bin/env bash
# Recupera RC4/RC5/RC6 após limpeza de /tmp, mantendo a chave e os volumes originais.
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo "Execute com sudo."; exit 1; }
exec 9>/run/lock/nexoit-maintenance.lock
echo "Aguardando liberação da manutenção (até 120 segundos)..."
flock -w 120 9 || { echo "Outra manutencao continua em andamento. Tente novamente quando concluir."; exit 1; }
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
target=/opt/nexoit
[[ $source_dir != "$target" ]] || { echo "Extraia o pacote em outra pasta."; exit 1; }
cd "$source_dir"
[[ -f compose.yaml && -f scripts/recover_vm_env.py ]] || { echo "Use o pacote RC21 completo."; exit 1; }
command -v docker >/dev/null && command -v python3 >/dev/null || { echo "Docker e Python3 são necessários nesta VM."; exit 1; }
docker inspect nexo-it-panel-web-1 >/dev/null
for volume in panel_data panel_static caddy_data caddy_config; do
    docker volume inspect "nexo-it_$volume" >/dev/null
done
if [[ -e "$target" && ! -f "$target/compose.yaml" ]]; then
    echo "Pasta $target já existe sem compose.yaml. Verifique antes de continuar."
    exit 1
fi
echo "[1/5] Backup consistente do banco existente..."
install -d -m 0700 /var/backups/nexoit
backup=$(mktemp -d /var/backups/nexoit/antes-rc21.XXXXXX)
stamp=$(date -u +%Y%m%d-%H%M%S)-$$
snapshot="/app/data/backups/upgrade-rc21-$stamp.sqlite3"
trap 'echo "Operação interrompida. Não remova os containers ou volumes originais. Backup: $backup" >&2' ERR
docker exec nexo-it-panel-web-1 python manage.py backup --output "$snapshot"
docker exec nexo-it-panel-web-1 python -c 'import sqlite3,sys; c=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True); assert c.execute("PRAGMA integrity_check").fetchall()==[("ok",)]' "$snapshot"
docker cp "nexo-it-panel-web-1:$snapshot" "$backup/nexoit.sqlite3"
chmod 600 "$backup/nexoit.sqlite3"

echo "[2/5] Restaurando código em diretório permanente..."
install -d -m 0700 "$target"
# Se houver configuração original, copie-a. Se /tmp foi limpo, leia a configuração
# efetiva do container em memória, sem criar nova chave ou mostrar credenciais.
if [[ ! -f "$target/.env" ]]; then
    if [[ -f /tmp/NexoIT/.env ]]; then
        install -m 0600 /tmp/NexoIT/.env "$target/.env"
    else
        python3 scripts/recover_vm_env.py "$target/.env"
    fi
fi
chmod 600 "$target/.env"
# Apenas arquivos da versão limpa; nunca copie .env, banco, logs ou certificados.
for item in config docs panel scripts static templates vendor agents .dockerignore .env.example .gitignore Caddyfile Caddyfile.public compose.yaml compose.domain.yaml Dockerfile manage.py README.md LICENSE VALIDATION.md CONTRIBUTING.md SECURITY.md LEIA-ME-PRIMEIRO.md requirements.txt requirements-local.txt instalar.sh recuperar-rc6.sh atualizar-rc21.sh restaurar.sh configurar-dominio.sh; do
    cp -a -- "$source_dir/$item" "$target/"
done
cd "$target"
unset PANEL_HOST PANEL_PORT BIND_IP CADDY_CONFIG COMPOSE_PROJECT_NAME COMPOSE_FILE
docker compose config --quiet
# Antes de recriar, confirme que a chave efetiva é a mesma da instalação anterior.
docker compose config --format json | python3 -c 'import json,subprocess,sys; new=json.load(sys.stdin)["services"]["panel-web"]["environment"]; old=json.loads(subprocess.check_output(["docker","inspect","nexo-it-panel-web-1"],text=True))[0]["Config"]["Env"]; old=dict(v.split("=",1) for v in old if "=" in v); assert len(new["SECRET_KEY"])>=50 and new["SECRET_KEY"]==old["SECRET_KEY"], "A chave não coincide; interrompido."'
echo "[3/5] Reconstruindo os serviços com os mesmos volumes..."
docker compose build --pull
docker compose up -d --wait --wait-timeout 300 --force-recreate

echo "[4/5] Ativando inicialização automática após a rede..."
bash scripts/enable_vm_boot.sh
echo "[5/5] Validando HTTPS..."
host=$(sed -n 's/^PANEL_HOST=//p' .env)
port=$(sed -n 's/^PANEL_PORT=//p' .env)
bash scripts/verify_https.sh
printf '\nNexoIT recuperado: https://%s:%s\nInstalação: %s\nBackup: %s\n' "$host" "$port" "$target" "$backup"
echo "MFA, senha, certificado e banco originais preservados. Serviço nexoit habilitado no boot."
