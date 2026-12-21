#!/bin/bash
# Runs once, as root, when the EC2 instance first boots (decision 033).
# Installs Docker, builds the backend image from the public repository and
# starts it on port 80. Docker restarts it after a reboot.
# Progress: /var/log/cloud-init-output.log on the instance.
set -euxo pipefail

dnf install -y docker git
systemctl enable --now docker

# 2 GB of swap: the instance has 2 GB of memory, and TensorFlow's install
# and first model load are the peaks.
fallocate -l 2G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

# The same steps as update.sh, written out so the first boot doesn't depend
# on which version of update.sh is on GitHub.
git clone --depth 1 https://github.com/StephenHu04/Fretly.git /opt/fretly
docker build -t fretly-backend /opt/fretly/backend
# Settings such as FRETLY_S3_BUCKET (README.md); empty keeps recordings on disk.
touch /etc/fretly.env
docker run -d --name fretly --restart unless-stopped -p 80:8000 -v fretly-data:/data \
  --env-file /etc/fretly.env fretly-backend
