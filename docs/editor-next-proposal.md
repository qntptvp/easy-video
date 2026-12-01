# Đề xuất: hiệu ứng, tạo ảnh, âm thanh tự tìm, thiết kế lại trang dựng

> Viết 2026-12-01; **chủ kênh duyệt cùng ngày** (mục F). Có đổi schema timeline (v7, mục A) và thêm môi trường tạo ảnh (mục B2), nên theo CLAUDE.md §10 phải được duyệt trước khi làm. Lớp tạo sinh đã duyệt từ trước: `docs/generative-proposal.md` (chạy local trước, mỗi lần sinh qua bước duyệt).

## 0. Hiện trạng

- Trợ lý chỉ làm được những gì có operation:
  - cắt, ghép, trim;
  - phụ đề, chữ và kiểu chữ;
  - b-roll, lớp phủ ảnh hoặc video (vị trí, cỡ, xoay, độ đậm);
  - nhạc nền có giảm tiếng khi nói;
  - fade cho track phụ, khung dọc, lời đọc.
- **Không có:**
  - chuyển cảnh giữa hai clip;
  - chỉnh màu, bộ lọc;
  - zoom chậm (Ken Burns);
  - hoạt ảnh vào và ra cho chữ hoặc ảnh;
  - đổi tốc độ;
  - tạo ảnh;
  - tìm và tải âm thanh.
- **Trang dựng** (đo trên màn 1536×730 của máy chủ kênh):
  - khung xem trước chỉ rộng khoảng 390 px, trong khi khung thuộc tính bên phải rộng hơn 800 px mà gần như trống;
  - timeline chỉ hiện một lane;
  - tên file trong thư viện bị cắt còn vài chữ;
  - hiệu ứng (khi có) chưa có chỗ trong giao diện.

## A. Hiệu ứng (schema v7)

Mọi hiệu ứng là **trường của timeline** và đi qua **operation**. Nhờ vậy giao diện và trợ lý dùng chung một đường, hoàn tác được, và render ra đúng như xem trước (CLAUDE.md §4). Mọi trường mới đều có giá trị mặc định là "không có gì", nên migration v6 → v7 không đổi dữ liệu.

### A1. Chuyển cảnh giữa hai clip chính

- `Clip.transition_in = {kind, duration_ms}`: chuyển cảnh từ clip trước sang clip này.
- Các kiểu chuyển cảnh:
  - `dissolve` (hoà);
  - `dip_black`, `dip_white` (qua màn đen hoặc trắng);
  - `slide_left`, `slide_right`, `slide_up`;
  - `wipe`;
  - `zoom`.
- Thời lượng từ 100 đến 2000 ms.
- **Kiểu chồng**, như Premiere và Final Cut: hai clip chồng lên nhau trong lúc chuyển, nên video ngắn đi đúng bằng thời lượng chuyển cảnh.
  - Phụ đề và b-roll neo vào clip nên tự dời theo.
  - App kiểm tra để chuyển cảnh không dài quá một nửa clip ngắn hơn.
- Render bằng bộ lọc `xfade` của FFmpeg; tiếng chuyển bằng `acrossfade`.
- Xem trước: hai thẻ video chồng lên nhau trong lúc chuyển, làm hiệu ứng bằng CSS (độ đậm, dịch, phóng). Nhìn gần giống bản render, không cần giống tuyệt đối.
- Operation `set_transition(clip_id, kind | null, duration_ms)`.

### A2. Hiệu ứng trên clip (cả b-roll và lớp phủ)

- `effects`, gồm ba nhóm.
  - **Màu:**
    - độ sáng, tương phản, bão hoà, nhiệt độ màu;
    - 6–8 bộ lọc dựng sẵn: ấm, lạnh, rực, nhạt, đen trắng, cổ điển, món ăn (tăng ấm và bão hoà nhẹ).
    - Render bằng các bộ lọc `eq`, `colorbalance`, `colortemperature`.
    - Xem trước bằng CSS `filter`, gần giống bản render.
  - **Zoom chậm (Ken Burns):** khung đầu và khung cuối (`from`/`to`: tâm và tỉ lệ). Hợp với ảnh tĩnh và cảnh món ăn quay đứng yên.
  - **Làm mờ, viền tối (vignette).**
- Operation `set_clip_effects` và `set_item_effects`.

### A3. Hoạt ảnh vào và ra cho chữ, ảnh, b-roll

- `animation_in`, `animation_out = {kind, duration_ms}`.
- Các kiểu hoạt ảnh: `fade`, `pop` (phóng nhẹ), `slide_up`, `slide_left`, `slide_right`, `zoom_in`, `typewriter` (gõ từng chữ; chỉ cho chữ).
- Chữ render bằng thẻ ASS (`\move`, `\t`, `\fad`). Ảnh và b-roll render bằng biểu thức của bộ lọc `overlay` và `scale`.
- `fade_ms` hiện có của chữ chuyển thành `animation_in` / `animation_out = fade` khi đọc timeline cũ.

### A4. Để sau, không nằm trong v7

- **Keyframe tự do** (đường chuyển động nhiều điểm): A2 và A3 đã có zoom chậm và hoạt ảnh dựng sẵn, nên keyframe chưa cần.
- **Đổi tốc độ clip** (chậm, nhanh): đổi cách tính thời gian của cả track chính, nên để làm riêng.

## B. Tạo ảnh

Ảnh tạo ra là **asset thường** (ảnh tĩnh, đã có từ v4), nên không đổi schema (generative-proposal §2). Dùng vào bốn việc:
- ảnh thu nhỏ YouTube;
- ảnh minh hoạ chèn giữa video;
- nền cho chữ hoặc cảnh mở đầu;
- sticker.

### B1. Ảnh thu nhỏ YouTube từ khung hình và chữ (không cần AI)

- Một khung hình đẹp của video, cộng 2–4 chữ to theo mẫu chữ có sẵn (viền, nền chữ…), cộng tuỳ chọn khung màu, xuất ra PNG 1280×720.
- Dùng lại đúng phần render chữ đang có (libass).
- Trợ lý được làm việc này: chọn khung (đọc lời thoại và cảnh), viết chữ, tạo 2–3 phương án để bạn chọn.
- Chiến lược §4 đã nói ảnh thu nhỏ là thứ sửa đầu tiên khi tỉ lệ nhấp thấp, và kênh đã xác minh nên đặt được ảnh tự chọn. Vì vậy **đề nghị làm B1 trước B2**.

### B2. Tạo ảnh bằng AI, chạy trên máy

- Job `generate_image` chạy trên hàng đợi `gpu`, nhận vào prompt, tỉ lệ khung, ảnh tham chiếu (tuỳ chọn) và số phương án.
- Ứng viên vừa 6 GB VRAM. Phải chạy thử trên máy rồi mới chọn, và ghi lựa chọn vào `docs/decisions/`:
  - **FLUX.1 schnell** bản lượng tử hoá: giấy phép Apache 2.0, ảnh đẹp, 4 bước;
  - **SDXL Turbo / SDXL Lightning**: nhẹ, nhanh.
  - Kiểm tra lại giấy phép của mô hình lúc cài.
- Môi trường riêng `gen/` (PyTorch và diffusers, giống `tts/`). Dung lượng: khoảng 3 GB thư viện cộng khoảng 6–12 GB mô hình. **Đây là phụ thuộc nặng, cần bạn đồng ý.**
- Mỗi lần tạo ra 2–4 phương án, nằm trong thư viện với nhãn "AI". Bạn chọn ảnh nào vào timeline.
- Ảnh AI trông như thật mà dùng trong video thì đánh dấu "nội dung tổng hợp" khi đăng. App đã có ô này; app sẽ tự gợi ý bật khi video có ảnh AI.
- API ngoài (trả tiền) để sau, theo generative-proposal §4 (mỗi lần sinh có ước tính chi phí và cần duyệt).

## C. Âm thanh tự tìm (yêu cầu thêm 2026-12-01)

**Thư viện âm thanh của YouTube không có API.** Chỉ tải được trong YouTube Studio khi đã đăng nhập, nên app và trợ lý không tự tải từ đó được. Cách dùng thư viện này: bạn tự tải file trong Studio, kéo vào app (đã làm được), rồi trợ lý chọn đoạn và ghép.

App tự tìm và tải được từ các kho có API và có ghi giấy phép rõ ràng:

| Nguồn | Có gì | Cần gì |
|---|---|---|
| **Openverse** (WordPress) | Gom nhạc và hiệu ứng âm thanh có giấy phép CC từ nhiều kho (Freesound, Jamendo, ccMixter…). Lọc được theo "dùng thương mại" và "được sửa" | Không cần khoá cho lượng dùng nhỏ |
| **Freesound** | Hiệu ứng âm thanh (tiếng xèo, dao thớt, nước sôi…), nhiều bản CC0 | Khoá API miễn phí, bạn tự đăng ký. Tải file gốc cần đăng nhập OAuth; bản xem trước chất lượng thấp thì không cần |

Quy tắc đề xuất:
- **Chỉ lấy giấy phép cho phép dùng thương mại và cho phép sửa**, vì kênh có thể bật kiếm tiền và app sẽ cắt hoặc ghép âm thanh. Cụ thể là CC0 và CC BY. **Không** lấy NC (phi thương mại) hay ND (không được sửa).
- **CC BY** thì app ghi nguồn: tên bài, tác giả, link, giấy phép. Khi đăng, dòng ghi nguồn này tự thêm vào mô tả YouTube.
- Mỗi file tải về lưu kèm nguồn gốc (nguồn, link, tác giả, giấy phép, ngày tải), xem được trong thư viện.
- Trợ lý được **tìm và nghe thử** (xem tên, độ dài, giấy phép), rồi **đề xuất 2–3 bài**. Bạn bấm "Tải vào thư viện" rồi mới tải; sau đó trợ lý ghép bằng các operation nhạc nền đang có.
  - Cần bạn quyết: có cho trợ lý tự tải luôn, không cần bấm, nếu bài là CC0 hoặc CC BY không?
- Cảnh báo cho bạn: nhạc CC đôi khi vẫn bị Content ID nhận nhầm. Nếu bị, bạn khiếu nại kèm link giấy phép mà app đã lưu.

## D. Thiết kế lại trang dựng

Giữ các quy tắc của skill `editor-ui` (mỗi việc một chỗ, một lựa chọn, sửa gì cũng hoàn tác được). Phần thay đổi chính là **chia lại chỗ** và **thêm chỗ cho hiệu ứng**.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ← Cá Kinmedai 2 · v14   ↶ ↷          [Bố cục ▾]      ⌨  [Xuất video] [Trợ lý]│
├────┬───────────────┬───────────────────────────────────────┬─────────────────┤
│ ▣  │ Thư viện      │                                       │ Thuộc tính      │
│ ✦  │ (lưới ảnh,    │           XEM TRƯỚC (lớn nhất)        │ ▸ Hình          │
│ T  │  tên 2 dòng)  │                                       │ ▸ Màu & bộ lọc  │
│ ♪  │               │      vừa khung · 100% · vùng an toàn  │ ▸ Hiệu ứng      │
│ ⚡ │               │                                       │ ▸ Hoạt ảnh      │
│ 🖼 │               │  ▶ 00:12.300 / 06:44   ⟲ vòng  ⛶     │ ▸ Âm thanh      │
├────┴───────────────┴───────────────────────────────────────┴─────────────────┤
│ Cắt  Vào Ra  Xoá │ Tạo Short │ Tự động ▾ │        hút ⌁  ─────●──── Zoom  Vừa │
│ 00:00     00:02     00:04  ◆marker  00:06 …                                   │
│ V2  ▭▭ b-roll / lớp phủ                                                       │
│ V1  [clip]⟩⟨[clip]⟩⟨[clip]      ← ⟩⟨ = chuyển cảnh, bấm để sửa               │
│ T   ▭ chữ        CC ▭▭▭ phụ đề                                                │
│ A1  ∿∿∿ tiếng clip   A2 ∿∿∿ nhạc                                              │
└──────────────────────────────────────────────────────────────────────────────┘
```

1. **Chia lại chỗ.** Khung xem trước chiếm phần lớn. Thư viện rộng khoảng 280 px, hiện dạng lưới ảnh, tên file 2 dòng. Khung thuộc tính rộng khoảng 320 px. Timeline cao ít nhất 35% màn hình. Menu "Bố cục" có: Mặc định, Xem trước lớn, Timeline lớn, và Đặt lại.
2. **Tab mới bên trái:**
   - **Hiệu ứng** (⚡): chuyển cảnh, bộ lọc màu, hoạt ảnh. Mỗi ô có hình minh hoạ nhỏ; kéo vào clip, hoặc chọn clip rồi bấm.
   - **Âm thanh** (♪): nhạc trong máy và tìm trên Openverse/Freesound (mục C).
   - **Tạo ảnh** (🖼): ảnh thu nhỏ (B1) và ảnh AI (B2).
3. **Khung thuộc tính:** chia nhóm thu gọn được (Hình, Màu & bộ lọc, Hiệu ứng, Hoạt ảnh, Âm thanh). Mỗi thông số có thanh trượt kèm ô số; mỗi nhóm có nút "Đặt lại".
4. **Timeline:**
   - thước thời gian rõ hơn;
   - lane có nhãn (V1, V2, chữ, phụ đề, A1, A2), đổi được độ cao;
   - dải ảnh của clip và sóng âm;
   - **dấu chuyển cảnh** giữa hai clip (bấm để sửa, kéo để đổi thời lượng);
   - vạch dóng khi hút vào cạnh;
   - đánh dấu (marker) bằng phím M.
5. **Xem trước:** vừa khung hoặc 100%, vùng an toàn cho Shorts (chỗ YouTube che bởi nút và chữ), xem vòng lặp đoạn đã đánh dấu, toàn màn hình.
6. **Hình thức:** bộ màu tối trung tính hơn (xám than, ít xanh), biểu tượng lucide cùng một nét, chữ 11/12/13 như hiện nay.

## E. Thứ tự đề xuất

| Bước | Nội dung | Đổi schema | Cần cài thêm |
|---|---|---|---|
| E5a | Trang dựng: chia lại chỗ, menu Bố cục, timeline có nhãn lane, marker, vùng an toàn | Không | Không |
| E5b | Chuyển cảnh (A1) + dấu chuyển cảnh trên timeline + tab Hiệu ứng | **v7** | Không |
| E5c | Màu, bộ lọc, zoom chậm (A2) + nhóm Màu trong khung thuộc tính | v7 | Không |
| E5d | Hoạt ảnh vào và ra (A3) | v7 | Không |
| E5e | Ảnh thu nhỏ từ khung hình và chữ (B1) + tab Tạo ảnh | Không | Không |
| E5f | Âm thanh tự tìm từ Openverse, Freesound (C) + tab Âm thanh | Không (asset có thêm thông tin nguồn gốc) | Khoá Freesound (tuỳ chọn) |
| E5g | Ảnh AI chạy trên máy (B2) | Không | **Môi trường `gen/`, khoảng 10–15 GB** |

Ở mỗi bước, trợ lý có tool tương ứng ngay. Mỗi bước có test. Render có test tích hợp với video mẫu sinh bằng FFmpeg.

## F. Quyết định (chủ kênh duyệt 2026-12-01)

1. **Đồng ý v7**, chuyển cảnh kiểu chồng.
2. **Làm cả hai**: ảnh thu nhỏ (B1) trước, ảnh AI chạy trên máy (B2) sau. Môi trường `gen/` được phép cài khi tới bước E5g.
3. Âm thanh: trợ lý **được tự tải** bài CC0 và CC BY (lưu kèm giấy phép, tự ghi nguồn khi đăng). Bài có giấy phép khác thì không tải.
4. Thứ tự **E5a → E5g**.

Câu hỏi lúc viết:

1. Đồng ý đổi schema timeline lên **v7** cho hiệu ứng (mục A), với chuyển cảnh **kiểu chồng** (video ngắn đi bằng thời lượng chuyển cảnh)?
2. Cài môi trường tạo ảnh AI chạy trên máy (B2, khoảng 10–15 GB), hay chỉ làm B1 trước?
3. Âm thanh tìm được: trợ lý **đề xuất để bạn bấm tải**, hay **được tự tải** bài CC0 và CC BY?
4. Làm theo thứ tự E5a → E5g, hay làm hiệu ứng trước rồi mới thiết kế lại?

## G. Kết quả

- **E5a** (`6ad63cb`):
  - menu Bố cục; khung trái tối đa 480 px, khung phải tối đa 520 px;
  - vùng an toàn Shorts, toàn màn hình;
  - thư viện dạng lưới; màu tối trung tính.
- **E5b** (2026-12-01):
  - schema v7 và `set_transition`; render `xfade` / `acrossfade` (cả khi chia đoạn);
  - xem trước có chuyển cảnh; dấu ⟩⟨ trên timeline;
  - nhóm "Chuyển cảnh vào" trong khung thuộc tính; tab **Hiệu ứng** (đặt cho clip đang chọn, hoặc cho mọi chỗ nối);
  - trợ lý dùng được qua `apply_ops`.
  - Chưa có marker: để sang bước sau.
- **E5c** (2026-12-01):
  - màu (sáng, tương phản, bão hoà, độ ấm), 7 bộ lọc dựng sẵn, làm mờ, viền tối, zoom chậm (5 kiểu) cho clip chính: `set_clip_effects`, render bằng FFmpeg, xem trước bằng CSS;
  - nhóm "Màu & hiệu ứng" trong khung thuộc tính; bộ lọc và zoom trong tab Hiệu ứng.
  - Chưa có: hiệu ứng cho b-roll và lớp phủ.
- **E5d** (2026-12-01):
  - hoạt ảnh vào và ra cho chữ (7 kiểu) và cho ảnh, b-roll trên track video (5 kiểu): `set_animation`;
  - render bằng ASS và overlay; xem trước;
  - nhóm "Hoạt ảnh" trong khung thuộc tính.
  - Chưa có: kiểu gõ từng chữ (typewriter), vì nó xung đột với lớp nền của kiểu chữ riêng.
- **E5e** (2026-12-01):
  - ảnh thu nhỏ YouTube từ khung hình cộng chữ to;
  - `UploadDraft.thumbnail_text` (chữ, dòng nhỏ, 4 kiểu, 4 vị trí);
  - ảnh lấy từ **file gốc** (nét hơn, không dính phụ đề đã in), cỡ 1280×720 (video dọc 720×1280), chữ vẽ bằng libass;
  - xem trước ngay trong khung đăng (`POST /api/projects/{id}/thumbnail-preview`);
  - khi tải lên, và khi bấm "Đặt ảnh thu nhỏ" lần nữa, app gửi đúng ảnh đã ghép;
  - trợ lý điền được qua `prepare_upload`.
  - Không đổi schema timeline.
- **E5f** (2026-12-01):
  - nhạc và tiếng động miễn phí:
    - Openverse (không cần khoá; đặc tả API: `docs/reference/openverse-openapi.json`);
    - Freesound (cần `FREESOUND_API_KEY` trong `.env`; tải bản nghe thử chất lượng cao).
  - Chỉ CC0 và CC BY (lọc cả lúc tìm lẫn lúc tải: giấy phép được hỏi lại kho trước khi tải).
  - File tải về là asset thường, có `assets.source` (migration 0013): kho, tác giả, giấy phép, dòng ghi nguồn. Tải lại cùng một bài thì dùng lại file cũ.
  - Khi đăng YouTube, mô tả tự có khối "Âm thanh:" ghi nguồn các file tải về mà video dùng (`app/services/credits.py`).
  - Tab **Âm thanh miễn phí** trong trình dựng: tìm, nghe thử, tải.
  - Trợ lý có `search_free_audio` và `fetch_free_audio`, và được tự tải (chủ kênh duyệt).
  - Đã thử với Openverse thật: tìm "calm piano", "frying pan sizzle", tải một file CC0.
  - Lưu ý: trên Openverse, tiếng động từ Freesound không có thể loại, nên khi tìm tiếng động app lọc theo độ dài ngắn thay vì theo thể loại.
