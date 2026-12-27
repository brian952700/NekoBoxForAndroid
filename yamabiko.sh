#!/usr/bin/env bash
set -euo pipefail
root=$PWD
dst="$root/app/src/main"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
curl -fsSL --retry 3 https://codeload.github.com/AFK-in-RL/yamabiko/zip/refs/tags/v313.05 -o source.zip
echo "06837286f145f1f0e8379d3bf352728ca4c2dd66faa92ad7f0ceeaab10bdcf9f  source.zip" | sha256sum -c -
unzip -q source.zip
cd yamabiko-313.05
export GOTOOLCHAIN=go1.27.5
go mod download
mkdir -p "$dst/assets/yamabiko"
cp NOTICE LICENSE "$dst/assets/yamabiko/"
dep=$(go list -m -f '{{.Dir}}' github.com/AFK-in-RL/tsubasa)
cp "$dep/LICENSE" "$dst/assets/yamabiko/TSUBASA-LICENSE"
cp "$dep/NOTICE" "$dst/assets/yamabiko/TSUBASA-NOTICE"
build() {
    mkdir -p "$dst/jniLibs/$1"
    GOOS=android GOARCH="$2" CGO_ENABLED="$3" go build -trimpath -ldflags="-s -w" -o "$dst/jniLibs/$1/libyamabiko.so" ./cmd/yamabiko
}
build arm64-v8a arm64 0
export CC="${ANDROID_NDK_HOME}/toolchains/llvm/prebuilt/linux-x86_64/bin/x86_64-linux-android23-clang"
build x86_64 amd64 1
