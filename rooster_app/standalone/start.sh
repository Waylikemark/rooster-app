#!/bin/sh
# Start Rooster as a standalone container (without Home Assistant).
set -eu
: "${PUID:=1000}" "${PGID:=1000}" "${DATA_DIR:=/data}" "${PORT:=8100}" "${TZ:=Europe/Amsterdam}"

# With 0 the app would run as root, and a bug in the app could reach everything
# in the container. Better not to start at all.
for name in PUID PGID; do
    eval "value=\${${name}}"
    case "${value}" in
        ''|*[!0-9]*|0)
            echo "${name}=${value} kan niet. Zet in .env wat id -u en id -g zeggen (niet 0)." >&2
            exit 1 ;;
    esac
done

echo "Starting Rooster on port ${PORT} (timezone ${TZ})..."
if [ "$(id -u)" = "0" ]; then
    # Docker creates ./data as root, and a backup from Home Assistant belongs to
    # root as well. Only change what is wrong, so that a restart stays fast.
    mkdir -p "${DATA_DIR}"
    find "${DATA_DIR}" \( ! -user "${PUID}" -o ! -group "${PGID}" \) -exec chown -h "${PUID}:${PGID}" {} +
    exec su-exec "${PUID}:${PGID}" python3 /opt/app/main.py
fi
exec python3 /opt/app/main.py
