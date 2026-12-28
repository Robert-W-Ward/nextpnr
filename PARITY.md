# P10.1 himba · parity, scope and provenance

This clone is the merged P10.1 Himbaechel/Mistral integration tip.

* Local/G9 base: `b916c3b8f6d12e0cb3505119a5e8369886724509` (`p10-local`,
  `p10-base`), including the G9 polarity/source tools and guarded FF4 work.
* Upstream incoming revision: `1d2a49346db65bf8dbf1214d7a60606c9fd3c002`
  (`p10-up`), containing the four upstream fixes `7f884339`, `b54de5b1`,
  `d37e985b` and `1d2a4934` on merge base `5042bfdc`.
* Review branches integrated from their pinned tags using
  `git diff p10-up <branch>` and `git apply --index`:
  `c7570de78542ce1396abcdf09b28f6df237fba23` (`p10-direct-pll`) and
  `727ca8e3c4ca0a8c1b3dccad6a535433d1169063` (`p10-m10k-tdp`).
  Tags are local lab labels. Integration assisted by DeepSeek 1214 and Astra.

## Upstream fix reconciliation

* `7f884339` (nontransparent M10K): kept `A/B_DATA_FLOW_THRU = 0` for normal
  SDP M10K. The TDP branch sets those fields only when an internal
  `MISTRAL_M10K` carries `CFG_TDP`.
* `b54de5b1` (M10K read enable): kept the `B1EN`/`BOT_R_SEL` configuration in
  the SDP path; the TDP branch retains the same check in its `!tdp` branch.
* `d37e985b` (single active ACLR): reconciled in `lab.cc`.
  `LabCtrlSetWorker` now accepts at most one distinct connected ACLR
  `ControlSig` per LAB (a second net or polarity is rejected), matching the
  upstream single-active-ACLR constraint. G9's open-clear parking is
  preserved: unconnected clear inputs do not consume the active ACLR slot
  and can still be parked on the other ACLR selector, retaining the CM08
  live-clear/open-neighbour behaviour. The upstream no-mixing wording was
  therefore narrowed only for unconnected clears.
* `1d2a4934` (Mistral pin): CMake defaults to upstream
  `665cb3c249458018d34f9edac6fdccd43fe797c4` while retaining the G9
  `CACHE STRING` override. The G9 practice build passes
  `-DMISTRAL_REVISION=f4d07ea0782be5f8fba4b2bdefeb296b331b9233` for
  `/home/dev/mistral`.

## Local G9 preservation and integration glue

G9 files (`tools/e50f_polarity.py`, `tools/e50f_source.py`,
`tools/MISTRAL-LICENSE`, `LAB-CONTROLS.md`), the `-o ff4` legality guards,
`mistral/ff4` JSON settings and paired clock/enable control handling are
preserved. The branch tests under `himbaechel/uarch/mistral/tests/` were
copied from their tagged revisions without edits and retain their DeanoC /
nextpnr `219c260e` attribution notices.

Small integration changes required by the combined tree:

* `lab.cc`: `buffered()` recognizes both `MISTRAL_CLKBUF` and the review
  branch's `MISTRAL_PLLBUF` as global clock sources so G9's clock-source
  handling classifies PLL lane 1 correctly.
* `mistral.cc`: HeAP's `ff_control_set_groups` now includes all four ALM FF
  z positions while the FF4 legality guard still rejects FF1/FF3 unless
  opted in. This fixes the default-placer `std::out_of_range (dict::at)`
  exposed by the new SDP/default-placer gates without changing `-placer sa`.
* `constids.inc`: new TDP ids are appended after the existing ids so the
  pre-existing id ordering is retained.
* `mistral.cc`: the fixed M9-to-FPLL reference tap PIP (`PLLREF`) is not
  exposed to ordinary routing searches when the design has no `altera_pll`
  cell; the dedicated global router keeps it for PLL designs. Without this
  gating, the extra PIP on the shared M9 node changes router1 RNG/tie-breaking
  for the frozen G9 C08 replay.

All source attribution, ISC/BSD notices and existing licenses are retained.
This is software parity work only; no board interaction or new silicon claim
was performed.

## Verification (cyclone-lab, -j4)

Built out of tree in `build/p10/work/himba` with the G9 flags
(`-DARCH=himbaechel -DHIMBAECHEL_UARCH=mistral -DHIMBAECHEL_MISTRAL_DEVICES=e50f
-DMISTRAL_ROOT=/home/dev/mistral
-DMISTRAL_REVISION=f4d07ea0782be5f8fba4b2bdefeb296b331b9233
-DUSE_IPO=OFF -DBUILD_GUI=OFF`) and installed to
`build/p10/work/himba/install`.

* `python3 -B -m campaign.p10.check himba`:
  `{"paths":192,"negative_fits":6,"regression":"C08","tdp":true,"pll":true}`.
* `python3 -B -m campaign.p10.sdp --build build/p10/work/himba
  --tools build/toolchain --seed 4562507489693427016`: both `sa` and
  `default` placers, gated and ungated, matched 10240 INIT bits and all four
  selectors.
