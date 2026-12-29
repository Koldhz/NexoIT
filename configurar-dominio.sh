#!/usr/bin/env bash
# Configuração de domínio somente pelo administrador do host, preservando dados e segredo.
set -Eeuo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 1 ]] || { echo "Uso: sudo bash configurar-dominio.sh painel.exemplo.com"; exit 1; }
cd /opt/nexoit
if [[ ${NEXOIT_DOMAIN_LOCK_HELD:-0} != 1 ]]; then
    exec 9>/run/lock/nexoit-maintenance.lock
    flock -n 9 || { echo "Outra manutenção está em execução."; exit 1; }
fi
domain=${1,,}
python3 - "$domain" <<'PY'
import re,sys,ipaddress
d=sys.argv[1]
if len(d)>253 or '.' not in d or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',x) for x in d.split('.')) or not re.search(r'[a-z]',d.split('.')[-1]) or d.endswith(('.local','.internal','.localhost','.home.arpa','.test','.invalid','.example')):
    raise SystemExit('Informe um domínio público válido, sem https:// ou porta.')
PY
[[ -f .env ]] || { echo "Instale o painel primeiro."; exit 1; }
timeout 10s getent ahostsv4 "$domain" >/dev/null || { echo "Domínio ainda não resolve no DNS."; exit 1; }
unset PANEL_HOST PANEL_PORT BIND_IP CADDY_CONFIG COMPOSE_FILE COMPOSE_PROJECT_NAME
safe=$(mktemp /opt/nexoit/.env-before-domain.XXXXXX)
install -m 0600 .env "$safe"
rollback() {
    trap - ERR TERM INT
    echo "Falha na configuração. Restaurando o acesso anterior."
    install -m 0600 "$safe" .env
    if docker compose up -d --wait --wait-timeout 300 --force-recreate && bash scripts/verify_https.sh; then
        echo "Acesso anterior verificado."
    else
        echo "Atenção: retorno ao acesso anterior não validado; confira a VM por SSH." >&2
    fi
    exit 1
}
trap rollback ERR TERM INT
python3 - "$domain" <<'PY'
from pathlib import Path
import re,sys,os,tempfile
domain=sys.argv[1]
path=Path('.env'); text=path.read_text(encoding='utf-8')
updates={'PANEL_HOST':domain,'PANEL_PORT':'443','ALLOWED_HOSTS':'localhost,127.0.0.1,'+domain,'CSRF_TRUSTED_ORIGINS':'https://'+domain,'CADDY_CONFIG':'Caddyfile.public','COMPOSE_FILE':'compose.yaml:compose.domain.yaml'}
for key,value in updates.items():
    text,count=re.subn(r'^'+key+r'=.*$',lambda _:key+'='+value,text,flags=re.M)
    if count==0: text=text.rstrip()+'\n'+key+'='+value+'\n'
    elif count!=1: raise SystemExit('Configuração duplicada.')
fd,tmp=tempfile.mkstemp(dir='.',prefix='.env-domain-')
with os.fdopen(fd,'w') as file: file.write(text); file.flush(); os.fsync(file.fileno())
os.replace(tmp,path)
PY
unset PANEL_HOST PANEL_PORT BIND_IP CADDY_CONFIG COMPOSE_FILE COMPOSE_PROJECT_NAME
docker compose config --quiet
docker compose up -d --wait --wait-timeout 300 --force-recreate
bash scripts/verify_https.sh
trap - ERR TERM INT
echo "Domínio configurado: https://$domain"
echo "Configuração anterior preservada em $safe"
