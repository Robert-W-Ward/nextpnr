# Cyclone V e50f LAB control port

This AI-assisted port is maintained on Robert-W-Ward's fork. It was
developed against nextpnr `5042bfdca21f452aa1dae3df3689ffdd09639081`.
The port adapts Deano Calver's [mixed-reset handling][reset] and
[clock/enable pairing][pair] ([follow-up][followup]), with the local
LAB/MLAB dual-clock work. The conservative upstream
[ACLR restriction][upstream] was reviewed as a baseline; this port
allows a live clear and an unused clear to coexist.

Build with [Mistral `f4d07ea`][mistral], passing its checkout path as
`-DMISTRAL_ROOT` and that full commit hash as `-DMISTRAL_REVISION`.
Rebuild nextpnr and the e50f chip database together.

The tested scope was FF0/FF2 on two LAB/MLAB placements on a DE0-CV.
Six SRAM loads produced 5,582 matching probe readings. The hardware
images used locally regenerated control settings on Quartus reference
routing and JTAG logic; independently routed open images were verified
offline.

## Opt-in FF4 (secondary ALM registers)

`-o ff4` (or `-o ff4=1`) enables FF1/FF3 under the guarded model adapted
from Deano Calver's opt-in secondary-register work. The verified
clock+enable selectors group as `TCLK_SEL` for FF0+FF3 and `BCLK_SEL`
for FF1+FF2. The data path, `EF_SEL`, mirrored `PKREG`, `SCLR_DIS` and
`SLOAD_EN` remain per ALM half. Async-clear physical grouping
(`TCLR_SEL`/`BCLR_SEL`) is not asserted as proven. Without `-o ff4`,
FF1/FF3 are rejected by placement legality (their BEL type is
`MISTRAL_FF` so the optional model can use them); the default packing,
legality and C08 behavior are unchanged.

The guarded rules are conservative:

* Clock, polarity and enable must match within each verified physical
  group (FF0+FF3 and FF1+FF2).
* Any ALM containing a secondary register rejects every connected async
  clear, including a primary register's clear in the other group, to
  avoid relying on unverified reset inheritance. Carry/arithmetic and
  extended/LUT6 modes are also rejected with odd slots.
* Registers sharing an ALM half must share SCLR/SLOAD. A real sync load,
  any SDATA use, or a LUT output with fanout beyond that half's two
  registers is rejected for a full half.
* Secondary registers are limited to ordinary data and enable paths:
  connected async/sync clear, sync load or SDATA on FF1/FF3 is rejected.
  Ordinary four-register dense/slot windows on LAB and MLAB, including
  independent outer/inner enables, are the evaluated scope.
* Explicit paired BEL preservation in the packer is enabled only with
  `-o ff4`; the default packer behavior is unchanged. A JSON written
  with the option records `mistral/ff4`; loading or writing it without
  `-o ff4=1` is refused.

Rebuild the chip database together with the executable. G9.1 checked
192 placed register paths in offline open-flow images. Four pinless
Quartus reference images on a DE0-CV matched 4,564 measured 16-bit
words (LC06 and LC6X). This verifies the reference behavior, not a
hardware load of the open images. Secondary clear/load/feedback modes,
shared SDATA, arithmetic/extended-mode interactions, register
feedback and general multi-clock claims are out of scope. The option is
local fork evidence built from the pinned base, not an upstream default
or a family-wide claim.

## License

The port is distributed under nextpnr's ISC license. Existing copyright
and permission notices in the affected source files are retained.

```text
Copyright (C) 2018-2020 Claire Xenia Wolf <claire@yosyshq.com>
Copyright (C) 2018-2020 gatecat <gatecat@ds0.me>
Copyright (C) 2018-2020 Dan Gisselquist <dan@symbioticeda.com>
Copyright (C) 2018-2020 Serge Bazanski <q3k@q3k.org>
Copyright (C) 2018-2020 Miodrag Milanovic <micko@yosyshq.com>
Copyright (C) 2018-2020 Eddie Hung <eddieh@ece.ubc.ca>
Copyright (C) 2021 gatecat <gatecat@ds0.me>

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```

[reset]: https://github.com/DeanoC/nextpnr/commit/7eb7b2778b62074a93835fe682ee7a8208bf5b3b
[pair]: https://github.com/DeanoC/nextpnr/commit/3286e54ea432c9d1d634951135819fb369e5f1ad
[followup]: https://github.com/DeanoC/nextpnr/commit/6f899b75957be3f20d30569b203cb2ae85d0313e
[upstream]: https://github.com/YosysHQ/nextpnr/commit/d37e985b913f35bd32b3502db62d2649f86f7527
[mistral]: https://github.com/Robert-W-Ward/mistral/tree/f4d07ea0782be5f8fba4b2bdefeb296b331b9233
