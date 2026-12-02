#!/bin/bash
# =====================================================================
#  1113-KORbackup.sh  –  backup of the KOR caendigi data (weekly schedule)
#  Run on : Shifter PC (precalib@10.200.102.69)
#
#  caendigi ONLY.  The hkelec data are copied to the HDD AND sent to sukap by 1119-hkelecMove.sh.
#
#  Usage :  ./1113-KORbackup.sh -date YYYYMMDD [-now] [-alarm HHMM] [-no-forced-idle]
#           ./1113-KORbackup.sh status      (show the status from another terminal)
#
#  Weekly schedule (SCAN_AT / RUN_WIN below):
#    search start : Mon 16:30, Tue-Sat 12:00, Sun none
#    run hours    : Mon 16:30-22:30, Tue-Fri 12:00-13:30 and 17:00-22:30, Sat 12:00-13:30, Sun none
#    outside the run hours = FORCED IDLE: the current file is finished, then nothing is searched or copied;
#    a search interrupted by the forced idle (or a search start missed in it) continues when the run hours start.
#    "restart" or "now" during the forced idle runs one search at once (the forced idle is ignored for it).
#  At every search, every file created/modified on or after YYYYMMDD 00:00 is searched (no file-name rule):
#    caendigi : DAQ on the KOR DAQ PC   KOR_PARENTS/<any path>  (two disks, same <rel> tree on the Shifter / sukap;
#               a <rel> found on both disks: the first disk in KOR_PARENTS wins, the other is logged as [DUP])
#  caendigi: only general scans are taken from the KOR DAQ PC.  Files named
#    precal_raw_kor_run_YYYYMMDD_rrr.root  with run number rrr > KOR_MAX_RUN (499)
#    are NOT transferred (500-599 HV, 600-699 dark rate, 700-899 manual, 900-999 test).
#    Files with any other name are transferred as before.
#  Phase 1 (caendigi), one file at a time:
#      rsync KOR DAQ PC -> Shifter, then check  MD5 (KOR DAQ PC <-> Shifter)
#                                              + zombie check of the copy (*.root)
#  Phase 2, after phase 1 has finished for ALL files, one file at a time:
#      rsync Shifter -> sukap, then check  MD5 (Shifter <-> sukap)
#                                        + zombie check on sukap (*.root)
#  ROOT check of *.root (Shifter and sukap): only REPORTED.  A copy whose MD5 matches the source is exact, so a
#    file that ROOT has to recover (not closed by the DAQ: [RECOVERED]) or cannot read ([ZOMBIE]) is copied
#    as it is and marked in the log; only an MD5 / rsync failure is an NG.
#  Paths are kept:  KOR_PARENTS/<rel>  ->  SAVE_BASE/<elec>/<rel>  ->  SUKAP_BASE/<elec>/<rel>
#  Backups are never deleted or shrunk: deleted source files are not deleted in the backup (no --delete),
#  and a source file SMALLER than its existing backup copy is not copied ([KEEP] in the log, backup kept,
#  not retried until the source changes again).  A source file deleted during the search -> [GONE], no NG.
#  Files that passed are remembered (SHIFTER_LIST / DONE_LIST) and never handled again
#  (unless size or mtime changes).  A failed file is retried at the next searches; after MAX_NG (3) failed
#  searches it is GIVEN UP (most likely broken already on the KOR DAQ PC) and not tried again until it changes.
#  NG counts / give-ups are kept in NG_LIST (also over a restart of this script); to try a given-up file
#  again, delete its line there while this script is stopped.
#
#  While running, type in this terminal:  status | log | now | idle | restart | quit | help
#    now     = start a search immediately (also in the forced idle; the schedule is unchanged)
#    idle    = pause without stopping the script: the current file is finished, then nothing is
#              searched or copied (also not at the scheduled search) until "restart"
#    restart = leave idle: an interrupted search, or a search missed while idle, starts at once
#              (in the run hours);  in the forced idle: one search at once
#  HDD priority: ENV(1) = DISK(1) > hkelec(2) > KOR(3) > AUS(4): before every file this script waits while
#  the ENV backup, the DISK monitor or the hkelec move uses the HDD; while it runs, the AUS backup waits.
#  The hkelec move keeps its HDD flag until its files are on sukap and checked there, so a KOR search
#  does not copy anything (no phase 1, no phase 2) before the hkelec move -> HDD -> sukap has finished.
#  Independent of the AUS scripts and of any other KOR transfer script (no shared lock).
# =====================================================================

# ============================ Settings ===============================
KOR_USER="precalkor"                # KOR DAQ PC  (SSH key login, ssh-copy-id once)
KOR_HOST="10.200.102.65"            # KOR DAQ PC
KOR_PORT="4280"
KOR_PARENTS=("/media/precalkor/HD-EDS-E/Data_Backup/RAW/Laser"     # searched in this order
             "/media/precalkor/HDD2/Data2/RAW/Laser")
KOR_MAX_RUN=${KOR_MAX_RUN:-499}     # general scan = run 000-499; precal_raw_kor_run_*_rrr.root above this are skipped
KOR_RUN_RE='^precal_raw_kor_run_[0-9]{8}_([0-9]{3})\.root$'

SAVE_BASE="/media/precalib/rawdata/production/kor"            # -> <base>/{caendigi,hkelec}/<rel>
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"          # sukap
SUKAP_PORT="22"
SUKAP_BASE="/disk03/hk04/precalib/production/kor"             # -> <base>/{caendigi,hkelec}/<rel>
# ROOT on sukap for the zombie check (UAP conda environment, readable by hkpd)
SUKAP_CONDA_SH="/disk03/usr8/kanai062/UAP-Shifter/miniforge3/etc/profile.d/conda.sh"
SUKAP_CONDA_ENV="/disk03/usr8/kanai062/UAP-Shifter/miniforge3/envs/hkprecal-uap"

# weekly schedule, weekday = date +%u (1 Mon ... 7 Sun), HHMM local time
SCAN_AT=([1]="1630" [2]="1200" [3]="1200" [4]="1200" [5]="1200" [6]="1200" [7]="")      # search start ("" = none)
RUN_WIN=([1]="1630-2230"                                                                 # run hours;
         [2]="1200-1330 1700-2230" [3]="1200-1330 1700-2230" [4]="1200-1330 1700-2230"   # outside = forced idle
         [5]="1200-1330 1700-2230" [6]="1200-1330" [7]="")
NO_FORCED=0                         # -no-forced-idle: run at any time (searches only at SCAN_AT)
ELECS="caendigi"                    # caendigi only (hkelec -> sukap: 1119-hkelecMove.sh)
STABLE_WAIT=${STABLE_WAIT:-5}       # [s] unchanged size/mtime for this long = writing finished
OLD_ENOUGH=60                       # [s] files not modified for this long are finished (no wait)
RSYNC_RETRY=3                       # rsync attempts per file and per direction
MAX_NG=3                            # a file that failed at this many searches is given up (kept in NG_LIST)
ZOMBIE_CHECK=${ZOMBIE_CHECK:-1}     # 1: zombie check of *.root (Shifter and sukap)
CMP_CHECK=${CMP_CHECK:-0}           # 1: also byte-by-byte cmp after the MD5 match (reads the file again)

LOG_DIR="$HOME/precal_transfer_logs"
SHIFTER_LIST="$LOG_DIR/KORbackup_shifter.list"  # elec<TAB>rel<TAB>size<TAB>mtime : on the Shifter PC, verified
DONE_LIST="$LOG_DIR/KORbackup_done.list"        # elec<TAB>rel<TAB>size<TAB>mtime : on sukap, verified
NG_LIST="$LOG_DIR/KORbackup_ng.list"            # elec/rel<TAB>size mtime<TAB>failed searches (>= MAX_NG: given up)
STATUS_FILE="/tmp/precal_KORbackup.status"
STOP_FILE="/tmp/precal_KORbackup.stop"
NOW_FILE="/tmp/precal_KORbackup.now"
IDLE_FILE="/tmp/precal_KORbackup.idle"          # "idle" command
RESTART_FILE="/tmp/precal_KORbackup.restart"    # "restart" command
FORCED_FILE="/tmp/precal_KORbackup.forced"      # exists while in the forced idle (for the commands)
INSTANCE_LOCK="/tmp/precal_KORbackup.lock"

# own ControlPath (the AUS scripts close theirs with "-O exit")
SSH_CTRL="/tmp/precal-korbk-ssh-%r@%h-%p"
KOR_COMMON="-p $KOR_PORT -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"
SUKAP_COMMON="-p $SUKAP_PORT -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=8 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"

# ============================ Helpers ================================
HDD_PRIO=3; HDD_NAME="KOR backup"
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
kssh()  { ssh $KOR_COMMON "$KOR_USER@$KOR_HOST" "$@" 7>&-; }
sbash() { sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" 'bash -s' 7>&-; }   # script on stdin
fmt_bytes() { awk -v b="${1:-0}" 'BEGIN{ if(b>=1099511627776)printf "%.2f TB",b/1099511627776; else if(b>=1073741824)printf "%.2f GB",b/1073741824; else if(b>=1048576)printf "%.1f MB",b/1048576; else if(b>=1024)printf "%.1f KB",b/1024; else printf "%d B",b }'; }
sq() { printf "'%s'" "${1//\'/\'\\\'\'}"; }     # single-quote a string for a remote shell
usage() {
    cat <<EOF
Usage:  $0 -date YYYYMMDD [-now] [-alarm HHMM] [-no-forced-idle]
        $0 status
  -date YYYYMMDD   back up every caendigi file created/modified on/after YYYYMMDD 00:00  (required)
                   (hkelec: copied to the HDD and sent to sukap by 1119-hkelecMove.sh)
  -now             also search once right after start (also in the forced idle)
  -alarm HHMM      search every day at HHMM instead of the weekly search start (forced idle unchanged)
  -no-forced-idle  no forced idle (searches still only at the search start times)
Weekly schedule:
  search start : $(week_str SCAN_AT)
  run hours    : $(week_str RUN_WIN)   (outside: forced idle)
  status           print the status of the running backup
Env: KOR_MAX_RUN (default 499 = general scan only)  ZOMBIE_CHECK=0|1 (default 1)  CMP_CHECK=0|1 (default 0)  STABLE_WAIT
EOF
}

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

# python ROOT-file check: exit 0 good, 4 recovered (not closed by the DAQ, readable), 1 zombie / unreadable
ZOMBIE_PY='import sys
try:
    import ROOT
except Exception:
    sys.exit(3)
ROOT.gErrorIgnoreLevel = ROOT.kFatal
f = ROOT.TFile.Open(sys.argv[1])
if (not f) or f.IsZombie():
    sys.exit(1)
sys.exit(4 if f.TestBit(ROOT.TFile.kRecovered) else 0)'

# local ROOT-file check:  0 good, 4 recovered, 1 zombie, 2 no checker, other: check failed
# The ROOT-file state is only REPORTED: a file whose MD5 matches the source is an exact copy, so a recovered
# or zombie file is copied as it is (the source is broken, retrying cannot help) and marked in the log:
#   [RECOVERED] not closed by the DAQ, ROOT recovers it (data up to the last autosave readable)
#   [ZOMBIE]    not readable by ROOT, kept byte-identical for a manual look
rootstate() {   # $1 rc -> text for VMSG, return 1 if the check itself failed
    case "$1" in
        0) echo ", not zombie" ;;
        4) echo ", RECOVERED (not closed by the DAQ, readable)" ;;
        1) echo ", ZOMBIE (same bytes as the source, copied as is)" ;;
        *) return 1 ;;
    esac
}
mark_state() {  # $1 key  $2 where  (VMSG of the last check)
    case "$VMSG" in
        *RECOVERED*) log "[RECOVERED] $1 – ROOT file not closed by the DAQ ($2), readable after recovery – copied as is" ;;
        *ZOMBIE*)    log "[ZOMBIE]  $1 – ROOT file not readable ($2) – copied as is, check by hand" ;;
    esac
}
LOCAL_ZOMBIE=""
detect_local_zombie() {
    if python3 -c 'import ROOT' &>/dev/null; then LOCAL_ZOMBIE="python3 (PyROOT)"
    elif command -v root &>/dev/null; then LOCAL_ZOMBIE="root"
    fi
}
zombie_local() {
    case "$LOCAL_ZOMBIE" in
        "python3 (PyROOT)") python3 -c "$ZOMBIE_PY" "$1" &>/dev/null 7>&- ;;
        root) root -l -b -q -e "TFile *f=TFile::Open(\"$1\"); gSystem->Exit((!f||f->IsZombie())?1:(f->TestBit(TFile::kRecovered)?4:0));" &>/dev/null 7>&- ;;
        *) return 2 ;;
    esac
}
is_root() { [[ "${1,,}" == *.root ]]; }

# ============================ Arguments ==============================
if [ "$1" = "status" ]; then
    if [ -f "$STATUS_FILE" ] && ! flock -n "$INSTANCE_LOCK" true 2>/dev/null; then cat "$STATUS_FILE"
    else echo "KOR backup is not running."; fi
    exit 0
fi
DATE_OPT=""; RUN_NOW=0; ALARM_OPT=""
while [ $# -gt 0 ]; do
    case "$1" in
        -date|--date)   DATE_OPT="$2"; shift 2 ;;
        -alarm|--alarm|-alerm|--alerm) ALARM_OPT="$2"; shift 2 ;;
        -no-forced-idle|--no-forced-idle) NO_FORCED=1; shift ;;
        -elec|--elec)   case "${2,,}" in
                            caendigi) shift 2 ;;
                            *) echo "-elec: this script backs up caendigi only; hkelec goes to sukap with 1119-hkelecMove.sh"; exit 1 ;;
                        esac ;;
        -now|--now)     RUN_NOW=1; shift ;;
        -h|--help|help) usage; exit 0 ;;
        *) echo "Unknown option: $1"; usage; exit 1 ;;
    esac
done
[ -n "$DATE_OPT" ] || { echo "-date YYYYMMDD is required"; usage; exit 1; }
[[ "$DATE_OPT" =~ ^[0-9]{8}$ ]] && SINCE=$(date -d "$DATE_OPT 00:00:00" +%s 2>/dev/null) \
    || { echo "-date must be YYYYMMDD (got '$DATE_OPT')"; exit 1; }
if [ -n "$ALARM_OPT" ]; then
    ALARM_OPT=${ALARM_OPT/:/}
    [[ "$ALARM_OPT" =~ ^([01][0-9]|2[0-3])[0-5][0-9]$ ]] || { echo "-alarm must be HHMM, e.g. 1200 (got '$ALARM_OPT')"; exit 1; }
    for u in 1 2 3 4 5 6 7; do SCAN_AT[$u]=$ALARM_OPT; done
fi
SINCE_STR=$(date -d "@$SINCE" '+%Y-%m-%d %H:%M:%S')
SCAN_STR=$(week_str SCAN_AT)
RUN_STR=$( (( NO_FORCED )) && echo "any time (-no-forced-idle)" || week_str RUN_WIN)

for c in sshpass flock rsync md5sum; do
    command -v $c &>/dev/null || { echo "$c is not installed (sudo apt install $c)"; exit 1; }
done
if [ "$ZOMBIE_CHECK" = "1" ]; then
    detect_local_zombie
    [ -n "$LOCAL_ZOMBIE" ] || { echo "ERROR: no ROOT on this PC for the zombie check (activate the ROOT env, e.g. 'conda activate myroot', or ZOMBIE_CHECK=0)"; exit 1; }
fi

exec 7>"$INSTANCE_LOCK"
flock -n 7 || { echo "1113-KORbackup.sh is already running.  (./1113-KORbackup.sh status)"; exit 1; }

# ============================ Connections ============================
echo "KOR backup – checking connections..."
if [[ " $ELECS " == *" caendigi "* ]]; then
    [ -n "$KOR_HOST" ] || { echo "ERROR: set KOR_HOST (IP of the KOR DAQ PC) at the top of $0"; exit 1; }
    ssh $KOR_COMMON -O check "$KOR_USER@$KOR_HOST" &>/dev/null || ssh $KOR_COMMON -fN "$KOR_USER@$KOR_HOST" &>/dev/null 7>&-
    CHK=$(kssh "echo SSH_OK; $(for d in "${KOR_PARENTS[@]}"; do printf 'test -d %s && echo DIR_OK:%s; ' "$(sq "$d")" "$(sq "$d")"; done)" 2>/dev/null)
    if ! grep -q '^SSH_OK' <<< "$CHK"; then
        echo "ERROR: cannot reach $KOR_USER@$KOR_HOST without a password."
        echo "       (network?  or register the key once:  ssh-copy-id $KOR_USER@$KOR_HOST)"
        exit 1
    fi
    NOK=0
    for d in "${KOR_PARENTS[@]}"; do
        if grep -qxF "DIR_OK:$d" <<< "$CHK"; then NOK=$(( NOK + 1 ))
        else echo "WARNING: $d not found on the KOR DAQ PC (disk not mounted?) – searched again at every search"; fi
    done
    (( NOK )) || { echo "ERROR: none of the KOR data folders exists on the KOR DAQ PC"; exit 1; }
fi
read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null \
    || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null 7>&-
CHK=$( { for e in $ELECS; do echo "mkdir -p $(sq "$SUKAP_BASE/$e") || echo NG_DIR"; done
         if [ "$ZOMBIE_CHECK" = "1" ]; then
             echo "set +u; source $(sq "$SUKAP_CONDA_SH") && conda activate $(sq "$SUKAP_CONDA_ENV") && python3 -c 'import ROOT' 2>/dev/null || echo NG_ROOT"
         fi
         echo "echo CHECK_END"; } | sbash 2>/dev/null)
if ! grep -q CHECK_END <<< "$CHK"; then
    echo "ERROR: cannot log in to $SUKAP_USER@$SUKAP_HOST (password / network?)"; exit 1
fi
grep -q NG_DIR  <<< "$CHK" && { echo "ERROR: cannot create $SUKAP_BASE/{$ELECS} on sukap"; exit 1; }
grep -q NG_ROOT <<< "$CHK" && { echo "ERROR: no ROOT on sukap ($SUKAP_CONDA_ENV) for the zombie check (or ZOMBIE_CHECK=0)"; exit 1; }
for e in $ELECS; do mkdir -p "$SAVE_BASE/$e" || { echo "ERROR: cannot create $SAVE_BASE/$e"; exit 1; }; done
mkdir -p "$LOG_DIR"; touch "$SHIFTER_LIST" "$DONE_LIST" "$NG_LIST"; rm -f "$STOP_FILE" "$NOW_FILE" "$IDLE_FILE" "$RESTART_FILE" "$FORCED_FILE"

LOG_FILE="$LOG_DIR/KORbackup_$(date +%Y%m%d_%H%M%S).log"
log() { echo "[$(date '+%F %T')] $*" >> "$LOG_FILE"; }
{
    echo "=== KOR backup (weekly schedule) ==="
    echo "Started  : $(date '+%Y-%m-%d %H:%M:%S')"
    echo "Target   : files created/modified after $SINCE_STR   (caendigi)"
    echo "Runs     : caendigi precal_raw_kor_run_*_rrr.root only rrr <= $(printf %03d $KOR_MAX_RUN) (general scan)"
    echo "Search   : $SCAN_STR"
    echo "Run hours: $RUN_STR$( (( NO_FORCED )) || echo '   (outside: forced idle)')"
    echo "Give up  : after $MAX_NG failed searches ($NG_LIST)"
    [[ " $ELECS " == *" caendigi "* ]] && echo "caendigi : $KOR_USER@$KOR_HOST:{${KOR_PARENTS[*]}}  ->  $SAVE_BASE/caendigi  ->  sukap:$SUKAP_BASE/caendigi"
    echo "hkelec   : not handled here (1119-hkelecMove.sh: local -> HDD -> sukap)"
    echo "Checks   : MD5$( [ "$CMP_CHECK" = 1 ] && echo ' + cmp')$( [ "$ZOMBIE_CHECK" = 1 ] && echo " + zombie (*.root; here: $LOCAL_ZOMBIE, sukap: PyROOT)")"
    echo "------------------------------------------------------------"
} > "$LOG_FILE"

# ============================ Worker =================================
worker() {
    declare -A SHF DONE NGCNT NGSM GIVEUP KEEP LMD5C
    local e rel size mt sm cnt
    while IFS=$'\t' read -r e rel size mt; do [ -n "$rel" ] && SHF[$e/$rel]="$size $mt"; done < "$SHIFTER_LIST"
    while IFS=$'\t' read -r e rel size mt; do [ -n "$rel" ] && DONE[$e/$rel]="$size $mt"; done < "$DONE_LIST"
    while IFS=$'\t' read -r key sm cnt; do
        [ -n "$key" ] && [[ "$cnt" =~ ^[0-9]+$ ]] || continue
        NGCNT[$key]=$cnt; NGSM[$key]=$sm; (( cnt >= MAX_NG )) && GIVEUP[$key]=$sm
    done < "$NG_LIST"

    ST_STATE="waiting for the next search"; ST_STEP=""; ST_FILE=""; ST_DETAIL=""; ST_LAST="-"; ST_NEXT="-"; ST_PHASE=""
    N1=0; N2=0; N_NG=0; N_KEEP=0; N_WRITING=0; N_GAVEUP=0; LAST_WRITE=0; PENDING=""
    OVERRIDE=0; NEXT_SCAN=""; NEXT_SCAN_STR="-"; FSTATE=-1; NEXT_FLIP=""; NEXT_FLIP_STR="-"
    fmt_t() { [ -n "$1" ] && date -d "@$1" '+%a %m/%d %H:%M' || echo "-"; }
    # stop, idle or forced idle (not during a search started by restart / now in the forced idle): leave the file loops
    paused() { [ -f "$STOP_FILE" ] || [ -f "$IDLE_FILE" ] || { (( ! OVERRIDE )) && forced_idle_at "$(printf '%(%s)T' -1)"; }; }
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
            echo "================ KOR backup status ($(date '+%H:%M:%S')) ================"
            echo "State     : $ST_STATE"
            [ -n "$ST_PHASE" ] && echo "Phase     : $ST_PHASE"
            [ -n "$ST_STEP" ]  && echo "Ongoing   : $ST_STEP"
            [ -n "$ST_FILE" ]  && echo "File      : $ST_FILE"
            [ -n "$ST_DETAIL" ] && echo "            $ST_DETAIL"
            echo "Target    : files created after $SINCE_STR   (caendigi)"
            echo "Search    : $SCAN_STR      last: $ST_LAST      next: $NEXT_SCAN_STR"
            echo "Run hours : $RUN_STR"
            (( NO_FORCED )) || echo "            now: $( (( FSTATE == 1 )) && echo "FORCED IDLE until $NEXT_FLIP_STR" || echo "run hours until $NEXT_FLIP_STR")"
            [ -n "$PENDING" ] && echo "Pending   : $PENDING  (starts in the run hours / at restart)"
            echo "Totals    : -> Shifter $N1   -> sukap $N2   NG $N_NG   given up $(( ${#GIVEUP[@]} ))   kept (source smaller) $N_KEEP   still being written $N_WRITING   waited for the HDD $N_HDDWAIT x"
            echo "Log       : $LOG_FILE"
            echo "Recent    :"
            tail -n 5 "$LOG_FILE" | sed 's/^/  /'
            echo "======================================================================"
        } > "$STATUS_FILE.tmp" && mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
        LAST_WRITE=$SECONDS
    }

    # rsync with progress in the status; $1 total  $2 extra opts  $3 rsh  $4 src  $5 dst
    do_rsync() {
        local total=$1 opts=$2 rsh=$3 src=$4 dst=$5 attempt rc line
        for (( attempt=1; attempt<=RSYNC_RETRY; attempt++ )); do
            rc=1
            while IFS= read -r line; do
                if [[ "$line" == RSYNC_EXIT:* ]]; then rc=${line#RSYNC_EXIT:}; continue; fi
                if [[ "$line" =~ ^[[:space:]]*([0-9,]+)[[:space:]]+([0-9]+)%[[:space:]]+([0-9.]+[kKMGT]?B/s)[[:space:]]+([0-9:]+) ]]; then
                    ST_DETAIL="$(fmt_bytes "${BASH_REMATCH[1]//,/}") / $(fmt_bytes "$total")  (${BASH_REMATCH[2]}%)  ${BASH_REMATCH[3]}  ETA ${BASH_REMATCH[4]}"
                    (( SECONDS != LAST_WRITE )) && write_status
                fi
            done < <( { rsync -a -s $opts -R --progress -e "$rsh" "$src" "$dst" 2>&1 7>&-; echo "RSYNC_EXIT:$?"; } | stdbuf -oL tr '\r' '\n' )
            ST_DETAIL=""
            [ "$rc" = "0" ] && return 0
            log "  rsync attempt $attempt failed (exit $rc): $src -> $dst"
            (( attempt < RSYNC_RETRY )) && sleep 10
        done
        return 1
    }

    local_md5() {   # cached by path + size + mtime
        local key; key="$1|$(stat -L -c '%s %Y' "$1")"
        [ -n "${LMD5C[$key]}" ] || LMD5C[$key]=$(md5sum "$1" | awk '{print $1}')
        echo "${LMD5C[$key]}"
    }

    # $1 KOR path  $2 local path -> 0 ok, VMSG
    verify_kor() {
        local rp=$1 lp=$2 rmd5 lmd5 z
        [ -f "$lp" ] || { VMSG="file missing on the Shifter PC"; return 1; }
        rmd5=$(kssh "md5sum $(sq "$rp") 2>/dev/null" 2>/dev/null | awk '{print $1}')
        [ -n "$rmd5" ] || { VMSG="cannot read the file on the KOR DAQ PC"; return 1; }
        lmd5=$(local_md5 "$lp")
        [ "$lmd5" = "$rmd5" ] || { VMSG="MD5 mismatch  Shifter=$lmd5 KOR=$rmd5"; return 1; }
        if [ "$CMP_CHECK" = "1" ]; then
            kssh "cat $(sq "$rp")" 2>/dev/null | cmp -s "$lp" - || { VMSG="cmp failed although MD5 matched"; return 1; }
        fi
        VMSG="MD5 $lmd5"
        if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$lp"; then
            zombie_local "$lp"; z=$?
            local t; t=$(rootstate $z) || { VMSG="ROOT check on the Shifter PC failed (rc=$z)"; return 1; }
            VMSG+=$t
        fi
        return 0
    }

    # $1 sukap path  $2 local path -> 0 ok, VMSG   (MD5 + zombie in one login)
    verify_sukap() {
        local rp=$1 lp=$2 out rmd5 lmd5
        [ -f "$lp" ] || { VMSG="file missing on the Shifter PC"; return 1; }
        out=$( {
            echo "p=$(sq "$rp")"
            echo 'echo "MD5:$(md5sum "$p" 2>/dev/null | awk "{print \$1}")"'
            if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$lp"; then
                echo "set +u; source $(sq "$SUKAP_CONDA_SH") && conda activate $(sq "$SUKAP_CONDA_ENV") >/dev/null 2>&1"
                printf 'python3 -c %s "$p" >/dev/null 2>&1; echo "ZOMBIE_RC:$?"\n' "$(sq "$ZOMBIE_PY")"
            fi
            [ "$CMP_CHECK" = "1" ] && echo 'echo "SIZE:$(stat -c %s "$p" 2>/dev/null)"'
        } | sbash 2>/dev/null)
        rmd5=$(grep -o '^MD5:.*' <<< "$out" | head -1); rmd5=${rmd5#MD5:}
        [ -n "$rmd5" ] || { VMSG="cannot read the file on sukap"; return 1; }
        lmd5=$(local_md5 "$lp")
        [ "$lmd5" = "$rmd5" ] || { VMSG="MD5 mismatch  Shifter=$lmd5 sukap=$rmd5"; return 1; }
        if [ "$CMP_CHECK" = "1" ]; then
            sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" "cat $(sq "$rp")" 2>/dev/null 7>&- | cmp -s "$lp" - \
                || { VMSG="cmp failed although MD5 matched"; return 1; }
        fi
        VMSG="MD5 $lmd5"
        if [ "$ZOMBIE_CHECK" = "1" ] && is_root "$lp"; then
            local zr; zr=$(grep -o '^ZOMBIE_RC:[0-9]*' <<< "$out" | head -1); zr=${zr#ZOMBIE_RC:}
            local t; t=$(rootstate "${zr:-x}") || { VMSG="ROOT check on sukap failed (rc=${zr:-?})"; return 1; }
            VMSG+=$t
        fi
        return 0
    }

    # source smaller than the backup copy -> do not copy, keep the backup ($1 key  $2 "size mtime"  $3 message)
    keep_backup() {
        N_KEEP=$(( N_KEEP + 1 )); KEEP[$1]="$2"; ng_clear "$1"
        log "[KEEP]    $1 – $3: backup kept, not copied (retried only when the source changes again)"
    }
    sukap_size() { sbash <<< "stat -c %s $(sq "$1") 2>/dev/null" 2>/dev/null | tail -1; }

    save_ng() {   # NG counts -> NG_LIST (kept over a restart of the script)
        local k
        { for k in "${!NGCNT[@]}"; do printf '%s\t%s\t%s\n' "$k" "${NGSM[$k]}" "${NGCNT[$k]}"; done; } > "$NG_LIST.tmp" \
            && mv -f "$NG_LIST.tmp" "$NG_LIST"
    }
    ng_clear() {  # $1 key: passed (or kept) -> forget its NG count
        [ -n "${NGCNT[$1]}" ] || return 0
        unset 'NGCNT[$1]' 'NGSM[$1]' 'GIVEUP[$1]'; save_ng
    }
    file_ng() {   # $1 key  $2 "size mtime"  $3 message
        N_NG=$(( N_NG + 1 ))
        [ "${NGSM[$1]}" = "$2" ] || NGCNT[$1]=0          # the file changed since the last NG: count again
        NGCNT[$1]=$(( ${NGCNT[$1]:-0} + 1 )); NGSM[$1]=$2
        log "[NG]      $1 – $3   (search ${NGCNT[$1]}/$MAX_NG)"
        if (( ${NGCNT[$1]} >= MAX_NG )); then
            GIVEUP[$1]=$2
            log "[GAVE UP] $1 – failed at $MAX_NG searches (source probably broken), not tried again until it changes"
            log "          (to try again: stop this script, delete its line in $NG_LIST, start again)"
        fi
        save_ng
    }

    # writing finished?  $1 "kor"|"local"  $2 path  $3 size  $4 mtime  -> 0 finished
    write_finished() {
        local s2
        (( $(date +%s) - $4 >= OLD_ENOUGH )) && return 0
        ST_STEP="write check (size/mtime unchanged for ${STABLE_WAIT} s?)"; write_status
        sleep "$STABLE_WAIT"
        if [ "$1" = "kor" ]; then s2=$(kssh "stat -c '%s %Y' $(sq "$2") 2>/dev/null" 2>/dev/null)
        else s2=$(stat -L -c '%s %Y' "$2" 2>/dev/null); fi
        [ "$s2" = "$3 $4" ]
    }

    # ---- Phase 1 (caendigi): KOR DAQ PC -> Shifter, one file at a time
    phase1_kor() {
        local list rc mtf size rel mt key i=0 n vr opts nskip=0 base pi ndup=0 nall=0 par ls out ngu=0
        local -a Q=()
        declare -A SEEN=()
        ST_STATE="searching the KOR DAQ PC"; ST_PHASE=""; write_status
        list=""
        for pi in "${!KOR_PARENTS[@]}"; do
            par=${KOR_PARENTS[$pi]}
            rc=0
            out=$(kssh "cd $(sq "$par") 2>/dev/null || { echo NO_DIR; exit 0; }; find . -type f -newermt '@$SINCE' -printf '$pi\t%T@\t%s\t%P\n' 2>/dev/null" 2>/dev/null) || rc=$?
            if [ $rc -eq 255 ]; then log "[SEARCH]  cannot reach the KOR DAQ PC – caendigi retried at the next search"; return; fi
            if [ "$out" = "NO_DIR" ]; then log "[SEARCH]  $par not found on the KOR DAQ PC (disk not mounted?) – skipped"; continue; fi
            [ -n "$out" ] && list+="$out"$'\n'
        done
        while IFS=$'\t' read -r pi mtf size rel; do
            [ -n "$rel" ] || continue
            nall=$(( nall + 1 ))
            mt=${mtf%.*}; key="caendigi/$rel"
            if [ -n "${SEEN[$key]}" ]; then                      # same <rel> on both disks: first disk wins
                ndup=$(( ndup + 1 ))
                [ "${SEEN[$key]}" = "$size" ] || log "[DUP]     $key also in ${KOR_PARENTS[$pi]} ($(fmt_bytes "$size"), first disk: $(fmt_bytes "${SEEN[$key]}")) – not copied"
                continue
            fi
            SEEN[$key]=$size
            base=${rel##*/}
            if [[ "$base" =~ $KOR_RUN_RE ]] && (( 10#${BASH_REMATCH[1]} > KOR_MAX_RUN )); then
                nskip=$(( nskip + 1 )); continue                 # not a general scan
            fi
            [ "${SHF[$key]}" = "$size $mt" ] && continue
            [ "${KEEP[$key]}" = "$size $mt" ] && continue
            [ "${GIVEUP[$key]}" = "$size $mt" ] && { ngu=$(( ngu + 1 )); continue; }
            Q+=("$rel"$'\t'"$size"$'\t'"$mt"$'\t'"$pi")
        done < <(sort -t$'\t' -k1,1n -k2,2n <<< "$list")   # disk order, then oldest first
        n=${#Q[@]}
        log "[SEARCH]  caendigi: $nall file(s) after $SINCE_STR on the KOR DAQ PC (${#KOR_PARENTS[@]} disks), $nskip skipped (run > $(printf %03d $KOR_MAX_RUN), not general scan), $ndup on both disks, $ngu given up, $n new"
        (( n )) || return
        ST_STATE="running"
        for line in "${Q[@]}"; do
            paused && break
            wait_hdd; paused && break; ST_STATE="running"
            IFS=$'\t' read -r rel size mt pi <<< "$line"
            i=$(( i + 1 )); key="caendigi/$rel"; par=${KOR_PARENTS[$pi]}
            ST_PHASE="1/2  KOR DAQ PC -> Shifter   (caendigi file $i/$n)"; ST_FILE="$rel  ($(fmt_bytes "$size"), ${par#/media/precalkor/})"
            local RP="$par/$rel" LP="$SAVE_BASE/caendigi/$rel"
            ls=$(stat -L -c %s "$LP" 2>/dev/null)
            if [ -n "$ls" ] && (( size < ls )); then
                keep_backup "$key" "$size $mt" "KOR DAQ PC $(fmt_bytes "$size") < Shifter $(fmt_bytes "$ls")"; continue
            fi
            if ! write_finished kor "$RP" "$size" "$mt"; then
                N_WRITING=$(( N_WRITING + 1 )); log "[WRITING] $key – still being written, retried at the next search"; continue
            fi
            opts=""; [ -n "${NGCNT[$key]}" ] && opts="-c"
            ST_STEP="rsync  KOR DAQ PC -> Shifter"; write_status
            if ! do_rsync "$size" "$opts" "ssh $KOR_COMMON" "$KOR_USER@$KOR_HOST:$par/./$rel" "$SAVE_BASE/caendigi/"; then
                if [ "$(kssh "test -e $(sq "$RP") && echo EXISTS" 2>/dev/null)" != "EXISTS" ]; then
                    log "[GONE]    $key – deleted on the KOR DAQ PC during the search, backup (if any) kept"; continue
                fi
                file_ng "$key" "$size $mt" "rsync KOR DAQ PC -> Shifter failed"; continue
            fi
            ST_STEP="check  KOR DAQ PC <-> Shifter  (MD5$(is_root "$rel" && [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie'))"; write_status
            verify_kor "$RP" "$LP"; vr=$?
            if [ $vr -ne 0 ] && [[ "$VMSG" == MD5\ mismatch* ]]; then     # one more copy by checksum
                log "  $key: $VMSG -> copy again (rsync -c)"
                do_rsync "$size" "-c" "ssh $KOR_COMMON" "$KOR_USER@$KOR_HOST:$par/./$rel" "$SAVE_BASE/caendigi/" \
                    && { verify_kor "$RP" "$LP"; vr=$?; }
            fi
            if [ $vr -ne 0 ]; then file_ng "$key" "$size $mt" "KOR DAQ PC <-> Shifter: $VMSG"; continue; fi
            SHF[$key]="$size $mt"; ng_clear "$key"
            printf '%s\t%s\t%s\t%s\n' caendigi "$rel" "$size" "$mt" >> "$SHIFTER_LIST"
            N1=$(( N1 + 1 ))
            log "[SHIFTER] $key ($(fmt_bytes "$size"))  KOR DAQ PC -> Shifter verified ($VMSG)"
            mark_state "$key" "already so on the KOR DAQ PC"
        done
        ST_STEP=""; ST_FILE=""; ST_PHASE=""
    }

    # ---- Phase 2: Shifter -> sukap, one file at a time (every file verified on the Shifter PC)
    phase2() {
        local key e rel size mt i=0 n vr opts ls
        local -a Q=()
        for key in "${!SHF[@]}"; do
            e=${key%%/*}
            [[ " $ELECS " == *" $e "* ]] || continue
            [ "${DONE[$key]}" = "${SHF[$key]}" ] && continue
            [ "${KEEP[$key]}" = "${SHF[$key]}" ] && continue
            [ "${GIVEUP[$key]}" = "${SHF[$key]}" ] && continue
            Q+=("${SHF[$key]#* } $key")
        done
        n=${#Q[@]}
        (( n )) || { log "[SUKAP]   nothing new to send"; return; }
        mapfile -t Q < <(printf '%s\n' "${Q[@]}" | sort -n | cut -d' ' -f2-)    # oldest first
        log "[SUKAP]   $n file(s) to send to sukap"
        ST_STATE="running"
        for key in "${Q[@]}"; do
            paused && break
            wait_hdd; paused && break; ST_STATE="running"
            i=$(( i + 1 )); e=${key%%/*}; rel=${key#*/}
            read -r size mt <<< "${SHF[$key]}"
            local LP="$SAVE_BASE/$e/$rel" SP="$SUKAP_BASE/$e/$rel"
            ST_PHASE="2/2  Shifter -> sukap   (file $i/$n)"; ST_FILE="$key  ($(fmt_bytes "$size"))"
            if [ "$(stat -L -c '%s %Y' "$LP" 2>/dev/null)" != "$size $mt" ]; then
                file_ng "$key" "$size $mt" "file on the Shifter PC changed or missing since phase 1"; continue
            fi
            ls=$(sukap_size "$SP")
            if [[ "$ls" =~ ^[0-9]+$ ]] && (( size < ls )); then
                keep_backup "$key" "$size $mt" "Shifter $(fmt_bytes "$size") < sukap $(fmt_bytes "$ls")"; continue
            fi
            opts=""; [ -n "${NGCNT[$key]}" ] && opts="-c"
            ST_STEP="rsync  Shifter -> sukap"; write_status
            if ! do_rsync "$size" "$opts" "sshpass -e ssh $SUKAP_COMMON" "$SAVE_BASE/$e/./$rel" "$SUKAP_USER@$SUKAP_HOST:$SUKAP_BASE/$e/"; then
                file_ng "$key" "$size $mt" "rsync Shifter -> sukap failed"; continue
            fi
            ST_STEP="check  Shifter <-> sukap  (MD5$(is_root "$rel" && [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie'))"; write_status
            verify_sukap "$SP" "$LP"; vr=$?
            if [ $vr -ne 0 ] && [[ "$VMSG" == MD5\ mismatch* ]]; then
                log "  $key: $VMSG -> copy again (rsync -c)"
                do_rsync "$size" "-c" "sshpass -e ssh $SUKAP_COMMON" "$SAVE_BASE/$e/./$rel" "$SUKAP_USER@$SUKAP_HOST:$SUKAP_BASE/$e/" \
                    && { verify_sukap "$SP" "$LP"; vr=$?; }
            fi
            if [ $vr -ne 0 ]; then file_ng "$key" "$size $mt" "Shifter <-> sukap: $VMSG"; continue; fi
            DONE[$key]="$size $mt"; ng_clear "$key"
            printf '%s\t%s\t%s\t%s\n' "$e" "$rel" "$size" "$mt" >> "$DONE_LIST"
            N2=$(( N2 + 1 ))
            log "[DONE]    $key ($(fmt_bytes "$size"))  Shifter -> sukap verified ($VMSG)"
            mark_state "$key" "sukap copy"
        done
        ST_STEP=""; ST_FILE=""; ST_PHASE=""
    }

    run_search() {
        ST_LAST=$(date '+%m/%d %H:%M'); log "[START]   search ($1)"
        if [ -n "$NEXT_SCAN" ] && (( $(printf '%(%s)T' -1) >= NEXT_SCAN )); then     # a due search start is covered
            NEXT_SCAN=$(next_scan "$(printf '%(%s)T' -1)"); NEXT_SCAN_STR=$(fmt_t "$NEXT_SCAN")
        fi
        hdd_busy_on                                    # the AUS backup waits while this exists
        wait_hdd                                       # hkelec move (HDD + sukap) / ENV / DISK first
        ! paused && phase1_kor
        paused || phase2
        hdd_busy_off
        if [ -f "$STOP_FILE" ]; then
            :
        elif [ -f "$IDLE_FILE" ]; then
            PENDING="search interrupted by idle"; log "[IDLE]    search ($1) interrupted – continued at restart"
        elif paused; then
            PENDING="search interrupted by the forced idle"
            log "[FORCED]  search ($1) interrupted by the forced idle – continued when the run hours start"
        else
            PENDING=""
            log "[END]     search ($1)   -> Shifter $N1  -> sukap $N2  NG $N_NG  given up ${#GIVEUP[@]}  (totals since start)"
        fi
        ST_STATE="waiting for the next search"
    }
    once_now() {   # one search at once, also in the forced idle  ($1 reason)
        OVERRIDE=1; run_search "$1"; OVERRIDE=0
    }

    log "[WAIT]    search: $SCAN_STR   run hours: $RUN_STR"
    NEXT_SCAN=$(next_scan "$(printf '%(%s)T' -1)"); NEXT_SCAN_STR=$(fmt_t "$NEXT_SCAN")
    (( RUN_NOW )) && touch "$NOW_FILE"
    local now f due
    while [ ! -f "$STOP_FILE" ]; do
        now=$(printf '%(%s)T' -1)
        forced_idle_at "$now" && f=1 || f=0
        if (( f != FSTATE )); then                     # entering / leaving the forced idle
            FSTATE=$f; NEXT_FLIP=$(next_flip "$now"); NEXT_FLIP_STR=$(fmt_t "$NEXT_FLIP")
            if (( f )); then touch "$FORCED_FILE"; log "[FORCED]  forced idle (weekly schedule) until $NEXT_FLIP_STR"
            else rm -f "$FORCED_FILE"; (( NO_FORCED )) || log "[RUN]     run hours (weekly schedule) until $NEXT_FLIP_STR"; fi
        fi
        due=0; [ -n "$NEXT_SCAN" ] && (( now >= NEXT_SCAN )) && due=1
        if [ -f "$RESTART_FILE" ]; then
            rm -f "$RESTART_FILE"
            if (( f )); then log "[RESTART] by user in the forced idle – one search now"; once_now "restart in the forced idle"
            else log "[RESTART] by user"; fi       # a pending search starts below
        elif [ -f "$IDLE_FILE" ]; then
            ST_STATE="IDLE (paused by the user – type restart)"
            rm -f "$NOW_FILE"
            if (( due )); then
                PENDING="search $NEXT_SCAN_STR missed while idle"; log "[IDLE]    $PENDING"
                NEXT_SCAN=$(next_scan "$now"); NEXT_SCAN_STR=$(fmt_t "$NEXT_SCAN")
            fi
        elif [ -f "$NOW_FILE" ]; then
            rm -f "$NOW_FILE"; if (( f )); then once_now "now (in the forced idle)"; else run_search "now"; fi
        elif (( f )); then
            ST_STATE="FORCED IDLE (weekly schedule) until $NEXT_FLIP_STR  – type restart / now to search once"
            if (( due )); then
                PENDING="search $NEXT_SCAN_STR in the forced idle"; log "[FORCED]  $PENDING – starts at $NEXT_FLIP_STR"
                NEXT_SCAN=$(next_scan "$now"); NEXT_SCAN_STR=$(fmt_t "$NEXT_SCAN")
            fi
        elif [ -n "$PENDING" ]; then
            run_search "continued: $PENDING"
        elif (( due )); then
            run_search "scheduled $NEXT_SCAN_STR"
        else
            ST_STATE="waiting for the next search"
        fi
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
exec 7>&-                                     # the worker keeps the instance lock

cleanup() {
    touch "$STOP_FILE"
    wait "$WPID" 2>/dev/null
    rm -f "$STOP_FILE" "$NOW_FILE" "$IDLE_FILE" "$RESTART_FILE" "$FORCED_FILE"
    [ -n "$KOR_HOST" ] && ssh $KOR_COMMON -O exit "$KOR_USER@$KOR_HOST" &>/dev/null
    sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
    unset SSHPASS
}
trap 'echo; echo "Stopping (after the current file)..."; cleanup; echo "Stopped."; exit 0' INT TERM

cat <<EOF

KOR backup started  (PID $WPID)
  target : files created/modified after $SINCE_STR   (caendigi)
  runs   : caendigi run 000-$(printf %03d $KOR_MAX_RUN) only (general scan); precal_raw_kor_run_*_rrr.root with rrr > $(printf %03d $KOR_MAX_RUN) skipped
  search : $SCAN_STR$( (( RUN_NOW )) && echo '   (+ once now)')
  run    : $RUN_STR$( (( NO_FORCED )) || echo '   (outside: forced idle, restart / now = one search)')
  give up: after $MAX_NG failed searches  ($NG_LIST)
  dest   : $SAVE_BASE/<elec>  ->  sukap:$SUKAP_BASE/<elec>
  checks : MD5$( [ "$CMP_CHECK" = 1 ] && echo ' + cmp')$( [ "$ZOMBIE_CHECK" = 1 ] && echo ' + zombie (*.root)')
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
                               else touch "$NOW_FILE"; echo "search starts within a few seconds$( [ -f "$FORCED_FILE" ] && echo ' (forced idle ignored for it)') (schedule unchanged)"; fi ;;
                idle|i)        touch "$IDLE_FILE"; rm -f "$RESTART_FILE"
                               echo "idle: the current file is finished, then nothing is copied until 'restart'" ;;
                restart|re)    if [ -f "$IDLE_FILE" ] || [ -f "$FORCED_FILE" ]; then rm -f "$IDLE_FILE"; touch "$RESTART_FILE"
                                   if [ -f "$FORCED_FILE" ]; then echo "restarted in the forced idle – one search starts at once"
                                   else echo "restarted (an interrupted / missed search starts at once)"; fi
                               else echo "not idle"; fi ;;
                quit|q|exit|stop)
                               echo "Stopping after the current file..."
                               cleanup; echo "Stopped."; exit 0 ;;
                help|h|"?")    echo "status : show the status      log  : last 20 log lines"
                               echo "now    : search right now (also in the forced idle)     quit : stop (finishes the current file)"
                               echo "idle   : pause, script keeps running (after the current file)"
                               echo "restart: leave idle, continue an interrupted / missed search;  in the forced idle: one search now" ;;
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