#!/bin/bash
cd "$(dirname "$0")/.." || exit 1
mkdir -p build/gates
status=0
for f in examples/*/*.v; do
  circ="${f%.v}.circ"
  python3 -m verilog2logisim "$f" -o "$circ" > /dev/null &&
    python3 tools/check.py "$f" "$circ" || status=1
done
for f in examples/basics/*.v; do
  b=$(basename "$f" .v)
  python3 -m verilog2logisim --gates "$f" -o "build/gates/$b.circ" > /dev/null &&
    python3 tools/check.py "$f" "build/gates/$b.circ" || status=1
done
exit $status
