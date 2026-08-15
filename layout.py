"""Schematic layout for verilog2logisim: places components and routes wires.

The approach is the usual one for drawing data-flow graphs left to right:

1. Every component becomes a node; nets that are sliced or concatenated get
   splitter nodes. Clock and reset nets are "global" and use tunnels.
2. Nodes are put in columns by logic depth. Register outputs don't count as
   dependencies, so state feeds back to earlier columns through tunnels named
   after the register (as one would draw it by hand). Wires that skip a few
   columns pass straight through them; longer ones also use tunnels.
3. Nodes in each column are ordered to reduce crossings and then positioned
   so that connected pins line up where possible.
4. Each gap between columns is a routing channel: every net that needs to
   change rows gets its own vertical track. Tracks are ordered so that wires
   of different nets never share an endpoint (Logisim connects wires that
   touch at an endpoint), which also means they only ever cross.
"""
from collections import defaultdict
from xml.sax.saxutils import escape

MAX_SPAN = 10 ** 6  # forward connections are always wires
GAP = 40       # vertical space between nodes in a column
PINLIKE = ("in", "out", "tin", "tout")  # stacked tightly (20 px pitch, like a subcircuit box)
CONST = ("0", "1", "x", "z")

# Pin placement per component kind: which side a pin leaves from and, for
# pins on the top or bottom, the row (relative to loc) its wire runs along.
SIDE = {("mux", "S"): ("B", 30), ("arith", "CIN"): ("T", -30), ("arith", "COUT"): ("B", 30),
        ("reg", "RST"): ("B", 100), ("dff", "RST"): ("B", 70), ("dff", "SET"): ("T", -10)}
# Extents (xmin, xmax, ymin, ymax) of each kind relative to loc, including
# the rows used by top/bottom pins.
EXTENT = {"gate": (-50, 0, -30, 30), "xor": (-60, 0, -30, 30), "not": (-30, 0, -10, 10),
          "mux": (-30, 0, -20, 30), "arith": (-40, 0, -30, 30), "cmp": (-40, 0, -20, 20),
          "ext": (-40, 0, -20, 20),
          "reg": (0, 60, -20, 100), "dff": (-10, 50, -20, 70)}
GLOBAL_PINS = ("CLK", "RST", "SET")
# Subcircuit ports that get tunnels like clock and reset do.
GLOBAL_PORT_NAMES = {"clk", "clock", "rst", "reset", "rst_n", "reset_n", "rstn"}


def text_w(s, per=7, pad=16):
    return -(-(len(s) * per + pad) // 10) * 10


class Term:
    __slots__ = ("node", "key", "dx", "dy", "side", "row", "out", "net", "const", "tunnel", "src")

    def __init__(self, node, key, dx, dy, out, side=None, row=None):
        self.node, self.key, self.dx, self.dy, self.out = node, key, dx, dy, out
        self.side = side or ("R" if out else "L")
        self.row = dy if row is None else row
        self.net = None      # net key this pin is on
        self.const = None    # constant bits tied directly to the pin
        self.tunnel = None   # tunnel label attached directly to the pin
        self.src = None      # term that feeds this one through the channel


class Node:
    def __init__(self, kind, extent, comp=None):
        self.kind, self.comp = kind, comp
        self.xmin, self.xmax, self.ymin, self.ymax = extent
        self.ins, self.outs = [], []
        self.layer = 0
        self.order = 0
        self.ox = self.oy = 0
        self.attrs = {}

    def term(self, key, dx, dy, out, side=None, row=None):
        t = Term(self, key, dx, dy, out, side, row)
        (self.outs if out else self.ins).append(t)
        return t

    @property
    def seq(self):
        return self.kind in ("reg", "dff")


class Schematic:
    def __init__(self, module, builder, top=True):
        self.b = builder
        self.top = top
        self.ports = module["ports"]
        self.netnames = module["netnames"]
        self.names = self._net_names(module["netnames"])
        for bit, name in getattr(builder, "names", {}).items():
            self.names.setdefault(bit, name)
        self.nodes = []
        self.items = []
        self.used = set()
        self.buses = {}          # bus id -> bits
        self.bus_label = {}      # bus id -> label
        self.drivers = {}        # bit -> (bus id, index)
        self.driver_term = {}    # net -> term driving it
        self.sinks = defaultdict(list)
        self.slices = defaultdict(set)
        self.merges = {}
        self.globals = set()
        self.net_label = {}
        self.fallbacks = 0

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

    def name_bits(self, bits):
        first = self.names.get(bits[0])
        if first:
            name, lo, total = first
            if all(self.names.get(b) == (name, lo + i, total) for i, b in enumerate(bits)):
                if len(bits) == total:
                    return name
                hi = lo + len(bits) - 1
                return f"{name}[{hi}:{lo}]" if hi != lo else f"{name}[{lo}]"
        return None

    def label(self, net):
        if net not in self.net_label:
            kind = net[0]
            if kind == "bus":
                s = self.bus_label[net[1]]
            elif kind == "slice":
                _, k, lo, hi = net
                s = f"{self.bus_label[net[1]]}[{hi}:{lo}]" if hi != lo else f"{self.bus_label[k]}[{lo}]"
            else:
                s = "cat"
            self.net_label[net] = self.unique(s)
        return self.net_label[net]

    def resolve(self, bit):
        while isinstance(bit, int) and bit in self.b.alias:
            bit = self.b.alias[bit]
        return bit

    # --- netlist -> nodes ---------------------------------------------------
    def define_bus(self, term, bits):
        k = len(self.buses)
        self.buses[k] = bits
        for i, b in enumerate(bits):
            if isinstance(b, int):
                self.drivers[b] = (k, i)
        name = self.name_bits(bits)
        self.bus_label[k] = name or f"n{bits[0]}"
        self.bus_named = getattr(self, "bus_named", {})
        self.bus_named[k] = name is not None
        term.net = ("bus", k)
        self.driver_term[term.net] = term

    def runs(self, bits):
        out = []
        for b in bits:
            src = self.drivers.get(b) if isinstance(b, int) else None
            if src is None:
                b = b if b in CONST else "0"   # undriven nets are tied to 0
                if out and out[-1][0] == "const":
                    out[-1][1].append(b)
                else:
                    out.append(("const", [b]))
            elif out and out[-1][0] == "bus" and out[-1][1] == src[0] and out[-1][3] + 1 == src[1]:
                out[-1] = ("bus", src[0], out[-1][2], src[1])
            else:
                out.append(("bus", src[0], src[1], src[1]))
        return out

    def run_net(self, r):
        _, k, lo, hi = r
        if lo == 0 and hi == len(self.buses[k]) - 1:
            return ("bus", k)
        self.slices[k].add((lo, hi))
        return ("slice", k, lo, hi)

    def bind(self, term, bits):
        """Point an input term at the net carrying `bits`."""
        bits = [self.resolve(b) for b in bits]
        if self.bind_extension(term, bits):
            return
        rs = self.runs(bits)
        if len(rs) == 1 and rs[0][0] == "const":
            term.const = rs[0][1]
            return
        if len(rs) == 1:
            term.net = self.run_net(rs[0])
        else:
            key = ("merge", tuple(bits))
            self.merges.setdefault(key, rs)
            term.net = key
        self.sinks[term.net].append(term)

    def bind_extension(self, term, bits):
        """Sign or zero extension ({{16{x[15]}}, x}, {8'b0, x}) becomes a
        Bit Extender instead of a splitter with one wire per copied bit."""
        top = bits[-1]
        j = len(bits) - 1
        while j > 0 and bits[j - 1] == top:
            j -= 1
        if top == "0":
            base, kind = bits[:j], "zero"
        else:
            base, kind = bits[:j + 1], "sign"
        copies = len(bits) - len(base)
        if copies < 2 or len(base) < (1 if kind == "sign" else 2) \
                or (kind == "sign" and not isinstance(top, int)) \
                or all(b in CONST for b in base):
            return False
        key = ("ext", tuple(bits))
        if key not in self.driver_term:
            node = Node("ext", EXTENT["ext"])
            node.attrs = {"in_width": len(base), "out_width": len(bits), "type": kind}
            self.nodes.append(node)
            out = node.term("Y", 0, 0, True)
            out.net = key
            self.driver_term[key] = out
            self.bind(node.term("A", -40, 0, False), base)
        term.net = key
        self.sinks[key].append(term)
        return True

    def build(self):
        b = self.b
        ins = [(n, p) for n, p in self.ports.items() if p["direction"] == "input"]
        outs = [(n, p) for n, p in self.ports.items() if p["direction"] == "output"]
        pending = []
        for n, p in ins:
            node = Node("in", (-30 - text_w(n), 0, -10, 10))
            node.attrs = {"label": n, "width": len(p["bits"])}
            self.define_bus(node.term("Y", 0, 0, True), p["bits"])
            self.nodes.append(node)
        for c in b.comps:
            kind = "xor" if c.name == "XOR Gate" else c.kind
            node = Node(kind, getattr(c, "extent", None) or EXTENT[kind], c)
            for key, (off, bits, out) in c.pins.items():
                side, row = getattr(c, "sides", {}).get(key) or SIDE.get((c.kind, key), (None, None))
                t = node.term(key, off[0], off[1], out, side, row)
                if out:
                    self.define_bus(t, bits)
                else:
                    pending.append((t, bits))
            self.nodes.append(node)
        for k, (n, p) in enumerate(outs):
            node = Node("out", (0, 30 + text_w(n), -10, 10))
            node.decl = k
            node.attrs = {"label": n, "width": len(p["bits"])}
            pending.append((node.term("A", 0, 0, False), p["bits"]))
            self.nodes.append(node)
        for t, bits in pending:
            self.bind(t, bits)
        # Registers get their Verilog name. Component labels must be unique
        # identifiers (Logisim's HDL export renames clashes, which breaks the
        # judge's pin mapping), so avoid port names and duplicates.
        taken = {n.lower() for n in self.ports}
        for node in self.nodes:
            if node.seq:
                q = next(t for t in node.outs if t.key == "Q")
                name = self.bus_label[q.net[1]]
                if not self.bus_named.get(q.net[1]) or not name.isidentifier():
                    continue
                if name.lower() in taken:
                    name += "_reg"
                k, base = 2, name
                while name.lower() in taken:
                    name, k = f"{base}{k}", k + 1
                taken.add(name.lower())
                node.comp.attrs["label"] = name
        self.make_merges()
        self.make_slices()
        # Clock and reset nets are drawn with tunnels everywhere.
        for node in self.nodes:
            for t in node.ins:
                if t.net is None:
                    continue
                if (t.key in GLOBAL_PINS and node.seq) or \
                        (node.kind == "sub" and t.key.lower() in GLOBAL_PORT_NAMES):
                    self.globals.add(t.net)
        # Broadcast control signals are drawn as tunnels too: wires marked
        # (* tunnel *) in the Verilog, and 1-bit signals feeding 3+ subcircuits.
        marked = set()
        for name, n in self.netnames.items():
            if "tunnel" in n.get("attributes", {}):
                marked.update(b for b in n["bits"] if isinstance(b, int))
        for net, sinks in self.sinks.items():
            if net[0] != "bus" or net in self.globals:
                continue
            bits = self.buses[net[1]]
            if any(b in marked for b in bits):
                self.globals.add(net)
            elif len(bits) == 1 and len({id(t.node) for t in sinks if t.node.kind == "sub"}) >= 3:
                self.globals.add(net)
        for net in self.globals:
            # An unnamed global net (e.g. !rst feeding a subcircuit's rst_n)
            # takes the name of the subcircuit port it feeds.
            if net[0] == "bus" and not self.bus_named.get(net[1]):
                port = next((t.key for t in self.sinks[net] if t.node.kind == "sub"), None)
                if port and net not in self.net_label:
                    self.net_label[net] = self.unique(port)
            for t in self.sinks[net] + [self.driver_term[net]]:
                t.tunnel = self.label(net)

    def make_merges(self):
        # Concatenations: a west-facing splitter whose ends take the pieces.
        for key, rs in self.merges.items():
            n = len(rs)
            node = Node("merge", (-20, 0, 0, 10 * n + 10))
            width = len(key[1])
            ends, pos = [], 0
            for i, r in enumerate(rs):
                w = len(r[1]) if r[0] == "const" else r[3] - r[2] + 1
                # West-facing: end i sits at (x - 20, y + 10 * (i + 1)), so bit
                # order runs top to bottom (verified through Logisim's export).
                t = node.term(f"e{i}", -20, 10 * (i + 1), False)
                if r[0] == "const":
                    t.const = r[1]
                else:
                    t.net = self.run_net(r)
                    self.sinks[t.net].append(t)
                ends.append(list(range(pos, pos + w)))
                pos += w
            node.attrs = self.splitter_attrs("west", width, ends)
            out = node.term("Y", 0, 0, True)
            out.net = key
            self.driver_term[key] = out
            self.nodes.append(node)

    def make_slices(self):
        # Bus breakouts: an east-facing splitter per group of disjoint slices.
        for k, sl in self.slices.items():
            groups = []
            for lo, hi in sorted(sl):
                for g in groups:
                    if all(hi < a or lo > z for a, z in g):
                        g.append((lo, hi))
                        break
                else:
                    groups.append([(lo, hi)])
            for g in groups:
                g.sort()
                n = len(g)
                node = Node("slice", (0, 20, -10 * n - 10, 0))
                t = node.term("A", 0, 0, False)
                t.net = ("bus", k)
                self.sinks[t.net].append(t)
                node.attrs = self.splitter_attrs("east", len(self.buses[k]),
                                                 [list(range(lo, hi + 1)) for lo, hi in g])
                for i, (lo, hi) in enumerate(g):
                    o = node.term(f"e{i}", 20, -10 * (n - i), True)
                    o.net = ("slice", k, lo, hi)
                    self.driver_term[o.net] = o
                self.nodes.append(node)

    @staticmethod
    def splitter_attrs(facing, incoming, ends):
        attrs = {"facing": facing, "fanout": len(ends), "incoming": incoming, "appear": "left"}
        where = {j: i for i, idx in enumerate(ends) for j in idx}
        for j in range(incoming):
            attrs[f"bit{j}"] = where.get(j, "none")
        return attrs

    # --- columns -----------------------------------------------------------
    def assign_layers(self):
        succ = defaultdict(list)
        for node in self.nodes:
            for t in node.ins:
                if t.net is None or t.net in self.globals:
                    continue
                d = self.driver_term[t.net].node
                if d.seq or d is node:
                    continue
                succ[id(d)].append(node)
        # Loops can still pass through subcircuits (state lives inside them).
        # Drop the edges that close a loop; they are drawn like register
        # feedback, with tunnels.
        # Walk the graph in source order (inputs first, then components in
        # the order the Verilog declares them), so a loop is cut where the
        # code itself goes backwards, e.g. a pipeline's forwarding paths.
        # Splitters / extenders have no source line: they take the position of
        # whatever feeds them (just after it).
        ranks = {}

        def comp_rank(n, depth=0):
            if id(n) in ranks:
                return ranks[id(n)]
            if n.comp is not None:
                r = getattr(n.comp, "rank", 0)
            elif depth > 50:
                r = 0
            else:
                srcs = [self.driver_term[t.net].node for t in n.ins
                        if t.net is not None and t.net in self.driver_term]
                r = max([comp_rank(d, depth + 1) for d in srcs if d.kind != "in"] + [0]) + 0.5
            ranks[id(n)] = r
            return r

        def rank(n):
            if n.kind == "in":
                return (0, 0)
            if n.kind == "out":
                return (2, 0)
            return (1, comp_rank(n))
        for n in self.nodes:
            succ[id(n)].sort(key=rank)
        state, back = {}, set()
        # Start from the components (pins can't be on a loop), first-declared first.
        for root in sorted(self.nodes, key=lambda n: (n.kind in ("in", "out"), rank(n))):
            if id(root) in state:
                continue
            stack = [(root, iter(succ[id(root)]))]
            state[id(root)] = 1
            while stack:
                n, it = stack[-1]
                for s in it:
                    if state.get(id(s)) == 1:
                        back.add((id(n), id(s)))
                    elif id(s) not in state:
                        state[id(s)] = 1
                        stack.append((s, iter(succ[id(s)])))
                        break
                else:
                    state[id(n)] = 2
                    stack.pop()
        npred = defaultdict(int)
        for n in self.nodes:
            succ[id(n)] = [s for s in succ[id(n)] if (id(n), id(s)) not in back]
            for s in succ[id(n)]:
                npred[id(s)] += 1
        order, queue = [], [n for n in self.nodes if npred[id(n)] == 0]
        while queue:
            n = queue.pop()
            order.append(n)
            for s in succ[id(n)]:
                npred[id(s)] -= 1
                if npred[id(s)] == 0:
                    queue.append(s)
        for n in order:
            if n.kind != "in":
                n.layer = max(n.layer, 1)
            for s in succ[id(n)]:
                s.layer = max(s.layer, n.layer + 1)
        # At the top level, output pins go right next to whatever drives
        # them. In a subcircuit they stay together in the last column, in
        # declaration order, so its box lists the pins in that order.
        for n in self.nodes if self.top else []:
            if n.kind == "out":
                t = n.ins[0]
                if t.net is not None and t.net not in self.globals:
                    n.layer = self.driver_term[t.net].node.layer + 1
        # Pull combinational nodes right, next to their consumers.
        for n in reversed(order):
            if n.kind in ("in", "out") or n.seq or not succ[id(n)]:
                continue
            n.layer = max(n.layer, min(s.layer for s in succ[id(n)]) - 1)
        last = max([n.layer for n in self.nodes] + [0])
        for n in self.nodes:
            if n.kind == "out" and (not self.top or n.ins[0].net is None
                                    or n.ins[0].net in self.globals):
                n.layer = last
        if self.top:
            # Output pins placed next to their driver get a narrow column of
            # their own, so they don't push the next column's blocks around.
            pin_cols = sorted({n.layer for n in self.nodes if n.kind == "out" and n.layer < last})
            if pin_cols:
                def shift(l):
                    return l + sum(1 for c in pin_cols if c < l)
                for n in self.nodes:
                    if n.kind == "out" and n.layer in pin_cols:
                        n.layer = shift(n.layer) + 0  # its own column
                    else:
                        n.layer = shift(n.layer + 1) - 1 if n.layer in pin_cols else shift(n.layer)
                last = max(n.layer for n in self.nodes)
        self.nlayers = last + 1

    def connect(self):
        """Decide how each sink is reached: wire (with pass-throughs) or tunnel."""
        dummies, touts, tins = {}, {}, {}
        for net, sinks in list(self.sinks.items()):
            if net in self.globals:
                continue
            drv = self.driver_term[net]
            u = drv.node.layer
            for t in sinks:
                v = t.node.layer
                if 1 <= v - u <= MAX_SPAN:
                    src = drv
                    for layer in range(u + 1, v):
                        key = (net, layer)
                        if key not in dummies:
                            d = Node("dummy", (0, 0, -10, 10))
                            d.layer = layer
                            di = d.term("A", 0, 0, False)
                            di.net, di.src = net, src
                            do = d.term("Y", 0, 0, True)
                            do.net = net
                            dummies[key] = (d, do)
                            self.nodes.append(d)
                        src = dummies[key][1]
                    t.src = src
                else:
                    if net not in tins:  # tunnel right after the driver
                        lab = self.label(net)
                        n = Node("tin", (0, 6 + text_w(lab), -10, 10))
                        n.layer = u + 1
                        n.attrs = {"label": lab}
                        ti = n.term("A", 0, 0, False)
                        ti.net, ti.src = net, drv
                        tins[net] = n
                        self.nodes.append(n)
                    key = (net, v - 1)
                    if key not in touts:  # tunnel just before the sink's column
                        lab = self.label(net)
                        n = Node("tout", (-6 - text_w(lab), 0, -10, 10))
                        n.layer = v - 1
                        n.attrs = {"label": lab}
                        to = n.term("Y", 0, 0, True)
                        to.net = net
                        touts[key] = to
                        self.nodes.append(n)
                    t.src = touts[key]

    # --- ordering and rows ---------------------------------------------------
    def columns(self):
        # connect() may add a tunnel one column past the last node
        self.nlayers = max(n.layer for n in self.nodes) + 1 if self.nodes else 1
        cols = [[] for _ in range(self.nlayers)]
        for n in self.nodes:
            cols[n.layer].append(n)
        return cols

    def order_nodes(self, cols):
        for col in cols:
            for i, n in enumerate(col):
                n.order = i
        consumers = defaultdict(list)
        for n in self.nodes:
            for t in n.ins:
                if t.src is not None:
                    consumers[id(t.src.node)].append(n)

        def bary(n, forward):
            if forward:
                ps = [t.src.node.order for t in n.ins if t.src is not None]
            else:
                ps = [c.order for c in consumers[id(n)]]
            return sum(ps) / len(ps) if ps else n.order

        for it in range(6):
            fwd = it % 2 == 0
            seq = range(1, len(cols)) if fwd else range(len(cols) - 2, -1, -1)
            for li in seq:
                col = cols[li]
                if li == 0:
                    continue  # input pins keep their declaration order
                col.sort(key=lambda n: (bary(n, fwd), n.order))
                # Output pins keep their declaration order (it is also the
                # order of the pins on this circuit's subcircuit box).
                # ...and stay together as one block where the first one landed.
                pins = sorted((n for n in col if n.kind == "out"), key=lambda n: n.decl)
                if pins:
                    first = next(i for i, n in enumerate(col) if n.kind == "out")
                    rest = [n for n in col if n.kind != "out"]
                    col[:] = rest[:first] + pins + rest[first:]
                for i, n in enumerate(col):
                    n.order = i

    @staticmethod
    def pav(targets, gaps):
        """Positions p minimizing sum (p - t)^2 with p[i+1] >= p[i] + gaps[i]."""
        offs, s = [], 0
        for i in range(len(targets)):
            offs.append(s)
            if i < len(gaps):
                s += gaps[i]
        vals = [t - o for t, o in zip(targets, offs)]
        blocks = []  # (mean, count)
        for v in vals:
            blocks.append([v, 1])
            while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
                m2, c2 = blocks.pop()
                m1, c1 = blocks.pop()
                blocks.append([(m1 * c1 + m2 * c2) / (c1 + c2), c1 + c2])
        q = []
        for m, c in blocks:
            q += [round(m / 10) * 10] * c
        return [qi + o for qi, o in zip(q, offs)]

    def place_rows(self, cols):
        for col in cols:
            y = 0
            for n in col:
                n.oy = y - n.ymin
                y = n.oy + n.ymax + GAP
        consumers = defaultdict(list)
        for n in self.nodes:
            for t in n.ins:
                if t.src is not None:
                    consumers[id(t.src)].append(t)

        def consumers_of(n):
            return any(consumers[id(o)] for o in n.outs)

        def target(n, forward):
            vals = []
            if forward:
                for t in n.ins:
                    if t.src is not None:
                        s = t.src
                        vals.append(s.node.oy + s.row - t.row)
            else:
                for o in n.outs:
                    for t in consumers[id(o)]:
                        vals.append(t.node.oy + t.row - o.row)
            if not vals:
                return n.oy
            vals.sort()
            return vals[len(vals) // 2]

        for it in range(8):
            fwd = it % 2 == 0
            seq = range(len(cols)) if fwd else range(len(cols) - 1, -1, -1)
            for li in seq:
                col = cols[li]
                if not col:
                    continue
                gaps = [a.ymax - b.ymin + (0 if a.kind in PINLIKE and b.kind in PINLIKE else GAP)
                        for a, b in zip(col, col[1:])]
                ps = self.pav([target(n, fwd) for n in col], gaps)
                for n, p in zip(col, ps):
                    n.oy = p
        # Nodes with no wires at all (e.g. the clk pin, which only feeds
        # tunnels) would otherwise float wherever they started; stack them
        # just above the rest of their column.
        for col in cols:
            loose = [n for n in col if not any(t.src is not None for t in n.ins)
                     and not consumers_of(n)]
            rest = [n for n in col if n not in loose]
            if not loose or not rest:
                continue
            y = min(n.oy + n.ymin for n in rest) - GAP
            for n in reversed(loose):
                n.oy = y - n.ymax
                y = n.oy + n.ymin - GAP
        top = min((n.oy + n.ymin for n in self.nodes), default=0)
        for n in self.nodes:
            n.oy += 60 - top

    # --- channel routing -----------------------------------------------------
    def route_channel(self, left_terms, right_terms):
        """Plan the wires of one channel.

        Each net that changes rows gets a vertical track. A net whose left
        pin shares a row with another net's right pin must have its track
        further left, or the two horizontal wires would touch and short.
        When those constraints form a cycle, one net is split into two tracks
        joined by a short jog on a free row (a "dogleg").
        Returns (straight rows, entities, number of tracks)."""
        nets = defaultdict(lambda: [None, []])
        for t in left_terms:
            nets[t.net][0] = t.node.oy + t.row
        for t in right_terms:
            nets[t.net][1].append(t.node.oy + t.row)
        used = set()
        straight, ents = [], []
        for n, (ly, rys) in nets.items():
            used.add(ly)
            used.update(rys)
            if len(rys) == 1 and rys[0] == ly:
                straight.append(ly)
            else:
                ents.append({"net": n, "left": ly, "rights": rys, "jog": None})
        while True:
            at_left = {e["left"]: i for i, e in enumerate(ents) if e["left"] is not None}
            after = [set() for _ in ents]   # i must be left of every j in after[i]
            indeg = [0] * len(ents)
            for j, e in enumerate(ents):
                for ry in e["rights"]:
                    i = at_left.get(ry)
                    if i is not None and ents[i]["net"] != e["net"] and j not in after[i]:
                        after[i].add(j)
                        indeg[j] += 1
            key = lambda i: ents[i]["left"] if ents[i]["left"] is not None else min(ents[i]["rights"])  # noqa: E731
            ready = sorted((i for i in range(len(ents)) if indeg[i] == 0), key=key)
            order = []
            while ready:
                i = ready.pop(0)
                order.append(i)
                for j in after[i]:
                    indeg[j] -= 1
                    if indeg[j] == 0:
                        ready.append(j)
                ready.sort(key=key)
            if len(order) == len(ents):
                break
            done = set(order)
            i = next(i for i in range(len(ents)) if i not in done
                     and ents[i]["left"] is not None and ents[i]["rights"])
            e = ents[i]
            jog, step = e["left"], 0
            while jog in used:  # nearest row no pin uses
                step += 10
                jog = e["left"] + (step if (step // 10) % 2 else -step)
            used.add(jog)
            ents[i] = {"net": e["net"], "left": e["left"], "rights": [], "jog": jog}
            ents.append({"net": e["net"], "left": None, "rights": e["rights"], "jog": jog})
            self.fallbacks += 1
        spans = defaultdict(list)
        for i in order:
            e = ents[i]
            rows = [y for y in [e["left"], e["jog"]] + e["rights"] if y is not None]
            e["rows"] = sorted(set(rows))
            lo, hi = e["rows"][0], e["rows"][-1]
            t = max([ents[p]["track"] + 1 for p in order[:order.index(i)] if i in after[p]] + [0])
            while any(not (hi < a or lo > z) for a, z in spans[t]):
                t += 1
            e["track"] = t
            spans[t].append((lo, hi))
        ntracks = max([e["track"] + 1 for e in ents], default=0)
        return straight, ents, ntracks

    # --- output --------------------------------------------------------------
    def comp(self, lib, name, loc, **attrs):
        a = "".join(f'\n      <a name="{k}" val="{escape(str(v), {chr(34): "&quot;"})}"/>'
                    for k, v in attrs.items())
        end = f">{a}\n    </comp>" if attrs else "/>"
        lib_attr = "" if lib is None else f'lib="{lib}" '
        self.items.append(f'    <comp {lib_attr}loc="({loc[0]},{loc[1]})" name="{escape(name)}"{end}')

    def wire(self, a, b):
        if a != b:
            self.items.append(f'    <wire from="({a[0]},{a[1]})" to="({b[0]},{b[1]})"/>')

    def attach(self, p, side, width, const=None, label=None):
        facing = {"L": "east", "R": "west", "T": "south", "B": "north"}[side]
        if const is not None:
            val = sum(1 << i for i, b in enumerate(const) if b == "1")
            self.comp(0, "Constant", p, facing=facing, width=width, value=hex(val))
        else:
            self.comp(0, "Tunnel", p, facing=facing, width=width, label=label)

    def reach(self, n):
        """Extra room left/right of a node for constants and tunnels on pins."""
        left = right = 0
        for t in n.ins + n.outs:
            w = 0
            if t.const is not None:
                w = text_w(hex(sum(1 << i for i, b in enumerate(t.const) if b == "1"))[2:], 8, 10)
            elif t.tunnel is not None:
                w = text_w(t.tunnel)
            if t.side == "L":
                left = max(left, w)
            elif t.side == "R":
                right = max(right, w)
        return left, right

    def render(self, name, header):
        """Lay out this module; returns its <circuit> element. Afterwards
        self.inputs / self.outputs list port names in the order Logisim
        gives them on the subcircuit's box (top to bottom)."""
        self.build()
        self.assign_layers()
        self.connect()
        cols = self.columns()
        self.order_nodes(cols)
        self.place_rows(cols)

        # Route every channel (needs rows only), then lay out columns in x.
        chans = []
        for c in range(self.nlayers - 1):
            rt = [t for n in cols[c + 1] for t in n.ins if t.src is not None]
            lt = list({id(t.src): t.src for t in rt}.values())
            chans.append(self.route_channel(lt, rt))
        colw = []
        for col in cols:
            w = 0
            for n in col:
                lr, rr = self.reach(n)
                w = max(w, n.xmax - n.xmin + lr + rr + (20 if n.kind != "dummy" else 0))
            colw.append(w)
        XL, XR = [], []
        x = 100
        for c in range(self.nlayers):
            XL.append(x)
            x += colw[c]
            XR.append(x)
            if c < len(chans):
                x += max(40, (chans[c][2] + 2) * 10)
        for n in self.nodes:
            lr, rr = self.reach(n)
            n.ox = XR[n.layer] - rr - n.xmax

        for n in self.nodes:
            self.emit_node(n)
            for t in n.ins:
                p = (n.ox + t.dx, n.oy + t.dy)
                width = self.term_width(t)
                if t.const is not None or t.tunnel is not None:
                    self.attach(p, t.side, width, t.const, t.tunnel)
                elif t.src is not None:
                    xl = XL[n.layer]
                    if t.side in ("T", "B"):
                        r = n.oy + t.row
                        self.wire(p, (p[0], r))
                        self.wire((p[0], r), (xl, r))
                    else:
                        self.wire((xl, p[1]), p)
            for t in n.outs:
                p = (n.ox + t.dx, n.oy + t.dy)
                if t.tunnel is not None:
                    self.attach(p, t.side, self.term_width(t), None, t.tunnel)
                    continue
                xr = XR[n.layer]
                if t.side in ("T", "B"):
                    r = n.oy + t.row
                    self.wire(p, (p[0], r))
                    self.wire((p[0], r), (xr, r))
                else:
                    self.wire(p, (xr, p[1]))

        for c, (straight, ents, ntr) in enumerate(chans):
            x0, x1 = XR[c], XL[c + 1]
            for y in straight:
                self.wire((x0, y), (x1, y))
            jogs = defaultdict(list)
            for e in ents:
                tx = x0 + 10 * (e["track"] + 1)
                if e["left"] is not None:
                    self.wire((x0, e["left"]), (tx, e["left"]))
                for ry in e["rights"]:
                    self.wire((tx, ry), (x1, ry))
                for a, b in zip(e["rows"], e["rows"][1:]):
                    self.wire((tx, a), (tx, b))
                if e["jog"] is not None:
                    jogs[(e["net"], e["jog"])].append(tx)
            for (net, y), xs in jogs.items():
                self.wire((min(xs), y), (max(xs), y))
        def order(kind):
            ns = sorted((n for n in self.nodes if n.kind == kind), key=lambda n: (n.oy, n.ox))
            return [n.attrs["label"] for n in ns]
        self.inputs, self.outputs = order("in"), order("out")
        return header.format(name=escape(name)) + "\n".join(self.items) + "\n  </circuit>\n"

    def net_width(self, net):
        if net[0] == "bus":
            return len(self.buses[net[1]])
        if net[0] == "slice":
            return net[3] - net[2] + 1
        return len(net[1])  # merge / ext: the bits themselves

    def term_width(self, t):
        if t.const is not None:
            return len(t.const)
        return self.net_width(t.net)

    def emit_node(self, n):
        loc = (n.ox, n.oy)
        if n.kind == "in":
            self.comp(0, "Pin", loc, appearance="classic", facing="east", **n.attrs)
        elif n.kind == "out":
            self.comp(0, "Pin", loc, appearance="classic", facing="west", output="true", **n.attrs)
        elif n.kind in ("slice", "merge"):
            self.comp(0, "Splitter", loc, **n.attrs)
        elif n.kind == "ext":
            self.comp(0, "Bit Extender", loc, **n.attrs)
        elif n.kind == "tin":
            self.comp(0, "Tunnel", loc, facing="west", width=self.net_width(n.ins[0].net), **n.attrs)
        elif n.kind == "tout":
            self.comp(0, "Tunnel", loc, facing="east", width=self.net_width(n.outs[0].net), **n.attrs)
        elif n.comp is not None:
            self.comp(n.comp.lib, n.comp.name, loc, **n.comp.attrs)
