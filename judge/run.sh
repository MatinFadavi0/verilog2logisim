#!/bin/bash
# Grade a Verilog design with the course judge, going through Logisim:
#   design.v --v2l--> .circ --Logisim HDL export--> Verilog --iverilog + tb--> score
# usage: judge/run.sh design.v|design.circ testbench.v
# JUDGE_DIR points at the judge repo (needs logisim.jar and scripts/).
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

  python3 "$ROOT/v2l.py" "$design" -t main -o "$work/$name.circ"
fi
python3 "$JUDGE_DIR/scripts/fixboardmap.py" "$work/$name.circ" > /dev/null

# Logisim writes its HDL export under ~/logisim_evolution_workspace and reads
# the HDL language from Java prefs; give it a private home so neither touches
# the real user's settings.
prefs="$work/home/.java/.userPrefs/com/cburch/logisim"
mkdir -p "$prefs"
cat > "$prefs/prefs.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<!DOCTYPE map SYSTEM "http://java.sun.com/dtd/preferences.dtd">
<map MAP_XML_VERSION="1.0">
  <entry key="afterAdd" value="Verilog"/>
</map>
XML
java -Duser.home="$work/home" -Djava.awt.headless=true -jar "$JUDGE_DIR/logisim.jar" \
  -f "$work/$name.circ.tmp" main ALCHITRY_AU_IO > "$work/logisim.log" 2>&1 || true
gen="$work/home/logisim_evolution_workspace/$name.circ.tmp/main/verilog"
if ! ls "$gen"/circuit/*.v > /dev/null 2>&1; then
  echo "Logisim HDL export failed, see $work/logisim.log"
  tail -5 "$work/logisim.log"
  exit 1
fi
rm -rf "$gen/toplevel"
python3 "$JUDGE_DIR/scripts/fixgenlabels.py" "$gen"/*/*.v
iverilog -g2009 -o "$work/sim" "$tb" "$gen"/*/*.v
timeout "${SIM_TIMEOUT:-600}" vvp -n "$work/sim" > "$work/result.txt" || true
grep -vE 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$|\$finish' "$work/result.txt" | head -"${SHOW:-5}"
echo "== converted (Logisim):  $(grep -E 'ACCEPTED|FAILED|^ *[0-9]+ */ *[0-9]+ *$' "$work/result.txt" | tr '\n' ' ')"
