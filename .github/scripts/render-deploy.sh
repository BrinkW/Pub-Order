#!/usr/bin/env bash
# Ask Render to deploy one image (staging or production). Usage: render-deploy.sh <image>
# RENDER_DEPLOY_HOOK is the service's deploy hook URL, stored as a GitHub Environment secret;
# imgURL tells an image-backed service which image to pull, so nothing is rebuilt.
set -euo pipefail

image="$1"
: "${RENDER_DEPLOY_HOOK:?RENDER_DEPLOY_HOOK is not set for this environment}"
encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$image")"
curl --fail-with-body -sS -o /dev/null -X POST "${RENDER_DEPLOY_HOOK}&imgURL=${encoded}"
echo "Render is deploying $image"
