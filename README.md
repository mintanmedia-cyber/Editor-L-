# Editor Lỏ v2.3 — Windows RealCore (CAedit v2.3 × video-use)

Phiên bản **Windows RealCore** giữ **100% lõi Python AI & CapCut Desktop thật của CAedit v2.3** kết hợp **6 Hard Rules & bộ render FFmpeg của `video-use`** — đảm bảo dựng thông minh và mở **CapCut Desktop** lên là thấy dự án cắt sẵn ngay lập tức.

## Điểm mạnh hợp nhất trong bản Windows v2.3
1. **100% Lõi thật của CAedit v2.3**:
   - Chọn nguyên thư mục footage → chạy AI cục bộ (`faster-whisper` bóc giọng nói chuẩn từng mili-giây, lọc take lỗi, tạo Contact Sheet 4×4 có thước Y-Ruler, tự nhận diện Sony S-Log3 / Apple Log / DJI D-Log M và gắn file `.cube`).
   - Nhân bản trực tiếp từ template CapCut thật (`Workspace/CapCut_Templates/Sample_Draft/`) qua `Engine/capcut_engine.py` và đăng ký chuẩn vào `root_meta_info.json` (kèm backup xoay vòng 20 bản) → **xong là mở CapCut lên chỉnh ngay**.
   - Bộ font tiếng Việt chuẩn `iCiel Panton` & `Oswald` được tự động cài cùng bộ cài Setup.
2. **Đạo diễn AI đủ 3 chế độ (kèm chọn Antigravity / Claude Code)**:
   - **Tự động AI (1-Click Gemini API)**: Phân tích → gửi lời thoại + Contact Sheet lên Gemini (`gemini-4-hydrogen` / `gemini-3.8-flash / gemini-4-neon`) → tự động xuất thẳng vào CapCut Desktop.
   - **AI Agent (`Antigravity` | `Claude Code`)**: chọn trực tiếp Antigravity hoặc Claude Code để copy lệnh điều phối đủ đường dẫn thật trên máy (`agent_toolkit.py` → `capcut_engine.py --live` → `qc-draft` → `videouse_render.py`).
   - **AI Chat (`Gemini Web` | `ChatGPT Web`)**: copy prompt + mở ảnh Contact Sheet → dán JSON trả về để xuất CapCut hoặc MP4.
3. **Kịch bản & Bộ Chủ Đề linh hoạt 2 chiều**:
   - **Có Kịch bản / Brief**: nhập kịch bản hoặc nạp `.TXT`/`.SRT`, dùng kèm 1 trong 4 Bộ Chủ Đề hoặc chọn **`Không dùng Bộ Chủ Đề (Tự do theo kịch bản)`**.
   - **Không cần Kịch bản (Theo Chủ đề)**: bỏ qua kịch bản, để AI tự dựng hoàn toàn theo footage và Bộ Chủ Đề (`Review`, `Vlog`, `Recap`, `Ẩm thực`).
4. **Xuất song song CapCut Desktop + MP4 chuẩn `video-use` (6 Hard Rules)**:
   - Bấm **`Xuất Dự Án CapCut`** để mở chỉnh tiếp trong CapCut Pro.
   - Bấm **`Xuất MP4`** để chạy `Engine/videouse_render.py`: Cân màu toán học ±8% (hoặc preset `Subtle` / `Neutral Punch` / `Warm Cinematic`) + **30ms audio fades** ở mọi điểm cắt + ghép **lossless `-c copy`** + đốt phụ đề lớp cuối cùng (**2 từ IN HOA** với vùng an toàn 9:16 `MarginV=90` hoặc **Câu sạch**).
   - Tự động lưu bộ nhớ phiên **`project.md`** ngay trong `Analysis_Cache/`.

## Cách build bộ cài 1-Click Windows (`.exe`) trên GitHub Actions (Khuyên dùng)
1. Giải nén **`Editor_Lo_v2.3_Windows_RealCore.zip`** và đẩy toàn bộ nội dung bên trong thư mục `Editor_Lo_v2.3_Windows/` lên nhánh `main` của kho GitHub.
2. Vào tab **Actions** → chạy workflow **Build Editor Lo v2.3 Windows RealCore (1-Click Setup)** → tải bộ cài `EditorLo-v2.3.0-Windows-Setup.zip` ở mục **Artifacts** (đã gói sẵn `EditorLo.exe`, Python AI, Whisper, FFmpeg, llama-server, font tiếng Việt và CapCut Templates).
   - Nếu máy dùng chip Snapdragon ARM64, vào tab **Actions → Run workflow** và tích chọn **`Also build Windows ARM64 (Snapdragon) installer`**.

## Cách chạy nhanh ở chế độ Dev (nếu máy đã cài Python 3.11+)
- Nháy đúp **`scripts/run_windows_dev.bat`** để mở giao diện **Editor Lỏ v2.3** trực tiếp.
