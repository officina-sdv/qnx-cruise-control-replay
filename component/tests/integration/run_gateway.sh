#!/bin/bash

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
CONFIG_BIN="${SCORE_GATEWAY_CONFIG:-$SCRIPT_DIR/gatewayd_config.bin}"
GATEWAYD_BIN="${SCORE_GATEWAYD_BIN:-$SCRIPT_DIR/gatewayd.exe}"
GATEWAY_MANIFEST="${SCORE_GATEWAY_MANIFEST:-$SCRIPT_DIR/gatewayd_mw_com_config.json}"
SOMEIP_MANIFEST="${SCORE_SOMEIP_MANIFEST:-$SCRIPT_DIR/someipd_mw_com_config.json}"
SOMEIPD_BIN="${SCORE_SOMEIPD_BIN:-$SCRIPT_DIR/someipd.exe}"

usage() {
    echo "Usage: $0 {gatewayd|someipd}" >&2
    exit 1
}

require_file() {
    if [[ ! -f "$1" ]]; then
        echo "ERROR: required file not found: $1" >&2
        exit 1
    fi
}

case "${1:-}" in
    gatewayd)
        require_file "$CONFIG_BIN"
        require_file "$GATEWAY_MANIFEST"
        if "$GATEWAYD_BIN" --help 2>&1 | grep -q -- '--gatewayd_config'; then
            exec "$GATEWAYD_BIN" \
                --service_instance_manifest "$GATEWAY_MANIFEST" \
                --gatewayd_config "$CONFIG_BIN"
        fi
        exec "$GATEWAYD_BIN" \
            --configuration "$CONFIG_BIN" \
            --service_instance_manifest "$GATEWAY_MANIFEST"
        ;;
    someipd)
        require_file "$CONFIG_BIN"
        if [[ -z "${VSOMEIP_CONFIGURATION:-}" ]]; then
            echo "ERROR: VSOMEIP_CONFIGURATION must point to a vsomeip JSON config" >&2
            exit 1
        fi
        require_file "$VSOMEIP_CONFIGURATION"
        if "$SOMEIPD_BIN" --help 2>&1 | grep -q -- '--service_instance_manifest'; then
            require_file "$SOMEIP_MANIFEST"
            exec "$SOMEIPD_BIN" \
                --configuration "$CONFIG_BIN" \
                --service_instance_manifest "$SOMEIP_MANIFEST"
        fi
        exec "$SOMEIPD_BIN" \
            --configuration "$CONFIG_BIN"
        ;;
    *)
        usage
        ;;
esac
