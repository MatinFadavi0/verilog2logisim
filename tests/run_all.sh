#!/bin/sh
# Convert every example and check it against Icarus Verilog.
cd "$(dirname "$0")/.." || exit 1
mkdir -p out
status=0
for f in examples/*.v; do
  b=$(basename "$f" .v)
  python3 v2l.py "$f" -o "out/$b.circ" && python3 tests/check.py "$f" "out/$b.circ" || status=1
done
exit $status
