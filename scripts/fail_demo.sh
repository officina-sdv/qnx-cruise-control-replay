#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Show that the check can fail: build a component that ignores the lost speed signal, replay the
# fault into it on QNX, compare. The patch is always taken out again. Status 0 when the verdict is fail.
. "$(dirname "$0")/lib.sh"
work=out/qnx-build/work; defect=qnx/defects/no-cancel-on-speed-loss.patch
[ -d "$work" ] || { echo "run 'make build' first"; exit 2; }
name="speed-loss-defect-$(date -u +%H%M%S)"
unpatch() { patch -R -s -f --dry-run -d "$work" -p1 < "$defect" > /dev/null 2>&1 && patch -R -s -d "$work" -p1 < "$defect" && echo "the defect patch is out of the working copy again"; }
trap unpatch EXIT
head1 "The defect: the component ignores the loss of the speed signal"
grep -E '^[+-] ' "$defect" | head -12
patch -s -d "$work" -p1 < "$defect" || exit 2
head1 "Replay the fault into the broken component on QNX (it is built first)"
EXTRA_PATCH="$defect" qnx/qemu/replay_qnx.sh "$name" "$LOSS/input-recording.jsonl" "$name" || { echo "the replay did not end well; see out/replays/$name-steps.log"; exit 2; }
head1 "Compare with the Linux reference"
compare "$LOSS" "out/replays/$name-output-capture.jsonl" judged-cancel-required.json "out/result-$name.json"; status=$?
echo
if [ "$status" = 1 ]; then echo "${G}Verdict fail, as it must be:${N} the broken component never asks to leave cruise control."; exit 0
elif [ "$status" = 2 ]; then echo "${Y}No verdict this time.${N}"; busy_hint; exit 1
else echo "${R}Expected fail, got $(verdict_word $status).${N}"; exit 1; fi
