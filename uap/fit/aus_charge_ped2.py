"""
AUS charge fit with a two-component pedestal and a low-charge EMG part of the SPE (work13):

  f(q) = N_ped [ (1 - w_ped) G(mu_ped, s_ped) + w_ped G(mu_w, s_w) ]              (pedestal: core + wide)
       + N_spe [ (1 - w_spe) G(mu_spe, s_spe) + w_spe EMG(mu_s0, s_s0, tau_s0) ]   (N_s0 = w_spe N_spe)
       + N_2pe G(mu_2pe, s_2pe)                                                     (no 2PE low-charge part)
  EMG = Gaussian x exponential tail to POSITIVE charge (tau).
  mu_2pe = mu_ped + 2 (mu_spe - mu_ped),  s_2pe^2 = s_ped^2 + 4 (s_spe - s_ped)^2   (s_ped = core)
  constraints  w_spe <= W_MAX (0.1),  N_2pe < N_spe,  s_w >= 1.5 s_ped,  0 <= w_ped <= WP_MAX (0.5)
               (step 1: mu_w within mu_ped - s_ped .. mu_ped + 2 s_ped;  step 3: mu_ped - 2 s_ped .. mu_ped + 5 s_ped)
  Every component is normalised inside the fit range; binned extended Poisson likelihood.

Steps
  1 pedestal    core + wide Gaussian from the range start to peak + PED_HI core sigma (default 3)
  2 SPE + 2PE   Gaussians, pedestal fixed, valley .. end of the range
  3 all         + low-charge EMG of the SPE (w_spe <= W_MAX); everything free, core pedestal / SPE bounded
                around step 1 / 2, wide pedestal free
Gain (pedestal subtracted) = mu_spe - mu_ped (Gaussian SPE peak - core pedestal).
Occupancy = -ln(N_ped / N) with N_ped = core + wide pedestal.
"""

import logging
from math import sqrt

import numpy as np
from scipy.special import ndtr

from uap.fit.aus_charge_steps import fit_pedestal, spe_start

log = logging.getLogger("ped2")
E_CHARGE_PC = 1.602176634e-7
TAU_MIN = 1e-3


def shapes(p):
    mu0, s0, mu1, s1 = p["mu0"], p["s0"], p["mu1"], p["s1"]
    g2 = (mu0 + 2.0 * (mu1 - mu0), max(np.sqrt(s0 ** 2 + 4.0 * (s1 - s0) ** 2), 1e-4))
    return (mu0, s0), (p["muw"], p["sw"]), (mu1, s1), g2, (p["mus"], p["ss"], p["ts"])


def gauss_bin(edges, m, s):
    c = ndtr((edges - m) / s)
    acc = c[-1] - c[0]
    return np.diff(c) / acc if acc > 1e-12 else np.zeros(len(edges) - 1)


def emg_bin(edges, m, s, t):
    from scipy.stats import exponnorm
    c = exponnorm.cdf(edges, max(t, TAU_MIN) / s, loc=m, scale=s)
    acc = c[-1] - c[0]
    return np.diff(c) / acc if acc > 1e-12 else np.zeros(len(edges) - 1)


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
    return dict(ped=p["n0"] * (1 - p["wp"]), ped_wide=p["n0"] * p["wp"], spe=n1 * (1 - p["w1"]),
                spe_low=n1 * p["w1"], pe2=p["f"] * n1, n_ped=p["n0"], n_spe=n1, n_2pe=p["f"] * n1)


def components(sp, p, i0=0, i1=None):
    i1 = len(sp.counts) if i1 is None else i1
    g0, gw, g1, g2, e1 = shapes(p)
    y = yields(p)
    out = {"ped": y["ped"] * gauss_bin(sp.edges, *g0)[i0:i1]}
    if y["ped_wide"] > 0:
        out["ped_wide"] = y["ped_wide"] * gauss_bin(sp.edges, *gw)[i0:i1]
    if y["spe"] > 0:
        out["spe"] = y["spe"] * gauss_bin(sp.edges, *g1)[i0:i1]
    if y["pe2"] > 0:
        out["pe2"] = y["pe2"] * gauss_bin(sp.edges, *g2)[i0:i1]
    if y["spe_low"] > 0:
        out["spe_low"] = y["spe_low"] * emg_bin(sp.edges, *e1)[i0:i1]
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


def fit_charge(data, xr=(-1.0, 6.0), bw=0.02, ped_window=2.0, ped_hi=3.0, spe_gap=3.0, bs_max=0.1, wp_max=0.5,
               bound=3.0, bound_frac=0.05, spe_bin=0.05, **_):
    data = np.asarray(data, float)
    data = data[np.isfinite(data) & (data >= xr[0]) & (data <= xr[1])]
    sp = Spectrum(data, xr, bw)
    N = float(data.size)
    res = {"n_events": int(N), "xr": xr, "bw": bw, "bs_max": bs_max, "steps": {}, "model": "ped2"}
    if N < 100:
        res["status"] = "too few events"
        return res, sp

    # ---- 1 pedestal: core (truncated-Gaussian start) + wide Gaussian, range start .. peak + ped_hi sigma
    center = float(sp.x[int(np.argmax(sp.counts))])
    near = data[np.abs(data - center) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - center))) if near.size else 0.1, 1e-3)
    ped = fit_pedestal(data, center, sig, ped_window)
    if ped is None:
        res["status"] = "pedestal fit failed"
        return res, sp
    mu0, s0 = ped["mean"], ped["sigma"]
    p = dict(mu0=mu0, s0=s0, muw=mu0 + 0.5 * s0, sw=2.5 * s0, wp=0.01, n0=float(np.sum(np.abs(data - mu0) < 5 * s0)),
             mu1=mu0 + 1.0, s1=0.5, n1=0.0, f=0.0, w1=0.0, mus=mu0 + 0.5, ss=s0, ts=0.2)
    i0, i1 = sp.sub(xr[0], mu0 + ped_hi * s0)
    lim1 = dict(mu0=(mu0 - s0, mu0 + s0), s0=(0.5 * s0, 1.5 * s0), muw=(mu0 - s0, mu0 + 2 * s0),
                sw=(1.5 * s0, 8 * s0), wp=(0.0, wp_max), n0=(0, 5 * N))   # wide part centred near the core
    p, e1, q1 = minuit_fit(sp, p, ("mu0", "s0", "muw", "sw", "wp", "n0"), lim1, i0, i1)
    res["steps"]["1_ped"] = dict(p=dict(p), err=e1, q=q1)
    log.info("[1 ped2   ] core mu=%.4f+-%.4f s=%.4f+-%.4f  wide mu=%.4f s=%.4f w=%.4f  N_ped=%.0f  (%.3f..%.3f, chi2/ndf %.0f/%d)",
             p["mu0"], e1["mu0"], p["s0"], e1["s0"], p["muw"], p["sw"], p["wp"], p["n0"], q1["range"][0],
             q1["range"][1], q1["chi2"], q1["ndf"])

    # ---- 2 SPE + 2PE Gaussians (pedestal fixed), valley .. end of range
    smin = p["mu0"] + spe_gap * p["s0"]
    seed, note = spe_start(data, smin, spe_bin, xr[1])
    if seed is None:
        res["status"] = "no SPE start: " + note
        return res, sp
    vlo = valley(sp, p["mu0"] + p["s0"], seed)
    p.update(mu1=seed, s1=max(0.4 * (seed - vlo), 0.1), n1=max(float(np.sum(data > vlo)), 1.0), f=0.02)
    i0, i1 = sp.sub(vlo, xr[1])
    p, e2, q2 = minuit_fit(sp, p, ("mu1", "s1", "n1", "f"),
                           dict(mu1=(max(vlo, smin), seed + 1.5), s1=(0.03, 3.0), n1=(0, 5 * N), f=(0.0, 0.999)),
                           i0, i1)
    res["steps"]["2_spe_2pe"] = dict(p=dict(p), err=e2, q=q2)
    res["spe_seed"], res["spe_seed_note"], res["valley"] = seed, note, vlo
    log.info("[2 spe+2pe] start %.3f (%s), fit %.3f..%.3f: mu1=%.4f+-%.4f s1=%.4f N_spe=%.0f N_2pe=%.0f (chi2/ndf %.0f/%d)",
             seed, note, q2["range"][0], q2["range"][1], p["mu1"], e2["mu1"], p["s1"], p["n1"], p["f"] * p["n1"],
             q2["chi2"], q2["ndf"])

    # ---- 3 + low-charge EMG of the SPE, everything free (bounded)
    s1p, s2p = res["steps"]["1_ped"], res["steps"]["2_spe_2pe"]

    def win(v, e, sg):
        h = max(bound * (e if np.isfinite(e) and e > 0 else 0.0), bound_frac * sg)
        return (v - h, v + h)
    mu0, s0, mu1, s1 = p["mu0"], p["s0"], p["mu1"], p["s1"]
    lim = dict(mu0=win(s1p["p"]["mu0"], s1p["err"]["mu0"], s1p["p"]["s0"]),
               s0=(s1p["p"]["s0"] / (1 + bound_frac), s1p["p"]["s0"] * (1 + bound_frac)),
               muw=(mu0 - 2 * s0, mu0 + 5 * s0), sw=(1.5 * s0, 8 * s0), wp=(0.0, wp_max),
               mu1=win(s2p["p"]["mu1"], s2p["err"]["mu1"], s2p["p"]["s1"]),
               s1=(s2p["p"]["s1"] / (1 + 4 * bound_frac), s2p["p"]["s1"] * (1 + 4 * bound_frac)),
               n0=(0, 5 * N), n1=(0, 5 * N), f=(0.0, 0.999), w1=(0.0, bs_max),
               mus=(mu0 - 2 * s0, mu1), ss=(0.3 * s0, max(s1, 1.5 * s0)), ts=(0.01, 3.0))
    free = ("mu0", "s0", "muw", "sw", "wp", "n0", "mu1", "s1", "n1", "f", "w1", "mus", "ss", "ts")
    best = None
    for w0, m0, t0 in ((0.3 * bs_max, mu0 + 3 * s0, 0.3), (0.8 * bs_max, mu0 + s0, 0.6),
                       (0.5 * bs_max, 0.5 * (mu0 + mu1), 0.2), (0.02 * bs_max, mu0 + 3 * s0, 0.3)):
        pr, er, qr = minuit_fit(sp, dict(p, w1=w0, mus=m0, ss=s0, ts=t0), free, lim)
        if best is None or qr["chi2"] < best[2]["chi2"]:
            best = (pr, er, qr)
    p, e3, q3 = best
    res["steps"]["3_all"] = dict(p=dict(p), err=e3, q=q3)
    y = yields(p)
    lim_hit = [k for k, mx in (("w_spe", bs_max), ("w_ped", wp_max))
               if p["w1" if k == "w_spe" else "wp"] > 0.98 * mx]
    log.info("[3 all    ] ped core %.4f/%.4f wide %.4f/%.4f w_ped=%.4f | SPE %.4f/%.4f w_spe=%.3f EMG %.3f/%.3f/%.3f | "
             "N_ped=%.0f N_spe=%.0f N_2pe=%.0f%s  chi2/ndf=%.1f/%d", p["mu0"], p["s0"], p["muw"], p["sw"], p["wp"],
             p["mu1"], p["s1"], p["w1"], p["mus"], p["ss"], p["ts"], y["n_ped"], y["n_spe"], y["n_2pe"],
             ("  AT THE LIMIT: " + ",".join(lim_hit)) if lim_hit else "", q3["chi2"], q3["ndf"])

    # ---- results
    g2 = shapes(p)[3]
    step = p["mu1"] - p["mu0"]
    step_err = sqrt(e3["mu1"] ** 2 + e3["mu0"] ** 2)
    ntot = y["n_ped"] + y["n_spe"] + y["n_2pe"]
    occ = -np.log(y["n_ped"] / ntot) if 0 < y["n_ped"] < ntot else np.nan
    res.update(status="ok" if q3["valid"] else "fit not valid",
               ped_mean=p["mu0"], ped_mean_err=e3["mu0"], ped_sigma=p["s0"], ped_sigma_err=e3["s0"],
               pedw_mean=p["muw"], pedw_mean_err=e3["muw"], pedw_sigma=p["sw"], pedw_sigma_err=e3["sw"],
               w_ped=p["wp"], w_ped_err=e3["wp"],
               spe_mean=p["mu1"], spe_mean_err=e3["mu1"], spe_sigma=p["s1"], spe_sigma_err=e3["s1"],
               pe2_mean=g2[0], pe2_sigma=g2[1],
               s0_mu=p["mus"], s0_mu_err=e3["mus"], s0_sigma=p["ss"], s0_sigma_err=e3["ss"],
               s0_tau=p["ts"], s0_tau_err=e3["ts"], s0_mean=p["mus"] + p["ts"],
               ped_yield=y["n_ped"], ped_core_yield=y["ped"], ped_wide_yield=y["ped_wide"],
               spe_yield=y["n_spe"], spe_gauss_yield=y["spe"], s0_yield=y["spe_low"], pe2_yield=y["n_2pe"],
               w_spe=p["w1"], w_spe_err=e3["w1"], w_at_limit=",".join(lim_hit),
               pe2_over_spe=p["f"], pe2_over_spe_err=e3["f"],
               occupancy=occ, pe2_over_spe_poisson=occ / 2.0 if np.isfinite(occ) else np.nan,
               spe_charge_step=step, spe_charge_step_err=step_err,
               gain_pedestal_subtracted=step / E_CHARGE_PC, gain_pedestal_subtracted_err=step_err / E_CHARGE_PC,
               spe_mean_all=(1 - p["w1"]) * p["mu1"] + p["w1"] * (p["mus"] + p["ts"]),
               resolution=p["s1"] / step * 100 if step > 0 else np.nan,
               chi2=q3["chi2"], ndf=q3["ndf"], fit_valid=q3["valid"])
    res["gain_mean_all"] = (res["spe_mean_all"] - p["mu0"]) / E_CHARGE_PC
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    i0, i1 = sp.sub(p["mu0"], p["mu1"])
    j = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[j]) if c[j] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
COL = {"ped": "#898781", "ped_wide": "#9b59b6", "spe": "#2a78d6", "pe2": "#1baa6b", "spe_low": "#e0731f",
       "total": "#c22a2a"}
LAB = {"ped": "pedestal core", "ped_wide": "pedestal wide", "spe": "SPE Gaussian", "pe2": "2PE Gaussian",
       "spe_low": "SPE low-q EMG (s0)"}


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
        comp = {k: v for k, v in comp.items() if k in ("ped", "ped_wide")}
    for c, v in comp.items():
        ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
    ax.plot(sp.x, sum(comp.values()), color=COL["total"], lw=1.5, label="total")
    lo, hi = st["q"]["range"]
    ax.axvspan(lo, hi, color="#cde2fb", alpha=0.3, lw=0)
    if text:
        y = yields(p)
        lines = ["ped core {:.4f}/{:.4f}  wide {:.3f}/{:.3f} pC  w_ped {:.4f}".format(
            p["mu0"], p["s0"], p["muw"], p["sw"], p["wp"])]
        if key != "1_ped":
            lines += ["mu_spe = {:.3f}, sigma_spe = {:.3f} pC".format(p["mu1"], p["s1"]),
                      "N_ped {:.0f}  N_spe {:.0f}  N_2pe {:.0f}".format(y["n_ped"], y["n_spe"], y["n_2pe"])]
        if key == "3_all":
            lines.append("w_spe {:.3f}   EMG s0: mu {:.3f} sigma {:.3f} tau {:.3f}".format(
                p["w1"], p["mus"], p["ss"], p["ts"]))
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
    lab = {"1_ped": "step 1: pedestal core + wide", "2_spe_2pe": "step 2: SPE + 2PE (pedestal fixed)",
           "3_all": "step 3: + SPE low-charge EMG (w_spe <= {:g}), all free".format(res.get("bs_max", 0.1))}
    for ax, key in zip(axs.flat, lab):
        draw(ax, sp, res["steps"].get(key), key)
        ax.set_title(lab[key], fontsize=11, loc="left")
    residual(axs[1, 1], sp, res["steps"].get("3_all"))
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
    draw(ax, sp, res["steps"].get("3_all"), "3_all", text=False)
    if res.get("status") in ("ok", "fit not valid"):
        ax.text(0.97, 0.95, "\n".join([
            "gain (ped. subtr.) = {:.3e}".format(res["gain_pedestal_subtracted"]),
            "SPE = {:.3f} +- {:.3f} pC, sigma {:.3f}".format(res["spe_mean"], res["spe_mean_err"], res["spe_sigma"]),
            "ped core {:.4f} pC, sigma {:.4f};  wide {:.3f}/{:.3f} pC, w_ped {:.4f}".format(
                res["ped_mean"], res["ped_sigma"], res["pedw_mean"], res["pedw_sigma"], res["w_ped"]),
            "w_spe = N_s0/N_spe {:.3f}".format(res["w_spe"]),
            "low-q EMG: mu {:.3f} sigma {:.3f} tau {:.3f} pC".format(res["s0_mu"], res["s0_sigma"], res["s0_tau"]),
            "at limit: {}".format(res["w_at_limit"] or "none"),
            "N_2pe/N_spe = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.5)
    ax.set_ylabel("events / {:g} pC".format(sp.bw))
    ax.set_title(title, fontsize=10)
    residual(ar, sp, res["steps"].get("3_all"))
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
