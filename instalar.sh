#!/usr/bin/env bash
# Instala o NexoIT em uma VM Debian/Ubuntu, sem alterar firewall ou rede.
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
die() { echo "ERRO: $*" >&2; exit 1; }
trap 'echo "Instalação interrompida na linha $LINENO. Corrija o erro e execute novamente; os dados serão preservados." >&2' ERR
usage() { echo "Uso: sudo bash instalar.sh [--ip IP_DA_VM] [--port 9443] [--domain painel.exemplo.com]"; }

ip_vm=""
port=9443
domain=""
while (($#)); do
    case "$1" in
        --ip) [[ $# -ge 2 ]] || die "Informe o IP."; ip_vm=$2; shift 2 ;;
        --port) [[ $# -ge 2 ]] || die "Informe a porta."; port=$2; shift 2 ;;
        --domain) [[ $# -ge 2 ]] || die "Informe o domínio."; domain=$2; shift 2 ;;
        --help|-h) usage; exit 0 ;;
        *) usage; die "Opção desconhecida: $1" ;;
    esac
done
[[ $EUID -eq 0 ]] || die "Execute com sudo."
[[ -f /etc/os-release ]] || die "Sistema não identificado."
[[ ! -d /etc/pve ]] || die "Execute dentro da VM, não no host Proxmox."
. /etc/os-release
[[ $ID == debian || $ID == ubuntu ]] || die "Use uma VM Debian ou Ubuntu."

# /tmp é apagado no boot em várias distribuições. O Compose precisa de arquivos permanentes.
if [[ $(pwd) != /opt/nexoit ]]; then
    [[ ! -e /opt/nexoit ]] || die "Já existe /opt/nexoit. Para continuar, execute sudo bash /opt/nexoit/instalar.sh."
    install -d -m 0700 /opt/nexoit
    for item in config docs panel scripts static templates vendor agents .dockerignore .env.example .gitignore Caddyfile Caddyfile.public compose.yaml compose.domain.yaml Dockerfile manage.py README.md LICENSE VALIDATION.md CONTRIBUTING.md SECURITY.md LEIA-ME-PRIMEIRO.md requirements.txt requirements-local.txt instalar.sh recuperar-rc6.sh atualizar-rc21.sh restaurar.sh configurar-dominio.sh; do
        cp -a -- "$item" /opt/nexoit/
    done
    cd /opt/nexoit
fi
[[ $port =~ ^[0-9]{1,5}$ ]] && ((10#$port >= 1024 && 10#$port <= 65535)) || die "Porta inválida (1024–65535)."
port=$((10#$port))

# O IP precisa existir na própria VM; não aceitamos bind em todas as interfaces.
command -v ip >/dev/null || die "O comando ip (iproute2) é obrigatório."
mapfile -t ips < <(ip -4 -o addr show scope global | awk '{split($4,a,"/"); print a[1]}' | sort -u)
if [[ -z $ip_vm ]]; then
    if [[ -f .env ]]; then
        ip_vm=$(sed -n 's/^BIND_IP=//p' .env)
        port=$(sed -n 's/^PANEL_PORT=//p' .env)
    elif (("${#ips[@]}" == 1)); then
        ip_vm=${ips[0]}
        echo "IP detectado: $ip_vm"
    else
        printf 'IPs desta VM:\n%s\n' "${ips[*]}"
        read -r -p "Informe o IP fixo desejado: " ip_vm
    fi
fi
printf '%s\n' "${ips[@]}" | grep -Fxq -- "$ip_vm" || die "O IP informado não está configurado nesta VM."
[[ $ip_vm =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && $ip_vm != 0.0.0.0 ]] || die "Informe um IPv4 válido."
[[ $port =~ ^[0-9]{1,5}$ ]] && { ((10#$port >= 1024 && 10#$port <= 65535)) || { [[ $port == 443 ]] && grep -Fxq "CADDY_CONFIG=Caddyfile.public" .env; }; } || die "Porta inválida."
port=$((10#$port))

# Reexecuções conservam a chave, os usuários, o certificado e os volumes.
if [[ -f .env ]]; then
    grep -Fxq "BIND_IP=$ip_vm" .env && grep -Fxq "PANEL_PORT=$port" .env || die "A configuração existente usa outro IP/porta. Não foi alterada."
fi
echo "[1/5] Preparando dependências..."
apt-get update
apt-get install -y ca-certificates curl openssl
if ! command -v docker >/dev/null; then
    # Repositório oficial do Docker, somente quando o Engine ainda não existe.
    install -m 0755 -d /etc/apt/keyrings
    curl --fail --silent --show-error --location "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    codename=${UBUNTU_CODENAME:-$VERSION_CODENAME}
    printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' "$(dpkg --print-architecture)" "$ID" "$codename" > /etc/apt/sources.list.d/docker.list
    chmod 0644 /etc/apt/sources.list.d/docker.list
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
if ! docker compose version >/dev/null 2>&1; then
    apt-get install -y docker-compose-plugin || die "Instale o plugin Docker Compose V2 compatível com o Docker existente."
fi
if ! docker info >/dev/null 2>&1; then systemctl enable --now docker; fi
systemctl enable docker.service
docker info >/dev/null

echo "[2/5] Preparando configuração exclusiva..."
if [[ ! -f .env ]]; then
    if docker volume inspect nexo-it_panel_data >/dev/null 2>&1; then
        die "Volume existente sem .env. Não crie uma nova chave; use atualizar-rc21.sh do pacote completo."
    fi
    # Nenhuma credencial da instalação Windows é reutilizada.
    (set -o noclobber; cat > .env <<EOF
SECRET_KEY=$(openssl rand -hex 48)
PANEL_HOST=$ip_vm
PANEL_PORT=$port
BIND_IP=$ip_vm
ALLOWED_HOSTS=localhost,127.0.0.1,$ip_vm
CSRF_TRUSTED_ORIGINS=https://$ip_vm:$port
TIME_ZONE=America/Sao_Paulo
EOF
    )
fi
chmod 600 .env
# Evita que variáveis exportadas pelo terminal sobrescrevam o IP definido no arquivo.
unset PANEL_HOST PANEL_PORT BIND_IP CADDY_CONFIG COMPOSE_PROJECT_NAME COMPOSE_FILE
docker compose --env-file .env config --quiet

echo "[3/5] Construindo e iniciando os serviços (pode levar alguns minutos)..."
docker compose --env-file .env up -d --build --wait --wait-timeout 300

echo "[4/5] Verificando o HTTPS e exportando apenas o certificado público..."
bash scripts/verify_https.sh

echo "[5/5] Preparando administrador..."
bash scripts/enable_vm_boot.sh
docker compose --env-file .env exec -T panel-web python manage.py bootstrap_vm_admin
host=$(sed -n 's/^PANEL_HOST=//p' .env)
printf '\nNexoIT instalado!\nEndereço: https://%s:%s\n' "$host" "$port"
if ! grep -Fxq "CADDY_CONFIG=Caddyfile.public" .env; then
    echo "Certificado público: $PWD/NexoIT-CA.crt"
    openssl x509 -in NexoIT-CA.crt -noout -fingerprint -sha256
    echo "Transfira a CA por SSH/SCP e importe no cliente de teste."
fi
echo "Os serviços reiniciam automaticamente."
if [[ -n "$domain" ]]; then bash configurar-dominio.sh "$domain"; fi
