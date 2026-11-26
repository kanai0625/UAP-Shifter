"""
AUS charge fit with EMG peaks (positive tails) and one limited backscatter (work11):

  f(q) = ped EMG(N0; mu0, s0, tau0) + SPE EMG(N1; mu1, s1, tau1) + 2PE EMG(N2; mu2, s2, tau2)
       + BS_s0 (SPE -> ped)  N_s0 * [erf((q - mu0)/s0) - erf((q - mu1)/s1)]
  EMG = Gaussian (mu, s) convolved with an exponential tail to POSITIVE charge (decay constant tau);
        mean = mu + tau, peak ~ mu.
  2PE:  mu2 = mu0 + 2 (mu1 - mu0),  s2^2 = s0^2 + 4 (s1 - s0)^2,  tau2 = max(2 tau1 - tau0, TAU_MIN)
        -> mean_2pe = mean_ped + 2 (mean_spe - mean_ped)
  constraints  N_s0 / N1 <= BS_MAX (0.1),  N1 > N2 (N2 = f N1, 0 <= f < 1)
  Every component is normalised inside the fit range; binned extended Poisson likelihood.

Steps
  1 pedestal   EMG fitted from the range start to mu_peak + PED_HI sigma (default 3)      -> mu0, s0, tau0, N0
  2 SPE + 2PE  pedestal fixed; SPE start = most populated bin above the pedestal; fitted from the end of
               the step-1 range to the end of the range (no BS)                         -> mu1, s1, tau1, N1, N2
  3 BS         + BS(SPE-ped) with N_s0 / N1 <= BS_MAX; yields and tails free, pedestal / SPE Gaussian
               parts bounded around step 1 / 2
Gain (pedestal subtracted) = mean_spe - mean_ped = (mu1 + tau1) - (mu0 + tau0)  [gain_mu: mu1 - mu0 only].
"""

import logging
from math import erf, sqrt

import numpy as np
from scipy.special import erf as verf
from scipy.stats import exponnorm

from uap.fit.aus_charge_steps import spe_start

log = logging.getLogger("emg")
TAU_MIN = 1e-3
E_CHARGE_PC = 1.602176634e-7


def shapes(p):
    mu0, s0, t0, mu1, s1, t1 = p["mu0"], p["s0"], p["tau0"], p["mu1"], p["s1"], p["tau1"]
    mu2 = mu0 + 2.0 * (mu1 - mu0)
    s2 = np.sqrt(s0 ** 2 + 4.0 * (s1 - s0) ** 2)
    return (mu0, s0, t0), (mu1, s1, t1), (mu2, max(s2, 1e-4), max(2.0 * t1 - t0, TAU_MIN))


def emg_bin(edges, m, s, t):
    """fraction of EMG(m, s, tau) per bin, normalised inside [edges[0], edges[-1]]"""
    c = exponnorm.cdf(edges, max(t, TAU_MIN) / s, loc=m, scale=s)
    acc = c[-1] - c[0]
    return np.diff(c) / acc if acc > 1e-12 else np.zeros(len(edges) - 1)


def emg_pdf(x, m, s, t):
    return exponnorm.pdf(x, max(t, TAU_MIN) / s, loc=m, scale=s)


def bs_bin(edges, ma, sa, mb, sb):
    """erf((q - ma)/sa) - erf((q - mb)/sb) per bin (clipped at 0), normalised inside the range"""
    x = 0.5 * (edges[1:] + edges[:-1])
    sh = np.maximum(verf((x - ma) / sa) - verf((x - mb) / sb), 0.0) * np.diff(edges)
    t = sh.sum()
    return sh / t if t > 0 else np.zeros_like(x)


class Spectrum:
    def __init__(self, data, xr, bw):
        self.xr, self.bw = xr, bw
        self.edges = np.arange(xr[0], xr[1] + 0.5 * bw, bw)
        self.counts = np.histogram(data, bins=self.edges)[0].astype(float)
        self.x = 0.5 * (self.edges[1:] + self.edges[:-1])

    def sub(self, lo, hi):
        i0 = max(0, int(np.searchsorted(self.edges, lo, side="right")) - 1)
        i1 = min(len(self.counts), int(np.searchsorted(self.edges, hi, side="left")))
        return i0, max(i1, i0 + 1)


def yields(p):
    n1 = p["n1"]
    return dict(ped=p["n0"], spe=n1, pe2=p["f"] * n1, bs_s0=p["r_s0"] * n1)


def components(sp, p, i0=0, i1=None):
    i1 = len(sp.counts) if i1 is None else i1
    g0, g1, g2 = shapes(p)
    y = yields(p)
    out = {"ped": y["ped"] * emg_bin(sp.edges, *g0)[i0:i1],
           "spe": y["spe"] * emg_bin(sp.edges, *g1)[i0:i1],
           "pe2": y["pe2"] * emg_bin(sp.edges, *g2)[i0:i1]}
    if y["bs_s0"] > 0:
        out["bs_s0"] = y["bs_s0"] * bs_bin(sp.edges, g0[0], g0[1], g1[0], g1[1])[i0:i1]
    return out


def chi2_ndf(n, mu, nfree):
    ok = mu > 0
    with np.errstate(divide="ignore", invalid="ignore"):
        c2 = float(np.sum(2.0 * (mu[ok] - n[ok] + np.where(n[ok] > 0, n[ok] * np.log(n[ok] / mu[ok]), 0.0))))
    return c2, int(ok.sum() - nfree)


def minuit_fit(sp, start, free, limits, i0=0, i1=None):
    from iminuit import Minuit
    i1 = len(sp.counts) if i1 is None else i1
    n = sp.counts[i0:i1]
    names = list(start)

    def f(*vals):
        p = dict(zip(names, vals))
        if p["s0"] <= 0 or p["s1"] <= 0:
            return 1e300
        mu = np.maximum(sum(components(sp, p, i0, i1).values()), 1e-300)
        return float(np.sum(mu - n * np.log(mu)))

    f.errordef = Minuit.LIKELIHOOD
    m = Minuit(f, *[start[k] for k in names], name=names)
    for k in names:
        if k in limits:
            m.limits[k] = limits[k]
        m.fixed[k] = k not in free
    m.migrad(ncall=30000)
    if m.valid:
        try:
            m.hesse()
        except Exception:
            pass
    p = {k: float(m.values[k]) for k in names}
    err = {k: (float(m.errors[k]) if k in free else 0.0) for k in names}
    c2, ndf = chi2_ndf(n, sum(components(sp, p, i0, i1).values()), len(free))
    return p, err, dict(valid=bool(m.valid), chi2=c2, ndf=ndf, range=(sp.edges[i0], sp.edges[i1]))


def valley(sp, lo, hi):
    i0, i1 = sp.sub(lo, hi)
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")[i0:i1]
    return float(sp.x[i0 + int(np.argmin(c))]) if c.size else lo


def fit_charge(data, xr=(-1.0, 6.0), bw=0.02, ped_hi=3.0, spe_gap=3.0, bs_max=0.1, bound=3.0,
               bound_frac=0.05, spe_bin=0.05, **_):
    data = np.asarray(data, float)
    data = data[np.isfinite(data) & (data >= xr[0]) & (data <= xr[1])]
    sp = Spectrum(data, xr, bw)
    N = float(data.size)
    res = {"n_events": int(N), "xr": xr, "bw": bw, "bs_max": bs_max, "steps": {}, "model": "emg"}
    if N < 100:
        res["status"] = "too few events"
        return res, sp

    # ---- 1 pedestal EMG, range start .. peak + ped_hi sigma
    pk = float(sp.x[int(np.argmax(sp.counts))])
    near = data[np.abs(data - pk) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - pk))) if near.size else 0.1, 1e-3)
    p = dict(mu0=pk, s0=sig, tau0=0.05 * sig + TAU_MIN, mu1=pk + 2.0, s1=0.5, tau1=0.1, n0=float(near.size), n1=0.0, f=0.0, r_s0=0.0)
    for _k in range(2):                                   # range follows the fitted sigma
        hi1 = p["mu0"] + ped_hi * p["s0"]
        i0, i1 = sp.sub(xr[0], hi1)
        p, e1, q1 = minuit_fit(sp, p, ("mu0", "s0", "tau0", "n0"),
                               dict(mu0=(pk - 2 * sig, pk + 2 * sig), s0=(0.2 * sig, 3 * sig), tau0=(TAU_MIN, 2.0),
                                    n0=(0, 5 * N)), i0, i1)
    res["steps"]["1_ped"] = dict(p=dict(p), err=e1, q=q1)
    log.info("[1 ped    ] mu0=%.4f+-%.4f s0=%.4f+-%.4f tau0=%.4f+-%.4f N0=%.0f  (%.3f..%.3f pC, chi2/ndf %.0f/%d)",
             p["mu0"], e1["mu0"], p["s0"], e1["s0"], p["tau0"], e1["tau0"], p["n0"], q1["range"][0], q1["range"][1],
             q1["chi2"], q1["ndf"])

    # ---- 2 SPE + 2PE (pedestal fixed), end of the step-1 range .. end
    smin = p["mu0"] + p["tau0"] + spe_gap * p["s0"]
    seed, note = spe_start(data, smin, spe_bin, xr[1])
    if seed is None:
        res["status"] = "no SPE start: " + note
        return res, sp
    lo2 = q1["range"][1]
    p.update(mu1=seed, s1=max(0.3 * (seed - p["mu0"]), 0.1), tau1=0.1, n1=max(float(np.sum(data > lo2)), 1.0), f=0.02)
    i0, i1 = sp.sub(lo2, xr[1])
    p, e2, q2 = minuit_fit(sp, p, ("mu1", "s1", "tau1", "n1", "f"),
                           dict(mu1=(max(lo2, smin) - 0.5, seed + 1.5), s1=(0.03, 3.0), tau1=(TAU_MIN, 3.0),
                                n1=(0, 5 * N), f=(0.0, 0.999)), i0, i1)
    res["steps"]["2_spe_2pe"] = dict(p=dict(p), err=e2, q=q2)
    res["spe_seed"], res["spe_seed_note"] = seed, note
    log.info("[2 spe+2pe] start %.3f (%s), fit %.3f..%.3f: mu1=%.4f s1=%.4f tau1=%.4f N1=%.0f N2=%.0f (chi2/ndf %.0f/%d)",
             seed, note, q2["range"][0], q2["range"][1], p["mu1"], p["s1"], p["tau1"], p["n1"], p["f"] * p["n1"],
             q2["chi2"], q2["ndf"])

    # ---- 3 + BS(SPE-ped), N_s0 / N1 <= bs_max, whole range
    s1p, s2p = res["steps"]["1_ped"], res["steps"]["2_spe_2pe"]

    def win(v, e, sg):
        h = max(bound * (e if np.isfinite(e) and e > 0 else 0.0), bound_frac * sg)
        return (v - h, v + h)
    lim = dict(mu0=win(s1p["p"]["mu0"], s1p["err"]["mu0"], s1p["p"]["s0"]),
               s0=(s1p["p"]["s0"] / (1 + bound_frac), s1p["p"]["s0"] * (1 + bound_frac)),
               tau0=(TAU_MIN, 2.0),
               mu1=win(s2p["p"]["mu1"], s2p["err"]["mu1"], s2p["p"]["s1"]),
               s1=(s2p["p"]["s1"] / (1 + 4 * bound_frac), s2p["p"]["s1"] * (1 + 4 * bound_frac)),
               tau1=(TAU_MIN, 3.0), n0=(0, 5 * N), n1=(0, 5 * N), f=(0.0, 0.999), r_s0=(0.0, bs_max))
    free = ("mu0", "s0", "tau0", "mu1", "s1", "tau1", "n0", "n1", "f", "r_s0")
    best = None
    for r0 in (0.2 * bs_max, 0.8 * bs_max):
        pr, er, qr = minuit_fit(sp, dict(p, r_s0=r0), free, lim)
        if best is None or qr["chi2"] < best[2]["chi2"]:
            best = (pr, er, qr)
    p, e3, q3 = best
    res["steps"]["3_bs"] = dict(p=dict(p), err=e3, q=q3)
    y = yields(p)
    at_lim = p["r_s0"] > 0.98 * bs_max
    log.info("[3 bs     ] tau0=%.4f mu1=%.4f s1=%.4f tau1=%.4f N0=%.0f N1=%.0f N2=%.0f N_s0/N1=%.3f%s chi2/ndf=%.1f/%d",
             p["tau0"], p["mu1"], p["s1"], p["tau1"], y["ped"], y["spe"], y["pe2"], p["r_s0"],
             "  AT THE LIMIT" if at_lim else "", q3["chi2"], q3["ndf"])

    # ---- results
    g0, g1, g2 = shapes(p)
    m0, m1 = p["mu0"] + p["tau0"], p["mu1"] + p["tau1"]
    step = m1 - m0
    step_err = sqrt(e3["mu1"] ** 2 + e3["tau1"] ** 2 + e3["mu0"] ** 2 + e3["tau0"] ** 2)
    ntot = sum(y.values())
    occ = -np.log(y["ped"] / ntot) if 0 < y["ped"] < ntot else np.nan
    res.update(status="ok" if q3["valid"] else "fit not valid",
               ped_mu=p["mu0"], ped_mu_err=e3["mu0"], ped_sigma=p["s0"], ped_sigma_err=e3["s0"],
               ped_tau=p["tau0"], ped_tau_err=e3["tau0"], ped_mean=m0,
               spe_mu=p["mu1"], spe_mu_err=e3["mu1"], spe_sigma=p["s1"], spe_sigma_err=e3["s1"],
               spe_tau=p["tau1"], spe_tau_err=e3["tau1"], spe_mean=m1, spe_mean_err=sqrt(e3["mu1"] ** 2 + e3["tau1"] ** 2),
               spe_rms=sqrt(p["s1"] ** 2 + p["tau1"] ** 2),
               pe2_mu=g2[0], pe2_sigma=g2[1], pe2_tau=g2[2], pe2_mean=g2[0] + g2[2],
               ped_yield=y["ped"], spe_yield=y["spe"], pe2_yield=y["pe2"], bs_s0_yield=y["bs_s0"],
               bs_s0_over_spe=p["r_s0"], bs_s0_over_spe_err=e3["r_s0"], bs_at_limit="r_s0" if at_lim else "",
               pe2_over_spe=p["f"], pe2_over_spe_err=e3["f"],
               occupancy=occ, pe2_over_spe_poisson=occ / 2.0 if np.isfinite(occ) else np.nan,
               spe_charge_step=step, spe_charge_step_err=step_err,
               gain_pedestal_subtracted=step / E_CHARGE_PC, gain_pedestal_subtracted_err=step_err / E_CHARGE_PC,
               gain_mu=(p["mu1"] - p["mu0"]) / E_CHARGE_PC,
               resolution=sqrt(p["s1"] ** 2 + p["tau1"] ** 2) / step * 100 if step > 0 else np.nan,
               chi2=q3["chi2"], ndf=q3["ndf"], fit_valid=q3["valid"])
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    i0, i1 = sp.sub(p["mu0"], p["mu1"])
    j = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["valley"] = float(sp.x[j])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[j]) if c[j] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
COL = {"ped": "#898781", "spe": "#2a78d6", "pe2": "#1baa6b", "bs_s0": "#e0731f", "total": "#c22a2a"}
LAB = {"ped": "pedestal (EMG)", "spe": "SPE (EMG)", "pe2": "2PE (EMG)", "bs_s0": "BS SPE-ped"}


def draw(ax, sp, st, key, text=True):
    n = sp.counts
    k = n > 0
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    ax.set_yscale("log")
    ax.set_ylim(0.5, max(n.max(), 1) * 3)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    if not st:
        return
    p = st["p"]
    comp = components(sp, p)
    if key == "1_ped":
        comp = {"ped": comp["ped"]}
    for c, v in comp.items():
        ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
    ax.plot(sp.x, sum(comp.values()), color=COL["total"], lw=1.5, label="total")
    lo, hi = st["q"]["range"]
    ax.axvspan(lo, hi, color="#cde2fb", alpha=0.3, lw=0)
    if text:
        y = yields(p)
        lines = ["ped: mu {:.4f} sigma {:.4f} tau {:.4f} pC".format(p["mu0"], p["s0"], p["tau0"])]
        if key != "1_ped":
            lines += ["SPE: mu {:.3f} sigma {:.3f} tau {:.3f} pC".format(p["mu1"], p["s1"], p["tau1"]),
                      "N_ped {:.0f}  N_spe {:.0f}  N_2pe {:.0f}".format(y["ped"], y["spe"], y["pe2"])]
        if key == "3_bs":
            lines.append("N_s0/N_spe {:.3f}".format(p["r_s0"]))
        lines.append("chi2/ndf = {:.0f}/{}".format(st["q"]["chi2"], st["q"]["ndf"]))
        ax.text(0.97, 0.95, "\n".join(lines), transform=ax.transAxes, ha="right", va="top", fontsize=8.5)
    ax.legend(loc="lower left", fontsize=7.5, ncol=2)


def residual(ax, sp, st):
    if not st:
        return
    mu = sum(components(sp, st["p"]).values())
    n = sp.counts
    ok = mu > 0.5
    ax.errorbar(sp.x[ok], (n[ok] - mu[ok]) / np.sqrt(np.maximum(mu[ok], 1)), fmt=".", ms=2, color="#0b0b0b")
    ax.axhline(0, color="#c22a2a", ls=":", lw=1)
    ax.set_ylim(-6, 6)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.set_ylabel("(data - fit) / sqrt(fit)")


def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, 2, figsize=(13, 9), sharex=True)
    lab = {"1_ped": "step 1: pedestal EMG", "2_spe_2pe": "step 2: SPE + 2PE EMG (pedestal fixed)",
           "3_bs": "step 3: + BS SPE-ped (N_s0/N_spe <= {:g})".format(res.get("bs_max", 0.1))}
    for ax, key in zip(axs.flat, lab):
        draw(ax, sp, res["steps"].get(key), key)
        ax.set_title(lab[key], fontsize=11, loc="left")
    residual(axs[1, 1], sp, res["steps"].get("3_bs"))
    axs[1, 1].set_title("step 3 residual", fontsize=11, loc="left")
    for ax in axs[1]:
        ax.set_xlabel("charge (pC)")
    axs[0, 0].set_ylabel("events / {:g} pC".format(sp.bw))
    axs[1, 0].set_ylabel("events / {:g} pC".format(sp.bw))
    fig.suptitle(title, fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


def plot_final(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(8.5, 7.5), sharex=True, gridspec_kw=dict(height_ratios=(3, 1)))
    draw(ax, sp, res["steps"].get("3_bs"), "3_bs", text=False)
    if res.get("status") in ("ok", "fit not valid"):
        ax.text(0.97, 0.95, "\n".join([
            "gain (ped. subtr.) = {:.3e}".format(res["gain_pedestal_subtracted"]),
            "SPE mean {:.3f} pC (mu {:.3f}, sigma {:.3f}, tau {:.3f})".format(
                res["spe_mean"], res["spe_mu"], res["spe_sigma"], res["spe_tau"]),
            "ped mean {:.4f} pC (mu {:.4f}, sigma {:.4f}, tau {:.4f})".format(
                res["ped_mean"], res["ped_mu"], res["ped_sigma"], res["ped_tau"]),
            "N_s0/N_spe {:.3f}{}".format(res["bs_s0_over_spe"], "  (at limit)" if res["bs_at_limit"] else ""),
            "N_2pe/N_spe = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.5)
    ax.set_ylabel("events / {:g} pC".format(sp.bw))
    ax.set_title(title, fontsize=10)
    residual(ar, sp, res["steps"].get("3_bs"))
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
