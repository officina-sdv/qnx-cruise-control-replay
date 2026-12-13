# SPDX-License-Identifier: Apache-2.0
# Shared by the scripts of this folder.
export PYTHONDONTWRITEBYTECODE=1   # no __pycache__ in the folders, also from the Python that the tools and tests start
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root" || exit 2
if [ -t 1 ]; then G=$'\e[32m'; R=$'\e[31m'; Y=$'\e[33m'; B=$'\e[1m'; N=$'\e[0m'; else G=; R=; Y=; B=; N=; fi
ok()   { printf '  %sOK%s       %s\n' "$G" "$N" "$1"; }
miss() { printf '  %sMISSING%s  %s\n           -> %s\n' "$R" "$N" "$1" "$2"; missing=$((missing + 1)); }
note() { printf '  %sNOTE%s     %s\n           -> %s\n' "$Y" "$N" "$1" "$2"; }
head1() { printf '\n%s%s%s\n' "$B" "$1" "$N"; }
C=results/qnx-qemu      # the recorded runs and the limits they were judged with on 2026-12-11
CRIT=criteria           # the limits in force for a new replay
# The two drives that are replayed and judged: the committed recordings, or the folder of a run's drive
# stage (DRIVE_DIR), which has the same files under engage-only/ and speed-loss/.
ENGAGE="${DRIVE_DIR:+$DRIVE_DIR/engage-only}"; ENGAGE="${ENGAGE:-recordings/engage-only-20261210-1}"
LOSS="${DRIVE_DIR:+$DRIVE_DIR/speed-loss}"; LOSS="${LOSS:-recordings/speed-loss-20261210-1}"
# compare <reference folder> <candidate capture> <criteria file> <result file>: prints the comparator's lines, returns its status
compare() {
  python3 -B comparator/compare.py --reference "$1/linux-reference.output-capture.jsonl" --candidate "$2" \
    --criteria "$CRIT/$3" --recording "$1/input-recording.jsonl" --result "$4"
}
# What to do after a verdict "invalid" of an own replay.
busy_hint() { echo "  ${Y}invalid${N} is not a pass and not a fail: data was missing or late. The usual cause is a busy machine"
              echo "  (a value was published more than 2 ms late). Close other work and run the command again."; }
verdict_word() { case "$1" in 0) echo pass ;; 1) echo fail ;; 2) echo invalid ;; *) echo "no result" ;; esac; }
