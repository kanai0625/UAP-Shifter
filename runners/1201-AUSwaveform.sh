#!/bin/bash
# =====================================================================
#  1201-AUSwaveform.sh  –  waveform plots of every AUS point, FIRST (right after the backup, no job needed)
#  Run on : Shifter PC (precalib@10.200.102.69), in its own terminal
#           order:  1112-AUSbackup.sh  ->  1113-AUSjobsubmission.sh  ||  1201-AUSwaveform.sh  ->  1201-AUSUAP-auto.sh
#
#  Usage :  ./1201-AUSwaveform.sh [-date YYYYMMDD] [-sync]
#           ./1201-AUSwaveform.sh status      (show the status from another terminal)
#
#  Input  : DONE_LIST of 1112-AUSbackup.sh (raw files verified on sukap)
#  A point is READY when the DAQ has moved on to another point of the same scan/PMT, or its newest file is
#  older than SETTLE seconds.  Every INTERVAL seconds (at once again while points are waiting), NEWEST POINTS FIRST,
#  on sukap (hkpd), from the raw waveN.dat:
#      runners/AUSwaveform-2Dplot.py   time vs signal, all events, every channel   thetaX_phiY_chN.png
#      runners/aus_sipm_waveforms.py   SiPM (ch1): 100 waveforms (every 100th)      thetaX_phiY_sipm_waveforms_*.png
#      runners/aus_sipm_wfdist.py      SiPM (ch1): waveform distributions (10 % / 100 % / max > 100 mV)
#  -> storage  : SUKAP_OUT_BASE/scan_.../<PMT>/waveformdist/
#     copied to  WEB_BASE/scan_.../<PMT>/waveformdist/      (web: only waveformdist and daily_report)
#                CHECK_BASE/scan_.../<PMT>/waveformdist/    (check directory)
#  Done points: WF_LIST (shared with the old 1113-AUSUAP-auto.sh: points already plotted are not redone).
#  -sync : copy every existing waveformdist folder to the web and check directories once at start.
#
#  While running, type in this terminal:  status | log | now | quit | help
# =====================================================================

# ============================ Settings ===============================
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_RAW_BASE="/disk03/hk04/precalib/production/aus"              # raw: <base>/<elec>/scan_.../<PMT>/wavesave_*
SUKAP_OUT_BASE="/disk03/hk04/precalib/production/aus/processed"    # storage
CHECK_BASE="/disk03/hk04/precalib/production/aus/check"            # check directory
WEB_BASE="/home/hkpd/public_html/precalib/aus_daily_check"         # web
ELEC="caendigi"
UAP_DIR="/disk03/usr8/kanai062/UAP-Shifter"
CONDA_SH="$UAP_DIR/miniforge3/etc/profile.d/conda.sh"
CONDA_ENV="$UAP_DIR/miniforge3/envs/hkprecal-uap"

WF_OPTS="${WF_OPTS:-}"              # extra options of AUSwaveform-2Dplot.py, e.g. "--nevent 100000"
SIPM=${SIPM:-1}                     # 1: also the SiPM waveforms + distributions
SIPM_CH=${SIPM_CH:-1}
SIPM_VTHR=${SIPM_VTHR:-100}         # [mV] third SiPM distribution: events with max > SIPM_VTHR
INTERVAL=${INTERVAL:-60}            # [s] between cycles when nothing is waiting
SETTLE=${SETTLE:-600}               # [s] last point of a scan: newest file older than this = finished
BATCH=${BATCH:-3}                   # points per cycle (then the DONE list is read again: new points jump the queue)
MAX_NG=3

LOG_DIR="$HOME/precal_transfer_logs"
DONE_LIST="$LOG_DIR/AUSbackup_done.list"
WF_LIST="$LOG_DIR/AUSwave_done.list"            # key<TAB>date
STATUS_FILE="/tmp/precal_AUSwave.status"
STOP_FILE="/tmp/precal_AUSwave.stop"
NOW_FILE="/tmp/precal_AUSwave.now"
INSTANCE_LOCK="/tmp/precal_AUSwave.lock"
SSH_CTRL="/tmp/precal-wave-ssh-%r@%h-%p"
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
Usage:  $0 [-date YYYYMMDD] [-sync]
        $0 status
  -date YYYYMMDD   only files written on/after YYYYMMDD 00:00 (default: from now)
  -sync            copy every existing waveformdist folder to the web and check directories once at start
Env overrides: WF_OPTS SIPM SIPM_VTHR INTERVAL SETTLE BATCH
EOF
}

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "AUS waveform plots are not running."; fi
    exit 0
fi
DATE_OPT=""; SYNC=0
while [ $# -gt 0 ]; do
    case "$1" in
        -date|--date) DATE_OPT="$2"; shift 2 ;;
        -sync|--sync) SYNC=1; shift ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
if [ -n "$DATE_OPT" ]; then
    [[ "$DATE_OPT" =~ ^[0-9]{8}$ ]] && SINCE=$(date -d "$DATE_OPT 00:00:00" +%s 2>/dev/null) \
        || { echo "-date must be YYYYMMDD (got '$DATE_OPT')"; exit 1; }
else
    SINCE=$(date +%s)
fi
SINCE_STR=$(date -d "@$SINCE" '+%Y-%m-%d %H:%M:%S')
for c in sshpass flock; do command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }; done

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "1201-AUSwaveform.sh is already running.  (./1201-AUSwaveform.sh status)"; exit 1; }
mkdir -p "$LOG_DIR"; touch "$DONE_LIST" "$WF_LIST"; rm -f "$STOP_FILE" "$NOW_FILE"
[ -s "$DONE_LIST" ] || echo "NOTE: $DONE_LIST is empty – is 1112-AUSbackup.sh running?"

read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-
echo "Checking the environment on sukap as $SUKAP_USER ..."
CHK=$( { remote_env; cat <<EOF
for f in '$UAP_DIR/runners/AUSwaveform-2Dplot.py' '$UAP_DIR/runners/aus_sipm_waveforms.py' '$UAP_DIR/runners/aus_sipm_wfdist.py'; do
    [ -r "\$f" ] || echo "NG: cannot read \$f"
done
python3 -c 'import numpy, matplotlib' 2>&1 | tail -1 | sed 's/^./NG: python: &/'
for d in '$SUKAP_OUT_BASE' '$CHECK_BASE' '$WEB_BASE'; do
    mkdir -p "\$d" 2>/dev/null && [ -w "\$d" ] || echo "NG: cannot write \$d"
done
chmod a+rx '$WEB_BASE' 2>/dev/null
echo CHECK_END
EOF
} | sbash 2>&1)
grep -q CHECK_END <<< "$CHK" || { echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; echo "$CHK"; exit 1; }
grep -q '^NG:' <<< "$CHK" && { echo "ERROR: environment problem on sukap:"; grep '^NG:' <<< "$CHK" | sed 's/^/  /'; exit 1; }

LOG_FILE="$LOG_DIR/AUSwave_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== AUS waveform plots ==="
    echo "Started : $(date '+%F %T')"
    echo "Input   : $DONE_LIST  (files written after $SINCE_STR)"
    echo "Storage : $SUKAP_OUT_BASE/scan_.../<PMT>/waveformdist"
    echo "Copies  : $WEB_BASE/scan_.../<PMT>/waveformdist,  $CHECK_BASE/scan_.../<PMT>/waveformdist"
    echo "Plots   : 2D (all channels)$( (( SIPM )) && echo " + SiPM ch$SIPM_CH waveforms / distributions (> $SIPM_VTHR mV)")"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    declare -A WF WNG
    local k rest
    while IFS=$'\t' read -r k rest; do [ -n "$k" ] && WF[$k]=1; done < "$WF_LIST"
    ST_STATE="starting"; ST_CUR=""; ST_LAST="-"; ST_NEXT="-"; N_DONE=0; N_NG=0; ST_WAIT=0; ST_LEFT=0
    write_status() {
        {
            echo "============ AUS waveform plots status ($(date '+%H:%M:%S')) ============"
            echo "State     : $ST_STATE"
            [ -n "$ST_CUR" ] && echo "            $ST_CUR"
            echo "Input     : files written after $SINCE_STR  (DONE list of 1112-AUSbackup.sh)"
            echo "Points    : ready, not plotted yet $ST_LEFT   still being measured $ST_WAIT"
            echo "Totals    : plotted $N_DONE   NG $N_NG"
            echo "Output    : storage/web/check  scan_.../<PMT>/waveformdist"
            echo "Last cycle: $ST_LAST      Next cycle : $ST_NEXT"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 6 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
    }

    # $1 scan  $2 pmt  $3 point -> WF_OK:<n channels> <n files> / WF_NG:<msg>
    plot_point() {
        local raw="$SUKAP_RAW_BASE/$ELEC/$1/$2/wavesave_$3" out="$SUKAP_OUT_BASE/$1/$2/waveformdist"
        local w="$WEB_BASE/$1/$2/waveformdist" c="$CHECK_BASE/$1/$2/waveformdist"
        { remote_env; cat <<EOF
[ -d '$raw' ] || { echo 'WF_NG:raw dir missing $raw'; exit; }
mkdir -p '$out' '$w' '$c' || { echo 'WF_NG:cannot create the output folders'; exit; }
python3 '$UAP_DIR/runners/AUSwaveform-2Dplot.py' --input-dir '$raw' --out-dir '$out' --prefix '$3_' $WF_OPTS > '$out/$3.log' 2>&1
r=\$(grep -o 'WAVEFORM_2DPLOT_DONE [0-9]*' '$out/$3.log' | tail -1)
[ -n "\$r" ] || { echo "WF_NG:\$(tail -1 '$out/$3.log')"; exit; }
s=""
if [ '$SIPM' = 1 ] && [ -f '$raw/wave$SIPM_CH.dat' ]; then
    python3 '$UAP_DIR/runners/aus_sipm_waveforms.py' --input-dir '$raw' --ch $SIPM_CH --n 100 --step 100 \
        --out-dir '$out' --prefix '$3_' > '$out/$3_sipm.log' 2>&1 || s=" (SiPM waveforms failed, see $3_sipm.log)"
    python3 '$UAP_DIR/runners/aus_sipm_wfdist.py' --input-dir '$raw' --ch $SIPM_CH --vthr $SIPM_VTHR \
        --out-dir '$out' --prefix '$3_' >> '$out/$3_sipm.log' 2>&1 || s=" (SiPM distributions failed, see $3_sipm.log)"
fi
n=0; for f in '$out'/'$3'_*.png; do [ -f "\$f" ] && cp -p "\$f" '$w/' && cp -p "\$f" '$c/' && n=\$((n+1)); done
chmod a+rx '$WEB_BASE/$1' '$WEB_BASE/$1/$2' '$w' 2>/dev/null; chmod a+r '$w'/'$3'_*.png 2>/dev/null
echo "WF_OK:\${r##* } \$n\$s"
EOF
        } | sbash 2>&1 | grep -E '^(WF_|REMOTE_ERR)' | tail -1
    }

    sync_all() {    # every existing waveformdist folder -> web + check
        local r
        ST_STATE="sync: copying every waveformdist folder to web and check"; write_status
        r=$(sbash 2>&1 <<EOF | grep '^SYNC' | tail -1
n=0; m=0
for d in '$SUKAP_OUT_BASE'/scan_*/*/waveformdist; do
    [ -d "\$d" ] || continue
    sp=\${d#'$SUKAP_OUT_BASE'/}; sp=\${sp%/waveformdist}
    [[ "\${sp:5:8}" < "$( [ -n "$DATE_OPT" ] && echo "$DATE_OPT" || echo 00000000)" ]] && continue
    mkdir -p '$WEB_BASE'/"\$sp"/waveformdist '$CHECK_BASE'/"\$sp"/waveformdist
    for f in "\$d"/*.png; do
        [ -f "\$f" ] || continue
        cp -pu "\$f" '$WEB_BASE'/"\$sp"/waveformdist/ && cp -pu "\$f" '$CHECK_BASE'/"\$sp"/waveformdist/ && n=\$((n+1))
    done
    m=\$((m+1))
done
chmod -R a+rX '$WEB_BASE' 2>/dev/null
echo "SYNC \$m \$n"
EOF
)
        log "[SYNC]    ${r:-no answer from sukap}  (PMT folders, PNG files) -> web + check"
    }

    # one cycle: returns 0 if points are still waiting (-> next cycle at once)
    cycle_once() {
        local rel size mt now ch pk sp key i=0 r
        declare -A PMT_LAST PT_LAST SP_LAST
        local -a READY=()
        ST_STATE="reading the DONE list"; write_status
        now=$(date +%s)
        while IFS=$'\t' read -r rel size mt; do
            [[ "$rel" =~ ^(scan_[0-9]{8}_[0-9]{6})/([^/]+)/wavesave_(theta-?[0-9]+_phi-?[0-9]+)/wave[0-9]+\.dat$ ]] || continue
            pk="${BASH_REMATCH[1]}/${BASH_REMATCH[2]}/${BASH_REMATCH[3]}"; sp=${pk%/*}
            [[ "$mt" =~ ^[0-9]+$ ]] && (( mt >= SINCE )) || continue
            (( mt > ${PT_LAST[$pk]:-0} )) && PT_LAST[$pk]=$mt
            (( mt > ${SP_LAST[$sp]:-0} )) && SP_LAST[$sp]=$mt
        done < "$DONE_LIST"
        ST_WAIT=0
        for pk in "${!PT_LAST[@]}"; do
            key="$ELEC/$pk"
            [ -n "${WF[$key]}" ] && continue
            (( ${WNG[$key]:-0} >= MAX_NG )) && continue
            local pl=${PT_LAST[$pk]} sl=${SP_LAST[${pk%/*}]}
            if (( sl > pl || now - pl >= SETTLE )); then READY+=("$pl $pk")
            else ST_WAIT=$(( ST_WAIT + 1 )); fi
        done
        ST_LAST=$(date '+%m/%d %H:%M:%S'); ST_LEFT=${#READY[@]}
        (( ${#READY[@]} )) || return 1
        mapfile -t READY < <(printf '%s\n' "${READY[@]}" | sort -rn | cut -d' ' -f2)     # NEWEST first
        for pk in "${READY[@]}"; do
            [ -f "$STOP_FILE" ] && break
            (( i >= BATCH )) && break
            i=$(( i + 1 ))
            [[ "$pk" =~ ^([^/]+)/([^/]+)/(.+)$ ]]
            key="$ELEC/$pk"
            ST_STATE="waveform plots  ($i/$(( ST_LEFT < BATCH ? ST_LEFT : BATCH )) this cycle, $ST_LEFT ready, newest first)"
            ST_CUR="$pk  (2D all channels$( (( SIPM )) && echo ' + SiPM'))"; write_status
            r=$(plot_point "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}")
            if [[ "$r" == WF_OK* ]]; then
                WF[$key]=1; N_DONE=$(( N_DONE + 1 ))
                printf '%s\t%s\n' "$key" "$(date '+%F %T')" >> "$WF_LIST"
                set -- ${r#WF_OK:}
                log "[WAVE]    $pk  -> waveformdist ($1 ch, $2 PNG -> storage, web, check)${r#WF_OK:$1 $2}"
            else
                WNG[$key]=$(( ${WNG[$key]:-0} + 1 )); N_NG=$(( N_NG + 1 ))
                log "[WAVE NG] $pk – ${r#WF_NG:}   (attempt ${WNG[$key]}/$MAX_NG, see waveformdist/${pk##*/}.log)"
            fi
            ST_LEFT=$(( ST_LEFT - 1 ))
        done
        ST_CUR=""
        (( ST_LEFT > 0 ))
    }

    log "[START]   watching $DONE_LIST (newest points first, $BATCH per cycle)"
    (( SYNC )) && sync_all
    local cstart next
    while [ ! -f "$STOP_FILE" ]; do
        cstart=$(date +%s); rm -f "$NOW_FILE"
        if cycle_once; then continue; fi                 # points still waiting: next cycle at once
        ST_STATE="idle (nothing to plot)"; ST_CUR=""
        while [ ! -f "$STOP_FILE" ] && [ ! -f "$NOW_FILE" ]; do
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
    rm -f "$STOP_FILE" "$NOW_FILE"
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current point)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

AUS waveform plots started  (PID $WPID)
  input  : $DONE_LIST  (files written after $SINCE_STR)
  plots  : 2D all channels$( (( SIPM )) && echo " + SiPM ch$SIPM_CH waveforms / distributions"),  newest points first
  output : storage $SUKAP_OUT_BASE/scan_.../<PMT>/waveformdist
           web     $WEB_BASE/scan_.../<PMT>/waveformdist
           check   $CHECK_BASE/scan_.../<PMT>/waveformdist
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
                               echo "Stopping after the current point..."; cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log : last 30 log lines"
                               echo "now    : look for new points now      quit : stop (after the current point)" ;;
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
