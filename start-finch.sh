#!/usr/bin/env bash
# Start SMI Finch for users: Control and Analysis windows, already unlocked.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

if [[ -z ${QSERVER_HTTP_SERVER_API_KEY:-} ]]; then
    echo 'QSERVER_HTTP_SERVER_API_KEY is not set, so Finch could not control the beamline.' >&2
    read -rp 'Ask beamline staff. Press Enter to close. '
    exit 1
fi
if (exec 3<>/dev/tcp/127.0.0.1/5017) 2>/dev/null; then
    echo 'Finch is already running on this workstation. Close its terminal first.' >&2
    read -rp 'Press Enter to close. '
    exit 1
fi
pixi run local-browser --open-windows \
    --queue-controls --exposure-device oav_acquire_time \
    --piezo-jogs --huber-jogs \
    --bookmarks "$@"
