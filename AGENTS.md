# Quy ước dự án `mcp_google_flow`

- Ngôn ngữ tài liệu: Tiếng Việt có dấu Unicode UTF-8.
- Tên file đầu ra: không dấu, không khoảng trắng, phân cách bằng `_`, phiên bản `_v1.0`.
- `run_mcp.py` chạy qua giao thức MCP stdio: tuyệt đối không in văn bản thường ra `stdout`; mọi log ghi ra `stderr` và `data/logs/mcp_server.log`.
- Không tự ý vượt CAPTCHA hoặc màn hình đăng nhập Google: khi phát hiện cổng xác minh/đăng nhập phải dừng và trả `status="action_required"`.
- Mọi script `.bat` lưu dạng ASCII thuần (không BOM) kèm `@chcp 65001 >nul 2>&1`; mọi script `.ps1` có tiếng Việt lưu dạng UTF-8 with BOM và ép font `Consolas`.
- Duy trì cập nhật `TASKS.md` và `.agent/history/CURRENT_TASK.md`.
