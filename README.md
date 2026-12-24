# Editor Lỏ v2.8: AI Auto-Editor for CapCut & Final Cut Pro

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### Overview: AI Auto-Editor for CapCut & Final Cut Pro
**Editor Lo** is an automated post-production assistant built to take over 70-80% of repetitive video editing work: from scanning raw footage, filtering shaky or bad takes, transcribing dialogue, cutting silences, and balancing audio, to placing B-Roll and subtitles. Instead of rendering a locked video file that is hard to tweak, Editor Lo exports clean native project files so you can open and fine-tune immediately in **CapCut Desktop** or **Final Cut Pro**.

### Core Highlights of v2.8
- **Flexible Native Project Export (No Software Lock-In):** Generates CapCut drafts directly with full A-Roll, B-Roll, subtitles, Vietnamese fonts, LUTs, and SFX; includes a dedicated **Editor Lo FCP** edition on macOS that outputs Apple FCPXML v1.10 following Magnetic Timeline structure and opens straight into a Final Cut Pro Library in 1 click. Also supports complete MP4 export (auto color balance, 30ms anti-pop audio fades) and `.XML` export for DaVinci Resolve / Premiere Pro.
- **Lightweight Hybrid Local + Cloud Architecture (Adapts to Your Style):** Heavy processing (source scanning, local Whisper transcription with custom terminology dictionary, B-Roll scoring, Contact Sheet generation) runs locally and caches on disk before sending compact payloads to Gemini (3.8 Flash / Gemini 4). Includes an optional **Judge Cross-Check (Pass 2)** toggle to catch face-covering Hook mistakes and repetitive angles, plus **Per-Cut Reverse Learning** that compares against your manual edits and locks habits after >= 2 projects.
- **Background Post-Production Reliability Fixes (0 Tokens):** Automatically detects and balances L/R Mic channel mismatches to dual-channel stereo, offers optional low-end rumble filtering (<80Hz) & YouTube -14 LUFS loudness normalization, syncs dual-camera / external mic waveforms with 3-point Audio Drift warnings (Start, Middle, End), sorts clips by true recording time, and safely handles `.cube` LUT paths on Windows.
- **Full Multi-Channel Toolkit & 1-Click Automation:** Comes with 5 built-in themes (Review, Vlog, Recap, Food, Beauty & Salon), Beat-Sync Auto Cut to music rhythm, automatic 16:9 -> 9:16 Highlight extraction, and YouTube Publish Pack generation (00:00 Chapters, title, description, hashtags). Includes Quick Command / Voice bar, reference image role tagging (color / layout), Top B-Roll Quick Picker grid, Storyboard + Tidy up, and 1-Click Auto Chain ready to work with Skydive.
- **Cross-Device Support & Hot OTA Updates Without Reinstalling:** Supports Windows and MacBook (CapCut and Final Cut Pro editions install side by side independently) with 1-click GitHub OTA updates, plus a Mobile edition (iOS / Android) running as a Web App (PWA) via GitHub Pages that updates in 2 seconds alongside an offline HTML build.

Editor Lo v2.8 is built for creators, reviewers, shop/salon owners, and videographers who want to cut rough-edit time to a minimum and focus on creative storytelling, color grading, and final polish.

### Technical Details in v2.8
1. **Optional Judge Cross-Check (Pass 2: `Engine/editorial_judge.py`):**
   - Toggle freely in **Settings** or directly inside **Auto Chain** (off by default for fast short-form edits; turn on for longer or high-stakes videos).
   - Uses only 1 text-only Gemini call to cross-check the draft: prevents B-Roll from covering key talking-head lines, removes repetitive B-Roll angles, and preserves natural breathing pauses (~0.2s) and ending facial expressions. Automatically falls back to Pass 1 if a network error occurs.
2. **Upgraded Reverse Learning from Manual Edits (Per-Cut Diff + Confidence Tiers):**
   - Compares every clip between `.origin.json` and the manually edited `draft_info.json` in CapCut: separates **deleted clips**, **added clips**, **Trim delta In/Out**, **splits**, and **reordered clips**.
   - 4-tier evidence mechanism (`hypothesis` -> `editor_confirmed`): locks editing habits into AI rules only after repeating across **>= 2 projects** (preventing style drift from a single special project).
3. **Background Technical Reliability Pack (0 tokens, 0 UI clutter):**
   - **Mic L/R Channel Mismatch Scan & Auto-Balance (`L/R Mismatch`):** Scans the first 18s during analysis to warn `[Audio L/R]` and automatically balances to dual-channel stereo during **Export MP4** or **Voice Cleanup -14 LUFS**.
   - **3-Point Audio Drift Measurement (Start, Middle, End):** When syncing 2 camera angles or external mic recordings with >= 24s overlap, automatically warns if drift reaches >= 40ms.
   - **True Recording Timestamp Sorting (No Blind Trust in `Start TC`):** Locale-safe date parsing with a fixed month table (prevents Windows locale bugs) and cross-checks `creation_time` against `mtime - duration`.
   - **Windows LUT `.cube` Path Safety:** Copies `.cube` files to a short ASCII temp path before running FFmpeg `lut3d`, eliminating errors caused by `:`, `\`, or Vietnamese diacritics in file paths.

### Building & Running (macOS & Windows)
- **GitHub Actions Installers (Recommended):**
  - **Windows (`.exe` 1-Click Setup):** Run or check workflow **Build Editor Lo v2.8 Windows RealCore (1-Click Setup)** to get `EditorLo-v2.8.0-Windows-Setup.zip` (optional ARM64 build via `workflow_dispatch`).
  - **macOS (`.zip` / `.dmg`):** Workflow **Build Editor Lo v2.8 macOS RealCore** automatically publishes `EditorLo-v2.8.0-macOS-RealCore.zip` (1-click launch via `Run_EditorLo_macOS.command` on Apple Silicon & Intel). You can also build a `.dmg` on demand via **Actions -> Run workflow** or locally on a Mac with `./scripts/build_macos.sh 2.8.0`.
- **Quick Local Run (Dev Mode):**
  - **Windows:** Double-click `scripts/run_windows_dev.bat` (requires Python 3.11+).
  - **macOS:** Double-click `Run_EditorLo_macOS.command` (auto-installs bundled Vietnamese fonts `iCiel Panton` & `Oswald`, checks FFmpeg, sets up `.venv`, and launches Editor Lo v2.8).

---

## Tiếng Việt

### Editor Lỏ v2.8: Trợ lý AI dựng video tự động cho CapCut & Final Cut Pro
**Editor Lỏ** là công cụ hỗ trợ hậu kỳ tự động được xây dựng để gánh 70-80% các khâu lặp đi lặp lại khi dựng video: từ quét nguồn, lọc cảnh rung lỗi, bóc thoại, cắt im lặng, cân âm thanh cho đến xếp B-Roll và phụ đề. Thay vì render ra một file video đóng kín khó chỉnh sửa, Editor Lỏ xuất thẳng dự án gốc sạch gọn để bạn mở lên tinh chỉnh ngay trên **CapCut Desktop** hoặc **Final Cut Pro**.

### Những điểm cốt lõi của phiên bản v2.8
- **Xuất dự án gốc linh hoạt, không khóa cứng phần mềm:** Tạo trực tiếp draft CapCut đầy đủ A-Roll, B-Roll, phụ đề, font tiếng Việt, LUT và SFX; có riêng bản **Editor Lỏ FCP** trên macOS xuất chuẩn Apple FCPXML v1.10 đúng cấu trúc Magnetic Timeline và mở thẳng vào Library Final Cut Pro trong 1 chạm. Ngoài ra hỗ trợ xuất MP4 hoàn chỉnh (cân màu tự động, fade 30ms chống bụp tiếng) và `.XML` sang DaVinci Resolve / Premiere Pro.
- **Kiến trúc lai Local + Cloud gọn nhẹ, dựng càng lâu càng hợp gu:** Khâu nặng (quét source, Whisper bóc thoại kèm từ điển thuật ngữ riêng, chấm điểm B-Roll, tạo Contact Sheet) chạy cục bộ lưu sẵn trong máy rồi mới gửi dữ liệu tinh gọn lên Gemini (3.8 Flash / Gemini 4). Tích hợp công tắc **Soi chéo Judge (Vòng 2)** rà lỗi che mặt ở Hook và lặp góc, cùng cơ chế **Học ngược từng nhát cắt** đối chiếu với dự án bạn tự sửa tay (tự khóa thành thói quen dựng sau >= 2 dự án).
- **Tự xử lý lỗi kỹ thuật hậu kỳ chạy ngầm (0 token):** Tự phát hiện và cân đều 2 tai các clip bị lệch kênh Mic Trái/Phải, tùy chọn lọc ồn trầm <80Hz & chuẩn âm YouTube -14 LUFS, đồng bộ sóng âm 2 góc máy / mic rời kèm cảnh báo trôi nhịp **Audio Drift** 3 mốc Đầu-Giữa-Cuối, sắp xếp clip theo giờ quay thật và xử lý an toàn đường dẫn LUT `.cube` trên Windows.
- **Đầy đủ công cụ hậu kỳ đa kênh & tự động hóa 1 chạm:** Có sẵn 5 chủ đề (Review, Vlog, Recap, Ẩm thực, Làm đẹp & Salon), Beat-Sync Auto Cut cắt khớp nhịp nhạc, tự tách Highlight 16:9 -> 9:16, tự tạo Gói đăng YouTube (Chapters 00:00, tiêu đề, mô tả, hashtag). Đi kèm thanh Lệnh nhanh / Giọng nói, gắn vai trò ảnh tham chiếu (màu sắc / bố cục), lưới Chọn nhanh Top B-Roll, Storyboard + Dọn gọn (Tidy up) và nút Chạy chuỗi 1 chạm (Auto Chain) sẵn sàng phối hợp với Skydive.
- **Chạy đa thiết bị, cập nhật nóng không cần cài lại:** Hỗ trợ Windows, MacBook (bản CapCut và bản Final Cut Pro cài song song độc lập) với nút Cập nhật OTA 1 chạm từ GitHub, và bản Điện thoại (iOS / Android) chạy dạng Web App (PWA) qua GitHub Pages tự cập nhật trong 2 giây kèm bản HTML chạy ngoại tuyến.

Editor Lỏ v2.8 phù hợp cho creator, reviewer, chủ tiệm/salon và dân quay dựng muốn rút ngắn tối đa thời gian sơ dựng để tập trung vào khâu sáng tạo, kéo màu và hoàn thiện cuối cùng.

### Chi tiết nâng cấp kỹ thuật v2.8
1. **Tùy chọn Soi chéo Judge (Vòng 2: `Engine/editorial_judge.py`):**
   - Bật/tắt linh hoạt trong **Cài đặt** hoặc ngay trong **Auto Chain** (mặc định tắt để dựng clip ngắn siêu tốc; bật khi dựng clip dài/quan trọng).
   - Chỉ tốn 1 lượt gọi Gemini text-only để rà chéo lại bản nháp: không chèn B-Roll đè mặt lúc nói ý đinh, bỏ B-Roll lặp góc, giữ khoảng thở tự nhiên (~0.2s) và dư âm biểu cảm cuối câu. Tự fallback về Vòng 1 nếu gặp lỗi mạng.
2. **Nâng cấp "Học ngược từ bản sửa tay" (Đối chiếu từng nhát cắt + Phân tầng độ tin cậy):**
   - So sánh chi tiết từng clip giữa `.origin.json` và `draft_info.json` bạn đã sửa trong CapCut: tách rõ số cảnh **bỏ**, **thêm mới**, **Trim delta In/Out**, **chẻ đôi** và **đảo thứ tự**.
   - Cơ chế bằng chứng 4 tầng (`hypothesis` -> `editor_confirmed`): chỉ khóa thói quen vào luật dựng của AI sau khi lặp lại **>= 2 dự án** (tránh lệch gu chỉ vì 1 dự án đặc biệt).
3. **Gói sửa lỗi kỹ thuật chạy ngầm (0 token, 0 rối giao diện):**
   - **Quét & tự cân lệch kênh Mic Trái/Phải (`L/R Mismatch`):** Quét nhanh 18s đầu lúc phân tích để cảnh báo `[Audio L/R]` và tự cân về stereo 2 tai khi **Xuất MP4** hoặc **Lọc giọng -14 LUFS**.
   - **Đo trôi nhịp âm thanh (`Audio Drift`) 3 mốc (Đầu, Giữa, Cuối):** Khi đồng bộ 2 góc máy / mic rời có độ trùng >= 24s, tự cảnh báo nếu bị trôi nhịp >= 40ms.
   - **Sắp xếp theo giờ quay thật (không tin `Start TC`):** Bộ parse ngày an toàn theo bảng tháng cố định (tránh lỗi locale Windows), đối chiếu `creation_time` với `mtime - duration`.
   - **An toàn đường dẫn LUT `.cube` trên Windows:** Tự chép tạm sang tên ngắn không dấu trước khi chạy FFmpeg `lut3d`, không còn lỗi ký tự `:`, `\`, hoặc tiếng Việt có dấu.

### Cách build & chạy (macOS & Windows)
- **Tải bộ cài build sẵn từ GitHub Actions / Releases (Khuyên dùng):**
  - **Windows (1-Click Setup `.exe`):** Workflow **Build Editor Lo v2.8 Windows RealCore (1-Click Setup)** xuất gói `EditorLo-v2.8.0-Windows-Setup.zip` (có tùy chọn build thêm bản ARM64 Snapdragon khi chạy `workflow_dispatch`).
  - **macOS (`.zip` / `.dmg`):** Workflow **Build Editor Lo v2.8 macOS RealCore** tự động xuất gói `EditorLo-v2.8.0-macOS-RealCore.zip` (chạy 1-click bằng `Run_EditorLo_macOS.command` trên cả Apple Silicon & Intel). Khi cần file `.dmg`, có thể bấm **Actions -> Run workflow** hoặc chạy `./scripts/build_macos.sh 2.8.0` trực tiếp trên máy Mac.
- **Chạy trực tiếp từ mã nguồn (Chế độ Dev):**
  - **Windows:** Nháy đúp `scripts/run_windows_dev.bat` (yêu cầu Python 3.11+).
  - **macOS:** Nháy đúp `Run_EditorLo_macOS.command` (tự cài bộ font tiếng Việt `iCiel Panton` & `Oswald`, kiểm tra FFmpeg, tạo `.venv` và khởi chạy Editor Lỏ v2.8).
