#!/usr/bin/env python3
"""
Base Browser Patcher class for Chromium-based browsers on macOS.
Handles common workflows: backup, pattern scanning & patching, launcher compilation,
codesigning with LocalCodeSigner, and signature validation.
"""
import os
import sys
import pwd
import re
import json
import errno
import fcntl
import select
import signal
import shutil
import subprocess
import glob
import time
import shlex

STATE_SCHEMA_VERSION = 1
_RESCAN_REQUESTED = False
_ACTIVE_WAKE_FN = None


def _handle_rescan_signal(signum, frame):
    global _RESCAN_REQUESTED
    _RESCAN_REQUESTED = True
    wake = _ACTIVE_WAKE_FN
    if wake is not None:
        wake()


def install_rescan_signal_handler():
    """Installs a safe SIGUSR1 handler before publishing PID in auto.lock so SIGUSR1 never terminates the watcher."""
    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, _handle_rescan_signal)


def consume_rescan_requested():
    global _RESCAN_REQUESTED
    was_set = _RESCAN_REQUESTED
    _RESCAN_REQUESTED = False
    return was_set


def format_timestamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def get_cache_dir():
    raw = os.environ.get("CHROME_GPU_PATCH_CACHE_DIR") or "~/.cache/chrome-macpro-gpu-patch"
    return os.path.expanduser(raw)


def get_state_path():
    return os.path.join(get_cache_dir(), "state.json")


def _default_state():
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "patched": {},
        "notified": {},
        "opt_in": [],
        "known_paths": {},
    }


def load_state():
    path = get_state_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get("schema_version") != STATE_SCHEMA_VERSION:
            return _default_state()
        state = _default_state()
        if isinstance(data.get("patched"), dict):
            state["patched"] = data["patched"]
        if isinstance(data.get("notified"), dict):
            state["notified"] = data["notified"]
        if isinstance(data.get("opt_in"), list):
            state["opt_in"] = [str(s) for s in data["opt_in"]]
        if isinstance(data.get("known_paths"), dict):
            state["known_paths"] = {str(k): str(v) for k, v in data["known_paths"].items()}
        return state
    except Exception:
        return _default_state()


def save_state(state):
    cache_dir = get_cache_dir()
    path = get_state_path()
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        os.makedirs(cache_dir, exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, sort_keys=True)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def record_opt_in_slug(slug, enabled=True):
    state = load_state()
    opt_in = [s for s in state.get("opt_in", []) if s != slug]
    if enabled:
        opt_in.append(slug)
    state["opt_in"] = sorted(set(opt_in))
    save_state(state)


def get_opt_in_slugs():
    state = load_state()
    return list(state.get("opt_in", []))


def acquire_file_lock(lock_name, blocking=False, write_pid=False):
    cache_dir = get_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    lock_path = os.path.join(cache_dir, lock_name)
    fp = open(lock_path, "a+", encoding="utf-8")
    flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        fcntl.flock(fp.fileno(), flags)
    except (BlockingIOError, OSError):
        fp.close()
        return None
    if write_pid:
        # Install safe SIGUSR1 handler BEFORE writing our PID so concurrent nudges can never kill us
        if lock_name == "auto.lock":
            install_rescan_signal_handler()
        try:
            fp.seek(0)
            fp.truncate()
            fp.write(f"{os.getpid()}\n")
            fp.flush()
        except OSError:
            pass
    return fp


def read_lock_pid(lock_name):
    lock_path = os.path.join(get_cache_dir(), lock_name)
    try:
        with open(lock_path, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        return int(raw) if raw.isdigit() else None
    except Exception:
        return None


def nudge_auto_watcher():
    """Sends SIGUSR1 to an actively running --auto watcher (only if auto.lock is currently held)."""
    lock_path = os.path.join(get_cache_dir(), "auto.lock")
    if not os.path.exists(lock_path) or not hasattr(signal, "SIGUSR1"):
        return False
    # Verify the lock is actually held right now so we never signal a stale/recycled PID
    try:
        with open(lock_path, "r+", encoding="utf-8") as fp:
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, OSError):
                # Lock is actively held by a live watcher; read its PID and nudge it
                holder_pid = read_lock_pid("auto.lock")
                if holder_pid and holder_pid != os.getpid():
                    try:
                        os.kill(holder_pid, signal.SIGUSR1)
                        return True
                    except OSError:
                        pass
                return False
            else:
                # Lock was NOT held; release immediately and do not signal any stale PID
                try:
                    fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                return False
    except OSError:
        return False


def _is_ignored_background_helper(cmdline):
    """Ignore detached crashpad/updater helpers that do not load the browser framework."""
    for exe_marker in (
        "/Helpers/chrome_crashpad_handler",
        "/Helpers/crashpad_handler",
    ):
        idx = cmdline.find(exe_marker)
        if idx != -1:
            end_idx = idx + len(exe_marker)
            if end_idx == len(cmdline) or cmdline[end_idx] == " ":
                return True
    for bundle_marker in (
        "/Helpers/GoogleUpdater.app/",
        "/Helpers/BraveUpdater.app/",
        "/Helpers/GoogleSoftwareUpdate",
        "/Frameworks/Sparkle.framework/",
        "/Frameworks/Squirrel.framework/",
    ):
        if bundle_marker in cmdline:
            return True
    return False


def release_file_lock(fp):
    if fp is None:
        return
    try:
        fp.seek(0)
        fp.truncate()
        fp.flush()
    except OSError:
        pass
    try:
        fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        fp.close()
    except OSError:
        pass


def notify(title, message):
    if os.environ.get("CHROME_GPU_PATCH_NO_NOTIFY"):
        return
    try:
        esc_title = str(title).replace("\\", "\\\\").replace('"', '\\"')
        esc_msg = str(message).replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run([
            "osascript", "-e",
            f'display notification "{esc_msg}" with title "{esc_title}" sound name "Glass"'
        ], capture_output=True, timeout=5)
    except Exception:
        pass

def run(cmd):
    if isinstance(cmd, (list, tuple)):
        cmd_list = [str(x) for x in cmd]
        display_str = " ".join(shlex.quote(str(x)) for x in cmd)
    else:
        cmd_list = shlex.split(str(cmd))
        display_str = str(cmd)
    print(f"[RUN] {display_str}")
    res = subprocess.run(cmd_list, shell=False, capture_output=True, text=True)
    if res.returncode != 0 and res.stderr:
        print(f"[ERR] {res.stderr.strip()}")
    return res

def safe_copy(src, dst):
    """Atomically copies `src` to `dst` via a sibling temp file + os.replace to avoid corrupting mmap'd binaries."""
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
    dst_dir = os.path.dirname(os.path.abspath(dst))
    os.makedirs(dst_dir, exist_ok=True)
    tmp_dst = os.path.join(dst_dir, f".{os.path.basename(dst)}.tmp.{os.getpid()}")
    try:
        subprocess.run(["cp", "-f", src, tmp_dst], check=True)
        os.replace(tmp_dst, dst)
    except Exception:
        if os.path.exists(tmp_dst):
            try:
                os.remove(tmp_dst)
            except OSError:
                pass
        raise

# --- Chromium milestone awareness -------------------------------------------
# M141: the chrome://flags#use-angle entry was removed on macOS
#       (https://chromium-review.googlesource.com/c/chromium/src/+/6965659)
# M152: the ANGLE CGL/GL backend was removed from GetAllowedGLImplementations()
#       in ui/gl/init/gl_factory_mac.cc
#       (https://chromium-review.googlesource.com/c/chromium/src/+/7898546,
#        https://issues.chromium.org/issues/519633318).
#       From M152 on, --use-angle=gl is rejected rather than ignored:
#       gl_factory.cc returns kGLImplementationNone and GPU init fails.
ANGLE_FLAG_ENTRY_REMOVED_MILESTONE = 141
ANGLE_GL_BACKEND_REMOVED_MILESTONE = 152
VALIDATED_MILESTONES = (152, 153)


def parse_milestone(version):
    """Extract the Chromium milestone from a framework version directory name.

    e.g. "153.0.8010.53" -> 153. Returns None if it cannot be determined.
    """
    if not version:
        return None
    head = str(version).split(".")[0]
    return int(head) if head.isdigit() else None


class BaseBrowserPatcher:
    name = "Base Chromium Browser"
    slug = "base"
    possible_app_paths = []
    bundle_id = ""
    app_bundle_name = ""
    framework_name = ""
    framework_binary_name = ""
    launcher_name = ""
    launcher_src = ""
    backup_base_dir = ""
    certificate_name = "LocalCodeSigner"

    def __init__(self, repo_root=None, app_path=None, use_spotlight=True):
        if repo_root is None:
            # Fallback to repo root directory (parent of patchers/)
            self.repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        else:
            self.repo_root = repo_root
        self.custom_app_path = app_path
        self.use_spotlight = use_spotlight
        self.app_path = self.find_app()

    def find_via_mdfind(self):
        """Locates the .app bundle dynamically anywhere on macOS using Spotlight."""
        # 1. Search by Bundle Identifier first
        if self.bundle_id:
            try:
                cmd = ["mdfind", f"kMDItemCFBundleIdentifier == '{self.bundle_id}'"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
                if res.returncode == 0:
                    for line in res.stdout.strip().splitlines():
                        line = line.strip()
                        if line.endswith(".app") and os.path.exists(line):
                            return line
            except Exception:
                pass

        # 2. Search by App Bundle filename
        if self.app_bundle_name:
            try:
                cmd = ["mdfind", f"kMDItemFSName == '{self.app_bundle_name}'"]
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
                if res.returncode == 0:
                    for line in res.stdout.strip().splitlines():
                        line = line.strip()
                        if line.endswith(".app") and os.path.exists(line):
                            return line
            except Exception:
                pass

        return None

    def find_app(self):
        """Resolves the browser installation directory using multiple discovery tiers."""
        # Tier 1: Explicit custom path passed by user
        if self.custom_app_path:
            expanded = os.path.abspath(os.path.expanduser(self.custom_app_path))
            return expanded

        # Tier 2: Environment variable override (<BROWSER>_APP_PATH)
        env_key = f"{self.slug.upper()}_APP_PATH"
        if env_key in os.environ:
            env_path = os.path.abspath(os.path.expanduser(os.environ[env_key]))
            if os.path.exists(env_path):
                return env_path

        # Tier 3: Check standard predefined installation paths
        for path in self.possible_app_paths:
            expanded = os.path.expanduser(path)
            if os.path.exists(expanded):
                return expanded

        # Tier 3.5: Check previously discovered custom install path from cache
        if self.slug:
            cached_path = load_state().get("known_paths", {}).get(self.slug)
            if cached_path and os.path.exists(cached_path):
                return cached_path

        # Tier 4: Dynamic system-wide discovery via macOS Spotlight (mdfind)
        if self.use_spotlight:
            found = self.find_via_mdfind()
            if found:
                if self.slug:
                    st = load_state()
                    if st.get("known_paths", {}).get(self.slug) != found:
                        st.setdefault("known_paths", {})[self.slug] = found
                        save_state(st)
                return found

        # Tier 5: Fallback to default expected path
        if self.possible_app_paths:
            return os.path.expanduser(self.possible_app_paths[0])
        return ""

    def is_installed(self):
        return bool(self.app_path and os.path.exists(self.app_path))

    @property
    def frameworks_dir(self):
        return os.path.join(self.app_path, "Contents/Frameworks")

    @property
    def framework_dir(self):
        return os.path.join(self.frameworks_dir, self.framework_name)

    @property
    def versions_dir(self):
        return os.path.join(self.framework_dir, "Versions")

    @property
    def current_link(self):
        return os.path.join(self.versions_dir, "Current")

    def get_current_version(self):
        if os.path.islink(self.current_link) and os.path.exists(self.current_link):
            return os.path.basename(os.path.realpath(self.current_link))
        if os.path.isdir(self.versions_dir):
            candidates = [
                d for d in os.listdir(self.versions_dir)
                if os.path.isdir(os.path.join(self.versions_dir, d)) and not d.startswith(".") and d != "Current"
            ]
            if candidates:
                candidates.sort(key=lambda s: [int(x) if x.isdigit() else 0 for x in s.split(".")])
                return candidates[-1]
        return None

    def get_ver_dir(self, version):
        return os.path.join(self.versions_dir, version)

    def get_framework_bin(self, version):
        return os.path.join(self.get_ver_dir(version), self.framework_binary_name)

    def get_launcher_dst(self):
        return os.path.join(self.app_path, "Contents/MacOS", self.launcher_name)

    def is_launcher_patched(self, launcher_path=None):
        """
        Verify that the launcher is our custom compiled binary that injects --use-angle=gl
        and is signed by our local certificate (LocalCodeSigner).
        """
        if not launcher_path:
            launcher_path = self.get_launcher_dst()
        if not os.path.exists(launcher_path):
            return False

        try:
            with open(launcher_path, "rb") as f:
                content = f.read()
                if b"--use-angle=gl" not in content or b"--disable-video-capture-use-gpu-memory-buffer" not in content or b"ScreenCaptureKitMacScreen" not in content:
                    return False
        except Exception:
            return False

        res = subprocess.run(["codesign", "-dvvv", launcher_path], capture_output=True, text=True)
        if f"Authority={self.certificate_name}" not in res.stderr and f"Authority={self.certificate_name}" not in res.stdout:
            return False

        return True

    def get_backup_dir(self, version):
        return os.path.join(os.path.expanduser(self.backup_base_dir), version)

    def is_already_patched(self, version):
        """Override in subclasses to provide specific fast verification."""
        raise NotImplementedError

    def backup_original(self, version):
        backup_dir = self.get_backup_dir(version)
        os.makedirs(backup_dir, exist_ok=True)
        fw_bin = self.get_framework_bin(version)
        fw_bak = os.path.join(backup_dir, f"{self.framework_binary_name}.original")
        launcher_dst = self.get_launcher_dst()
        launcher_bak = os.path.join(backup_dir, f"{self.launcher_name}.original")

        if os.path.exists(fw_bin) and not os.path.exists(fw_bak):
            print(f"[*] Backing up original framework to {fw_bak}...")
            safe_copy(fw_bin, fw_bak)

        if os.path.exists(launcher_dst) and not os.path.exists(launcher_bak):
            print(f"[*] Backing up original launcher to {launcher_bak}...")
            safe_copy(launcher_dst, launcher_bak)

    def _inspect_running_processes(self):
        """Returns (version_pids_map, main_pids) for active processes belonging to this app bundle."""
        version_pids = {}
        main_pids = set()
        if not self.app_path:
            return version_pids, main_pids
        prefixes = {self.app_path.rstrip("/") + "/"}
        try:
            prefixes.add(os.path.realpath(self.app_path).rstrip("/") + "/")
        except OSError:
            pass
        launcher_dst = self.get_launcher_dst() if self.launcher_name else ""
        launcher_prefixes = set()
        if launcher_dst:
            launcher_prefixes.add(launcher_dst)
            try:
                launcher_prefixes.add(os.path.realpath(launcher_dst))
            except OSError:
                pass
        ver_re = (
            re.compile(re.escape(self.framework_name) + r"/Versions/([^/]+)/")
            if self.framework_name
            else None
        )
        try:
            res = subprocess.run(["ps", "-axo", "pid,args"], capture_output=True, text=True, timeout=5)
            if res.returncode != 0:
                return version_pids, main_pids
            my_pid = str(os.getpid())
            for line in res.stdout.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) < 2:
                    continue
                pid_str, cmdline = parts
                if pid_str == my_pid or "--dump-dom" in cmdline or not pid_str.isdigit():
                    continue
                if any(cmdline.startswith(pref) for pref in prefixes):
                    if _is_ignored_background_helper(cmdline):
                        continue
                    pid = int(pid_str)
                    matched_ver = False
                    if ver_re is not None:
                        m = ver_re.search(cmdline)
                        if m and m.group(1) != "Current":
                            version_pids.setdefault(m.group(1), set()).add(pid)
                            matched_ver = True
                    if not matched_ver and launcher_prefixes:
                        for lp in launcher_prefixes:
                            if cmdline == lp or cmdline.startswith(lp + " "):
                                main_pids.add(pid)
                                break
        except Exception:
            pass
        return version_pids, main_pids

    def get_running_versions(self):
        """Returns the set of framework versions currently loaded by active processes of this browser."""
        version_pids, _ = self._inspect_running_processes()
        return set(version_pids.keys())

    def _select_running_pids(self, version_pids, main_pids, version=None):
        if version is None:
            all_pids = set(main_pids)
            for pids in version_pids.values():
                all_pids.update(pids)
            return all_pids
        if version in version_pids:
            pids = set(version_pids[version])
            # Include the main launcher PID when no other version is currently running
            if len(version_pids) == 1:
                pids.update(main_pids)
            return pids
        # If no helper version strings are visible yet (e.g. during startup), check main process PIDs
        if not version_pids and main_pids:
            return set(main_pids)
        return set()

    def get_running_pids(self, version=None):
        """Returns active PIDs using `version` (or all running app PIDs if version is None)."""
        version_pids, main_pids = self._inspect_running_processes()
        return self._select_running_pids(version_pids, main_pids, version)

    def get_watch_pids(self, version=None):
        """Returns (all_running_pids, watch_pids) preferring main browser PIDs to avoid waking on tab closes."""
        version_pids, main_pids = self._inspect_running_processes()
        all_pids = self._select_running_pids(version_pids, main_pids, version)
        if not all_pids:
            return set(), set()
        if main_pids and (version is None or (version in version_pids and len(version_pids) == 1) or not version_pids):
            return all_pids, set(main_pids)
        return all_pids, all_pids

    def _stat_tuple(self, path):
        if not path:
            return None
        try:
            st = os.stat(path)
            return [st.st_ino, st.st_mtime_ns, st.st_size]
        except OSError:
            return None

    def _get_patcher_signature(self):
        """Signature of the patcher code and launcher source so cache auto-invalidates on patcher updates."""
        parts = [self.slug, str(STATE_SCHEMA_VERSION)]
        check_paths = [
            os.path.abspath(__file__),
            os.path.join(self.repo_root, "patch.py"),
            os.path.join(self.repo_root, self.launcher_src) if self.launcher_src else "",
        ]
        for p in check_paths:
            st = self._stat_tuple(p)
            parts.append(f"{os.path.basename(p)}:{st[1]}:{st[2]}" if st else "missing")
        return "|".join(parts)

    def _collect_bundle_fingerprint(self, version):
        fw_bin = self.get_framework_bin(version) if version else ""
        launcher_dst = self.get_launcher_dst() if self.launcher_name else ""
        info_plist = os.path.join(self.app_path, "Contents/Info.plist")
        code_res = os.path.join(self.app_path, "Contents/_CodeSignature/CodeResources")
        return {
            "fw": self._stat_tuple(fw_bin),
            "launcher": self._stat_tuple(launcher_dst),
            "info": self._stat_tuple(info_plist),
            "codesig": self._stat_tuple(code_res),
        }

    def _is_cached_patched(self, version):
        if not version or not self.app_path:
            return False
        state = load_state()
        entry = state.get("patched", {}).get(self.app_path)
        if not isinstance(entry, dict):
            return False
        if entry.get("version") != version:
            return False
        if entry.get("patcher_sig") != self._get_patcher_signature():
            return False
        fp = self._collect_bundle_fingerprint(version)
        if not fp.get("fw") or not fp.get("launcher"):
            return False
        return entry.get("files") == fp

    def _record_patched_cache(self, version):
        if not version or not self.app_path:
            return
        fp = self._collect_bundle_fingerprint(version)
        if not fp.get("fw") or not fp.get("launcher"):
            return
        state = load_state()
        state["patched"][self.app_path] = {
            "slug": self.slug,
            "version": version,
            "patcher_sig": self._get_patcher_signature(),
            "files": fp,
            "verified_at": int(time.time()),
        }
        save_state(state)

    def _clear_patched_cache(self):
        if not self.app_path:
            return
        state = load_state()
        changed = False
        if self.app_path in state.get("patched", {}):
            del state["patched"][self.app_path]
            changed = True
        prefix = f"{self.app_path}::"
        for k in [k for k in state.get("notified", {}) if k.startswith(prefix)]:
            del state["notified"][k]
            changed = True
        if changed:
            save_state(state)

    def notify_once(self, event_key, title, message, version="", cooldown_sec=86400):
        """Sends a macOS notification at most once per cooldown window for a given (app, version, event)."""
        state = load_state()
        key = f"{self.app_path}::{version}::{event_key}"
        now = int(time.time())
        last_sent = state.get("notified", {}).get(key, 0)
        if isinstance(last_sent, (int, float)) and (now - last_sent) < cooldown_sec:
            return False
        notify(title, message)
        state.setdefault("notified", {})[key] = now
        save_state(state)
        return True

    def clear_notifications(self):
        if not self.app_path:
            return
        state = load_state()
        prefix = f"{self.app_path}::"
        removed = False
        for k in [k for k in state.get("notified", {}) if k.startswith(prefix)]:
            del state["notified"][k]
            removed = True
        if removed:
            save_state(state)

    def check_write_permissions(self, version):
        """Pre-flight check ensuring the target app bundle is writable before creating backups or mutating files."""
        ver_dir = self.get_ver_dir(version)
        dir_paths = [
            self.app_path,
            os.path.join(self.app_path, "Contents"),
            os.path.join(self.app_path, "Contents/MacOS"),
            self.framework_dir,
            self.versions_dir,
            ver_dir,
            os.path.join(ver_dir, "Libraries"),
        ]
        # Framework binary and launcher are replaced atomically via os.replace() in their parent dir,
        # so an existing root-owned hardlink (e.g. from GoogleUpdater) only requires a writable parent dir.
        atomic_files = [
            self.get_framework_bin(version),
            self.get_launcher_dst(),
        ]
        paths_to_check = list(dir_paths)
        for f in atomic_files:
            parent = os.path.dirname(f)
            if os.path.exists(f) and not os.access(f, os.W_OK) and os.access(parent, os.W_OK):
                continue
            paths_to_check.append(f)

        for p in paths_to_check:
            if os.path.exists(p) and not os.access(p, os.W_OK):
                try:
                    owner = pwd.getpwuid(os.stat(p).st_uid).pw_name
                except Exception:
                    owner = str(os.stat(p).st_uid)
                try:
                    current_user = pwd.getpwuid(os.getuid()).pw_name
                except Exception:
                    current_user = os.environ.get("USER", "current user")
                print(f"[!] Permission denied: '{p}' is owned by '{owner}' and is not writable by '{current_user}'.")
                print(f"    To grant ownership so the patcher can modify and code-sign {self.name}, run:")
                print(f'        sudo chown -R $(whoami) "{self.app_path}"')
                print("    (Note: Do NOT run 'sudo python3 patch.py' directly, because the LocalCodeSigner")
                print("     certificate lives in your user login keychain.)")
                return False
        return True

    def clean_obsolete_versions(self, version):
        """Moves obsolete version directories out of the framework bundle to prevent codesign verification failures.
        Preserves any version directory currently in use by a running browser process so active tabs do not break.
        """
        backup_dir = self.get_backup_dir(version)
        os.makedirs(backup_dir, exist_ok=True)
        running_versions = self.get_running_versions()
        if os.path.isdir(self.versions_dir):
            for d in os.listdir(self.versions_dir):
                d_path = os.path.join(self.versions_dir, d)
                if os.path.isdir(d_path) and not d.startswith(".") and d != "Current" and d != version:
                    if d in running_versions:
                        print(f"[*] Preserving version {d} in bundle (currently in use by running {self.name}).")
                        continue
                    print(f"[*] Moving obsolete version {d} out of bundle to {backup_dir}...")
                    dst_obsolete = os.path.join(backup_dir, d)
                    if os.path.exists(dst_obsolete):
                        run(["mv", d_path, f"{dst_obsolete}_{int(time.time())}"])
                    else:
                        run(["mv", d_path, f"{backup_dir}/"])

    def prune_old_backups(self, current_version, keep=2):
        """Retains only the most recent `keep` version backup directories to prevent unbounded disk usage."""
        if not self.backup_base_dir or keep < 1:
            return
        base_dir = os.path.expanduser(self.backup_base_dir)
        if not os.path.isdir(base_dir):
            return
        current_name = os.path.basename(os.path.normpath(self.get_backup_dir(current_version)))
        other_dirs = []
        for entry in os.listdir(base_dir):
            entry_path = os.path.join(base_dir, entry)
            if os.path.isdir(entry_path) and not entry.startswith(".") and entry != current_name:
                try:
                    mtime = os.path.getmtime(entry_path)
                except OSError:
                    mtime = 0
                other_dirs.append((mtime, entry, entry_path))
        other_dirs.sort(key=lambda x: x[0], reverse=True)
        for _, name, path in other_dirs[max(0, keep - 1):]:
            print(f"[*] Pruning old backup {name} from {base_dir}...")
            try:
                shutil.rmtree(path)
            except Exception as e:
                print(f"[!] Warning: Could not remove old backup {path}: {e}")

    def restore(self, version):
        backup_dir = self.get_backup_dir(version)
        fw_bak = os.path.join(backup_dir, f"{self.framework_binary_name}.original")
        launcher_bak = os.path.join(backup_dir, f"{self.launcher_name}.original")
        fw_bin = self.get_framework_bin(version)
        launcher_dst = self.get_launcher_dst()

        restored = False
        if os.path.exists(fw_bak):
            print(f"[*] Restoring {self.name} Framework from backup...")
            safe_copy(fw_bak, fw_bin)
            restored = True
        if os.path.exists(launcher_bak):
            print(f"[*] Restoring {self.name} launcher from backup...")
            safe_copy(launcher_bak, launcher_dst)
            restored = True

        if restored:
            self.clean_obsolete_versions(version)
            print(f"[*] Stripping quarantine and extended attributes from {self.name}...")
            run(f'xattr -cr "{self.app_path}"')
            print(f"[*] Re-signing restored {self.name} with {self.certificate_name}...")
            run(f'codesign --force --sign "{self.certificate_name}" "{fw_bin}"')
            run(f'codesign --force --sign "{self.certificate_name}" "{launcher_dst}"')
            res = run(f'codesign --force --deep --sign "{self.certificate_name}" "{self.app_path}"')
            if res.returncode != 0:
                print(f"[*] Retrying with ad-hoc signature as fallback...")
                run(f'codesign --force --deep -s - "{self.app_path}"')
            
            # Verify signature
            v = run(f'codesign -v "{self.app_path}"')
            if v.returncode == 0:
                print(f"[+] Restored {self.name} {version} successfully and verified valid signature!")
            else:
                print(f"[!] Warning: Restored {self.name} signature verification reported: {v.stderr.strip()}")
            return True
        else:
            print(f"[-] No backup found for {self.name} {version}.")
            return False

    def get_patches(self, version):
        """Return list of (name, orig_bytes, patched_bytes) or regex scanner callable."""
        raise NotImplementedError

    def ensure_certificate(self):
        """Ensures the code-signing certificate exists in the user keychain, creating it if needed."""
        sudo_user = os.environ.get("SUDO_USER")
        if sudo_user and sudo_user != "root":
            check_cmd = ["sudo", "-u", sudo_user, "security", "find-certificate", "-c", self.certificate_name]
        else:
            check_cmd = ["security", "find-certificate", "-c", self.certificate_name]

        res = subprocess.run(check_cmd, capture_output=True, text=True)
        if res.returncode != 0:
            cert_script = os.path.join(self.repo_root, "setup_certificate.sh")
            if os.path.exists(cert_script):
                print(f"[*] Certificate '{self.certificate_name}' not found. Automatically setting up certificate...")
                subprocess.run(["bash", cert_script], check=True)

    def pre_patch_hook(self, version):
        """Standard hook: inject clean ANGLE dylibs (libEGL.dylib, libGLESv2.dylib)."""
        ver_dir = self.get_ver_dir(version)
        lib_dir = os.path.join(ver_dir, "Libraries")
        os.makedirs(lib_dir, exist_ok=True)
        ref_angle_lib = os.path.join(self.repo_root, "angle_dylibs")

        for dylib in ["libEGL.dylib", "libGLESv2.dylib"]:
            src = os.path.join(ref_angle_lib, dylib)
            dst = os.path.join(lib_dir, dylib)
            if not os.path.exists(dst):
                if os.path.exists(src):
                    print(f"[*] {self.name} {version} is missing {dylib}. Injecting bundled ANGLE dylib...")
                    safe_copy(src, dst)
                else:
                    print(f"[!] Warning: Reference dylib not found at {src}")
            else:
                print(f"[*] {self.name} {version} has native {dylib}, keeping original.")

    def post_patch_hook(self, version):
        """Standard hook: clean obsolete versions, ensure Versions/Current and framework root symlinks exist."""
        # 1. Ensure obsolete versions don't break bundle signature
        self.clean_obsolete_versions(version)

        # 2. Ensure Versions/Current symlink points to version
        current_link = os.path.join(self.versions_dir, "Current")
        if not os.path.islink(current_link) or not os.path.exists(current_link):
            print(f"[*] Ensuring Versions/Current symlink points to {version}...")
            run(f'ln -sfn "{version}" "{current_link}"')

        # 3. Ensure Libraries symlink exists at framework root
        fw_lib_link = os.path.join(self.framework_dir, "Libraries")
        if not os.path.islink(fw_lib_link) or not os.path.exists(fw_lib_link):
            print(f"[*] Ensuring Libraries symlink exists at {self.name} Framework root...")
            run(f'ln -sfn "Versions/Current/Libraries" "{fw_lib_link}"')

    def report_milestone_context(self, version):
        """Print what the detected Chromium milestone implies for this patch.

        Informational only - this never blocks patching. Even on builds where
        the GL backend is still present, the launcher shim's zero-copy and
        Skia Graphite mitigations remain useful.
        """
        milestone = parse_milestone(version)
        lo, hi = VALIDATED_MILESTONES

        if milestone is None:
            print(f"[*] Could not determine Chromium milestone from version '{version}'.")
            print(f"    Binary patterns are validated against M{lo}-M{hi}; proceeding anyway.")
            return None

        print(f"[*] Detected Chromium milestone: M{milestone}")

        if milestone < ANGLE_GL_BACKEND_REMOVED_MILESTONE:
            print(f"    Note: the ANGLE GL backend is still present in "
                  f"GetAllowedGLImplementations() on M{milestone}.")
            print("    '--use-angle=gl' works on this build WITHOUT binary patching.")
            if milestone >= ANGLE_FLAG_ENTRY_REMOVED_MILESTONE:
                print(f"    (chrome://flags#use-angle was removed on macOS in "
                      f"M{ANGLE_FLAG_ENTRY_REMOVED_MILESTONE}, so pass the flag on the")
                print("     command line rather than setting it in the browser UI.)")
            print("    Patching is still worthwhile for the zero-copy / Skia Graphite fixes.")
        elif milestone > hi:
            print(f"    Warning: binary patterns are validated against M{lo}-M{hi}.")
            print(f"    M{milestone} is newer - if a pattern below is not found, it has "
                  f"most likely drifted and needs re-deriving.")

        return milestone

    def prepare_binary_patches(self, version):
        """Validates and applies all binary patches in memory without mutating the app bundle on disk.

        Returns the patched bytearray if all patches succeed, or None if any pattern fails.
        """
        fw_bin = self.get_framework_bin(version)
        backup_dir = self.get_backup_dir(version)
        fw_bak = os.path.join(backup_dir, f"{self.framework_binary_name}.original")

        if not os.path.exists(fw_bin):
            print(f"[!] Error: Framework binary not found at {fw_bin}")
            return None

        # Use clean backup as read-only source when it matches this installed build
        # (re-signing with LocalCodeSigner can alter the trailing LC_CODE_SIGNATURE size by a few KB)
        source_bin = fw_bin
        if os.path.exists(fw_bak):
            try:
                size_diff = abs(os.path.getsize(fw_bak) - os.path.getsize(fw_bin))
                already_local_signed = False
                if size_diff > 0 and size_diff < 65536:
                    cs_res = subprocess.run(["codesign", "-dv", fw_bin], capture_output=True, text=True)
                    already_local_signed = f"Authority={self.certificate_name}" in (cs_res.stderr + cs_res.stdout)
                if size_diff == 0 or already_local_signed:
                    print(f"[*] Reading clean original {self.name} framework from backup before patching...")
                    source_bin = fw_bak
            except OSError:
                pass

        milestone = self.report_milestone_context(version)

        print(f"[*] Reading {self.name} framework binary ({os.path.getsize(source_bin):,} bytes)...")
        with open(source_bin, "rb") as f:
            data = bytearray(f.read())

        patches = self.get_patches(version)
        applied_count = 0

        for item in patches:
            if len(item) == 3:
                p_name, orig, pat = item
                idx = data.find(orig)
                if idx != -1:
                    data[idx:idx+len(pat)] = pat
                    print(f"[+] {p_name} applied successfully at {hex(idx)}!")
                    applied_count += 1
                else:
                    if data.find(pat) != -1:
                        print(f"[*] {p_name} is already applied.")
                        applied_count += 1
                    else:
                        print(f"[!] Warning: {p_name} pattern not found!")
                        if milestone and milestone > VALIDATED_MILESTONES[1]:
                            print(f"    (M{milestone} is newer than the validated "
                                  f"M{VALIDATED_MILESTONES[0]}-M{VALIDATED_MILESTONES[1]} range.)")
            elif len(item) == 2 and callable(item[1]):
                p_name, custom_func = item
                success = custom_func(data)
                if success:
                    applied_count += 1

        if applied_count == len(patches):
            print(f"[+] All {applied_count}/{len(patches)} patches confirmed/applied.")
            return data
        else:
            print(f"[!] Patching incomplete ({applied_count}/{len(patches)} applied).")
            return None

    def _write_binary_atomically(self, version, data):
        """Writes patched framework bytes via sibling temp file + os.replace to avoid SIGBUS on mmap'd binaries."""
        fw_bin = self.get_framework_bin(version)
        ver_dir = os.path.dirname(os.path.abspath(fw_bin))
        tmp_path = os.path.join(ver_dir, f".{self.framework_binary_name}.new.{os.getpid()}")
        print(f"[*] Writing updated {self.name} framework binary atomically...")
        try:
            with open(tmp_path, "wb") as f:
                f.write(data)
            shutil.copymode(fw_bin, tmp_path)
            os.replace(tmp_path, fw_bin)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise

    def apply_binary_patches(self, version):
        data = self.prepare_binary_patches(version)
        if data is None:
            return False
        self._write_binary_atomically(version, data)
        return True

    def install_launcher(self, version):
        launcher_src_path = os.path.join(self.repo_root, self.launcher_src)
        launcher_dst = self.get_launcher_dst()

        if not os.path.exists(launcher_src_path):
            print(f"[!] Error: Launcher source not found at {launcher_src_path}")
            return False

        print(f"[*] Compiling native C launcher for {self.name}...")
        tmp_launcher = launcher_dst + ".new"
        cmd = ["clang", "-O2", launcher_src_path, "-o", tmp_launcher]
        if self.launcher_src == "launcher_main.c":
            cmd.extend([
                f'-DFRAMEWORK_NAME="{self.framework_name}"',
                f'-DFRAMEWORK_BIN="{self.framework_binary_name}"',
            ])
        res = run(cmd)
        if res.returncode == 0:
            os.replace(tmp_launcher, launcher_dst)
            print(f"[+] {self.name} launcher installed successfully!")
            return True
        else:
            print(f"[!] Failed to compile launcher for {self.name}!")
            return False

    def codesign(self, version):
        ver_dir = self.get_ver_dir(version)
        fw_bin = self.get_framework_bin(version)
        launcher_dst = self.get_launcher_dst()

        running_versions = self.get_running_versions()
        preserved_running_old = [
            d for d in (os.listdir(self.versions_dir) if os.path.isdir(self.versions_dir) else [])
            if d != version and d != "Current" and not d.startswith(".") and d in running_versions
        ]

        print(f"[*] Stripping quarantine and extended attributes from {self.name}...")
        if preserved_running_old:
            # Avoid touching preserved running version directories inside Versions/
            run(["xattr", "-cr", ver_dir])
            run(["xattr", "-cr", launcher_dst])
        else:
            run(["xattr", "-cr", self.app_path])

        print(f"[*] Re-signing {self.name} components with {self.certificate_name}...")

        # 1. Sign all dylibs in Libraries/
        lib_dir = os.path.join(ver_dir, "Libraries")
        if os.path.isdir(lib_dir):
            for f in os.listdir(lib_dir):
                if f.endswith(".dylib"):
                    run(["codesign", "--force", "--sign", self.certificate_name, os.path.join(lib_dir, f)])

        # 2. Sign Helpers
        helpers_dir = os.path.join(ver_dir, "Helpers")
        if os.path.isdir(helpers_dir):
            for h in os.listdir(helpers_dir):
                h_path = os.path.join(helpers_dir, h)
                if h.endswith(".app"):
                    run(["codesign", "--force", "--deep", "--sign", self.certificate_name, h_path])
                elif os.path.isfile(h_path) and os.access(h_path, os.X_OK):
                    run(["codesign", "--force", "--sign", self.certificate_name, h_path])

        # 3. Sign framework binary, version dir, framework bundle, launcher, and main app
        run(["codesign", "--force", "--sign", self.certificate_name, fw_bin])
        run(["codesign", "--force", "--sign", self.certificate_name, ver_dir])
        run(["codesign", "--force", "--sign", self.certificate_name, self.framework_dir])
        run(["codesign", "--force", "--sign", self.certificate_name, launcher_dst])
        if preserved_running_old:
            # Sign top-level app bundle without --deep so actively running older version(s) stay untouched
            run(["codesign", "--force", "--sign", self.certificate_name, self.app_path])
        else:
            run(["codesign", "--force", "--deep", "--sign", self.certificate_name, self.app_path])

    def verify_signature(self):
        print(f"[*] Verifying {self.name} code signature...")
        v = run(f'codesign -v "{self.app_path}"')
        if v.returncode == 0:
            print(f"[+] Signature VALID! {self.name} is ready to run.")
            return True
        else:
            print(f"[!] Codesign verification warning: {v.stderr.strip()}")
            return False

    def grant_privacy_permissions(self, auto_yes=False):
        """
        Opt-in tool to grant Camera and Microphone authorization in macOS TCC database.
        
        Because the application is re-signed with a local certificate (LocalCodeSigner),
        macOS invalidates previous vendor permissions and silently suppresses interactive
        camera/microphone prompts ('Policy disallows prompt').
        This method dynamically extracts the application's designated requirement, compiles
        the binary csreq structure, creates a safety backup of TCC.db, and inserts/updates
        authorization records in:
        ~/Library/Application Support/com.apple.TCC/TCC.db
        """
        bundle_id = self.bundle_id
        if not bundle_id and os.path.exists(self.app_path):
            info_plist = os.path.join(self.app_path, "Contents/Info.plist")
            if os.path.exists(info_plist):
                try:
                    import plistlib
                    with open(info_plist, "rb") as f:
                        plist = plistlib.load(f)
                    bundle_id = plist.get("CFBundleIdentifier", "")
                except Exception:
                    pass

        if not bundle_id:
            print(f"[*] Skipping privacy permissions: bundle_id not set for {self.name}.")
            return False

        if not os.path.exists(self.app_path):
            print(f"[!] Cannot grant permissions: {self.app_path} does not exist.")
            return False

        tcc_db_dir = os.path.expanduser("~/Library/Application Support/com.apple.TCC")
        tcc_db = os.path.join(tcc_db_dir, "TCC.db")

        if not os.path.exists(tcc_db):
            print(f"[!] User TCC database not found at {tcc_db}.")
            return False

        print(f"\n[*] Privacy Permission Notice:")
        print(f"    Modifying macOS TCC permissions directly requires user consent and")
        print(f"    may fail unless Terminal has Full Disk Access (FDA) in System Settings.")
        print(f"    This will inject Camera & Microphone authorization for {self.name}")
        print(f"    ({bundle_id}) into your user TCC database.")

        if not auto_yes:
            if not sys.stdin.isatty():
                print("[-] Non-interactive session detected and -y/--yes was not specified. Aborting.")
                return False
            try:
                choice = input(f"\nProceed with granting Camera & Microphone permissions for {self.name}? [y/N]: ").strip().lower()
                if choice not in ("y", "yes"):
                    print("[-] Canceled by user.")
                    return False
            except (KeyboardInterrupt, EOFError):
                print("\n[-] Canceled by user.")
                return False

        print(f"[*] Configuring macOS privacy permissions (Camera & Microphone) for {self.name}...")

        # 1. Extract designated requirement from codesign
        res = subprocess.run(["codesign", "-d", "-r-", self.app_path], capture_output=True, text=True)
        req_str = ""
        for line in (res.stdout + "\n" + res.stderr).splitlines():
            if "designated =>" in line:
                req_str = line.split("designated =>", 1)[1].strip()
                break

        if not req_str:
            print(f"[!] Warning: Could not extract designated code requirement from {self.app_path}.")
            return False

        # 2. Compile requirement into binary csreq format using csreq tool
        import tempfile
        csreq_blob = None
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tmp:
                tmp_path = tmp.name
            p = subprocess.run(
                ["csreq", "-r-", "-b", tmp_path],
                input=req_str.encode("utf-8"),
                capture_output=True
            )
            if p.returncode == 0 and os.path.exists(tmp_path):
                with open(tmp_path, "rb") as f:
                    csreq_blob = f.read()
            else:
                err_msg = p.stderr.decode("utf-8", errors="ignore").strip() if p.stderr else "csreq failed"
                print(f"[!] Warning: csreq compilation failed: {err_msg}")
        except Exception as e:
            print(f"[!] Warning: Failed to run csreq compiler: {e}")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        if not csreq_blob:
            print(f"[!] Warning: Could not compile binary code requirement for {bundle_id}.")
            return False

        # 3. Create safety backup of TCC.db before modification
        import time
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        bak_path = f"{tcc_db}.bak_{timestamp}"
        try:
            shutil.copy2(tcc_db, bak_path)
            print(f"[+] Safety backup of TCC.db created at:")
            print(f"    {bak_path}")
        except Exception as e:
            print(f"[!] Error: Failed to create safety backup of TCC.db: {e}")
            print("[-] Aborting modification to protect database integrity.")
            return False

        # 4. Update the user TCC database
        import sqlite3
        services = [
            ("kTCCServiceCamera", "Camera"),
            ("kTCCServiceMicrophone", "Microphone")
        ]

        conn = None
        try:
            conn = sqlite3.connect(tcc_db)
            cur = conn.cursor()
            app_prefix_pattern = f"{self.app_path.rstrip('/')}/%"
            for service_id, label in services:
                # Remove only existing bundle-id or path entries belonging to this exact app bundle
                cur.execute(
                    "DELETE FROM access WHERE service = ? AND (client = ? OR client = ? OR client LIKE ?)",
                    (service_id, bundle_id, self.app_path, app_prefix_pattern)
                )
                cur.execute("""
                    INSERT OR REPLACE INTO access (
                        service, client, client_type, auth_value, auth_reason, auth_version, csreq, indirect_object_identifier
                    ) VALUES (?, ?, 0, 2, 4, 1, ?, 'UNUSED')
                """, (service_id, bundle_id, sqlite3.Binary(csreq_blob)))
            conn.commit()
            print(f"[+] Successfully granted Camera & Microphone permissions for {self.name} ({bundle_id}).")
        except Exception as e:
            print(f"[!] Warning: Failed to update TCC database: {e}")
            print("    (If macOS blocked access, grant Terminal Full Disk Access in System Settings > Privacy & Security).")
            print(f"    You can restore your TCC database anytime from: {bak_path}")
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        # 5. Refresh macOS privacy daemon (tccd)
        try:
            uid = os.getuid()
            subprocess.run(["launchctl", "kickstart", "-k", f"gui/{uid}/com.apple.tccd"], capture_output=True)
            print(f"[+] macOS privacy daemon (tccd) refreshed.")
        except Exception as e:
            print(f"[*] Note: Could not kickstart tccd: {e}")

        # 6. Check if application is currently running
        try:
            if self.launcher_name:
                res = subprocess.run(["pgrep", "-x", self.launcher_name], capture_output=True, text=True)
                if res.returncode == 0:
                    print(f"[*] Note: {self.name} is currently running. Please restart it (Cmd+Q) for permissions to take effect.")
        except Exception:
            pass

        return True

    def probe_gpu_status(self):
        """Launches a fast, headless WebGL probe to query the active GPU renderer in runtime.
        Returns:
            tuple: (status: str, renderer: str)
            status can be: 'HARDWARE' | 'SOFTWARE' | 'DISABLED' | 'ERROR' | 'TIMEOUT' | 'NOT_FOUND'
        """
        launcher_dst = self.get_launcher_dst()
        if not os.path.exists(launcher_dst):
            return "NOT_FOUND", f"Executable not found at {launcher_dst}"

        import base64, subprocess, re
        probe_html = (
            "<!DOCTYPE html><html><body><div id=\"gpu_result\">WAITING</div><script>\n"
            "try {\n"
            "  const c = document.createElement('canvas');\n"
            "  const gl = c.getContext('webgl') || c.getContext('experimental-webgl');\n"
            "  if (!gl) {\n"
            "    document.getElementById('gpu_result').innerText = 'DISABLED';\n"
            "  } else {\n"
            "    const ext = gl.getExtension('WEBGL_debug_renderer_info');\n"
            "    const r = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : 'ENABLED_NO_INFO';\n"
            "    document.getElementById('gpu_result').innerText = r;\n"
            "  }\n"
            "} catch(e) {\n"
            "  document.getElementById('gpu_result').innerText = 'ERROR:' + e.message;\n"
            "}\n"
            "</script></body></html>"
        )
        b64 = base64.b64encode(probe_html.encode("utf-8")).decode("ascii")
        data_uri = f"data:text/html;base64,{b64}"

        # Chrome, Brave, and Helium support --headless=new; Opera works best with --headless
        flag_headless = "--headless" if self.slug == "opera" else "--headless=new"
        cmd = [launcher_dst, flag_headless, "--dump-dom", data_uri]

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            m = re.search(r"<div id=\"gpu_result\">(.*?)</div>", res.stdout)
            if m:
                renderer = m.group(1).strip()
                if renderer == "DISABLED":
                    return "DISABLED", "Hardware acceleration / WebGL is disabled by Chromium"
                elif any(s in renderer for s in ["SwiftShader", "Software", "llvmpipe"]):
                    return "SOFTWARE", renderer
                elif renderer.startswith("ERROR:"):
                    return "ERROR", renderer
                else:
                    return "HARDWARE", renderer
            return "UNKNOWN", "Could not parse probe output"
        except subprocess.TimeoutExpired:
            return "TIMEOUT", "Process timed out during GPU probe"
        except Exception as e:
            return "ERROR", str(e)

    def _bundle_snapshot(self):
        """Returns (entry_count, total_size, max_mtime_ns) for files/dirs inside self.app_path."""
        count = 0
        total_size = 0
        max_mtime = 0
        for root, dirs, files in os.walk(self.app_path, followlinks=False):
            for name in dirs + files:
                count += 1
                p = os.path.join(root, name)
                try:
                    st = os.lstat(p)
                    total_size += st.st_size
                    if st.st_mtime_ns > max_mtime:
                        max_mtime = st.st_mtime_ns
                except OSError:
                    pass
        return count, total_size, max_mtime

    def _wait_for_bundle_stable(self, poll_interval=1.5, stable_checks=2, max_wait=120):
        """Waits until the .app bundle stops changing (e.g. Finder copy from DMG or updater swap).

        Returns True once stable, or False if the bundle disappeared or kept mutating past max_wait.
        """
        deadline = time.monotonic() + max_wait
        prev = self._bundle_snapshot()
        stable = 0
        warned = False
        while stable < stable_checks:
            if time.monotonic() >= deadline:
                print(f"[*] {self.name} bundle is still changing after {max_wait}s; skipping this run safely.")
                return False
            time.sleep(poll_interval)
            if not os.path.exists(self.app_path):
                return False
            curr = self._bundle_snapshot()
            if curr == prev and curr[0] > 0:
                stable += 1
            else:
                if not warned:
                    print(f"[*] {self.name} bundle is actively being copied or updated; waiting for completion...")
                    warned = True
                prev = curr
                stable = 0
        return True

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
            print(f" Action: Inject macOS Privacy Permissions (Camera & Mic)")
            print(f"{'='*60}")
            ok = self.grant_privacy_permissions(auto_yes=auto_yes)
            return 0 if ok else 1

        if auto and not check_only and not restore_mode and not test_gpu and not force:
            # Fast-path stat cache: avoids bundle walks and 300MB reads on periodic StartInterval checks
            quick_ver = self.get_current_version()
            if quick_ver and self._is_cached_patched(quick_ver):
                self.last_auto_status = "cached_ok"
                return 0
            # Cache missed (new version, fresh install, or first run): wait for bundle writes to settle
            if not skip_stability_wait and not self._wait_for_bundle_stable():
                self.last_auto_status = "unstable"
                return 0

        current_ver = self.get_current_version()
        if not current_ver:
            print(f"[{format_timestamp()}] [!] Error: Could not determine {self.name} version.")
            self.last_auto_status = "failed"
            return 1

        if auto:
            print(f"\n[{format_timestamp()}] " + "=" * 40)
            print(f" [{self.name}] Target: {self.app_path} (v{current_ver})")
            print("=" * 60)
        else:
            print(f"\n{'='*60}")
            print(f" [{self.name}] Target: {self.app_path} (v{current_ver})")
            print(f"{'='*60}")

        if restore_mode:
            if not self.check_write_permissions(current_ver):
                return 1
            success = self.restore(current_ver)
            if success:
                self._clear_patched_cache()
            return 0 if success else 1

        if test_gpu:
            print(f"[*] Running headless WebGL hardware acceleration probe for {self.name}...")
            status, info = self.probe_gpu_status()
            if status == "HARDWARE":
                print(f"[+] GPU Status: [HARDWARE ACCELERATED]")
                print(f"    Renderer  : {info}")
                return 0
            elif status == "SOFTWARE":
                print(f"[!] GPU Status: [SOFTWARE FALLBACK] (CPU rendering)")
                print(f"    Renderer  : {info}")
                return 1
            elif status == "DISABLED":
                print(f"[-] GPU Status: [DISABLED] (Chromium context lost / disabled GPU)")
                print(f"    Details   : {info}")
                return 1
            else:
                print(f"[!] GPU Status: [{status}]")
                print(f"    Details   : {info}")
                return 1

        if check_only:
            is_patched = self.is_already_patched(current_ver)
            if is_patched:
                print(f"[+] {self.name} {current_ver} is ALREADY patched.")
                self._record_patched_cache(current_ver)
            else:
                print(f"[-] {self.name} {current_ver} is NOT patched.")
            return 0 if is_patched else 1

        if not force:
            if self.is_already_patched(current_ver):
                print(f"[+] {self.name} {current_ver} is ALREADY patched. Nothing to do (use --force to re-apply).")
                self._record_patched_cache(current_ver)
                self.clear_notifications()
                self.last_auto_status = "already_patched"
                return 0
            print(f"[!] Unpatched {self.name} detected ({current_ver})! Starting patch...")

        # 0. Guard against disrupting actively running processes of the same target version in background mode
        running_pids = self.get_running_pids(current_ver)
        if running_pids:
            if auto:
                print(f"[*] {self.name} {current_ver} is currently running. Deferring patch until it quits.")
                print(f"    Quit {self.name} (Cmd+Q) and wait for the completion notification before reopening.")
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
            else:
                print(f"[!] Warning: {self.name} {current_ver} is currently running. Quit and relaunch (Cmd+Q) after patching.")

        # Acquire per-patcher mutation lock so concurrent manual and background runs never race
        patch_lock = acquire_file_lock("patch.lock", blocking=not auto)
        if patch_lock is None:
            print(f"[*] Another patch operation is already in progress. Skipping {self.name} for now.")
            self.last_auto_status = "busy"
            return 0

        try:
            # Re-check after acquiring lock in case another process just patched it
            if not force and self.is_already_patched(current_ver):
                print(f"[+] {self.name} {current_ver} was already patched by another run.")
                self._record_patched_cache(current_ver)
                self.clear_notifications()
                self.last_auto_status = "already_patched"
                return 0

            # 1. Pre-flight write permission check before creating backups or modifying bundle
            if not self.check_write_permissions(current_ver):
                self.last_auto_status = "failed"
                if auto and notify_user:
                    self.notify_once(
                        "permission_denied",
                        f"{self.name} GPU Patch Failed",
                        f"Permission denied on {self.name}. Fix ownership with sudo chown -R $(whoami) \"{self.app_path}\".",
                        version=current_ver,
                    )
                return 1

            if auto and notify_user:
                notify(
                    f"{self.name} GPU Patch",
                    f"Patching {self.name} {current_ver} in the background. Please wait for the completion notification before reopening.",
                )

            # 2. Validate & prepare all binary patches in memory BEFORE mutating anything on disk
            patched_data = self.prepare_binary_patches(current_ver)
            if patched_data is None:
                print(f"[!] Aborting before modifying {self.name} (original app bundle and signature left untouched).")
                self.last_auto_status = "failed"
                if auto and notify_user:
                    self.notify_once(
                        "pattern_mismatch",
                        f"{self.name} GPU Patch Failed",
                        f"Binary patch patterns did not match {self.name} {current_ver}. Update the patcher and check chrome_macpro_gpu_patch.log.",
                        version=current_ver,
                    )
                return 1

            # 3. Ensure Code Signing Certificate
            self.ensure_certificate()

            # 4. Backup original binaries
            self.backup_original(current_ver)

            # 5. Pre-patch hook (ANGLE dylibs)
            self.pre_patch_hook(current_ver)

            # 6. Write patched framework binary atomically
            self._write_binary_atomically(current_ver, patched_data)

            # 7. Install launcher
            if not self.install_launcher(current_ver):
                print(f"[!] Launcher installation failed for {self.name}. Rolling back...")
                self.restore(current_ver)
                self.last_auto_status = "failed"
                if auto and notify_user:
                    self.notify_once(
                        "launcher_failed",
                        f"{self.name} GPU Patch Failed",
                        f"Launcher build failed for {self.name} {current_ver}. Rolled back to original. Check chrome_macpro_gpu_patch.log.",
                        version=current_ver,
                    )
                return 1

            # 8. Post-patch hook (preserves any older running version in Versions/)
            self.post_patch_hook(current_ver)

            # 9. Codesign
            self.codesign(current_ver)

            # 10. Verification & old backup pruning
            sig_ok = self.verify_signature()
            self.prune_old_backups(current_ver, keep=2)

            if sig_ok:
                self._record_patched_cache(current_ver)
                self.clear_notifications()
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
                print(f"[!] Codesign check returned warnings for {self.name}.")
                self.last_auto_status = "patched_warn"
                if auto and notify_user:
                    self.notify_once(
                        "codesign_warn",
                        f"{self.name} GPU Patch Warning",
                        f"{self.name} {current_ver} patched, but codesign verification reported warnings. Check chrome_macpro_gpu_patch.log.",
                        version=current_ver,
                    )
                return 0
        finally:
            release_file_lock(patch_lock)


def wait_and_patch_deferred(
    deferred_patchers,
    all_targets,
    notify_user=False,
    max_wait=None,
    rescan_interval=None,
    discover_targets=None,
):
    """Waits with near-zero CPU for deferred running apps to exit, then patches them immediately.

    Uses macOS kqueue (KQ_FILTER_PROC / KQ_NOTE_EXIT) when available, with a safe polling fallback.
    Waits until all deferred apps exit (or are patched/uninstalled) with no blind restart gap,
    periodically rescanning other apps (and newly installed browsers) every `rescan_interval` seconds
    or immediately on SIGUSR1.
    """
    if not deferred_patchers:
        return 0

    if max_wait is None:
        raw_wait = os.environ.get("CHROME_GPU_PATCH_WAIT_SECONDS", "").strip().lower()
        if raw_wait and raw_wait not in ("none", "inf", "infinite"):
            try:
                max_wait = float(raw_wait)
            except ValueError:
                max_wait = None
    if max_wait is not None and max_wait <= 0:
        return 0

    if rescan_interval is None:
        try:
            rescan_interval = float(os.environ.get("CHROME_GPU_PATCH_RESCAN_SECONDS", "300"))
        except ValueError:
            rescan_interval = 300.0
    if rescan_interval <= 0:
        rescan_interval = 300.0

    current_targets = list(all_targets)
    pending = {p.app_path: (p, getattr(p, "last_deferred_version", None)) for p in deferred_patchers}
    stop_flag = {"stop": False, "rescan": False}

    # Non-blocking self-pipe wakes kqueue/select immediately on SIGUSR1/SIGTERM/SIGINT (bypasses PEP 475 EINTR retry)
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)

    def _wake_pipe():
        try:
            os.write(wake_w, b"\x01")
        except OSError:
            pass

    def _drain_pipe():
        try:
            while os.read(wake_r, 64):
                pass
        except OSError:
            pass

    prev_term = signal.getsignal(signal.SIGTERM)
    prev_int = signal.getsignal(signal.SIGINT)
    prev_usr1 = signal.getsignal(signal.SIGUSR1) if hasattr(signal, "SIGUSR1") else None

    def _on_stop(signum, frame):
        stop_flag["stop"] = True
        _wake_pipe()

    def _on_rescan(signum, frame):
        stop_flag["rescan"] = True
        _wake_pipe()

    global _ACTIVE_WAKE_FN
    prev_wake_fn = _ACTIVE_WAKE_FN
    _ACTIVE_WAKE_FN = _wake_pipe
    if consume_rescan_requested():
        stop_flag["rescan"] = True

    signal.signal(signal.SIGTERM, _on_stop)
    signal.signal(signal.SIGINT, _on_stop)
    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, _on_rescan)

    deadline = (time.monotonic() + max_wait) if max_wait is not None else None
    next_rescan = time.monotonic() + rescan_interval
    exit_code = 0

    try:
        while pending and not stop_flag["stop"]:
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                break

            _drain_pipe()
            if consume_rescan_requested():
                stop_flag["rescan"] = True
            if stop_flag["rescan"] or now >= next_rescan:
                stop_flag["rescan"] = False
                next_rescan = time.monotonic() + rescan_interval
                if discover_targets is not None:
                    try:
                        current_targets = list(discover_targets())
                    except Exception:
                        pass
                for other in current_targets:
                    if other.app_path in pending:
                        continue
                    code = other.run_patch(auto=True, notify_user=notify_user)
                    if getattr(other, "last_auto_status", None) == "deferred_running":
                        pending[other.app_path] = (other, getattr(other, "last_deferred_version", None))
                    elif code != 0:
                        exit_code = code

            watch_pid_map = {}
            ready_now = []
            for app_path, (patcher, target_ver) in list(pending.items()):
                if not patcher.is_installed():
                    pending.pop(app_path, None)
                    continue
                cur_ver = patcher.get_current_version()
                if cur_ver and patcher._is_cached_patched(cur_ver):
                    pending.pop(app_path, None)
                    continue
                check_ver = cur_ver or target_ver
                all_pids, watch_pids = patcher.get_watch_pids(check_ver)
                if not all_pids:
                    ready_now.append((app_path, patcher, target_ver, cur_ver))
                else:
                    for pid in watch_pids:
                        watch_pid_map[pid] = app_path

            if not pending:
                break

            if ready_now:
                # Brief pause so helper teardown finishes without adding a multi-second race window
                time.sleep(0.3)
                for app_path, patcher, orig_ver, cur_ver in ready_now:
                    if stop_flag["stop"]:
                        break
                    check_ver = cur_ver or orig_ver
                    if patcher.get_running_pids(check_ver):
                        continue
                    print(f"[{format_timestamp()}] [*] {patcher.name} exited. Applying deferred GPU patch...")
                    same_ver = orig_ver is not None and cur_ver == orig_ver
                    code = patcher.run_patch(
                        auto=True,
                        notify_user=notify_user,
                        skip_stability_wait=same_ver,
                    )
                    if getattr(patcher, "last_auto_status", None) == "deferred_running":
                        pending[app_path] = (patcher, getattr(patcher, "last_deferred_version", check_ver))
                    else:
                        pending.pop(app_path, None)
                        if code != 0:
                            exit_code = code
                continue

            now = time.monotonic()
            if stop_flag["stop"]:
                break
            until_rescan = max(0.05, next_rescan - now)
            if deadline is not None:
                remaining = deadline - now
                if remaining <= 0:
                    break
                wait_slice = min(remaining, until_rescan)
            else:
                wait_slice = until_rescan

            used_kqueue = False
            if hasattr(select, "kqueue") and hasattr(select, "KQ_FILTER_PROC"):
                kq = None
                try:
                    kq = select.kqueue()
                    # Watch self-pipe so signals wake kqueue immediately
                    kq.control([
                        select.kevent(
                            wake_r,
                            filter=select.KQ_FILTER_READ,
                            flags=select.KQ_EV_ADD,
                        )
                    ], 0, 0)
                    attached = 0
                    pid_already_exited = False
                    attach_failed = False
                    for pid in list(watch_pid_map.keys()):
                        try:
                            ev = select.kevent(
                                pid,
                                filter=select.KQ_FILTER_PROC,
                                flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                fflags=select.KQ_NOTE_EXIT,
                            )
                            kq.control([ev], 0, 0)
                            attached += 1
                        except OSError as exc:
                            if exc.errno == errno.ESRCH:
                                pid_already_exited = True
                            else:
                                attach_failed = True
                            break
                    if pid_already_exited:
                        continue
                    if attached > 0 and not attach_failed:
                        used_kqueue = True
                        try:
                            kq.control(None, max(1, attached + 1), wait_slice)
                        except InterruptedError:
                            pass
                except OSError:
                    used_kqueue = False
                finally:
                    if kq is not None:
                        try:
                            kq.close()
                        except OSError:
                            pass

            if not used_kqueue:
                slice_end = time.monotonic() + wait_slice
                if deadline is not None:
                    slice_end = min(deadline, slice_end)
                while time.monotonic() < slice_end and not stop_flag["stop"] and not stop_flag["rescan"]:
                    exited_any = False
                    for pid in list(watch_pid_map.keys()):
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            exited_any = True
                            break
                        except PermissionError:
                            pass
                    if exited_any:
                        break
                    step = min(1.0, max(0.05, slice_end - time.monotonic()))
                    try:
                        select.select([wake_r], [], [], step)
                    except (InterruptedError, OSError):
                        pass
    finally:
        _ACTIVE_WAKE_FN = prev_wake_fn
        signal.signal(signal.SIGTERM, prev_term)
        signal.signal(signal.SIGINT, prev_int)
        if prev_usr1 is not None and hasattr(signal, "SIGUSR1"):
            signal.signal(signal.SIGUSR1, prev_usr1)
        for fd in (wake_r, wake_w):
            try:
                os.close(fd)
            except OSError:
                pass

    return exit_code
