#!/usr/bin/env bash
# Static enforcement for the shared error-handling contract (§10).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

fail=0

echo "== raise HTTPException in backend/api + backend/services =="
if matches=$(grep -rn "raise HTTPException" backend/api backend/services 2>/dev/null || true); then
  if [[ -n "$matches" ]]; then
    echo "$matches"
    echo "FAIL: raise HTTPException is banned outside tests; use AppError subclasses."
    fail=1
  else
    echo "ok"
  fi
fi

echo "== bare except Exception: pass in backend =="
if matches=$(grep -rnE "except Exception:\s*pass" backend --include='*.py' 2>/dev/null || true); then
  if [[ -n "$matches" ]]; then
    echo "$matches"
    echo "FAIL: silent except Exception: pass is banned."
    fail=1
  else
    echo "ok"
  fi
fi

echo "== client instanceof Error ? …message (prefer getErrorMessage) =="
# Matches ternary forms like: err instanceof Error ? err.message
if matches=$(grep -rnE "instanceof Error\s*\?\s*[^:?]*\.message" client/src --include='*.ts' --include='*.tsx' 2>/dev/null || true); then
  if [[ -n "$matches" ]]; then
    echo "$matches"
    echo "FAIL: use getErrorMessage(...) instead of instanceof Error ? …message."
    fail=1
  else
    echo "ok"
  fi
fi

if [[ "$fail" -ne 0 ]]; then
  exit 1
fi

echo "All error-handling static checks passed."
