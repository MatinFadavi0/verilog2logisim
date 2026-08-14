#!/usr/bin/env python3
"""Check a generated .circ against the Verilog source with Icarus Verilog.

By default the .circ is parsed back into a netlist using the same pin
geometry the converter assumes (wires, tunnels, splitters) and simulated in
Python. That catches converter bugs but not a wrong guess about where Logisim
puts a pin. With --logisim the .circ is instead exported to Verilog by
Logisim-evolution itself (judge/export.sh) and simulated with iverilog, which
checks everything end to end.

usage: check.py design.v design.circ [--top T] [--cycles N] [--logisim]
"""
import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import v2l  # noqa: E402


def pt(s):
    x, y = s.strip("()").split(",")
    return int(x), int(y)


class UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


class CircSim:
    def __init__(self, path):
        root = ET.parse(path).getroot()
        circ = root.find("circuit")
        uf = UF()
        comps = []
        for el in circ:
            if el.tag == "wire":
                a, b = pt(el.get("from")), pt(el.get("to"))
                uf.union((a, 0), (b, 0))
            elif el.tag == "comp":
                attrs = {a.get("name"): a.get("val") for a in el.findall("a")}
                comps.append((el.get("name"), pt(el.get("loc")), attrs))
        # Wires carry every bit of a multi-bit bus; join bits 1.. along wires too.
        wires = [(pt(e.get("from")), pt(e.get("to"))) for e in circ.findall("wire")]
        maxw = max([int(a.get("width", 1)) for _, _, a in comps] + [1])
        for b in range(1, maxw):
            for a, c in wires:
                uf.union((a, b), (c, b))

        tunnels = {}
        self.gates, self.ffs, self.consts = [], [], []
        self.inputs, self.outputs = {}, {}
        for name, (x, y), a in comps:
            if name == "Tunnel":
                first = tunnels.setdefault(a["label"], ((x, y), 0))
                uf.union(((x, y), 0), first)
            elif name == "Splitter":
                n = int(a["fanout"])
                for i in range(n):
                    uf.union(((x, y), i), ((x + 20, y - 10 * (n - i)), 0))
            elif name == "Constant":
                self.consts.append((((x, y), 0), int(a["value"], 16)))
            elif name == "Pin":
                w = int(a.get("width", 1))
                bits = [((x, y), i) for i in range(w)]
                (self.outputs if a.get("output") == "true" else self.inputs)[a["label"]] = bits
            elif name in ("AND Gate", "OR Gate", "XOR Gate", "NOT Gate"):
                typ = "$_" + name.split()[0] + "_"
                pins = v2l.GATES[typ][1]
                ins = [((x + dx, y + dy), 0) for dx, dy in pins.values()]
                self.gates.append((name.split()[0], ins, ((x, y), 0)))
            elif name == "Multiplexer":
                p = v2l.MUX_PINS
                ins = [((x + p[k][0], y + p[k][1]), 0) for k in ("A", "B", "S")]
                self.gates.append(("MUX", ins, ((x, y), 0)))
            elif name == "D Flip-Flop":
                p = v2l.DFF_PINS
                self.ffs.append([((x + p[k][0], y + p[k][1]), 0) for k in ("D", "C", "Q")] + [0])
            else:
                raise ValueError("unexpected component " + name)
        f = uf.find
        self.gates = [(t, [f(i) for i in ins], f(o)) for t, ins, o in self.gates]
        self.ffs = [[f(d), f(c), f(q), 0] for d, c, q, _ in self.ffs]
        self.consts = [(f(n), v) for n, v in self.consts]
        self.inputs = {k: [f(b) for b in v] for k, v in self.inputs.items()}
        self.outputs = {k: [f(b) for b in v] for k, v in self.outputs.items()}
        self.prev_clk = {}

    def settle(self, inputs):
        val = {}
        for n, v in self.consts:
            val[n] = v
        for name, bits in self.inputs.items():
            for i, b in enumerate(bits):
                val[b] = (inputs[name] >> i) & 1
        for d, c, q, state in self.ffs:
            val[q] = state
        pending = list(self.gates)
        while pending:
            rest = []
            for t, ins, o in pending:
                if any(i not in val for i in ins):
                    rest.append((t, ins, o))
                    continue
                v = [val[i] for i in ins]
                val[o] = {"AND": lambda: v[0] & v[1], "OR": lambda: v[0] | v[1],
                          "XOR": lambda: v[0] ^ v[1], "NOT": lambda: 1 - v[0],
                          "MUX": lambda: v[1] if v[2] else v[0]}[t]()
            if len(rest) == len(pending):
                raise RuntimeError("unconnected or looping gate inputs")
            pending = rest
        return val

    def step(self, inputs):
        """Apply inputs, clock flip-flops on rising edges, return outputs."""
        val = self.settle(inputs)
        for ff in self.ffs:
            clk = val[ff[1]]
            if clk == 1 and self.prev_clk.get(id(ff), 0) == 0:
                ff[3] = val[ff[0]]
            self.prev_clk[id(ff)] = clk
        val = self.settle(inputs)
        return {k: sum(val[b] << i for i, b in enumerate(bits)) for k, bits in self.outputs.items()}


def iverilog_run(srcs, top, ports, vectors):
    """Run vectors through the Verilog design; returns list of output dicts."""
    ins = [(n, p) for n, p in ports if p["direction"] == "input"]
    outs = [(n, p) for n, p in ports if p["direction"] == "output"]
    decl = "".join(f"  reg [{len(p['bits'])-1}:0] {n};\n" for n, p in ins)
    decl += "".join(f"  wire [{len(p['bits'])-1}:0] {n};\n" for n, p in outs)
    conn = ", ".join(f".{n}({n})" for n, _ in ins + outs)
    body = ""
    for vec in vectors:
        body += "".join(f"    {n} = {vec[n]};\n" for n, _ in ins) + "    #1;\n"
        body += '    $display("' + " ".join(f"{n}=%0d" for n, _ in outs) + '"' \
            + "".join(f", {n}" for n, _ in outs) + ");\n"
    tb = f"module tb;\n{decl}  {top} dut({conn});\n  initial begin\n{body}  end\nendmodule\n"
    with tempfile.TemporaryDirectory() as tmp:
        tbf, exe = os.path.join(tmp, "tb.v"), os.path.join(tmp, "sim")
        open(tbf, "w").write(tb)
        subprocess.run(["iverilog", "-g2012", "-o", exe, tbf, *srcs], check=True)
        res = subprocess.run(["vvp", "-n", exe], capture_output=True, text=True, check=True)
    rows = []
    for line in res.stdout.splitlines():
        kv = dict(re.findall(r"(\w+)=(\w+)", line))
        if kv:  # x/z values become None and are not compared
            rows.append({k: int(v) if v.isdigit() else None for k, v in kv.items()})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("verilog")
    ap.add_argument("circ")
    ap.add_argument("--top")
    ap.add_argument("--cycles", type=int, default=200)
    ap.add_argument("--clock", default="clk", help="clock input name for sequential designs")
    ap.add_argument("--logisim", action="store_true",
                    help="simulate Logisim's own Verilog export instead of the Python model")
    args = ap.parse_args()

    netlist = v2l.run_yosys([args.verilog], args.top)
    top, module = v2l.pick_module(netlist, args.top)
    ports = list(module["ports"].items())
    ins = {n: len(p["bits"]) for n, p in ports if p["direction"] == "input"}
    rng = random.Random(1)

    vectors = []
    if args.clock in ins:
        # Sequential: hold data inputs while toggling the clock low then high.
        # Flip-flops start at 0 in both simulators only after a reset, so
        # begin by asserting every input named *rst* for one cycle.
        for cyc in range(args.cycles):
            data = {n: rng.getrandbits(w) for n, w in ins.items() if n != args.clock}
            for n in data:
                if "rst" in n:
                    data[n] = 1 if cyc == 0 else int(rng.random() < 0.05)
            vectors += [dict(data, **{args.clock: 0}), dict(data, **{args.clock: 1})]
    else:
        total = sum(ins.values())
        combos = range(2 ** total) if total <= 12 else [rng.getrandbits(total) for _ in range(4096)]
        for c in combos:
            vec, sh = {}, 0
            for n, w in ins.items():
                vec[n] = (c >> sh) & ((1 << w) - 1)
                sh += w
            vectors.append(vec)

    expected = iverilog_run([args.verilog], top, ports, vectors)
    if args.logisim:
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        work = os.path.join(root, "out", "export", os.path.basename(args.circ))
        gen = subprocess.run([os.path.join(root, "judge", "export.sh"), args.circ, work],
                             capture_output=True, text=True)
        if gen.returncode != 0:
            print(gen.stderr, end="")
            return 1
        gen_dir = gen.stdout.strip()
        srcs = [os.path.join(d, f) for d, _, fs in os.walk(gen_dir) for f in fs if f.endswith(".v")]
        results = iter(iverilog_run(srcs, "main", ports, vectors))
        step = lambda vec: next(results)  # noqa: E731
    else:
        step = CircSim(args.circ).step
    bad = 0
    for i, (vec, exp) in enumerate(zip(vectors, expected)):
        got = step(vec)
        if any(v is None for v in exp.values()):
            continue  # outputs are undefined until the first reset edge
        if got != exp:
            bad += 1
            if bad <= 5:
                print(f"mismatch at {i}: in={vec} expected={exp} got={got}")
    status = "PASS" if bad == 0 and len(expected) == len(vectors) else "FAIL"
    print(f"{status} {args.circ}: {len(vectors)} vectors, {bad} mismatches")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
