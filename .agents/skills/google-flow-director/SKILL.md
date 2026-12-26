---
name: google-flow-director
description: Quy trình điều khiển Google Flow qua MCP `google-flow` từ Antigravity để dựng video hoàn chỉnh (tạo dự án, nhân vật/ảnh nhất quán, sinh clip Veo, Scene Builder, tải xuống và ghép hậu kỳ FFmpeg).
---

# Đạo diễn Video Google Flow qua MCP (`google-flow`)

## 1. Kiểm tra kết nối trước khi chạy (Pre-flight)
1. Gọi `flow_status`.
2. Nếu `cdp_reachable=false` hoặc `auth_state="not_connected"`: gọi `flow_launch_browser` (mặc định mở Microsoft Edge tại `https://flow.google.com/`, hoặc nhắc người dùng mở `2_MO_EDGE_FLOW.bat` (Edge cổng 9222)).
3. Nếu nhận `status="action_required"` (`login_required` hoặc `captcha_required`):
   - **Dừng ngay**, không thử vượt CAPTCHA hay thao tác tiếp.
   - Nếu là `login_required`: gọi `flow_get_signin_link(copy_to_clipboard=True)` để lấy & copy link Sign-In (`https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fflow.google.com%2F`) cho người dùng dán sang trình duyệt đã đăng nhập sẵn (rồi gắn bằng `flow_connect_cdp` nếu trình duyệt đó mở CDP, hoặc nạp cookie JSON qua `flow_import_session`, hoặc đăng nhập trực tiếp 1 lần trên Edge CDP của MCP).
   - Nếu là `captcha_required`: hướng dẫn người dùng xác minh trực tiếp trên cửa sổ trình duyệt rồi gọi lại tool.

## 2. Kiểm tra và tự hiệu chỉnh UI nếu DOM thay đổi
- Khi chạy lần đầu trên giao diện Google Flow mới hoặc gặp lỗi không tìm thấy nút:
  1. Gọi `flow_inspect_ui(max_elements=80, save_screenshot=True)` để đọc DOM thật (`dataTestId`, `ariaLabel`, `placeholder`, `text`).
  2. Gọi `flow_calibrate_selector(action_key=..., strategies_json=...)` để lưu selector mới vào `config/selectors.json` và kiểm tra khớp ngay.

## 3. Lập Storyboard JSON chuẩn
Đảm bảo mỗi video có cao trào rõ, chuyển động nhân vật/máy quay (tránh ảnh tĩnh), đồng bộ nhân vật bằng `ingredient_paths` hoặc `first_frame_path`:
```json
{
  "storyboard_id": "demo_flow_v1.0",
  "title": "Demo Storyboard",
  "project_name": "Demo Flow Project",
  "scenes": [
    {
      "scene_id": "canh_01",
      "prompt": "Wide tracking shot of a young Vietnamese engineer walking into a sunlit workshop, cinematic 24fps",
      "mode": "text_to_video",
      "aspect_ratio": "16:9",
      "add_to_scene": true
    },
    {
      "scene_id": "canh_02",
      "prompt": "Close-up of holographic blueprint glowing above the workbench, smooth camera orbit",
      "mode": "text_to_video",
      "aspect_ratio": "16:9",
      "extend_prompt": "Camera pulls back revealing the finished prototype",
      "add_to_scene": true
    }
  ],
  "audio_mix": {
    "bgm_volume": 0.18,
    "crossfade_sec": 0.4,
    "target_width": 1280,
    "target_height": 720,
    "target_fps": 24
  }
}
```

## 4. Thực thi & Nghiệm thu khách quan
1. Gọi `flow_save_storyboard(storyboard_json=...)`.
2. Gọi `flow_run_storyboard(storyboard_id=..., auto_assemble=True)`.
   - Nếu dừng giữa chừng do `action_required`, sau khi người dùng xác minh xong chỉ cần gọi lại `flow_run_storyboard` — hệ thống tự bỏ qua các cảnh đã hoàn thành.
3. Gọi `flow_probe_media(file_path=...)` trên file MP4 đầu ra để xác nhận thời lượng, độ phân giải, codec và luồng âm thanh trước khi bàn giao.
