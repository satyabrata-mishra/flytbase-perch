#!/usr/bin/env sh
# Build the dashboard as static files and place them where FastAPI serves them.
set -e
cd "$(dirname "$0")/frontend"
NEXT_PUBLIC_API_BASE= npm run build
rm -rf ../backend/static
cp -r out ../backend/static
