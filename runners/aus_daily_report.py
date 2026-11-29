#!/usr/bin/env python3
"""AUS daily report (PDF) of the scans of one night.

  python3 runners/aus_daily_report.py [--date YYYYMMDD]      (default: yesterday)

The analysis shown is fit4 (fixed PMT thresholds --vthr, default 1.6 and 2.4 mV): 1113-AUSUAP-auto.sh step 8
(runners/aus_fit4_point.py) + the per-PMT summary of 1129-AUSfit4-allpoint.sh (runners/aus_fit4_allpoint_anal.py).

Scans  : <processed>/scan_YYYYMMDD_HHMMSS started on DATE (00:00 - 24:00), only scan / PMTs whose analysis is
         finished:  measurement over (no new raw point for --quiet-min, 60 min), every measured point analysed
         by fit4, fit4/all_point summary newer than the last point.
         A scan / PMT that is not finished yet is listed on page 1 and goes into a later report
         (state: <out-dir>/reported_scans.json, scan/PMT -> report date or "pending").
         No change at all for --stale-hours (12 h) -> reported anyway, marked "incomplete".
Pages  : 1  "AUS system DATE daily report": every scan / PMT (PMT #1 / #2 from pmt_ch), events per point, points
         2  environment monitor plot of the next day at ENV_TIME (09:00)
         then for every finished scan / PMT and every threshold <tag> (vthr1p6mV, vthr2p4mV), A = <PMT>/fit4/all_point,
         one page each: map (left), vs phi per theta + vs theta (right)   (no all-point images: light report)
           gain                                    A/gain_<tag>{_map,,_theta}_<PMT>.png
           relative gain                           A/relative_gain_<tag>{_map,,_theta}_<PMT>.png
           relative QE (charge-fit occupancy)      A/relative_QE_<tag>{_map,,_theta}_<PMT>.png
           TTS (FWHM) of the target PMT            A/TTS_<tag>{_map,,_theta}_<PMT>.png
--check  : only tell whether the report of DATE can be made now (nothing written):  day over (+ --quiet-min),
           DAILY_REPORT_READY DATE  /  DAILY_REPORT_WAIT DATE <scan/PMT: reason; ...>
           ready = every scan / PMT of DATE finished (or not changed for --stale-hours -> "incomplete")
--rebuild: make the report of DATE again from scratch: only the scans started on DATE, finished or not
           (not finished -> marked "incomplete"), nothing carried over from / to other days.
Output : <out-dir>/AUS_daily_report_DATE.pdf
"""
import argparse
import datetime as dt
import json
import os
import time
import logging
import re
import struct
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image  # noqa: E402

logging.basicConfig(level=logging.INFO, format="[%(asctime)s][daily_report][%(levelname)s] %(message)s")
log = logging.getLogger("daily_report")

A4 = (11.69, 8.27)
INK, INK2, MUTED, GRID = "#0b0b0b", "#52514e", "#898781", "#e1e0d9"
SCAN_RE = re.compile(r"^scan_(\d{8})_(\d{6})$")
PT_RE = re.compile(r"^theta-?\d+(?:\.\d+)?_phi-?\d+(?:\.\d+)?$")
ENV_RE = re.compile(r"(\d{4})-(\d\d)-(\d\d)-(\d\d)-(\d\d)-(\d\d)-env\.png$")


def scans_of(processed, start, end):
    out = []
    for d in sorted(Path(processed).glob("scan_*")):
        m = SCAN_RE.match(d.name)
        if not (d.is_dir() and m):
            continue
        t = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        if start <= t < end:
            out.append(d)
    return out


def n_events(dat):
    """events in a WaveDump file (header word 0 = event size in bytes)."""
    try:
        size = dat.stat().st_size
        with dat.open("rb") as f:
            ev = struct.unpack("<I", f.read(4))[0]
        return size // ev if ev > 24 and size % ev == 0 else None
    except Exception:
        return None


QUANT = ("gain", "relative_gain", "relative_QE", "TTS")


def vtag(v):
    return "vthr{:.1f}mV".format(float(v)).replace(".", "p")


def pmt_info(pmt_dir, raw_base, slot_map, tags):
    serial, scan = pmt_dir.name, pmt_dir.parent.name
    ch = None
    for y in sorted((pmt_dir / "configs").glob("*_raw2root*.yaml")):
        m = re.search(r"^pmt_ch:\s*(\d+)", y.read_text(errors="ignore"), re.M)
        if m:
            ch = int(m.group(1))
            break
    raws = sorted(Path(raw_base).glob("*/{}/{}".format(scan, serial)))
    measured = sorted(raws[0].glob("wavesave_theta*_phi*")) if raws else []
    nev = [n for n in (n_events(w / "wave0.dat") for w in measured) if n]
    f4 = pmt_dir / "fit4"
    csvs = sorted(f4.glob("theta*_phi*_vthr_summary.csv"))                # one per point analysed by fit4
    t_raw = max((mtime(f) for w in measured for f in [w, *w.glob("*.dat")]), default=0)
    t_ana = max((mtime(c) for c in csvs), default=0)
    t_log = max((mtime(f) for f in (f4 / "logs").glob("theta*_phi*.log")), default=0)
    sums = [f4 / "all_point" / "{}_{}_map_{}.png".format(q, t, serial) for t in tags for q in QUANT]
    t_sum = min(mtime(f) for f in sums)                                   # 0 if one is missing
    t_merge = t_sum
    return {"serial": serial, "scan": scan, "dir": pmt_dir, "ch": ch, "key": "{}/{}".format(scan, serial),
            "day": dt.datetime.strptime(scan[5:13], "%Y%m%d").date(),
            "slot": slot_map.get(ch) if ch is not None else None,
            "n_measured": len(measured), "n_analysed": len(csvs),
            "t_raw": t_raw, "t_ana": t_ana, "t_sum": t_sum, "t_merge": t_merge,
            "t_last": max(t_raw, t_ana, t_log, t_sum, t_merge),
            "nev_min": min(nev) if nev else None, "nev_max": max(nev) if nev else None}


def mtime(p):
    try:
        return Path(p).stat().st_mtime
    except OSError:
        return 0


def unfinished(inf, now, quiet_min):
    """reason why the analysis of this scan / PMT is not finished, or None"""
    if inf["n_measured"] == 0:
        return "no raw data"
    if now - inf["t_raw"] < quiet_min * 60:
        return "still measuring (last point {})".format(dt.datetime.fromtimestamp(inf["t_raw"]).strftime("%m/%d %H:%M"))
    if inf["n_analysed"] < inf["n_measured"]:
        return "{} of {} points analysed by fit4".format(inf["n_analysed"], inf["n_measured"])
    if inf["t_merge"] < inf["t_ana"] or inf["t_sum"] < inf["t_ana"]:
        return "fit4 all-point summary not updated yet (1129-AUSfit4-allpoint.sh)"
    return None


def n_pages(path):
    return 1 + len(list(path.parent.glob(path.stem + "_p*.png")))


def load_state(path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def save_state(path, st):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(sorted(st.items())), indent=1))
    os.replace(tmp, path)


def pmt_dirs(scan_dir):
    return [d for d in sorted(scan_dir.iterdir())
            if d.is_dir() and ((d / "fit4").is_dir() or (d / "configs").is_dir()
                               or any(PT_RE.match(x.name) for x in d.iterdir() if x.is_dir()))]


def find_env(env_dir, day, hhmm):
    want = dt.datetime.combine(day, dt.time(int(hhmm[:2]), int(hhmm[2:])))
    best, bd = None, None
    for d in (Path(env_dir) / day.strftime("%Y-%m-%d"), Path(env_dir)):
        for f in d.glob("*-env.png"):
            m = ENV_RE.search(f.name)
            if not m:
                continue
            t = dt.datetime(*map(int, m.groups()))
            diff = abs((t - want).total_seconds())
            if t.date() == day and (bd is None or diff < bd):
                best, bd = f, diff
    return best


class Report:
    def __init__(self, dpi):
        self.dpi, self.pages = dpi, []

    def new(self, header=None):
        fig = plt.figure(figsize=A4)
        if header:
            fig.text(0.02, 0.975, header, fontsize=12, fontweight="bold", color=INK, va="top")
        return fig

    def add(self, fig):
        fig.text(0.98, 0.012, "page {}".format(len(self.pages) + 1), fontsize=8, color=MUTED, ha="right")
        fig.set_dpi(self.dpi)
        fig.canvas.draw()
        img = Image.fromarray(np.asarray(fig.canvas.buffer_rgba())[..., :3].copy())
        plt.close(fig)
        self.pages.append(img)

    def image(self, fig, path, rect, missing):
        ax = fig.add_axes(rect)
        ax.axis("off")
        if path is None or not Path(path).exists():
            ax.text(0.5, 0.5, "not available\n" + missing, ha="center", va="center", color=MUTED, fontsize=11,
                    transform=ax.transAxes)
            return
        im = Image.open(path).convert("RGB")
        w = int(A4[0] * rect[2] * self.dpi * 1.2)
        h = int(A4[1] * rect[3] * self.dpi * 1.2)
        im.thumbnail((w, h))
        ax.imshow(np.asarray(im))

    def save(self, out):
        if not self.pages:
            return
        self.pages[0].save(out, "PDF", resolution=self.dpi, save_all=True, append_images=self.pages[1:], quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="YYYYMMDD of the night (default: yesterday)")
    ap.add_argument("--start", default="0000", help="day starts at HHMM (default 0000: scans of DATE 00:00 - 24:00)")
    ap.add_argument("--processed", default="/disk03/hk04/precalib/production/aus/processed")
    ap.add_argument("--raw-base", default="/disk03/hk04/precalib/production/aus")
    ap.add_argument("--env-dir", default="/disk03/hk04/precalib/production/env/plot",
                    help="ENV plots <dir>/yyyy-mm-dd/yyyy-mm-dd-hh-mm-ss-env.png")
    ap.add_argument("--env-time", default="0900", help="ENV plot of the next day closest to HHMM (default 0900)")
    ap.add_argument("--out-dir", default="/disk03/hk04/precalib/production/aus/daily_report")
    ap.add_argument("--slot-map", default="3:1,5:2", help="pmt_ch -> PMT number (default 3:1,5:2)")
    ap.add_argument("--quiet-min", type=float, default=60,
                    help="measurement over = no new raw point for this long (default 60 min)")
    ap.add_argument("--stale-hours", type=float, default=12,
                    help="not finished but no change for this long -> reported anyway as incomplete (default 12 h)")
    ap.add_argument("--carry-days", type=int, default=7, help="pending scans older than this are dropped (default 7)")
    ap.add_argument("--vthr", default="1.6,2.4", help="fit4 thresholds [mV] shown (default 1.6,2.4)")
    ap.add_argument("--check", action="store_true", help="only print DAILY_REPORT_READY / DAILY_REPORT_WAIT")
    ap.add_argument("--rebuild", action="store_true",
                    help="make DATE again: only scans started on DATE, finished or not, no carry-over")
    ap.add_argument("--dpi", type=int, default=200)
    a = ap.parse_args()
    vlist = [float(x) for x in a.vthr.split(",") if x.strip()]
    tags = [vtag(v) for v in vlist]

    day = dt.datetime.strptime(a.date, "%Y%m%d").date() if a.date else dt.date.today() - dt.timedelta(days=1)
    dstr = day.strftime("%Y%m%d")
    t0 = dt.datetime.combine(day, dt.time(int(a.start[:2]), int(a.start[2:])))
    t1 = t0 + dt.timedelta(days=1)
    slot_map = {int(k): int(v) for k, v in (x.split(":") for x in a.slot_map.split(",") if x)}
    out_dir = Path(a.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    state_file = out_dir / "reported_scans.json"
    state = load_state(state_file)
    now = time.time()

    # candidates: scans of this day (not yet in another report) + pending scans of earlier days
    #             + scans that an earlier run of this report already took over
    cands = []
    for s in scans_of(a.processed, t0 if a.rebuild else t0 - dt.timedelta(days=a.carry_days), t1):
        for p in pmt_dirs(s):
            key = "{}/{}".format(s.name, p.name)
            st = state.get(key)
            mine = t0 <= dt.datetime.strptime(s.name[5:20], "%Y%m%d_%H%M%S") < t1
            if a.rebuild or st == dstr or (mine and st in (None, "pending")) or (not mine and st == "pending"):
                cands.append(pmt_info(p, a.raw_base, slot_map, tags))
    infos, pending = [], []
    for inf in cands:
        why = unfinished(inf, now, a.quiet_min)
        if why and (a.rebuild or now - inf["t_last"] >= a.stale_hours * 3600):
            inf["note"] = "incomplete: " + why          # nothing moves any more -> report what is there
            why = None
        if why:
            inf["why"] = why
            pending.append(inf)
        else:
            infos.append(inf)
    log.info("%s: %d scan/PMT(s) finished, %d not finished (%s - %s + pending)", day, len(infos), len(pending), t0, t1)
    if a.check:
        why = ["{}: {}".format(i["key"], i["why"]) for i in pending if i["day"] == day]   # scans of DATE not finished
        if now < (t1 + dt.timedelta(minutes=a.quiet_min)).timestamp():
            why.insert(0, "day not over yet (+{:g} min)".format(a.quiet_min))
        # raw scans of DATE without any analysis yet (job not submitted / not finished)
        known = {i["key"] for i in cands}
        for sd in sorted(Path(a.raw_base).glob("*/scan_*")):
            m = SCAN_RE.match(sd.name)
            if not (m and sd.is_dir()):
                continue
            if not t0 <= dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S") < t1:
                continue
            for pdir in sorted(x for x in sd.iterdir() if x.is_dir() and any(x.glob("wavesave_theta*_phi*"))):
                key = "{}/{}".format(sd.name, pdir.name)
                if key not in known and state.get(key) in (None, "pending") and not a.rebuild:
                    pi = pmt_info(Path(a.processed) / sd.name / pdir.name, a.raw_base, slot_map, tags) \
                        if (Path(a.processed) / sd.name / pdir.name).is_dir() else None
                    if pi is None or unfinished(pi, now, a.quiet_min):
                        if pi is None and now - max((mtime(f) for f in pdir.rglob("*.dat")), default=0) \
                                >= a.stale_hours * 3600:
                            continue                     # raw only, nothing happened for a long time: ignore
                        why.append("{}: raw data, no analysis yet".format(key))
        if why:
            print("DAILY_REPORT_WAIT {} {}".format(dstr, "; ".join(why)))
        else:
            print("DAILY_REPORT_READY {}".format(dstr))
        return

    def n_pmt_pages(inf):
        return len(QUANT) * len(tags)

    R = Report(a.dpi)
    # ---- page 1: title
    fig = R.new()
    fig.text(0.5, 0.90, "AUS system {} daily report".format(dstr), ha="center",
             fontsize=26, fontweight="bold", color=INK)
    fig.text(0.5, 0.845, "scans started {} – {} (analysis finished)      created {}{}".format(
        t0.strftime("%Y-%m-%d %H:%M"), t1.strftime("%Y-%m-%d %H:%M"), dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "   (rebuilt)" if a.rebuild else ""), ha="center", fontsize=11, color=INK2)
    fig.text(0.5, 0.815, "analysis: fit4 (mirrored pedestal + SPE, 2PE = SPE (x) SPE), fixed PMT thresholds {} mV".format(
        " and ".join("{:g}".format(v) for v in vlist)), ha="center", fontsize=10, color=INK2)
    n_lines = len(infos) + len(pending)
    big = n_lines <= 5
    y, page = 0.76, 3
    if not infos:
        fig.text(0.5, y, "no finished scan in this period", ha="center", fontsize=16, color=MUTED)
        y -= 0.08
    for inf in infos:
        slot = "PMT #{}".format(inf["slot"]) if inf["slot"] else "PMT #? (ch {})".format(inf["ch"])
        if inf["nev_min"] is None:
            ev = "N events: ?"
        elif inf["nev_min"] == inf["nev_max"]:
            ev = "{:,} events/point".format(inf["nev_min"])
        else:
            ev = "{:,}–{:,} events/point".format(inf["nev_min"], inf["nev_max"])
        np_ = n_pmt_pages(inf)
        inf["pages"] = (page, page + np_ - 1)
        page += np_
        extra = []
        if inf["day"] != day:
            extra.append("from {}".format(inf["day"].strftime("%Y-%m-%d")))
        if inf.get("note"):
            extra.append(inf["note"])
        fig.text(0.08, y, "{} : {} ({}), {}".format(inf["scan"], inf["serial"], slot, ev),
                 fontsize=16 if big else 11, color=INK, va="center")
        fig.text(0.08, y - (0.04 if big else 0.03), "{} point(s) measured, {} analysed   ->  pages {}–{}{}".format(
            inf["n_measured"], inf["n_analysed"], *inf["pages"], "   ({})".format(", ".join(extra)) if extra else ""),
            fontsize=10 if big else 8.5, color="#b3261e" if inf.get("note") else INK2, va="center")
        y -= 0.115 if big else 0.075
    if pending:
        y -= 0.01
        fig.text(0.08, y, "analysis not finished yet  ->  in a later report", fontsize=12 if big else 10,
                 fontweight="bold", color=INK2, va="center")
        y -= 0.045 if big else 0.035
        for inf in pending:
            fig.text(0.10, y, "{} : {}   –   {}".format(inf["scan"], inf["serial"], inf["why"]),
                     fontsize=10 if big else 8.5, color=INK2, va="center")
            y -= 0.035 if big else 0.028
    R.add(fig)

    # ---- page 2: environment
    env_day = day + dt.timedelta(days=1)
    env = find_env(a.env_dir, env_day, a.env_time)
    hdr = "Environment monitor  {} {}:{}".format(env_day, a.env_time[:2], a.env_time[2:])
    if env is not None:
        hdr += "   ({})".format(env.name)
    fig = R.new(hdr)
    R.image(fig, env, (0.02, 0.03, 0.96, 0.9), "ENV plot of {} in {}".format(env_day, a.env_dir))
    R.add(fig)

    # ---- pages per scan / PMT
    for inf in infos:
        d, s = inf["dir"], inf["serial"]
        name = "{} : {} (PMT #{})".format(inf["scan"], s, inf["slot"] or "?")

        def trio(title, left, right_top, right_bottom):
            """map on the left; on the right: vs phi (one line per theta) above, vs theta below"""
            f = R.new("{}  –  {}".format(name, title))
            R.image(f, left, (0.01, 0.06, 0.47, 0.86), str(left))
            R.image(f, right_top, (0.49, 0.49, 0.50, 0.44), str(right_top))
            R.image(f, right_bottom, (0.49, 0.04, 0.50, 0.44), str(right_bottom))
            R.add(f)

        A = d / "fit4" / "all_point"
        for v, tag in zip(vlist, tags):
            lab = "  [fit4, {:g} mV]".format(v)
            for t, q in (("gain", "gain"), ("relative gain", "relative_gain"),
                         ("relative QE (charge-fit occupancy)", "relative_QE"), ("TTS (FWHM, target PMT)", "TTS")):
                trio("{} map / {} vs phi and vs theta{}".format(t, t.split(" (")[0], lab),
                     A / "{}_{}_map_{}.png".format(q, tag, s), A / "{}_{}_{}.png".format(q, tag, s),
                     A / "{}_{}_theta_{}.png".format(q, tag, s))

    out = out_dir / "AUS_daily_report_{}.pdf".format(dstr)
    R.save(out)
    for inf in infos:
        state[inf["key"]] = dstr
    for inf in pending:
        state[inf["key"]] = "pending"
    save_state(state_file, state)
    log.info("-> %s (%d pages); not finished: %s", out, len(R.pages),
             ", ".join("{} ({})".format(i["key"], i["why"]) for i in pending) or "none")
    print("DAILY_REPORT_DONE {} {}".format(out, len(R.pages)))


if __name__ == "__main__":
    main()
