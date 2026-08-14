#!/bin/bash
# Grade every homework design with its course testbench through Logisim.
# Extra arguments are passed to v2l.py, e.g. judge/run_all.sh --gates
cd "$(dirname "$0")/.." || exit 1
JUDGE_DIR="${JUDGE_DIR:-$HOME/judge}"
export V2L_FLAGS="$*"
while read -r design tb; do
  echo "### $design  ($tb)"
  start=$SECONDS
  judge/run.sh "judge/designs/$design" "$JUDGE_DIR/$tb" 2>&1 | grep -E '^==|^wrote|rror'
  echo "    $((SECONDS - start))s"
done <<'LIST'
hw1.v HW1/tb.v
hw2_q1.v HW2/tb1.v
hw2_mul.v HW2/tb2.v
hw2_div.v HW2/tb3.v
hw3_alu.v HW3/tb.v
hw4_regfile.v HW4/tb1.v
hw4_mem.v HW4/tb2.v
hw5_cpu.v HW5/tb.v
hw7_cpu.v HW7/tb.v
hw7_cpu.v HW7/tb_div.v
LIST
