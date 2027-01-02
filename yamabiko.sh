#!/usr/bin/env bash
set -euo pipefail
root=$PWD
dst="$root/app/src/main"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
curl -fsSL --retry 3 https://codeload.github.com/AFK-in-RL/yamabiko/zip/refs/tags/v314.75 -o source.zip
echo "9d5acecc6f485ee9b93dea765f5c1494476c0549aa522c1562877dd085c06b74  source.zip" | sha256sum -c -
unzip -q source.zip
cd yamabiko-314.75
export GOTOOLCHAIN=go1.27.5
go mod download
mkdir -p "$dst/assets/yamabiko"
cp NOTICE LICENSE "$dst/assets/yamabiko/"
dep=$(go list -m -f '{{.Dir}}' github.com/AFK-in-RL/tsubasa)
cp "$dep/LICENSE" "$dst/assets/yamabiko/TSUBASA-LICENSE"
cp "$dep/NOTICE" "$dst/assets/yamabiko/TSUBASA-NOTICE"
flags="-s -w -X github.com/AFK-in-RL/tsubasa/version.Version=314.75"
build() {
    mkdir -p "$dst/jniLibs/$1"
    GOOS=android GOARCH="$2" CGO_ENABLED="$3" go build -trimpath -ldflags="$flags" -o "$dst/jniLibs/$1/libyamabiko.so" ./cmd/yamabiko
}
build arm64-v8a arm64 0
tsubasa=$(go list -m -f '{{.Version}}' github.com/AFK-in-RL/tsubasa)
test "$tsubasa" = v1.314.75
go version -m "$dst/jniLibs/arm64-v8a/libyamabiko.so" | grep -F $'github.com/AFK-in-RL/tsubasa\tv1.314.75'
go build -trimpath -ldflags="$flags" -o "$tmp/verify-yamabiko" ./cmd/yamabiko
"$tmp/verify-yamabiko" -version 2>&1 | grep -F 'yamabiko 314.75'
export TSUBASA_PASSWORD="local test only $(openssl rand -hex 12)"
for mode in tls none; do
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
# Send the plain test profile to the upstream in-process HTTP fixture.
go build -trimpath -o "$tmp/trialexit" ./mobile/trial/tool/trialexit
"$tmp/trialexit" -listen 127.0.0.1:32400 -any > "$tmp/exit.log" 2>&1 &
server=$!
"$tmp/verify-yamabiko" -config "$tmp/probe.toml" > "$tmp/client.log" 2>&1 &
client=$!
cleanup_test() {
    kill "$client" "$server" 2>/dev/null || true
    wait "$client" "$server" 2>/dev/null || true
}
trap 'cleanup_test; rm -rf "$tmp"' EXIT
if ! curl -fsS --retry 5 --retry-all-errors --retry-delay 1 --max-time 8 --noproxy "" \
    --socks5-hostname 127.0.0.1:10800 http://203.0.113.5/ -o "$tmp/page"; then
    tail -20 "$tmp/exit.log" "$tmp/client.log"
    exit 1
fi
test "$(wc -c < "$tmp/page")" = 262144
grep -Fq 'the page behind the exit.' "$tmp/page"
echo 'Yamabiko loopback SOCKS5 + Tsubasa transfer OK (256 KiB)'
kill "$client" 2>/dev/null || true
wait "$client" || true
python3 "$root/measure.py" "$tmp/verify-yamabiko" -config "$tmp/probe.toml"
