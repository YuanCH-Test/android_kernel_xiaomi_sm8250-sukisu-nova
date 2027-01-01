#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0
# Build SukiSU Nova + SUSFS v2.4.0 + KernelPatch/KPM for Redmi K40 (alioth).
#
# Inputs (environment):
#   SUPERKEY  KernelPatch superkey (default AliothKp2026)
#   JOBS      parallel jobs (default 4)
#   OUT       output directory (default: <repo>/../out-alioth-sukisu)
#   WORK      cache/download directory (default: <repo>/../work-alioth-sukisu)
set -euo pipefail

src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
work=${WORK:-"$src/../work-alioth-sukisu"}
out=${OUT:-"$src/../out-alioth-sukisu"}
superkey=${SUPERKEY:-AliothKp2026}
jobs=${JOBS:-4}
tc=${TC:-"$work/clang-r596125"}

SUKISU_URL=https://git.nya.shirkneko.top:20003/ShirkNeko/SukiSU/archive/c776d8abddc2e67a4cfed5f2b6acff0f6869ada1.tar.gz
SUKISU_SHA=812ca7aa9c18d211a081d9cede505249456d2ad25f4e8495da9a094dcbb11b13
SUKISU_SIZE=257490
CLANG_URL=https://github.com/bachnxuan/aosp_clang_mirror/releases/download/clang-r596125-15071444/clang-r596125.tar.gz
CLANG_SHA=f8019028220eedf61f4bafd62452cdad4624a8b9e954e2470e6b59fa417a457c
CLANG_SIZE=1090971911
KP_URL=https://codeload.github.com/SukiSU-Nova/SukiSU_KernelPatch_patch/tar.gz/1c5b608916357ac86a94cc736e235db1fac4a29d
KP_SHA=8ebdc05da8ae59cdbc75fedf3e722b70d94306c111e40eca8347c40a9d6ff2ca
KP_SIZE=609897
ARM_TC_URL=https://armkeil.blob.core.windows.net/developer/Files/downloads/gnu/12.2.rel1/binrel/arm-gnu-toolchain-12.2.rel1-x86_64-aarch64-none-elf.tar.xz
ARM_TC_SIZE=117088376
AK3_URL=https://github.com/TxGoldenstar/android_kernel_xiaomi_sm8250-bakasu/releases/download/astrology-4.19.325-20261220-test1/Astrology-alioth-20261220-AK3-TEST.zip
AK3_SHA=fecbfe820f34e1291b47327ec03930ccd9d02906a1e8387c3a03240aae5a0b63
AK3_SIZE=22827932

msg() { printf '\n==> %s\n' "$*"; }
die() { printf '\n!! %s\n' "$*" >&2; exit 1; }

[[ $jobs =~ ^[1-9][0-9]*$ ]] || die "JOBS must be a positive integer"
[[ ${#superkey} -le 63 && -n $superkey ]] || die "SUPERKEY must be 1..63 characters"
mkdir -p "$work" "$out"

fetch() {
	local url=$1 dest=$2 sha=${3:-} size=${4:-0}
	if [[ -f $dest ]]; then
		if [[ -n $sha ]] && [[ $(sha256sum "$dest" | cut -d' ' -f1) == "$sha" ]]; then
			return 0
		fi
	fi
	msg "download $(basename "$dest")"
	rm -f "$dest.part"
	curl --fail --location --retry 5 --retry-delay 3 --connect-timeout 30 \
		--max-time 5400 --silent --show-error --output "$dest.part" "$url"
	if [[ $size -gt 0 ]]; then
		actual=$(stat -c %s "$dest.part")
		[[ $actual -eq $size ]] || die "$(basename "$dest"): size $actual != $size"
	fi
	if [[ -n $sha ]]; then
		actual=$(sha256sum "$dest.part" | cut -d' ' -f1)
		[[ $actual == "$sha" ]] || die "$(basename "$dest"): sha256 $actual != $sha"
	fi
	mv -f "$dest.part" "$dest"
}

msg "prepare Android Clang r596125 (22.0.2)"
fetch "$CLANG_URL" "$work/clang.tar.gz" "$CLANG_SHA" "$CLANG_SIZE"
if [[ ! -x $tc/bin/clang ]]; then
	rm -rf "$tc"
	mkdir -p "$tc"
	tar -xzf "$work/clang.tar.gz" -C "$tc"
fi
export PATH="$tc/bin:$PATH"
export LD_LIBRARY_PATH="$tc/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
compiler=$(clang --version)
[[ $compiler == *r596125* && $compiler == *'22.0.2'* ]] || die "unexpected clang: $compiler"
printf '%s\n' "$compiler"

msg "install SukiSU Nova 3.0.1 (UAPI 7) kernel source"
fetch "$SUKISU_URL" "$work/sukisu.tar.gz" "$SUKISU_SHA" "$SUKISU_SIZE"
rm -rf "$src/KernelSU"
mkdir -p "$src/KernelSU"
tar -xzf "$work/sukisu.tar.gz" -C "$src/KernelSU" --strip-components=1
[[ -f $src/KernelSU/kernel/Makefile && -f $src/KernelSU/kernel/Kconfig && -f $src/KernelSU/kernel/kbuild-config/version.mk ]] || die "bad SukiSU archive layout"
[[ -L $src/drivers/kernelsu ]] || ln -sfn ../KernelSU/kernel "$src/drivers/kernelsu"
[[ $(readlink -f "$src/drivers/kernelsu") == "$src/KernelSU/kernel" ]] || die "drivers/kernelsu symlink is wrong"

msg "apply SukiSU 4.19 / alioth source patches"
apply_patch() {
	local patch=$1
	shift
	git -C "$src" apply --check "$@" "$src/scripts/astrology/patches/$patch"
	git -C "$src" apply "$@" "$src/scripts/astrology/patches/$patch"
	printf 'applied %s\n' "$patch"
}
apply_patch sukisu-builtin-4.19-compat.patch --directory=KernelSU
apply_patch selinux-hide-sukisu-builtin-4.19.patch --directory=KernelSU
apply_patch selinux-hide-kernel-4.19.patch
apply_patch alioth-4.19-sys-read.patch
python3 "$src/scripts/astrology/alioth-sukisu-patches.py" "$src"

msg "configure kernel"
export ARCH=arm64 SUBARCH=arm64 LOCALVERSION="" LC_ALL=C
unset KCONFIG_CONFIG KBUILD_OUTPUT
export KBUILD_BUILD_USER=Astrology KBUILD_BUILD_HOST=alioth
rm -rf "$out"
mkdir -p "$out"
cfg=arch/arm64/configs/vendor
scripts/kconfig/merge_config.sh -m -O "$out" "$cfg"/kona-perf_defconfig \
	"$cfg"/xiaomi/sm8250-common.config "$cfg"/xiaomi/alioth.config "$cfg"/xiaomi/astrology.config

make_args=(O="$out" ARCH=arm64 LLVM=1 LLVM_IAS=1 CC=clang LD=ld.lld AR=llvm-ar
	AS=llvm-as NM=llvm-nm STRIP=llvm-strip OBJCOPY=llvm-objcopy
	OBJDUMP=llvm-objdump READELF=llvm-readelf HOSTCC=clang HOSTCXX=clang++
	HOSTLD=ld.lld HOSTAR=llvm-ar CROSS_COMPILE=aarch64-linux-gnu-
	CROSS_COMPILE_ARM32=arm-linux-gnueabi- CLANG_TRIPLE=aarch64-linux-gnu-)
make "${make_args[@]}" olddefconfig

for opt in MACH_XIAOMI_ALIOTH KSU KSU_SUSFS KSU_SUSFS_INLINE_HOOK KPM \
	KSU_HEURISTIC_IN_TREE_BUILD KSU_LSM_SECURITY_HOOKS KALLSYMS KALLSYMS_ALL \
	THINLTO LTO_CLANG CFI_CLANG SECURITY_SELINUX STACKPROTECTOR_STRONG \
	KSU_SUSFS_PRIORITY_UID_FILTER KSU_SELINUX_HIDE_4_19; do
	grep -Fxq "CONFIG_$opt=y" "$out/.config" || die "missing CONFIG_$opt=y"
done
grep -Fxq '# CONFIG_KSU_SUSFS_HIDE_KSU_SUSFS_SYMBOLS is not set' "$out/.config" || die "ksu symbol hiding still enabled"
grep -Fxq 'CONFIG_LOCALVERSION="-Astrology"' "$out/.config" || die "unexpected LOCALVERSION"
grep -Fxq 'CONFIG_FRAME_WARN=4096' "$out/.config" || die "unexpected FRAME_WARN"

msg "build Image (-j$jobs, ThinLTO + CFI)"
mkdir -p "$out/arch/arm64/boot/dts"
set -o pipefail
make -j"$jobs" "${make_args[@]}" Image 2>&1 | tee "$out/build.log"

release=$(cat "$out/include/config/kernel.release")
[[ $release == 4.19.325-cip136-st20-Astrology ]] || die "unexpected kernel release: $release"
msg "verify Image"
python3 "$src/scripts/astrology/check-alioth-sukisu-image.py" "$out/arch/arm64/boot/Image" "$out/.config"
cp -f "$out/arch/arm64/boot/Image" "$out/Image"
cp -f "$out/.config" "$out/build.config"

msg "prepare KernelPatch 0.14.0 (SukiSU fork)"
fetch "$KP_URL" "$work/kp.tar.gz" "$KP_SHA" "$KP_SIZE"
rm -rf "$work/kp"
mkdir -p "$work/kp"
tar -xzf "$work/kp.tar.gz" -C "$work/kp" --strip-components=1
[[ -f $work/kp/kernel/Makefile && -f $work/kp/tools/Makefile ]] || die "bad KernelPatch layout"

msg "prepare bare-metal aarch64 toolchain"
fetch "$ARM_TC_URL" "$work/arm-gnu-toolchain.tar.xz" "" "$ARM_TC_SIZE"
if [[ ! -x $work/arm-tc/bin/aarch64-none-elf-gcc ]]; then
	rm -rf "$work/arm-tc"
	mkdir -p "$work/arm-tc"
	tar -xJf "$work/arm-gnu-toolchain.tar.xz" -C "$work/arm-tc" --strip-components=1
fi
TC_ELF="$work/arm-tc/bin/aarch64-none-elf-"
"${TC_ELF}gcc" --version | head -n 1

msg "build kpimg"
make -C "$work/kp/kernel" clean >/dev/null 2>&1 || true
make -C "$work/kp/kernel" TARGET_COMPILE="$TC_ELF" ANDROID=1 -j"$jobs"
[[ -s $work/kp/kernel/kpimg ]] || die "kpimg build failed"

msg "build kptools"
make -C "$work/kp/tools" clean >/dev/null 2>&1 || true
make -C "$work/kp/tools" -j"$jobs"
[[ -x $work/kp/tools/kptools ]] || die "kptools build failed"

msg "inject KernelPatch into Image"
"$work/kp/tools/kptools" -p -i "$out/arch/arm64/boot/Image" -k "$work/kp/kernel/kpimg" \
	--skey-fd 3 -o "$out/Image-kp" 3<<<"$superkey"
"$work/kp/tools/kptools" -l -i "$out/Image-kp" > "$out/kernelpatch-info.txt"
grep -Fxq 'patched=true' "$out/kernelpatch-info.txt" || die "Image-kp is not patched"
grep -q '^version=0x' "$out/kernelpatch-info.txt" || die "missing KernelPatch version in list output"
printf '%s\n' "superkey length: ${#superkey} (value not logged)"

msg "package AnyKernel3"
fetch "$AK3_URL" "$work/upstream-ak3.zip" "$AK3_SHA" "$AK3_SIZE"
rm -rf "$work/ak3"
mkdir -p "$work/ak3"
unzip -q "$work/upstream-ak3.zip" -d "$work/ak3"
cp -f "$out/Image-kp" "$work/ak3/Image"
python3 - "$work/ak3/anykernel.sh" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
s = p.read_text(encoding='utf-8')
old = 'kernel.string=Astrology TEST 20261220 | alioth | 4.19.325-cip136-st20 | BakaSU 35341 + SUSFS v2.4.0'
new = 'kernel.string=Astrology 20270101 v7.2 | alioth | 4.19.325-cip136-st20 | SukiSU-Nova 3.0.1 (UAPI 7) #4128 + SUSFS v2.4.0 + KPM (KP 0.14.0)'
if old not in s:
    raise SystemExit('anykernel.sh kernel.string not found')
p.write_text(s.replace(old, new, 1), encoding='utf-8', newline='\n')
print('kernel.string updated')
PY
chmod +x "$work/ak3/anykernel.sh" "$work/ak3"/tools/* "$work/ak3"/META-INF/com/google/android/update-binary
rm -f "$out/Astrology-alioth-sukisu-nova-susfs-kpm-v7.2-AK3.zip"
(cd "$work/ak3" && zip -q -r -y "$out/Astrology-alioth-sukisu-nova-susfs-kpm-v7.2-AK3.zip" . -x '.*')

msg "checksums"
ak3="$out/Astrology-alioth-sukisu-nova-susfs-kpm-v7.2-AK3.zip"
for f in "$out/Image" "$out/Image-kp" "$ak3" "$out/build.config" "$out/kernelpatch-info.txt"; do
	[[ -s $f ]] || die "missing output: $f"
done
(
	cd "$out"
	sha256sum Image Image-kp Astrology-alioth-sukisu-nova-susfs-kpm-v7.2-AK3.zip build.config kernelpatch-info.txt > SHA256SUMS
	sha256sum Astrology-alioth-sukisu-nova-susfs-kpm-v7.2-AK3.zip > SHA256SUMS.release
)
cat "$out/SHA256SUMS"
printf '\nKernel release: %s\n' "$release"
ls -l "$out"/Image "$out"/Image-kp "$out"/*.zip
