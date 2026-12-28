"""Trace an e50f LAB/MLAB register clock back through decompiled BT routing.

Usage:
    trace(text, tile, half, alm) -> dict

`text` is an uncompressed Mistral-decompiled BT configuration string.  `tile`
is an interior LAB or MLAB name such as ``LAB.021.020`` or ``MLAB.023.020``.
`half` is the physical register-half selector ``"T"`` or ``"B"`` (not a data
half), and `alm` is an integer ``0..9``.  The result has exactly the keys
``line`` (0, 1, or 2), ``source`` (``"CLKA"`` or ``"CLKB"``), ``port`` (the
complete selected tile input, including ``:DATAIN`` for fabric clocks), and
``root`` (the first uphill node with no driver).

The trace follows the documented e50f clock muxes:
  * ``{half}CLK_SEL.alm`` selects physical line CLK0/1/2;
  * ``CLK<line>_SEL`` selects intermediate CLKA (default) or CLKB;
  * CLKA_SEL/CLKB_SEL default to dedicated CLKIN.0/1, or use fabric
    DATAIN.0/1 when configured for LC01 LAB ``DIN0``/``DIN1`` or MLAB
    ``GIN2``/``GIN3``.

Inversion fields do not alter the selected source or root.  Missing or invalid
selectors, unsupported selector values, missing selected ports, conflicting
route drivers, and routing cycles raise ``ValueError``.  Malformed route or
setting records are rejected conservatively.  The function is pure Python,
uses no file/network/subprocess access, and never consults fixtures.

Assumptions and limitations:
  * The input is already decompressed and decompiled by Mistral; this module
    neither validates RBF checksums nor reads binary bitstreams.
  * BT records ``r source destination`` and ``s key value`` are parsed from
    the text; a trailing ``; comment`` is ignored.  Unknown BT record kinds
    such as ``m``, ``o`` and ``i`` are ignored.
  * The routing graph must have at most one driver per destination and be
    acyclic.  Tracing stops at the first node with no uphill route edge and
    deliberately does not cross cell boundaries or interpret BEL internals.
  * Only the default dedicated mode and the listed LC01 e50f LAB/MLAB fabric
    encodings are supported.  Other families, selector encodings, global
    clock muxing above the root and PLL internals are outside this trace.
    An incomplete upstream route may look like a root; compare the returned
    node with the expected driver before using it as evidence.

Licensing and credit:
  Released under the ISC license (SPDX-License-Identifier: ISC).
  Field names and clock-mux structure are credited to the open Mistral
  project (Olivier Galibert, BSD-3-Clause; DeanoC fork) and the nextpnr himbaechel
  Mistral backend (ISC); this file contains no vendor files or fixture data.

  Copyright (C) 2026 project-reverse-cyclone contributors.

  Permission to use, copy, modify, and/or distribute this software for any
  purpose with or without fee is hereby granted, provided that the above
  copyright notice and this permission notice appear in all copies.

  THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
  WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
  MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY
  SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
  WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
  ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR
  IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
"""


def _parse(text):
    """Parse routes and settings, rejecting malformed or conflicting data."""
    if not isinstance(text, str):
        raise ValueError("BT text must be a string")
    drivers = {}
    settings = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";", 1)[0]
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        if kind == "r":
            if len(parts) != 3:
                raise ValueError(f"malformed route record on line {lineno}")
            src, dst = parts[1], parts[2]
            if src == dst:
                raise ValueError(f"self-loop route at {src}")
            old = drivers.get(dst)
            if old is not None and old != src:
                raise ValueError(
                    f"ambiguous driver for {dst}: {old} and {src}")
            drivers[dst] = src
        elif kind == "s":
            if len(parts) < 3:
                raise ValueError(f"malformed setting record on line {lineno}")
            key = parts[1]
            value = " ".join(parts[2:])
            old = settings.get(key)
            if old is not None and old != value:
                raise ValueError(f"conflicting setting for {key}")
            settings[key] = value
    return drivers, settings


def _check_acyclic(drivers):
    """Reject any directed cycle in the uphill-driver graph."""
    state = {}
    for start in drivers:
        if state.get(start, 0):
            continue
        state[start] = 1
        path = [start]
        while path:
            node = path[-1]
            nxt = drivers.get(node)
            if nxt is None:
                state[node] = 2
                path.pop()
                continue
            mark = state.get(nxt, 0)
            if mark == 1:
                raise ValueError(f"routing cycle involving {nxt}")
            if mark == 2:
                state[node] = 2
                path.pop()
                continue
            state[nxt] = 1
            path.append(nxt)


def trace(text, tile, half, alm):
    """Return {'line', 'source', 'port', 'root'} for one physical selector."""
    if not isinstance(tile, str):
        raise ValueError("tile must be a string")
    parts = tile.split(".")
    if (len(parts) != 3 or parts[0] not in ("LAB", "MLAB")
            or not parts[1].isdigit() or not parts[2].isdigit()):
        raise ValueError(f"invalid tile name: {tile!r}")
    if half not in ("T", "B"):
        raise ValueError(f"invalid physical half: {half!r}")
    if type(alm) is not int or not 0 <= alm <= 9:
        raise ValueError(f"invalid ALM index: {alm!r}")

    drivers, settings = _parse(text)
    _check_acyclic(drivers)

    prefix = tile + ":"
    selector_key = f"{prefix}{half}CLK_SEL.{alm}"
    line_value = settings.get(selector_key)
    if line_value is None:
        raise ValueError(f"missing selector {selector_key}")
    if line_value not in ("CLK0", "CLK1", "CLK2"):
        raise ValueError(
            f"unsupported clock line {line_value!r} in {selector_key}")
    line = int(line_value[-1])

    source_key = f"{prefix}CLK{line}_SEL"
    source = settings.get(source_key, "CLKA")
    if source not in ("CLKA", "CLKB"):
        raise ValueError(
            f"unsupported source selection {source!r} in {source_key}")
    lane = 0 if source == "CLKA" else 1

    mlab = parts[0] == "MLAB"
    expected_fabric = {
        "CLKA_SEL": "GIN2" if mlab else "DIN0",
        "CLKB_SEL": "GIN3" if mlab else "DIN1",
    }
    for field, expected in expected_fabric.items():
        key = prefix + field
        value = settings.get(key)
        if value is not None and value != expected:
            raise ValueError(
                f"unsupported fabric selection {field}={value!r} for {tile}")

    selected_field = source + "_SEL"
    if prefix + selected_field in settings:
        port_name = f"DATAIN.{lane}"
    else:
        port_name = f"CLKIN.{lane}"
    port = prefix + port_name
    if port not in drivers:
        raise ValueError(f"missing route driver for selected port {port}")

    node = port
    while node in drivers:
        node = drivers[node]

    return {
        "line": line,
        "source": source,
        "port": port,
        "root": node,
    }
