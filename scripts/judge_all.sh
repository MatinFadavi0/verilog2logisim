#!/bin/bash
# Grade every homework design with its course testbench through Logisim.
# Extra arguments are passed to v2l.py, e.g. scripts/judge_all.sh --gates
cd "$(dirname "$0")/.." || exit 1
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
export V2L_FLAGS="$*"
while read -r design tb; do
  echo "### homework/$design  ($tb)"
  start=$SECONDS
  scripts/judge.sh "homework/$design" "$JUDGE_DIR/$tb" 2>&1 | grep -E '^==|^wrote|rror'
  echo "    $((SECONDS - start))s"
done <<'LIST'
HW1/adder_sub.v HW1/tb.v
HW2/q1.v HW2/tb1.v
HW2/multiplier.v HW2/tb2.v
HW2/divider.v HW2/tb3.v
HW3/alu.v HW3/tb.v
HW4/regfile.v HW4/tb1.v
HW4/memory.v HW4/tb2.v
HW5/cpu.v HW5/tb.v
HW7/cpu.v HW7/tb.v
HW7/cpu.v HW7/tb_div.v
LIST
