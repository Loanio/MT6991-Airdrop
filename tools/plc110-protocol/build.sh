#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
output="${1:?Provide an output directory}"
mkdir -p "$output"
output="$(cd "$output" && pwd)"
ndk="${ANDROID_NDK_HOME:-${ANDROID_NDK_ROOT:-}}"
test -n "$ndk"
tool="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"
test -x "$tool/aarch64-linux-android35-clang"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
git clone --quiet --no-checkout "${PLC110_UPSTREAM:-https://github.com/t4t5/owly.git}" "$work/owly"
git -C "$work/owly" checkout --quiet --detach 0f2ca4087e6d938d823e76c856fcd04d0a0162b6
git -C "$work/owly" apply --check "$here/owly.patch"
git -C "$work/owly" apply "$here/owly.patch"
git -C "$work/owly" apply --check "$here/qos-data.patch"
git -C "$work/owly" apply "$here/qos-data.patch"
git -C "$work/owly" apply --check "$here/service-advertisement.patch"
git -C "$work/owly" apply "$here/service-advertisement.patch"
git -C "$work/owly" apply --check "$here/ht-capabilities.patch"
git -C "$work/owly" apply "$here/ht-capabilities.patch"
git -C "$work/owly" apply --check "$here/monitor-diagnostics.patch"
git -C "$work/owly" apply "$here/monitor-diagnostics.patch"
git -C "$work/owly" apply --check "$here/sender-stages.patch"
git -C "$work/owly" apply "$here/sender-stages.patch"
git -C "$work/owly" apply --check "$here/host-header.patch"
git -C "$work/owly" apply "$here/host-header.patch"
git -C "$work/owly" apply --check "$here/upload-total.patch"
git -C "$work/owly" apply "$here/upload-total.patch"
git -C "$work/owly" apply --check "$here/discovery-segments.patch"
git -C "$work/owly" apply "$here/discovery-segments.patch"
git -C "$work/owly" apply --check "$here/identity-advertisement.patch"
git -C "$work/owly" apply "$here/identity-advertisement.patch"
git -C "$work/owly" apply --check "$here/refresh-discovery.patch"
git -C "$work/owly" apply "$here/refresh-discovery.patch"
git -C "$work/owly" apply --check "$here/paced-transmissions.patch"
git -C "$work/owly" apply "$here/paced-transmissions.patch"
git -C "$work/owly" apply --check "$here/directed-mdns.patch"
git -C "$work/owly" apply "$here/directed-mdns.patch"
cp -R "$here/daemon" "$work/owly/crates/plc110-daemon"
cp "$here/Cargo.lock" "$work/owly/Cargo.lock"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$tool/aarch64-linux-android35-clang"
export CC_aarch64_linux_android="$tool/aarch64-linux-android35-clang"
export AR_aarch64_linux_android="$tool/llvm-ar"
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-awdl --lib --features plc110-directed-mdns
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-radio --lib monitor_tests
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-airdrop --lib
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p plc110-daemon
cargo build --manifest-path "$work/owly/Cargo.toml" --locked --release --target aarch64-linux-android -p plc110-daemon
cp "$work/owly/target/aarch64-linux-android/release/plc110-daemon" "$output/plc110-owly"
"$tool/aarch64-linux-android35-clang" -O2 -fPIE -pie "$here/speed-vcmd.c" -o "$output/plc110-speed-vcmd"
(cd "$output" && sha256sum plc110-owly plc110-speed-vcmd > SHA256SUMS)
