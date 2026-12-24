#!/bin/sh
# HEALTHCHECK: /login always answers with 200, also without a password.
# The port comes from PORT, so that another POORT in .env does not report "unhealthy".
set -eu
CHECK="import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/login' % os.environ.get('PORT', '8100'), timeout=4)"
if [ "$(id -u)" = "0" ]; then
    exec su-exec nobody python3 -c "${CHECK}"
fi
exec python3 -c "${CHECK}"
