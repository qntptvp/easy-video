# Lời đọc cho video không tiếng: AI xem hình → phụ đề → TTS — để người dùng duyệt

> Trạng thái: **ĐÃ DUYỆT** (2026-11-28): N1 và N2a. **N1, N2a, N2b xong** (kết quả ở mục 9, quyết định ở `docs/decisions/0012-narration-tts.md`). Giọng mặc định: giọng của người dùng, lấy từ video Kinmedai. N3 chờ quyết.
> Bối cảnh: giai đoạn 3 (agent A1–A4) xong, `docs/decisions/0011-agent-via-claude-code.md`. Người dùng chọn TTS là **OmniVoice**.

## 1. Mục tiêu

Video quay không có lời (nấu ăn, cảnh đẹp, b-roll ghép lại) → có lời đọc và phụ đề khớp nhau:

1. **Trợ lý xem hình:** lấy ảnh của từng cảnh, hiểu đang làm gì.
2. **Viết lời theo cảnh:** mỗi cảnh một hoặc vài câu, thành **phụ đề thường** trên timeline. Người dùng sửa chữ như mọi phụ đề khác.
3. **TTS đọc phụ đề:** mỗi phụ đề thành một đoạn âm thanh, đặt vào track **"Lời đọc"** đúng chỗ phụ đề.
4. **Render như cũ:** trộn lời đọc, nhạc nền, tiếng gốc (thường tắt hoặc để nhỏ).

Giữ đúng các nguyên tắc ở CLAUDE.md §4:
- Phụ đề và lời đọc đều là operation thường, hoàn tác được.
- Bước 3 **không cần LLM**: bạn tự gõ phụ đề rồi bấm "Đọc phụ đề" vẫn được. Chỉ bước 1–2 cần trợ lý.
- TTS chạy local trong hàng đợi `gpu`, không gửi chữ hay giọng ra ngoài.

## 2. Đã có sẵn, dùng lại

| Cần | Đã có |
|---|---|
| Chia cảnh | Phân tích chuyển cảnh (bộ lọc `scene` của FFmpeg), lưu theo thời gian nguồn |
| Ảnh khung hình | Proxy + FFmpeg (đang dùng cho thumbnail, poster) |
| Phụ đề | Schema v3–v6: phụ đề neo vào clip chính, kiểu chữ, tô sáng từng từ, xuất SRT |
| Track âm thanh | Nhiều track `audio`; item **neo vào clip** (đi theo khi cắt/dời clip), âm lượng, fade |
| Hàng đợi GPU | Mỗi lần một job; Whisper và TTS không chạy chồng nhau |
| Trợ lý | MCP server, nhật ký `agent_actions`, toast "Trợ lý: …" + Hoàn tác |

## 3. Chọn TTS: OmniVoice

Tra ngày 2026-11-28:

| | OmniVoice (k2-fsa) | KhanhTTS-OmniVoice | VieNeu-TTS |
|---|---|---|---|
| Là gì | Model TTS đa ngôn ngữ (600+), nhân bản giọng từ mẫu ngắn | OmniVoice **tinh chỉnh cho tiếng Việt + Anh** (~1500 giờ) | TTS tiếng Việt |
| Gói | `omnivoice` 0.2.1 trên PyPI (16/07/2026) | dùng chung gói `omnivoice`, chỉ đổi tên model | `vieneu` |
| Giấy phép | Apache-2.0 | Apache-2.0 (thẻ model); thẻ khuyên kiểm tra kỹ trước khi dùng thương mại, cấm nhân bản giọng người khác khi chưa được phép | Bản mã nguồn mở mới nhất là v3 Turbo; bản v4 tốt hơn thì không mở |
| Kích thước | — | 0.6B tham số, tải về ~3GB | — |
| Phần cứng | Cần PyTorch (CUDA 12.8) | Có app cộng đồng chạy trên Windows, nói chạy được với 4GB VRAM | — |

**Đề xuất:** dùng gói `omnivoice` với model **`kjanh/KhanhTTS-OmniVoice`** (tiếng Việt tốt hơn bản gốc). Giữ tên model trong cấu hình để đổi sang `k2-fsa/OmniVoice` hay bản mới hơn mà không sửa code.

Những gì OmniVoice có và ta dùng:
- **Nhân bản giọng:** mẫu 3–10 giây + chữ của mẫu (không có thì tự chép lời bằng Whisper). Lấy **giọng của chính bạn** từ một video cũ của kênh → lời đọc nghe như bạn nói.
- **Không cần mẫu:** giọng tự động; hoặc "thiết kế giọng" bằng mô tả, nhưng phần này chỉ học tiếng Trung và Anh.
- `speed` và `duration`: ép một câu đọc trong đúng X giây (dùng khi câu hơi dài so với cảnh, xem mục 5).
- Lưu "giọng" một lần (`create_voice_clone_prompt` → file), dùng lại cho mọi câu sau, không xử lý mẫu lại.
- Đầu ra 24 kHz.

Chưa biết, phải đo trên máy (bước N2a):
- Tốc độ trên RTX 1000 Ada 6GB: tài liệu chỉ đo trên H100 (nhanh gấp ~40 lần thời gian thực), laptop chắc chậm hơn nhiều.
- Chất lượng tiếng Việt với giọng của bạn, đọc số, tên món tiếng Nhật.
- Có chạy chung máy với Whisper được không (không chạy cùng lúc, nhưng cùng bộ CUDA).

### Tách môi trường Python riêng cho TTS

OmniVoice kéo theo **PyTorch** (~2,5–3GB). Backend hiện **không có torch** (Whisper chạy bằng CTranslate2), và quyết định 0005 cố tình tránh torch.

Đề xuất: thư mục **`tts/`** là một project `uv` riêng (Python 3.12, `torch` bản cu128, `omnivoice`, `soundfile`):
- Worker `gpu` gọi nó như một tiến trình con: đưa vào file JSON (các câu, giọng, tham số), nhận lại các file WAV + độ dài thật. Giống cách đang gọi FFmpeg.
- Backend không import torch → không phình, không xung đột thư viện CUDA với CTranslate2.
- Chưa cài `tts/` thì nút "Đọc phụ đề" báo "chưa cài TTS, chạy `scripts\setup.ps1 -Tts`". Phần còn lại vẫn chạy.
- Model tải về `data/models/tts/`; `app.cli clean --models` xoá được.

## 4. Thiết kế

### N1. Trợ lý xem hình và viết phụ đề (không thêm thư viện)

- **API mới:**
  - `GET /api/projects/{id}/timeline/scenes`: các cảnh theo **thời gian timeline** (bỏ phần đã cắt), giống cách `timeline/transcript` đổi thời gian.
  - `GET /api/projects/{id}/timeline/frame?t_ms=&width=`: một ảnh JPEG tại thời điểm đó, cắt từ proxy. Một khung hình mất khoảng 0,1 giây nên chạy thẳng trong request, có cache theo (asset, thời điểm, kích thước).
- **Tool MCP mới:**
  - `get_scenes(project_id)`;
  - `get_frames(project_id, times_ms)`: trả **ảnh** cho Claude xem, tối đa ~12 ảnh mỗi lần, rộng 512px (rẻ token).
- **Hướng dẫn trong `agent/CLAUDE.md`:** cách viết lời cho video không tiếng:
  - mỗi cảnh xem 1–3 khung; câu vừa với độ dài cảnh (~4–5 âm tiết/giây khi đọc thong thả);
  - giọng văn của kênh; dùng từ điển kênh cho tên món;
  - viết thành phụ đề bằng `apply_ops` (`add_caption`), tóm tắt và hỏi trước khi ghi đè phụ đề đã có.
- Dùng được ngay, chưa cần TTS: video không tiếng có phụ đề thuyết minh.

### N2. TTS: nút "Đọc phụ đề"

- **Giọng (voice):** mục "Giọng đọc" trong cài đặt kênh: chọn một đoạn 3–10 giây trong video có sẵn (hoặc tải file), app tạo và lưu file giọng. Có thể có nhiều giọng. Mặc định: giọng tự động của model.
- **Job `narrate` (hàng đợi `gpu`):** đầu vào là project + giọng + danh sách phụ đề (mặc định tất cả).
  1. Mỗi phụ đề → một WAV, cache theo (chữ, giọng, tham số): sửa một câu thì chỉ đọc lại câu đó.
  2. Mỗi WAV là một **asset thường** (`data/generated/`, ẩn khỏi thư viện mặc định, có nhãn "lời đọc").
  3. Tạo (hoặc dùng lại) track `audio` tên "Lời đọc"; mỗi đoạn là một item **neo vào cùng clip** với phụ đề, cùng thời điểm bắt đầu. Tất cả trong **một phiên bản** timeline → một lần Hoàn tác bỏ hết.
- **Giao diện:**
  - `Tự động ▾` → "Đọc phụ đề…": chọn giọng, tốc độ, xem trước 1 câu, rồi chạy.
  - Phụ đề có lời đọc cũ (đã sửa chữ sau khi đọc) hiện dấu "lời đọc cũ"; menu chuột phải "Đọc lại câu này".
- **Liên kết phụ đề ↔ lời đọc** lưu trong bảng mới `narration_lines` (caption_id, item_id, hash chữ, giọng), **không đổi schema timeline**.
- **Trợ lý:** tool `narrate_captions(project_id, voice, caption_ids?)` gọi đúng job này. Giao diện làm được y như vậy.

### N3 (tuỳ chọn). Nhạc nền nhỏ xuống khi có lời đọc

Hiện `Ducking` chỉ hạ nhạc khi **track chính** có tiếng nói (VAD). Lời đọc nằm ở track phụ nên nhạc không tự nhỏ xuống. Cách sửa: thêm `Ducking.under: "main" | "narration"` (hoặc id track). Việc này **đổi schema timeline (v7)**, nên tách riêng và chỉ làm nếu bạn thấy cần. Trước mắt có thể hạ âm lượng cả track nhạc bằng tay.

## 5. Lời đọc dài hơn cảnh

Mỗi câu đọc xong, job ghi **độ dài thật**.

| Tràn so với phụ đề | Xử lý |
|---|---|
| ≤ 0 | Giữ nguyên, phụ đề kéo dài cho khớp lời nếu cần |
| ≤ 15% | Đọc lại với `duration` = độ dài phụ đề (nhanh hơn chút, vẫn tự nhiên) |
| > 15% | Không ép. Báo lại danh sách câu tràn; trợ lý (hoặc bạn) rút gọn câu hoặc giãn phụ đề sang cảnh sau |

Không tua nhanh file WAV sau khi đọc (nghe méo).

## 6. Rủi ro và lưu ý

- **Giọng nhân bản:** chỉ dùng giọng của chính bạn hoặc người đã đồng ý (thẻ model cấm nhân bản trái phép).
- **YouTube:** nội dung tổng hợp trông như thật có thể phải khai báo khi đăng. Sẽ xét ở giai đoạn 4 (upload có bước duyệt); tôi chưa kiểm tra quy định cụ thể với giọng đọc tự nhân bản của chính chủ kênh.
- **Thương mại:** giấy phép Apache-2.0 cho phép, nhưng thẻ KhanhTTS khuyên thử kỹ trước khi dùng sản phẩm thật. Sẽ nghe thử ở bước N2a trước khi làm tiếp.
- **Dung lượng:** torch + model ~6GB trên ổ đĩa. Cài theo lựa chọn, không bắt buộc.
- **Tốc độ:** nếu laptop đọc chậm (ví dụ 10 phút lời mất hơn 10 phút), vẫn dùng được vì chạy nền, nhưng sẽ ghi lại số đo.

## 7. Thứ tự làm

| Bước | Nội dung | Phụ thuộc mới | Cần bạn |
|---|---|---|---|
| N1 | API cảnh + khung hình; tool `get_scenes`, `get_frames`; hướng dẫn viết lời | Không | Thử trên 1 video không tiếng, xem lời viết có hợp không |
| N2a | Thử OmniVoice/KhanhTTS ngoài app (thư mục `tts/`, script đọc 10 câu mẫu với giọng của bạn); đo tốc độ, VRAM | torch, omnivoice (trong `tts/` riêng) | **Duyệt thêm phụ thuộc nặng**; nghe thử, chọn có làm tiếp không |
| N2b | Job `narrate`, giọng đọc, track "Lời đọc", bảng `narration_lines`, nút "Đọc phụ đề", tool cho trợ lý | Như N2a | Thử trên video thật |
| N3 | Ducking theo lời đọc (schema v7) | Không | Duyệt đổi schema |

## 8. Cần bạn quyết

1. Duyệt hướng chung, và cho làm **N1** ngay?
2. Duyệt cài **PyTorch + OmniVoice trong môi trường riêng `tts/`** cho bước N2a (thử nghiệm, chưa gắn vào app)?
3. Giọng mặc định: **giọng của bạn** (lấy mẫu từ một video cũ, bạn chỉ đoạn nào) hay giọng tự động của model?
4. N3 (nhạc nhỏ xuống theo lời đọc, đổi schema): làm cùng N2b hay để sau?

## 9. Kết quả

### N1 (xong 2026-11-28)

- `GET /api/projects/{id}/timeline/scenes`, `GET /api/projects/{id}/timeline/frame` (`services/frames.py`, cache ở `data/derived/<asset>/frames/`); tool `get_scenes`, `get_frames` (trả ảnh JPEG cho Claude); mục N1 trong `agent/CLAUDE.md`.
- Thử thật với Claude Code trên project Kinmedai (chỉ đọc): nhận đúng ảnh, mô tả đúng cảnh (thùng xốp, cá đỏ, mắt cá, chữ 金目鯛 in sẵn trên hình), viết 7 câu theo đúng nhịp ~4,3 âm tiết/giây và tự nêu các chỗ không chắc. Một khung hình 512px mất ~0,5 giây lần đầu.
- **Phát hiện lỗi khi thử:** Claude Code không nạp `CLAUDE.md` trong thư mục làm việc của trợ lý, nên trước đó trợ lý chạy **không có hướng dẫn vai trò**. Đã sửa: `scripts\agent.ps1` nạp file vai trò bằng `--append-system-prompt-file` (decision 0011).

### N2a (xong 2026-11-28)

Môi trường riêng `tts/` (`uv sync` trong thư mục đó): torch 2.11.0+cu128, omnivoice 0.2.1, transformers 5.24.1; `.venv` khoảng 5GB, model `kjanh/KhanhTTS-OmniVoice` 3,1GB ở `data/models/tts/`. Script `tts/try_voice.py`.

Giọng mẫu: 6,75 giây trong video Kinmedai (phút 16:54, "Cá này thực ra nó ngon nhất là vào mùa đông…"), file `data/tts/voices/kinmedai_a.wav`. 10 câu mẫu ở `data/tts/trial/`.

| | 32 bước (mặc định) | 16 bước |
|---|---|---|
| Thời gian đọc / độ dài câu (RTF) | 0,56 | 0,31 |
| Ví dụ câu 4 giây | ~2 giây | ~1 giây |

- VRAM cao nhất 4,0GB (vừa 6GB, không chạy cùng lúc với Whisper). Nạp model ~5–10 giây khi đã tải về. Tạo "giọng" từ mẫu: 0,5 giây.
- Ép độ dài (`duration`): đặt 2,72 giây, ra 2,92 giây. Phần dư là 0,1 giây đệm im lặng mỗi đầu, nên phải trừ ra khi tính.
- **Kiểm tra bằng Whisper** (chép lại lời TTS rồi so với chữ gốc): tiếng Việt thông thường đúng gần hết; "chênh" chủ yếu do Whisper viết số bằng chữ số. Lỗi thật nằm ở **từ tiếng Nhật**: "sake" bị đọc thành "dựa xanh" / "rượu C", "Kinmedai" thành "King Medai". 16 bước sai thêm vài từ ("khò" → "khó"), nên dùng 32 bước.
- **Chưa đánh giá:** giọng có giống bạn không, ngữ điệu có tự nhiên không. Việc này chỉ bạn nghe mới biết.

Đề xuất cho N2b, rút từ kết quả:
- Mặc định 32 bước (đọc vẫn nhanh gấp ~2 lần thời gian thực).
- **Cách đọc cho TTS:** thêm vào từ điển kênh loại luật "đọc là" (ví dụ `sake ~> xa kê`), chỉ áp lên chữ đưa vào TTS, không đổi phụ đề.
- Khi ép độ dài thì tính cả 0,2 giây đệm.

### N2b (xong 2026-11-28)

Thiết kế cuối ở `docs/decisions/0012-narration-tts.md`. So với mục 4:
- Chỗ trống của một câu tính **tới câu sau** (không phải tới hết câu phụ đề đó), vì lời đọc được phép kéo qua khoảng nghỉ.
- Câu tràn hơn 15% thì **không đặt**: track không cho item chồng nhau.

Thử thật (DB test, 60 giây cắt từ video Kinmedai, giọng của bạn, 4 câu):
- Lần đọc đầu: 22 giây cho cả 4 câu, tính cả lúc nạp model. 3 câu được đặt đúng vị trí. Câu cố tình viết dài được báo "dài quá", tràn 0,64 giây.
- Bấm lại với "câu chưa đọc hoặc đã sửa": 2 giây, vì dùng lại audio đã có.
- Render ra MP4: có tiếng đúng ở 1,2–3,0 / 6,1–8,4 / 10,1–12,0 giây, im lặng ở các chỗ khác (clip gốc để −60 dB).
- Whisper chép lại bản render: "Hôm nay mình làm cá Kim Medai hấp rượu Sake nhé, đầu tiên mình đánh vẩy từ đuôi lên đầu, cá này ngon nhất vào mùa đông." Nhờ luật `sake ~> xa kê`, "sake" đã được đọc đúng.
- File để nghe: `data/tts/trial/e2e_render.mp4`.
- Giao diện ở 1366×768: thanh "Đọc phụ đề" nằm gọn trên một dòng. Ở tab Phụ đề, các nút của mỗi câu chỉ hiện khi rê chuột, khi câu đang chọn hoặc khi bấm Tab tới, để chữ đủ rộng.
