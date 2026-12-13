#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# No QNX needed. Compare the recorded QNX captures of results/qnx-qemu with the Linux references
# again and check that each verdict is the one the results page states. Status 0 when all are.
. "$(dirname "$0")/lib.sh"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
NOMINAL=recordings/nominal-20261210-1; bad=0
printf '\n%s%-58s %-9s %-9s%s\n' "$B" "Recorded run on QNX 8.0 in QEMU" "expected" "now" "$N"
row() {  # label, expected status, reference folder, candidate, criteria [, recording]
  local status
  python3 -B comparator/compare.py --reference "$3/linux-reference.output-capture.jsonl" --candidate "$C/$4" --criteria "$C/$5" \
    --recording "${6:-$3/input-recording.jsonl}" --result "$tmp/$RANDOM$RANDOM.json" > /dev/null 2>&1; status=$?
  if [ "$status" = "$2" ]; then mark="${G}as expected${N}"; else mark="${R}DIFFERENT${N}"; bad=1; fi
  printf '%-58s %-9s %-9s %s\n' "$1" "$(verdict_word "$2")" "$(verdict_word $status)" "$mark"
}
row "Cruise control engaged, first replay"                 0 $ENGAGE  qnx-qemu-engage-only-1.output-capture.jsonl criteria-tight.json
row "Cruise control engaged, second replay"                0 $ENGAGE  qnx-qemu-engage-only-2.output-capture.jsonl criteria-tight.json
row "Speed signal lost: the component must ask to cancel"  0 $LOSS    qnx-qemu-speed-loss-1.output-capture.jsonl criteria-tight-cancel-required.json
row "The same fault, deliberately broken component"        1 $LOSS    qnx-qemu-speed-loss-defect-1.output-capture.jsonl criteria-tight-cancel-required.json
row "A capture with one sample removed"                    2 $NOMINAL qnx-qemu-nominal-1.one-sample-removed.output-capture.jsonl criteria-loose.json
row "A recording with one sample removed"                  2 $NOMINAL qnx-qemu-nominal-1.output-capture.jsonl criteria-loose.json recordings/missing-data-20261210-1/input-recording.one-sample-removed.jsonl
row "Drive with speed keys, loose limits (shown, not judged)" 0 $NOMINAL qnx-qemu-nominal-1.output-capture.jsonl criteria-loose.json
echo
(cd "$C" && if command -v sha256sum > /dev/null; then sha256sum --check --quiet SHA256SUMS; else shasum -a 256 -c SHA256SUMS > /dev/null; fi) && echo "The files of $C have the checksums of SHA256SUMS." || bad=1
[ "$bad" = 0 ] && echo "${G}Every recorded verdict is confirmed.${N} Pages to look at: make pages" || echo "${R}Something differs from what the results page states.${N}"
exit $bad
