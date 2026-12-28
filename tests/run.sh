#!/bin/sh
# All tests, in parallel. Exit code 0 only if every group passes.
# Groups that drive the real window are slow, so each of their tests gets its own process.
# JOBS: how many at once. They mostly wait, so a few for each processor.
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d); export out
cpus=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)
# A stuck test is ended, and shows where it was stuck. (A Mac has no `timeout` command.)
cat >"$out/one.py" <<'P'
import faulthandler, sys, unittest
faulthandler.dump_traceback_later(240, exit=True)
sys.path.insert(0, ".")
unittest.main(module=None, argv=["test", sys.argv[1]])
P
python3 - <<'P' | xargs -P "${JOBS:-$((cpus * 3))}" -n 1 sh -c '
if python3 "$out/one.py" "test_brain.$1" >"$out/$1" 2>&1; then echo "ok    $1: $(grep "^Ran" "$out/$1")"
else echo x >"$out/failed"; echo "FAIL  $1"; cat "$out/$1"; fi' _
import ast
for c in ast.parse(open("test_brain.py").read()).body:
    if isinstance(c, ast.ClassDef) and any(getattr(b, "attr", "") == "TestCase" for b in c.bases):
        tests = [f.name for f in c.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test_")]
        slow = c.name in ("Window", "Permissions", "Accounts", "Promises", "Hostile", "Files", "Commands", "Reuse", "Meaning", "Unsure", "Awkward", "DemoMode", "DaysLater")
        print(*([f"{c.name}.{t}" for t in tests] if slow else [c.name]), sep="\n")
P
rc=0; [ -e "$out/failed" ] && rc=1
rm -r "$out"; exit $rc
