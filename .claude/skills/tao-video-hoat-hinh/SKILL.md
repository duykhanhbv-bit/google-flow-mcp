---
name: tao-video-hoat-hinh
description: Tạo trọn bộ video hoạt hình giáo dục thiếu nhi từ một chủ đề - kịch bản, nhân vật đồng nhất và clip trên Google Flow, giọng đọc K_TTS, phụ đề, nhạc nền, kiểm lỗi tự động, file SEO YouTube và thumbnail. Dùng khi người dùng muốn "tạo video" hoạt hình/cho bé/giải thích cho trẻ em trong dự án mcp_google_flow, kể cả khi chỉ đưa chủ đề.
---

# Tạo video hoạt hình thiếu nhi (trọn quy trình)

Đầu vào: một chủ đề (tuỳ chọn: độ tuổi, thời lượng, giọng). Mặc định: 4–8 tuổi, ~60 giây, 16:9, giọng `ngoc_huyen`, tốc độ 0.92.
Đầu ra: `output/<video_id>.mp4` và trong `output/<slug>/`: kịch bản `.md`, phụ đề `.srt`, `seo_youtube_<video_id>.md`, `thumbnail_<video_id>.jpg`, `qa/`.

Đặt biến: `S=.claude/skills/tao-video-hoat-hinh/scripts`, `PY=C:/Python312/tools/python.exe`, `W=output/<slug>`. Chạy từ gốc dự án.

## Nguyên tắc
- Gặp đăng nhập/CAPTCHA (mã thoát 3): dừng, nhờ người dùng tự làm. Không tự vượt.
- Tốn tín dụng: video x2 = 48 tín dụng/cảnh (Omni 1.2 Flash, 720p, 8s); ảnh = 0. Báo tổng ước tính (số cảnh × 48) trước bước 4. Không bấm tạo lại khi lần trước còn đang chạy.
- Không ghi đè sản phẩm cũ: chủ đề mới → `slug` mới; làm lại → tăng `video_id` (`_v1.1`).
- Nội dung dinh dưỡng, sức khoẻ, khoa học: nói đúng mức, không phóng đại.
- Không nói "đã xong" khi còn mục QA FAIL.

## Các bước
1. **Kịch bản.** Tạo `W/scenes.json` theo `references/scenes.example.json` và `W/kich_ban_<video_id>.md` (bảng nhân vật, mạch 5 hồi: vấn đề → phép màu → khám phá → cao trào → thông điệp).
   - 8–12 cảnh; lời kể mỗi cảnh ≤ 5,5 giây đọc (≈ 20 từ) vì clip chỉ 8 giây.
   - `prompt` tiếng Anh, dùng `{KHÓA}` cho nhân vật; `style` kết thúc bằng "No text, no letters, no captions, no watermark."; bối cảnh nối tiếp giữa các cảnh.
2. **Dự án Flow.** `$PY $S/flow_gen.py --work $W open` → `new-project`.
3. **Nhân vật tham chiếu.** Mỗi nhân vật: `ref --character NA`. Sau đó `assets` để đọc tên ảnh Flow tự đặt, ghi vào `refs` của từng cảnh (đúng nguyên văn).
4. **Clip.** Mỗi cảnh một lần: `video --scene 01 --dry-run` (cảnh đầu), rồi `video --scene 01` (chạy với timeout 600000 ms). Đọc `references/flow-ui.md` khi giao diện khác đi.
5. **Duyệt clip.** `$PY $S/review.py --work $W`, mở từng `qa/review_*.jpg`: nhân vật đúng, không dị dạng, không chữ lạ, đúng bối cảnh. Ghi `clip` và `clip_in` vào scenes.json; cảnh hỏng thì sửa prompt và tạo lại (báo số tín dụng).
6. **Giọng đọc.** `$PY $S/voice.py --work $W`. Câu nào < 1.0: đổi từ khó đọc trong `narration` rồi `--retake <cảnh>`.
7. **Dựng và QA.** `$PY $S/produce.py --work $W --plan`, rồi bỏ `--plan`. Phải `PASS`. Lỗi "clip chỉ còn …s": rút lời kể hoặc giảm `clip_in`. Sau đó `$PY $S/voice.py --work $W --final output/<video_id>.mp4`.
8. **Soát bằng mắt.** Trích khung mỗi cảnh từ video cuối: phụ đề đủ dấu, không tách cụm từ (thêm cụm vào `keep_together`).
9. **SEO.** Viết `W/seo_youtube_<video_id>.md` theo `references/seo-template.md`, rồi `$PY $S/check_seo.py --work $W`.
10. **Thumbnail.** Chọn khung có biểu cảm rõ, ghi khối `thumbnail` (cảnh, giây, ≤ 4 từ, `side` là bên còn trống), `$PY $S/thumbnail.py --work $W`, mở ảnh xem chữ không che mặt nhân vật.
11. **Bàn giao.** Gửi video, SEO, thumbnail; nêu kết quả QA, tín dụng đã dùng, phần chưa kiểm (ví dụ chưa nghe bằng tai). Cập nhật `TASKS.md`, `.agent/history/CURRENT_TASK.md`. Không tự tải lên YouTube.

## Yêu cầu máy
Edge + phiên đăng nhập Flow trong `data/edge_profile`; FFmpeg có libass; `K_TTS` cạnh dự án (hoặc `K_TTS_HOME`), server CUDA `bin/cuda/audiocpp_server.exe` (voice.py tự bật/tắt); Python có `playwright`, `faster_whisper`, `numpy`, `scipy`, `Pillow` (`requirements-video.txt`).

Clip Flow mang dấu sao Gemini (dấu hiệu nội dung do AI tạo). Bản công khai giữ nguyên dấu này; ghi rõ trong mô tả video rằng hình ảnh do AI tạo.
