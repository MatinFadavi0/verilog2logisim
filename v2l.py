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
import re
import os
import shutil
import subprocess
import sys
import tempfile

import layout
from xml.sax.saxutils import escape

MAX_W = 64    # widest bus Logisim supports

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


WORD_SCRIPT = """\
{reads}
hierarchy -check {top}
proc
{flatten}
opt_expr
opt_clean
opt -nosdff
memory -nomap
opt -nosdff
wreduce
techmap t:$shiftx t:$shift t:$bmux t:$demux t:$lut t:$sop t:$div t:$mod t:$divfloor t:$modfloor t:$pow
simplemap t:$reduce_xor t:$reduce_xnor t:$_SDFF*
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


def run_yosys(sources, top, yosys="yosys", gates=False, flat=False):
    if shutil.which(yosys) is None:
        raise ConversionError(f"'{yosys}' not found; install Yosys first")
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "netlist.json")
        reads = "\n".join(f'read_verilog -sv "{os.path.abspath(s)}"' for s in sources)
        script = (GATE_SCRIPT if gates else WORD_SCRIPT).format(
            reads=reads, top=f"-top {top}" if top else "-auto-top", out=out,
            flatten="flatten" if flat else "")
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

    def __init__(self, module, subs=None):
        self.module = module
        self.subs = subs or {}     # yosys module name -> SubInfo
        self.names = {}            # names for nets made here: bit -> (name, index, width)
        self.comps = []
        self.alias = {}
        nets = [b for n in module["netnames"].values() for b in n["bits"] if isinstance(b, int)]
        self.next_net = max(nets + [1]) + 1
        # Which bus each bit comes from: (driver, index). Used to tell a real
        # bus apart from a concatenation of unrelated signals.
        self.origin = {}
        drivers = [(n, p["bits"]) for n, p in module["ports"].items() if p["direction"] == "input"]
        for name, c in module["cells"].items():
            for port, bits in c["connections"].items():
                if c.get("port_directions", {}).get(port) == "output":
                    drivers.append(((name, port), bits))
        for key, bits in drivers:
            for i, b in enumerate(bits):
                if isinstance(b, int):
                    self.origin[b] = (key, i)

    def fresh(self, n):
        bits = list(range(self.next_net, self.next_net + n))
        self.next_net += n
        return bits

    def add(self, comp):
        """Add a component, splitting bitwise ones wider than Logisim allows."""
        comp.rank = getattr(self, "rank", 0)
        w = comp.attrs.get("width", 1)
        if w <= MAX_W:
            self.comps.append(comp)
            return comp
        if comp.kind not in ("gate", "not", "mux", "reg"):
            raise ConversionError(f"{comp.name} wider than {MAX_W} bits is not supported")
        for lo in range(0, w, MAX_W):
            n = min(MAX_W, w - lo)
            part = Comp(comp.lib, comp.name, comp.kind, dict(comp.attrs, width=n))
            part.rank = comp.rank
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

    # --- cell handlers -----------------------------------------------------
    def cell(self, name, c):
        # The source line orders the components like the Verilog does; the
        # layout uses it to decide which way loops (e.g. pipeline feedback) go.
        src = re.search(r":(\d+)\.", c.get("attributes", {}).get("src", ""))
        self.rank = int(src.group(1)) if src else 0
        t, p, conn = c["type"], c.get("parameters", {}), c["connections"]
        g = lambda k: conn.get(k, [])  # noqa: E731
        a_signed, b_signed = pval(p, "A_SIGNED"), pval(p, "B_SIGNED")

        fine = {"$_AND_": "AND", "$_OR_": "OR", "$_XOR_": "XOR"}
        if t in self.subs:
            self.subcircuit(name, self.subs[t], conn)
        elif t in fine:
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
        elif t == "$pmux":
            self.case_mux(name, c)
        elif t == "$add" and name in getattr(self, "carry_in", {}):
            first, bit_c = self.carry_in[name]
            self.arith("$add", first["connections"]["A"], first["connections"]["B"], g("Y"),
                       False, cin=bit_c)
        elif t in ("$add", "$sub", "$mul", "$neg"):
            self.arith(t, g("A"), g("B"), g("Y"), a_signed and b_signed if t != "$neg" else a_signed)
        elif t in ("$eq", "$ne", "$eqx", "$nex", "$lt", "$le", "$gt", "$ge"):
            t = {"$eqx": "$eq", "$nex": "$ne"}.get(t, t)
            self.compare(t, g("A"), g("B"), g("Y"), a_signed and b_signed)
        elif t in ("$reduce_or", "$reduce_bool"):
            self.connect(g("Y"), [self.nonzero(g("A"))] + ["0"] * (len(g("Y")) - 1))
        elif t == "$logic_not":
            self.gate("NOT", [self.nonzero(g("A"))], y=g("Y")[:1])
            self.connect(g("Y")[1:], ["0"] * (len(g("Y")) - 1))
        elif t == "$reduce_and":
            self.connect(g("Y"), [self.reduce(g("A"), "AND")] + ["0"] * (len(g("Y")) - 1))
        elif t in ("$logic_and", "$logic_or"):
            y = g("Y")
            self.gate("AND" if t == "$logic_and" else "OR",
                      [self.nonzero(g("A"))], [self.nonzero(g("B"))], y[:1])
            self.connect(y[1:], ["0"] * (len(y) - 1))
        elif t in ("$shl", "$sshl", "$shr", "$sshr"):
            self.shift(t, g("A"), g("B"), g("Y"), a_signed)
        elif t in ("$mem_v2", "$mem"):
            self.memory(name, c)
        elif t in ("$dff", "$dffe", "$adff", "$adffe"):
            self.register(c)
        elif t.startswith("$_DFF_"):
            self.flipflop(t, conn)
        else:
            raise ConversionError(f"unsupported cell '{t}' ({name}); "
                                  "latches and this kind of logic are not supported yet")

    def arith(self, t, a, b, y, signed, cin=None):
        w = len(y)
        if t == "$neg":
            a, b, t = ["0"] * w, a, "$sub"
        a, b = self.ext(a, w, signed), self.ext(b, w, signed)
        name = {"$add": "Adder", "$sub": "Subtractor", "$mul": "Multiplier"}[t]
        if t == "$mul" and w > MAX_W:
            raise ConversionError(f"multiplier wider than {MAX_W} bits is not supported")
        carry = [cin] if cin is not None else None
        if t == "$add":
            # Zero-extended operands ({32'd0, a} + {32'd0, b}): add at the real
            # width; the carry-out gives the next bit and the rest is zero.
            n = max(len(a) - next((i for i, x in enumerate(reversed(a)) if x != "0"), len(a)),
                    len(b) - next((i for i, x in enumerate(reversed(b)) if x != "0"), len(b)), 1)
            if n + 1 < w:
                self.connect(y[n + 1:], ["0"] * (w - n - 1))
                y, a, b, w = y[:n + 1], a[:n + 1], b[:n + 1], n + 1
        if t == "$add" and 2 <= w <= MAX_W + 1 and a[-1] == "0" and b[-1] == "0":
            # {cout, s} = a + b (+ cin): one adder of the operands' width,
            # with the top bit taken from its carry-out pin.
            c = Comp(3, "Adder", "arith", {"width": w - 1})
            c.pin("A", ARITH_PINS["A"], a[:-1]).pin("B", ARITH_PINS["B"], b[:-1])
            c.pin("Y", (0, 0), y[:-1], out=True)
            c.pin("COUT", ARITH_PINS["COUT"], y[-1:], out=True)
            if carry:
                c.pin("CIN", ARITH_PINS["CIN"], carry)
            self.add(c)
            return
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

    # --- case statements -----------------------------------------------------
    def plan_cases(self, cells):
        """A case statement on one signal (yosys: a $pmux whose selects are all
        `x == constant`, or ORs of those) becomes ONE Multiplexer with x on its
        select input. Returns the names of the comparator cells that only fed
        such selects; they are not drawn."""
        users, driver = {}, {}
        for name, c in cells.items():
            for port, bits in c["connections"].items():
                d = c.get("port_directions", {}).get(port)
                for b in bits:
                    if not isinstance(b, int):
                        continue
                    if d == "output":
                        driver[b] = name
                    else:
                        users.setdefault(b, set()).add(name)
        for p in self.module["ports"].values():
            if p["direction"] == "output":
                for b in p["bits"]:
                    users.setdefault(b, set()).add(None)

        def const(bits):
            return all(b in ("0", "1") for b in bits)

        def value(bits):
            return sum(1 << i for i, b in enumerate(bits) if b == "1")

        def select(bit, seen):
            """(x bits, set of values) for which `bit` is 1, or None."""
            name = driver.get(bit)
            if name is None:
                return None
            c = cells[name]
            t, conn = c["type"], c["connections"]
            seen.add(name)
            if t in ("$eq", "$logic_not"):
                a = conn["A"]
                b = conn.get("B", ["0"])
                if const(a) and not const(b):
                    a, b = b, a
                if not const(b) or const(a) or any(not isinstance(x, int) for x in a):
                    return None
                return tuple(a), {value(b)}
            if t in ("$reduce_or", "$reduce_bool", "$logic_or", "$or") and len(conn["Y"]) == 1:
                ins = conn["A"] + conn.get("B", [])
                x, vals = None, set()
                for i in ins:
                    if i == "0":
                        continue
                    r = select(i, seen)
                    if r is None or (x is not None and r[0] != x):
                        return None
                    x = r[0]
                    vals |= r[1]
                return (x, vals) if x is not None else None
            return None

        self.case_plan = {}
        candidates = set()
        for name, c in cells.items():
            if c["type"] != "$pmux":
                continue
            seen, x, arms = set(), None, []
            for sbit in c["connections"]["S"]:
                r = select(sbit, seen)
                if r is None or (x is not None and r[0] != x):
                    break
                x = r[0]
                arms.append(r[1])
            else:
                if x is not None and len(x) <= 6:
                    self.case_plan[name] = (list(x), arms)
                    candidates |= seen
        # Drop a comparator only if everything that uses its output is gone too.
        skip, changed = set(), True
        gone = set(self.case_plan)
        while changed:
            changed = False
            for name in candidates - skip:
                outs = [b for p, bits in cells[name]["connections"].items()
                        if cells[name].get("port_directions", {}).get(p) == "output" for b in bits]
                if all(users.get(b, set()) <= (gone | skip) for b in outs):
                    skip.add(name)
                    changed = True
        return skip

    def case_mux(self, name, c):
        conn, w = c["connections"], len(c["connections"]["Y"])
        a, b, sel, y = conn["A"], conn["B"], conn["S"], conn["Y"]
        arms = [b[i * w:(i + 1) * w] for i in range(len(sel))]
        plan = getattr(self, "case_plan", {}).get(name)
        if plan is None:  # not a simple case: a chain of 2-input muxes
            out = a
            for s_bit, data in zip(sel, arms):
                out = self.mux([s_bit], out, data)
            self.connect(y, out)
            return
        x, values = plan
        inputs = [a] * (1 << len(x))
        claimed = set()
        for vals, data in zip(values, arms):
            for v in vals:
                if v < len(inputs) and v not in claimed:
                    inputs[v] = data
                    claimed.add(v)
        self.mux_n(x, inputs, y)

    def fuse_carry_in(self, cells):
        """Find x = a + b; y = x + c (c one bit) where x is used nowhere else,
        so both become a single Adder with c on its carry-in pin. Returns the
        names of the absorbed first additions."""
        uses = {}
        for c in cells.values():
            for port, bits in c["connections"].items():
                if c.get("port_directions", {}).get(port) == "input":
                    for b in bits:
                        uses[b] = uses.get(b, 0) + 1
        for p in self.module["ports"].values():
            if p["direction"] == "output":
                for b in p["bits"]:
                    uses[b] = uses.get(b, 0) + 1
        made_by = {}
        for name, c in cells.items():
            if c["type"] == "$add" and not pval(c.get("parameters", {}), "A_SIGNED"):
                made_by[tuple(c["connections"]["Y"])] = name
        absorbed = {}
        for name, c in cells.items():
            if c["type"] != "$add" or pval(c.get("parameters", {}), "A_SIGNED"):
                continue
            conn = c["connections"]
            for x, other in ((conn["A"], conn["B"]), (conn["B"], conn["A"])):
                first = made_by.get(tuple(x))
                if first is None or first == name or first in absorbed:
                    continue
                bit_c, rest = other[0], other[1:]
                if any(b != "0" for b in rest) or any(uses.get(b, 0) != 1 for b in x):
                    continue
                absorbed[first] = (name, bit_c)
                break
        self.carry_in = {second: (cells[first], bit_c) for first, (second, bit_c) in absorbed.items()}
        return set(absorbed)

    def compare(self, t, a, b, y, signed):
        w = max(len(a), len(b))
        a, b = self.ext(a, w, signed), self.ext(b, w, signed)
        out = {"$eq": "eq", "$ne": "eq", "$lt": "lt", "$ge": "lt", "$gt": "gt", "$le": "gt"}[t]
        r = self.fresh(1) if t in ("$ge", "$le", "$ne") else y[:1]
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
        if t in ("$ge", "$le", "$ne"):
            self.gate("NOT", r, y=y[:1])
        self.connect(y[1:], ["0"] * (len(y) - 1))

    def groups(self, bits):
        """Split bits into runs that are consecutive bits of one bus."""
        out = []
        for b in bits:
            o = self.origin.get(b)
            last = out[-1] if out else None
            if o and last and last[0] == o[0] and last[1] + len(last[2]) == o[1]:
                last[2].append(b)
            else:
                out.append([o[0] if o else None, o[1] if o else 0, [b]])
        return [g[2] for g in out]

    def reduce(self, a, op):
        """1 bit: OR (any bit set) or AND (all bits set) over `a`.

        Each multi-bit bus inside `a` is tested with one Comparator (== 0 or
        == all ones); separate signals are combined with real gates, which
        also keeps Verilog's x behaviour (1 | x = 1) for control logic."""
        # Constants decide or drop out: x | 0 = x, x | 1 = 1 (and dually).
        absorb, neutral = ("1", "0") if op == "OR" else ("0", "1")
        if absorb in a:
            return absorb
        a = [b for b in a if b != neutral]
        if not a:
            return neutral
        terms = []
        for g in self.groups(a):
            if len(g) == 1:
                terms.append(g[0])
            elif op == "OR":
                r = self.fresh(1)
                self.compare("$ne", g, ["0"] * len(g), r, False)
                terms.append(r[0])
            else:
                r = self.fresh(1)
                self.compare("$eq", g, ["1"] * len(g), r, False)
                terms.append(r[0])
        while len(terms) > 1:
            nxt = [self.gate(op, [terms[i]], [terms[i + 1]])[0] for i in range(0, len(terms) - 1, 2)]
            if len(terms) % 2:
                nxt.append(terms[-1])
            terms = nxt
        return terms[0]

    def nonzero(self, a):
        return self.reduce(a, "OR")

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
            self.mux([self.nonzero(b[k:])], res, [fill] * len(y), y)
        else:
            self.connect(y, res)

    # --- memories (reg [..] m [..]) ------------------------------------------
    def mux_n(self, sel, inputs, y=None):
        """Multiplexer choosing inputs[sel]; one Logisim Multiplexer for up to
        5 select bits (32 inputs), a two-level tree beyond that."""
        s = len(sel)
        if s == 1:
            return self.mux(sel, inputs[0], inputs[1], y)
        if s > 5:
            low = [self.mux_n(sel[:5], inputs[i:i + 32]) for i in range(0, len(inputs), 32)]
            return self.mux_n(sel[5:], low, y)
        n = 1 << s
        w = len(inputs[0])
        y = y if y is not None else self.fresh(w)
        c = Comp(2, "Multiplexer", "muxn", {"facing": "east", "select": s, "width": w, "enable": "false"})
        for i, bits in enumerate(inputs):
            c.pin(f"I{i}", (-40, -5 * n + 10 * i), bits)
        c.pin("S", (-20, 5 * n), sel)
        c.sides = {"S": ("B", 5 * n + 10)}
        c.pin("Y", (0, 0), y, out=True)
        c.extent = (-40, 0, -5 * n - 10, 5 * n + 10)
        self.add(c)
        return y

    def decoder(self, sel):
        """One-hot outputs for every value of `sel` (Logisim Decoder, <= 5 bits;
        two decoders and AND gates beyond that)."""
        s = len(sel)
        if s > 5:
            lo, hi = self.decoder(sel[:5]), self.decoder(sel[5:])
            return [self.gate("AND", [l], [h])[0] for h in hi for l in lo]
        n = 1 << s
        outs = self.fresh(n)
        c = Comp(2, "Decoder", "dec", {"facing": "east", "select": s, "enable": "false"})
        c.pin("S", (0, 0), sel)
        for i in range(n):
            c.pin(f"O{i}", (20, -10 * (n - i)), [outs[i]], out=True)
        c.extent = (0, 20, -10 * n - 10, 0)
        self.add(c)
        return outs

    def memory(self, name, c):
        """reg [W-1:0] m [..]: one Register per word, a Decoder on each write
        address driving the registers' enables, and a Multiplexer per read."""
        p, conn = c["parameters"], c["connections"]
        width, size, offset = pval(p, "WIDTH"), pval(p, "SIZE"), pval(p, "OFFSET")
        abits, nrd, nwr = pval(p, "ABITS"), pval(p, "RD_PORTS"), pval(p, "WR_PORTS")
        k = max(1, (offset + size - 1).bit_length())
        memid = str(p.get("MEMID", "mem"))
        memid = "".join(ch if ch.isalnum() else "_" for ch in str(memid).lstrip("\\$")).strip("_") or "mem"

        def addr_value(bits):
            if all(b in ("0", "1") for b in bits):
                return sum(1 << i for i, b in enumerate(bits) if b == "1")
            return None

        # Initial contents (ROMs, or arrays with an initial block): words that
        # are never written are those constants.
        init = binstr(p.get("INIT", ""))
        init = init[::-1] if init and set(init) <= {"0", "1", "x"} else ""
        words = [self.fresh(width) for _ in range(size)]
        writes = [[] for _ in range(size)]   # per word: (enable bit, data bits), lowest priority first
        clk = None
        for j in range(nwr):
            addr = conn["WR_ADDR"][j * abits:(j + 1) * abits]
            data = conn["WR_DATA"][j * width:(j + 1) * width]
            ens = conn["WR_EN"][j * width:(j + 1) * width]
            if len(set(map(str, ens))) > 1:
                raise ConversionError(f"memory {memid}: per-bit write enables are not supported")
            en = ens[0]
            if en == "0":
                continue
            wclk = conn["WR_CLK"][j]
            if clk is not None and wclk != clk:
                raise ConversionError(f"memory {memid}: write ports on different clocks")
            clk = wclk
            a = addr_value(addr)
            if a is not None:
                if offset <= a < offset + size:
                    writes[a - offset].append((en, data))
                continue
            high = [b for b in addr[k:] if b != "0"]
            if high:  # writes outside the memory must not alias
                en = self.gate("AND", [en], self.gate("NOT", [self.nonzero(high)]))[0]
            dec = self.decoder(addr[:k])
            for i in range(size):
                hit = dec[offset + i]
                e = hit if en == "1" else self.gate("AND", [hit], [en])[0]
                writes[i].append((e, data))
        neg = not (pval(p, "WR_CLK_POLARITY", 1) & 1) if nwr else False
        for i in range(size):
            ws = writes[i]
            if not ws:
                bits = init[i * width:(i + 1) * width] if len(init) >= (i + 1) * width else ""
                self.connect(words[i], [b if b == "1" else "0" for b in bits] or ["0"] * width)
                continue
            d, e = ws[0][1], ws[0][0]
            for en, data in ws[1:]:
                d = self.mux([en], d, data)
                e = self.gate("OR", [e], [en])[0]
            attrs = {"appearance": "logisim_evolution", "width": width,
                     "label": f"{memid}_{offset + i}"}
            if neg:
                attrs["trigger"] = "falling"
            r = Comp(4, "Register", "reg", attrs)
            r.pin("D", REG_PINS["D"], d).pin("CLK", REG_PINS["CLK"], [clk])
            r.pin("Q", REG_PINS["Q"], words[i], out=True)
            for bit_i, bit in enumerate(words[i]):
                self.names[bit] = (f"{memid}[{offset + i}]", bit_i, width)
            if e != "1":
                r.pin("EN", REG_PINS["EN"], [e])
            self.add(r)
        for j in range(nrd):
            addr = conn["RD_ADDR"][j * abits:(j + 1) * abits]
            data = conn["RD_DATA"][j * width:(j + 1) * width]
            a = addr_value(addr)
            if a is not None:
                out = words[a - offset] if offset <= a < offset + size else ["0"] * width
            else:
                ins = [words[v - offset] if offset <= v < offset + size else ["0"] * width
                       for v in range(1 << k)]
                out = self.mux_n(addr[:k], ins)
            if (binstr(p.get("RD_CLK_ENABLE", "0")).zfill(nrd)[::-1][j]) == "1":
                r = Comp(4, "Register", "reg", {"appearance": "logisim_evolution", "width": width})
                r.pin("D", REG_PINS["D"], out).pin("CLK", REG_PINS["CLK"], [conn["RD_CLK"][j]])
                r.pin("Q", REG_PINS["Q"], data, out=True)
                ren = conn.get("RD_EN", ["1"] * nrd)[j]
                if ren != "1":
                    r.pin("EN", REG_PINS["EN"], [ren])
                self.add(r)
            else:
                self.connect(data, out)

    def subcircuit(self, inst, info, conn):
        # Logisim's default ("logisim_evolution", fixed size) box: the anchor
        # is the top output; inputs are 220 px to its left; ports are 20 px
        # apart in the order of the pins' positions inside the subcircuit.
        n = max(len(info.inputs), len(info.outputs), 1)
        label = "".join(ch if ch.isalnum() else "_" for ch in inst.split(".")[-1].lstrip("\\$")).strip("_")
        if not label or label[0].isdigit():
            label = "u_" + label
        self.labels = getattr(self, "labels", set())
        base, k = label, 2
        while label.lower() in self.labels or label in self.module["ports"]:
            label, k = f"{base}_{k}", k + 1
        self.labels.add(label.lower())
        c = Comp(None, info.circuit, "sub", {"label": label})
        if info.outputs:
            for i, port in enumerate(info.inputs):
                c.pin(port, (-220, 20 * i), conn[port])
            for i, port in enumerate(info.outputs):
                c.pin(port, (0, 20 * i), conn[port], out=True)
            c.extent = (-220, 0, -30, 20 * n + 10)
        else:
            for i, port in enumerate(info.inputs):
                c.pin(port, (0, 20 * i), conn[port])
            c.extent = (0, 220, -30, 20 * n + 10)
        self.add(c)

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
        if en is not None:
            r.pin("EN", REG_PINS["EN"], en)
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


PROJECT_HEADER = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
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
"""

CIRCUIT_HEADER = """\
  <circuit name="{name}">
    <a name="appearance" val="logisim_evolution"/>
    <a name="circuit" val="{name}"/>
    <a name="circuitnamedboxfixedsize" val="true"/>
    <a name="simulationFrequency" val="1.0"/>
"""


class SubInfo:
    def __init__(self, circuit, inputs, outputs):
        self.circuit, self.inputs, self.outputs = circuit, inputs, outputs


# Names Logisim's HDL export uses for its own modules; a circuit must not
# take one of them.
RESERVED = {"main", "adder", "subtractor", "multiplier", "divider", "comparator", "shifter",
            "negator", "and_gate", "or_gate", "xor_gate", "not_gate", "register_flip_flop",
            "d_flipflop", "logisimtoplevelshell", "ram", "rom", "counter"}


def circuit_name(yosys_name, taken):
    """A readable, unique Logisim circuit name for a yosys module name such
    as '$paramod\\bank\\N=8'."""
    name = yosys_name.lstrip("\\$")
    if name.startswith("paramod"):
        # $paramod\bank\W=s32'00000000000000000000000000000100 -> bank_W4
        parts = [p for p in name.split("\\")[1:] if p]
        for i, p in enumerate(parts[1:], 1):
            key, _, val = p.partition("=")
            bits = val.split("'")[-1]
            if bits and set(bits) <= {"0", "1"}:
                val = str(int(bits, 2))
            parts[i] = key + val
        name = "_".join(parts)
    name = "".join(ch if ch.isalnum() else "_" for ch in name).strip("_") or "sub"
    if name[0].isdigit():
        name = "m_" + name
    base, k = name, 2
    while name.lower() in taken or name.lower() in RESERVED:
        name, k = f"{base}_{k}", k + 1
    taken.add(name.lower())
    return name


def convert(netlist, top):
    """Convert the top module and every module it uses. Returns the .circ
    text and per-circuit component lists (for the summary)."""
    mods = netlist["modules"]
    order, seen = [], set()

    def visit(m):
        if m in seen:
            return
        seen.add(m)
        for c in mods[m]["cells"].values():
            if c["type"] in mods:
                visit(c["type"])
        order.append(m)
    visit(top)

    taken = set()
    names = {m: ("main" if m == top and top == "main" else None) for m in order}
    if names[top]:
        taken.add("main")
    for m in order:
        if names[m] is None:
            names[m] = circuit_name(m, taken)
    subs, circuits, comps = {}, [], {}
    for m in order:  # children first, so their port order is known
        b = Builder(mods[m], subs)
        skip = b.fuse_carry_in(mods[m]["cells"]) | b.plan_cases(mods[m]["cells"])
        for name, c in mods[m]["cells"].items():
            if name not in skip:
                b.cell(name, c)
        sch = layout.Schematic(mods[m], b, top=(m == top))
        circuits.append(sch.render(names[m], CIRCUIT_HEADER))
        subs[m] = SubInfo(names[m], sch.inputs, sch.outputs)
        comps[names[m]] = b.comps
    text = PROJECT_HEADER.format(name=escape(names[top])) + "".join(reversed(circuits)) + "</project>\n"
    return text, names[top], comps


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthesize Verilog into a Logisim-evolution schematic")
    ap.add_argument("sources", nargs="+", help="Verilog source files")
    ap.add_argument("-t", "--top", help="top module (default: auto-detect)")
    ap.add_argument("-o", "--output", help="output .circ file (default: <top>.circ)")
    ap.add_argument("--gates", action="store_true",
                    help="map to 1-bit gates and flip-flops instead of multi-bit components")
    ap.add_argument("--flat", action="store_true",
                    help="flatten the design into one circuit instead of one subcircuit per module")
    ap.add_argument("--json", action="store_true",
                    help="read a yosys write_json netlist instead of running yosys")
    ap.add_argument("--yosys", default="yosys", help="yosys executable")
    args = ap.parse_args(argv)

    try:
        if args.json:
            with open(args.sources[0]) as f:
                netlist = json.load(f)
        else:
            netlist = run_yosys(args.sources, args.top, args.yosys, args.gates, args.flat)
        name, module = pick_module(netlist, args.top)
        text, cname, comps = convert(netlist, name)
    except ConversionError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    out = args.output or f"{cname}.circ"
    with open(out, "w") as f:
        f.write(text)
    counts = {}
    for c in comps[cname]:
        key = c.name.replace(" Gate", "")
        if "width" in c.attrs and c.attrs["width"] != 1:
            key += f"/{c.attrs['width']}"
        counts[key] = counts.get(key, 0) + 1
    summary = ", ".join(f"{v} {k}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:8])
    if len(counts) > 8:
        summary += ", ..."
    total = sum(len(v) for v in comps.values())
    subs = f", {len(comps) - 1} subcircuits, {total} components in all" if len(comps) > 1 else ""
    print(f"wrote {out}: module '{name}', {len(comps[cname])} components ({summary or 'none'}){subs}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
