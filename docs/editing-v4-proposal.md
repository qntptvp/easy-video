# Đề xuất: chỉnh sửa nâng cao, video Short, preset theo nền tảng, lớp phủ (schema v4)

> Trạng thái: **ĐÃ DUYỆT** (2026-11-27, "đồng ý theo đề xuất"). E1 xong 2026-11-27; E2 xong 2026-11-27 (preset nền tảng, cách lấp khung, Tạo Short); E3 xong 2026-11-27 (ảnh, lớp phủ kéo thả, chữ theo mẫu); E4 xong 2026-11-27 (kéo mép b-roll, nhạc, lớp phủ, chữ; phụ đề chỉ mép phải). **Giai đoạn 2e hoàn tất.** Bổ sung 2026-11-27 theo yêu cầu: ảnh, video phủ và chữ đều là element tự do (đặt ở bất kỳ đâu, xoay, lật, đổi cỡ), có chấm xoay và tay nắm đổi cỡ trên preview (`docs/timeline-schema.md` mục 11).
> Quyết định của người dùng (2026-11-27): hoãn agent (`docs/agent-scope-proposal.md`, phương án P3). Ưu tiên tính năng chỉnh sửa: xuất video Short, sẵn tuỳ chọn cho các nền tảng, chèn element, ảnh, video overlay, và cho chỉnh được kích thước panel.

## Hiện trạng

- **Khung hình:** đổi được (`set_output`), nhưng hình gốc khác tỷ lệ thì chỉ được thu lại cho vừa, kèm viền đen. Video ngang đưa vào khung dọc 9:16 sẽ thành một dải nhỏ giữa màn hình.
- **Track video:** chỉ có cảnh chèn phủ kín toàn khung (b-roll). Chưa có hình-trong-hình, vị trí, kích thước, độ trong suốt.
- **Ảnh:** chưa nhập được. Ảnh không có thời lượng nên bị từ chối ngay lúc nhập file.
- **Chữ:** chỉ có phụ đề. Chưa có tiêu đề, lower-third.
- **Giao diện:** kích thước panel cố định (thư viện 280px, khung phải 300px, timeline 230px).

## Các bước (mỗi bước chạy được và có test rồi mới sang bước sau)

| Bước | Nội dung | Đổi schema? | Cỡ |
|---|---|---|---|
| **E1** | Panel kéo đổi kích thước | Không | Nhỏ |
| **E2** | Preset nền tảng + cách lấp khung (khi hình khác tỷ lệ) + tạo Short từ một đoạn | **v4** | Vừa |
| **E3** | Lớp phủ: ảnh, video hình-trong-hình, chữ và element; kéo thả trên preview | **v4** | Lớn |
| **E4** | Kéo mép để trim b-roll, nhạc, lớp phủ trên timeline (nợ từ 2b) | Không | Nhỏ |

Đề xuất thứ tự: **E1 → E2 → E3 → E4**. E1 không đụng schema, làm được ngay. E2 và E3 dùng chung một lần nâng schema v4 (có migration). Mỗi bước sau E1 đều cần duyệt mục "Quyết định" bên dưới.

### E1 — Panel kéo đổi kích thước

- Kéo vạch chia giữa: thư viện | preview | khung phải, và preview | timeline.
- Kích thước được nhớ trong trình duyệt (localStorage). Bấm đúp vạch chia thì về mặc định. Có giới hạn nhỏ nhất và lớn nhất để không panel nào biến mất.
- Có nút thu gọn thư viện và khung phải để preview to hơn.
- Không thêm thư viện mới: CSS grid kết hợp vài dòng xử lý kéo chuột.

### E2 — Preset nền tảng, lấp khung, tạo Short

**Preset đầu ra.** Là lựa chọn nhanh, sau đó vẫn sửa được từng giá trị:

| Preset | Kích thước | Ghi chú |
|---|---|---|
| YouTube | 1920×1080 (16:9) | mặc định hiện tại |
| YouTube Shorts / TikTok / Reels | 1080×1920 (9:16) | phụ đề mặc định to hơn, đặt cao hơn để tránh nút bấm của app |
| Instagram bài đăng | 1080×1350 (4:5) | |
| Vuông | 1080×1080 (1:1) | |

- Chọn được 30 hoặc 60 fps.
- Thiết lập encode theo nền tảng (bitrate, giới hạn độ dài, ví dụ Shorts ≤ 3 phút) là **tuỳ chọn của lần render**, không lưu trong timeline (giữ đúng quyết định v1 §3.6). Khi render, app cảnh báo nếu vượt giới hạn của nền tảng.

**Cách lấp khung khi hình gốc khác tỷ lệ** (`output.fit`):

| Kiểu | Kết quả | Dùng khi |
|---|---|---|
| `contain` | Thu nhỏ cho vừa, viền đen (như hiện tại) | Giữ nguyên toàn bộ hình |
| `cover` | Phóng to cho đầy khung, cắt bớt hai bên | Short từ video ngang, khi chủ thể ở giữa |
| `blur` | Hình đầy đủ ở giữa, nền là chính hình đó phóng to và làm mờ | Kiểu hay gặp trên Shorts/Reels, không mất phần nào của hình |

- Với `cover`, mỗi clip có thêm **vị trí cắt ngang** (`frame_x`, 0 = mép trái, 0,5 = giữa, 1 = mép phải), để dời khung theo chủ thể (tay, cái thớt…). Chỉnh trong Inspector.
- Chưa có chuyển động máy quay theo thời gian (keyframe): để sau, theo decision 0006 §4.

**Tạo Short từ một đoạn:**
- Đánh dấu vào/ra (I/O) trên timeline, hoặc chọn đoạn trong tab Lời thoại → bấm **"Tạo Short từ đoạn này"**.
- App tạo **project mới**, preset 9:16, `fit = blur`. Project mới gồm các clip của đoạn đó, kèm phụ đề nằm trong đoạn (chép sang, đổi sang kiểu chữ cho video dọc).
- Project mới được dựng bằng các operation thường (`insert_clip`, `add_caption`…), có lịch sử và hoàn tác riêng. **Hai project độc lập**: sửa Short không ảnh hưởng video dài.

### E3 — Lớp phủ: ảnh, video hình-trong-hình, chữ và element

- **Ảnh là một loại asset mới** (PNG, JPG, WebP; PNG có nền trong suốt dùng làm sticker, logo).
  - Ảnh không có thời lượng, nên khi đặt lên track thì đặt bao lâu cũng được.
  - Preview dùng thẻ `<img>`. Render dùng `-loop 1`.
- **Item trên track video có thêm `transform`** (tuỳ chọn):
  - Gồm: vị trí tâm `x`, `y` (0..1 theo khung), `scale` (so với chiều rộng khung), `opacity`, và fade vào/ra.
  - Không có `transform` = cảnh chèn toàn khung như hiện tại. Timeline cũ không đổi ý nghĩa.
- **Chọn kiểu track:**
  - "Cảnh chèn" (b-roll toàn khung, tắt tiếng, đã có).
  - "Lớp phủ" (logo, ảnh, video nhỏ góc màn hình), chồng theo thứ tự track.
- **Element chữ** dùng template có tham số (decision 0006 §4): tiêu đề giữa màn hình, lower-third (tên + mô tả), nhãn góc.
  - Render bằng libass, như phụ đề, nên đã chạy được tiếng Việt.
  - Item chữ không có asset, chỉ có `text`, `template`, `style`; được đặt trên track lớp phủ.
- **Thao tác trên preview:**
  - Bấm vào lớp phủ để chọn. Kéo để dời, kéo góc để đổi cỡ.
  - Inspector có ô số để chỉnh chính xác.
  - Mỗi lần thả chuột là một operation (`set_item_transform`), hoàn tác được.
- **Neo và cắt:** lớp phủ neo vào clip như b-roll (đi theo khi cắt), hoặc đặt tuyệt đối (ví dụ logo chạy suốt video).
- **Chưa làm** trong v4: xoay, mặt nạ, keyframe, hiệu ứng chuyển cảnh. Để sau, chờ khi có nhu cầu thật.

### E4 — Kéo mép để trim item trên timeline

- Kéo mép trái hoặc phải của b-roll, nhạc, lớp phủ. Backend đã có `trim_item`. Với ảnh và chữ thì kéo mép là đổi thời lượng.

## Schema v4 (phác thảo; chốt chi tiết khi làm, cập nhật `docs/timeline-schema.md`)

```json
{
  "schema_version": 4,
  "output": { "width": 1080, "height": 1920, "fps": {"num": 30, "den": 1}, "fit": "blur" },
  "assets": { "ast_logo": { "kind": "image", "has_video": true, "has_audio": false, "width": 512, "height": 512 } },
  "main": { "clips": [ { "id": "clp_a", "...": "...", "frame_x": 0.4 } ] },
  "tracks": [
    { "id": "trk_ov", "kind": "video", "role": "overlay", "items": [
      { "id": "itm_logo", "asset_id": "ast_logo", "start_ms": 0, "duration_ms": 120000,
        "transform": { "x": 0.88, "y": 0.08, "scale": 0.15, "opacity": 0.9 } },
      { "id": "itm_t1", "text": "Cá Kinmedai", "template": "lower_third",
        "anchor": { "clip_id": "clp_a", "offset_ms": 2000 }, "duration_ms": 4000 }
    ] }
  ]
}
```

- **Migration v3 → v4:** thêm `fit: "contain"` cho output (giữ đúng cách render hiện tại), `role: "cutaway"` cho track video có sẵn. Các trường mới khác đều có giá trị mặc định.
- **Operation mới (dự kiến):**
  - `set_output` thêm `fit`, cùng `set_clip_frame` (đặt `frame_x`).
  - `set_item_transform`.
  - `add_text_item` và `set_text_item`.
  - `add_item` với asset ảnh (cần `duration_ms`).
  - Mỗi operation có test, gồm cả trường hợp tham số sai.
- **Render:**
  - `cover` và `blur` dựng bằng bộ lọc FFmpeg (scale, crop, boxblur).
  - Lớp phủ dùng `overlay` có toạ độ, kèm alpha.
  - Chữ dùng ASS.
  - Mỗi loại đều có test render tích hợp kiểm tra màu điểm ảnh, như các test hiện có.

## Quyết định cần duyệt

1. Thứ tự **E1 → E2 → E3 → E4**. Làm E1 ngay (không đổi schema)?
2. **Schema v4** như phác thảo trên, kèm migration từ v3.
3. Ba cách lấp khung `contain` / `cover` / `blur`, cộng vị trí cắt ngang theo từng clip. Chưa có keyframe.
4. **Short là project mới**, chép đoạn được chọn sang (không phải "phiên bản" dùng chung với video dài).
5. **Lớp phủ** = `transform` trên item của track video. Ảnh là asset mới. Element chữ dùng template, render bằng libass.
6. Danh sách preset nền tảng ở mục E2 (thêm hay bớt nền tảng nào?).
