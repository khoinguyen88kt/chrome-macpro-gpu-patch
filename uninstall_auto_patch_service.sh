#!/usr/bin/env bash
# Uninstall LaunchAgent auto-patch service and installed runtime files
set -e

PLIST_NAME="io.github.chrome-macpro-gpu-patch.plist"
TARGET_PLIST="$HOME/Library/LaunchAgents/$PLIST_NAME"
RUNNER_SCRIPT="$HOME/.local/bin/chrome-macpro-gpu-patch-runner.sh"
INSTALL_DIR="$HOME/.local/share/chrome-macpro-gpu-patch"
CACHE_DIR="$HOME/.cache/chrome-macpro-gpu-patch"
REMOVED_ANY=0

if [ -f "$TARGET_PLIST" ]; then
    launchctl bootout "gui/$(id -u)" "$TARGET_PLIST" 2>/dev/null || \
        launchctl unload "$TARGET_PLIST" 2>/dev/null || true
    rm -f "$TARGET_PLIST"
    echo "[+] Removed LaunchAgent: $TARGET_PLIST"
    REMOVED_ANY=1
fi

if [ -f "/tmp/$PLIST_NAME.bak" ]; then
    rm -f "/tmp/$PLIST_NAME.bak"
fi

if [ -f "$RUNNER_SCRIPT" ]; then
    rm -f "$RUNNER_SCRIPT"
    echo "[+] Removed runner script: $RUNNER_SCRIPT"
    REMOVED_ANY=1
fi

if [ -d "$INSTALL_DIR" ]; then
    rm -rf "$INSTALL_DIR"
    echo "[+] Removed installed runtime: $INSTALL_DIR"
    REMOVED_ANY=1
fi

if [ -d "$CACHE_DIR" ]; then
    rm -rf "$CACHE_DIR"
    echo "[+] Removed auto-patch cache: $CACHE_DIR"
    REMOVED_ANY=1
fi

if [ "$REMOVED_ANY" -eq 1 ]; then
    echo "[+] Auto-patch service stopped and uninstalled."
else
    echo "[!] Auto-patch service is not currently installed."
fi
