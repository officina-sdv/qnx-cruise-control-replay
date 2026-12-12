#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Build the S-CORE cruise control and its gateway services.
# Usage: qnx/build.sh linux-x86_64|qnx-x86_64|qnx-aarch64
# QNX needs the SDP archive in QNX_FILES (default ~/Downloads) and the licence file that
# QNX Software Center writes on activation, in QNX_LICENSE (default ~/.qnx/license/licenses).
set -euo pipefail
target="${1:?target: linux-x86_64, qnx-x86_64 or qnx-aarch64}"
case "$target" in linux-x86_64|qnx-x86_64|qnx-aarch64) ;; *) echo "unknown target: $target" >&2; exit 2 ;; esac
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/.." && pwd)"
files="${QNX_FILES:-$HOME/Downloads}"
license="${QNX_LICENSE:-$HOME/.qnx/license/licenses}"
source="$root/component"
work="$root/out/qnx-build/work"
archive=installation_qnx_804_260520.tar.xz
sha=146312c0bf22aab66e8294a06403f2ec6cfeeb074d8fa11549faffd84b7fe778

if [[ "$target" == qnx-* ]]; then
  [ -f "$files/$archive" ] || { echo "missing $files/$archive (see docs/getting-started.md)" >&2; exit 1; }
  echo "$sha  $files/$archive" | sha256sum --check --quiet
  [ -s "$license" ] || { echo "missing QNX licence file $license: activate the licence in QNX Software Center (see docs/getting-started.md)" >&2; exit 1; }
fi
rm -rf "$work"; mkdir -p "$work"
# The source is a Git checkout of the component, or a plain copy of it with its commit in SOURCE_REVISION.
if [ -e "$source/.git" ]; then
  revision="$(git -C "$source" rev-parse HEAD)"; git -C "$source" archive HEAD | tar x -C "$work"
else
  revision="$(cat "$source/SOURCE_REVISION")"; cp -a "$source/." "$work/"; rm -f "$work/SOURCE_REVISION"
fi
patch -s -d "$work" -p1 < "$here/cruise-control-build.patch"
# The toolchain reads the licence from a fixed path under /opt by default. Point it to the
# user's activated licence instead. The path is per machine, so it is set here, not in the patch.
sed -i "/^qcc.toolchain(/a\    license_path = \"$license\"," "$work/MODULE.bazel"
cd "$work"
bazelisk build --config="score-$target" --distdir="$files" --jobs="${JOBS:-8}" --curses=no \
  //score/cruise_control:cruise_control_main //tests/integration/gatewayd //tests/integration/someipd
if [ "$target" = linux-x86_64 ]; then
  bazelisk test --config=score-linux-x86_64 --jobs="${JOBS:-8}" --curses=no //score/cruise_control:cruise_control_unit_tests
fi
# What was built: source commit, patch, SDP archive, one checksum per program. replay_qnx.sh reads the first line.
if [[ "$target" == qnx-* ]]; then
  manifest="$(dirname "$work")/manifest-$target-$(date -u +%Y%m%d).txt"
  { echo "source cc_s-core $revision"
    echo "patch $(sha256sum "$here/cruise-control-build.patch" | cut -d' ' -f1)"
    echo "sdp $archive $sha"
    sha256sum -b bazel-bin/score/cruise_control/cruise_control_main \
      "bazel-bin/external/score_someip_gateway+/score/gatewayd/gatewayd" \
      "bazel-bin/external/score_someip_gateway+/score/someipd/someipd"
  } > "$manifest"
  echo "manifest: $manifest"
fi
