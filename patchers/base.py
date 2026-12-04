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
import shutil
import subprocess
import glob
import time
import shlex

def notify(title, message):
    try:
        esc_title = str(title).replace("\\", "\\\\").replace('"', '\\"')
        esc_msg = str(message).replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run([
            "osascript", "-e",
            f'display notification "{esc_msg}" with title "{esc_title}" sound name "Glass"'
        ], capture_output=True)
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

    def __init__(self, repo_root=None, app_path=None):
        if repo_root is None:
            # Fallback to repo root directory (parent of patchers/)
            self.repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        else:
            self.repo_root = repo_root
        self.custom_app_path = app_path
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

        # Tier 4: Dynamic system-wide discovery via macOS Spotlight (mdfind)
        found = self.find_via_mdfind()
        if found:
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

    def get_running_versions(self):
        """Returns the set of framework versions currently loaded by active processes of this browser."""
        running_versions = set()
        if not self.app_path or not self.framework_name:
            return running_versions
        prefixes = {self.app_path.rstrip("/") + "/"}
        try:
            prefixes.add(os.path.realpath(self.app_path).rstrip("/") + "/")
        except OSError:
            pass
        ver_re = re.compile(re.escape(self.framework_name) + r"/Versions/([^/]+)/")
        try:
            res = subprocess.run(["ps", "-axo", "pid,args"], capture_output=True, text=True, timeout=5)
            if res.returncode != 0:
                return running_versions
            my_pid = str(os.getpid())
            for line in res.stdout.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) < 2:
                    continue
                pid_str, cmdline = parts
                if pid_str == my_pid or "--dump-dom" in cmdline:
                    continue
                if any(cmdline.startswith(pref) for pref in prefixes):
                    m = ver_re.search(cmdline)
                    if m and m.group(1) != "Current":
                        running_versions.add(m.group(1))
        except Exception:
            pass
        return running_versions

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

    def run_patch(self, auto=False, notify_user=False, check_only=False, restore_mode=False, force=False, test_gpu=False, fix_permissions=False, auto_yes=False):
        if not self.is_installed():
            print(f"[-] {self.name} is not installed at {self.app_path}.")
            return 1

        if fix_permissions:
            print(f"\n{'='*60}")
            print(f" [{self.name}] Target: {self.app_path}")
            print(f" Action: Inject macOS Privacy Permissions (Camera & Mic)")
            print(f"{'='*60}")
            ok = self.grant_privacy_permissions(auto_yes=auto_yes)
            return 0 if ok else 1

        if auto and not check_only and not restore_mode and not test_gpu:
            # Wait for Finder DMG copies or background updaters to finish before inspecting/modifying
            if not self._wait_for_bundle_stable():
                return 0

        current_ver = self.get_current_version()
        if not current_ver:
            print(f"[!] Error: Could not determine {self.name} version.")
            return 1

        print(f"\n{'='*60}")
        print(f" [{self.name}] Target: {self.app_path} (v{current_ver})")
        print(f"{'='*60}")

        if restore_mode:
            if not self.check_write_permissions(current_ver):
                return 1
            success = self.restore(current_ver)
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
            else:
                print(f"[-] {self.name} {current_ver} is NOT patched.")
            return 0 if is_patched else 1

        if not force:
            if self.is_already_patched(current_ver):
                print(f"[+] {self.name} {current_ver} is ALREADY patched. Nothing to do (use --force to re-apply).")
                return 0
            print(f"[!] Unpatched {self.name} detected ({current_ver})! Starting patch...")

        # 0. Guard against disrupting actively running processes of the same target version in background mode
        running_versions = self.get_running_versions()
        if current_ver in running_versions:
            if auto:
                print(f"[*] {self.name} {current_ver} is currently running. Skipping background patch to avoid disrupting active tabs.")
                print(f"    Quit {self.name} (Cmd+Q) and re-run 'python3 patch.py {self.slug}' when convenient.")
                return 0
            else:
                print(f"[!] Warning: {self.name} {current_ver} is currently running. Quit and relaunch (Cmd+Q) after patching.")

        # 1. Pre-flight write permission check before creating backups or modifying bundle
        if not self.check_write_permissions(current_ver):
            return 1

        # 2. Validate & prepare all binary patches in memory BEFORE mutating anything on disk
        patched_data = self.prepare_binary_patches(current_ver)
        if patched_data is None:
            print(f"[!] Aborting before modifying {self.name} (original app bundle and signature left untouched).")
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
            return 1

        # 8. Post-patch hook (preserves any older running version in Versions/)
        self.post_patch_hook(current_ver)

        # 9. Codesign
        self.codesign(current_ver)

        # 10. Verification & old backup pruning
        sig_ok = self.verify_signature()
        self.prune_old_backups(current_ver, keep=2)

        if sig_ok:
            if notify_user or auto:
                notify(f"{self.name} GPU Patch", f"{self.name} {current_ver} has been patched successfully for your AMD GPU!")
            return 0
        else:
            print(f"[!] Codesign check returned warnings for {self.name}.")
            return 0
