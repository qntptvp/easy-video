# Vai trò và phạm vi của agent (giai đoạn 3) — để người dùng quyết định

> Trạng thái: **HOÃN** (người dùng, 2026-11-27: "làm agent có vẻ chưa đáng", chọn P3). Ưu tiên tính năng chỉnh sửa: `docs/editing-v4-proposal.md`. Chưa có code.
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

## 4. Câu hỏi để chốt

1. Trong A1–A6, việc nào **thật sự có ích** cho cách bạn làm video? Việc nào bỏ được?
2. Kiểu 1 (trợ lý một lần gọi, bạn duyệt từng đề xuất) có đủ không, hay bạn muốn có khung chat ra lệnh bằng lời (Kiểu 2)?
3. Chạy bằng gì: P1 (API key, có nút trên giao diện, tốn tiền theo lần), P2 (Claude Code, không tốn thêm, nhưng phải mở terminal), hay P3 (để sau)?
4. Nếu chọn P1: bạn tự tạo API key ở console.anthropic.com và đặt vào `.env` (tôi không tạo tài khoản hay nhập khoá). Bạn muốn giới hạn chi phí mỗi tháng bao nhiêu?
