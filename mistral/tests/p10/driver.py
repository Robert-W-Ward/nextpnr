#!/usr/bin/env python3
"""Offline RAM/DSP integration driver for the native Mistral backend.

This driver is deliberately separate from the frozen referee.  It invokes the
native test scripts in ``mistral/tests`` with the current tool
paths, generates local synthetic fixtures that stand in for the unavailable
external misteross 060 DSP JSON and DE10-Nano pin/SDC files, and records full
provenance.  It never edits the original scripts or weakens their assertions.
No hardware, board, programmer or network access is used.

Cases named by campaign/p10/rules.json are mapped to original fork tests:

  initialized-m10k  -> m10k/dual_clock.py
  tdp               -> m10k/true_dual_port.py
  byte-mask         -> m10k/true_dual_port_byte.py
  mixed-width       -> m10k/mixed_width.py
  collision         -> m10k/collision.py
  three-lane-9bit   -> mul9x9_multilane.py
  wide-dsp          -> mul27x27.py

Additional original RAM/DSP checks are available as extra cases.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent
NATIVE = TESTS.parents[1]
ROOT = NATIVE
DEVICE = "5CSEBA6U23I7"

QSF_TEXT = "set_location_assignment PIN_V11 -to FPGA_CLK1_50\n"
SDC_TEXT = "create_clock -name FPGA_CLK1_50 -period 20.000 [get_ports {FPGA_CLK1_50}]\n"

# Synthetic substitute for the missing misteross build/oss/060_dsp_mul/synth.json.
# The original 060 fixture is an unsigned 8-bit product zero-extended to a
# 9-bit MISTRAL_MUL9X9 (A[8]=B[8]=0), one HPS GP block, one 50 MHz board clock
# and registered operands/result.  The external pin/QSF/SDC files are absent,
# so this fixture keeps every user signal in fabric/HPS and uses only the
# board's real 50 MHz clock pin (PIN_V11) in the synthetic constraints.
MUL9_SOURCE = """\
// Synthetic stand-in for misteross build/oss/060_dsp_mul/synth.json.
// Unsigned 8-bit multiply zero-extended to 9 bits (A[8]=B[8]=0), one HPS GP
// interface, one board clock and registered operands/result.
module top(input wire FPGA_CLK1_50);
    wire [31:0] gp_in, gp_out;
    reg [31:0] ctr;
    reg [7:0] ra, rb;
    reg [17:0] y;
    // The single-lane 060 oracle expects signed mode with zero sign bits.
    // The multilane test explicitly selects unsigned mode before packing.
    wire [17:0] product;
    MISTRAL_MUL9X9 #(.A_SIGNED(1), .B_SIGNED(1)) dsp(
        .A({1'b0, ra}), .B({1'b0, rb}), .Y(product));
    always @(posedge FPGA_CLK1_50) begin
        ctr <= ctr + 1;
        ra <= gp_out[7:0] ^ ctr[7:0];
        rb <= gp_out[15:8] ^ ctr[15:8];
        y <= product;
    end
    assign gp_in = {14'h0, y} ^ {16'hD060, ctr[15:0]};
    cyclonev_hps_interface_mpu_general_purpose hps_gp(.gp_in(gp_in), .gp_out(gp_out));
endmodule
"""

MUL27_SOURCE = """\
// Synthetic wide-DSP stand-in for the missing misteross 060/430 fixture.
// Unsigned 27x27 product with registered operands/result and one HPS GP block.
module top(input wire FPGA_CLK1_50);
    wire [31:0] gp_in, gp_out;
    reg [31:0] ctr;
    reg [26:0] ra, rb;
    reg [53:0] y;
    always @(posedge FPGA_CLK1_50) begin
        ctr <= ctr + 1;
        ra <= {gp_out[26:0]} ^ {19'h0, ctr[7:0]};
        rb <= {gp_out[31:27], gp_out[21:0]} ^ {19'h0, ctr[15:8]};
        y <= ra * rb;
    end
    wire [31:0] folded = y[31:0] ^ {14'b0, y[53:32]};
    assign gp_in = folded ^ {16'hD060, ctr[15:0]};
    cyclonev_hps_interface_mpu_general_purpose hps_gp(.gp_in(gp_in), .gp_out(gp_out));
endmodule
"""

CASES = {
    "initialized-m10k": dict(script="m10k/dual_clock.py", kind="m10k"),
    "legacy-m10k": dict(script="m10k/legacy.py", kind="m10k"),
    "tdp": dict(script="m10k/true_dual_port.py", kind="m10k"),
    "byte-enable": dict(script="m10k/byte_enable.py", kind="m10k"),
    "byte-mask": dict(script="m10k/true_dual_port_byte.py", kind="m10k"),
    "mixed-width": dict(script="m10k/mixed_width.py", kind="m10k"),
    "tdp-mixed-width": dict(script="m10k/true_dual_port_mixed.py", kind="m10k"),
    "mixed-width-byte": dict(script="m10k/mixed_byte_enable.py", kind="m10k"),
    "collision": dict(script="m10k/collision.py", kind="m10k"),
    "sdram-byte-mask": dict(script="sdram-byte-mask/check.py", kind="sdram"),
    "dsp-9x9": dict(script="mul9x9.py", kind="dsp-fixture", fixture="mul9"),
    "three-lane-9bit": dict(script="mul9x9_multilane.py", kind="dsp-fixture", fixture="mul9"),
    "wide-dsp": dict(script="mul27x27.py", kind="dsp-fixture", fixture="mul27"),
    "dsp-signedness": dict(script="dsp_signedness.py", kind="m10k"),
}

NAMED_CASES = (
    "initialized-m10k", "tdp", "byte-mask", "mixed-width", "collision",
    "three-lane-9bit", "wide-dsp",
)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run(command, log, cwd=None, check=True):
    command = [str(x) for x in command]
    with log.open("w") as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                cwd=cwd, timeout=1800)
    if check and result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n"
                           f"see {log}")
    return result.returncode


def write_provenance(args, out, fixture_paths, scripts):
    pnr = Path(args.nextpnr).resolve()
    ys = Path(args.yosys).resolve()
    cv = Path(args.mistral_cv).resolve()
    commit = None
    try:
        commit = subprocess.check_output(["git", "-C", str(NATIVE), "rev-parse", "HEAD"],
                                         text=True).strip()
    except Exception:
        pass
    data = {
        "scope": "host-only offline RAM/DSP checks; no hardware, board or programmer access",
        "native_source": str(NATIVE),
        "native_revision": commit,
        "driver": {"path": str(Path(__file__).resolve()), "sha256": digest(__file__)},
        "tools": {
            "yosys": {"path": str(ys), "sha256": digest(ys)},
            "nextpnr": {"path": str(pnr), "sha256": digest(pnr)},
            "mistral_cv": {"path": str(cv), "sha256": digest(cv)},
        },
        "scripts": {
            name: {"path": str(path.relative_to(ROOT)), "sha256": digest(path)}
            for name, path in scripts.items()
        },
        "constraints": {
            "qsf": {"text": QSF_TEXT, "path": str(args.output.resolve() / "fixtures/test.qsf"),
                    "sha256": hashlib.sha256(QSF_TEXT.encode()).hexdigest()},
            "sdc": {"text": SDC_TEXT, "path": str(args.output.resolve() / "fixtures/test.sdc"),
                    "sha256": hashlib.sha256(SDC_TEXT.encode()).hexdigest()},
            "note": "synthetic minimal board clock constraints from campaign/p10/cross.py; no synthetic pad loads",
        },
        "synthetic_fixtures": {
            key: {"path": str(path), "sha256": digest(path)}
            for key, path in fixture_paths.items()
        },
        "note": "TDP timing checks bind to inferred physical ports; missing external "
                "misteross 060 fixture and DE10-Nano QSF/SDC are replaced by local synthetic inputs",
    }
    (out / "provenance.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def synthesize_fixture(ys, out_dir, name, source):
    vpath = out_dir / f"synthetic-{name}.v"
    jpath = out_dir / f"synthetic-{name}.json"
    log = out_dir / f"synthetic-{name}.synth.log"
    vpath.write_text(source)
    ys_script = out_dir / f"synthetic-{name}.ys"
    ys_script.write_text(f"read_verilog {vpath}\nsynth_intel_alm -family cyclonev -top top\n"
                         f"write_json {jpath}\n")
    run([ys, "-Q", "-T", "-s", str(ys_script)], log)
    return vpath, jpath


def rename_clock_net(design):
    """Name the routed clock net as the original misteross fixtures did.

    The original 060/430 designs exposed the clock domain as
    ``product.FPGA_CLK1_50``; the original DSP scripts key fmax on that name.
    Renaming the synthetic net preserves the original assertion unchanged.
    """
    top = design["modules"]["top"]
    clock_bits = set()
    for cell in top["cells"].values():
        if cell["type"] in ("MISTRAL_FF", "MISTRAL_MUL9X9", "MISTRAL_MUL18X18",
                            "MISTRAL_MUL27X27"):
            for port, bits in cell.get("connections", {}).items():
                if port in ("CLK", "CLKPY") and len(bits) == 1 and isinstance(bits[0], int):
                    clock_bits.add(bits[0])
    matches = [(name, info) for name, info in top.get("netnames", {}).items()
               if len(info.get("bits", [])) == 1 and info["bits"][0] in clock_bits
               and isinstance(info["bits"][0], int)]
    # Prefer the post-clock-buffer net if several aliases exist.
    matches.sort(key=lambda item: ("MISTRAL_CLKBUF" not in item[0], item[0]))
    assert matches, "no clock net found in synthetic fixture"
    old_name, info = matches[0]
    top["netnames"].pop(old_name)
    info = dict(info)
    info["bits"] = list(info["bits"])
    top["netnames"]["product.FPGA_CLK1_50"] = info


def prepare_fixtures(ys, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    qsf = out_dir / "test.qsf"
    sdc = out_dir / "test.sdc"
    qsf.write_text(QSF_TEXT)
    sdc.write_text(SDC_TEXT)

    v9, j9 = synthesize_fixture(ys, out_dir, "mul9", MUL9_SOURCE)
    design = json.loads(j9.read_text())
    cells = design["modules"]["top"]["cells"]
    muls = [c for c in cells.values() if c["type"] == "MISTRAL_MUL9X9"]
    assert len(muls) == 1, [c["type"] for c in cells.values()]
    mul = muls[0]
    assert all(int(mul["parameters"][k], 2) == 1 for k in ("A_SIGNED", "B_SIGNED"))
    assert mul["connections"]["A"][8] == "0" and mul["connections"]["B"][8] == "0"
    assert all(isinstance(b, int) for b in mul["connections"]["A"][:8])
    assert all(isinstance(b, int) for b in mul["connections"]["B"][:8])
    assert sum(c["type"] == "cyclonev_hps_interface_mpu_general_purpose"
               for c in cells.values()) == 1
    rename_clock_net(design)
    j9.write_text(json.dumps(design))

    v27, j27 = synthesize_fixture(ys, out_dir, "mul27", MUL27_SOURCE)
    width = json.loads(j27.read_text())
    rename_clock_net(width)
    cells = width["modules"]["top"]["cells"]
    mul27 = [c for c in cells.values() if c["type"] == "MISTRAL_MUL27X27"]
    assert len(mul27) == 1, [c["type"] for c in cells.values()]
    assert not any(c["type"] == "MISTRAL_MUL9X9" for c in cells.values())
    # Original mul27x27.py preserves fixture controls when --controls is omitted
    # and requires the ACCUMULATE pin to be live in the decoded bitstream.  The
    # pinned Yosys model has no arithmetic-control ports, so add a real fabric
    # connection to the primitive at the JSON boundary, like the test does for
    # other controls.  Choose a driven signal net that another cell consumes.
    bit_uses = {}
    driven = set()
    for cell in cells.values():
        for port, bits in cell["connections"].items():
            direction = cell.get("port_directions", {}).get(port)
            for bit in bits:
                if isinstance(bit, int):
                    bit_uses[bit] = bit_uses.get(bit, 0) + 1
                    if direction == "output":
                        driven.add(bit)
    candidates = sorted(bit for bit in driven if bit_uses.get(bit, 0) > 1)
    assert candidates, "synthetic wide fixture has no shared driven fabric net"
    control_net = candidates[0]
    cell = mul27[0]
    cell["port_directions"]["ACCUMULATE"] = "input"
    cell["connections"]["ACCUMULATE"] = [control_net]
    j27.write_text(json.dumps(width))
    return {"qsf": qsf, "sdc": sdc, "mul9": j9, "mul27": j27,
            "mul9_v": v9, "mul27_v": v27}


def case_command(name, spec, args, fixtures):
    script = TESTS / spec["script"]
    out = args.output.resolve() / name
    out.mkdir(parents=True, exist_ok=True)
    common = ["python3", str(script)]
    kind = spec["kind"]
    if kind in ("m10k", "sdram"):
        common += ["--yosys", str(args.yosys)]
    common += ["--nextpnr", str(args.nextpnr)]
    if kind in ("m10k", "sdram", "dsp-fixture"):
        common += ["--mistral-cv", str(args.mistral_cv)]
    if kind in ("m10k", "dsp-fixture"):
        common += ["--qsf", str(fixtures["qsf"]), "--sdc", str(fixtures["sdc"])]
    if kind == "dsp-fixture":
        common += ["--fixture", str(fixtures[spec["fixture"]])]
    common += ["--output", str(out)]
    return script, out, common


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("yosys","nextpnr","mistral-cv","output"):
        parser.add_argument("--"+name, type=Path, required="--list" not in sys.argv)
    parser.add_argument("--case", action="append", choices=sorted(CASES),
                        help="run only this case (repeatable)")
    parser.add_argument("--named-only", action="store_true",
                        help="run only the seven cases named in rules.json")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--keep-going", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name in sorted(CASES):
            print(name, "->", CASES[name]["script"])
        return 0
    args.yosys = args.yosys.resolve()
    args.nextpnr = args.nextpnr.resolve()
    args.mistral_cv = args.mistral_cv.resolve()
    args.output = args.output.resolve()
    for key in ("yosys", "nextpnr", "mistral_cv"):
        if not getattr(args, key).is_file():
            parser.error(f"missing --{key.replace('_', '-')}: {getattr(args, key)}")
    args.output.mkdir(parents=True, exist_ok=True)
    fixtures = prepare_fixtures(args.yosys, args.output / "fixtures")
    scripts = {name: TESTS / spec["script"] for name, spec in CASES.items()}
    for script in scripts.values():
        assert script.is_file(), script
    write_provenance(args, args.output,
                     {k: v for k, v in fixtures.items() if k in ("mul9", "mul27")},
                     scripts)
    if args.case:
        selected = args.case
    elif args.named_only:
        selected = list(NAMED_CASES)
    else:
        selected = sorted(CASES)
    results = {"cases": {}, "named_cases": list(NAMED_CASES)}
    failed = False
    for name in selected:
        spec = CASES[name]
        script, out, command = case_command(name, spec, args, fixtures)
        log = out / "driver.log"
        print("RUN", name, spec["script"], flush=True)
        rc = run(command, log, cwd=TESTS, check=False)
        text = log.read_text(errors="replace")
        tail = "\n".join(text.splitlines()[-20:])
        passed = rc == 0
        results["cases"][name] = {
            "script": str(script.relative_to(ROOT)),
            "script_sha256": digest(script),
            "command": command,
            "output": str(out),
            "returncode": rc,
            "status": "pass" if passed else "fail",
            "tail": tail,
        }
        (args.output / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
        print(("PASS " if passed else "FAIL ") + name, flush=True)
        if not passed:
            failed = True
            if not args.keep_going:
                break
    print(json.dumps({"cases": len(results["cases"]),
                      "failed": [n for n, r in results["cases"].items() if r["status"] != "pass"],
                      "output": str(args.output)}))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
