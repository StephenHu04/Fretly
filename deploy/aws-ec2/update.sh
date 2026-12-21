#!/bin/bash
# Build the backend from the latest main and replace the running container.
# Run on the instance as root; deploy/aws-ec2/README.md shows how to run it
# from a laptop through Systems Manager.
set -euxo pipefail

cd /opt/fretly
git fetch --depth 1 origin main
git reset --hard origin/main
docker build -t fretly-backend backend
docker rm -f fretly 2>/dev/null || true
# Settings such as FRETLY_S3_BUCKET (README.md); empty keeps recordings on disk.
touch /etc/fretly.env
docker run -d --name fretly --restart unless-stopped -p 80:8000 -v fretly-data:/data \
  --env-file /etc/fretly.env fretly-backend
docker image prune -f
