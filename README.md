# verilog2logisim

Synthesizes Verilog into a schematic (`.circ`) for **Logisim-evolution 3.9**.

```
Verilog ──yosys──▶ netlist (JSON) ──v2l.py──▶ .circ
```

By default Yosys keeps word-level operators, and each one becomes a Logisim multi-bit
component:

| Verilog | Logisim |
|---|---|
| `&` `\|` `^` `~` `~^` | AND / OR / XOR / NOT gates of the bus width |
| `? :`, `case`, `if` | Multiplexer (case statements become mux trees) |
| `+` `-` `*` unary `-` | Adder / Subtractor / Multiplier |
| `==` `!=` `<` `<=` `>` `>=` | Comparator (signed or unsigned) |
| `<<` `>>` `>>>` | barrel shifter built from Multiplexers |
| `always @(posedge/negedge clk)` | Register with enable, falling trigger and async reset |
| reduction / logical ops, `/` `%` | 1-bit gates |

With `--gates` everything is mapped down to 1-bit AND/OR/XOR/NOT/MUX gates and D flip-flops.

The schematic is laid out like a hand-drawn one (`layout.py`):

- components flow left to right in columns by logic depth, ordered to reduce crossings;
- connections are **real wires**, routed through channels between the columns;
- tunnels are used only for `clk`/reset and for register outputs that loop back to earlier
  logic, and they carry the Verilog names (`r1`, `count`, ...);
- registers are labelled with their Verilog names;
- buses are split and joined with splitters right where it happens.

`python3 scripts/render.py x.circ` draws a quick PNG preview without opening Logisim.

**Hierarchy:** every Verilog module becomes a Logisim subcircuit, drawn as a box in its
parent, and a module used many times is defined once. Write the Verilog in blocks and the
schematic comes out in blocks, e.g. the HW5 CPU is `imem`/`dmem` (each 8 × `bank64`, each
8 × `bank8`), `regfile`, `decode`, `alu`. `--flat` merges everything into one sheet.

**Arrays** (`reg [31:0] R [0:31]`) become one Register per word, a Decoder on the write
address feeding the registers' enables, and one Multiplexer per read, like a hand-drawn
register file. Sign/zero extension uses a Bit Extender.

## Writing Verilog for a good schematic

The schematic follows the Verilog's structure, so how the Verilog is written matters.
[`VERILOG_GUIDE.md`](VERILOG_GUIDE.md) explains how to write it (modules, registers,
arrays, which operators become which components, timing), and
[`ai_workflow/`](ai_workflow/) applies it to every homework question.

## Layout

```
v2l.py                 the converter
homework/HW1..HW7/     reference design per homework (.v) + its schematic (.circ)
ai_workflow/           question -> Verilog written per VERILOG_GUIDE.md -> schematic, per homework
examples/              small test designs (.v) + their schematics (.circ)
scripts/               judging and testing tools (see below)
build/                 scratch output: Logisim logs, simulations, --gates schematics (git-ignored)
```

## Usage

Needs `yosys` and Python 3.

```sh
python3 v2l.py examples/adder4.v                 # -> adder4.circ
python3 v2l.py cpu.v alu.v -t cpu -o cpu.circ    # several files, explicit top
python3 v2l.py --gates examples/counter.v        # 1-bit gates only
```

## Testing

Everything is checked against **Logisim's own Verilog export**: the same path the course
judge uses (`logisim.jar -f file.circ main ALCHITRY_AU_IO`). So each check covers the
converter, every pin position it assumes, and Logisim's HDL generator. Running it needs
Java, `iverilog`, and the judge repo for `logisim.jar` (`JUDGE_DIR`, default
`~/judge`).

```sh
scripts/test_examples.sh            # every example, word + gate mode, vs. iverilog on the source
scripts/judge_all.sh                # every homework design vs. the course testbenches
scripts/judge_all.sh --gates        # same in gate mode
scripts/judge.sh some.circ tb.v     # grade any .circ (or .v) with a testbench
python3 scripts/check.py x.v x.circ # random-stimulus check of one conversion
```

Grading a `.v` (re)writes its schematic next to it, so `homework/HW*/` always holds the
`.circ` that was graded. All of them get `ACCEPTED`:

| design | components (word mode) | judge time |
|---|---|---|
| HW1 32-bit add/sub | 5 | 1 s |
| HW2 shift/xor sequence, CSA multiplier, divider | 25 / 46 / 91 | 1 s each |
| HW3 ALU with iterative mul/div | 369 | 3 s |
| HW4 register file / 512-word scan-chain memory (3 nested subcircuits) | ~100 / 1 instance | 1 s / 3 s |
| HW5 single-cycle MIPS / HW7 delay-slot MIPS + div | 25 on the top sheet, 7 subcircuits | 4 s |

`scripts/export.sh` runs Logisim with a private `user.home`, so your Logisim settings and
`~/logisim_evolution_workspace` are left alone. `scripts/probe.py` finds a component's pin
positions by asking Logisim, as described below.

## Things learned from the judge

- **Logisim 3.9 exports some components incorrectly.** The judge grades the exported
  Verilog, not Logisim's own simulation, so these matter:
  - The Shifter's exported stage 0 tests `shiftAmount == 0` instead of `shiftAmount[0]`
    (and arithmetic shifts fill with the wrong bit). v2l builds shifters from muxes instead.
  - The Subtractor's `borrowOut` is exported inverted. A Subtractor without the borrow
    pins is fine; v2l chains Adders (`a + ~b + 1`) for subtraction wider than 64 bits.
- Logisim buses are at most 64 bits. Wider internal signals are split. Adders chain their
  carries, comparators cascade, gates, muxes and registers are cut into pieces. Ports
  wider than 64 bits are an error.
- Exported flip-flops update one delta cycle after the clock edge. A testbench that changes
  an input and reads an output in the same time step as an edge sees "before the edge"
  values (e.g. a `done` flag that stays high reads as stale). Your own circuits behave
  the same way. Make such flags one-cycle pulses.
- Logisim warns "gated clock" for each register clocked from an input pin. That is
  harmless and happens for hand-drawn circuits too.
- Logisim loads wires slowly. Big flat designs took minutes; with subcircuits each sheet
  is small and repeated blocks are stored once, so the CPUs load in seconds.
- Logisim's export needs unique component labels; v2l adds `_reg` when a register has the
  same name as a port.

## Limitations

- Latches, `inout` ports and tri-states aren't supported.
- Memories become registers (not Logisim RAM), so a very large flat array is still big;
  split it into blocks as in `homework/HW5/cpu.v`.
- Memories with per-bit write enables are not supported.
- Async reset to a nonzero value is done with XOR gates around a Register (Logisim's
  Register can only clear to 0).
