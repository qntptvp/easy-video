# 0013. Khung chat trợ lý trong app (phương án B)

Ngày: 2026-11-28. Trạng thái: đã duyệt (người dùng chọn B), đã làm.
Bổ sung cho `docs/decisions/0011-agent-via-claude-code.md`: vẫn là Claude Code của người dùng (P2), vẫn cùng các lớp khoá.

## Quyết định

- **Ba cách đã cân nhắc:**
  - A. Lồng terminal thật vào trang (xterm.js + ConPTY): loại, vì giao diện dòng lệnh của Claude Code trên ConPTY dễ lỗi hiển thị, khó gõ tiếng Việt, và cần thêm 2 thư viện.
  - B. Khung chat: **chọn**.
  - C. Chỉ giữ terminal riêng: vẫn còn, là mục "Hoặc mở trợ lý trong cửa sổ terminal riêng" ở tab Trợ lý.
- **Cách chạy:** mỗi tin nhắn chạy `claude -p --output-format stream-json --verbose` một lần (`app/agent/chat.py`). Tin sau truyền `--resume <session_id>` để nối tiếp cuộc trò chuyện.
- **Khoá quyền giống hệt `scripts\agent.ps1`:**
  - `--tools=`, `--strict-mcp-config`, chỉ có MCP server `easyvideo`, `--allowedTools mcp__easyvideo`;
  - file vai trò nạp bằng `--append-system-prompt-file`;
  - thư mục làm việc ngoài repo (`%LOCALAPPDATA%\easy-video-agent`, file MCP riêng là `mcp-chat.json`);
  - `ENABLE_CLAUDEAI_MCP_SERVERS=false`.
- **Tin nhắn đi qua stdin, không đặt trên dòng lệnh.**
  - Lệnh `claude` thường là file `claude.cmd`; `cmd.exe` sẽ hiểu `& | >` trong tin nhắn thành lệnh.
  - File `.cmd` được dò ra `claude.exe` thật nằm cạnh nó; chỉnh được bằng biến `CLAUDE_BIN`.
- **API:** `POST /api/agent/chat` (`app/api/agent_chat.py`) trả về SSE, mỗi dòng là một `AgentChatEvent`: `session`, `text`, `tool`, `tool_result`, `done`, `error`.
  - Chạy ngay trong request, không qua hàng đợi job: đây là chat, người dùng đang chờ câu trả lời.
  - Trình duyệt đóng hoặc bấm Dừng thì tắt Claude Code cùng các tiến trình con của nó.
- **Chặn trang web khác kích hoạt:**
  - Origin phải nằm trong `CORS_ORIGINS`.
  - Phải có header `X-EasyVideo: chat`. Header riêng buộc trình duyệt hỏi trước (CORS preflight), nên form của trang lạ không gửi được.
  - `session_id` chỉ nhận chữ số hex và dấu `-`.
- **Giao diện** (`components/AgentChat.tsx`, `lib/agent-chat.ts`):
  - Chỉ có trong editor, qua nút **Trợ lý** trên header (từ 2026-11-28 tab Trợ lý của trang ngoài chỉ còn nhật ký và lệnh mở trong terminal): khung chat thay chỗ khung thuộc tính bên phải, gắn với project đang mở (đóng bằng ×; vẫn chạy tiếp khi đóng).
  - Chọn **model** (Sonnet mặc định / Opus / Haiku / Fable; kiểm tra 2026-11-28: lần lượt là claude-sonnet-5-5, claude-opus-5-5, claude-haiku-5-5, claude-fable-5-2) và **mức suy nghĩ** (thấp / vừa mặc định / cao), nhớ theo trình duyệt. Ô model bị khoá giữa một cuộc trò chuyện, vì đổi model làm mất bộ nhớ đệm (tốn hạn mức); bấm "Trò chuyện mới" để đổi. API chỉ nhận đúng các giá trị này (`--model`, `--effort`).
  - Mỗi lần gọi tool hiện một dòng "⚙ tên · tóm tắt ✓/✗".
  - Lịch sử chat lưu trong trình duyệt, theo từng project.
  - Thay đổi của trợ lý vẫn hiện ở editor qua SSE kèm nút Hoàn tác (0011).

## Điều khoản (tra 2026-11-28)

- Trang https://code.claude.com/docs/en/legal-and-compliance:
  - không cấm người dùng đăng nhập bằng gói đăng ký của chính mình vào bản Claude Code **nguyên bản**;
  - cấm nhà phát triển đưa đăng nhập claude.ai vào sản phẩm của họ, hoặc chuyển yêu cầu **của người khác** qua gói Pro/Max.
- App này chỉ chạy `claude` có sẵn trên máy, cho đúng người dùng đó, và không đọc hay lưu thông tin đăng nhập.
- Tài liệu không nói riêng về trường hợp "trang web trên máy tự gọi `claude -p`". Đây là cách đọc hợp lý, không phải bảo đảm chính thức.
- **Nếu có lúc chia sẻ app cho người khác thì phải chuyển sang API key** (phương án P1).

## Đã thử (2026-11-28, API thử trên DB test)

- Hỏi "Có những project nào?": trợ lý gọi `list_projects` và trả lời sau khoảng 3 giây.
- Tin nhắn thứ hai dùng `--resume`: trợ lý nhớ câu hỏi trước.
- Gửi chuỗi `a & b | c > d "e"` qua stdin: chép lại nguyên văn.
- Trong editor ở 1366×768: tab Trợ lý hiện đúng, trợ lý biết project đang mở.

## Đăng nhập trên máy khác

- Trang Hệ thống đọc `claude auth status --json` và chỉ giữ: đã cài chưa, đã đăng nhập chưa, gói, hạn phiên. Không giữ token hay email.
- Chưa đăng nhập thì có nút **Đăng nhập Claude Code** (`POST /api/agent/login`, cùng cách kiểm tra Origin và header như chat). Nút mở cửa sổ chạy `claude auth login`, rồi người dùng đăng nhập trên trình duyệt. App chỉ mở cửa sổ đó, không đi qua bước đăng nhập.
- Chat từ chối khi chưa đăng nhập, kèm câu chỉ sang trang Hệ thống.

## Hạn mức (tra 2026-11-28)

- Chat dùng hạn mức của **Claude Code** trong gói Max. Theo trang hỗ trợ của Anthropic, phần này dùng chung với claude.ai: mỗi 5 giờ có một mức, và mỗi tuần có một mức. Với Cowork, tài liệu cho gói cá nhân không nói rõ.
- Xem mức đã dùng: `/usage` hoặc `/status` trong Claude Code, hoặc claude.ai → Settings → Usage.
- Mỗi lượt đều gửi lại cả cuộc trò chuyện. Bộ nhớ đệm giữ khoảng 1 giờ. Vì vậy nên bấm "Trò chuyện mới" khi chuyển sang việc khác, hoặc khi đã nghỉ lâu.

## Hệ quả

- Mỗi tin nhắn chậm thêm khoảng 1,5 giây để khởi động. Không có các lệnh `/` của Claude Code.
- Hết hạn mức hoặc mất mạng thì khung chat báo lỗi, còn editor vẫn dùng tay đầy đủ.

## Bổ sung 2026-12-01: tra web trong khung chat

Người dùng cần trợ lý tra cứu (tên loài cá, cách gọi ở Việt Nam…). Khung chat và `scripts/agent.ps1` có thêm `WebSearch` và `WebFetch` (chỉ đọc). Các việc chạy nền không có ai theo dõi và đọc chữ của người lạ (trả lời bình luận, soát phụ đề, kế hoạch tuần) vẫn không có, và được chặn thêm bằng `--disallowedTools`.

Rủi ro còn lại: trang web có thể chứa câu dụ trợ lý gọi tool của app hoặc mở một link mang dữ liệu đi. Giảm bằng: vai trò trong `agent/CLAUDE.md` coi nội dung web là dữ liệu, không đưa dữ liệu kênh vào URL hay câu tìm kiếm; mọi sửa timeline vẫn hoàn tác được; trợ lý vẫn không đăng hay xoá được gì trên YouTube.

## Câu trả lời chạy tiếp khi rời trang (2026-12-17)

Người dùng rời tab Trợ lý thì trợ lý dừng giữa chừng, và tin nhắn đang chạy cũng mất, vì câu trả lời gắn với request (dòng 22–23 ở trên). Từ nay:
- `POST /api/agent/chat` bắt đầu một lượt chạy trong `app/agent/chat_runs.py`. Sự kiện đầu tiên là `run` mang `run_id`. Lượt chạy giữ các sự kiện trong bộ nhớ của API.
- Trình duyệt đóng hay rời trang chỉ ngắt luồng sự kiện; trợ lý vẫn làm tiếp. **Chỉ nút Dừng** (`POST /api/agent/chat/runs/{id}/stop`) mới tắt trợ lý.
- Khung chat lưu sau mỗi sự kiện, kèm số sự kiện đã hiện. Quay lại trang thì nó gọi `GET /api/agent/chat/runs/{id}?after=<số đã hiện>` để xem tiếp, hoặc nhận nốt phần cuối nếu trợ lý đã xong.
- Lượt đã xong được giữ 30 phút. Nếu API khởi động lại thì các lượt đang chạy mất; khung chat báo lỗi thay vì chờ mãi.
- Áp dụng cho cả Claude Code lẫn API (0020), và cho cả khung chat trong editor lẫn tab Trợ lý. Trợ lý chạy tiếp khi không ai nhìn vẫn chỉ có các thao tác của app; mọi sửa timeline vẫn hoàn tác được.
