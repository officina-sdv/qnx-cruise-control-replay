#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Build a QNX x86_64 image with a trivial program, the cruise control, gatewayd and someipd,
# boot it in QEMU and run commands on the serial console. Run qnx/build.sh qnx-x86_64 first.
#   qemu.sh hello      the trivial program, then the cruise control alone: it offers its output service (default)
#   qemu.sh checksums  the SHA-256 of every program and file in the image, read inside the guest
#   qemu.sh stack      start the three programs and check that they still run after 20 s
#   qemu.sh hold       the same, and keep the guest up for HOLD_MIN minutes (replay_qnx.sh uses this)
# NET=user (default): QEMU user mode, the guest's passwordless SSH on 127.0.0.1:2222, no multicast.
# NET=tap: the TAP device made by tap_setup.sh; needed for SOME/IP service discovery.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
files="${QNX_FILES:-$HOME/Downloads}"
work="$root/out/qnx-build/work"
out="$root/out/qnx-build"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
[ -f "$work/MODULE.bazel" ] || { echo "run qnx/build.sh qnx-x86_64 first" >&2; exit 1; }
license="${QNX_LICENSE:-$HOME/.qnx/license/licenses}"
grep -q 'name = "rules_pkg"' "$work/MODULE.bazel" || echo 'bazel_dep(name = "rules_pkg", version = "1.2.0")' >> "$work/MODULE.bazel"
# mkifs reads the licence from a fixed path under /opt. This patch lets it take the path from
# the Bazel environment, set below with --action_env.
mkdir -p "$work/third_party/score_rules_imagefs"
cp "$here/score_rules_imagefs-license-env.patch" "$work/third_party/score_rules_imagefs/license-env.patch"
[ -f "$work/third_party/score_rules_imagefs/BUILD" ] || : > "$work/third_party/score_rules_imagefs/BUILD"
grep -q 'module_name = "score_rules_imagefs"' "$work/MODULE.bazel" || cat >> "$work/MODULE.bazel" <<'MOD'
single_version_override(
    module_name = "score_rules_imagefs",
    patch_strip = 1,
    patches = ["//third_party/score_rules_imagefs:license-env.patch"],
)
MOD
rm -rf "$work/hackathon_qemu"; mkdir -p "$work/hackathon_qemu"
cp "$here/BUILD.bazel" "$here/init_x86_64.build" "$here/hello.c" "$here/start_stack.sh" "$work/hackathon_qemu/"
# gatewayd and someipd need their own shared libraries and two more files in the image.
gw="$work/bazel-bin/external/score_someip_gateway+"
mkdir -p "$work/hackathon_qemu/lib"
cp -L "$gw/score/serializer/score_com_serializer.so" "$gw+_repo_rules3+vsomeip/vsomeip/lib/"libvsomeip3*.so.3 "$work/hackathon_qemu/lib/" \
  || { echo "run qnx/build.sh qnx-x86_64 first" >&2; exit 1; }
cp -L "$work/bazel-bin/tests/integration/cruise_control_someip_config.bin" "$work/hackathon_qemu/someip_config.bin"
cp "$work/deployment/xverse/docker_setup/vsomeip.json" "$work/hackathon_qemu/vsomeip.json.in"
chmod -R u+w "$work/hackathon_qemu"
cp "$work/score/cruise_control/config/logging.json" "$work/score/cruise_control/config/mw_com_config.json" "$work/hackathon_qemu/"
cd "$work"
bazelisk build --config=score-qnx-x86_64 --distdir="$files" --jobs="${JOBS:-8}" --curses=no \
  --action_env=QNX_SHARED_LICENSE_FILE="$license" \
  //hackathon_qemu:image //hackathon_qemu:hello
image="$work/bazel-bin/hackathon_qemu/officina_qnx_x86_64.ifs"
file -L bazel-bin/hackathon_qemu/hello
accel=(); [ -w /dev/kvm ] && accel=(-enable-kvm -cpu host)
# Network. user: QEMU user mode, SSH on 127.0.0.1:2222, no multicast (no SOME/IP discovery).
# tap: an existing TAP device (TAP, default tap-qnx) that root attached to the SOME/IP bridge.
case "${NET:-user}" in
  user) net=(-netdev user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22) ;;
  tap)  net=(-netdev "tap,id=net0,ifname=${TAP:-tap-qnx},script=no,downscript=no") ;;
  *) echo "NET must be user or tap" >&2; exit 2 ;;
esac
# pidin shows at most 18 characters of a name, so the cruise control is matched without its first letter.
alive='for p in gatewayd someipd ruise_control_main; do pidin -F "%N" | grep -q $p || { echo "NOT RUNNING: $p"; false; }; done; test ! -f /tmp/cc.exit'
logs='tail -n 25 /tmp/gatewayd.log; tail -n 40 /tmp/someipd.log; grep "^\[CRUI\]" /tmp/cc.log | tail -n 25; grep -v "^\[CRUI\]" /tmp/cc.log | tail -n 12; cat /tmp/cc.exit 2>/dev/null; pidin -F "%a %N" | grep -E "gatewayd|someipd|ruise_control"'
case "${1:-hello}" in
  hello) commands='uname -a
/opt/officina/hello
ls -l /opt/officina
cd /opt/officina/config && timeout -s INT 5 /opt/officina/cruise_control_main -service_instance_manifest mw_com_config.json > /tmp/cc.log 2>&1; grep "^\[CRUI\]" /tmp/cc.log
grep -q "CruiseControlOutput service offered" /tmp/cc.log' ;;
  # checksums: SHA-256 (with openssl; toybox has no sha256sum) of the three programs and their configuration, read inside the guest.
  checksums) commands='uname -a
cd /opt/officina && for f in cruise_control_main gatewayd someipd start_stack.sh config/* lib/*; do echo "GUEST-SHA256 $(openssl dgst -sha256 -r $f)"; done
test -x /opt/officina/cruise_control_main' ;;
  # stack: start the three programs, wait, and check that each is still running.
  stack) commands="/opt/officina/start_stack.sh ${GUEST_IP:-172.31.42.3}
sleep 20
$logs
$alive" ;;
  # hold: the same, then keep the guest up for HOLD_MIN minutes (a replay runs meanwhile), then show the logs.
  hold) commands="uname -a
cd /opt/officina && for f in cruise_control_main gatewayd someipd; do echo \"GUEST-SHA256 \$(openssl dgst -sha256 -r \$f)\"; done
/opt/officina/start_stack.sh ${GUEST_IP:-172.31.42.3}
sleep 15
$alive
echo GUEST-READY"
    for _ in $(seq "${HOLD_MIN:-2}"); do commands="$commands
sleep 60"; done
    commands="$commands
$logs
$alive" ;;
  *) echo "usage: qemu.sh [hello|checksums|stack|hold]" >&2; exit 2 ;;
esac
python3 -I "$here/console.py" "$out/qemu-x86_64-$stamp.log" -- \
  qemu-system-x86_64 "${accel[@]}" -smp 2 -m 1G -nographic -no-reboot \
  -kernel "$image" -serial stdio -monitor none \
  "${net[@]}" -device virtio-net-pci,netdev=net0 <<< "$commands"
status=$?
echo "log: $out/qemu-x86_64-$stamp.log"
exit $status
