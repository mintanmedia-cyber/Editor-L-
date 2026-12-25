# Editor Lỏ v3.1: AI Auto-Editor for CapCut & Final Cut Pro

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### Overview: AI Auto-Editor for CapCut & Final Cut Pro
**Editor Lo** is an automated post-production assistant built to take over 70-80% of repetitive video editing work: from scanning raw footage, filtering shaky or bad takes, transcribing dialogue, cutting silences, and balancing audio, to placing B-Roll, peak-aligned SFX, and word-level Karaoke subtitles. Instead of rendering a locked video file that is hard to tweak, Editor Lo exports clean native project files so you can open and fine-tune immediately in **CapCut Desktop** or **Final Cut Pro**.

### What's New in v3.1 (Open-Source Editorial Engine Upgrades + Smart UI/UX Overhaul, Original Color Palette Preserved)
- **Auto-Editor Breath Margins & OpenCV Shot Boundary Detection (`Engine/vad_and_scenes.py`):**
  - Automatically applies natural `160ms` pre-roll and `180ms` post-roll breath margins around Whisper speech segments and merges close gaps (`<220ms`) so cuts never clip the first or last syllable.
  - Detects natural camera/scene changes on long clips (`>= 30s`) via OpenCV HSV histogram correlation (`detected_shots_ms`) so the AI Director cuts cleanly on real visual beats.
- **Face-Tracked 9:16 Auto-Reframe (`Engine/vad_and_scenes.py` -> `Engine/pro_tools.py` -> `Engine/capcut_engine.py`):**
  - Uses bundled OpenCV Haar cascades to locate the active speaker's face when extracting 16:9 -> 9:16 Highlights, automatically setting `crop_x_norm` and `transform_x` so the subject stays centered without external dependencies.
- **Word-Level Karaoke Captions (`Engine/vad_and_scenes.py` -> `Engine/capcut_engine.py` / `Engine/fcpxml_engine.py`):**
  - Breaks captions into punchy 2-4 word Karaoke chunks synced to Whisper word timestamps so viewers read effortlessly on Shorts, Reels, and TikTok.
- **Scene Lock Protection (`🔒`):**
  - Click any clip on the new 3-Lane Mini-Timeline or Storyboard to lock it (`locked: true`). Locked scenes are strictly protected from **Tidy Up**, **QC Gate** trimming/removal, and external **MCP** edits.
- **Built-in Pure-Python MCP Server (`Engine/mcp_server.py`):**
  - Zero-dependency JSON-RPC 2.0 MCP server over stdio exposing 7 timeline tools (`get_active_project`, `list_segments`, `lock_segment`, `trim_segment`, `delete_segment`, `update_subtitle`, `run_qc_gate`) so Claude Desktop, Cursor, or Antigravity can edit your active timeline directly. One-click config copy + `↻ MCP` reload right in the UI.
- **Smart UI/UX Overhaul (100% Original Dark & Light Palette Preserved):**
  - Collapsible hardware pill (`⚡ Máy`) for a cleaner topbar, **AI Edit Receipt** summarizing every AI cut/B-Roll/SFX/QC decision, interactive **Visual 3-Lane Mini-Timeline** (A-Roll / B-Roll / Text+SFX), and **Pro Tools 4-Pill Smart Category Filter** (`Tất cả`, `Âm thanh & SFX`, `Màu & 9:16`, `Xuất & AI`).

### Core Highlights
- **2-Pass Multimodal AI Director + 480p Video Proxy (`Engine/gemini_director_v3.py`):** Real Google AI Studio model ranking (Latest Pro -> Flash -> Flash-Lite), Pass 1 Contact Sheet Shot Logger (`shot_log_v3.json`), compact `<= 24 MB` 480p 3fps H.264+AAC proxy streamed to Gemini File API, Visual Judge V2, and Deterministic Editorial QC Gate.
- **Flexible Native Project Export (No Software Lock-In):** Generates CapCut drafts directly with full A-Roll, B-Roll, peak-aligned SFX, subtitles, Vietnamese fonts, and LUTs; includes a dedicated **Editor Lo FCP** edition on macOS (available on branch [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) that outputs Apple FCPXML v1.10 following Magnetic Timeline structure and opens straight into Final Cut Pro in 1 click. Also supports complete MP4 export (auto color balance, 30ms anti-pop fades) and `.XML` export for DaVinci Resolve / Premiere Pro.
- **Smart Peak-Aligned SFX Engine (`Engine/sfx_engine.py`):** Personal SFX library importer & auto-classifier, drop-in external `.zip` SFX packs (`Documents/CAedit_Data/SFX_Packs/`), `t - peak_ms` peak-aligned anchor across CapCut / FCP / MP4, anti-repeat context matching, and `tanh` soft limiter.
- **Background Post-Production Reliability Fixes (0 Tokens):** L/R Mic channel mismatch detection & auto-balance, optional <80Hz low-cut & YouTube -14 LUFS loudness normalization, dual-camera / external mic waveform sync with 3-point Audio Drift warning (Start, Middle, End), true recording timestamp sorting, and safe Windows `.cube` LUT path handling.
- **Cross-Device Support & Hot OTA Updates:** Windows & macOS CapCut edition (`main`), macOS Final Cut Pro edition (`finalcut` branch, installs side by side independently) with 1-click GitHub OTA updates, and Mobile edition (iOS / Android PWA + APK + offline HTML).

### Building & Running (macOS & Windows)
- **GitHub Actions Installers & Releases (Recommended):**
  - **Windows (`.exe` 1-Click Setup):** Workflow **Build Editor Lo v3.1 Windows RealCore (1-Click Setup)** publishes `EditorLo-v3.1.0-Windows-Setup.zip` (optional ARM64 build via `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v3.1 macOS RealCore** publishes `EditorLo-v3.1.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_macOS.command` on Apple Silicon & Intel). Build `.dmg` on demand via **Actions -> Run workflow** or locally on a Mac with `./scripts/build_macos.sh 3.1.0`.
  - **macOS Final Cut Pro (`finalcut` branch):** Publishes `EditorLo-FCP-v3.1.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_FCP_macOS.command`, or build `.dmg` locally with `./scripts/build_macos_fcp.sh 3.1.0`).
- **Quick Local Run (Dev Mode):**
  - **Windows:** Double-click `scripts/run_windows_dev.bat` (requires Python 3.11+).
  - **macOS:** Double-click `Run_EditorLo_macOS.command` (auto-installs bundled Vietnamese fonts `iCiel Panton` & `Oswald`, checks FFmpeg, sets up `.venv`, and launches Editor Lo v3.1).

---

## Tiếng Việt

### Editor Lỏ v3.1: Trợ lý AI dựng video tự động cho CapCut & Final Cut Pro
**Editor Lỏ** là công cụ hỗ trợ hậu kỳ tự động được xây dựng để gánh 70-80% các khâu lặp đi lặp lại khi dựng video: từ quét nguồn, lọc cảnh rung lỗi, bóc thoại, cắt im lặng, cân âm thanh cho đến xếp B-Roll, chèn SFX canh đỉnh và phụ đề Karaoke từng từ. Thay vì render ra một file video đóng kín khó chỉnh sửa, Editor Lỏ xuất thẳng dự án gốc sạch gọn để bạn mở lên tinh chỉnh ngay trên **CapCut Desktop** hoặc **Final Cut Pro**.

### Mới trong v3.1 (Nâng cấp Lõi dựng chuẩn Open-Source + Giao diện Smart UI/UX, giữ nguyên 100% bảng màu gốc)
- **Đệm hơi Auto-Editor & Tự phát hiện đổi góc OpenCV (`Engine/vad_and_scenes.py`):**
  - Tự thêm đệm hơi `160ms` đầu câu và `180ms` cuối câu quanh đoạn nói Whisper, đồng thời nối liền khoảng ngắt nhỏ (`<220ms`) để nhát cắt tự nhiên, không bao giờ cụt chữ đầu/cuối.
  - Tự phát hiện điểm chuyển cảnh trên các clip dài (`>= 30s`) bằng tương quan biểu đồ màu HSV của OpenCV (`detected_shots_ms`), giúp Đạo diễn AI cắt đúng nhịp hình thực tế.
- **Tự động khóa mặt khi cắt dọc 9:16 (`Engine/vad_and_scenes.py` -> `Engine/pro_tools.py` -> `Engine/capcut_engine.py`):**
  - Dùng OpenCV Haar Cascade có sẵn để dò vị trí khuôn mặt người nói khi trích Highlight 16:9 -> 9:16, tự tính `crop_x_norm` và `transform_x` giữ chủ thể luôn ngay giữa khung hình dọc mà không cần cài thêm thư viện ngoài.
- **Phụ đề Karaoke từng từ (`Engine/vad_and_scenes.py` -> `Engine/capcut_engine.py` / `Engine/fcpxml_engine.py`):**
  - Tách phụ đề thành từng cụm ngắn 2-4 từ bám sát mốc thời gian từng từ của Whisper, giúp video Shorts / Reels / TikTok dễ đọc và giữ chân người xem tốt hơn.
- **Khóa cảnh bảo vệ (`🔒 Scene Lock`):**
  - Bấm trực tiếp vào bất kỳ đoạn nào trên Mini-Timeline 3 làn hoặc Storyboard để khóa (`locked: true`). Đoạn đã khóa được bảo vệ tuyệt đối khỏi **Tidy Up**, bộ lọc cắt **QC Gate** và lệnh chỉnh sửa từ **MCP**.
- **MCP Server tích hợp sẵn bằng Python chuẩn (`Engine/mcp_server.py`):**
  - Máy chủ MCP chuẩn JSON-RPC 2.0 qua stdio không phụ thuộc thư viện ngoài, cung cấp 7 công cụ timeline (`get_active_project`, `list_segments`, `lock_segment`, `trim_segment`, `delete_segment`, `update_subtitle`, `run_qc_gate`) để Claude Desktop, Cursor hoặc Antigravity chỉnh sửa trực tiếp bản dựng hiện tại. Có sẵn nút sao chép cấu hình 1 chạm và nút `↻ MCP` nạp lại ngay trong app.
- **Nâng cấp Giao diện Smart UI/UX (giữ nguyên 100% bảng màu Tối/Sáng quen thuộc):**
  - Thu gọn thông số phần cứng thành nút `⚡ Máy` cho thanh trên thoáng sạch, thêm **Biên lai AI (AI Edit Receipt)** tóm tắt nhanh mọi quyết định cắt/B-Roll/SFX/QC, **Mini-Timeline 3 làn trực quan** (A-Roll / B-Roll / Chữ+SFX), và **thanh lọc 4 nhóm Công cụ Pro** (`Tất cả`, `Âm thanh & SFX`, `Màu & 9:16`, `Xuất & AI`).

### Những điểm cốt lõi
- **Đạo diễn AI Đa phương thức 2 vòng + Video Proxy 480p (`Engine/gemini_director_v3.py`):** Chọn chuẩn model Gemini thật (Pro mới nhất -> Flash -> Flash-Lite), Pass 1 Shot Logger trên tối đa 6 Contact Sheet (`shot_log_v3.json`), tự nén proxy 480p 3fps H.264+AAC `<= 24 MB` đẩy lên Gemini File API xem chuyển động và nghe thoại thật, Soi chéo Visual Judge V2 và bộ lọc Deterministic QC Gate.
- **Xuất dự án gốc linh hoạt, không khóa cứng phần mềm:** Tạo trực tiếp draft CapCut đầy đủ A-Roll, B-Roll, SFX canh đỉnh, phụ đề, font tiếng Việt và LUT; có riêng bản **Editor Lỏ FCP** trên macOS (ở nhánh [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) xuất chuẩn Apple FCPXML v1.10 đúng cấu trúc Magnetic Timeline và mở thẳng vào Library Final Cut Pro trong 1 chạm. Ngoài ra hỗ trợ xuất MP4 hoàn chỉnh (cân màu tự động, fade 30ms chống bụp tiếng) và `.XML` sang DaVinci Resolve / Premiere Pro.
- **Lõi SFX thông minh canh đỉnh Peak (`Engine/sfx_engine.py`):** Trình nhập & phân loại kho SFX cá nhân, tự nhận gói `.zip` thả ngoài (`Documents/CAedit_Data/SFX_Packs/`), canh đỉnh sóng âm `t - peak_ms` trên cả CapCut / Final Cut Pro / MP4, chống lặp ngữ cảnh và trộn stem `tanh` soft limiter.
- **Tự xử lý lỗi kỹ thuật hậu kỳ chạy ngầm (0 token):** Tự phát hiện và cân đều 2 tai các clip bị lệch kênh Mic Trái/Phải, tùy chọn lọc ồn trầm <80Hz & chuẩn âm YouTube -14 LUFS, đồng bộ sóng âm 2 góc máy / mic rời kèm cảnh báo trôi nhịp **Audio Drift** 3 mốc Đầu-Giữa-Cuối, sắp xếp clip theo giờ quay thật và xử lý an toàn đường dẫn LUT `.cube` trên Windows.
- **Chạy đa thiết bị, cập nhật nóng không cần cài lại:** Hỗ trợ Windows, MacBook (bản CapCut ở nhánh `main` và bản Final Cut Pro ở nhánh `finalcut` cài song song độc lập) với nút Cập nhật OTA 1 chạm từ GitHub, và bản Điện thoại (iOS / Android) chạy dạng Web App (PWA) qua GitHub Pages tự cập nhật trong 2 giây kèm bản APK Android và HTML chạy ngoại tuyến.

Editor Lỏ v3.1 phù hợp cho creator, reviewer, chủ tiệm/salon và dân quay dựng muốn rút ngắn tối đa thời gian sơ dựng để tập trung vào khâu sáng tạo, kéo màu và hoàn thiện cuối cùng.

### Cách build & chạy (macOS & Windows)
- **Tải bộ cài build sẵn từ GitHub Actions / Releases (Khuyên dùng):**
  - **Windows (1-Click Setup `.exe`):** Workflow **Build Editor Lo v3.1 Windows RealCore (1-Click Setup)** xuất gói `EditorLo-v3.1.0-Windows-Setup.zip` (có tùy chọn build thêm bản ARM64 Snapdragon khi chạy `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v3.1 macOS RealCore** tự động xuất gói `EditorLo-v3.1.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_macOS.command` trên cả Apple Silicon & Intel). Khi cần file `.dmg`, có thể bấm **Actions -> Run workflow** hoặc chạy `./scripts/build_macos.sh 3.1.0` trực tiếp trên máy Mac.
  - **macOS Final Cut Pro (nhánh `finalcut`):** Xuất gói `EditorLo-FCP-v3.1.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_FCP_macOS.command`, hoặc đóng `.dmg` trực tiếp trên Mac bằng `./scripts/build_macos_fcp.sh 3.1.0`).
- **Chạy trực tiếp từ mã nguồn (Chế độ Dev):**
  - **Windows:** Nháy đúp `scripts/run_windows_dev.bat` (yêu cầu Python 3.11+).
  - **macOS:** Nháy đúp `Run_EditorLo_macOS.command` (tự cài bộ font tiếng Việt `iCiel Panton` & `Oswald`, kiểm tra FFmpeg, tạo `.venv` và khởi chạy Editor Lỏ v3.1).
