#!/bin/sh
usage_text='The base VM: a prepared, read-only qcow2 that test VMs start from as copy-on-write overlays
(tools/vm_new.sh; docs/qemu-testing.md "The base VM"). Default distro Arch: arch-builds'"'"' zynthian
base (ARCH_BUILDS_DIR, its tools/vm.sh base --variant zynthian; docs/qemu-testing.md "Arch VMs");
--distro nura: the Nura base, made here from nura-builds'"'"' amd64 image (Nura'"'"'s package builds
broke with Alpine edge'"'"'s libxml2 soname transition in 2026-12, hence Arch as the default).
--distro zynthianos: upstream'"'"'s virtual zynthian on tomita (tools/zynthianos_base.sh -h:
create from the fixed VM'"'"'s built disk, refresh = upstream'"'"'s update; docs/zynthianos-vm.md).

Usage: vm_base.sh [options] COMMAND

Arch (default; ZYN_VM_DISTRO): the commands go to arch-builds'"'"' vm.sh base --variant zynthian:
  create     a new version from the newest Arch cloud image
  refresh    a new version from the current one (pacman -Syu, the setup again)
  list       the versions (* current)
  path       the current version'"'"'s file
  info       its metadata (.info)
  gc         delete the versions that are not current and no overlay uses (with -f only: vm.sh
             deletes them right away; without -f: the versions, nothing deleted)

Nura (--distro nura):

  create     a new base version from the newest release image (downloads it as run_qemu.sh -u
             does when the release has a newer one): first boot, the current packages (apk upgrade
             with nura-builds'"'"' repository, as on the devices), the test dependencies
             (test_vm.sh setup-deps), the VM settings and SSH key (qemu_setup.sh), grim; powered
             off, booted once more (checks it, compacts), made read-only, base-current points to it
  refresh    a new version from base-current: booted as an overlay, apk upgrade, the setup again,
             powered off, flattened into a standalone file (-C: kept as an overlay of the old
             version), base-current points to it. Existing overlays keep their version
  list       the versions: size, zynthian-ui package, overlays using each, base-current
  info [V]   the metadata of base-current (or version V)
  gc         the versions no overlay references (all qcow2 files under $ZYN_VM_BASE, their
             backing chains) and that aren'"'"'t base-current: listed; deleted with -f
  path       base-current'"'"'s version file

  -i IMAGE   create: this .img.zst instead of the release'"'"'s newest
  -s SIZE    create: the virtual disk size (default 16G; sparse, overlays have the same)
  -C         refresh: copy-on-write (the new version is an overlay of the old one; faster, but
             the old one stays referenced)
  -f         gc: delete (default: only list)

Directory: $ZYN_VM_BASE/base (default /mnt/ssd860/qemu/base): zynthian-base-YYYYMMDD[-N].qcow2,
.info (metadata), .packages (apk info -v), base-current. While create/refresh run, the VM is
$ZYN_VM_BASE/base-work (headless, free ports as vm_new.sh).

  --distro D arch (default), nura or zynthianos (-i, -f as above; zynthianos_base.sh -h)

Who refreshes, and when: the main session, not agents: tools/vm_base.sh refresh after a release
(new zynthian-ui packages for main: the local branch "packaged" moved, a rebase build; Arch: new
packages in arch-builds'"'"' repository), then gc. Nura: create when the release image changes.
Agents only make overlays of the current base (tools/vm_new.sh NAME).'
set -eu
export LC_ALL=C
tools_dir=$(cd "$(dirname "$0")" && pwd)
. "$tools_dir/vm_common.sh"

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

image= size=16G cow=0 force=0 distro=${ZYN_VM_DISTRO:-} nura_opts=
# (-: long options: --distro D, --distro=D)
while getopts i:s:Cfh-: opt; do
	case $opt in
		i) image=$OPTARG nura_opts=1 ;;
		s) size=$OPTARG nura_opts=1 ;;
		C) cow=1 nura_opts=1 ;;
		f) force=1 ;;
		h) usage ;;
		-)
			case $OPTARG in
				distro=*) distro=${OPTARG#distro=} ;;
				distro)
					[ $OPTIND -le $# ] || usage 1
					eval "distro=\${$OPTIND}"
					OPTIND=$((OPTIND + 1))
					;;
				help) usage ;;
				*) usage 1 ;;
			esac
			;;
		*) usage 1 ;;
	esac
done
shift $((OPTIND - 1))
[ $# -ge 1 ] || usage 1
cmd=$1
shift
check_root
distro=${distro:-$vm_default_distro}
check_distro "$distro"
# ZynthianOS: tools/zynthianos_base.sh (its own lock, work VM and versions in $vm_root/zynthianos-base)
if [ "$distro" = zynthianos ]; then
	[ "$size$cow" = 16G0 ] || die "-s, -C: Nura only"
	set -- "$cmd" "$@"
	[ $force = 0 ] || set -- -f "$@"
	[ -z "$image" ] || set -- -i "$image" "$@"
	exec "$tools_dir/zynthianos_base.sh" "$@"
fi
# Arch: arch-builds' vm.sh base (its own lock, work VM and versions in $vm_root/arch-zynthian)
if [ "$distro" = arch ]; then
	[ -z "$nura_opts" ] || die "-i, -s, -C: Nura only (--distro nura)"
	case $cmd in
		create | refresh | list | path) ;;
		info)
			f=$(arch_vm base --variant zynthian path) || exit 1
			[ $# -eq 0 ] || f=$(dirname "$f")/${1%.qcow2}.qcow2
			[ -f "${f%.qcow2}.info" ] || die "no ${f%.qcow2}.info"
			cat "${f%.qcow2}.info"
			exit 0
			;;
		gc)
			if [ $force = 0 ]; then
				arch_vm base --variant zynthian list
				echo "(vm.sh base gc deletes right away: vm_base.sh -f gc)"
				exit 0
			fi
			;;
		*) usage 1 ;;
	esac
	arch_vm base --variant zynthian "$cmd"
	exit
fi
need_qemu_img
mkdir -p "$base_dir"
work=$vm_root/base-work
repo=$(cd "$tools_dir/.." && pwd)

nura_repo=https://github.com/hjanetzek/nura-builds/releases/download
nura_key=https://raw.githubusercontent.com/hjanetzek/nura-builds/main/keys/nura-builds-ci.rsa.pub

# A new version name: zynthian-base-YYYYMMDD, -2, -3, ... when taken
new_version() {
	v=zynthian-base-$(date +%Y%m%d)
	n=1
	while [ -e "$base_dir/$v.qcow2" ]; do
		n=$((n + 1))
		v=zynthian-base-$(date +%Y%m%d)-$n
	done
	echo "$v"
}

lock() {
	exec 9>"$base_dir/.lock"
	flock -n 9 || die "another vm_base.sh create/refresh runs"
	if [ -n "$(vm_pid "$work")" ]; then die "$work runs (a vm_base.sh left over?): stop it"; fi
	rm -rf "$work"
	mkdir -p "$work"
}

elapsed() { echo $(( $(date +%s) - t_start )); }
step() { echo "[$(elapsed) s] $*"; }

# The work VM's disk ($work/disk.qcow2): boot, set up, gather the metadata, power off
prepare() {
	pick_ports "$work"
	BASE=$(backing_of "$work/disk.qcow2") CREATED= OWNER=vm-base
	vm_env_write "$work"
	echo "the Nura base's work VM (tools/vm_base.sh create/refresh)" > "$work/purpose"
	step "booting (SSH $SSH_PORT)"
	start_vm "$work" "$work/disk.qcow2" -c "$(( $(nproc) / 2 ))"
	step "SSH up: the SSH key, sudo and the VM settings (qemu_setup.sh)"
	# (a fresh boot can still drop the first connections: one retry; qemu_setup.sh is idempotent)
	"$tools_dir/qemu_setup.sh" --distro nura -p "$SSH_PORT" > /dev/null 2>"$work/setup.log" || {
		step "qemu_setup.sh failed ($(tail -1 "$work/setup.log")), again in 10 s"
		sleep 10
		"$tools_dir/qemu_setup.sh" --distro nura -p "$SSH_PORT" > /dev/null
	}
	vm_ssh "$SSH_PORT" 'sudo -n true' || die "no passwordless sudo after qemu_setup.sh"
	# postmarketOS grows the root partition to the disk at boot; the filesystem online
	vm_ssh "$SSH_PORT" 'sudo resize2fs /dev/vda2 >/dev/null 2>&1 || true'
	# nura-builds' package repository, as on the devices (the image lacks it): zynthian-ui and
	# everything newer than the image (as qemu_compare.sh)
	vm_ssh "$SSH_PORT" "set -e
		if ! grep -qxF '$nura_repo' /etc/apk/repositories; then
			sudo wget -q -O /etc/apk/keys/nura-builds-ci.rsa.pub '$nura_key'
			echo '$nura_repo' | sudo tee -a /etc/apk/repositories >/dev/null
		fi"
	step "apk upgrade (log: $work/apk.log)"
	# (grim: screenshots; font-dejavu: the Tk UI mixer dies without it, as qemu_compare.sh)
	vm_ssh "$SSH_PORT" 'set -e
		sudo apk update
		sudo apk upgrade
		sudo apk add grim font-dejavu
		apk info -e grim font-dejavu >/dev/null' > "$work/apk.log" 2>&1 || {
		tail -n 30 "$work/apk.log" >&2
		die "apk failed (the VM keeps running: vm_new.sh-style ssh -p $SSH_PORT user@127.0.0.1)"
	}
	grep -E '^(Upgrading|Installing|OK:)' "$work/apk.log" | tail -n 1 || true
	step "test dependencies (test_vm.sh setup-deps)"
	"$tools_dir/test_vm.sh" --distro nura -d "$work" -p "$SSH_PORT" setup-deps
	step "metadata"
	write_info
	step "cleaning up, powering off"
	vm_ssh "$SSH_PORT" 'rm -rf ~/.cache/pip; sudo journalctl -q --vacuum-time=1s >/dev/null 2>&1
		sudo rm -rf /var/cache/apk/* /tmp/* 2>/dev/null; sudo fstrim -a >/dev/null 2>&1; sync; true'
	stop_vm "$work" "$SSH_PORT"
}

# $work/info and $work/packages
write_info() {
	vm_ssh "$SSH_PORT" 'apk info -v 2>/dev/null | sort' > "$work/packages"
	# Which zynthian-ui commit the package carries: its .py files' git blob ids against the local
	# branches packaged and main (shared by all worktrees)
	vm_ssh "$SSH_PORT" 'cd /usr/share/zynthian/zynthian-ui && find . -name "*.py" | sed "s|^\./||" | sort |
		while read -r f; do echo "$(git hash-object "$f") $f"; done' > "$work/blobs" 2>/dev/null || true
	ref_line=
	for ref in packaged main; do
		c=$(git -C "$repo" rev-parse --short "$ref" 2>/dev/null) || continue
		total=0 same=0
		git -C "$repo" ls-tree -r "$ref" | awk '{print $3, $4}' | sort -k 2 > "$work/tree"
		# (only the paths in zynthian-ui's tree: the package also has zyncoder's Python files)
		sort -k 2 "$work/blobs" | join -1 2 -2 2 -o 1.1,2.1 - "$work/tree" > "$work/pairs"
		total=$(wc -l < "$work/pairs")
		same=$(awk '$1 == $2' "$work/pairs" | wc -l)
		ref_line="$ref_line $ref=$c:$same/$total"
	done
	rm -f "$work/tree" "$work/pairs"
	{
		echo "version=$version"
		echo "created=$(date -Iseconds)"
		echo "mode=$mode"
		echo "source=$source"
		echo "previous=${previous:-}"
		echo "virtual_size=$(qemu-img info -U "$work/disk.qcow2" | sed -n 's/^virtual size: \([^(]*\) (.*/\1/p')"
		vm_ssh "$SSH_PORT" '. /etc/os-release; echo "os=$PRETTY_NAME"; echo "kernel=$(apk info -v 2>/dev/null | grep -E "^linux-(postmarketos|lts|virt|edge|stable)" | tr "\n" " ")(booted: $(uname -r); the upgrade may install a newer one)"
			echo "repositories=$(grep -v "^#" /etc/apk/repositories | tr "\n" " ")"
			echo "jack=$(cat /opt/jack/.apk 2>/dev/null)"
			echo "pytest=$(~/zyntest-venv/bin/python3 -m pytest --version 2>&1 | head -n 1)"'
		echo "zynthian_ui_files_matching=${ref_line# }  (the package's .py files in REF's tree with the same git blob: count/total)"
		echo "zynthian_packages="
		grep -E '^(zynthian|postmarketos-ui-zynthian)' "$work/packages" | sed 's/^/  /'
	} > "$work/info"
	rm -f "$work/blobs"
}

# The prepared disk to $base_dir/$version.qcow2 (read-only), metadata next to it, base-current
publish() {
	src=$1
	dst=$base_dir/$version.qcow2
	mv "$src" "$dst.tmp"
	chmod a-w "$dst.tmp"
	mv "$dst.tmp" "$dst"
	cp "$work/info" "$base_dir/$version.info"
	echo "size_allocated=$(alloc_of "$dst")" >> "$base_dir/$version.info"
	echo "seconds=$(elapsed)" >> "$base_dir/$version.info"
	cp "$work/packages" "$base_dir/$version.packages"
	chmod a-w "$base_dir/$version.info" "$base_dir/$version.packages"
	ln -sfn "$version.qcow2" "$base_dir/.base-current.tmp"
	mv -Tf "$base_dir/.base-current.tmp" "$current"
	rm -rf "$work"
	step "$dst ($(alloc_of "$dst")), base-current -> $version"
}

# Every file the qcow2 files under $vm_root reference (backing chains), resolved, once per reference
referenced() {
	for f in "$vm_root"/*/*.qcow2 "$vm_root"/*/*/*.qcow2; do
		[ -f "$f" ] || continue
		case $f in "$base_dir"/zynthian-base-*.qcow2) continue ;; esac
		qemu-img info -U --backing-chain --output=json "$f" 2>/dev/null |
			sed -n 's/^ *"full-backing-filename": *"\(.*\)",*$/\1/p'
	done | while read -r b; do readlink -f "$b"; done | sort
}
# Versions that reference other versions (-C refreshes)
referenced_by_versions() {
	for f in "$base_dir"/zynthian-base-*.qcow2; do
		[ -f "$f" ] || continue
		b=$(backing_of "$f")
		[ -z "$b" ] || readlink -f "$b"
	done | sort -u
}

t_start=$(date +%s)
case $cmd in
	create)
		lock
		mode=create previous=
		if [ -z "$image" ]; then
			step "the newest release image (run_qemu.sh -F)"
			image=$("$tools_dir/run_qemu.sh" --distro nura -F 2>/dev/null | tail -n 1)
			[ -f "$image" ] || die "no image downloaded"
		fi
		version=$(new_version)
		source="$image ($(date -r "$image" -Iseconds), sha256 $(sha256sum "$image" | cut -c1-16))"
		step "$version from $image"
		zstd -d -q -f "$image" -o "$work/raw.img"
		qemu-img convert -f raw -O qcow2 "$work/raw.img" "$work/disk.qcow2"
		rm -f "$work/raw.img"
		qemu-img resize -q "$work/disk.qcow2" "$size"
		prepare
		# A second boot as an overlay of the first (the upgraded kernel, the setup checked again),
		# then flattened: the guest's trims of the first boot didn't free clusters in the
		# standalone file (5.1 GB), the overlay's do (3.8 GB)
		step "second boot"
		mv "$work/disk.qcow2" "$work/first.qcow2"
		qemu-img create -q -f qcow2 -b "$work/first.qcow2" -F qcow2 "$work/disk.qcow2"
		prepare
		step "flattening into a standalone file"
		qemu-img convert -O qcow2 "$work/disk.qcow2" "$work/flat.qcow2"
		publish "$work/flat.qcow2"
		;;
	refresh)
		lock
		[ -e "$current" ] || die "no base-current: vm_base.sh --distro nura create"
		mode=refresh previous=$(readlink -f "$current")
		version=$(new_version)
		source=$(sed -n 's/^source=//p' "${previous%.qcow2}.info" 2>/dev/null)
		step "$version from $(basename "$previous")"
		qemu-img create -q -f qcow2 -b "$previous" -F qcow2 "$work/disk.qcow2"
		prepare
		if [ $cow = 1 ]; then
			mode=refresh-cow
			publish "$work/disk.qcow2"
		else
			step "flattening into a standalone file"
			qemu-img convert -O qcow2 "$work/disk.qcow2" "$work/flat.qcow2"
			publish "$work/flat.qcow2"
		fi
		;;
	list)
		refs=$( { referenced; referenced_by_versions; } )
		cur=$(readlink -f "$current" 2>/dev/null || true)
		printf '%-2s %-28s %7s  %-40s %s\n' "" VERSION SIZE ZYNTHIAN-UI OVERLAYS
		for f in "$base_dir"/zynthian-base-*.qcow2; do
			[ -f "$f" ] || continue
			mark=
			[ "$f" != "$cur" ] || mark='*'
			ui=$(sed -n 's/^  \(zynthian-ui-[0-9][^ ]*\)$/\1/p' "${f%.qcow2}.info" 2>/dev/null | head -n 1)
			n=$(echo "$refs" | grep -cxF "$f" || true)
			printf '%-2s %-28s %7s  %-40s %s\n' "$mark" "$(basename "$f" .qcow2)" "$(alloc_of "$f")" "${ui:-?}" "$n"
		done
		echo "(* base-current; OVERLAYS: files whose backing file it is)"
		;;
	path)
		[ -e "$current" ] || die "no base-current: vm_base.sh --distro nura create"
		readlink -f "$current"
		;;
	info)
		if [ $# -ge 1 ]; then f=$base_dir/${1%.qcow2}.info; else f=$(readlink -f "$current"); f=${f%.qcow2}.info; fi
		[ -f "$f" ] || die "no $f"
		cat "$f"
		;;
	gc)
		refs=$( { referenced; referenced_by_versions; } )
		cur=$(readlink -f "$current" 2>/dev/null || true)
		found=0
		for f in "$base_dir"/zynthian-base-*.qcow2; do
			[ -f "$f" ] || continue
			[ "$f" != "$cur" ] || continue
			! echo "$refs" | grep -qxF "$f" || continue
			found=1
			if [ $force = 1 ]; then
				rm -f "$f" "${f%.qcow2}.info" "${f%.qcow2}.packages"
				echo "deleted $(basename "$f")"
			else
				echo "unreferenced: $(basename "$f") ($(alloc_of "$f")); vm_base.sh --distro nura -f gc deletes it"
			fi
		done
		[ $found = 1 ] || echo "nothing to delete (every version is base-current or referenced)"
		;;
	*) usage 1 ;;
esac
