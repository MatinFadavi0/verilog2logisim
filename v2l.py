#!/usr/bin/env python3
"""verilog2logisim: synthesize Verilog to a Logisim-evolution (3.9) schematic.

Pipeline:  Verilog --yosys--> gate-level JSON netlist --this script--> .circ

Yosys flattens the design and maps it onto AND/OR/XOR/MUX/NOT gates and
positive/negative edge D flip-flops. Every gate is then placed in a column by
its logic depth, and its pins are connected through labelled tunnels named
after the nets, so no wire routing is needed.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

GRID = 10
COL_W = 160      # horizontal distance between logic levels
ROW_H = 90       # vertical distance between cells in one column

# Pin offsets relative to the component's loc, for the attribute values we
# emit (facing east, gate size 50, NOT size 30, logisim_evolution flip-flop).
GATES = {
    "$_AND_": ("AND Gate", {"A": (-50, -20), "B": (-50, 20)}),
    "$_OR_":  ("OR Gate",  {"A": (-50, -20), "B": (-50, 20)}),
    "$_XOR_": ("XOR Gate", {"A": (-60, -20), "B": (-60, 20)}),
    "$_NOT_": ("NOT Gate", {"A": (-30, 0)}),
}
MUX_PINS = {"A": (-30, -10), "B": (-30, 10), "S": (-20, 20), "Y": (0, 0)}
DFF_PINS = {"D": (-10, 10), "C": (-10, 50), "Q": (50, 10)}
CELL_HEIGHT = {"$_MUX_": 40, "$_DFF_P_": 70, "$_DFF_N_": 70}

YOSYS_SCRIPT = """\
{reads}
hierarchy -check {top}
synth -flatten {top}
async2sync
dffunmap
abc -g AND,OR,XOR,MUX
setundef -zero
opt_clean -purge
write_json {out}
"""


class ConversionError(Exception):
    pass


def run_yosys(sources, top, yosys="yosys"):
    if shutil.which(yosys) is None:
        raise ConversionError(f"'{yosys}' not found; install Yosys first")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "netlist.json")
        reads = "\n".join(f'read_verilog -sv "{os.path.abspath(s)}"' for s in sources)
        script = YOSYS_SCRIPT.format(reads=reads, top=f"-top {top}" if top else "-auto-top", out=out)
        ys = os.path.join(tmp, "flow.ys")
        with open(ys, "w") as f:
            f.write(script)
        res = subprocess.run([yosys, "-q", "-s", ys], capture_output=True, text=True)
        if res.returncode != 0:
            raise ConversionError("yosys failed:\n" + (res.stderr or res.stdout))
        if res.stderr.strip():
            print(res.stderr.strip(), file=sys.stderr)
        with open(out) as f:
            return json.load(f)


def pick_module(netlist, top):
    mods = netlist["modules"]
    if top:
        if top not in mods:
            raise ConversionError(f"top module '{top}' not in netlist")
        return top, mods[top]
    tops = [n for n, m in mods.items() if m.get("attributes", {}).get("top")]
    name = tops[0] if tops else next(iter(mods))
    return name, mods[name]


class Netlist:
    """Gate-level view of one flattened yosys module."""

    def __init__(self, module):
        self.ports = module["ports"]
        self.cells = []
        for name, c in module["cells"].items():
            t = c["type"]
            if t not in GATES and t not in ("$_MUX_", "$_DFF_P_", "$_DFF_N_", "$_BUF_"):
                raise ConversionError(f"unsupported cell '{t}' ({name}); "
                                      "latches and memories are not supported yet")
            conns = {p: bits[0] for p, bits in c["connections"].items()}
            self.cells.append({"name": name, "type": t, "conn": conns,
                               "dir": c["port_directions"]})
        self._resolve_buffers()
        self.names = self._net_names(module["netnames"])

    def _resolve_buffers(self):
        alias = {}
        for c in self.cells:
            if c["type"] == "$_BUF_":
                alias[c["conn"]["Y"]] = c["conn"]["A"]

        def root(b):
            while b in alias:
                b = alias[b]
            return b
        self.cells = [c for c in self.cells if c["type"] != "$_BUF_"]
        for c in self.cells:
            c["conn"] = {p: root(b) for p, b in c["conn"].items()}
        for p in self.ports.values():
            if p["direction"] == "output":
                p["bits"] = [root(b) for b in p["bits"]]

    def _net_names(self, netnames):
        names = {}
        # Prefer user-visible names; port names win over internal wires.
        ranked = sorted(netnames.items(),
                        key=lambda kv: (kv[1].get("hide_name", 0), kv[0] not in self.ports, kv[0]))
        for name, n in ranked:
            bits = n["bits"]
            for i, b in enumerate(bits):
                if isinstance(b, int) and b not in names and not n.get("hide_name"):
                    names[b] = name if len(bits) == 1 else f"{name}[{i}]"
        return names

    def label(self, bit):
        return self.names.get(bit, f"n{bit}")

    def levels(self):
        """Logic depth of every cell; flip-flop outputs count as sources."""
        driver = {}
        for c in self.cells:
            for p, d in c["dir"].items():
                if d == "output":
                    driver[c["conn"][p]] = c
        level = {}

        def visit(c, stack):
            if id(c) in level:
                return level[id(c)]
            if id(c) in stack:
                raise ConversionError("combinational loop through " + c["name"])
            stack.add(id(c))
            lv = 0
            for p, b in c["conn"].items():
                if c["dir"][p] != "input" or not isinstance(b, int):
                    continue
                src = driver.get(b)
                if src is not None and src["type"] not in ("$_DFF_P_", "$_DFF_N_"):
                    lv = max(lv, visit(src, stack))
            stack.discard(id(c))
            level[id(c)] = lv + 1
            return lv + 1

        for c in self.cells:
            visit(c, set())
        return {id(c): level[id(c)] for c in self.cells}


class CircWriter:
    def __init__(self, stub=0):
        self.items = []
        # Length of the wire between a component pin and its tunnel. 0 puts the
        # tunnel right on the pin; wires make big circuits much slower to load.
        self.stub = stub

    def comp(self, lib, name, loc, **attrs):
        a = "".join(f'\n      <a name="{k}" val="{escape(str(v), {chr(34): "&quot;"})}"/>'
                    for k, v in attrs.items())
        end = f">{a}\n    </comp>" if attrs else "/>"
        self.items.append(f'    <comp lib="{lib}" loc="({loc[0]},{loc[1]})" name="{name}"{end}')

    def wire(self, a, b):
        if a != b:
            self.items.append(f'    <wire from="({a[0]},{a[1]})" to="({b[0]},{b[1]})"/>')

    def endpoint(self, pin, bit, net, side):
        """Attach `pin` to `bit` via a stub wire ending in a tunnel or constant.

        side=-1 puts the stub to the left (component inputs), +1 to the right.
        """
        end = (pin[0] + side * self.stub, pin[1])
        self.wire(pin, end)
        if bit in ("0", "1", "x", "z"):
            val = "0x1" if bit == "1" else "0x0"
            self.comp(0, "Constant", end, facing="east" if side < 0 else "west", value=val)
        else:
            self.comp(0, "Tunnel", end, facing="east" if side < 0 else "west",
                      label=net.label(bit))

    def render(self, circuit_name):
        body = "\n".join(self.items)
        return HEADER.format(name=escape(circuit_name)) + body + "\n  </circuit>\n</project>\n"


HEADER = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<project source="3.9.0" version="1.0">
  This file is intended to be loaded by Logisim-evolution v3.9.0(https://github.com/logisim-evolution/).

  <lib desc="#Wiring" name="0">
    <tool name="Pin">
      <a name="appearance" val="classic"/>
    </tool>
  </lib>
  <lib desc="#Gates" name="1"/>
  <lib desc="#Plexers" name="2"/>
  <lib desc="#Arithmetic" name="3"/>
  <lib desc="#Memory" name="4"/>
  <lib desc="#I/O" name="5"/>
  <lib desc="#Base" name="8"/>
  <main name="{name}"/>
  <options>
    <a name="gateUndefined" val="ignore"/>
    <a name="simlimit" val="1000"/>
    <a name="simrand" val="0"/>
  </options>
  <mappings>
    <tool lib="8" map="Button2" name="Poke Tool"/>
    <tool lib="8" map="Button3" name="Menu Tool"/>
    <tool lib="8" map="Ctrl Button1" name="Menu Tool"/>
  </mappings>
  <toolbar>
    <tool lib="8" name="Poke Tool"/>
    <tool lib="8" name="Edit Tool"/>
    <tool lib="8" name="Wiring Tool"/>
    <tool lib="8" name="Text Tool"/>
  </toolbar>
  <circuit name="{name}">
    <a name="appearance" val="logisim_evolution"/>
    <a name="circuit" val="{name}"/>
    <a name="circuitnamedboxfixedsize" val="true"/>
    <a name="simulationFrequency" val="1.0"/>
"""


def place_port(w, net, name, port, x, y):
    """Place an I/O pin (plus splitter when multi-bit). Returns height used."""
    bits = port["bits"]
    n = len(bits)
    is_in = port["direction"] == "input"
    if port["direction"] not in ("input", "output"):
        raise ConversionError(f"inout port '{name}' is not supported")
    if n == 1:
        if is_in:
            w.comp(0, "Pin", (x, y), appearance="classic", facing="east", label=name)
            w.endpoint((x, y), bits[0], net, +1)
        else:
            w.comp(0, "Pin", (x, y), appearance="classic", facing="west",
                   output="true", label=name)
            w.endpoint((x, y), bits[0], net, -1)
        return 40

    # Multi-bit: an east-facing splitter whose bit i end sits at
    # (loc.x + 20, loc.y - 10 * (n - i)); bit 0 is the top end.
    sy = y + 10 * n
    split_attrs = {"facing": "east", "fanout": n, "incoming": n, "appear": "left"}
    if is_in:
        sx = x + 30
        w.comp(0, "Pin", (x, sy), appearance="classic", facing="east", width=n, label=name)
        w.wire((x, sy), (sx, sy))
    else:
        sx = x - 120
        w.comp(0, "Pin", (x, sy + 20), appearance="classic", facing="west",
               output="true", width=n, label=name)
        w.wire((sx, sy), (sx, sy + 20))
        w.wire((sx, sy + 20), (x, sy + 20))
    w.comp(0, "Splitter", (sx, sy), **split_attrs)
    for i, b in enumerate(bits):
        end = (sx + 20, sy - 10 * (n - i))
        stub = 20 + (i % 2) * 50  # stagger tunnels so labels don't overlap
        tun = (end[0] + stub, end[1])
        w.wire(end, tun)
        if b in ("0", "1", "x", "z"):
            w.comp(0, "Constant", tun, facing="west", value="0x1" if b == "1" else "0x0")
        else:
            w.comp(0, "Tunnel", tun, facing="west", label=net.label(b))
    return 10 * n + 60


def place_cell(w, net, c, x, y):
    t, conn = c["type"], c["conn"]
    if t in GATES:
        name, pins = GATES[t]
        attrs = {"facing": "east", "size": 30 if t == "$_NOT_" else 50}
        if t != "$_NOT_":
            attrs["inputs"] = 2
        w.comp(1, name, (x, y), **attrs)
        for p, off in pins.items():
            w.endpoint((x + off[0], y + off[1]), conn[p], net, -1)
        w.endpoint((x, y), conn["Y"], net, +1)
    elif t == "$_MUX_":
        w.comp(2, "Multiplexer", (x, y), facing="east", select=1, width=1, enable="false")
        for p in ("A", "B", "S"):
            off = MUX_PINS[p]
            w.endpoint((x + off[0], y + off[1]), conn[p], net, -1)
        w.endpoint((x, y), conn["Y"], net, +1)
    else:  # D flip-flop; loc is the top-left corner of its box
        fx, fy = x - 50, y - 10
        w.comp(4, "D Flip-Flop", (fx, fy), appearance="logisim_evolution")
        w.endpoint((fx + DFF_PINS["D"][0], fy + DFF_PINS["D"][1]), conn["D"], net, -1)
        clk = (fx + DFF_PINS["C"][0], fy + DFF_PINS["C"][1])
        if t == "$_DFF_N_":
            # Negative edge: invert the clock in front of the flip-flop.
            w.comp(1, "NOT Gate", clk, facing="east", size=30)
            w.endpoint((clk[0] - 30, clk[1]), conn["C"], net, -1)
        else:
            w.endpoint(clk, conn["C"], net, -1)
        w.endpoint((fx + DFF_PINS["Q"][0], fy + DFF_PINS["Q"][1]), conn["Q"], net, +1)


def convert(module_name, module, stub=0):
    net = Netlist(module)
    w = CircWriter(stub)

    ins = [(n, p) for n, p in net.ports.items() if p["direction"] == "input"]
    outs = [(n, p) for n, p in net.ports.items() if p["direction"] != "input"]

    y = 60
    for name, p in ins:
        y += place_port(w, net, name, p, 60, y)

    levels = net.levels()
    columns = {}
    for c in net.cells:
        columns.setdefault(levels[id(c)], []).append(c)
    x0 = 260
    for lv in sorted(columns):
        x = x0 + lv * COL_W
        cy = 80
        for c in sorted(columns[lv], key=lambda c: c["name"]):
            place_cell(w, net, c, x, cy)
            cy += ROW_H + CELL_HEIGHT.get(c["type"], 40) - 40

    out_x = x0 + (max(columns, default=0) + 1) * COL_W + 200
    y = 60
    for name, p in outs:
        y += place_port(w, net, name, p, out_x, y)

    return w.render(module_name), net


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthesize Verilog into a Logisim-evolution schematic")
    ap.add_argument("sources", nargs="+", help="Verilog source files")
    ap.add_argument("-t", "--top", help="top module (default: auto-detect)")
    ap.add_argument("-o", "--output", help="output .circ file (default: <top>.circ)")
    ap.add_argument("--json", help="read a yosys write_json netlist instead of running yosys",
                    action="store_true")
    ap.add_argument("--yosys", default="yosys", help="yosys executable")
    ap.add_argument("--stub", type=int, default=0, metavar="PX",
                    help="wire length between pins and tunnels (multiple of 10, default 0)")
    args = ap.parse_args(argv)

    try:
        if args.json:
            with open(args.sources[0]) as f:
                netlist = json.load(f)
        else:
            netlist = run_yosys(args.sources, args.top, args.yosys)
        name, module = pick_module(netlist, args.top)
        text, net = convert(name, module, args.stub)
    except ConversionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    out = args.output or f"{name}.circ"
    with open(out, "w") as f:
        f.write(text)
    counts = {}
    for c in net.cells:
        counts[c["type"]] = counts.get(c["type"], 0) + 1
    summary = ", ".join(f"{v} {k.strip('$_')}" for k, v in sorted(counts.items()))
    print(f"wrote {out}: module '{name}' ({summary or 'no cells'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
