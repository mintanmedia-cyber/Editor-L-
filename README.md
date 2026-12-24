# Editor Lỏ FCP v2.9: Final Cut Pro Edition for macOS (Peak-Aligned SFX Lane -2)

[English](#english) | [Tiếng Việt](#tiếng-việt)

---

## English

### What's New in v2.9 FCP (100% of v2.8 FCP Features Preserved)
- **Real Peak-Aligned SFX on Connected Lane `-2` (`audioRole="effects"`) in Final Cut Pro:** When you import a **Personal SFX Library** or drop external **`.zip` SFX packs** into `Documents/CAedit_Data/SFX_Packs/`, Editor Lo FCP selects context-matched sounds, offsets each clip start to `t - peak_ms`, and places them directly onto the Magnetic Timeline (while retaining fallback Markers when no WAV files are present).
- **Personal SFX Library Importer & MP4 SFX Stem Mixing:** Available under **Pro Tools -> Section 9**, supporting automatic silence splitting (>= 360ms), SHA-256 deduplication, waveform peak detection, and `SFX.wav` mixing with a `tanh` soft limiter to prevent clipping.

### Running & Building on macOS
- **1-Click Run:** Double-click `Run_EditorLo_FCP_macOS.command` (installs Vietnamese fonts, checks FFmpeg, sets up `.venv`, and launches Editor Lo FCP independently alongside the CapCut edition).
- **Local `.dmg` Build:** Run `./scripts/build_macos_fcp.sh 2.9.0` on a Mac (or trigger via GitHub Actions -> **Build Editor Lo FCP v2.9 macOS RealCore -> Run workflow**).
- **OTA Updates:** Set your OTA GitHub repo to `https://github.com/mintanmedia-cyber/Editor-L-` with branch `finalcut`.

---

## Tiếng Việt

### Mới trong v2.9 FCP (Giữ nguyên 100% tính năng ổn định v2.8 FCP)
- **Gắn file tiếng SFX thật canh đỉnh sóng âm trực tiếp lên Lane `-2` (`audioRole="effects"`) trong Final Cut Pro:** Khi bạn nhập **Kho SFX cá nhân** hoặc thả gói **`.zip` SFX mở rộng** vào `Documents/CAedit_Data/SFX_Packs/`, Editor Lỏ FCP tự chọn tiếng khớp ngữ cảnh, tự lùi đầu clip về đúng `t - peak_ms` và gắn thẳng lên Magnetic Timeline (vẫn giữ Marker dự phòng khi chưa có file WAV).
- **Trình nhập kho SFX cá nhân & trộn SFX khi Xuất MP4:** Nằm ở tab **Công cụ Pro -> mục 9**, hỗ trợ tự tách khoảng lặng (>= 360ms), chống trùng SHA-256, đo đỉnh sóng âm và trộn `SFX.wav` có `tanh` soft limiter chống vỡ tiếng.

### Cách chạy & build trên macOS
- **Chạy nhanh 1 chạm:** Nháy đúp `Run_EditorLo_FCP_macOS.command` (tự cài font tiếng Việt, kiểm tra FFmpeg, tạo `.venv` và chạy song song độc lập với bản CapCut).
- **Đóng gói `.dmg`:** Chạy `./scripts/build_macos_fcp.sh 2.9.0` trực tiếp trên máy Mac (hoặc chạy trên GitHub Actions -> **Build Editor Lo FCP v2.9 macOS RealCore -> Run workflow**).
- **Cập nhật OTA:** Trỏ repo GitHub trong app về `https://github.com/mintanmedia-cyber/Editor-L-` với nhánh `finalcut`.
