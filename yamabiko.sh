#!/usr/bin/env bash
set -euo pipefail
root=$PWD
dst="$root/app/src/main"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
curl -fsSL --retry 3 https://codeload.github.com/AFK-in-RL/yamabiko/zip/refs/tags/v314.72 -o source.zip
echo "246298a6ea05b2763c99b3aed54ac806e8fc58d96150a893e88bc393212de80d  source.zip" | sha256sum -c -
unzip -q source.zip
cd yamabiko-314.72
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
tsubasa=$(go list -m -f '{{.Version}}' github.com/AFK-in-RL/tsubasa)
test "$tsubasa" = v1.314.72
go version -m "$dst/jniLibs/arm64-v8a/libyamabiko.so" | grep -F $'github.com/AFK-in-RL/tsubasa\tv1.314.72'
go build -trimpath -o "$tmp/verify-yamabiko" ./cmd/yamabiko
"$tmp/verify-yamabiko" -version
for mode in none tls; do
    enabled=false
    if [[ $mode == tls ]]; then enabled=true; fi
    cat > "$tmp/probe.toml" <<EOF
server = "127.0.0.1:32400"
socks-listen = "127.0.0.1:10800"
transport = "udp"
[obfs]
enabled = $enabled
prefix = "$mode"
[fec]
enabled = true
[streams]
tcp = true
EOF
    "$tmp/verify-yamabiko" -check -config "$tmp/probe.toml"
done
