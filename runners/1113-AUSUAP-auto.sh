#!/bin/bash
# =====================================================================
#  1113-AUSUAP-auto.sh  –  automatic AUS point analysis + PMT plots (branch 1116)
#  Run on : Shifter PC (precalib@10.200.102.69), next to 1113-AUSjobsubmission.sh
#
#  Usage :  ./1113-AUSUAP-auto.sh [-date YYYYMMDD] [-replot] [-publish] [-no-report]
#           ./1113-AUSUAP-auto.sh status      (show the status from another terminal)
#
#  Input  : SUBMIT_LIST written by 1113-AUSjobsubmission.sh (point + PJM job id of aus_raw2root.py)
#  Every INTERVAL seconds:
#    1. sukap (hkpd): pjstat -> jobs still queued/running are skipped
#    2. a point is READY when its job is no longer in pjstat and
#         processed/scan_.../<PMT>/outputs/output_thetaX_phiY.root
#       exists and was not modified for ROOT_SETTLE seconds
#       (job gone but no root file -> [JOBFAIL] in the log)
#    3. per point: runners/aus_run_point.sh with the ROOT files of the job (same as the manual)
#         <PMT>/thetaX_phiY/charge/  4-step charge fit: pedestal -> SPE+2PE in 1..5 pC (SPE start = max bin above
#                                    ped + 3 sigma, 2PE/SPE = occupancy/2) -> ped+SPE+2PE (Poisson weights)
#                                    -> + backscatter (SPE free within the step-2 window)
#         <PMT>/thetaX_phiY/time/    timing fit of outputs_vcut<VCUT>mV (fixed PMT threshold VCUT mV):
#                                    prompt EMG -> late-pulse EMG -> linear background, PMT window 100 ns
#         <PMT>/thetaX_phiY/plots/   PulseStart / delta t / charge / PeakHeight + summary.txt
#         <PMT>/waveformdist/thetaX_phiY_sipm_*.png   SiPM waveforms (100) + distributions (10 %/100 %/>100 mV)
#       pmt_ch = from configs/thetaX_phiY_raw2root.yaml of the job
#    4. per PMT, after new points: runners/aus_merge_plot.py merges the point CSVs, recomputes the
#       values relative to theta=0,phi=0, and plots
#         <PMT>/charge/  aus_charge_results.csv, gain (pedestal subtracted), relative gain
#         <PMT>/time/    aus_results.csv, relative QE, arrival time, TTS (FWHM of the prompt EMG), late fraction
#       every quantity: Q_<PMT>.png (x = phi, one line per theta), Q_map_<PMT>.png (polar map),
#                       Q_theta_<PMT>.png (x = theta, mean over phi)
#       + runners/aus_pmt_summary.py (same PMT):
#         <PMT>/pedfit/     pedestal of the charge fit: ped_<PMT>.csv (point, theta, phi, mu, sigma),
#                           distributions, mu / sigma maps, mu / sigma vs point (measurement order)
#         <PMT>/allpoints/  charge fit, timing fit (PMT) and timing fit (SiPM) of every point, 4 x 4 per image (_p2 ...)
#    5. waveform 2D plots (time vs signal, all events) for every submitted point
#       (raw waveN.dat, no need to wait for the job), at most WF_PER_CYCLE per cycle
#         <PMT>/waveformdist/thetaX_phiY_chN.png      (runners/AUSwaveform-2Dplot.py)
#    6. copy all PNGs of a PMT to the web directory (world readable) right after its plots of step 4
#       (waveform-only updates: at the end of the cycle)
#         WEB_BASE/scan_.../<PMT>/charge/        charge fits of every theta_phi + gain, relative gain
#         WEB_BASE/scan_.../<PMT>/timing/        timing fits of every theta_phi + relative QE, arrival time, TTS
#         WEB_BASE/scan_.../<PMT>/waveformdist/  thetaX_phiY_chN.png, thetaX_phiY_sipm_*.png
#         WEB_BASE/scan_.../<PMT>/plots/         thetaX_phiY_{pulsestart_chN,delta_t,charge_peakheight}.png
#         WEB_BASE/scan_.../<PMT>/charge/ped/    pedfit/*.png + ped_<PMT>.csv
#         WEB_BASE/scan_.../<PMT>/allpoints/     allpoints_{charge,timing,sipm_timing}_<PMT>.png
#       (file names unchanged; WEB_BASE = /home/hkpd/public_html/precalib/aus_daily_check)
#    7. daily report of a day (scans started DAY 00:00 .. 24:00) AS SOON AS ITS ANALYSIS IS FINISHED:
#         every REPORT_CHECK_MIN (30 min) the days yesterday .. REPORT_LOOKBACK days back that have no report yet
#         are checked (aus_daily_report.py --check); ready = every scan / PMT of the day analysed by fit4 and its
#         maps updated by 1129-AUSfit4-allpoint.sh (a scan that has not changed for 12 h is taken as "incomplete")
#         content = gain, relative gain, relative QE, TTS (map, vs phi, vs theta) of fit4 at VTHR (1.6 and 2.4 mV)
#         made days: REPORT_DONE_LIST
#         command "rebuild YYYYMMDD [YYYYMMDD]" = make the reports of these days again (--rebuild), one per day
#         runners/aus_daily_report.py -> REPORT_DIR/AUS_daily_report_YYYYMMDD.pdf (YYYYMMDD = yesterday)
#         + copy to WEB_BASE/daily_report/        (command "report [YYYYMMDD]" = make it now)
#    8. fit4 analysis (the work21 charge + timing fit) at the fixed PMT thresholds VTHR (default 1.6, 2.4 mV),
#       input = the fixed-threshold jobs of 1113-AUSjobsubmission.sh (VSUBMIT_LIST), at most FIT4_PER_CYCLE per cycle:
#         runners/aus_fit4_point.py  <- processed/scan_.../<PMT>/outputs_vthr1p6mV/output_thetaX_phiY.root, ...
#         -> processed/scan_.../<PMT>/fit4/charge/  thetaX_phiY_vthr1p6mV.png (+ _steps, _ped2g, _ped2gtotal),
#                                                   thetaX_phiY_all_vthr_mirror.png, thetaX_phiY_all_vthr_fit.png
#            processed/scan_.../<PMT>/fit4/timing/  thetaX_phiY_vthr1p6mV_<EMG plots>.png, thetaX_phiY_delta_t_all.png
#            processed/scan_.../<PMT>/fit4/summary/ thetaX_phiY_vthr1p6mV_valley_dt.png, _valley_dt2d.png, _dt2d_all.png
#            processed/scan_.../<PMT>/fit4/fit4_summary_<PMT>.csv  (+ thetaX_phiY_vthr_summary.csv, logs/)
#         -> copied to WEB_BASE/scan_.../<PMT>/fit4/{charge,timing,summary}/ (+ the CSV) with the other PNGs (step 6)
#       remembered in FIT4_LIST (with the job id); a point that failed 3 times is given up.
#  Analysed points are remembered (ANA_LIST, with the job id) and never redone,
#  unless the point is submitted again (new job id).
#
#  While running, type in this terminal:  status | log | report [YYYYMMDD] | rebuild YYYYMMDD [YYYYMMDD] | quit | help
# =====================================================================

# ============================ Settings ===============================
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_OUT_BASE="/disk03/hk04/precalib/production/aus/processed"   # <base>/scan_.../<PMT>

UAP_DIR="/disk03/usr8/kanai062/UAP-Shifter"     # branch 1116
CONDA_SH="$UAP_DIR/miniforge3/etc/profile.d/conda.sh"
CONDA_ENV="$UAP_DIR/miniforge3/envs/hkprecal-uap"
POINT_SH="$UAP_DIR/runners/aus_run_point.sh"
MERGE_PY="$UAP_DIR/runners/aus_merge_plot.py"
SUMMARY_PY="$UAP_DIR/runners/aus_pmt_summary.py"
REPORT_PY="$UAP_DIR/runners/aus_daily_report.py"

VCUT="${VCUT:-2.0}"                 # fixed PMT threshold [mV] of the timing file (same as 1113-AUSjobsubmission.sh)
POINT_OPTS="${POINT_OPTS:--twin 100}"   # extra options of runners/aus_run_point.sh (see its -h)
PMT_CH_CANDIDATES="${PMT_CH_CANDIDATES:-3 5}"   # fallback: first one found in an old pyrate job config
SUKAP_RAW_BASE="/disk03/hk04/precalib/production/aus"   # raw: <base>/<elec>/scan_.../<PMT>/wavesave_thetaX_phiY
WAVEFORM_PY="$UAP_DIR/runners/AUSwaveform-2Dplot.py"      # git branch 1107
WF_OPTS="${WF_OPTS:-}"              # extra options for AUSwaveform-2Dplot.py, e.g. "--nevent 100000"
WF_PER_CYCLE=${WF_PER_CYCLE:-10}    # waveform points per cycle (root2csv of new points is not delayed)
WEB_BASE="/home/hkpd/public_html/precalib/aus_daily_check"
VTHR="${VTHR-1.6,2.4}"              # fixed PMT thresholds [mV] of the fit4 analysis (same as 1113-AUSjobsubmission.sh; "" = off)
FIT4_PY="$UAP_DIR/runners/aus_fit4_point.py"
FIT4_PER_CYCLE=${FIT4_PER_CYCLE:-30}   # fit4 points per cycle (the backlog of old scans is done over several cycles)

REPORT_ON=1                         # -no-report: no daily report
REPORT_CHECK_MIN=${REPORT_CHECK_MIN:-30}   # [min] between "is the report of the day ready?" checks
REPORT_LOOKBACK=${REPORT_LOOKBACK:-3}      # days back that are still checked (yesterday = 1)
REPORT_DIR="/disk03/hk04/precalib/production/aus/daily_report"   # AUS_daily_report_YYYYMMDD.pdf
ENV_PLOT_DIR="/disk03/hk04/precalib/production/env/plot"         # ENV plots of 1115-ENVbackup.sh (page 2: 09:00)
SLOT_MAP="${SLOT_MAP:-3:1,5:2}"     # pmt_ch -> PMT #1 / #2 on the first report page

INTERVAL=${INTERVAL:-300}           # [s] between cycles
ROOT_SETTLE=${ROOT_SETTLE:-60}      # [s] root file unchanged for this long (job id known)
ROOT_SETTLE_NOJOB=${ROOT_SETTLE_NOJOB:-600}  # [s] same, when no job id is known
MAX_NG=3                            # a point that failed this many times is given up

LOG_DIR="$HOME/precal_transfer_logs"
SUBMIT_LIST="$LOG_DIR/AUSjobs_raw2root_submitted.list"   # written by 1113-AUSjobsubmission.sh
ANA_LIST="$LOG_DIR/AUSana_raw2root_done.list"            # key<TAB>job id<TAB>date
WF_LIST="$LOG_DIR/AUSwave_done.list"            # key<TAB>date   (waveform 2D plots made)
VSUBMIT_LIST="$LOG_DIR/AUSjobs_vthr_submitted.list"     # written by 1113-AUSjobsubmission.sh (fixed-threshold jobs)
FIT4_LIST="$LOG_DIR/AUSana_fit4_done.list"              # key<TAB>job id<TAB>date
REPORT_DONE_LIST="$LOG_DIR/AUSreport_done.list"         # YYYYMMDD<TAB>made at  (daily reports made)
STATUS_FILE="/tmp/precal_AUSana.status"
STOP_FILE="/tmp/precal_AUSana.stop"
REPORT_FILE="/tmp/precal_AUSana.report"   # "report" command: date of the report to make now
INSTANCE_LOCK="/tmp/precal_AUSana.lock"

SSH_CTRL="/tmp/precal-ana-ssh-%r@%h-%p"
SUKAP_COMMON="-p $SUKAP_PORT -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=8 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"

# ============================ Helpers ================================
sbash() { sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" 'bash -s' 7>&-; }
usage() {
    cat <<EOF
Usage:  $0 [-date YYYYMMDD] [-replot] [-publish] [-no-report]
        $0 status
  -date YYYYMMDD   only scans scan_YYYYMMDD_* on/after this date (default: all submitted points)
  -replot          remake merged CSVs + plots for every PMT once at start (and copy them to the web dir)
  -publish         copy the PNGs of every analysed PMT to the web dir once at start
  -no-report       no daily report (default: the report of a day is made as soon as its analysis is finished)
  status           print the status of the running analysis
Env overrides: VCUT POINT_OPTS PMT_CH_CANDIDATES WF_OPTS WF_PER_CYCLE INTERVAL ROOT_SETTLE  VTHR (1.6,2.4; "" = off) FIT4_PER_CYCLE
EOF
}

# remote environment (prepended to every remote script)
remote_env() {
    cat <<EOF
set +u
source '$CONDA_SH' && conda activate '$CONDA_ENV' || { echo 'REMOTE_ERR:conda'; exit; }
export UAP_HOME='$UAP_DIR'
export PYTHONPATH='$UAP_DIR':\${PYTHONPATH:-}
export MPLBACKEND=Agg
EOF
}

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "AUS analysis is not running."; fi
    exit 0
fi
DATE_OPT=""; REPLOT=0; PUBLISH=0
while [ $# -gt 0 ]; do
    case "$1" in
        -date|--date) DATE_OPT="$2"; shift 2 ;;
        -replot|--replot) REPLOT=1; shift ;;
        -publish|--publish) PUBLISH=1; shift ;;
        -report-time|--report-time) echo "NOTE: -report-time is not used any more (report as soon as the day is analysed)"; shift 2 ;;
        -no-report|--no-report) REPORT_ON=0; shift ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
if [ -n "$DATE_OPT" ]; then
    [[ "$DATE_OPT" =~ ^[0-9]{8}$ ]] || { echo "-date must be YYYYMMDD (got '$DATE_OPT')"; exit 1; }
    MIN_DATE=$DATE_OPT
else
    MIN_DATE=00000000
fi

for c in sshpass flock; do
    command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }
done

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "1113-AUSUAP-auto.sh is already running.  (./1113-AUSUAP-auto.sh status)"; exit 1; }

[ -z "$VTHR" ] || [[ "$VTHR" =~ ^[0-9.]+(,[0-9.]+)*$ ]] || { echo "VTHR must be like 1.6,2.4 (got '$VTHR')"; exit 1; }
VTAGS=""; for v in ${VTHR//,/ }; do VTAGS+="$(printf 'vthr%.1fmV' "$v" | tr . p) "; done     # 1.6 -> vthr1p6mV
mkdir -p "$LOG_DIR"; touch "$ANA_LIST" "$WF_LIST" "$VSUBMIT_LIST" "$FIT4_LIST"; rm -f "$STOP_FILE" "$REPORT_FILE"
if [ ! -f "$REPORT_DONE_LIST" ]; then           # first start: older days keep their reports (rebuild command: again)
    for (( k=REPORT_LOOKBACK; k>=2; k-- )); do printf '%s\tbefore\n' "$(date -d "$k days ago" +%Y%m%d)"; done > "$REPORT_DONE_LIST"
fi
[ -s "$SUBMIT_LIST" ] || echo "NOTE: $SUBMIT_LIST is empty – has 1113-AUSjobsubmission.sh submitted anything?"

read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-

echo "Checking the environment on sukap as $SUKAP_USER ..."
CHK=$( { remote_env; cat <<EOF
for f in '$POINT_SH' '$MERGE_PY' '$UAP_DIR/runners/aus_root2csv.py' '$UAP_DIR/uap/fit/aus_timing_late.py' \
         '$UAP_DIR/config/aus_root2csv_charge_default.yaml' '$UAP_DIR/config/aus_root2csv_emg_default.yaml' '$WAVEFORM_PY' \
         '$SUMMARY_PY' '$REPORT_PY' $( [ -n "$VTHR" ] && echo "'$FIT4_PY' '$UAP_DIR/runners/aus_vthr_study.py' '$UAP_DIR/uap/fit/aus_charge_fit4.py'"); do
    [ -r "\$f" ] || echo "NG: cannot read \$f  (UAP-Shifter branch 1116?)"
done
python3 -c 'import uproot, iminuit, scipy, yaml, pandas, matplotlib, PIL, uap.engine.csv2plot, uap.engine.root2csv' 2>&1 | tail -2 | sed 's/^/NG: python: /'
mkdir -p '$SUKAP_OUT_BASE' 2>/dev/null && [ -w '$SUKAP_OUT_BASE' ] || echo "NG: cannot write $SUKAP_OUT_BASE"
mkdir -p '$WEB_BASE' 2>/dev/null && [ -w '$WEB_BASE' ] && chmod a+rx '$WEB_BASE' 2>/dev/null || echo "NG: cannot write $WEB_BASE"
mkdir -p '$REPORT_DIR' 2>/dev/null && [ -w '$REPORT_DIR' ] || echo "NG: cannot write $REPORT_DIR"
echo CHECK_END
EOF
} | sbash 2>&1)
if ! grep -q CHECK_END <<< "$CHK"; then
    echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; echo "$CHK"; exit 1
fi
if grep -q '^NG:' <<< "$CHK"; then
    echo "ERROR: environment problem on sukap:"; grep '^NG:' <<< "$CHK" | sed 's/^/  /'; exit 1
fi

LOG_FILE="$LOG_DIR/AUSana_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== AUS automatic analysis (root2csv + csv2plot) ==="
    echo "Started  : $(date '+%Y-%m-%d %H:%M:%S')"
    echo "Input    : $SUBMIT_LIST  (scans >= $MIN_DATE)"
    echo "Base     : sukap:$SUKAP_OUT_BASE/scan_.../<PMT>"
    echo "Point    : runners/aus_run_point.sh  -vcut $VCUT $POINT_OPTS"
    echo "Web      : sukap:$WEB_BASE/scan_.../<PMT>/{charge,timing,waveformdist,plots,fit4}"
    echo "fit4     : $( [ -n "$VTHR" ] && echo "runners/aus_fit4_point.py  Vthr ${VTHR} mV ($VTAGS)  <- $VSUBMIT_LIST, max $FIT4_PER_CYCLE per cycle" || echo off)"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    declare -A ANA NGCNT GIVEUP FAILED WF WNG PUBQ F4 F4NG F4FAIL
    local k j rest
    while IFS=$'\t' read -r k j rest; do [ -n "$k" ] && ANA[$k]="$j"; done < "$ANA_LIST"
    while IFS=$'\t' read -r k j rest; do [ -n "$k" ] && F4[$k]="$j"; done < "$FIT4_LIST"
    while IFS=$'\t' read -r k rest; do [ -n "$k" ] && WF[$k]=1; done < "$WF_LIST"

    ST_STATE="idle"; ST_LAST="-"; ST_NEXT="-"; ST_CUR=""
    ST_RUNNING=0; ST_READY=0; ST_WAITROOT=0; N_DONE=0; N_NG=0; N_PLOT=0; N_FAIL=0
    ST_WFLEFT=0; N_WF=0; N_WFNG=0; N_PUB=0; N_F4=0; N_F4NG=0; ST_F4="-"; ST_REPORT="-"; ST_NEXT_REPORT="-"; NEXT_CHECK=0; ST_RWAIT=""
    declare -A REPDONE RWAITMSG
    while IFS=$'\t' read -r k rest; do [ -n "$k" ] && REPDONE[$k]=1; done < "$REPORT_DONE_LIST"

    write_status() {
        {
            echo "============ AUS analysis status ($(date '+%H:%M:%S')) ============"
            echo "State     : $ST_STATE"
            [ -n "$ST_CUR" ] && echo "            $ST_CUR"
            echo "Input     : $SUBMIT_LIST  (scans >= $MIN_DATE)"
            echo "Base      : sukap:$SUKAP_OUT_BASE/scan_.../<PMT>"
            echo "Points    : job queued/running $ST_RUNNING   root not settled $ST_WAITROOT   ready $ST_READY"
            echo "Totals    : analysed $N_DONE   NG $N_NG   job failed (no root) $N_FAIL   PMT plots made $N_PLOT"
            echo "Waveform  : done $N_WF   NG $N_WFNG   left $ST_WFLEFT   (max $WF_PER_CYCLE per cycle)"
            [ -n "$VTHR" ] && echo "fit4      : done $N_F4   NG $N_F4NG   $ST_F4   (Vthr ${VTHR} mV, max $FIT4_PER_CYCLE per cycle)"
            echo "Web copy  : $N_PUB PMT update(s)  -> $WEB_BASE"
            echo "Report    : last $ST_REPORT      next check $ST_NEXT_REPORT"
            [ -n "$ST_RWAIT" ] && echo "            waiting: $ST_RWAIT"
            echo "Last cycle: $ST_LAST      Next cycle : $ST_NEXT"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 6 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
    }

    # $1 elec  $2 scan  $3 pmt  $4 point  -> prints POINT_OK / POINT_NG:<msg>
    analyse_point() {
        local elec=$1 scan=$2 pmt=$3 pt=$4
        local pd="$SUKAP_OUT_BASE/$scan/$pmt" raw="$SUKAP_RAW_BASE/$1/$2/$3"
        { remote_env; cat <<EOF
pd='$pd'; pt='$pt'; root="\$pd/outputs/output_\$pt.root"; vroot="\$pd/outputs_vcut${VCUT}mV/output_\$pt.root"
[ -s "\$root" ] || { echo "POINT_NG:root file missing"; exit; }
pch=\$(awk '/^pmt_ch:/ {print \$2}' "\$pd/configs/\${pt}_raw2root.yaml" 2>/dev/null)
if [ -z "\$pch" ]; then                     # old pyrate job config
    cfg=\$(ls "\$pd"/configs/*_\${pt}_dat.yaml 2>/dev/null | head -1)
    for c in $PMT_CH_CANDIDATES; do
        [ -n "\$cfg" ] && grep -qE "^[[:space:]]*ch\$c:" "\$cfg" && { pch=\$c; break; }
    done
fi
[ -n "\$pch" ] || { echo "POINT_NG:cannot find the pmt channel (configs/\${pt}_raw2root.yaml)"; exit; }
mkdir -p "\$pd/\$pt" "\$pd/waveformdist" || { echo "POINT_NG:cannot create \$pd/\$pt"; exit; }
rm -rf "\$pd/\$pt/charge" "\$pd/\$pt/time" "\$pd/\$pt/time_nsigma" "\$pd/\$pt/plots"
bash '$POINT_SH' -no-conda -raw '$raw' -point "\$pt" -serial '$pmt' -pmt-ch "\$pch" \
    -root "\$root" -vroot "\$vroot" -vcut '$VCUT' -out "\$pd/\$pt" \
    -wf-out "\$pd/waveformdist" -wf-prefix "\${pt}_" $POINT_OPTS > "\$pd/\$pt.log" 2>&1
if grep -q '^AUS_POINT_OK' "\$pd/\$pt.log"; then
    echo "POINT_OK:pmt_ch=\$pch\$( [ -s "\$vroot" ] || echo ', no vcut file: timing from the main ROOT file')"
else
    echo "POINT_NG:\$(grep -E 'FAILED|missing|errors' "\$pd/\$pt.log" | head -2 | tr '\n' ' ') (see \$pd/\$pt.log)"
fi
EOF
        } | sbash 2>&1 | grep -E '^(POINT_|REMOTE_ERR)' | tail -1
    }

    # $1 elec  $2 scan  $3 pmt  $4 point  -> WF_OK:<n> / WF_NG:<msg>
    waveform_point() {
        local raw="$SUKAP_RAW_BASE/$1/$2/$3/wavesave_$4" out="$SUKAP_OUT_BASE/$2/$3/waveformdist"
        { remote_env; cat <<EOF
[ -d '$raw' ] || { echo 'WF_NG:raw dir missing $raw'; exit; }
mkdir -p '$out' || { echo 'WF_NG:cannot create $out'; exit; }
python3 '$WAVEFORM_PY' --input-dir '$raw' --out-dir '$out' --prefix '$4_' $WF_OPTS > '$out/$4.log' 2>&1
r=\$(grep -o 'WAVEFORM_2DPLOT_DONE [0-9]*' '$out/$4.log' | tail -1)
if [ -n "\$r" ]; then echo "WF_OK:\${r##* }"; else echo "WF_NG:\$(tail -1 '$out/$4.log')"; fi
EOF
        } | sbash 2>&1 | grep -E '^(WF_|REMOTE_ERR)' | tail -1
    }

    waveform_stage() {
        local key sig rest n=0 r
        local -a WQ=()
        declare -A SEEN
        while IFS=$'\t' read -r key sig rest; do
            [[ "$key" =~ ^[^/]+/scan_([0-9]{8})_[0-9]{6}/[^/]+/theta-?[0-9]+_phi-?[0-9]+$ ]] || continue
            [[ "${BASH_REMATCH[1]}" < "$MIN_DATE" ]] && continue
            if [ -n "${WF[$key]}" ] || [ -n "${SEEN[$key]}" ]; then continue; fi
            (( ${WNG[$key]:-0} >= MAX_NG )) && continue
            SEEN[$key]=1; WQ+=("$key")
        done < "$SUBMIT_LIST"
        ST_WFLEFT=${#WQ[@]}
        local nmax=$(( ST_WFLEFT < WF_PER_CYCLE ? ST_WFLEFT : WF_PER_CYCLE ))
        for key in "${WQ[@]}"; do
            [ -f "$STOP_FILE" ] && break
            (( n >= WF_PER_CYCLE )) && break
            n=$(( n + 1 ))
            [[ "$key" =~ ^([^/]+)/([^/]+)/([^/]+)/(.+)$ ]]
            local e=${BASH_REMATCH[1]} sc=${BASH_REMATCH[2]} pm=${BASH_REMATCH[3]} pt=${BASH_REMATCH[4]}
            ST_STATE="waveform 2D plot  ($n/$nmax this cycle, $ST_WFLEFT left)"
            ST_CUR="$sc/$pm/$pt  (all channels, all events)"; write_status
            r=$(waveform_point "$e" "$sc" "$pm" "$pt")
            if [[ "$r" == WF_OK* ]]; then
                WF[$key]=1; N_WF=$(( N_WF + 1 )); PUBQ[$sc/$pm]=1
                printf '%s\t%s\n' "$key" "$(date '+%F %T')" >> "$WF_LIST"
                log "[WAVE]    $key  -> waveformdist/${pt}_ch*.png (${r#WF_OK:} ch)"
            else
                WNG[$key]=$(( ${WNG[$key]:-0} + 1 )); N_WFNG=$(( N_WFNG + 1 ))
                log "[WAVE NG] $key – ${r#WF_NG:}   (attempt ${WNG[$key]}/$MAX_NG, see waveformdist/$pt.log)"
            fi
        done
        ST_WFLEFT=$(( ST_WFLEFT - n ))
        ST_CUR=""
    }

    # copy all PNGs of one PMT to the web dir; $1 scan  $2 pmt  -> PUB_OK:<n> / PUB_NG:<msg>
    publish_pmt() {
        local pd="$SUKAP_OUT_BASE/$1/$2" w="$WEB_BASE/$1/$2"
        sbash 2>&1 <<EOF | grep -E '^PUB_' | tail -1
shopt -s nullglob globstar
mkdir -p '$w/charge' '$w/timing' '$w/waveformdist' '$w/plots' || { echo 'PUB_NG:cannot create $w'; exit; }
n=0
cp_png() { local dst=\$1; shift; local f; for f in "\$@"; do [ -f "\$f" ] && cp -pu "\$f" "\$dst/" && n=\$((n+1)); done; }
cp_png '$w/charge'       '$pd'/theta*_phi*/charge/figures/**/*.png '$pd'/charge/*.png
cp_png '$w/timing'       '$pd'/theta*_phi*/time/figures/**/*.png   '$pd'/time/*.png
cp_png '$w/waveformdist' '$pd'/waveformdist/*.png
mkdir -p '$w/charge/ped' '$w/allpoints'
cp_png '$w/charge/ped'   '$pd'/pedfit/*.png '$pd'/pedfit/*.csv
cp_png '$w/allpoints'    '$pd'/allpoints/*.png
if [ -d '$pd/fit4' ]; then                # fit4 analysis at the fixed thresholds (step 8)
    mkdir -p '$w/fit4/charge' '$w/fit4/timing' '$w/fit4/summary'
    cp_png '$w/fit4/charge'  '$pd'/fit4/charge/*.png
    cp_png '$w/fit4/timing'  '$pd'/fit4/timing/*.png
    cp_png '$w/fit4/summary' '$pd'/fit4/summary/*.png
    cp_png '$w/fit4'         '$pd'/fit4/fit4_summary_*.csv
fi
mkdir -p '$w/plots'
for d in '$pd'/theta*_phi*/plots; do      # per-point plots: same names in every point -> point prefix
    p=\$(basename "\$(dirname "\$d")")
    for f in "\$d"/*.png; do [ -f "\$f" ] && cp -pu "\$f" '$w/plots/'"\${p}_\$(basename "\$f")" && n=\$((n+1)); done
done
chmod -R a+rX '$WEB_BASE/$1' 2>/dev/null
echo "PUB_OK:\$n"
EOF
    }

    publish_one() {   # $1 "scan/pmt"
        local sp=$1 r
        ST_STATE="copying PNGs to the web dir  $sp"; ST_CUR=""; write_status
        r=$(publish_pmt "${sp%%/*}" "${sp#*/}")
        if [[ "$r" == PUB_OK* ]]; then
            N_PUB=$(( N_PUB + 1 ))
            log "[WEB]     $sp  -> aus_daily_check/$sp/{charge,charge/ped,timing,allpoints,waveformdist,plots,fit4}  (${r#PUB_OK:} files)"
        else
            log "[WEB NG]  $sp – ${r#PUB_NG:}"
        fi
        unset 'PUBQ[$sp]'
    }

    publish_pending() {
        local sp
        for sp in "${!PUBQ[@]}"; do
            [ -f "$STOP_FILE" ] && break
            publish_one "$sp"
        done
    }

    # $1 scan  $2 pmt
    merge_plot() {      # merged plots + pedestal / all-point summary -> "MERGE_PLOT_DONE|PMT_SUMMARY_DONE"
        local pd="$SUKAP_OUT_BASE/$1/$2"
        { remote_env; cat <<EOF
python3 '$MERGE_PY' '$pd' '$2' > '$pd/merge_plot.log' 2>&1; m=\$(tail -1 '$pd/merge_plot.log')
python3 '$SUMMARY_PY' '$pd' '$2' --raw-base '$SUKAP_RAW_BASE' > '$pd/pmt_summary.log' 2>&1; s=\$(tail -1 '$pd/pmt_summary.log')
echo "MP:\$m|\$s"
EOF
        } | sbash 2>&1 | grep '^MP:' | tail -1 | sed 's/^MP://'
    }

    point_ng() {   # $1 key  $2 job  $3 message
        N_NG=$(( N_NG + 1 ))
        NGCNT[$1]=$(( ${NGCNT[$1]:-0} + 1 ))
        log "[NG]      $1 – $3   (attempt ${NGCNT[$1]}/$MAX_NG)"
        if (( ${NGCNT[$1]} >= MAX_NG )); then
            GIVEUP[$1]="$2"; log "[GAVE UP] $1 – failed $MAX_NG times (see <PMT>/thetaX_phiY.log and <PMT>/thetaX_phiY/logs/)"
        fi
    }

    do_merge_plot() {   # $1 "scan/pmt"
        local sp=$1 r
        ST_STATE="plotting  $sp"; ST_CUR=""; write_status
        r=$(merge_plot "${sp%%/*}" "${sp#*/}")
        if [ "${r%%|*}" = "MERGE_PLOT_DONE" ]; then
            N_PLOT=$(( N_PLOT + 1 )); log "[PLOT]    $sp  -> charge/ time/ updated"
            if [ "${r#*|}" = "PMT_SUMMARY_DONE" ]; then log "[SUMMARY] $sp  -> pedfit/ allpoints/ updated"
            else log "[SUMMARY NG] $sp – ${r#*|}  (see <PMT>/pmt_summary.log)"; fi
            publish_one "$sp"     # copy this PMT to the web dir right away (not at the end of the cycle)
        else
            log "[PLOT NG] $sp – ${r%%|*}  (see <PMT>/merge_plot.log)"
        fi
    }

    # daily report: $1 YYYYMMDD (night) -> PDF on sukap + copy to WEB_BASE/daily_report
    make_report() {     # $1 YYYYMMDD  $2 "--rebuild" (optional)
        local d=$1 rb=$2 r
        ST_STATE="daily report $d${rb:+ (rebuild)}"; ST_CUR=""; write_status
        r=$( { remote_env; cat <<EOF
python3 '$REPORT_PY' --date '$d' --processed '$SUKAP_OUT_BASE' --raw-base '$SUKAP_RAW_BASE' $rb \
    --vthr '${VTHR:-1.6,2.4}' --env-dir '$ENV_PLOT_DIR' --out-dir '$REPORT_DIR' --slot-map '$SLOT_MAP' > '$REPORT_DIR/report_$d.log' 2>&1
r=\$(grep '^DAILY_REPORT_DONE' '$REPORT_DIR/report_$d.log' | tail -1)
if [ -n "\$r" ]; then
    mkdir -p '$WEB_BASE/daily_report' && cp -p '$REPORT_DIR/AUS_daily_report_$d.pdf' '$WEB_BASE/daily_report/' \
        && chmod a+rx '$WEB_BASE/daily_report' && chmod a+r '$WEB_BASE/daily_report/AUS_daily_report_$d.pdf' \
        && echo "REP_OK:\${r##* } pages" || echo "REP_OK:\${r##* } pages (web copy failed)"
else
    echo "REP_NG:\$(tail -1 '$REPORT_DIR/report_$d.log')"
fi
EOF
        } | sbash 2>&1 | grep -E '^REP_' | tail -1)
        ST_REPORT="$d ($(date '+%m/%d %H:%M'))"
        if [[ "$r" == REP_OK* ]]; then
            log "[REPORT]  $d${rb:+ (rebuild)}  -> $REPORT_DIR/AUS_daily_report_$d.pdf, aus_daily_check/daily_report/  (${r#REP_OK:})"
            [ -n "${REPDONE[$d]}" ] || printf '%s\t%s\n' "$d" "$(date '+%F %T')" >> "$REPORT_DONE_LIST"
            REPDONE[$d]=1
        else
            ST_REPORT+=" NG"; log "[REPORT NG] $d – ${r#REP_NG:}  (see $REPORT_DIR/report_$d.log)"
        fi
    }
    check_report() {    # $1 YYYYMMDD -> DAILY_REPORT_READY / DAILY_REPORT_WAIT line
        { remote_env; cat <<EOF
python3 '$REPORT_PY' --date '$1' --check --processed '$SUKAP_OUT_BASE' --raw-base '$SUKAP_RAW_BASE' \
    --vthr '${VTHR:-1.6,2.4}' --out-dir '$REPORT_DIR' --slot-map '$SLOT_MAP' 2>/dev/null | tail -1
EOF
        } | sbash 2>&1 | grep -E '^DAILY_REPORT_(READY|WAIT)' | tail -1
    }
    maybe_report() {    # report of a finished day, or "report" / "rebuild" command; called between points too
        local d
        if [ -f "$REPORT_FILE" ]; then
            d=$(cat "$REPORT_FILE"); rm -f "$REPORT_FILE"
            if [[ "$d" =~ ^rebuild\ ([0-9]{8})\ ([0-9]{8})$ ]]; then        # "rebuild D1 D2": every day D1..D2
                local d1=${BASH_REMATCH[1]} d2=${BASH_REMATCH[2]}
                log "[REBUILD] daily reports $d1 .. $d2"
                while [[ ! "$d1" > "$d2" ]] && [ ! -f "$STOP_FILE" ]; do
                    make_report "$d1" "--rebuild"
                    d1=$(date -d "$d1 + 1 day" +%Y%m%d)
                done
            else
                [[ "$d" =~ ^[0-9]{8}$ ]] || d=$(date -d yesterday +%Y%m%d)
                make_report "$d"
            fi
        fi
        (( REPORT_ON )) || { ST_NEXT_REPORT="off"; return; }
        if (( $(date +%s) >= NEXT_CHECK )); then
            NEXT_CHECK=$(( $(date +%s) + REPORT_CHECK_MIN * 60 ))
            local k r w=""
            for (( k=REPORT_LOOKBACK; k>=1; k-- )); do
                d=$(date -d "$k days ago" +%Y%m%d)
                [ -n "${REPDONE[$d]}" ] && continue
                [ -f "$STOP_FILE" ] && break
                ST_STATE="daily report $d: analysis finished?"; write_status
                r=$(check_report "$d")
                if [[ "$r" == DAILY_REPORT_READY* ]]; then
                    log "[REPORT]  $d: analysis of the day finished -> report"
                    make_report "$d"; unset 'RWAITMSG[$d]'
                elif [[ "$r" == DAILY_REPORT_WAIT* ]]; then
                    r=${r#DAILY_REPORT_WAIT $d }
                    [ "${RWAITMSG[$d]}" = "$r" ] || log "[REPORT]  $d waits: $r"      # log only a new reason
                    RWAITMSG[$d]=$r; w+="${w:+;  }$d (${r:0:90})"
                else
                    log "[REPORT]  $d: cannot check on sukap (${r:-no answer}) – retry in $REPORT_CHECK_MIN min"
                fi
            done
            ST_RWAIT=$w
        fi
        ST_NEXT_REPORT=$(date -d "@$NEXT_CHECK" '+%m/%d %H:%M')
    }

    # ---- step 8: fit4 analysis of the fixed-threshold ROOT files
    fit4_point() {   # $1 scan  $2 pmt  $3 point -> AUS_FIT4_POINT_OK / _NG line
        { remote_env; cat <<EOF
python3 '$FIT4_PY' --pmt-dir '$SUKAP_OUT_BASE/$1/$2' --raw-dir '$SUKAP_RAW_BASE/caendigi/$1/$2' --point '$3' --vthr '$VTHR' 2>&1 | tail -3
EOF
        } | sbash 2>&1 | grep -E '^(AUS_FIT4_POINT_|REMOTE_ERR)' | tail -1
    }
    fit4_stage() {
        [ -n "$VTHR" ] || return
        local key sig jobtxt dt jid out a b c now t mt sp n=0 r
        declare -A JOB PJ RST
        local -a CAND=() READY=()
        while IFS=$'\t' read -r key sig jobtxt dt; do
            [[ "$key" =~ ^[^/]+/scan_([0-9]{8})_[0-9]{6}/[^/]+/theta-?[0-9]+_phi-?[0-9]+$ ]] || continue
            [[ "${BASH_REMATCH[1]}" < "$MIN_DATE" ]] && continue
            jid=""; [[ "$jobtxt" =~ Job[[:space:]]+([0-9]+) ]] && jid=${BASH_REMATCH[1]}
            JOB[$key]=$jid
        done < "$VSUBMIT_LIST"
        for key in "${!JOB[@]}"; do
            [ -n "${F4[$key]+x}" ] && [ "${F4[$key]}" = "${JOB[$key]}" ] && continue
            (( ${F4NG[$key]:-0} >= MAX_NG )) && continue
            CAND+=("$key")
        done
        (( ${#CAND[@]} )) || { ST_F4="nothing to do"; return; }
        ST_STATE="fit4: checking jobs and ROOT files (${#CAND[@]} point(s))"; write_status
        out=$( {
            cat <<'EOS'
pj=$(pjstat 2>&1); echo "PJSTAT_RC:$?"
echo "$pj" | awk '$1 ~ /^[0-9]+/ {print "JOB", $1}'
EOS
            for key in "${CAND[@]}"; do
                [[ "$key" =~ ^[^/]+/([^/]+)/([^/]+)/(.+)$ ]]
                printf 'm=0; for t in %s; do x=$(stat -c %%Y "%s/%s/%s/outputs_$t/output_%s.root" 2>/dev/null) || { m=NONE; break; }; (( x > m )) && m=$x; done; echo "ROOT %s $m"\n' \
                    "$VTAGS" "$SUKAP_OUT_BASE" "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}" "$key"
            done
            echo 'echo "NOW $(date +%s)"'
        } | sbash 2>/dev/null)
        grep -q '^PJSTAT_RC:0' <<< "$out" || { log "[FIT4]    cannot run pjstat on sukap – retry at the next cycle"; return; }
        while read -r a b c; do
            case "$a" in JOB) PJ[${b%%[*}]=1 ;; ROOT) RST[$b]=$c ;; NOW) now=$b ;; esac
        done <<< "$out"
        [[ "$now" =~ ^[0-9]+$ ]] || now=$(date +%s)
        local nrun=0 nwait=0
        for key in "${CAND[@]}"; do
            jid=${JOB[$key]}
            if [ -n "$jid" ] && [ -n "${PJ[$jid]}" ]; then nrun=$(( nrun + 1 )); continue; fi
            mt=${RST[$key]:-NONE}
            if [ "$mt" = NONE ]; then
                if [ -n "$jid" ] && [ "${F4FAIL[$key]}" != "$jid" ]; then
                    F4FAIL[$key]=$jid
                    log "[FIT4 JOBFAIL] $key – job $jid finished but ROOT file(s) missing ($VTAGS) (see <PMT>/logs/${key##*/}_vthr.log)"
                fi
                continue
            fi
            (( now - mt < ROOT_SETTLE )) && { nwait=$(( nwait + 1 )); continue; }
            READY+=("$key")
        done
        ST_F4="ready ${#READY[@]}   jobs running $nrun"
        (( ${#READY[@]} )) || return
        mapfile -t READY < <(printf '%s\n' "${READY[@]}" | sort)
        log "[FIT4]    ${#READY[@]} point(s) ready (jobs running $nrun), max $FIT4_PER_CYCLE this cycle"
        local nmax=$(( ${#READY[@]} < FIT4_PER_CYCLE ? ${#READY[@]} : FIT4_PER_CYCLE ))
        for key in "${READY[@]}"; do
            [ -f "$STOP_FILE" ] && break
            (( n >= FIT4_PER_CYCLE )) && break
            n=$(( n + 1 ))
            maybe_report
            [[ "$key" =~ ^[^/]+/([^/]+)/([^/]+)/(.+)$ ]]
            local sc=${BASH_REMATCH[1]} pm=${BASH_REMATCH[2]} pt=${BASH_REMATCH[3]}
            sp="$sc/$pm"
            ST_STATE="fit4  ($n/$nmax this cycle, ${#READY[@]} ready)"
            ST_CUR="$sp/$pt  (charge + timing fit at ${VTHR} mV)"; write_status
            r=$(fit4_point "$sc" "$pm" "$pt")
            if [[ "$r" == AUS_FIT4_POINT_OK* ]]; then
                F4[$key]=${JOB[$key]}; unset 'F4NG[$key]'; N_F4=$(( N_F4 + 1 )); PUBQ[$sp]=1
                printf '%s\t%s\t%s\n' "$key" "${JOB[$key]}" "$(date '+%F %T')" >> "$FIT4_LIST"
                log "[FIT4]    $key  ${r#AUS_FIT4_POINT_OK $pt }"
            else
                F4NG[$key]=$(( ${F4NG[$key]:-0} + 1 )); N_F4NG=$(( N_F4NG + 1 ))
                log "[FIT4 NG] $key – ${r:-no answer from sukap}   (attempt ${F4NG[$key]}/$MAX_NG, see <PMT>/fit4/logs/$pt.log)"
                (( F4NG[$key] >= MAX_NG )) && log "[FIT4 GAVE UP] $key"
            fi
        done
        ST_F4="ready $(( ${#READY[@]} - n ))   jobs running $nrun"
        ST_CUR=""
    }

    cycle_once() {
        local key sig jobtxt dt jid scan pmt pt sp now
        declare -A JOB PJM_ACTIVE RSTAT DIRTY
        local -a CAND=() READY=()
        ST_STATE="reading the submit list"; write_status

        # 1. submitted points (later lines win: re-submission -> new job id)
        while IFS=$'\t' read -r key sig jobtxt dt; do
            [[ "$key" =~ ^[^/]+/(scan_([0-9]{8})_[0-9]{6})/([^/]+)/(theta-?[0-9]+_phi-?[0-9]+)$ ]] || continue
            [[ "${BASH_REMATCH[2]}" < "$MIN_DATE" ]] && continue
            jid=""; [[ "$jobtxt" =~ Job[[:space:]]+([0-9]+) ]] && jid=${BASH_REMATCH[1]}
            JOB[$key]=$jid
        done < "$SUBMIT_LIST"
        for key in "${!JOB[@]}"; do
            jid=${JOB[$key]}
            [ -n "${ANA[$key]+x}" ] && [ "${ANA[$key]}" = "$jid" ] && continue
            [ -n "${GIVEUP[$key]+x}" ] && [ "${GIVEUP[$key]}" = "$jid" ] && continue
            CAND+=("$key")
        done
        ST_LAST=$(date '+%m/%d %H:%M:%S')
        ST_RUNNING=0; ST_WAITROOT=0; ST_READY=0
        if (( ${#CAND[@]} == 0 )); then return; fi

        # 2. pjstat + root file stat in one login
        ST_STATE="checking jobs and root files (${#CAND[@]} point(s))"; write_status
        local out line
        out=$( {
            cat <<'EOS'
pj=$(pjstat 2>&1); echo "PJSTAT_RC:$?"
echo "$pj" | awk '$1 ~ /^[0-9]+/ {print "JOB", $1}'
EOS
            for key in "${CAND[@]}"; do
                [[ "$key" =~ ^[^/]+/([^/]+)/([^/]+)/(.+)$ ]]
                printf 'echo "ROOT %s $(stat -c %%Y "%s" 2>/dev/null || echo NONE)"\n' \
                    "$key" "$SUKAP_OUT_BASE/${BASH_REMATCH[1]}/${BASH_REMATCH[2]}/outputs/output_${BASH_REMATCH[3]}.root"
            done
            echo 'echo "NOW $(date +%s)"'
        } | sbash 2>/dev/null)
        if ! grep -q '^PJSTAT_RC:0' <<< "$out"; then
            log "[QUEUE]   cannot run pjstat on sukap – retry at the next cycle"; return
        fi
        while read -r a b c; do
            case "$a" in
                JOB)  PJM_ACTIVE[${b%%[*}]=1 ;;
                ROOT) RSTAT[$b]=$c ;;
                NOW)  now=$b ;;
            esac
        done <<< "$out"
        [[ "$now" =~ ^[0-9]+$ ]] || now=$(date +%s)

        for key in "${CAND[@]}"; do
            jid=${JOB[$key]}
            if [ -n "$jid" ] && [ -n "${PJM_ACTIVE[$jid]}" ]; then ST_RUNNING=$(( ST_RUNNING + 1 )); continue; fi
            local mt=${RSTAT[$key]:-NONE}
            if [ "$mt" = "NONE" ]; then
                if [ -n "$jid" ] && [ "${FAILED[$key]}" != "$jid" ]; then
                    FAILED[$key]=$jid; N_FAIL=$(( N_FAIL + 1 ))
                    log "[JOBFAIL] $key – job $jid finished but no root file (see <PMT>/scheduler/*/<PMT>/${key##*/}.err, logs/${key##*/}.log)"
                fi
                continue
            fi
            local settle=$ROOT_SETTLE; [ -z "$jid" ] && settle=$ROOT_SETTLE_NOJOB
            if (( now - mt < settle )); then ST_WAITROOT=$(( ST_WAITROOT + 1 )); continue; fi
            READY+=("$key")
        done
        ST_READY=${#READY[@]}
        (( ${#READY[@]} )) || return
        mapfile -t READY < <(printf '%s\n' "${READY[@]}" | sort)
        log "[CYCLE]   ${#READY[@]} point(s) ready (jobs running $ST_RUNNING, root not settled $ST_WAITROOT)"

        # 3. analyse points one by one, plot a PMT as soon as its points are done
        local i=0 prev="" r
        for key in "${READY[@]}"; do
            [ -f "$STOP_FILE" ] && break
            i=$(( i + 1 ))
            [[ "$key" =~ ^[^/]+/([^/]+)/([^/]+)/(.+)$ ]]
            scan=${BASH_REMATCH[1]}; pmt=${BASH_REMATCH[2]}; pt=${BASH_REMATCH[3]}; sp="$scan/$pmt"
            if [ -n "$prev" ] && [ "$prev" != "$sp" ] && [ -n "${DIRTY[$prev]}" ]; then
                do_merge_plot "$prev"; unset 'DIRTY[$prev]'
            fi
            prev=$sp
            maybe_report
            ST_STATE="point analysis  ($i/${#READY[@]})"; ST_CUR="$sp/$pt  (charge + timing fit + plots + SiPM)"; write_status
            r=$(analyse_point "${key%%/*}" "$scan" "$pmt" "$pt")
            if [[ "$r" == POINT_OK* ]]; then
                ANA[$key]=${JOB[$key]}; unset 'NGCNT[$key]'
                printf '%s\t%s\t%s\n' "$key" "${JOB[$key]}" "$(date '+%F %T')" >> "$ANA_LIST"
                N_DONE=$(( N_DONE + 1 )); DIRTY[$sp]=1
                log "[DONE]    $key  (${r#POINT_OK:})"
            else
                point_ng "$key" "${JOB[$key]}" "${r#POINT_NG:}"
            fi
        done
        for sp in "${!DIRTY[@]}"; do [ -f "$STOP_FILE" ] && break; do_merge_plot "$sp"; done
        ST_CUR=""
    }

    if (( REPLOT )); then
        local -A PM=()
        for k in "${!ANA[@]}"; do [[ "$k" =~ ^[^/]+/([^/]+/[^/]+)/ ]] && PM[${BASH_REMATCH[1]}]=1; done
        log "[REPLOT]  ${#PM[@]} PMT(s)"
        for k in "${!PM[@]}"; do [ -f "$STOP_FILE" ] && break; do_merge_plot "$k"; done
    fi
    if (( PUBLISH )); then
        for k in "${!ANA[@]}" "${!WF[@]}" "${!F4[@]}"; do
            [[ "$k" =~ ^[^/]+/(scan_([0-9]{8})_[0-9]{6}/[^/]+)/ ]] || continue
            [[ "${BASH_REMATCH[2]}" < "$MIN_DATE" ]] && continue
            PUBQ[${BASH_REMATCH[1]}]=1
        done
        log "[PUBLISH] ${#PUBQ[@]} PMT(s)"
    fi
    (( ${#PUBQ[@]} )) && publish_pending

    log "[START]   watching $SUBMIT_LIST$( (( REPORT_ON )) && echo ", daily report as soon as a day is analysed (check every $REPORT_CHECK_MIN min)")"
    maybe_report
    while [ ! -f "$STOP_FILE" ]; do
        local cstart; cstart=$(date +%s)
        cycle_once
        [ -f "$STOP_FILE" ] || fit4_stage
        [ -f "$STOP_FILE" ] || waveform_stage
        [ -f "$STOP_FILE" ] || publish_pending
        ST_STATE="idle"
        while [ ! -f "$STOP_FILE" ]; do
            maybe_report; ST_STATE="idle"
            local next=$(( cstart + INTERVAL ))
            (( $(date +%s) >= next )) && break
            ST_NEXT=$(date -d "@$next" '+%H:%M:%S'); write_status
            sleep 1
        done
    done
    ST_STATE="stopped"; write_status
    log "[STOP]    stopped by user"
}

# ============================ Main (foreground) ======================
worker < /dev/null &
WPID=$!
exec 7>&-

cleanup() {
    touch "$STOP_FILE"
    wait "$WPID" 2>/dev/null
    rm -f "$STOP_FILE" "$REPORT_FILE"
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current point)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

AUS analysis started  (PID $WPID)
  input  : $SUBMIT_LIST  (scans >= $MIN_DATE)
  point  : sukap:$SUKAP_OUT_BASE/scan_.../<PMT>/thetaX_phiY/{charge,time,plots}/   (aus_run_point.sh -vcut $VCUT $POINT_OPTS)
  plots  : sukap:$SUKAP_OUT_BASE/scan_.../<PMT>/{charge,time}/
  wave   : sukap:$SUKAP_OUT_BASE/scan_.../<PMT>/waveformdist/   (max $WF_PER_CYCLE points per cycle)
  web    : sukap:$WEB_BASE/scan_.../<PMT>/{charge,timing,waveformdist,plots,fit4}
  fit4   : $( [ -n "$VTHR" ] && echo "Vthr ${VTHR} mV -> sukap:$SUKAP_OUT_BASE/scan_.../<PMT>/fit4/{charge,timing,summary}  (max $FIT4_PER_CYCLE points per cycle)" || echo off)
  cycle  : every $((INTERVAL/60)) min
  log    : $LOG_FILE
  report : $( (( REPORT_ON )) && echo "as soon as a day is analysed (check every $REPORT_CHECK_MIN min) -> $REPORT_DIR, $WEB_BASE/daily_report" || echo off)
Commands:  status | log | report [YYYYMMDD] | rebuild YYYYMMDD [YYYYMMDD] | quit | help
EOF

if [ -t 0 ]; then
    printf '> '
    while kill -0 "$WPID" 2>/dev/null; do
        if read -r -t 1 cmd; then
            case "$cmd" in
                status|s|st)   cat "$STATUS_FILE" 2>/dev/null || echo "starting..." ;;
                log|l)         tail -n 30 "$LOG_FILE" ;;
                rebuild\ *)    set -- $cmd; d1=$2; d2=${3:-$2}
                               if [[ "$d1" =~ ^[0-9]{8}$ && "$d2" =~ ^[0-9]{8}$ ]] && [[ ! "$d1" > "$d2" ]]; then
                                   echo "rebuild $d1 $d2" > "$REPORT_FILE"
                                   echo "daily reports $d1 .. $d2 are made again after the current step (one per day)"
                               else echo "usage: rebuild YYYYMMDD [YYYYMMDD]"; fi ;;
                report|report\ *)
                               d=${cmd#report}; d=${d// /}
                               [ -z "$d" ] && d=$(date -d yesterday +%Y%m%d)
                               if [[ "$d" =~ ^[0-9]{8}$ ]]; then echo "$d" > "$REPORT_FILE"
                                   echo "daily report $d starts after the current step"
                               else echo "usage: report [YYYYMMDD]"; fi ;;
                quit|q|exit|stop)
                               echo "Stopping after the current point..."
                               cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log  : last 30 log lines"
                               echo "report [YYYYMMDD] : make the daily report of that night now (default: yesterday)"
                               echo "rebuild YYYYMMDD [YYYYMMDD] : make the reports of these days again from scratch"
                               echo "quit   : stop (after the current point)" ;;
                "")            ;;
                *)             echo "unknown command '$cmd'  (status | log | report [YYYYMMDD] | rebuild D1 [D2] | quit | help)" ;;
            esac
            printf '> '
        fi
    done
else
    wait "$WPID"
fi
cleanup