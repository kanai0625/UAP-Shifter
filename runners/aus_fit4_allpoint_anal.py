#!/usr/bin/env python3
"""
AUS fit4: per-PMT summary of the fixed-threshold analysis (all points, every threshold separately).

  python3 runners/aus_fit4_allpoint_anal.py /disk03/hk04/precalib/production/aus/processed/scan_YYYYMMDD_HHMMSS/<PMT>

Input : <PMT>/fit4/fit4_summary_<PMT>.csv and the PNGs of runners/aus_fit4_point.py (<PMT>/fit4/charge, timing)
Output (<tag> = vthr1p6mV, vthr2p4mV, ...; files named like the old <PMT>/charge, time, allpoints):
  <PMT>/fit4/all_point/
      Q_<tag>_<PMT>.png        x = phi, one line per theta ring  (theta = 0: reference)
      Q_<tag>_map_<PMT>.png    polar map (angle = phi, radius = theta, value written in the marker)
      Q_<tag>_theta_<PMT>.png  x = theta, mean over phi of each ring
        Q = gain               (mu_spe - mu_c) / e in 10^7, error = stat (+) centre syst.
            relative_gain      gain / gain(theta = 0, phi = 0)
            relative_QE        occupancy (mean number of p.e. per event, charge fit) / occupancy(theta = 0, phi = 0)
            relative_QE_timing prompt EMG yield of the timing fit / reference (as the old time/relative_QE)
            TTS                FWHM of the prompt EMG [ns]
            arrival_time       EMG mu [ns]
            late_fraction      N_late / (N_prompt + N_late)
            occupancy, resolution (sigma_spe / mu_spe), w_spe (backscatter fraction), peak_to_valley
      allpoints_charge_<tag>_<PMT>.png        charge fit of every point (4 x 4 per image, _p2 ... above 16)
      allpoints_timing_<tag>_<PMT>.png        timing fit (PMT) of every point
      allpoints_sipm_timing_<tag>_<PMT>.png   timing fit (SiPM) of every point (if the timing fit made one)
      fit4_allpoint_<PMT>.csv                 every point and threshold + relative_* columns
  <PMT>/fit4/ped_fit/
      <point>_<tag>_ped2g.png                 pedestal of every point: mirrored data, 1-Gaussian and 2-Gaussian fit
      allpoints_ped_<tag>_<PMT>.png           the same for every point (3 x 5 per image)
      ped_mean / ped_sigma / pedw_sigma / w_ped / ped1g_chi2ndf / ped2g_chi2ndf  _<tag>[_map|_theta]_<PMT>.png
      ped_fit_<PMT>.csv                       point, theta, phi, vthr, centre, core sigma, wide sigma, w, chi2 / ndf
Last line: FIT4_ALLPOINT_DONE <PMT> <points>
"""
import argparse
import logging
import re
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import aus_merge_plot as mp  # noqa: E402

logging.basicConfig(level=logging.INFO, format="[%(asctime)s][fit4_allpoint][%(levelname)s] %(message)s")
log = logging.getLogger("fit4_allpoint")
PT_RE = re.compile(r"^theta(-?\d+)_phi(-?\d+)$")
CELL_IN = (4.8, 3.6)
MONTAGE_DPI = 150


def vtag(v):
    return "vthr{:.1f}mV".format(float(v)).replace(".", "p")


def montage(items, title, out_stem, ncol=4, nrow=4):
    """items = [(label, png or None)], 4 x 4 per image"""
    from PIL import Image
    per = ncol * nrow
    for old in Path(str(out_stem)).parent.glob(Path(str(out_stem)).name + "_p*.png"):
        old.unlink()
    pages = [items[i:i + per] for i in range(0, len(items), per)] or [[]]
    made = []
    for ip, page in enumerate(pages, 1):
        nr = max(1, min(nrow, -(-len(page) // ncol)))
        fig, axs = plt.subplots(nr, ncol, figsize=(ncol * CELL_IN[0], nr * CELL_IN[1] + 0.6), squeeze=False)
        for ax in axs.flat:
            ax.axis("off")
        n_ok = 0
        for ax, (lab, f) in zip(axs.flat, page):
            ax.set_title(lab, fontsize=11, color="#0b0b0b", pad=2)
            if f is None or not Path(f).exists():
                ax.text(0.5, 0.5, "no plot", ha="center", va="center", color="#898781", fontsize=9,
                        transform=ax.transAxes)
                continue
            try:
                im = Image.open(f).convert("RGB")
                im.thumbnail((int(CELL_IN[0] * MONTAGE_DPI * 1.3), int(CELL_IN[1] * MONTAGE_DPI * 1.3)),
                             Image.LANCZOS)
                ax.imshow(np.asarray(im))
                n_ok += 1
            except Exception as exc:
                log.warning("cannot read %s: %s", f, exc)
        fig.suptitle("{}   ({} of {} points{})".format(title, n_ok, len(page),
                     "" if len(pages) == 1 else ", page {}/{}".format(ip, len(pages))), fontsize=16)
        fig.tight_layout(rect=(0, 0, 1, 1 - 0.5 / (nr * CELL_IN[1] + 0.6)), h_pad=1.5, w_pad=0.5)
        o = Path("{}{}.png".format(out_stem, "" if ip == 1 else "_p{}".format(ip)))
        fig.savefig(o, dpi=MONTAGE_DPI)
        plt.close(fig)
        made.append(o.name)
    log.info("montage -> %s", ", ".join(made))


def timing_png(tdir, pt, tag, sipm):
    files = sorted(tdir.glob("{}_{}_*.png".format(pt, tag)))
    if sipm:
        best = [f for f in files if f.name == "{}_{}_sipm_{}.png".format(pt, tag, pt)]
        return (best or [f for f in files if "_sipm" in f.name] or [None])[0]
    best = [f for f in files if f.name == "{}_{}_{}.png".format(pt, tag, pt)]
    return (best or [f for f in files if "_sipm" not in f.name] or [None])[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pmt_dir", help="processed/scan_.../<PMT>")
    ap.add_argument("--grid", default="4x4", help="montage columns x rows per image")
    a = ap.parse_args()
    pd_ = Path(a.pmt_dir)
    serial, scan = pd_.name, pd_.parent.name
    f4 = pd_ / "fit4"
    csvf = f4 / "fit4_summary_{}.csv".format(serial)
    if not csvf.exists():
        sys.exit("no {}".format(csvf))
    ncol, nrow = (int(x) for x in a.grid.lower().split("x"))
    df = pd.read_csv(csvf)
    th_ph = df["point"].astype(str).str.extract(PT_RE)
    df["theta"] = pd.to_numeric(th_ph[0], errors="coerce")
    df["phi"] = pd.to_numeric(th_ph[1], errors="coerce")
    df = df.dropna(subset=["theta", "phi"])
    df = df.drop_duplicates(["point", "vthr_mV"], keep="last")
    ap_dir, pf_dir = f4 / "all_point", f4 / "ped_fit"
    ap_dir.mkdir(exist_ok=True)
    pf_dir.mkdir(exist_ok=True)
    mp.setup(pd_, serial, scan)
    with np.errstate(divide="ignore", invalid="ignore"):
        df["TTS"] = pd.to_numeric(df.get("emg_FWHM_signal", np.nan), errors="coerce")
        df["gain_1e7"] = df["gain"] / 1e7                       # short numbers in the map markers
        df["gain_1e7_err"] = df["gain_err_total"] / 1e7
        df["ped1g_chi2ndf"] = df["ped1g_chi2"] / df["ped1g_ndf"]
        df["ped2g_chi2ndf"] = df["ped2g_chi2"] / df["ped2g_ndf"]
    out_rows, ped_rows = [], []
    for v in sorted(df["vthr_mV"].unique()):
        tag = vtag(v)
        d = df[df["vthr_mV"] == v].sort_values(["theta", "phi"]).reset_index(drop=True)
        ref = mp.ref_index(d)
        if ref is None:
            log.warning("%s: theta = 0 not analysed yet -> relative values are NaN", tag)
        mp.relative(d, mp.col(d, "gain"), mp.col(d, "gain_err_total"), ref, "relative_gain")
        mp.relative(d, mp.col(d, "occupancy"), mp.col(d, "occupancy_err_total"), ref, "relative_QE")
        mp.relative(d, mp.col(d, "emg_sig_yield"), mp.col(d, "emg_sig_err"), ref, "relative_QE_timing")
        lab = "  fit4, fixed threshold {:g} mV".format(v)
        S = [("gain_1e7", "gain_1e7_err", "Gain  (mu_spe - mu_c) / e  [10^7]", "Gain" + lab, "gain", False),
             ("relative_gain", "relative_gain_err", "Relative gain", "Relative gain" + lab, "relative_gain", True),
             ("relative_QE", "relative_QE_err", "Relative QE  (occupancy / reference)",
              "Relative QE (charge-fit occupancy)" + lab, "relative_QE", True),
             ("relative_QE_timing", "relative_QE_timing_err", "Relative QE  (prompt EMG yield / reference)",
              "Relative QE (timing-fit prompt yield)" + lab, "relative_QE_timing", True),
             ("TTS", "", "TTS FWHM (ns)", "TTS (FWHM of the prompt EMG)" + lab, "TTS", False),
             ("emg_mu", "emg_mu_err", "Arrival time (ns)  [EMG mu]", "Arrival time" + lab, "arrival_time", False),
             ("emg_late_fraction", "", "Late-pulse fraction", "Late-pulse fraction" + lab, "late_fraction", False),
             ("occupancy", "occupancy_err_total", "Occupancy  (mean p.e. per event)", "Occupancy" + lab,
              "occupancy", False),
             ("resolution", "", "SPE resolution  sigma_spe / mu_spe", "SPE resolution" + lab, "resolution", False),
             ("w_spe", "w_spe_err_total", "Backscatter fraction w", "Backscatter fraction" + lab, "w_spe", False),
             ("peak_to_valley", "", "Peak / valley", "Peak to valley" + lab, "peak_to_valley", False)]
        for y, e, yl, what, stem, rel in S:
            mp.plot_set(ap_dir, d, y, e, yl, what, "{}_{}".format(stem, tag), rel)
        P = [("ped_mean", "", "Pedestal centre c (pC)", "Pedestal centre (mirror)" + lab, "ped_mean", False),
             ("ped_sigma", "", "Pedestal core sigma (pC)", "Pedestal core sigma (2G fit)" + lab, "ped_sigma", False),
             ("pedw_sigma", "", "Pedestal wide sigma (pC)", "Pedestal wide sigma (2G fit)" + lab, "pedw_sigma",
              False),
             ("w_ped", "", "Pedestal wide fraction", "Pedestal wide fraction (2G fit)" + lab, "w_ped", False),
             ("ped1g_chi2ndf", "", "chi2 / ndf (1 Gaussian)", "Pedestal 1G fit chi2/ndf" + lab, "ped1g_chi2ndf",
              False),
             ("ped2g_chi2ndf", "", "chi2 / ndf (2 Gaussians)", "Pedestal 2G fit chi2/ndf" + lab, "ped2g_chi2ndf",
              False)]
        for y, e, yl, what, stem, rel in P:
            mp.plot_set(pf_dir, d, y, e, yl, what, "{}_{}".format(stem, tag), rel)
        pts = list(d["point"])
        labels = ["theta {:g}  phi {:g}".format(t, p) for t, p in zip(d["theta"], d["phi"])]
        montage([(l, f4 / "charge" / "{}_{}.png".format(p, tag)) for l, p in zip(labels, pts)],
                "{}  charge fit (fit4, {:g} mV), all points  ({})".format(serial, v, scan),
                ap_dir / "allpoints_charge_{}_{}".format(tag, serial), ncol, nrow)
        montage([(l, timing_png(f4 / "timing", p, tag, False)) for l, p in zip(labels, pts)],
                "{}  timing fit (PMT, {:g} mV), all points  ({})".format(serial, v, scan),
                ap_dir / "allpoints_timing_{}_{}".format(tag, serial), ncol, nrow)
        sip = [(l, timing_png(f4 / "timing", p, tag, True)) for l, p in zip(labels, pts)]
        if any(f for _, f in sip):
            montage(sip, "{}  timing fit (SiPM, {:g} mV), all points  ({})".format(serial, v, scan),
                    ap_dir / "allpoints_sipm_timing_{}_{}".format(tag, serial), ncol, nrow)
        # pedestal 1G / 2G fit of every point
        for p in pts:
            src = f4 / "charge" / "{}_{}_ped2g.png".format(p, tag)
            if src.exists():
                shutil.copy2(src, pf_dir / src.name)
        montage([(l, f4 / "charge" / "{}_{}_ped2g.png".format(p, tag)) for l, p in zip(labels, pts)],
                "{}  pedestal: mirrored data, 1G and 2G fit ({:g} mV), all points  ({})".format(serial, v, scan),
                pf_dir / "allpoints_ped_{}_{}".format(tag, serial), 3, 5)    # wide (1G | 2G) plots: 3 per row
        out_rows.append(d)
        ped_rows.append(d[[c for c in ("point", "theta", "phi", "vthr_mV", "ped_mean", "ped_mean_fit", "ped_sigma",
                                       "pedw_sigma", "w_ped", "ped1g_sigma", "ped1g_chi2", "ped1g_ndf",
                                       "ped2g_chi2", "ped2g_ndf", "sys_centre_n_ped") if c in d.columns]])
    pd.concat(out_rows).to_csv(ap_dir / "fit4_allpoint_{}.csv".format(serial), index=False)
    pd.concat(ped_rows).to_csv(pf_dir / "ped_fit_{}.csv".format(serial), index=False)
    print("FIT4_ALLPOINT_DONE {} {}".format(serial, df["point"].nunique()))


if __name__ == "__main__":
    main()
