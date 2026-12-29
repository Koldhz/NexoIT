#!/usr/bin/env bash
# Aguarda que o endereço fixo esteja disponível antes de publicar a porta Docker.
set -euo pipefail
cd /opt/nexoit
bind=$(sed -n 's/^BIND_IP=//p' .env)
[[ $bind =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "BIND_IP inválido."; exit 1; }
for attempt in $(seq 1 60); do
    if ip -4 -o addr show scope global | awk '{split($4,a,"/"); print a[1]}' | grep -Fxq "$bind"; then exit 0; fi
    sleep 2
done
echo "Endereço fixo ainda indisponível: $bind" >&2
exit 1
