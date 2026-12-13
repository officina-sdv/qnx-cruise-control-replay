#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# What the lab machine does for the board stage of one triggered run: build the component for QNX 8.0
# on aarch64, replay the two drives into it on the Raspberry Pi 5, compare with the Linux reference,
# write the pages and a summary into out/ci-board/.
# When the board cannot be used, the stage says "did not run" with the reason, keeps no target folder
# and ends with status 0: the report of the run then shows the board as "did not run" and the run as
# incomplete. Status 1: a replay or a verdict was not a pass. Status 2: the build or the staging failed.
# The ssh name of the board (user@host) is a setting of the lab machine, not of this repository: the variable
# BOARD, or the first line of ~/.config/qnx-replay/board. Without it the stage says "did not run".
# Everything printed goes through a filter that takes personal folders, the addresses of the local network
# and the names of network interfaces out of every line: the log is public.
. "$(dirname "$0")/lib.sh"
ci=out/ci-board; rm -rf "$ci"; mkdir -p "$ci/pages"
clean() { sed -u -E 's#/home/[A-Za-z0-9_.-]+#~#g; s#_bazel_[A-Za-z0-9_.-]+#_bazel_USER#g; s#(^|[^0-9.])(10|192\.168|172\.(1[6-9]|2[0-9]|3[01])|169\.254)(\.[0-9]{1,3}){2,3}\b#\1LOCAL-ADDRESS#g; s#\b(wlp[0-9a-z]+|wlan[0-9]+|wlx[0-9a-f]+|enp[0-9a-z]+|enx[0-9a-f]+|eno[0-9]+|ens[0-9]+|eth[0-9]+)\b#INTERFACE#g'; }
summary="${GITHUB_STEP_SUMMARY:-$ci/summary.md}"
stamp="ci${GITHUB_RUN_ID:-$(date -u +%H%M%S)}a${GITHUB_RUN_ATTEMPT:-1}"
work=out/qnx-build/work; stage=out/board-stage
BOARD="${BOARD:-$(head -n 1 "$HOME/.config/qnx-replay/board" 2> /dev/null)}"; export BOARD
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=5 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 "$BOARD")

did_not_run() {  # reason: said in the log and in the summary; no target folder is kept
  head1 "The board stage did not run"
  echo "  $1"
  echo "$1" > "$ci/did-not-run.txt"
  printf '## QNX 8.0 on the Raspberry Pi 5: did not run\n\n%s\n' "$1" >> "$summary"
  [ -n "${GITHUB_ACTIONS:-}" ] && echo "::warning title=The Raspberry Pi 5 did not run::$1"
  exit 0
}
run() {  # title, log file, command...: prints the last lines, keeps the whole log; returns the command's status
  local title="$1" log="$ci/$2" status; shift 2
  head1 "$title"
  "$@" > "$log.raw" 2>&1; status=$?
  clean < "$log.raw" > "$log"; rm -f "$log.raw"
  tail -n "${TAIL:-12}" "$log"
  return $status
}

head1 "1. Can the board be used?"
[ -n "${DEFECT:-}" ] && did_not_run "A run with the component broken on purpose is judged in QEMU only."
[ -n "$BOARD" ] || did_not_run "The lab machine does not know a board (no BOARD and no ~/.config/qnx-replay/board)."
system=$("${SSH[@]}" uname -a 2> /dev/null) || did_not_run "The board does not answer (no ssh login without a password within 5 seconds)."
case "$system" in QNX\ *aarch64*) ;; *) did_not_run "What answers is not QNX on aarch64." ;; esac
system=$(echo "$system" | awk '{$2 = ""; print}' | tr -s ' ')   # without the board's host name
echo "  the board answers: $system"
# The board's interface: BOARD_IF, or the one of the board's default route (cable: cgem0; Wi-Fi: bcm0).
board_if=${BOARD_IF:-$("${SSH[@]}" "route -n get default 2> /dev/null | awk '\$1 == \"interface:\" {print \$2}'" 2> /dev/null)}
[[ "$board_if" =~ ^[a-z0-9_]+$ ]] || did_not_run "The board has no default route; set BOARD_IF on the lab machine to the board's network interface."
address=$("${SSH[@]}" "ifconfig $board_if | sed -n 's/^[[:space:]]*inet \([0-9.]*\) .*/\1/p' | head -1" 2> /dev/null)
interface=$(ip -4 route get "${address:-0.0.0.0}" 2> /dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p')
ip -4 route show root 224.0.0.0/4 | grep -q "dev ${interface:-none}\b" ||
  did_not_run "The lab machine has no multicast route on its interface to the board; with root: ip route replace 224.0.0.1/32 dev <that interface>"
echo "  the lab machine has the multicast route on its interface to the board"

run "Prepare (images, Python environment)" setup.log scripts/setup.sh || { echo "setup failed"; exit 2; }
TAIL=4 run "2. Build the component for QNX 8.0 on aarch64" build.log qnx/build.sh qnx-aarch64 || { echo "the build failed; see build.log in the artifact"; exit 2; }
cp out/qnx-build/manifest-qnx-aarch64-*.txt "$ci/build-manifest.txt" 2> /dev/null
run "3. The files for the board" stage.log qnx/rpi5/stage.sh "$work" "$stage" || { echo "the staging folder could not be made"; exit 2; }

if [ -n "${DRIVE_DIR:-}" ]; then
  head1 "The drive of this run"
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("source: %s" % d["source"])' "$DRIVE_DIR/drive.json" || { echo "no drive.json in the drive folder"; exit 2; }
fi
head1 "4. Replay into QNX 8.0 on the Raspberry Pi 5 and compare with the Linux reference"
bad=0
verdict() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$1" 2> /dev/null || echo "no result"; }
{
  echo "## QNX 8.0 on the Raspberry Pi 5 against the Linux reference"
  echo; echo "| Recorded drive | Verdict | Outputs captured on QNX |"; echo "|---|---|---|"
} >> "$summary"
for row in "engage-only|$ENGAGE|judged.json|Cruise control engaged" "speed-loss|$LOSS|judged-cancel-required.json|Speed signal lost while engaged"; do
  IFS='|' read -r short folder criteria title <<< "$row"
  name="$short-$stamp"; capture="out/replays-pi/$name-output-capture.jsonl"; result="out/result-pi-$name.json"
  head1 "Replay: $short (about one minute)"
  STAGE="$stage" qnx/rpi5/replay_pi.sh "$name" "$folder/input-recording.jsonl" "$name" > "$ci/$name-replay.log.raw" 2>&1; replayed=$?
  clean < "$ci/$name-replay.log.raw" | grep -E "FAILED|adapter:|outputs captured|board:" ; rm -f "$ci/$name-replay.log.raw"
  [ -e "out/replays-pi/$name-steps.log" ] && clean < "out/replays-pi/$name-steps.log" > "$ci/$name-steps.log"
  counts=$(grep -h "outputs captured" "$ci/$name-steps.log" 2> /dev/null | sed 's/.*outputs captured: //' | tail -1)
  if [ "$replayed" = 0 ] && [ -e "$capture" ]; then
    cp "$capture" "$ci/"
    head1 "Compare: $short on the board against the Linux reference"
    compare "$folder" "$capture" "$criteria" "$result"; status=$?
    [ "$status" = 0 ] || bad=1
    [ "$status" = 2 ] && busy_hint
    [ -e "$result" ] && cp "$result" "$ci/result-$name.json"
    python3 view/make_view.py "$ci/pages/$name.html" --recording "$folder/input-recording.jsonl" \
      --reference "$folder/linux-reference.output-capture.jsonl" --candidate "$capture" --result "$result" > /dev/null 2>&1
    echo "| $title | **$(verdict "$result")** | ${counts:-none} |" >> "$summary"
  else
    bad=1; echo "  the replay did not end well; see $name-steps.log in the artifact"
    echo "| $title | no result | ${counts:-none} |" >> "$summary"
  fi
done
{
  echo; echo "Target: $system"
  echo; echo "Component source: \`$(head -1 "$ci/build-manifest.txt" 2> /dev/null | awk '{print $3}')\`. The captures, the results and a page for each run are in the artifact of this run."
} >> "$summary"
# Which target this folder is of, for the report of the run.
SYSTEM="$system" python3 -c 'import json,os,sys; json.dump({"target": "rpi5", "system": os.environ["SYSTEM"]}, open(sys.argv[1] + "/target.json", "w"), indent=1)' "$ci"
[ "$summary" = "$ci/summary.md" ] && cat "$summary"
echo; echo "status $bad (0: both runs pass)"
exit $bad
