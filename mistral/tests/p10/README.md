# P10.1 native offline RAM/DSP driver

Host-only driver for Mistral RAM and DSP tests. Never program the synthetic fixtures.

## Usage

From the repository root (or inside `cyclone-lab`):

```sh
python3 -B mistral/tests/p10/driver.py \
  --yosys /path/to/yosys \
  --nextpnr /path/to/nextpnr-mistral \
  --mistral-cv /path/to/mistral-cv \
  --output /path/to/results \
  --keep-going
```

`--list` prints the cases. `--named-only` runs the seven cases explicitly
named in `campaign/p10/rules.json`; `--case NAME` selects one or more cases.
The driver writes per-case logs, exit codes, tool/script/fixture SHA-256
provenance (`provenance.json`) and a machine-readable summary (`results.json`)
under the output directory. It exits non-zero if any selected case fails.

Use explicit executable paths for all three tools. TDP checks derive the
physical assignment from each synthesized netlist. Both 50 MHz and 25 MHz
paths must follow the logical port even when memory_libmap swaps the sides.

## Case mapping

Rules.json wording to original fork script:

| Driver case | Rules wording | Original script |
| --- | --- | --- |
| `initialized-m10k` | initialized M10K | `m10k/dual_clock.py` |
| `tdp` | TDP | `m10k/true_dual_port.py` |
| `byte-mask` | byte-mask | `m10k/true_dual_port_byte.py` |
| `mixed-width` | mixed-width | `m10k/mixed_width.py` |
| `collision` | collision | `m10k/collision.py` |
| `three-lane-9bit` | three-lane 9-bit | `mul9x9_multilane.py` |
| `wide-dsp` | wide DSP | `mul27x27.py` |

Additional original checks are available through the same driver:
`legacy-m10k`, `byte-enable`, `tdp-mixed-width`, `mixed-width-byte`,
`sdram-byte-mask`, `dsp-9x9` and `dsp-signedness`.

## Missing external inputs and synthetic substitution

The original scripts document dependencies on a `misteross` checkout
(`build/oss/060_dsp_mul/synth.json` and the DE10-Nano `pins.qsf`/`clocks.sdc`)
that are not present in this lab. The driver generates deterministic local
synthetic replacements in `<output>/fixtures/` using the provided `--yosys`:

* `synthetic-mul9.v/json` — one unsigned 8-bit multiply zero-extended into a
  signed 9-bit `MISTRAL_MUL9X9` (`A[8]=B[8]=0`), registered operands/result, one
  `cyclonev_hps_interface_mpu_general_purpose`, one `FPGA_CLK1_50` port. This
  explicitly selects signed mode for `060`; the multilane test switches to
  unsigned mode. This preserves the fixture properties the original `mul9x9.py` and
  `mul9x9_multilane.py` assert (including the lane DATA_INV masks).
* `synthetic-mul27.v/json` — one unsigned 27x27 `MISTRAL_MUL27X27` with the
  same clock/HPS/register shape. The pinned Yosys primitive has no
  arithmetic-control port, so the driver connects the primitive's
  `ACCUMULATE` input at the JSON boundary to a real shared fabric-driven net,
  as the original `mul27x27.py` expects for its no-`--controls` case.
* Both synthetic DSP JSON netlists rename the post-clock-buffer clock net to
  `product.FPGA_CLK1_50`, matching the net name in the original misteross
  fixtures that the unmodified DSP scripts use to index `report["fmax"]`.
* `test.qsf` — assigns only the board's real `FPGA_CLK1_50` pin `PIN_V11`
  (same minimal constraint used by `campaign/p10/cross.py`); no synthetic pad
  loads.
* `test.sdc` — a 50 MHz (`20.000 ns`) clock on `FPGA_CLK1_50`.

The original scripts still perform all route, timing, decompiled bitstream
configuration, oracle and diagnostic assertions themselves.

## Provenance and scope

* Based on DeanoC/nextpnr `219c260ed3e98e5788cb31e943822915bfe0496f`.
  The original TDP scripts passed with the Yosys revisions in the acceptance
  receipts: `67b53613c`, `0a413c9e2` and `9a89681d0`. The port-binding checks
  also reject partial swaps, incorrect clocks, paths and periods.
* No hardware acceptance is claimed. Host-only decoded configuration evidence
  does not transfer to silicon after image changes.
