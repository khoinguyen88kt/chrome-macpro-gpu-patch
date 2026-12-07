#!/usr/bin/env bash
# Complete uninstaller for chrome-macpro-gpu-patch
# - Stops and removes the background LaunchAgent & runner script
# - Restores all patched browsers and opt-in apps (e.g., VS Code, Figma) from backups
# - Optionally cleans up backups, logs, and the LocalCodeSigner certificate

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PLIST_NAME="io.github.chrome-macpro-gpu-patch.plist"
TARGET_PLIST="$HOME/Library/LaunchAgents/$PLIST_NAME"
RUNNER_SCRIPT="$HOME/.local/bin/chrome-macpro-gpu-patch-runner.sh"
INSTALL_DIR="$HOME/.local/share/chrome-macpro-gpu-patch"
CACHE_DIR="$HOME/.cache/chrome-macpro-gpu-patch"
LOG_PATH="$HOME/Library/Logs/chrome_macpro_gpu_patch.log"
BACKUP_DIR="$HOME/.chrome_macpro_backups"

AUTO_YES=0
KEEP_BACKUPS=0
REMOVE_CERT=0
SKIP_RESTORE=0

usage() {
    cat << EOF
Usage: $(basename "$0") [options]

Uninstall chrome-macpro-gpu-patch, stop background auto-patching, and restore patched apps.

Options:
  -y, --yes           Non-interactive mode (auto-confirm removing backups and logs)
  --keep-backups      Keep $BACKUP_DIR after restoring apps
  --remove-cert       Also remove the LocalCodeSigner certificate from login keychain
  --skip-restore      Skip restoring patched apps (only remove service/files)
  -h, --help          Show this help message
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        -y|--yes)
            AUTO_YES=1
            ;;
        --keep-backups)
            KEEP_BACKUPS=1
            ;;
        --remove-cert)
            REMOVE_CERT=1
            ;;
        --skip-restore)
            SKIP_RESTORE=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "[!] Unknown option: $1" >&2
            usage
            exit 1
            ;;
    esac
    shift
done

confirm() {
    local prompt="$1"
    local default="${2:-N}"
    if [ "$AUTO_YES" -eq 1 ]; then
        return 0
    fi
    if [ ! -t 0 ]; then
        return 1
    fi
    local reply
    read -r -p "$prompt " reply
    case "$reply" in
        [yY]|[yY][eE][sS]) return 0 ;;
        *) return 1 ;;
    esac
}

echo "============================================================"
echo " chrome-macpro-gpu-patch Uninstaller"
echo "============================================================"

# 1. Stop and remove LaunchAgent + runner script BEFORE restoring apps
#    so WatchPaths cannot re-patch restored binaries.
echo "[*] Step 1/4: Stopping and removing auto-patch service..."
if [ -f "$TARGET_PLIST" ]; then
    launchctl bootout "gui/$(id -u)" "$TARGET_PLIST" 2>/dev/null || \
        launchctl unload "$TARGET_PLIST" 2>/dev/null || true
    rm -f "$TARGET_PLIST"
    echo "[+] Removed LaunchAgent: $TARGET_PLIST"
else
    echo "[-] LaunchAgent not found (already removed)."
fi

if [ -f "/tmp/$PLIST_NAME.bak" ]; then
    rm -f "/tmp/$PLIST_NAME.bak"
fi

if [ -f "$RUNNER_SCRIPT" ]; then
    rm -f "$RUNNER_SCRIPT"
    echo "[+] Removed runner script: $RUNNER_SCRIPT"
fi

if [ -d "$INSTALL_DIR" ] && [ "$INSTALL_DIR" != "$SCRIPT_DIR" ]; then
    rm -rf "$INSTALL_DIR"
    echo "[+] Removed installed runtime: $INSTALL_DIR"
fi

if [ -d "$CACHE_DIR" ]; then
    rm -rf "$CACHE_DIR"
    echo "[+] Removed auto-patch cache: $CACHE_DIR"
fi

# Warn if any legacy manual patch plists exist
LEGACY_PLISTS=()
for p in "$HOME/Library/LaunchAgents"/com.user.patch-*.plist /Library/LaunchDaemons/com.user.patch-*.plist; do
    if [ -f "$p" ]; then
        LEGACY_PLISTS+=("$p")
    fi
done
if [ ${#LEGACY_PLISTS[@]} -gt 0 ]; then
    echo "[!] Note: Found legacy patcher plist(s) from an older setup:"
    for p in "${LEGACY_PLISTS[@]}"; do
        echo "    - $p"
    done
    echo "    If any of those still target your apps, disable/remove them manually (with sudo if in /Library/LaunchDaemons)."
fi

# 2. Restore all patched browsers & opt-in apps
RESTORE_FAILED=0
if [ "$SKIP_RESTORE" -eq 0 ]; then
    echo "[*] Step 2/4: Restoring patched browsers and apps from backup..."
    if [ -f "$SCRIPT_DIR/patch.py" ]; then
        /usr/bin/python3 -c '
import os, sys
sys.path.insert(0, "'"$SCRIPT_DIR"'")
from patchers import ALL_PATCHERS

failed = 0
restored_any = False
for slug, cls in ALL_PATCHERS.items():
    p = cls(repo_root="'"$SCRIPT_DIR"'")
    if not p.is_installed():
        continue
    ver = p.get_current_version() if hasattr(p, "get_current_version") else None
    backup_dir = p.get_backup_dir(ver) if (ver and hasattr(p, "get_backup_dir")) else ""
    has_backup = bool(backup_dir and os.path.exists(backup_dir))
    try:
        is_patched = p.is_already_patched(ver) if ver else False
    except TypeError:
        is_patched = p.is_already_patched()
    if not is_patched and not has_backup:
        print(f"[-] {p.name}: not patched, skipping.")
        continue
    restored_any = True
    code = p.run_patch(restore_mode=True)
    if code != 0:
        failed = 1

if not restored_any:
    print("[-] No patched apps found to restore.")

sys.exit(failed)
' || RESTORE_FAILED=1
    else
        echo "[!] Warning: $SCRIPT_DIR/patch.py not found; skipping app restore."
        RESTORE_FAILED=1
    fi
else
    echo "[-] Step 2/4: Skipped app restore (--skip-restore)."
fi

# 3. Clean up logs and backups
echo "[*] Step 3/4: Cleaning up logs and backups..."
if [ -f "$LOG_PATH" ]; then
    if [ "$AUTO_YES" -eq 1 ] || confirm "Remove log file ($LOG_PATH)? [y/N]"; then
        rm -f "$LOG_PATH"
        echo "[+] Removed log file: $LOG_PATH"
    else
        echo "[-] Kept log file: $LOG_PATH"
    fi
else
    echo "[-] No log file found."
fi

BACKUP_DIRS=()
if [ -f "$SCRIPT_DIR/patch.py" ]; then
    while IFS= read -r bdir; do
        [ -n "$bdir" ] && [ -d "$bdir" ] && BACKUP_DIRS+=("$bdir")
    done < <(/usr/bin/python3 -c '
import os, sys
sys.path.insert(0, "'"$SCRIPT_DIR"'")
from patchers import ALL_PATCHERS
seen = set()
for cls in ALL_PATCHERS.values():
    raw = getattr(cls, "backup_base_dir", "")
    if raw:
        p = os.path.expanduser(raw)
        if p not in seen:
            seen.add(p)
            print(p)
')
elif [ -d "$BACKUP_DIR" ]; then
    BACKUP_DIRS+=("$BACKUP_DIR")
fi

if [ ${#BACKUP_DIRS[@]} -gt 0 ]; then
    for bdir in "${BACKUP_DIRS[@]}"; do
        if [ "$KEEP_BACKUPS" -eq 1 ]; then
            echo "[-] Kept backups (--keep-backups): $bdir"
        elif [ "$RESTORE_FAILED" -ne 0 ]; then
            echo "[!] Keeping $bdir because one or more app restores did not complete cleanly."
        elif confirm "Remove backup directory ($bdir)? [y/N]"; then
            rm -rf "$bdir"
            echo "[+] Removed backup directory: $bdir"
        else
            echo "[-] Kept backup directory: $bdir"
        fi
    done
else
    echo "[-] No backup directories found."
fi

# 4. Optionally remove LocalCodeSigner certificate
echo "[*] Step 4/4: LocalCodeSigner certificate..."
if security find-certificate -c "LocalCodeSigner" >/dev/null 2>&1; then
    if [ "$REMOVE_CERT" -eq 1 ] || { [ "$AUTO_YES" -eq 0 ] && confirm "Remove 'LocalCodeSigner' certificate from login keychain? [y/N]"; }; then
        if security delete-certificate -c "LocalCodeSigner" "$HOME/Library/Keychains/login.keychain-db" >/dev/null 2>&1; then
            echo "[+] Removed 'LocalCodeSigner' certificate from login keychain."
        else
            echo "[!] Could not remove 'LocalCodeSigner' automatically; you can remove it in Keychain Access."
        fi
    else
        echo "[-] Kept 'LocalCodeSigner' certificate in login keychain."
    fi
else
    echo "[-] 'LocalCodeSigner' certificate not found."
fi

echo ""
echo "============================================================"
echo " [DONE] chrome-macpro-gpu-patch uninstall finished."
echo "============================================================"
echo " Note: Restored apps are re-signed locally with LocalCodeSigner."
echo " For official vendor signatures (e.g., to avoid Chrome Keychain"
echo " prompts on updates), reinstall the app from its official .dmg."
echo " You may also delete this folder whenever you are ready:"
echo "   $SCRIPT_DIR"
echo "============================================================"
