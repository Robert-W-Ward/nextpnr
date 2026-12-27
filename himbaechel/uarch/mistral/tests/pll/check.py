#!/usr/bin/env python3
"""Offline e50f Direct PLL end-to-end regression; requires Yosys and mistral-cv."""
import argparse
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVICE = "5CEBA4F23C7"
PLL = "FPLL.000.000:"
MUX = "CMUXHG.000.022"

# Non-default field goldens, not a second copy of the frequency solver.
# P100 and P080: Quartus 25.1std Lite DE0-CV fits. TIED: additional odd-M case.
COMMON = {
    "CLKIN_0_SRC": 4, "FBCLK_MUX_2": 1, "TCLK_SEL": 0, "VCO_DIV": 0,
    "FPLL_ENABLE": 1, "NREVERT_INVERT": 1, "CTRL_OVERRIDE_SETTING": 0,
    "LOCK_FILTER_CFG_SETTING": 25, "UNLOCK_FILTER_CFG_SETTING": 2,
    "FRACTIONAL_DIVISION_SETTING": 1, **{f"VCO_PH{i}_EN": 1 for i in range(8)},
    "C0_COUT_EN": 1, "C3_COUT_EN": 1, "CNT_IN_SRC.0": 0, "CNT_IN_SRC.3": 0,
}
CASES = {
    "P100": ((100, 75), {
        "BWCTRL": 7, "CP_CURRENT": 1, "M_CNT_HI_DIV_SETTING": 6, "M_CNT_LO_DIV_SETTING": 6,
        "DPRIO0_CNT_HI_DIV.3": 2, "DPRIO0_CNT_ODD_DIV_EVEN_DUTY_EN.3": 1,
        "DPRIO0_CNT_HI_DIV.0": 2, "DPRIO0_CNT_LO_DIV.0": 2,
    }),
    "P080": ((80, 64), {
        "BWCTRL": 6, "M_CNT_HI_DIV_SETTING": 16, "M_CNT_LO_DIV_SETTING": 16,
        "N_CNT_HI_DIV_SETTING": 3, "N_CNT_LO_DIV_SETTING": 2,
        "M_CNT_LO_PRESET_SETTING": 4, "M_CNT_PH_MUX_PRESET_SETTING": 2,
        "DPRIO0_CNT_HI_DIV.3": 2, "DPRIO0_CNT_LO_DIV.3": 2,
        "DPRIO0_CNT_HI_DIV.0": 3, "DPRIO0_CNT_LO_DIV.0": 2, "DPRIO0_CNT_ODD_DIV_EVEN_DUTY_EN.0": 1,
    }),
    "TIED": ((65, 25), {
        "BWCTRL": 7, "M_CNT_HI_DIV_SETTING": 7, "M_CNT_LO_DIV_SETTING": 6, "M_CNT_ODD_DIV_DUTY_EN": 1,
        "DPRIO0_CNT_HI_DIV.3": 3, "DPRIO0_CNT_LO_DIV.3": 2, "DPRIO0_CNT_ODD_DIV_EVEN_DUTY_EN.3": 1,
        "DPRIO0_CNT_HI_DIV.0": 7, "DPRIO0_CNT_LO_DIV.0": 6, "DPRIO0_CNT_ODD_DIV_EVEN_DUTY_EN.0": 1,
    }),
}


def run(cmd, work, log, error=None):
    p = subprocess.run(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    (work / log).write_text(p.stdout)
    if error is None:
        if p.returncode:
            raise RuntimeError(f"{cmd} failed in {work}:\n{p.stdout[-2000:]}")
    elif p.returncode <= 0 or not any("ERROR:" in line and error in line for line in p.stdout.splitlines()):
        raise RuntimeError(f"expected rejection '{error}' in {work}:\n{p.stdout[-1000:]}")
    return p.stdout


def verify(work, case, routes):
    freqs, specific = CASES[case]
    expected = {PLL + k: v for k, v in {**COMMON, **specific}.items()}
    expected["FPLL.000.037:PL_AUX_BG_POWERDOWN"] = 1
    lines = (work / "decoded.bt").read_text().splitlines()
    fields = {k: int(v, 16) for line in lines if line.startswith("s FPLL.")
              for _, k, v in [line.split()[:3]]}
    assert fields == expected, fields.items() ^ expected.items()
    assert not any(line.startswith("i FPLL.") or ":FBCLK_IN" in line for line in lines)
    assert re.search(r"^FPLL\.000\.000:LOCK0 M?LAB\.", routes, re.M)
    assert re.search(r"^M?LAB\.\S+ FPLL\.000\.000:NRESET0", routes, re.M)
    assert re.search(r"^GPIO\.022\.000\.0:DATAIN\.0 CMUXHG\.\S+:CLKIN\.2", routes, re.M)
    top = json.loads((work / "routed.json").read_text())["modules"]["top"]
    fmax = json.loads((work / "report.json").read_text())["fmax"]
    assert sorted(round(v["constraint"], 2) for v in fmax.values()) == sorted([50, *freqs])
    cells = top["cells"]
    pll = cells["pll"]
    assert pll["attributes"]["NEXTPNR_BEL"] == "X0Y0/FPLL"
    reset, = [v for v in cells.values() if v["connections"].get("Q") == pll["connections"]["rst"]]
    if case == "TIED":
        assert reset["type"] == "MISTRAL_CONST" and int(reset["parameters"]["LUT"], 2) == 0
    else:
        assert reset["type"] == "MISTRAL_FF"
    nets = {n["bits"][0]: n["attributes"]["ROUTING"] for n in top["netnames"].values()
            if len(n["bits"]) == 1 and "ROUTING" in n["attributes"]}
    assert "X0Y0/PLLREF" in nets[pll["connections"]["refclk"][0]]
    for i, (c, lane) in enumerate(((3, 2), (0, 1))):
        bit = pll["connections"]["outclk"][i]
        assert f"X0Y22/PLLIN[{4+c}]/PLLCOUT[{c}]" in nets[bit]
        buf, = [v for v in cells.values() if v["connections"].get("PLLIN") == [bit]]
        assert buf["attributes"]["NEXTPNR_BEL"] == f"X0Y22/CLKBUF[{lane}]"
        assert round(fmax[f"clocks[{i}]"]["constraint"], 2) == freqs[i]
        assert f"s {MUX}:INPUT_SEL.{lane} {12+c:02x}" in lines
        assert any(s.startswith(f"r {MUX}.{lane}:CLKOUT SCLK.") for s in lines)
        # Check decoded full paths all the way to the placed counter LABs.
        ffs = [v for v in cells.values() if v["type"] == "MISTRAL_FF" and
               v["connections"]["CLK"] == buf["connections"]["Q"]]
        assert len(ffs) == 4
        for ff in ffs:
            x, y = map(int, re.match(r"X(\d+)Y(\d+)/", ff["attributes"]["NEXTPNR_BEL"]).groups())
            assert any(f"{MUX}.{lane}:CLKOUT {block}.{x:03}.{y:03}:CLKIN." in routes for block in ("LAB", "MLAB"))
    print(f"{case}: {freqs} MHz, {len(fields)} FPLL settings, two global paths, reset and LOCK passed")


def negatives(work, cmd):
    # Change just one aspect of a netlist already proven to pack and route.
    cases = [
        ("operation_mode", "normal", "operation_mode"),
        ("fractional_vco_multiplier", "true", "fractional_vco_multiplier"),
        ("pll_type", "auto", "pll_type"),
        ("number_of_clocks", "01", "number_of_clocks"),
        ("phase_shift1", "100 ps", "phase_shift1"),
        ("duty_cycle0", "0011001x", "duty_cycle0"),
        ("reference_clock_frequency", "25 MHz", "50 MHz reference"),
        ("output_clock_frequency1", "75.5 MHz", "whole MHz"),
        ("output_clock_frequency1", "99 MHz", "no exact supported"),
        ("m_cnt_hi_div", "01", "unsupported parameter"),
        ("rst", ["1"], "rst must be driven"),
        ("pin", "PIN_AA2", "dedicated PIN_M9"),
        ("compensation", "NORMAL", "PLL_COMPENSATION_MODE DIRECT"),
        ("sdc", "10", "conflicting clock constraint"),
        ("operation_mode", None, "operation_mode"),
        ("fbclk", None, "unsupported port"),
        ("raw-clock", None, "must drive one MISTRAL_CLKBUF"),
        ("buffered-data", None, "non-clock load"),
    ]
    for index, (key, val, error) in enumerate(cases):
        design = json.loads((work / "top.json").read_text())
        cells = design["modules"]["top"]["cells"]
        pll = cells["pll"]
        qsf = (HERE / "top.qsf").read_text()
        extra = []
        if key == "pin":
            qsf = qsf.replace("PIN_M9", val)
        elif key == "compensation":
            qsf += f"set_instance_assignment -name PLL_COMPENSATION_MODE {val} -to pll\n"
        elif key == "sdc":
            (work / "bad.sdc").write_text(f"create_clock -period {val} [get_ports CLOCK_50]\n")
            extra = ["--sdc", "bad.sdc"]
        elif key == "rst":
            pll["connections"][key] = val
        elif key == "fbclk":
            pll["connections"][key] = pll["connections"]["refclk"]
            pll["port_directions"][key] = "input"
        elif key in ("raw-clock", "buffered-data"):
            bit = pll["connections"]["outclk"][0]
            buf, = [v for v in cells.values() if v["connections"].get("A") == [bit]]
            pll["connections"]["rst"] = [bit] if key == "raw-clock" else buf["connections"]["Q"]
        elif val is None:
            del pll["parameters"][key]
        else:
            pll["parameters"][key] = val
        (work / "bad.json").write_text(json.dumps(design))
        (work / "bad.qsf").write_text(qsf)
        run(cmd + ["--json", "bad.json", "-o", "qsf=bad.qsf", "--pack-only", *extra],
            work, f"reject-{index}.log", error)
    print(f"{len(cases)} unsupported requests rejected")


def main():
    if not __debug__:
        raise SystemExit("run without python -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--nextpnr", type=Path, required=True)
    parser.add_argument("--chipdb", type=Path, required=True)
    args = parser.parse_args()
    cmd = [args.nextpnr.resolve(), "--device", DEVICE, "--chipdb", args.chipdb.resolve(), "--seed", "1"]
    for case in CASES:
        work = args.work / case
        work.mkdir(parents=True, exist_ok=True)
        (work / "top.v").write_text((HERE / "top.v").read_text())
        run(["yosys", "-p", f"read_verilog -D{case} top.v; synth_intel_alm -family cyclonev -top top; "
             "write_json top.json"], work, "yosys.log")
        run(cmd + ["--json", "top.json", "-o", f"qsf={HERE / 'top.qsf'}", "-o", "bt=design.bt",
                   "--write", "routed.json", "--report", "report.json"], work, "nextpnr.log")
        run(["mistral-cv", "comp", "design.bt", "design.rbf"], work, "comp.log")
        run(["mistral-cv", "decomp", DEVICE, "design.rbf", "decoded.bt"], work, "decomp.log")
        routes = run(["mistral-cv", "routes", DEVICE, "design.rbf"], work, "routes.txt")
        verify(work, case, routes)
    negatives(args.work / "P100", cmd)


if __name__ == "__main__":
    main()
