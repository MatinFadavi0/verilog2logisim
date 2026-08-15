#!/bin/bash
# Grade every homework (homework/<HW>/main.v, written from question.md) with
# the course testbench, through Logisim. Extra arguments go to v2l.py, e.g.
# scripts/judge_all.sh --gates
cd "$(dirname "$0")/.." || exit 1
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
export V2L_FLAGS="$*"
while read -r dir tb; do
  echo "### homework/$dir  ($tb)"
  start=$SECONDS
  scripts/judge.sh "homework/$dir/main.v" "$JUDGE_DIR/$tb" 2>&1 | grep -E '^==|^wrote|rror'
  echo "    $((SECONDS - start))s"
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
