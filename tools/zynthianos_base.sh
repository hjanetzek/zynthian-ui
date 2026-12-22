#!/bin/sh
usage_text='The ZynthianOS base: read-only qcow2 versions of upstream'"'"'s virtual zynthian (the fixed VM
of tools/zynthianos_vm.sh setup, on tomita) that ZynthianOS test VMs start from as copy-on-write
overlays (tools/vm_new.sh --distro zynthianos NAME; docs/zynthianos-vm.md "Base and overlays").
Called by tools/vm_base.sh --distro zynthianos.

Usage: vm_base.sh --distro zynthianos [options] COMMAND

  create     a new version from a built disk (default: the fixed VM'"'"'s zos-built.img; -i):
             converted to qcow2, then as refresh (booted with its cloud-init seed once,
             cloud-init then disabled: the overlays have no seed)
  refresh    a new version from base-current: booted as an overlay, upstream'"'"'s update
             (zynthianos_vm.sh update: update_zynthian.sh on the repositories'"'"' branches, tomita),
             reboot, the test venv and tests/native/build (setup-tests), metadata, cleaned,
             powered off, flattened into a standalone file; base-current points to it. Existing
             overlays keep their version
  list       the versions: size, zynthian-ui commit, overlays using each (* base-current)
  info [V]   the metadata of base-current (or version V): the repositories'"'"' branches and commits
  path       base-current'"'"'s version file
  gc         the versions no overlay references and that aren'"'"'t base-current: listed; -f deletes

  -i IMAGE   create: this raw or qcow2 disk (a built ZynthianOS VM'"'"'s; its directory'"'"'s seed.img
             is used for the first boot when there is one)
  -f         gc: delete (default: only list)

Directory: $ZYN_VM_BASE/zynthianos-base: zynthianos-base-YYYYMMDD[-N].qcow2, .info, .packages
(dpkg), base-current. While create/refresh run, the VM is $ZYN_VM_BASE/zynthianos-base-work
(headless, 4 CPUs, 6G, free ports as vm_new.sh; its log there).

Who refreshes, and when: the main session, not agents: when upstream'"'"'s tomita moved (weekly or
before a round of upstream fixes), then gc. Agents only make overlays (tools/vm_new.sh --distro
zynthianos NAME). The fixed VM ($ZYN_VM_BASE/zynthianos-x86) stays the user'"'"'s; create only
reads its zos-built.img (written only by its setup).'
set -eu
export LC_ALL=C
tools_dir=$(cd "$(dirname "$0")" && pwd)
. "$tools_dir/vm_common.sh"

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

image= force=0
while getopts i:fh opt; do
	case $opt in
		i) image=$OPTARG ;;
		f) force=1 ;;
		h) usage ;;
		*) usage 1 ;;
	esac
done
shift $((OPTIND - 1))
[ $# -ge 1 ] || usage 1
cmd=$1
shift
check_root
need_qemu_img
base_dir=$zos_base_dir current=$zos_current
mkdir -p "$base_dir"
work=$vm_root/zynthianos-base-work
zvm() { "$tools_dir/zynthianos_vm.sh" -d "$work" "$@"; }

# A version name is never used twice, also after gc deleted it (overlays and .info name their base
# by it): $base_dir/.versions lists every name handed out
new_version() {
	v=zynthianos-base-$(date +%Y%m%d)
	n=1
	while [ -e "$base_dir/$v.qcow2" ] || grep -qsx "$v" "$base_dir/.versions"; do
		n=$((n + 1))
		v=zynthianos-base-$(date +%Y%m%d)-$n
	done
	echo "$v" >> "$base_dir/.versions"
	echo "$v"
}

lock() {
	exec 9>"$base_dir/.lock"
	flock -n 9 || die "another vm_base.sh --distro zynthianos create/refresh runs"
	[ -z "$(vm_pid "$work")" ] || die "$work runs (a vm_base.sh left over?): tools/zynthianos_vm.sh -d $work stop"
	rm -rf "$work"
	mkdir -p "$work"
}

elapsed() { echo $(( $(date +%s) - t_start )); }
step() { echo "[$(elapsed) s] $*"; }

# The work VM ($work/disk.qcow2, an overlay of $1): boot, update, test setup, metadata, power off
prepare() {
	qemu-img create -q -f qcow2 -b "$1" -F qcow2 "$work/disk.qcow2"
	pick_zos_ports "$work"
	BASE=$1 CREATED= OWNER=vm-base
	zos_env_write "$work"
	echo "the ZynthianOS base's work VM (tools/vm_base.sh --distro zynthianos create/refresh)" > "$work/purpose"
	step "booting (SSH $SSH_PORT; log $work/serial.log)"
	zvm -c 4 -m 6G start
	# Without a seed (the overlays), cloud-init would find no datasource, take the VM for a new
	# instance and run its per-instance modules again (host keys, users, root's authorized_keys):
	# disabled; what it set up stays (hostname, the netplan file, root's key, snd-dummy)
	zvm ssh 'cloud-init status --wait >/dev/null 2>&1; touch /etc/cloud/cloud-init.disabled'
	# The key of whoever refreshes (the original one is in root's authorized_keys already)
	for k in "$HOME/.ssh/id_ed25519.pub" "$HOME/.ssh/id_rsa.pub"; do
		[ -f "$k" ] || continue
		key=$(cat "$k")
		zvm ssh "grep -qxF '$key' /root/.ssh/authorized_keys || echo '$key' >> /root/.ssh/authorized_keys"
	done
	zvm wait 600 > /dev/null
	step "upstream's update (log $work/update.log)"
	zvm update | tee "$work/update.out" || step "update_zynthian.sh failed (see $work/update.log); going on with what it did"
	step "test venv, xvfb, tests/native/build"
	zvm setup-tests
	step "metadata"
	write_info
	step "cleaning up, powering off"
	zvm ssh 'apt-get clean; rm -rf /root/.cache/pip /tmp/* /var/tmp/*; journalctl -q --vacuum-time=1s >/dev/null 2>&1
		rm -f /root/.bash_history; fstrim -a >/dev/null 2>&1; sync; true'
	zvm stop > /dev/null
	rm -f "$work/seed.img"
}

write_info() {
	zvm ssh "dpkg-query -W -f '\${Package} \${Version}\n'" > "$work/packages"
	{
		echo "version=$version"
		echo "created=$(date -Iseconds)"
		echo "mode=$mode"
		echo "source=$source"
		echo "previous=${previous:-}"
		echo "virtual_size=$(qemu-img info -U "$work/disk.qcow2" | sed -n 's/^virtual size: \([^(]*\) (.*/\1/p')"
		zvm ssh '. /etc/os-release; echo "os=$PRETTY_NAME"; echo "kernel=$(uname -r)"
			echo "setup=$(cat /root/zynthian-setup/done 2>/dev/null)"
			echo "pytest=$(/zynthian/zynthian-ui/venv/bin/python3 -m pytest --version 2>&1 | head -n 1)"'
		echo "update=$(sed -n 's/^update: \(exit [0-9]*\).*/\1/p' "$work/update.out" | tail -n 1), $(grep -a -c '^WARNING\|ERROR' "$work/update.log" || true) WARNING/ERROR lines ($(grep -a -m1 'Update Complete' "$work/update.log" || echo 'no "Update Complete"'))"
		echo "repositories="
		zvm versions | sed 's/^/  /'
		echo "commits="
		zvm ssh 'for r in /zynthian/zynthian-sys /zynthian/zynthian-ui /zynthian/zyncoder /zynthian/zynthian-webconf /zynthian/zynthian-data /zynthian/zynthian-help; do
				[ -d "$r/.git" ] && echo "  ${r##*/}=$(git -C "$r" rev-parse HEAD)"
			done; true'
	} > "$work/info"
}

publish() {
	dst=$base_dir/$version.qcow2
	step "flattening into a standalone file"
	qemu-img convert -O qcow2 "$work/disk.qcow2" "$dst.tmp"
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

# The base versions the qcow2 files under $vm_root reference (backing chains), resolved
referenced() {
	for f in "$vm_root"/*/*.qcow2; do
		[ -f "$f" ] || continue
		case $f in "$base_dir"/*) continue ;; esac
		qemu-img info -U --backing-chain --output=json "$f" 2>/dev/null |
			sed -n 's/^ *"full-backing-filename": *"\(.*\)",*$/\1/p'
	done | while read -r b; do readlink -f "$b"; done | sort
}

t_start=$(date +%s)
case $cmd in
	create)
		lock
		mode=create previous=
		[ -n "$image" ] || image=$vm_root/zynthianos-x86/zos-built.img
		[ -f "$image" ] || die "no $image (the fixed VM's built disk: tools/zynthianos_vm.sh setup; or -i)"
		version=$(new_version)
		source="$image ($(date -r "$image" -Iseconds))"
		step "$version from $image"
		# (uncompressed: zstd compression halves the file, 12 -> 6.5 GB, but the overlays booted
		# 15-16 s -> 20 s to SSH)
		qemu-img convert -O qcow2 "$image" "$work/src.qcow2"
		step "converted ($(alloc_of "$work/src.qcow2"))"
		[ ! -f "$(dirname "$image")/seed.img" ] || cp "$(dirname "$image")/seed.img" "$work/seed.img"
		prepare "$work/src.qcow2"
		publish
		;;
	refresh)
		lock
		[ -e "$current" ] || die "no base-current: tools/vm_base.sh --distro zynthianos create"
		mode=refresh previous=$(readlink -f "$current")
		version=$(new_version)
		source=$(sed -n 's/^source=//p' "${previous%.qcow2}.info" 2>/dev/null)
		step "$version from $(basename "$previous")"
		prepare "$previous"
		publish
		;;
	list)
		refs=$(referenced)
		cur=$(readlink -f "$current" 2>/dev/null || true)
		printf '%-2s %-30s %7s  %-28s %s\n' "" VERSION SIZE ZYNTHIAN-UI OVERLAYS
		for f in "$base_dir"/zynthianos-base-*.qcow2; do
			[ -f "$f" ] || continue
			mark=
			[ "$f" != "$cur" ] || mark='*'
			ui=$(sed -n 's/^  zynthian-ui  *\([0-9a-f]* [0-9-]*\) \(.*\)$/\1 \2/p' "${f%.qcow2}.info" 2>/dev/null | head -n 1)
			n=$(echo "$refs" | grep -cxF "$f" || true)
			printf '%-2s %-30s %7s  %-28s %s\n' "$mark" "$(basename "$f" .qcow2)" "$(alloc_of "$f")" "${ui:-?}" "$n"
		done
		echo "(* base-current; OVERLAYS: files whose backing file it is)"
		;;
	path)
		[ -e "$current" ] || die "no base-current: tools/vm_base.sh --distro zynthianos create"
		readlink -f "$current"
		;;
	info)
		if [ $# -ge 1 ]; then f=$base_dir/${1%.qcow2}.info; else f=$(readlink -f "$current"); f=${f%.qcow2}.info; fi
		[ -f "$f" ] || die "no $f"
		cat "$f"
		;;
	gc)
		refs=$(referenced)
		cur=$(readlink -f "$current" 2>/dev/null || true)
		found=0
		for f in "$base_dir"/zynthianos-base-*.qcow2; do
			[ -f "$f" ] || continue
			[ "$f" != "$cur" ] || continue
			! echo "$refs" | grep -qxF "$f" || continue
			found=1
			if [ $force = 1 ]; then
				rm -f "$f" "${f%.qcow2}.info" "${f%.qcow2}.packages"
				echo "deleted $(basename "$f")"
			else
				echo "unreferenced: $(basename "$f") ($(alloc_of "$f")); vm_base.sh --distro zynthianos -f gc deletes it"
			fi
		done
		[ $found = 1 ] || echo "nothing to delete (every version is base-current or referenced)"
		;;
	*) usage 1 ;;
esac
