#!/usr/bin/env python3
"""
Figma Desktop Patcher for macOS Legacy GPUs (NVIDIA Kepler / AMD FirePro / OCLP).
Inherits from BaseElectronPatcher.

Figma Desktop (v126.x+) bundles Electron 44+ / Chromium 152+, where:
  1. Chromium M152 removed ANGLE OpenGL from GetAllowedGLImplementations().
  2. Electron statically links ANGLE (Metal/SwiftShader) unless --use-dynamic-angle
     is passed to load libEGL.dylib / libGLESv2.dylib from Libraries/.
  3. ScopedEGLSurfaceIOSurface::ValidateTarget rejects GL_TEXTURE_RECTANGLE_ARB (0x84f5)
     or GL_TEXTURE_2D (0x0de1) mismatches on ANGLE/OpenGL.

This patcher:
  - Backs up the original Electron Framework and Figma executable.
  - Copies CGL-enabled angle_dylibs (libEGL.dylib, libGLESv2.dylib) into Libraries/.
  - Patches Electron Framework (GetAllowedGLImplementations + ValidateTarget).
  - Installs a launcher wrapper shim passing --use-angle=gl, --use-dynamic-angle,
    and legacy GPU compatibility flags (without disabling the GPU sandbox).
  - Re-signs with LocalCodeSigner while preserving entitlements (JIT, Camera, Mic).
  - Supports full rollback via --restore figma.
"""
import os
import re
import shutil
import subprocess
from .base import BaseElectronPatcher
from ..base import safe_copy


FIGMA_INJECTED_FLAGS = [
    "--use-angle=gl",
    "--use-dynamic-angle",
    "--ignore-gpu-blocklist",
    "--disable-features=SkiaGraphite,MediaGmbVideoFramePoolMappableSI,ScreenCaptureKitMacScreen,kScreenCaptureKitMacScreen,ScreenCaptureKitDeviceMac",
    "--disable-zero-copy",
    "--ui-disable-zero-copy",
    "--disable-gpu-memory-buffer-compositor-resources",
    "--disable-gpu-memory-buffer-video-frames",
    "--disable-video-capture-use-gpu-memory-buffer",
    "--disable-accelerated-video-decode",
    "--disable-accelerated-2d-canvas",
    "--disable-partial-raster",
]


class FigmaPatcher(BaseElectronPatcher):
    name = "Figma Desktop"
    slug = "figma"
    bundle_id = "com.figma.Desktop"
    executable_name = "Figma"
    backup_base_dir = "~/.figma_macpro_backups"
    possible_app_paths = [
        "/Applications/Figma.app",
        os.path.expanduser("~/Applications/Figma.app"),
    ]

    # Pattern 1: GetAllowedGLImplementations() in M152+
    # Matches movabsq $0x700000009, %rax ... movabsq $0x600000009, %rcx
    _P1_ORIG_RE = re.compile(
        rb"\x48\xb8\x09\x00\x00\x00\x07\x00\x00\x00.{1,64}\x48\xb9\x09\x00\x00\x00\x06\x00\x00\x00",
        re.DOTALL,
    )
    _P1_PATCHED_RE = re.compile(
        rb"\x48\xb8\x09\x00\x00\x00\x02\x00\x00\x00.{1,64}\x48\xb9\x09\x00\x00\x00\x06\x00\x00\x00",
        re.DOTALL,
    )

    # Pattern 5: IOSurfaceImageBackingFactory passing gl_target = 0x0de1 in %r9d before tail-calling backing ctor
    _P5_ORIG_RE = re.compile(
        rb"(\x41\xb9)\xe1\x0d\x00\x00(\x48\x83\xc4\x08\x5b\x41\x5c\x41\x5d\x41\x5e\x41\x5f\x5d\xe9)",
        re.DOTALL,
    )
    _P5_PATCHED_RE = re.compile(
        rb"\x41\xb9\xf5\x84\x00\x00\x48\x83\xc4\x08\x5b\x41\x5c\x41\x5d\x41\x5e\x41\x5f\x5d\xe9",
        re.DOTALL,
    )

    # Pattern 6: ScopedEGLSurfaceIOSurface::ValidateTarget()
    # Matches prologue (push rbp; mov rbp, rsp) followed by 0x84f5, 0x0de1, and 0x305f
    _P6_BODY_RE = (
        rb"(?:\x41[\x50-\x57]|[\x50-\x57]){0,6}"
        rb"(?:\x48\x83\xec.|\x48\x81\xec.{4})"
        rb".{0,24}\xf5\x84\x00\x00"
        rb".{1,32}\xe1\x0d\x00\x00"
        rb".{1,160}\x5f\x30\x00\x00"
    )
    _P6_ORIG_RE = re.compile(rb"\x55\x48\x89\xe5" + _P6_BODY_RE, re.DOTALL)
    _P6_PATCHED_RE = re.compile(rb"\xb0\x01\xc3\x90" + _P6_BODY_RE, re.DOTALL)

    # Pattern 7: IOSurfaceImageBacking gl_target_ = 0x0de1
    _P7_ORIG_RE = re.compile(
        rb"(\xc7\x83..\x00\x00)\xe1\x0d\x00\x00(\x4c\x8d\xbb.\x01\x00\x00)",
        re.DOTALL,
    )
    _P7_PATCHED_RE = re.compile(
        rb"\xc7\x83..\x00\x00\xf5\x84\x00\x00\x4c\x8d\xbb.\x01\x00\x00",
        re.DOTALL,
    )

    def get_libraries_dir(self):
        return os.path.join(
            self.app_path,
            "Contents/Frameworks",
            self.framework_name,
            "Versions",
            self.version_dir_name,
            "Libraries",
        )

    def _get_fw_backup_path(self, version):
        return os.path.join(self.get_backup_dir(version), f"{self.framework_binary_name}.original")

    def _get_launcher_backup_path(self, version):
        return os.path.join(self.get_backup_dir(version), f"{self.executable_name}.original")

    def is_already_patched(self, version=None):
        if version is None:
            version = self.get_current_version()

        exe_bin = self.get_executable_bin()
        fw_bin = self.get_framework_bin()
        lib_dir = self.get_libraries_dir()

        if not os.path.exists(exe_bin) or not os.path.exists(fw_bin):
            return False

        # 1. Check native C launcher is compiled and signed with LocalCodeSigner
        if not self.is_launcher_patched(exe_bin):
            return False
        try:
            with open(exe_bin, "rb") as f:
                if f.read(2) == b"#!":
                    return False
        except Exception:
            return False

        # 2. Check ANGLE dylibs
        for dylib in ("libEGL.dylib", "libGLESv2.dylib"):
            if not os.path.exists(os.path.join(lib_dir, dylib)):
                return False

        # 3. Check Electron Framework binary patches
        try:
            with open(fw_bin, "rb") as f:
                data = f.read()
            if not self._P1_PATCHED_RE.search(data):
                return False
            if not self._P5_PATCHED_RE.search(data):
                return False
            if not self._P6_PATCHED_RE.search(data):
                return False
            if not self._P7_PATCHED_RE.search(data):
                return False
        except Exception:
            return False

        # 4. Check code signature validity
        res = subprocess.run(["codesign", "-v", self.app_path], capture_output=True, text=True)
        if res.returncode != 0:
            return False

        return True

    def _backup_originals(self, version):
        fw_bin = self.get_framework_bin()
        fw_bak = self._get_fw_backup_path(version)
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()
        exe_bak = self._get_launcher_backup_path(version)

        os.makedirs(os.path.dirname(fw_bak), exist_ok=True)
        if not os.path.exists(fw_bak):
            print(f"[*] Backing up original Electron Framework to {fw_bak}...")
            safe_copy(fw_bin, fw_bak)
        else:
            print(f"[*] Existing Electron Framework backup found at {fw_bak}.")

        if not os.path.exists(exe_bak):
            src_exe = exe_real if os.path.exists(exe_real) else exe_bin
            if os.path.exists(src_exe):
                with open(src_exe, "rb") as f:
                    if f.read(2) != b"#!":
                        print(f"[*] Backing up original Figma executable to {exe_bak}...")
                        safe_copy(src_exe, exe_bak)

    def _install_angle_dylibs(self):
        lib_dir = self.get_libraries_dir()
        os.makedirs(lib_dir, exist_ok=True)
        ref_angle_lib = os.path.join(self.repo_root, "angle_dylibs")

        for dylib in ("libEGL.dylib", "libGLESv2.dylib"):
            src = os.path.join(ref_angle_lib, dylib)
            dst = os.path.join(lib_dir, dylib)
            if not os.path.exists(src):
                print(f"[!] Error: Reference dylib not found at {src}")
                return False
            print(f"[*] Installing {dylib} into {lib_dir}...")
            safe_copy(src, dst)
        return True

    def _patch_electron_framework(self, version):
        fw_bin = self.get_framework_bin()
        fw_bak = self._get_fw_backup_path(version)

        source_path = fw_bak if os.path.exists(fw_bak) else fw_bin
        print(f"[*] Reading Electron Framework from {source_path}...")
        with open(source_path, "rb") as f:
            data = bytearray(f.read())

        # Patch 1: GetAllowedGLImplementations (SwiftShader 0x700000009 -> OpenGL 0x200000009)
        m1 = self._P1_ORIG_RE.search(data)
        if m1:
            data[m1.start() + 6] = 0x02
            print(f"[+] Patch 1 (GetAllowedGLImplementations) applied at {hex(m1.start())}!")
        elif self._P1_PATCHED_RE.search(data):
            print("[*] Patch 1 (GetAllowedGLImplementations) already applied.")
        else:
            print("[!] Error: Patch 1 (GetAllowedGLImplementations) pattern not found in Electron Framework!")
            return False

        # Patch 5: IOSurfaceImageBackingFactory target 0x0de1 -> 0x84f5
        p5_matches = list(self._P5_ORIG_RE.finditer(data))
        if p5_matches:
            for m5 in p5_matches:
                pos = m5.start() + 2
                data[pos : pos + 4] = b"\xf5\x84\x00\x00"
                print(f"[+] Patch 5 (IOSurfaceImageBackingFactory target 0x84f5) applied at {hex(pos)}!")
        elif self._P5_PATCHED_RE.search(data):
            print("[*] Patch 5 (IOSurfaceImageBackingFactory target 0x84f5) already applied.")
        else:
            print("[!] Error: Patch 5 (IOSurfaceImageBackingFactory target 0x84f5) pattern not found!")
            return False

        # Patch 6: ScopedEGLSurfaceIOSurface::ValidateTarget
        m6 = self._P6_ORIG_RE.search(data)
        if m6:
            data[m6.start() : m6.start() + 4] = b"\xb0\x01\xc3\x90"
            print(f"[+] Patch 6 (ScopedEGLSurfaceIOSurface::ValidateTarget) applied at {hex(m6.start())}!")
        elif self._P6_PATCHED_RE.search(data):
            print("[*] Patch 6 (ScopedEGLSurfaceIOSurface::ValidateTarget) already applied.")
        else:
            print("[!] Error: Patch 6 (ScopedEGLSurfaceIOSurface::ValidateTarget) pattern not found in Electron Framework!")
            return False

        # Patch 7: IOSurfaceImageBacking gl_target_ = 0x84f5
        m7 = self._P7_ORIG_RE.search(data)
        if m7:
            pos = m7.start() + 6
            data[pos : pos + 4] = b"\xf5\x84\x00\x00"
            print(f"[+] Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5) applied at {hex(pos)}!")
        elif self._P7_PATCHED_RE.search(data):
            print("[*] Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5) already applied.")
        else:
            print("[!] Error: Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5) pattern not found!")
            return False

        tmp_fw = fw_bin + ".patched.tmp"
        print("[*] Writing patched Electron Framework atomically...")
        with open(tmp_fw, "wb") as f:
            f.write(data)
        os.chmod(tmp_fw, 0o755)
        os.replace(tmp_fw, fw_bin)
        return True

    def _codesign_figma(self):
        self.ensure_certificate()

        subprocess.run(["xattr", "-cr", self.app_path], capture_output=True)

        fw_ver_dir = os.path.join(
            self.app_path,
            "Contents/Frameworks",
            self.framework_name,
            "Versions",
            self.version_dir_name,
        )
        fw_dir = os.path.join(self.app_path, "Contents/Frameworks", self.framework_name)
        fw_bin = self.get_framework_bin()
        lib_dir = self.get_libraries_dir()

        def sign(target, deep=False, preserve_entitlements=True):
            cmd = ["codesign", "--force"]
            if deep:
                cmd.append("--deep")
            if preserve_entitlements:
                cmd.append("--preserve-metadata=entitlements")
            cmd.extend(["--sign", self.certificate_name, target])
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                print(f"[!] Warning: codesign failed for {target}: {res.stderr.strip()}")
                return False
            return True

        print(f"[*] Re-signing Figma Desktop components with {self.certificate_name}...")

        # 1. Libraries
        if os.path.exists(lib_dir):
            for f in sorted(os.listdir(lib_dir)):
                if f.endswith(".dylib"):
                    sign(os.path.join(lib_dir, f), preserve_entitlements=False)

        # 2. Electron Framework
        sign(fw_bin, preserve_entitlements=False)
        sign(fw_ver_dir, preserve_entitlements=False)
        sign(fw_dir, preserve_entitlements=False)

        # 3. Helper apps & other frameworks
        frameworks_dir = os.path.join(self.app_path, "Contents/Frameworks")
        for item in sorted(os.listdir(frameworks_dir)):
            item_path = os.path.join(frameworks_dir, item)
            if item.endswith(".app"):
                sign(item_path, deep=True, preserve_entitlements=True)
            elif item.endswith(".framework") and item != self.framework_name:
                sign(item_path, deep=True, preserve_entitlements=False)

        # 4. Sign main executable & app bundle (preserving entitlements from backup)
        exe_bin = self.get_executable_bin()
        exe_bak = self._get_launcher_backup_path(self.get_current_version())
        entitlements_tmp = None
        if os.path.exists(exe_bak):
            ent_res = subprocess.run(
                ["codesign", "-d", "--entitlements", ":-", exe_bak],
                capture_output=True,
            )
            if ent_res.returncode == 0 and ent_res.stdout.strip().startswith(b"<?xml"):
                entitlements_tmp = "/tmp/figma_entitlements.plist"
                with open(entitlements_tmp, "wb") as f:
                    f.write(ent_res.stdout)

        try:
            if entitlements_tmp:
                subprocess.run(
                    ["codesign", "--force", "--entitlements", entitlements_tmp, "--sign", self.certificate_name, exe_bin],
                    capture_output=True,
                )
                subprocess.run(
                    ["codesign", "--force", "--deep", "--entitlements", entitlements_tmp, "--sign", self.certificate_name, self.app_path],
                    capture_output=True,
                )
            else:
                sign(exe_bin, preserve_entitlements=True)
                sign(self.app_path, deep=True, preserve_entitlements=True)
        finally:
            if entitlements_tmp and os.path.exists(entitlements_tmp):
                os.remove(entitlements_tmp)

        v = subprocess.run(["codesign", "-v", self.app_path], capture_output=True, text=True)
        if v.returncode != 0:
            print(f"[!] Code signature verification failed: {v.stderr.strip()}")
            return False
        print("[+] Signature VALID! Figma Desktop is ready to run.")
        return True

    def apply_wrapper_patch(self, milestone=None):
        version = self.get_current_version()
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()

        if not self.check_write_permissions(version):
            return False

        print(f"[*] Applying Figma Desktop GPU patch (Chromium M{milestone or '?'})...")
        self._backup_originals(version)

        try:
            # 1. Install CGL-enabled ANGLE dylibs
            if not self._install_angle_dylibs():
                self.restore_wrapper()
                return False

            # 2. Patch Electron Framework
            if not self._patch_electron_framework(version):
                self.restore_wrapper()
                return False

            # 3. Compile native C launcher (preserves CFBundleExecutable & Keychain ACL identity)
            launcher_src = os.path.join(self.repo_root, "figma_main.c")
            if not os.path.exists(launcher_src):
                print(f"[!] Error: Native launcher source not found at {launcher_src}")
                self.restore_wrapper()
                return False

            print("[*] Compiling native C launcher for Figma Desktop...")
            tmp_exe = exe_bin + ".new"
            res = subprocess.run(["clang", "-O2", launcher_src, "-o", tmp_exe], capture_output=True, text=True)
            if res.returncode != 0:
                print(f"[!] Failed to compile figma_main.c: {res.stderr.strip()}")
                self.restore_wrapper()
                return False
            os.chmod(tmp_exe, 0o755)
            os.replace(tmp_exe, exe_bin)

            if os.path.exists(exe_real):
                os.remove(exe_real)

            # 4. Re-sign bundle
            if not self._codesign_figma():
                self.restore_wrapper()
                return False

            self.prune_old_backups(version, keep=2)
            print("[+] Figma Desktop GPU patch applied successfully!")
            return True
        except Exception as e:
            print(f"[!] Failed to apply Figma Desktop patch: {e}")
            self.restore_wrapper()
            return False

    def restore_wrapper(self):
        version = self.get_current_version()
        exe_bin = self.get_executable_bin()
        exe_real = self.get_executable_real()
        exe_bak = self._get_launcher_backup_path(version)
        fw_bin = self.get_framework_bin()
        fw_bak = self._get_fw_backup_path(version)
        lib_dir = self.get_libraries_dir()

        restored_any = False

        if os.path.exists(exe_bak):
            print(f"[*] Restoring original Figma executable from {exe_bak}...")
            safe_copy(exe_bak, exe_bin)
            os.chmod(exe_bin, 0o755)
            if os.path.exists(exe_real):
                os.remove(exe_real)
            restored_any = True
        elif os.path.exists(exe_real):
            print(f"[*] Restoring original Figma executable from {os.path.basename(exe_real)}...")
            if os.path.exists(exe_bin):
                os.remove(exe_bin)
            shutil.move(exe_real, exe_bin)
            os.chmod(exe_bin, 0o755)
            restored_any = True

        if os.path.exists(fw_bak):
            print(f"[*] Restoring original Electron Framework from {fw_bak}...")
            safe_copy(fw_bak, fw_bin)
            os.chmod(fw_bin, 0o755)
            restored_any = True

        for dylib in ("libEGL.dylib", "libGLESv2.dylib"):
            dylib_path = os.path.join(lib_dir, dylib)
            if os.path.exists(dylib_path):
                print(f"[*] Removing injected {dylib}...")
                os.remove(dylib_path)
                restored_any = True

        if not restored_any:
            print(f"[-] No backup found. {self.name} appears to be already unpatched.")
            return True

        v = subprocess.run(["codesign", "-v", self.app_path], capture_output=True, text=True)
        if v.returncode == 0:
            print(f"[+] {self.name} restored and original code signature verified!")
        else:
            print(f"[*] Re-signing restored {self.name} bundle with {self.certificate_name}...")
            if not self._codesign_figma():
                print(f"[!] Warning: {self.name} restored, but signature verification failed.")
                return False
        return True

    def probe_gpu_status(self):
        """Launches Figma briefly with logging to verify GL/ANGLE initialization."""
        exe_bin = self.get_executable_bin()
        if not os.path.exists(exe_bin):
            return "ERROR", "Figma executable not found."

        try:
            proc = subprocess.Popen(
                [exe_bin, "--enable-logging=stderr", "--vmodule=*gl*=1"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                _, stderr = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    _, stderr = proc.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    _, stderr = proc.communicate()

            if "not found in allowed implementations" in stderr or "Exiting GPU process" in stderr:
                return "FAILED", "GPU process failed to initialize OpenGL/ANGLE."
            return "OK", "Figma launched without GPU initialization errors (verify WebGL 1 & 2 via Developer Tools)."
        except Exception as e:
            return "ERROR", f"Probe failed: {e}"
