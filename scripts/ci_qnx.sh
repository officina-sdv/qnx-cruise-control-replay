#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# What the lab machine does for one triggered run: build for QNX 8.0, replay the two judged recordings
# into QNX in QEMU, compare, write the pages and a summary. With DEFECT=1 the component is broken on
# purpose first, and the run must then end with a status other than 0.
# Everything printed goes through a filter that takes the user's name out of paths: the log is public.
. "$(dirname "$0")/lib.sh"
ci=out/ci; rm -rf "$ci"; mkdir -p "$ci/pages"
clean() { sed -u -E 's#/home/[A-Za-z0-9_.-]+#~#g; s#_bazel_[A-Za-z0-9_.-]+#_bazel_USER#g'; }
summary="${GITHUB_STEP_SUMMARY:-$ci/summary.md}"
stamp="ci${GITHUB_RUN_ID:-$(date -u +%H%M%S)}a${GITHUB_RUN_ATTEMPT:-1}"
work=out/qnx-build/work; defect=qnx/defects/no-cancel-on-speed-loss.patch

run() {  # title, log file, command...: prints the last lines, keeps the whole log; returns the command's status
  local title="$1" log="$ci/$2" status; shift 2
  head1 "$title"
  "$@" > "$log.raw" 2>&1; status=$?
  clean < "$log.raw" > "$log"; rm -f "$log.raw"
  tail -n "${TAIL:-12}" "$log"
  return $status
}

run "1. What the lab machine has" check.log scripts/check_host.sh || true
run "2. Prepare (network, images, Python environment)" setup.log scripts/setup.sh || { echo "setup failed"; exit 2; }
TAIL=4 run "3. Build the component for QNX 8.0" build.log qnx/build.sh qnx-x86_64 || { echo "the build failed; see build.log in the artifact"; exit 2; }
cp out/qnx-build/manifest-qnx-x86_64-*.txt "$ci/build-manifest.txt" 2> /dev/null

if [ -n "${DEFECT:-}" ]; then
  head1 "The component is broken on purpose for this run"
  grep -E '^[+-] ' "$defect" | head -8
  patch -s -d "$work" -p1 < "$defect" || exit 2
  trap 'patch -R -s -d "$work" -p1 < "$defect" 2> /dev/null' EXIT
  export EXTRA_PATCH="$defect"
fi

if [ -n "${DRIVE_DIR:-}" ]; then
  head1 "The drive of this run"
  python3 -B -c 'import json,sys; d=json.load(open(sys.argv[1])); print("source: %s" % d["source"])' "$DRIVE_DIR/drive.json" || { echo "no drive.json in the drive folder"; exit 2; }
fi
head1 "4. Replay into QNX 8.0 in QEMU and compare with the Linux reference"
STAMP="$stamp" scripts/replay_and_compare.sh > "$ci/replay.log.raw" 2>&1; status=$?
clean < "$ci/replay.log.raw" > "$ci/replay.log"; rm -f "$ci/replay.log.raw"
grep -E "outputs captured|^pass|^fail|^invalid|^no result|met  |not met|Summary|engage-only:|speed-loss:|did not end" "$ci/replay.log"

# What is kept: captures, results, step logs without private paths, one page for each run.
verdict() { python3 -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$1" 2> /dev/null || echo "no result"; }
{
  echo "## QNX 8.0 in QEMU against the Linux reference"
  [ -n "${DEFECT:-}" ] && echo && echo "**The component was broken on purpose for this run** (\`$defect\`). A red run is the expected outcome."
  echo; echo "| Recorded drive | Verdict | Outputs captured on QNX |"; echo "|---|---|---|"
} >> "$summary"
for pair in "engage-only:$ENGAGE:Cruise control engaged" "speed-loss:$LOSS:Speed signal lost while engaged"; do
  name="${pair%%:*}-$stamp"; rest="${pair#*:}"; folder="${rest%%:*}"; title="${rest#*:}"
  capture="out/replays/$name-output-capture.jsonl"; result="out/result-$name.json"
  [ -e "$capture" ] && cp "$capture" "$ci/"
  [ -e "$result" ] && cp "$result" "$ci/"
  [ -e "out/replays/$name-steps.log" ] && clean < "out/replays/$name-steps.log" > "$ci/$name-steps.log"
  counts=$(grep -h "outputs captured" "$ci/$name-steps.log" 2> /dev/null | sed 's/.*outputs captured: //' | tail -1)
  if [ -e "$capture" ] && [ -e "$result" ]; then
    python3 -B view/make_view.py "$ci/pages/$name.html" --recording "$folder/input-recording.jsonl" \
      --reference "$folder/linux-reference.output-capture.jsonl" --candidate "$capture" --result "$result" > /dev/null 2>&1
    echo "| $title | **$(verdict "$result")** | ${counts:-none} |" >> "$summary"
  else
    echo "| $title | no result | ${counts:-none} |" >> "$summary"
  fi
done
{
  echo; echo "Target: $(grep -h -m1 'guest: QNX' "$ci"/*-steps.log 2> /dev/null | sed 's/.*guest: //' | head -1)"
  echo; echo "Component source: \`$(head -1 "$ci/build-manifest.txt" 2> /dev/null | awk '{print $3}')\`. The captures, the results and a page for each run are in the artifact of this run."
} >> "$summary"
# Which target this folder is of, for the report of the run.
python3 -B - "$ci" <<'TARGET'
import glob, json, sys
ci = sys.argv[1]; system = ""
for log in sorted(glob.glob(ci + "/*-steps.log")):
    for line in open(log, encoding="utf-8", errors="replace"):
        if " guest: QNX" in line:
            system = line.split(" guest: ", 1)[1].strip(); break
    if system: break
json.dump({"target": "qemu", "system": system}, open(ci + "/target.json", "w"), indent=1)
TARGET
[ "$summary" = "$ci/summary.md" ] && cat "$summary"
echo; echo "status $status (0: both runs pass)"
exit $status
