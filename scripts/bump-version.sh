#!/usr/bin/env bash
# Set the app version everywhere it is written, then rebuild the committed UI.
#   scripts/bump-version.sh 0.3.0     (or: major | minor | patch)
set -euo pipefail
cd "$(dirname "$0")/.."

current="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' backend/app/__init__.py)"
IFS=. read -r MA MI PA <<<"$current"
case "${1:-}" in
  major) new="$((MA + 1)).0.0" ;;
  minor) new="$MA.$((MI + 1)).0" ;;
  patch) new="$MA.$MI.$((PA + 1))" ;;
  [0-9]*.[0-9]*.[0-9]*) new="$1" ;;
  *) echo "usage: $0 <X.Y.Z | major | minor | patch>   (current: $current)" >&2; exit 2 ;;
esac

sed -i "s/^__version__ = \".*\"/__version__ = \"$new\"/" backend/app/__init__.py
sed -i "0,/^version = \".*\"/s//version = \"$new\"/" backend/pyproject.toml
python3 - "$new" <<'PY'
import json, sys
new = sys.argv[1]
for path in ("frontend/package.json", "frontend/package-lock.json"):
    with open(path) as fh:
        data = json.load(fh)
    data["version"] = new
    if path.endswith("lock.json"):
        data["packages"][""]["version"] = new
    with open(path, "w") as fh:
        fh.write(json.dumps(data, indent=2) + "\n")
PY
echo "version $current -> $new"
if command -v npm >/dev/null && [ -d frontend/node_modules ]; then
  (cd frontend && npm run build >/dev/null && echo "frontend/dist rebuilt")
else
  echo "Now run 'make frontend' (the committed UI hashes package.json)."
fi
