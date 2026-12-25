# Editor Lỏ v3.0: AI Auto-Editor for CapCut & Final Cut Pro

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### Overview: AI Auto-Editor for CapCut & Final Cut Pro
**Editor Lo** is an automated post-production assistant built to take over 70-80% of repetitive video editing work: from scanning raw footage, filtering shaky or bad takes, transcribing dialogue, cutting silences, and balancing audio, to placing B-Roll, peak-aligned SFX, and subtitles. Instead of rendering a locked video file that is hard to tweak, Editor Lo exports clean native project files so you can open and fine-tune immediately in **CapCut Desktop** or **Final Cut Pro**.

### What's New in v3.0 (Phase 1 + Phase 2 AI Editorial Upgrade, 100% of v2.9 Preserved)
- **Real Gemini Model Ranking & Zero-404 Auto-Fallback (`Engine/gemini_director_v3.py`):**
  - Migrates away from deprecated/fictional model codenames to real Google AI Studio models ranked cleanly by capability (**Latest Pro -> Latest Flash -> Flash-Lite**, default `gemini-2.5-pro`).
- **2-Pass Multimodal AI Director (Pass 1 Shot Logger + Pass 2 Master Director):**
  - **Pass 1 (Source Shot Logger):** Fast Gemini Flash pass scans up to **6 Contact Sheets** (1024px) to produce a cached semantic `shot_log_v3.json` (`shot_type`, `subject`, `energy`, `best_in_ms`, `best_out_ms`) for every clip, so Pass 2 selects B-Roll that genuinely matches spoken dialogue.
- **Phase 2 Compact 480p Video Proxy via Gemini File API:**
  - Uses bundled FFmpeg to pack top clips into a compact `<= 24 MB` 480p 3fps H.264 + AAC proxy video and streams it via resumable upload to the Gemini File API so Gemini watches **real motion and real speech** (automatically deletes the remote file after editing, and falls back smoothly to 6 Contact Sheets if offline/oversized).
- **Visual & Context-Aware Judge V2 + Deterministic Editorial QC Gate:**
  - Judge V2 now reviews drafts together with the Pass 1 Shot Log and Contact Sheets (no longer text-only).
  - Deterministic Editorial QC Gate clamps every `in_ms`/`out_ms` strictly within real source durations, removes `<450ms` micro-cut glitches, protects the speaker's face during the first `2.5s` Hook, deduplicates overlapping/consecutive B-Roll, and resolves overlapping text overlays.

### Core Highlights
- **Flexible Native Project Export (No Software Lock-In):** Generates CapCut drafts directly with full A-Roll, B-Roll, peak-aligned SFX, subtitles, Vietnamese fonts, and LUTs; includes a dedicated **Editor Lo FCP** edition on macOS (available on branch [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) that outputs Apple FCPXML v1.10 following Magnetic Timeline structure and opens straight into Final Cut Pro in 1 click. Also supports complete MP4 export (auto color balance, 30ms anti-pop fades) and `.XML` export for DaVinci Resolve / Premiere Pro.
- **Smart Peak-Aligned SFX Engine (`Engine/sfx_engine.py`):** Personal SFX library importer & auto-classifier, drop-in external `.zip` SFX packs (`Documents/CAedit_Data/SFX_Packs/`), `t - peak_ms` peak-aligned anchor across CapCut / FCP / MP4, anti-repeat context matching, and `tanh` soft limiter.
- **Lightweight Hybrid Local + Cloud Architecture (Adapts to Your Style):** Heavy processing (source scanning, local Whisper transcription with custom dictionary, B-Roll scoring, Contact Sheet generation) runs locally before sending compact payloads to Gemini. Includes **Visual Judge Cross-Check (Pass 2)** and **Per-Cut Reverse Learning** (locks habits after >= 2 projects).
- **Background Post-Production Reliability Fixes (0 Tokens):** L/R Mic channel mismatch detection & auto-balance, optional <80Hz low-cut & YouTube -14 LUFS loudness normalization, dual-camera / external mic waveform sync with 3-point Audio Drift warning (Start, Middle, End), true recording timestamp sorting, and safe Windows `.cube` LUT path handling.
- **Full Multi-Channel Toolkit & 1-Click Automation:** 5 built-in themes (Review, Vlog, Recap, Food, Beauty & Salon), Beat-Sync Auto Cut, 16:9 -> 9:16 Highlight extraction, YouTube Publish Pack (00:00 Chapters, title, description, hashtags), Quick Command / Voice bar, reference image tagging, Top B-Roll Quick Picker, Storyboard + Tidy up, and 1-Click Auto Chain ready for Skydive.
- **Cross-Device Support & Hot OTA Updates:** Windows & macOS CapCut edition (`main`), macOS Final Cut Pro edition (`finalcut` branch, installs side by side independently) with 1-click GitHub OTA updates, and Mobile edition (iOS / Android PWA + APK/IPA + offline HTML).

### Building & Running (macOS & Windows)
- **GitHub Actions Installers & Releases (Recommended):**
  - **Windows (`.exe` 1-Click Setup):** Workflow **Build Editor Lo v3.0 Windows RealCore (1-Click Setup)** publishes `EditorLo-v3.0.0-Windows-Setup.zip` (optional ARM64 build via `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v3.0 macOS RealCore** publishes `EditorLo-v3.0.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_macOS.command` on Apple Silicon & Intel). Build `.dmg` on demand via **Actions -> Run workflow** or locally on a Mac with `./scripts/build_macos.sh 3.0.0`.
  - **macOS Final Cut Pro (`finalcut` branch):** Publishes `EditorLo-FCP-v3.0.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_FCP_macOS.command`, or build `.dmg` locally with `./scripts/build_macos_fcp.sh 3.0.0`).
- **Quick Local Run (Dev Mode):**
  - **Windows:** Double-click `scripts/run_windows_dev.bat` (requires Python 3.11+).
  - **macOS:** Double-click `Run_EditorLo_macOS.command` (auto-installs bundled Vietnamese fonts `iCiel Panton` & `Oswald`, checks FFmpeg, sets up `.venv`, and launches Editor Lo v3.0).

---

## Tiếng Việt

### Editor Lỏ v3.0: Trợ lý AI dựng video tự động cho CapCut & Final Cut Pro
**Editor Lỏ** là công cụ hỗ trợ hậu kỳ tự động được xây dựng để gánh 70-80% các khâu lặp đi lặp lại khi dựng video: từ quét nguồn, lọc cảnh rung lỗi, bóc thoại, cắt im lặng, cân âm thanh cho đến xếp B-Roll, chèn SFX canh đỉnh và phụ đề. Thay vì render ra một file video đóng kín khó chỉnh sửa, Editor Lỏ xuất thẳng dự án gốc sạch gọn để bạn mở lên tinh chỉnh ngay trên **CapCut Desktop** hoặc **Final Cut Pro**.

### Mới trong v3.0 (Nâng cấp Đạo diễn AI Chặng 1 + Chặng 2, giữ nguyên 100% tính năng ổn định v2.9)
- **Sửa chuẩn chọn Model Gemini thật, không còn lỗi 404 (`Engine/gemini_director_v3.py`):**
  - Tự động di cư khỏi các tên model ảo/cũ sang danh sách model thật từ Google AI Studio xếp đúng năng lực (**Pro mới nhất -> Flash mới nhất -> Flash-Lite**, mặc định `gemini-2.5-pro`).
- **Đạo diễn AI Đa phương thức 2 vòng (Pass 1 Shot Logger + Pass 2 Master Director):**
  - **Vòng 1 (Source Shot Logger):** Gemini Flash quét nhanh tới **6 tờ Contact Sheet** (1024px) để lập bảng ngữ nghĩa `shot_log_v3.json` (góc máy, chủ thể, nhịp năng lượng, đoạn đẹp nhất) có cache sẵn theo thư mục, giúp Vòng 2 chọn B-Roll khớp đúng nội dung lời thoại thay vì đoán mù.
- **Chặng 2: Video Proxy 480p qua Gemini File API:**
  - Tự nén nhanh các clip nổi bật thành 1 file proxy `<= 24 MB` (480p 3fps H.264 + AAC) bằng FFmpeg có sẵn rồi đẩy lên Gemini File API giúp AI **xem chuyển động thật và nghe tiếng thật** (tự xóa file tạm sau khi dựng xong, và tự chuyển mượt về 6 Contact Sheet nếu file quá lớn hoặc mạng chậm).
- **Soi chéo Judge V2 có mắt & Bộ lọc lỗi kỹ thuật QC Gate:**
  - Judge V2 nay được cấp cả Sổ cảnh quay Pass 1 và Contact Sheet để soi thực tế thay vì chỉ đọc chữ.
  - Bộ lọc **Deterministic QC Gate** tự kẹp chặt `in_ms`/`out_ms` không vượt thời lượng clip gốc, loại cảnh chớp `<0.45s`, bảo vệ mặt người nói ở 2.5 giây đầu (Hook), lọc B-Roll trùng/chồng và tách sạch các lớp chữ đè nhau.

### Những điểm cốt lõi
- **Xuất dự án gốc linh hoạt, không khóa cứng phần mềm:** Tạo trực tiếp draft CapCut đầy đủ A-Roll, B-Roll, SFX canh đỉnh, phụ đề, font tiếng Việt và LUT; có riêng bản **Editor Lỏ FCP** trên macOS (ở nhánh [`finalcut`](https://github.com/mintanmedia-cyber/Editor-L-/tree/finalcut)) xuất chuẩn Apple FCPXML v1.10 đúng cấu trúc Magnetic Timeline và mở thẳng vào Library Final Cut Pro trong 1 chạm. Ngoài ra hỗ trợ xuất MP4 hoàn chỉnh (cân màu tự động, fade 30ms chống bụp tiếng) và `.XML` sang DaVinci Resolve / Premiere Pro.
- **Lõi SFX thông minh canh đỉnh Peak (`Engine/sfx_engine.py`):** Trình nhập & phân loại kho SFX cá nhân, tự nhận gói `.zip` thả ngoài (`Documents/CAedit_Data/SFX_Packs/`), canh đỉnh sóng âm `t - peak_ms` trên cả CapCut / Final Cut Pro / MP4, chống lặp ngữ cảnh và trộn stem `tanh` soft limiter.
- **Kiến trúc lai Local + Cloud gọn nhẹ, dựng càng lâu càng hợp gu:** Khâu nặng (quét source, Whisper bóc thoại kèm từ điển thuật ngữ riêng, chấm điểm B-Roll, tạo Contact Sheet) chạy cục bộ lưu sẵn trong máy rồi mới gửi dữ liệu tinh gọn lên Gemini. Tích hợp công tắc **Soi chéo Judge (Vòng 2)** rà lỗi che mặt ở Hook và lặp góc, cùng cơ chế **Học ngược từng nhát cắt** đối chiếu với dự án bạn tự sửa tay (tự khóa thành thói quen dựng sau >= 2 dự án).
- **Tự xử lý lỗi kỹ thuật hậu kỳ chạy ngầm (0 token):** Tự phát hiện và cân đều 2 tai các clip bị lệch kênh Mic Trái/Phải, tùy chọn lọc ồn trầm <80Hz & chuẩn âm YouTube -14 LUFS, đồng bộ sóng âm 2 góc máy / mic rời kèm cảnh báo trôi nhịp **Audio Drift** 3 mốc Đầu-Giữa-Cuối, sắp xếp clip theo giờ quay thật và xử lý an toàn đường dẫn LUT `.cube` trên Windows.
- **Đầy đủ công cụ hậu kỳ đa kênh & tự động hóa 1 chạm:** Có sẵn 5 chủ đề (Review, Vlog, Recap, Ẩm thực, Làm đẹp & Salon), Beat-Sync Auto Cut cắt khớp nhịp nhạc, tự tách Highlight 16:9 -> 9:16, tự tạo Gói đăng YouTube (Chapters 00:00, tiêu đề, mô tả, hashtag). Đi kèm thanh Lệnh nhanh / Giọng nói, gắn vai trò ảnh tham chiếu (màu sắc / bố cục), lưới Chọn nhanh Top B-Roll, Storyboard + Dọn gọn (Tidy up) và nút Chạy chuỗi 1 chạm (Auto Chain) sẵn sàng phối hợp với Skydive.
- **Chạy đa thiết bị, cập nhật nóng không cần cài lại:** Hỗ trợ Windows, MacBook (bản CapCut ở nhánh `main` và bản Final Cut Pro ở nhánh `finalcut` cài song song độc lập) với nút Cập nhật OTA 1 chạm từ GitHub, và bản Điện thoại (iOS / Android) chạy dạng Web App (PWA) qua GitHub Pages tự cập nhật trong 2 giây kèm bản HTML chạy ngoại tuyến.

Editor Lỏ v3.0 phù hợp cho creator, reviewer, chủ tiệm/salon và dân quay dựng muốn rút ngắn tối đa thời gian sơ dựng để tập trung vào khâu sáng tạo, kéo màu và hoàn thiện cuối cùng.

### Cách build & chạy (macOS & Windows)
- **Tải bộ cài build sẵn từ GitHub Actions / Releases (Khuyên dùng):**
  - **Windows (1-Click Setup `.exe`):** Workflow **Build Editor Lo v3.0 Windows RealCore (1-Click Setup)** xuất gói `EditorLo-v3.0.0-Windows-Setup.zip` (có tùy chọn build thêm bản ARM64 Snapdragon khi chạy `workflow_dispatch`).
  - **macOS CapCut (`.zip` / `.dmg`):** Workflow **Build Editor Lo v3.0 macOS RealCore** tự động xuất gói `EditorLo-v3.0.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_macOS.command` trên cả Apple Silicon & Intel). Khi cần file `.dmg`, có thể bấm **Actions -> Run workflow** hoặc chạy `./scripts/build_macos.sh 3.0.0` trực tiếp trên máy Mac.
  - **macOS Final Cut Pro (nhánh `finalcut`):** Xuất gói `EditorLo-FCP-v3.0.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_FCP_macOS.command`, hoặc đóng `.dmg` trực tiếp trên Mac bằng `./scripts/build_macos_fcp.sh 3.0.0`).
- **Chạy trực tiếp từ mã nguồn (Chế độ Dev):**
  - **Windows:** Nháy đúp `scripts/run_windows_dev.bat` (yêu cầu Python 3.11+).
  - **macOS:** Nháy đúp `Run_EditorLo_macOS.command` (tự cài bộ font tiếng Việt `iCiel Panton` & `Oswald`, kiểm tra FFmpeg, tạo `.venv` và khởi chạy Editor Lỏ v3.0).
