# Editor Lỏ v2.9: AI Auto-Editor for CapCut & Final Cut Pro

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### Overview: AI Auto-Editor for CapCut & Final Cut Pro
**Editor Lo** is an automated post-production assistant built to take over 70-80% of repetitive video editing work: from scanning raw footage, filtering shaky or bad takes, transcribing dialogue, cutting silences, and balancing audio, to placing B-Roll, peak-aligned SFX, and subtitles. Instead of rendering a locked video file that is hard to tweak, Editor Lo exports clean native project files so you can open and fine-tune immediately in **CapCut Desktop** or **Final Cut Pro**.

### What's New in v2.9 (Smart Peak-Aligned SFX Engine, 100% of v2.8 Preserved)
- **Personal SFX Library Importer & Auto-Classifier (`Engine/sfx_engine.py`):**
  - Import entire folders or individual audio files (WAV, MP3, M4A, FLAC, AAC, OGG) directly from **Pro Tools -> Section 9**.
  - Automatically splits sound clips on silence (>= 360ms), skips long music/voice files (> 8s), deduplicates via SHA-256 hash, measures waveform peak timing (`peak`), and classifies motion categories (`whoosh`, `impact`, `word`, `mechanical`, `buildup`, `cinematic`, `typing`, `count`, `clock`).
- **Drop-In External `.zip` SFX Packs (`Documents/CAedit_Data/SFX_Packs/`):**
  - Keeps the repository clean of unverified third-party audio. Drop any `.zip` SFX pack (supports `Auto-SFX-AMANFX-01.zip`, `Auto-SFX-60.zip`, or your own WAV `.zip` collections) into `SFX_Packs` for instant auto-indexing and use.
- **Peak-Aligned Anchor + Context Matching + Anti-Repeat + Soft Limiter:**
  - Automatically offsets each SFX clip start to `t - peak_ms` so whooshes, risers, and impacts hit the exact visual cut on **CapCut Desktop**, **Final Cut Pro** (Connected Lane `-2`, `audioRole="effects"`), and **MP4 Export**.
  - Mixes a clean 44.1kHz `SFX.wav` stem with edge fades and a `tanh` soft limiter to prevent clipping during MP4 export.

### Core Highlights
- **Flexible Native Project Export (No Software Lock-In):** Generates CapCut drafts directly with full A-Roll, B-Roll, peak-aligned SFX, subtitles, Vietnamese fonts, and LUTs; includes a dedicated **Editor Lo FCP** edition on macOS (available on branch [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) that outputs Apple FCPXML v1.10 following Magnetic Timeline structure and opens straight into Final Cut Pro in 1 click. Also supports complete MP4 export (auto color balance, 30ms anti-pop fades) and `.XML` export for DaVinci Resolve / Premiere Pro.
- **Lightweight Hybrid Local + Cloud Architecture (Adapts to Your Style):** Heavy processing (source scanning, local Whisper transcription with custom dictionary, B-Roll scoring, Contact Sheet generation) runs locally before sending compact payloads to Gemini (3.8 Flash / Gemini 4). Includes optional **Judge Cross-Check (Pass 2)** and **Per-Cut Reverse Learning** (locks habits after >= 2 projects).
- **Background Post-Production Reliability Fixes (0 Tokens):** L/R Mic channel mismatch detection & auto-balance, optional <80Hz low-cut & YouTube -14 LUFS loudness normalization, dual-camera / external mic waveform sync with 3-point Audio Drift warning (Start, Middle, End), true recording timestamp sorting, and safe Windows `.cube` LUT path handling.
- **Full Multi-Channel Toolkit & 1-Click Automation:** 5 built-in themes (Review, Vlog, Recap, Food, Beauty & Salon), Beat-Sync Auto Cut, 16:9 -> 9:16 Highlight extraction, YouTube Publish Pack (00:00 Chapters, title, description, hashtags), Quick Command / Voice bar, reference image tagging, Top B-Roll Quick Picker, Storyboard + Tidy up, and 1-Click Auto Chain ready for Skydive.
- **Cross-Device Support & Hot OTA Updates:** Windows & macOS CapCut edition (`main`), macOS Final Cut Pro edition (`finalcut` branch, installs side by side independently) with 1-click GitHub OTA updates, and Mobile edition (iOS / Android PWA + APK/IPA + offline HTML).

### Building & Running (macOS & Windows)
- **GitHub Actions Installers & Releases (Recommended):**
  - **Windows (`.exe` 1-Click Setup):** Workflow **Build Editor Lo v2.9 Windows RealCore (1-Click Setup)** publishes `EditorLo-v2.9.0-Windows-Setup.zip` (optional ARM64 build via `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v2.9 macOS RealCore** publishes `EditorLo-v2.9.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_macOS.command` on Apple Silicon & Intel). Build `.dmg` on demand via **Actions -> Run workflow** or locally on a Mac with `./scripts/build_macos.sh 2.9.0`.
  - **macOS Final Cut Pro (`finalcut` branch):** Publishes `EditorLo-FCP-v2.9.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_FCP_macOS.command`, or build `.dmg` locally with `./scripts/build_macos_fcp.sh 2.9.0`).
- **Quick Local Run (Dev Mode):**
  - **Windows:** Double-click `scripts/run_windows_dev.bat` (requires Python 3.11+).
  - **macOS:** Double-click `Run_EditorLo_macOS.command` (auto-installs bundled Vietnamese fonts `iCiel Panton` & `Oswald`, checks FFmpeg, sets up `.venv`, and launches Editor Lo v2.9).

---

## Tiếng Việt

### Editor Lỏ v2.9: Trợ lý AI dựng video tự động cho CapCut & Final Cut Pro
**Editor Lỏ** là công cụ hỗ trợ hậu kỳ tự động được xây dựng để gánh 70-80% các khâu lặp đi lặp lại khi dựng video: từ quét nguồn, lọc cảnh rung lỗi, bóc thoại, cắt im lặng, cân âm thanh cho đến xếp B-Roll, chèn SFX canh đỉnh và phụ đề. Thay vì render ra một file video đóng kín khó chỉnh sửa, Editor Lỏ xuất thẳng dự án gốc sạch gọn để bạn mở lên tinh chỉnh ngay trên **CapCut Desktop** hoặc **Final Cut Pro**.

### Mới trong v2.9 (Nâng cấp lõi SFX thông minh canh đỉnh Peak, giữ nguyên 100% tính năng ổn định v2.8)
- **Trình nhập & phân loại kho SFX cá nhân (`Engine/sfx_engine.py`):**
  - Nhập cả thư mục hoặc từng file âm thanh riêng của bạn (WAV, MP3, M4A, FLAC, AAC, OGG...) ngay trong tab **Công cụ Pro -> mục 9**.
  - Tự tách các tiếng rời theo khoảng lặng (>= 360ms), bỏ qua đoạn nhạc/giọng dài (> 8s), chống trùng bằng mã SHA-256, đo đỉnh sóng âm (`peak`) và tự phân loại nhóm chuyển động (`whoosh`, `impact`, `word`, `mechanical`, `buildup`, `cinematic`, `typing`, `count`, `clock`...).
- **Tự nhận gói SFX mở rộng `.zip` thả ngoài (`Documents/CAedit_Data/SFX_Packs/`):**
  - Không đóng gói cứng file âm thanh chưa xác minh bản quyền vào mã nguồn. Bạn chỉ cần thả bất kỳ gói `.zip` SFX nào (hỗ trợ cả `Auto-SFX-AMANFX-01.zip`, `Auto-SFX-60.zip` lẫn `.zip` WAV tự gom) vào thư mục `SFX_Packs` là app tự lập chỉ mục và dùng ngay.
- **Canh đỉnh sóng âm (`Peak-Aligned Anchor`) + Chọn ngữ cảnh + Chống lặp + Soft Limiter:**
  - Tự lùi đầu tiếng SFX về đúng `t - peak_ms` để các tiếng *whoosh / riser / impact* lấy đà vừa khít điểm chạm hình trên cả **CapCut Desktop**, **Final Cut Pro** (Connected Lane `-2`, `audioRole="effects"`) lẫn **Xuất MP4**.
  - Trộn track `SFX.wav` chuẩn 44.1kHz có fade mép và bộ giới hạn mềm (`tanh` soft limiter) chống rè vỡ khi xuất MP4.

### Những điểm cốt lõi
- **Xuất dự án gốc linh hoạt, không khóa cứng phần mềm:** Tạo trực tiếp draft CapCut đầy đủ A-Roll, B-Roll, SFX canh đỉnh, phụ đề, font tiếng Việt và LUT; có riêng bản **Editor Lỏ FCP** trên macOS (ở nhánh [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) xuất chuẩn Apple FCPXML v1.10 đúng cấu trúc Magnetic Timeline và mở thẳng vào Library Final Cut Pro trong 1 chạm. Ngoài ra hỗ trợ xuất MP4 hoàn chỉnh (cân màu tự động, fade 30ms chống bụp tiếng) và `.XML` sang DaVinci Resolve / Premiere Pro.
- **Kiến trúc lai Local + Cloud gọn nhẹ, dựng càng lâu càng hợp gu:** Khâu nặng (quét source, Whisper bóc thoại kèm từ điển thuật ngữ riêng, chấm điểm B-Roll, tạo Contact Sheet) chạy cục bộ lưu sẵn trong máy rồi mới gửi dữ liệu tinh gọn lên Gemini (3.8 Flash / Gemini 4). Tích hợp công tắc **Soi chéo Judge (Vòng 2)** rà lỗi che mặt ở Hook và lặp góc, cùng cơ chế **Học ngược từng nhát cắt** đối chiếu với dự án bạn tự sửa tay (tự khóa thành thói quen dựng sau >= 2 dự án).
- **Tự xử lý lỗi kỹ thuật hậu kỳ chạy ngầm (0 token):** Tự phát hiện và cân đều 2 tai các clip bị lệch kênh Mic Trái/Phải, tùy chọn lọc ồn trầm <80Hz & chuẩn âm YouTube -14 LUFS, đồng bộ sóng âm 2 góc máy / mic rời kèm cảnh báo trôi nhịp **Audio Drift** 3 mốc Đầu-Giữa-Cuối, sắp xếp clip theo giờ quay thật và xử lý an toàn đường dẫn LUT `.cube` trên Windows.
- **Đầy đủ công cụ hậu kỳ đa kênh & tự động hóa 1 chạm:** Có sẵn 5 chủ đề (Review, Vlog, Recap, Ẩm thực, Làm đẹp & Salon), Beat-Sync Auto Cut cắt khớp nhịp nhạc, tự tách Highlight 16:9 -> 9:16, tự tạo Gói đăng YouTube (Chapters 00:00, tiêu đề, mô tả, hashtag). Đi kèm thanh Lệnh nhanh / Giọng nói, gắn vai trò ảnh tham chiếu (màu sắc / bố cục), lưới Chọn nhanh Top B-Roll, Storyboard + Dọn gọn (Tidy up) và nút Chạy chuỗi 1 chạm (Auto Chain) sẵn sàng phối hợp với Skydive.
- **Chạy đa thiết bị, cập nhật nóng không cần cài lại:** Hỗ trợ Windows, MacBook (bản CapCut ở nhánh `main` và bản Final Cut Pro ở nhánh `finalcut` cài song song độc lập) với nút Cập nhật OTA 1 chạm từ GitHub, và bản Điện thoại (iOS / Android) chạy dạng Web App (PWA) qua GitHub Pages tự cập nhật trong 2 giây kèm bản HTML chạy ngoại tuyến.

Editor Lỏ v2.9 phù hợp cho creator, reviewer, chủ tiệm/salon và dân quay dựng muốn rút ngắn tối đa thời gian sơ dựng để tập trung vào khâu sáng tạo, kéo màu và hoàn thiện cuối cùng.

### Cách build & chạy (macOS & Windows)
- **Tải bộ cài build sẵn từ GitHub Actions / Releases (Khuyên dùng):**
  - **Windows (1-Click Setup `.exe`):** Workflow **Build Editor Lo v2.9 Windows RealCore (1-Click Setup)** xuất gói `EditorLo-v2.9.0-Windows-Setup.zip` (có tùy chọn build thêm bản ARM64 Snapdragon khi chạy `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v2.9 macOS RealCore** tự động xuất gói `EditorLo-v2.9.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_macOS.command` trên cả Apple Silicon & Intel). Khi cần file `.dmg`, có thể bấm **Actions -> Run workflow** hoặc chạy `./scripts/build_macos.sh 2.9.0` trực tiếp trên máy Mac.
  - **macOS Final Cut Pro (nhánh `finalcut`):** Xuất gói `EditorLo-FCP-v2.9.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_FCP_macOS.command`, hoặc đóng `.dmg` trực tiếp trên Mac bằng `./scripts/build_macos_fcp.sh 2.9.0`).
- **Chạy trực tiếp từ mã nguồn (Chế độ Dev):**
  - **Windows:** Nháy đúp `scripts/run_windows_dev.bat` (yêu cầu Python 3.11+).
  - **macOS:** Nháy đúp `Run_EditorLo_macOS.command` (tự cài bộ font tiếng Việt `iCiel Panton` & `Oswald`, kiểm tra FFmpeg, tạo `.venv` và khởi chạy Editor Lỏ v2.9).
