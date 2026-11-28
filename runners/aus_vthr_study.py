#!/usr/bin/env python3
"""
AUS study: FIXED pulse-start threshold for the charge window + charge fit with N_BS / N_SPE <= 0.1.

  python3 runners/aus_vthr_study.py \\
      --input-dir /disk03/hk04/precalib/production/aus/caendigi/scan_20261108_235816/EM5370-B/wavesave_theta0_phi0 \\
      --out work9

For every threshold V in --vthr (default 1.0, 1.2, ..., 3.0 mV) and ALL events (--nevent 0):
  raw2root   PMT channel: PulseStart = rising edge of the largest pulse above V mV (--edge max) or the first
             crossing (--edge first); charge = sum V in [PS - 10, PS + 50) x 2 ns / 50 Ohm.
             Events without a crossing (pedestal): same window at the median PulseStart of the events with a
             pulse (--nohit-ps, determined once at the largest V) -> PulseCharge kept, HasPulse = 0.
             Trigger (ch0) and SiPM (ch1): as before (NSIGMA x baseline sigma).
             -> <out>/root/vthr<V>mV/output_<point>.root   (same branches as aus_raw2root.py)
  charge     --model bslim (work9): uap/fit/aus_charge_bslim.py  1 pedestal -> 2 SPE (2PE position fixed)
                                    -> 3 2PE amplitude -> 4 backscatter with N_BS / N_SPE <= --bs-max (0.1)
             --model bs3   (work10): uap/fit/aus_charge_bs3.py  1 pedestal -> 2 SPE + 2PE -> 3 three BS
                                    (SPE-ped, 2PE-SPE, 2PE-ped), N_s0/N_spe, N_2s/N_2pe, N_20/N_2pe <= --bs-max
             --model emg   (work11): uap/fit/aus_charge_emg.py  ped / SPE / 2PE as EMG (positive tail),
                                    1 pedestal -> 2 SPE + 2PE -> 3 BS SPE-ped (N_s0/N_spe <= --bs-max)
             --model lowq  (work12): uap/fit/aus_charge_lowq.py  N_spe[(1-w_spe) G + w_spe EMG_s0] + 2PE alike,
                                    w_spe, w_2pe <= --bs-max; 1 pedestal -> 2 SPE + 2PE -> 3 low-charge EMG
             --model ped2  (work13): uap/fit/aus_charge_ped2.py  N_ped[(1-w_ped) G + w_ped G_wide]
                                    + N_spe[(1-w_spe) G + w_spe EMG_s0] + N_2pe G, w_spe <= --bs-max
             --model ebs   (work14): uap/fit/aus_charge_ebs.py  N_ped G + N_spe[(1-w_spe) G + w_spe EMG] + N_2pe G
                                    + N_s0 BS(SPE-ped); w_spe <= --w-max, N_s0/N_spe <= --bs-max
             --model wbs   (work15): uap/fit/aus_charge_wbs.py  N_ped G + N_spe[(1-w_spe) G + w_spe BS] + N_2pe G,
                                    w_spe <= --w-max; 1 pedestal -> 2 SPE + 2PE -> 3 + BS part, all free
             --model p2bs  (work16): uap/fit/aus_charge_p2bs.py  N_ped[(1-w_ped) G + w_ped G_wide]
                                    + N_spe[(1-w_spe) G + w_spe BS] + N_2pe G
             --model fit1  (work18): uap/fit/aus_charge_fit1.py  pedestal shape from the pedestal window (core + wide),
                                    N_ped, w_ped fitted; SPE G + BS + 2PE on data - pedestal (chi2, data variance)
             --model fit2  (work19): uap/fit/aus_charge_fit2.py  pedestal core + wide fitted on [-1, 0] pC only and
                                    extrapolated; SPE G + BS + 2PE on data - pedestal; + charge/vthr<V>mV_pedneg.png
             --model fit3  (work20): uap/fit/aus_charge_fit3.py  pedestal = data mirrored at its centre (no model),
                                    2-Gaussian description of it as a diagnostic, SPE G + BS + 2PE on data - pedestal;
                                    model-independent occupancy (counting) and gain (mean light charge / occupancy)
             --model fit4  (work21): uap/fit/aus_charge_fit4.py  as fit3, pedestal centre = least left/right asymmetry,
                                    2PE = SPE (x) SPE convolution, gain = (mu_spe - mu_c)/e, centre systematics;
                                    + charge/vthr<V>mV_ped2g.png (mirrored pedestal, 1 and 2 Gaussian fits)
                                    + charge/vthr<V>mV_ped2gtotal.png (full spectrum, pedestal = its 2G fit)
             -> <out>/charge/vthr<V>mV_steps.png, vthr<V>mV.png, all_vthr.png
                                    (fit4: all_vthr_mirror.png and all_vthr_fit.png instead of all_vthr.png)
  timing     delta t = PulseStartInterp(PMT) - PulseStartInterp(trigger), events with a pulse
             -> <out>/timing/delta_t_all.png (+ runners/aus_root2csv.py --kind timing per V unless --no-emg:
                CSV / logs in <out>/emg/vthr<V>mV/, its PNGs copied to <out>/timing/vthr<V>mV_<name>.png)
  valley     events with --valley LO,HI pC (default 0.4,1.0): delta t (1D) and charge vs delta t (2D, colour =
             events) -> <out>/summary/vthr<V>mV_valley_dt.png, vthr<V>mV_valley_dt2d.png, vthr<V>mV_dt2d_all.png,
             valley_dt_all.png, valley_prompt_fraction.png, <out>/valley_summary.csv
             (--valley-only: only these, with the existing ROOT files; no charge / EMG fit)
  pedwin     --pedwin-only: charge in FIXED windows of the same length (60 samples), the same baseline
             (first 40 samples), all events, PMT channel:  "light" = [PS_med - 10, PS_med + 50) (laser),
             "pre" = [PS_med - 80, PS_med - 20) and "post" = [PS_med + 150, PS_med + 210) (no laser light);
             each fitted in --pedwin-range (default -1,1.2 pC) with ONE pedestal Gaussian and with core + wide
             Gaussians -> <out>/summary/pedwin_charge.png, pedwin_<window>_fit.png, <out>/pedwin_summary.csv
  Every PNG is directly in <out>/charge, <out>/timing, <out>/summary (no sub-folders).
  summary    <out>/vthr_summary.csv and <out>/summary/*.png  (gain, SPE sigma, resolution, N_BS/N_SPE,
             N_2PE/N_SPE vs Poisson, occupancy, P/V, chi2/ndf, pulse fraction, delta t peak / FWHM, TTS)
"""
import argparse
import logging
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import aus_raw2root as r2r  # noqa: E402
import importlib  # noqa: E402
import shutil  # noqa: E402

logging.basicConfig(level=logging.INFO, format="[%(asctime)s][vthr][%(levelname)s] %(message)s")
log = logging.getLogger("vthr")
DT_NS = 2.0
QQ = 0.5 * (2000.0 / 16384.0) * DT_NS / 50.0     # charge quantum [pC]: (S60 - 1.5 S40) is a multiple of 0.5 ADC


def align(lo, hi, bw, on=True):
    """range and bin width on the charge quanta: bw = integer x QQ, edges at half quanta"""
    if not on:
        return (lo, hi), bw
    nq = max(1, int(round(bw / QQ)))
    lo2 = (np.floor(lo / QQ) - 0.5) * QQ
    nb = int(np.ceil((hi - lo2) / (nq * QQ)))
    return (lo2, lo2 + nb * nq * QQ), nq * QQ


PTAG = False      # --production: 1.6 mV -> "vthr1p6mV" (no "." in file names)
PREFIX = ""       # --production: every PNG name starts with "<point>_"


def vtag(v):
    t = "vthr{:.1f}mV".format(v)
    return t.replace(".", "p") if PTAG else t


def fn(name):
    """PNG / file name in the output folders (production: point prefix)"""
    return PREFIX + name


def make_vthr_roots(chans, pch, vlist, roots, nevent=0, nsigma=2.2, chunk=20000, edge="max", nohit_ps=None):
    """raw waveN.dat -> one ROOT file per fixed PMT threshold (same branches as aus_raw2root.py):
    PMT PulseStart = rising edge of the largest pulse above V mV, charge window [PS - 10, PS + 50);
    events without a crossing: window at nohit_ps (default: median PulseStart at the largest V), HasPulse = 0.
    Other channels (trigger, SiPM, other PMT): NSIGMA x baseline sigma as in aus_raw2root.py.
    Returns {V: fraction of events with a pulse}, nohit_ps."""
    import uproot
    t0 = time.time()
    raw = {}
    for ch, p in chans.items():
        raw[ch], rl, n_all = r2r.read_dat(p, nevent, lazy=True)
        log.info("ch%d: %s  %d events (file %d), record %d samples", ch, p.name, raw[ch].shape[0], n_all, rl)
    n = min(x.shape[0] for x in raw.values())
    chunks = range(0, n, chunk)

    def run(ch, **kw):
        parts = [r2r.process_channel(np.asarray(raw[ch][i:i + chunk]), ch, nsigma, **kw)[0] for i in chunks]
        return {k: np.concatenate([q[k] for q in parts])[:n] for k in parts[0]}

    other = {ch: run(ch) for ch in chans if ch != pch}       # trigger, SiPM, other PMT: as before
    nohit = nohit_ps
    if nohit is None:
        d = r2r.process_channel(np.asarray(raw[pch][:chunk]), pch, nsigma, thr_mv=max(vlist), edge=edge)[0]
        ps = d["PulseStart"][np.isfinite(d["PulseStart"])]
        nohit = float(np.median(ps)) if ps.size else 100.0
    log.info("events without a pulse: charge window at PulseStart = %.0f samples (%.0f ns)", nohit, nohit * DT_NS)
    frac = {}
    for v in vlist:
        d = run(pch, thr_mv=v, edge=edge, nohit_ps=int(round(nohit)))
        Path(roots[v]).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(roots[v]) + ".part")
        with uproot.recreate(str(tmp)) as f:
            for ch, dd in sorted({**other, pch: d}.items()):
                dd = {k: np.asarray(x, dtype=np.float64) for k, x in dd.items()}
                t = f.mktree("Tree_CH{}".format(ch), {k: np.float64 for k in dd})
                t.extend(dd)
        tmp.replace(roots[v])                                  # complete file only
        frac[v] = float(np.mean(d["HasPulse"] > 0))
        log.info("V = %.1f mV: pulse found in %.2f %% of the events -> %s  (%.0f s)", v, 100 * frac[v], roots[v],
                 time.time() - t0)
    return frac, nohit


def pmt_channel(input_dir, chans, given):
    if given:
        return int(given)
    wd = Path(input_dir)
    pt = wd.name.replace("wavesave_", "")
    scan_pmt = wd.parent
    cfg = Path(str(scan_pmt).replace("/caendigi/", "/processed/").replace("/hkelec/", "/processed/")) / "configs" / \
        "{}_raw2root.yaml".format(pt)
    if cfg.exists():
        m = re.search(r"^pmt_ch:\s*(\d+)", cfg.read_text(), re.M)
        if m:
            log.info("PMT channel %s from %s", m.group(1), cfg)
            return int(m.group(1))
    c = 5 if 5 in chans else 3
    log.warning("PMT channel not given and no %s -> ch%d (give --pmt-ch)", cfg, c)
    return c


def stats_dt(dt):
    dt = dt[np.isfinite(dt)]
    if dt.size < 50:
        return np.nan, np.nan
    lo, hi = np.percentile(dt, [0.5, 99.5])
    h, e = np.histogram(dt, bins=np.arange(lo, hi + 0.25, 0.25))
    hs = np.convolve(h, np.ones(3) / 3, mode="same")
    k = int(np.argmax(hs))
    half = hs[k] / 2
    l, r = k, k
    while l > 0 and hs[l] > half:
        l -= 1
    while r < len(hs) - 1 and hs[r] > half:
        r += 1
    c = 0.5 * (e[1:] + e[:-1])
    return float(c[k]), float(c[r] - c[l])


def r2r_fit_center(x, pk, sig):
    from uap.fit.aus_charge_steps import fit_pedestal
    r = fit_pedestal(np.asarray(x), pk, sig, 1.0)
    return r["mean"] if r else pk


def pedwin_study(a, wd, chans, pch, serial, point, scan, out, vlist):
    """charge of fixed windows (laser / no laser), single vs double pedestal Gaussian"""
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from uap.fit import aus_charge_p2bs as m

    raw, rl, n_all = r2r.read_dat(chans[pch], a.nevent, lazy=True)
    n = raw.shape[0]
    (p0, p1), _ = r2r.pedestal_window(pch, rl)
    mv = 2000.0 / 16384.0
    pol = r2r.POLARITY.get(pch, +1)
    d = r2r.process_channel(np.asarray(raw[:a.chunk]), pch, a.nsigma, thr_mv=max(vlist), edge=a.edge)[0]
    ps = d["PulseStart"][np.isfinite(d["PulseStart"])]
    P = int(round(float(np.median(ps)))) if ps.size else rl // 2
    L = 60
    auto = {"pre": P - 80, "light": P - 10, "post": P + 150}
    wins = {}
    for w in a.pedwin.replace(" ", "").split(","):
        st = auto.get(w, None) if not w.lstrip("-").isdigit() else int(w)
        name = w if w in auto else "s{}".format(st)
        if st is None or st < p1 or st + L > rl:
            log.warning("pedestal window %s = [%s, %s) outside [%d, %d) (baseline %d..%d, record %d) -> skipped",
                        name, st, None if st is None else st + L, p1, rl, p0, p1, rl)
            continue
        wins[name] = st
    log.info("PMT ch%d, record %d samples, baseline [%d, %d), laser PulseStart median %d -> windows %s (length %d)",
             pch, rl, p0, p1, P, {k: (v, v + L) for k, v in wins.items()}, L)
    q = {k: [] for k in wins}
    for i in range(0, n, a.chunk):
        adc = np.asarray(raw[i:i + a.chunk], dtype=np.float64)
        v = pol * (adc - adc[:, p0:p1].mean(axis=1)[:, None]) * mv
        for k, st in wins.items():
            q[k].append(v[:, st:st + L].sum(axis=1) * DT_NS / 50.0)
    q = {k: np.concatenate(x) for k, x in q.items()}

    fr, _ = align(*(float(x) for x in a.pedwin_range.split(",")), a.bw, not a.no_align)
    from uap.fit import aus_charge_fit3 as f3
    rows = []
    for k, x in q.items():
        sp = m.Spectrum(x, fr, a.bw)
        xin = x[(x >= fr[0]) & (x <= fr[1])]
        mu, sg = float(np.median(xin)), 1.4826 * float(np.median(np.abs(xin - np.median(xin))))
        base = dict(mu0=mu, s0=sg, muw=mu + 0.5 * sg, sw=2.5 * sg, wp=0.0, n0=float(xin.size),
                    mu1=fr[1] + 10, s1=0.5, n1=0.0, f=0.0, w1=0.0)
        p1_, e1_, q1_ = m.minuit_fit(sp, base, ("mu0", "s0", "n0"),
                                     dict(mu0=(mu - sg, mu + sg), s0=(0.3 * sg, 3 * sg), n0=(0, 2 * xin.size)))
        best = None
        for wp0, mw0, sw0 in ((0.01, mu + 1.5 * sg, 2.7 * sg), (0.05, mu, 1.5 * sg), (0.003, mu + 2 * sg, 3 * sg)):
            st = dict(p1_, muw=mw0, sw=sw0, wp=wp0)
            r_ = m.minuit_fit(sp, st, ("mu0", "s0", "muw", "sw", "wp", "n0"),
                              dict(mu0=(mu - sg, mu + sg), s0=(0.3 * sg, 3 * sg), muw=(mu - 2 * sg, mu + 6 * sg),
                                   sw=(1.2 * p1_["s0"], 8 * p1_["s0"]), wp=(0.0, 0.5), n0=(0, 2 * xin.size)))
            if best is None or r_[2]["chi2"] < best[2]["chi2"]:
                best = r_
        p2_, e2_, q2_ = best
        s4 = p1_["mu0"] + 4 * p1_["s0"]
        row = dict(window=k, start=wins[k], stop=wins[k] + L, n_events=int(x.size), n_in_range=int(xin.size),
                   single_mu=p1_["mu0"], single_sigma=p1_["s0"], single_chi2=q1_["chi2"], single_ndf=q1_["ndf"],
                   double_core_mu=p2_["mu0"], double_core_sigma=p2_["s0"], double_wide_mu=p2_["muw"],
                   double_wide_mu_err=e2_["muw"], double_wide_sigma=p2_["sw"], double_wide_sigma_err=e2_["sw"],
                   double_w=p2_["wp"], double_w_err=e2_["wp"], double_n_wide=p2_["wp"] * p2_["n0"],
                   double_chi2=q2_["chi2"], double_ndf=q2_["ndf"], delta_chi2=q1_["chi2"] - q2_["chi2"],
                   n_above_4sigma_to_1p4=int(np.sum((x > s4) & (x <= 1.4))), n_above_1p4=int(np.sum(x > 1.4)),
                   frac_above_4sigma_to_1p4=float(np.mean((x > s4) & (x <= 1.4))))
        # mirror test: data mirrored at the pedestal centre, excess on the right side
        qs = f3.QSpectrum(x, (-1.5, 2.0), max(1, int(round(a.bw / QQ))))
        pk = float(qs.x[int(np.argmax(qs.counts))])
        pf = r2r_fit_center(x, pk, p1_["s0"])
        c2q = int(np.rint(2 * pf / QQ))
        pedf, rightf = f3.mirror(qs, c2q)
        pedm = qs.rebin(pedf)
        exc = qs.counts - pedm
        mu_c = 0.5 * c2q * QQ
        sel = (qs.x > mu_c + 3 * p1_["s0"]) & (qs.x <= 1.4)
        sel2 = (qs.x > mu_c + 0.5 * qs.bw) & (qs.x <= mu_c + 3 * p1_["s0"])
        row.update(mirror_center=mu_c, mirror_excess_3sig_1p4=float(exc[sel].sum()),
                   mirror_excess_3sig_1p4_err=float(np.sqrt(np.sum(qs.counts[sel] + pedm[sel]))),
                   mirror_excess_0_3sig=float(exc[sel2].sum()),
                   mirror_excess_0_3sig_err=float(np.sqrt(np.sum(qs.counts[sel2] + pedm[sel2]))),
                   n_right_3sig_1p4=float(qs.counts[sel].sum()))
        log.info("[pedwin %-5s] mirror at %.5f pC: excess (data - mirror) in (mu+3s, 1.4] = %.0f +- %.0f of %.0f, "
                 "in (mu, mu+3s] = %.0f +- %.0f", k, mu_c, row["mirror_excess_3sig_1p4"],
                 row["mirror_excess_3sig_1p4_err"], row["n_right_3sig_1p4"], row["mirror_excess_0_3sig"],
                 row["mirror_excess_0_3sig_err"])
        fig, (ax, ar) = plt.subplots(2, 1, figsize=(9, 7), sharex=True, gridspec_kw=dict(height_ratios=(3, 1.4)))
        kk = qs.counts > 0
        ax.errorbar(qs.x[kk], qs.counts[kk], yerr=np.sqrt(qs.counts[kk]), fmt=".", ms=2, lw=0.6, color="#0b0b0b",
                    label="data")
        ax.step(qs.x, pedm, where="mid", color="#898781", lw=1.2, label="data mirrored at the centre")
        ax.set_yscale("log")
        ax.set_ylim(0.5, max(qs.counts.max(), 1) * 3)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        ax.legend(fontsize=9)
        ax.set_title("{}  {}  {}   window {} [{}, {})   mirror test".format(serial, point, scan, k, wins[k],
                                                                             wins[k] + L), fontsize=10)
        rmask = qs.x > mu_c
        ar.errorbar(qs.x[rmask], exc[rmask], yerr=np.sqrt(np.maximum(qs.counts[rmask] + pedm[rmask], 1)), fmt=".",
                    ms=2, color="#0b0b0b")
        ar.axhline(0, color="#c22a2a", ls=":", lw=1)
        ar.set_ylabel("data - mirror")
        ar.set_xlabel("charge (pC)")
        ar.grid(True, color="#e1e0d9", lw=0.6)
        lim = max(5 * np.sqrt(np.median(np.maximum(qs.counts[rmask & (qs.x < 1.4)], 1))), 20)
        ar.set_ylim(-lim, lim)
        fig.tight_layout()
        fig.savefig(out / "summary" / fn("pedwin_{}_mirror.png".format(k)), dpi=110)
        plt.close(fig)
        rows.append(row)
        log.info("[pedwin %-5s] [%d,%d) single: mu %.4f s %.4f chi2/ndf %.0f/%d | double: core %.4f/%.4f wide %.3f/%.3f "
                 "w %.4f (%.0f ev) chi2/ndf %.0f/%d | events %.3f..1.4 pC: %d, >1.4 pC: %d", k, wins[k], wins[k] + L,
                 p1_["mu0"], p1_["s0"], q1_["chi2"], q1_["ndf"], p2_["mu0"], p2_["s0"], p2_["muw"], p2_["sw"], p2_["wp"],
                 row["double_n_wide"], q2_["chi2"], q2_["ndf"], s4, row["n_above_4sigma_to_1p4"], row["n_above_1p4"])
        fig, axs = plt.subplots(2, 2, figsize=(13, 8), sharex=True, gridspec_kw=dict(height_ratios=(3, 1)))
        for j, (pp, qq, lab) in enumerate(((p1_, q1_, "single pedestal Gaussian"), (p2_, q2_, "core + wide Gaussian"))):
            ax, ar = axs[0, j], axs[1, j]
            m.draw(ax, sp, dict(p=pp, q=qq), "1_ped", text=False)
            ax.set_title("{}  [{}, {})  {}".format(k, wins[k], wins[k] + L, lab), fontsize=10, loc="left")
            ax.text(0.97, 0.95, "core {:.4f}/{:.4f} pC\nwide {:.3f}/{:.3f} pC  w {:.4f}\nchi2/ndf {:.0f}/{}".format(
                pp["mu0"], pp["s0"], pp["muw"], pp["sw"], pp["wp"], qq["chi2"], qq["ndf"]) if j else
                "mu {:.4f}  sigma {:.4f} pC\nchi2/ndf {:.0f}/{}".format(pp["mu0"], pp["s0"], qq["chi2"], qq["ndf"]),
                transform=ax.transAxes, ha="right", va="top", fontsize=9)
            m.residual(ar, sp, dict(p=pp, q=qq))
            ar.set_xlabel("charge (pC)")
        fig.suptitle("{}  {}  {}   pedestal window {} ({} events)".format(serial, point, scan, k, x.size), fontsize=12)
        fig.tight_layout(rect=(0, 0, 1, 0.96))
        fig.savefig(out / "summary" / fn("pedwin_{}_fit.png".format(k)), dpi=110)
        plt.close(fig)

    df = pd.DataFrame(rows)
    df.insert(0, "point", point)
    df.insert(0, "serial", serial)
    df.insert(0, "scan", scan)
    df.to_csv(out / "pedwin_summary.csv", index=False)
    fig, ax = plt.subplots(figsize=(9, 5.5))
    cols = {"pre": "#2a78d6", "light": "#c22a2a", "post": "#1baa6b"}
    for k, x in q.items():
        ax.hist(x, bins=np.arange(-1.0, 6.0 + a.bw, a.bw), histtype="step", lw=1.2, color=cols.get(k, "#898781"),
                label="{} [{}, {})".format(k, wins[k], wins[k] + L))
    ax.set_yscale("log")
    ax.set_xlabel("charge in the window (pC)")
    ax.set_ylabel("events / {:g} pC".format(a.bw))
    ax.set_title("{}  {}  {}   fixed windows, same baseline".format(serial, point, scan), fontsize=10)
    ax.legend(fontsize=9)
    ax.grid(True, color="#e1e0d9", lw=0.6)
    fig.tight_layout()
    fig.savefig(out / "summary" / fn("pedwin_charge.png"), dpi=110)
    plt.close(fig)
    log.info("-> %s", out / "pedwin_summary.csv")
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-dir", required=True, help=".../wavesave_thetaX_phiY")
    ap.add_argument("--out", required=True, help="output directory (e.g. work9)")
    ap.add_argument("--vthr", default="1.0,1.2,1.4,1.6,1.8,2.0,2.2,2.4,2.6,2.8,3.0", help="thresholds [mV]")
    ap.add_argument("--nevent", type=int, default=0, help="events (0 = all)")
    ap.add_argument("--pmt-ch", default=None, help="PMT channel (default: configs/<point>_raw2root.yaml, else 5/3)")
    ap.add_argument("--serial", default=None, help="PMT serial (default: name of the PMT folder)")
    ap.add_argument("--edge", choices=["max", "first"], default="max",
                    help="max: rising edge of the largest pulse above V (default, as the vcut file); first: first crossing")
    ap.add_argument("--nohit-ps", type=float, default=None, help="window position [samples] of events without a pulse "
                    "(default: median PulseStart of the pulses at the largest V)")
    ap.add_argument("--nsigma", type=float, default=2.2, help="trigger / SiPM PulseStart threshold (sigma)")
    ap.add_argument("--chunk", type=int, default=20000)
    ap.add_argument("--xr", default="-1,6", help="charge fit range [pC]")
    ap.add_argument("--bw", type=float, default=8 * QQ,
                    help="charge fit bin width [pC], rounded to an integer number of charge quanta "
                         "(QQ = 0.00244 pC; default 8 QQ = 0.0195 pC)")
    ap.add_argument("--no-align", action="store_true",
                    help="do not put the bins on the charge quanta (old behaviour: 0.02 pC from -1 pC gives a "
                         "+-12 %% bin-to-bin pattern)")
    ap.add_argument("--model", choices=["bslim", "bs3", "emg", "lowq", "ped2", "ebs", "wbs", "p2bs", "fit1", "fit2", "fit3", "fit4"], default="bslim",
                    help="bslim: one BS, 4 steps (work9);  bs3: three BS components, 3 steps (work10);  "
                         "emg: EMG peaks (positive tails) + BS SPE-ped, 3 steps (work11);  "
                         "lowq: Gaussian peaks + low-charge EMG parts of SPE / 2PE, w <= --bs-max (work12);  "
                         "ped2: pedestal core + wide Gaussian, SPE + low-charge EMG (w_spe <= --bs-max), 2PE (work13);  "
                         "ebs: pedestal + SPE (Gaussian + low-charge EMG, w_spe <= --w-max) + 2PE + BS (N_s0/N_spe <= --bs-max) (work14);  "
                         "wbs: pedestal + SPE (Gaussian + BS part, w_spe <= --w-max) + 2PE (work15);  "
                         "p2bs: pedestal core + wide + SPE (Gaussian + BS part, w_spe <= --w-max) + 2PE (work16);  "
                         "fit1: pedestal shape (core + wide) from the pedestal window, N_ped / w_ped fitted, "
                         "SPE + BS + 2PE on data - pedestal (work18);  "
                         "fit2: pedestal core + wide fitted on the negative side only (q < --fit2-neg-hi), "
                         "extrapolated, SPE + BS + 2PE on data - pedestal (work19);  "
                         "fit3: pedestal = data mirrored at its centre, SPE + BS + 2PE on data - pedestal (work20);  "
                         "fit4: fit3 with the centre of least asymmetry (+- 1 half quantum as systematics) and "
                         "2PE = SPE * SPE convolution (work21)")
    ap.add_argument("--fit2-neg-hi", type=float, default=0.0, help="fit2: pedestal fitted for q < this [pC] (default 0)")
    ap.add_argument("--fit2-tie-mu", action="store_true", help="fit2: mu_wide = mu_core (5 pedestal parameters)")
    ap.add_argument("--pedshape-csv", default=None,
                    help="fit1: pedwin_summary.csv with the pedestal shape (row --pedshape-window); "
                         "default: made now from the raw data -> <out>/pedwin_summary.csv")
    ap.add_argument("--pedshape-window", default="pre", help="fit1: pedestal window of the shape (default pre)")
    ap.add_argument("--fit1-ped-hi", type=float, default=1.0,
                    help="fit1: N_ped / w_ped fitted from the range start to mu_core + N sigma_core (default 1)")
    ap.add_argument("--w-max", type=float, default=0.1, help="ebs, wbs, p2bs: upper limit of w_spe (0.999 = none)")
    ap.add_argument("--bs-max", type=float, default=0.1, help="upper limit of every N_BS / N_peak ratio")
    ap.add_argument("--spe-gap", type=float, default=3.0, help="SPE start searched above ped + N sigma")
    ap.add_argument("--spe-up", type=float, default=1.0, help="step 2 SPE fit up to mu1 + N s1")
    ap.add_argument("--no-emg", action="store_true", help="no EMG timing fit (aus_root2csv.py --kind timing)")
    ap.add_argument("--pmt-twin", type=float, default=100.0)
    ap.add_argument("--reuse-root", action="store_true", help="use existing ROOT files in <out>/root/")
    ap.add_argument("--valley", default="0.4,1.0", help="valley charge range LO,HI [pC] for the delta t plots")
    ap.add_argument("--pedwin-only", action="store_true",
                    help="only the pedestal-window study (raw data, no ROOT / charge fit), see above")
    ap.add_argument("--pedwin", default="pre,light,post",
                    help="windows: pre, light, post or start samples (comma separated), length 60 samples")
    ap.add_argument("--pedwin-range", default="-1,1.2", help="fit range [pC] of the pedestal-window fits")
    ap.add_argument("--production", action="store_true",
                    help="automatic analysis: existing ROOT files only (--root-template), thresholds as 1p6mV, "
                         "PNG names <point>_..., no plots with the threshold on the x axis")
    ap.add_argument("--root-template", default=None,
                    help="ROOT file per threshold, e.g. <pmt-dir>/outputs_{tag}/output_{point}.root "
                         "({tag} = vthr1p6mV with --production)")
    ap.add_argument("--valley-only", action="store_true",
                    help="only the valley delta t plots (existing ROOT files, no charge / EMG fit)")
    a = ap.parse_args()
    global PTAG, PREFIX
    if a.production:
        PTAG = True
        a.reuse_root = True

    import uproot
    import pandas as pd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    bsl = importlib.import_module("uap.fit.aus_charge_" + a.model)
    vlist = [float(x) for x in a.vthr.replace(" ", "").split(",") if x]
    wd = Path(a.input_dir)
    point = wd.name.replace("wavesave_", "")
    if a.production:
        PREFIX = point + "_"
    serial = a.serial or wd.parent.name
    scan = wd.parent.parent.name
    out = Path(a.out).resolve()
    for d in (("charge", "timing", "summary", "emg") if a.production else ("root", "charge", "timing", "summary", "emg")):
        (out / d).mkdir(parents=True, exist_ok=True)
    xr, a.bw = align(*(float(x) for x in a.xr.split(",")), a.bw, not a.no_align)
    log.info("charge histograms: %.5f .. %.5f pC, bin %.6f pC (%s)", xr[0], xr[1], a.bw,
             "{:.0f} charge quanta, edges at half quanta".format(a.bw / QQ) if not a.no_align else "not aligned")
    chans = r2r.find_channels(wd)
    pch = pmt_channel(wd, chans, a.pmt_ch)
    log.info("%s / %s / %s  PMT ch%d  thresholds %s mV  events %s  -> %s", scan, serial, point, pch, vlist,
             a.nevent or "all", out)

    if a.pedwin_only:
        pedwin_study(a, wd, chans, pch, serial, point, scan, out, vlist)
        print("VTHR_STUDY_DONE", out)
        return
    pedshape = None
    if a.model == "fit1" and not a.valley_only:
        import pandas as pd
        if a.pedshape_csv:
            prow = pd.read_csv(a.pedshape_csv)
            prow = prow[prow["window"] == a.pedshape_window].iloc[0].to_dict()
        else:
            a.pedwin = a.pedshape_window
            prow = [r for r in pedwin_study(a, wd, chans, pch, serial, point, scan, out, vlist)
                    if r["window"] == a.pedshape_window][0]
        pedshape = dict(mu_core=float(prow["double_core_mu"]), sigma_core=float(prow["double_core_sigma"]),
                        mu_wide=float(prow["double_wide_mu"]), sigma_wide=float(prow["double_wide_sigma"]),
                        w=float(prow["double_w"]))
        log.info("fit1: pedestal shape from window %s [%s, %s): core %.4f/%.4f wide %.4f/%.4f (w %.5f)",
                 a.pedshape_window, prow.get("start"), prow.get("stop"), pedshape["mu_core"], pedshape["sigma_core"],
                 pedshape["mu_wide"], pedshape["sigma_wide"], pedshape["w"])

    # ---------------------------------------------------------------- raw2root, every threshold
    roots = {v: out / "root" / vtag(v) / "output_{}.root".format(point) for v in vlist}
    if a.root_template:
        roots = {v: Path(a.root_template.format(tag=vtag(v), point=point)) for v in vlist}
    if a.valley_only:
        a.reuse_root = True
        missing = [str(p) for p in roots.values() if not p.exists()]
        if missing:
            sys.exit("--valley-only: ROOT file(s) missing: " + ", ".join(missing))
    if a.production and not all(p.exists() for p in roots.values()):
        sys.exit("--production: ROOT file(s) missing: " + ", ".join(str(p) for p in roots.values() if not p.exists()))
    if not (a.reuse_root and all(p.exists() for p in roots.values())):
        make_vthr_roots(chans, pch, vlist, roots, a.nevent, a.nsigma, a.chunk, a.edge, a.nohit_ps)

    # ---------------------------------------------------------------- valley events: delta t
    vlo, vhi = (float(x) for x in a.valley.split(","))
    vrows, vdts = [], {}

    def valley_plots(v, q, dt, has):
        """q, dt (ns, NaN without a pulse), has: per event"""
        sel = (q >= vlo) & (q <= vhi)
        dv = dt[sel & np.isfinite(dt)]
        vdts[v] = dv
        alld = dt[np.isfinite(dt)]
        peak, fwhm = stats_dt(alld)
        half = max(5.0, 1.5 * fwhm) if np.isfinite(fwhm) else 5.0
        prompt = np.abs(dv - peak) <= half if np.isfinite(peak) else np.zeros(dv.size, bool)
        r = dict(vthr_mV=v, valley_lo_pC=vlo, valley_hi_pC=vhi, valley_n=int(sel.sum()),
                 valley_n_pulse=int(dv.size), valley_n_nopulse=int(np.sum(sel & ~(has > 0))),
                 dt_peak_ns=peak, prompt_halfwidth_ns=half, valley_n_prompt=int(prompt.sum()),
                 valley_prompt_fraction=float(prompt.mean()) if dv.size else np.nan)
        vrows.append(r)
        lo, hi = (np.percentile(alld, [0.2, 99.8]) if alld.size else (0.0, 1.0))
        bins = np.arange(lo, hi + 1.0, 1.0)
        tag = "{}  {}  {}  fixed {:.1f} mV".format(serial, point, scan, v)
        # 1D
        fig, ax = plt.subplots(figsize=(9, 5.5))
        ax.hist(alld, bins=bins, histtype="step", color="#898781", lw=1.2,
                weights=np.full(alld.size, dv.size / max(alld.size, 1)), label="all events with a pulse (scaled)")
        ax.hist(dv, bins=bins, histtype="stepfilled", color="#2a78d6", alpha=0.55,
                label="valley {:g}-{:g} pC  ({} with a pulse)".format(vlo, vhi, dv.size))
        if np.isfinite(peak):
            ax.axvspan(peak - half, peak + half, color="#1baa6b", alpha=0.12, lw=0,
                       label="prompt window +-{:.1f} ns".format(half))
        ax.set_yscale("log")
        ax.set_xlabel("delta t = PulseStart(PMT) - PulseStart(trigger)  (ns)")
        ax.set_ylabel("events / 1 ns")
        ax.set_title(tag, fontsize=10)
        ax.text(0.98, 0.97, "valley events {}\n  with a pulse {}\n  without a pulse {}\n  in the prompt window {:.1%}".format(
            r["valley_n"], r["valley_n_pulse"], r["valley_n_nopulse"], r["valley_prompt_fraction"]),
            transform=ax.transAxes, ha="right", va="top", fontsize=9)
        ax.legend(loc="upper left", fontsize=8)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        fig.tight_layout()
        fig.savefig(out / "summary" / fn("{}_valley_dt.png".format(vtag(v))), dpi=110)
        plt.close(fig)
        # 2D: valley only, and the whole charge range
        from matplotlib.colors import LogNorm
        ok = np.isfinite(dt)
        for stem, m, qr, qb in (("valley_dt2d", sel & ok, (vlo, vhi), 0.02), ("dt2d_all", ok, xr, 0.05)):
            fig, ax = plt.subplots(figsize=(9, 6))
            if m.sum():
                h = ax.hist2d(dt[m], q[m], bins=[bins, np.arange(qr[0], qr[1] + qb, qb)], norm=LogNorm(), cmap="viridis")
                fig.colorbar(h[3], ax=ax, label="events")
            if stem == "dt2d_all":
                for y in (vlo, vhi):
                    ax.axhline(y, color="#c22a2a", ls="--", lw=1)
            if np.isfinite(peak):
                for x in (peak - half, peak + half):
                    ax.axvline(x, color="#ffffff", ls=":", lw=1)
            ax.set_xlabel("delta t  (ns)")
            ax.set_ylabel("charge (pC)")
            ax.set_title(tag + ("   valley {:g}-{:g} pC".format(vlo, vhi) if stem == "valley_dt2d" else
                                "   all events with a pulse"), fontsize=10)
            fig.tight_layout()
            fig.savefig(out / "summary" / fn("{}_{}.png".format(vtag(v), stem)), dpi=110)
            plt.close(fig)

    def valley_summary():
        if not vrows:
            return
        vd = pd.DataFrame(vrows)
        vd.insert(0, "point", point)
        vd.insert(0, "serial", serial)
        vd.insert(0, "scan", scan)
        vd.to_csv(out / fn("valley_summary.csv"), index=False)
        if not a.production:                    # no plots with the threshold on the x axis
            fig, ax = plt.subplots(figsize=(7.5, 4.8))
            ax.plot(vd["vthr_mV"], vd["valley_prompt_fraction"], "o-", color="#2a78d6", label="in the prompt window")
            ax.plot(vd["vthr_mV"], vd["valley_n_nopulse"] / vd["valley_n"].clip(lower=1), "s--", color="#898781",
                    label="without a pulse (HasPulse = 0)")
            ax.set_xlabel("fixed PulseStart threshold (mV)")
            ax.set_ylabel("fraction of the valley events ({:g}-{:g} pC)".format(vlo, vhi))
            ax.set_ylim(0, 1.05)
            ax.legend(fontsize=9)
            ax.grid(True, color="#e1e0d9", lw=0.6)
            ax.set_title("{}  {}  {}".format(serial, point, scan), fontsize=10)
            fig.tight_layout()
            fig.savefig(out / "summary" / "valley_prompt_fraction.png", dpi=110)
            plt.close(fig)
        fig, ax = plt.subplots(figsize=(9, 5.5))
        cmap = matplotlib.colormaps["viridis"]
        alls = np.concatenate([x for x in vdts.values() if x.size]) if any(x.size for x in vdts.values()) else np.zeros(1)
        lo, hi = np.percentile(alls, [0.2, 99.8])
        for i, (v, d) in enumerate(sorted(vdts.items())):
            ax.hist(d, bins=np.arange(lo, hi + 1.0, 1.0), histtype="step", lw=1.2,
                    color=cmap(i / max(len(vdts) - 1, 1)), label="{:.1f} mV".format(v))
        ax.set_yscale("log")
        ax.set_xlabel("delta t  (ns)")
        ax.set_ylabel("valley events / 1 ns")
        ax.set_title("{}  {}  {}   valley {:g}-{:g} pC".format(serial, point, scan, vlo, vhi), fontsize=10)
        ax.legend(fontsize=8, ncol=2)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        fig.tight_layout()
        fig.savefig(out / "summary" / fn("valley_dt_all.png"), dpi=110)
        plt.close(fig)

    # ---------------------------------------------------------------- charge fit + timing per threshold
    rows, dts = [], {}
    for v in vlist:
        with uproot.open(str(roots[v])) as f:
            tp = f["Tree_CH{}".format(pch)].arrays(["PulseCharge", "PulseStartInterp", "HasPulse"], library="np")
            tt = f["Tree_CH0"].arrays(["PulseStartInterp"], library="np") if "Tree_CH0" in f else None
        q = tp["PulseCharge"]
        if tt is not None:
            valley_plots(v, q, (tp["PulseStartInterp"] - tt["PulseStartInterp"]) * DT_NS, tp["HasPulse"])
            log.info("V = %.1f mV: valley %g-%g pC  %d events, %d with a pulse, %.1f %% of them in the prompt window",
                     v, vlo, vhi, vrows[-1]["valley_n"], vrows[-1]["valley_n_pulse"],
                     100 * vrows[-1]["valley_prompt_fraction"])
        if a.valley_only:
            continue
        title = "{}  {}  {}  fixed threshold {:.1f} mV  ({} events, {})".format(serial, point, scan, v, q.size,
                                                                                  a.model)
        res, sp = bsl.fit_charge(q, xr=xr, bw=a.bw, spe_gap=a.spe_gap, spe_up=a.spe_up, bs_max=a.bs_max,
                                 w_max=a.w_max,
                                 **(dict(pedshape=pedshape, ped_hi=a.fit1_ped_hi) if a.model == "fit1" else {}),
                                 **(dict(neg_hi=a.fit2_neg_hi, tie_mu=a.fit2_tie_mu) if a.model == "fit2" else {}))
        bsl.plot_steps(res, sp, title, out / "charge" / fn("{}_steps.png".format(vtag(v))))
        bsl.plot_final(res, sp, title, out / "charge" / fn("{}.png".format(vtag(v))))
        row = {"vthr_mV": v, "pulse_fraction": float(np.mean(tp["HasPulse"] > 0))}
        row.update({k: res[k] for k in res if k not in ("steps", "xr")})
        if tt is not None:
            dt = (tp["PulseStartInterp"] - tt["PulseStartInterp"]) * DT_NS
            dt = dt[np.isfinite(dt)]
            dts[v] = dt
            row["dt_peak_ns"], row["dt_fwhm_ns"] = stats_dt(dt)
        if not a.no_emg:
            tdir = out / "emg" / (PREFIX + vtag(v))
            cmd = [sys.executable, str(HERE / "aus_root2csv.py"), "--kind", "timing", "--root", str(roots[v]),
                   "--serial", serial, "--pmt-ch", str(pch), "--pmt-twin", str(a.pmt_twin), "--out", str(tdir)]
            tdir.mkdir(parents=True, exist_ok=True)
            with open(tdir / "timing.log", "w") as lf:
                rc = subprocess.call(cmd, stdout=lf, stderr=subprocess.STDOUT)
            csv = tdir / "csv" / "aus_results.csv"
            for png in sorted(tdir.rglob("*.png")):                 # flat: <out>/timing/vthr<V>mV_<name>.png
                shutil.copy2(png, out / "timing" / fn("{}_{}".format(vtag(v), png.name)))
            if rc == 0 and csv.exists():
                t = pd.read_csv(csv).iloc[-1]
                for c in ("mu", "mu_err", "FWHM_signal", "FWHM", "sig_yield", "sig_err", "late_fraction"):
                    if c in t:
                        row["emg_" + c] = t[c]
            else:
                log.warning("V = %.1f mV: EMG timing fit failed (see %s)", v, tdir / "timing.log")
        rows.append(row)
        log.info("V = %.1f mV: %s  gain %.3e  SPE %.3f pC  N_BS(SPE)/N_SPE or w_spe %.3f  N_2PE/N_SPE %.4f (Poisson %.4f)  P/V %.2f",
                 v, res.get("status"), res.get("gain_pedestal_subtracted", np.nan), res.get("spe_mean", np.nan),
                 res.get("bs_over_spe", res.get("bs_s0_over_spe", res.get("w_spe", np.nan))), res.get("pe2_over_spe", np.nan),
                 res.get("pe2_over_spe_poisson", np.nan), res.get("peak_to_valley", np.nan))

    valley_summary()
    if a.valley_only:
        log.info("-> %s", out / "valley_summary.csv")
        print("VTHR_STUDY_DONE", out)
        return
    df = pd.DataFrame(rows)
    df.insert(0, "point", point)
    df.insert(0, "serial", serial)
    df.insert(0, "scan", scan)
    df.to_csv(out / fn("vthr_summary.csv"), index=False)

    # ---------------------------------------------------------------- summary plots
    def vs(col, ylabel, stem, err=None, ref=None):
        if a.production:                        # no plots with the threshold on the x axis
            return
        if col not in df.columns or not np.isfinite(df[col].astype(float)).any():
            return
        fig, ax = plt.subplots(figsize=(7.5, 4.8))
        y = df[col].astype(float)
        e = df[err].astype(float) if err and err in df.columns else None
        ax.errorbar(df["vthr_mV"], y, yerr=e, fmt="o-", color="#2a78d6", ms=5, lw=1.5, capsize=2, label=ylabel)
        if ref is not None and ref in df.columns:
            ax.plot(df["vthr_mV"], df[ref].astype(float), "s--", color="#898781", ms=4, lw=1, label="Poisson: occupancy / 2")
            ax.legend(fontsize=9)
        if col.startswith("bs_") and "_over_" in col:
            ax.axhline(a.bs_max, color="#c22a2a", ls=":", lw=1)
        ax.set_xlabel("fixed PulseStart threshold (mV)")
        ax.set_ylabel(ylabel)
        ax.set_title("{}  {}  {}".format(serial, point, scan), fontsize=10)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        fig.tight_layout()
        fig.savefig(out / "summary" / "{}.png".format(stem), dpi=110)
        plt.close(fig)

    vs("gain_pedestal_subtracted", "gain (pedestal subtracted)", "gain", "gain_pedestal_subtracted_err")
    vs("spe_mean", "SPE mean (pC)", "spe_mean", "spe_mean_err")
    vs("spe_sigma", "SPE sigma (pC)", "spe_sigma", "spe_sigma_err")
    vs("ped_mean", "pedestal mean (pC)", "ped_mean", "ped_mean_err")
    vs("ped_sigma", "pedestal sigma (pC)", "ped_sigma", "ped_sigma_err")
    vs("ped_tau", "pedestal EMG tau (pC)", "ped_tau", "ped_tau_err")
    vs("spe_tau", "SPE EMG tau (pC)", "spe_tau", "spe_tau_err")
    vs("spe_mu", "SPE EMG mu (Gaussian part) (pC)", "spe_mu", "spe_mu_err")
    vs("w_spe", "w_spe = N_s0 / N_spe", "w_spe", "w_spe_err")
    vs("w_ped", "w_ped (wide pedestal fraction)", "w_ped", "w_ped_err")
    vs("lowq_mu", "SPE low-charge EMG mu (pC)", "lowq_mu", "lowq_mu_err")
    vs("lowq_sigma", "SPE low-charge EMG sigma (pC)", "lowq_sigma", "lowq_sigma_err")
    vs("lowq_tau", "SPE low-charge EMG tau (pC)", "lowq_tau", "lowq_tau_err")
    vs("pedw_sigma", "wide pedestal sigma (pC)", "pedw_sigma", "pedw_sigma_err")
    vs("pedw_mean", "wide pedestal mean (pC)", "pedw_mean", "pedw_mean_err")
    vs("w_2pe", "w_2pe = N_20 / N_2pe", "w_2pe", "w_2pe_err")
    vs("s0_mu", "low-charge EMG mu (pC)", "s0_mu", "s0_mu_err")
    vs("s0_sigma", "low-charge EMG sigma (pC)", "s0_sigma", "s0_sigma_err")
    vs("s0_tau", "low-charge EMG tau (pC)", "s0_tau", "s0_tau_err")
    vs("gain_mean_all", "gain from the mean SPE charge (Gaussian + low-q part)", "gain_mean_all")
    vs("gain", "gain = (mu_spe - mu_c)/e  (stat + centre)", "gain_total", "gain_err_total")
    vs("occupancy", "occupancy  (stat + centre)", "occupancy_total", "occupancy_err_total")
    vs("w_spe", "w_spe  (stat + centre)", "w_spe_total", "w_spe_err_total")
    vs("gain_mean_model", "gain from the mean 1PE charge (model)", "gain_mean_model")
    vs("gain_light_mean", "gain from the mean light charge / occupancy", "gain_light_mean")
    vs("sys_centre_gain", "gain: pedestal-centre systematic", "sys_centre_gain")
    vs("sys_centre_occupancy", "occupancy: pedestal-centre systematic", "sys_centre_occupancy")
    vs("occupancy_counting", "occupancy  -ln(N_ped / N), counting", "occupancy_counting")
    vs("ped2g_chi2", "mirrored pedestal: 2-Gaussian chi2", "ped2g_chi2")
    vs("resolution", "SPE resolution sigma / (SPE - ped) (%)", "resolution")
    vs("bs_over_spe", "N_BS / N_SPE", "bs_over_spe", "bs_over_spe_err")
    vs("bs_s0_over_spe", "N_BS(SPE-ped) / N_SPE", "bs_s0_over_spe", "bs_s0_over_spe_err")
    vs("bs_2s_over_2pe", "N_BS(2PE-SPE) / N_2PE", "bs_2s_over_2pe", "bs_2s_over_2pe_err")
    vs("bs_20_over_2pe", "N_BS(2PE-ped) / N_2PE", "bs_20_over_2pe", "bs_20_over_2pe_err")
    vs("pe2_over_spe", "N_2PE / N_SPE", "pe2_over_spe", ref="pe2_over_spe_poisson")
    vs("occupancy", "occupancy  -ln(N_ped / N)", "occupancy")
    vs("peak_to_valley", "peak / valley", "peak_to_valley")
    if "chi2" in df.columns:
        df["chi2_ndf"] = df["chi2"] / df["ndf"]
        vs("chi2_ndf", "chi2 / ndf (step 4)", "chi2_ndf")
    vs("pulse_fraction", "fraction of events with a pulse", "pulse_fraction")
    vs("dt_peak_ns", "delta t peak (ns)", "dt_peak")
    vs("dt_fwhm_ns", "delta t FWHM, histogram (ns)", "dt_fwhm")
    vs("emg_mu", "arrival time, EMG mu (ns)", "emg_mu", "emg_mu_err")
    vs("emg_FWHM_signal", "TTS, FWHM of the prompt EMG (ns)", "emg_tts")
    vs("emg_sig_yield", "prompt EMG yield", "emg_yield", "emg_sig_err")

    if dts:
        fig, ax = plt.subplots(figsize=(9, 5.5))
        allv = np.concatenate(list(dts.values()))
        lo, hi = np.percentile(allv, [0.5, 99.5]) if allv.size else (0, 1)
        cmap = matplotlib.colormaps["viridis"]
        for i, (v, dt) in enumerate(sorted(dts.items())):
            ax.hist(dt, bins=np.arange(lo, hi + 0.5, 0.5), histtype="step", lw=1.2,
                    color=cmap(i / max(len(dts) - 1, 1)), label="{:.1f} mV".format(v))
        ax.set_yscale("log")
        ax.set_xlabel("delta t = PulseStart(PMT) - PulseStart(trigger)  (ns)")
        ax.set_ylabel("events / 0.5 ns")
        ax.legend(fontsize=8, ncol=2)
        ax.set_title("{}  {}  {}".format(serial, point, scan), fontsize=10)
        ax.grid(True, color="#e1e0d9", lw=0.6)
        fig.tight_layout()
        fig.savefig(out / "timing" / fn("delta_t_all.png"), dpi=110)
        plt.close(fig)

    # all final charge fits on one page
    #   fit4: all_vthr_mirror.png (pedestal = mirrored data) and all_vthr_fit.png (pedestal = its 2G fit)
    sheets = {"all_vthr.png": "{}.png"}
    if a.model == "fit4":
        sheets = {"all_vthr_mirror.png": "{}.png", "all_vthr_fit.png": "{}_ped2gtotal.png"}
        old_sheet = out / "charge" / fn("all_vthr.png")
        if old_sheet.exists():
            old_sheet.unlink()
    for name, pat in sheets.items():
        try:
            from PIL import Image
            ims = [Image.open(out / "charge" / fn(pat.format(vtag(v)))) for v in vlist
                   if (out / "charge" / fn(pat.format(vtag(v)))).exists()]
            w, h = ims[0].size
            nc = min(4, len(ims))
            nr = -(-len(ims) // nc)
            sheet = Image.new("RGB", (w * nc, h * nr), "white")
            for i, im in enumerate(ims):
                sheet.paste(im.convert("RGB"), ((i % nc) * w, (i // nc) * h))
            sheet.save(out / "charge" / fn(name))
        except Exception as exc:
            log.warning("%s: %s", name, exc)
    log.info("-> %s", out / fn("vthr_summary.csv"))
    print("VTHR_STUDY_DONE", out)


if __name__ == "__main__":
    main()
