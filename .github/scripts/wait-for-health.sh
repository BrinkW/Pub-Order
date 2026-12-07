#!/usr/bin/env bash
# Wait until a deployed site's /api/health reports the expected commit with a reachable
# database. Usage: wait-for-health.sh <site URL> <commit SHA> [timeout seconds, default 900]
# Free-tier services can take several minutes to pull the image and start.
set -euo pipefail

url="${1%/}/api/health"
sha="$2"
deadline=$(( $(date +%s) + ${3:-900} ))

while [ "$(date +%s)" -lt "$deadline" ]; do
  health="$(curl -s --max-time 20 "$url" || true)"
  commit="$(echo "$health" | jq -r '.commit // empty' 2>/dev/null || true)"
  database="$(echo "$health" | jq -r '.database // empty' 2>/dev/null || true)"
  if [ "$commit" = "$sha" ] && [ "$database" = "reachable" ]; then
    echo "$health"
    echo "Live: $url reports $sha"
    exit 0
  fi
  echo "Waiting: ${commit:-no answer yet} (want $sha)"
  sleep 15
done

echo "Timed out waiting for $url to report $sha" >&2
exit 1
