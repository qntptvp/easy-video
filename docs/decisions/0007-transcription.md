# 0007 — Chép lời (transcribe) bằng faster-whisper trên GPU

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt (người dùng: "đồng ý làm theo đề xuất")

## Quyết định

| Việc | Chọn | Ghi chú |
|---|---|---|
| Model mặc định | `large-v3-turbo`, `float16`, trên CUDA | Đo trên máy chính (RTX 1000 Ada Laptop 6GB): 5,4 phút audio trong 35 s (~9× thời gian thực), VRAM đỉnh ~2 GB. Thay thế: `large-v3` + `int8_float16` (chưa đo) |
| Không có GPU | CPU, `int8`, model `small` | `WHISPER_DEVICE=auto`; ép `cuda` mà không dùng được → job lỗi ngay, có thông báo rõ |
| Ngôn ngữ | Tự nhận theo từng file | `WHISPER_LANGUAGE` để ép; chọn lại theo từng file trên giao diện |
| CUDA trên Windows | Gói `nvidia-cublas-cu12` (12.8.x, chỉ cài trên Windows) trong `pyproject` | Wheel CTranslate2 đã có cuDNN 9 nhưng thiếu cuBLAS 12. Không cần cài CUDA Toolkit |
| Nơi chứa model | `data/models/` (tải lần đầu từ HuggingFace, sau đó chạy offline được) | `app.cli clean --models` để xoá |

Mọi lựa chọn trên cấu hình được qua `.env` (xem `.env.example`).

## Chi tiết kỹ thuật

- **Nạp cuBLAS:** CTranslate2 nạp `cublas64_12.dll` theo tên ở lần dùng GPU đầu tiên; `os.add_dll_directory` không có tác dụng với cách nạp này. Vì vậy `app/analysis/transcribe.py::load_cuda_libs` nạp sẵn `cublasLt64_12.dll` và `cublas64_12.dll` bằng đường dẫn đầy đủ từ gói wheel.
- **Âm thanh** được giải mã bằng ffmpeg của hệ thống (16 kHz mono float32), giống `speech.py`; không dùng PyAV.
- **`vad_filter=True`**, có thời điểm từng từ (`word_timestamps=True`).
- **Huỷ job:** model chạy trong một thread. Cờ huỷ được kiểm tra giữa các segment (vài giây một lần).
- **Model được giữ trong bộ nhớ** của worker gpu giữa các job; mỗi lúc chỉ giữ một model.

## Dữ liệu

- Loại phân tích mới `transcript` trong `asset_analyses` (migration 0004), theo **thời gian nguồn** của asset. Chép lời một lần, dùng được cho mọi project. **Không đổi schema timeline.**
- Nội dung: `language`, `language_prob`, `segments[{start_ms, end_ms, text, words[{start_ms, end_ms, text, prob}]}]`. `params` lưu model, thiết bị, compute type, ngôn ngữ, beam.

## Job

- `transcribe_asset`, hàng đợi `gpu`.
- Tự xếp hàng sau `analyze_asset` khi VAD tìm thấy lời nói, với **độ ưu tiên 8** (thấp hơn mức mặc định 5, nên render người dùng yêu cầu được chạy trước). Bật/tắt bằng `TRANSCRIBE_AUTO`.
- Không xếp hàng lại nếu đã có transcript hoặc đang có job chép lời cho asset đó. Chạy lại có chủ đích qua `POST /api/assets/{id}/transcribe` (body tuỳ chọn `{"language": "vi" | null}`).
- VAD không thấy lời nói → lưu transcript rỗng, không nạp model.
- `app.cli analyze-missing` xếp hàng chép lời bù cho file cũ.

## Giao diện

- Khung bên phải có tab **"Lời thoại"**: hiện transcript theo **thời gian timeline**. Chỉ hiện những từ còn trên timeline (điểm giữa của từ nằm trong clip); dấu ✂ đánh dấu chỗ nguồn bị nhảy (đã cắt).
- Bấm vào giờ hoặc một từ để nhảy playhead tới đó. Câu và từ đang phát được tô sáng.
- Ô tìm kiếm không phân biệt dấu ("chao" tìm ra "Chào").
- Mỗi file trên timeline có trạng thái chép lời, chọn ngôn ngữ và nút chạy lại.
- Thư viện có nhãn "✎ đã chép lời".
- Hàm thuần `timelineTranscript` trong `frontend/lib/timeline-math.ts`, có test vitest.

## Chưa làm (cần duyệt riêng)

- Chọn chữ để cắt (sinh `cut_range` qua operations).
- Phụ đề trên timeline / burn-in khi render (sẽ phải đổi schema timeline).
- Xuất SRT.

## So sánh trên video thật của kênh (tiếng Việt, 2026-11-26)

Hai video nấu ăn, 4,9 phút và 17,3 phút; ép ngôn ngữ `vi`, beam 5, có VAD.

| | 4,9 phút | | 17,3 phút | |
|---|---|---|---|---|
| | turbo float16 | large-v3 int8_float16 | turbo float16 | large-v3 int8_float16 |
| Thời gian | 9,5 s (×31) | 25,8 s (×11) | 23 s (×44) | 363 s (×2,9) |
| VRAM đỉnh | 2,3 GB | 2,9 GB | 2,4 GB | 5,9 GB |
| Bịa chữ | không | không | chuỗi "ừ ừ à à…" ở cuối | nặng: chữ Ba Lan/Nga/Hy Lạp, lặp câu, câu "Hãy subscribe cho kênh …" không có trong video |

Kết luận: **giữ `large-v3-turbo` làm mặc định.** Model `large-v3` vẫn để trong `data/models` để thử về sau.

Điểm yếu của turbo cần xử lý (`docs/captions-proposal.md`, bước A):
- Câu rất dài và ít dấu câu ở video dài.
- Có chuỗi bịa ở đoạn không còn ai nói.

Cả hai model nghe sai cùng một số từ riêng (ví dụ "cá chích" thay vì "cá trích"), nên cần cách sửa chữ bằng tay.

### Sau khi sửa (bước A của `captions-proposal.md`)

Hai thay đổi:
- Thêm tuỳ chọn giải mã `condition_on_previous_text=False` và `hallucination_silence_threshold=2.0`.
- Thêm bộ lọc bỏ chuỗi từ 4 từ đệm liên tiếp trở lên.

Kết quả trên video 17 phút:
- Hết chuỗi "ừ ừ à à…" ở cuối.
- 96 đoạn thay vì 43, có dấu câu.
- Câu cuối "Xin cảm ơn" vẫn còn.
- Thời gian chép lời 17 s.

Vẫn còn vài đoạn dài; phần hiển thị trên giao diện chia dòng theo chỗ nghỉ và theo độ dài.

## Ghi nhận

Trên giọng đọc SAPI tiếng Anh, `large-v3-turbo` bỏ mất câu cuối "Thanks for watching." (model `tiny` thì vẫn nghe ra). Cần thử trên video thật của kênh trước khi kết luận về chất lượng.
