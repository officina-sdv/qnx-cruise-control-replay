#!/usr/bin/env bash
case "${1:-}" in -h|--help) sed -n '3,${/^#/!q;/SPDX-License/d;s/^# \{0,1\}//;p}' "$0"; exit 0 ;; esac   # the usage is the comment below
# SPDX-License-Identifier: Apache-2.0
# Root step: give QEMU a network device on the SOME/IP network,
# so that service discovery (multicast) reaches the QNX guest.
#   sudo qnx/qemu/tap_setup.sh up      create tap-qnx and attach it to the Docker network
#   sudo qnx/qemu/tap_setup.sh down    remove it
# Before "up", as your own user: docker network create --subnet 172.31.42.0/24 xverse-someip
set -euo pipefail
network="${SOMEIP_NETWORK:-xverse-someip}"
tap="${TAP:-tap-qnx}"
owner="${SUDO_USER:?run this with sudo from your own user}"
case "${1:-}" in
  up)
    id="$(docker network inspect -f '{{.Id}}' "$network")" || { echo "create the Docker network $network first" >&2; exit 1; }
    bridge="br-${id:0:12}"
    ip link show "$bridge" > /dev/null
    ip link show "$tap" > /dev/null 2>&1 || ip tuntap add dev "$tap" mode tap user "$owner"
    ip link set "$tap" master "$bridge"
    ip link set "$tap" up
    echo "$tap is attached to $bridge ($network) and owned by $owner"
    ip -br link show "$tap"
    ;;
  down)
    ip link del "$tap"
    echo "$tap removed"
    ;;
  *) echo "usage: sudo $0 up|down" >&2; exit 2 ;;
esac
