"""Test-only compatibility helpers for M10K TDP logical/physical port swaps.

The pinned Yosys fork's memory_libmap is free to assign the two logical RAM
ports to either physical M10K port (A1/B1).  The original nextpnr tests read
logical signal names from Yosys JSON but hardcoded the physical B1/A1 timing
arcs.  These helpers derive and verify the complete logical-to-physical
assignment from the actual synth.json, then bind the original timing
expectations to the derived physical port.  They do not alter hardware
behaviour or the original test expectations.
"""
import copy

class CompatibilityError(AssertionError):
    pass


def _fail(message):
    raise CompatibilityError(message)


def _top(design):
    modules = design.get("modules", {})
    if "top" not in modules:
        _fail("design has no top module")
    return modules["top"]


def _net(design, name):
    info = _top(design).get("netnames", {}).get(name)
    if info is None:
        return None
    return list(info.get("bits", []))


def _aliases_for_bits(design, bits):
    target = set(bits)
    result = []
    for name, info in _top(design).get("netnames", {}).items():
        if set(info.get("bits", [])) == target:
            result.append(name)
    return result


def _find_tdp(design):
    cells = _top(design).get("cells", {})
    found = [(name, cell) for name, cell in cells.items()
             if cell.get("type") == "MISTRAL_M10K_TDP"]
    if len(found) != 1:
        _fail(f"expected one MISTRAL_M10K_TDP cell, found {len(found)}")
    return found[0]


def _require_logical_vector(design, connections, side, logical_name, port_suffix,
                            *, subset=False):
    logical = _net(design, logical_name)
    if logical is None:
        return None
    bits = connections.get(side + port_suffix)
    if bits is None:
        _fail(f"physical port {side}{port_suffix} missing for {logical_name}")
    opposite = "B1" if side == "A1" else "A1"
    other = connections.get(opposite + port_suffix, [])
    logical_int = [b for b in logical if isinstance(b, int)]
    logical_set = set(logical_int)
    if subset:
        # Padding may introduce extra output wires. Preserve order and
        # multiplicity, including repeated data bits in the wide fixtures.
        # Upstream may mark an optimized-away *alias* bit x while the
        # physical RAM pin still has a live driver. Check every known lane.
        ordered = [b for b in bits if b in logical_set]
        if len(bits) == len(logical):
            for i, bit in enumerate(logical):
                if bit != "x" and bits[i] != bit:
                    _fail(f"{logical_name}[{i}] on wrong lane")
                if bit == "x" and port_suffix == "DATA" and bits[i] in ("x","z"):
                    _fail(f"{logical_name}[{i}] has no physical driver")
        if ordered != logical_int:
            _fail(f"logical {logical_name} is not connected to physical {side}{port_suffix}")
        if logical_set & {b for b in other if isinstance(b, int)}:
            _fail(f"logical {logical_name} overlaps the opposite physical {opposite}{port_suffix}")
    else:
        if [b for b in bits if isinstance(b, int)] != logical_int:
            _fail(f"logical {logical_name} does not match physical {side}{port_suffix}")
    return logical


def verify_tdp_mapping(design, *, test_name, same_clock=False,
                       require_q=False, require_data=True, raw=False):
    """Derive and verify logical A/B <-> physical A1/B1 mapping from synth.json.

    All available logical vectors and clocks must agree on one full assignment;
    any partial swap, wrong clock pin, or inconsistent output/data side is
    rejected.  Returns a mapping dictionary used by timing validation.
    """
    cell_name, cell = _find_tdp(design)
    connections = cell.get("connections", {})
    addr_a = _net(design, "addr_a")
    addr_b = _net(design, "addr_b")
    if addr_a is None or addr_b is None:
        _fail(f"{test_name}: missing logical address netnames")
    b_side = None
    for side in ("A1", "B1"):
        if connections.get(side + "ADDR") == addr_b:
            if b_side is not None:
                _fail(f"{test_name}: addr_b matches both physical ports")
            b_side = side
    if b_side is None:
        _fail(f"{test_name}: logical addr_b matches no physical address port")
    a_side = "B1" if b_side == "A1" else "A1"
    if connections.get(a_side + "ADDR") != addr_a:
        _fail(f"{test_name}: logical A/B address ports are not a full swap")
    if connections.get(b_side + "ADDR") == addr_a:
        _fail(f"{test_name}: logical A and B share one physical address port")

    # Data buses may be padded (byte modes keep constants in upper lane bits),
    # so check containment and disjointness rather than exact whole-bus equality.
    if require_data:
        if _net(design, "data_a") is None or _net(design, "data_b") is None:
            _fail(f"{test_name}: missing logical data netnames")
    _require_logical_vector(design, connections, a_side, "data_a", "DATA", subset=True)
    _require_logical_vector(design, connections, b_side, "data_b", "DATA", subset=True)

    q_a = _require_logical_vector(design, connections, a_side, "q_a", "Q", subset=True)
    q_b = _require_logical_vector(design, connections, b_side, "q_b", "Q", subset=True)
    if require_q and (q_a is None or q_b is None):
        _fail(f"{test_name}: missing logical q_a/q_b netnames")
    if q_a is not None and q_b is not None:
        if set(q_a) == set(q_b):
            _fail(f"{test_name}: logical q_a and q_b use the same result bits")
        if set(q_a) & set(q_b):
            _fail(f"{test_name}: logical q_a/q_b result nets overlap")

    clock_b = _net(design, "clock_b")
    if clock_b is None:
        _fail(f"{test_name}: missing logical clock_b netname")
    b_clock_pin = "CLK1" if b_side == "A1" else "CLK2"
    a_clock_pin = "CLK2" if b_side == "A1" else "CLK1"
    if connections.get(b_clock_pin) != clock_b:
        _fail(f"{test_name}: logical clock_b is not on physical {b_clock_pin} "
              f"for physical {b_side}")
    if same_clock:
        if connections.get(a_clock_pin) != clock_b:
            _fail(f"{test_name}: SAME_CLOCK logical clocks are not the same net")
    else:
        # The A domain must trace back to the actual 50 MHz input, not
        # merely a named net distinct from clock_b.
        top = _top(design)
        pad = top["ports"]["FPGA_CLK1_50"]["bits"]
        def through(kind, src, dst, signal):
            matches = [c["connections"][dst] for c in top["cells"].values()
                       if c["type"] == kind and c["connections"][src] == signal]
            if len(matches) != 1:
                _fail(f"{test_name}: expected a unique {kind} on the input clock")
            return matches[0]
        ib = through("MISTRAL_IB", "PAD", "O", pad)
        if connections.get(a_clock_pin) != through("MISTRAL_CLKBUF", "A", "Q", ib):
            _fail(f"{test_name}: logical A clock does not come from the 50 MHz buffer")
        if connections.get(b_clock_pin) == connections.get(a_clock_pin):
            _fail(f"{test_name}: both physical clock pins use the same net")

    # If enables or byte masks are directly tied to HPS GP bits (inferred or
    # raw), bind those physical pins to the same logical A/B assignment too.
    cells = _top(design).get("cells", {})
    hps = [c for c in cells.values()
           if c.get("type") == "cyclonev_hps_interface_mpu_general_purpose"]
    if len(hps) == 1:
        gp = hps[0].get("connections", {}).get("gp_out", [])
        if len(gp) >= 32:
            for side, bit, label in ((a_side, 28, "A"), (b_side, 29, "B")):
                got = connections.get(side + "EN")
                if got and all(isinstance(b, int) for b in got):
                    if got != [gp[bit]]:
                        _fail(f"{test_name}: logical {label} enable is on wrong physical port")
            if raw:
                for side, bits_gp, label in (
                    (a_side, (10, 11), "A"),
                    (b_side, (12, 13), "B"),
                ):
                    got = connections.get(side + "BE")
                    if got and all(isinstance(b, int) for b in got):
                        if got != [gp[bits_gp[0]], gp[bits_gp[1]]]:
                            _fail(f"{test_name}: logical {label} byte masks are on wrong physical port")

    a_clock_bits = connections.get(a_clock_pin, [])
    b_clock_bits = connections.get(b_clock_pin, [])
    a_clock_names = set(_aliases_for_bits(design, a_clock_bits))
    b_clock_names = set(_aliases_for_bits(design, b_clock_bits))
    if not same_clock:
        if "clock_b" not in b_clock_names:
            b_clock_names.add("clock_b")
        if a_clock_names & b_clock_names:
            _fail(f"{test_name}: logical A/B clock name sets overlap")
        # The A clock must have at least one named net in timing reports.
        if not a_clock_names:
            _fail(f"{test_name}: logical A clock has no netname")
    return {
        "cell": cell_name,
        "a_side": a_side,
        "b_side": b_side,
        "a_clock_pin": a_clock_pin,
        "b_clock_pin": b_clock_pin,
        "a_clock_bits": list(a_clock_bits),
        "b_clock_bits": list(b_clock_bits),
        "a_clock_names": a_clock_names,
        "b_clock_names": b_clock_names,
        "same_clock": bool(same_clock),
    }


def _domain(path, key):
    text = path.get(key) or ""
    if text.startswith("posedge "):
        return "posedge", text[len("posedge "):]
    if text.startswith("negedge "):
        return "negedge", text[len("negedge "):]
    return None, text


def _is_clock(path, key, names):
    edge, name = _domain(path, key)
    return edge == "posedge" and name in names


def _arcs(path):
    return path.get("path", [])


def _has_from_arc(path, cell_name, prefix, types):
    return any(arc.get("type") in types
               and arc.get("from", {}).get("cell") == cell_name
               and str(arc.get("from", {}).get("port", "")).startswith(prefix)
               for arc in _arcs(path))


def _has_to_arc(path, cell_name, prefix, types):
    return any(arc.get("type") in types
               and arc.get("to", {}).get("cell") == cell_name
               and str(arc.get("to", {}).get("port", "")).startswith(prefix)
               for arc in _arcs(path))


def validate_tdp_timing(report, mapping, *, require_a):
    """Bind original TDP timing expectations to the derived physical ports."""
    if mapping["same_clock"]:
        return
    cell_name = mapping["cell"]
    a_side = mapping["a_side"]
    b_side = mapping["b_side"]
    a_names = mapping["a_clock_names"]
    b_names = mapping["b_clock_names"]
    paths = report.get("critical_paths", [])
    if require_a:
        if not any(path.get("max_delay") == 20
                   and _is_clock(path, "from", a_names)
                   and _is_clock(path, "to", a_names)
                   and _has_from_arc(path, cell_name, a_side, ("clk-to-q", "setup"))
                   for path in paths):
            _fail("missing A-port register timing")
    if not any(path.get("max_delay") == 40
               and _is_clock(path, "from", b_names)
               and _is_clock(path, "to", a_names)
               and _has_from_arc(path, cell_name, b_side + "Q[", ("clk-to-q",))
               for path in paths):
        _fail("missing B-port output clock timing")
    if not any(path.get("max_delay") == 20
               and _is_clock(path, "from", a_names)
               and _is_clock(path, "to", b_names)
               and _has_to_arc(path, cell_name, b_side, ("setup",))
               for path in paths):
        _fail("missing B-port input clock timing")


def _expect_reject(label, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except AssertionError:
        return
    except Exception as exc:  # defensive: wrong exception type is still a bug
        _fail(f"negative control {label} raised unexpected {type(exc).__name__}: {exc}")
    _fail(f"negative control {label} was accepted")


def run_negative_controls(design, mapping, report, *, require_a, raw=False):
    """Prove the compatibility checks reject wrong clocks/swaps/paths/periods."""
    test_name = "negative-control"
    labels = []
    # 1. Wrong clock in synth.json: logical B clock moved to logical A's pin.
    bad = copy.deepcopy(design)
    bad_cell = bad["modules"]["top"]["cells"][mapping["cell"]]
    if mapping["same_clock"]:
        bad_cell["connections"][mapping["b_clock_pin"]] = ["0"]
    else:
        bad_cell["connections"][mapping["b_clock_pin"]] = list(mapping["a_clock_bits"])
    _expect_reject("wrong clock", verify_tdp_mapping, bad, test_name=test_name,
                   same_clock=mapping["same_clock"], require_q=False,
                   require_data=True, raw=raw)
    labels.append("wrong clock")

    # 2. Partial swap in synth.json: data side disagrees with address side.
    bad = copy.deepcopy(design)
    bad_cell = bad["modules"]["top"]["cells"][mapping["cell"]]
    data_a = _net(bad, "data_a")
    data_b = _net(bad, "data_b")
    swapped = False
    if data_a is not None and data_b is not None and set(data_a) != set(data_b):
        bad_cell["connections"][mapping["b_side"] + "DATA"] = list(data_a)
        swapped = True
    if not swapped:
        q_b = _net(bad, "q_b")
        if q_b is not None:
            bad_cell["connections"][mapping["b_side"] + "Q"] = list(q_b)[::-1]
            swapped = True
    if not swapped:
        bad_cell["connections"][mapping["b_side"] + "ADDR"] = list(_net(bad, "addr_a"))
    _expect_reject("partial swap", verify_tdp_mapping, bad, test_name=test_name,
                   same_clock=mapping["same_clock"], require_q=False,
                   require_data=True, raw=raw)
    labels.append("partial swap")

    bad = copy.deepcopy(design)
    pins = bad["modules"]["top"]["cells"][mapping["cell"]]["connections"]
    data = pins[mapping["a_side"] + "DATA"]
    i = next(i for i, bit in enumerate(data) if isinstance(bit, int) and bit != data[0])
    data[0], data[i] = data[i], data[0]
    _expect_reject("lane swap", verify_tdp_mapping, bad, test_name=test_name,
                   same_clock=mapping["same_clock"], raw=raw)
    labels.append("lane swap")

    pins[mapping["a_side"] + "DATA"] = list(
        _top(design)["cells"][mapping["cell"]]["connections"][mapping["a_side"] + "DATA"])
    pins[mapping["a_clock_pin"]] = _net(bad, "data_a")[:1]
    _expect_reject("unrelated A clock", verify_tdp_mapping, bad, test_name=test_name,
                   same_clock=mapping["same_clock"], raw=raw)
    labels.append("unrelated A clock")

    if not mapping["same_clock"] and report:
        cell_name = mapping["cell"]
        b_side = mapping["b_side"]
        a_side = mapping["a_side"]
        paths = report.get("critical_paths", [])
        b_out = next((i for i, path in enumerate(paths)
                      if path.get("max_delay") == 40
                      and _is_clock(path, "from", mapping["b_clock_names"])
                      and _has_from_arc(path, cell_name, b_side + "Q[", ("clk-to-q",))), None)
        if b_out is not None:
            b_out_indices = [i for i, path in enumerate(paths)
                             if path.get("max_delay") == 40
                             and _is_clock(path, "from", mapping["b_clock_names"])
                             and _has_from_arc(path, cell_name, b_side + "Q[", ("clk-to-q",))]
            # 3a. Wrong path: bind arc to the opposite physical port.
            bad_report = copy.deepcopy(report)
            for idx in b_out_indices:
                for arc in bad_report["critical_paths"][idx]["path"]:
                    if (arc.get("type") == "clk-to-q"
                            and arc.get("from", {}).get("cell") == cell_name
                            and str(arc.get("from", {}).get("port", "")).startswith(b_side + "Q[")):
                        arc["from"]["port"] = a_side + "Q" + arc["from"]["port"][len(b_side + "Q"):]
            _expect_reject("wrong path", validate_tdp_timing, bad_report, mapping,
                           require_a=require_a)
            labels.append("wrong path")
            # 3b. Wrong period: 40 ns B-output path changed to 20 ns.
            bad_report = copy.deepcopy(report)
            for idx in b_out_indices:
                bad_report["critical_paths"][idx]["max_delay"] = 20
            _expect_reject("wrong period", validate_tdp_timing, bad_report, mapping,
                           require_a=require_a)
            labels.append("wrong period")
            # 3c. Wrong clock name on the B-output path.
            bad_report = copy.deepcopy(report)
            a_name = sorted(mapping["a_clock_names"])[0]
            for idx in b_out_indices:
                bad_report["critical_paths"][idx]["from"] = "posedge " + a_name
            _expect_reject("wrong timing clock", validate_tdp_timing, bad_report, mapping,
                           require_a=require_a)
            labels.append("wrong timing clock")
        # 3d. Wrong clock on the B-input path.
        b_in = next((i for i, path in enumerate(paths)
                     if path.get("max_delay") == 20
                     and _is_clock(path, "to", mapping["b_clock_names"])
                     and _has_to_arc(path, cell_name, b_side, ("setup",))), None)
        if b_in is not None:
            bad_report = copy.deepcopy(report)
            bad_report["critical_paths"][b_in]["to"] = "posedge " + sorted(mapping["a_clock_names"])[0]
            _expect_reject("wrong input clock", validate_tdp_timing, bad_report, mapping,
                           require_a=require_a)
            labels.append("wrong input clock")
    return ", ".join(labels) + " rejected"
