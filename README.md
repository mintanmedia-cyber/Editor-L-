# Editor Lo v2.8: RealCore AI Auto-Editor for CapCut Desktop & FFmpeg (macOS & Windows)

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### What's New in v2.8 (Core CapCut Quality & Reliability Upgrades)
All 5 existing modes and v2.7 features are preserved without adding extra bloated modes.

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

### Mới trong v2.8 (Giữ nguyên 5 chế độ cũ & toàn bộ tính năng v2.7, không thêm chế độ thừa)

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
