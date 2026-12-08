#!/bin/sh
# Builds the npm package @ensomi/runtime in js/: the Wasm binding of the chart generator into js/pkg, and copies
# of the resampler tables and the licence (all ignored by git). Then `cd js && npm pack` packs it.
# Needs Rust with the wasm32-unknown-unknown target and wasm-bindgen-cli 0.2.129 (cargo install wasm-bindgen-cli --version 0.2.129).
# Run from the repository root. --experimental-reset-state-function exports __wbg_reset_state, with which the JavaScript
# API replaces the core's instance after a trap (js/src/core.js). The core is built with simd128 (WebAssembly SIMD:
# Chrome 91, Firefox 89, Safari 16.4, as onnxruntime-web's Wasm needs), with which resampling takes a fifth less time.
set -e
if [ -n "${CARGO_TARGET_DIR:-}" ]; then
  target_dir="$CARGO_TARGET_DIR"
else
  base_target_dir=$(cargo metadata --format-version 1 --no-deps | python3 -c 'import json,sys; print(json.load(sys.stdin)["target_directory"])')
  target_dir="$base_target_dir/generate"
fi
CARGO_TARGET_DIR="$target_dir" RUSTFLAGS="${RUSTFLAGS:-} -C target-feature=+simd128" cargo build --release --target wasm32-unknown-unknown -p ensomi-generate-wasm
wasm-bindgen --target web --experimental-reset-state-function --out-dir js/pkg "$target_dir/wasm32-unknown-unknown/release/ensomi_generate_wasm.wasm"
rm -rf js/resampler js/licenses
cp -R assets/resampler js/resampler
mkdir -p js/licenses
cp -R licenses/symphonia js/licenses/symphonia
cp LICENSE js/LICENSE
cp NOTICE js/NOTICE
