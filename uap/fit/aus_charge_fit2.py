"""
AUS charge fit "fit2" (work19): pedestal from the NEGATIVE charge region only, extrapolated to positive charge,
then SPE on the pedestal-subtracted spectrum (no pedestal window).

  1 pedestal: f_ped(q) = N_ped [ (1 - w_ped) G(mu_core, sigma_core) + w_ped G(mu_wide, sigma_wide) ]
       all 6 parameters fitted in [range start, NEG_HI] = [-1, 0] pC (no laser light gives negative charge),
       binned Poisson likelihood; the Gaussians are normalised on the whole range -> extrapolated to q > 0
       limits: mu_core within the peak +- sigma, sigma_wide >= 1.2 sigma_core, 0 <= w_ped <= 0.5,
               mu_wide within mu_core +- 2 sigma_core  (--fit2-tie-mu: mu_wide = mu_core, 5 parameters)
  2 SPE on data - f_ped (same as fit1):
       N_spe [ (1 - w_spe) G(mu_spe, s_spe) + w_spe BS(q) ] + N_2pe G(mu_2pe, s_2pe)
       BS(q) = erf((q - mu_core)/sigma_core) - erf((q - mu_spe)/s_spe)
       mu_2pe = mu_core + 2 (mu_spe - mu_core),  s_2pe^2 = sigma_core^2 + 4 (s_spe - sigma_core)^2
       w_spe 0 .. W_MAX (0.999 = no constraint), N_2pe < N_spe; chi2 with the data variance
  Reported chi2 / ndf: Poisson deviance of the full model (pedestal + SPE) on the whole range.
"""

import logging

import numpy as np

from uap.fit.aus_charge_p2bs import Spectrum, chi2_ndf
from uap.fit.aus_charge_fit1 import ped_comp, spe_stage, plot_steps as _plot_steps, plot_final  # noqa: F401

log = logging.getLogger("fit2")


def fit_charge(data, xr=(-1.0, 6.0), bw=0.02, neg_hi=0.0, tie_mu=False, spe_gap=3.0, w_max=0.999,
               spe_bin=0.05, **_):
    from iminuit import Minuit
    data = np.asarray(data, float)
    data = data[np.isfinite(data) & (data >= xr[0]) & (data <= xr[1])]
    sp = Spectrum(data, xr, bw)
    N = float(data.size)
    w_max = 0.999 if w_max is None else w_max
    res = {"n_events": int(N), "xr": xr, "bw": bw, "w_max": w_max, "steps": {}, "model": "fit2",
           "neg_hi": neg_hi, "tie_mu": bool(tie_mu)}
    if N < 100:
        res["status"] = "too few events"
        return res, sp

    # ---- 1 pedestal, 2 Gaussians on the negative side, extrapolated
    pk = float(sp.x[int(np.argmax(sp.counts))])
    near = data[np.abs(data - pk) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - pk))) if near.size else 0.1, 1e-3)
    i0, i1 = sp.sub(xr[0], neg_hi)
    n = sp.counts[i0:i1]
    names = ["mu0", "s0", "muw", "rw", "wp", "n0"]          # rw = sigma_wide / sigma_core (>= 1.2)

    def build(v):
        q = dict(zip(names, v))
        q["sw"] = q["rw"] * q["s0"]
        if tie_mu:
            q["muw"] = q["mu0"]
        return q

    def nll(*v):
        q = build(v)
        if q["s0"] <= 0 or q["sw"] <= 0:
            return 1e300
        mu = np.maximum(sum(ped_comp(sp, q).values())[i0:i1], 1e-300)
        return float(np.sum(mu - n * np.log(mu)))
    nll.errordef = Minuit.LIKELIHOOD
    best = None
    for wp0, sw0 in ((0.005, 2.5), (0.02, 1.6), (0.002, 4.0)):
        m = Minuit(nll, pk, sig, pk, sw0, wp0, float(near.size), name=names)
        m.limits["mu0"] = (pk - sig, pk + sig)
        m.limits["s0"] = (0.5 * sig, 1.5 * sig)
        m.limits["muw"] = (pk - 2 * sig, pk + 2 * sig)
        m.limits["rw"] = (1.2, 8.0)
        m.limits["wp"] = (0.0, 0.5)
        m.limits["n0"] = (0, 5 * N)
        if tie_mu:
            m.fixed["muw"] = True
        m.migrad(ncall=30000)
        if best is None or m.fval < best.fval:
            best = m
    m = best
    try:
        m.hesse()
    except Exception:
        pass
    p = build([float(m.values[k]) for k in names])
    e1 = {k: float(m.errors[k]) for k in names}
    e1["sw"] = float(np.hypot(e1["rw"] * p["s0"], p["rw"] * e1["s0"]))
    if tie_mu:
        e1["muw"] = e1["mu0"]
    if p["rw"] < 1.22:
        log.warning("[1 ped neg] sigma_wide at the lower limit 1.2 sigma_core")
    c2, ndf = chi2_ndf(n, sum(ped_comp(sp, p).values())[i0:i1], 5 if tie_mu else 6)
    q1 = dict(valid=bool(m.valid), chi2=c2, ndf=ndf, range=(sp.edges[i0], sp.edges[i1]))
    p.pop("rw")
    p.update(mu1=p["mu0"] + 2.0, s1=0.5, n1=0.0, f=0.0, w1=0.0)
    res["steps"]["1_ped"] = dict(p=dict(p), err=e1, q=q1)
    log.info("[1 ped neg] %.3f..%.3f pC: core %.4f+-%.4f/%.4f+-%.4f wide %.4f+-%.4f/%.4f+-%.4f w_ped %.5f+-%.5f "
             "N_ped %.0f (chi2/ndf %.0f/%d)", q1["range"][0], q1["range"][1], p["mu0"], e1["mu0"], p["s0"], e1["s0"],
             p["muw"], e1["muw"], p["sw"], e1["sw"], p["wp"], e1["wp"], p["n0"], c2, ndf)
    res.update(negfit_mu_core_err=e1["mu0"], negfit_sigma_core_err=e1["s0"], negfit_mu_wide_err=e1["muw"],
               negfit_sigma_wide_err=e1["sw"], negfit_valid=bool(m.valid))

    # ---- 2 SPE on data - pedestal (shared with fit1)
    return spe_stage(sp, data, p, e1, q1, res, xr, spe_gap, spe_bin, w_max, N)


def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    _plot_steps(res, sp, title, out_png)
    st = res["steps"].get("1_ped")
    if not st:
        return
    # extra page: the pedestal fit on the negative side and its extrapolation (linear residual)
    p = st["p"]
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(8.5, 7), sharex=True, gridspec_kw=dict(height_ratios=(3, 1.3)))
    n = sp.counts
    mu = sum(ped_comp(sp, p).values())
    k = (sp.x < 1.5) & (n > 0)
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    c = ped_comp(sp, p)
    ax.plot(sp.x[sp.x < 1.5], c["ped"][sp.x < 1.5], color="#898781", lw=1.2, label="core")
    ax.plot(sp.x[sp.x < 1.5], c["ped_wide"][sp.x < 1.5], color="#9b59b6", lw=1.2, label="wide")
    ax.plot(sp.x[sp.x < 1.5], mu[sp.x < 1.5], color="#c22a2a", lw=1.5, label="pedestal (fit on the shaded side)")
    ax.axvspan(*st["q"]["range"], color="#cde2fb", alpha=0.35, lw=0)
    ax.set_yscale("log")
    ax.set_ylim(0.5, max(n.max(), 1) * 3)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.legend(fontsize=8, loc="lower center")
    ax.text(0.97, 0.95, "core {:.4f}/{:.4f}  wide {:.4f}/{:.4f} pC\nw_ped {:.5f}  chi2/ndf (fit side) {:.0f}/{}".format(
        p["mu0"], p["s0"], p["muw"], p["sw"], p["wp"], st["q"]["chi2"], st["q"]["ndf"]), transform=ax.transAxes,
        ha="right", va="top", fontsize=8.5)
    ax.set_title(title + "   pedestal from q < {:g} pC".format(res.get("neg_hi", 0.0)), fontsize=9.5)
    kk = (sp.x < 1.5) & (mu > 0.5)
    ar.errorbar(sp.x[kk], (n[kk] - mu[kk]) / np.sqrt(np.maximum(mu[kk], 1)), fmt=".", ms=2, color="#0b0b0b")
    ar.axhline(0, color="#c22a2a", ls=":", lw=1)
    ar.set_ylim(-6, 6)
    ar.grid(True, color="#e1e0d9", lw=0.6)
    ar.set_ylabel("(data - ped) / sqrt(ped)")
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(str(out_png).replace("_steps.png", "_pedneg.png"), dpi=110)
    plt.close(fig)
