#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Prepare what needs no root. Safe to run again: it only makes what is not there.
. "$(dirname "$0")/lib.sh"
set -e
head1 "Docker network xverse-someip (172.31.42.0/24)"
docker network inspect xverse-someip > /dev/null 2>&1 && echo "  there already" || docker network create --subnet 172.31.42.0/24 xverse-someip
head1 "Router image eclipse/zenoh:1.3.4"
docker image inspect eclipse/zenoh:1.3.4 > /dev/null 2>&1 && echo "  there already" || docker pull eclipse/zenoh:1.3.4
head1 "Bridge image ${BRIDGE_IMAGE:-zenoh-someip-bridge:latest} (first time: a few minutes)"
if docker image inspect "${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}" > /dev/null 2>&1; then echo "  there already"
else docker build -t "${BRIDGE_IMAGE:-zenoh-someip-bridge:latest}" -f bridge/Dockerfile bridge; fi
head1 "Python environment out/replays/venv"
if out/replays/venv/bin/python -c 'import zenoh' 2> /dev/null; then echo "  there already"
else python3 -m venv out/replays/venv && out/replays/venv/bin/pip install --quiet eclipse-zenoh==1.3.4 && echo "  made"; fi
echo
echo "Done. One step needs root, once after every reboot:"
echo "    sudo qnx/qemu/tap_setup.sh up"
echo "Then: make check"
