#!/bin/bash
#******************************************************************************
# ZYNTHIAN PROJECT: zynthian's first run for the user on desktop Linux / Nura
#
# Creates the user's configuration and data directories (setup_desktop.sh dirs) when
# ZYNTHIAN_CONFIG_DIR/zynthian_envars.sh is missing, and the directories every setup needs
# (also older ones: jalv/ for the LV2 caches, the widget directory). Called by the launcher
# (zynthian_desktop.sh) before it starts zynthian, and by everything else that reads the
# configuration and may start first: zynthian-webconf, a kiosk session's first-run service.
#
#   desktop/zynthian_firstrun.sh     (installed: zynthian --setup-dirs)
#
# Idempotent and safe to call concurrently: one caller at a time (a lock in
# ZYNTHIAN_CONFIG_DIR), the others wait and then find the directories made. zynthian_envars.sh is
# written last, so its presence means the first run finished. Files the user may change are never
# overwritten. Exit status: 0 when the directories are there.
#
# Environment: see zynthian_desktop_env.sh (ZYNTHIAN_CONFIG_DIR, ZYNTHIAN_SYS_DIR, ...).
#   ZYNTHIAN_FIRSTRUN_LOCK_TIMEOUT  seconds to wait for another first run (default 120)
#******************************************************************************

source "$(dirname "${BASH_SOURCE[0]}")/zynthian_desktop_env.sh"

mkdir -p "$ZYNTHIAN_CONFIG_DIR" || exit 1

lock_timeout=${ZYNTHIAN_FIRSTRUN_LOCK_TIMEOUT:-120}
case $lock_timeout in '' | *[!0-9]*) lock_timeout=120 ;; esac
if command -v flock >/dev/null && exec 9>>"$ZYNTHIAN_CONFIG_DIR/.firstrun.lock"; then
	if ! flock -w "$lock_timeout" 9; then
		echo "zynthian first run: another one still holds $ZYNTHIAN_CONFIG_DIR/.firstrun.lock after ${lock_timeout}s, going on" >&2
	fi
fi

if [ ! -f "$ZYNTHIAN_CONFIG_DIR/zynthian_envars.sh" ]; then
	"$ZYNTHIAN_UI_DIR/desktop/setup_desktop.sh" dirs || exit 1
fi

# Every setup, older ones too: the LV2 plugin info and presets caches (jalv/), user and
# external zynthian widgets (LV2 bundles, on LV2_PATH)
mkdir -p "$ZYNTHIAN_CONFIG_DIR/jalv" "$ZYNTHIAN_PLUGINS_DIR/lv2-widgets"
