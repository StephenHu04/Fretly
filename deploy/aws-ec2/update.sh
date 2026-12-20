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
docker run -d --name fretly --restart unless-stopped -p 80:8000 -v fretly-data:/data fretly-backend
docker image prune -f
