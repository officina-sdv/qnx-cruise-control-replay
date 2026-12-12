#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Show the serial console of the QNX guest of the next replay, live. Start it BEFORE replay_qnx.sh,
# in a second terminal, from the root of the clone. Ctrl-C ends it.
set -uo pipefail
dir=out/qnx-build
touch "$dir/.watch-marker"
echo "waiting for the QNX guest to boot ..."
until log=$(find "$dir" -maxdepth 1 -name 'qemu-x86_64-*.log' -newer "$dir/.watch-marker" | head -1) && [[ -n "$log" ]]; do sleep 0.3; done
clear
tail -n +1 -f "$log" | tr -d '\r' | grep --line-buffered -v -e '^$' -e 'CRUI log info verbose' | cut -c1-150
