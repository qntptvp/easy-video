# Kế hoạch tiếp theo: lời thoại tốt hơn → cắt theo chữ → phụ đề

> Trạng thái: **ĐÃ LÀM A, B, C, D** (2026-11-26), cùng một sửa lỗi phát sinh: tự cắt khoảng lặng không cắt vào từ. Chi tiết, chỗ làm khác đề xuất, và những gì chờ xác nhận: `docs/decisions/0008-captions.md`.
> Trả lời mục C.6 khi làm: 1 có (nhưng để ở trường riêng `captions`); 2 có; 3 có; 4 Arial (chưa chốt); 5 trắng viền đen.
> Bối cảnh: transcribe đã xong (`docs/decisions/0007-transcription.md`). Lời thoại mới chỉ hiện trên giao diện; render chưa có chữ, chưa xuất phụ đề.

## Tóm tắt

| Bước | Nội dung | Đổi schema timeline? | Cỡ |
|---|---|---|---|
| **A** | Lời thoại sạch hơn: chống bịa chữ, chia câu dài khi hiển thị | Không | Nhỏ |
| **B** | Cắt theo chữ: chọn chữ trong tab Lời thoại → cắt; nút "bỏ tiếng ừ/à" | Không (dùng `cut_range`) | Nhỏ–vừa |
| **C** | Phụ đề: track phụ đề trong timeline, tạo từ lời thoại, sửa chữ, preview, **render chữ vào video** (burn-in) | **Có — v3** | Lớn |
| **D** | Xuất file **SRT** theo timeline (để tải lên YouTube làm phụ đề rời) | Không (dùng track của C) | Nhỏ |

Thứ tự đề xuất: A → B → C → D. A và B không đụng schema, làm được ngay. C cần duyệt riêng các câu hỏi ở mục C.6.

---

## A. Lời thoại sạch hơn

Vấn đề thấy trên video thật: turbo tạo câu rất dài, ít dấu câu, và có chuỗi bịa "ừ ừ à à…" ở đoạn không còn ai nói.

1. Bật các tuỳ chọn có sẵn của faster-whisper:
   - `condition_on_previous_text=False`: lỗi ở câu trước không lan sang câu sau.
   - `hallucination_silence_threshold`: bỏ qua đoạn im lặng dài.
2. Thêm bộ lọc sau khi chép: bỏ đoạn chỉ gồm một từ đệm lặp lại (ừ, à, ờ, a…) từ 4 lần trở lên. Là hàm thuần, có test.
3. Chia dòng khi hiển thị, chỉ ở giao diện: ngắt ở chỗ nói nghỉ ≥ 700 ms giữa hai từ, ở dấu câu, hoặc khi dòng dài quá khoảng 12 giây hay 80 ký tự. Transcript lưu trong DB giữ nguyên.
4. Chạy lại trên 2 video thật để so trước/sau, ghi kết quả vào 0007.

## B. Cắt theo chữ

- Trong tab Lời thoại: kéo chọn một đoạn chữ (từ đầu đến từ cuối) → nút "Cắt đoạn này". Giao diện tính khoảng thời gian timeline rồi gửi `cut_range`, đi qua operations nên hoàn tác được như mọi thao tác khác.
- Nút **"Bỏ tiếng đệm"**: một planner thuần (giống `plan_silence_cuts`) tìm các từ đệm (ừ, à, ờ… danh sách cấu hình được), sinh ra danh sách `cut_range`. Có xem trước (dry run); áp dụng một lượt thì thành một phiên bản. Agent ở giai đoạn 3 dùng lại đúng planner này.
- Có test cho planner và cho phép chuyển chữ đã chọn → khoảng thời gian.

## C. Phụ đề (schema v3)

### C.1 Vì sao phụ đề phải nằm trong timeline

Phụ đề là kết quả dựng: chữ phải sửa được theo từng video, ví dụ sửa "cá chích" thành "cá trích". Thao tác sửa phải hoàn tác được, agent phải làm được, và render phải ra đúng như đã duyệt. Vì vậy nó là **dữ liệu của timeline** (nguyên tắc 1 và 2), không phải dữ liệu phân tích. Transcript của asset chỉ là nguyên liệu để tạo phụ đề lần đầu.

### C.2 Schema (phác thảo)

Thêm `kind: "caption"` vào `tracks`, dùng lại cơ chế neo đã có cho b-roll:

```json
{
  "id": "trk_sub", "kind": "caption", "name": "Phụ đề",
  "style": { "preset": "bottom", "font": "Arial", "size": 48, "color": "#FFFFFF",
             "outline": 3, "box": false, "position": "bottom", "margin_v": 60 },
  "items": [
    { "id": "cap_1", "anchor": { "clip_id": "clp_a1", "offset_ms": 6700 }, "duration_ms": 2600,
      "text": "Xin chào các bạn",
      "words": [ { "offset_ms": 0, "duration_ms": 400, "text": "Xin" }, ... ] }
  ]
}
```

- Item phụ đề **không có `asset_id`**: chỉ có chữ, thời lượng, và vị trí (neo vào clip, hoặc `start_ms` tuyệt đối).
- `words` là tuỳ chọn, chỉ có khi tạo từ transcript. Nhờ nó, khi cắt giữa câu thì chữ của đoạn bị cắt tự mất theo.
- Kiểu chữ đặt ở **track**, theo dạng template có tham số (định hướng 0006 mục 4). Không có kiểu riêng cho từng câu trong v3.
- Migration v2 → v3: không cần đổi dữ liệu, chỉ tăng `schema_version`.

### C.3 Quy tắc khi track chính bị sửa

| Thao tác | Phụ đề neo vào clip |
|---|---|
| `move_clip`, `split_clip`, `insert_clip`, `trim_clip` | Đi theo clip như b-roll (đã có) |
| `cut_range` cắt **trúng giữa** một câu | Rút ngắn câu. Nếu có `words` thì bỏ các từ nằm trong đoạn cắt và dựng lại `text` |
| `cut_range` / `delete_clip` bỏ **cả** câu | Xoá câu, cùng phiên bản đó, hoàn tác được |

Khác b-roll ở chỗ: b-roll bị cắt thì chỉ dời chỗ, còn phụ đề phải ngắn lại. Nếu không, chữ của câu đã cắt sẽ đè lên câu sau.

### C.4 Operation mới

| Operation | Ý nghĩa |
|---|---|
| `add_caption` | Thêm một câu tại `at_ms` |
| `set_caption` | Sửa `text` (sửa tay thì bỏ `words`), sửa thời lượng |
| `move_caption`, `delete_caption` | Dời, xoá |
| `split_caption`, `merge_captions` | Tách một câu dài, gộp hai câu ngắn |
| `set_track` (mở rộng) | Đổi `style` của track phụ đề |

Planner `plan_captions_from_transcript(timeline, transcripts, rule)`: chỉ lấy những từ **còn trên timeline**, chia câu theo quy tắc (tối đa N ký tự và M giây mỗi câu, ngắt ở chỗ nghỉ), rồi sinh danh sách `add_caption`. Áp dụng một lượt thì thành một phiên bản. Tạo lại thì thay toàn bộ track, có hỏi xác nhận trên giao diện.

### C.5 Render và preview

- **Render (burn-in):** từ track phụ đề sinh file `.ass` (kiểu chữ, vị trí, viền) theo thời gian timeline, rồi dùng bộ lọc `ass` của FFmpeg. Đã kiểm tra trên máy chính: FFmpeg 9.1 có libass, chữ tiếng Việt có dấu hiển thị đúng với font Arial. Với render theo lô (0004), mỗi lô nhận phần phụ đề nằm trong cửa sổ thời gian của nó, giống b-roll.
- Track phụ đề có `muted`: tắt thì render không vẽ chữ, nhưng vẫn xuất được SRT.
- **Preview:** lớp chữ HTML đè lên khung video, cùng kiểu chữ. Có thể lệch nhẹ về font so với bản render; bản render là chuẩn.
- **Giao diện:** một làn phụ đề dưới track chính; bấm vào câu để sửa chữ; tab Lời thoại có nút "Tạo phụ đề từ lời thoại"; ô chọn kiểu chữ có sẵn vài mẫu.
- Test: render tích hợp với video mẫu, kiểm tra có điểm ảnh chữ trong khung lúc có phụ đề và không có lúc không có.

### C.6 Câu hỏi cần duyệt

1. Đưa phụ đề vào **timeline (schema v3)** như C.1–C.4, đồng ý không?
2. Khi cắt giữa câu: **rút ngắn câu và bỏ chữ bị cắt** (C.3), đồng ý không?
3. Kiểu chữ chỉ ở **cấp track**, chọn từ vài mẫu có sẵn, chưa có kiểu riêng từng câu, đồng ý không?
4. Font: dùng **Arial** có sẵn trong Windows (không thêm gì vào repo), hay **đóng gói một font mã nguồn mở** hỗ trợ tiếng Việt (ví dụ Be Vietnam Pro, giấy phép OFL) để máy nào render cũng giống nhau?
5. Kiểu phụ đề mặc định cho kênh: chữ trắng viền đen ở dưới, hay chữ trên nền hộp mờ?

## D. Xuất SRT

- `GET /api/projects/{id}/captions.srt?version=N`: xuất từ track phụ đề của một phiên bản. Là hàm thuần, chạy nhanh nên không cần job.
- Nút "Tải SRT" ở khung render.
- Dùng khi muốn để phụ đề rời trên YouTube (người xem bật/tắt được) thay vì burn-in.
