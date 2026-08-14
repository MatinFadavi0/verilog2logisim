#!/bin/bash
# Grade a Verilog design with the course judge, going through Logisim:
#   design.v --v2l--> .circ --Logisim HDL export--> Verilog --iverilog + tb--> score
# usage: judge/run.sh design.v|design.circ testbench.v
# JUDGE_DIR points at the judge repo (see judge/export.sh); V2L_FLAGS are
# passed to v2l.py (e.g. V2L_FLAGS=--gates).
set -e
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
design="$(realpath "$1")"
tb="$(realpath "$2")"
name="$(basename "${design%.*}" | tr -c 'A-Za-z0-9_\n' _)"
work="$ROOT/out/judge/$name"
rm -rf "$work"
mkdir -p "$work"

if [[ "$design" == *.circ ]]; then
  cp "$design" "$work/$name.circ"
else
  # Reference run on the Verilog itself, so design bugs aren't blamed on v2l.
  iverilog -g2009 -o "$work/ref" "$tb" "$design"
  echo "== reference (Verilog):  $(timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/ref" | grep -E 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$' | tr '\n' ' ')"

  python3 "$ROOT/v2l.py" $V2L_FLAGS "$design" -t main -o "$work/$name.circ"
fi
gen="$("$ROOT/judge/export.sh" "$work/$name.circ" "$work")"
iverilog -g2009 -o "$work/sim" "$tb" "$gen"/*/*.v
timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/sim" > "$work/result.txt" || true
grep -vE 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$|\$finish' "$work/result.txt" | head -"${SHOW:-5}"
echo "== converted (Logisim):  $(grep -E 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$' "$work/result.txt" | tr '\n' ' ')"
