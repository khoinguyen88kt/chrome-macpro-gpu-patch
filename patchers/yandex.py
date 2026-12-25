#!/usr/bin/env python3
"""
Yandex Browser Patcher for legacy Mac GPUs.

Yandex Browser is a Chromium fork whose ANGLE (including the macOS CGL/OpenGL
backend) is linked statically into `Yandex Framework`. Starting with Chromium
M152 the GL backends were removed from `GetAllowedGLImplementations()`, so
`--use-angle=gl` is rejected and the browser falls back to software rendering.

Unlike Chrome, there are no `Libraries/libEGL.dylib` / `libGLESv2.dylib` to
replace, so the whitelist check has to be patched directly in the framework
binary. The OpenGL/CGL backend itself is still compiled into Yandex's ANGLE
(IOSurfaceSurfaceCGL, CGLTexImageIOSurface2D, ANGLESwapCGLLayer are present).
"""
import os
import re
import struct
import plistlib
from .base import BaseBrowserPatcher


class YandexPatcher(BaseBrowserPatcher):
    name = "Yandex Browser"
    slug = "yandex"
    possible_app_paths = [
        "/Applications/Yandex.app",
        os.path.expanduser("~/Applications/Yandex.app"),
    ]
    bundle_id = "ru.yandex.desktop.yandex-browser"
    app_bundle_name = "Yandex.app"
    framework_name = "Yandex Framework.framework"
    framework_binary_name = "Yandex Framework"
    launcher_name = "Yandex"
    launcher_src = "yandex_main.c"
    backup_base_dir = "~/.yandex_macpro_backups"

    # Applied/patched markers
    P1_APPLIED = re.compile(
        rb"\x48\x8d\xbd\x38\xff\xff\xff\x48\x8d\x75\xc0\xe8....\x84\xc0\x90{6}",
        re.DOTALL,
    )
    P2_APPLIED = re.compile(
        rb"\x84\xc0(?:\xeb.|\xe9....\x90)\x48\xb8\x09\x00\x00\x00\x03\x00",
        re.DOTALL,
    )

    def get_chromium_milestone(self):
        """The framework version dir is the Yandex version (e.g. 26.11.3.958),
        while the Chromium version lives in Info.plist."""
        info_plist = os.path.join(self.app_path, "Contents/Info.plist")
        try:
            with open(info_plist, "rb") as f:
                plist = plistlib.load(f)
            version = plist.get("CFBundleChromiumShortVersionString") or \
                      plist.get("CFBundleChromiumVersion")
            if version:
                return int(str(version).split(".")[0])
        except Exception:
            pass
        return None

    def report_milestone_context(self, version):
        milestone = self.get_chromium_milestone()
        if milestone is None:
            print("[*] Could not determine the bundled Chromium milestone.")
            return None
        print(f"[*] Detected Chromium milestone: M{milestone}")
        if milestone >= 152:
            print("    Yandex uses a statically linked ANGLE; the GL whitelist is "
                  "patched directly in the framework binary.")
        return milestone

    def is_already_patched(self, version=None):
        if not version:
            version = self.get_current_version()
        if not version:
            return False
        fw_bin = self.get_framework_bin(version)
        launcher_dst = self.get_launcher_dst()

        if not os.path.exists(fw_bin) or not os.path.exists(launcher_dst):
            return False
        if not self.is_launcher_patched(launcher_dst):
            return False
        try:
            with open(fw_bin, "rb") as f:
                data = f.read()
            if not self.P1_APPLIED.search(data):
                return False
            if not self.P2_APPLIED.search(data):
                return False
        except Exception:
            return False
        return True

    def pre_patch_hook(self, version):
        # Yandex statically links ANGLE. Do NOT inject the reference
        # libEGL.dylib / libGLESv2.dylib used by the Chrome patcher.
        print("[*] Yandex Framework links ANGLE statically; skipping dylib injection.")

    def get_patches(self, version):
        def patch_p1_allowed_gl(data: bytearray):
            p1_applied = self.P1_APPLIED
            if p1_applied.search(data):
                print("[*] Patch 1 (GetAllowedGLImplementation) is already applied.")
                return True

            # ms:: 48 8d bd 38 ff ff ff   lea rdi,[rbp-0xc8]  (optional out)
            #      48 8d 75 c0            lea rsi,[rbp-0x40]  (allowed impls)
            #      e8 ....                call IsAllowed(...)
            #      84 c0                  test al,al
            #      0f 84 ....             je  <reject>
            p1_orig = re.compile(
                rb"\x48\x8d\xbd\x38\xff\xff\xff\x48\x8d\x75\xc0\xe8....\x84\xc0"
                rb"(\x0f\x84....)",
                re.DOTALL,
            )
            m = p1_orig.search(data)
            if m:
                pos = m.start(1)
                data[pos:pos + 6] = b"\x90" * 6
                print(f"[+] Patch 1 (GetAllowedGLImplementation) applied successfully at {hex(pos)}!")
                return True

            print("[!] Warning: Patch 1 (GetAllowedGLImplementation) pattern not found!")
            return False

        def patch_p2_display_init(data: bytearray):
            if self.P2_APPLIED.search(data):
                print("[*] Patch 2 (GetDisplayInitializationParams) is already applied.")
                return True

            # 84 c0 (75 XX | 0f 85 XXXXXXXX) 48 b8 09 00 00 00 03 00 ...
            p2_orig = re.compile(
                rb"\x84\xc0(\x75.|\x0f\x85....)\x48\xb8\x09\x00\x00\x00\x03\x00",
                re.DOTALL,
            )
            m = p2_orig.search(data)
            if m:
                jump = m.group(1)
                pos = m.start(1)
                if len(jump) == 2:
                    data[pos:pos + 2] = b"\xeb" + jump[1:2]
                else:
                    disp = struct.unpack("<i", jump[2:6])[0]
                    data[pos:pos + 6] = b"\xe9" + struct.pack("<i", disp + 1) + b"\x90"
                print(f"[+] Patch 2 (GetDisplayInitializationParams) applied successfully at {hex(pos)}!")
                return True

            print("[!] Warning: Patch 2 (GetDisplayInitializationParams) pattern not found!")
            return False

        def patch_p3_iosurface_target(data: bytearray):
            # SharedImageFactory ctor:
            #   texture_target_for_io_surfaces_(GL_TEXTURE_2D)
            # The value is forwarded to IOSurfaceImageBackingFactory and then to
            # IOSurfaceImageBacking. ANGLE's CGL backend always binds IOSurfaces
            # as GL_TEXTURE_RECTANGLE, so 2D makes ScopedEGLSurfaceIOSurface
            # reject the surface ("eglBindTexImage requires 2D, got: 3553").
            p3_applied = re.compile(
                rb"\xc7[\x80-\x87]\x50\x01\x00\x00\xf5\x84\x00\x00"
            )
            if p3_applied.search(data):
                print("[*] Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) is already applied.")
                return True

            p3_orig = re.compile(
                rb"(\xc7[\x80-\x87]\x50\x01\x00\x00)\xe1\x0d\x00\x00"
            )
            m = p3_orig.search(data)
            if m:
                pos = m.start() + len(m.group(1))
                data[pos:pos + 4] = b"\xf5\x84\x00\x00"
                print(f"[+] Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) applied successfully at {hex(pos)}!")
                return True

            print("[!] Warning: Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) pattern not found!")
            return False

        return [
            ("Patch 1 (GetAllowedGLImplementation)", patch_p1_allowed_gl),
            ("Patch 2 (GetDisplayInitializationParams)", patch_p2_display_init),
            ("Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE)", patch_p3_iosurface_target),
        ]
