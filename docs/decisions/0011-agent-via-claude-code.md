# 0011. Agent là Claude Code của người dùng, gọi app qua MCP

Ngày: 2026-11-28. Trạng thái: đã duyệt; bước 1–4 xong.

Bước 4 (người dùng thử trên project Kinmedai, 2026-11-28): sửa được phụ đề, tạo được 3 Shorts, chia chapter, cắt bớt khoảng lặng đều ổn.
Bối cảnh và các phương án khác: `docs/agent-scope-proposal.md` (mục 3 và 7).

## Quyết định

- **Ai làm agent:** Claude Code của người dùng (phương án P2). Không có API key trong app, không tốn thêm tiền ngoài gói Claude Code. Đổi lại, không có nút trên giao diện: người dùng ra lệnh trong cửa sổ Claude Code mở bằng `scripts\agent.ps1`.
- **Việc:** A1–A4 (bỏ đoạn nói hỏng, sửa phụ đề theo ngữ cảnh, chọn đoạn làm Shorts, tiêu đề/mô tả/chapter). Kiểu 2: chat nhiều bước.
- **Mức tự chủ:** agent tự áp dụng rồi tóm tắt. Khi cắt nhiều (tổng hơn 30 giây hoặc hơn 10 đoạn) thì liệt kê trước và chờ người dùng đồng ý (quy định trong `agent/CLAUDE.md`).

## Cách chặn agent đi vòng qua lớp operation

Claude Code vốn có quyền chạy lệnh và đọc/ghi file. `scripts\agent.ps1` mở nó với:

1. `--tools=`: không có công cụ có sẵn nào (không shell, không đọc/ghi file, không web).
2. `--strict-mcp-config --mcp-config <file>`: chỉ có MCP server `easyvideo`. `ENABLE_CLAUDEAI_MCP_SERVERS=false`: không có các connector của claude.ai.
3. `--allowedTools mcp__easyvideo`: gọi tool của app không phải hỏi quyền từng lần.
4. Thư mục làm việc nằm **ngoài repo** (`%LOCALAPPDATA%\easy-video-agent`), để Claude Code không nạp `CLAUDE.md` dành cho lập trình viên. Hướng dẫn vai trò lấy từ `agent/CLAUDE.md`, chép sang mỗi lần mở thành `role.md` và nạp bằng `--append-system-prompt-file`. Claude Code **không** tự nạp CLAUDE.md trong thư mục này (phát hiện 2026-11-28: trước bản sửa, trợ lý chạy không có hướng dẫn vai trò, kể cả quy tắc hỏi trước khi cắt nhiều).
5. Lớp thứ hai: `agent/settings.json` cấm Bash, Read, Edit, Write…

Đã kiểm tra (2026-11-28): agent chỉ thấy đúng 14 tool `mcp__easyvideo__*`; yêu cầu chạy `dir` hay đọc file đều không làm được.

`--bare` không dùng được: chế độ đó chỉ nhận `ANTHROPIC_API_KEY`, không dùng đăng nhập Claude Code.

## MCP server

- `backend/app/agent/mcp_server.py`, thư viện `mcp` 2.3.0, chạy qua stdio.
- Gọi **REST API** như editor, với header `X-Actor: agent`. Kiểm tra dữ liệu, phiên bản, hoàn tác đều dùng chung một đường. Phiên bản do agent tạo có `actor = "agent"`.
- Không có tool tải lên, xoá file, hay thay cả timeline. Render: có từ 2026-12-02, trong giới hạn ở mục cuối.
- `apply_ops` tối đa 50 thao tác mỗi lần.
- Từ điển của kênh chỉ được ghi (`add_glossary_lines`) khi người dùng đã đồng ý trong chat.

## Thêm vào backend

- Bảng `agent_actions` (migration 0005): mỗi lần gọi tool, kể cả tool đọc và lần gọi lỗi, ghi phiên, tool, tham số, kết quả hoặc lỗi, version trước/sau, `summary` (CLAUDE.md §4.7).
- `GET /api/projects/{id}/timeline/transcript`: lời thoại theo thời gian timeline, bỏ các từ đã bị cắt (`timeline_transcript` trong `operations/planners.py`).
- `GET /api/projects/{id}/timeline/events` (SSE): báo khi phiên bản hiện tại đổi. Editor tự tải lại, và với phiên bản mới của agent thì hiện "Trợ lý: <summary>" kèm nút Hoàn tác.

## Khung chat trong app

Từ 2026-11-28 có thể chat với trợ lý ngay trong app (tab Trợ lý, cả trong editor), cùng các lớp khoá ở trên: `docs/decisions/0013-agent-chat.md`. `scripts\agent.ps1` vẫn dùng được.

## Hệ quả

- Hết hạn mức Claude Code thì chỉ mất trợ lý. Editor vẫn dùng tay đầy đủ (nguyên tắc 5, 6).
- Muốn chuyển sang P1 (API key, có nút trên giao diện) sau này: giữ nguyên các tool, chỉ thay "ai gọi tool".

## Bổ sung 2026-12-02: trợ lý được render

Chủ kênh duyệt, để trợ lý tự soát Short trước khi báo xong (sửa → render → xem khung hình → sửa tiếp):

- Tool `render_video` gọi `POST /api/projects/{id}/renders` với `X-Actor: agent` rồi đợi tối đa 4 phút. `get_render_frames` xem khung hình bản render mới nhất (`GET /api/projects/{id}/renders/latest/frame`): khung dọc, zoom, chữ, phụ đề, đúng như người xem thấy.
- API áp 4 giới hạn khi người gọi là trợ lý:
  1. Mỗi project chỉ một bản render đang chờ hoặc đang chạy (409).
  2. Phiên bản đã có bản render, của ai cũng vậy: trả lại bản đó, không render lại.
  3. Chỉ video dưới 3 phút (422). Dài hơn thì trợ lý hỏi chủ kênh, chủ kênh bấm Xuất video.
  4. Khi bản mới xong, các bản render cũ **do trợ lý tạo** của project đó bị xoá file, trừ bản còn bản nháp đăng YouTube hoặc Short trong kế hoạch đang dùng (`renders.in_use`). Bản do chủ kênh render không bao giờ bị đụng.
- Render không gửi gì lên YouTube; đăng vẫn chỉ do chủ kênh bấm.
