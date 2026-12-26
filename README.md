# google-flow-mcp

MCP server giúp các agent lập trình AI (Claude Code, Codex, Antigravity, Cursor, OpenCode…) điều khiển **Google Flow** (https://flow.google.com) qua trình duyệt thật (Playwright + Chrome DevTools Protocol), rồi hậu kỳ thành video MP4 hoàn chỉnh bằng FFmpeg.

*English: an MCP server that lets AI coding agents drive Google Flow through a real Edge/Chrome session (Playwright over CDP) and assemble the clips into a finished MP4 with FFmpeg. Docs are in Vietnamese.*

> Dự án không chính thức, không liên quan tới Google. Nó tự động hoá giao diện web bằng chính tài khoản của bạn; bạn chịu trách nhiệm tuân thủ điều khoản của Google Flow. Tạo video tốn tín dụng Flow của bạn.

## Tính năng
- 20+ tool MCP: kiểm tra phiên (`flow_status`), mở trình duyệt (`flow_launch_browser`), nối CDP (`flow_connect_cdp`), nạp phiên (`flow_import_session`), tạo dự án, tải tài nguyên, sinh ảnh/video (`flow_generate_image`, `flow_generate_video`, `flow_wait_generation`), Scene Builder (`flow_scene_action`), tải clip (`flow_download_media`), chạy storyboard nhiều cảnh có checkpoint (`flow_run_storyboard`), ghép video (`flow_assemble_final_video`), đo media (`flow_probe_media`), soi và hiệu chỉnh selector khi giao diện Flow đổi (`flow_inspect_ui`, `flow_calibrate_selector`).
- Gặp màn hình đăng nhập/CAPTCHA thì **dừng** và trả `status="action_required"`, không tự vượt.
- Phiên đăng nhập nằm trong hồ sơ trình duyệt cục bộ `data/edge_profile` (đã nằm trong `.gitignore`), không gửi đi đâu.
- Skill **`tao-video-hoat-hinh`** (`.claude/skills/`): từ một chủ đề ra trọn bộ video hoạt hình thiếu nhi có lời kể, phụ đề, nhạc nền, kiểm lỗi tự động, file SEO YouTube và thumbnail.

## Yêu cầu
- Windows 10/11 (đã kiểm), Python ≥ 3.11, Microsoft Edge hoặc Google Chrome, FFmpeg/FFprobe có libass trong `PATH`.
- Tài khoản Google dùng được Google Flow.

## Chạy nhanh trên Windows (bản .zip)
1. Giải nén `google-flow-mcp_v*.zip` vào một thư mục cố định (ví dụ `D:\google-flow-mcp`). Đừng chuyển thư mục sau khi cài, vì agent ghi nhớ đường dẫn tuyệt đối.
2. Nhấp đúp **`1_CAI_DAT.bat`**. Bộ cài:
   - tìm Python 3.11+ (thiếu thì hỏi cài bằng `winget`), tạo môi trường riêng `.venv` và cài thư viện;
   - kiểm tra Microsoft Edge và FFmpeg (thiếu FFmpeg thì hỏi cài bằng `winget`);
   - hỏi từng agent tìm thấy trên máy (Codex, Claude Code, Antigravity) có muốn kết nối MCP `google-flow` không;
   - ghi `mcp_config_mau.json` (đường dẫn đã điền sẵn) để dán vào Cursor, Claude Desktop hay client khác;
   - khởi động thử server và báo đủ 21 tool.
3. Nhấp đúp **`2_MO_EDGE_FLOW.bat`**: mở Edge với cổng điều khiển cố định **9222** và hồ sơ riêng `data\edge_profile`. Đăng nhập Google Flow **một lần** trong cửa sổ này; các lần sau phiên được giữ lại.
4. Khởi động lại agent rồi yêu cầu, ví dụ: *"dùng google-flow kiểm tra trạng thái rồi tạo một video 8 giây về …"*.

`3_KIEM_TRA.bat` kiểm tra lại bất cứ lúc nào: server, số tool, Edge ở cổng 9222, FFmpeg. Chạy lại `1_CAI_DAT.bat` không làm hỏng gì: nó dùng lại `.venv` và cập nhật mục `google-flow` của từng agent.

Lưu ý:
- Mỗi lần dùng, mở Edge bằng `2_MO_EDGE_FLOW.bat` (không phải biểu tượng Edge thường), vì chỉ cửa sổ này mở cổng 9222. Cửa sổ Edge thường của bạn vẫn dùng song song được.
- Codex hỏi duyệt trước khi gọi tool MCP: bấm đồng ý. Ở chế độ `codex exec` không tương tác, lệnh gọi tool sẽ bị từ chối.
- Thư mục `data\` chứa phiên đăng nhập Google của bạn: đừng gửi thư mục này cho người khác.

## Cài thủ công (mọi hệ điều hành)
```powershell
git clone https://github.com/duykhanhbv-bit/google-flow-mcp.git
cd google-flow-mcp
python -m pip install -r requirements.txt
python -m playwright install chromium   # chỉ cần cho bộ test hoặc chế độ playwright_headless
```

Đăng nhập: mở Edge/Chrome với `--remote-debugging-port=9222 --user-data-dir=<thư mục hồ sơ riêng>` (Windows: `2_MO_EDGE_FLOW.bat` hoặc `launch_flow_chrome.bat`), rồi đăng nhập Google Flow. Cách khác: `flow_connect_cdp("http://127.0.0.1:9223")` để gắn vào trình duyệt đã đăng nhập đang mở cổng CDP khác, hoặc `flow_import_session("<file cookie JSON>")`. File cookie là bí mật: không đưa vào repo.

Kết nối agent (lệnh chạy server: `python <đường_dẫn_repo>/run_mcp.py`, giao thức stdio):

**Claude Code**
```powershell
claude mcp add google-flow -s user -- python C:\path\to\google-flow-mcp\run_mcp.py
```

**Codex**
```powershell
codex mcp add google-flow -- python C:\path\to\google-flow-mcp\run_mcp.py
```

**Antigravity**: chạy `install_antigravity.bat` (ghi vào `%USERPROFILE%\.gemini\config\mcp_config.json`, có sao lưu file cũ).

**Client khác** (Cursor, Claude Desktop…):
```json
{ "mcpServers": { "google-flow": { "command": "python", "args": ["C:/path/to/google-flow-mcp/run_mcp.py"], "env": { "PYTHONUTF8": "1" } } } }
```

Biến môi trường tuỳ chọn: `FLOW_MCP_DATA_DIR`, `FLOW_MCP_OUTPUT_DIR`, `FLOW_MCP_PROFILE_DIR`. Cấu hình mẫu: `config/settings.example.json`.

## Skill dựng video hoạt hình
- Claude Code: `/tao-video-hoat-hinh <chủ đề>` (ví dụ `/tao-video-hoat-hinh bé tập đánh răng`). Agent khác: đọc `.claude/skills/tao-video-hoat-hinh/SKILL.md`.
- Cần thêm `pip install -r requirements-video.txt`, GPU NVIDIA cho kiểm giọng bằng Whisper, và một server TTS tiếng Việt tương thích (skill mặc định dùng K_TTS đặt cạnh repo hoặc trỏ bằng `K_TTS_HOME`; có thể thay hàm `synth()` trong `scripts/voice.py` bằng TTS khác).
- Skill `google-flow-director` (`.agents/skills/`) hướng dẫn agent dùng trực tiếp các tool MCP.

## Kiểm thử
```powershell
.\3_KIEM_TRA.bat
python -m pytest -q tests/
python scripts/verify_mcp_e2e.py
```
Test dùng máy chủ Flow giả lập (`tests/mock_flow_server.py`), không cần tài khoản Google.

## Đóng gói bản .zip
`python scripts/build_release.py` tạo `dist/google-flow-mcp_v<phiên bản>.zip` chỉ từ các file được git theo dõi hoặc không bị `.gitignore` chặn (không có `data/`, `output/`, `.venv/`), rồi quét lộ thông tin cá nhân trước khi ghi.

## Bảo mật
- Không commit `data/` (hồ sơ trình duyệt, phiên đăng nhập), file cookie, `.env`.
- `run_mcp.py` chỉ dùng `stdout` cho giao thức MCP; log ghi ra `stderr` và `data/logs/`.

## Giấy phép
MIT
