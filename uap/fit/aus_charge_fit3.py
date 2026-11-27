"""
AUS charge fit "fit3" (work20): MIRRORED pedestal (no pedestal model in the subtraction), SPE on the rest.

The charge is quantised: q = (S60 - 1.5 S40) x 0.5 ADC x 0.1221 mV x 2 ns / 50 Ohm -> multiples of
QQ = 0.00244140625 pC.  Histograms here use bins of an integer number of quanta with edges at half quanta
(a 0.02 pC bin holds 8 or 9 quanta -> +-12 % bin-to-bin pattern, chi2/ndf ~ 20 for a perfect Gaussian
with 6e5 events).

  1 pedestal centre: truncated Gaussian around the peak -> mu_c, rounded to a half quantum
  2 pedestal histogram = data for q <= mu_c, data mirrored at mu_c for q > mu_c (one-quantum histogram,
    exact mirror), rebinned.  N_ped = its sum.  Assumption: the pedestal is symmetric and no laser light
    below mu_c (checked with the pedestal window: --pedwin mirror test).
     + 2-Gaussian fit of the mirrored pedestal (core + wide, same mean) -> sigma_core (BS edge, 2PE width)
       and chi2/ndf of that description (diagnostic only)
  3 SPE on data - mirrored pedestal (q > mu_c):
       N_spe [ (1 - w_spe) G(mu_spe, s_spe) + w_spe BS(q) ] + N_2pe G(mu_2pe, s_2pe)
       BS(q) = erf((q - mu_c)/sigma_core) - erf((q - mu_spe)/s_spe)
       mu_2pe = mu_c + 2 (mu_spe - mu_c),  s_2pe^2 = sigma_core^2 + 4 (s_spe - sigma_core)^2
       chi2 with variance n_i + mirror_i (both Poisson), w_spe 0 .. W_MAX (0.999), N_2pe < N_spe
  Reported chi2/ndf: Poisson deviance of (mirrored pedestal + SPE model) for q > mu_c.
"""

import logging

import numpy as np
from scipy.special import ndtr

from uap.fit.aus_charge_p2bs import bs_bin, chi2_ndf, gauss_bin, valley, COL
from uap.fit.aus_charge_steps import fit_pedestal, spe_start

log = logging.getLogger("fit3")
E_CHARGE_PC = 1.602176634e-7
QQ = 0.5 * (2000.0 / 16384.0) * 2.0 / 50.0          # 0.00244140625 pC
LAB = {"ped": "pedestal (mirrored data)", "spe": "SPE Gaussian", "bs": "SPE BS part", "pe2": "2PE Gaussian"}


class QSpectrum:
    """histogram with bins of `nq` quanta, edges at half quanta; keeps the one-quantum histogram"""

    def __init__(self, data, xr, nq):
        self.j0 = int(np.floor(xr[0] / QQ))
        nb = int(np.ceil((xr[1] - xr[0]) / (nq * QQ)))
        self.nq, self.nb = nq, nb
        jj = np.rint(np.asarray(data) / QQ).astype(np.int64) - self.j0          # quantum index from j0
        jj = jj[(jj >= 0) & (jj < nb * nq)]
        self.fine = np.bincount(jj, minlength=nb * nq).astype(float)
        self.edges = (self.j0 + np.arange(nb + 1) * nq - 0.5) * QQ
        self.x = 0.5 * (self.edges[1:] + self.edges[:-1])
        self.bw = nq * QQ
        self.counts = self.rebin(self.fine)
        self.xr = (self.edges[0], self.edges[-1])

    def rebin(self, f):
        return f.reshape(self.nb, self.nq).sum(axis=1)

    def sub(self, lo, hi):
        i0 = max(0, int(np.searchsorted(self.edges, lo, side="right")) - 1)
        i1 = min(len(self.counts), int(np.searchsorted(self.edges, hi, side="left")))
        return i0, max(i1, i0 + 1)


def mirror(sp, c2):
    """pedestal one-quantum histogram: data for j <= c, mirrored for j > c  (c2 = 2 c in quanta, absolute)"""
    f = sp.fine
    j = sp.j0 + np.arange(f.size)
    src = c2 - j - sp.j0                                     # index of the mirrored quantum
    ped = f.copy()
    right = 2 * j > c2
    ok = right & (src >= 0) & (src < f.size)
    ped[right] = 0.0
    ped[ok] = f[src[ok]]
    return ped, right


def spe_comp(sp, p):
    mu0, s0, mu1, s1 = p["mu0"], p["s0"], p["mu1"], p["s1"]
    m2, s2 = mu0 + 2.0 * (mu1 - mu0), max(np.sqrt(s0 ** 2 + 4.0 * (s1 - s0) ** 2), 1e-4)
    out = {"spe": p["n1"] * (1 - p["w1"]) * gauss_bin(sp.edges, mu1, s1),
           "pe2": p["f"] * p["n1"] * gauss_bin(sp.edges, m2, s2)}
    if p["w1"] > 0:
        out["bs"] = p["n1"] * p["w1"] * bs_bin(sp.edges, mu0, s0, mu1, s1)
    return out


def ped_2g(sp, ped, mu):
    """2-Gaussian description (core + wide, common mean mu) of the mirrored pedestal: diagnostic + sigma_core"""
    from iminuit import Minuit
    n = sp.rebin(ped)
    k = n > 0
    sig = max(np.sqrt(np.sum(n * (sp.x - mu) ** 2) / max(n.sum(), 1)), 1e-3)

    def model(s0, rw, wp, n0):
        e = sp.edges
        c = (1 - wp) * np.diff(ndtr((e - mu) / s0)) + wp * np.diff(ndtr((e - mu) / (rw * s0)))
        return n0 * c

    def nll(s0, rw, wp, n0):
        m = np.maximum(model(s0, rw, wp, n0), 1e-300)
        return float(np.sum(m - n * np.log(m)))
    nll.errordef = Minuit.LIKELIHOOD
    best = None
    for rw0, wp0 in ((2.0, 0.01), (1.5, 0.05), (3.0, 0.003)):
        m = Minuit(nll, 0.9 * sig, rw0, wp0, n.sum(), name=("s0", "rw", "wp", "n0"))
        m.limits["s0"] = (0.3 * sig, 1.5 * sig)
        m.limits["rw"] = (1.2, 8.0)
        m.limits["wp"] = (0.0, 0.5)
        m.limits["n0"] = (0, 2 * n.sum())
        m.migrad(ncall=20000)
        if best is None or m.fval < best.fval:
            best = m
    v = {k_: float(best.values[k_]) for k_ in ("s0", "rw", "wp", "n0")}
    c2, ndf = chi2_ndf(n[k], model(**v)[k], 4)
    # single Gaussian for comparison
    m1 = Minuit(lambda s0, n0: nll(s0, 2.0, 0.0, n0), sig, n.sum(), name=("s0", "n0"))
    m1.errordef = Minuit.LIKELIHOOD
    m1.limits["s0"] = (0.3 * sig, 1.5 * sig)
    m1.migrad()
    c1, ndf1 = chi2_ndf(n[k], model(float(m1.values["s0"]), 2.0, 0.0, float(m1.values["n0"]))[k], 2)
    return dict(s0=v["s0"], sw=v["rw"] * v["s0"], wp=v["wp"], chi2=c2, ndf=ndf, s_single=float(m1.values["s0"]),
                chi2_single=c1, ndf_single=ndf1, valid=bool(best.valid))


def fit_charge(data, xr=(-1.0, 6.0), bw=0.01953125, spe_gap=3.0, w_max=0.999, spe_bin=0.05, **_):
    from iminuit import Minuit
    data = np.asarray(data, float)
    data = data[np.isfinite(data)]
    nq = max(1, int(round(bw / QQ)))
    sp = QSpectrum(data, xr, nq)
    N = float(sp.counts.sum())
    w_max = 0.999 if w_max is None else w_max
    res = {"n_events": int(N), "xr": sp.xr, "bw": sp.bw, "bin_quanta": nq, "w_max": w_max, "steps": {},
           "model": "fit3"}
    if N < 100:
        res["status"] = "too few events"
        return res, sp

    # ---- 1 pedestal centre
    pk = float(sp.x[int(np.argmax(sp.counts))])
    near = data[np.abs(data - pk) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - pk))) if near.size else 0.1, 1e-3)
    ped = fit_pedestal(data, pk, sig, 1.0)
    mu_fit = ped["mean"] if ped else pk
    c2q = int(np.rint(2 * mu_fit / QQ))                     # 2 x centre in quanta (half-quantum resolution)
    mu_c = 0.5 * c2q * QQ
    pedf, right_f = mirror(sp, c2q)
    pedh = sp.rebin(pedf)
    g = ped_2g(sp, pedf, mu_c)
    log.info("[1 ped    ] centre %.5f pC (fit %.5f), mirrored pedestal N_ped=%.0f | 2 Gaussians: core %.4f wide %.4f "
             "w %.5f chi2/ndf %.0f/%d  (1 Gaussian: %.4f chi2/ndf %.0f/%d)  bins %d quanta = %.5f pC", mu_c, mu_fit,
             pedh.sum(), g["s0"], g["sw"], g["wp"], g["chi2"], g["ndf"], g["s_single"], g["chi2_single"],
             g["ndf_single"], nq, sp.bw)
    p = dict(mu0=mu_c, s0=g["s0"], n0=float(pedh.sum()), mu1=mu_c + 2.0, s1=0.5, n1=0.0, f=0.0, w1=0.0)
    res["steps"]["1_ped"] = dict(p=dict(p), ped=pedh, g=g)

    # ---- 2 SPE on data - mirrored pedestal
    resid = sp.counts - pedh
    var = np.maximum(sp.counts + sp.rebin(np.where(right_f, pedf, 0.0)), 1.0)
    rmask = sp.x > mu_c + 0.5 * sp.bw

    def chi2_spe(q, j0=0, j1=None):
        j1 = len(sp.counts) if j1 is None else j1
        if q["s1"] <= 0:
            return 1e300
        mu = sum(spe_comp(sp, q).values())
        return float(np.sum((((resid - mu) ** 2 / var) * rmask)[j0:j1]))

    def run(start, free, lim, j0=0, j1=None):
        names = list(start)
        fcn = (lambda *v: chi2_spe(dict(zip(names, v)), j0, j1))
        fcn.errordef = Minuit.LEAST_SQUARES
        m = Minuit(fcn, *[start[k] for k in names], name=names)
        for k in names:
            if k in lim:
                m.limits[k] = lim[k]
            m.fixed[k] = k not in free
        m.migrad(ncall=20000)
        if m.valid:
            try:
                m.hesse()
            except Exception:
                pass
        return m, names

    smin = mu_c + spe_gap * p["s0"]
    seed, note = spe_start(data, smin, spe_bin, xr[1])
    if seed is None:
        res["status"] = "no SPE start: " + note
        return res, sp
    vlo = valley(sp, mu_c + p["s0"], seed)
    p.update(mu1=seed, s1=max(0.4 * (seed - vlo), 0.1), n1=max(float(np.sum(resid[sp.x > vlo])), 1.0), f=0.02)
    j0, j1 = sp.sub(vlo, sp.xr[1])
    m, names = run(p, ("mu1", "s1", "n1", "f"),
                   dict(mu1=(max(vlo, smin), seed + 1.5), s1=(0.03, 3.0), n1=(0, 5 * N), f=(0.0, 0.999)), j0, j1)
    p = {k: float(m.values[k]) for k in names}
    res["steps"]["2a_spe"] = dict(p=dict(p), chi2=float(m.fval))
    log.info("[2a spe   ] start %.3f (%s), fit %.3f..%.3f: mu1=%.4f s1=%.4f N_spe=%.0f N_2pe=%.0f chi2 %.0f",
             seed, note, sp.edges[j0], sp.edges[j1], p["mu1"], p["s1"], p["n1"], p["f"] * p["n1"], m.fval)
    lim = dict(mu1=(p["mu1"] - 0.5, p["mu1"] + 0.5), s1=(0.5 * p["s1"], 1.5 * p["s1"]), n1=(0, 5 * N),
               f=(0.0, 0.999), w1=(0.0, w_max))
    best = None
    for w0 in sorted({min(w, 0.9 * w_max) for w in (0.02, 0.1, 0.3)}):
        mm, names = run(dict(p, w1=w0), ("mu1", "s1", "n1", "f", "w1"), lim)
        if best is None or mm.fval < best[0].fval:
            best = (mm, names)
    m, names = best
    p = {k: float(m.values[k]) for k in names}
    e = {k: float(m.errors[k]) for k in names}
    tot = pedh + sum(spe_comp(sp, p).values())
    c2, ndf = chi2_ndf(sp.counts[rmask], tot[rmask], 5)
    res["steps"]["final"] = dict(p=dict(p), err=e, ped=pedh, chi2=c2, ndf=ndf, chi2_resid=float(m.fval))
    at = ["w_spe"] if p["w1"] > 0.98 * w_max else []
    log.info("[2b spe+bs] mu1=%.4f+-%.4f s1=%.4f w_spe=%.4f+-%.4f N_spe=%.0f N_2pe=%.0f | chi2 resid %.0f, "
             "full (q > mu_c) chi2/ndf %.0f/%d%s", p["mu1"], e["mu1"], p["s1"], p["w1"], e["w1"], p["n1"],
             p["f"] * p["n1"], m.fval, c2, ndf, ("  AT THE LIMIT: " + ",".join(at)) if at else "")

    step = p["mu1"] - mu_c
    n2 = p["f"] * p["n1"]
    n0 = float(pedh.sum())
    ntot = n0 + p["n1"] + n2
    occ = -np.log(n0 / ntot) if 0 < n0 < ntot else np.nan
    # model-independent numbers of the light part
    light = resid * rmask
    res.update(status="ok" if m.valid else "fit not valid",
               ped_mean=mu_c, ped_mean_fit=mu_fit, ped_sigma=g["s0"], pedw_sigma=g["sw"], w_ped=g["wp"],
               ped2g_chi2=g["chi2"], ped2g_ndf=g["ndf"], ped1g_sigma=g["s_single"], ped1g_chi2=g["chi2_single"],
               ped1g_ndf=g["ndf_single"], ped_yield=n0,
               light_yield=float(light.sum()), light_mean=float(np.sum(light * (sp.x - mu_c)) / max(light.sum(), 1)),
               spe_mean=p["mu1"], spe_mean_err=e["mu1"], spe_sigma=p["s1"], spe_sigma_err=e["s1"],
               pe2_mean=mu_c + 2 * step, pe2_sigma=float(np.sqrt(g["s0"] ** 2 + 4 * (p["s1"] - g["s0"]) ** 2)),
               spe_yield=p["n1"], spe_gauss_yield=p["n1"] * (1 - p["w1"]), bs_s0_yield=p["n1"] * p["w1"], pe2_yield=n2,
               w_spe=p["w1"], w_spe_err=e["w1"], at_limit=",".join(at),
               pe2_over_spe=p["f"], pe2_over_spe_err=e["f"],
               occupancy=occ, pe2_over_spe_poisson=occ / 2.0 if np.isfinite(occ) else np.nan,
               occupancy_counting=-np.log(n0 / N) if 0 < n0 < N else np.nan,
               spe_charge_step=step, spe_charge_step_err=e["mu1"],
               gain_pedestal_subtracted=step / E_CHARGE_PC, gain_pedestal_subtracted_err=e["mu1"] / E_CHARGE_PC,
               gain_light_mean=None, resolution=p["s1"] / step * 100 if step > 0 else np.nan,
               chi2=c2, ndf=ndf, chi2_resid=float(m.fval), fit_valid=bool(m.valid))
    # gain from the mean light charge per PE (model independent): mean charge / mean number of PE
    res["gain_light_mean"] = (float(np.sum(light * (sp.x - mu_c))) / (occ * N)) / E_CHARGE_PC if occ > 0 else np.nan
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    i0, i1 = sp.sub(mu_c, p["mu1"])
    jv = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["valley"] = float(sp.x[jv])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[jv]) if c[jv] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, axs = plt.subplots(2, 2, figsize=(13, 9))
    st = res["steps"]
    n = sp.counts
    k = n > 0
    if "1_ped" in st:
        ax = axs[0, 0]
        ped = st["1_ped"]["ped"]
        g = st["1_ped"]["g"]
        ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
        ax.step(sp.x, ped, where="mid", color=COL["ped"], lw=1.2, label="pedestal = data mirrored at mu_c")
        mu = st["1_ped"]["p"]["mu0"]
        e = sp.edges
        c2g = st["1_ped"]["p"]["n0"] * ((1 - g["wp"]) * np.diff(ndtr((e - mu) / g["s0"])) +
                                         g["wp"] * np.diff(ndtr((e - mu) / g["sw"])))
        ax.plot(sp.x, c2g, color="#9b59b6", lw=1, ls="--", label="2-Gaussian description")
        ax.axvline(mu, color="#c22a2a", lw=0.8, ls=":")
        ax.set_yscale("log")
        ax.set_ylim(0.5, max(n.max(), 1) * 3)
        ax.set_xlim(sp.xr[0], 2.0)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=7.5, loc="lower center")
        ax.set_title("step 1: mirrored pedestal (bins {} quanta)".format(res.get("bin_quanta")), fontsize=10.5, loc="left")
        ax.text(0.97, 0.95, "mu_c {:.4f} pC  N_ped {:.0f}\n2G: core {:.4f} wide {:.4f} w {:.4f}\n2G chi2/ndf {:.0f}/{}  "
                "(1G {:.0f}/{})".format(mu, ped.sum(), g["s0"], g["sw"], g["wp"], g["chi2"], g["ndf"], g["chi2_single"],
                                        g["ndf_single"]), transform=ax.transAxes, ha="right", va="top", fontsize=8)
    if "final" in st:
        p = st["final"]["p"]
        ped = st["final"]["ped"]
        comp = spe_comp(sp, p)
        ax = axs[0, 1]
        resid = n - ped
        rm = sp.x > p["mu0"]
        ax.errorbar(sp.x[rm], resid[rm], yerr=np.sqrt(np.maximum(n[rm] + ped[rm], 1)), fmt=".", ms=2, lw=0.6,
                    color="#0b0b0b", label="data - mirrored pedestal")
        for c, v in comp.items():
            ax.plot(sp.x[rm], v[rm], color=COL[c], lw=1.2, label=LAB[c])
        ax.plot(sp.x[rm], sum(comp.values())[rm], color=COL["total"], lw=1.5, label="SPE + BS + 2PE")
        ax.axhline(0, color="#898781", lw=0.8)
        top = max(np.max(sum(comp.values())[rm]) * 1.5, 10)
        ax.set_ylim(-0.25 * top, top)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=7.5, loc="upper right")
        ax.set_title("step 2: data - pedestal, SPE + BS + 2PE", fontsize=10.5, loc="left")
        ax.text(0.03, 0.95, "mu_spe {:.3f}  sigma {:.3f} pC\nw_spe {:.4f}\nN_spe {:.0f}  N_2pe {:.0f}".format(
            p["mu1"], p["s1"], p["w1"], p["n1"], p["f"] * p["n1"]), transform=ax.transAxes, va="top", fontsize=8.5)
        ax = axs[1, 0]
        ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
        ax.step(sp.x, ped, where="mid", color=COL["ped"], lw=1.0, label=LAB["ped"])
        for c, v in comp.items():
            ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
        ax.plot(sp.x, ped + sum(comp.values()), color=COL["total"], lw=1.3, label="total")
        ax.set_yscale("log")
        ax.set_ylim(0.5, max(n.max(), 1) * 3)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=7, loc="lower left", ncol=2)
        ax.set_title("full", fontsize=10.5, loc="left")
        ax.text(0.97, 0.95, "chi2/ndf (q > mu_c) {:.0f}/{}".format(st["final"]["chi2"], st["final"]["ndf"]),
                transform=ax.transAxes, ha="right", va="top", fontsize=9)
        ax = axs[1, 1]
        tot = ped + sum(comp.values())
        ok = rm & (tot > 0.5)
        ax.errorbar(sp.x[ok], (n[ok] - tot[ok]) / np.sqrt(np.maximum(n[ok] + ped[ok], 1)), fmt=".", ms=2,
                    color="#0b0b0b")
        ax.axhline(0, color="#c22a2a", ls=":", lw=1)
        ax.set_ylim(-6, 6)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.set_ylabel("(data - fit) / sigma")
        ax.set_title("residual (q > mu_c)", fontsize=10.5, loc="left")
    for ax in axs[1]:
        ax.set_xlabel("charge (pC)")
    fig.suptitle(title, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


def plot_final(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(8.5, 7.5), sharex=True, gridspec_kw=dict(height_ratios=(3, 1)))
    st = res["steps"].get("final")
    n = sp.counts
    k = n > 0
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    if st:
        p, ped = st["p"], st["ped"]
        comp = spe_comp(sp, p)
        ax.step(sp.x, ped, where="mid", color=COL["ped"], lw=1.0, label=LAB["ped"])
        for c, v in comp.items():
            ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
        tot = ped + sum(comp.values())
        ax.plot(sp.x, tot, color=COL["total"], lw=1.3, label="total")
        ax.text(0.97, 0.95, "\n".join([
            "gain (ped. subtr.) = {:.3e}".format(res["gain_pedestal_subtracted"]),
            "gain (mean light charge / occupancy) = {:.3e}".format(res["gain_light_mean"]),
            "SPE = {:.3f} +- {:.3f} pC, sigma {:.3f}".format(res["spe_mean"], res["spe_mean_err"], res["spe_sigma"]),
            "ped centre {:.4f} pC (mirrored), N_ped {:.0f}".format(res["ped_mean"], res["ped_yield"]),
            "w_spe {:.4f}".format(res["w_spe"]),
            "N_2pe/N_spe = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf (q > mu_c) = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.5)
        rm = (sp.x > p["mu0"]) & (tot > 0.5)
        ar.errorbar(sp.x[rm], (n[rm] - tot[rm]) / np.sqrt(np.maximum(n[rm] + ped[rm], 1)), fmt=".", ms=2,
                    color="#0b0b0b")
    ar.axhline(0, color="#c22a2a", ls=":", lw=1)
    ar.set_ylim(-6, 6)
    ar.grid(True, color="#e1e0d9", lw=0.6)
    ar.set_ylabel("(data - fit) / sigma")
    ax.set_yscale("log")
    ax.set_ylim(0.5, max(n.max(), 1) * 3)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.legend(fontsize=7.5, loc="lower left", ncol=2)
    ax.set_title(title, fontsize=10)
    ax.set_ylabel("events / {:.4f} pC".format(sp.bw))
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
