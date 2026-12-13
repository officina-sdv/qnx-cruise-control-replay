#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Make the staging folder that replay_pi.sh copies to the Raspberry Pi 5, from an aarch64 build.
# Usage: qnx/rpi5/stage.sh <work folder of "qnx/build.sh qnx-aarch64"> <staging folder>
# EXTRA_PATCH (optional): a second patch that the work folder holds, such as a deliberate defect. It is
# written into the staging folder's manifest, and replay_pi.sh names it in the capture; staging stops
# when the work folder does not hold exactly it.
# The staging folder is made anew. It holds programs built for QNX and two programs of the QNX SDP
# (devb-ram, mkqnx6fs: the RAM disk of start_stack_pi.sh): never commit it and never publish it.
set -euo pipefail
work="$(cd "${1:?the work folder of the aarch64 build}" && pwd)"; stage="${2:?the staging folder}"
here="$(cd "$(dirname "$0")" && pwd)"
manifest="$(ls -t "$(dirname "$work")"/manifest-qnx-aarch64-*.txt 2> /dev/null | head -1)"
[ -n "$manifest" ] || { echo "no manifest of an aarch64 build beside $work (run qnx/build.sh qnx-aarch64)" >&2; exit 1; }
gw="$work/bazel-bin/external/score_someip_gateway+"
extra="${EXTRA_PATCH:-}"
if [ -n "$extra" ]; then
  patch -R -s -f --dry-run -d "$work" -p1 < "$extra" > /dev/null 2>&1 || { echo "the work folder does not hold $extra" >&2; exit 1; }
fi
rm -rf "$stage"; o="$stage/officina"; mkdir -p "$o/lib" "$o/config" "$o/bin"
cp -L "$work/bazel-bin/score/cruise_control/cruise_control_main" "$gw/score/gatewayd/gatewayd" "$gw/score/someipd/someipd" "$o/"
cp -L "$gw/score/serializer/score_com_serializer.so" "$gw+_repo_rules3+vsomeip/vsomeip/lib/"libvsomeip3*.so.3 "$o/lib/"
cp -L "$work/bazel-bin/tests/integration/cruise_control_someip_config.bin" "$o/config/someip_config.bin"
# The SOME/IP configuration of the component's own deployment folder (one folder under deployment/).
cp "$work"/deployment/*/docker_setup/vsomeip.json "$o/config/vsomeip.json.in"
cp "$work/score/cruise_control/config/logging.json" "$work/score/cruise_control/config/mw_com_config.json" "$o/config/"
cp "$here/start_stack_pi.sh" "$o/"
base="$(cd "$work" && bazelisk info output_base 2> /dev/null)"
for tool in devb-ram mkqnx6fs; do
  found="$(find "$base/external" -path "*/target/qnx/aarch64le/sbin/$tool" -type f 2> /dev/null | head -1)"
  [ -n "$found" ] || { echo "$tool for aarch64 is not in the SDP that the build unpacked" >&2; exit 1; }
  cp "$found" "$o/bin/"
done
chmod -R u+w "$stage"; chmod 755 "$o/cruise_control_main" "$o/gatewayd" "$o/someipd" "$o/start_stack_pi.sh" "$o"/bin/*
# The manifest of the staging folder: what the build wrote about its source, and the checksums of the
# three programs as they are staged (after a second patch they are not the ones build.sh wrote).
{ grep -E '^(source|patch|sdp) ' "$manifest"
  [ -z "$extra" ] || echo "extra-patch $(sha256sum "$extra" | cut -d' ' -f1) $(basename "$extra")"
  ( cd "$o" && sha256sum -b cruise_control_main gatewayd someipd )
} > "$stage/$(basename "$manifest")"
( cd "$o" && find . -type f | LC_ALL=C sort | xargs sha256sum > ../SHA256SUMS )
echo "staging folder: $(wc -l < "$stage/SHA256SUMS") files"
