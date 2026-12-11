#!/bin/sh
# Builds ungive/mediaremote-adapter (BSD-3-Clause) for the macOS agent. Needs git, cmake and Xcode command line tools.
# Usage: build-mediaremote-adapter.sh [dest-dir]
set -eu
TAG=v0.9.1
DEST=${1:-"$HOME/Library/Application Support/commoncinema/mediaremote-adapter"}
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
git clone -q --depth 1 --branch "$TAG" https://github.com/ungive/mediaremote-adapter.git "$TMP/src"
cd "$TMP/src"
build() { cmake -S . -B build -DCMAKE_BUILD_TYPE=Release >/dev/null && cmake --build build >/dev/null; }
if ! build 2>/dev/null; then
  # a newer Command Line Tools SDK than Xcode's linker understands: retry with Xcode's own SDK
  SDK=/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk
  rm -rf build; SDKROOT=$SDK build
fi
mkdir -p "$DEST"
rm -rf "$DEST/MediaRemoteAdapter.framework"
cp -R build/MediaRemoteAdapter.framework "$DEST/"
cp bin/mediaremote-adapter.pl "$DEST/"
echo "installed to $DEST"
