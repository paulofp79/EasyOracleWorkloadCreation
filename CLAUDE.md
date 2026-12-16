# Instructions for Claude

## Version number: bump it with every change

Every change to this app (feature, fix, UI text, docs that ship with it) gets a new version number, in the
same commit. The version shows as the `vX.Y.Z` badge in the UI header (from `/api/health`).

* Semantic versioning: **patch** (0.3.0 → 0.3.1) for fixes and small changes, **minor** (0.3.1 → 0.4.0) for
  new features or new options, **major** only when the user asks.
* Use `scripts/bump-version.sh <patch|minor|major|X.Y.Z>`: it updates `backend/app/__init__.py`,
  `backend/pyproject.toml`, `frontend/package.json` and `frontend/package-lock.json`, and rebuilds
  `frontend/dist` (the committed UI hashes `package.json`; `make frontend` if npm is missing).
* `backend/tests/test_version.py` fails if those files disagree.
* Say the new version in the commit message and in the reply to the user.
