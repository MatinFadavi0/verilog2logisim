# Writing Verilog that becomes a good Logisim schematic

v2l draws exactly the circuit your Verilog describes. It doesn't restructure or simplify
the design, so **the schematic is only as clear as the Verilog**. Write the code the way
you would draw the circuit, and the schematic comes out that way.

## 1. Split the design into modules: each module becomes a subcircuit

Every module is drawn as its own Logisim subcircuit (a box with its ports), and a module
used several times is defined once.

```verilog
// Good: the top level reads like a block diagram.
module main(...);
  regfile rf(...);
  alu     alu(...);
  control ctl(...);
endmodule
```

- One module per hardware block: register file, ALU, control, memory bank, divider…
- Build big things from small repeated blocks. `examples/scan_memory` uses `bank8` →
  `bank64` → `memory`: each sheet is small and Logisim stores `bank8` once.
- A single giant module gives a single giant sheet, however well it's laid out.
- Give instances and ports meaningful names; they appear on the boxes.

### Pipelines and other designs with feedback

- **Declare instances in data-flow order** (e.g. `pc_unit`, `imem`, `if_id`, `regfile`,
  `decode`, `id_ex`, `execute`, `ex_mem`, `mem_stage`, `mem_wb`). The layout follows that
  order; signals that go *backwards* in it (branch target, forwarding, write-back) are
  drawn as named tunnels.
- **Make pipeline registers their own modules** (`if_id`, `id_ex`, …) instead of one big
  `always` block in the top module.
- **List ports in the same order on connected blocks.** If `decode`'s outputs come in the
  order `id_ex` takes them, and `id_ex`'s outputs in the order `execute` takes them, the
  wires run straight across. Put feedback outputs (branch target, `rs`/`rt` for hazards)
  last.
- **Compute small glue inside the blocks**, e.g. let `mem_wb` output `write = valid &&
  reg_write` rather than writing `.we(wb_valid && wb_reg_write)` in the top module; every
  such expression is a loose gate on the top sheet.
- **Control signals that go everywhere** (stall, flush, run…) become tunnels automatically
  when a 1-bit signal feeds 3+ blocks; mark others with `(* tunnel *) wire stall;`.

## 2. Registers: name them and keep them narrow

```verilog
reg [4:0] count;                       // 5 bits, not 32 or 64
always @(posedge clk)
  if (start) count <= 16;
  else if (count != 0) count <= count - 1;
```

![counter: two multiplexers, an adder and a register](images/counter.png)

- Each `reg` assigned in `always @(posedge clk)` becomes one Logisim **Register** labelled
  with its name. `if (...) x <= ...` with no `else` uses the register's **enable** pin.
- Use the smallest width that works. A 64-bit counter that counts to 16 draws 64-bit
  adders and comparators.
- Async reset (`always @(posedge clk or posedge rst)`) uses the Register's reset pin.
  Synchronous reset (`if (rst) x <= 0;`) becomes a multiplexer in front of the register.

## 3. Write the algorithm the question asks for

v2l maps each operator to one Logisim component:

| Verilog | Logisim |
|---|---|
| `a + b`, `{cout, s} = a + b + cin` | one Adder (with carry-in/out pins) |
| `a - b`, `-a` | Subtractor |
| `a * b` | Multiplier |
| `==`, `!=`, `<`, `>=`, `|x` (any bit set) | Comparator |
| `&`, `|`, `^`, `~` on buses | one gate of the bus width |
| `c ? a : b`, `if/else` | 2-input Multiplexer |
| `case (sel)` over constants | one Multiplexer with `sel` on its select (see 4) |
| `x << n`, `x >> n` | a stack of multiplexers |
| `{{16{x[15]}}, x}` | Bit Extender |
| `m[addr]` on an array | Decoder + Registers + Multiplexer (see 6) |

So if the question says "carry-save adder" or "16 cycles", write those explicitly: a
`csa` module, a counter, and shift registers. A bare `a * b` becomes one Multiplier block,
and `/` or `%` becomes a huge pile of gates. Write a sequential divider instead.

## 4. Choosing between results: one `case`, one multiplexer

A `case` on one signal becomes **one** Logisim Multiplexer with that signal on its select
input, one data input per value. So for an ALU or anything that "does one of N things",
compute every result with its own unit, then pick one:

```verilog
wire [63:0] sll, srl, sra, rotr;
shifter shift(.a(a), .sh(b[4:0]), .sll(sll), .srl(srl), .sra(sra), .rotr(rotr));
clz clz_unit(.x(a), .n(zeros));
...
always @*
  case (aluop)                 // -> one 16-input Multiplexer selected by aluop
    0: r = a + b;
    1: r = a - b;
    9: r = sll;
    ...
    default: r = 0;
  endcase
```

Avoid chains like `op == 9 ? x : op == 10 ? y : ...` and avoid choosing a unit's *mode* with
extra logic; give each operation its own output and let the `case` choose. Put
bookkeeping (start pulses, done flags) in its own `control` module so the top sheet shows
only the data path.

## 5. Prefer word-level code over bit-level code

```verilog
// Good: one 32-bit XOR gate and one adder.
wire [31:0] b_in = b ^ {32{sub}};
assign {cout, s} = a + b_in + sub;

// Bad: 32 separate gates and a long carry chain.
for (i = 0; i < 32; i = i + 1) ...
```


![add_sub: a Bit Extender, one XOR and one Adder with carry in/out](images/add_sub.png)

- Avoid `for` loops over single bits, and `casez` tables that pick bits one by one.
- A `for` loop over the **words** of an array is fine (reset loops, shift registers).
- Keep `case` selectors small (up to 6 bits = 64 inputs).

## 6. Use arrays for register files and memories

```verilog
reg [31:0] R [1:31];
always @(posedge clk)
  if (we && wa != 0) R[wa] <= wd;
assign a = (ra == 0) ? 32'd0 : R[ra];
```

This becomes what you'd draw by hand: one Register per word, a **Decoder** on the write
address driving the registers' enables, and one wide **Multiplexer** per read port.

![bank8 from examples/scan_memory: a decoder, eight registers and a read multiplexer](images/bank8.png)
 Each
word is labelled (`R_5`) and its value travels through a tunnel named `R[5]`.

## 7. Ports and pins

- Port names and widths become the Logisim pins. Match the testbench exactly. Questions
  and testbenches sometimes disagree on names; the testbench wins.
- At most 64 bits per port (Logisim's limit). Wider signals inside a module are fine.
- Inside a module, ports keep the order you declare them, top to bottom on its box, so
  declare them in a sensible order (inputs first, related signals together).

## 8. Timing that survives the conversion

In the exported circuit, Logisim's flip-flops update a moment *after* the clock edge, and
its registers start out undefined until written.
- Make flags like `done` a **one-cycle pulse**, or let them change only on the clock edge
  after the inputs change. A testbench that reads a flag in the same time step as an edge
  sees the old value.
- If the testbench samples outputs exactly at a clock edge (e.g. `@(posedge clk); #0`),
  the result has to be ready one edge earlier than a naive step list suggests.
- Give every register a defined value through reset or `load` before it's needed.

## 9. Don'ts

No `initial` blocks, delays (`#5`), `$display`, latches (`always @*` that doesn't assign
on every path), tri-states (`1'bz`), `inout` ports, or per-bit write enables on arrays.

## Checking

```sh
tools/judge.sh design.v tb.v                  # simulate the Verilog, convert, grade the .circ
python3 tools/check.py design.v design.circ   # random-input check without a testbench
python3 tools/render.py design.circ           # PNG preview of the schematic
```

`judge.sh` prints the result for your Verilog first (`reference`), then for the generated
schematic (`converted`). If the first fails, the Verilog is wrong; if only the second fails,
see section 8.
