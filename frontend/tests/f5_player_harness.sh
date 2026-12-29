#!/usr/bin/env sh
# Compiles lib/voice/player.ts + audio.ts and runs the TtsPlayer harness with a fake AudioContext.
set -e
cd "$(dirname "$0")/.."
OUT=$(mktemp -d)
npx tsc --target ES2022 --module ESNext --lib ES2022,DOM --skipLibCheck --outDir "$OUT" src/lib/voice/player.ts src/lib/voice/audio.ts
sed -i.bak 's#from "./audio"#from "./audio.js"#' "$OUT/player.js"
PLAYER_JS="$OUT/player.js" node tests/f5_player_harness.mjs
