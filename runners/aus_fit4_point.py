#!/usr/bin/env python3
"""
AUS charge + timing fit of one point for the automatic analysis (the work21 analysis at fixed thresholds).

  python3 runners/aus_fit4_point.py \\
      --pmt-dir /disk03/hk04/precalib/production/aus/processed/scan_20261108_235816/EM5370-B \\
      --raw-dir /disk03/hk04/precalib/production/aus/caendigi/scan_20261108_235816/EM5370-B \\
      --point theta0_phi0 --vthr 1.6,2.4
  python3 runners/aus_fit4_point.py --pmt-dir <...> --merge-only        # only fit4/fit4_summary_<PMT>.csv

Input : <pmt-dir>/outputs_vthr1p6mV/output_<point>.root, outputs_vthr2p4mV/...   (runners/aus_raw2root_vthr.py)
Fit   : runners/aus_vthr_study.py --production --model fit4 --w-max 0.999 (charge: mirrored pedestal + SPE (x) SPE,
        timing: delta t + EMG timing fit, summary: valley delta t), no plot with the threshold on the x axis
Output: <pmt-dir>/fit4/charge/<point>_vthr1p6mV.png, <point>_vthr1p6mV_steps.png, _ped2g.png, _ped2gtotal.png,
                               <point>_all_vthr_mirror.png, <point>_all_vthr_fit.png
        <pmt-dir>/fit4/timing/<point>_vthr1p6mV_<EMG plots>.png, <point>_delta_t_all.png
        <pmt-dir>/fit4/summary/<point>_vthr1p6mV_valley_dt.png, _valley_dt2d.png, _dt2d_all.png, <point>_valley_dt_all.png
        <pmt-dir>/fit4/<point>_vthr_summary.csv, <point>_valley_summary.csv, logs/<point>.log
        <pmt-dir>/fit4/fit4_summary_<PMT>.csv   (every point and threshold of the PMT)
Last line: AUS_FIT4_POINT_OK <point>  /  AUS_FIT4_POINT_NG <point> <reason>
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def merge(fdir, pmt):
    rows, cols = [], []
    for f in sorted(fdir.glob("theta*_phi*_vthr_summary.csv")):
        with open(f, newline="") as fh:
            for r in csv.DictReader(fh):
                rows.append(r)
                cols += [c for c in r if c not in cols]
    if rows:
        with open(fdir / "fit4_summary_{}.csv".format(pmt), "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    return len(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pmt-dir", required=True, help="processed/scan_.../<PMT>")
    ap.add_argument("--raw-dir", default=None, help="raw scan_.../<PMT> (default: processed -> caendigi)")
    ap.add_argument("--point", default=None, help="thetaX_phiY")
    ap.add_argument("--vthr", default="1.6,2.4", help="thresholds [mV] (ROOT files must exist)")
    ap.add_argument("--pmt-ch", type=int, default=0, help="default: configs/<point>_raw2root_vthr.yaml")
    ap.add_argument("--merge-only", action="store_true")
    a, extra = ap.parse_known_args()

    pd_ = Path(a.pmt_dir)
    pmt = pd_.name
    fdir = pd_ / "fit4"
    fdir.mkdir(parents=True, exist_ok=True)
    if a.merge_only:
        n = merge(fdir, pmt)
        print("AUS_FIT4_MERGE_OK {} rows".format(n))
        return
    if not a.point:
        sys.exit("--point is required")
    pt = a.point
    raw = Path(a.raw_dir) if a.raw_dir else Path(str(pd_).replace("/processed/", "/caendigi/"))
    pch = a.pmt_ch
    cfg = pd_ / "configs" / "{}_raw2root_vthr.yaml".format(pt)
    if not pch and cfg.exists():
        m = re.search(r"^pmt_ch:\s*(\d+)", cfg.read_text(), re.M)
        pch = int(m.group(1)) if m else 0
    if not pch:
        print("AUS_FIT4_POINT_NG {} no pmt_ch ({} missing)".format(pt, cfg))
        return
    # clean the old outputs of this point (a re-run replaces them)
    for d in ("charge", "timing", "summary"):
        for f in (fdir / d).glob(pt + "_*"):
            f.unlink()
    (fdir / "logs").mkdir(exist_ok=True)
    cmd = [sys.executable, str(HERE / "aus_vthr_study.py"), "--input-dir", str(raw / ("wavesave_" + pt)),
           "--out", str(fdir), "--production", "--root-template", str(pd_ / "outputs_{tag}" / "output_{point}.root"),
           "--vthr", a.vthr, "--model", "fit4", "--w-max", "0.999", "--pmt-ch", str(pch)] + extra
    lf = fdir / "logs" / "{}.log".format(pt)
    with open(lf, "w") as fh:
        rc = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT)
    txt = lf.read_text(errors="ignore")
    if rc != 0 or "VTHR_STUDY_DONE" not in txt:
        last = [l for l in txt.splitlines() if l.strip()][-1:] or ["?"]
        print("AUS_FIT4_POINT_NG {} rc={} {} (see {})".format(pt, rc, last[0][-200:], lf))
        return
    n = merge(fdir, pmt)
    print("AUS_FIT4_POINT_OK {} pmt_ch={} ({} rows in fit4_summary_{}.csv)".format(pt, pch, n, pmt))


if __name__ == "__main__":
    main()
