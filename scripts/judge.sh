#!/bin/bash
# Grade a design with a course testbench, going through Logisim like the judge:
#   design.v --v2l--> .circ --Logisim HDL export--> Verilog --iverilog + tb--> score
# usage: scripts/judge.sh design.v|design.circ testbench.v
#
# For a .v the schematic is written next to it (design.circ); with V2L_FLAGS
# set (e.g. V2L_FLAGS=--gates) it goes to build/ instead, so the default
# schematic isn't overwritten. Logs and simulations go to build/judge/.
# JUDGE_DIR points at the judge repo (see scripts/export.sh).
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
design="$(realpath "$1")"
tb="$(realpath "$2")"
name="$(basename "${design%.*}")"
tag="$(basename "$(dirname "$design")")_${name}_$(basename "${tb%.*}")"
work="$ROOT/build/judge/$(echo "$tag" | tr -c 'A-Za-z0-9_\n' _)"
rm -rf "$work"
mkdir -p "$work"

if [[ "$design" == *.circ ]]; then
  circ="$design"
else
  # Reference run on the Verilog itself, so design bugs aren't blamed on v2l.
  iverilog -g2009 -o "$work/ref" "$tb" "$design"
  echo "== reference (Verilog):  $(timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/ref" | grep -E 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$' | tr '\n' ' ')"
  if [[ -n "$V2L_FLAGS" ]]; then
    circ="$work/$name.circ"
  else
    circ="${design%.v}.circ"
  fi
  python3 "$ROOT/v2l.py" $V2L_FLAGS "$design" -t main -o "$circ"
fi
cp "$circ" "$work/main.circ"  # export.sh writes a .tmp next to its input
gen="$("$ROOT/scripts/export.sh" "$work/main.circ" "$work")"
iverilog -g2009 -o "$work/sim" "$tb" "$gen"/*/*.v
timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/sim" > "$work/result.txt" || true
grep -vE 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$|\$finish' "$work/result.txt" | head -"${SHOW:-5}"
echo "== converted (Logisim):  $(grep -E 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$' "$work/result.txt" | tr '\n' ' ')"
