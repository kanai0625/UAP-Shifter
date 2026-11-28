#!/usr/bin/env python3
"""
AUS raw2root with FIXED PMT pulse-start thresholds (automatic analysis, one point).

  python3 runners/aus_raw2root_vthr.py \\
      --input-dir /disk03/hk04/precalib/production/aus/caendigi/scan_20261108_235816/EM5370-B/wavesave_theta0_phi0 \\
      --out-dir   /disk03/hk04/precalib/production/aus/processed/scan_20261108_235816/EM5370-B \\
      --channels 0,1,5,7 --vthr 1.6,2.4

Same branches as runners/aus_raw2root.py (PulseCharge, PedestalMean, PedestalSigma, PulseStart, PulseStartInterp,
PeakHeight, ...; one tree Tree_CH<n> per channel), with the PMT channel as in the work21 study
(runners/aus_vthr_study.py):
  PMT       PulseStart = rising edge of the largest pulse above V mV; charge = sum V in [PS - 10, PS + 50) x 2 ns / 50 Ohm;
            events without a crossing: same window at the median PulseStart (of the largest V), HasPulse = 0
  others    trigger / SiPM / other PMT: NSIGMA x baseline sigma (as aus_raw2root.py)
Output (one file per threshold, "." -> "p" in the folder name):
  <out-dir>/outputs_vthr1p6mV/output_<point>.root
  <out-dir>/outputs_vthr2p4mV/output_<point>.root
  <out-dir>/configs/<point>_raw2root_vthr.yaml     (point, channels, pmt_ch, vthr, nohit_ps, pulse fractions)
Last line: AUS_RAW2ROOT_VTHR_DONE <point>
"""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import aus_vthr_study as vs  # noqa: E402

PMT_CHANNELS = (3, 5, 7)


def vthr_dir(v):
    return "outputs_vthr{:.1f}mV".format(v).replace(".", "p")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-dir", required=True, help=".../wavesave_thetaX_phiY")
    ap.add_argument("--out-dir", required=True, help="processed/scan_.../<PMT>")
    ap.add_argument("--channels", default=None, help="channels, e.g. 0,1,5,7 (default: every waveN.dat)")
    ap.add_argument("--pmt-ch", type=int, default=0, help="PMT channel (default: first of 3/5/7 in --channels)")
    ap.add_argument("--vthr", default="1.6,2.4", help="fixed PMT thresholds [mV]")
    ap.add_argument("--nevent", type=int, default=0, help="events (0 = all)")
    ap.add_argument("--nsigma", type=float, default=2.2, help="trigger / SiPM PulseStart threshold (sigma)")
    ap.add_argument("--edge", choices=["max", "first"], default="max")
    ap.add_argument("--nohit-ps", type=float, default=None)
    ap.add_argument("--chunk", type=int, default=20000)
    a = ap.parse_args()

    wd = Path(a.input_dir)
    point = wd.name.replace("wavesave_", "")
    out = Path(a.out_dir)
    vlist = [float(x) for x in a.vthr.replace(" ", "").split(",") if x]
    chans = vs.r2r.find_channels(wd)
    if a.channels:
        want = [int(c) for c in re.split(r"[,\s]+", a.channels.strip()) if c]
        miss = [c for c in want if c not in chans]
        if miss:
            sys.exit("missing channels {} in {}".format(miss, wd))
        chans = {c: chans[c] for c in want}
    pch = a.pmt_ch or next((c for c in chans if c in PMT_CHANNELS), 0)
    if pch not in chans:
        sys.exit("PMT channel {} not in {}".format(pch, sorted(chans)))
    roots = {v: out / vthr_dir(v) / "output_{}.root".format(point) for v in vlist}
    frac, nohit = vs.make_vthr_roots(chans, pch, vlist, roots, a.nevent, a.nsigma, a.chunk, a.edge, a.nohit_ps)
    (out / "configs").mkdir(parents=True, exist_ok=True)
    (out / "configs" / "{}_raw2root_vthr.yaml".format(point)).write_text(
        "point: {}\ninput_dir: {}\nchannels: [{}]\npmt_ch: {}\nvthr_mv: [{}]\nnevent: {}\nnsigma: {}\nedge: {}\n"
        "nohit_ps: {:.1f}\npulse_fraction: {{{}}}\nout:\n{}".format(
            point, wd, ", ".join(map(str, chans)), pch, ", ".join("{:g}".format(v) for v in vlist), a.nevent,
            a.nsigma, a.edge, nohit, ", ".join("{:g}: {:.5f}".format(v, f) for v, f in frac.items()),
            "".join("  - {}\n".format(roots[v]) for v in vlist)))
    print("AUS_RAW2ROOT_VTHR_DONE", point)


if __name__ == "__main__":
    main()
