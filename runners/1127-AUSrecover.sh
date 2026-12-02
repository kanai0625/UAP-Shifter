#!/bin/bash
# =====================================================================
#  1127-AUSrecover.sh  –  manual re-transfer of the AUS files listed in a data_check CSV
#  Run on : Shifter PC (precalib@10.200.102.69)
#
#  Usage :  ./1127-AUSrecover.sh data_check_YYYYMMDD_HHMMSS.csv [-elec caendigi|hkelec] [-dry] [-y]
#             -dry   only show what would be done (nothing is copied)
#             -y     do not ask before copying
#
#  Every row of the CSV with issue != ok and a path (missing / missing_file / short_file ...) is taken.
#  path = scan_YYYYMMDD_HHMMSS/<serial>/wavesave_.../[file]  (folder or file, relative to PARENT_DIR)
#  For every file under that path on the AUS DAQ PC:
#      1. rsync   AUS DAQ PC -> Shifter   (same structure as 1112-AUSbackup.sh)   + MD5 [+ cmp]
#      2. rsync   Shifter -> sukap                                                 + MD5 [+ cmp]
#  Backups are never deleted or shrunk: a source SMALLER than an existing copy is not copied (KEEP).
#  A path that does not exist on the AUS DAQ PC is reported as NOT_ON_DAQ (nothing to copy).
#  Files that finished are added to the DONE list of 1112-AUSbackup.sh.
#  HDD priority: waits (between files) while ENV / DISK / hkelec / KOR use the HDD, like the AUS backup.
#
#  Output: $LOG_DIR/AUSrecover_<time>.log  and  AUSrecover_<time>.csv  (one row per file / path)
# =====================================================================

# ============================ Settings (same as 1112-AUSbackup.sh) ====
SSH_USER="hyperkaus"
SSH_HOST="10.200.102.67"            # AUS DAQ PC
SSH_PORT="22"
PARENT_DIR="/home/hyperkaus/WaveDumpSaves"
SAVE_BASE="/media/precalib/rawdata/production/aus"
SUKAP_USER="hkpd"
SUKAP_HOST="10.220.11.100"
SUKAP_PORT="22"
SUKAP_BASE="/disk03/hk04/precalib/production/aus"
ELEC="caendigi"
RSYNC_RETRY=3
CMP_CHECK=1
LOG_DIR="$HOME/precal_transfer_logs"
DONE_LIST="$LOG_DIR/AUSbackup_done.list"

SSH_CTRL="/tmp/precal-ssh-%r@%h-%p"
SSH_COMMON="-p $SSH_PORT -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"
SUKAP_COMMON="-p $SUKAP_PORT -o StrictHostKeyChecking=no -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -o ControlMaster=auto -o ControlPath=$SSH_CTRL -o ControlPersist=600"

HDD_PRIO=4; HDD_NAME="AUS recover"
HDD_BUSY_DIR="/tmp/precal_hdd_busy"
hdd_busy_on()  { mkdir -p "$HDD_BUSY_DIR" 2>/dev/null && chmod 1777 "$HDD_BUSY_DIR" 2>/dev/null; echo "$$ $HDD_NAME" > "$HDD_BUSY_DIR/${HDD_PRIO}_recover"; }
hdd_busy_off() { rm -f "$HDD_BUSY_DIR/${HDD_PRIO}_recover"; }
hdd_higher()   {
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
rssh() { ssh $SSH_COMMON "$SSH_USER@$SSH_HOST" "$@"; }
sssh() { sshpass -e ssh $SUKAP_COMMON "$SUKAP_USER@$SUKAP_HOST" "$@"; }
fmt_bytes() { awk -v b="${1:-0}" 'BEGIN{ if(b>=1073741824)printf "%.2f GB",b/1073741824; else if(b>=1048576)printf "%.1f MB",b/1048576; else if(b>=1024)printf "%.1f KB",b/1024; else printf "%d B",b }'; }
usage() { sed -n '2,/^# =====/p' "$0" | sed '$d'; }

# ============================ Arguments ==============================
CSV=""; DRY=0; YES=0
while [ $# -gt 0 ]; do
    case "$1" in
        -elec|--elec) ELEC=$(echo "$2" | tr 'A-Z' 'a-z'); shift 2 ;;
        -dry|--dry) DRY=1; shift ;;
        -y|--yes) YES=1; shift ;;
        -h|--help|help) usage; exit 0 ;;
        -*) echo "Unknown option: $1"; usage; exit 1 ;;
        *) CSV="$1"; shift ;;
    esac
done
[ -f "$CSV" ] || { echo "give the data_check CSV  (./1127-AUSrecover.sh data_check_....csv)"; exit 1; }
[[ "$ELEC" == "caendigi" || "$ELEC" == "hkelec" ]] || { echo "-elec must be caendigi or hkelec"; exit 1; }
SAVE_DIR="$SAVE_BASE/$ELEC"; SUKAP_DIR="$SUKAP_BASE/$ELEC"
for c in sshpass rsync md5sum python3; do
    command -v $c &>/dev/null || { echo "$c is not installed"; exit 1; }
done

# paths with a problem (issue != ok), unique, in CSV order:  issue<TAB>path
mapfile -t ITEMS < <(python3 - "$CSV" <<'EOF'
import csv, sys
seen = set()
for r in csv.DictReader(open(sys.argv[1], newline="")):
    p = (r.get("path") or "").strip().strip("/")
    if r.get("issue", "ok") == "ok" or not p or p in seen or ".." in p.split("/"):
        continue
    seen.add(p)
    print("{}\t{}".format(r["issue"], p))
EOF
)
[ ${#ITEMS[@]} -gt 0 ] || { echo "no rows with a problem in $CSV"; exit 0; }
echo "${#ITEMS[@]} path(s) with a problem in $(basename "$CSV")"

# ============================ Connections ============================
ssh $SSH_COMMON -O check "$SSH_USER@$SSH_HOST" &>/dev/null || ssh $SSH_COMMON -fN "$SSH_USER@$SSH_HOST" &>/dev/null
[ "$(rssh "test -d '$PARENT_DIR' && echo DIR_OK" 2>/dev/null)" = "DIR_OK" ] \
    || { echo "ERROR: cannot reach $SSH_USER@$SSH_HOST:$PARENT_DIR without a password"; exit 1; }
read -rsp "Password for $SUKAP_USER@$SUKAP_HOST (sukap): " SUKAP_PASS; echo
export SSHPASS="$SUKAP_PASS"
sshpass -e ssh $SUKAP_COMMON -O check "$SUKAP_USER@$SUKAP_HOST" &>/dev/null || sshpass -e ssh $SUKAP_COMMON -fN "$SUKAP_USER@$SUKAP_HOST" &>/dev/null
[ "$(sssh "mkdir -p '$SUKAP_DIR' && echo DIR_OK" 2>/dev/null)" = "DIR_OK" ] \
    || { echo "ERROR: cannot log in to sukap or create $SUKAP_DIR"; exit 1; }
mkdir -p "$SAVE_DIR" "$LOG_DIR"
cleanup() { hdd_busy_off; ssh $SSH_COMMON -O exit "$SSH_USER@$SSH_HOST" &>/dev/null
            sshpass -e ssh $SUKAP_COMMON -O exit "$SUKAP_USER@$SUKAP_HOST" &>/dev/null; unset SSHPASS; }
trap 'echo; echo "interrupted"; cleanup; exit 1' INT TERM

STAMP=$(date +%Y%m%d_%H%M%S)
LOG_FILE="$LOG_DIR/AUSrecover_$STAMP.log"
OUT_CSV="$LOG_DIR/AUSrecover_$STAMP.csv"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE"; }
echo "issue,path,file,daq_bytes,shifter_bytes_before,sukap_bytes_before,result,detail" > "$OUT_CSV"
row() { echo "$1,$2,$3,$4,$5,$6,$7,\"$8\"" >> "$OUT_CSV"; }

# ============================ Plan ===================================
# files on the DAQ / Shifter / sukap under every path
declare -A DSZ DMT SSZ KSZ
declare -a FILES=() FISSUE=() NOTDAQ=()
for it in "${ITEMS[@]}"; do
    IFS=$'\t' read -r issue p <<< "$it"
    lst=$(rssh "cd '$PARENT_DIR' && find '$p' -type f -printf '%s\t%T@\t%p\n' 2>/dev/null" 2>/dev/null)
    if [ -z "$lst" ]; then NOTDAQ+=("$issue"$'\t'"$p"); continue; fi
    while IFS=$'\t' read -r sz mt rel; do
        [ -n "$rel" ] || continue
        FILES+=("$rel"); FISSUE+=("$issue"$'\t'"$p")
        DSZ[$rel]=$sz; DMT[$rel]=${mt%.*}
        SSZ[$rel]=$(stat -c %s "$SAVE_DIR/$rel" 2>/dev/null)
    done <<< "$lst"
    while IFS=$'\t' read -r sz rel; do [ -n "$rel" ] && KSZ[$rel]=$sz
    done < <(sssh "cd '$SUKAP_DIR' 2>/dev/null && find '$p' -type f -printf '%s\t%p\n' 2>/dev/null" 2>/dev/null)
done

{
    echo "=== AUS recover  $(date '+%F %T') ==="
    echo "CSV     : $CSV"
    echo "Source  : $SSH_USER@$SSH_HOST:$PARENT_DIR"
    echo "Shifter : $SAVE_DIR      sukap : $SUKAP_DIR"
    echo "------------------------------------------------------------"
} >> "$LOG_FILE"
printf '\n%-72s %10s %10s %10s\n' "file" "AUS DAQ" "Shifter" "sukap"
total=0
for i in "${!FILES[@]}"; do
    f=${FILES[$i]}
    printf '%-72s %10s %10s %10s\n' "$f" "$(fmt_bytes "${DSZ[$f]}")" \
        "$([ -n "${SSZ[$f]}" ] && fmt_bytes "${SSZ[$f]}" || echo -)" "$([ -n "${KSZ[$f]}" ] && fmt_bytes "${KSZ[$f]}" || echo -)"
    total=$(( total + DSZ[$f] ))
done
echo
echo "${#FILES[@]} file(s) on the AUS DAQ PC, $(fmt_bytes $total) in total"
if [ ${#NOTDAQ[@]} -gt 0 ]; then
    echo "${#NOTDAQ[@]} path(s) NOT on the AUS DAQ PC (never written by the DAQ -> nothing to copy):"
    for it in "${NOTDAQ[@]}"; do IFS=$'\t' read -r issue p <<< "$it"; echo "    $p   ($issue)"; done
fi
for it in "${NOTDAQ[@]}"; do IFS=$'\t' read -r issue p <<< "$it"; row "$issue" "$p" "" "" "" "" NOT_ON_DAQ "path does not exist on the AUS DAQ PC"; done
if [ "$DRY" = 1 ] || [ ${#FILES[@]} -eq 0 ]; then
    [ "$DRY" = 1 ] && echo "(-dry: nothing copied)"; echo "result: $OUT_CSV"; cleanup; exit 0
fi
if [ "$YES" != 1 ]; then
    read -rp "copy these files  AUS DAQ -> Shifter -> sukap ? [y/N] " ans
    [[ "$ans" =~ ^[yY] ]] || { echo "nothing copied"; cleanup; exit 0; }
fi

# ============================ Copy ===================================
do_rsync() {    # $1 rsh  $2 src  $3 dst
    local a
    for (( a=1; a<=RSYNC_RETRY; a++ )); do
        rsync -a -c -R -e "$1" "$2" "$3" 2>>"$LOG_FILE" && return 0
        log "  rsync attempt $a failed: $2 -> $3"; (( a < RSYNC_RETRY )) && sleep 10
    done
    return 1
}
verify() {      # $1 daq|sukap  $2 remote path  $3 local path
    local r l
    if [ "$1" = daq ]; then r=$(rssh "md5sum '$2'" 2>/dev/null | awk '{print $1}')
    else r=$(sssh "md5sum '$2'" 2>/dev/null | awk '{print $1}'); fi
    [ -n "$r" ] || { VMSG="remote file missing"; return 1; }
    l=$(md5sum "$3" 2>/dev/null | awk '{print $1}')
    [ "$l" = "$r" ] || { VMSG="MD5 mismatch local=$l remote=$r"; return 1; }
    if [ "$CMP_CHECK" = 1 ]; then
        if [ "$1" = daq ]; then rssh "cat '$2'" 2>/dev/null | cmp -s "$3" - || { VMSG="cmp failed"; return 1; }
        else sssh "cat '$2'" 2>/dev/null | cmp -s "$3" - || { VMSG="cmp failed"; return 1; }; fi
    fi
    VMSG="MD5 $l"; return 0
}

N_DONE=0; N_KEEP=0; N_NG=0; n=0
for i in "${!FILES[@]}"; do
    f=${FILES[$i]}; IFS=$'\t' read -r issue p <<< "${FISSUE[$i]}"
    n=$(( n + 1 )); ds=${DSZ[$f]}; ss=${SSZ[$f]}; ks=${KSZ[$f]}
    while who=$(hdd_higher); do echo "  waiting – $who uses the HDD"; sleep 10; done
    hdd_busy_on
    echo "[$n/${#FILES[@]}] $f  ($(fmt_bytes "$ds"))"
    # 1. AUS DAQ -> Shifter
    if [ -n "$ss" ] && (( ds < ss )); then
        log "[KEEP]  $f – AUS DAQ $(fmt_bytes "$ds") < Shifter $(fmt_bytes "$ss"): not copied"
        row "$issue" "$p" "$f" "$ds" "$ss" "$ks" KEEP "AUS DAQ smaller than the Shifter copy"; N_KEEP=$((N_KEEP+1)); continue
    fi
    if ! do_rsync "ssh $SSH_COMMON" "$SSH_USER@$SSH_HOST:$PARENT_DIR/./$f" "$SAVE_DIR/"; then
        log "[NG]    $f – rsync AUS DAQ -> Shifter failed"; row "$issue" "$p" "$f" "$ds" "$ss" "$ks" NG "rsync AUS DAQ -> Shifter"; N_NG=$((N_NG+1)); continue
    fi
    if ! verify daq "$PARENT_DIR/$f" "$SAVE_DIR/$f"; then
        log "[NG]    $f – AUS DAQ <-> Shifter: $VMSG"; row "$issue" "$p" "$f" "$ds" "$ss" "$ks" NG "AUS DAQ <-> Shifter: $VMSG"; N_NG=$((N_NG+1)); continue
    fi
    # 2. Shifter -> sukap
    if [ -n "$ks" ] && (( ds < ks )); then
        log "[KEEP]  $f – Shifter $(fmt_bytes "$ds") < sukap $(fmt_bytes "$ks"): not copied to sukap"
        row "$issue" "$p" "$f" "$ds" "$ss" "$ks" KEEP "Shifter OK, smaller than the sukap copy"; N_KEEP=$((N_KEEP+1)); continue
    fi
    if ! do_rsync "sshpass -e ssh $SUKAP_COMMON" "$SAVE_DIR/./$f" "$SUKAP_USER@$SUKAP_HOST:$SUKAP_DIR/"; then
        log "[NG]    $f – rsync Shifter -> sukap failed"; row "$issue" "$p" "$f" "$ds" "$ss" "$ks" NG "rsync Shifter -> sukap"; N_NG=$((N_NG+1)); continue
    fi
    if ! verify sukap "$SUKAP_DIR/$f" "$SAVE_DIR/$f"; then
        log "[NG]    $f – Shifter <-> sukap: $VMSG"; row "$issue" "$p" "$f" "$ds" "$ss" "$ks" NG "Shifter <-> sukap: $VMSG"; N_NG=$((N_NG+1)); continue
    fi
    printf '%s\t%s\t%s\n' "$f" "$ds" "${DMT[$f]}" >> "$DONE_LIST"
    log "[DONE]  $f ($(fmt_bytes "$ds"))  AUS DAQ -> Shifter -> sukap verified ($VMSG)"
    row "$issue" "$p" "$f" "$ds" "$ss" "$ks" DONE "$VMSG"; N_DONE=$((N_DONE+1))
done
hdd_busy_off

echo "------------------------------------------------------------"
log "[END]   done $N_DONE   kept $N_KEEP   NG $N_NG   not on the AUS DAQ PC ${#NOTDAQ[@]} path(s)"
echo "log    : $LOG_FILE"
echo "result : $OUT_CSV"
cleanup
