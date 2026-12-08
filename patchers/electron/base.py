#!/usr/bin/env python3
"""
Base Electron Patcher for macOS Legacy GPUs.
Inherits from BaseBrowserPatcher and provides Electron-specific handling:
  - Opt-in only enforcement (excluded from default 'all' browser sweep)
  - Versions/A/ bundle directory structure handling
  - Chromium milestone discovery from Electron Framework binary
  - Non-invasive launcher wrapper shim strategy (preserves Team ID, Keychain ACLs, Entitlements)
"""
import os
import re
import shutil
import plistlib
import subprocess
from ..base import (
    BaseBrowserPatcher,
    acquire_file_lock,
    release_file_lock,
    format_timestamp,
    notify,
    record_opt_in_slug,
    _is_ignored_background_helper,
)

class BaseElectronPatcher(BaseBrowserPatcher):
    name = "Base Electron App"
    slug = "base_electron"
    is_opt_in = True  # Must be explicitly requested by user; never touched by 'all'

    framework_name = "Electron Framework.framework"
    framework_binary_name = "Electron Framework"
    version_dir_name = "A"

    executable_name = None  # Override in subclass, e.g. "Code"

    def get_current_version(self):
        """Electron uses Versions/A/ so version is read from Info.plist."""
        info_plist = os.path.join(self.app_path, "Contents/Info.plist")
        if os.path.exists(info_plist):
            try:
                with open(info_plist, "rb") as f:
                    plist = plistlib.load(f)
                return plist.get("CFBundleShortVersionString") or plist.get("CFBundleVersion") or "A"
            except Exception:
                pass
        return "A"

    def get_executable_bin(self):
        name = self.executable_name
        if not name:
            info_plist = os.path.join(self.app_path, "Contents/Info.plist")
            if os.path.exists(info_plist):
                try:
                    with open(info_plist, "rb") as f:
                        plist = plistlib.load(f)
                    name = plist.get("CFBundleExecutable")
                except Exception:
                    pass
        return os.path.join(self.app_path, "Contents/MacOS", name or "Electron")

    def get_executable_real(self):
        return f"{self.get_executable_bin()}.real"

    def get_framework_bin(self, version=None):
        return os.path.join(
            self.app_path,
            "Contents/Frameworks",
            self.framework_name,
            "Versions",
            self.version_dir_name,
            self.framework_binary_name
        )

    def get_chromium_milestone(self):
        """Extracts the underlying Chromium milestone from Electron Framework using chunked scanning."""
        fw_bin = self.get_framework_bin()
        if not os.path.exists(fw_bin):
            return None
        try:
            chunk_size = 8 * 1024 * 1024
            overlap = 64
            with open(fw_bin, "rb") as f:
                prev_tail = b""
                # Scan up to 250MB in 8MB chunks to avoid memory pressure on fat universal binaries
                for _ in range(32):
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    data = prev_tail + chunk
                    m = re.search(rb"Chrome/(\d+)\.", data)
                    if m:
                        return int(m.group(1))
                    prev_tail = chunk[-overlap:]
        except Exception:
            pass
        return None

    def is_already_patched(self, version=None):
        exe_real = self.get_executable_real()
        exe_bin = self.get_executable_bin()
        if not os.path.exists(exe_real) or not os.path.exists(exe_bin):
            return False
        try:
            # If exe_bin is our shell wrapper, it opens as UTF-8 text containing the marker;
            # if unpatched, it is a Mach-O binary and will not contain the string.
            with open(exe_bin, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
                return os.path.basename(exe_real) in content and "--use-angle=gl" in content
        except Exception:
            return False

    def restore_wrapper(self):
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()

        if not os.path.exists(exe_real):
            print(f"[-] No backup ({os.path.basename(exe_real)}) found. {self.name} appears to be already unpatched.")
            return True

        try:
            print(f"[*] Restoring original {self.name} executable from {os.path.basename(exe_real)}...")
            if os.path.exists(exe_bin):
                os.remove(exe_bin)
            shutil.move(exe_real, exe_bin)
            os.chmod(exe_bin, 0o755)
            self.post_restore_hook()
            print(f"[+] {self.name} successfully restored to original binary!")
            return True
        except Exception as e:
            print(f"[!] Error during restore: {e}")
            return False

    def post_restore_hook(self):
        """Optional hook for subclasses (e.g. symlink re-creation)."""
        pass

    def post_wrapper_hook(self):
        """Optional hook for subclasses after wrapper is installed."""
        pass

    def apply_wrapper_patch(self, milestone=None):
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()
        real_basename = os.path.basename(exe_real)

        print(f"[*] Applying non-invasive launcher wrapper shim (--use-angle=gl)...")
        if milestone:
            print(f"    Detected Chromium milestone: M{milestone}")
            if milestone >= 152:
                print(f"[!] Chromium M{milestone} removed the ANGLE GL backend on macOS (M152, CL 7898546).")
                print("    '--use-angle=gl' would fail GPU initialization rather than be ignored. Refusing to patch.")
                print("    A drop-in CGL-enabled ANGLE dylib replacement will be required for this build.")
                return False
            else:
                print(f"    ANGLE OpenGL is natively supported in M{milestone} (< M152).")
        print(f"    Wrapper strategy preserves original code signature, Team ID,")
        print(f"    and macOS Keychain entitlements (passwords, tokens, credentials).")

        try:
            # 1. Rename original executable to .real
            if not os.path.exists(exe_real):
                if os.path.exists(exe_bin):
                    print(f"[*] Moving original binary to {real_basename}...")
                    shutil.move(exe_bin, exe_real)
                else:
                    print(f"[!] Error: Executable not found at {exe_bin}")
                    return False

            # 2. Write bash wrapper
            print(f"[*] Writing launcher wrapper to {os.path.basename(exe_bin)}...")
            wrapper_script = (
                f"#!/bin/bash\n"
                f'if [ -n "$ELECTRON_RUN_AS_NODE" ]; then\n'
                f'    exec "$(dirname "$0")/{real_basename}" "$@"\n'
                f'else\n'
                f'    exec "$(dirname "$0")/{real_basename}" --use-angle=gl "$@"\n'
                f'fi\n'
            )
            with open(exe_bin, "w", encoding="utf-8") as f:
                f.write(wrapper_script)
            os.chmod(exe_bin, 0o755)

            # 3. Post-wrapper hook
            self.post_wrapper_hook()

            print(f"[+] {self.name} launcher wrapper installed successfully!")
            print(f"[*] Hardware acceleration (OpenGL ANGLE) is now active.")
            return True
        except Exception as e:
            print(f"[!] Failed to apply wrapper patch: {e}")
            return False

    def probe_gpu_status(self):
        return "UNSUPPORTED", "Headless WebGL probe is not applicable to Electron apps (verify in-app via Help > Toggle Developer Tools > Console: document.createElement('canvas').getContext('webgl'))"

    def _collect_bundle_fingerprint(self, version):
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()
        fw_bin = self.get_framework_bin()
        info_plist = os.path.join(self.app_path, "Contents/Info.plist")
        return {
            "fw": self._stat_tuple(fw_bin),
            "launcher": self._stat_tuple(exe_bin),
            "exe_real": self._stat_tuple(exe_real),
            "info": self._stat_tuple(info_plist),
        }

    def _inspect_electron_processes(self):
        """Returns (all_pids, main_pids) running inside this Electron .app bundle."""
        all_pids = set()
        main_pids = set()
        if not self.app_path:
            return all_pids, main_pids
        prefixes = {self.app_path.rstrip("/") + "/"}
        try:
            prefixes.add(os.path.realpath(self.app_path).rstrip("/") + "/")
        except OSError:
            pass
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()
        main_prefixes = {p for p in (exe_bin, exe_real) if p}
        for mp in list(main_prefixes):
            try:
                main_prefixes.add(os.path.realpath(mp))
            except OSError:
                pass
        try:
            res = subprocess.run(["ps", "-axo", "pid,args"], capture_output=True, text=True, timeout=5)
            if res.returncode != 0:
                return all_pids, main_pids
            my_pid = str(os.getpid())
            for line in res.stdout.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) < 2:
                    continue
                pid_str, cmdline = parts
                if pid_str == my_pid or not pid_str.isdigit():
                    continue
                if any(cmdline.startswith(pref) for pref in prefixes):
                    if _is_ignored_background_helper(cmdline):
                        continue
                    pid = int(pid_str)
                    all_pids.add(pid)
                    for mp in main_prefixes:
                        if cmdline == mp or cmdline.startswith(mp + " "):
                            main_pids.add(pid)
                            break
        except Exception:
            pass
        return all_pids, main_pids

    def get_running_pids(self, version=None):
        """Returns active PIDs running inside this Electron .app bundle."""
        all_pids, _ = self._inspect_electron_processes()
        return all_pids

    def get_watch_pids(self, version=None):
        all_pids, main_pids = self._inspect_electron_processes()
        if not all_pids:
            return set(), set()
        return all_pids, (main_pids or all_pids)

    def run_patch(self, auto=False, notify_user=False, check_only=False, restore_mode=False, force=False, test_gpu=False, fix_permissions=False, auto_yes=False, skip_stability_wait=False):
        self.last_auto_status = None
        self.last_deferred_version = None

        if not self.is_installed():
            if not auto:
                print(f"[-] {self.name} is not installed at {self.app_path}.")
            self.last_auto_status = "not_installed"
            return 1

        if fix_permissions:
            print(f"\n{'='*60}")
            print(f" [{self.name}] Target: {self.app_path}")
            print(f" Action: Privacy Permissions Check")
            print(f"{'='*60}")
            print(f"[*] Camera & Microphone injection is not required for {self.name}.")
            print(f"    (Uses non-invasive wrapper shim preserving original Apple Developer ID & Team ID).")
            return 0

        if auto and not check_only and not restore_mode and not test_gpu and not force:
            quick_ver = self.get_current_version()
            if quick_ver and self._is_cached_patched(quick_ver):
                self.last_auto_status = "cached_ok"
                return 0
            if not skip_stability_wait and not self._wait_for_bundle_stable():
                self.last_auto_status = "unstable"
                return 0

        current_ver = self.get_current_version()
        milestone = self.get_chromium_milestone()
        m_str = f" (Chromium M{milestone})" if milestone else ""

        if auto:
            print(f"\n[{format_timestamp()}] " + "=" * 40)
            print(f" [{self.name}] Target: {self.app_path} (v{current_ver}){m_str}")
            print(f" Type: Electron App (Opt-In Only)")
            print("=" * 60)
        else:
            print(f"\n{'='*60}")
            print(f" [{self.name}] Target: {self.app_path} (v{current_ver}){m_str}")
            print(f" Type: Electron App (Opt-In Only)")
            print(f"{'='*60}")

        if restore_mode:
            ok = self.restore_wrapper()
            if ok:
                self._clear_patched_cache()
                record_opt_in_slug(self.slug, enabled=False)
            return 0 if ok else 1

        if test_gpu:
            status, info = self.probe_gpu_status()
            print(f"[*] {self.name}: {info}")
            return 0

        if check_only:
            if self.is_already_patched(current_ver):
                print(f"[+] {self.name} is ALREADY patched (launcher wrapper active).")
                self._record_patched_cache(current_ver)
                return 0
            else:
                print(f"[-] {self.name} is NOT patched.")
                return 1

        if not force and self.is_already_patched(current_ver):
            print(f"[+] {self.name} is ALREADY patched. Nothing to do (use --force to re-apply).")
            self._record_patched_cache(current_ver)
            self.clear_notifications()
            self.last_auto_status = "already_patched"
            return 0

        if auto and self.get_running_pids(current_ver):
            print(f"[*] {self.name} {current_ver} is currently running. Deferring patch until it quits.")
            if notify_user or auto:
                self.notify_once(
                    "running_skip",
                    f"{self.name} GPU Patch",
                    f"{self.name} {current_ver} needs GPU patching. Quit {self.name} (Cmd+Q) and wait for the completion notification before reopening.",
                    version=current_ver,
                )
            self.last_auto_status = "deferred_running"
            self.last_deferred_version = current_ver
            return 0

        patch_lock = acquire_file_lock("patch.lock", blocking=not auto)
        if patch_lock is None:
            print(f"[*] Another patch operation is already in progress. Skipping {self.name} for now.")
            self.last_auto_status = "busy"
            return 0

        try:
            if not force and self.is_already_patched(current_ver):
                self._record_patched_cache(current_ver)
                self.clear_notifications()
                self.last_auto_status = "already_patched"
                return 0

            ok = self.apply_wrapper_patch(milestone)
            if ok:
                self._record_patched_cache(current_ver)
                self.clear_notifications()
                record_opt_in_slug(self.slug, enabled=True)
                self.last_auto_status = "patched"
                if notify_user or auto:
                    if self.get_running_pids(current_ver):
                        notify(
                            f"{self.name} GPU Patch",
                            f"{self.name} {current_ver} has been patched. Quit (Cmd+Q) and reopen it to activate hardware GPU acceleration.",
                        )
                    else:
                        notify(
                            f"{self.name} GPU Patch",
                            f"{self.name} {current_ver} has been patched for hardware GPU acceleration. You can reopen it now.",
                        )
                return 0
            else:
                self.last_auto_status = "failed"
                if auto and notify_user:
                    self.notify_once(
                        "electron_failed",
                        f"{self.name} GPU Patch Failed",
                        f"Could not auto-patch {self.name} {current_ver}. Check chrome_macpro_gpu_patch.log.",
                        version=current_ver,
                    )
                return 1
        finally:
            release_file_lock(patch_lock)
