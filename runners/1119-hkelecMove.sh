#!/bin/bash
# =====================================================================
#  1119-hkelecMove.sh  –  move the hkelec DAQ data to the data HDD and send them to sukap
#  Run on : Shifter PC (precalib@10.200.102.69)
#
#  Usage :  ./1119-hkelecMove.sh [-now] [-alarm HHMM] [-sukap-since YYYYMMDD]
#           ./1119-hkelecMove.sh status      (show the status from another terminal)
#
#  Weekly move start (MOVE_AT below): Mon 16:00, Tue-Fri 16:30, Sat 11:15, Sun none  (-alarm HHMM: every day):
#    SRC_DIR/yyyymmdd/<any path>  ->  DST_DIR/yyyymmdd/<any path>      (same structure)
#  file by file:
#      1. skip files still being written (modified less than STABLE_MIN min ago, or open by a process)
#      2. rsync -a  SRC -> DST   (a file already in DST is accepted only if it is identical)
#      3. check: size + MD5 (SRC <-> DST), zombie check of DST (*.root, PyROOT or root)
#      4. only if everything is OK: delete the file in SRC
#      5. rsync  DST (HDD) -> sukap  SUKAP_BASE/yyyymmdd/<any path>
#      6. check: MD5 (HDD <-> sukap), zombie check on sukap (*.root, PyROOT of the UAP conda env)
#  FIRST (before the yyyymmdd files): DST_DIR/analysis_csv/<any path> -> SUKAP_BASE/analysis_csv/<any path>
#    every new or changed file (size / mtime) is sent + checked (MD5); a file that is SMALLER than its sukap
#    copy is not sent ([KEEP], backup kept); files deleted here are not deleted on sukap.
#  After the moves: catch-up = every file in DST_DIR not yet verified on sukap is sent (5, 6)
#  (files that failed before, files moved by an older version, -sukap-since limits the yyyymmdd folders).
#  A file already on sukap with the same size is only checked (MD5 + zombie), not copied again.
#  A file on sukap LARGER than the HDD copy is not overwritten ([KEEP]).
#  Verified files are remembered in SUKAP_LIST (the hkelec entries of the old KORbackup_done.list too).
#  Afterwards empty folders in SRC are removed, except the folder of today (the DAQ may still use it).
#  Failed files stay in SRC (move) / are not in SUKAP_LIST (sukap) and are tried again at the next move
#  (or with "now").  analysis_csv is sent at every move, before the yyyymmdd files.  1113-KORbackup.sh no longer handles hkelec.
#
#  HDD priority: ENV(1) = DISK(1) > hkelec(2) > KOR(3) > AUS(4): before every file this script waits while
#  the ENV backup or the DISK monitor uses the HDD; while it moves AND sends to sukap, the KOR / AUS
#  backups wait (the KOR backup copies nothing until the hkelec files are on sukap and checked).
#
#  While running, type in this terminal:  status | log | now | idle | restart | quit | help
#    now     = move right now (schedule unchanged)
#    idle    = pause after the current file, nothing is moved until "restart"
#    restart = leave idle (a move missed while idle starts at once)
# =====================================================================

# ============================ Settings ===============================
SRC_DIR="/home/precalib/Desktop/hkelec/DiscreteSoftware-Keio_test/data"   # yyyymmdd folders of the DAQ
DST_DIR="/media/precalib/rawdata/production/kor/hkelec"                   # -> DST_DIR/yyyymmdd/...

SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_BASE="/disk03/hk04/precalib/production/kor/hkelec"        # -> SUKAP_BASE/yyyymmdd/...
SUKAP_CONDA_SH="/disk03/usr8/kanai062/UAP-Shifter/miniforge3/etc/profile.d/conda.sh"
SUKAP_CONDA_ENV="/disk03/usr8/kanai062/UAP-Shifter/miniforge3/envs/hkprecal-uap"
CSV_DIR="analysis_csv"              # DST_DIR/CSV_DIR -> SUKAP_BASE/CSV_DIR, sent before the yyyymmdd files
SUKAP_SINCE=""                      # -sukap-since YYYYMMDD: catch-up only for DST_DIR/yyyymmdd >= this ("" = all)
RSYNC_RETRY=3                       # rsync attempts per file (HDD -> sukap)

# weekly move start, weekday = date +%u (1 Mon ... 7 Sun), HHMM local time ("" = no move that day)
MOVE_AT=([1]="1600" [2]="1630" [3]="1630" [4]="1630" [5]="1630" [6]="1115" [7]="")
STABLE_MIN=${STABLE_MIN:-10}        # [min] files modified more recently are left for the next time
ZOMBIE_CHECK=${ZOMBIE_CHECK:-1}     # 1: zombie check of *.root before the source is deleted
NICE="ionice -c2 -n7 nice -n 10"    # low disk / CPU priority (the backups and the DAQ go first)

LOG_DIR="$HOME/precal_transfer_logs"
STATUS_FILE="/tmp/precal_hkelecMove.status"
STOP_FILE="/tmp/precal_hkelecMove.stop"
NOW_FILE="/tmp/precal_hkelecMove.now"
IDLE_FILE="/tmp/precal_hkelecMove.idle"
RESTART_FILE="/tmp/precal_hkelecMove.restart"
INSTANCE_LOCK="/tmp/precal_hkelecMove.lock"
SUKAP_LIST="$LOG_DIR/hkelecMove_sukap.list"     # rel<TAB>size<TAB>mtime : on sukap, verified
OLD_KOR_DONE="$LOG_DIR/KORbackup_done.list"     # hkelec lines = already on sukap (sent by the old KOR backup)

SSH_CTRL="/tmp/precal-hkmove-ssh-%r@%h-%p"
SUKAP_COMMON="-p $SUKAP_PORT -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=8 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"

# ============================ Helpers ================================
HDD_PRIO=2; HDD_NAME="hkelec move"
# ---- HDD priority (/media/precalib/rawdata):  ENV(1) = DISK(1) > hkelec(2) > KOR(3) > AUS(4)
#      a job writes "<PID> <name>" to HDD_BUSY_DIR/<prio>_<tag> while it uses the HDD;
#      backups / move wait between files while a job with a higher priority (smaller number) is busy
HDD_BUSY_DIR="/tmp/precal_hdd_busy"
hdd_busy_on()  { mkdir -p "$HDD_BUSY_DIR" 2>/dev/null && chmod 1777 "$HDD_BUSY_DIR" 2>/dev/null; echo "${2:-$BASHPID} $HDD_NAME" > "$HDD_BUSY_DIR/${HDD_PRIO}_${1:-main}"; }
hdd_busy_off() { rm -f "$HDD_BUSY_DIR/${HDD_PRIO}_${1:-main}"; }
hdd_higher()   {    # name of a running job with a higher priority -> stdout, return 0
    local f b pr p n
    for f in "$HDD_BUSY_DIR"/*_*; do
        [ -f "$f" ] || continue
        b=${f##*/}; pr=${b%%_*}
        [[ "$pr" =~ ^[0-9]+$ ]] && (( pr < HDD_PRIO )) || continue
        read -r p n < "$f" 2>/dev/null
        [ -n "$p" ] && kill -0 "$p" 2>/dev/null && { echo "$n"; return 0; }
    done
    return 1
}
fmt_bytes() { awk -v b="${1:-0}" 'BEGIN{ if(b>=1099511627776)printf "%.2f TB",b/1099511627776; else if(b>=1073741824)printf "%.2f GB",b/1073741824; else if(b>=1048576)printf "%.1f MB",b/1048576; else if(b>=1024)printf "%.1f KB",b/1024; else printf "%d B",b }'; }
is_root() { [[ "${1,,}" == *.root ]]; }
sq() { printf "'%s'" "${1//\'/\'\\\'\'}"; }     # single-quote a string for a remote shell
sbash() { sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" 'bash -s' 7>&-; }   # script on stdin
# ---- weekly schedule  (weekday = date +%u : 1 Mon ... 7 Sun;  times HHMM, local time)
WDAY=(x Mon Tue Wed Thu Fri Sat Sun)
in_run_win() {      # $1 epoch -> 0 if inside RUN_WIN (= not forced idle)
    local s u hm w a b
    printf -v s '%(%u %H%M)T' "$1"; u=${s% *}; hm=$((10#${s#* }))
    for w in ${RUN_WIN[$u]}; do a=$((10#${w%-*})); b=$((10#${w#*-})); (( hm >= a && hm < b )) && return 0; done
    return 1
}
forced_idle_at() { (( NO_FORCED )) && return 1; ! in_run_win "$1"; }
next_scan() {       # $1 epoch -> first SCAN_AT time strictly after it (empty: none within 8 days)
    local k day u t e d0; d0=$(date -d "@$1" +%F)
    for (( k=0; k<=8; k++ )); do
        day=$(date -d "$d0 + $k day" +%F); u=$(date -d "$day" +%u)
        for t in ${SCAN_AT[$u]}; do
            e=$(date -d "$day ${t:0:2}:${t:2:2}" +%s); (( e > $1 )) && { echo "$e"; return; }
        done
    done
}
next_flip() {       # $1 epoch -> next epoch at which the forced-idle state changes (empty: never)
    local k day u w t e d0 cur; d0=$(date -d "@$1" +%F)
    forced_idle_at "$1"; cur=$?
    local -a C=()
    for (( k=0; k<=8; k++ )); do
        day=$(date -d "$d0 + $k day" +%F); u=$(date -d "$day" +%u)
        C+=("$(date -d "$day 00:00" +%s)")
        for w in ${RUN_WIN[$u]}; do
            for t in ${w%-*} ${w#*-}; do
                [ "$t" = 2400 ] && continue
                C+=("$(date -d "$day ${t:0:2}:${t:2:2}" +%s)")
            done
        done
    done
    for e in $(printf '%s\n' "${C[@]}" | sort -n); do
        (( e > $1 )) || continue
        forced_idle_at "$e"; [ $? -ne $cur ] && { echo "$e"; return; }
    done
}
week_str() {        # $1 name of a weekday array -> "Mon 16:30 | Tue-Sat 12:00 | Sun -"
    local -n A=$1; local u v s="" from=1 prev
    for (( u=1; u<=8; u++ )); do
        v=${A[$u]:-}
        if (( u > 1 )) && { (( u == 8 )) || [ "$v" != "$prev" ]; }; then
            s+="${s:+ | }${WDAY[$from]}$( (( u-1 > from )) && echo "-${WDAY[$((u-1))]}") $(fmt_win "$prev")"
            from=$u
        fi
        prev=$v
    done
    echo "$s"
}
fmt_win() {         # "1630 1200" -> "16:30 12:00",  "1200-1400 1630-2230" -> "12:00-14:00 16:30-22:30",  "" -> "-"
    local x a b out=""
    for x in $1; do
        if [[ "$x" == *-* ]]; then a=${x%-*}; b=${x#*-}; out+="${out:+ }${a:0:2}:${a:2:2}-${b:0:2}:${b:2:2}"
        else out+="${out:+ }${x:0:2}:${x:2:2}"; fi
    done
    echo "${out:--}"
}
usage() {
    cat <<EOF
Usage:  $0 [-now] [-alarm HHMM] [-sukap-since YYYYMMDD]
        $0 status
  -now          also move once right after start
  -alarm HHMM   move every day at HHMM instead of the weekly schedule
  -sukap-since YYYYMMDD   catch-up to sukap only for HDD folders yyyymmdd >= this (default: all)
Weekly move start: $(week_str MOVE_AT)
  status        print the status of the running script
Env: STABLE_MIN (min, default 10)  ZOMBIE_CHECK=0|1 (default 1)
From: $SRC_DIR/yyyymmdd
To  : $DST_DIR/yyyymmdd  ->  sukap:$SUKAP_BASE/yyyymmdd
EOF
}

ZOMBIE_PY='import sys
try:
    import ROOT
except Exception:
    sys.exit(3)
ROOT.gErrorIgnoreLevel = ROOT.kFatal
f = ROOT.TFile.Open(sys.argv[1])
bad = (not f) or f.IsZombie() or f.TestBit(ROOT.TFile.kRecovered)
sys.exit(1 if bad else 0)'
LOCAL_ZOMBIE=""
detect_local_zombie() {
    if python3 -c 'import ROOT' &>/dev/null; then LOCAL_ZOMBIE="python3 (PyROOT)"
    elif command -v root &>/dev/null; then LOCAL_ZOMBIE="root"; fi
}
zombie_check() {    # 0 good, 1 zombie
    case "$LOCAL_ZOMBIE" in
        "python3 (PyROOT)") python3 -c "$ZOMBIE_PY" "$1" &>/dev/null 7>&- ;;
        root) root -l -b -q -e "TFile *f=TFile::Open(\"$1\"); gSystem->Exit((!f||f->IsZombie()||f->TestBit(TFile::kRecovered))?1:0);" &>/dev/null 7>&- ;;
        *) return 2 ;;
    esac
}

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "hkelec move is not running."; fi
    exit 0
fi
RUN_NOW=0; ALARM_OPT=""
while [ $# -gt 0 ]; do
    case "$1" in
        -alarm|--alarm) ALARM_OPT="$2"; shift 2 ;;
        -now|--now)     RUN_NOW=1; shift ;;
        -sukap-since|--sukap-since)
                        SUKAP_SINCE="$2"; shift 2
                        [[ "$SUKAP_SINCE" =~ ^[0-9]{8}$ ]] || { echo "-sukap-since must be YYYYMMDD"; exit 1; } ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
if [ -n "$ALARM_OPT" ]; then
    ALARM_OPT=${ALARM_OPT/:/}
    [[ "$ALARM_OPT" =~ ^([01][0-9]|2[0-3])[0-5][0-9]$ ]] || { echo "-alarm must be HHMM, e.g. 1800 (got '$ALARM_OPT')"; exit 1; }
    for u in 1 2 3 4 5 6 7; do MOVE_AT[$u]=$ALARM_OPT; done
fi
SCAN_AT=(); for u in 1 2 3 4 5 6 7; do SCAN_AT[$u]=${MOVE_AT[$u]}; done     # next_scan() reads SCAN_AT
NO_FORCED=1
MOVE_STR=$(week_str MOVE_AT)

for c in flock rsync md5sum sshpass; do
    command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }
done
command -v ionice &>/dev/null || NICE="nice -n 10"
HAVE_FUSER=0; command -v fuser &>/dev/null && HAVE_FUSER=1
[ -d "$SRC_DIR" ] || { echo "ERROR: $SRC_DIR does not exist"; exit 1; }
mkdir -p "$DST_DIR" && [ -w "$DST_DIR" ] || { echo "ERROR: cannot write $DST_DIR (HDD mounted?)"; exit 1; }
if [ "$ZOMBIE_CHECK" = "1" ]; then
    detect_local_zombie
    [ -n "$LOCAL_ZOMBIE" ] || { echo "ERROR: no ROOT for the zombie check (activate the ROOT env, e.g. 'conda activate myroot', or ZOMBIE_CHECK=0)"; exit 1; }
fi

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "1119-hkelecMove.sh is already running.  (./1119-hkelecMove.sh status)"; exit 1; }
mkdir -p "$LOG_DIR"; touch "$SUKAP_LIST"; rm -f "$STOP_FILE" "$NOW_FILE" "$IDLE_FILE" "$RESTART_FILE"

read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-
CHK=$( { echo "mkdir -p $(sq "$SUKAP_BASE") || echo NG_DIR"
         if [ "$ZOMBIE_CHECK" = "1" ]; then
             echo "set +u; source $(sq "$SUKAP_CONDA_SH") && conda activate $(sq "$SUKAP_CONDA_ENV") && python3 -c 'import ROOT' 2>/dev/null || echo NG_ROOT"
         fi
         echo "echo CHECK_END"; } | sbash 2>/dev/null)
grep -q CHECK_END <<< "$CHK" || { echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; exit 1; }
grep -q NG_DIR    <<< "$CHK" && { echo "ERROR: cannot create $SUKAP_BASE on sukap"; exit 1; }
grep -q NG_ROOT   <<< "$CHK" && { echo "ERROR: no ROOT on sukap ($SUKAP_CONDA_ENV) for the zombie check (or ZOMBIE_CHECK=0)"; exit 1; }

LOG_FILE="$LOG_DIR/hkelecMove_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== hkelec move (weekly schedule) ==="
    echo "Started : $(date '+%F %T')"
    echo "From    : $SRC_DIR/yyyymmdd"
    echo "To      : $DST_DIR/yyyymmdd"
    echo "sukap   : $SUKAP_USER@$SUKAP_HOST:$SUKAP_BASE/{$CSV_DIR (first), yyyymmdd}   (catch-up: ${SUKAP_SINCE:-all folders})"
    echo "Move    : $MOVE_STR, files not modified for $STABLE_MIN min$( (( HAVE_FUSER )) && echo ' and not open')"
    echo "Checks  : size + MD5$( [ "$ZOMBIE_CHECK" = 1 ] && echo " + zombie (*.root, $LOCAL_ZOMBIE)") -> then the source file is deleted;  HDD -> sukap: MD5$( [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie on sukap')"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    ST_STATE="waiting for the next move"; ST_STEP=""; ST_FILE=""; ST_LAST="-"; ST_NEXT="-"; PENDING=""
    N_MOVED=0; B_MOVED=0; N_NG=0; N_SKIP=0; LAST_WRITE=0
    N_SUKAP=0; B_SUKAP=0; N_SNG=0; N_UNSENT=0; ST_DETAIL=""
    declare -A SENT KEEPS
    local e r z m
    while IFS=$'\t' read -r r z m; do [ -n "$r" ] && SENT[$r]="$z $m"; done < "$SUKAP_LIST"
    if [ -f "$OLD_KOR_DONE" ]; then
        while IFS=$'\t' read -r e r z m; do [ "$e" = hkelec ] && [ -n "$r" ] && [ -z "${SENT[$r]}" ] && SENT[$r]="$z $m"; done < "$OLD_KOR_DONE"
    fi
    paused() { [ -f "$STOP_FILE" ] || [ -f "$IDLE_FILE" ]; }
    N_HDDWAIT=0
    wait_hdd() {        # a job with a higher priority uses the HDD -> wait (between files), unless stop / idle
        local who t0=$SECONDS st=$ST_STATE
        who=$(hdd_higher) || return 0
        N_HDDWAIT=$(( N_HDDWAIT + 1 )); log "[HDD]     $who uses the HDD (higher priority) – waiting"
        while who=$(hdd_higher) && ! paused; do
            ST_STATE="waiting – $who uses the HDD (priority ENV = DISK > hkelec > KOR > AUS), $(( (SECONDS - t0) / 60 )) min"
            write_status; sleep 5
        done
        paused || log "[HDD]     HDD free after $(( (SECONDS - t0) / 60 )) min – continue"
        ST_STATE=$st
    }

    write_status() {
        {
            echo "============== hkelec move status ($(date '+%H:%M:%S')) =============="
            echo "State     : $ST_STATE"
            [ -n "$ST_STEP" ] && echo "Ongoing   : $ST_STEP"
            [ -n "$ST_FILE" ] && echo "File      : $ST_FILE"
            [ -n "$ST_DETAIL" ] && echo "            $ST_DETAIL"
            echo "From      : $SRC_DIR/yyyymmdd"
            echo "To        : $DST_DIR/yyyymmdd  ->  sukap:$SUKAP_BASE/yyyymmdd"
            echo "Move      : $MOVE_STR      last: $ST_LAST      next: $ST_NEXT"
            [ -n "$PENDING" ] && echo "Pending   : $PENDING  (starts at restart)"
            echo "Totals    : moved $N_MOVED ($(fmt_bytes "$B_MOVED"))   NG (kept in the source) $N_NG   left for later (writing / open) $N_SKIP   waited for the HDD $N_HDDWAIT x"
            echo "sukap     : sent + verified $N_SUKAP ($(fmt_bytes "$B_SUKAP"))   NG $N_SNG   not yet on sukap $N_UNSENT"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 5 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
        LAST_WRITE=$SECONDS
    }

    # $1 rel (yyyymmdd/...) -> 0 moved, 1 NG, 2 left for later
    move_file() {
        local rel=$1 src="$SRC_DIR/$1" dst="$DST_DIR/$1" size m1 m2 z
        size=$(stat -c %s "$src" 2>/dev/null) || return 2
        ST_FILE="$rel  ($(fmt_bytes "$size"))"
        if (( HAVE_FUSER )) && fuser -s "$src" 2>/dev/null; then
            log "[OPEN]    $rel – open by a process (DAQ?), left for later"; return 2
        fi
        if [ -e "$dst" ]; then
            ST_STEP="already in the destination – comparing"; write_status
            if [ "$(stat -c %s "$dst")" != "$size" ] || [ "$($NICE md5sum < "$src" | cut -d' ' -f1)" != "$($NICE md5sum < "$dst" | cut -d' ' -f1)" ]; then
                log "[NG]      $rel – a DIFFERENT file with this name is already in $DST_DIR (nothing overwritten, source kept)"
                return 1
            fi
        else
            ST_STEP="copy  (rsync)"; write_status
            mkdir -p "$(dirname "$dst")" || { log "[NG]      $rel – cannot create $(dirname "$dst")"; return 1; }
            if ! $NICE rsync -a "$src" "$dst" >> "$LOG_FILE" 2>&1 7>&-; then
                log "[NG]      $rel – rsync failed (source kept)"; return 1
            fi
        fi
        ST_STEP="check  size + MD5"; write_status
        [ "$(stat -c %s "$dst" 2>/dev/null)" = "$size" ] || { log "[NG]      $rel – size differs after the copy (source kept)"; return 1; }
        m1=$($NICE md5sum < "$src" | cut -d' ' -f1); m2=$($NICE md5sum < "$dst" | cut -d' ' -f1)
        [ "$m1" = "$m2" ] || { log "[NG]      $rel – MD5 differs  src=$m1 dst=$m2 (source kept)"; return 1; }
        if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$rel"; then
            ST_STEP="zombie check"; write_status
            zombie_check "$dst"; z=$?
            if [ $z -ne 0 ]; then
                log "[NG]      $rel – ZOMBIE root file (identical to the source: the DAQ output itself is broken; source kept)"
                return 1
            fi
        fi
        # file changed while we were copying?  -> keep it for the next time
        [ "$(stat -c %s "$src" 2>/dev/null)" = "$size" ] || { log "[WRITING] $rel – changed during the copy, left for later"; return 2; }
        MOVED_MD5=$m1
        rm -f -- "$src" || { log "[NG]      $rel – copied and checked, but the source cannot be deleted"; return 1; }
        N_MOVED=$(( N_MOVED + 1 )); B_MOVED=$(( B_MOVED + size ))
        log "[MOVED]   $rel ($(fmt_bytes "$size"))  MD5 $m1$(is_root "$rel" && [ "$ZOMBIE_CHECK" = 1 ] && echo ', not zombie')"
        return 0
    }

    # rsync HDD -> sukap with progress in the status; $1 total  $2 extra opts  $3 rel
    do_rsync_sukap() {
        local total=$1 opts=$2 rel=$3 attempt rc line
        for (( attempt=1; attempt<=RSYNC_RETRY; attempt++ )); do
            rc=1
            while IFS= read -r line; do
                if [[ "$line" == RSYNC_EXIT:* ]]; then rc=${line#RSYNC_EXIT:}; continue; fi
                if [[ "$line" =~ ^[[:space:]]*([0-9,]+)[[:space:]]+([0-9]+)%[[:space:]]+([0-9.]+[kKMGT]?B/s)[[:space:]]+([0-9:]+) ]]; then
                    ST_DETAIL="$(fmt_bytes "${BASH_REMATCH[1]//,/}") / $(fmt_bytes "$total")  (${BASH_REMATCH[2]}%)  ${BASH_REMATCH[3]}  ETA ${BASH_REMATCH[4]}"
                    (( SECONDS != LAST_WRITE )) && write_status
                fi
            done < <( { $NICE rsync -a -s -L $opts -R --progress -e "sshpass -e ssh $SUKAP_COMMON" "$DST_DIR/./$rel" "$SUKAP_USER@$SUKAP_HOST:$SUKAP_BASE/" 2>&1 7>&-; echo "RSYNC_EXIT:$?"; } | stdbuf -oL tr '\r' '\n' )
            ST_DETAIL=""
            [ "$rc" = "0" ] && return 0
            log "  rsync attempt $attempt failed (exit $rc): $rel -> sukap"
            (( attempt < RSYNC_RETRY )) && sleep 10
        done
        return 1
    }

    # $1 rel -> sukap "SIZE:<n>" "MD5:<md5>" "ZOMBIE_RC:<rc>" (one login);  $2 = "size" (size only)
    sukap_query() {
        {
            echo "p=$(sq "$SUKAP_BASE/$1")"
            echo 'echo "SIZE:$(stat -c %s "$p" 2>/dev/null)"'
            if [ "$2" != size ]; then
                echo 'echo "MD5:$(md5sum "$p" 2>/dev/null | awk "{print \$1}")"'
                if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$1"; then
                    echo "set +u; source $(sq "$SUKAP_CONDA_SH") && conda activate $(sq "$SUKAP_CONDA_ENV") >/dev/null 2>&1"
                    printf 'python3 -c %s "$p" >/dev/null 2>&1; echo "ZOMBIE_RC:$?"\n' "$(sq "$ZOMBIE_PY")"
                fi
            fi
            echo "echo Q_END"
        } | sbash 2>/dev/null
    }
    # $1 rel  $2 local md5 -> 0 ok, VMSG
    verify_sukap() {
        local out rmd5 zr
        out=$(sukap_query "$1")
        grep -q '^Q_END' <<< "$out" || { VMSG="cannot reach sukap"; return 1; }
        rmd5=$(grep -o '^MD5:.*' <<< "$out" | head -1); rmd5=${rmd5#MD5:}
        [ -n "$rmd5" ] || { VMSG="file not readable on sukap"; return 1; }
        [ "$rmd5" = "$2" ] || { VMSG="MD5 mismatch  HDD=$2 sukap=$rmd5"; return 1; }
        VMSG="MD5 $2"
        if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$1"; then
            zr=$(grep -o '^ZOMBIE_RC:[0-9]*' <<< "$out" | head -1); zr=${zr#ZOMBIE_RC:}
            case "$zr" in
                0) VMSG+=", not zombie on sukap" ;;
                1) VMSG="ZOMBIE on sukap although the MD5 matches the HDD copy"; return 1 ;;
                *) VMSG="ROOT check on sukap failed (rc=${zr:-?})"; return 1 ;;
            esac
        fi
        return 0
    }

    # $1 rel (yyyymmdd/... in DST_DIR)  [$2 MD5 of the HDD copy, if known] -> 0 sent + verified, 1 NG, 2 kept / gone
    send_sukap() {
        local rel=$1 lp="$DST_DIR/$1" lmd5=$2 sm size mt ss vr
        sm=$(stat -L -c '%s %Y' "$lp" 2>/dev/null) || { log "[GONE]    $rel – not on the HDD any more"; return 2; }
        read -r size mt <<< "$sm"
        [ "${SENT[$rel]}" = "$sm" ] && return 0
        ST_FILE="$rel  ($(fmt_bytes "$size"))"
        ST_STEP="sukap: size on sukap?"; write_status
        ss=$(sukap_query "$rel" size); grep -q '^Q_END' <<< "$ss" || { N_SNG=$(( N_SNG + 1 )); log "[S-NG]    $rel – cannot reach sukap (retried at the next move)"; return 1; }
        ss=$(grep -o '^SIZE:[0-9]*' <<< "$ss" | head -1); ss=${ss#SIZE:}
        if [ -n "$ss" ] && (( size < ss )); then
            [ "${KEEPS[$rel]}" = "$sm" ] || log "[KEEP]    $rel – HDD $(fmt_bytes "$size") < sukap $(fmt_bytes "$ss"): sukap copy kept, not overwritten"
            KEEPS[$rel]=$sm; return 2
        fi
        [ -n "$lmd5" ] || { ST_STEP="sukap: MD5 of the HDD copy"; write_status; lmd5=$($NICE md5sum < "$lp" | cut -d' ' -f1); }
        if [ "$ss" != "$size" ]; then
            ST_STEP="rsync  HDD -> sukap"; write_status
            do_rsync_sukap "$size" "" "$rel" || { N_SNG=$(( N_SNG + 1 )); log "[S-NG]    $rel – rsync HDD -> sukap failed (retried at the next move)"; return 1; }
        fi
        ST_STEP="check  HDD <-> sukap  (MD5$(is_root "$rel" && [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie'))"; write_status
        verify_sukap "$rel" "$lmd5"; vr=$?
        if [ $vr -ne 0 ] && [[ "$VMSG" == MD5\ mismatch* || "$VMSG" == ZOMBIE* ]]; then
            log "  $rel: $VMSG -> copy again (rsync -c)"
            ST_STEP="rsync -c  HDD -> sukap"; write_status
            do_rsync_sukap "$size" "-c" "$rel" && { verify_sukap "$rel" "$lmd5"; vr=$?; }
        fi
        if [ $vr -ne 0 ]; then N_SNG=$(( N_SNG + 1 )); log "[S-NG]    $rel – HDD <-> sukap: $VMSG (retried at the next move)"; return 1; fi
        SENT[$rel]=$sm
        printf '%s\t%s\t%s\n' "$rel" "$size" "$mt" >> "$SUKAP_LIST"
        N_SUKAP=$(( N_SUKAP + 1 )); B_SUKAP=$(( B_SUKAP + size ))
        log "[SUKAP]   $rel ($(fmt_bytes "$size"))  HDD -> sukap verified ($VMSG)"
        return 0
    }

    # catch-up: every file in DST_DIR (yyyymmdd >= SUKAP_SINCE) not yet verified on sukap
    sukap_catchup() {
        local rel d sm n=0 i=0 ok=0 ng=0
        local -a Q=()
        ST_STATE="searching $DST_DIR for files not yet on sukap"; ST_STEP=""; ST_FILE=""; write_status
        while IFS=$'\t' read -r sm rel; do
            [ -n "$rel" ] || continue
            d=${rel%%/*}
            [ -n "$SUKAP_SINCE" ] && [[ "$d" < "$SUKAP_SINCE" ]] && continue
            [ "${SENT[$rel]}" = "$sm" ] && continue
            [ "${KEEPS[$rel]}" = "$sm" ] && continue
            Q+=("$rel")
        done < <(cd "$DST_DIR" 2>/dev/null && find -L . -mindepth 2 -type f -path './[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]/*' -printf '%s %T@\t%P\n' 2>/dev/null \
                 | sed -E 's/^([0-9]+) ([0-9]+)\.[0-9]*\t/\1 \2\t/' | sort -t$'\t' -k2,2)
        n=${#Q[@]}
        N_UNSENT=$n
        log "[S-CHECK] $n file(s) in $DST_DIR not yet verified on sukap${SUKAP_SINCE:+ (folders >= $SUKAP_SINCE)}"
        for rel in "${Q[@]}"; do
            paused && break
            wait_hdd; paused && break
            i=$(( i + 1 )); ST_STATE="HDD -> sukap  (catch-up file $i/$n)"
            send_sukap "$rel"; case $? in 0) ok=$(( ok + 1 )); N_UNSENT=$(( N_UNSENT - 1 )) ;; 1) ng=$(( ng + 1 )) ;; esac
        done
        ST_STEP=""; ST_FILE=""
        log "[S-END]   catch-up: sent + verified $ok, NG $ng, still not on sukap $N_UNSENT"
    }

    # analysis_csv: DST_DIR/CSV_DIR -> sukap, before the yyyymmdd files
    csv_sync() {
        local rel sm n=0 i=0 ok=0 ng=0
        local -a Q=()
        [ -d "$DST_DIR/$CSV_DIR" ] || { log "[CSV]     $DST_DIR/$CSV_DIR does not exist – skipped"; return; }
        ST_STATE="searching $DST_DIR/$CSV_DIR"; ST_STEP=""; ST_FILE=""; write_status
        while IFS=$'\t' read -r sm rel; do
            [ -n "$rel" ] || continue
            rel="$CSV_DIR/$rel"
            [ "${SENT[$rel]}" = "$sm" ] && continue
            [ "${KEEPS[$rel]}" = "$sm" ] && continue
            Q+=("$rel")
        done < <(cd "$DST_DIR/$CSV_DIR" && find -L . -type f -printf '%s %T@\t%P\n' 2>/dev/null \
                 | sed -E 's/^([0-9]+) ([0-9]+)\.[0-9]*\t/\1 \2\t/' | sort -t$'\t' -k2,2)
        n=${#Q[@]}
        log "[CSV]     $n new / changed file(s) in $DST_DIR/$CSV_DIR"
        for rel in "${Q[@]}"; do
            paused && break
            wait_hdd; paused && break
            i=$(( i + 1 )); ST_STATE="analysis_csv -> sukap  (file $i/$n)"
            send_sukap "$rel"; case $? in 0) ok=$(( ok + 1 )) ;; 1) ng=$(( ng + 1 )) ;; esac
        done
        ST_STEP=""; ST_FILE=""
        log "[CSV]     analysis_csv -> sukap: sent + verified $ok, NG $ng, kept / skipped $(( i - ok - ng ))"
    }

    run_move() {
        local rel today n=0 i=0 r nm=0 nng=0 nsk=0 d
        ST_LAST=$(date '+%m/%d %H:%M'); ST_STATE="searching $SRC_DIR"; write_status
        log "[START]   move ($1)"
        hdd_busy_on                         # KOR / AUS wait from here (csv + move + sukap)
        paused || csv_sync
        ST_STATE="searching $SRC_DIR"; write_status
        today=$(date +%Y%m%d)
        local -a Q=()
        mapfile -t Q < <(cd "$SRC_DIR" && find . -mindepth 2 -type f -path './[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]/*' \
                            -mmin +"$STABLE_MIN" -printf '%P\n' 2>/dev/null | sort)
        local young; young=$(cd "$SRC_DIR" && find . -mindepth 2 -type f -path './[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]/*' \
                                 ! -mmin +"$STABLE_MIN" 2>/dev/null | wc -l)
        n=${#Q[@]}
        log "[SEARCH]  $n file(s) to move, $young modified within $STABLE_MIN min (left for later)"
        nsk=$young
        ST_STATE="running"
        for rel in "${Q[@]}"; do
            paused && break
            wait_hdd; paused && break
            i=$(( i + 1 )); ST_STATE="running  (file $i/$n)"
            MOVED_MD5=""
            move_file "$rel"; r=$?
            case $r in 0) nm=$(( nm + 1 )) ;; 1) nng=$(( nng + 1 )); N_NG=$(( N_NG + 1 )) ;; 2) nsk=$(( nsk + 1 )) ;; esac
            if [ $r -eq 0 ]; then
                ST_STATE="running  (file $i/$n -> sukap)"
                send_sukap "$rel" "$MOVED_MD5"
            fi
        done
        N_SKIP=$nsk
        paused || sukap_catchup             # failed / older files; the KOR backup still waits (HDD flag)
        hdd_busy_off
        # empty folders of past days (not today's: the DAQ may write there)
        for d in "$SRC_DIR"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]; do
            [ -d "$d" ] || continue
            [[ "$(basename "$d")" < "$today" ]] || continue
            find "$d" -depth -type d -empty -delete 2>/dev/null
            [ -d "$d" ] || log "[CLEAN]   removed the empty folder $(basename "$d")"
        done
        ST_STEP=""; ST_FILE=""
        if [ -f "$IDLE_FILE" ]; then
            PENDING="move interrupted by idle"; log "[IDLE]    move ($1) interrupted – continued at restart"
        else
            PENDING=""; log "[END]     move ($1)   moved $nm, NG $nng, left for later $nsk;  sukap: not yet $N_UNSENT"
        fi
        ST_STATE="waiting for the next move"
    }

    next_alarm() { next_scan "$(date +%s)"; }     # next weekly move start (empty: none)

    log "[WAIT]    move: $MOVE_STR"
    NEXT_ALARM=$(next_alarm)
    (( RUN_NOW )) && touch "$NOW_FILE"
    while [ ! -f "$STOP_FILE" ]; do
        if [ -f "$IDLE_FILE" ]; then
            ST_STATE="IDLE (paused by the user – type restart)"; rm -f "$NOW_FILE"
            if [ -n "$NEXT_ALARM" ] && (( $(date +%s) >= NEXT_ALARM )); then
                PENDING="move $(date -d "@$NEXT_ALARM" '+%a %m/%d %H:%M') missed while idle"; log "[IDLE]    $PENDING"
                NEXT_ALARM=$(next_alarm)
            fi
        elif [ -f "$RESTART_FILE" ]; then
            rm -f "$RESTART_FILE"; log "[RESTART] by user"
            if [ -n "$PENDING" ]; then run_move "restart: $PENDING"; else ST_STATE="waiting for the next move"; fi
        elif [ -f "$NOW_FILE" ]; then
            rm -f "$NOW_FILE"; run_move "now"
        elif [ -n "$NEXT_ALARM" ] && (( $(date +%s) >= NEXT_ALARM )); then
            run_move "scheduled $(date -d "@$NEXT_ALARM" '+%a %H:%M')"; NEXT_ALARM=$(next_alarm)
        fi
        ST_NEXT=$( [ -n "$NEXT_ALARM" ] && date -d "@$NEXT_ALARM" '+%a %m/%d %H:%M' || echo -)
        (( SECONDS - LAST_WRITE >= 5 )) && write_status
        sleep 1
    done
    hdd_busy_off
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
    rm -f "$STOP_FILE" "$NOW_FILE" "$IDLE_FILE" "$RESTART_FILE"
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current file)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

hkelec move started  (PID $WPID)
  from   : $SRC_DIR/yyyymmdd
  to     : $DST_DIR/yyyymmdd  ->  sukap:$SUKAP_BASE/yyyymmdd  (catch-up: ${SUKAP_SINCE:-all folders})
  move   : $MOVE_STR$( (( RUN_NOW )) && echo '   (+ once now)'),  files not modified for $STABLE_MIN min
  checks : size + MD5$( [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie (*.root)')  -> source deleted only after all checks;  then HDD -> sukap + MD5$( [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie')
  log    : $LOG_FILE
Commands:  status | log | now | idle | restart | quit | help
EOF

if [ -t 0 ]; then
    printf '> '
    while kill -0 "$WPID" 2>/dev/null; do
        if read -r -t 1 cmd; then
            case "$cmd" in
                status|s|st)   cat "$STATUS_FILE" 2>/dev/null || echo "starting..." ;;
                log|l)         tail -n 20 "$LOG_FILE" ;;
                now|n)         if [ -f "$IDLE_FILE" ]; then echo "idle – type restart first"
                               else touch "$NOW_FILE"; echo "move starts within a few seconds (schedule unchanged)"; fi ;;
                idle|i)        touch "$IDLE_FILE"; rm -f "$RESTART_FILE"
                               echo "idle: the current file is finished, then nothing is moved until 'restart'" ;;
                restart|re)    if [ -f "$IDLE_FILE" ]; then rm -f "$IDLE_FILE"; touch "$RESTART_FILE"
                                   echo "restarted (an interrupted / missed move starts at once)"
                               else echo "not idle"; fi ;;
                quit|q|exit|stop)
                               echo "Stopping after the current file..."
                               cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log    : last 20 log lines"
                               echo "now    : move right now       quit   : stop (finishes the current file)"
                               echo "idle   : pause (after the current file), the script keeps running"
                               echo "restart: leave idle" ;;
                "")            ;;
                *)             echo "unknown command '$cmd'  (status | log | now | idle | restart | quit | help)" ;;
            esac
            printf '> '
        fi
    done
else
    wait "$WPID"
fi
cleanup
