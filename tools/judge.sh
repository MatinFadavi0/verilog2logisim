#!/bin/bash
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
design="$(realpath "$1")"
tb="$(realpath "$2")"
name="$(basename "${design%.*}")"
work="$ROOT/build/judge/${name}_$(basename "${tb%.*}")"
rm -rf "$work"
mkdir -p "$work"
summary() { grep -E 'ACCEPTED|FAILED|PASS|FAIL|^ *[0-9]+ */ *[0-9]+ *$' "$1" | tr '\n' ' '; }

if [[ "$design" == *.circ ]]; then
  circ="$design"
else
  iverilog -g2012 -o "$work/ref" "$tb" "$design"
  timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/ref" > "$work/reference.txt" || true
  echo "== reference (Verilog):  $(summary "$work/reference.txt")"
  if [[ -n "$V2L_FLAGS" ]]; then circ="$work/$name.circ"; else circ="${design%.v}.circ"; fi
  (cd "$ROOT" && python3 -m verilog2logisim $V2L_FLAGS "$design" -o "$circ")
fi
gen="$(python3 "$ROOT/tools/logisim_export.py" "$circ" "$work")"
iverilog -g2012 -o "$work/sim" "$tb" $(find "$gen" -name '*.v' | sort)
timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/sim" > "$work/result.txt" || true
grep -vE 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$|\$finish' "$work/result.txt" | head -"${SHOW:-5}"
echo "== converted (Logisim):  $(summary "$work/result.txt")"
