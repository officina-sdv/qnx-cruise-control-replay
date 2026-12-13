#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Stage 2 of a triggered run, "The drive": where the drive comes from. It writes the folder that the QNX stages replay:
#   <out>/engage-only/{input-recording.jsonl,linux-reference.output-capture.jsonl,MANIFEST.json}
#   <out>/speed-loss/…            <out>/drive.json   ("source": "live" or "recorded")
#
# LIVE: on a machine that has the simulation, SIM_LAB_DRIVE names the command that makes two live drives
# and their Linux references (it is called with <out>). That command and the simulation are NOT in this
# repository: they belong to the simulation project. The stage then says "live".
# RECORDED: without SIM_LAB_DRIVE, the recordings committed in recordings/ are copied, and the stage says
# "recorded". Nothing is simulated then.
# Status 0 when the folder is complete and every file in it is valid.
. "$(dirname "$0")/lib.sh"
out="${1:?the folder to write}"
clean() { sed -u -E 's#/home/[A-Za-z0-9_.-]+#~#g'; }
if [ -n "${SIM_LAB_DRIVE:-}" ]; then
  [ -x "$SIM_LAB_DRIVE" ] || { echo "SIM_LAB_DRIVE is set but is not a command that can be run"; exit 2; }
  head1 "Live drives in the simulation (this takes about ten minutes)"
  "$SIM_LAB_DRIVE" "$out" 2>&1 | clean; status=${PIPESTATUS[0]}
elif [ -n "${REQUIRE_LIVE:-}" ]; then
  echo "FAILED: a live drive was asked for, and this machine has no command for it (SIM_LAB_DRIVE is not set)."
  echo "        The runner with the label sim-lab must be started with that variable; see docs/from-a-push-to-a-check.md."
  exit 2
else
  head1 "No simulation on this machine: the committed recordings are used"
  rm -rf "$out"; mkdir -p "$out/engage-only" "$out/speed-loss"
  for pair in "engage-only:$ENGAGE" "speed-loss:$LOSS"; do
    name="${pair%%:*}"; from="${pair#*:}"
    cp "$from/input-recording.jsonl" "$from/linux-reference.output-capture.jsonl" "$out/$name/"
    (cd "$out/$name" && python3 "$root/tools/manifest.py" make MANIFEST.json input-recording.jsonl linux-reference.output-capture.jsonl > /dev/null)
  done
  printf '{\n "source": "recorded",\n "started_utc": null,\n "simulator": "none in this run",\n "machine": "none",\n "complete": true\n}\n' > "$out/drive.json"
  status=0
fi
head1 "The drive folder"
for name in engage-only speed-loss; do
  python3 -B interfaces/public/tools/validate.py "$out/$name/input-recording.jsonl" "$out/$name/linux-reference.output-capture.jsonl" | clean || status=1
  python3 -B tools/manifest.py check "$out/$name/MANIFEST.json" > /dev/null || { echo "the manifest of $name does not check"; status=1; }
done
python3 -B -c 'import json,sys; d=json.load(open(sys.argv[1])); print("source: %s" % d["source"])' "$out/drive.json" || status=1
exit $status
