# verilog2logisim

Synthesizes Verilog into a gate-level schematic (`.circ`) for **Logisim-evolution 3.9**.

```
Verilog ──yosys──▶ gate netlist (JSON) ──v2l.py──▶ .circ
```

Yosys flattens the design and maps it to AND / OR / XOR / NOT / 2:1 MUX gates and
D flip-flops. `v2l.py` lays the gates out in columns by logic depth (inputs on the left,
outputs on the right) and connects every pin through a **tunnel** labelled with the net
name, so no wire routing is needed. Multi-bit ports become one multi-bit pin plus a splitter.

## Usage

Needs `yosys` and Python 3. `iverilog` is only needed for the tests.

```sh
python3 v2l.py examples/adder4.v                 # -> adder4.circ
python3 v2l.py cpu.v alu.v -t cpu -o cpu.circ    # several files, explicit top
```

Open the `.circ` in Logisim-evolution.

## Tests

```sh
tests/run_all.sh
```

Each example is converted, then `tests/check.py` reads the `.circ` back, simulates it in
Python, and compares it with Icarus Verilog: every input combination for small combinational
designs, random stimulus otherwise.

The checker uses the same pin positions the converter assumes, so it finds converter bugs
but can't prove Logisim puts its pins in those places. The positions come from wires in
existing Logisim-evolution 3.9 files. Still to confirm in Logisim itself: the order of the
splitter ends (bit 0 assumed on top) and the D flip-flop pins.

## Limitations

- Asynchronous resets/sets become synchronous (`async2sync`): a reset takes effect on the
  next clock edge.
- Latches, memories, `inout` ports and tri-states aren't supported.
- The design is flattened: submodules don't become Logisim subcircuits.
- Tunnels keep large designs correct, but they don't look like a hand-drawn schematic.

## Ideas

- One Logisim subcircuit per Verilog module, instead of flattening.
- Real wire routing between adjacent columns.
- Use Logisim's Adder, Register and Comparator blocks for word-level cells, not just gates.
