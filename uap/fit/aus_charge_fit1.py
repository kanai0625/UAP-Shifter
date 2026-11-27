"""
AUS charge fit "fit1" (work18): pedestal SHAPE from a window without laser light, then SPE on the
pedestal-subtracted spectrum.

  0 pedestal window (no laser light, runners/aus_vthr_study.py --pedwin pre): core + wide Gaussians
       -> mu_core, sigma_core, mu_wide, sigma_wide        (passed in as pedshape)
  1 pedestal in the charge window: shape fixed to step 0, only N_ped and w_ped free,
       f_ped(q) = N_ped [ (1 - w_ped) G(mu_core, sigma_core) + w_ped G(mu_wide, sigma_wide) ]
       fitted from the range start to mu_core + PED_HI sigma_core (default 1: the side without light)
  2 SPE on  data - f_ped :
       f_spe(q) = N_spe [ (1 - w_spe) G(mu_spe, s_spe) + w_spe BS(q) ] + N_2pe G(mu_2pe, s_2pe)
       BS(q) = erf((q - mu_core)/sigma_core) - erf((q - mu_spe)/s_spe)
       mu_2pe = mu_core + 2 (mu_spe - mu_core),  s_2pe^2 = sigma_core^2 + 4 (s_spe - sigma_core)^2
       w_spe 0 .. W_MAX (0.999 = no constraint), N_2pe < N_spe
       chi2 with the variance of the DATA (max(n, 1)) per bin, whole range
       2a  SPE + 2PE (w_spe = 0) from the valley to the end    2b  + BS, whole range (3 start values)
  Reported chi2 / ndf: Poisson deviance of the full model (pedestal + SPE) on the whole range.
Gain (pedestal subtracted) = mu_spe - mu_core.  Occupancy = -ln(N_ped / (N_ped + N_spe + N_2pe)).
"""

import logging
from math import sqrt

import numpy as np

from uap.fit.aus_charge_p2bs import (Spectrum, bs_bin, chi2_ndf, gauss_bin, valley, COL)
from uap.fit.aus_charge_steps import spe_start

log = logging.getLogger("fit1")
E_CHARGE_PC = 1.602176634e-7
LAB = {"ped": "pedestal core (shape from ped window)", "ped_wide": "pedestal wide (shape from ped window)",
       "spe": "SPE Gaussian", "bs": "SPE BS part", "pe2": "2PE Gaussian"}


def ped_comp(sp, p):
    return {"ped": p["n0"] * (1 - p["wp"]) * gauss_bin(sp.edges, p["mu0"], p["s0"]),
            "ped_wide": p["n0"] * p["wp"] * gauss_bin(sp.edges, p["muw"], p["sw"])}


def spe_comp(sp, p):
    mu0, s0, mu1, s1 = p["mu0"], p["s0"], p["mu1"], p["s1"]
    m2, s2 = mu0 + 2.0 * (mu1 - mu0), max(np.sqrt(s0 ** 2 + 4.0 * (s1 - s0) ** 2), 1e-4)
    out = {"spe": p["n1"] * (1 - p["w1"]) * gauss_bin(sp.edges, mu1, s1),
           "pe2": p["f"] * p["n1"] * gauss_bin(sp.edges, m2, s2)}
    if p["w1"] > 0:
        out["bs"] = p["n1"] * p["w1"] * bs_bin(sp.edges, mu0, s0, mu1, s1)
    return out


def components(sp, p):
    return {**ped_comp(sp, p), **spe_comp(sp, p)}


def _minuit(fcn, start, free, limits):
    from iminuit import Minuit
    names = list(start)

    def f(*vals):
        return fcn(dict(zip(names, vals)))
    m = Minuit(f, *[start[k] for k in names], name=names)
    for k in names:
        if k in limits:
            m.limits[k] = limits[k]
        m.fixed[k] = k not in free
    return m, names


def fit_charge(data, xr=(-1.0, 6.0), bw=0.02, pedshape=None, ped_hi=1.0, spe_gap=3.0, w_max=0.999,
               spe_bin=0.05, **_):
    from iminuit import Minuit
    data = np.asarray(data, float)
    data = data[np.isfinite(data) & (data >= xr[0]) & (data <= xr[1])]
    sp = Spectrum(data, xr, bw)
    N = float(data.size)
    w_max = 0.999 if w_max is None else w_max
    res = {"n_events": int(N), "xr": xr, "bw": bw, "w_max": w_max, "steps": {}, "model": "fit1"}
    if pedshape is None:
        res["status"] = "no pedestal shape (pedestal window fit missing)"
        return res, sp
    if N < 100:
        res["status"] = "too few events"
        return res, sp
    p = dict(mu0=pedshape["mu_core"], s0=pedshape["sigma_core"], muw=pedshape["mu_wide"], sw=pedshape["sigma_wide"],
             wp=min(max(pedshape.get("w", 0.005), 1e-4), 0.5), n0=float(np.sum(np.abs(data - pedshape["mu_core"]) <
                                                                          5 * pedshape["sigma_core"])),
             mu1=pedshape["mu_core"] + 2.0, s1=0.5, n1=0.0, f=0.0, w1=0.0)
    res.update(pedwin_mu_core=p["mu0"], pedwin_sigma_core=p["s0"], pedwin_mu_wide=p["muw"], pedwin_sigma_wide=p["sw"],
               pedwin_w=pedshape.get("w", np.nan))

    # ---- 1 pedestal: N_ped, w_ped (shape fixed), range start .. mu_core + ped_hi sigma_core
    i0, i1 = sp.sub(xr[0], p["mu0"] + ped_hi * p["s0"])
    n = sp.counts[i0:i1]

    def nll1(q):
        mu = np.maximum(sum(ped_comp(sp, q).values())[i0:i1], 1e-300)
        return float(np.sum(mu - n * np.log(mu)))
    m, names = _minuit(nll1, p, ("n0", "wp"), dict(n0=(0, 5 * N), wp=(0.0, 0.5)))
    m.errordef = Minuit.LIKELIHOOD
    m.migrad(ncall=20000)
    try:
        m.hesse()
    except Exception:
        pass
    p = {k: float(m.values[k]) for k in names}
    e1 = {k: float(m.errors[k]) for k in names}
    c2, ndf = chi2_ndf(n, sum(ped_comp(sp, p).values())[i0:i1], 2)
    q1 = dict(valid=bool(m.valid), chi2=c2, ndf=ndf, range=(sp.edges[i0], sp.edges[i1]))
    res["steps"]["1_ped"] = dict(p=dict(p), err=e1, q=q1)
    log.info("[1 ped    ] shape fixed core %.4f/%.4f wide %.4f/%.4f -> N_ped=%.0f+-%.0f w_ped=%.5f+-%.5f "
             "(%.3f..%.3f pC, chi2/ndf %.0f/%d)", p["mu0"], p["s0"], p["muw"], p["sw"], p["n0"], e1["n0"], p["wp"],
             e1["wp"], q1["range"][0], q1["range"][1], c2, ndf)

    return spe_stage(sp, data, p, e1, q1, res, xr, spe_gap, spe_bin, w_max, N)


def spe_stage(sp, data, p, e1, q1, res, xr, spe_gap, spe_bin, w_max, N):
    """step 2 (shared by fit1 / fit2): SPE + BS + 2PE on data - pedestal, results"""
    from iminuit import Minuit
    # ---- 2 SPE on data - pedestal, chi2 with the data variance
    resid = sp.counts - sum(ped_comp(sp, p).values())
    var = np.maximum(sp.counts, 1.0)

    def chi2_spe(q, j0=0, j1=None):
        j1 = len(sp.counts) if j1 is None else j1
        if q["s1"] <= 0:
            return 1e300
        mu = sum(spe_comp(sp, q).values())
        return float(np.sum(((resid - mu) ** 2 / var)[j0:j1]))

    smin = p["mu0"] + spe_gap * p["s0"]
    seed, note = spe_start(data, smin, spe_bin, xr[1])
    if seed is None:
        res["status"] = "no SPE start: " + note
        return res, sp
    vlo = valley(sp, p["mu0"] + p["s0"], seed)
    p.update(mu1=seed, s1=max(0.4 * (seed - vlo), 0.1), n1=max(float(np.sum(resid[sp.x > vlo])), 1.0), f=0.02)
    j0, j1 = sp.sub(vlo, xr[1])
    m, names = _minuit(lambda q: chi2_spe(q, j0, j1), p, ("mu1", "s1", "n1", "f"),
                       dict(mu1=(max(vlo, smin), seed + 1.5), s1=(0.03, 3.0), n1=(0, 5 * N), f=(0.0, 0.999)))
    m.errordef = Minuit.LEAST_SQUARES
    m.migrad(ncall=20000)
    p = {k: float(m.values[k]) for k in names}
    res["steps"]["2a_spe"] = dict(p=dict(p), err={k: float(m.errors[k]) for k in names},
                                  q=dict(valid=bool(m.valid), chi2=float(m.fval), ndf=int(j1 - j0 - 4),
                                         range=(sp.edges[j0], sp.edges[j1])))
    log.info("[2a spe   ] start %.3f (%s), fit %.3f..%.3f: mu1=%.4f s1=%.4f N_spe=%.0f N_2pe=%.0f chi2 %.0f",
             seed, note, sp.edges[j0], sp.edges[j1], p["mu1"], p["s1"], p["n1"], p["f"] * p["n1"], m.fval)
    best = None
    lim = dict(mu1=(p["mu1"] - 0.5, p["mu1"] + 0.5), s1=(0.5 * p["s1"], 1.5 * p["s1"]), n1=(0, 5 * N),
               f=(0.0, 0.999), w1=(0.0, w_max))
    for w0 in sorted({min(w, 0.9 * w_max) for w in (0.02, 0.1, 0.3)}):
        mm, names = _minuit(chi2_spe, dict(p, w1=w0), ("mu1", "s1", "n1", "f", "w1"), lim)
        mm.errordef = Minuit.LEAST_SQUARES
        mm.migrad(ncall=20000)
        if mm.valid:
            try:
                mm.hesse()
            except Exception:
                pass
        if best is None or mm.fval < best.fval:
            best = mm
    p = {k: float(best.values[k]) for k in names}
    e2 = {k: float(best.errors[k]) for k in names}
    res["steps"]["2b_spe_bs"] = dict(p=dict(p), err=e2, q=dict(valid=bool(best.valid), chi2=float(best.fval),
                                                              ndf=int(len(sp.counts) - 5), range=xr))
    tot = sum(components(sp, p).values())
    c2, ndf = chi2_ndf(sp.counts, tot, 7)
    res["steps"]["final"] = dict(p=dict(p), err={**e1, **e2}, q=dict(valid=bool(best.valid), chi2=c2, ndf=ndf, range=xr))
    at = [k for k, v, mx in (("w_spe", p["w1"], w_max), ("w_ped", p["wp"], 0.5)) if v > 0.98 * mx]
    log.info("[2b spe+bs] mu1=%.4f+-%.4f s1=%.4f w_spe=%.4f+-%.4f N_spe=%.0f N_2pe=%.0f (chi2 resid %.0f/%d) | "
             "full model chi2/ndf %.0f/%d%s", p["mu1"], e2["mu1"], p["s1"], p["w1"], e2["w1"], p["n1"],
             p["f"] * p["n1"], best.fval, len(sp.counts) - 5, c2, ndf, ("  AT THE LIMIT: " + ",".join(at)) if at else "")

    step = p["mu1"] - p["mu0"]
    n2 = p["f"] * p["n1"]
    ntot = p["n0"] + p["n1"] + n2
    occ = -np.log(p["n0"] / ntot) if 0 < p["n0"] < ntot else np.nan
    res.update(status="ok" if best.valid else "fit not valid",
               ped_mean=p["mu0"], ped_sigma=p["s0"], pedw_mean=p["muw"], pedw_sigma=p["sw"],
               w_ped=p["wp"], w_ped_err=e1["wp"], ped_yield=p["n0"], ped_yield_err=e1["n0"],
               ped_core_yield=p["n0"] * (1 - p["wp"]), ped_wide_yield=p["n0"] * p["wp"],
               spe_mean=p["mu1"], spe_mean_err=e2["mu1"], spe_sigma=p["s1"], spe_sigma_err=e2["s1"],
               pe2_mean=p["mu0"] + 2 * step, pe2_sigma=float(np.sqrt(p["s0"] ** 2 + 4 * (p["s1"] - p["s0"]) ** 2)),
               spe_yield=p["n1"], spe_gauss_yield=p["n1"] * (1 - p["w1"]), bs_s0_yield=p["n1"] * p["w1"], pe2_yield=n2,
               w_spe=p["w1"], w_spe_err=e2["w1"], at_limit=",".join(at),
               pe2_over_spe=p["f"], pe2_over_spe_err=e2["f"],
               occupancy=occ, pe2_over_spe_poisson=occ / 2.0 if np.isfinite(occ) else np.nan,
               spe_charge_step=step, spe_charge_step_err=e2["mu1"],
               gain_pedestal_subtracted=step / E_CHARGE_PC, gain_pedestal_subtracted_err=e2["mu1"] / E_CHARGE_PC,
               resolution=p["s1"] / step * 100 if step > 0 else np.nan,
               chi2=c2, ndf=ndf, chi2_resid=float(best.fval), ped_chi2=q1["chi2"], ped_ndf=q1["ndf"],
               fit_valid=bool(best.valid))
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    i0, i1 = sp.sub(p["mu0"], p["mu1"])
    j = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["valley"] = float(sp.x[j])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[j]) if c[j] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
def _log_panel(ax, sp, comp, rng=None, title=""):
    n = sp.counts
    k = n > 0
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    for c, v in comp.items():
        ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
    ax.plot(sp.x, sum(comp.values()), color=COL["total"], lw=1.5, label="total")
    if rng:
        ax.axvspan(*rng, color="#cde2fb", alpha=0.3, lw=0)
    ax.set_yscale("log")
    ax.set_ylim(0.5, max(n.max(), 1) * 3)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.set_title(title, fontsize=10.5, loc="left")
    ax.legend(loc="lower left", fontsize=7, ncol=2)


def _resid_panel(ax, sp, p, lo=0.0):
    resid = sp.counts - sum(ped_comp(sp, p).values())
    k = sp.x >= lo
    ax.errorbar(sp.x[k], resid[k], yerr=np.sqrt(np.maximum(sp.counts[k], 1)), fmt=".", ms=2, lw=0.6,
                color="#0b0b0b", label="data - pedestal")
    comp = spe_comp(sp, p)
    for c, v in comp.items():
        ax.plot(sp.x[k], v[k], color=COL[c], lw=1.2, label=LAB[c])
    ax.plot(sp.x[k], sum(comp.values())[k], color=COL["total"], lw=1.5, label="SPE + BS + 2PE")
    ax.axhline(0, color="#898781", lw=0.8)
    top = max(np.max(sum(comp.values())[k]) * 1.5, 10)
    ax.set_ylim(-0.25 * top, top)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.legend(loc="upper right", fontsize=7.5)


def _pull_panel(ax, sp, p):
    mu = sum(components(sp, p).values())
    ok = mu > 0.5
    ax.errorbar(sp.x[ok], (sp.counts[ok] - mu[ok]) / np.sqrt(np.maximum(mu[ok], 1)), fmt=".", ms=2, color="#0b0b0b")
    ax.axhline(0, color="#c22a2a", ls=":", lw=1)
    ax.set_ylim(-6, 6)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.set_ylabel("(data - fit) / sqrt(fit)")


def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, 2, figsize=(13, 9))
    st = res["steps"]
    if "1_ped" in st:
        p = st["1_ped"]["p"]
        _log_panel(axs[0, 0], sp, ped_comp(sp, p), st["1_ped"]["q"]["range"],
                   "step 1: pedestal (shape from ped window), N_ped and w_ped")
        axs[0, 0].text(0.97, 0.95, "core {:.4f}/{:.4f}  wide {:.3f}/{:.3f} pC\nw_ped {:.5f}  N_ped {:.0f}".format(
            p["mu0"], p["s0"], p["muw"], p["sw"], p["wp"], p["n0"]), transform=axs[0, 0].transAxes, ha="right",
            va="top", fontsize=8.5)
    if "final" in st:
        p = st["final"]["p"]
        _resid_panel(axs[0, 1], sp, p)
        axs[0, 1].set_title("step 2: data - pedestal, SPE + BS + 2PE", fontsize=10.5, loc="left")
        axs[0, 1].text(0.03, 0.95, "mu_spe {:.3f}  sigma {:.3f} pC\nw_spe {:.4f}\nN_spe {:.0f}  N_2pe {:.0f}".format(
            p["mu1"], p["s1"], p["w1"], p["n1"], p["f"] * p["n1"]), transform=axs[0, 1].transAxes, va="top", fontsize=8.5)
        _log_panel(axs[1, 0], sp, components(sp, p), None, "full model")
        axs[1, 0].text(0.97, 0.95, "chi2/ndf {:.0f}/{}".format(res.get("chi2", np.nan), res.get("ndf", 0)),
                       transform=axs[1, 0].transAxes, ha="right", va="top", fontsize=9)
        _pull_panel(axs[1, 1], sp, p)
        axs[1, 1].set_title("full model residual", fontsize=10.5, loc="left")
    for ax in axs[1]:
        ax.set_xlabel("charge (pC)")
    fig.suptitle(title, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


def plot_final(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(8.5, 7.5), sharex=True, gridspec_kw=dict(height_ratios=(3, 1)))
    if "final" in res["steps"]:
        p = res["steps"]["final"]["p"]
        _log_panel(ax, sp, components(sp, p), None, title)
        ax.text(0.97, 0.95, "\n".join([
            "gain (ped. subtr.) = {:.3e}".format(res["gain_pedestal_subtracted"]),
            "SPE = {:.3f} +- {:.3f} pC, sigma {:.3f}".format(res["spe_mean"], res["spe_mean_err"], res["spe_sigma"]),
            "ped core {:.4f}/{:.4f}, wide {:.3f}/{:.3f} pC (ped window)".format(
                res["ped_mean"], res["ped_sigma"], res["pedw_mean"], res["pedw_sigma"]),
            "w_ped {:.5f}   w_spe {:.4f}".format(res["w_ped"], res["w_spe"]),
            "N_2pe/N_spe = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.5)
        _pull_panel(ar, sp, p)
    ax.set_ylabel("events / {:g} pC".format(sp.bw))
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
