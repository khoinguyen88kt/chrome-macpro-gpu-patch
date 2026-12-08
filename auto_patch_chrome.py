#!/usr/bin/env python3
"""
Backward-compatibility wrapper for Google Chrome LaunchAgent.
Delegates directly to ChromePatcher from patchers.chrome.
"""
import os
import sys
import argparse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from patchers.chrome import ChromePatcher
from patchers.base import acquire_file_lock, nudge_auto_watcher, release_file_lock, wait_and_patch_deferred

def main():
    parser = argparse.ArgumentParser(description="Automated Chrome GPU patcher for legacy Mac GPUs")
    parser.add_argument("--check", action="store_true", help="Check if Chrome is already patched")
    parser.add_argument("--auto", action="store_true", help="Background watcher mode (checks and patches only if needed)")
    parser.add_argument("--no-wait", action="store_true", help="In --auto mode, do not wait for running Chrome to quit")
    parser.add_argument("--notify", action="store_true", help="Send macOS notification on completion")
    parser.add_argument("--restore", action="store_true", help="Restore original unpatched Chrome Framework from backup")
    parser.add_argument("-y", "--yes", action="store_true", help="Automatically accept confirmation prompts")
    parser.add_argument("--fix-permissions", action="store_true", help="Opt-in: inject Camera and Microphone privacy permissions in macOS TCC database")
    args = parser.parse_args()

    auto_lock = None
    if args.auto and not args.check and not args.restore and not args.fix_permissions:
        auto_lock = acquire_file_lock("auto.lock", blocking=False, write_pid=True)
        if auto_lock is None:
            nudge_auto_watcher()
            return 0

    try:
        patcher = ChromePatcher(repo_root=SCRIPT_DIR)
        code = patcher.run_patch(
            auto=args.auto,
            notify_user=args.notify,
            check_only=args.check,
            restore_mode=args.restore,
            fix_permissions=args.fix_permissions,
            auto_yes=args.yes
        )
        if (
            args.auto
            and not args.no_wait
            and not args.check
            and not args.restore
            and not args.fix_permissions
            and getattr(patcher, "last_auto_status", None) == "deferred_running"
        ):
            wait_code = wait_and_patch_deferred([patcher], [patcher], notify_user=args.notify)
            if wait_code != 0:
                code = wait_code
        if not args.auto and not args.check and not args.fix_permissions:
            nudge_auto_watcher()
        return code
    finally:
        release_file_lock(auto_lock)

if __name__ == "__main__":
    sys.exit(main())
