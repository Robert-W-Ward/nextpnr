# Cyclone V M10K true dual port

`MISTRAL_M10K_TDP` uses one `MISTRAL_M10K` BEL. The supported JSON parameters
are `CFG_ABITS=10`, `CFG_DBITS=10`, and a 10240-bit `INIT` (word 0 at the
LSB, ten bits per word including padding). For an 8-bit payload, pad the
two high bits of **each** word and data input and ignore `Q[9:8]`.

`CLK1` clocks `A1ADDR`, `A1DATA`, `A1WE`, `A1EN` and `A1Q`; `CLK2` clocks
the corresponding B ports. Each rising edge with EN high reads the addressed
word or, if WE is high, writes and returns the new word. Tie EN to 1 for
continuous operation. Inputs are registered; there is no extra output stage.
The design must exclude same-row mixed-port accesses involving a write,
including held addresses. The only accepted explicit `CFG_RDW_MODE_A` and
`CFG_RDW_MODE_B` strings are `NEW_DATA_NO_NBE_READ`; `CFG_RDW_MODE_MIXED`
must be `DONT_CARE`. These three parameters are optional.

The Yosys primitive's unused byte-enable and clear pins (`A1BE`, `B1BE`,
`ACLR0`, `ACLR1`) may be present only when proven tied to constant zero; the
packer disconnects them. Active, nonconstant, or unknown pins and byte-mask
parameters are rejected.

The equal-width wiring, clock selectors and write-through configuration
follow [DeanoC/nextpnr 219c260e](https://github.com/DeanoC/nextpnr/tree/219c260ed3e98e5788cb31e943822915bfe0496f/mistral/tests/m10k).
When both enables are tied high, bypass them as in a Quartus 25.1 e50f
fit of two inferred 1024x8 banks: no ENABLE routes, default TOP_CE0_SEL
and TOP/BOT core and input clock enable selectors, both CLKIN routes live.

From the nextpnr root with a Mistral/e50f build:

```sh
python3 himbaechel/uarch/mistral/tests/m10k_tdp.py \
  --yosys /path/to/yosys --nextpnr /path/to/nextpnr-himbaechel \
  --mistral-cv /path/to/mistral-cv --output /path/to/results
```

This host-only fixture uses a primitive declaration so it can run without
TDP inference. It exercises two banks with constant enables and zero INIT,
then dynamic enables and distinct nonzero INIT patterns. The test compiles
the `.bt` to RBF, checks decoded settings, contents and per-bit connectivity
against the placed design, checks timing domains and rejects invalid JSON
contracts. The QSF is a routing fixture only. Timing uses existing backend
estimates; this test does not establish silicon behavior.
