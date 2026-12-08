#!/usr/bin/env python3
"""
Multi-Browser & Electron GPU Patcher for Legacy Mac GPUs (Mac Pro 6,1 / Kepler / GCN 1.0)
Restores hardware acceleration (Compositing, WebGL, WebGPU) on modern Chromium browsers and Electron apps.
"""
import os
import sys
import argparse

__version__ = "1.7.2"
REPO_URL = "https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from patchers import AVAILABLE_PATCHERS, OPT_IN_PATCHERS, ALL_PATCHERS
from patchers.base import (
    acquire_file_lock,
    consume_rescan_requested,
    nudge_auto_watcher,
    release_file_lock,
    get_opt_in_slugs,
    wait_and_patch_deferred,
)

def check_for_updates():
    """Checks GitHub for a newer version via built-in curl. Never hangs or blocks."""
    try:
        import subprocess, json
        cmd = [
            "/usr/bin/curl", "-s", "-m", "2",
            "-H", f"User-Agent: MacPro-GPU-Patcher/{__version__}",
            "https://api.github.com/repos/khoinguyen88kt/chrome-macpro-gpu-patch/releases/latest"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip().startswith("{"):
            data = json.loads(res.stdout)
            latest_tag = data.get("tag_name", "").lstrip("v")
            if latest_tag:
                def parse_v(s):
                    return [int(x) for x in s.split(".") if x.isdigit()]
                if parse_v(latest_tag) > parse_v(__version__):
                    print("=" * 60)
                    print(f" 📢 [UPDATE AVAILABLE] Version v{latest_tag} is now available!")
                    print(f"    Current local version: v{__version__}")
                    print(f"    Download: {REPO_URL}")
                    if os.path.exists(os.path.join(SCRIPT_DIR, ".git")):
                        print("    👉 Update easily by running: python3 patch.py --update")
                    else:
                        print("    👉 Download the latest release / ZIP from GitHub.")
                    print("=" * 60 + "\n")
    except Exception:
        pass

def get_installed_patchers(use_spotlight=True):
    """Returns installed browsers only (default 'all' sweep). Excludes opt-in apps."""
    installed = {}
    for slug, patcher_cls in AVAILABLE_PATCHERS.items():
        p = patcher_cls(repo_root=SCRIPT_DIR, use_spotlight=use_spotlight)
        if p.is_installed():
            installed[slug] = p
    return installed


def discover_auto_targets():
    """Returns all installed browsers plus opted-in Electron apps for fast --auto sweeps."""
    targets = list(get_installed_patchers(use_spotlight=False).values())
    opt_in_slugs = set(get_opt_in_slugs())
    for slug, cls in OPT_IN_PATCHERS.items():
        p = cls(repo_root=SCRIPT_DIR, use_spotlight=False)
        if not p.is_installed():
            continue
        real_file = getattr(p, "get_executable_real", lambda: "")()
        exe_bin = getattr(p, "get_executable_bin", lambda: "")()
        is_opted_in = (
            slug in opt_in_slugs
            or (real_file and os.path.exists(real_file))
            or (exe_bin and p.is_launcher_patched(exe_bin))
        )
        if is_opted_in:
            targets.append(p)
    return targets

def check_and_prompt_launchagent(auto_yes=False):
    """
    Checks if the background auto-patch LaunchAgent service is installed.
    If not, prompts the user interactively (or automatically if auto_yes is True)
    to confirm before installing.
    """
    plist_path = os.path.expanduser("~/Library/LaunchAgents/io.github.chrome-macpro-gpu-patch.plist")
    if os.path.exists(plist_path):
        return

    if not auto_yes and not sys.stdin.isatty():
        return

    print("\n" + "=" * 60)
    print(" 🚀 [RECOMMENDED] Enable Automatic Background Patching")
    print("=" * 60)
    print("Browsers frequently update and revert to unpatched stock binaries.")
    print("You can enable a zero-resource macOS LaunchAgent service to monitor")
    print("browser updates and re-patch them automatically in the background.")
    print("=" * 60)

    install = auto_yes
    if not install:
        try:
            choice = input("Would you like to install the background auto-patch service now? [Y/n]: ").strip().lower()
            if choice in ("", "y", "yes"):
                install = True
            else:
                print("[-] Skipped. You can install it anytime with: bash install_auto_patch_service.sh")
        except (KeyboardInterrupt, EOFError):
            print("\n[-] Skipped.")
            return

    if install:
        install_script = os.path.join(SCRIPT_DIR, "install_auto_patch_service.sh")
        if os.path.exists(install_script):
            import subprocess
            subprocess.run(["bash", install_script])
        else:
            print(f"[!] Warning: Install script not found at {install_script}")

def main():
    browser_keys = ', '.join(AVAILABLE_PATCHERS.keys())
    opt_in_keys = ', '.join(OPT_IN_PATCHERS.keys())

    parser = argparse.ArgumentParser(
        description=f"Multi-Browser & Electron GPU Patcher for Legacy Mac GPUs (v{__version__})",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""Examples:
  python3 patch.py                  # Auto-detect and patch all installed browsers
  python3 patch.py chrome           # Patch Google Chrome only
  python3 patch.py brave            # Patch Brave Browser only
  python3 patch.py opera            # Patch Opera only
  python3 patch.py helium           # Patch Helium Browser only
  python3 patch.py thorium          # Patch Thorium only
  python3 patch.py coccoc           # Patch CocCoc only
  python3 patch.py vivaldi          # Patch Vivaldi only
  python3 patch.py vscode           # Patch Visual Studio Code (opt-in)
  python3 patch.py figma            # Patch Figma Desktop (opt-in)
  python3 patch.py vscode --update-app # Update VS Code to latest release and re-patch
  python3 patch.py --list           # List supported browsers and opt-in apps
  python3 patch.py --check all      # Check patch status for all browsers
  python3 patch.py --test-gpu all   # Probe live WebGL hardware acceleration across all browsers
  python3 patch.py chrome --test-gpu # Test Google Chrome live GPU status only
  python3 patch.py --update         # Pull latest version of this tool from GitHub
  python3 patch.py --restore all    # Restore original browser binaries
  python3 patch.py --restore vscode # Restore original Visual Studio Code binary
  python3 patch.py --fix-permissions # Inject Camera & Mic permissions for all installed browsers
  python3 patch.py chrome --fix-permissions # Inject Camera & Mic permissions for Chrome only
"""
    )
    parser.add_argument("target", nargs="?", default="all",
                        help=f"Target to patch: browsers ({browser_keys}), opt-in apps ({opt_in_keys}), or 'all' (browsers only)")
    parser.add_argument("--version", action="version", version=f"%(prog)s v{__version__}")
    parser.add_argument("--update", action="store_true", help="Check and update the patcher tool to latest version")
    parser.add_argument("--update-app", action="store_true",
                        help="Download and install latest upstream release of target app (e.g. 'python3 patch.py vscode --update-app') and re-patch it")
    parser.add_argument("--app-path", type=str, default=None,
                        help="Explicit path to the .app bundle (e.g. /Applications/Visual Studio Code.app)")
    parser.add_argument("--list", action="store_true", help="List supported browsers and opt-in apps")
    parser.add_argument("--check", action="store_true", help="Check if target is already patched on disk")
    parser.add_argument("--test-gpu", action="store_true", help="Run a live headless WebGL probe to verify active GPU hardware acceleration")
    parser.add_argument("--restore", action="store_true", help="Restore original binaries/executables from backup")
    parser.add_argument("--fix-permissions", action="store_true",
                        help="Opt-in: inject Camera and Microphone privacy permissions for target browser(s) in macOS TCC database")
    parser.add_argument("--force", action="store_true", help="Force re-applying patch even if already patched")
    parser.add_argument("--auto", action="store_true", help="Background watcher mode (skips if already patched)")
    parser.add_argument("--no-wait", action="store_true", help="In --auto mode, do not wait for running browsers to quit")
    parser.add_argument("--notify", action="store_true", help="Send macOS system notification on patch events")
    parser.add_argument("-y", "--yes", action="store_true", help="Automatically accept confirmation prompts (e.g. background service install)")

    args = parser.parse_args()

    if args.update:
        git_dir = os.path.join(SCRIPT_DIR, ".git")
        if os.path.exists(git_dir):
            import subprocess
            print(f"[*] Checking for updates from {REPO_URL}...")
            res = subprocess.run(["git", "-C", SCRIPT_DIR, "pull", "origin", "main"])
            if res.returncode == 0:
                print("[+] Successfully updated! You are now on the latest version.")
                installed_runtime = os.path.expanduser("~/.local/share/chrome-macpro-gpu-patch")
                install_script = os.path.join(SCRIPT_DIR, "install_auto_patch_service.sh")
                if (
                    os.path.isdir(installed_runtime)
                    and os.path.realpath(installed_runtime) != os.path.realpath(SCRIPT_DIR)
                    and os.path.exists(install_script)
                ):
                    print("[*] Syncing updated files to installed LaunchAgent runtime...")
                    subprocess.run(["bash", install_script])
            else:
                print("[!] 'git pull' encountered an error. Please check your network or git configuration.")
        else:
            print(f"[*] This copy was not installed via Git (e.g. downloaded as a ZIP file).")
            print(f"[*] To update, please download the latest release from:")
            print(f"    {REPO_URL}/releases/latest")
        return 0

    if not args.auto and not args.check and not args.test_gpu and not args.fix_permissions:
        check_for_updates()

    if args.list:
        print("Supported Browsers (Auto-detected in 'all'):")
        for slug, cls in AVAILABLE_PATCHERS.items():
            p = cls(repo_root=SCRIPT_DIR, app_path=args.app_path if args.target == slug else None)
            installed = "INSTALLED" if p.is_installed() else "Not found"
            ver = p.get_current_version() if p.is_installed() else ""
            ver_str = f"(v{ver})" if ver else ""
            path_str = f"-> {p.app_path}" if p.is_installed() else f"(Searched: {p.app_path})"
            print(f"  - {slug:8} : {p.name:18} [{installed:9}] {ver_str:16} {path_str}")

        print("\nOpt-In Electron Apps (Manual opt-in required, skipped by 'all'):")
        for slug, cls in OPT_IN_PATCHERS.items():
            p = cls(repo_root=SCRIPT_DIR, app_path=args.app_path if args.target == slug else None)
            installed = "INSTALLED" if p.is_installed() else "Not found"
            ver = p.get_current_version() if p.is_installed() else ""
            ver_str = f"(v{ver})" if ver else ""
            path_str = f"-> {p.app_path}" if p.is_installed() else f"(Searched: {p.app_path})"
            print(f"  - {slug:8} : {p.name:18} [{installed:9}] {ver_str:16} {path_str}")
        return 0

    if args.app_path and args.target == "all":
        print("[!] Error: --app-path can only be specified when targeting a specific app (e.g. 'python3 patch.py vscode --app-path ...').")
        return 1

    target = args.target.lower()
    targets_to_run = []

    auto_lock = None
    if args.auto and not args.check and not args.test_gpu and not args.restore and not args.fix_permissions:
        auto_lock = acquire_file_lock("auto.lock", blocking=False, write_pid=True)
        if auto_lock is None:
            # Another background watcher is already active (or waiting for a browser to exit).
            # Nudge it via SIGUSR1 so it immediately rescans any other updated or newly installed apps.
            nudge_auto_watcher()
            return 0

    try:
        if target == "all":
            if args.update_app:
                print("[!] Error: --update-app requires specifying a specific application target (e.g. 'python3 patch.py vscode --update-app').")
                return 1
            if args.auto:
                targets_to_run = discover_auto_targets()
            else:
                installed = get_installed_patchers(use_spotlight=True)
                targets_to_run = list(installed.values())

            if not targets_to_run:
                if not args.auto:
                    print("[!] No supported browsers found installed on this system.")
                    return 1
                return 0

        elif target in ALL_PATCHERS:
            p = ALL_PATCHERS[target](repo_root=SCRIPT_DIR, app_path=args.app_path)
            if not p.is_installed():
                print(f"[!] {p.name} is not found at '{p.app_path}'. Use --app-path to specify its location.")
                return 1
            if args.update_app:
                if hasattr(p, "update_app"):
                    return p.update_app()
                else:
                    print(f"[!] --update-app is not supported for {p.name}.")
                    return 1
            targets_to_run = [p]
        else:
            valid_targets = list(AVAILABLE_PATCHERS.keys()) + [f"{k} (opt-in)" for k in OPT_IN_PATCHERS.keys()]
            print(f"[!] Unknown target: '{target}'. Available targets: {', '.join(valid_targets)}, all")
            return 1

        overall_exit_code = 0
        auto_loop_guard = 0
        while True:
            for patcher in targets_to_run:
                code = patcher.run_patch(
                    auto=args.auto,
                    notify_user=args.notify,
                    check_only=args.check,
                    restore_mode=args.restore,
                    force=args.force,
                    test_gpu=args.test_gpu,
                    fix_permissions=args.fix_permissions,
                    auto_yes=args.yes
                )
                if code != 0:
                    overall_exit_code = code

            if args.auto and not args.no_wait and not args.check and not args.test_gpu and not args.restore and not args.fix_permissions:
                deferred = [
                    p for p in targets_to_run
                    if getattr(p, "last_auto_status", None) == "deferred_running"
                ]
                if deferred:
                    wait_code = wait_and_patch_deferred(
                        deferred,
                        targets_to_run,
                        notify_user=args.notify,
                        discover_targets=discover_auto_targets if target == "all" else None,
                    )
                    if wait_code != 0:
                        overall_exit_code = wait_code

            if (
                args.auto
                and not args.check
                and not args.test_gpu
                and not args.restore
                and not args.fix_permissions
                and auto_loop_guard < 5
                and consume_rescan_requested()
            ):
                auto_loop_guard += 1
                if target == "all":
                    targets_to_run = discover_auto_targets()
                continue
            break

        if not args.auto and not args.check and not args.test_gpu and not args.fix_permissions:
            # Wake any background watcher waiting on a browser we just patched/restored manually
            nudge_auto_watcher()

        if overall_exit_code == 0 and not args.check and not args.test_gpu and not args.restore and not args.auto and not args.fix_permissions:
            check_and_prompt_launchagent(auto_yes=args.yes)

        return overall_exit_code
    finally:
        release_file_lock(auto_lock)

if __name__ == "__main__":
    sys.exit(main())
