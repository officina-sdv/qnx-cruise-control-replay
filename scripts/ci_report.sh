#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# The last stage of a triggered run: one report of the whole run, from the files the other stages kept.
#   scripts/ci_report.sh <folder that holds the downloaded artifacts>
# In that folder: drive/ (with drive.json) when the simulation stage gave one, and one folder for each target
# stage (qnx-run-..., or any folder with a target.json). A folder that itself holds the files of one target works too.
# EXPECTED_TARGETS names the targets that must have run (default: qemu; with the board: qemu,rpi5).
# Writes out/report/: report.html, summary.md, and a copy of the folders, so that the links of the report work
# wherever out/report/ is taken. Ends with the status of the report: 0 pass, 1 fail, 2 invalid, 3 incomplete or no report.
# Everything printed goes through a filter that takes the user's name out of paths: the log is public.
[ $# -eq 1 ] && [ -d "$1" ] || { echo "usage: ci_report.sh <folder that holds the downloaded artifacts>"; exit 3; }
given="$(cd "$1" && pwd)" || exit 3
. "$(dirname "$0")/lib.sh"
clean() { sed -u -E 's#/home/[A-Za-z0-9_.-]+#~#g; s#_bazel_[A-Za-z0-9_.-]+#_bazel_USER#g'; }
report=out/report
rm -rf "$report"; mkdir -p "$report" || exit 3   # a page is never written over: an earlier report goes first

holds_target() { [ -e "$1/target.json" ] || ls "$1"/result-*.json "$1"/*-output-capture.jsonl "$1"/*-steps.log > /dev/null 2>&1; }
args=()
if holds_target "$given"; then
  cp -r "$given" "$report/target" && args+=(--target "$report/target")
else
  for folder in "$given"/*/; do
    name="$(basename "$folder")"
    [ "$name" = drive ] && continue
    case "$name" in qnx-run-*) ;; *) holds_target "$folder" || continue ;; esac
    cp -r "$folder" "$report/$name" && args+=(--target "$report/$name")
  done
fi
if [ -d "$given/drive" ]; then
  cp -r "$given/drive" "$report/drive" && args+=(--drive "$report/drive")
else   # no drive of this run: the recordings of the repository, each of which every target must have replayed
  args+=(--recording "$ENGAGE/input-recording.jsonl" --recording "$LOSS/input-recording.jsonl")
fi
[ -n "${GITHUB_SERVER_URL:-}" ] && [ -n "${GITHUB_REPOSITORY:-}" ] && [ -n "${GITHUB_RUN_ID:-}" ] &&
  args+=(--run-url "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID")
[ -n "${GITHUB_SHA:-}" ] && args+=(--commit "$GITHUB_SHA")

head1 "The report of the run"
python3 -B view/make_report.py "$report/report.html" --summary "$report/summary.md" \
  --expected "${EXPECTED_TARGETS:-qemu}" "${args[@]}" > "$report/report.log.raw" 2>&1; status=$?
clean < "$report/report.log.raw" | head -n 40; rm -f "$report/report.log.raw"
if [ -e "$report/summary.md" ]; then
  [ -n "${GITHUB_STEP_SUMMARY:-}" ] && cat "$report/summary.md" >> "$GITHUB_STEP_SUMMARY"
else
  [ -n "${GITHUB_STEP_SUMMARY:-}" ] && printf '## Run report: no report\n\nThe report could not be written; see the log of this step.\n' >> "$GITHUB_STEP_SUMMARY"
  echo "overall  no report was written"
fi
echo; echo "status $status (0: pass, 1: fail, 2: invalid, 3: incomplete or no report)"
exit $status
