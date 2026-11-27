# 0009 — Làm sạch từ khi chép lời và từ điển của kênh

- Ngày: 2026-11-27
- Trạng thái: Đã làm (người dùng duyệt: "làm mục 2 và 1 trước", `docs/next-phases-plan.md` giai đoạn 2d)

## Làm sạch từ dài 0 ms (`app/analysis/transcribe.py::clean_blips`)

Whisper ghi ra hai loại từ dài 0 ms, thấy trên video thật của kênh:

| Loại | Ví dụ | Xử lý |
|---|---|---|
| Lặp lại đúng mấy từ ngay trước | "cái đầu **cái đầu**", "tiếp theo của **tiếp theo của**" | Bỏ |
| Từ thật, chỉ thiếu thời lượng | "Cảm **ơn** các **bạn** đã **theo dõi**" | Giữ; kéo dài tới từ kế tiếp, tối đa 300 ms (nới cả điểm kết thúc đoạn, nhưng không quá độ dài video) |

Loại đầu từng làm vỡ lượt tạo phụ đề của video Kinmedai (đã sửa riêng ở planner, commit `bd3ab37`).

## Từ điển của kênh (`app/analysis/glossary.py`, `data/glossary.txt`)

- **File chữ thường**, mỗi dòng một mục. Sửa trong tab Lời thoại; API `GET/PUT /api/glossary`.
  - Một **từ** (`Kinmedai`) được đưa cho faster-whisper qua `hotwords`.
  - Một **luật sửa** (`thịa => thìa`) được áp dụng sau khi chép, theo từng từ. Hai bên phải có cùng số từ, nên thời điểm từng từ giữ nguyên. Giữ dấu câu và kiểu viết hoa của từ gốc. Vế phải cũng được đưa vào `hotwords`.
  - Dòng bắt đầu bằng `#` là ghi chú. File có dòng sai thì từ chối lưu và báo đúng dòng.
- Lưu ở `data/` (dữ liệu của người dùng, `clean` không xoá), không lưu trong DB: một người dùng, đọc và sửa được bằng tay, không cần migration.
- Chưa lưu thì GET trả về một bản **gợi ý** gồm các từ đã thấy trong 2 video, nhưng **không** áp dụng cho tới khi bấm Lưu.
- Từ điển đã dùng được lưu vào `params` của transcript (`hotwords`, `fixes`), để biết transcript nào đã chép với từ điển nào.
- Chỉ áp dụng cho các lần chép lời từ đó về sau. Muốn áp dụng cho video cũ: bấm ↻ / "Chép lại tất cả", rồi tạo lại phụ đề.

### Vì sao `hotwords` chứ không phải `initial_prompt` (đo 2026-11-27, 2 video thật, turbo, `vi`)

| | Kinmedai (đúng/sai) | cá trích | ướp muối | Nihonshu | thìa |
|---|---|---|---|---|---|
| Không có từ điển | 1 / 5 | 1 / 1 | 0 / 1 | 0 | 0 / 3 |
| `initial_prompt` | 3 / 3 | 2 / 0 | 2 / 0 | 0 | 0 / 3 |
| **`hotwords`** | **5 / 0** | **2 / 0** | **2 / 0** | **1** | 0 / 3 |

- `hotwords` được đưa vào mọi đoạn âm thanh mà model xử lý. Còn `initial_prompt`, khi đã tắt `condition_on_previous_text`, chỉ có tác dụng ở đoạn đầu.
- Đổi lại: các đoạn dài hơn (74 → 20 đoạn trên video 5 phút), nhưng câu chữ và dấu câu tốt hơn ("Ước muối rất là mạnh" → "họ ướp muối rất là mặn"). Phụ đề và hiển thị chia theo từng từ nên không bị ảnh hưởng.
- "thìa" vẫn sai dù đã có trong `hotwords`, nên cần luật sửa. Đây là lý do có loại luật `sai => đúng`.
- `hotwords` bị cắt khoảng 220 token. Giao diện cảnh báo khi từ điển dài.
