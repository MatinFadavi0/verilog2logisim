#!/usr/bin/env python3
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
BOARD = "ALCHITRY_AU_IO"  # any board will do; every pin is mapped to a constant/open


def find_jar():
    jar = os.environ.get("LOGISIM_JAR") or os.path.join(HERE, "logisim-evolution.jar")
    if not os.path.isfile(jar):
        sys.exit("Logisim-evolution jar not found: set LOGISIM_JAR or put it at "
                 "tools/logisim-evolution.jar (v3.9.0, the -all.jar release asset)")
    if shutil.which("java") is None:
        sys.exit("java not found")
    return jar


def prepare(circ, out):
    """Call the main circuit 'main' and map its pins to the board, so the HDL
    generator runs without asking anything."""
    tree = ET.parse(circ)
    root = tree.getroot()
    main = root.find("main")
    name = main.get("name")
    for c in root.findall("circuit"):
        if c.get("name") != name:
            continue
        c.set("name", "main")
        for a in c.findall("a"):
            if a.get("name") == "circuit":
                a.set("val", "main")
        old = c.find("boardmap")
        if old is not None:
            c.remove(old)
        bm = ET.SubElement(c, "boardmap", boardname=BOARD)
        for pin in c.findall("comp[@name='Pin']"):
            attrs = {a.get("name"): a.get("val") for a in pin.findall("a")}
            key = "/" + attrs.get("label", "")
            if attrs.get("output") == "true":
                ET.SubElement(bm, "mc", key=key, open="open")
            else:
                ET.SubElement(bm, "mc", key=key, vconst="0")
    for c in root.findall("circuit"):  # subcircuit instances of the renamed main
        for comp in c.findall(f"comp[@name='{name}']"):
            comp.set("name", "main")
    main.set("name", "main")
    tree.write(out, encoding="utf-8", xml_declaration=True)


def fix_generate_labels(path):
    """iverilog rejects some generate-block labels Logisim emits; prefix them."""
    with open(path) as f:
        text = f.read()
    text = re.sub(r"\bbegin\s*:\s*(\w+)", r"begin : gen_\1", text)
    with open(path, "w") as f:
        f.write(text)


def export(circ, work):
    jar = find_jar()
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    tmp = os.path.join(work, "main.circ")
    prepare(circ, tmp)
    # Logisim writes its export under ~/logisim_evolution_workspace and reads
    # the HDL language from Java preferences: give it a private home.
    home = os.path.join(work, "home")
    prefs = os.path.join(home, ".java", ".userPrefs", "com", "cburch", "logisim")
    os.makedirs(prefs, exist_ok=True)
    with open(os.path.join(prefs, "prefs.xml"), "w") as f:
        f.write('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
                '<!DOCTYPE map SYSTEM "http://java.sun.com/dtd/preferences.dtd">\n'
                '<map MAP_XML_VERSION="1.0">\n  <entry key="afterAdd" value="Verilog"/>\n</map>\n')
    workspace = os.path.join(home, "logisim_evolution_workspace")
    shutil.rmtree(workspace, ignore_errors=True)
    with open(os.path.join(work, "logisim.log"), "w") as log:
        subprocess.run(["java", f"-Duser.home={home}", "-Djava.awt.headless=true", "-jar", jar,
                        "-f", tmp, "main", BOARD], stdout=log, stderr=subprocess.STDOUT)
    # The project folder is named after the file (main.circ -> main).
    gen = os.path.join(workspace, "main", "main", "verilog")
    if not os.path.isdir(os.path.join(gen, "circuit")):
        sys.exit(f"Logisim HDL export failed, see {work}/logisim.log")
    shutil.rmtree(os.path.join(gen, "toplevel"), ignore_errors=True)
    for d, _, files in os.walk(gen):
        for f in files:
            if f.endswith(".v"):
                fix_generate_labels(os.path.join(d, f))
    return gen


def verilog_files(gen):
    return sorted(os.path.join(d, f) for d, _, fs in os.walk(gen) for f in fs if f.endswith(".v"))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: logisim_export.py design.circ workdir")
    print(export(sys.argv[1], sys.argv[2]))
