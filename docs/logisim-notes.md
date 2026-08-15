# Logisim-evolution notes

Things learned while making generated circuits survive Logisim-evolution 3.9 and its
Verilog export (which is what HDL-based graders simulate).

## Bugs in Logisim 3.9's Verilog export

- **Shifter**: the exported first stage tests `shiftAmount == 0` instead of
  `shiftAmount[0] == 0`, so odd shift amounts shift one place too far; arithmetic shifts
  also fill with the wrong bit. Logisim's own simulator may be fine, but the exported
  Verilog is wrong. v2l builds shifters from multiplexers instead.
- **Subtractor `borrowOut`** is exported inverted (`{carry, result} = a + ~b + ...` is
  evaluated 65 bits wide, so `~b` gains a leading 1). A Subtractor without the borrow pins
  is fine; for subtraction wider than 64 bits v2l chains Adders computing `a + ~b + 1`.

## Limits and behaviour

- Buses are at most **64 bits**. v2l splits wider internal signals (chained adders and
  comparators, sliced gates, muxes and registers); ports wider than 64 bits are an error.
- In the export, flip-flops update a delta cycle **after** the clock edge, and Registers
  have **no initial value** (they start as `x` until written). A testbench that reads an
  output in the same time step as an edge sees the old value. Make `done`-style flags
  one-cycle pulses, and give registers a value via reset/load before relying on them.
- Comparators are x-pessimistic (any `x` input gives `x`), unlike Verilog's `|` on a
  vector with a `1` in it. v2l therefore combines separate conditions with real gates and
  uses comparators only on genuine buses.
- Component labels must be **unique identifiers**; otherwise the export renames them and
  board mappings break. v2l adds `_reg` when a register would share a port's name.
- An unconnected Register enable is treated as enabled (`clockEnable(1'b1)`).
- Logisim warns "gated clock" for every register clocked from an input pin. It's
  harmless and happens for hand-drawn circuits too.
- **Loading time grows quickly with the number of wires** in one sheet. A flat CPU with
  ~10,000 wires took minutes to open; the same design as subcircuits (each defined once)
  opens in seconds.

## Subcircuit boxes

With the default `logisim_evolution` appearance and fixed box size, a subcircuit
instance's location is its first output pin; outputs are 20 px apart below it, inputs
220 px to the left. Pins on each side are ordered by their y position inside the
subcircuit, which is why v2l keeps a module's pins in declaration order.
