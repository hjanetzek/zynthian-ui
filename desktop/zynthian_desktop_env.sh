#!/bin/bash
#******************************************************************************
# ZYNTHIAN PROJECT: directory layout for desktop Linux (and Nura)
#
# Sourced by setup_desktop.sh and zynthian_desktop.sh. Every variable can be
# set beforehand to override it.
#
# Read-only parts (code, factory data) default to the git checkouts next to
# this zynthian-ui checkout, as cloned by hand:
#
#   <ZYNTHIAN_DIR>/zynthian-ui, zynthian-sys, zynthian-data, zynthian-help, zyncoder
#   <ZYNTHIAN_DIR>/jalv: zynthian's jalv (github.com/zynthian/jalv, branch asyncli), which
#   the LV2 engine needs; setup_desktop.sh builds it into ZYNTHIAN_SW_DIR
#
# A package sets ZYNTHIAN_DIR (e.g. /usr/share/zynthian) instead.
# Everything that zynthian writes goes to the XDG directories of the user.
#******************************************************************************

# zynthian runs as an application, it doesn't manage the system (see zynconf.desktop_mode)
export ZYNTHIAN_DESKTOP=1

# Plugin GUIs on demand (Processor options > Plugin GUI; LV2: the console jalv --x11-ui, X11 UIs
# only; CLAP: clapjack): on a desktop zynthian is a window and the plugins' windows open beside it on the X11
# display (XWayland or X11). Not in a kiosk (ZYNTHIAN_FULLSCREEN=1: one full-screen window; Nura's
# niri session sets it itself). An explicit ZYNTHIAN_NATIVE_GUI (0 or 1) wins.
if [ -z "${ZYNTHIAN_NATIVE_GUI+x}" ] && [ "${ZYNTHIAN_FULLSCREEN:-0}" != 1 ] && [ -n "${DISPLAY:-}" ]; then
	export ZYNTHIAN_NATIVE_GUI=1
fi

_zd_ui_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export ZYNTHIAN_UI_DIR="${ZYNTHIAN_UI_DIR:-$_zd_ui_dir}"
export ZYNTHIAN_DIR="${ZYNTHIAN_DIR:-$(dirname "$ZYNTHIAN_UI_DIR")}"
export ZYNTHIAN_SYS_DIR="${ZYNTHIAN_SYS_DIR:-$ZYNTHIAN_DIR/zynthian-sys}"
export ZYNTHIAN_DATA_DIR="${ZYNTHIAN_DATA_DIR:-$ZYNTHIAN_DIR/zynthian-data}"
export ZYNTHIAN_HELP_DIR="${ZYNTHIAN_HELP_DIR:-$ZYNTHIAN_DIR/zynthian-help}"
export ZYNTHIAN_ZYNCODER_DIR="${ZYNTHIAN_ZYNCODER_DIR:-$ZYNTHIAN_DIR/zyncoder}"
export ZYNTHIAN_JALV_SRC_DIR="${ZYNTHIAN_JALV_SRC_DIR:-$ZYNTHIAN_DIR/jalv}"
export ZYNTHIAN_RECIPE_DIR="${ZYNTHIAN_RECIPE_DIR:-$ZYNTHIAN_SYS_DIR/scripts/recipes}"

_zd_config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
_zd_data_home="${XDG_DATA_HOME:-$HOME/.local/share}"

export ZYNTHIAN_CONFIG_DIR="${ZYNTHIAN_CONFIG_DIR:-$_zd_config_home/zynthian}"
export ZYNTHIAN_MY_DATA_DIR="${ZYNTHIAN_MY_DATA_DIR:-$_zd_data_home/zynthian/my-data}"
export ZYNTHIAN_PLUGINS_DIR="${ZYNTHIAN_PLUGINS_DIR:-$_zd_data_home/zynthian/plugins}"
export ZYNTHIAN_LV2_DIR="${ZYNTHIAN_LV2_DIR:-$ZYNTHIAN_PLUGINS_DIR/lv2}"
export ZYNTHIAN_SW_DIR="${ZYNTHIAN_SW_DIR:-$_zd_data_home/zynthian/sw}"
export ZYNTHIAN_PLUGINS_SRC_DIR="${ZYNTHIAN_PLUGINS_SRC_DIR:-$ZYNTHIAN_SW_DIR/plugins}"
export ZYNTHIAN_VENV_DIR="${ZYNTHIAN_VENV_DIR:-$_zd_data_home/zynthian/venv}"
# zynthian's own programs (its jalv) before the system's: the jalv engine talks to the
# asyncli fork's command line, a distribution's jalv makes it hang. Built by
# setup_desktop.sh into ZYNTHIAN_SW_DIR, or packaged in ZYNTHIAN_LIB_DIR/bin (Nura, Arch). A
# package (ZYNTHIAN_LIB_DIR set) uses its own only: a jalv a source checkout once built into
# ZYNTHIAN_SW_DIR (the user's data directory) would come first and stay, without the
# package's newer options (jalv -B: every jalv then loads all LV2 plugins)
_zd_bins=("${ZYNTHIAN_LIB_DIR:-/usr/lib/zynthian}/bin")
[ -n "$ZYNTHIAN_LIB_DIR" ] || _zd_bins+=("$ZYNTHIAN_SW_DIR/bin")
for _zd_bin in "${_zd_bins[@]}"; do
	case ":$PATH:" in
		*":$_zd_bin:"*) ;;
		*) [ -d "$_zd_bin" ] && export PATH="$_zd_bin:$PATH" ;;
	esac
done
unset _zd_bin _zd_bins
# Removable media, as mounted by udisks
export ZYNTHIAN_EX_DATA_DIR="${ZYNTHIAN_EX_DATA_DIR:-/run/media/$USER}"

# System LV2 directories first (Arch/Alpine use /usr/lib/lv2, Debian adds the multiarch one)
_zd_lv2_system="/usr/lib/lv2:/usr/local/lib/lv2"
if [ -d "/usr/lib/$(uname -m)-linux-gnu/lv2" ]; then
	_zd_lv2_system="$_zd_lv2_system:/usr/lib/$(uname -m)-linux-gnu/lv2"
fi
# Content packs (zynthian-packages): system data with zynthian-data's layout, installed by webconf.
# In zynthian-data where it is writable (a checkout); beside a read-only one (distribution packages:
# the directory zynthian-packages creates, group audio)
if [ -z "$ZYNTHIAN_PACKS_DATA_DIR" ]; then
	if [ ! -w "$ZYNTHIAN_DATA_DIR" ] && [ -d /var/lib/zynthian/zynthian-data ]; then
		ZYNTHIAN_PACKS_DATA_DIR=/var/lib/zynthian/zynthian-data
	else
		ZYNTHIAN_PACKS_DATA_DIR="$ZYNTHIAN_DATA_DIR"
	fi
fi
export ZYNTHIAN_PACKS_DATA_DIR
_zd_lv2_packs=""
[ "$ZYNTHIAN_PACKS_DATA_DIR" != "$ZYNTHIAN_DATA_DIR" ] && _zd_lv2_packs=":$ZYNTHIAN_PACKS_DATA_DIR/presets/lv2"
# In ZynthianOS's order (zynthian-sys update_zynthian_sys.sh): the plugins' directories
# (ZYNTHIAN_PLUGINS_DIR: the user's, in XDG data): installed plugins, preset bundles (lv2-presets),
# zynthian widget bundles (lv2-widgets: user and external widgets, zyngui:widget extension bundles
# as in zynthian-ui's lv2/, upstream a1527c99; zynthian_desktop.sh creates it); zynthian-ui's own
# bundles (the zyngui:widget ontology and the extension bundles adding the built-in widgets to
# plugins); the presets.
export LV2_PATH="${LV2_PATH:-$_zd_lv2_system:$ZYNTHIAN_LV2_DIR:$ZYNTHIAN_PLUGINS_DIR/lv2-presets:$ZYNTHIAN_PLUGINS_DIR/lv2-widgets:$ZYNTHIAN_UI_DIR/lv2:$ZYNTHIAN_DATA_DIR/presets/lv2$_zd_lv2_packs:$ZYNTHIAN_MY_DATA_DIR/presets/lv2}"
# The widget directories and zynthian-ui's bundles also when LV2_PATH was set before (the
# session's environment)
for _zd_lv2 in "$ZYNTHIAN_PLUGINS_DIR/lv2-presets" "$ZYNTHIAN_PLUGINS_DIR/lv2-widgets" "$ZYNTHIAN_UI_DIR/lv2"; do
	case ":$LV2_PATH:" in
		*":$_zd_lv2:"*) ;;
		*) [ "$_zd_lv2" != "$ZYNTHIAN_UI_DIR/lv2" ] || [ -d "$_zd_lv2" ] && export LV2_PATH="$LV2_PATH:$_zd_lv2" ;;
	esac
done

unset _zd_ui_dir _zd_config_home _zd_data_home _zd_lv2_system _zd_lv2_packs _zd_lv2
