#!/usr/bin/env python3
"""Render a .circ to SVG (and PNG via rsvg-convert) for a quick look.

This is an approximation of how Logisim draws things, good enough to judge
layout and wiring without opening Logisim.

usage: render.py design.circ [out.png] [--circuit NAME] [--scale S]
       (--circuit picks a subcircuit; the default is the main circuit)
"""
import argparse
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


def pt(s):
    x, y = s.strip("()").split(",")
    return int(x), int(y)


def text(x, y, s, size=10, anchor="middle", color="#000", weight="normal"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" '
            f'font-family="monospace" fill="{color}" font-weight="{weight}">{escape(s)}</text>')


def rect(x0, y0, x1, y1, fill="#fff", stroke="#000"):
    return (f'<rect x="{min(x0, x1)}" y="{min(y0, y1)}" width="{abs(x1 - x0)}" '
            f'height="{abs(y1 - y0)}" fill="{fill}" stroke="{stroke}"/>')


GATE_SYM = {"AND Gate": "&", "OR Gate": "≥1", "XOR Gate": "=1", "NOT Gate": "1",
            "NAND Gate": "&", "NOR Gate": "≥1", "XNOR Gate": "=1"}
ARITH_SYM = {"Adder": "+", "Subtractor": "−", "Multiplier": "×", "Divider": "÷",
             "Comparator": "cmp", "Shifter": "<<", "Negator": "-x"}


def draw_comp(name, x, y, a, out, bbox):
    w = a.get("width", "1")
    label = a.get("label", "")
    if name.endswith("Gate"):
        if name == "NOT Gate":
            out.append(f'<polygon points="{x-30},{y-10} {x-30},{y+10} {x-5},{y}" fill="#fff" stroke="#000"/>')
            out.append(f'<circle cx="{x-3}" cy="{y}" r="3" fill="#fff" stroke="#000"/>')
            bbox(x - 30, y - 10, x, y + 10)
        else:
            dx = 60 if name.startswith("X") else 50
            out.append(rect(x - dx + 5, y - 25, x, y + 25))
            out.append(text(x - dx / 2 + 2, y + 4, GATE_SYM.get(name, "?"), 12))
            bbox(x - dx, y - 25, x, y + 25)
    elif name == "Multiplexer" and int(a.get("select", 1)) > 1:
        h = 5 * (1 << int(a["select"])) + 10
        out.append(f'<polygon points="{x-40},{y-h} {x},{y-h+20} {x},{y+h-20} {x-40},{y+h}" fill="#fff" stroke="#000"/>')
        out.append(text(x - 20, y + 4, "MUX", 9))
        bbox(x - 40, y - h, x, y + h)
    elif name == "Multiplexer":
        out.append(f'<polygon points="{x-30},{y-20} {x},{y-10} {x},{y+10} {x-30},{y+20}" fill="#fff" stroke="#000"/>')
        out.append(text(x - 15, y + 4, "MUX", 8))
        bbox(x - 30, y - 20, x, y + 20)
    elif name == "Decoder":
        n = 1 << int(a.get("select", 1))
        out.append(rect(x, y - 10 * n - 10, x + 20, y + 5, "#fff"))
        out.append(f'<text x="{x+13}" y="{y - 5*n}" font-size="9" font-family="monospace" transform="rotate(-90 {x+13} {y - 5*n})" text-anchor="middle">DEC</text>')
        bbox(x, y - 10 * n - 10, x + 20, y + 5)
    elif name == "Bit Extender":
        out.append(rect(x - 40, y - 20, x, y + 20))
        out.append(text(x - 20, y + 4, "ext", 10))
        bbox(x - 40, y - 20, x, y + 20)
    elif name in ARITH_SYM:
        out.append(rect(x - 40, y - 20, x, y + 20))
        out.append(text(x - 20, y + 5, ARITH_SYM[name], 13))
        bbox(x - 40, y - 20, x, y + 20)
    elif name == "Register":
        out.append(rect(x, y, x + 60, y + 90, "#f4f4ff"))
        out.append(text(x + 30, y + 15, "REG", 9))
        if label:
            out.append(text(x + 30, y - 4, label, 10, weight="bold", color="#226"))
        bbox(x, y - 12, x + 60, y + 90)
    elif name == "D Flip-Flop":
        out.append(rect(x, y, x + 40, y + 60, "#f4f4ff"))
        out.append(text(x + 20, y + 35, "D", 10))
        if label:
            out.append(text(x + 20, y - 4, label, 10, weight="bold", color="#226"))
        bbox(x, y - 12, x + 40, y + 60)
    elif name == "Pin":
        is_out = a.get("output") == "true"
        facing = a.get("facing", "east")
        if facing == "west":  # connection on the west, body to the east
            out.append(rect(x, y - 10, x + 20, y + 10, "#efe" if is_out else "#eef"))
            out.append(text(x + 24, y + 4, label, 11, "start", "#060" if is_out else "#006", "bold"))
            bbox(x, y - 10, x + 30 + 7 * len(label), y + 10)
        else:
            out.append(rect(x - 20, y - 10, x, y + 10, "#efe" if is_out else "#eef"))
            out.append(text(x - 24, y + 4, label, 11, "end", "#060" if is_out else "#006", "bold"))
            bbox(x - 30 - 7 * len(label), y - 10, x, y + 10)
    elif name == "Tunnel":
        facing = a.get("facing", "west")
        n = len(label) * 6 + 8
        if facing == "east":  # point on the east, body to the west
            out.append(f'<polygon points="{x},{y} {x-6},{y-8} {x-6-n},{y-8} {x-6-n},{y+8} {x-6},{y+8}" fill="#ffd" stroke="#996"/>')
            out.append(text(x - 6 - n / 2, y + 4, label, 9, color="#663"))
            bbox(x - 6 - n, y - 8, x, y + 8)
        else:
            out.append(f'<polygon points="{x},{y} {x+6},{y-8} {x+6+n},{y-8} {x+6+n},{y+8} {x+6},{y+8}" fill="#ffd" stroke="#996"/>')
            out.append(text(x + 6 + n / 2, y + 4, label, 9, color="#663"))
            bbox(x, y - 8, x + 6 + n, y + 8)
    elif name == "Constant":
        v = a.get("value", "0x0")
        facing = a.get("facing", "east")
        s = str(int(v, 16))
        if facing == "east":
            out.append(text(x - 2, y + 4, s, 10, "end", "#a00"))
            bbox(x - 8 * len(s), y - 8, x, y + 8)
        else:
            out.append(text(x + 2, y + 4, s, 10, "start", "#a00"))
            bbox(x, y - 8, x + 8 * len(s), y + 8)
    elif name == "Splitter":
        n = int(a.get("fanout", 2))
        facing = a.get("facing", "east")
        sgn = -1 if facing == "west" else 1
        # east: ends at (x+20, y-10(n-i)); west is the same rotated 180 degrees
        out.append(f'<line x1="{x}" y1="{y}" x2="{x+10*sgn}" y2="{y-10*sgn}" stroke="#000" stroke-width="3"/>')
        out.append(f'<line x1="{x+10*sgn}" y1="{y-10*sgn}" x2="{x+10*sgn}" y2="{y-10*n*sgn}" stroke="#000" stroke-width="3"/>')
        for i in range(n):
            ey = y - 10 * (n - i) if sgn > 0 else y + 10 * (i + 1)
            out.append(f'<line x1="{x+10*sgn}" y1="{ey}" x2="{x+20*sgn}" y2="{ey}" stroke="#000"/>')
        bbox(min(x, x + 20 * sgn), min(y, y - 10 * n * sgn), max(x, x + 20 * sgn), max(y, y - 10 * n * sgn))
    elif name == "Text":
        out.append(text(x, y, a.get("text", ""), 12, color="#555"))
        bbox(x - 40, y - 12, x + 40, y)
    elif name in SUBCIRCUIT:  # SUBCIRCUIT: logisim_evolution default box
        ins, outs = SUBCIRCUIT[name]
        n = max(len(ins), len(outs), 1)
        x0 = x - 220 if outs else x
        out.append(rect(x0 + 10, y - 10, x0 + 210, y + 20 * n + 10, "#f7f7f7"))
        out.append(rect(x0 + 10, y + 20 * n - 10, x0 + 210, y + 20 * n + 10, "#333"))
        out.append(text(x0 + 110, y + 20 * n + 4, name, 11, color="#fff", weight="bold"))
        for i, lab in enumerate(ins):
            out.append(text(x0 + 14, y + 20 * i + 4, lab, 9, "start", "#444"))
        for i, lab in enumerate(outs):
            out.append(text(x0 + 206, y + 20 * i + 4, lab, 9, "end", "#444"))
        if label:
            out.append(text(x0 + 110, y - 14, label, 10, weight="bold", color="#226"))
        bbox(x0, y - 24, x0 + 220, y + 20 * n + 10)
    else:
        out.append(rect(x - 30, y - 20, x, y + 20, "#fee"))
        out.append(text(x - 15, y + 4, name[:6], 8))
        bbox(x - 30, y - 20, x, y + 20)
    if w not in ("1", None) and name not in ("Tunnel", "Pin", "Constant", "Splitter"):
        out.append(text(x - 2, y + 30 if name != "Register" else y + 104, f"/{w}", 8, "end", "#888"))


SUBCIRCUIT = {}


def pin_order(c):
    """Input and output pin labels of a circuit in Logisim's box order."""
    ins, outs = [], []
    for comp in c.findall("comp"):
        if comp.get("name") == "Pin":
            a = {e.get("name"): e.get("val") for e in comp.findall("a")}
            x, y = pt(comp.get("loc"))
            (outs if a.get("output") == "true" else ins).append((y, x, a.get("label", "")))
    return [l for *_, l in sorted(ins)], [l for *_, l in sorted(outs)]


def render(path, circuit=None):
    root = ET.parse(path).getroot()
    circs = root.findall("circuit")
    for c in circs:
        SUBCIRCUIT[c.get("name")] = pin_order(c)
    c = next((c for c in circs if c.get("name") == circuit), None) if circuit else None
    if c is None:
        main = root.find("main")
        c = next((c for c in circs if c.get("name") == (main.get("name") if main is not None else "")), circs[0])
    out = []
    box = [1e9, 1e9, -1e9, -1e9]

    def bbox(x0, y0, x1, y1):
        box[0], box[1] = min(box[0], x0), min(box[1], y0)
        box[2], box[3] = max(box[2], x1), max(box[3], y1)

    ends = {}
    for wire in c.findall("wire"):
        a, b = pt(wire.get("from")), pt(wire.get("to"))
        out.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="#1a6e1a" stroke-width="2"/>')
        bbox(*a, *b)
        for p in (a, b):
            ends[p] = ends.get(p, 0) + 1
    for p, n in ends.items():
        if n >= 3:
            out.append(f'<circle cx="{p[0]}" cy="{p[1]}" r="3.5" fill="#1a6e1a"/>')
    for comp in c.findall("comp"):
        a = {e.get("name"): e.get("val") for e in comp.findall("a")}
        x, y = pt(comp.get("loc"))
        draw_comp(comp.get("name"), x, y, a, out, bbox)
    pad = 30
    x0, y0, x1, y1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1-x0} {y1-y0}" '
            f'width="{x1-x0}" height="{y1-y0}"><rect x="{x0}" y="{y0}" width="{x1-x0}" '
            f'height="{y1-y0}" fill="#fff"/>' + "".join(out) + "</svg>")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("circ")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--circuit")
    ap.add_argument("--scale", type=float, default=1.0)
    args = ap.parse_args()
    svg = render(args.circ, args.circuit)
    out = args.out or os.path.splitext(args.circ)[0] + ".png"
    if out.endswith(".svg"):
        open(out, "w").write(svg)
    else:
        if not shutil.which("rsvg-convert"):
            sys.exit("rsvg-convert not found; pass an .svg output path instead")
        subprocess.run(["rsvg-convert", "-z", str(args.scale), "-o", out],
                       input=svg.encode(), check=True)
    print(out)


if __name__ == "__main__":
    main()
