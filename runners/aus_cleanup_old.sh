#!/bin/bash
# =====================================================================
#  runners/aus_cleanup_old.sh  –  remove the results of the OLD AUS analysis (before fit4)
#  Run on : sukap, as hkpd (owner of the files)
#
#  Usage :  bash runners/aus_cleanup_old.sh                 # only LIST what would be deleted (sizes), nothing deleted
#           bash runners/aus_cleanup_old.sh -yes            # delete
#           options:  -root        also the ROOT files of the old jobs (outputs/, outputs_vcut*mV/)
#                     -old-report  also the old report folder  /disk03/hk04/precalib/production/aus/daily_report
#                     -date YYYYMMDD  only scans scan_YYYYMMDD_* on/after this date
#
#  Deleted (old analysis = 1113-AUSUAP-auto.sh steps 3, 4, 6):
#    storage  processed/scan_.../<PMT>/  thetaX_phiY/ (point analysis), thetaX_phiY.log, charge/, time/, pedfit/,
#                                        allpoints/, merge_plot.log, pmt_summary.log
#             [-root]                    outputs/, outputs_vcut*mV/   (ROOT of the old raw2root jobs)
#    web      aus_daily_check/scan_.../<PMT>/  everything except waveformdist/   (charge, timing, plots, allpoints, fit4)
#  Kept: processed/.../<PMT>/{fit4, outputs_vthr*, configs, jobs, logs, scheduler, waveformdist},
#        web daily_report/ and waveformdist/, the raw data, the check directory.
# =====================================================================
STORAGE=/disk03/hk04/precalib/production/aus/processed
WEB=/home/hkpd/public_html/precalib/aus_daily_check
OLD_REPORT=/disk03/hk04/precalib/production/aus/daily_report
YES=0; ROOTS=0; OLDREP=0; MIN_DATE=00000000
while [ $# -gt 0 ]; do
    case "$1" in
        -yes) YES=1; shift ;;
        -root) ROOTS=1; shift ;;
        -old-report) OLDREP=1; shift ;;
        -date) MIN_DATE=$2; shift 2 ;;
        -h|--help) sed -n '2,/^# =====/p' "$0"; exit 0 ;;
        *) echo "unknown option $1"; exit 1 ;;
    esac
done
shopt -s nullglob
declare -a LIST=()
add() { local p; for p in "$@"; do [ -e "$p" ] && LIST+=("$p"); done; }
for pd in "$STORAGE"/scan_*/*/; do
    pd=${pd%/}; sc=$(basename "$(dirname "$pd")")
    [[ "${sc:5:8}" < "$MIN_DATE" ]] && continue
    add "$pd"/theta*_phi*/ "$pd"/theta*_phi*.log "$pd"/charge "$pd"/time "$pd"/pedfit "$pd"/allpoints \
        "$pd"/merge_plot.log "$pd"/pmt_summary.log
    (( ROOTS )) && add "$pd"/outputs "$pd"/outputs_vcut*mV
done
for wd in "$WEB"/scan_*/*/; do
    wd=${wd%/}; sc=$(basename "$(dirname "$wd")")
    [[ "${sc:5:8}" < "$MIN_DATE" ]] && continue
    for x in "$wd"/*; do [ "$(basename "$x")" = waveformdist ] || add "$x"; done
done
(( OLDREP )) && add "$OLD_REPORT"

echo "${#LIST[@]} item(s) of the old analysis$( (( ROOTS )) && echo ', with the old ROOT files')$( (( OLDREP )) && echo ', with the old report folder'):"
for cat in "storage point folders|$STORAGE/.*/theta-?[0-9]+_phi-?[0-9]+/?$" "storage point logs|$STORAGE/.*\.log$" \
           "storage PMT plots (charge time pedfit allpoints)|$STORAGE/.*/(charge|time|pedfit|allpoints)$" \
           "storage old ROOT (outputs, outputs_vcut)|$STORAGE/.*/outputs(_vcut.*)?$" "web (except waveformdist)|^$WEB/" \
           "old report folder|^$OLD_REPORT$"; do
    name=${cat%%|*}; re=${cat#*|}
    sel=(); for p in "${LIST[@]}"; do [[ "${p%/}" =~ $re ]] && sel+=("$p"); done
    (( ${#sel[@]} )) || continue
    printf '  %-50s %6d item(s)  %s\n' "$name" "${#sel[@]}" "$(du -sch "${sel[@]}" 2>/dev/null | tail -1 | cut -f1)"
done
printf '  %-50s %s\n' "total" "$(du -sch "${LIST[@]}" 2>/dev/null | tail -1 | cut -f1)"
if (( ! YES )); then
    echo "nothing deleted (list only).  First items:"; printf '    %s\n' "${LIST[@]:0:10}"
    echo "delete with:  bash $0 -yes$( (( ROOTS )) && echo ' -root')$( (( OLDREP )) && echo ' -old-report')$( [ "$MIN_DATE" != 00000000 ] && echo " -date $MIN_DATE")"
    exit 0
fi
n=0; for p in "${LIST[@]}"; do rm -rf -- "$p" && n=$((n+1)); done
echo "deleted $n item(s)"
