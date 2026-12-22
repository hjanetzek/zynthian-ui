#!/bin/sh
usage_text='Switch a device or VM between the zynthian-ui packages, for quick comparisons; zyncoder
(the zyncore library) is switched along with the UI.

Usage: switch_ui.sh [-c CONFIG] [-H HOST] [-u USER] [-P PORT] [-V | --vm NAME] [-R DIR] [-n]
                    [qt | testing | tomita | vangelis]

  qt        zynthian-ui: the Qt UI port (hjanetzek/zynthian-ui, main branch; built on each push to
            main, the package of the releases: https://hjanetzek.github.io/zynthian-ease/releases/)
            with zyncoder (hjanetzek/zyncoder, branch ease)
  testing   zynthian-ui-testing: the Qt UI port from the testing branch of hjanetzek/zynthian-ui
            (work in progress; built on each push to testing) with zyncoder-testing (zyncoder'"'"'s
            testing branch; zynthian-ui-testing depends on it)
  tomita    zynthian-ui-tomita: the Tk UI, upstream tomita with our proposals (zynthian-ui'"'"'s
            strand/port), with zyncoder
  vangelis  zynthian-ui-vangelis: upstream vangelis (stable), Tk UI, with the port patches, with
            zyncoder (Nura only: arch-builds has no such package)
  (none)    show which ones are installed

  -V, --vm NAME, -H/-u/-P   the target (tools/common.sh): the device, the local QEMU VM, an overlay
            VM (tools/vm_new.sh); Arch (pacman) or Nura (apk) is detected on it
  -R DIR    also install from this directory on the target: Nura a repository
            (DIR/<arch>/APKINDEX.tar.gz, --allow-untrusted), Arch package files (DIR/*.pkg.tar.zst;
            a local repository there, made by repo-add), e.g. packages from a CI artifact
  -n        do not restart the kiosk session

zyncoder: testing installs zyncoder-testing, every other variant zyncoder; installed companions
follow: zyncoder-hw / zyncoder-hw-testing (Nura kits), zyncoder-dbg / zyncoder-testing-dbg (Nura).
One transaction: Arch "yes | pacman -Sy --needed --overwrite '"'"'*'"'"'" (answers the conflict
prompts, overwrites files sync_ui.sh copied), Nura apk del (world file only) + apk add. Then the
kiosk session restarts (Arch greetd, Nura tinydm) if it runs.

The packages come from the target'"'"'s repositories (arch-builds; nura-builds'"'"' releases). Each UI
variant provides zynthian-ui (zyncoder-testing provides zyncoder), so one of each is installed; the
kiosk works with all of them and starts the Tk UI when the installed one has no Qt UI. The settings
in ~/.config/zynthian stay; snapshots and presets are shared between them. By hand on Arch:
arch-builds docs/test-vm.md "Switching to the testing branches".'
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"

repo=
restart=1
tool_opts="R:n"
tool_opt() {
	case $1 in
		R) repo=$2 ;;
		n) restart=0 ;;
	esac
}
parse_common "$@"
shift $((OPTIND - 1))
[ $# -le 1 ] || usage 1
setup_target

case ${1:-} in
	"") want= ;;
	qt) want=zynthian-ui ;;
	testing | vangelis | tomita) want=zynthian-ui-$1 ;;
	*) usage 1 ;;
esac

distro=$(dev 'if command -v pacman >/dev/null; then echo arch; elif command -v apk >/dev/null; then echo nura; fi')
case $distro in
	arch) installed='pacman -Qq'; versions='pacman -Q'; session=greetd ;;
	nura) installed='apk info'; versions='apk info -v'; session=tinydm ;;
	*) echo "$target: neither pacman nor apk" >&2; exit 1 ;;
esac
[ "$want" != zynthian-ui-vangelis ] || [ $distro = nura ] ||
	{ echo "vangelis: Nura only (arch-builds has no zynthian-ui-vangelis)" >&2; exit 1; }

# The installed packages of both (by name: apk info -e zynthian-ui also matches its providers)
re='zynthian-ui(-testing|-vangelis|-tomita)?|zyncoder(-hw)?(-testing)?|zyncoder(-testing)?-dbg'
pkgs=$(dev "$installed 2>/dev/null" | grep -xE "$re" || true)
if [ -z "$want" ]; then
	echo "$distro: $(dev "$versions 2>/dev/null" | grep -E "^($re)[ -][0-9]" | tr '\n' ' ' | sed 's/ $//')"
	exit 0
fi
has() { printf '%s\n' "$pkgs" | grep -qx "$1"; }

# The wanted set: the UI, zyncoder of its branch, the companions installed of either branch
if [ "$want" = zynthian-ui-testing ]; then t=-testing; else t=; fi
set -- "$want" "zyncoder$t"
if has zyncoder-hw || has zyncoder-hw-testing; then set -- "$@" "zyncoder-hw$t"; fi
if has zyncoder-dbg || has zyncoder-testing-dbg; then set -- "$@" "zyncoder$t-dbg"; fi
# The installed ones they replace
old=
for p in $pkgs; do
	case " $* " in *" $p "*) ;; *) old="$old $p" ;; esac
done
missing=
for p in "$@"; do has "$p" || missing="$missing $p"; done
if [ -z "$old$missing" ]; then
	echo "$distro: $* already installed"
	exit 0
fi

echo "$distro: switching${old:- (none)} ->" "$@"
if [ $distro = arch ]; then
	conf=
	if [ -n "$repo" ]; then
		# DIR as the first repository, in a copy of pacman.conf (pacman has no --repository)
		conf="--config /tmp/switch_ui-pacman.conf"
		dev "set -e; cd '$repo'
			repo-add -q switch-ui.db.tar.gz ./*.pkg.tar.zst
			awk -v d=\"\$PWD\" '/^\\[/ && !/^\\[options\\]/ && !done {
				print \"[switch-ui]\"; print \"SigLevel = Optional TrustAll\"; print \"Server = file://\" d
				print \"\"; done = 1 } { print }' /etc/pacman.conf > /tmp/switch_ui-pacman.conf"
	fi
	# yes: the conflict prompts ("Remove zynthian-ui? [y/N]"; --noconfirm answers N there; yes
	# ends with SIGPIPE when pacman is done); --overwrite: files sync_ui.sh copied over the
	# package's; -y: the index may be older than the packages; --needed: zyncoder stays for tomita
	dev "yes | sudo pacman $conf -Sy --needed --overwrite '*' $*"
else
	apk_opts=
	[ -z "$repo" ] || apk_opts="--allow-untrusted --repository $repo"
	# Away from testing: the testing packages as conflicts ("!NAME" in the world file). They provide
	# their release names at their own version (nura-builds 57beac9), newer than the release build
	# when built later, so a plain "apk add zynthian-ui zyncoder" keeps them as providers (checked
	# 2026-12-21: switching testing -> qt left zynthian-ui-testing and zyncoder-testing installed).
	# Adding a testing package later replaces its "!NAME".
	neg=
	[ -n "$t" ] || for p in "$@"; do
		case $p in
			zynthian-ui*) neg="$neg !zynthian-ui-testing" ;;
			zyncoder*-dbg) neg="$neg !${p%-dbg}-testing-dbg" ;;
			zyncoder*) neg="$neg !$p-testing" ;;
		esac
	done
	# Remove the current ones from the world file only (the kiosk package needs zynthian-ui, the UI
	# zyncoder, so apk keeps them); adding the others replaces them in one transaction.
	dev "set -e
		[ -z '$old' ] || sudo apk del -q $old >/dev/null
		sudo apk add $apk_opts $* $(printf '%s' "$neg" | sed "s/!\([^ ]*\)/'!\1'/g")"
fi
# The result, by name (apk info -e and pacman -Q also match a package that provides the name)
pkgs=$(dev "$installed 2>/dev/null" | grep -xE "$re" || true)
for p in "$@"; do has "$p" || { echo "$distro: $p not installed" >&2; exit 1; }; done
for p in $old; do ! has "$p" || { echo "$distro: $p still installed" >&2; exit 1; }; done
echo "$distro: $(dev "$versions 2>/dev/null" | grep -E "^($re)[ -][0-9]" | tr '\n' ' ' | sed 's/ $//')"

if [ $restart = 1 ]; then
	if dev "systemctl -q is-active $session"; then
		echo "restarting the kiosk session ($session)"
		dev "sudo systemctl restart $session"
	else
		echo "the kiosk session ($session) isn't running: left stopped"
	fi
fi
