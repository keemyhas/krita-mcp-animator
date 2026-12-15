#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ "$(uname)" == "Darwin" ]]; then
  DEST="$HOME/Library/Application Support/krita/pykrita"
else
  DEST="${XDG_DATA_HOME:-$HOME/.local/share}/krita/pykrita"
fi

mkdir -p "$DEST"
cp "$REPO_DIR/krita_plugin/krita_mcp_bridge.desktop" "$DEST/"
rm -rf "$DEST/krita_mcp_bridge"
cp -R "$REPO_DIR/krita_plugin/krita_mcp_bridge" "$DEST/"

echo "Installed Krita MCP Bridge to: $DEST"
echo "Next: Open Krita -> Settings -> Configure Krita -> Python Plugin Manager -> enable 'Krita MCP Bridge' -> restart Krita."
