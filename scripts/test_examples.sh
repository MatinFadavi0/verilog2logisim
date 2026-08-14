#!/bin/sh
# Convert every example and check it against Icarus Verilog through Logisim's
# own HDL export. The word-level schematic is written next to the source
# (examples/x.circ); the --gates one goes to build/examples/.
cd "$(dirname "$0")/.." || exit 1
mkdir -p build/examples
status=0
for f in examples/*.v; do
  b=$(basename "$f" .v)
  python3 v2l.py "$f" -o "examples/$b.circ" > /dev/null &&
    python3 scripts/check.py "$f" "examples/$b.circ" || status=1
  python3 v2l.py --gates "$f" -o "build/examples/$b.gates.circ" > /dev/null &&
    python3 scripts/check.py "$f" "build/examples/$b.gates.circ" || status=1
done
exit $status
