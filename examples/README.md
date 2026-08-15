# Examples

Each folder has a Verilog design and the schematic `v2l` generated from it (`.circ`,
open in Logisim-evolution 3.9). `tests/run_examples.sh` regenerates and checks them all.

| example | top module | what it shows |
|---|---|---|
| `basics/` | various | one feature per file: `ops.v` (every operator), `regs.v` (enables, async reset, falling edge), `memories.v`, `rom.v`, `hier.v` (subcircuits), `wide.v` (> 64-bit buses), adders, counters, muxes |
| `add_sub` | `main` | 32-bit add/subtract with one Adder using its carry pins |
| `shift_xor_sequence` | `main` | a step counter (`control`) driving three registers |
| `csa_multiplier` | `main` | 32×32 multiplier in 16 cycles: two `csa` blocks and a `control` block |
| `alu` | `main` | ALU: multiplier, divider, `clz` ×2 and `shifter` blocks feeding one `aluop` multiplexer |
| `register_file` | `main` | 32 registers: Decoder → register enables, two 32-input read multiplexers |
| `scan_memory` | `main` | 512 words with a serial load chain: `memory` = 8 × `bank64` = 64 × `bank8` |
| `mips_single_cycle` | `main` | single-cycle MIPS subset (add, sub, and, or, xor, shifts, addi, slti, lw, sw, j, jal, jr, bne, div, mfhi, mflo) with JTAG-style memory loading |
| `mips_pipeline` | `main` | the same instruction set on a 5-stage pipeline with forwarding, load-use stalls, branch delay slots and a multi-cycle divider |

The larger examples use `main` as the top module name because they were checked with
testbenches that instantiate `main`.
