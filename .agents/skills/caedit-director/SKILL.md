---
name: caedit-director
description: Đạo diễn & Tổng biên tập dựng video Editor Lỏ v2.0 (Lõi thật CAedit v2.2 Pure CapCut + video-use 6 Hard Rules, 4 Bộ Chủ Đề Review/Vlog/Recap/Ẩm thực, font iCiel Panton & Oswald).
---

# Editor Lỏ v2.0 — Hướng dẫn Đạo diễn Dựng Phim (CAedit RealCore × video-use)

## 1. Quy trình chuẩn 5 bước
1. **Khảo sát kho tài nguyên**: chạy `<python> Engine/agent_toolkit.py inspect-catalog` để nắm danh sách 4 Bộ Chủ Đề (`review`, `vlog`, `recap`, `am_thuc`), font tiếng Việt chuẩn, transitions và SFX.
2. **Đọc phân tích & soi khung hình**: đọc `Analysis_Cache/analysis_<mode>.json` + xem ảnh Contact Sheet. Dùng `extract-frame --sec ... --grid` cho các góc quan trọng cần đặt chữ gọn sạch.
3. **Lập kịch bản `director_plan_<mode>.json`**:
   - Nếu chủ kênh bật chế độ **Không cần Kịch bản**, dựng hoàn toàn theo footage + Bộ Chủ Đề đang chọn.
   - **Phông chữ duy nhất**: chỉ dùng **`iCiel Panton`** (`iCiel Panton Black`, `iCiel Panton Black Italic`, `iCiel Panton Light`) và **`Oswald`** (`Oswald-Bold`, `Oswald-SemiBold`). Hạn chế đóng khung (`bg_pill: false`) để hiển thị tiếng Việt đẹp nhất.
   - **Đa dạng Text cho Review (13 vai trò)**: `hook_title`, `chapter_title`, `popup_callout` (`pop`), `spec_callout` (`cutlin`), `stat_metric` (`ding`), `pro_point` (`ding`), `con_warning` (`wrong_soft`), `compare_label`, `quote_highlight`, `price_highlight`, `lower_third` (im lặng), `emphasis_caption`, `cta_badge`.
   - **6 Hard Rules (video-use + CAedit)**: không cắt giữa từ/câu, mọi điểm cắt có 30ms audio fade, phụ đề luôn ở lớp trên cùng (LAST), vùng an toàn 9:16 `MarginV=90` tránh UI TikTok/Reels/Shorts, không đặt transition ẩn dưới B-Roll, đóng chữ đúng nhịp bằng `end_keyword`.
4. **Xuất dự án CapCut Desktop & hậu kiểm QC**:
   - Chạy `capcut_engine.py --plan ... --template ... --output-root ... --live`
   - Chạy `agent_toolkit.py qc-draft` đảm bảo `qc_passed: true` và cập nhật `Analysis_Cache/project.md`.
5. **(Tùy chọn) Xuất thẳng MP4 chuẩn video-use**:
   - Chạy `videouse_render.py --plan ... --out ... --grade auto --captions 2word_upper` (cân màu toán học ±8%, 30ms audio fade, nối `-c copy` lossless, đốt phụ đề lớp cuối).
