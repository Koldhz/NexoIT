#!/usr/bin/env bash
# Instala a unidade somente após os arquivos e a configuração estarem em /opt.
set -euo pipefail
cd /opt/nexoit
install -m 0644 scripts/nexoit.service /etc/systemd/system/nexoit.service
install -m 0644 scripts/nexoit-restore.service /etc/systemd/system/nexoit-restore.service
install -m 0644 scripts/nexoit-restore.timer /etc/systemd/system/nexoit-restore.timer
systemctl daemon-reload
systemctl enable docker.service
systemctl enable nexoit.service
systemctl restart nexoit.service
systemctl enable --now nexoit-restore.timer
