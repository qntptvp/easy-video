# 0020. Trợ lý qua API kiểu OpenAI (bên cạnh Claude Code)

Ngày: 2026-12-17. Trạng thái: đã duyệt (người dùng duyệt 2026-12-17), đã làm. Trước mắt chỉ dùng cho khung chat.
Bổ sung cho `0011-agent-via-claude-code.md` và `0013-agent-chat.md`.

## Vì sao

Chủ kênh có proxy AI trên máy, nói giao thức OpenAI `/v1/chat/completions` (model `gemini-4-flash`). Họ muốn dùng proxy này làm trợ lý khi không muốn tốn hạn mức Claude.

## Quyết định

- **Ô Model trong khung chat có thêm lựa chọn "API · <tên model>".**
  - Chỉ hiện khi đã cài ở trang Hệ thống, mục **Trợ lý qua API**.
  - API nhận `model: "api"` trong `POST /api/agent/chat`. Với lựa chọn này app không cần Claude Code.
- **App tự chạy vòng gọi tool** (`app/agent/openai_chat.py`).
  - Lý do: Claude Code tự lo vòng "nghĩ → gọi tool → đọc kết quả", còn chat completion chỉ trả lời một lượt.
  - Cách chạy:
    1. App bật đúng MCP server mà Claude Code dùng (`app.agent.mcp_server`, qua stdio).
    2. Các tool của server được đưa cho model dưới dạng `tools`/function.
    3. Model xin gọi tool nào thì app gọi tool đó và gửi kết quả lại.
    4. Lặp tới khi model trả lời bằng chữ, tối đa 40 lượt mỗi tin nhắn.
  - Kết quả là cùng bộ tool, cùng giới hạn, cùng nhật ký `agent_actions`. Mọi sửa đổi vẫn là phiên bản hoàn tác được. Trợ lý vẫn không đăng hay xoá gì trên YouTube.
- **Không có WebSearch/WebFetch.** Lời dặn đầu vai trò nói rõ điều này. Lời dặn cũng giải thích rằng tool `mcp__easyvideo__X` trong `agent/CLAUDE.md` chính là function `X`.
- **Ảnh tool trả về** (khung hình, bản render):
  - Gửi kèm ngay sau kết quả tool, dưới dạng một tin `user` có `image_url` base64, vì tin `tool` chỉ chứa được chữ.
  - Hết lượt thì bỏ ảnh khỏi lịch sử, để các lượt sau không nặng.
- **Cài đặt:**
  - Địa chỉ và model lưu ở `data/assistant/llm.json`.
  - Key mã hoá DPAPI cho tài khoản Windows này (như token YouTube), lưu ở `data/assistant/llm-key.bin`. Không bao giờ để trong repo hay `.env`, và API không bao giờ trả key ra.
  - Địa chỉ chỉ nhận `http(s)`. Không được chứa tài khoản, `?` hay `#`. Nếu dán cả đường dẫn `.../chat/completions` thì app tự cắt về gốc.
- **Cuộc trò chuyện:** mỗi cuộc là một file JSON trong `%LOCALAPPDATA%\easy-video-agent\api-sessions\<uuid>.json`, giữ tối đa 400 tin.
- **Chặn trang lạ:**
  - `PUT/DELETE /api/agent/llm` và `POST /api/agent/llm/test` cần Origin hợp lệ và header `X-EasyVideo: settings`, giống chat và đăng nhập. Lý do: key được gửi tới địa chỉ đã cài kèm mỗi tin nhắn.
  - `GET /api/agent/llm` chỉ trả địa chỉ, model và việc đã có key hay chưa.

## Đã thử (2026-12-17, proxy trên máy, `gemini-4-flash`)

- Hỏi đáp thường: khoảng 3–10 giây.
- Gọi tool: model gọi `get_timeline` và `get_captions` song song, rồi trả lời đúng độ dài, số clip và câu phụ đề đầu tiên.
- Nối tiếp cuộc trò chuyện: model nhớ project đang nói tới.
- Xem ảnh qua `get_render_frames`: mô tả đúng chữ tiêu đề trên bản render. Ảnh gửi thẳng mất khoảng 35 giây.
- Qua HTTP (`POST /api/agent/chat` với `model: "api"`): luồng SSE đúng thứ tự `session → tool → tool_result → text → done`.

## Sửa sau lần dùng thật đầu tiên (2026-12-17)

- **Lỗi:** hỏi "Short này cải tiến được gì?" trên project cá cam thì bị quá giờ.
  - Model đã xem 7 khung hình. Ở lượt gọi kế tiếp, app gửi lại cả 7 ảnh cùng lịch sử dài, và proxy không trả lời trong 300 giây.
  - Gửi lại đúng lượt đó mà bỏ ảnh thì chỉ mất 9 giây. Gửi riêng 7 ảnh cũng chỉ mất 12,5 giây.
- **Cách sửa:**
  - Ảnh chỉ đi một lần, ở lượt ngay sau tool đã trả ảnh về. Các lượt sau chỉ nhận một dòng ghi chú thay cho ảnh.
  - Mỗi lượt chờ tối đa 180 giây.
  - Khi quá giờ, mất kết nối, hoặc API trả lỗi 429 hay 5xx thì app tự thử lại 1 lần. Lỗi 401 (sai key) thì không thử lại.
- **Sau khi sửa:** chạy lại cùng câu hỏi thì trả lời trong 29 giây, gồm 7 lần gọi tool và xem 9 khung hình.

## Rủi ro và giới hạn

- **Proxy dùng cookie của trang web Gemini.** Proxy tự nhận là `fp_gemini_web`, tức nó điều khiển trang web bằng cookie đăng nhập chứ không qua API chính thức. Google không cho truy cập tự động kiểu này, nên tài khoản Google có thể bị hạn chế. Cách an toàn hơn là dùng API key chính thức của Google AI Studio:
  - Google có địa chỉ kiểu OpenAI, nên chỉ cần đổi Địa chỉ và Key, không phải sửa code.
  - Theo tài liệu của Google, địa chỉ đó là `https://generativelanguage.googleapis.com/v1beta/openai`. Chưa thử trên máy.
- **Chậm hơn Claude Code.** Mỗi lượt mất vài giây tới vài chục giây, mà một việc dựng cần hàng chục lượt.
- **Model khác có thể theo quy tắc trong `agent/CLAUDE.md` kém hơn.**
- **Việc chạy nền vẫn chỉ dùng Claude Code:** trả lời bình luận, kế hoạch tuần, soát phụ đề. Muốn chuyển các việc này sang API thì quyết định riêng, sau khi đã dùng thử khung chat.
- **Nội dung trò chuyện và ảnh khung hình được gửi tới địa chỉ đã cài.** Trang Hệ thống có ghi rõ điều này.

## Chọn model trong khung chat (2026-12-17)

- `GET /api/agent/llm/models` đọc danh sách `GET {địa chỉ}/models` của API (proxy hiện có 37 model).
- Khung chat: khi chọn "API", ô "Suy nghĩ" đổi thành "Model API" để chọn model cho từng tin nhắn (`api_model` trong `POST /api/agent/chat`), đổi được giữa cuộc trò chuyện. Model lưu ở trang Hệ thống là mặc định; ô Model ở đó gợi ý theo danh sách của API.

## Gemini báo đã dựng xong trong khi chưa làm gì (2026-12-17)

Người dùng nhờ dựng một Short mực khác. Gemini gửi cả kế hoạch trong một lượt: tạo project, rồi sửa, đọc lời, render một project có id do nó tự đoán. Vì id đó không tồn tại, mọi bước sau `create_project` đều báo `project not found`. Nó còn tự viết "kết quả tool" vào câu trả lời, rồi vẫn báo là đã dựng xong. Kết quả thật chỉ là hai project chứa nguyên video 13 phút.

Đã sửa trong vòng gọi tool:
- Trong một lượt, chỉ các tool đọc (`get_`, `list_`, `search_`, `operation_help`, `browse_files`) được chạy cùng nhau. Sau một tool thay đổi dữ liệu, hoặc một tool báo lỗi, các lệnh gọi còn lại của lượt đó không chạy. Model nhận về "BỎ QUA, chưa chạy…" và phải gọi lại khi đã có kết quả thật.
- Một tool thay đổi dữ liệu mà được gửi cùng lượt, sau các tool đọc, cũng không chạy. Lý do: tham số của nó được viết trước khi có kết quả của các tool đọc kia. Ví dụ: Gemini gửi `propose_short` kèm `search_library` trong một lượt, với một mã file tự bịa, và app báo "không có file này trong thư viện".
- Câu trả lời có kèm lệnh gọi tool mà chứa "[Tool result for…" (kết quả do model tự viết) thì bị bỏ: không hiện ra, không lưu lại.
- Nếu trong lúc làm có tool báo lỗi, app thêm một dòng cuối câu trả lời nói rõ số lỗi, để người dùng kiểm tra lại.
- Phần hướng dẫn đầu cuộc trò chuyện dặn thêm: gọi từng bước, không đoán id, tool báo lỗi nghĩa là việc đó chưa xong.

## Hỗ trợ SSE và chuẩn Anthropic `/v1/messages` (2026-12-22)

- Một số proxy (như `http://localhost:20127/v1`) mặc định trả luồng SSE (`chat.completion.chunk`) khi không ghi rõ `"stream": false`, khiến app báo lỗi không đúng dạng JSON.
- `complete()` nay gửi `"stream": false` rõ ràng và tự ghép các chunk SSE nếu server vẫn trả luồng.
- Thêm chọn **Chuẩn API** trong mục Trợ lý qua API (`OpenAI /chat/completions` mặc định, hoặc `Anthropic /v1/messages` gửi `x-api-key`, `anthropic-version`, chuyển đổi `system`, `tool_use`/`tool_result` và ảnh base64). `normalize_base_url` cũng cắt bớt `/messages` nếu dán cả đường dẫn đầy đủ.
- Nút **Thử kết nối** trên trang Hệ thống lưu luôn giá trị đang nhập trước khi gọi `/test`, tránh thử nhầm địa chỉ cũ trên đĩa.
- Trong một lượt hỏi, giữ tối đa 2 đợt ảnh gần nhất (`KEEP_PIC_BATCHES = 2`) và chặn gọi lặp lại y hệt một lệnh đọc khi chưa có chỉnh sửa nào ở giữa (trừ các lệnh theo dõi tiến độ `get_file_status`, `get_narration`), tránh vòng lặp 40 lượt khi model xem ảnh theo nhiều phần. Khi lưu lịch sử vẫn bỏ hết ảnh.
- `get_narration(project_id, job_id)` chờ tối đa 3 phút ngay trong tool (giống `render_video`) để không tốn 10–15 lượt hỏi vòng lặp khi chờ TTS, thêm `recent_comments` vào nhóm tool đọc được phép gọi song song, và tăng trần `MAX_TURNS` lên 60 cho các lượt tự dựng Short hoàn chỉnh.
