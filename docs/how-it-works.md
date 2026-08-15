# How it works

```
Verilog ──yosys──▶ JSON netlist ──converter.py──▶ components ──layout.py──▶ .circ
```

## 1. Synthesis (Yosys)

`converter.py` runs Yosys with a word-level script: `proc`, `opt`, `memory -nomap`,
`wreduce`, a few `techmap`s for division, modulo and odd shifts, then `write_json`. The
module hierarchy is kept (`--flat` flattens it). Yosys' word-level cells (`$add`, `$eq`,
`$mux`, `$pmux`, `$dffe`, `$mem_v2`, …) are what the converter maps. With `--gates`,
Yosys instead runs `synth` and `abc -g AND,OR,XOR,MUX`, leaving 1-bit gates and D flip-flops.

## 2. Mapping cells to Logisim components

| Yosys cell | Logisim |
|---|---|
| `$and $or $xor $not $xnor` | gate of the bus width (split into ≤ 64-bit pieces) |
| `$mux` | 2-input Multiplexer |
| `$pmux` on `x == const` selects (a `case`) | **one** Multiplexer with `x` on its select input |
| `$add $sub $mul $neg` | Adder / Subtractor / Multiplier; `{cout,s} = a + b + c` uses the carry pins; zero-extended operands are added at their real width |
| `$eq $ne $lt $le $gt $ge` | Comparator (signed/unsigned); wider than 64 bits: chained comparators |
| `$reduce_or`, `$logic_not`, `$ne 0` on a bus | one Comparator against 0; separate 1-bit conditions use real gates |
| `$shl $shr $sshr` | barrel shifter: one Multiplexer per shift-amount bit |
| `$dff $dffe $adff $adffe` | Register (enable pin, falling trigger, async reset; non-zero reset values via XOR) |
| `$mem_v2` (arrays) | one Register per word + Decoder on each write address + Multiplexer per read port; ROMs (constant contents) become a Multiplexer of constants |
| instance of a user module | subcircuit (Logisim's default box; ports in declaration order) |
| sign / zero extension of a bus | Bit Extender |

Pin positions of every component were measured with `tools/probe.py`, which places the
component with a probe on every candidate grid point, exports it with Logisim and reads
which port each probe reached.

## 3. Layout

Each module is laid out on its own sheet by `layout.py`:

1. **Nodes.** Every component is a node. Buses that are sliced or concatenated get
   splitter nodes. Clock, reset, 1-bit signals feeding three or more subcircuits, and wires
   marked `(* tunnel *)` are drawn as named tunnels instead of wires.
2. **Columns.** Nodes go into columns by logic depth. Register outputs don't count as
   dependencies; loops through subcircuits are cut where the Verilog's own order goes
   backwards (each component remembers its source line). Signals that go backwards (state
   feedback, pipeline forwarding) become tunnels named after the Verilog signal.
   Top-level output pins get a narrow column next to their driver.
3. **Order and rows.** Nodes in a column are ordered with barycenter sweeps to reduce
   crossings, then placed vertically by isotonic regression so connected pins line up.
   Output pins keep their declaration order, which is also the order of the pins on
   that circuit's subcircuit box.
4. **Routing.** The gap between two columns is a channel. Every net that changes rows gets
   a vertical track. Tracks are ordered so that wires of different nets never share an
   endpoint (Logisim connects wires that touch at an endpoint), and a net that would
   create a cycle of constraints is split into two tracks joined by a short jog.

## 4. Verification

`tools/logisim_export.py` runs Logisim-evolution headless to export a `.circ` to Verilog
(with a private home directory, so no user settings are touched). `tools/check.py`
simulates that export and the original Verilog with the same random stimulus and
compares outputs; `tools/judge.sh` runs a testbench on both. `tests/run_examples.sh`
does this for every example in word and gate mode.
