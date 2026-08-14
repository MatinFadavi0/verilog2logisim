#!/usr/bin/env python3
"""verilog2logisim: synthesize Verilog to a Logisim-evolution (3.9) schematic.

Pipeline:  Verilog --yosys--> netlist (JSON) --this script--> .circ

By default yosys keeps word-level operators, which become Logisim's multi-bit
components (Adder, Comparator, Shifter, Register, 32-bit gates, ...). With
--gates the design is instead mapped all the way down to 1-bit AND/OR/XOR/NOT/
MUX gates and D flip-flops.

Components are placed in columns by logic depth and every pin is attached to a
tunnel labelled after its signal, so no wire routing is needed. Buses that are
sliced or concatenated go through splitters collected below the circuit.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

MAX_W = 64    # widest bus Logisim supports
COL_W = 240   # horizontal distance between logic levels
ROW_GAP = 30  # vertical gap between components in one column

# Pin offsets relative to loc, verified with scripts/probe.py against Logisim's
# own HDL export. All components face east.
GATE_PINS = {"A": (-50, -20), "B": (-50, 20)}  # AND/OR, size 50
XOR_PINS = {"A": (-60, -20), "B": (-60, 20)}   # XOR, size 50
NOT_IN = (-30, 0)                              # NOT, size 30
MUX_PINS = {"A": (-30, -10), "B": (-30, 10), "S": (-20, 20)}
ARITH_PINS = {"A": (-40, -10), "B": (-40, 10), "CIN": (-20, -20), "COUT": (-20, 20)}
CMP_OUT = {"gt": (0, -10), "eq": (0, 0), "lt": (0, 10)}
# Register: loc is the top-left corner of the box.
REG_PINS = {"D": (0, 30), "EN": (0, 50), "CLK": (0, 70), "RST": (30, 90), "Q": (60, 30)}
# D flip-flop (logisim_evolution appearance): loc is the top-left corner.
DFF_PINS = {"D": (-10, 10), "CLK": (-10, 50), "RST": (20, 60), "SET": (20, 0), "Q": (50, 10)}

# Vertical extent (top, bottom) of each component kind relative to its loc.
EXTENT = {
    "gate": (-30, 30), "not": (-10, 10), "mux": (-20, 30), "arith": (-30, 30),
    "cmp": (-20, 20), "reg": (0, 90), "dff": (0, 60),
}

WORD_SCRIPT = """\
{reads}
hierarchy -check {top}
proc
flatten
opt_expr
opt_clean
opt -nosdff
memory
opt -nosdff
wreduce
pmuxtree
techmap t:$shiftx t:$shift t:$bmux t:$demux t:$lut t:$sop t:$div t:$mod t:$divfloor t:$modfloor t:$pow
simplemap t:$reduce_* t:$logic_* t:$ne t:$nex t:$eqx t:$_SDFF*
opt -nosdff
setundef -undriven -zero
setundef -zero
opt_clean -purge
write_json {out}
"""

GATE_SCRIPT = """\
{reads}
hierarchy -check {top}
synth -flatten {top}
dffunmap
abc -g AND,OR,XOR,MUX
setundef -undriven -zero
setundef -zero
opt_clean -purge
write_json {out}
"""

CONST = ("0", "1", "x", "z")


class ConversionError(Exception):
    pass


def run_yosys(sources, top, yosys="yosys", gates=False):
    if shutil.which(yosys) is None:
        raise ConversionError(f"'{yosys}' not found; install Yosys first")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "netlist.json")
        reads = "\n".join(f'read_verilog -sv "{os.path.abspath(s)}"' for s in sources)
        script = (GATE_SCRIPT if gates else WORD_SCRIPT).format(
            reads=reads, top=f"-top {top}" if top else "-auto-top", out=out)
        ys = os.path.join(tmp, "flow.ys")
        with open(ys, "w") as f:
            f.write(script)
        res = subprocess.run([yosys, "-q", "-s", ys], capture_output=True, text=True, cwd=tmp)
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


def binstr(v):
    return v if isinstance(v, str) else bin(v)[2:]


def pval(params, key, default=0):
    """Yosys JSON parameters are binary strings (or ints)."""
    v = params.get(key)
    if v is None:
        return default
    v = binstr(v)
    return int(v, 2) if set(v) <= {"0", "1"} else default


class Comp:
    """One placed Logisim component; pins map to (offset, bits, is_output)."""

    def __init__(self, lib, name, kind, attrs):
        self.lib, self.name, self.kind, self.attrs = lib, name, kind, attrs
        self.pins = {}
        self.loc = (0, 0)

    def pin(self, key, off, bits, out=False):
        self.pins[key] = (off, list(bits), out)
        return self


class Builder:
    """Turns yosys cells into Logisim components over a shared net space."""

    def __init__(self, module):
        self.module = module
        self.comps = []
        self.alias = {}
        nets = [b for n in module["netnames"].values() for b in n["bits"] if isinstance(b, int)]
        self.next_net = max(nets + [1]) + 1

    def fresh(self, n):
        bits = list(range(self.next_net, self.next_net + n))
        self.next_net += n
        return bits

    def add(self, comp):
        """Add a component, splitting bitwise ones wider than Logisim allows."""
        w = comp.attrs.get("width", 1)
        if w <= MAX_W:
            self.comps.append(comp)
            return comp
        if comp.kind not in ("gate", "not", "mux", "reg"):
            raise ConversionError(f"{comp.name} wider than {MAX_W} bits is not supported")
        for lo in range(0, w, MAX_W):
            n = min(MAX_W, w - lo)
            part = Comp(comp.lib, comp.name, comp.kind, dict(comp.attrs, width=n))
            for key, (off, bits, out) in comp.pins.items():
                part.pin(key, off, bits[lo:lo + n] if len(bits) == w else bits, out)
            self.comps.append(part)
        return comp

    def connect(self, dst_bits, src_bits):
        """dst nets are just other names for src bits (buffers, constant outputs)."""
        for d, s in zip(dst_bits, src_bits):
            if isinstance(d, int):
                self.alias[d] = s

    @staticmethod
    def ext(bits, width, signed):
        bits = list(bits)
        if len(bits) >= width:
            return bits[:width]
        fill = bits[-1] if signed and bits else "0"
        return bits + [fill] * (width - len(bits))

    # --- primitive helpers -------------------------------------------------
    def gate(self, op, a, b=None, y=None):
        w = len(a)
        y = y if y is not None else self.fresh(w)
        if op == "NOT":
            c = Comp(1, "NOT Gate", "not", {"facing": "east", "size": 30, "width": w})
            c.pin("A", NOT_IN, a)
        else:
            c = Comp(1, f"{op} Gate", "gate",
                     {"facing": "east", "size": 50, "inputs": 2, "width": w})
            pins = XOR_PINS if op == "XOR" else GATE_PINS
            c.pin("A", pins["A"], a).pin("B", pins["B"], b)
        c.pin("Y", (0, 0), y, out=True)
        self.add(c)
        return y

    def mux(self, s, a, b, y=None):
        y = y if y is not None else self.fresh(len(a))
        c = Comp(2, "Multiplexer", "mux",
                 {"facing": "east", "select": 1, "width": len(a), "enable": "false"})
        c.pin("A", MUX_PINS["A"], a).pin("B", MUX_PINS["B"], b).pin("S", MUX_PINS["S"], s)
        c.pin("Y", (0, 0), y, out=True)
        self.add(c)
        return y

    def or_reduce(self, bits):
        bits = list(bits)
        while len(bits) > 1:
            nxt = [self.gate("OR", [bits[i]], [bits[i + 1]])[0] for i in range(0, len(bits) - 1, 2)]
            if len(bits) % 2:
                nxt.append(bits[-1])
            bits = nxt
        return bits[0] if bits else "0"

    # --- cell handlers -----------------------------------------------------
    def cell(self, name, c):
        t, p, conn = c["type"], c.get("parameters", {}), c["connections"]
        g = lambda k: conn.get(k, [])  # noqa: E731
        a_signed, b_signed = pval(p, "A_SIGNED"), pval(p, "B_SIGNED")

        fine = {"$_AND_": "AND", "$_OR_": "OR", "$_XOR_": "XOR"}
        if t in fine:
            self.gate(fine[t], g("A"), g("B"), g("Y"))
        elif t == "$_NOT_":
            self.gate("NOT", g("A"), y=g("Y"))
        elif t in ("$_NAND_", "$_NOR_", "$_XNOR_"):
            self.gate("NOT", self.gate({"$_NAND_": "AND", "$_NOR_": "OR", "$_XNOR_": "XOR"}[t],
                                       g("A"), g("B")), y=g("Y"))
        elif t in ("$_ANDNOT_", "$_ORNOT_"):
            self.gate("AND" if t == "$_ANDNOT_" else "OR", g("A"), self.gate("NOT", g("B")), g("Y"))
        elif t == "$_MUX_":
            self.mux(g("S"), g("A"), g("B"), g("Y"))
        elif t in ("$_BUF_", "$pos"):
            self.connect(g("Y"), self.ext(g("A"), len(g("Y")), a_signed))
        elif t in ("$not", "$and", "$or", "$xor", "$xnor"):
            w = len(g("Y"))
            a = self.ext(g("A"), w, a_signed)
            if t == "$not":
                self.gate("NOT", a, y=g("Y"))
            elif t == "$xnor":
                self.gate("NOT", self.gate("XOR", a, self.ext(g("B"), w, b_signed)), y=g("Y"))
            else:
                self.gate(t[1:].upper(), a, self.ext(g("B"), w, b_signed), g("Y"))
        elif t == "$mux":
            self.mux(g("S"), g("A"), g("B"), g("Y"))
        elif t in ("$add", "$sub", "$mul", "$neg"):
            self.arith(t, g("A"), g("B"), g("Y"), a_signed and b_signed if t != "$neg" else a_signed)
        elif t in ("$eq", "$lt", "$le", "$gt", "$ge"):
            self.compare(t, g("A"), g("B"), g("Y"), a_signed and b_signed)
        elif t in ("$shl", "$sshl", "$shr", "$sshr"):
            self.shift(t, g("A"), g("B"), g("Y"), a_signed)
        elif t in ("$dff", "$dffe", "$adff", "$adffe"):
            self.register(c)
        elif t.startswith("$_DFF_"):
            self.flipflop(t, conn)
        else:
            raise ConversionError(f"unsupported cell '{t}' ({name}); "
                                  "latches and this kind of logic are not supported yet")

    def arith(self, t, a, b, y, signed):
        w = len(y)
        if t == "$neg":
            a, b, t = ["0"] * w, a, "$sub"
        a, b = self.ext(a, w, signed), self.ext(b, w, signed)
        name = {"$add": "Adder", "$sub": "Subtractor", "$mul": "Multiplier"}[t]
        if t == "$mul" and w > MAX_W:
            raise ConversionError(f"multiplier wider than {MAX_W} bits is not supported")
        carry = None
        if t == "$sub" and w > MAX_W:
            # Chained subtractors need borrowOut, which Logisim 3.9 exports
            # inverted; compute a + ~b + 1 with adders instead.
            name, b, carry = "Adder", self.gate("NOT", b), ["1"]
        for lo in range(0, w, MAX_W):  # wide adders: chain the carry/borrow
            n = min(MAX_W, w - lo)
            c = Comp(3, name, "arith", {"width": n})
            c.pin("A", ARITH_PINS["A"], a[lo:lo + n]).pin("B", ARITH_PINS["B"], b[lo:lo + n])
            c.pin("Y", (0, 0), y[lo:lo + n], out=True)
            if carry:
                c.pin("CIN", ARITH_PINS["CIN"], carry)
            if lo + n < w:
                carry = self.fresh(1)
                c.pin("COUT", ARITH_PINS["COUT"], carry, out=True)
            self.add(c)

    def compare(self, t, a, b, y, signed):
        w = max(len(a), len(b))
        a, b = self.ext(a, w, signed), self.ext(b, w, signed)
        out = {"$eq": "eq", "$lt": "lt", "$ge": "lt", "$gt": "gt", "$le": "gt"}[t]
        r = self.fresh(1) if t in ("$ge", "$le") else y[:1]
        # Compare in <= 64-bit chunks from the bottom up: a chunk decides the
        # result unless its parts are equal, in which case the lower ones do.
        acc = None
        for lo in range(0, w, MAX_W):
            n = min(MAX_W, w - lo)
            top = lo + n == w
            c = Comp(3, "Comparator", "cmp",
                     {"width": n, "mode": "twosComplement" if signed and top else "unsigned"})
            c.pin("A", ARITH_PINS["A"], a[lo:lo + n]).pin("B", ARITH_PINS["B"], b[lo:lo + n])
            if acc is None and top:  # fits in one comparator
                c.pin(out, CMP_OUT[out], r, out=True)
                self.add(c)
                break
            res = self.fresh(1)
            c.pin(out, CMP_OUT[out], res, out=True)
            if out != "eq":
                eq = self.fresh(1)
                c.pin("eq", CMP_OUT["eq"], eq, out=True)
            self.add(c)
            if acc is None:
                acc = res
            elif out == "eq":
                acc = self.gate("AND", res, acc, r if top else None)
            else:
                acc = self.mux(eq, res, acc, r if top else None)
        if t in ("$ge", "$le"):
            self.gate("NOT", r, y=y[:1])
        self.connect(y[1:], ["0"] * (len(y) - 1))

    def shift(self, t, a, b, y, a_signed):
        # A barrel shifter built from multiplexers: stage i shifts by 2^i when
        # b[i] is set. (Logisim's own Shifter exports wrong Verilog in 3.9:
        # stage 0 tests shiftAmount == 0 instead of shiftAmount[0].)
        left = t in ("$shl", "$sshl")
        arith = t == "$sshr" and a_signed
        w = max(len(a), len(y))
        x = self.ext(a, w, a_signed)
        fill = x[-1] if arith else "0"
        k = 0
        while k < len(b) and (1 << k) < w:
            n = 1 << k
            shifted = [fill] * n + x[:w - n] if left else x[n:] + [fill] * n
            x = self.mux([b[k]], x, shifted)
            k += 1
        res = x[:len(y)]
        if len(b) > k:  # shift amounts >= w shift everything out
            self.mux([self.or_reduce(b[k:])], res, [fill] * len(y), y)
        else:
            self.connect(y, res)

    def register(self, c):
        p, conn = c.get("parameters", {}), c["connections"]
        w = pval(p, "WIDTH", 1)
        d, q = conn["D"], conn["Q"]
        attrs = {"appearance": "logisim_evolution", "width": w}
        if not pval(p, "CLK_POLARITY", 1):
            attrs["trigger"] = "falling"
        r = Comp(4, "Register", "reg", attrs)
        en = conn.get("EN")
        if en is not None and not pval(p, "EN_POLARITY", 1):
            en = self.gate("NOT", en)
        rst = conn.get("ARST")
        flip = "0" * w
        if rst is not None:
            if not pval(p, "ARST_POLARITY", 1):
                rst = self.gate("NOT", rst)
            # Logisim's Register resets to 0; for other reset values store
            # q ^ value instead, so reset still means "all zeros inside".
            flip = binstr(p.get("ARST_VALUE", "0")).zfill(w)[::-1][:w]
        if "1" in flip:
            k = [flip[i] for i in range(w)]
            d = self.gate("XOR", d, k)
            inner = self.fresh(w)
            self.gate("XOR", inner, k, q)
            q = inner
        r.pin("D", REG_PINS["D"], d).pin("CLK", REG_PINS["CLK"], conn["CLK"])
        r.pin("Q", REG_PINS["Q"], q, out=True)
        r.pin("EN", REG_PINS["EN"], en if en is not None else ["1"])
        if rst is not None:
            r.pin("RST", REG_PINS["RST"], rst)
        self.add(r)

    def flipflop(self, t, conn):
        # $_DFF_P_, $_DFF_N_, $_DFF_[PN][PN][01]_ (async reset/set)
        code = t.split("_")[2]
        attrs = {"appearance": "logisim_evolution"}
        if code[0] == "N":
            attrs["trigger"] = "falling"
        f = Comp(4, "D Flip-Flop", "dff", attrs)
        f.pin("D", DFF_PINS["D"], conn["D"]).pin("CLK", DFF_PINS["CLK"], conn["C"])
        f.pin("Q", DFF_PINS["Q"], conn["Q"], out=True)
        if len(code) == 3:
            r = conn["R"]
            if code[1] == "N":
                r = self.gate("NOT", r)
            f.pin("SET" if code[2] == "1" else "RST", DFF_PINS["SET" if code[2] == "1" else "RST"], r)
        self.add(f)


class Layout:
    """Places components, pins and bus glue, and writes the .circ XML."""

    def __init__(self, module, builder, stub=0):
        self.b = builder
        self.ports = module["ports"]
        self.stub = stub
        self.items = []
        self.labels = {}     # signal key -> tunnel label
        self.used = set()
        self.drivers = {}    # net -> (bus key, index)
        self.buses = {}      # bus key -> bits
        self.slices = {}     # bus key -> set of (lo, hi) needed
        self.merges = {}     # tuple(bits) -> label
        self.names = self._net_names(module["netnames"])

    # --- naming ------------------------------------------------------------
    def _net_names(self, netnames):
        names = {}
        ranked = sorted(netnames.items(),
                        key=lambda kv: (kv[1].get("hide_name", 0), kv[0] not in self.ports, kv[0]))
        for name, n in ranked:
            if n.get("hide_name"):
                continue
            for i, bit in enumerate(n["bits"]):
                if isinstance(bit, int) and bit not in names:
                    names[bit] = (name, i, len(n["bits"]))
        return names

    def unique(self, label):
        base, k = label, 2
        while label in self.used:
            label = f"{base}_{k}"
            k += 1
        self.used.add(label)
        return label

    def bus_label(self, bits):
        first = self.names.get(bits[0])
        if first:
            name, lo, total = first
            if all(self.names.get(b) == (name, lo + i, total) for i, b in enumerate(bits)):
                if len(bits) == total:
                    return name
                hi = lo + len(bits) - 1
                return f"{name}[{hi}:{lo}]" if hi != lo else f"{name}[{lo}]"
        return f"n{bits[0]}"

    def resolve(self, bit):
        seen = 0
        while isinstance(bit, int) and bit in self.b.alias:
            bit = self.b.alias[bit]
            seen += 1
            if seen > 1_000_000:
                raise ConversionError("alias loop")
        return bit

    # --- XML ---------------------------------------------------------------
    def comp(self, lib, name, loc, **attrs):
        a = "".join(f'\n      <a name="{k}" val="{escape(str(v), {chr(34): "&quot;"})}"/>'
                    for k, v in attrs.items())
        end = f">{a}\n    </comp>" if attrs else "/>"
        self.items.append(f'    <comp lib="{lib}" loc="({loc[0]},{loc[1]})" name="{name}"{end}')

    def wire(self, a, b):
        if a != b:
            self.items.append(f'    <wire from="({a[0]},{a[1]})" to="({b[0]},{b[1]})"/>')

    def tunnel_or_const(self, at, bits, side):
        """Attach the point `at` to signal `bits`; side -1 = tunnel left of it."""
        facing = "east" if side < 0 else "west"
        if all(b in CONST for b in bits):
            val = sum(1 << i for i, b in enumerate(bits) if b == "1")
            self.comp(0, "Constant", at, facing=facing, width=len(bits), value=hex(val))
        else:
            self.comp(0, "Tunnel", at, facing=facing, width=len(bits), label=self.signal(bits))

    def endpoint(self, pin, bits, side):
        end = (pin[0] + side * self.stub, pin[1])
        self.wire(pin, end)
        self.tunnel_or_const(end, bits, side)

    # --- signals -----------------------------------------------------------
    def define_bus(self, bits):
        key = len(self.buses)
        self.buses[key] = bits
        for i, b in enumerate(bits):
            if isinstance(b, int):
                if b in self.drivers:
                    raise ConversionError(f"net n{b} has two drivers")
                self.drivers[b] = (key, i)
        self.labels[("bus", key)] = self.unique(self.bus_label(bits))
        return self.labels[("bus", key)]

    def runs(self, bits):
        """Split bits into runs of consecutive bits of one bus, or constants."""
        out = []
        for b in bits:
            if b in CONST:
                src = ("const", None)
            elif b in self.drivers:
                src = self.drivers[b]
            else:
                src = ("const", None)  # undriven: tie to 0
                b = "0"
            last = out[-1] if out else None
            if last and src[0] == "const" and last[0] == "const":
                last[2].append(b)
            elif last and last[0] == src[0] and src[0] != "const" and last[2] + 1 == src[1]:
                out[-1] = (last[0], last[1], src[1])
            elif src[0] == "const":
                out.append(("const", None, [b]))
            else:
                out.append((src[0], src[1], src[1]))
        return out

    def signal(self, bits):
        """Tunnel label carrying exactly `bits`, creating glue if needed."""
        bits = [self.resolve(b) for b in bits]
        rs = self.runs(bits)
        if len(rs) == 1 and rs[0][0] != "const":
            key, lo, hi = rs[0]
            if lo == 0 and hi == len(self.buses[key]) - 1:
                return self.labels[("bus", key)]
            return self.slice_label(key, lo, hi)
        t = tuple(bits)
        if t not in self.merges:
            self.merges[t] = self.unique(f"m{len(self.merges)}")
        return self.merges[t]

    def slice_label(self, key, lo, hi):
        k = ("slice", key, lo, hi)
        if k not in self.labels:
            base = self.labels[("bus", key)]
            self.labels[k] = self.unique(f"{base}[{hi}:{lo}]" if hi != lo else f"{base}[{lo}]")
            self.slices.setdefault(key, set()).add((lo, hi))
        return self.labels[k]

    # --- placement ---------------------------------------------------------
    def levels(self):
        comps = self.b.comps
        driver = {}
        for c in comps:
            for off, bits, out, *_ in c.pins.values():
                if out:
                    for b in bits:
                        driver[b] = c
        level = {}
        seq = ("reg", "dff")

        def visit(c, stack):
            if id(c) in level:
                return level[id(c)]
            if id(c) in stack:
                raise ConversionError("combinational loop")
            stack.add(id(c))
            lv = 0
            for off, bits, out, *_ in c.pins.values():
                if out:
                    continue
                for b in bits:
                    src = driver.get(self.resolve(b))
                    if src is not None and src.kind not in seq:
                        lv = max(lv, visit(src, stack))
            stack.discard(id(c))
            level[id(c)] = lv + 1
            return lv + 1

        sys.setrecursionlimit(max(10000, 4 * len(comps)))
        for c in comps:
            visit(c, set())
        return level

    def render(self, circuit_name):
        b = self.b
        # Every output pin defines a bus (its driver); inputs are module ports.
        ins = [(n, p) for n, p in self.ports.items() if p["direction"] == "input"]
        outs = [(n, p) for n, p in self.ports.items() if p["direction"] == "output"]
        for n, p in self.ports.items():
            if p["direction"] not in ("input", "output"):
                raise ConversionError(f"inout port '{n}' is not supported")
            if len(p["bits"]) > MAX_W:
                raise ConversionError(f"port '{n}' is wider than Logisim's {MAX_W}-bit limit")
        port_label = {}
        for n, p in ins:
            port_label[n] = self.define_bus(p["bits"])
        for c in b.comps:
            for key, (off, bits, out) in c.pins.items():
                if out:
                    c.pins[key] = (off, bits, out, self.define_bus(bits))

        y = 60
        for n, p in ins:
            w = len(p["bits"])
            self.comp(0, "Pin", (60, y), appearance="classic", facing="east", width=w, label=n)
            self.wire((60, y), (60 + self.stub, y))
            self.comp(0, "Tunnel", (60 + self.stub, y), facing="west", width=w, label=port_label[n])
            y += 40

        level = self.levels()
        columns = {}
        for c in b.comps:
            columns.setdefault(level[id(c)], []).append(c)
        x0 = 300
        bottom = y
        for lv in sorted(columns):
            x = x0 + lv * COL_W
            cy = 60
            for c in columns[lv]:
                top, bot = EXTENT[c.kind]
                cy -= top
                c.loc = (x - 60 if c.kind == "reg" else (x - 50 if c.kind == "dff" else x), cy)
                cy += bot + ROW_GAP
            bottom = max(bottom, cy)
        for c in b.comps:
            self.place(c)

        out_x = x0 + (max(columns, default=0) + 1) * COL_W + 200
        y = 60
        for n, p in outs:
            w = len(p["bits"])
            self.comp(0, "Pin", (out_x, y), appearance="classic", facing="west",
                      output="true", width=w, label=n)
            self.endpoint((out_x, y), p["bits"], -1)
            y += 40

        self.glue(60, max(bottom, y) + 100)
        body = "\n".join(self.items)
        return HEADER.format(name=escape(circuit_name)) + body + "\n  </circuit>\n</project>\n"

    def place(self, c):
        x, y = c.loc
        self.comp(c.lib, c.name, c.loc, **c.attrs)
        for key, pin in c.pins.items():
            off, bits, out = pin[:3]
            at = (x + off[0], y + off[1])
            if out:
                self.wire(at, (at[0] + self.stub, at[1]))
                self.comp(0, "Tunnel", (at[0] + self.stub, at[1]), facing="west",
                          width=len(bits), label=pin[3])
            else:
                self.endpoint(at, bits, -1)

    def splitter(self, at, incoming, ends):
        """Splitter facing east: combined end at `at`, ends[i] = list of bit
        indices it carries. End i sits at (x + 20, y - 10 * (n - i))."""
        n = len(ends)
        attrs = {"facing": "east", "fanout": n, "incoming": incoming, "appear": "left"}
        where = {}
        for i, idx in enumerate(ends):
            for j in idx:
                where[j] = i
        for j in range(incoming):
            attrs[f"bit{j}"] = where.get(j, "none")
        self.comp(0, "Splitter", at, **attrs)
        return [(at[0] + 20, at[1] - 10 * (n - i)) for i in range(n)]

    def glue(self, x, y0):
        """Place slice (bus breakout) and merge (concatenation) splitters."""
        x_step, y_max = 260, y0 + 3000
        y = y0

        def advance(h):
            nonlocal x, y
            top = y
            y += h
            if y > y_max:
                x += x_step
                top, y = y0, y0 + h
            return top

        def ends_tunnels(points, labels_widths):
            for i, (pt, (bits_or_label, w)) in enumerate(zip(points, labels_widths)):
                stub = 20 + (i % 2) * 70
                end = (pt[0] + stub, pt[1])
                self.wire(pt, end)
                if isinstance(bits_or_label, list):
                    self.tunnel_or_const(end, bits_or_label, +1)
                else:
                    self.comp(0, "Tunnel", end, facing="west", width=w, label=bits_or_label)

        # Merges are created lazily by signal(), which slices may also create,
        # so resolve merges first.
        done = set()
        while len(done) < len(self.merges):
            for bits, label in list(self.merges.items()):
                if bits in done:
                    continue
                done.add(bits)
                rs = self.runs(list(bits))
                ends, ew = [], []
                pos = 0
                for r in rs:
                    if r[0] == "const":
                        n = len(r[2])
                        ends.append(list(range(pos, pos + n)))
                        ew.append((r[2], n))
                    else:
                        key, lo, hi = r
                        n = hi - lo + 1
                        ends.append(list(range(pos, pos + n)))
                        if lo == 0 and hi == len(self.buses[key]) - 1:
                            ew.append((self.labels[("bus", key)], n))
                        else:
                            ew.append((self.slice_label(key, lo, hi), n))
                    pos += n
                top = advance(10 * len(ends) + 40)
                at = (x, top + 10 * len(ends) + 10)
                self.comp(0, "Tunnel", at, facing="east", width=len(bits), label=label)
                ends_tunnels(self.splitter(at, len(bits), ends), ew)

        for key, sl in self.slices.items():
            # Pack non-overlapping slices into as few splitters as possible.
            groups = []
            for lo, hi in sorted(sl):
                for g in groups:
                    if all(hi < l or lo > h for l, h in g):
                        g.append((lo, hi))
                        break
                else:
                    groups.append([(lo, hi)])
            width = len(self.buses[key])
            for g in groups:
                g.sort()
                top = advance(10 * len(g) + 40)
                at = (x, top + 10 * len(g) + 10)
                self.comp(0, "Tunnel", at, facing="east", width=width,
                          label=self.labels[("bus", key)])
                pts = self.splitter(at, width, [list(range(lo, hi + 1)) for lo, hi in g])
                ends_tunnels(pts, [(self.labels[("slice", key, lo, hi)], hi - lo + 1)
                                   for lo, hi in g])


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


def convert(module_name, module, stub=0):
    b = Builder(module)
    for name, c in module["cells"].items():
        b.cell(name, c)
    lay = Layout(module, b, stub)
    return lay.render(module_name), b


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthesize Verilog into a Logisim-evolution schematic")
    ap.add_argument("sources", nargs="+", help="Verilog source files")
    ap.add_argument("-t", "--top", help="top module (default: auto-detect)")
    ap.add_argument("-o", "--output", help="output .circ file (default: <top>.circ)")
    ap.add_argument("--gates", action="store_true",
                    help="map to 1-bit gates and flip-flops instead of multi-bit components")
    ap.add_argument("--json", action="store_true",
                    help="read a yosys write_json netlist instead of running yosys")
    ap.add_argument("--yosys", default="yosys", help="yosys executable")
    ap.add_argument("--stub", type=int, default=0, metavar="PX",
                    help="wire length between pins and tunnels (multiple of 10, default 0)")
    args = ap.parse_args(argv)

    try:
        if args.json:
            with open(args.sources[0]) as f:
                netlist = json.load(f)
        else:
            netlist = run_yosys(args.sources, args.top, args.yosys, args.gates)
        name, module = pick_module(netlist, args.top)
        text, b = convert(name, module, args.stub)
    except ConversionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    out = args.output or f"{name}.circ"
    with open(out, "w") as f:
        f.write(text)
    counts = {}
    for c in b.comps:
        key = c.name.replace(" Gate", "")
        if "width" in c.attrs and c.attrs["width"] != 1:
            key += f"/{c.attrs['width']}"
        counts[key] = counts.get(key, 0) + 1
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:8])
    if len(counts) > 8:
        summary += ", ..."
    print(f"wrote {out}: module '{name}', {len(b.comps)} components ({summary or 'none'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
