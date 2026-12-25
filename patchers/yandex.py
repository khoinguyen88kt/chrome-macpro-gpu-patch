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
    # M154: SharedImageFactory ctor stored texture_target_for_io_surfaces_
    P3_APPLIED_M154 = re.compile(
        rb"\xc7[\x80-\x87]\x50\x01\x00\x00\xf5\x84\x00\x00"
    )
    # M156+: SharedImageFactory passes GL_TEXTURE_2D directly to
    # IOSurfaceImageBackingFactory (mov r9d, 0xde1 right before the call).
    P3_APPLIED_M156 = re.compile(
        rb"\x8b\x73.\x48\x89\xc7\x44\x89.\x4c\x89.\x4d\x89."
        rb"\x41\xb9\xf5\x84\x00\x00\xe8"
    )
    # M156+: InitializeGpuModes() skips HARDWARE_GL on macOS
    # (supports_gpu_mode_hardware_gl_ == false). With SkiaGraphite disabled
    # this leaves only DISPLAY_COMPOSITOR/SOFTWARE_GL, and the GPU process is
    # launched with --use-gl=disabled. This marker matches the patched check
    # (the JNE after cmpb $1, supports_gpu_mode_hardware_gl_ is NOPed).
    P4_APPLIED = re.compile(
        rb"\x80\xbb....\x01\x90{6}"
        rb"\xc7\x45.\x01\x00\x00\x00\x4d\x85\xf6\x74\x33",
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

    def get_executable_real(self):
        """Path to the framework binary.

        Used by patch.py's --auto opt-in scan and by
        install_auto_patch_service.sh to add Yandex to the LaunchAgent
        WatchPaths. Returns the framework binary so that a Yandex update
        (new Versions/<ver> directory) makes the auto-patcher consider
        Yandex even when the current version is not patched yet.
        """
        version = self.get_current_version()
        if not version:
            return ""
        return self.get_framework_bin(version)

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
            if not (self.P3_APPLIED_M154.search(data) or
                    self.P3_APPLIED_M156.search(data)):
                return False
            milestone = self.get_chromium_milestone()
            if milestone is not None and milestone >= 156:
                if not self.P4_APPLIED.search(data):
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
            # SharedImageFactory passes GL_TEXTURE_2D (0xde1) to
            # IOSurfaceImageBackingFactory, which forwards it to
            # IOSurfaceImageBacking. ANGLE's CGL backend always binds
            # IOSurfaces as GL_TEXTURE_RECTANGLE, so 2D makes
            # ScopedEGLSurfaceIOSurface reject the surface
            # ("eglBindTexImage requires 2D, got: 3553").
            #
            # M154: SharedImageFactory stored texture_target_for_io_surfaces_
            #       (mov dword [reg+0x150], 0xde1)
            # M156+: the field was removed and GL_TEXTURE_2D is passed as the
            #       6th argument directly:
            #       mov r9d, 0xde1; call IOSurfaceImageBackingFactory ctor
            if self.P3_APPLIED_M154.search(data) or self.P3_APPLIED_M156.search(data):
                print("[*] Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) is already applied.")
                return True

            p3_m154_orig = re.compile(
                rb"(\xc7[\x80-\x87]\x50\x01\x00\x00)\xe1\x0d\x00\x00"
            )
            m = p3_m154_orig.search(data)
            if m:
                pos = m.start() + len(m.group(1))
                data[pos:pos + 4] = b"\xf5\x84\x00\x00"
                print(f"[+] Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) applied successfully at {hex(pos)}!")
                return True

            p3_m156_orig = re.compile(
                rb"(\x8b\x73.\x48\x89\xc7\x44\x89.\x4c\x89.\x4d\x89."
                rb"\x41\xb9)\xe1\x0d\x00\x00(\xe8)"
            )
            m = p3_m156_orig.search(data)
            if m:
                pos = m.start() + len(m.group(1))
                data[pos:pos + 4] = b"\xf5\x84\x00\x00"
                print(f"[+] Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) applied successfully at {hex(pos)}!")
                return True

            print("[!] Warning: Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE) pattern not found!")
            return False

        def patch_p4_gpumode_hardware_gl(data: bytearray):
            # Chromium M156+ sets supports_gpu_mode_hardware_gl_ = false on
            # macOS. When SkiaGraphite is disabled (as the launcher does to
            # avoid Graphite/Metal on legacy GPUs), InitializeGpuModes() no
            # longer adds HARDWARE_GL to the fallback list. The browser then
            # starts the GPU process for DISPLAY_COMPOSITOR with
            # --use-gl=disabled and WebGL is unavailable.
            #
            # InitializeGpuModes():
            #   cmpb $1, supports_gpu_mode_hardware_gl_(%rbx)
            #   jne  skip_hardware_gl
            #   movl $HARDWARE_GL(1), fallback_mode(%rbp)
            #   testq %r14,%r14; je ...; movq ...
            # NOP the JNE so HARDWARE_GL is always pushed before Graphite.
            if self.P4_APPLIED.search(data):
                print("[*] Patch 4 (GpuMode fallback to HARDWARE_GL) is already applied.")
                return True

            p4_orig = re.compile(
                rb"\x80\xbb....\x01(\x0f\x85....)"
                rb"\xc7\x45.\x01\x00\x00\x00\x4d\x85\xf6\x74\x33",
                re.DOTALL,
            )
            m = p4_orig.search(data)
            if m:
                pos = m.start(1)
                data[pos:pos + 6] = b"\x90" * 6
                print(f"[+] Patch 4 (GpuMode fallback to HARDWARE_GL) applied successfully at {hex(pos)}!")
                return True

            print("[!] Warning: Patch 4 (GpuMode fallback to HARDWARE_GL) pattern not found!")
            return False

        patches = [
            ("Patch 1 (GetAllowedGLImplementation)", patch_p1_allowed_gl),
            ("Patch 2 (GetDisplayInitializationParams)", patch_p2_display_init),
            ("Patch 3 (SharedImage IOSurface target = GL_TEXTURE_RECTANGLE)", patch_p3_iosurface_target),
        ]
        milestone = self.get_chromium_milestone()
        if milestone is not None and milestone >= 156:
            patches.append(
                ("Patch 4 (GpuMode fallback to HARDWARE_GL)", patch_p4_gpumode_hardware_gl)
            )
        return patches
