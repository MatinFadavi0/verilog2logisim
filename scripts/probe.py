#!/usr/bin/env python3
"""Find a Logisim component's pin positions by asking Logisim itself.

Places one component plus an input pin wired (via tunnel) to every candidate
grid point around it, exports the circuit with Logisim's HDL generator
(scripts/export.sh), and reports which component port each point reached.

usage: scripts/probe.py LIB NAME [attr=val ...] [--box X0,Y0,X1,Y1] [--width W]
       scripts/probe.py LIB NAME [attr=val ...] --points "X,Y,W X,Y,W ..."
e.g.   scripts/probe.py 4 "D Flip-Flop" appearance=logisim_evolution --box -20,-20,60,80

A probe whose width differs from the pin it lands on makes the export fail,
so for multi-bit components list candidate points with their widths.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import v2l  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


class Writer:
    """Minimal .circ writer: components only, one circuit called main."""

    def __init__(self):
        self.items = []

    def comp(self, lib, name, loc, **attrs):
        a = "".join(f'<a name="{k}" val="{v}"/>' for k, v in attrs.items())
        self.items.append(f'<comp lib="{lib}" loc="({loc[0]},{loc[1]})" name="{name}">{a}</comp>')

    def render(self):
        return (v2l.PROJECT_HEADER.format(name="main") + v2l.CIRCUIT_HEADER.format(name="main")
                + "\n".join(self.items) + "\n  </circuit>\n</project>\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lib")
    ap.add_argument("name")
    ap.add_argument("attrs", nargs="*")
    ap.add_argument("--box", default="-60,-60,80,100")
    ap.add_argument("--width", type=int, default=1, help="bit width of the probe pins")
    ap.add_argument("--points", help="explicit probe points as 'x,y,width' separated by spaces")
    args = ap.parse_args()
    x0, y0, x1, y1 = map(int, args.box.split(","))
    attrs = dict(a.split("=", 1) for a in args.attrs)

    cx, cy = 400, 400
    w = Writer()
    w.comp(args.lib, args.name, (cx, cy), **attrs)
    if args.points:
        points = [tuple(map(int, p.split(","))) for p in args.points.split()]
    else:
        points = [(dx, dy, args.width) for dx in range(x0, x1 + 1, 10)
                  for dy in range(y0, y1 + 1, 10)]
    labels = {}
    py = 40
    for dx, dy, width in points:
        if True:
            lab = f"p{dx + 1000}_{dy + 1000}"
            labels[lab] = (dx, dy)
            w.comp(0, "Tunnel", (cx + dx, cy + dy), label=lab, width=width)
            # Each probe is an *output* pin so it can observe either direction.
            w.comp(0, "Pin", (1400, py), appearance="classic", facing="west",
                   output="true", width=width, label=lab)
            w.comp(0, "Tunnel", (1400, py), label=lab, width=width, facing="east")
            py += 20

    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.environ.get("PROBE_KEEP", tmp)
        os.makedirs(tmp, exist_ok=True)
        circ = os.path.join(tmp, "probe.circ")
        with open(circ, "w") as f:
            f.write(w.render())
        res = subprocess.run([os.path.join(ROOT, "scripts", "export.sh"), circ, tmp],
                             capture_output=True, text=True)
        if res.returncode:
            print(res.stderr)
            return 1
        gen = res.stdout.strip()
        src = open(os.path.join(gen, "circuit", "main.v")).read()

    toks = " ".join(src.split())
    # Map each probe output to the net driving it.
    net_of = {}
    for lab in labels:
        m = re.search(rf"assign {lab}\s*=\s*([^;]+);", toks)
        if m:
            net_of[m.group(1).strip()] = lab
    # Instance port connections: .port(net)
    found = {}
    for port, net in re.findall(r"\.(\w+)\(\s*([^()]*?)\s*\)", toks):
        base = re.sub(r"\[.*\]", "", net)
        for n, lab in net_of.items():
            if n == net or n == base or re.sub(r"\[.*\]", "", n) == base and n.split("[")[-1] in net:
                found.setdefault(labels[lab], set()).add(port)
    for p in sorted(found, key=lambda p: (p[0], p[1])):
        print(p, sorted(found[p]))
    if not found:
        print("no probe point connected; generated circuit:\n", toks[:3000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
