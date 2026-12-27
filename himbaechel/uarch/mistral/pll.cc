/*
 *  nextpnr -- Next Generation Place and Route
 *
 *  Direct integer subset of DeanoC/nextpnr 219c260e mistral/pll_solver.h
 *  and pack.cc, adapted for e50f and checked against DE0-CV Quartus fits.
 *
 *  Permission to use, copy, modify, and/or distribute this software for any
 *  purpose with or without fee is hereby granted, provided that the above
 *  copyright notice and this permission notice appear in all copies.
 *
 *  THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
 *  WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
 *  MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
 *  ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
 *  WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
 *  ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
 *  OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
 */

#include "pll.h"
#include <charconv>
#include <numeric>
#include "log.h"
#include "mistral.h"

NEXTPNR_NAMESPACE_BEGIN
namespace mistral {

DirectPll solve_pll(Context *ctx, const CellInfo *ci)
{
    if (ctx->args.device != "5CEBA4F23C7")
        log_error("PLL '%s': only 5CEBA4F23C7 is supported.\n", ctx->nameOf(ci));

    // Accept only known settings. An omitted operation_mode would mean
    // internal feedback in the Yosys megafunction declaration.
    auto params = ci->params;
    auto expect = [&](const char *key, const char *value, bool required = false) {
        auto id = ctx->id(key);
        if (!params.count(id) && !required)
            return;
        if (!params.count(id) || params.at(id) != Property(std::string(value)))
            log_error("PLL '%s': expected %s = '%s'.\n", ctx->nameOf(ci), key, value);
        params.erase(id);
    };
    auto number = [&](const char *key, int value, bool required = false) {
        auto id = ctx->id(key);
        if (!params.count(id) && !required)
            return;
        if (!params.count(id) || !params.at(id).is_fully_def() || params.at(id).size() > 64 ||
            params.at(id).as_int64() != value)
            log_error("PLL '%s': expected %s = %d.\n", ctx->nameOf(ci), key, value);
        params.erase(id);
    };
    auto mhz = [&](const char *key) {
        auto id = ctx->id(key);
        if (params.count(id) && params.at(id).is_string) {
            const auto &text = params.at(id).as_string();
            int f;
            auto result = std::from_chars(text.data(), text.data() + text.size(), f);
            auto suffix = text.substr(result.ptr - text.data());
            if (result.ec == std::errc() && f >= 1 && f <= 100 && (suffix == " MHz" || suffix == ".0 MHz")) {
                params.erase(id);
                return f;
            }
        }
        log_error("PLL '%s': expected %s in whole MHz (1..100).\n", ctx->nameOf(ci), key);
    };
    expect("operation_mode", "direct", true);
    expect("pll_type", "General");
    expect("pll_subtype", "General");
    expect("fractional_vco_multiplier", "false");
    number("number_of_clocks", 2, true);
    number("duty_cycle0", 50);
    number("duty_cycle1", 50);
    expect("phase_shift0", "0 ps");
    expect("phase_shift1", "0 ps");
    if (mhz("reference_clock_frequency") != 50)
        log_error("PLL '%s': expected 50 MHz reference.\n", ctx->nameOf(ci));
    int a = mhz("output_clock_frequency0"), b = mhz("output_clock_frequency1");
    if (!params.empty())
        log_error("PLL '%s': unsupported parameter '%s'.\n", ctx->nameOf(ci), ctx->nameOf(params.begin()->first));

    // Reported VCO is after the /2 post-divider. Search exact multiples in
    // the low range; double odd N only if the new PFD stays above 5 MHz.
    int step = std::lcm(a, b);
    for (int vco = (299 / step + 1) * step; vco < 600; vco += step) {
        int g = std::gcd(vco, 50);
        int m = vco / g, n = 50 / g;
        if (n > 10 || (m % 2 && n >= 5) || vco > 512 * std::min(a, b))
            continue;
        bool doubled = n % 2 && n < 5;
        if (doubled) {
            m *= 2;
            n *= 2;
        }
        // Odd N: half a reference period in eighth-VCO steps. N itself
        // has no odd duty correction. BW table indexed by M x post-divider.
        int phase = n % 2 ? (8 * m + n) / (2 * n) : 0;
        for (auto [limit, bw] : {std::pair{32, 7}, {70, 6}, {124, 4}, {192, 3}, {256, 2}})
            if (2 * m <= limit)
                return {m, n, bw, doubled ? 1 : 2, phase, {vco / a, vco / b}};
    }
    log_error("PLL '%s': no exact supported low-VCO solution for %d/%d MHz.\n", ctx->nameOf(ci), a, b);
}

void pack_plls(Context *ctx, NetInfo *gnd_net)
{
    CellInfo *pll = nullptr;
    for (auto &entry : ctx->cells) {
        auto *ci = entry.second.get();
        if (ci->type == id_MISTRAL_PLLBUF || (ci->type == id_MISTRAL_CLKBUF && ci->getPort(id_PLLIN)))
            log_error("PLL '%s': reserved internal clock buffer.\n", ctx->nameOf(ci));
        if (ci->type == id_altera_pll) {
            if (pll)
                log_error("Only one e50f Direct PLL is supported.\n");
            pll = ci;
        }
    }
    if (!pll)
        return;
    auto sol = solve_pll(ctx, pll);
    int vco = 50 * sol.m / sol.n;
    IdString outputs[] = {ctx->id("outclk[0]"), ctx->id("outclk[1]")};
    for (auto &p : pll->ports) {
        if (!p.second.net)
            continue;
        if ((p.first.in(id_rst, id_refclk) && p.second.type == PORT_IN) ||
            (p.first.in(id_locked, outputs[0], outputs[1]) && p.second.type == PORT_OUT))
            continue;
        log_error("PLL '%s': unsupported port '%s'.\n", ctx->nameOf(pll), ctx->nameOf(p.first));
    }
    auto *rst = pll->getPort(id_rst);
    // A low tie is routed from the packer's zero LUT like any fabric
    // signal. Don't leave NRESET0 floating or guess its disconnected state.
    if (!rst || !rst->driver.cell || (rst->driver.cell->type == id_MISTRAL_CONST && rst != gnd_net))
        log_error("PLL '%s': rst must be driven by a signal or tied low.\n", ctx->nameOf(pll));

    auto constrain = [&](NetInfo *net, int mhz) {
        if (!net)
            log_error("PLL '%s': missing clock net.\n", ctx->nameOf(pll));
        auto period = ctx->getDelayFromNS(1000.0f / mhz);
        auto half = ctx->getDelayFromNS(500.0f / mhz);
        auto matches = [](DelayPair d, delay_t t) { return d.minDelay() == t && d.maxDelay() == t; };
        auto &cc = net->clkconstr;
        if (cc && !(matches(cc->period, period) && matches(cc->high, half) && matches(cc->low, half)))
            log_error("PLL '%s': conflicting clock constraint on '%s'.\n", ctx->nameOf(pll), ctx->nameOf(net));
        cc = std::make_unique<ClockConstraint>();
        cc->period = DelayPair(period);
        cc->high = cc->low = DelayPair(half);
    };

    // clkbufmap also promotes refclk if it clocks fabric registers. Keep
    // that branch, but take the PLL reference directly at the input pad.
    NetInfo *ref = pll->getPort(id_refclk);
    if (ref && ref->driver.cell && ref->driver.cell->type == id_MISTRAL_CLKBUF && ref->driver.port == id_Q) {
        constrain(ref, 50);
        ref = ref->driver.cell->getPort(id_A);
        pll->disconnectPort(id_refclk);
        if (ref)
            pll->connectPort(id_refclk, ref);
    }
    if (!ref || !ref->driver.cell || ref->driver.cell->type != id_MISTRAL_IB || ref->driver.port != id_O ||
        ref->driver.cell->bel != ctx->get_package_pin_bel(ctx->id("PIN_M9")))
        log_error("PLL '%s': refclk requires the dedicated PIN_M9 input.\n", ctx->nameOf(pll));
    constrain(ref, 50);
    constrain(ref->driver.cell->getPort(id_PAD), 50);

    auto bind = [&](CellInfo *ci, Loc loc) {
        BelId bel = ctx->getBelByLocation(loc);
        if (bel == BelId() || !ctx->isValidBelForCellType(ci->type, bel) || !ctx->checkBelAvail(bel) ||
            ci->bel != BelId() || ci->attrs.count(id_LOC) || ci->attrs.count(ctx->id("BEL")))
            log_error("PLL '%s': dedicated site unavailable for '%s'.\n", ctx->nameOf(pll), ctx->nameOf(ci));
        ctx->bindBel(bel, ci, STRENGTH_LOCKED);
    };
    bind(pll, Loc(0, 0, 7));
    for (int i = 0; i < 2; i++) {
        NetInfo *net = pll->getPort(outputs[i]);
        if (!net || net->users.entries() != 1 || net->users.begin()->cell->type != id_MISTRAL_CLKBUF ||
            net->users.begin()->port != id_A)
            log_error("PLL '%s': output %d must drive one MISTRAL_CLKBUF.\n", ctx->nameOf(pll), i);
        CellInfo *buf = net->users.begin()->cell;
        auto *clock = buf->getPort(id_Q);
        if (!clock || clock->users.empty())
            log_error("PLL '%s': output %d has no clock loads.\n", ctx->nameOf(pll), i);
        for (auto &sink : clock->users) {
            int count = 0;
            if (ctx->getPortTimingClass(sink.cell, sink.port, count) != TMG_CLOCK_INPUT)
                log_error("PLL '%s': non-clock load on output %d.\n", ctx->nameOf(pll), i);
        }
        constrain(net, vco / sol.div[i]);
        constrain(clock, vco / sol.div[i]);
        buf->renamePort(id_A, id_PLLIN);
        if (sol.lane[i] == 1)
            buf->type = id_MISTRAL_PLLBUF;
        bind(buf, Loc(0, 22, sol.lane[i]));
    }
    log_info("PLL '%s': Direct 50 MHz -> VCO %d MHz, M=%d N=%d C3=%d C0=%d (GCLK2/1).\n", ctx->nameOf(pll), vco, sol.m,
             sol.n, sol.div[0], sol.div[1]);
}

} // namespace mistral
NEXTPNR_NAMESPACE_END
