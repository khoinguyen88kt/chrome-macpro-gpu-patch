# Bản Vá Tăng Tốc Phần Cứng Chromium Cho GPU Mac Đời Cũ
### Hỗ trợ Google Chrome, Microsoft Edge, Brave, Opera, Vivaldi, Helium, Thorium, Cốc Cốc & Yandex (opt-in) trên macOS Sequoia & Sonoma (OCLP)
### Tối ưu hóa cho Mac Pro 6,1 (Dual AMD FirePro D700 / D500 / D300) & Các dòng Mac Metal 1

[![Platform](https://img.shields.io/badge/Nền_tảng-macOS%20Sequoia%20%7C%20Sonoma%20(OCLP)-blue.svg)](#)
[![Trình duyệt](https://img.shields.io/badge/Trình_duyệt-Chrome%20%7C%20Edge%20%7C%20Brave%20%7C%20Opera%20%7C%20Vivaldi%20%7C%20Helium%20%7C%20Thorium%20%7C%20Cốc_Cốc%20%7C%20Yandex-orange.svg)](#)
[![Thiết bị](https://img.shields.io/badge/Thiết_bị-Mac%20Pro%206%2C1%20%7C%20Mac%20đời_cũ-lightgrey.svg)](#)
[![Phiên bản](https://img.shields.io/badge/Phiên_bản-v1.7.2-brightgreen.svg)](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/releases)
[![Giấy phép](https://img.shields.io/badge/Giấy_phép-MIT-purple.svg)](LICENSE)

---

🌐 **Ngôn ngữ / Languages:** [English](README.md) | **Tiếng Việt**

---

## 📖 Giới thiệu

> [!NOTE]
> **Đã kiểm chứng trên OpenCore Legacy Patcher (OCLP 3.0.0+) `AMD Legacy GCN` root patch:** Dù bản root patch mới có thể giúp Chromium gốc bật được tăng tốc GPU lúc mới mở, nhưng **vẫn chưa ổn định** và sẽ bị mất/rớt GPU sau khi chạy một thời gian ngắn. Công cụ patch này vẫn cần thiết để duy trì tăng tốc phần cứng GPU ổn định trên các dòng Mac Metal 1 đời cũ.

Trong khoảng từ **Chromium 129 đến 152**, Google đã từng bước chuyển macOS sang Metal và cuối cùng loại bỏ hoàn toàn backend ANGLE OpenGL:

* **M129** — ANGLE/Metal trở thành backend mặc định trên mọi máy Mac (`kDefaultANGLEMetal` được bật vô điều kiện).
* **M141** — mục `chrome://flags#use-angle` bị gỡ bỏ trên macOS ([CL 6965659](https://chromium-review.googlesource.com/c/chromium/src/+/6965659)), nên không còn có thể cố định backend từ giao diện trình duyệt.
* **M152** — backend ANGLE CGL/GL bị loại khỏi `GetAllowedGLImplementations()` trong `ui/gl/init/gl_factory_mac.cc` ([CL 7898546](https://chromium-review.googlesource.com/c/chromium/src/+/7898546), [crbug 519633318](https://issues.chromium.org/issues/519633318)). Từ M152 trở đi, `--use-angle=gl` bị *từ chối* chứ không phải bị bỏ qua — `ui/gl/init/gl_factory.cc` ghi log `Requested GL implementation ... not found in allowed implementations` và trả về `kGLImplementationNone`, khiến quá trình khởi tạo GPU thất bại hoàn toàn. Đây chính là lý do các bản build hiện tại cần vá `GetAllowedGLImplementations` thay vì chỉ truyền cờ dòng lệnh.

Lưu ý rằng trên **Chromium 130–151, cờ `--use-angle=gl` vẫn hoạt động trên macOS mà không cần vá**, điều này hữu ích khi cần xác định một bản build cụ thể có cần vá đầy đủ hay không. Đối với các dòng Mac đời cũ chạy qua **OpenCore Legacy Patcher (OCLP)** — đặc biệt là **Mac Pro 6,1 (Trash Can 2013)** trang bị card đồ họa **Dual AMD FirePro D700 / D500 / D300 (kiến trúc GCN 1.0)** — các GPU này không hỗ trợ đầy đủ các tính năng Metal hiện đại (Metal 2.4/3, ray-tracing, texture memory mới). Hậu quả là:

1. **OpenGL bị tắt hoàn toàn**: Chrome rơi vào chế độ dựng hình phần mềm (Software Only), gây giật lag và CPU tăng vọt. Rê chuột vào UI hoặc tải YouTube làm crash tiến trình GPU.
2. **Giao diện bị nát, lưới ô vuông đen (Black Grid Tiles)**: Thanh công cụ, bookmark, tab và trang web xuất hiện vô số ô vuông đen lặp lại do xung đột tọa độ texture Zero-Copy.
3. **Phát video YouTube bị màn hình xanh lá cây (Green Screen)**: Video không hiển thị hoặc bị kẹt thumbnail cũ do lỗi ánh xạ bộ nhớ đa mặt phẳng YUV IOSurface.
4. **Bóng mờ thumbnail rò rỉ dưới video (Ambient Mode Leak)**: Chế độ chiếu sáng xung quanh của YouTube làm lộ dữ liệu ảnh đệm rác cũ từ Texture Pool đè ra phía sau và bên dưới video.
5. **Nhấp nháy / chớp sáng nền cạnh nút Search**: Khi rê chuột xem video preview ở thumbnail trên trang chủ, vùng nền cạnh nút Search bị chớp sáng liên tục theo từng khung hình video do lỗi cập nhật sub-texture (Partial Raster).

Repository này cung cấp **giải pháp toàn diện, tự động và triệt để 100%**, khôi phục toàn bộ sức mạnh tăng tốc đồ họa phần cứng (**Hardware Accelerated Compositing, Rasterization, OpenGL, WebGL, WebGPU**) trên Google Chrome mà không còn bất kỳ lỗi hiển thị hay crash nào.

---

## 🛠️ Công Cụ & Thư Viện Yêu Cầu (Prerequisites)

Trước khi chạy script, hãy đảm bảo hệ thống của bạn đã có:

1. **Xcode Command Line Tools** (cung cấp trình biên dịch `clang` và SDK macOS):
   ```bash
   xcode-select --install
   ```
2. **Python 3**:
   * Có sẵn trên macOS hoặc cài qua Homebrew (`brew install python3`).
   * Chỉ sử dụng thư viện chuẩn của Python (`os`, `sys`, `shutil`, `subprocess`, `glob`). **Không cần cài đặt thêm bất kỳ thư viện `pip` nào**.
3. **Tiện ích hệ thống macOS**:
   * `codesign`, `security`, `openssl` (đã tích hợp sẵn 100% trong mọi bản macOS).
4. **Chứng thư số nội bộ (`LocalCodeSigner`)**:
   * Script tạo chứng chỉ tự động đã được tích hợp sẵn trong repo.

---

## 🚀 Cài Đặt & Sử Dụng Nhanh (Quick Start)

### Bước 1: Clone Repository
```bash
git clone https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch.git
cd chrome-macpro-gpu-patch
```

### Bước 2: Tạo chứng thư số ký mã nguồn (chỉ cần chạy 1 lần duy nhất)
Script sẽ tạo một chứng chỉ tự ký tên `LocalCodeSigner` trong Keychain của bạn để ký ứng dụng sau khi vá:
```bash
bash setup_certificate.sh
```

### Bước 3: Chạy script tự động vá & cài đặt launcher
Đảm bảo đã thoát hoàn toàn trình duyệt bạn muốn vá, sau đó chạy:

```bash
# Tự động phát hiện và vá TẤT CẢ các trình duyệt đã cài đặt (Chrome, Opera, Brave...)
python3 patch.py

# Hoặc chỉ vá một trình duyệt cụ thể:
python3 patch.py chrome
python3 patch.py edge
python3 patch.py brave
python3 patch.py opera
python3 patch.py vivaldi
python3 patch.py helium
python3 patch.py yandex   # opt-in (ANGLE link tĩnh)
```
*Script sẽ tự động tạo bản backup an toàn, quét và vá mã nhị phân Framework, biên dịch launcher C native và ký số lại toàn bộ bundle bằng `LocalCodeSigner`.*

#### 🌐 Trình Duyệt Web (Tự động phát hiện trong `all`):
| Lệnh | Mô tả chức năng |
| :--- | :--- |
| `python3 patch.py` | Tự động phát hiện và vá tất cả trình duyệt được hỗ trợ đã cài trên Mac. |
| `python3 patch.py chrome` | Chỉ vá riêng Google Chrome. |
| `python3 patch.py edge` | Chỉ vá riêng Microsoft Edge (tự strip `CSFlags` library-validation + pattern Edge 159+). |
| `python3 patch.py brave` | Chỉ vá riêng Brave Browser. |
| `python3 patch.py opera` | Chỉ vá riêng Opera Browser. |
| `python3 patch.py vivaldi` | Chỉ vá riêng Vivaldi Browser. |
| `python3 patch.py helium` | Chỉ vá riêng Helium Browser. |
| `python3 patch.py thorium` | Chỉ vá riêng Thorium Browser (yêu cầu CPU hỗ trợ AVX2). |
| `python3 patch.py brave --app-path "/path/to/Brave.app"` | Vá trình duyệt ở thư mục cài đặt tùy chỉnh / không chuẩn. |
| `python3 patch.py --list` | Liệt kê danh sách trình duyệt hỗ trợ, đường dẫn cài đặt phát hiện được và trạng thái. |
| `python3 patch.py --check all` | Kiểm tra trạng thái vá và chữ ký của tất cả các trình duyệt. |
| `python3 patch.py --test-gpu all` | Chạy probe WebGL headless kiểm tra khả năng tăng tốc phần cứng GPU thực tế lúc chạy. |
| `python3 patch.py --fix-permissions` | Tùy chọn: hỏi xác nhận và cấp quyền Camera & Microphone cho mọi trình duyệt trong database TCC macOS (tạo bản sao lưu TCC.db). |
| `python3 patch.py chrome --fix-permissions` | Tùy chọn: hỏi xác nhận và cấp quyền Camera & Microphone riêng cho Google Chrome (tạo bản sao lưu TCC.db). |
| `python3 patch.py --restore all` | Khôi phục lại bản nhị phân sạch gốc từ backup cho mọi trình duyệt. |
| `python3 patch.py --restore chrome` | Khôi phục lại Google Chrome gốc ban đầu từ backup. |
| `python3 patch.py --restore edge` | Khôi phục lại Microsoft Edge gốc ban đầu từ backup. |
| `python3 patch.py --restore brave` | Khôi phục lại Brave Browser gốc ban đầu từ backup. |
| `python3 patch.py --restore opera` | Khôi phục lại Opera Browser gốc ban đầu từ backup. |
| `python3 patch.py --restore vivaldi` | Khôi phục lại Vivaldi Browser gốc ban đầu từ backup. |
| `python3 patch.py --restore helium` | Khôi phục lại Helium Browser gốc ban đầu từ backup. |
| `python3 patch.py --restore thorium` | Khôi phục lại Thorium Browser gốc ban đầu từ backup. |

#### 💻 Ứng Dụng Electron (Chỉ Áp Dụng Khi Opt-In Thủ Công — Bỏ qua trong `all`):
> [!NOTE]
> Ứng dụng Electron bắt buộc **chỉ chạy khi chỉ định rõ (Opt-In)** nhằm bảo vệ chữ ký bản quyền của nhà phát triển, Team ID và phân quyền Keychain macOS (tài khoản GitHub Copilot, mật khẩu Git, SSH keys).
| Command | Mô tả chức năng |
| :--- | :--- |
| `python3 patch.py vscode` | Vá Visual Studio Code bằng cơ chế launcher wrapper shim an toàn (`--use-angle=gl`). |
| `python3 patch.py vscode --update-app` | Tự động kiểm tra API Microsoft, tải và cài đặt bản VS Code mới nhất, đồng thời tự động tái lập bản vá GPU. |
| `./update_vscode.sh` | Script tiện ích gọi nhanh `python3 patch.py vscode --update-app`. |
| `python3 patch.py --check vscode` | Kiểm tra xem Visual Studio Code đã được cài đặt wrapper shim hay chưa. |
| `python3 patch.py yandex` | Opt-in: vá Yandex Browser (Chromium M154, ANGLE link tĩnh, không inject dylib). |
| `python3 patch.py --restore yandex` | Khôi phục lại Yandex Browser gốc từ `~/.yandex_macpro_backups`. |
| `python3 patch.py --restore vscode` | Khôi phục lại file thực thi gốc ban đầu của Visual Studio Code. |

#### ⚙️ Lệnh Quản Trị Patcher:
| Lệnh | Mô tả chức năng |
| :--- | :--- |
| `python3 patch.py --update` | Tự động kéo mã nguồn mới nhất từ GitHub về và cập nhật tool. |
| `python3 patch.py --version` | Hiển thị phiên bản hiện tại của bộ công cụ vá. |

### 🔄 Cập nhật phiên bản mới của Tool (Update)
Mỗi lần chạy, script sẽ tự động kiểm tra xem trên GitHub có bản phát hành mới hơn hay không. Để cập nhật:
- **Nếu bạn cài đặt qua Git (`git clone`)**:
  ```bash
  python3 patch.py --update
  # Hoặc: git pull origin main && python3 patch.py
  ```
- **Nếu bạn tải về dưới dạng file ZIP**:
  Chỉ cần truy cập trang [GitHub Releases](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/releases), tải file ZIP phiên bản mới nhất về giải nén và chạy `python3 patch.py`.

> [!NOTE]
> **Tự động sao lưu & Khôi phục (Rollback) khi gặp lỗi**:
> Trước khi sửa đổi bất kỳ byte nào, script luôn tự động sao lưu framework và launcher sạch gốc vào thư mục `~/.<browser>_macpro_backups/`. Nếu xảy ra bất kỳ lỗi nào trong quá trình vá hoặc biên dịch, script sẽ **ngay lập tức tự động rollback** về bản gốc sạch, đảm bảo ứng dụng không bao giờ bị lỗi hỏng dở dang.

### Bước 4: Khởi động Chrome & Xác thực
1. Mở Google Chrome từ `/Applications/Google Chrome.app`.
2. *(Nếu có)* macOS Keychain sẽ hiển thị hộp thoại: *"Google Chrome wants to access key 'Chrome Safe Storage' in your keychain"*. Bạn chỉ cần nhập mật khẩu đăng nhập máy Mac của mình và bấm **"Always Allow"** để Chrome khôi phục các phiên đăng nhập tài khoản.
3. Truy cập `chrome://gpu` để kiểm tra kết quả:
   * **Compositing**: Hardware accelerated
   * **Rasterization**: Hardware accelerated (Multiple Raster Threads: Enabled)
   * **OpenGL**: **Enabled** (`ANGLE (ATI Technologies Inc., AMD Radeon HD - FirePro D700 OpenGL Engine, OpenGL 4.1 ATI-4.8.101)`)
   * **WebGL / WebGL 2**: Hardware accelerated
   * **WebGPU**: Hardware accelerated

### Bước 5: (Khuyên dùng) Tự động vá lại mỗi khi trình duyệt cập nhật phiên bản mới
Cài đặt dịch vụ chạy ngầm **macOS LaunchAgent**. Mỗi khi bất kỳ trình duyệt nào tự động tải bản cập nhật và chuẩn bị hiện nút "Relaunch", dịch vụ sẽ tự động phát hiện phiên bản mới, vá nhị phân, cài đặt launcher và ký lại chứng chỉ **trước khi bạn bấm Relaunch** *(Lưu ý: `python3 patch.py` sẽ tự động hỏi bạn có muốn cài dịch vụ này không)*:
```bash
bash install_auto_patch_service.sh
```
*Dịch vụ hoạt động hoàn toàn tự động, chiếm 0% CPU/RAM khi ở trạng thái chờ. Để gỡ bỏ bất kỳ lúc nào: `bash uninstall_auto_patch_service.sh`.*

---

## 📸 Hình Ảnh Thực Tế & Kết Quả Kiểm Thử (Screenshots)

### 1. Trạng Thái Tăng Tốc Phần Cứng (`chrome://gpu`)
Kích hoạt thành công 100% tăng tốc phần cứng (Compositing, Rasterization, WebGL, WebGPU) trên macOS Sequoia 15.8 với Skia GaneshGL và Dual AMD FirePro D700. Số lần GPU crash: 0.

<p align="center">
  <img src="docs/images/chrome_gpu_status.png" alt="Chrome GPU Status" width="90%">
</p>

### 2. Phát Video YouTube 60fps Mượt Mà (Stats for Nerds)
Phát video siêu mượt, không rớt khung hình (0 dropped frames), màu sắc rực rỡ, không còn sọc bàn cờ, màn hình xanh hay nhấp nháy thanh tìm kiếm.

<p align="center">
  <img src="docs/images/youtube_stats_for_nerds.png" alt="YouTube Stats for Nerds" width="90%">
</p>

### 3. Cấu Hình Thiết Bị Thử Nghiệm
Kiểm thử thực tế trên Mac Pro 6,1 (Late 2013 "Thùng rác") chạy macOS Sequoia 15.8 qua OpenCore Legacy Patcher với card đồ họa kép AMD FirePro D700.

<p align="center">
  <img src="docs/images/macpro_specs.png" alt="Mac Pro Specifications" width="60%">
</p>

### 4. Phiên Bản Đã Kiểm Thử Hoạt Động (`chrome://settings/help`)
Đã kiểm thử thực tế và hoạt động hoàn hảo trên **Google Chrome 153.0.8010.53 (Official Build) (x86_64)**, đảm bảo ổn định xuyên suốt các bản cập nhật mới.

<p align="center">
  <img src="docs/images/chrome_version_tested.png" alt="Google Chrome Phiên bản 153 Đã kiểm thử" width="80%">
</p>

### 5. Khôi Phục Tăng Tốc Đồ Họa Trên Helium Browser (`helium://gpu`)
Kích hoạt thành công tăng tốc phần cứng 100% trên Helium Browser (Compositing, ANGLE OpenGL, WebGL, WebGPU, GaneshGL) trên macOS Sequoia.

<p align="center">
  <img src="docs/images/helium_gpu_status.png" alt="Helium GPU Status" width="90%">
</p>

---

## 🔬 Chi Tiết Kỹ Thuật & Nguyên Lý Khắc Phục (Technical Deep Dive)

### 1. Phá bỏ rào cản cấm ANGLE OpenGL (Binary Patching)
Script [`auto_patch_chrome.py`](auto_patch_chrome.py) quét mẫu byte nhị phân (Pattern Scanning) trên file `Google Chrome Framework` và áp dụng 8 bản vá:

| STT | Vị trí hàm Chromium | Chuỗi Byte Gốc | Chuỗi Byte Sau Khi Vá | Tác dụng |
| :--- | :--- | :--- | :--- | :--- |
| **Patch 1** | `GetAllowedGLImplementation` | `84 c0 74 0f ...` | `84 c0 90 90 ...` | NOP bỏ lệnh cấm kích hoạt ANGLE OpenGL trên macOS. |
| **Patch 2** | `GetDisplayInitializationParams` | `84 c0 0f 85 06 06 00 00 ...` | `84 c0 e9 07 06 00 00 90 ...` | Vượt qua bước kiểm tra `supports_angle_opengl` thất bại. |
| **Patch 3** | `InitializeGpuModes` | `c7 45 ac 03 00 00 00` | `c7 45 ac 01 00 00 00` | Ép buộc fallback về `GpuMode::HARDWARE_GL` (giá trị `1`) thay vì `DISABLED` (`3`). |
| **Patch 4** | `GpuMain` Seatbelt Sandbox | `85 c0 0f 84 ed 00 00 00` | `85 c0 90 90 90 90 90 90` | NOP bỏ lệnh abort `CHECK(Seatbelt::IsSandboxed())` khi gọi CGL. |
| **Patch 5** | `IOSurfaceImageBackingFactory` | `48 8d b5 78 ... 89 44 24 10` | `48 8d b5 78 ... 41 b8 f5 84 00 00` | Gán target texture `GL_TEXTURE_RECTANGLE` (`0x84f5`) cho IOSurface. |
| **Patch 6** | `ScopedEGLSurfaceIOSurface::ValidateTarget` | `55 48 89 e5 41 56 ...` | `b0 01 c3 90 ...` | Patch hàm luôn trả về `true` (`mov al, 1; ret`). |
| **Patch 7** | `IOSurfaceImageBacking` constructor | `8b 45 d0 89 83 88 01 00 00` | `c7 83 88 01 00 00 f5 84 00 00` | Ép `gl_target_ = 0x84f5` cho mọi backing IOSurface. |
| **Patch 8** | `CreateDesktopCaptureDeviceMac` | `55 48 89 e5 41 56 53 83 3f 01 ...` | `31 c0 c3 ...` | Ép hàm trả về `nullptr` (`xor eax, eax; ret`), chuyển sang bộ bắt hình CPU chuẩn của WebRTC, loại bỏ triệt để lỗi rách hình / màn hình xanh khi chia sẻ màn hình. |

---

### 2. Bộ nạp trung gian điều hướng đồ họa (`chrome_main.c`)
Thay thế nhị phân gốc `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` bằng một launcher C native biên dịch bằng Clang. Launcher này nạp động `Google Chrome Framework` qua `dlopen` và kích hoạt hàm `ChromeMain` với các cờ tối ưu:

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

#### Giải thích cơ chế từng cờ:
* `--disable-zero-copy`, `--ui-disable-zero-copy`, `--disable-gpu-memory-buffer-compositor-resources`: Chuyển cơ chế dựng hình từ **Zero-Copy** sang **One-Copy Rasterization**. Sử dụng texture chuẩn `GL_TEXTURE_2D` với tọa độ chuẩn hóa $[0.0, 1.0]$, **loại bỏ 100% các ô vuông đen rách hình**.
* `--disable-gpu-memory-buffer-video-frames`, `--disable-features=MediaGmbVideoFramePoolMappableSI`, `--disable-accelerated-video-decode`: Giải mã video AV1/VP9 ổn định trên CPU rồi đẩy trực tiếp khung hình YUV lên texture chuẩn, **chấm dứt hoàn toàn lỗi màn hình xanh video YouTube**.
* `--disable-video-capture-use-gpu-memory-buffer`: Tắt bộ đệm GPU Memory Buffer trong luồng bắt hình webcam AVFoundation (`VideoCaptureDeviceAVFoundation`), ép khung hình sao chép trực tiếp qua bộ nhớ RAM CPU (`processPixelBufferPlanes`) rồi nạp lên texture `GL_TEXTURE_2D` chuẩn, **loại bỏ triệt để lỗi rách hình / màn hình xanh lá cây khi xem trước webcam** (trên `webcamtests.com`, Google Meet, Zoom...).
* `ScreenCaptureKitMacScreen,kScreenCaptureKitMacScreen,ScreenCaptureKitDeviceMac` (trong `--disable-features`) & **Patch 8**: Vô hiệu hóa backend ScreenCaptureKit và chuyển `CreateDesktopCaptureDeviceMac` về `nullptr` bằng Patch 8, đưa Chromium quay về pipeline chuẩn `DesktopCaptureDevice::Create` (bắt hình vào RAM CPU), **chấm dứt hoàn toàn hiện tượng méo tỉ lệ khung hình (stride) và màn hình xanh khi chia sẻ toàn bộ màn hình**.
* `--disable-accelerated-2d-canvas`: Ép thẻ `<canvas>` 2D của YouTube Ambient Mode chạy trên RAM CPU Skia, **xóa sạch 100% rác bộ đệm thumbnail cũ rò rỉ sau lưng video** mà không làm ảnh hưởng đến GPU 3D/Compositor.
* `--disable-partial-raster`: Ép buộc vẽ nguyên vẹn toàn bộ tile mỗi khi có khung hình thay đổi, **loại bỏ hoàn toàn lỗi nhấp nháy / chớp sáng nền cạnh nút Search** khi rê chuột xem preview video.

### Cách khắc phục tạm thời: Lỗi nhấp nháy thanh trên cùng trên YouTube Shorts ([#25](https://github.com/khoinguyen88kt/chrome-macpro-gpu-patch/issues/25))

Nếu bạn vẫn gặp hiện tượng lỗi hiển thị / nhấp nháy ở thanh tiêu đề YouTube khi xem trước Shorts, nguyên nhân đến từ hiệu ứng CSS `backdrop-filter` trên lớp kính mờ (`frosted-glass`) của YouTube. Bạn có thể tắt riêng hiệu ứng này bằng **uBlock Origin** (cảm ơn [@stas-sl](https://github.com/stas-sl)):

1. Mở **uBlock Origin** → **Bảng điều khiển (Dashboard)** → **Bộ lọc của tôi (My filters)**.
2. Thêm dòng sau rồi nhấn **Áp dụng thay đổi (Apply changes)**:
   ```text
   www.youtube.com###frosted-glass.with-chipbar.ytd-app:style(backdrop-filter: none !important;)
   ```

---

## 🔄 Khi Google Chrome Cập Nhật Thì Sao?

### Trả lời: **RẤT ĐƠN GIẢN VÀ HOÀN TOÀN TỰ ĐỘNG!**

1. **Cơ chế quét mẫu thông minh (Pattern Scanning)**:
   * Script không dựa vào địa chỉ bộ nhớ cố định (hardcoded offsets). Khi Chrome cập nhật các bản vá (ví dụ `153.0.x` lên bản tiếp theo), các hàm assembly cốt lõi của Chromium vẫn giữ nguyên cấu trúc opcode.
   * Script sẽ tự động tìm đúng vị trí mới và hoàn tất vá chỉ sau **2–3 giây**.
2. **Cách vá lại sau khi Chrome tự update**:
   Mở Terminal và chạy lại 1 lệnh duy nhất:
   ```bash
   python3 auto_patch_chrome.py
   ```
3. **(Khuyên dùng) Khóa tự động cập nhật ngầm**:
   Nếu bạn muốn duy trì sự ổn định tối đa và chỉ cập nhật khi cần, hãy tắt tính năng tự update ngầm của Google Keystone:
   ```bash
   defaults write com.google.Keystone.Agent checkInterval 0
   ```
   *(Để mở lại cập nhật tự động khi cần: `defaults delete com.google.Keystone.Agent checkInterval`).*

---

## ⚖️ Các Đánh đổi Đã biết

Bản vá hoạt động hiệu quả, nhưng không phải là miễn phí. Phần này ghi lại các chi phí đi kèm để bạn có thể quyết định một cách chủ động.

### Chữ ký mã (Code signature)

Dự án sử dụng hai chiến lược khác nhau, với hệ quả khác nhau.

**Trình duyệt (Chrome / Brave / Opera / Helium)** — binary của framework bị sửa đổi và toàn bộ bundle được ký lại bằng chứng chỉ `LocalCodeSigner` được tạo cục bộ (`codesign --force --deep`). Điều này thay thế Developer ID của nhà cung cấp bằng một danh tính không có Team ID và không mang theo entitlements.

**Ứng dụng Electron (chỉ khi người dùng chủ động chọn)** — wrapper khởi chạy không sửa đổi hay ký lại bất kỳ binary nào. Tệp thực thi gốc được giữ nguyên dưới tên `<name>.real` và wrapper dùng `exec` để gọi nó, nên **tiến trình đang chạy vẫn giữ chữ ký của nhà cung cấp**, đồng thời Keychain ACL và entitlements vẫn được thỏa mãn. Tuy nhiên con dấu bundle vẫn bị phá vỡ (`CFBundleExecutable` giờ là một shell script), nên `codesign --verify` trên `.app` sẽ thất bại.

Trong cả hai trường hợp, kiểm tra toàn vẹn của Gatekeeper chỉ diễn ra ở **lần khởi chạy đầu tiên**, nên ứng dụng đã từng chạy sẽ tiếp tục chạy. Một bản sao **bị cách ly lại** — tải mới, AirDrop, Migration Assistant, khôi phục từ backup — có thể bị từ chối. Trên Sequoia, thao tác Control-click để bỏ qua đã bị loại bỏ; hãy dùng System Settings → Privacy & Security → *Open Anyway*.

### Keychain và mật khẩu đã lưu

Việc ký lại trình duyệt làm thay đổi danh tính mã của nó, trong khi Keychain ACL của macOS lại gắn với danh tính đó.

**Quan trọng nhất: khóa "Safe Storage" của Chrome.** Chrome mã hóa mật khẩu và cookie đã lưu bằng một khóa nằm trong login Keychain, được bảo vệ bởi designated requirement của Chrome. Sau khi ký lại, Chrome có thể không đọc được khóa này — hãy dự kiến một hộp thoại xin quyền Keychain ở lần khởi chạy kế tiếp, và trong một số trường hợp khóa sẽ được tạo lại, khiến các mật khẩu đã lưu trước đó không thể giải mã.

**Hãy sao lưu hoặc xuất mật khẩu đã lưu trước khi vá một trình duyệt mà bạn dùng để lưu thông tin đăng nhập.**

Chiến lược wrapper cho Electron không gặp vấn đề này — đó chính là lý do nó được dùng ở đó.

### Quyền riêng tư TCC

Các quyền truy cập Camera, Microphone và Ghi màn hình được gắn chặt với chữ ký mã (cryptographic code signature) của ứng dụng. Khi trình duyệt được ký lại với `LocalCodeSigner`, macOS sẽ vô hiệu hóa các quyền cấp trước đó vốn gắn liền với Developer ID ban đầu của nhà phát triển. Trên các phiên bản macOS hiện đại (Sequoia, Sonoma, Ventura), macOS có thể âm thầm chặn (suppress) các hộp thoại hỏi cấp quyền Camera/Microphone đối với các file nhị phân tự ký cục bộ (`Policy disallows prompt`).

*Lưu ý đối với quyền Ghi màn hình:* Quyền ghi màn hình (`kTCCServiceScreenCapture`) sử dụng bộ chọn giao diện gốc `ScreenCaptureKit` của macOS, sẽ hiển thị hộp thoại xin cấp quyền bình thường ở lần sử dụng đầu tiên và có thể phê duyệt trực tiếp trong Cài đặt hệ thống (System Settings).

**Công cụ cấp quyền tùy chọn (`--fix-permissions`):**
Nhằm đảm bảo an toàn tuyệt đối và tránh can thiệp vào file hệ thống trong quá trình vá thông thường, patcher cung cấp một tùy chọn chủ động riêng:
```bash
python3 patch.py chrome --fix-permissions   # Dành cho riêng Google Chrome
python3 patch.py --fix-permissions          # Dành cho tất cả trình duyệt đã cài đặt
```
Khi thực thi:
1. Hiển thị thông báo và yêu cầu người dùng xác nhận rõ ràng (`[y/N]`, hoặc cờ `-y` / `--yes` khi tự động hóa).
2. Tự động tạo bản sao lưu an toàn cho cơ sở dữ liệu TCC (`~/Library/Application Support/com.apple.TCC/TCC.db.bak_<timestamp>`).
3. Tự động biên dịch mã yêu cầu (designated requirement) cho ứng dụng đã ký và cấp quyền `kTCCServiceCamera` cùng `kTCCServiceMicrophone` vào cơ sở dữ liệu người dùng mà không cần quyền `sudo`.
4. Khởi động lại daemon `tccd` để các thay đổi có hiệu lực ngay lập tức.

### Hiệu năng kết xuất

Trình khởi chạy tiêm thêm các cờ ngoài `--use-angle=gl`, và một số cờ đánh đổi hiệu năng để lấy sự ổn định:

| Cờ | Chi phí |
|---|---|
| `--disable-accelerated-video-decode` | Video được giải mã bằng CPU. Trên các CPU Xeon đời cũ, video độ phân giải cao có thể bị rớt khung hình. |
| `--disable-zero-copy`, `--ui-disable-zero-copy` | Thêm các thao tác sao chép texture mỗi khung hình; tăng băng thông bộ nhớ. |
| `--disable-gpu-memory-buffer-compositor-resources`, `--disable-gpu-memory-buffer-video-frames` | Thêm thao tác sao chép trong đường compositor và video. |
| `--disable-video-capture-use-gpu-memory-buffer` | Khung hình camera được sao chép vào bộ nhớ CPU trước khi nạp texture; loại bỏ lỗi màn hình xanh webcam. |
| `--disable-accelerated-2d-canvas` | Canvas 2D được rasterize bằng CPU. |
| `--disable-partial-raster` | Rasterize lại toàn bộ tile thay vì cập nhật từng phần. |
| `--disable-features=SkiaGraphite` | Quay về đường raster Ganesh. |
| `--ignore-gpu-blocklist` | Bỏ qua danh sách loại trừ phần cứng của chính Chromium, kể cả những mục tồn tại vì lý do chính đáng. |

Đây là sự đánh đổi có chủ đích: chính các biện pháp này giúp tránh lỗi hiển thị và treo GPU trên phần cứng GCN 1.0. Tuy vậy, cần biết rằng kết quả không tương đương với một trình duyệt chưa vá chạy trên phần cứng được hỗ trợ.

### Giới hạn phiên bản Chromium

Việc khôi phục backend GL phụ thuộc vào việc vá `GetAllowedGLImplementations()`, với các mẫu byte được kiểm chứng trên **M152–M153**. Các milestone mới hơn có thể làm thay đổi mã đã biên dịch; trình vá sẽ báo milestone phát hiện được và cảnh báo khi nằm ngoài phạm vi đã kiểm chứng. Xem phần Tổng quan để biết lịch sử milestone đầy đủ.

### Hoàn tác

Mọi bản vá đều có thể hoàn tác:

```bash
python3 patch.py --restore all          # trình duyệt
python3 patch.py vscode --restore       # ứng dụng Electron (mục tiêu opt-in)
./uninstall.sh                          # gỡ hoàn toàn (tắt LaunchAgent + khôi phục tất cả + dọn backup)
```

Trình duyệt được khôi phục từ bản sao lưu theo từng phiên bản; ứng dụng Electron được khôi phục bằng cách đưa `<name>.real` về vị trí cũ. Lưu ý rằng `--restore` / `uninstall.sh` ký lại app bằng `LocalCodeSigner`; để lấy lại chữ ký chính chủ (tránh hỏi Keychain khi update), hãy tải bản `.dmg` mới nhất cài đè vào `/Applications/` (**Replace**). Nếu một bundle vì bất kỳ lý do gì không khởi chạy được, cài đặt lại ứng dụng từ nhà cung cấp luôn là cách khôi phục sạch sẽ — dự án này không thực hiện bất kỳ thay đổi nào ở mức hệ thống.

## 📂 Cấu Trúc Thư Mục Repository

```
chrome-macpro-gpu-patch/
├── patch.py                        # Điểm vào chính (CLI hợp nhất vá đa trình duyệt)
├── auto_patch_chrome.py            # Wrapper tương thích ngược cho LaunchAgent Chrome
├── patchers/                       # Thư mục module hóa từng trình duyệt và ứng dụng Electron
│   ├── __init__.py                 # Danh bạ đăng ký các trình duyệt và app hỗ trợ
│   ├── base.py                     # Engine BaseBrowserPatcher cốt lõi (ký số, backup, logic vá)
│   ├── chrome.py                   # Module vá riêng cho Google Chrome (7 patterns)
│   ├── brave.py                    # Brave Browser patcher module (7 patterns)
│   ├── opera.py                    # Module vá riêng cho Opera Browser (5 patterns + dylib inject)
│   ├── helium.py                   # Module vá riêng cho Helium Browser (7 patterns + GL factory bypass)
│   ├── thorium.py                  # Module vá riêng cho Thorium Browser (GPU cũ trên CPU AVX2)
│   ├── edge.py                     # Module vá riêng cho Microsoft Edge (strip CSFlags + pattern Edge 159+)
│   ├── yandex.py                   # Module opt-in vá Yandex Browser (ANGLE link tĩnh)
│   └── electron/                   # Module vá ứng dụng Electron
│       ├── __init__.py
│       ├── base.py                 # Engine BaseElectronPatcher cốt lõi (wrapper shim, bảo toàn chữ ký)
│       └── vscode.py               # Module vá & tự động cập nhật Visual Studio Code
├── chrome_main.c                   # Bộ nạp Native C Launcher của Google Chrome
├── brave_main.c                    # Bộ nạp Native C Launcher của Brave Browser
├── opera_main.c                    # Bộ nạp Native C Launcher của Opera Browser
├── helium_main.c                   # Bộ nạp Native C Launcher của Helium Browser
├── thorium_main.c                  # Bộ nạp Native C Launcher của Thorium Browser
├── yandex_main.c                   # Bộ nạp Native C Launcher của Yandex Browser
├── update_vscode.sh                # Script tự động cập nhật Visual Studio Code
├── setup_certificate.sh            # Script tự động tạo chứng thư số LocalCodeSigner vào Keychain
├── angle_dylibs/                   # Thư mục chứa dylib ANGLE sạch (libEGL.dylib, libGLESv2.dylib)
├── install_auto_patch_service.sh   # Cài đặt dịch vụ chạy ngầm LaunchAgent
├── uninstall_auto_patch_service.sh # Gỡ bỏ dịch vụ chạy ngầm LaunchAgent
├── docs/images/                    # Hình ảnh kiểm thử và tư liệu minh họa
├── .gitignore                      # Bỏ qua các file rác và file nhị phân tạm
└── LICENSE                         # Giấy phép mã nguồn mở MIT
```

---

## 👥 Người Đóng Góp & Lời Cảm Ơn

Xin gửi lời cảm ơn chân thành đến các thành viên cộng đồng đã đóng góp mã nguồn, tài liệu, nghiên cứu và thử nghiệm thực tế cho dự án!

- **[@wolffcatskyy](https://github.com/wolffcatskyy)** — Nhận diện & báo cáo Chromium milestone, phân tích lịch sử milestone, tài liệu Các Đánh đổi Đã biết (Known Tradeoffs) và phản biện kiến trúc.
- **[@Kayn2106](https://github.com/Kayn2106)** — Đề xuất hỗ trợ Helium Browser, thử nghiệm thực tế trên MacBook Pro 11,4 và kiểm chứng lỗi.
- **[@duyn1412](https://github.com/duyn1412)** — Hỗ trợ Figma Desktop (Electron 44 / Chromium M152), launcher C native (`figma_main.c`) tương thích Keychain & N-API, và thử nghiệm thực tế trên iMac 14,2 (NVIDIA GeForce GTX 775M 2GB).
- **[@MuntasirMalek](https://github.com/MuntasirMalek)** — Dịch vụ LaunchAgent độc lập, theo dõi thoát app bằng `kqueue`, khóa `flock`/`SIGUSR1` và cache fingerprint nhanh.
- **[@skobec](https://github.com/skobec)** — Patcher opt-in cho Yandex Browser (Chromium M154, ANGLE link tĩnh) và launcher (`patchers/yandex.py`, `yandex_main.c`).
- **[@cristo-rabani](https://github.com/cristo-rabani)** — Báo cáo nguyên nhân gốc lỗi Patch 3 trên Opera 141 / Chromium 158.
- **[@bradbbot](https://github.com/bradbbot)** — Báo cáo và xác minh lỗi Google Lens overlay trên Intel HD Graphics 6000.
- **[@h2559](https://github.com/h2559)** — Phân tích dry-run và đề xuất hỗ trợ Microsoft Edge 159.
- **[@stas-sl](https://github.com/stas-sl)** — Đóng góp filter uBlock Origin khắc phục tạm thời lỗi nhấp nháy thanh frosted-glass trên YouTube Shorts (#25).

---

## 📄 Bản Quyền & Giấy Phép (License)

Dự án được phân phối dưới giấy phép **MIT License**. Bạn hoàn toàn có quyền sử dụng, sửa đổi và phân phối lại cho cộng đồng người dùng macOS chạy Mac cũ và OpenCore Legacy Patcher.

---

## ⚖️ Tuyên Bố Từ Chối Trách Nhiệm (Disclaimer)

* Đây là một dự án nghiên cứu mã nguồn mở phi lợi nhuận độc lập của cộng đồng, được tạo ra với mục đích duy nhất là khôi phục khả năng tương thích phần cứng và tăng tốc đồ họa cho các dòng máy Mac đời cũ chạy phiên bản macOS mới thông qua OpenCore Legacy Patcher.
* Dự án này **không liên kết, không được tài trợ, ủy quyền hoặc bảo trợ bởi** Google LLC, Alphabet Inc., Apple Inc. hay bất kỳ công ty con nào của họ.
* **Google Chrome** là nhãn hiệu đã đăng ký của Google LLC. **macOS**, **Mac Pro**, và **Metal** là các nhãn hiệu đã đăng ký của Apple Inc.
* Toàn bộ thao tác chỉnh sửa đều được thực hiện cục bộ trên máy tính cá nhân của người dùng. Repository này không lưu trữ, phân phối lại hoặc chia sẻ bất kỳ file nhị phân có bản quyền độc quyền nào của Google Chrome hoặc Apple.
* Phần mềm và các đoạn mã trong dự án được cung cấp theo nguyên tắc **"nguyên trạng" (as-is)**, không đi kèm bất kỳ cam kết hay bảo đảm nào, theo đúng quy định của giấy phép [MIT License](LICENSE). Người dùng tự chịu trách nhiệm khi áp dụng các thay đổi này trên hệ thống của mình.

