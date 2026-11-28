#!/usr/bin/env python3
"""
Apply the work21 analysis (runners/aus_vthr_study.py --model fit4 --w-max 0.999, + the pedestal-window check)
to every existing AUS point:  <raw-base>/scan_*/<PMT>/wavesave_thetaX_phiY  ->  <out-base>/scan_*/<PMT>/fit4/thetaX_phiY/

  per point (one PJM job, or one local process with --local):
      aus_vthr_study.py --pedwin-only        -> fit4/<pt>/pedwin_summary.csv, summary/pedwin_*.png
      aus_vthr_study.py --model fit4 ...     -> fit4/<pt>/vthr_summary.csv, valley_summary.csv, charge/ timing/ summary/
      the ROOT files of the threshold scan (fit4/<pt>/root/, ~11 thresholds) are deleted afterwards (--keep-root: kept)
  per PMT (--merge, also automatically at the end of a --local or --wait run):
      fit4/fit4_summary.csv  = vthr_summary.csv of every point (all thresholds), with the columns scan, serial, point

  A point is skipped when it is done (fit4/<pt>/vthr_summary.csv + VTHR_STUDY_DONE in run.log, newer than the raw
  files), or when its job is still queued / running (fit4/<pt>/.job, checked with pjstat).  --redo: do it again.
  Raw points whose newest file is younger than --settle minutes (DAQ still writing) are left for later.

  Run on sukap in the UAP conda environment, e.g. in tmux:
      python3 runners/aus_fit4_all.py --dry-run                 # list the points, write the job scripts only
      python3 runners/aus_fit4_all.py                           # submit every point (at most --max-active jobs)
      python3 runners/aus_fit4_all.py --wait                    # ... and wait for the jobs, then merge
      python3 runners/aus_fit4_all.py --local --parallel 4      # no PJM: run here, 4 points at a time
      python3 runners/aus_fit4_all.py --merge                   # only the per-PMT CSVs
      python3 runners/aus_fit4_all.py --scan 'scan_202611[12]*' --pmt EM5370-B --points theta0_phi0
      python3 runners/aus_fit4_all.py -- --vthr 1.6,2.0          # options after -- go to aus_vthr_study.py
"""

import argparse
import csv
import fnmatch
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PT_RE = re.compile(r"^wavesave_(theta-?\d+_phi-?\d+)$")
WAVE_RE = re.compile(r"^wave\d+\.dat$")


def sh(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, check=False)
    return p.returncode, p.stdout


def active_jobs(status_cmd):
    """job ids of the caller in pjstat (None: pjstat failed)"""
    rc, out = sh([status_cmd])
    if rc != 0:
        return None
    return {m.group(1) for m in (re.match(r"^\s*(\d+)(\[\d+\])?\s", l) for l in out.splitlines()) if m}


def find_points(a):
    raw = Path(a.raw_base)
    now = time.time()
    pts, young = [], 0
    for sd in sorted(raw.glob("scan_*")):
        if not (sd.is_dir() and fnmatch.fnmatch(sd.name, a.scan)):
            continue
        if a.since and sd.name[5:13] < a.since:
            continue
        for pd in sorted(p for p in sd.iterdir() if p.is_dir()):
            if a.pmt and pd.name not in a.pmt:
                continue
            for wd in sorted(pd.iterdir()):
                m = PT_RE.match(wd.name)
                if not (m and wd.is_dir()) or (a.points and m.group(1) not in a.points):
                    continue
                files = [f for f in wd.iterdir() if WAVE_RE.match(f.name)]
                if not files:
                    continue
                newest = max(f.stat().st_mtime for f in files)
                if now - newest < a.settle * 60:
                    young += 1
                    continue
                pts.append((sd.name, pd.name, m.group(1), wd, newest))
    return pts, young


def out_dir(a, scan, pmt, pt):
    return Path(a.out_base) / scan / pmt / "fit4" / pt


def is_done(od, newest):
    s, lg = od / "vthr_summary.csv", od / "run.log"
    return s.exists() and lg.exists() and "VTHR_STUDY_DONE" in lg.read_text(errors="ignore") \
        and s.stat().st_mtime > newest


def job_script(a, wd, od, study):
    prefix = sys.prefix
    pp = Path(prefix).parents
    conda_sh = pp[1] / "etc" / "profile.d" / "conda.sh" if len(pp) > 1 else Path("/nonexistent")
    uap = Path(os.environ.get("UAP_HOME", Path(__file__).resolve().parents[1])).resolve()
    extra = " ".join("'{}'".format(x.replace("'", "'\\''")) for x in a.study_args)
    env = ["set +u"]
    if conda_sh.is_file():
        env += ['source "{}"'.format(conda_sh), 'conda activate "{}"'.format(prefix)]
    env += ['export PATH="{}/bin:$PATH"'.format(prefix),
            'export UAP_HOME="{u}" PYTHONPATH="{u}:${{PYTHONPATH:-}}" MPLBACKEND=Agg'.format(u=uap)]
    ped = "" if a.no_pedwin else (
        'python3 "{st}" --input-dir "{wd}" --out "{od}" --pedwin-only > "{od}/run_pedwin.log" 2>&1 '
        '|| echo "pedwin check failed (see run_pedwin.log)" >> "{od}/fit4_job.log"\n').format(st=study, wd=wd, od=od)
    keep = "" if a.keep_root else '[ $rc -eq 0 ] && rm -rf "{od}/root"\n'.format(od=od)
    return """#!/usr/bin/env bash
#PJM -L rscgrp={q}
#PJM -L elapse={el}
{env}
cd "{od}" || exit 1
echo "start $(date '+%F %T') $(hostname)" > "{od}/fit4_job.log"
{ped}python3 "{st}" --input-dir "{wd}" --out "{od}" --model fit4 --w-max 0.999 {extra} > "{od}/run.log" 2>&1
rc=$?
{keep}echo "end $(date '+%F %T') rc=$rc" >> "{od}/fit4_job.log"
exit $rc
""".format(q=a.queue, el=a.elapse, env="\n".join(env), od=od, ped=ped, st=study, wd=wd, extra=extra, keep=keep)


def merge(a, pmts):
    n = 0
    for scan, pmt in sorted(pmts):
        base = Path(a.out_base) / scan / pmt / "fit4"
        rows, cols = [], []
        for f in sorted(base.glob("theta*_phi*/vthr_summary.csv")):
            with open(f, newline="") as fh:
                for r in csv.DictReader(fh):
                    r.setdefault("scan", scan)
                    rows.append(r)
                    cols += [c for c in r if c not in cols]
        if not rows:
            continue
        with open(base / "fit4_summary.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        n += 1
        print("[MERGE] {}/{}/fit4/fit4_summary.csv  ({} rows, {} points)".format(
            scan, pmt, len(rows), len({r.get("point") for r in rows})), flush=True)
    return n


def main():
    argv = sys.argv[1:]
    study_args = []
    if "--" in argv:
        i = argv.index("--")
        argv, study_args = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-base", default="/disk03/hk04/precalib/production/aus/caendigi")
    ap.add_argument("--out-base", default="/disk03/hk04/precalib/production/aus/processed",
                    help="-> <out-base>/scan_.../<PMT>/fit4/thetaX_phiY/")
    ap.add_argument("--scan", default="scan_*", help="scan folder pattern (shell glob)")
    ap.add_argument("--since", default="", help="only scans scan_YYYYMMDD_* on/after this date")
    ap.add_argument("--pmt", nargs="*", help="PMT serial(s)")
    ap.add_argument("--points", nargs="*", help="thetaX_phiY ...")
    ap.add_argument("--settle", type=float, default=30, help="[min] raw points modified more recently are left")
    ap.add_argument("--redo", action="store_true", help="also points that are done")
    ap.add_argument("--no-pedwin", action="store_true", help="no pedestal-window check")
    ap.add_argument("--keep-root", action="store_true", help="keep the ROOT files of the threshold scan")
    ap.add_argument("--local", action="store_true", help="run here instead of PJM jobs")
    ap.add_argument("--parallel", type=int, default=2, help="--local: points at a time")
    ap.add_argument("--queue", default="hk")
    ap.add_argument("--elapse", default="2:00:00")
    ap.add_argument("--max-active", type=int, default=50, help="PJM: at most this many of YOUR jobs at a time")
    ap.add_argument("--poll", type=int, default=60, help="[s] between pjstat checks")
    ap.add_argument("--wait", action="store_true", help="PJM: wait until all jobs finished, then --merge")
    ap.add_argument("--merge", action="store_true", help="only write the per-PMT fit4_summary.csv")
    ap.add_argument("--dry-run", action="store_true", help="list the points, write job scripts, submit nothing")
    ap.add_argument("--submit-cmd", default="pjsub")
    ap.add_argument("--status-cmd", default="pjstat")
    a = ap.parse_args(argv)
    a.study_args = study_args
    study = (Path(__file__).resolve().parent / "aus_vthr_study.py")

    pts, young = find_points(a)
    pmts = {(s, p) for s, p, *_ in pts}
    print("[FIND]  {} point(s) in {} scan/PMT(s) under {}   ({} still being written, left for later)".format(
        len(pts), len(pmts), a.raw_base, young), flush=True)
    if a.merge:
        merge(a, pmts)
        return
    if not a.dry_run:
        try:
            Path(a.out_base).mkdir(parents=True, exist_ok=True)
            t = Path(a.out_base) / ".fit4_write_test_{}".format(os.getpid())
            t.write_text("x")
            t.unlink()
        except OSError as e:
            sys.exit("cannot write {} ({}) – give another --out-base".format(a.out_base, e))

    act = set() if (a.local or a.dry_run) else active_jobs(a.status_cmd)
    if act is None:
        sys.exit("cannot run {}".format(a.status_cmd))
    todo, n_done, n_run = [], 0, 0
    for scan, pmt, pt, wd, newest in pts:
        od = out_dir(a, scan, pmt, pt)
        if not a.redo and is_done(od, newest):
            n_done += 1
            continue
        jf = od / ".job"
        if not a.local and jf.exists() and jf.read_text().strip() in act:
            n_run += 1
            continue
        todo.append((scan, pmt, pt, wd, od))
    print("[TODO]  {} to do   {} done   {} job(s) still queued/running".format(len(todo), n_done, n_run), flush=True)

    procs, submitted, jobs = [], 0, set()
    for i, (scan, pmt, pt, wd, od) in enumerate(todo, 1):
        od.mkdir(parents=True, exist_ok=True)
        js = od / "fit4_job.sh"
        js.write_text(job_script(a, wd, od, study))
        js.chmod(0o755)
        tag = "{}/{}/{}".format(scan, pmt, pt)
        if a.dry_run:
            print("[DRY]   ({}/{}) {} -> {}".format(i, len(todo), tag, js), flush=True)
            continue
        if a.local:
            while len([p for p in procs if p[0].poll() is None]) >= a.parallel:
                time.sleep(5)
            for p, t in procs:
                if p.returncode is not None and not getattr(p, "_told", False):
                    p._told = True
                    print("[{}]  {}".format("END " if p.returncode == 0 else "NG  ", t), flush=True)
            procs.append((subprocess.Popen(["bash", str(js)], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT), tag))
            print("[RUN]   ({}/{}) {}".format(i, len(todo), tag), flush=True)
            continue
        while True:
            act = active_jobs(a.status_cmd)
            if act is not None and len(act) < a.max_active:
                break
            time.sleep(a.poll)
        rc, txt = sh([a.submit_cmd, "-N", "fit4_{}".format(pt), "-o", str(od / "fit4_job.out"),
                      "-e", str(od / "fit4_job.err"), "-L", "rscgrp={}".format(a.queue),
                      "-L", "elapse={}".format(a.elapse), str(js)])
        m = re.search(r"Job (\d+)", txt)
        if rc == 0 and m:
            (od / ".job").write_text(m.group(1))
            jobs.add(m.group(1))
            submitted += 1
            print("[SUBMIT] ({}/{}) {} -> job {}".format(i, len(todo), tag, m.group(1)), flush=True)
        else:
            print("[FAIL]  {} – submit failed (rc={}) {}".format(tag, rc, txt.strip()), flush=True)

    if a.dry_run:
        return
    if a.local:
        for p, t in procs:
            p.wait()
            if not getattr(p, "_told", False):
                print("[{}]  {}".format("END " if p.returncode == 0 else "NG  ", t), flush=True)
    elif a.wait and jobs:
        print("[WAIT]  {} job(s) submitted – waiting for them".format(len(jobs)), flush=True)
        while True:
            act = active_jobs(a.status_cmd)
            left = jobs & act if act is not None else jobs
            if not left:
                break
            print("[WAIT]  {} job(s) left  ({})".format(len(left), time.strftime("%H:%M")), flush=True)
            time.sleep(a.poll * 5)
    if a.local or (a.wait and jobs):
        ng = [t for s, p, pt, wd, od in todo for t in ["{}/{}/{}".format(s, p, pt)]
              if not is_done(od, 0)]
        for t in ng:
            print("[NG]    {}  (see fit4/<point>/run.log, fit4_job.log)".format(t), flush=True)
        merge(a, pmts)
        print("FIT4_ALL_DONE  done {}  NG {}".format(len(todo) - len(ng), len(ng)), flush=True)
    else:
        print("FIT4_ALL_SUBMITTED {}   (merge later: --merge, or run with --wait)".format(submitted), flush=True)


if __name__ == "__main__":
    main()
