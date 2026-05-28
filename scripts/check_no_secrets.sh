#!/usr/bin/env bash
# Guard: block secrets and real personal data from entering git history.
#
# Runs before every commit/push. Scans the staged set (or, with no git repo / a
# clean index, the working tree minus ignored dirs) for:
#   - files that must never be committed: .env, *.db, *.sqlite*  (.env.example is OK)
#   - PII / secret tokens that must be scrubbed to a fictional persona before release
#
# Exits non-zero on any violation. This file deliberately names the forbidden
# tokens, so it excludes itself from the content scan.
set -euo pipefail

# Operate from the repo root when inside a repo; otherwise the current dir.
cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"

# Files that must never be committed (allow .env.example).
forbidden_file_re='(^|/)\.env($|\.)|\.db$|\.sqlite[0-9]*$'

# Case-insensitive PII / secret signatures. AIzaSy... is the Google API-key prefix.
pii_re='aditya|borivali|sfit|prebuy-aditya-kMNZW|AIzaSy[0-9A-Za-z_-]{10,}'

# ---- collect the file list ---------------------------------------------------
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  staged="$(git diff --cached --name-only --diff-filter=ACM || true)"
  if [ -n "$staged" ]; then
    files="$staged"          # pre-commit / pre-push: only what's about to land
  else
    files="$(git ls-files --cached --others --exclude-standard || true)"
  fi
else
  # No git yet (e.g. Phase 0 dry run) — scan the working tree, minus heavy/ignored dirs.
  files="$(find . -type f \
      -not -path './.git/*' -not -path './.venv/*' -not -path './venv/*' \
      -not -path '*/__pycache__/*' -not -path './.pytest_cache/*' \
      -not -path './data/*' -not -path './logs/*' -not -path './backups/*' \
      -not -name '.env' -not -name '*.db' -not -name '*.sqlite' \
      | sed 's|^\./||')"
fi

[ -z "$files" ] && { echo "check_no_secrets: no files to check"; exit 0; }

fail=0

# ---- forbidden filenames -----------------------------------------------------
while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$f" in
    *.env.example) continue ;;            # template is safe
  esac
  if printf '%s\n' "$f" | grep -Eq "$forbidden_file_re"; then
    echo "FORBIDDEN FILE: $f"
    fail=1
  fi
done <<EOF
$files
EOF

# ---- PII / secret content ----------------------------------------------------
while IFS= read -r f; do
  [ -z "$f" ] && continue
  [ -f "$f" ] || continue
  case "$f" in
    *.env.example) continue ;;
    scripts/check_no_secrets.sh) continue ;;   # this file names the tokens
  esac
  if grep -EIiq "$pii_re" "$f" 2>/dev/null; then
    echo "PII/secret token in: $f"
    grep -EIin "$pii_re" "$f" 2>/dev/null | head -3
    fail=1
  fi
done <<EOF
$files
EOF

if [ "$fail" -ne 0 ]; then
  echo ""
  echo "X check_no_secrets FAILED — remove the above before committing/pushing."
  exit 1
fi
echo "OK check_no_secrets: clean"
