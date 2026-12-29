#!/bin/bash
#******************************************************************************
# ZYNTHIAN PROJECT: a zynthian kit's hardware settings into the user's zynthian_envars.sh
#
#   zynthian_kit_envars.sh [-n] [--envars FILE] KIT|KITFILE
#   zynthian_kit_envars.sh --list
#
#   KIT          a kit zynthian-sys has a configuration for (config/zynthian_envars_<KIT>.sh:
#                V4, V5, Z2, MINI_V2, ...); KITFILE: such a file given by its path
#   --envars F   merge into F instead of ZYNTHIAN_CONFIG_DIR/zynthian_envars.sh
#   -n           dry run: print what would change, write nothing
#   --list       the kits zynthian-sys has a configuration for
#
# A kit file is ZynthianOS' whole zynthian_envars.sh for that kit: the hardware, and ZynthianOS'
# system (ZYNTHIAN_DIR=/zynthian, the *_DIR, ZYNTHIAN_SCRIPT_MIDI_PROFILE=/zynthian/..., LV2_PATH,
# its jackd command line, the user's preferences). Only the hardware settings are taken (HW_KEYS
# below); each replaces the envars' line for it, or is added at the end. A hardware setting the
# envars has but the kit file hasn't (the previous kit's switches, a GRAPHIC_LAYOUT) is removed,
# so a kit change leaves nothing of the previous kit. A value with a path into ZynthianOS' tree
# (/zynthian, /media) or a variable reference ($...) is never taken. Every other line of the envars
# stays as it is. Prints what it set, removed and skipped. Idempotent: an envars that already has
# the kit's settings isn't written; before a write the envars is copied to
# <envars>.bak-<date>-<time>. The envars must exist (zynthian_firstrun.sh --kit KIT makes it
# first).
#
# Called by zynthian_firstrun.sh --kit (and so by a distribution's kit tool, e.g. Arch's
# zynthian-kit). Exit status: 0 done (or nothing to do), 1 error (unknown kit, no envars), 2 usage.
#
# Environment: ZYNTHIAN_SYS_CONFIG (the kit files' directory; default ZYNTHIAN_SYS_DIR/config),
# ZYNTHIAN_CONFIG_DIR; see zynthian_desktop_env.sh.
#******************************************************************************

# The kit's hardware settings, from zynthian-sys' config/zynthian_envars_<KIT>.sh (all kits) and
# what reads them:
# - ZYNTHIAN_KIT_VERSION: the kit's name (webconf, the UI's info);
# - ZYNTHIAN_WIRING_*: the wiring layout (zyncore.py loads the layout's zyncoder build), encoder and
#   switch pins, MCP23017 address and INT pins, the custom switches' actions, Zynaptik (ADS1115,
#   MCP4728, CV/gate) and ZynTOF settings, the layout's custom profile;
# - SOUNDCARD_NAME, SOUNDCARD_CONFIG (the overlay), SOUNDCARD_MIXER (the ALSA mixer's controls);
# - DISPLAY_NAME/CONFIG/WIDTH/HEIGHT/ROTATION/KERNEL_OPTIONS, FRAMEBUFFER (a /dev/fb* device);
# - the UI settings ZynthianOS derives from the display and the kit's controls:
#   ZYNTHIAN_UI_GRAPHIC_LAYOUT (V4/Z2 screen layout), _FONT_SIZE, _ENABLE_CURSOR,
#   _TOUCH_NAVIGATION, _VISIBLE_MIXER_STRIPS.
# Not hardware here: JACKD_OPTIONS (ZynthianOS' jackd command line; on a desktop JACK is the
# session's, PipeWire's or jackd's), ZYNTHIAN_DISABLE_RBPI_AUDIO, ZYNTHIAN_RBPI_HEADPHONES,
# ZYNTHIAN_OVERCLOCKING, ZYNTHIAN_LIMIT_USB_SPEED, ZYNTHIAN_DISABLE_OTG, ZYNTHIAN_CUSTOM_*, BOOTLOG
# (the user's or the image's boot settings), the colours, fonts and other preferences, the paths.
HW_KEYS='^(ZYNTHIAN_KIT_VERSION|ZYNTHIAN_WIRING_[A-Z0-9_]+|SOUNDCARD_(NAME|CONFIG|MIXER)|DISPLAY_(NAME|CONFIG|WIDTH|HEIGHT|ROTATION|KERNEL_OPTIONS)|FRAMEBUFFER|ZYNTHIAN_UI_(GRAPHIC_LAYOUT|FONT_SIZE|ENABLE_CURSOR|TOUCH_NAVIGATION|VISIBLE_MIXER_STRIPS))$'
# Never, whatever HW_KEYS says: paths and scripts
NEVER_KEYS='(_DIR|_PATH|_DIRS)$|^ZYNTHIAN_SCRIPT_'

usage() { sed -n '5,12{s/^# \{0,1\}//;p}' "$0"; exit "${1:-0}"; }
die() { echo "zynthian_kit_envars: $*" >&2; exit 1; }

source "$(dirname "${BASH_SOURCE[0]}")/zynthian_desktop_env.sh"
sys_config=${ZYNTHIAN_SYS_CONFIG:-$ZYNTHIAN_SYS_DIR/config}

kits() {
	local f k
	for f in "$sys_config"/zynthian_envars_*.sh; do
		[ -f "$f" ] || continue
		k=${f##*/zynthian_envars_}
		echo "${k%.sh}"
	done
}

dry=0 envars='' kit=''
while (($#)); do
	case $1 in
	-n | --dry-run) dry=1 ;;
	--envars) [ -n "${2:-}" ] || usage 2 >&2; envars=$2; shift ;;
	--envars=*) envars=${1#--envars=} ;;
	--list) kits; exit 0 ;;
	-h | --help) usage ;;
	-*) usage 2 >&2 ;;
	*) [ -z "$kit" ] || usage 2 >&2; kit=$1 ;;
	esac
	shift
done
[ -n "$kit" ] || usage 2 >&2
envars=${envars:-$ZYNTHIAN_CONFIG_DIR/zynthian_envars.sh}

case $kit in
*/*) kit_file=$kit ;;
*) kit_file=$sys_config/zynthian_envars_$kit.sh ;;
esac
if [ ! -f "$kit_file" ]; then
	known=$(kits | tr '\n' ' ')
	die "no configuration for kit '$kit' ($kit_file); known kits: ${known:-none in $sys_config}"
fi
[ -f "$envars" ] || die "$envars doesn't exist (zynthian_firstrun.sh --kit makes it)"

# The kit's hardware lines, by key; the last one of a key counts (as when sourced)
declare -A kit_line=()
kit_order=() skipped_other=() skipped_value=()
re_export='^export ([A-Za-z_][A-Za-z0-9_]*)=(.*)$'
while IFS= read -r line || [ -n "$line" ]; do
	[[ $line =~ $re_export ]] || continue
	key=${BASH_REMATCH[1]} value=${BASH_REMATCH[2]}
	if ! [[ $key =~ $HW_KEYS ]] || [[ $key =~ $NEVER_KEYS ]]; then
		[[ " ${skipped_other[*]} " == *" $key "* ]] || skipped_other+=("$key")
		continue
	fi
	case $value in
	*/zynthian* | */media* | *'$'* | *'`'*)
		[[ " ${skipped_value[*]} " == *" $key "* ]] || skipped_value+=("$key")
		continue ;;
	esac
	[ -n "${kit_line[$key]+x}" ] || kit_order+=("$key")
	kit_line[$key]=$line
done < "$kit_file"

# The envars with the kit's lines: in place of the first line of a key, others of it dropped,
# hardware keys the kit hasn't dropped, the kit's new ones at the end
declare -A done_key=()
set_keys=() removed_keys=() out=()
while IFS= read -r line || [ -n "$line" ]; do
	if [[ $line =~ $re_export ]]; then
		key=${BASH_REMATCH[1]}
		if [ -n "${kit_line[$key]+x}" ]; then
			if [ -z "${done_key[$key]+x}" ]; then
				out+=("${kit_line[$key]}")
				[ "$line" = "${kit_line[$key]}" ] || set_keys+=("$key")
				done_key[$key]=1
			fi
			continue
		elif [[ $key =~ $HW_KEYS ]] && ! [[ $key =~ $NEVER_KEYS ]] && [[ " ${skipped_value[*]} " != *" $key "* ]]; then
			removed_keys+=("$key")
			continue
		fi
	fi
	out+=("$line")
done < "$envars"
for key in "${kit_order[@]}"; do
	[ -n "${done_key[$key]+x}" ] && continue
	out+=("${kit_line[$key]}")
	set_keys+=("$key")
done

name=${kit_file##*/zynthian_envars_}
name=${name%.sh}
echo "kit $name ($kit_file) into $envars:"
echo "  hardware settings: ${#kit_order[@]}, changed ${#set_keys[@]}, removed ${#removed_keys[@]}"
for key in "${set_keys[@]}"; do echo "  set     ${kit_line[$key]#export }"; done
for key in "${removed_keys[@]}"; do echo "  removed $key (not in the kit)"; done
((${#skipped_value[@]} == 0)) || echo "  skipped (path or reference in the value): ${skipped_value[*]}"
((${#skipped_other[@]} == 0)) || echo "  skipped (not hardware): ${skipped_other[*]}"

if ((${#set_keys[@]} + ${#removed_keys[@]} == 0)); then
	echo "  unchanged"
	exit 0
fi
if [ $dry = 1 ]; then
	echo "  dry run: not written"
	exit 0
fi
backup=$envars.bak-$(date +%Y%m%d-%H%M%S)
cp -p "$envars" "$backup" || die "can't back up $envars"
tmp=$(mktemp "$envars.XXXXXX") || die "can't write next to $envars"
printf '%s\n' "${out[@]}" > "$tmp" && chmod --reference="$envars" "$tmp" 2>/dev/null
mv -f "$tmp" "$envars" || { rm -f "$tmp"; die "can't write $envars"; }
echo "  written (backup: $backup)"
