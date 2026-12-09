#!/usr/bin/env bash
# Install the Node.js that builds and tests the UI (Stage 9a) into DIR, checked against its pinned SHA-256, and print
# its bin directory. CI uses it, so no third-party action is needed; a Mac gets Node from Homebrew (make bootstrap).
#
#     tools/install_node.sh DIR >> "$GITHUB_PATH"
set -euo pipefail
VERSION=26.14.0 # the active LTS line tools/versions.lock pins (node_major)
SHA256_LINUX_X64=9d71dc178e15eb59247e7acfc863b1ad501d0c8feffbec81ff775d43cfb0e8f1 # from nodejs.org's SHASUMS256.txt
dest=${1:?usage: install_node.sh DIR}
archive="node-v$VERSION-linux-x64.tar.xz"
mkdir -p "$dest"
curl -fsSL --retry 3 -o "$dest/$archive" "https://nodejs.org/dist/v$VERSION/$archive"
echo "$SHA256_LINUX_X64  $dest/$archive" | sha256sum -c - >&2
tar -xJf "$dest/$archive" -C "$dest"
echo "$dest/node-v$VERSION-linux-x64/bin"
