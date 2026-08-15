# Getting Verilog from an AI that converts into a good schematic

v2l draws exactly the circuit the Verilog describes, so the schematic is only as clear as
the Verilog's structure. Give the AI the question **and** this prompt:

```text
Write synthesizable Verilog for the question below. It will be converted into a Logisim
schematic, so write it the way the circuit would be drawn:

- Top module named `main`. Use exactly the port names and widths of the testbench if one
  is given (otherwise the question's). Ports at most 64 bits wide.
- One module per hardware block (datapath pieces, control, register file, memory banks…),
  each small. Reuse a module instead of copying logic. Give instances and registers
  clear names.
- Implement the algorithm the question asks for (e.g. "carry-save adder", "16 cycles",
  "restoring division") explicitly; don't replace it with `*`, `/` or `%`.
- Registers: one `always @(posedge clk)` per register or small group, with the smallest
  width that works. No `for` loops over individual bits; `for` loops over array words
  are fine.
- Arrays (`reg [31:0] mem [0:N-1]`) for register files and memories.
- Flags like `done` should be a one-cycle pulse, or only change on the clock edge after
  the inputs change. Don't rely on reading outputs in the same time step as a clock
  edge.
- No `initial` blocks, delays, `$display`, latches, tri-states or `inout`.

Question:
<paste the question here>

Testbench (if you have it):
<paste tb.v here>
```

## Then check and convert

```sh
scripts/judge.sh design.v tb.v     # simulates the Verilog itself, converts, grades the .circ
python3 v2l.py design.v -t main    # just convert
```

`judge.sh` prints two lines:
- `reference (Verilog)`: the AI's code on its own. If this fails, the Verilog is wrong; fix
  it (or ask the AI again with the failure) before looking at the schematic.
- `converted (Logisim)`: the generated `.circ`, graded the same way as the course judge.

## Things to watch for

- **The question and the testbench can disagree.** In this course, HW2 Q2's question says
  `res_low` but the testbench uses `res_lo`. HW1's formula `a + ~b + 1` gives a different
  `cout` than the testbench expects if written literally. Always give the AI the testbench
  too.
- **Testbench timing.** Some testbenches read outputs in the same time step as a clock
  edge (e.g. HW2 Q1, whose `#0.1` rounds to `#0`). Then the design has to produce the
  result one edge earlier than the question's step list suggests.
- **The converter doesn't improve the design.** A 64-bit counter where 6 bits would do
  stays 64 bits wide; one giant module stays one giant sheet.
