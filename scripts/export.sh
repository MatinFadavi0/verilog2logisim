#!/bin/bash
# Export a .circ to Verilog with Logisim-evolution's HDL generator (as the
# course judge does) and print the directory of generated .v files.
# usage: scripts/export.sh design.circ workdir
# JUDGE_DIR points at the judge repo (needs logisim.jar and scripts/).
set -e
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
circ="$(realpath "$1")"
work="$(realpath -m "$2")"
name="$(basename "$circ")"
mkdir -p "$work"
python3 "$JUDGE_DIR/scripts/fixboardmap.py" "$circ" > /dev/null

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
gen="$work/home/logisim_evolution_workspace/$name.tmp/main/verilog"
rm -rf "$gen"
java -Duser.home="$work/home" -Djava.awt.headless=true -jar "$JUDGE_DIR/logisim.jar" \
  -f "$circ.tmp" main ALCHITRY_AU_IO > "$work/logisim.log" 2>&1 || true
if ! ls "$gen"/circuit/*.v > /dev/null 2>&1; then
  echo "Logisim HDL export failed, see $work/logisim.log" >&2
  tail -5 "$work/logisim.log" >&2
  exit 1
fi
rm -rf "$gen/toplevel"
python3 "$JUDGE_DIR/scripts/fixgenlabels.py" "$gen"/*/*.v
echo "$gen"
