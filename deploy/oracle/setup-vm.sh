#!/usr/bin/env bash
# One-time setup of a fresh Oracle Cloud Ubuntu 24.04 (Arm) VM for ResearchOS.
# Run on the VM as the default `ubuntu` user:  bash setup-vm.sh
# Installs Docker from Ubuntu's own packages, opens ports 80/443 in the VM's firewall (Oracle's Ubuntu
# images reject them by default; the cloud Security List must allow them too) and adds 2 GB of swap.
set -euo pipefail

echo "==> Updating packages"
sudo apt-get update -y
sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y

echo "==> Installing Docker, Compose and git"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io docker-compose-v2 git iptables-persistent
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

echo "==> Opening TCP 80 and 443 in the VM firewall"
for port in 443 80; do
  if ! sudo iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null; then
    reject_line=$(sudo iptables -L INPUT --line-numbers | awk '/REJECT/ {print $1; exit}')
    if [ -n "${reject_line}" ]; then
      sudo iptables -I INPUT "${reject_line}" -p tcp -m state --state NEW --dport "$port" -j ACCEPT
    else
      sudo iptables -A INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT
    fi
  fi
done
sudo netfilter-persistent save

echo "==> Adding 2 GB swap (helps the image build on a 6 GB VM)"
if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "==> Automatic security updates"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y unattended-upgrades
sudo dpkg-reconfigure -f noninteractive unattended-upgrades

echo
echo "Done. Log out and back in (so the docker group applies), then follow DEPLOYMENT_GUIDE.md §6."
