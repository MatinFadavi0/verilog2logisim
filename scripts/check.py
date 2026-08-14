#!/usr/bin/env python3
"""Check a generated .circ against the Verilog source with Icarus Verilog.

The .circ is exported to Verilog by Logisim-evolution itself (scripts/export.sh)
and both are simulated with iverilog on the same stimulus, so this checks the
converter and the pin geometry it assumes end to end.

usage: check.py design.v design.circ [--top T] [--cycles N]
"""
import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import v2l  # noqa: E402


def iverilog_run(srcs, top, ports, vectors, clock=None):
    """Run vectors through the Verilog design; returns list of output dicts.

    The clock (if any) changes 1 time unit after the other inputs, so data and
    clock edges never race."""
    ins = [(n, p) for n, p in ports if p["direction"] == "input"]
    outs = [(n, p) for n, p in ports if p["direction"] == "output"]
    decl = "".join(f"  reg [{len(p['bits'])-1}:0] {n};\n" for n, p in ins)
    decl += "".join(f"  wire [{len(p['bits'])-1}:0] {n};\n" for n, p in outs)
    conn = ", ".join(f".{n}({n})" for n, _ in ins + outs)
    body = ""
    for vec in vectors:
        body += "".join(f"    {n} = {vec[n]};\n" for n, _ in ins if n != clock) + "    #1;\n"
        if clock in vec:
            body += f"    {clock} = {vec[clock]};\n    #1;\n"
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

    clock = args.clock if args.clock in ins else None
    expected = iverilog_run([args.verilog], top, ports, vectors, clock)
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    work = os.path.join(root, "build", "export", os.path.basename(args.circ))
    os.makedirs(work, exist_ok=True)
    circ = os.path.join(work, "main.circ")  # export.sh writes a .tmp next to it
    shutil.copy(args.circ, circ)
    gen = subprocess.run([os.path.join(root, "scripts", "export.sh"), circ, work],
                         capture_output=True, text=True)
    if gen.returncode != 0:
        print(gen.stderr, end="")
        return 1
    gen_dir = gen.stdout.strip()
    srcs = [os.path.join(d, f) for d, _, fs in os.walk(gen_dir) for f in fs if f.endswith(".v")]
    results = iter(iverilog_run(srcs, "main", ports, vectors, clock))
    bad = 0
    for i, (vec, exp) in enumerate(zip(vectors, expected)):
        got = next(results)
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
