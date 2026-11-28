# Vai trò và phạm vi của agent (giai đoạn 3) — để người dùng quyết định

> Trạng thái: **ĐÃ CHỌN** (người dùng, 2026-11-28): làm A1–A4, kiểu 2 (chat nhiều bước), chạy bằng P2 (Claude Code của bạn). Thiết kế ở mục 7, **đã duyệt**; bước 1–3 **xong 2026-11-28** (`docs/decisions/0011-agent-via-claude-code.md`), bước 4 chưa làm. Trước đó (2026-11-27): hoãn, chọn P3.
> Bối cảnh: `docs/next-phases-plan.md` mục 2. Tra tài liệu Agent SDK (2026-11-27): sản phẩm tự xây **không được dùng đăng nhập claude.ai**, phải dùng API key, tính tiền theo token.

## 1. Agent dùng để làm gì

Những việc **không cần hiểu nội dung** đã chạy tự động, không có LLM, không tốn tiền:
- tự cắt khoảng lặng (không cắt vào từ);
- bỏ tiếng đệm;
- tạo phụ đề từ lời thoại, xuất SRT;
- render.

Agent chỉ đáng dùng cho những việc **cần hiểu nội dung lời nói**, là những việc mà quy tắc cố định không làm được:

| # | Việc | Ví dụ với video của kênh | Dạng |
|---|---|---|---|
| A1 | **Bỏ đoạn nói hỏng, nói lại** | Nói vấp, nói lại câu, câu bỏ dở ("cái này… à không, cái kia") → giữ lần nói cuối | Đề xuất danh sách `cut_range` |
| A2 | **Sửa chữ phụ đề theo ngữ cảnh** | "cá chích" → "cá trích", "kẹo muối" → "củ cải muối"; gợi ý thêm vào từ điển | Đề xuất `set_caption` + luật từ điển |
| A3 | **Chọn đoạn hay để làm Shorts** | 3–5 đoạn 30–60 giây đáng xem nhất của video 17 phút, kèm lý do | Đề xuất các khoảng thời gian; tạo project mới từ đoạn được chọn |
| A4 | **Tiêu đề, mô tả, chapter YouTube** | Mốc chương "00:00 Giới thiệu cá Kinmedai, 02:10 Đánh vẩy…" từ lời thoại | Văn bản; không đụng timeline (gắn với giai đoạn 4) |
| A5 | **Làm theo yêu cầu bằng lời** | "Bỏ đoạn tôi nói về giá cá", "đưa đoạn nếm thử lên đầu làm mở bài" | Nhiều bước operation |
| A6 | **Gợi ý chỗ chèn b-roll** | Lúc nói "cho vào nồi" thì gợi ý clip có cái nồi trong thư viện | Cần mô tả nội dung b-roll, mà hiện chưa có. **Khó, để sau** |

**Không làm** (giữ nguyên CLAUDE.md §4 và §12):
- Không đụng file media.
- Không tự render, không tự tải lên, không xoá asset.
- Không thay cả timeline bằng một JSON.
- Không có việc nào mà chỉ agent làm được: mọi kết quả đều là operation thường, giao diện cũng làm được bằng tay.

**Nhận xét quan trọng:** A1–A4 thực chất là **một lần gọi model, không cần vòng lặp agent**. Gửi lời thoại kèm yêu cầu, nhận về một danh sách đề xuất có cấu trúc, app kiểm tra rồi cho bạn duyệt. Chỉ A5 (và A6) mới cần agent thật, tức là model tự quyết bước tiếp theo qua nhiều lượt.

## 2. Hai kiểu tích hợp

### Kiểu 1 — "Trợ lý một lần gọi" (cho A1–A4)

- Mỗi tính năng là một nút trên giao diện. Ví dụ "✨ Tìm đoạn nói hỏng" mở danh sách đề xuất. Mỗi đề xuất có **giờ, chữ, lý do**, và ô chọn để bạn chọn giữ hay bỏ.
- Bạn chọn xong bấm "Áp dụng". Các đề xuất đã chọn thành **một phiên bản** timeline (`actor=agent`), hoàn tác được.
- Model trả về JSON theo schema, bằng structured outputs. App kiểm tra bằng Pydantic, kiểm tra cả việc khoảng thời gian có nằm trên timeline không. Model không bao giờ tự sửa timeline.
- Chạy trong worker (job `assist_*`). Hết hạn mức thì job chuyển `waiting_quota`; mọi thứ khác vẫn dùng tay được.
- **Dễ kiểm soát chi phí:** một lần gọi cho một video.

### Kiểu 2 — Agent nhiều bước (cho A5)

- Có khung chat "Trợ lý". Model có các tool: xem timeline, xem lời thoại, áp dụng operation, chạy planner. Nó tự quyết làm gì tiếp, tối đa N bước.
- Mỗi bước là một phiên bản timeline, hoàn tác được. Có nút Dừng. Mọi bước ghi vào bảng `agent_actions`.
- Khó đoán chi phí hơn (nhiều lượt), và cần thiết kế kỹ hơn.

**Đề xuất:** làm Kiểu 1 trước (A1, A2, rồi A3, A4), đo chất lượng và chi phí trên video thật. Kiểu 2 chỉ làm nếu thấy cần.

## 3. Chạy bằng gì, ai trả tiền

| Phương án | Cách hoạt động | Chi phí | Ưu | Nhược |
|---|---|---|---|---|
| **P1. API key trong app** (gói `anthropic`) | App tự gọi Claude, có nút trên giao diện | Theo token, tính riêng với gói Claude Code | Bấm nút là chạy, không cần mở terminal; kiểm soát chặt tool nào được dùng | Phải tạo API key và nạp tiền tại console.anthropic.com |
| **P2. Claude Code của bạn làm agent** | App mở các operation cho Claude Code dùng (qua MCP server hoặc CLI); bạn ra lệnh trong Claude Code | Nằm trong gói Claude Code đang có | Không tốn thêm tiền | Không có nút trên giao diện, phải mở terminal. Claude Code có sẵn quyền đọc/ghi file và chạy lệnh, nên phải cấu hình chặn, nếu không agent có thể đi vòng qua lớp operation (trái nguyên tắc 1 và 2) |
| **P3. Chưa làm agent** | Tiếp tục các mục 2d, G1, giai đoạn 4 | 0 | Không phát sinh chi phí | Không có A1–A5 |

**Ước tính chi phí P1 (chưa đo, sẽ đo trước khi làm tiếp):**
- Lời thoại video 17 phút khoảng 1.000 từ, cỡ 5–15 nghìn token (tiếng Việt tốn token hơn tiếng Anh).
- Một lần "Tìm đoạn nói hỏng" với Claude Opus 5.5 ($4 / 1 triệu token vào, $20 / 1 triệu token ra) khoảng **0,05–0,3 USD**.
- Agent nhiều bước (Kiểu 2) có thể gấp 5–20 lần mức đó.

## 4. Đầu vào: lời thoại + khung hình chính (bổ sung 2026-11-27)

Người dùng đề xuất cho AI xem vài khung hình của video. Hướng này hợp, nhưng nên dùng **kèm** lời thoại, không thay lời thoại.

- **Lời thoại có thời gian** vẫn là nguồn chính cho kênh nói nhiều. A1–A4 chủ yếu dựa vào nó.
- **Khung hình chính theo cảnh:** dò chuyển cảnh (đã chạy trên máy, không tốn tiền) rồi lấy mỗi cảnh một khung hình. Ghép thành **một ảnh lưới** có ghi thời điểm từng ô.
  - Đã có sẵn ảnh ghép nhiều khung hình nhỏ cho dải hình trên timeline, có thể dùng lại.
  - Gửi một ảnh lưới tốn ít token hơn nhiều so với gửi từng ảnh (với Claude, mỗi ảnh khoảng 1.000–1.600 token tuỳ kích thước).
- **Gửi model cùng lúc:** lời thoại có thời gian + ảnh lưới có thời điểm. Model sẽ hiểu được "ở giây X, người nói Y, trong hình có Z".
- **Những việc mới làm được nhờ ảnh:**
  - A6 (gợi ý chèn b-roll): mô tả nội dung từng file b-roll một lần rồi lưu lại, sau đó so với lời thoại.
  - Chọn khung hình làm thumbnail.
  - Đặt chữ hoặc logo không che mặt người.
  - Chọn vị trí khung (`frame_x`) khi cắt Short dọc.
  - Phát hiện đoạn hình hỏng: mờ, tối, rung.
- **Giới hạn:** vài khung hình rời không cho biết chuyển động, nhịp hay âm thanh. Không dùng ảnh để quyết định cắt theo lời.
- **Riêng tư:** khung hình sẽ được gửi ra dịch vụ ngoài. Muốn giữ trên máy thì dùng mô hình đọc ảnh chạy cục bộ (mục 5).
- **Nguyên tắc giữ nguyên:** ảnh chỉ là thêm thông tin. Agent vẫn chỉ đề xuất các operation, người dùng duyệt.

## 5. Nhà cung cấp model (không bắt buộc Claude)

CLAUDE.md §4.6 đã quy định LLM nằm sau một interface (`agent/`), nên **đổi nhà cung cấp không phải sửa lõi**. Cần một model **hiểu** cả chữ lẫn ảnh, và trả về JSON theo schema.

| Nhà cung cấp | Ghi chú |
|---|---|
| Anthropic Claude (API key ở console.anthropic.com) | Đọc được ảnh, có structured outputs. Không dùng được đăng nhập claude.ai (mục đầu) |
| Google Gemini | Đọc được ảnh; theo tài liệu của Google thì nhận được cả file video trực tiếp. Cần kiểm tra giá và giới hạn lúc làm |
| OpenAI (GPT có thị giác) | Đọc được ảnh, có structured outputs |
| ByteDance Seed qua BytePlus ModelArk | Có mô hình đọc ảnh (Seed-VL), API kiểu OpenAI. Chưa xác minh tên model và giá hiện hành |
| Chạy trên máy (ví dụ Qwen-VL bản nhỏ) | Không tốn tiền, không gửi dữ liệu ra ngoài. Với 6 GB VRAM chỉ chạy được bản nhỏ đã lượng tử hoá, nên chậm hơn và kém hơn. Hợp hướng "local trước" (`docs/generative-proposal.md`) |

**Seedance không thuộc nhóm này.** Seedance là mô hình **tạo** video (từ chữ hoặc ảnh), không phải mô hình **đọc** video. Nếu dùng thì nó thuộc lớp AI tạo sinh (`docs/generative-proposal.md`), ví dụ tạo một cảnh b-roll ngắn, chứ không phải agent phân tích video.

Đề xuất khi làm giai đoạn 3: đo cùng một bộ việc (A1, A3, A6) trên 2–3 nhà cung cấp với video thật của kênh, so chất lượng tiếng Việt và chi phí, rồi mới chọn.

## 6. Câu hỏi để chốt

1. Trong A1–A6, việc nào **thật sự có ích** cho cách bạn làm video? Việc nào bỏ được?
2. Kiểu 1 (trợ lý một lần gọi, bạn duyệt từng đề xuất) có đủ không, hay bạn muốn có khung chat ra lệnh bằng lời (Kiểu 2)?
3. Chạy bằng gì: P1 (API key, có nút trên giao diện, tốn tiền theo lần), P2 (Claude Code, không tốn thêm, nhưng phải mở terminal), hay P3 (để sau)?
4. Nếu chọn P1: bạn tự tạo API key ở console.anthropic.com và đặt vào `.env` (tôi không tạo tài khoản hay nhập khoá). Bạn muốn giới hạn chi phí mỗi tháng bao nhiêu?

## 7. Thiết kế đã chọn: Claude Code làm agent qua MCP

### Cách chạy

- Bạn chạy `scripts\agent.ps1`. Lệnh này mở Claude Code trong một thư mục riêng `agent-workspace/` với cấu hình khoá chặt:
  - `--tools ""`: tắt hết công cụ có sẵn (không chạy lệnh, không đọc, sửa hay ghi file, không lên web);
  - `--strict-mcp-config --mcp-config`: chỉ nạp MCP server của app;
  - `--allowedTools mcp__easyvideo`: chỉ dùng tool của app, không hỏi quyền từng lần.

  Nhờ vậy agent **không đi vòng** qua lớp operation được (đây là nhược điểm của P2 ở mục 3).
- `agent-workspace/CLAUDE.md` mô tả vai trò của agent: chỉ sửa qua tool, tóm tắt trước khi cắt nhiều, trả lời bằng tiếng Việt.
- Bạn ra lệnh bằng lời trong cửa sổ đó, ví dụ "mở project Kinmedai, bỏ các đoạn nói hỏng". Mở editor bên cạnh để xem kết quả.
- Không tốn thêm tiền: dùng gói Claude Code bạn đang có.

### MCP server (`backend/app/agent/mcp_server.py`)

- Thư viện `mcp` (bản 2.3.0, chạy được trên Windows; phần lớn phụ thuộc của nó backend đã có sẵn). Claude Code tự khởi động server này qua stdio.
- Server **gọi REST API** ở `localhost:8000`, giống hệt giao diện. Vì vậy dữ liệu được kiểm tra như nhau và mỗi lần sửa là một phiên bản. Các phiên bản do agent tạo có `actor="agent"`.
- Tool:

| Nhóm | Tool | Dùng cho |
|---|---|---|
| Đọc | `list_projects`, `get_timeline` (tóm tắt gọn: clip, phụ đề, chữ, theo thời gian timeline), `get_transcript` (lời thoại theo thời gian timeline, có tìm theo chữ) | Tất cả |
| Sửa timeline | `apply_ops` (danh sách operation, kèm `base_version`, tối đa 50 thao tác mỗi lần), `undo` | A1, A2 |
| Planner | Tự cắt khoảng lặng, bỏ tiếng đệm, tạo phụ đề; luôn xem trước (`dry_run`) rồi mới áp dụng | A1, A2 |
| Short | `create_short` (tạo project mới từ một khoảng, đã có API `/shorts`) | A3 |
| Từ điển | `suggest_glossary` chỉ **đề xuất** luật sửa chữ. Ghi vào từ điển chỉ khi bạn đồng ý trong chat | A2 |
| A4 | Không cần tool riêng: tiêu đề, mô tả, chapter là văn bản trả lời trong chat, dựa trên `get_transcript` | A4 |

- **Không có tool** render, tải lên, xoá file hay thay cả timeline (CLAUDE.md §4, §12).

### Ghi log (nguyên tắc 7)

- Bảng mới `agent_actions`: phiên, tool, tham số, kết quả hoặc lỗi, version trước và sau, thời điểm. Có migration Alembic.
- Mọi lần gọi tool, kể cả tool đọc, đều được ghi.

### Giao diện editor

- Khi agent tạo phiên bản mới, editor tự tải lại. Thông báo này đi qua luồng SSE đang có (`/api/jobs/events`), thêm loại sự kiện "timeline đổi".
- Góc dưới hiện "Trợ lý vừa sửa: …", kèm nút hoàn tác. Lịch sử phiên bản ghi rõ phiên bản nào do trợ lý tạo.
- Không thêm khung chat vào editor: khung chat chính là cửa sổ Claude Code (P2).

### Các bước

1. MCP server với các tool đọc, `scripts\agent.ps1`, `agent-workspace/`. Kiểm tra được rằng agent không dùng được Bash hay đọc file.
2. `apply_ops`, `undo`, các planner, `create_short`; `actor="agent"`; bảng `agent_actions`. Có test cho từng tool (gọi API của DB test).
3. Editor tự tải lại khi timeline đổi, thông báo "Trợ lý vừa sửa".
4. Thử A1–A4 trên 2 video thật cùng bạn, ghi kết quả vào `docs/decisions/0011-agent.md`.

