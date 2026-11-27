"""
AUS charge fit "fit4" (work21): mirrored pedestal with an optimised centre, SPE response with a backscatter
part, 2PE = SPE (x) SPE (convolution).

Notation  x = q - mu_c (charge above the pedestal centre),  G(x; a, s) Gaussian pdf,  Phi = normal cdf
  sigma_c          pedestal core width (2-Gaussian fit of the mirrored pedestal)
  m = mu_spe - mu_c   SPE peak above the pedestal,    sigma_spe = width of the measured SPE Gaussian
  delta^2 = sigma_spe^2 - sigma_c^2                  (width of the multiplication itself)
SPE signal (no electronics noise):
  s(x) = (1 - w) G(x; m, delta) + w U(x),   U(x) = 1/m for 0 <= x <= m (backscatter: flat from 0 to m)
n-PE response (n signals + pedestal noise):  S_n = s * s * ... * s (n times) * G(0, sigma_c)
  S_1(x) = (1 - w) G(x; m, sigma_spe)
           + w / m [ Phi(x / sigma_c) - Phi((x - m) / sigma_c) ]
  S_2(x) = (1 - w)^2 G(x; 2m, sqrt(sigma_c^2 + 2 delta^2))
           + 2 w (1 - w) / m [ Phi((x - m) / sigma_spe) - Phi((x - 2m) / sigma_spe) ]
           + w^2 (T * G(0, sigma_c))(x),   T = U * U = triangle on [0, 2m]: x/m^2 (x <= m), (2m - x)/m^2 (x > m)
     (T * G)(x) = I(0, m; 0, 1/m^2) + I(m, 2m; 2/m, -1/m^2),
     I(a, b; al, be)(x) = (al + be x) [Phi((x - a)/sc) - Phi((x - b)/sc)] + be sc [phi((x - a)/sc) - phi((x - b)/sc)]
Charge spectrum:
  f(q) = P_ped(q) [mirrored data]  +  N_spe S_1(q - mu_c)  +  N_2pe S_2(q - mu_c)
  N_2pe = r N_spe (r < 1, free: compared with the Poisson value occupancy / 2),  w free (0 .. W_MAX)
  Each S_n is normalised inside the fit range.  chi2 on data - pedestal with variance n + mirror, q > mu_c.

Pedestal centre: the half-quantum c that minimises the asymmetry
  A(c) = sum_{|q - c| < 2 sigma} (n(q) - n(2c - q))^2 / (n(q) + n(2c - q))      (one-quantum histogram)
  The fit is repeated with c +- one half quantum: the changes are the "centre" systematic errors.
Gain = (mu_spe - mu_c) / e = m / e   (mu_c ~ 0; mu_spe itself is also written).
Errors: stat = HESSE of the SPE fit; N_ped stat: N_ped = 2 L + C, var = 4 L (1 - L/N) + C (binomial split);
        occupancy stat from N_ped, N_spe and N_2pe/N_spe; centre = max change for c +- one half quantum;
        *_err_total = sqrt(stat^2 + centre^2)  (gain, occupancy, w_spe, N_ped).
Mean charge of one PE (model): (1 - w) m + w m / 2.
"""

import logging

import numpy as np
from scipy.special import ndtr
from scipy.stats import norm

from uap.fit.aus_charge_fit3 import QQ, QSpectrum, mirror, ped_2g, COL
from uap.fit.aus_charge_p2bs import chi2_ndf, valley
from uap.fit.aus_charge_steps import fit_pedestal, spe_start

log = logging.getLogger("fit4")
E_CHARGE_PC = 1.602176634e-7
LAB = {"ped": "pedestal (mirrored data)", "spe": "1PE Gaussian part", "bs": "1PE backscatter part",
       "pe2": "2PE = SPE * SPE"}


def _I(x, a, b, al, be, sc):
    za, zb = (x - a) / sc, (x - b) / sc
    return (al + be * x) * (ndtr(za) - ndtr(zb)) + be * sc * (norm.pdf(za) - norm.pdf(zb))


def responses(xf, m, s_spe, s_c, w):
    """S_1 parts and S_2 on the fine grid xf (= q - mu_c), pdf values (not normalised to the range)"""
    m = max(m, 1e-3)
    d2 = max(s_spe ** 2 - s_c ** 2, 1e-8)
    g1 = norm.pdf(xf, m, s_spe)
    u1 = (ndtr(xf / s_c) - ndtr((xf - m) / s_c)) / m
    gg = norm.pdf(xf, 2 * m, np.sqrt(s_c ** 2 + 2 * d2))
    gu = (ndtr((xf - m) / s_spe) - ndtr((xf - 2 * m) / s_spe)) / m
    tt = _I(xf, 0.0, m, 0.0, 1.0 / m ** 2, s_c) + _I(xf, m, 2 * m, 2.0 / m, -1.0 / m ** 2, s_c)
    s2 = (1 - w) ** 2 * gg + 2 * w * (1 - w) * gu + w ** 2 * tt
    return g1, u1, s2


class Model:
    def __init__(self, sp, mu_c, s_c):
        self.sp, self.mu_c, self.s_c = sp, mu_c, s_c
        self.xf = (sp.j0 + np.arange(sp.nb * sp.nq)) * QQ - mu_c          # fine grid, one quantum

    def comp(self, p):
        g1, u1, s2 = responses(self.xf, p["mu1"] - self.mu_c, p["s1"], self.s_c, p["w1"])
        sp = self.sp

        def norm_rebin(f):
            t = f.sum()
            return sp.rebin(f / t) if t > 0 else np.zeros(sp.nb)
        out = {"spe": p["n1"] * (1 - p["w1"]) * norm_rebin(g1),
               "pe2": p["f"] * p["n1"] * norm_rebin(s2)}
        if p["w1"] > 0:
            # the BS part is normalised together with the Gaussian part: S_1 = (1-w) g1 + w u1 as one pdf
            t1 = ((1 - p["w1"]) * g1 + p["w1"] * u1).sum()
            out["spe"] = p["n1"] * sp.rebin((1 - p["w1"]) * g1 / t1)
            out["bs"] = p["n1"] * sp.rebin(p["w1"] * u1 / t1)
        return out


def best_centre(sp, c2_start, sig, span=8):
    """half-quantum centre (2c in quanta) with the smallest left/right asymmetry within +- 2 sigma"""
    f = sp.fine
    j = sp.j0 + np.arange(f.size)
    best = None
    for c2 in range(c2_start - span, c2_start + span + 1):
        d = 2 * j - c2                                   # 2 (j - c) in quanta
        sel = (d > 0) & (np.abs(d) * QQ / 2 < 2 * sig)
        src = c2 - j[sel] - sp.j0
        ok = (src >= 0) & (src < f.size)
        a, b = f[sel][ok], f[src[ok]]
        s = a + b
        A = float(np.sum(np.where(s > 0, (a - b) ** 2 / np.maximum(s, 1), 0.0)))
        if best is None or A < best[1]:
            best = (c2, A, int(ok.sum()))
    return best


def _fit_at(sp, data, c2, spe_gap, spe_bin, w_max, N):
    from iminuit import Minuit
    mu_c = 0.5 * c2 * QQ
    pedf, right_f = mirror(sp, c2)
    pedh = sp.rebin(pedf)
    g = ped_2g(sp, pedf, mu_c)
    mdl = Model(sp, mu_c, g["s0"])
    resid = sp.counts - pedh
    var = np.maximum(sp.counts + sp.rebin(np.where(right_f, pedf, 0.0)), 1.0)
    rmask = sp.x > mu_c + 0.5 * sp.bw

    def chi2(q, j0=0, j1=None):
        j1 = len(sp.counts) if j1 is None else j1
        if q["s1"] <= g["s0"]:
            return 1e300
        mu = sum(mdl.comp(q).values())
        return float(np.sum((((resid - mu) ** 2 / var) * rmask)[j0:j1]))

    def run(start, free, lim, j0=0, j1=None):
        names = list(start)
        fcn = (lambda *v: chi2(dict(zip(names, v)), j0, j1))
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

    seed, note = spe_start(data, mu_c + spe_gap * g["s0"], spe_bin, sp.xr[1])
    if seed is None:
        return None
    vlo = valley(sp, mu_c + g["s0"], seed)
    p = dict(mu1=seed, s1=max(0.4 * (seed - vlo), 1.2 * g["s0"]), n1=max(float(np.sum(resid[sp.x > vlo])), 1.0),
             f=0.02, w1=0.0)
    j0, j1 = sp.sub(vlo, sp.xr[1])
    m, names = run(p, ("mu1", "s1", "n1", "f"), dict(mu1=(vlo, seed + 1.5), s1=(1.01 * g["s0"], 3.0),
                                                     n1=(0, 5 * N), f=(0.0, 0.999)), j0, j1)
    p = {k: float(m.values[k]) for k in names}
    p2a = dict(p, chi2=float(m.fval))
    lim = dict(mu1=(p["mu1"] - 0.6, p["mu1"] + 0.6), s1=(1.01 * g["s0"], 1.5 * p["s1"]), n1=(0, 5 * N),
               f=(0.0, 0.999), w1=(0.0, w_max))
    best = None
    for w0 in sorted({min(w, 0.9 * w_max) for w in (0.02, 0.1, 0.3)}):
        mm, names = run(dict(p, w1=w0), ("mu1", "s1", "n1", "f", "w1"), lim)
        if best is None or mm.fval < best[0].fval:
            best = (mm, names)
    m, names = best
    p = {k: float(m.values[k]) for k in names}
    e = {k: float(m.errors[k]) for k in names}
    comp = mdl.comp(p)
    tot = pedh + sum(comp.values())
    c2_, ndf = chi2_ndf(sp.counts[rmask], tot[rmask], 5)
    return dict(c2=c2, mu_c=mu_c, ped=pedh, pedf=pedf, g=g, mdl=mdl, p=p, e=e, p2a=p2a, chi2=c2_, ndf=ndf,
                chi2_resid=float(m.fval), valid=bool(m.valid), seed=seed, note=note, vlo=vlo, comp=comp)


def _numbers(r, N, sp=None):
    p, e = r["p"], r["e"]
    m = p["mu1"] - r["mu_c"]
    n0 = float(r["ped"].sum())
    n2 = p["f"] * p["n1"]
    ntot = n0 + p["n1"] + n2
    occ = -np.log(n0 / ntot) if 0 < n0 < ntot else np.nan
    out = dict(m=m, n0=n0, n2=n2, occ=occ, gain=m / E_CHARGE_PC, gain_err=e["mu1"] / E_CHARGE_PC,
               mean_pe=(1 - p["w1"]) * m + p["w1"] * m / 2)
    if sp is not None:
        # N_ped = 2 L + C (L: events left of the centre, C: the centre quantum if the centre is on a quantum);
        # L binomial in N  ->  var(N_ped) = 4 L (1 - L/N) + C
        j = sp.j0 + np.arange(sp.fine.size)
        L = float(sp.fine[2 * j < r["c2"]].sum())
        C = float(sp.fine[2 * j == r["c2"]].sum())
        s_n0 = float(np.sqrt(4 * L * (1 - L / N) + C))
        s_occ = float(np.sqrt((s_n0 * (1 / n0 - 1 / ntot)) ** 2 + ((1 + p["f"]) * e["n1"] / ntot) ** 2 +
                              (p["n1"] * e["f"] / ntot) ** 2)) if n0 > 0 else np.nan
        out.update(s_n0=s_n0, s_occ=s_occ, s_occ_counting=s_n0 / n0 if n0 > 0 else np.nan)
    return out


def fit_charge(data, xr=(-1.0, 6.0), bw=0.01953125, spe_gap=3.0, w_max=0.999, spe_bin=0.05, **_):
    data = np.asarray(data, float)
    data = data[np.isfinite(data)]
    nq = max(1, int(round(bw / QQ)))
    sp = QSpectrum(data, xr, nq)
    N = float(sp.counts.sum())
    w_max = 0.999 if w_max is None else w_max
    res = {"n_events": int(N), "xr": sp.xr, "bw": sp.bw, "bin_quanta": nq, "w_max": w_max, "steps": {},
           "model": "fit4"}
    if N < 100:
        res["status"] = "too few events"
        return res, sp
    pk = float(sp.x[int(np.argmax(sp.counts))])
    near = data[np.abs(data - pk) < 0.5]
    sig = max(1.4826 * float(np.median(np.abs(near - pk))) if near.size else 0.1, 1e-3)
    pf = fit_pedestal(data, pk, sig, 1.0)
    mu_fit = pf["mean"] if pf else pk
    c2_best, A, nA = best_centre(sp, int(np.rint(2 * mu_fit / QQ)), sig)
    runs = {k: _fit_at(sp, data, c2_best + k, spe_gap, spe_bin, w_max, N) for k in (0, -1, +1)}
    r = runs[0]
    if r is None:
        res["status"] = "no SPE start"
        return res, sp
    nb = _numbers(r, N, sp)
    p, e, g = r["p"], r["e"], r["g"]
    sysd = {}
    for k in (-1, 1):
        if runs[k] is not None:
            o = _numbers(runs[k], N)
            for q, v in (("gain", o["gain"] - nb["gain"]), ("occupancy", o["occ"] - nb["occ"]),
                         ("w_spe", runs[k]["p"]["w1"] - p["w1"]), ("n_ped", o["n0"] - nb["n0"])):
                sysd[q] = max(sysd.get(q, 0.0), abs(v))
    light = (sp.counts - r["ped"]) * (sp.x > r["mu_c"] + 0.5 * sp.bw)
    res["steps"]["1_ped"] = dict(ped=r["ped"], pedf=r["pedf"], g=g, mu_c=r["mu_c"], asym=A, n_asym=nA)
    res["steps"]["final"] = dict(p=p, e=e, ped=r["ped"], comp=r["comp"], chi2=r["chi2"], ndf=r["ndf"], mu_c=r["mu_c"])
    log.info("[1 ped    ] centre %.5f pC (asymmetry %.1f / %d quanta; Gaussian fit %.5f) N_ped=%.0f | 2G core %.4f "
             "wide %.4f w %.5f chi2/ndf %.0f/%d (1G %.0f/%d)", r["mu_c"], A, nA, mu_fit, nb["n0"], g["s0"], g["sw"],
             g["wp"], g["chi2"], g["ndf"], g["chi2_single"], g["ndf_single"])
    log.info("[2  spe   ] mu_spe=%.4f+-%.4f (m %.4f) sigma_spe=%.4f w=%.4f+-%.4f N_spe=%.0f N_2pe=%.0f (r %.4f, "
             "Poisson %.4f) | chi2/ndf (q > mu_c) %.0f/%d | centre syst: gain %.2e occ %.5f w %.4f",
             p["mu1"], e["mu1"], nb["m"], p["s1"], p["w1"], e["w1"], p["n1"], nb["n2"], p["f"], nb["occ"] / 2,
             r["chi2"], r["ndf"], sysd.get("gain", np.nan), sysd.get("occupancy", np.nan), sysd.get("w_spe", np.nan))
    occ_c = -np.log(nb["n0"] / N) if 0 < nb["n0"] < N else np.nan
    res.update(status="ok" if r["valid"] else "fit not valid",
               ped_mean=r["mu_c"], ped_mean_fit=mu_fit, ped_asymmetry=A, ped_sigma=g["s0"], pedw_sigma=g["sw"],
               w_ped=g["wp"], ped2g_chi2=g["chi2"], ped2g_ndf=g["ndf"], ped1g_sigma=g["s_single"],
               ped1g_chi2=g["chi2_single"], ped1g_ndf=g["ndf_single"], ped_yield=nb["n0"],
               spe_mean=p["mu1"], spe_mean_err=e["mu1"], spe_charge_step=nb["m"], spe_charge_step_err=e["mu1"],
               spe_sigma=p["s1"], spe_sigma_err=e["s1"], spe_delta=float(np.sqrt(max(p["s1"] ** 2 - g["s0"] ** 2, 0))),
               w_spe=p["w1"], w_spe_err=e["w1"], at_limit="w_spe" if p["w1"] > 0.98 * w_max else "",
               spe_yield=p["n1"], spe_gauss_yield=p["n1"] * (1 - p["w1"]), bs_s0_yield=p["n1"] * p["w1"],
               pe2_yield=nb["n2"], pe2_over_spe=p["f"], pe2_over_spe_err=e["f"],
               occupancy=nb["occ"], pe2_over_spe_poisson=nb["occ"] / 2.0, occupancy_counting=occ_c,
               gain=nb["gain"], gain_err=nb["gain_err"], gain_pedestal_subtracted=nb["gain"],
               gain_pedestal_subtracted_err=nb["gain_err"], gain_mu_spe_raw=p["mu1"] / E_CHARGE_PC,
               mean_pe_charge_model=nb["mean_pe"], gain_mean_model=nb["mean_pe"] / E_CHARGE_PC,
               gain_light_mean=(float(np.sum(light * (sp.x - r["mu_c"]))) / (nb["occ"] * N)) / E_CHARGE_PC
               if nb["occ"] > 0 else np.nan,
               sys_centre_gain=sysd.get("gain", np.nan), sys_centre_occupancy=sysd.get("occupancy", np.nan),
               sys_centre_w_spe=sysd.get("w_spe", np.nan), sys_centre_n_ped=sysd.get("n_ped", np.nan),
               ped_yield_err_stat=nb["s_n0"], occupancy_err_stat=nb["s_occ"],
               occupancy_counting_err_stat=nb["s_occ_counting"],
               gain_err_total=float(np.hypot(nb["gain_err"], sysd.get("gain", 0.0))),
               occupancy_err_total=float(np.hypot(nb["s_occ"], sysd.get("occupancy", 0.0))),
               w_spe_err_total=float(np.hypot(e["w1"], sysd.get("w_spe", 0.0))),
               ped_yield_err_total=float(np.hypot(nb["s_n0"], sysd.get("n_ped", 0.0))),
               resolution=p["s1"] / nb["m"] * 100 if nb["m"] > 0 else np.nan,
               chi2=r["chi2"], ndf=r["ndf"], chi2_resid=r["chi2_resid"], fit_valid=r["valid"])
    c = np.convolve(sp.counts, np.ones(5) / 5.0, mode="same")
    i0, i1 = sp.sub(r["mu_c"], p["mu1"])
    jv = i0 + int(np.argmin(c[i0:i1])) if i1 > i0 else i0
    jp = sp.sub(p["mu1"] - p["s1"], p["mu1"] + p["s1"])
    res["valley"] = float(sp.x[jv])
    res["peak_to_valley"] = float(np.max(c[jp[0]:jp[1]]) / c[jv]) if c[jv] > 0 else np.nan
    return res, sp


# ----------------------------------------------------------------------------- plots
def _ped2g_model(sp, st):
    g, mu = st["g"], st["mu_c"]
    e = sp.edges
    n0 = st["ped"].sum()
    core = n0 * (1 - g["wp"]) * np.diff(ndtr((e - mu) / g["s0"]))
    wide = n0 * g["wp"] * np.diff(ndtr((e - mu) / g["sw"]))
    return core, wide


def plot_ped2g(res, sp, title, out_png):
    """mirrored pedestal with its 2-Gaussian (and 1-Gaussian) fit and residuals"""
    import matplotlib.pyplot as plt
    st = res["steps"].get("1_ped")
    if not st:
        return
    ped = st["ped"]
    core, wide = _ped2g_model(sp, st)
    g, mu = st["g"], st["mu_c"]
    single = ped.sum() * np.diff(ndtr((sp.edges - mu) / g["s_single"]))
    fig, axs = plt.subplots(2, 2, figsize=(13, 7.5), sharex=True, gridspec_kw=dict(height_ratios=(3, 1.3)))
    k = (ped > 0) & (np.abs(sp.x - mu) < 1.5)
    for j, (lab, mdl, txt) in enumerate((("1 Gaussian", single, "sigma {:.4f} pC\nchi2/ndf {:.0f}/{}".format(
            g["s_single"], g["chi2_single"], g["ndf_single"])),
            ("core + wide Gaussian", core + wide, "core {:.4f}  wide {:.4f} pC  w {:.5f}\nchi2/ndf {:.0f}/{}".format(
                g["s0"], g["sw"], g["wp"], g["chi2"], g["ndf"])))):
        ax, ar = axs[0, j], axs[1, j]
        ax.errorbar(sp.x[k], ped[k], yerr=np.sqrt(ped[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b",
                    label="mirrored pedestal")
        if j:
            ax.plot(sp.x, core, color="#898781", lw=1.1, label="core")
            ax.plot(sp.x, wide, color="#9b59b6", lw=1.1, label="wide")
        ax.plot(sp.x, mdl, color="#c22a2a", lw=1.4, label=lab)
        ax.set_yscale("log")
        ax.set_ylim(0.5, ped.max() * 3)
        ax.set_xlim(mu - 1.5, mu + 1.5)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=8, loc="lower center")
        ax.set_title(lab, fontsize=10.5, loc="left")
        ax.text(0.97, 0.95, "centre {:.5f} pC\n".format(mu) + txt, transform=ax.transAxes, ha="right", va="top",
                fontsize=8.5)
        ok = k & (mdl > 0.5)
        ar.errorbar(sp.x[ok], (ped[ok] - mdl[ok]) / np.sqrt(mdl[ok]), fmt=".", ms=2, color="#0b0b0b")
        ar.axhline(0, color="#c22a2a", ls=":", lw=1)
        ar.set_ylim(-6, 6)
        ar.grid(True, color="#e1e0d9", lw=0.6)
        ar.set_xlabel("charge (pC)")
    axs[1, 0].set_ylabel("(ped - fit) / sqrt(fit)")
    fig.suptitle(title + "   mirrored pedestal", fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(out_png, dpi=110)
    plt.close(fig)


def plot_steps(res, sp, title, out_png):
    import matplotlib.pyplot as plt
    plot_ped2g(res, sp, title, str(out_png).replace("_steps.png", "_ped2g.png"))
    fig, axs = plt.subplots(2, 2, figsize=(13, 9))
    st, fin = res["steps"].get("1_ped"), res["steps"].get("final")
    n = sp.counts
    k = n > 0
    if st:
        ax = axs[0, 0]
        core, wide = _ped2g_model(sp, st)
        ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
        ax.step(sp.x, st["ped"], where="mid", color=COL["ped"], lw=1.2, label="pedestal = mirrored data")
        ax.plot(sp.x, core + wide, color="#9b59b6", lw=1, ls="--", label="2-Gaussian fit of it")
        ax.axvline(st["mu_c"], color="#c22a2a", lw=0.8, ls=":")
        ax.set_yscale("log")
        ax.set_ylim(0.5, max(n.max(), 1) * 3)
        ax.set_xlim(sp.xr[0], 2.0)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=7.5, loc="lower center")
        ax.set_title("step 1: mirrored pedestal (centre: min. asymmetry)", fontsize=10.5, loc="left")
        ax.text(0.97, 0.95, "centre {:.5f} pC  N_ped {:.0f}\n2G chi2/ndf {:.0f}/{}".format(
            st["mu_c"], st["ped"].sum(), st["g"]["chi2"], st["g"]["ndf"]), transform=ax.transAxes, ha="right",
            va="top", fontsize=8)
    if fin:
        p, ped, comp = fin["p"], fin["ped"], fin["comp"]
        rm = sp.x > fin["mu_c"]
        ax = axs[0, 1]
        resid = n - ped
        ax.errorbar(sp.x[rm], resid[rm], yerr=np.sqrt(np.maximum(n[rm] + ped[rm], 1)), fmt=".", ms=2, lw=0.6,
                    color="#0b0b0b", label="data - mirrored pedestal")
        for c, v in comp.items():
            ax.plot(sp.x[rm], v[rm], color=COL[c], lw=1.2, label=LAB[c])
        ax.plot(sp.x[rm], sum(comp.values())[rm], color=COL["total"], lw=1.5, label="1PE + 2PE")
        ax.axhline(0, color="#898781", lw=0.8)
        top = max(np.max(sum(comp.values())[rm]) * 1.5, 10)
        ax.set_ylim(-0.25 * top, top)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=7.5, loc="upper right")
        ax.set_title("step 2: data - pedestal, 1PE (Gaussian + BS) + 2PE (convolution)", fontsize=10, loc="left")
        ax.text(0.03, 0.95, "mu_spe {:.3f}  sigma {:.3f} pC\nw {:.4f}\nN_spe {:.0f}  N_2pe {:.0f}".format(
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
        ax.text(0.97, 0.95, "chi2/ndf (q > mu_c) {:.0f}/{}".format(fin["chi2"], fin["ndf"]), transform=ax.transAxes,
                ha="right", va="top", fontsize=9)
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
    fin = res["steps"].get("final")
    n = sp.counts
    k = n > 0
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    if fin:
        p, ped, comp = fin["p"], fin["ped"], fin["comp"]
        ax.step(sp.x, ped, where="mid", color=COL["ped"], lw=1.0, label=LAB["ped"])
        for c, v in comp.items():
            ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
        tot = ped + sum(comp.values())
        ax.plot(sp.x, tot, color=COL["total"], lw=1.3, label="total")
        st = res["steps"].get("1_ped")
        if st:
            core, wide = _ped2g_model(sp, st)
            ax.plot(sp.x, core + wide, color="#9b59b6", lw=1.0, ls="--", label="pedestal 2G fit")
        ax.text(0.97, 0.95, "\n".join([
            "gain = (mu_spe - mu_c)/e = {:.4e} +- {:.1e} (stat {:.1e}, centre {:.1e})".format(
                res["gain"], res["gain_err_total"], res["gain_err"], res["sys_centre_gain"]),
            "mu_spe {:.4f} pC, sigma {:.3f}, w(BS) {:.4f} +- {:.4f}".format(
                res["spe_mean"], res["spe_sigma"], res["w_spe"], res["w_spe_err_total"]),
            "pedestal centre {:.5f} pC, N_ped {:.0f} +- {:.0f}".format(res["ped_mean"], res["ped_yield"],
                                                                     res["ped_yield_err_total"]),
            "occupancy {:.5f} +- {:.5f} (stat {:.5f}, centre {:.5f})".format(
                res["occupancy"], res["occupancy_err_total"], res["occupancy_err_stat"], res["sys_centre_occupancy"]),
            "N_2pe/N_spe = {:.4f}  (Poisson {:.4f})".format(res["pe2_over_spe"], res["pe2_over_spe_poisson"]),
            "P/V = {:.2f}   chi2/ndf (q > mu_c) = {:.0f}/{}".format(res["peak_to_valley"], res["chi2"], res["ndf"])]),
            transform=ax.transAxes, ha="right", va="top", fontsize=8.3)
        rm = (sp.x > fin["mu_c"]) & (tot > 0.5)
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
    plot_final_ped2g(res, sp, title, str(out_png)[:-4] + "_ped2gtotal.png")


def plot_final_ped2g(res, sp, title, out_png):
    """full spectrum with the pedestal replaced by its 2-Gaussian fit (light components as fitted);
    residuals and chi2 over the whole range, including q < mu_c"""
    import matplotlib.pyplot as plt
    fin, st = res["steps"].get("final"), res["steps"].get("1_ped")
    if not (fin and st):
        return
    n = sp.counts
    k = n > 0
    core, wide = _ped2g_model(sp, st)
    comp = fin["comp"]
    light = sum(comp.values())
    tot = core + wide + light
    tot_m = fin["ped"] + light
    c2, ndf = chi2_ndf(n, tot, 5 + 3)          # 5 light + 3 pedestal-shape parameters (s0, sw, wp)
    lo = sp.x < fin["mu_c"]
    c2_lo, ndf_lo = chi2_ndf(n[lo], tot[lo], 0)
    c2_hi, ndf_hi = chi2_ndf(n[~lo], tot[~lo], 0)
    fig, (ax, ar) = plt.subplots(2, 1, figsize=(8.5, 7.5), sharex=True, gridspec_kw=dict(height_ratios=(3, 1)))
    ax.errorbar(sp.x[k], n[k], yerr=np.sqrt(n[k]), fmt=".", ms=2, lw=0.6, color="#0b0b0b", label="data")
    ax.plot(sp.x, core, color="#898781", lw=1.0, label="pedestal core")
    ax.plot(sp.x, wide, color="#9b59b6", lw=1.0, label="pedestal wide")
    for c, v in comp.items():
        ax.plot(sp.x, v, color=COL[c], lw=1.2, label=LAB[c])
    ax.plot(sp.x, tot, color=COL["total"], lw=1.3, label="total (2G pedestal)")
    ax.plot(sp.x, tot_m, color="#2a6fc2", lw=0.9, ls=":", label="total (mirrored pedestal)")
    g = st["g"]
    ax.text(0.97, 0.95, "\n".join([
        "pedestal = 2G fit of the mirrored pedestal (centre {:.5f} pC)".format(st["mu_c"]),
        "core {:.4f}  wide {:.4f} pC  w {:.5f}   ped chi2/ndf {:.0f}/{}".format(
            g["s0"], g["sw"], g["wp"], g["chi2"], g["ndf"]),
        "light components fixed to the fit4 result",
        "chi2 (all q) {:.0f}/{}   q < mu_c {:.0f}/{}   q > mu_c {:.0f}/{}".format(
            c2, ndf, c2_lo, ndf_lo, c2_hi, ndf_hi)]),
        transform=ax.transAxes, ha="right", va="top", fontsize=8.3)
    ok = tot > 0.5
    ar.errorbar(sp.x[ok], (n[ok] - tot[ok]) / np.sqrt(tot[ok]), fmt=".", ms=2, color="#0b0b0b")
    ar.axhline(0, color="#c22a2a", ls=":", lw=1)
    ar.axvline(st["mu_c"], color="#898781", ls=":", lw=0.8)
    ar.set_ylim(-6, 6)
    ar.grid(True, color="#e1e0d9", lw=0.6)
    ar.set_ylabel("(data - fit) / sqrt(fit)")
    ax.set_yscale("log")
    ax.set_ylim(0.5, max(n.max(), 1) * 3)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    ax.legend(fontsize=7.5, loc="lower left", ncol=2)
    ax.set_title(title + "   (pedestal: 2-Gaussian fit)", fontsize=10)
    ax.set_ylabel("events / {:.4f} pC".format(sp.bw))
    ar.set_xlabel("charge (pC)")
    fig.tight_layout()
    fig.savefig(out_png, dpi=110)
    plt.close(fig)
    res["ped2gtotal_chi2"], res["ped2gtotal_ndf"] = c2, ndf
