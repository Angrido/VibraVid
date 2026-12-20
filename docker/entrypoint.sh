#!/bin/sh
set -e

# ── 1. PUID / PGID remapping ─────────────────────────────────────────────────
# If PUID or PGID is set and differs from the built-in appuser (1000), remap
# the user so that files written to host-mounted volumes are owned by the
# expected uid/gid. This is the standard pattern for rootless NAS containers.
# -o (non-unique) is needed because the target id often already exists in the image: PGID=100 is the "users" group (Synology's default),
# and without it groupmod fails, "set -e" aborts the script and the container restarts forever.
CURRENT_UID=$(id -u appuser)
CURRENT_GID=$(id -g appuser)

if [ "$PUID" = "0" ] || [ "$PGID" = "0" ]; then
    echo "VibraVid: WARNING PUID/PGID=0 runs the app as root; use the uid/gid that owns your media folders instead" >&2
fi

if [ -n "$PUID" ] && [ "$PUID" != "$CURRENT_UID" ]; then
    usermod -o -u "$PUID" appuser
fi

if [ -n "$PGID" ] && [ "$PGID" != "$CURRENT_GID" ]; then
    groupmod -o -g "$PGID" appuser
fi

if [ -n "$PUID" ] || [ -n "$PGID" ]; then
    chown -R appuser:appuser /app/Conf /app/data /app/logs /app/.cache /app/tmp /home/appuser/.local/bin/binary 2>/dev/null || true

    # The media library can hold a huge number of files: a recursive chown on every start may take many minutes.
    # SKIP_MEDIA_CHOWN=1 skips it (the library's permissions must already be correct).
    case "$(printf '%s' "${SKIP_MEDIA_CHOWN:-}" | tr '[:upper:]' '[:lower:]')" in
        1|true|yes)
            echo "VibraVid: skipping recursive chown of /app/Video (SKIP_MEDIA_CHOWN)"
            ;;
        *)
            chown -R appuser:appuser /app/Video 2>/dev/null || true
            ;;
    esac
fi

# Create the logs cache directories (app logs and ARR logs) for the appuser to write to, if they don't exist.
mkdir -p /app/.cache/logs /app/.cache/arr
chown appuser:appuser /app/.cache /app/.cache/logs /app/.cache/arr 2>/dev/null || true

# Scratch folder for the downloader's temporary files (VIBRAVID_TEMP_DIR): a fresh named volume is owned by root.
mkdir -p /app/tmp
chown appuser:appuser /app/tmp 2>/dev/null || true

# ── 2. First-run Conf seeding ─────────────────────────────────────────────────
if [ -z "$(ls -A /app/Conf 2>/dev/null)" ]; then
    echo "VibraVid: seeding /app/Conf from image defaults..."
    cp -r /app/Conf.defaults/. /app/Conf/
    chown -R appuser:appuser /app/Conf
fi

# ── 2a. Pre-fetch lazily-downloaded binaries (velora, flux) ──────────────────
gosu appuser python -c "
from VibraVid.setup.checker import check_velora, check_flux
check_velora()
check_flux()
" || echo "VibraVid: binary pre-fetch failed, will retry lazily at runtime"

# ── 2b. Docker socket access (in-app updater) ────────────────────────────────
if [ -S /var/run/docker.sock ]; then
    echo "VibraVid: WARNING - /var/run/docker.sock is mounted: this container can control the host's Docker daemon (root-equivalent). Protect the GUI with VIBRAVID_USERNAME/VIBRAVID_PASSWORD."
    SOCK_GID=$(stat -c '%g' /var/run/docker.sock 2>/dev/null || echo "")
    if [ -n "$SOCK_GID" ] && [ "$SOCK_GID" != "0" ]; then
        if ! getent group "$SOCK_GID" >/dev/null 2>&1; then
            groupadd -g "$SOCK_GID" dockerhost 2>/dev/null || true
        fi
        SOCK_GROUP=$(getent group "$SOCK_GID" | cut -d: -f1)
        [ -n "$SOCK_GROUP" ] && usermod -aG "$SOCK_GROUP" appuser 2>/dev/null || true
    else
        # Never chmod the socket: a bind mount shares the host's inode, so 666 would hand every
        # local user of the HOST root-equivalent access to Docker. Group root is not shared either.
        echo "VibraVid: WARNING - /var/run/docker.sock belongs to group root (gid 0), which appuser is not in: the in-app updater cannot use it. Update with 'docker compose pull && docker compose up -d', or give the socket a dedicated group on the host (e.g. 'docker')."
    fi
fi

# ── 3. Migrations ─────────────────────────────────────────────────────────────
gosu appuser python GUI/manage.py migrate --noinput

# ── 4. Start server ───────────────────────────────────────────────────────────
exec gosu appuser python GUI/manage.py runserver --noreload 0.0.0.0:8000
