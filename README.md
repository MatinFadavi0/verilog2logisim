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

Components are placed in columns by logic depth (inputs left, outputs right). Every pin
connects to a **tunnel** named after its signal, so there's no wire routing. Where a bus
gets sliced or concatenated, the splitters are collected below the circuit.

## Layout

```
v2l.py                 the converter
homework/HW1..HW7/     reference design per homework (.v) + its schematic (.circ)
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
python3 v2l.py --stub 20 examples/ops.v          # short wires between pins and tunnels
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
| HW4 register file / 512-word scan-chain memory | 272 / 4,415 | 1 s / 31 s |
| HW5 single-cycle MIPS / HW7 delay-slot MIPS + div | ~7,000 | ~75 s |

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
- Wires make big circuits slow to load (8k gates: 103 s with stub wires, 38 s without),
  so tunnels sit directly on the pins by default.

## Limitations

- Latches, `inout` ports and tri-states aren't supported.
- Memories become registers plus muxes. Mapping `reg [..] mem [..]` to Logisim's RAM
  would make big memories much smaller.
- The design is flattened: submodules don't become Logisim subcircuits.
- Async reset to a nonzero value is done with XOR gates around a Register (Logisim's
  Register can only clear to 0).
