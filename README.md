# Chromium Browsers Hardware Acceleration Patch for Legacy Mac GPUs
### Supports Google Chrome, Microsoft Edge, Brave, Opera, Vivaldi, Helium, Thorium, CocCoc & Yandex (opt-in) on macOS Sequoia & Sonoma via OCLP
### Optimized for Mac Pro 6,1 (Dual AMD FirePro D700 / D500 / D300) & Legacy Metal 1 GPUs

[![Platform](https://img.shields.io/badge/Platform-macOS%20Sequoia%20%7C%20Sonoma%20(OCLP)-blue.svg)](#)
[![Browsers](https://img.shields.io/badge/Browsers-Chrome%20%7C%20Edge%20%7C%20Brave%20%7C%20Opera%20%7C%20Vivaldi%20%7C%20Helium%20%7C%20Thorium%20%7C%20CocCoc%20%7C%20Yandex-orange.svg)](#)
[![Hardware](https://img.shields.io/badge/Hardware-Mac%20Pro%206%2C1%20%7C%20Legacy%20Macs-lightgrey.svg)](#)
[![Release](https://img.shields.io/badge/Release-v1.7.2-brightgreen.svg)](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/releases)
[![License](https://img.shields.io/badge/License-MIT-purple.svg)](LICENSE)

---

🌐 **Languages / Ngôn ngữ:** **English** | [Tiếng Việt](README.vi.md)

---

## 📖 Overview

> [!NOTE]
> **Tested on OpenCore Legacy Patcher (OCLP 3.0.0+) `AMD Legacy GCN` root patches:** While newer OCLP post-install root patches may briefly enable GPU acceleration on stock Chromium, it remains **unstable** and drops/loses acceleration after running for a short time. This patcher is still required for stable, persistent GPU hardware acceleration on legacy Metal 1 Macs.

Across **Chromium 129–152**, Google progressively moved macOS onto Metal and ultimately removed the ANGLE OpenGL backend entirely:

* **M129** — ANGLE/Metal became the default backend on all Macs (`kDefaultANGLEMetal` enabled unconditionally).
* **M141** — the `chrome://flags#use-angle` entry was removed on macOS ([CL 6965659](https://chromium-review.googlesource.com/c/chromium/src/+/6965659)), so the backend could no longer be pinned from the browser UI.
* **M152** — the ANGLE CGL/GL backend was removed from `GetAllowedGLImplementations()` in `ui/gl/init/gl_factory_mac.cc` ([CL 7898546](https://chromium-review.googlesource.com/c/chromium/src/+/7898546), [crbug 519633318](https://issues.chromium.org/issues/519633318)). From M152 onward `--use-angle=gl` is *rejected* rather than ignored — `ui/gl/init/gl_factory.cc` logs `Requested GL implementation ... not found in allowed implementations` and returns `kGLImplementationNone`, so GPU initialisation fails outright. This is precisely why patching `GetAllowedGLImplementations` is required on current builds rather than passing the flag alone.

Note that on **Chromium 130–151 the `--use-angle=gl` flag still works on macOS unpatched**, which is useful when deciding whether a given browser build needs the full patch. For legacy Mac hardware running modern macOS through **OpenCore Legacy Patcher (OCLP)** — notably the **Mac Pro 6,1 (Late 2013 "Trash Can")** equipped with **Dual AMD FirePro D700 / D500 / D300 (GCN 1.0 architecture)** — these GPUs lack support for modern Metal features (Metal 2.4/3, ray-tracing, modern shader tile memory). Consequently:

1. **OpenGL is completely disabled**: Chrome falls back to Software Rendering, causing severe lag, UI stutter, and massive CPU usage. Moving the mouse over UI elements or navigating to YouTube crashes the GPU process immediately.
2. **Checkerboard / Black Grid Tiles**: Toolbars, bookmarks, tabs, and web pages are corrupted with repeating black rectangular grid artifacts due to Zero-Copy texture coordinate mismatches.
3. **YouTube Video Green Screen**: Software-decoded video frames fail to map properly onto multi-plane YUV IOSurfaces, turning the video player into a solid green box or stuck thumbnail.
4. **Ambient Mode Ghost Thumbnail Leak**: YouTube's Ambient Mode (cinematics canvas) leaks cached recommendation thumbnails behind and beneath the video player due to dirty OpenGL texture recycling.
5. **Search Bar Background Flicker**: Hovering over video thumbnails on YouTube triggers inline thumbnail playback; partial tile rasterization updates cause gamma/sRGB state bleeding that makes the search bar background flicker continuously.

This repository provides an **automated, clean, and 100% stable solution** that restores full GPU hardware acceleration (**Compositing, Rasterization, OpenGL, WebGL, WebGPU**) on Google Chrome without visual artifacts or crashes.

---

## 🛠️ Prerequisites & Dependencies

Before running the patcher, ensure your system has the following:

1. **Xcode Command Line Tools** (provides the `clang` compiler and macOS SDK headers):
   ```bash
   xcode-select --install
   ```
2. **Python 3**:
   * Built-in on macOS or installed via Homebrew (`brew install python3`).
   * Only utilizes Python standard libraries (`os`, `sys`, `shutil`, `subprocess`, `glob`). **No external `pip` packages required**.
3. **macOS System Security Utilities**:
   * `/usr/bin/codesign`, `/usr/bin/security`, and `/usr/bin/openssl` (standard on all macOS installations).
4. **Local Self-Signed Certificate (`LocalCodeSigner`)**:
   * An automated setup script is included in this repository.

---

## 🚀 Quick Start Guide

### Step 1: Clone the Repository
```bash
git clone https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch.git
cd chrome-macpro-gpu-patch
```

### Step 2: Set up the Local Code Signing Certificate (One-time only)
Run the automated script to generate and install the `LocalCodeSigner` certificate into your macOS Keychain:
```bash
bash setup_certificate.sh
```

### Step 3: Run the Automated Patcher
Make sure the browser you wish to patch is closed, then run:

```bash
# Auto-detect and patch ALL installed browsers (Chrome, Opera, Brave, etc.)
python3 patch.py

# Or patch a specific browser:
python3 patch.py chrome
python3 patch.py edge
python3 patch.py brave
python3 patch.py opera
python3 patch.py vivaldi
python3 patch.py helium
python3 patch.py yandex   # opt-in (statically linked ANGLE)
```
*The script will automatically create safe backups, scan and patch framework binaries, compile the optimized native C launcher, and re-sign the application bundle with `LocalCodeSigner`.*

#### 🌐 Web Browsers (Auto-detected in `all`):
| Command | Description |
| :--- | :--- |
| `python3 patch.py` | Auto-detects and patches all supported browsers installed on your Mac. |
| `python3 patch.py chrome` | Patches Google Chrome only. |
| `python3 patch.py edge` | Patches Microsoft Edge only (strips `CSFlags` library-validation + Edge 159+ patterns). |
| `python3 patch.py brave` | Patches Brave Browser only. |
| `python3 patch.py opera` | Patches Opera Browser only. |
| `python3 patch.py vivaldi` | Patches Vivaldi Browser only. |
| `python3 patch.py helium` | Patches Helium Browser only. |
| `python3 patch.py thorium` | Patches Thorium Browser only (requires AVX2 CPU). |
| `python3 patch.py brave --app-path "/path/to/Brave.app"` | Patches a browser at a custom/non-standard location. |
| `python3 patch.py --list` | Lists all supported browsers, detected install paths, and patch status. |
| `python3 patch.py --check all` | Checks if installed browsers are already fully patched and signed. |
| `python3 patch.py --test-gpu all` | Runs a live headless WebGL probe to verify active GPU hardware acceleration. |
| `python3 patch.py --fix-permissions` | Opt-in: prompts and injects Camera & Microphone permissions for all installed browsers in macOS TCC database (creates safety backup). |
| `python3 patch.py chrome --fix-permissions` | Opt-in: prompts and injects Camera & Microphone permissions for Google Chrome only (creates safety backup). |
| `python3 patch.py --restore all` | Restores clean unpatched original binaries from backup for all browsers. |
| `python3 patch.py --restore chrome` | Restores original unpatched Google Chrome from backup. |
| `python3 patch.py --restore edge` | Restores original unpatched Microsoft Edge from backup. |
| `python3 patch.py --restore brave` | Restores original unpatched Brave Browser from backup. |
| `python3 patch.py --restore opera` | Restores original unpatched Opera from backup. |
| `python3 patch.py --restore vivaldi` | Restores original unpatched Vivaldi Browser from backup. |
| `python3 patch.py --restore helium` | Restores original unpatched Helium Browser from backup. |
| `python3 patch.py --restore thorium` | Restores original unpatched Thorium Browser from backup. |

#### 💻 Electron Apps (Opt-In Only — Skipped by `all`):
> [!NOTE]
> Electron apps are **strictly opt-in** to protect original developer code signatures, Team IDs, and macOS Keychain entitlements (GitHub Copilot, Git credentials, passwords).
| Command | Description |
| :--- | :--- |
| `python3 patch.py vscode` | Patches Visual Studio Code using a non-invasive launcher wrapper shim (`--use-angle=gl`). |
| `python3 patch.py vscode --update-app` | Checks Microsoft API, downloads and installs the latest stable VS Code release, and automatically reapplies the GPU patch. |
| `./update_vscode.sh` | Convenience wrapper script executing `python3 patch.py vscode --update-app`. |
| `python3 patch.py --check vscode` | Checks if Visual Studio Code wrapper shim is active. |
| `python3 patch.py yandex` | Opt-in: patches Yandex Browser (Chromium M154, statically linked ANGLE; no dylib injection). |
| `python3 patch.py --restore yandex` | Restores original unpatched Yandex Browser from `~/.yandex_macpro_backups`. |
| `python3 patch.py --restore vscode` | Restores original unpatched Visual Studio Code executable. |

#### ⚙️ Patcher Management:
| Command | Description |
| :--- | :--- |
| `python3 patch.py --update` | Updates the patcher to the latest version from GitHub. |
| `python3 patch.py --version` | Displays current patcher version. |

### 🔄 Updating the Patcher
The patcher automatically checks for updates whenever run. To update:
- **If you cloned via Git**:
  ```bash
  python3 patch.py --update
  # Or: git pull origin main && python3 patch.py
  ```
- **If you downloaded a ZIP**:
  Download the latest release ZIP from the [GitHub Releases page](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/releases), unpack it, and run `python3 patch.py`.

> [!NOTE]
> **Automatic Backup & Rollback**:
> Before any binary modification, pristine original frameworks and launchers are safely backed up to `~/.<browser>_macpro_backups/`. If any unexpected error occurs during patching or compiling, it **automatically rolls back** to the clean backup so the browser is never left in a broken state.

### Step 4: Launch Chrome & Verify
1. Launch Google Chrome from `/Applications/Google Chrome.app`.
2. *(If prompted)* macOS Keychain will show a dialog: *"Google Chrome wants to access key 'Chrome Safe Storage' in your keychain"*. Enter your macOS user password and click **"Always Allow"** to preserve your profile logins and cookies.
3. Navigate to `chrome://gpu` to verify:
   * **Compositing**: Hardware accelerated
   * **Rasterization**: Hardware accelerated (Multiple Raster Threads: Enabled)
   * **OpenGL**: **Enabled** (`ANGLE (ATI Technologies Inc., AMD Radeon HD - FirePro D700 OpenGL Engine, OpenGL 4.1 ATI-4.8.101)`)
   * **WebGL / WebGL 2**: Hardware accelerated
   * **WebGPU**: Hardware accelerated
   * **GPU Process Crash Count**: **0**

### Step 5: (Recommended) Enable Seamless Auto-Patching on Browser Updates
Install the background **macOS LaunchAgent** service. It copies a self-contained runtime into `~/.local/share/chrome-macpro-gpu-patch` (so moving or deleting your cloned repo will not break it) and watches `/Applications` plus installed browser bundles alongside a 5-minute cached safety check (`StartInterval`). Whenever a browser is newly installed or updated, it patches automatically, or if that browser is currently open it notifies you, waits at 0% CPU via `kqueue`, and patches as soon as you quit (`Cmd+Q`) with start and completion notifications *(Note: `python3 patch.py` will also ask to install this service for you automatically)*:
```bash
bash install_auto_patch_service.sh

# Contributors who want the LaunchAgent to run directly from the git repo:
bash install_auto_patch_service.sh --dev
```
*Negligible CPU/RAM usage when idle (stat-cached fast path skips scanning unchanged bundles). To uninstall anytime: `bash uninstall_auto_patch_service.sh`.*

---

## 📸 Screenshots & Proof of Verification

### 1. Hardware Acceleration Restored (`chrome://gpu`)
Full hardware acceleration enabled on macOS Sequoia 15.8 with GaneshGL and Dual AMD FirePro D700. Zero GPU crashes.

<p align="center">
  <img src="docs/images/chrome_gpu_status.png" alt="Chrome GPU Status" width="90%">
</p>

### 2. Smooth 60fps YouTube Playback with Stats for Nerds
Fluid 60fps playback with 0 dropped frames, rich colors, and no visual artifacts or flickering.

<p align="center">
  <img src="docs/images/youtube_stats_for_nerds.png" alt="YouTube Stats for Nerds" width="90%">
</p>

### 3. Test Machine Specifications
Verified on Mac Pro 6,1 (Late 2013) with Dual AMD FirePro D700 running macOS Sequoia 15.8 via OpenCore Legacy Patcher.

<p align="center">
  <img src="docs/images/macpro_specs.png" alt="Mac Pro Specifications" width="60%">
</p>

### 4. Verified Tested Version (`chrome://settings/help`)
Fully tested and working on **Google Chrome 153.0.8010.53 (Official Build) (x86_64)** with continuous stability across browser updates.

<p align="center">
  <img src="docs/images/chrome_version_tested.png" alt="Google Chrome Version 153 Tested" width="80%">
</p>

### 5. Helium Browser Hardware Acceleration Restored (`helium://gpu`)
Full hardware acceleration enabled on Helium Browser (Compositing, ANGLE OpenGL, WebGL, WebGPU, GaneshGL) on macOS Sequoia.

<p align="center">
  <img src="docs/images/helium_gpu_status.png" alt="Helium GPU Status" width="90%">
</p>

---

## 🔬 Technical Deep Dive

### 1. Bypassing macOS OpenGL Disablement (Binary Patching)
The [`auto_patch_chrome.py`](auto_patch_chrome.py) script uses **Pattern Scanning** to locate and patch 8 critical code locations in `Google Chrome Framework`:

| # | Chromium Target Function | Original Byte Sequence | Patched Byte Sequence | Technical Purpose |
| :---: | :--- | :--- | :--- | :--- |
| **1** | `GetAllowedGLImplementation` | `84 c0 74 0f ...` | `84 c0 90 90 ...` | NOPs out the conditional jump that forbids ANGLE OpenGL on macOS. |
| **2** | `GetDisplayInitializationParams` | `84 c0 0f 85 06 06 00 00 ...` | `84 c0 e9 07 06 00 00 90 ...` | Forces `supports_angle_opengl` check to pass (`jmp +0x607`). |
| **3** | `InitializeGpuModes` | `c7 45 ac 03 00 00 00` | `c7 45 ac 01 00 00 00` | Forces GPU fallback mode to `GpuMode::HARDWARE_GL` (1) instead of `DISABLED` (3). |
| **4** | `GpuMain` Seatbelt Sandbox | `85 c0 0f 84 ed 00 00 00` | `85 c0 90 90 90 90 90 90` | NOPs out `CHECK(Seatbelt::IsSandboxed())` abort during CGL window initialization. |
| **5** | `IOSurfaceImageBackingFactory` | `48 8d b5 78 ... 89 44 24 10` | `48 8d b5 78 ... 41 b8 f5 84 00 00` | Sets IOSurface texture target to `GL_TEXTURE_RECTANGLE` (`0x84f5`). |
| **6** | `ScopedEGLSurfaceIOSurface::ValidateTarget` | `55 48 89 e5 41 56 ...` | `b0 01 c3 90 ...` | Patches validation to always return `true` (`mov al, 1; ret`). |
| **7** | `IOSurfaceImageBacking` constructor | `8b 45 d0 89 83 88 01 00 00` | `c7 83 88 01 00 00 f5 84 00 00` | Forces `gl_target_ = 0x84f5` across all IOSurface backing instances. |
| **8** | `CreateDesktopCaptureDeviceMac` | `55 48 89 e5 41 56 53 83 3f 01 ...` | `31 c0 c3 ...` | Forces return of `nullptr` (`xor eax, eax; ret`), falling back to WebRTC CPU desktop capturer to eliminate green screen sharing preview artifacts. |

---

### 2. Native C Launcher & Flag Injection (`chrome_main.c`)
Rather than using a fragile shell script wrapper, the main executable `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` is replaced by a native C binary compiled with Clang. It dynamically loads `Google Chrome Framework` via `dlopen` and invokes `ChromeMain` with the exact rendering flags required:

```c
static const char *kInjectedFlags[] = {
    "--use-angle=gl",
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
};
```

#### Why Each Flag is Required:
* `--disable-zero-copy`, `--ui-disable-zero-copy`, `--disable-gpu-memory-buffer-compositor-resources`:
  * **Root Cause**: In Zero-Copy rasterization, tiles are backed by `IOSurface` (`GL_TEXTURE_RECTANGLE`). Chromium's compositor quad fragment shaders expect `sampler2D` with normalized $[0.0, 1.0]$ coordinates. Sampling rectangle textures with $[0..1]$ reads only the top-left $1\times 1$ pixel, creating repeating black square grids.
  * **Fix**: Switches to **One-Copy Rasterization**, uploading tiles into standard `GL_TEXTURE_2D` textures with $[0.0, 1.0]$ coordinates, **completely eliminating black grid tiles**.
* `--disable-gpu-memory-buffer-video-frames`, `--disable-features=MediaGmbVideoFramePoolMappableSI`, `--disable-accelerated-video-decode`:
  * **Root Cause**: Decoded YUV video frames wrapped in multi-plane IOSurfaces fail shader mapping on Apple CGL ($U=0, V=0 \to$ solid green).
  * **Fix**: Performs clean software decode (dav1d/libgav1) and transfers standard YUV textures directly to the GPU, **fixing green screen playback**.
* `--disable-video-capture-use-gpu-memory-buffer`:
  * **Root Cause**: AVFoundation video capture (`VideoCaptureDeviceAVFoundation`) exports camera frames as bi-planar NV12 `IOSurface` objects. When attached to `<video>` preview elements in the browser, sampling multi-plane NV12 `IOSurface` textures fails shader mapping under ANGLE OpenGL CGL ($U=0, V=0$), producing green graphics artifacting and corrupted video in webcam previews (e.g. `webcamtests.com`, Google Meet, Zoom).
  * **Fix**: Disables GPU memory buffers in the video capture pipeline, routing frames through CPU memory planes (`processPixelBufferPlanes`) which upload clean standard `GL_TEXTURE_2D` textures with normalized $[0.0, 1.0]$ coordinates, **completely resolving green webcam preview artifacts**.
* `ScreenCaptureKitMacScreen,kScreenCaptureKitMacScreen,ScreenCaptureKitDeviceMac` (in `--disable-features`) & **Patch 8**:
  * **Root Cause**: Apple's ScreenCaptureKit and `CGDisplayStream` (`DesktopCaptureDeviceMac`) capture display frames natively as bi-planar NV12 `IOSurface` buffers. Under legacy OpenGL on patched macOS, ANGLE binds `IOSurface` via `GL_TEXTURE_RECTANGLE` (`0x84f5`). Skia Ganesh's YUV-to-RGB conversion shader fails to sample the UV chroma plane from rectangle textures ($U=0, V=0$), producing green visual artifacts and stride distortion during screen sharing previews.
  * **Fix**: Disables ScreenCaptureKit display capture via `--disable-features` and returns `nullptr` from `CreateDesktopCaptureDeviceMac` via Patch 8 (`xor eax, eax; ret`). This prompts Chromium's capture device launcher to fall back to generic WebRTC desktop capture (`DesktopCaptureDevice::Create`) in CPU system RAM, delivering frames through standard `GL_TEXTURE_2D` texture uploads, **completely eliminating green visual artifacts and distortion during screen sharing**.
* `--disable-accelerated-2d-canvas`:
  * **Root Cause**: YouTube Ambient Mode draws onto a `<canvas>` behind the player. On legacy CGL drivers, GPU texture recycling fails to clear previous thumbnail textures from the pool.
  * **Fix**: Forces 2D canvas to render via CPU Skia in RAM with 0% memory leaks, while 3D, WebGL, WebGPU, and Compositing stay fully accelerated on the GPU.
* `--disable-partial-raster`:
  * **Root Cause**: Top-row compositor tiles cover both the masthead (search bar) and video thumbnails. Sub-texture updates (`glTexSubImage2D`) at 60 FPS cause texture cache and gamma/sRGB state bleeding into neighboring static UI pixels.
  * **Fix**: Forces full clean tile rasterization on damage, **eliminating search bar background flicker**.

### Workaround: YouTube Shorts / Frosted-Glass Flickering ([#25](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/issues/25))

If you still see visual glitching or flickering in YouTube's top bar when previewing Shorts, it is caused by CSS `backdrop-filter` compositing on YouTube's frosted-glass header layer. A community workaround using **uBlock Origin** disables `backdrop-filter` on that element (thanks to [@stas-sl](https://github.com/stas-sl)):

1. Open **uBlock Origin** → **Dashboard** → **My filters**.
2. Add the following rule and click **Apply changes**:
   ```text
   www.youtube.com###frosted-glass.with-chipbar.ytd-app:style(backdrop-filter: none !important;)
   ```

---

## ⚖️ Known Tradeoffs

The patch is effective, but it is not free. This section documents what it costs so you can decide knowingly.

### Code signature

Two different strategies are used, with different consequences.

**Browsers (Chrome / Brave / Opera / Helium)** — the framework binary is modified and the bundle is re-signed with the locally generated `LocalCodeSigner` certificate (`codesign --force --deep`). This replaces the vendor's Developer ID with an identity that has no Team ID and carries no entitlements.

**Electron apps (opt-in)** — the launcher wrapper never modifies or re-signs any binary. The original executable is preserved as `<name>.real` and the wrapper `exec`s it, so the **running process keeps the vendor's signature**, and Keychain ACLs and entitlements continue to be satisfied. The bundle seal is still broken (the `CFBundleExecutable` is now a shell script), so `codesign --verify` on the `.app` will fail.

In both cases, Gatekeeper's integrity check is a **first-launch** gate, so an already-launched app continues to run. A **re-quarantined** copy — fresh download, AirDrop, Migration Assistant, restore from backup — may be refused. On Sequoia the Control-click bypass no longer exists; use System Settings → Privacy & Security → *Open Anyway*.

### Keychain and saved passwords

Re-signing a browser changes its code identity, and macOS Keychain ACLs are bound to that identity.

**Most importantly: Chrome's "Safe Storage" key.** Chrome encrypts saved passwords and cookies with a key held in the login Keychain, protected by Chrome's designated requirement. After re-signing, Chrome may be unable to read it — expect a Keychain authorisation prompt on next launch, and in some cases a regenerated key, which makes previously saved passwords undecryptable.

**Back up or export your saved passwords before patching a browser you rely on for credentials.**

The Electron wrapper strategy does not have this problem, which is why it is used there.

### TCC privacy permissions

Camera, microphone, and screen-recording authorizations are bound to an application's cryptographic code signature. When a browser is re-signed with `LocalCodeSigner`, macOS invalidates previous permissions tied to the vendor's Developer ID. On modern macOS (Sequoia, Sonoma, Ventura), macOS may silently suppress interactive camera/microphone permission prompts for locally signed binaries (`Policy disallows prompt`).

*Note for Screen Recording:* Screen recording permissions (`kTCCServiceScreenCapture`) use macOS's native `ScreenCaptureKit` picker, which will prompt normally on first use and can be approved directly in macOS System Settings.

**Opt-In Permission Tool (`--fix-permissions`):**
To safely restore Camera and Microphone access without modifying system files during regular patching, an opt-in helper is provided:
```bash
python3 patch.py chrome --fix-permissions   # For Google Chrome
python3 patch.py --fix-permissions          # For all installed browsers
```
When executed:
1. It displays a notice and asks for explicit user confirmation (`[y/N]`, or `-y` / `--yes` for non-interactive automation).
2. It automatically creates a safety backup of your TCC database (`~/Library/Application Support/com.apple.TCC/TCC.db.bak_<timestamp>`).
3. It dynamically extracts and compiles the designated requirement for the signed browser and grants `kTCCServiceCamera` and `kTCCServiceMicrophone` in the user's database without requiring `sudo`.
4. It refreshes the user `tccd` privacy daemon so changes take effect immediately.

### Rendering performance

The launcher injects flags beyond `--use-angle=gl`, and several trade performance for stability:

| Flag | Cost |
|---|---|
| `--disable-accelerated-video-decode` | Video decoded on CPU. On older Xeons, high-resolution playback may drop frames. |
| `--disable-zero-copy`, `--ui-disable-zero-copy` | Extra texture copies per frame; more memory bandwidth. |
| `--disable-gpu-memory-buffer-compositor-resources`, `--disable-gpu-memory-buffer-video-frames` | Additional copies in the compositor and video paths. |
| `--disable-video-capture-use-gpu-memory-buffer` | Camera frames copied to CPU memory before texture upload; eliminates green webcam glitch. |
| `--disable-accelerated-2d-canvas` | 2D canvas rasterised on CPU. |
| `--disable-partial-raster` | Full tile re-rasterisation instead of partial updates. |
| `--disable-features=SkiaGraphite` | Falls back to the Ganesh raster path. |
| `--ignore-gpu-blocklist` | Bypasses Chromium's own hardware exclusions, including any that exist for good reason. |

This is the intended trade: these mitigations are what avoid the corruption and GPU hangs on GCN 1.0 hardware. It is worth knowing that the result is not equivalent to an unpatched browser on supported hardware.

### Chromium version ceiling

Restoring the GL backend depends on patching `GetAllowedGLImplementations()`, whose byte patterns are validated against **M152–M153**. Newer milestones may shift the compiled code; the patcher reports the detected milestone and warns when it is outside the validated range. See the Overview for the full milestone history.

### Reverting

Every patch is reversible:

```bash
python3 patch.py --restore all          # browsers
python3 patch.py vscode --restore       # Electron apps (opt-in targets)
./uninstall.sh                          # full uninstall (stop LaunchAgent + restore all + clean backups)
```

Browsers restore from the per-version backup; Electron apps restore by moving `<name>.real` back. Note that `--restore` / `uninstall.sh` re-sign restored apps with `LocalCodeSigner`; to restore official vendor signatures (and stop Keychain prompts on future updates), download the latest official `.dmg` and install over `/Applications/` (**Replace**). If a bundle has become unlaunchable for any reason, reinstalling the application from the vendor is always a clean recovery — no system-level changes are made by this project.

## 🔄 Maintaining Patches Across Chrome Updates

### How easy is it when Chrome updates?
**Extremely easy and completely automated!**

1. **Robust Pattern Scanning**:
   * The script does not rely on hardcoded memory addresses. As Chrome updates through point releases (e.g. `153.0.8010.50` $\to$ `153.0.8010.60`), the assembly opcode signatures remain identical.
   * Re-patching takes approximately **2 to 3 seconds**.
2. **Re-patch Command**:
   Whenever Chrome auto-updates or is updated, simply run:
   ```bash
   python3 auto_patch_chrome.py
   ```
3. **(Optional) Prevent Unwanted Background Updates**:
   To prevent Google Keystone from updating Chrome in the background without your knowledge:
   ```bash
   defaults write com.google.Keystone.Agent checkInterval 0
   ```
   *(To re-enable automatic updates later: `defaults delete com.google.Keystone.Agent checkInterval`).*

---

## 📂 Repository Structure
 
```
chrome-macpro-gpu-patch/
├── patch.py                        # Unified multi-browser patcher CLI (main entrypoint)
├── auto_patch_chrome.py            # Backward-compatible Chrome LaunchAgent runner
├── patchers/                       # Modular browser and Electron patchers
│   ├── __init__.py                 # Registry of supported browsers and opt-in apps
│   ├── base.py                     # BaseBrowserPatcher engine (codesigning, backup, patching)
│   ├── chrome.py                   # Google Chrome patcher module (7 patterns)
│   ├── brave.py                    # Brave Browser patcher module (7 patterns)
│   ├── opera.py                    # Opera Browser patcher module (5 patterns + dylib inject)
│   ├── helium.py                   # Helium Browser patcher module (7 patterns + GL factory bypass)
│   ├── thorium.py                  # Thorium Browser patcher module (AVX2-capable legacy GPUs)
│   ├── edge.py                     # Microsoft Edge patcher module (CSFlags strip + Edge 159+ patterns)
│   ├── yandex.py                   # Yandex Browser opt-in patcher module (statically linked ANGLE)
│   └── electron/                   # Modular Electron patchers
│       ├── __init__.py
│       ├── base.py                 # BaseElectronPatcher engine (wrapper shim, signature preserving)
│       └── vscode.py               # Visual Studio Code patcher & automated updater
├── chrome_main.c                   # Google Chrome native C launcher (flag injection)
├── brave_main.c                    # Brave Browser native C launcher (flag injection)
├── opera_main.c                    # Opera Browser native C launcher (flag injection)
├── helium_main.c                   # Helium Browser native C launcher (flag injection)
├── thorium_main.c                  # Thorium Browser native C launcher (flag injection)
├── yandex_main.c                   # Yandex Browser native C launcher (flag injection)
├── update_vscode.sh                # Visual Studio Code automated updater script
├── setup_certificate.sh            # Script to create and install LocalCodeSigner certificate
├── angle_dylibs/                   # Pre-extracted clean ANGLE dylibs (libEGL.dylib, libGLESv2.dylib)
├── install_auto_patch_service.sh   # Background LaunchAgent service installer
├── uninstall_auto_patch_service.sh # Background LaunchAgent service uninstaller
├── docs/images/                    # Verification screenshots and assets
├── .gitignore                      # Ignores build artifacts and temporary files
└── LICENSE                         # MIT Open Source License
```

---

## 👥 Contributors & Acknowledgements

A huge thank you to the community members who have contributed code, documentation, research, and testing to this project!

- **[@wolffcatskyy](https://github.com/wolffcatskyy)** — Chromium milestone detection & reporting, milestone history analysis, Known Tradeoffs documentation, and architectural reviews.
- **[@Kayn2106](https://github.com/Kayn2106)** — Helium browser support request, real-world MacBook Pro 11,4 testing, and bug verification.
- **[@duyn1412](https://github.com/duyn1412)** — Figma Desktop (Electron 44 / Chromium M152) support, native C launcher (`figma_main.c`) for Keychain & N-API compatibility, and real-world iMac 14,2 (NVIDIA GeForce GTX 775M 2GB) testing.
- **[@MuntasirMalek](https://github.com/MuntasirMalek)** — Self-contained LaunchAgent service, `kqueue` exit watcher, `flock`/`SIGUSR1` coordination, and fast fingerprint caching.
- **[@skobec](https://github.com/skobec)** — Yandex Browser (Chromium M154, statically linked ANGLE) opt-in patcher and launcher (`patchers/yandex.py`, `yandex_main.c`).
- **[@cristo-rabani](https://github.com/cristo-rabani)** — Opera 141 / Chromium 158 Patch 3 root-cause report.
- **[@bradbbot](https://github.com/bradbbot)** — Google Lens overlay corruption report and verification (Intel HD Graphics 6000).
- **[@h2559](https://github.com/h2559)** — Microsoft Edge 159 dry-run analysis and support request.
- **[@stas-sl](https://github.com/stas-sl)** — Community uBlock Origin filter workaround for YouTube Shorts frosted-glass flickering (#25).

---

## 📄 License

This project is licensed under the **MIT License**. Feel free to use, modify, and distribute it to help the legacy Mac and OpenCore Legacy Patcher community!

---

## ⚖️ Disclaimer

* This project is an independent, open-source community research effort created solely to restore hardware compatibility and accessibility for legacy Mac hardware on modern macOS releases.
* This project is **not affiliated with, maintained, authorized, endorsed, or sponsored by** Google LLC, Alphabet Inc., Apple Inc., or any of their affiliates.
* **Google Chrome** is a registered trademark of Google LLC. **macOS**, **Mac Pro**, and **Metal** are registered trademarks of Apple Inc.
* All code modifications are performed locally on the user's machine. This repository does not host, distribute, or redistribute any copyrighted proprietary binaries of Google Chrome or macOS.
* The software and scripts are provided **"as-is"**, without warranty of any kind, express or implied, as outlined in the [MIT License](LICENSE). Users assume full responsibility for applying these modifications to their local installations.

