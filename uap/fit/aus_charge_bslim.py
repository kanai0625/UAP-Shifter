"""
AUS charge fit with a limited backscatter: N_BS / N_SPE <= BS_MAX (default 0.1).

Model (binned extended Poisson likelihood, every component normalised inside the fit range):
  pedestal  G(mu0, s0)
  SPE       G(mu1, s1)
  2PE       G(mu0 + 2 (mu1 - mu0),  sqrt(s0^2 + 2 (s1^2 - s0^2)))        (UAP gaussian_shapes)
  BS        UAP backscatter shape  erf((q - mu0)/s0) - erf((q - mu1)/s1)   (UAP backscatter_pdf)
  yields    N0, N1, N2, N_BS = r * N1  with  0 <= r <= BS_MAX

Steps
  1 pedestal  truncated Gaussian, peak +- PED_WINDOW sigma (unbinned)              -> mu0, s0, N0
  2 SPE       start = most populated bin above mu0 + SPE_GAP s0; SPE Gaussian (+ pedestal tail fixed
              from step 1) fitted from the valley to mu1 + SPE_UP s1 (2 iterations)  -> mu1, s1
              => the 2PE peak position and width are fixed here
  3 2PE       shapes of step 1 / 2 fixed; yields N0, N1, N2 free, whole range, no BS  -> N2
  4 BS        + backscatter with N_BS / N_SPE <= BS_MAX; yields free, pedestal / SPE shapes bounded
              around step 1 / 2 (mean +- max(BOUND x error, BOUND_FRAC x sigma), sigma x/ (1 +- BOUND_FRAC))
fit_charge() returns the result dict (+ the per-step results for the plots).
"""

import logging
from math import erf, sqrt

import numpy as np
from scipy.special import erf as verf, ndtr

from uap.fit.aus_charge_steps import fit_pedestal, spe_start

log = logging.getLogger("bslim")
E_CHARGE_PC = 1.602176634e-7
SQ2 = np.sqrt(2.0)


# ----------------------------------------------------------------------------- shapes
def pe_shapes(mu0, s0, mu1, s1):
    m2 = mu0 + 2.0 * (mu1 - mu0)
    s2 = np.sqrt(max(s0 ** 2 + 2.0 * (s1 ** 2 - s0 ** 2), 1e-8))
    return [(mu0, s0), (mu1, s1), (m2, s2)]


def gauss_bin(edges, m, s):
    """fraction of G(m, s) in every bin, normalised inside [edges[0], edges[-1]]"""
    c = ndtr((edges - m) / s)
    acc = c[-1] - c[0]
    return np.diff(c) / acc if acc > 1e-12 else np.zeros(len(edges) - 1)


def bs_bin(edges, mu0, s0, mu1, s1):
    """UAP backscatter shape integrated per bin, normalised inside the range (clipped at 0)."""
    x = 0.5 * (edges[1:] + edges[:-1])
    shape = np.maximum(verf((x - mu0) / s0) - verf((x - mu1) / s1), 0.0) * np.diff(edges)
    tot = shape.sum()
    return shape / tot if tot > 0 else np.zeros_like(x)


class Spectrum:
    def __init__(self, data, xr, bw):
        self.xr = xr
        self.edges = np.arange(xr[0], xr[1] + 0.5 * bw, bw)
        self.counts = np.histogram(data, bins=self.edges)[0].astype(float)
        self.x = 0.5 * (self.edges[1:] + self.edges[:-1])
        self.bw = bw

    def sub(self, lo, hi):
        i0 = max(0, int(np.searchsorted(self.edges, lo, side="right")) - 1)
        i1 = min(len(self.counts), int(np.searchsorted(self.edges, hi, side="left")))
        return i0, max(i1, i0 + 1)


def components(sp, p, i0=0, i1=None):
    """expected counts per component in bins i0..i1 (pdfs normalised in the whole range)"""
    i1 = len(sp.counts) if i1 is None else i1
    sh = pe_shapes(p["mu0"], p["s0"], p["mu1"], p["s1"])
    out = {"ped": p["n0"] * gauss_bin(sp.edges, *sh[0])[i0:i1],
           "spe": p["n1"] * gauss_bin(sp.edges, *sh[1])[i0:i1],
           "pe2": p["n2"] * gauss_bin(sp.edges, *sh[2])[i0:i1]}
    if p.get("r", 0) > 0:
        out["bs"] = p["r"] * p["n1"] * bs_bin(sp.edges, p["mu0"], p["s0"], p["mu1"], p["s1"])[i0:i1]
    return out


def poisson_nll(n, mu):
    mu = np.maximum(mu, 1e-300)
    return float(np.sum(mu - n * np.log(mu)))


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
        return poisson_nll(n, sum(components(sp, p, i0, i1).values()))

    f.errordef = Minuit.LIKELIHOOD
    m = Minuit(f, *[start[k] for k in names], name=names)
    for k in names:
        if k in limits:
            m.limits[k] = limits[k]
        m.fixed[k] = k not in free
    m.migrad(ncall=20000)
    if m.valid:
        try:
            m.hesse()
        except Exception:
            pass
    p = {k: float(m.values[k]) for k in names}
    err = {k: (float(m.errors[k]) if k in free else 0.0) for k in names}
    mu = sum(components(sp, p, i0, i1).values())
    c2, ndf = chi2_ndf(n, mu, len(free))
    return p, err, dict(valid=bool(m.valid), chi2=c2, ndf=ndf, range=(sp.edges[i0], sp.edges[i1]))


def valley(sp, lo, hi):
    i0, i1 = sp.sub(lo, hi)
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")[i0:i1]
    return float(sp.x[i0 + int(np.argmin(c))]) if c.size else lo


# ----------------------------------------------------------------------------- the fit
def fit_charge(data, xr=(-1.0, 6.0), bw=0.02, ped_window=2.0, spe_gap=3.0, spe_up=1.0, bs_max=0.1,
               bound=3.0, bound_frac=0.05, spe_bin=0.05, **_):
    data = np.asarray(data, float)
    data = data[np.isfinite(data) & (data >= xr[0]) & (data <= xr[1])]
    sp = Spectrum(data, xr, bw)
    N = float(data.size)
    res = {"n_events": int(N), "xr": xr, "bw": bw, "bs_max": bs_max, "steps": {}}
    if N < 100:
        res["status"] = "too few events"
        return res, sp

    # ---- step 1: pedestal
    k = int(np.argmax(sp.counts))
    center = float(sp.x[k])
    near = data[np.abs(data - center) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - center))) if near.size else 0.1, 1e-3)
    ped = fit_pedestal(data, center, sig, ped_window)
    if ped is None:
        res["status"] = "pedestal fit failed"
        return res, sp
    acc = 0.5 * (erf((ped["hi"] - ped["mean"]) / (ped["sigma"] * sqrt(2))) -
                 erf((ped["lo"] - ped["mean"]) / (ped["sigma"] * sqrt(2))))
    n0 = ped["n"] / max(acc, 1e-3)
    p = dict(mu0=ped["mean"], s0=ped["sigma"], mu1=ped["mean"] + 1.0, s1=0.5, n0=n0, n1=0.0, n2=0.0, r=0.0)
    res["steps"]["1_ped"] = dict(p=dict(p), err=dict(mu0=ped["mean_err"], s0=ped["sigma_err"]),
                                 q=dict(valid=ped["valid"], range=(ped["lo"], ped["hi"])))
    log.info("[1 ped] mu0=%.4f+-%.4f s0=%.4f+-%.4f N0=%.0f (window %.3f..%.3f)", ped["mean"], ped["mean_err"],
             ped["sigma"], ped["sigma_err"], n0, ped["lo"], ped["hi"])

    # ---- step 2: SPE (start = most populated bin above mu0 + gap s0), from the valley to mu1 + spe_up s1
    smin = ped["mean"] + spe_gap * ped["sigma"]
    seed, note = spe_start(data, smin, spe_bin, xr[1])
    if seed is None:
        res["status"] = "no SPE start: " + note
        return res, sp
    vlo = valley(sp, ped["mean"] + 1.0 * ped["sigma"], seed)
    mu1, s1 = seed, max(0.4 * (seed - vlo), 0.1)
    n_above = float(np.sum(data > vlo))
    p.update(mu1=mu1, s1=s1, n1=max(n_above, 1.0))
    for _ in range(2):
        hi2 = min(xr[1], p["mu1"] + spe_up * p["s1"])
        i0, i1 = sp.sub(vlo, hi2)
        p, e2, q2 = minuit_fit(sp, p, ("mu1", "s1", "n1"),
                               dict(mu1=(max(vlo, smin), seed + 1.5), s1=(0.03, 3.0), n1=(0, 5 * N)), i0, i1)
    res["steps"]["2_spe"] = dict(p=dict(p), err=e2, q=q2)
    res["spe_seed"], res["spe_seed_note"], res["valley"] = seed, note, vlo
    log.info("[2 spe] start %.3f pC (%s), fit %.3f..%.3f: mu1=%.4f+-%.4f s1=%.4f+-%.4f  -> 2PE at %.3f pC",
             seed, note, q2["range"][0], q2["range"][1], p["mu1"], e2["mu1"], p["s1"], e2["s1"],
             pe_shapes(p["mu0"], p["s0"], p["mu1"], p["s1"])[2][0])

    # ---- step 3: 2PE amplitude (shapes fixed), whole range, no BS
    p.update(n2=0.05 * p["n1"])
    p, e3, q3 = minuit_fit(sp, p, ("n0", "n1", "n2"), dict(n0=(0, 5 * N), n1=(0, 5 * N), n2=(0, 5 * N)))
    res["steps"]["3_2pe"] = dict(p=dict(p), err=e3, q=q3)
    log.info("[3 2pe] N0=%.0f N1=%.0f N2=%.0f (N2/N1=%.4f)  chi2/ndf=%.1f/%d", p["n0"], p["n1"], p["n2"],
             p["n2"] / max(p["n1"], 1), q3["chi2"], q3["ndf"])

    # ---- step 4: + backscatter, N_BS / N_SPE <= bs_max
    s1p, s2p = res["steps"]["1_ped"], res["steps"]["2_spe"]

    def win(v, e, s):
        h = max(bound * (e if np.isfinite(e) and e > 0 else 0.0), bound_frac * s)
        return (v - h, v + h)
    lim = dict(mu0=win(s1p["p"]["mu0"], s1p["err"]["mu0"], s1p["p"]["s0"]),
               s0=(s1p["p"]["s0"] / (1 + bound_frac), s1p["p"]["s0"] * (1 + bound_frac)),
               mu1=win(s2p["p"]["mu1"], s2p["err"]["mu1"], s2p["p"]["s1"]),
               s1=(s2p["p"]["s1"] / (1 + 4 * bound_frac), s2p["p"]["s1"] * (1 + 4 * bound_frac)),
               n0=(0, 5 * N), n1=(0, 5 * N), n2=(0, 5 * N), r=(0.0, bs_max))
    best = None
    for r0 in (0.2 * bs_max, 0.8 * bs_max):                     # two starts: small / large BS
        st = dict(p, r=r0)
        pr, er, qr = minuit_fit(sp, st, ("mu0", "s0", "mu1", "s1", "n0", "n1", "n2", "r"), lim)
        if best is None or qr["chi2"] < best[2]["chi2"]:
            best = (pr, er, qr)
    p, e4, q4 = best
    res["steps"]["4_bs"] = dict(p=dict(p), err=e4, q=q4)
    log.info("[4 bs ] mu1=%.4f+-%.4f s1=%.4f N0=%.0f N1=%.0f N2=%.0f N_BS/N_SPE=%.4f (max %.2f%s)  chi2/ndf=%.1f/%d",
             p["mu1"], e4["mu1"], p["s1"], p["n0"], p["n1"], p["n2"], p["r"], bs_max,
             ", AT THE LIMIT" if p["r"] > 0.98 * bs_max else "", q4["chi2"], q4["ndf"])

    # ---- results
    sh = pe_shapes(p["mu0"], p["s0"], p["mu1"], p["s1"])
    step = p["mu1"] - p["mu0"]
    step_err = sqrt(e4["mu1"] ** 2 + e4["mu0"] ** 2)
    ntot = p["n0"] + p["n1"] + p["n2"] + p["r"] * p["n1"]
    occ = -np.log(p["n0"] / ntot) if 0 < p["n0"] < ntot else np.nan
    res.update(status="ok" if q4["valid"] else "fit not valid",
               ped_mean=p["mu0"], ped_mean_err=e4["mu0"], ped_sigma=p["s0"], ped_sigma_err=e4["s0"],
               spe_mean=p["mu1"], spe_mean_err=e4["mu1"], spe_sigma=p["s1"], spe_sigma_err=e4["s1"],
               pe2_mean=sh[2][0], pe2_sigma=sh[2][1],
               ped_yield=p["n0"], spe_yield=p["n1"], pe2_yield=p["n2"], bs_yield=p["r"] * p["n1"],
               bs_over_spe=p["r"], bs_over_spe_err=e4["r"], bs_at_limit=bool(p["r"] > 0.98 * bs_max),
               pe2_over_spe=p["n2"] / p["n1"] if p["n1"] > 0 else np.nan,
               occupancy=occ, pe2_over_spe_poisson=occ / 2.0 if np.isfinite(occ) else np.nan,
               spe_charge_step=step, spe_charge_step_err=step_err,
               gain_pedestal_subtracted=step / E_CHARGE_PC, gain_pedestal_subtracted_err=step_err / E_CHARGE_PC,
               resolution=p["s1"] / step * 100 if step > 0 else np.nan,
               chi2=q4["chi2"], ndf=q4["ndf"], fit_valid=q4["valid"])
    i0, i1 = sp.sub(p["mu0"], p["mu1"])
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    j = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[j]) if c[j] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
COL = {"ped": "#898781", "spe": "#2a78d6", "pe2": "#1baa6b", "bs": "#e0731f", "total": "#c22a2a"}


def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, 2, figsize=(13, 9), sharex=True)
    labels = {"1_ped": "step 1: pedestal", "2_spe": "step 2: SPE (2PE position fixed here)",
              "3_2pe": "step 3: 2PE amplitude", "4_bs": "step 4: + backscatter (N_BS/N_SPE <= {:g})".format(
                  res.get("bs_max", 0.1))}
    for ax, key in zip(axs.flat, labels):
        draw(ax, sp, res["steps"].get(key), key)
        ax.set_title(labels[key], fontsize=11, loc="left")
    for ax in axs[1]:
        ax.set_xlabel("charge (pC)")
    for ax in axs[:, 0]:
        ax.set_ylabel("events / {:g} pC".format(sp.bw))
    fig.suptitle(title, fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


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
    if key == "1_ped":
        lo, hi = st["q"]["range"]
        x = sp.x[(sp.x >= lo) & (sp.x <= hi)]
        ax.plot(x, p["n0"] * sp.bw * np.exp(-0.5 * ((x - p["mu0"]) / p["s0"]) ** 2) / (p["s0"] * np.sqrt(2 * np.pi)),
                color=COL["ped"], lw=2, label="pedestal")
        if text:
            ax.text(0.97, 0.95, "mu0 = {:.4f} pC\ns0 = {:.4f} pC".format(p["mu0"], p["s0"]),
                    transform=ax.transAxes, ha="right", va="top", fontsize=9)
        return
    comp = components(sp, p)
    if key == "2_spe":
        comp = {k: v for k, v in comp.items() if k in ("ped", "spe")}
    tot = sum(comp.values())
    for k, v in comp.items():
        ax.plot(sp.x, v, color=COL[k], lw=1.3, label={"ped": "pedestal", "spe": "SPE", "pe2": "2PE",
                                                       "bs": "backscatter"}[k])
    ax.plot(sp.x, tot, color=COL["total"], lw=1.5, label="total")
    lo, hi = st["q"]["range"]
    ax.axvspan(lo, hi, color="#cde2fb", alpha=0.35, lw=0)
    if key == "2_spe":
        m2 = pe_shapes(p["mu0"], p["s0"], p["mu1"], p["s1"])[2][0]
        ax.axvline(m2, color=COL["pe2"], ls="--", lw=1)
    if text:
        lines = ["mu1 = {:.3f}, s1 = {:.3f} pC".format(p["mu1"], p["s1"]),
                 "N0 {:.0f}  N1 {:.0f}  N2 {:.0f}".format(p["n0"], p["n1"], p["n2"])]
        if key == "4_bs":
            lines.append("N_BS/N_SPE = {:.3f}".format(p["r"]))
        if "chi2" in st["q"] and np.isfinite(st["q"]["chi2"]):
            lines.append("chi2/ndf = {:.0f}/{}".format(st["q"]["chi2"], st["q"]["ndf"]))
        ax.text(0.97, 0.95, "\n".join(lines), transform=ax.transAxes, ha="right", va="top", fontsize=9)
    ax.legend(loc="lower left", fontsize=8)


def plot_final(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8.5, 6))
    draw(ax, sp, res["steps"].get("4_bs"), "4_bs", text=False)
    if res.get("status") in ("ok", "fit not valid"):
        ax.text(0.97, 0.95, "\n".join([
            "gain (ped. subtr.) = {:.3e}".format(res["gain_pedestal_subtracted"]),
            "SPE = {:.3f} +- {:.3f} pC,  sigma {:.3f}".format(res["spe_mean"], res["spe_mean_err"], res["spe_sigma"]),
            "ped = {:.4f} pC,  sigma {:.4f}".format(res["ped_mean"], res["ped_sigma"]),
            "N_BS/N_SPE = {:.3f}{}".format(res["bs_over_spe"], "  (at limit)" if res["bs_at_limit"] else ""),
            "N_2PE/N_SPE = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=9)
    ax.set_xlabel("charge (pC)")
    ax.set_ylabel("events / {:g} pC".format(sp.bw))
    ax.set_title(title, fontsize=11)
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
