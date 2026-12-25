#!/usr/bin/env python3
"""
Microsoft Edge Patcher subclass for legacy Mac GPUs.
Inherits ChromiumPatcher for P2/P5/P6/P8, ANGLE dylib injection,
native C launcher, and LocalCodeSigner re-signing, while adding
Edge 159+ (x86_64) pattern variants for P1, P3, P4, and P7.
"""
import os
import plistlib
import re
import subprocess
from .chromium import ChromiumPatcher


class EdgePatcher(ChromiumPatcher):
    name = "Microsoft Edge"
    slug = "edge"
    possible_app_paths = [
        "/Applications/Microsoft Edge.app",
        os.path.expanduser("~/Applications/Microsoft Edge.app"),
    ]
    bundle_id = "com.microsoft.edgemac"
    app_bundle_name = "Microsoft Edge.app"
    framework_name = "Microsoft Edge Framework.framework"
    framework_binary_name = "Microsoft Edge Framework"
    launcher_name = "Microsoft Edge"
    launcher_src = "launcher_main.c"
    backup_base_dir = "~/.edge_macpro_backups"

    def is_already_patched(self, version):
        ver_dir = self.get_ver_dir(version)
        fw_bin = self.get_framework_bin(version)
        lib_egl = os.path.join(ver_dir, "Libraries/libEGL.dylib")
        launcher_dst = self.get_launcher_dst()
        gpu_helper = self.get_gpu_helper_app(version)

        if not os.path.exists(fw_bin) or not os.path.exists(lib_egl) or not os.path.exists(launcher_dst) or not os.path.exists(gpu_helper):
            return False

        if not self.is_launcher_patched(launcher_dst):
            return False

        res = subprocess.run(["codesign", "-dvvv", gpu_helper], capture_output=True, text=True)
        if f"Authority={self.certificate_name}" not in res.stderr and f"Authority={self.certificate_name}" not in res.stdout:
            return False

        p1_applied = re.compile(rb"\x84\xc0\x90\x90\x80\x7d\xb8\x00\x74.[\x48\x4c]\x8b[\x45\x75]\xb0")
        p2_applied = re.compile(rb"\x84\xc0\xe9.{4}\x90\x48\xb8\x09\x00\x00\x00\x03\x00", re.DOTALL)
        p7_applied = re.compile(rb"\xc7\x83..\x00\x00\xf5\x84\x00\x00\x8a\x45.\x88\x83..\x00\x00", re.DOTALL)
        p8_applied = re.compile(rb"\x31\xc0\xc3(?:\xe5|\x90)(?:\x41[\x50-\x57]|[\x50-\x57]){0,4}\x83\x3f\x01\x75.(?:.|\n){1,6}\x48\x83[\x78-\x7f]\x08\xfd", re.DOTALL)
        try:
            with open(fw_bin, "rb") as f:
                data = f.read()
                if not p1_applied.search(data):
                    return False
                if not p2_applied.search(data) and not re.search(rb"\x84\xc0\xe9.{4}\x90\x83\x7d.\x00\x0f\x85", data, re.DOTALL):
                    return False
                if not p7_applied.search(data):
                    return False
                if not p8_applied.search(data):
                    return False
        except Exception:
            return False

        return True

    def pre_patch_hook(self, version):
        super().pre_patch_hook(version)
        # Edge embeds CSFlags = "runtime,restrict,library-validation,kill" in Info.plist
        # for the main bundle and helper apps. codesign re-applies those flags even after
        # --remove-signature, causing dyld to reject LocalCodeSigner-signed frameworks/dylibs.
        stripped = 0
        for dirpath, _, filenames in os.walk(self.app_path):
            if "Info.plist" not in filenames:
                continue
            plist_path = os.path.join(dirpath, "Info.plist")
            try:
                with open(plist_path, "rb") as f:
                    pl = plistlib.load(f)
                if "CSFlags" in pl:
                    del pl["CSFlags"]
                    with open(plist_path, "wb") as f:
                        plistlib.dump(pl, f)
                    stripped += 1
            except Exception as e:
                print(f"[!] Warning: Could not update {plist_path}: {e}")
        if stripped:
            print(f"[*] Stripped CSFlags (library-validation) from {stripped} Edge Info.plist file(s).")

    def get_patches(self, version):
        base_patches = dict(super().get_patches(version))

        def patch_p1_edge(data: bytearray):
            # Edge 159+ uses r14 instead of rax (4c 8b 75 b0) and disp 0xc3 instead of 0xcd
            p1_re = re.compile(rb"\x84\xc0(\x74.)\x80\x7d\xb8\x00\x74.[\x48\x4c]\x8b[\x45\x75]\xb0")
            m = p1_re.search(data)
            if m:
                data[m.start() + 2 : m.start() + 4] = b"\x90\x90"
                print(f"[+] Patch 1 (GetAllowedGLImplementation - Edge) applied successfully at {hex(m.start())}!")
                return True
            p1_applied_re = re.compile(rb"\x84\xc0\x90\x90\x80\x7d\xb8\x00\x74.[\x48\x4c]\x8b[\x45\x75]\xb0")
            if p1_applied_re.search(data):
                print("[*] Patch 1 (GetAllowedGLImplementation - Edge) is already applied.")
                return True
            return base_patches["Patch 1 (GetAllowedGLImplementation)"](data)

        def patch_p3_edge(data: bytearray):
            # Edge 159+ InitializeGpuModes():
            #   testb %r15b, %r15b; je ...; leaq -0x38(%rbp), %rsi; movl $0x3, (%rsi); movq %r14, %rdi
            p3_re = re.compile(
                rb"\x45\x84\xff(\x74.)\x48\x8d\x75(.)\xc7\x06\x03\x00\x00\x00\x4c\x89\xf7",
                re.DOTALL,
            )
            m = p3_re.search(data)
            if m:
                jmp_pos = m.start() + 3
                data[jmp_pos : jmp_pos + 2] = b"\x90\x90"
                # Force GpuMode::HARDWARE_GL (0x01) instead of 0x03
                val_pos = m.start() + 3 + 2 + 4 + 2
                data[val_pos] = 0x01
                print(f"[+] Patch 3 (GpuMode fallback to HARDWARE_GL - Edge) applied successfully at {hex(jmp_pos)}!")
                return True
            p3_applied_re = re.compile(
                rb"\x45\x84\xff\x90\x90\x48\x8d\x75.\xc7\x06\x01\x00\x00\x00\x4c\x89\xf7",
                re.DOTALL,
            )
            if p3_applied_re.search(data):
                print("[*] Patch 3 (GpuMode fallback to HARDWARE_GL - Edge) is already applied.")
                return True
            return base_patches["Patch 3 (GpuMode fallback to HARDWARE_GL)"](data)

        def patch_p4_edge(data: bytearray):
            # Edge 159+ does not inline IsSandboxed() into GpuMain; patching the standalone
            # helper globally causes child helper processes (Aperitif/Network/GPU) to trip
            # a CHECK (SIGTRAP) on startup. Not required for Edge GPU acceleration.
            print("[*] Patch 4 (Seatbelt IsSandboxed) skipped on Edge (not needed; avoids helper SIGTRAP).")
            return True

        def patch_p7_edge(data: bytearray):
            # Edge 159+ IOSurfaceImageBacking ctor (37 bytes exact):
            #   movl disp(%rbp), %eax; movl %eax, off1(%rbx);
            #   movl disp2(%rbp), %eax; movb %al, off2(%rbx);
            #   movl $0x0, off3(%rbx); movw $0x0, off4(%rbx)
            p7_re = re.compile(
                rb"\x8b\x45(.)\x89\x83(..\x00\x00)\x8b\x45(.)\x88\x83(..\x00\x00)"
                rb"\xc7\x83(..\x00\x00)\x00\x00\x00\x00\x66\xc7\x83(..\x00\x00)\x00\x00",
                re.DOTALL,
            )
            m = p7_re.search(data)
            if m:
                off1, reg2, off2, off3, off4 = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6)
                rep = (
                    b"\xc7\x83" + off1 + b"\xf5\x84\x00\x00"      # 10: movl $0x84f5, off1(%rbx)
                    + b"\x8a\x45" + reg2 + b"\x88\x83" + off2     #  9: movb reg2(%rbp), %al; movb %al, off2(%rbx)
                    + b"\x31\xc0\x89\x83" + off3                  #  8: xorl %eax, %eax; movl %eax, off3(%rbx)
                    + b"\x66\x89\x83" + off4                      #  7: movw %ax, off4(%rbx)
                    + b"\x0f\x1f\x00"                             #  3: nopl (%rax)
                )
                assert len(rep) == m.end() - m.start()
                data[m.start() : m.end()] = rep
                print(f"[+] Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5 - Edge) applied successfully at {hex(m.start())}!")
                return True
            p7_applied_re = re.compile(
                rb"\xc7\x83..\x00\x00\xf5\x84\x00\x00\x8a\x45.\x88\x83..\x00\x00"
                rb"\x31\xc0\x89\x83..\x00\x00\x66\x89\x83..\x00\x00\x0f\x1f\x00",
                re.DOTALL,
            )
            if p7_applied_re.search(data):
                print("[*] Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5 - Edge) is already applied.")
                return True
            return base_patches["Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5)"](data)

        return [
            ("Patch 1 (GetAllowedGLImplementation)", patch_p1_edge),
            ("Patch 2 (GetDisplayInitializationParams)", base_patches["Patch 2 (GetDisplayInitializationParams)"]),
            ("Patch 3 (GpuMode fallback to HARDWARE_GL)", patch_p3_edge),
            ("Patch 4 (Seatbelt IsSandboxed)", patch_p4_edge),
            ("Patch 5 (IOSurfaceImageBackingFactory target 0x84f5)", base_patches["Patch 5 (IOSurfaceImageBackingFactory target 0x84f5)"]),
            ("Patch 6 (ScopedEGLSurfaceIOSurface::ValidateTarget)", base_patches["Patch 6 (ScopedEGLSurfaceIOSurface::ValidateTarget)"]),
            ("Patch 7 (IOSurfaceImageBacking gl_target_ = 0x84f5)", patch_p7_edge),
            ("Patch 8 (CreateDesktopCaptureDeviceMac fallback to CPU capturer)", base_patches["Patch 8 (CreateDesktopCaptureDeviceMac fallback to CPU capturer)"]),
        ]
