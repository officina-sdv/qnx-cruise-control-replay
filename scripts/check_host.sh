#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# What does this machine still need for the QNX run? Changes nothing. Status 0 when nothing is missing.
. "$(dirname "$0")/lib.sh"
missing=0
files="${QNX_FILES:-$HOME/Downloads}"
license="${QNX_LICENSE:-$HOME/.qnx/license/licenses}"
archive=installation_qnx_804_260520.tar.xz
sha=146312c0bf22aab66e8294a06403f2ec6cfeeb074d8fa11549faffd84b7fe778
have() { command -v "$1" > /dev/null 2>&1; }

head1 "1. Tools on this machine"
for tool in git python3 patch file openssl ip sha256sum; do
  have "$tool" && ok "$tool" || miss "$tool" "sudo apt install git python3 patch file openssl iproute2 coreutils"
done
python3 -B -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2> /dev/null && ok "Python 3.10 or later" || miss "Python 3.10 or later" "install a newer python3"
python3 -B -c 'import ensurepip' 2> /dev/null && ok "Python can make virtual environments" || miss "python3-venv" "sudo apt install python3-venv"
have qemu-system-x86_64 && ok "QEMU ($(qemu-system-x86_64 --version | head -1))" || miss "qemu-system-x86_64" "sudo apt install qemu-system-x86"
if [ -w /dev/kvm ]; then ok "KVM (/dev/kvm is writable)"; else note "KVM is not usable by you; the QNX guest will be slow and timing may fail" "sudo usermod -aG kvm \$USER, then log out and in"; fi
have bazelisk && ok "Bazelisk" || miss "bazelisk" "see docs/getting-started.md, step 1 (one download into ~/.local/bin)"
if have docker && docker info > /dev/null 2>&1; then ok "Docker, usable without sudo"
elif have docker; then miss "Docker is installed but you cannot use it" "sudo usermod -aG docker \$USER, then log out and in"
else miss "Docker" "install Docker Engine: docs.docker.com/engine/install/ubuntu"; fi

head1 "2. QNX (your own download and licence; neither is in this repository)"
if [ -f "$files/$archive" ]; then
  if echo "$sha  $files/$archive" | sha256sum --check --quiet 2> /dev/null; then ok "QNX SDP archive in $files, checksum as expected"
  else miss "$files/$archive has another checksum than the one this was built with" "download it again; see docs/getting-started.md, step 2"; fi
else miss "QNX SDP archive $archive in $files" "download it (docs/getting-started.md, step 2) and run: make check QNX_FILES=<its folder>"; fi
[ -s "$license" ] && ok "QNX licence file $license" || miss "QNX licence file $license" "activate your free licence in QNX Software Center (docs/getting-started.md, step 2)"

head1 "3. Prepared by 'make setup' (no root)"
if have docker && docker info > /dev/null 2>&1; then
  docker network inspect xverse-someip > /dev/null 2>&1 && ok "Docker network xverse-someip" || miss "Docker network xverse-someip" "make setup"
  docker image inspect "${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}" > /dev/null 2>&1 && ok "bridge image ${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}" || miss "bridge image ${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}" "make setup"
  docker image inspect eclipse/zenoh:1.3.4 > /dev/null 2>&1 && ok "router image eclipse/zenoh:1.3.4" || miss "router image eclipse/zenoh:1.3.4" "make setup"
fi
out/replays/venv/bin/python -c 'import zenoh' 2> /dev/null && ok "Python environment with eclipse-zenoh" || miss "Python environment out/replays/venv" "make setup"

head1 "4. The one root step"
ip link show "${TAP:-tap-qnx}" > /dev/null 2>&1 && ok "network device ${TAP:-tap-qnx} for the QNX guest" || miss "network device ${TAP:-tap-qnx}" "after 'make setup': sudo qnx/qemu/tap_setup.sh up   (read the script first; again after every reboot)"

head1 "5. Built by 'make build'"
ls out/qnx-build/manifest-qnx-x86_64-*.txt > /dev/null 2>&1 && ok "the component is built for QNX" || miss "the QNX build of the component" "make build"

head1 "6. Free right now"
if (exec 3<> /dev/tcp/127.0.0.1/7447) 2> /dev/null; then miss "port 7447 is in use" "stop what listens there; a replay starts its own router on it"; else ok "port 7447"; fi

echo
if [ "$missing" = 0 ]; then echo "${G}Nothing is missing.${N} Next: make replay"; else echo "${R}$missing thing(s) missing.${N} Do the first one, then run 'make check' again."; exit 1; fi
