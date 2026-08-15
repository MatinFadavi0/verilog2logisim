#!/bin/bash
# Grade every ai_workflow design (Verilog written from question.md following
# VERILOG_GUIDE.md) with the course testbench, through Logisim.
cd "$(dirname "$0")/.." || exit 1
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
while read -r dir tb; do
  echo "### ai_workflow/$dir  ($tb)"
  scripts/judge.sh "ai_workflow/$dir/main.v" "$JUDGE_DIR/$tb" 2>&1 | grep -E '^==|^wrote|rror'
done <<'LIST'
HW1 HW1/tb.v
HW2_Q1 HW2/tb1.v
HW2_Q2 HW2/tb2.v
HW3 HW3/tb.v
HW4_Q1 HW4/tb1.v
HW4_Q2 HW4/tb2.v
HW5 HW5/tb.v
HW7 HW7/tb.v
HW7 HW7/tb_div.v
LIST
