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
bash "$here/prepare-owly.sh" "$work/owly"
cp -R "$here/daemon" "$work/owly/crates/plc110-daemon"
cp "$here/Cargo.lock" "$work/owly/Cargo.lock"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$tool/aarch64-linux-android35-clang"
export CC_aarch64_linux_android="$tool/aarch64-linux-android35-clang"
export AR_aarch64_linux_android="$tool/llvm-ar"
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-awdl --lib --features driver,plc110-data-probe,plc110-directed-mdns,plc110-data-probe
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-radio --lib monitor_tests
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p owly-airdrop --lib --features mdns
cargo test --manifest-path "$work/owly/Cargo.toml" --locked -p plc110-daemon
cargo build --manifest-path "$work/owly/Cargo.toml" --locked --release --target aarch64-linux-android -p plc110-daemon
cp "$work/owly/target/aarch64-linux-android/release/plc110-daemon" "$output/plc110-owly"
"$tool/aarch64-linux-android35-clang" -O2 -fPIE -pie "$here/speed-vcmd.c" -o "$output/plc110-speed-vcmd"
(cd "$output" && sha256sum plc110-owly plc110-speed-vcmd > SHA256SUMS)
