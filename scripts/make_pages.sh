#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# No QNX needed. Write one page for each recorded run to out/pages/ (earlier pages are replaced).
. "$(dirname "$0")/lib.sh"
mkdir -p out/pages; NOMINAL=recordings/nominal-20261210-1
page() {  # file name, recording folder, candidate, result
  rm -f "out/pages/$1.html"
  python3 -B view/make_view.py "out/pages/$1.html" --recording "$2/input-recording.jsonl" --reference "$2/linux-reference.output-capture.jsonl" \
    --candidate "$C/$3" --result "$C/$4" > /dev/null 2>&1
  printf '  %-34s file://%s/out/pages/%s.html\n' "$5" "$root" "$1"
}
echo "Open in a browser:"
page 1-engaged-pass        $ENGAGE  qnx-qemu-engage-only-1.output-capture.jsonl result-engage-only-tight.json "Cruise control engaged: pass"
page 2-speed-lost-pass     $LOSS    qnx-qemu-speed-loss-1.output-capture.jsonl result-speed-loss-tight.json "Speed signal lost: pass"
page 3-broken-build-fail   $LOSS    qnx-qemu-speed-loss-defect-1.output-capture.jsonl result-speed-loss-defect-tight.json "Broken component: fail"
page 4-missing-data-invalid $NOMINAL qnx-qemu-nominal-1.one-sample-removed.output-capture.jsonl result-missing-capture-loose.json "Missing data: invalid"
