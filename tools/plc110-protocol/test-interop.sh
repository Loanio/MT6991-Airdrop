#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
bash "$here/prepare-owly.sh" "$work/owly"
git init --quiet "$work/opairdrop"
git -C "$work/opairdrop" remote add origin https://github.com/cyan-lamp/OPAirDrop.git
git -C "$work/opairdrop" fetch --quiet --depth 1 origin 09266502641ad7f75d3d67c00c3d232e08c6d527
git -C "$work/opairdrop" checkout --quiet --detach FETCH_HEAD
cp -R "$here/interop" "$work/interop"
cargo test --manifest-path "$work/interop/Cargo.toml" -- --test-threads=1
