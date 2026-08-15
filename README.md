# verilog2logisim

**Turn Verilog into readable [Logisim-evolution](https://github.com/logisim-evolution/logisim-evolution) schematics.**

`v2l` synthesizes a Verilog design with [Yosys](https://github.com/YosysHQ/yosys) and draws it
as a Logisim-evolution 3.9 circuit (`.circ`), using Logisim's own multi-bit components,
real wires and one subcircuit per Verilog module, roughly the way you'd draw it by hand.

![ALU: units feeding one aluop multiplexer, then invert and +inc](docs/images/alu.png)

<sub>The [ALU example](examples/alu/alu.v): each operation's unit feeds one 16-input
multiplexer selected by `aluop`. (Previews here are drawn by `tools/render.py`; open the
`.circ` files in Logisim for the real thing.)</sub>

## Features

- **Word-level components**: `+` becomes an Adder, `==` a Comparator, `case` one
  Multiplexer, `always @(posedge clk)` a Register with enable and reset. With `--gates`
  everything is mapped to 1-bit gates instead.
- **Hierarchy**: every module becomes a subcircuit; a module used many times is defined
  once.
- **Memories**: `reg [31:0] R [0:31]` becomes Registers, a Decoder on the write address
  and a Multiplexer per read port, like a hand-drawn register file.
- **Readable layout**: left-to-right data flow, routed wires, named tunnels for clock,
  reset, feedback and broadcast control signals; registers and instances carry their
  Verilog names.
- **Verified**: tools check a schematic by exporting it with Logisim's own HDL generator
  and simulating that against the original Verilog.

## Install

Needs Python 3.8+ and Yosys (`yosys` on the PATH).

```sh
git clone https://github.com/<you>/verilog2logisim.git
cd verilog2logisim
pip install .            # installs the `v2l` command (optional: python -m verilog2logisim works too)
```

## Usage

```sh
v2l design.v                        # -> <top module>.circ
v2l cpu.v alu.v -t cpu -o cpu.circ  # several files, explicit top module and output
v2l --gates counter.v               # 1-bit gates and D flip-flops only
v2l --flat cpu.v                    # one sheet instead of one subcircuit per module
```

Then open the `.circ` in Logisim-evolution 3.9.

## Write the Verilog the way you'd draw it

`v2l` draws exactly the structure of your Verilog. It doesn't redesign it. A design
split into small modules with a clear data path gives a clean schematic; one giant module
gives one giant sheet. **[docs/verilog-guide.md](docs/verilog-guide.md)** shows how to
write Verilog that converts well: which construct becomes which component, how to
structure ALUs, register files and pipelines, and timing details.

## Examples

All in [`examples/`](examples/), each with its Verilog and the generated `.circ`:

| example | what it shows |
|---|---|
| [`basics/`](examples/basics/) | small designs: adders, counters, every operator, registers, memories, ROMs, hierarchy, >64-bit buses |
| [`add_sub`](examples/add_sub/) | 32-bit add/subtract: an XOR and one Adder using its carry pins |
| [`shift_xor_sequence`](examples/shift_xor_sequence/) | a small control step counter driving a datapath |
| [`csa_multiplier`](examples/csa_multiplier/) | 16-cycle multiplier with carry-save adders |
| [`alu`](examples/alu/) | ALU with sequential multiply/divide and one result multiplexer |
| [`register_file`](examples/register_file/) | 32 × 32-bit register file |
| [`scan_memory`](examples/scan_memory/) | 512-word memory with a serial load chain, built from nested banks |
| [`mips_single_cycle`](examples/mips_single_cycle/) | single-cycle MIPS subset with a multi-cycle `div` |
| [`mips_pipeline`](examples/mips_pipeline/) | 5-stage pipelined MIPS: forwarding, load-use stall, delay slots |

![5-stage pipeline: pc_unit, imem, if_id, regfile, decode, id_ex, execute, ex_mem, mem_stage, mem_wb](docs/images/mips_pipeline.png)

## Verifying a conversion

The tools below export the generated `.circ` back to Verilog with **Logisim-evolution
itself** and simulate it with Icarus Verilog, so they check the converter, the pin
positions it relies on, and Logisim's HDL generator all at once. They need `iverilog`,
Java, and the Logisim-evolution 3.9 jar
([`logisim-evolution-3.9.0-all.jar`](https://github.com/logisim-evolution/logisim-evolution/releases/tag/v3.9.0)),
given by `LOGISIM_JAR=/path/to/jar` or placed at `tools/logisim-evolution.jar`.

```sh
python3 tools/check.py design.v design.circ   # same random stimulus on both, compare outputs
tools/judge.sh design.v testbench.v           # run your testbench on the Verilog, then on the schematic
tests/run_examples.sh                         # convert and check every example
python3 tools/render.py design.circ           # PNG preview without opening Logisim
```

`tools/judge.sh` expects the testbench to instantiate the top module as `main` (the
exported top circuit is always called `main`). `tools/probe.py` finds a Logisim
component's pin positions by exporting a probe circuit; that's how all the pin geometry
in the converter was verified.

## How it works

See **[docs/how-it-works.md](docs/how-it-works.md)** for the synthesis flow, the component
mapping and the layout algorithm, and **[docs/logisim-notes.md](docs/logisim-notes.md)**
for Logisim quirks found along the way (including two bugs in Logisim 3.9's Verilog
export that the converter works around).

## Limitations

- Targets Logisim-evolution **3.9**; other versions may place pins differently.
- Not supported: latches, `inout` ports, tri-states, memories with per-bit write enables,
  ports wider than 64 bits (Logisim's limit; wider *internal* signals are fine).
- Memories become registers, not Logisim RAM, so very large flat arrays are big; build
  them from banks as in `examples/scan_memory`.
- The layout is automatic: clean for small and medium sheets, but a dense top level is
  still busier than a hand-placed one.

## License

[MIT](LICENSE)
