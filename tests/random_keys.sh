#!/bin/sh
# Presses random keys and compares what the screen promised with what was launched, in 8 processes.
#   tests/random_keys.sh [first seed] [rounds per process]
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d); pids=""; rc=0
for i in 0 1 2 3 4 5 6 7; do
  BRAIN_SEED=$((i * 5000 + ${1:-0})) BRAIN_ROUNDS=${2:-700} python3 -m unittest test_brain.Promises >"$out/$i" 2>&1 & pids="$pids $i:$!"
done
for p in $pids; do
  if wait "${p##*:}"; then echo "ok    process ${p%%:*}"; else rc=1; echo "FAIL  process ${p%%:*}"; tail -c 3000 "$out/${p%%:*}"; fi
done
rm -r "$out"; exit $rc
