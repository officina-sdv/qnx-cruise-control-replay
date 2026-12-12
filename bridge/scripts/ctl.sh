#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

# This script is a wrapper for docker compose to ease
# bringing containers up, down, etc.
#
# See also https://docs.docker.com/compose/

set -euo pipefail

# Check if the script is being sourced.
if ( return 0 2>/dev/null ); then
    echo -e "\033[1;33mThis script is not meant to be sourced.\033[0m"
    exit 1
fi

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
DOCKERFILE_PATH="$REPO_ROOT/docker/Dockerfile"

IMAGE_NAME="${IMAGE:-zenoh-someip-bridge}"
CONTAINER_NAME="${CONTAINER:-bridge-e2e}"

# X-Verse SOME/IP network: every SOME/IP ECU (this bridge, S-CORE, the Adaptive
# AUTOSAR ECU) has its own address and its own vsomeip routing manager; they
# find each other with SOME/IP-SD (multicast 224.0.0.1:30490) on this Docker
# network instead of sharing the host /tmp. The bridge's address must match
# "unicast" in config/vsomeip.gateway.json.
SOMEIP_NETWORK="${SOMEIP_NETWORK:-xverse-someip}"
SOMEIP_SUBNET="${SOMEIP_SUBNET:-172.31.42.0/24}"
SOMEIP_GATEWAY="${SOMEIP_GATEWAY:-172.31.42.1}"
BRIDGE_IP="${BRIDGE_IP:-172.31.42.2}"
SD_MULTICAST="${SD_MULTICAST:-224.0.0.1}"
# The Zenoh router runs on the host network; the network's host end reaches it.
ZENOH_CONNECT="${ZENOH_CONNECT:-tcp/${SOMEIP_GATEWAY}:7447}"

COMMAND="${1:-}"

usage() {
  cat <<EOF
Usage: $0 <command>
Wrapper for docker to simplify managing Zenoh bridge container.

Commands:
  up      Build or update docker image. Create and start container.
  stop    Stop running container without removing them.
  start   Resumes container previously stopped by the stop command. Builds docker image if it doesn't exist.
  down    Stops and removes running container created with the up command. Doesn't delete image.
  help    Show this help message.

Examples:
  $0 up
  $0 stop
  $0 start
  $0 down
  $0 help
EOF
  exit 0
}

# Helper function that returns 1 if expected image exists
image_exists() {
    if docker image inspect "$IMAGE_NAME" > /dev/null 2>&1; then
        return 0
    else
        return 1
    fi
}

# Helper function that returns 1 if expected container exists
container_exists() {
    if docker inspect "$CONTAINER_NAME" > /dev/null 2>&1; then
        return 0
    else
        return 1
    fi
}

# Helper function that returns 1 if expected container is running
container_is_running() {
    if $(docker inspect -f '{{.State.Status}}' "$CONTAINER_NAME" | grep -q "running"); then
        return 0
    else
        return 1
    fi
}

log() { echo "[e2e] $*"; }

# Create the SOME/IP network when it does not exist yet (any ECU may start first).
ensure_network() {
    if docker network inspect "$SOMEIP_NETWORK" > /dev/null 2>&1; then
        local subnet
        subnet="$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}}{{end}}' "$SOMEIP_NETWORK")"
        if [[ "$subnet" != "$SOMEIP_SUBNET" ]]; then
            echo "Network $SOMEIP_NETWORK exists with subnet $subnet, expected $SOMEIP_SUBNET." >&2
            exit 1
        fi
        return 0
    fi
    log "creating Docker network $SOMEIP_NETWORK ($SOMEIP_SUBNET)"
    docker network create --driver bridge \
        --subnet "$SOMEIP_SUBNET" --gateway "$SOMEIP_GATEWAY" \
        --opt com.docker.network.bridge.name=xverse-someip \
        "$SOMEIP_NETWORK" > /dev/null
}

# A container created by an older version of this script (host network, shared
# /tmp) must be recreated, not restarted.
container_is_current() {
    [[ "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$CONTAINER_NAME" 2>/dev/null)" == "$SOMEIP_NETWORK" ]]
}

# Images built before iproute2 was added cannot set the SD route.
image_is_current() {
    docker run --rm --entrypoint sh "$IMAGE_NAME" -c 'command -v ip' > /dev/null 2>&1
}

run_container() {
    ensure_network
    log "starting bridge container ($IMAGE_NAME) at $BRIDGE_IP on $SOMEIP_NETWORK ..."
    # The full project folder is mounted at /opt/bridge, anchored at REPO_ROOT so
    # ctl.sh works from any cwd. The mount keeps config edits live: the gateway
    # reads ../config/{mapping,vsomeip.gateway}.json relative to its binary, so a
    # restart (down/up, no image rebuild) picks them up. Because the mount shadows
    # the image-built /opt/bridge, the command builds the gateway in-container when
    # the binary is missing or stale (any src/* file or CMakeLists.txt newer); the
    # binary persists in the mounted host build/ dir. The config dir is stacked
    # read-only on top. The restart policy restarts a crashed gateway.
    #
    # SOME/IP: own vsomeip routing manager ("routing": "gateway") on BRIDGE_IP;
    # no host /tmp is shared. vsomeip starts service discovery only when a route
    # with an explicit destination covers the SD multicast group through the
    # unicast interface (the default route does not count), so the command adds
    # one inside the container's own network namespace (NET_ADMIN is scoped to it).
    docker run -d --name "$CONTAINER_NAME" \
        --network "$SOMEIP_NETWORK" --ip "$BRIDGE_IP" \
        --cap-add NET_ADMIN \
        -e ZENOH_MODE=client \
        -e ZENOH_CONNECT="$ZENOH_CONNECT" \
        -e SD_MULTICAST="$SD_MULTICAST" \
        --restart unless-stopped \
        -v "$REPO_ROOT:/opt/bridge" \
        -v "$REPO_ROOT/config:/opt/bridge/config:ro" \
        "$IMAGE_NAME" \
        bash -c 'echo $ZENOH_CONNECT && \
            ip route replace "$SD_MULTICAST/32" dev eth0 && \
            if [ ! -x /opt/bridge/build/gateway ] || \
               find /opt/bridge/src /opt/bridge/CMakeLists.txt -type f \
                    -newer /opt/bridge/build/gateway 2>/dev/null | grep -q .; then \
                cd /opt/bridge && cmake -S . -B build -DCMAKE_BUILD_TYPE=RelWithDebInfo \
                    && cmake --build build -j"$(nproc)"; \
            fi && cd /opt/bridge/build && ./gateway'
    log "bridge container started"

    log "bridge log (first 15s) ..."
    docker logs "$CONTAINER_NAME" 2>&1 | head -40


    echo
    log "done. Inspect:"
    log "  bridge:   docker logs $CONTAINER_NAME"
    log "start:      docker start $CONTAINER_NAME"
    log "stop:       docker stop $CONTAINER_NAME"
    log "remove:     docker rm -f $CONTAINER_NAME"
}

start_container() {
    if container_exists && ! container_is_current; then
        log "recreating $CONTAINER_NAME on $SOMEIP_NETWORK (it was created for the host network)"
        docker rm -f "$CONTAINER_NAME" > /dev/null
    fi
    if ! $(container_exists); then
        run_container
    elif ! $(container_is_running); then
        docker start $CONTAINER_NAME
    fi
}

stop_container() {
    if container_is_running; then
        docker stop $CONTAINER_NAME
    fi
}

remove_container() {
    if container_exists; then
        stop_container
        docker rm -f $CONTAINER_NAME
    fi
}

# Process user command
case "${COMMAND}" in
    up)
        # first, stop and remove container.
        remove_container

        # build or update docker image, will overwrite previous same-name images.
        docker build -t "$IMAGE_NAME" -f "$DOCKERFILE_PATH" "$REPO_ROOT"

        # clean dangling images if any were overwritten.
        docker image prune -f

        start_container
        ;;

    start)
        # if image doesn't exist (or predates iproute2), build it
        if ! $(image_exists) || ! image_is_current; then
            docker build -t "$IMAGE_NAME" -f "$DOCKERFILE_PATH" "$REPO_ROOT"
        fi

        start_container
        ;;

    stop)
        stop_container
        ;;

    down)
        remove_container
        ;;

    help|--help|-h|*)
        usage
        ;;
esac

echo "Done"
