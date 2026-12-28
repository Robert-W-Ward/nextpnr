#!/usr/bin/env python3
"""Compile and decode two padded TDP M10Ks on 5CEBA4F23C7. Host only."""

import argparse
import copy
import json
from pathlib import Path
import re
import subprocess


DEVICE = "5CEBA4F23C7"
SOURCE = Path(__file__).resolve()
ENABLE = "TOP_CORECLK_SEL TOP_CE0_SEL TOP_INCLK_SEL BOT_CORECLK_SEL BOT_INCLK_SEL"
ON = """TRUE_DUAL_PORT TOP_CLK_SEL BOT_CLK_SEL BOT_1_CORECLK_SEL
        BOT_1_INCLK_SEL BOT_1_OUTCLK_SEL A_DATA_FLOW_THRU B_DATA_FLOW_THRU"""
OFF = """TOP_W_INV BOT_W_INV TOP_W_SEL BOT_W_SEL TOP_CLK_INV BOT_CLK_INV
         TOP_CE0_INV BOT_CE0_INV BOT_CE0_SEL"""
NEUTRAL = (("A1BE", 2), ("B1BE", 2), ("ACLR0", 1), ("ACLR1", 1))


def add_neutral_controls(design):
    for cell in design["modules"]["top"]["cells"].values():
        if cell["type"] != "MISTRAL_M10K_TDP":
            continue
        dirs = cell.setdefault("port_directions", {})
        for name, width in NEUTRAL:
            dirs[name] = "input"
            cell["connections"][name] = ["0"] * width


def run(directory, label, command, error=None):
    log = directory / (label + ".log")
    with log.open("w") as stream:
        result = subprocess.run(command, cwd=directory, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=120)
    if error:
        assert result.returncode and error in log.read_text(), log
    elif result.returncode:
        raise RuntimeError(f"{command[0]} failed; see {log}")


def negatives(directory, pnr, design):
    for key, value, error in (
        ("CFG_ABITS", "1001", "CFG_ABITS=10"),
        ("CFG_DBITS", "1000", "CFG_DBITS=10"),
        ("INIT", "0" * 8192, "10240-bit INIT"),
        ("INIT", "x" * 10240, "10240-bit INIT"),
        ("CFG_BYTE_ENABLE", "1", "unsupported true dual-port parameter CFG_BYTE_ENABLE"),
        ("CFG_MIXED_WIDTH", "1", "unsupported true dual-port parameter CFG_MIXED_WIDTH"),
        ("CFG_OUT_REG_A", "1", "unsupported true dual-port parameter CFG_OUT_REG_A"),
        ("CFG_ASYNC_READ", "1", "unsupported true dual-port parameter CFG_ASYNC_READ"),
        ("CLK2_INV", "1", "unsupported true dual-port parameter CLK2_INV"),
        ("CFG_RDW_MODE_A", "OLD_DATA", "CFG_RDW_MODE_A=NEW_DATA_NO_NBE_READ"),
        ("CFG_RDW_MODE_B", "NEW_DATA_WITH_NBE_READ", "CFG_RDW_MODE_B=NEW_DATA_NO_NBE_READ"),
        ("CFG_RDW_MODE_MIXED", "NEW_DATA", "CFG_RDW_MODE_MIXED=DONT_CARE"),
        ("CLK1", [], "connected input CLK1"),
        ("CLK2", ["0"], "nonconstant CLK2"),
        ("A1EN", [], "connected input A1EN"),
        ("B1WE", [], "connected input B1WE"),
        ("B1ADDR", ["0"] * 9, "connected input B1ADDR[9]"),
    ):
        bad = copy.deepcopy(design)
        cell = bad["modules"]["top"]["cells"]["bank[0].ram"]
        cell["connections" if isinstance(value, list) else "parameters"][key] = value
        label = "bad-" + key
        (directory / (label + ".json")).write_text(json.dumps(bad))
        run(directory, label, pnr + ["--pack-only", "--json", label + ".json"], error)

    dynamic = design["modules"]["top"]["cells"]["bank[0].ram"]["connections"]["A1WE"][0]
    for name, width in NEUTRAL:
        for lane in range(width):
            port = f"{name}[{lane}]" if width > 1 else name
            for kind, value in (("active", "1"), ("dynamic", dynamic)):
                bad = copy.deepcopy(design)
                bad["modules"]["top"]["cells"]["bank[0].ram"]["connections"][name][lane] = value
                label = f"bad-{name}-{lane}-{kind}"
                (directory / (label + ".json")).write_text(json.dumps(bad))
                run(directory, label, pnr + ["--pack-only", "--json", label + ".json"],
                    f"unsupported true dual-port pin {port}")
    bad = copy.deepcopy(design)
    bad["modules"]["top"]["cells"]["bank[0].ram"]["connections"]["A1BE"][0] = "x"
    (directory / "bad-A1BE-x.json").write_text(json.dumps(bad))
    run(directory, "bad-A1BE-x", pnr + ["--pack-only", "--json", "bad-A1BE-x.json"],
        "unsupported true dual-port pin A1BE[0]")
    bad = copy.deepcopy(design)
    cell = bad["modules"]["top"]["cells"]["bank[0].ram"]
    cell["port_directions"]["ADDRSTALLA"] = "input"
    cell["connections"]["ADDRSTALLA"] = [dynamic]
    (directory / "bad-ADDRSTALLA.json").write_text(json.dumps(bad))
    run(directory, "bad-ADDRSTALLA", pnr + ["--pack-only", "--json", "bad-ADDRSTALLA.json"],
        "unsupported true dual-port pin ADDRSTALLA")


def check_settings(decoded, site, init, always_on):
    settings = dict(re.findall(r"^s " + re.escape(site) + r":(\S+) (\S+)$", decoded, re.M))
    for key in ON.split():
        assert settings[key] == "1", (site, key)
    for key in ENABLE.split():
        assert settings.get(key, "0") == ("0" if always_on else "1"), (site, key)
    # mistral-cv omits default fields in decompiled bitstreams.
    for key in OFF.split():
        assert settings.get(key, "0") == "0", (site, key)
    assert settings["DISABLE_UNUSED"] == "0"
    for side in "AB":
        assert settings[side + "_DATA_WIDTH"] == "10"
        assert settings[side + "_FAST_WRITE"] == "FAST"
        assert settings.get(side + "_OUTPUT_SEL", "ASYNC") == "ASYNC"

    # Undo the inverted bit planes: physical lanes 0,1,2,3 are words 0,2,1,3.
    assert len(init) == 10240
    expected = int(init, 2)
    for row in range(256):
        bits = ~int(settings[f"RAM.{row}"].replace(".", ""), 16)
        for lane, offset in enumerate((0, 2, 1, 3)):
            word = sum(((bits >> (4 * i + lane)) & 1) << i for i in range(10))
            address = row * 4 + offset
            assert word == (expected >> (10 * address)) & 1023, (site, address)


def check_driver(upstream, node, bel):
    # Follow the RBF's active links all the way back to the placed source.
    seen = set()
    while node in upstream:
        assert node not in seen, node
        seen.add(node)
        node = upstream[node]
    x, y, resource = re.fullmatch(r"X(\d+)Y(\d+)/(.+)", bel).groups()
    xy = f"{int(x):03d}.{int(y):03d}"
    if resource.startswith("CLKBUF"):
        assert node == f"CMUXHG.{xy}.{resource[7:-1]}:CLKOUT", (node, bel)
    else:
        alm, kind, idx = re.fullmatch(r"ALM(\d+)_(FF|COMB)(\d)", resource).groups()
        # The constant LUT can drive either output mux of its ALM half.
        pin = ("FFT0", "FFT1", "FFB0", "FFB1")[int(idx)] if kind == "FF" else ("FFT", "FFB")[int(idx)]
        assert node.removeprefix("M").startswith(f"LAB.{xy}.{alm}:{pin}"), (node, bel)


def check_routes(decoded, site, ports, routed, always_on):
    # Check each named pin's adjacent *decoded* wire against the intended
    # logical net in routed.json. Counts alone would miss crossed bits.
    nets = routed["netnames"]
    wires = {n["bits"][0]: n["attributes"]["ROUTING"].split(";")[::3]
             for n in nets.values() if len(n["bits"]) == 1 and "ROUTING" in n["attributes"]}
    drivers = {c["connections"]["Q"][0]: c["attributes"]["NEXTPNR_BEL"]
               for c in routed["cells"].values() if c["type"] in ("MISTRAL_FF", "MISTRAL_CONST", "MISTRAL_CLKBUF")}
    inputs, outputs, upstream = {}, {}, {}
    for src, dst in re.findall(r"^r (\S+) (\S+)", decoded, re.M):
        upstream[dst] = src
        if dst.startswith(site + ":"):
            inputs[dst.split(":")[1]] = src
        if src.startswith(site + ":"):
            outputs[src.split(":")[1]] = dst

    def check(routes, pin, bit):
        node = routes.pop(pin)
        kind, x, y, z = node.split(".")
        wire = f"X{int(x)}Y{int(y)}/{kind}[{int(z)}]"
        assert wire in wires[bit], (site, pin, bit, wire)
        if routes is inputs:
            check_driver(upstream, node, drivers[bit])

    assert ports["CLK1"] != ports["CLK2"]
    for idx, side in enumerate("AB"):
        check(inputs, f"CLKIN.{idx}", ports[f"CLK{idx+1}"][0])
        if not always_on:
            check(inputs, f"ENABLE.{1-idx}", ports[side + "1EN"][0])
        check(inputs, f"WREN.{idx}", ports[side + "1WE"][0])
        assert ports[side + "1DATA"][8:] == nets["$PACKER_GND_NET"]["bits"] * 2
        for bit in range(10):
            check(inputs, f"ADDR{side}.{bit+2}", ports[side + "1ADDR"][bit])
            for offset in (0, 10):
                check(inputs, f"DATA{side}IN.{bit+offset}", ports[side + "1DATA"][bit])
            if bit < 8:
                check(outputs, f"DATA{side}OUT.{bit}", ports[side + "1Q"][bit])
    assert not inputs and not outputs, (site, inputs, outputs)


def verify(directory, design, always_on):
    decoded = (directory / "decoded.bt").read_text()
    routed = json.loads((directory / "routed.json").read_text())["modules"]["top"]
    report = json.loads((directory / "report.json").read_text())
    assert report["utilization"]["MISTRAL_M10K"]["used"] == 2
    endpoints = {(ep["cell"], ep["port"]): ep["event"]
                 for net in report["detailed_net_timings"] for ep in net["endpoints"]}
    sites = set()
    for bank in range(2):
        name = f"bank[{bank}].ram"
        cell = routed["cells"][name]
        assert cell["type"] == "MISTRAL_M10K" and int(cell["parameters"]["CFG_TDP"], 2) == 1
        x, y = re.fullmatch(r"X(\d+)Y(\d+)/MISTRAL_M10K", cell["attributes"]["NEXTPNR_BEL"]).groups()
        site = f"M10K.{int(x):03d}.{int(y):03d}"
        sites.add(site)
        init = design["modules"]["top"]["cells"][name]["parameters"]["INIT"]
        assert (int(init, 2) == 0) == always_on
        check_settings(decoded, site, init, always_on)
        check_routes(decoded, site, cell["connections"], routed, always_on)
        for side in "AB":
            clock = next(c for c in report["fmax"] if c.startswith("c" + side.lower() + "_"))
            event = "posedge " + clock
            pins = ["WE"] + ([] if always_on else ["EN"])
            pins += [f"ADDR[{i}]" for i in range(10)] + [f"DATA[{i}]" for i in range(8)]
            for pin in pins:
                assert endpoints[name, side + "1" + pin] == event, (name, pin)
            assert any(path["from"] == path["to"] == event and
                       any(arc["type"] == "clk-to-q" and arc["from"]["port"].startswith(side + "1Q[")
                           for arc in path["path"]) for path in report["critical_paths"]), event
    assert len(sites) == 2
    print(f"PASS {directory.name}: {sorted(sites)}, both clocks, {160 if always_on else 164} pins, 20480 INIT bits")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("yosys", "nextpnr", "mistral-cv", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    pnr = [args.nextpnr.resolve(), "--device", DEVICE, "--seed", "1", "--freq", "50",
           "-o", f"qsf={SOURCE.with_suffix('.qsf')}"]
    cv = args.mistral_cv.resolve()
    for always_on in (True, False):
        directory = args.output / ("always-on" if always_on else "enabled")
        directory.mkdir(parents=True, exist_ok=True)
        script = (f'read_verilog -sv "{SOURCE.with_suffix(".v")}"; '
                  f'chparam -set ALWAYS_ON {int(always_on)} top; '
                  'synth_intel_alm -family cyclonev -top top; '
                  'select -assert-count 2 t:MISTRAL_M10K_TDP; write_json top.json')
        run(directory, "synth", [args.yosys.resolve(), "-p", script])
        design = json.loads((directory / "top.json").read_text())
        add_neutral_controls(design)
        if not always_on:
            for cell in design["modules"]["top"]["cells"].values():
                if cell["type"] == "MISTRAL_M10K_TDP":
                    cell["parameters"].update(CFG_RDW_MODE_A="NEW_DATA_NO_NBE_READ",
                                              CFG_RDW_MODE_B="NEW_DATA_NO_NBE_READ",
                                              CFG_RDW_MODE_MIXED="DONT_CARE")
        (directory / "top.json").write_text(json.dumps(design))
        run(directory, "route", pnr + ["--json", "top.json", "--write", "routed.json",
                                       "--report", "report.json", "--detailed-timing-report", "-o", "bt=top.bt"])
        run(directory, "compile", [cv, "comp", "top.bt", "top.rbf"])
        run(directory, "decompile", [cv, "decomp", DEVICE, "top.rbf", "decoded.bt"])
        verify(directory, design, always_on)
        if not always_on:
            negatives(directory, pnr, design)
    print("PASS invalid TDP contracts rejected at pack")


if __name__ == "__main__":
    main()
