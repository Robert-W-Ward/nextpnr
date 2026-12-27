// SPDX-License-Identifier: ISC
#ifndef MISTRAL_PLL_H
#define MISTRAL_PLL_H

#include "nextpnr.h"

NEXTPNR_NAMESPACE_BEGIN
namespace mistral {

struct DirectPll
{
    static constexpr int counter[2] = {3, 0};
    static constexpr int lane[2] = {2, 1};
    int m, n, bw, cp, phase;
    int div[2];
};

DirectPll solve_pll(Context *ctx, const CellInfo *ci);
void pack_plls(Context *ctx, NetInfo *gnd_net);

} // namespace mistral
NEXTPNR_NAMESPACE_END

#endif
