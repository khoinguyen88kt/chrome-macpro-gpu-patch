#!/usr/bin/env bash
# Install LaunchAgent service to automatically re-patch Chromium browsers and opted-in apps on updates
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PLIST_NAME="io.github.chrome-macpro-gpu-patch.plist"
LAUNCH_AGENTS_DIR="$HOME/Library/LaunchAgents"
TARGET_PLIST="$LAUNCH_AGENTS_DIR/$PLIST_NAME"
LOG_PATH="$HOME/Library/Logs/chrome_macpro_gpu_patch.log"
INSTALL_DIR="$HOME/.local/share/chrome-macpro-gpu-patch"
RUNNER_DIR="$HOME/.local/bin"
RUNNER_SCRIPT="$RUNNER_DIR/chrome-macpro-gpu-patch-runner.sh"
CHECK_INTERVAL=300
USE_REPO=0

usage() {
    cat << EOF
Usage: $(basename "$0") [options]

Install the background macOS LaunchAgent that keeps GPU patches applied across browser updates.

Options:
  --dev, --use-repo   Run directly from this repo directory instead of copying to $INSTALL_DIR
  -h, --help          Show this help message
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dev|--use-repo)
            USE_REPO=1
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

mkdir -p "$LAUNCH_AGENTS_DIR"
mkdir -p "$HOME/Library/Logs"
mkdir -p "$RUNNER_DIR"

# Install a self-contained runtime copy under ~/.local/share so moving or deleting the git clone
# will not silently break background auto-patching.
if [ "$USE_REPO" -eq 1 ]; then
    RUNTIME_DIR="$SCRIPT_DIR"
else
    RUNTIME_DIR="$INSTALL_DIR"
    if [ "$SCRIPT_DIR" != "$INSTALL_DIR" ]; then
        mkdir -p "$(dirname "$INSTALL_DIR")"
        STAGING_DIR="${INSTALL_DIR}.staging.$$"
        rm -rf "$STAGING_DIR"
        mkdir -p "$STAGING_DIR"

        for f in patch.py auto_patch_chrome.py setup_certificate.sh install_auto_patch_service.sh uninstall_auto_patch_service.sh uninstall.sh; do
            if [ -f "$SCRIPT_DIR/$f" ]; then
                cp -p "$SCRIPT_DIR/$f" "$STAGING_DIR/$f"
            fi
        done

        for cfile in "$SCRIPT_DIR"/*.c; do
            if [ -f "$cfile" ]; then
                cp -p "$cfile" "$STAGING_DIR/"
            fi
        done

        if [ -d "$SCRIPT_DIR/patchers" ]; then
            cp -R "$SCRIPT_DIR/patchers" "$STAGING_DIR/patchers"
            find "$STAGING_DIR/patchers" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
            find "$STAGING_DIR/patchers" -name "*.pyc" -delete 2>/dev/null || true
        fi

        if [ -d "$SCRIPT_DIR/angle_dylibs" ]; then
            cp -R "$SCRIPT_DIR/angle_dylibs" "$STAGING_DIR/angle_dylibs"
        fi

        rm -rf "$INSTALL_DIR"
        mv "$STAGING_DIR" "$INSTALL_DIR"
    fi
fi

# Unload existing service if loaded
GUI_DOMAIN="gui/$(id -u)"
launchctl bootout "$GUI_DOMAIN" "$TARGET_PLIST" 2>/dev/null || \
    launchctl unload "$TARGET_PLIST" 2>/dev/null || true

# Generate WatchPaths XML entries dynamically from installed browsers and opted-in apps
WATCH_PATHS_BLOCK=$(/usr/bin/python3 - "$RUNTIME_DIR" << 'PYEOF'
import os
import sys
from xml.sax.saxutils import escape

runtime_dir = sys.argv[1]
sys.path.insert(0, runtime_dir)

from patchers import AVAILABLE_PATCHERS, OPT_IN_PATCHERS
from patchers.base import get_opt_in_slugs

watch_paths = []
seen = set()

def add_path(path):
    if path and path not in seen:
        seen.add(path)
        watch_paths.append(path)

# Always watch standard application folders so newly installed browsers are caught right away
for apps_dir in ("/Applications", os.path.expanduser("~/Applications")):
    if os.path.isdir(apps_dir):
        add_path(apps_dir)

for slug, cls in AVAILABLE_PATCHERS.items():
    p = cls(repo_root=runtime_dir)
    if p.is_installed():
        add_path(os.path.join(p.app_path, "Contents/Info.plist"))
        add_path(os.path.join(p.app_path, "Contents/MacOS"))
        add_path(os.path.join(p.app_path, "Contents/Frameworks"))
        if p.framework_name:
            add_path(p.versions_dir)

opt_in_slugs = set(get_opt_in_slugs())
for slug, cls in OPT_IN_PATCHERS.items():
    p = cls(repo_root=runtime_dir)
    if not p.is_installed():
        continue
    real_bin = getattr(p, "get_executable_real", lambda: "")()
    exe_bin = getattr(p, "get_executable_bin", lambda: "")()
    if (
        slug in opt_in_slugs
        or (real_bin and os.path.exists(real_bin))
        or (exe_bin and p.is_launcher_patched(exe_bin))
    ):
        add_path(os.path.join(p.app_path, "Contents/Info.plist"))
        add_path(os.path.join(p.app_path, "Contents/MacOS"))
        add_path(os.path.join(p.app_path, "Contents/Frameworks"))
        if getattr(p, "framework_name", ""):
            add_path(p.versions_dir)

if watch_paths:
    print("    <key>WatchPaths</key>")
    print("    <array>")
    for wp in watch_paths:
        print(f"        <string>{escape(wp)}</string>")
    print("    </array>")
PYEOF
)

cat << EOF_RUNNER > "$RUNNER_SCRIPT"
#!/usr/bin/env bash
# Runner wrapper for chrome-macpro-gpu-patch LaunchAgent
export PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:\${PATH:-}"
SCRIPT_TARGET="$RUNTIME_DIR/patch.py"
LOG_PATH="$LOG_PATH"
MAX_WAIT=30
WAITED=0

# Trim log if it exceeds 1 MB
if [ -f "\$LOG_PATH" ]; then
    LOG_SIZE=\$(stat -f%z "\$LOG_PATH" 2>/dev/null || echo 0)
    if [ "\$LOG_SIZE" -gt 1048576 ]; then
        tail -n 500 "\$LOG_PATH" > "\${LOG_PATH}.tmp.\$\$" 2>/dev/null && mv -f "\${LOG_PATH}.tmp.\$\$" "\$LOG_PATH" || true
    fi
fi

while [ ! -f "\$SCRIPT_TARGET" ] && [ \$WAITED -lt \$MAX_WAIT ]; do
    sleep 1
    WAITED=\$((WAITED + 1))
done

if [ -f "\$SCRIPT_TARGET" ]; then
    exec /usr/bin/python3 -u "\$SCRIPT_TARGET" "\$@"
else
    echo "[\$(date '+%Y-%m-%d %H:%M:%S')] [!] Error: \$SCRIPT_TARGET not found after \${MAX_WAIT}s" >&2
    if [ -z "\${CHROME_GPU_PATCH_NO_NOTIFY:-}" ]; then
        /usr/bin/osascript -e 'display notification "Auto-patch runner could not find patch.py. Re-run install_auto_patch_service.sh." with title "GPU Auto-Patch Error" sound name "Glass"' >/dev/null 2>&1 || true
    fi
    exit 1
fi
EOF_RUNNER
chmod +x "$RUNNER_SCRIPT"

cat << EOF > "$TARGET_PLIST"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>io.github.chrome-macpro-gpu-patch</string>
    <key>ProgramArguments</key>
    <array>
        <string>$RUNNER_SCRIPT</string>
        <string>all</string>
        <string>--auto</string>
        <string>--notify</string>
    </array>
$WATCH_PATHS_BLOCK
    <key>StartInterval</key>
    <integer>$CHECK_INTERVAL</integer>
    <key>ThrottleInterval</key>
    <integer>10</integer>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>$LOG_PATH</string>
    <key>StandardErrorPath</key>
    <string>$LOG_PATH</string>
</dict>
</plist>
EOF

launchctl bootstrap "$GUI_DOMAIN" "$TARGET_PLIST" 2>/dev/null || \
    { sleep 1; launchctl bootstrap "$GUI_DOMAIN" "$TARGET_PLIST" 2>/dev/null; } || \
    launchctl load "$TARGET_PLIST"

echo "============================================================"
echo " [SUCCESS] Multi-Browser Auto-Patch LaunchAgent installed!"
echo "============================================================"
echo " - Runtime:  $RUNTIME_DIR"
echo " - Runner:   $RUNNER_SCRIPT"
echo " - Plist:    $TARGET_PLIST"
echo " - Logs:     $LOG_PATH"
echo " - Schedule: WatchPaths + ${CHECK_INTERVAL}s safety check (cached fast-path)"
echo " - If a browser is running when updated, it will notify you and"
echo "   auto-patch right after you quit the browser (Cmd+Q)."
echo "============================================================"
