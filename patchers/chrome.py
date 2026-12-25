#!/usr/bin/env python3
"""
Google Chrome Patcher subclass for legacy Mac GPUs.
"""
import os
import re
import subprocess
from .chromium import ChromiumPatcher


class ChromePatcher(ChromiumPatcher):
    name = "Google Chrome"
    slug = "chrome"
    possible_app_paths = [
        "/Applications/Google Chrome.app",
        os.path.expanduser("~/Applications/Google Chrome.app"),
    ]
    bundle_id = "com.google.Chrome"
    app_bundle_name = "Google Chrome.app"
    framework_name = "Google Chrome Framework.framework"
    framework_binary_name = "Google Chrome Framework"
    launcher_name = "Google Chrome"
    launcher_src = "chrome_main.c"
    backup_base_dir = "~/.chrome_macpro_backups"

    # --- Chrome only: use the patch set and launcher flags that worked in
    # Browser-GPU-Terminal v14 on Chrome 159.0.8154.113 (apply 5; skip 6 and 8). ---

    def get_patches(self, version):
        def patch_p5_factory_target(data: bytearray):
            p5_re = re.compile(rb"\x45\x8b\x47\x38\x4c\x89\x6c\x24\x18\x89\x44\x24\x10\x0f\xb6\x45(.)\x89\x44\x24\x08\xc7\x04\x24\x01\x00\x00\x00", re.DOTALL)
            m = p5_re.search(data)
            if m:
                reg = m.group(1)
                rep = bytes.fromhex("41 b8 f5 84 00 00 4c 89 6c 24 18 89 44 24 10 89 04 24 0f b6 45") + reg + bytes.fromhex("89 44 24 08 66 90")
                data[m.start():m.end()] = rep
                print(f"[+] Patch 5 (IOSurface Factory Target 0x84f5) applied successfully at {hex(m.start())}!")
                return True
            if data.find(bytes.fromhex("41 b8 f5 84 00 00 4c 89 6c 24 18 89 44 24 10 89 04 24")) != -1:
                print("[*] Patch 5 (IOSurface Factory Target 0x84f5) is already applied.")
                return True
            # Pre-153 static pattern
            p5_pre153_orig = bytes.fromhex("48 8d b5 78 ff ff ff 48 89 df 48 89 44 24 08 89 44 24 10")
            p5_pre153_pat = bytes.fromhex("48 8d b5 78 ff ff ff 48 89 df 48 89 44 24 08 41 b8 f5 84 00 00")
            idx = data.find(p5_pre153_orig)
            if idx != -1:
                data[idx:idx+len(p5_pre153_pat)] = p5_pre153_pat
                print(f"[+] Patch 5 (IOSurface Factory Target 0x84f5) applied successfully at {hex(idx)}!")
                return True
            if data.find(p5_pre153_pat) != -1:
                print("[*] Patch 5 (IOSurface Factory Target 0x84f5) is already applied.")
                return True
            print("[!] Warning: Patch 5 (IOSurface Factory Target 0x84f5) pattern not found!")
            return False

        chosen = []
        for name, func in super().get_patches(version):
            if name.startswith(("Patch 6", "Patch 8")):
                continue
            if name.startswith("Patch 5"):
                func = patch_p5_factory_target
            chosen.append((name, func))
        return chosen

    def _signed_locally(self, path):
        res = subprocess.run(["codesign", "-dvvv", path], capture_output=True, text=True)
        return f"Authority={self.certificate_name}" in res.stderr + res.stdout

    def is_launcher_patched(self, launcher_path=None):
        launcher_path = launcher_path or self.get_launcher_dst()
        try:
            with open(launcher_path, "rb") as f:
                content = f.read()
        except OSError:
            return False
        if b"--disable-partial-raster" not in content or b"ScreenCaptureKitMacScreen" in content:
            return False
        return self._signed_locally(launcher_path)

    def is_already_patched(self, version):
        fw_bin = self.get_framework_bin(version)
        helper = self.get_gpu_helper_app(version)
        lib_egl = os.path.join(self.get_ver_dir(version), "Libraries/libEGL.dylib")
        if not all(os.path.exists(x) for x in (fw_bin, helper, lib_egl)):
            return False
        if not self.is_launcher_patched() or not self._signed_locally(helper):
            return False
        with open(fw_bin, "rb") as f:
            data = f.read()
        return bool(
            (b"\x84\xc0\x90\x90\x80\x7d\xb8\x00\x74\xcd" in data)
            and re.search(rb"\x84\xc0\xe9.{4}\x90\x48\xb8\x09\x00\x00\x00\x03\x00", data, re.DOTALL)
            and re.search(rb"\xc7\x83..\x00\x00\xf5\x84\x00\x00\x8a\x45.\x88\x83", data, re.DOTALL)
        )
