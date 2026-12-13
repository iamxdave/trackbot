#!/usr/bin/env bash
# Instalacja trackbota na Oracle Cloud Always Free (Ubuntu 22.04/24.04, ARM Ampere A1 lub AMD).
# Użycie na serwerze:  bash scripts/oracle_setup.sh
set -euo pipefail

echo "== Aktualizacja systemu i Docker =="
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl git
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi

echo "== Synchronizacja czasu (ważne dla API giełdy) =="
sudo timedatectl set-ntp true || true

echo "== Swap 2GB (na wypadek małej maszyny) =="
if ! swapon --show | grep -q swapfile; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

cd "$(dirname "$0")/.."
[ -f .env ] || { cp .env.example .env; echo "Utworzono .env – uzupełnij go (nano .env)"; }
mkdir -p data

echo "== Budowanie i start areny =="
sudo docker compose up -d --build arena
sudo docker compose ps
echo
echo "Logi:   sudo docker compose logs -f arena"
echo "Panel:  na swoim komputerze: ssh -L 8080:127.0.0.1:8080 ubuntu@IP_SERWERA  i otwórz http://localhost:8080"
