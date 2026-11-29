#!/bin/bash
# =====================================================================
#  1129-AUSfit4-allpoint.sh  –  per-PMT summary of the fit4 analysis (all points, maps, pedestal fits)
#  Run on : Shifter PC (precalib@10.200.102.69), in its own terminal, next to 1113-AUSUAP-auto.sh
#
#  Usage :  ./1129-AUSfit4-allpoint.sh [-date YYYYMMDD] [-all]
#           ./1129-AUSfit4-allpoint.sh status      (show the status from another terminal)
#
#  Every INTERVAL seconds, on sukap (hkpd):
#    1. find the PMTs whose fit4 results changed:
#         sukap1 = SUKAP_OUT_BASE/scan_YYYYMMDD_HHMMSS/<PMT>/fit4
#         sukap1/fit4_summary_<PMT>.csv (written by 1113-AUSUAP-auto.sh step 8) newer than the last summary
#    2. runners/aus_fit4_allpoint_anal.py  ->  every threshold (vthr1p6mV, vthr2p4mV) separately:
#         sukap1/all_point/  gain, relative gain, relative QE (charge-fit occupancy and timing-fit yield), TTS,
#                            arrival time, late fraction, occupancy, SPE resolution, backscatter fraction,
#                            peak/valley:  Q_<tag>_<PMT>.png (x = phi), Q_<tag>_map_<PMT>.png, Q_<tag>_theta_<PMT>.png
#                            allpoints_{charge,timing,sipm_timing}_<tag>_<PMT>.png (4 x 4 per image)
#                            fit4_allpoint_<PMT>.csv
#         sukap1/ped_fit/    <point>_<tag>_ped2g.png (mirrored pedestal, 1G and 2G fit) of every point,
#                            allpoints_ped_<tag>_<PMT>.png, maps of the pedestal centre / sigma / wide part /
#                            chi2, ped_fit_<PMT>.csv
#    3. copy to   sukap2 = WEB_BASE/scan_YYYYMMDD_HHMMSS/<PMT>/fit4/{all_point,ped_fit}   (world readable)
#  A PMT is redone when its fit4_summary CSV changes again (new points), -all: every PMT once at start.
#
#  While running, type in this terminal:  status | log | now | quit | help
# =====================================================================

# ============================ Settings ===============================
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_OUT_BASE="/disk03/hk04/precalib/production/aus/processed"   # sukap1 = <base>/scan_.../<PMT>/fit4
WEB_BASE="/home/hkpd/public_html/precalib/aus_daily_check"         # sukap2 = <base>/scan_.../<PMT>/fit4
UAP_DIR="/disk03/usr8/kanai062/UAP-Shifter"
CONDA_SH="$UAP_DIR/miniforge3/etc/profile.d/conda.sh"
CONDA_ENV="$UAP_DIR/miniforge3/envs/hkprecal-uap"
ALLPOINT_PY="$UAP_DIR/runners/aus_fit4_allpoint_anal.py"

INTERVAL=${INTERVAL:-600}           # [s] between cycles
SETTLE=${SETTLE:-120}               # [s] fit4_summary CSV unchanged for this long (a point may be in progress)
MAX_NG=3                            # a PMT that failed this many times (same CSV) is given up until it changes

LOG_DIR="$HOME/precal_transfer_logs"
STATUS_FILE="/tmp/precal_AUSfit4ap.status"
STOP_FILE="/tmp/precal_AUSfit4ap.stop"
NOW_FILE="/tmp/precal_AUSfit4ap.now"
INSTANCE_LOCK="/tmp/precal_AUSfit4ap.lock"
SSH_CTRL="/tmp/precal-fit4ap-ssh-%r@%h-%p"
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
Usage:  $0 [-date YYYYMMDD] [-all]
        $0 status
  -date YYYYMMDD   only scans scan_YYYYMMDD_* on/after this date (default: all)
  -all             make the summary of every PMT with fit4 results once at start (also unchanged ones)
Env overrides: INTERVAL SETTLE
EOF
}

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "AUS fit4 all-point summary is not running."; fi
    exit 0
fi
MIN_DATE=00000000; ALL=0
while [ $# -gt 0 ]; do
    case "$1" in
        -date|--date) MIN_DATE="$2"; shift 2 ;;
        -all|--all) ALL=1; shift ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
[[ "$MIN_DATE" =~ ^[0-9]{8}$ ]] || { echo "-date must be YYYYMMDD (got '$MIN_DATE')"; exit 1; }
for c in sshpass flock; do command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }; done

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "1129-AUSfit4-allpoint.sh is already running.  (./1129-AUSfit4-allpoint.sh status)"; exit 1; }
mkdir -p "$LOG_DIR"; rm -f "$STOP_FILE" "$NOW_FILE"

read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-
echo "Checking the environment on sukap as $SUKAP_USER ..."
CHK=$( { remote_env; cat <<EOF
[ -r '$ALLPOINT_PY' ] || echo "NG: cannot read $ALLPOINT_PY (UAP-Shifter patch 0031?)"
python3 -c 'import pandas, matplotlib, PIL' 2>&1 | tail -1 | sed 's/^./NG: python: &/'
mkdir -p '$WEB_BASE' 2>/dev/null && [ -w '$WEB_BASE' ] || echo "NG: cannot write $WEB_BASE"
echo CHECK_END
EOF
} | sbash 2>&1)
grep -q CHECK_END <<< "$CHK" || { echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; echo "$CHK"; exit 1; }
grep -q '^NG:' <<< "$CHK" && { echo "ERROR: environment problem on sukap:"; grep '^NG:' <<< "$CHK" | sed 's/^/  /'; exit 1; }

LOG_FILE="$LOG_DIR/AUSfit4ap_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== AUS fit4 all-point summary ==="
    echo "Started : $(date '+%F %T')"
    echo "sukap1  : $SUKAP_OUT_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}   (scans >= $MIN_DATE)"
    echo "sukap2  : $WEB_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    declare -A NG
    ST_STATE="starting"; ST_CUR=""; ST_LAST="-"; ST_NEXT="-"; N_DONE=0; N_NG=0; N_WEB=0; ST_TODO=0
    write_status() {
        {
            echo "========== AUS fit4 all-point summary status ($(date '+%H:%M:%S')) =========="
            echo "State     : $ST_STATE"
            [ -n "$ST_CUR" ] && echo "            $ST_CUR"
            echo "sukap1    : $SUKAP_OUT_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}   (scans >= $MIN_DATE)"
            echo "sukap2    : $WEB_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}"
            echo "Totals    : PMT summaries $N_DONE   NG $N_NG   web copies $N_WEB   left in this cycle $ST_TODO"
            echo "Last cycle: $ST_LAST      Next cycle : $ST_NEXT"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 6 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
    }

    # PMTs to do: "scan/pmt csv-mtime"  ($1 = 1: every PMT)
    find_todo() {
        sbash 2>/dev/null <<EOF
now=\$(date +%s)
for c in '$SUKAP_OUT_BASE'/scan_*/*/fit4/fit4_summary_*.csv; do
    [ -f "\$c" ] || continue
    f=\${c%/fit4_summary_*}; pd=\${f%/fit4}; pmt=\${pd##*/}; sd=\${pd%/*}; scan=\${sd##*/}
    [[ "\${scan:5:8}" < "$MIN_DATE" ]] && continue
    m=\$(stat -c %Y "\$c")
    (( now - m < $SETTLE )) && continue
    st="\$f/all_point/.made"
    if [ "$1" = 1 ] || [ ! -f "\$st" ] || [ "\$c" -nt "\$st" ]; then echo "TODO \$scan/\$pmt \$m"; fi
done
echo FIND_END
EOF
    }

    # $1 scan/pmt -> AP_OK:<n points> / AP_NG:<msg>
    make_one() {
        local sp=$1 pd="$SUKAP_OUT_BASE/$1" w="$WEB_BASE/$1/fit4"
        { remote_env; cat <<EOF
f='$pd/fit4'; c=\$(ls "\$f"/fit4_summary_*.csv 2>/dev/null | head -1)
mkdir -p "\$f/all_point" && touch -r "\$c" "\$f/all_point/.made.new"      # stamp = CSV time at the start
python3 '$ALLPOINT_PY' '$pd' > "\$f/all_point/allpoint.log" 2>&1
r=\$(grep '^FIT4_ALLPOINT_DONE' "\$f/all_point/allpoint.log" | tail -1)
if [ -z "\$r" ]; then echo "AP_NG:\$(tail -1 "\$f/all_point/allpoint.log")"; exit; fi
mv -f "\$f/all_point/.made.new" "\$f/all_point/.made"
mkdir -p '$w/all_point' '$w/ped_fit' || { echo "AP_NG:cannot create $w"; exit; }
cp -pu "\$f"/all_point/*.png "\$f"/all_point/*.csv '$w/all_point/' 2>/dev/null
cp -pu "\$f"/ped_fit/*.png "\$f"/ped_fit/*.csv '$w/ped_fit/' 2>/dev/null
chmod a+rx '$WEB_BASE/${sp%%/*}' '$WEB_BASE/$sp' '$w' 2>/dev/null; chmod -R a+rX '$w/all_point' '$w/ped_fit' 2>/dev/null
echo "AP_OK:\${r##* } \$(ls '$w/all_point' | wc -l) \$(ls '$w/ped_fit' | wc -l)"
EOF
        } | sbash 2>&1 | grep -E '^(AP_|REMOTE_ERR)' | tail -1
    }

    cycle_once() {   # $1 = 1: every PMT
        local out line sp m r np na nf
        local -a TODO=()
        ST_STATE="looking for new fit4 results on sukap"; write_status
        out=$(find_todo "$1")
        ST_LAST=$(date '+%m/%d %H:%M:%S')
        grep -q FIND_END <<< "$out" || { log "[CYCLE]   cannot reach sukap – retry at the next cycle"; return; }
        while read -r a sp m; do
            [ "$a" = TODO ] || continue
            (( ${NG[$sp|$m]:-0} >= MAX_NG )) && continue
            TODO+=("$sp $m")
        done <<< "$out"
        ST_TODO=${#TODO[@]}
        (( ST_TODO )) || return
        log "[CYCLE]   ${#TODO[@]} PMT(s) with new fit4 results"
        for line in "${TODO[@]}"; do
            [ -f "$STOP_FILE" ] && break
            sp=${line% *}; m=${line##* }
            ST_STATE="PMT summary  ($(( ${#TODO[@]} - ST_TODO + 1 ))/${#TODO[@]})"
            ST_CUR="$sp  (maps, all-point montages, pedestal fits -> sukap1, sukap2)"; write_status
            r=$(make_one "$sp")
            if [[ "$r" == AP_OK:* ]]; then
                read -r np na nf <<< "${r#AP_OK:}"
                N_DONE=$(( N_DONE + 1 )); N_WEB=$(( N_WEB + 1 )); unset 'NG[$sp|$m]'
                log "[DONE]    $sp  $np point(s) -> fit4/all_point ($na files), fit4/ped_fit ($nf files), web copied"
            else
                NG[$sp|$m]=$(( ${NG[$sp|$m]:-0} + 1 )); N_NG=$(( N_NG + 1 ))
                log "[NG]      $sp – ${r:-no answer from sukap}   (attempt ${NG[$sp|$m]}/$MAX_NG, see fit4/all_point/allpoint.log)"
            fi
            ST_TODO=$(( ST_TODO - 1 ))
        done
        ST_CUR=""
    }

    log "[START]   every $((INTERVAL/60)) min$( (( ALL )) && echo ', -all: every PMT once now')"
    local first=$ALL cstart next
    while [ ! -f "$STOP_FILE" ]; do
        cstart=$(date +%s)
        rm -f "$NOW_FILE"
        cycle_once "$first"; first=0
        ST_STATE="idle"
        while [ ! -f "$STOP_FILE" ] && [ ! -f "$NOW_FILE" ]; do
            next=$(( cstart + INTERVAL ))
            (( $(date +%s) >= next )) && break
            ST_NEXT=$(date -d "@$next" '+%H:%M:%S'); write_status
            sleep 1
        done
        [ -f "$NOW_FILE" ] && log "[NOW]     by user"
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
    rm -f "$STOP_FILE" "$NOW_FILE"
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current PMT)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

AUS fit4 all-point summary started  (PID $WPID)
  sukap1 : $SUKAP_OUT_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}   (scans >= $MIN_DATE)
  sukap2 : $WEB_BASE/scan_.../<PMT>/fit4/{all_point,ped_fit}
  cycle  : every $((INTERVAL/60)) min$( (( ALL )) && echo '   (-all: every PMT once now)')
  log    : $LOG_FILE
Commands:  status | log | now | quit | help
EOF
if [ -t 0 ]; then
    printf '> '
    while kill -0 "$WPID" 2>/dev/null; do
        if read -r -t 1 cmd; then
            case "$cmd" in
                status|s|st)   cat "$STATUS_FILE" 2>/dev/null || echo "starting..." ;;
                log|l)         tail -n 30 "$LOG_FILE" ;;
                now|n)         touch "$NOW_FILE"; echo "next cycle starts within a few seconds" ;;
                quit|q|exit|stop)
                               echo "Stopping after the current PMT..."; cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log : last 30 log lines"
                               echo "now    : look for new fit4 results now      quit : stop (after the current PMT)" ;;
                "")            ;;
                *)             echo "unknown command '$cmd'  (status | log | now | quit | help)" ;;
            esac
            printf '> '
        fi
    done
else
    wait "$WPID"
fi
cleanup
