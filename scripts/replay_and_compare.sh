#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Replay the two judged recordings into QNX in QEMU and compare each with the Linux reference.
# Status 0 when both verdicts are pass.
. "$(dirname "$0")/lib.sh"
stamp="${STAMP:-$(date -u +%H%M%S)}"; bad=0; lines=()   # STAMP: a fixed suffix for the names of this run
run() {  # name, recording folder, criteria file
  local name="$1-$stamp" capture result status
  head1 "Replay: $1 (about three minutes; the first one after a build takes longer)"
  qnx/qemu/replay_qnx.sh "$name" "$2/input-recording.jsonl" "$name" || { lines+=("$1: the replay did not end well; see out/replays/$name-steps.log"); bad=1; return; }
  capture="out/replays/$name-output-capture.jsonl"; result="out/result-$name.json"
  head1 "Compare: $1 on QNX against the Linux reference"
  compare "$2" "$capture" "$3" "$result"; status=$?
  [ "$status" = 0 ] || bad=1
  [ "$status" = 2 ] && busy_hint
  lines+=("$1: $(verdict_word $status)   capture $capture   result $result")
}
run engage-only "$ENGAGE" judged.json
run speed-loss "$LOSS" judged-cancel-required.json
head1 "Summary (expected: pass, pass)"
printf '  %s\n' "${lines[@]}"
[ "$bad" = 0 ] && echo && echo "${G}Both runs pass.${N} See a page: python3 view/make_view.py out/page.html --recording … (docs/getting-started.md, step 6)"
exit $bad
