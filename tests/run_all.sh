#!/bin/sh
# Convert every example in both modes and check each one against Icarus
# Verilog through Logisim's own HDL export.
cd "$(dirname "$0")/.." || exit 1
mkdir -p out
status=0
for f in examples/*.v; do
  b=$(basename "$f" .v)
  for mode in word gates; do
    flag=""; [ $mode = gates ] && flag="--gates"
    python3 v2l.py $flag "$f" -o "out/$b.$mode.circ" > /dev/null &&
      python3 tests/check.py "$f" "out/$b.$mode.circ" || status=1
  done
done
exit $status
