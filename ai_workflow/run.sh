#!/bin/bash
# Grade every AI-workflow design (Verilog written from question.md following
# PROMPT.md) with the course testbench, through Logisim.
cd "$(dirname "$0")/.." || exit 1
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
while read -r dir tb; do
  echo "### ai_workflow/$dir  ($tb)"
  scripts/judge.sh "ai_workflow/$dir/main.v" "$JUDGE_DIR/$tb" 2>&1 | grep -E '^==|^wrote|rror'
done <<'LIST'
HW1 HW1/tb.v
HW2_Q1 HW2/tb1.v
HW2_Q2 HW2/tb2.v
LIST
