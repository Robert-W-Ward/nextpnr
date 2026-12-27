# Direct integer PLL (e50f, DE0-CV)

Build the Mistral uarch and **regenerate the e50f chipdb**. With `yosys`
(`synth_intel_alm`) and `mistral-cv` on PATH, run from the source root:

```sh
python3 himbaechel/uarch/mistral/tests/pll/check.py /path/to/results \
    --nextpnr /path/to/build/nextpnr-himbaechel \
    --chipdb /path/to/build/share/himbaechel/mistral/chipdb-e50f.bin
```

The test synthesizes two /16 counters, a reset generator and reference-clock
sampling registers. It places and routes with seed 1, compiles the text
configuration to RBF, decodes that image and checks all non-default FPLL
settings, mux selections, clock paths to the placed LABs, LOCK, reset,
and timing constraints. It also checks rejected requests at pack time.
This is an offline regression; the short reset sequence is a routing load,
not a lock-time test.

| Case | MHz | M/N | C3/C0 | BW/CP | M low/phase preset | Reset |
| --- | --- | --- | --- | --- | --- | --- |
| P100 | 100, 75 | 12/2 | 3/4 | 7/1 | 1/0 | FF |
| P080 | 80, 64 | 32/5 | 4/5 | 6/2 | 4/2 | FF |
| TIED | 65, 25 | 13/2 | 5/13 | 7/2 | 1/0 | zero LUT |

The first two field sets and physical paths come from DE0-CV Quartus
25.1std Lite Direct fits (project-reverse-cyclone `docs/findings/pll-probe.md`,
`lab/pll_probe.py`, runs `3378265174694d7e` and `dc617dd9a09eba45`).
TIED exercises odd M and a routed constant. Only the first two have those
Quartus oracles. No hardware result is implied for nextpnr images.

## Supported input

See `top.v` and `top.qsf`. Use a single Yosys `altera_pll` with explicit
`operation_mode("direct")` and `number_of_clocks(2)`, General type/subtype,
integer feedback, duty 50 and `"0 ps"` phase. Frequencies use `"N MHz"` or
`"N.0 MHz"`. Only `5CEBA4F23C7`, 50 MHz on `PIN_M9`, and two whole-MHz
outputs in 1..100 admitting an exact supported solution at a post-divider
VCO of 300 to below 600 MHz are accepted. The PLL needs an active-high
fabric reset or a low tie. `locked` is optional. Each output must drive one
unconditional `MISTRAL_CLKBUF` feeding clock inputs recognized by the
packed cells' timing models.
Keep `synth_intel_alm` clock buffer insertion enabled. No external feedback,
other IP parameters, output pin forwarding, gating or dynamic reconfiguration.

The database models the M9 dedicated tap at X22Y0, FPLL X0Y0 and two fixed
paths C3/PLLIN7/GCLK2 and C0/PLLIN4/GCLK1 at CMUXHG X0Y22. Other fabric
loads on the reference still use the ordinary clock network. Clock periods
are constrained, but PLL insertion delay, jitter, phase relationships,
recovery/removal and analog behavior are not modeled.

The solver, clock handling and configuration adapt
[DeanoC/nextpnr 219c260e](https://github.com/DeanoC/nextpnr/tree/219c260ed3e98e5788cb31e943822915bfe0496f/mistral)
(`pll_solver.h`, `pll_cell.h`, `pack.cc`, `delay.cc`, `bitstream.cc`).
The site coordinates, selector values and auxiliary bandgap location are
specific to this die and the measured placements.
