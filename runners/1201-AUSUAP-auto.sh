#!/bin/bash
# =====================================================================
#  1201-AUSUAP-auto.sh  –  automatic AUS analysis (fit4 only) + daily report
#  Run on : Shifter PC (precalib@10.200.102.69), in its own terminal
#           order:  1112-AUSbackup.sh  ->  1113-AUSjobsubmission.sh  ||  1201-AUSwaveform.sh  ->  1201-AUSUAP-auto.sh
#  Replaces 1113-AUSUAP-auto.sh (old point analysis, merge plots, web copies) and 1129-AUSfit4-allpoint.sh.
#
#  Usage :  ./1201-AUSUAP-auto.sh [-date YYYYMMDD] [-resummary] [-sync] [-no-report]
#           ./1201-AUSUAP-auto.sh status      (show the status from another terminal)
#
#  Input  : VSUBMIT_LIST of 1113-AUSjobsubmission.sh (fixed-threshold jobs, aus_raw2root_vthr.py, VTHR 1.6 / 2.4 mV)
#  Every INTERVAL seconds (at once again while points are waiting):
#    1. fit4 of every point whose job has finished (both ROOT files there, unchanged for ROOT_SETTLE s),
#       at most FIT4_PER_CYCLE per cycle, oldest first:   runners/aus_fit4_point.py
#         storage/scan_.../<PMT>/fit4/charge/   thetaX_phiY_vthr1p6mV.png (+ _steps, _ped2g, _ped2gtotal), _all_vthr_*.png
#         storage/scan_.../<PMT>/fit4/timing/   thetaX_phiY_vthr1p6mV_<timing fit>.png, thetaX_phiY_delta_t_all.png
#         storage/scan_.../<PMT>/fit4/summary/  thetaX_phiY_vthr1p6mV_valley_dt*.png, _dt2d_all.png, _valley_dt_all.png
#         storage/scan_.../<PMT>/fit4/          thetaX_phiY_vthr_summary.csv, fit4_summary_<PMT>.csv, logs/, emg/
#         (the ROOT files stay in storage/scan_.../<PMT>/outputs_vthr1p6mV/, outputs_vthr2p4mV/)
#    2. per-PMT summary of every PMT whose fit4_summary CSV changed:   runners/aus_fit4_allpoint_anal.py
#         storage/scan_.../<PMT>/fit4/all_point/  gain, relative gain, relative QE, TTS, ... maps / vs phi / vs theta,
#                                                 all-point images, fit4_allpoint_<PMT>.csv
#         storage/scan_.../<PMT>/fit4/ped_fit/    pedestal 1G / 2G fit of every point, maps, ped_fit_<PMT>.csv
#    3. copy of the PMT to the check directory:   check/scan_.../<PMT>/fit4/{charge,timing,summary,all_point,ped_fit}
#         (PNG + CSV; the waveform plots are copied there by 1201-AUSwaveform.sh)
#    4. daily report of a day (scans started DAY 00:00 .. 24:00) as soon as its analysis is finished
#       (checked every REPORT_CHECK_MIN; ready = every scan / PMT of the day analysed and its maps up to date):
#         runners/aus_daily_report.py -> storage/daily_report/AUS_daily_report_YYYYMMDD.pdf
#         + copy to web/daily_report/       (web = only waveformdist and daily_report)
#       commands "report [YYYYMMDD]" (make it now) and "rebuild YYYYMMDD [YYYYMMDD]" (again from scratch)
#  storage = SUKAP_OUT_BASE, check = CHECK_BASE, web = WEB_BASE (below)
#  Done points: FIT4_LIST (with the job id; a re-submitted point is analysed again); 3 failures -> given up.
#  -resummary : remake the per-PMT summary (step 2 + 3) of every PMT once at start
#  -sync      : copy the fit4 results of every PMT to the check directory once at start
#
#  While running, type in this terminal:  status | log | now | summary SCAN/PMT | report [YYYYMMDD] |
#                                         rebuild YYYYMMDD [YYYYMMDD] | quit | help
# =====================================================================

# ============================ Settings ===============================
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_RAW_BASE="/disk03/hk04/precalib/production/aus"              # raw: <base>/<elec>/scan_.../<PMT>/wavesave_*
SUKAP_OUT_BASE="/disk03/hk04/precalib/production/aus/processed"    # storage: every fit4 result (ROOT, CSV, PNG, PDF)
CHECK_BASE="/disk03/hk04/precalib/production/aus/check"            # check: PNG + CSV copies of fit4 (+ waveformdist)
WEB_BASE="/home/hkpd/public_html/precalib/aus_daily_check"         # web: only waveformdist and daily_report
REPORT_DIR="$SUKAP_OUT_BASE/daily_report"                          # AUS_daily_report_YYYYMMDD.pdf
ENV_PLOT_DIR="/disk03/hk04/precalib/production/env/plot"           # ENV plots of 1115-ENVbackup.sh (page 2)
ELEC="caendigi"

UAP_DIR="/disk03/usr8/kanai062/UAP-Shifter"
CONDA_SH="$UAP_DIR/miniforge3/etc/profile.d/conda.sh"
CONDA_ENV="$UAP_DIR/miniforge3/envs/hkprecal-uap"
FIT4_PY="$UAP_DIR/runners/aus_fit4_point.py"
ALLPOINT_PY="$UAP_DIR/runners/aus_fit4_allpoint_anal.py"
REPORT_PY="$UAP_DIR/runners/aus_daily_report.py"

VTHR="${VTHR:-1.6,2.4}"             # fixed PMT thresholds [mV] (same as 1113-AUSjobsubmission.sh)
FIT4_PER_CYCLE=${FIT4_PER_CYCLE:-30}
SLOT_MAP="${SLOT_MAP:-3:1,5:2}"     # pmt_ch -> PMT #1 / #2 on the first report page
REPORT_ON=1
REPORT_CHECK_MIN=${REPORT_CHECK_MIN:-30}   # [min] between "is the report of the day ready?" checks
REPORT_LOOKBACK=${REPORT_LOOKBACK:-3}      # days back that are still checked (yesterday = 1)

INTERVAL=${INTERVAL:-300}           # [s] between cycles when nothing is waiting
ROOT_SETTLE=${ROOT_SETTLE:-60}      # [s] ROOT files unchanged for this long
SUM_SETTLE=${SUM_SETTLE:-60}        # [s] fit4_summary CSV unchanged for this long before the PMT summary
MAX_NG=3

LOG_DIR="$HOME/precal_transfer_logs"
VSUBMIT_LIST="$LOG_DIR/AUSjobs_vthr_submitted.list"     # written by 1113-AUSjobsubmission.sh
FIT4_LIST="$LOG_DIR/AUSana_fit4_done.list"              # key<TAB>job id<TAB>date   (same file as before)
REPORT_DONE_LIST="$LOG_DIR/AUSreport_fit4_done.list"    # YYYYMMDD<TAB>made at
STATUS_FILE="/tmp/precal_AUSana.status"
STOP_FILE="/tmp/precal_AUSana.stop"
NOW_FILE="/tmp/precal_AUSana.now"
CMD_FILE="/tmp/precal_AUSana.report"      # report / rebuild / summary commands
INSTANCE_LOCK="/tmp/precal_AUSana.lock"   # same lock as 1113-AUSUAP-auto.sh: never both at once
SSH_CTRL="/tmp/precal-ana-ssh-%r@%h-%p"
SUKAP_COMMON="-p $SUKAP_PORT -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=8 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"

# ============================ Helpers ================================
sbash() { sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" 'bash -s' 7>&-; }
remote_env() {
    cat <<EOF
set +u
source '$CONDA_SH' && conda activate '$CONDA_ENV' || { echo 'REMOTE_ERR:conda'; exit; }
export UAP_HOME='$UAP_DIR' PYTHONPATH='$UAP_DIR':\${PYTHONPATH:-} MPLBACKEND=Agg
EOF
}
usage() {
    cat <<EOF
Usage:  $0 [-date YYYYMMDD] [-resummary] [-sync] [-no-report]
        $0 status
  -date YYYYMMDD   only scans scan_YYYYMMDD_* on/after this date (default: all)
  -resummary       remake the per-PMT summary of every PMT once at start
  -sync            copy the fit4 results of every PMT to the check directory once at start
  -no-report       no daily report
Env overrides: VTHR FIT4_PER_CYCLE INTERVAL ROOT_SETTLE REPORT_CHECK_MIN REPORT_LOOKBACK SLOT_MAP
EOF
}

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "AUS analysis is not running."; fi
    exit 0
fi
MIN_DATE=00000000; RESUM=0; SYNC=0
while [ $# -gt 0 ]; do
    case "$1" in
        -date|--date) MIN_DATE="$2"; shift 2 ;;
        -resummary|--resummary) RESUM=1; shift ;;
        -sync|--sync) SYNC=1; shift ;;
        -no-report|--no-report) REPORT_ON=0; shift ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
[[ "$MIN_DATE" =~ ^[0-9]{8}$ ]] || { echo "-date must be YYYYMMDD (got '$MIN_DATE')"; exit 1; }
[[ "$VTHR" =~ ^[0-9.]+(,[0-9.]+)*$ ]] || { echo "VTHR must be like 1.6,2.4 (got '$VTHR')"; exit 1; }
VTAGS=""; for v in ${VTHR//,/ }; do VTAGS+="$(printf 'vthr%.1fmV' "$v" | tr . p) "; done     # 1.6 -> vthr1p6mV
for c in sshpass flock; do command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }; done

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "an AUS analysis script (1201-AUSUAP-auto.sh or the old 1113-AUSUAP-auto.sh) is already running."; exit 1; }
mkdir -p "$LOG_DIR"; touch "$VSUBMIT_LIST" "$FIT4_LIST"; rm -f "$STOP_FILE" "$NOW_FILE" "$CMD_FILE"
if [ ! -f "$REPORT_DONE_LIST" ]; then           # first start: older days are left alone (rebuild command: again)
    for (( k=REPORT_LOOKBACK; k>=2; k-- )); do printf '%s\tbefore\n' "$(date -d "$k days ago" +%Y%m%d)"; done > "$REPORT_DONE_LIST"
fi
[ -s "$VSUBMIT_LIST" ] || echo "NOTE: $VSUBMIT_LIST is empty – has 1113-AUSjobsubmission.sh submitted fit4 jobs?"

read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-
echo "Checking the environment on sukap as $SUKAP_USER ..."
CHK=$( { remote_env; cat <<EOF
for f in '$FIT4_PY' '$ALLPOINT_PY' '$REPORT_PY' '$UAP_DIR/runners/aus_vthr_study.py' '$UAP_DIR/uap/fit/aus_charge_fit4.py'; do
    [ -r "\$f" ] || echo "NG: cannot read \$f  (UAP-Shifter patches 0030-0034?)"
done
python3 -c 'import uproot, iminuit, scipy, pandas, matplotlib, PIL' 2>&1 | tail -1 | sed 's/^./NG: python: &/'
for d in '$SUKAP_OUT_BASE' '$CHECK_BASE' '$REPORT_DIR' '$WEB_BASE'; do
    mkdir -p "\$d" 2>/dev/null && [ -w "\$d" ] || echo "NG: cannot write \$d"
done
chmod a+rx '$WEB_BASE' 2>/dev/null
echo CHECK_END
EOF
} | sbash 2>&1)
grep -q CHECK_END <<< "$CHK" || { echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; echo "$CHK"; exit 1; }
grep -q '^NG:' <<< "$CHK" && { echo "ERROR: environment problem on sukap:"; grep '^NG:' <<< "$CHK" | sed 's/^/  /'; exit 1; }

LOG_FILE="$LOG_DIR/AUSana_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== AUS automatic analysis (fit4) ==="
    echo "Started  : $(date '+%F %T')"
    echo "Input    : $VSUBMIT_LIST  (scans >= $MIN_DATE)"
    echo "fit4     : Vthr ${VTHR} mV ($VTAGS), max $FIT4_PER_CYCLE points per cycle"
    echo "Storage  : $SUKAP_OUT_BASE/scan_.../<PMT>/fit4,  $REPORT_DIR"
    echo "Check    : $CHECK_BASE/scan_.../<PMT>/fit4"
    echo "Web      : $WEB_BASE/daily_report"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    declare -A F4 F4NG F4FAIL SUMNG REPDONE RWAITMSG
    local k j rest
    while IFS=$'\t' read -r k j rest; do [ -n "$k" ] && F4[$k]="$j"; done < "$FIT4_LIST"
    while IFS=$'\t' read -r k rest; do [ -n "$k" ] && REPDONE[$k]=1; done < "$REPORT_DONE_LIST"
    ST_STATE="starting"; ST_CUR=""; ST_LAST="-"; ST_NEXT="-"
    N_F4=0; N_F4NG=0; ST_F4="-"; N_SUM=0; N_SUMNG=0; ST_SUM="-"
    ST_REPORT="-"; ST_NEXT_REPORT="-"; NEXT_CHECK=0; ST_RWAIT=""

    write_status() {
        {
            echo "============ AUS analysis (fit4) status ($(date '+%H:%M:%S')) ============"
            echo "State     : $ST_STATE"
            [ -n "$ST_CUR" ] && echo "            $ST_CUR"
            echo "Input     : $VSUBMIT_LIST  (scans >= $MIN_DATE)"
            echo "fit4      : done $N_F4   NG $N_F4NG   $ST_F4   (Vthr ${VTHR} mV, max $FIT4_PER_CYCLE per cycle)"
            echo "PMT sum.  : done $N_SUM   NG $N_SUMNG   $ST_SUM   (maps, all points, pedestal fits -> storage + check)"
            echo "Report    : last $ST_REPORT      next check $ST_NEXT_REPORT"
            [ -n "$ST_RWAIT" ] && echo "            waiting: $ST_RWAIT"
            echo "Last cycle: $ST_LAST      Next cycle : $ST_NEXT"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 6 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
    }

    # ---- 1. fit4 of one point: $1 scan  $2 pmt  $3 point -> AUS_FIT4_POINT_OK / _NG line
    fit4_point() {
        { remote_env; cat <<EOF
python3 '$FIT4_PY' --pmt-dir '$SUKAP_OUT_BASE/$1/$2' --raw-dir '$SUKAP_RAW_BASE/$ELEC/$1/$2' --point '$3' --vthr '$VTHR' 2>&1 | tail -3
EOF
        } | sbash 2>&1 | grep -E '^(AUS_FIT4_POINT_|REMOTE_ERR)' | tail -1
    }
    fit4_stage() {      # returns 0 if ready points are left for the next cycle
        local key sig jobtxt dt jid out a b c now mt n=0 r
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
        (( ${#CAND[@]} )) || { ST_F4="nothing to do"; return 1; }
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
        grep -q '^PJSTAT_RC:0' <<< "$out" || { log "[FIT4]    cannot run pjstat on sukap – retry at the next cycle"; return 1; }
        while read -r a b c; do
            case "$a" in JOB) PJ[${b%%[*}]=1 ;; ROOT) RST[$b]=$c ;; NOW) now=$b ;; esac
        done <<< "$out"
        [[ "$now" =~ ^[0-9]+$ ]] || now=$(date +%s)
        local nrun=0
        for key in "${CAND[@]}"; do
            jid=${JOB[$key]}
            if [ -n "$jid" ] && [ -n "${PJ[$jid]}" ]; then nrun=$(( nrun + 1 )); continue; fi
            mt=${RST[$key]:-NONE}
            if [ "$mt" = NONE ]; then
                if [ -n "$jid" ] && [ "${F4FAIL[$key]}" != "$jid" ]; then
                    F4FAIL[$key]=$jid
                    log "[JOBFAIL] $key – job $jid finished but ROOT file(s) missing ($VTAGS) (see <PMT>/logs/${key##*/}_vthr.log)"
                fi
                continue
            fi
            (( now - mt < ROOT_SETTLE )) && continue
            READY+=("$key")
        done
        ST_F4="ready ${#READY[@]}   jobs running $nrun"
        (( ${#READY[@]} )) || return 1
        mapfile -t READY < <(printf '%s\n' "${READY[@]}" | sort)
        local nmax=$(( ${#READY[@]} < FIT4_PER_CYCLE ? ${#READY[@]} : FIT4_PER_CYCLE ))
        log "[FIT4]    ${#READY[@]} point(s) ready (jobs running $nrun), $nmax this cycle"
        for key in "${READY[@]}"; do
            [ -f "$STOP_FILE" ] && break
            (( n >= FIT4_PER_CYCLE )) && break
            n=$(( n + 1 ))
            do_commands; maybe_report
            [[ "$key" =~ ^[^/]+/([^/]+)/([^/]+)/(.+)$ ]]
            local sc=${BASH_REMATCH[1]} pm=${BASH_REMATCH[2]} pt=${BASH_REMATCH[3]}
            ST_STATE="fit4  ($n/$nmax this cycle, ${#READY[@]} ready)"
            ST_CUR="$sc/$pm/$pt  (charge + timing fit at ${VTHR} mV)"; write_status
            r=$(fit4_point "$sc" "$pm" "$pt")
            if [[ "$r" == AUS_FIT4_POINT_OK* ]]; then
                F4[$key]=${JOB[$key]}; unset 'F4NG[$key]'; N_F4=$(( N_F4 + 1 ))
                printf '%s\t%s\t%s\n' "$key" "${JOB[$key]}" "$(date '+%F %T')" >> "$FIT4_LIST"
                log "[FIT4]    $key  ${r#AUS_FIT4_POINT_OK $pt }"
            else
                F4NG[$key]=$(( ${F4NG[$key]:-0} + 1 )); N_F4NG=$(( N_F4NG + 1 ))
                log "[FIT4 NG] $key – ${r:-no answer from sukap}   (attempt ${F4NG[$key]}/$MAX_NG, see <PMT>/fit4/logs/$pt.log)"
                (( F4NG[$key] >= MAX_NG )) && log "[FIT4 GAVE UP] $key"
            fi
        done
        ST_F4="ready $(( ${#READY[@]} - n ))   jobs running $nrun"; ST_CUR=""
        (( ${#READY[@]} > n ))
    }

    # ---- 2 + 3. per-PMT summary and copy to the check directory
    # PMTs whose fit4_summary CSV is newer than their last summary: "scan/pmt csv-mtime"  ($1 = 1: every PMT)
    find_stale() {
        sbash 2>/dev/null <<EOF
now=\$(date +%s)
for c in '$SUKAP_OUT_BASE'/scan_*/*/fit4/fit4_summary_*.csv; do
    [ -f "\$c" ] || continue
    f=\${c%/fit4_summary_*}; pd=\${f%/fit4}; pmt=\${pd##*/}; sd=\${pd%/*}; scan=\${sd##*/}
    [[ "\${scan:5:8}" < "$MIN_DATE" ]] && continue
    m=\$(stat -c %Y "\$c")
    [ "$1" = 1 ] || (( now - m >= $SUM_SETTLE )) || continue
    if [ "$1" = 1 ] || [ ! -f "\$f/all_point/.made" ] || [ "\$c" -nt "\$f/all_point/.made" ]; then echo "STALE \$scan/\$pmt \$m"; fi
done
echo FIND_END
EOF
    }
    # $1 scan/pmt -> SUM_OK:<points> <files copied to check> / SUM_NG:<msg>
    summary_one() {
        local pd="$SUKAP_OUT_BASE/$1" ck="$CHECK_BASE/$1/fit4"
        { remote_env; cat <<EOF
f='$pd/fit4'; c=\$(ls "\$f"/fit4_summary_*.csv 2>/dev/null | head -1)
[ -n "\$c" ] || { echo "SUM_NG:no fit4_summary CSV"; exit; }
mkdir -p "\$f/all_point" && touch -r "\$c" "\$f/all_point/.made.new"      # stamp = CSV time at the start
python3 '$ALLPOINT_PY' '$pd' > "\$f/all_point/allpoint.log" 2>&1
r=\$(grep '^FIT4_ALLPOINT_DONE' "\$f/all_point/allpoint.log" | tail -1)
[ -n "\$r" ] || { echo "SUM_NG:\$(tail -1 "\$f/all_point/allpoint.log")"; exit; }
mv -f "\$f/all_point/.made.new" "\$f/all_point/.made"
n=0
for d in charge timing summary all_point ped_fit; do
    mkdir -p '$ck'/\$d || { echo "SUM_NG:cannot create $ck/\$d"; exit; }
    for x in "\$f"/\$d/*.png "\$f"/\$d/*.csv; do [ -f "\$x" ] && cp -pu "\$x" '$ck'/\$d/ && n=\$((n+1)); done
done
for x in "\$f"/*.csv; do [ -f "\$x" ] && cp -pu "\$x" '$ck'/ && n=\$((n+1)); done
echo "SUM_OK:\${r##* } \$n"
EOF
        } | sbash 2>&1 | grep -E '^(SUM_|REMOTE_ERR)' | tail -1
    }
    summary_pmt() {     # $1 scan/pmt  $2 csv mtime (for the NG count)
        local sp=$1 m=$2 r
        ST_CUR="$sp  (maps, all points, pedestal fits -> storage, check)"; write_status
        r=$(summary_one "$sp")
        if [[ "$r" == SUM_OK:* ]]; then
            set -- ${r#SUM_OK:}
            N_SUM=$(( N_SUM + 1 )); unset 'SUMNG[$sp|$m]'
            log "[SUMMARY] $sp  $1 point(s) -> fit4/all_point, fit4/ped_fit;  check: $2 file(s) updated"
        else
            SUMNG[$sp|$m]=$(( ${SUMNG[$sp|$m]:-0} + 1 )); N_SUMNG=$(( N_SUMNG + 1 ))
            log "[SUM NG]  $sp – ${r:-no answer from sukap}   (attempt ${SUMNG[$sp|$m]}/$MAX_NG, see fit4/all_point/allpoint.log)"
        fi
    }
    summary_stage() {   # $1 = 1: every PMT
        local out a sp m i=0
        local -a TODO=()
        ST_STATE="PMT summary: looking for updated fit4 results"; write_status
        out=$(find_stale "$1")
        grep -q FIND_END <<< "$out" || { log "[SUMMARY] cannot reach sukap – retry at the next cycle"; return; }
        while read -r a sp m; do
            [ "$a" = STALE ] || continue
            (( ${SUMNG[$sp|$m]:-0} >= MAX_NG )) && continue
            TODO+=("$sp $m")
        done <<< "$out"
        ST_SUM="to do ${#TODO[@]}"
        for a in "${TODO[@]}"; do
            [ -f "$STOP_FILE" ] && break
            i=$(( i + 1 )); ST_STATE="PMT summary  ($i/${#TODO[@]})"
            summary_pmt "${a% *}" "${a##* }"
            do_commands; maybe_report
        done
        ST_SUM="to do 0"; ST_CUR=""
    }
    sync_check() {      # every PMT with fit4 results -> check directory (no new plots)
        local r
        ST_STATE="sync: copying the fit4 results of every PMT to the check directory"; write_status
        r=$(sbash 2>&1 <<EOF | grep '^SYNC' | tail -1
n=0; m=0
for f in '$SUKAP_OUT_BASE'/scan_*/*/fit4; do
    [ -d "\$f" ] || continue
    sp=\${f#'$SUKAP_OUT_BASE'/}; sp=\${sp%/fit4}
    [[ "\${sp:5:8}" < "$MIN_DATE" ]] && continue
    for d in charge timing summary all_point ped_fit; do
        [ -d "\$f/\$d" ] || continue
        mkdir -p '$CHECK_BASE'/"\$sp"/fit4/\$d
        for x in "\$f"/\$d/*.png "\$f"/\$d/*.csv; do [ -f "\$x" ] && cp -pu "\$x" '$CHECK_BASE'/"\$sp"/fit4/\$d/ && n=\$((n+1)); done
    done
    for x in "\$f"/*.csv; do [ -f "\$x" ] && cp -pu "\$x" '$CHECK_BASE'/"\$sp"/fit4/ && n=\$((n+1)); done
    m=\$((m+1))
done
echo "SYNC \$m \$n"
EOF
)
        log "[SYNC]    ${r:-no answer from sukap}  (PMTs, files) -> check"
    }

    # ---- 4. daily report
    make_report() {     # $1 YYYYMMDD  $2 "--rebuild" (optional)
        local d=$1 rb=$2 r
        ST_STATE="daily report $d${rb:+ (rebuild)}"; ST_CUR=""; write_status
        r=$( { remote_env; cat <<EOF
mkdir -p '$REPORT_DIR'
python3 '$REPORT_PY' --date '$d' --processed '$SUKAP_OUT_BASE' --raw-base '$SUKAP_RAW_BASE' $rb \
    --vthr '$VTHR' --env-dir '$ENV_PLOT_DIR' --out-dir '$REPORT_DIR' --slot-map '$SLOT_MAP' > '$REPORT_DIR/report_$d.log' 2>&1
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
            log "[REPORT]  $d${rb:+ (rebuild)}  -> storage daily_report/AUS_daily_report_$d.pdf, web daily_report/  (${r#REP_OK:})"
            [ -n "${REPDONE[$d]}" ] || printf '%s\t%s\n' "$d" "$(date '+%F %T')" >> "$REPORT_DONE_LIST"
            REPDONE[$d]=1
        else
            ST_REPORT+=" NG"; log "[REPORT NG] $d – ${r#REP_NG:}  (see $REPORT_DIR/report_$d.log)"
        fi
    }
    check_report() {    # $1 YYYYMMDD -> DAILY_REPORT_READY / DAILY_REPORT_WAIT line
        { remote_env; cat <<EOF
python3 '$REPORT_PY' --date '$1' --check --processed '$SUKAP_OUT_BASE' --raw-base '$SUKAP_RAW_BASE' \
    --vthr '$VTHR' --out-dir '$REPORT_DIR' --slot-map '$SLOT_MAP' 2>/dev/null | tail -1
EOF
        } | sbash 2>&1 | grep -E '^DAILY_REPORT_(READY|WAIT)' | tail -1
    }
    maybe_report() {    # the report of every finished day (checked every REPORT_CHECK_MIN)
        (( REPORT_ON )) || { ST_NEXT_REPORT="off"; return; }
        if (( $(date +%s) >= NEXT_CHECK )); then
            NEXT_CHECK=$(( $(date +%s) + REPORT_CHECK_MIN * 60 ))
            local k d r w=""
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
                    [ "${RWAITMSG[$d]}" = "$r" ] || log "[REPORT]  $d waits: $r"
                    RWAITMSG[$d]=$r; w+="${w:+;  }$d (${r:0:90})"
                else
                    log "[REPORT]  $d: cannot check on sukap (${r:-no answer}) – retry in $REPORT_CHECK_MIN min"
                fi
            done
            ST_RWAIT=$w
        fi
        ST_NEXT_REPORT=$(date -d "@$NEXT_CHECK" '+%m/%d %H:%M')
    }

    do_commands() {     # report / rebuild / summary commands from the terminal
        [ -f "$CMD_FILE" ] || return
        local c d1 d2; c=$(cat "$CMD_FILE"); rm -f "$CMD_FILE"
        if [[ "$c" =~ ^rebuild\ ([0-9]{8})\ ([0-9]{8})$ ]]; then
            d1=${BASH_REMATCH[1]}; d2=${BASH_REMATCH[2]}
            log "[REBUILD] daily reports $d1 .. $d2"
            while [[ ! "$d1" > "$d2" ]] && [ ! -f "$STOP_FILE" ]; do
                make_report "$d1" "--rebuild"; d1=$(date -d "$d1 + 1 day" +%Y%m%d)
            done
        elif [[ "$c" =~ ^report\ ([0-9]{8})$ ]]; then
            make_report "${BASH_REMATCH[1]}"
        elif [[ "$c" =~ ^summary\ (scan_[0-9]{8}_[0-9]{6}/[^/[:space:]]+)$ ]]; then
            ST_STATE="PMT summary (command)"; summary_pmt "${BASH_REMATCH[1]}" cmd
        fi
    }

    log "[START]   watching $VSUBMIT_LIST$( (( REPORT_ON )) && echo ", daily report as soon as a day is analysed (check every $REPORT_CHECK_MIN min)")"
    (( SYNC )) && sync_check
    (( RESUM )) && { log "[RESUMMARY] every PMT once"; summary_stage 1; }
    local cstart next more
    while [ ! -f "$STOP_FILE" ]; do
        cstart=$(date +%s); rm -f "$NOW_FILE"
        do_commands
        fit4_stage && more=1 || more=0
        [ -f "$STOP_FILE" ] || summary_stage 0
        [ -f "$STOP_FILE" ] || { do_commands; maybe_report; }
        ST_LAST=$(date '+%m/%d %H:%M:%S')
        (( more )) && continue                         # fit4 points left: next cycle at once
        ST_STATE="idle"; ST_CUR=""
        while [ ! -f "$STOP_FILE" ] && [ ! -f "$NOW_FILE" ]; do
            do_commands; maybe_report; ST_STATE="idle"
            next=$(( cstart + INTERVAL ))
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
    rm -f "$STOP_FILE" "$NOW_FILE" "$CMD_FILE"
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current point)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

AUS analysis (fit4) started  (PID $WPID)
  input  : $VSUBMIT_LIST  (scans >= $MIN_DATE)
  fit4   : Vthr ${VTHR} mV, max $FIT4_PER_CYCLE points per cycle
  storage: $SUKAP_OUT_BASE/scan_.../<PMT>/fit4/{charge,timing,summary,all_point,ped_fit},  $REPORT_DIR
  check  : $CHECK_BASE/scan_.../<PMT>/fit4/
  web    : $WEB_BASE/daily_report   (waveformdist: 1201-AUSwaveform.sh)
  report : $( (( REPORT_ON )) && echo "as soon as a day is analysed (check every $REPORT_CHECK_MIN min)" || echo off)
  log    : $LOG_FILE
Commands:  status | log | now | summary SCAN/PMT | report [YYYYMMDD] | rebuild YYYYMMDD [YYYYMMDD] | quit | help
EOF
if [ -t 0 ]; then
    printf '> '
    while kill -0 "$WPID" 2>/dev/null; do
        if read -r -t 1 cmd; then
            case "$cmd" in
                status|s|st)   cat "$STATUS_FILE" 2>/dev/null || echo "starting..." ;;
                log|l)         tail -n 30 "$LOG_FILE" ;;
                now|n)         touch "$NOW_FILE"; echo "next cycle starts within a few seconds" ;;
                summary\ *)    set -- $cmd
                               if [[ "$2" =~ ^scan_[0-9]{8}_[0-9]{6}/[^/]+$ ]]; then echo "summary $2" > "$CMD_FILE"
                                   echo "summary of $2 after the current step"
                               else echo "usage: summary scan_YYYYMMDD_HHMMSS/<PMT>"; fi ;;
                rebuild\ *)    set -- $cmd; d1=$2; d2=${3:-$2}
                               if [[ "$d1" =~ ^[0-9]{8}$ && "$d2" =~ ^[0-9]{8}$ ]] && [[ ! "$d1" > "$d2" ]]; then
                                   echo "rebuild $d1 $d2" > "$CMD_FILE"
                                   echo "daily reports $d1 .. $d2 are made again after the current step (one per day)"
                               else echo "usage: rebuild YYYYMMDD [YYYYMMDD]"; fi ;;
                report|report\ *)
                               d=${cmd#report}; d=${d// /}
                               [ -z "$d" ] && d=$(date -d yesterday +%Y%m%d)
                               if [[ "$d" =~ ^[0-9]{8}$ ]]; then echo "report $d" > "$CMD_FILE"
                                   echo "daily report $d starts after the current step"
                               else echo "usage: report [YYYYMMDD]"; fi ;;
                quit|q|exit|stop)
                               echo "Stopping after the current point..."; cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log : last 30 log lines      now : next cycle now"
                               echo "summary SCAN/PMT : remake the per-PMT summary of that PMT"
                               echo "report [YYYYMMDD] : make the daily report of that day now (default: yesterday)"
                               echo "rebuild YYYYMMDD [YYYYMMDD] : make the reports of these days again from scratch"
                               echo "quit   : stop (after the current point)" ;;
                "")            ;;
                *)             echo "unknown command '$cmd'  (status | log | now | summary | report | rebuild | quit | help)" ;;
            esac
            printf '> '
        fi
    done
else
    wait "$WPID"
fi
cleanup
