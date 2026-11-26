# Đề xuất schema timeline v2 — track phụ (nhạc nền, b-roll, hiệu ứng âm thanh)

> Trạng thái: **ĐÃ DUYỆT** (2026-11-26, mô hình Final Cut Pro — `docs/decisions/0006-product-direction.md`). Tiến độ:
> - **Bước 1a (xong, 2026-11-26):** schema v2 trong code (`tracks` âm thanh với item tuyệt đối, `volume_db` cho clip), migration v1→v2 khi load, các operation `set_clip_volume`, `add_track`, `remove_track`, `set_track`, `add_item`, `move_item`, `trim_item`, `delete_item`, `set_item_audio`, có test. Track video và item neo (b-roll) **chưa** có trong model — thêm ở bước 2.
> - **Bước 1b (xong, 2026-11-26):** render trộn âm thanh (âm lượng dB, fade, ducking theo VAD; render theo lô trộn ở bước nối), preview bằng thẻ `<audio>` đồng bộ theo đồng hồ preview, giao diện: nút "♪ Nhạc nền" trong thư viện, làn nhạc kéo-dời được, thanh chỉnh track/đoạn nhạc, âm lượng clip. Công thức ducking giống nhau ở `backend/app/render/audio.py` và `frontend/lib/timeline-math.ts`.
> - Giới hạn preview: không khuếch đại được quá 0 dB (render thì được); nhạc có thể lệch vài chục ms.
> - **Bước 2 (xong, 2026-11-26):** track `video` (cảnh chèn toàn khung, tiếng tắt mặc định), item có `anchor {clip_id, offset_ms}` hoặc `start_ms`. Item neo đi theo clip qua `cut_range`, `split_clip`, `insert_clip`, `trim_clip`, `move_clip`; `delete_clip` xoá item neo vào clip đó. Render phủ hình chính xác theo frame, kể cả qua ranh giới lô. Preview: thẻ `<video>` thứ ba phủ lên. Giao diện: nút "▣ B-roll", làn video.
> - Khác với đề xuất ban đầu ở một điểm: **không còn cấm các item chồng nhau trong schema** (chỉ cấm khi người dùng thêm/dời/trim item). Lý do: sau khi cắt, hai điểm neo có thể dồn về cùng một chỗ; nếu schema cấm thì thao tác cắt (và tự cắt khoảng lặng) sẽ bị từ chối. Khi chồng nhau, item bắt đầu sau che item trước.
> - Chưa làm: kéo mép để trim item trên giao diện (backend có `trim_item`); hình-trong-hình.
> Schema đang dùng: **v2**. Tóm tắt schema đã gộp vào `docs/timeline-schema.md` mục 9; tài liệu này giữ thiết kế và lý do.

## 1. Vấn đề

Schema v1 chỉ có **một track chính nối tiếp**. File nhạc thêm vào sẽ thành một đoạn hình đen
nằm trên track chính, chứ không phải nhạc nền chạy song song. Không có cách chèn b-roll
(cảnh minh hoạ) che lên hình mà vẫn giữ tiếng nói.

## 2. Nguyên tắc giữ nguyên từ v1

- Track chính vẫn là nam châm (nối tiếp), mọi thao tác v1 giữ nguyên ý nghĩa.
- Thời gian vẫn là số nguyên mili-giây; timeline v1 chuyển sang v2 bằng một migration đơn giản.
- Mọi thay đổi vẫn qua operation có kiểm tra; tự động (planner) vẫn sinh operation thường.

## 3. Điểm khó nhất: track phụ đi theo track chính thế nào khi cắt?

Khi cắt một đoạn ở track chính (bằng tay hay tự cắt khoảng lặng), mọi thứ phía sau dồn lên.
Hai loại nội dung phụ cần hành vi **khác nhau**:

| Loại | Muốn gì khi track chính bị cắt | Đề xuất |
|---|---|---|
| **B-roll, hiệu ứng âm thanh** (gắn với một câu nói cụ thể) | Đi theo đúng câu nói đó | **Neo vào clip** của track chính: `anchor = {clip_id, offset_ms}`. Clip dồn thì nó dồn theo |
| **Nhạc nền** (trải dài cả video) | Chạy liền mạch, không bị giật/nhảy | **Vị trí tuyệt đối** trên timeline: `start_ms`. Cắt track chính không cắt nhạc; nhạc dài hơn video thì bị cắt ở cuối khi render |

Quy tắc cho item neo khi clip của nó bị đổi:

- Clip bị `split_clip` / `cut_range` tách đôi → item neo lại vào phần chứa điểm neo, offset được tính lại.
- Điểm neo rơi vào đoạn bị cắt bỏ → neo về điểm cắt (item vẫn còn, không tự mất).
- Clip bị `delete_clip` → item bị xoá theo (cùng một version, hoàn tác được).
- `move_clip` → item đi theo clip.

## 4. Schema v2 (phác thảo)

```json
{
  "schema_version": 2,
  "output": { "width": 1920, "height": 1080, "fps": { "num": 30, "den": 1 } },
  "assets": { "...": "như v1" },
  "main": {
    "clips": [
      { "id": "clp_a1", "asset_id": "ast_talk", "in_ms": 0, "out_ms": 12500, "volume_db": 0 }
    ]
  },
  "tracks": [
    {
      "id": "trk_music", "kind": "audio", "name": "Nhạc nền",
      "volume_db": -18, "muted": false,
      "ducking": { "under_speech_db": -10, "fade_ms": 300 },
      "items": [
        { "id": "itm_m1", "asset_id": "ast_song", "in_ms": 0, "out_ms": 180000,
          "start_ms": 0, "volume_db": 0, "fade_in_ms": 1000, "fade_out_ms": 3000 }
      ]
    },
    {
      "id": "trk_broll", "kind": "video", "name": "B-roll", "muted": true,
      "items": [
        { "id": "itm_b1", "asset_id": "ast_city", "in_ms": 4000, "out_ms": 7000,
          "anchor": { "clip_id": "clp_a1", "offset_ms": 6200 } }
      ]
    }
  ]
}
```

- `tracks` rỗng mặc định → timeline v1 đổi sang v2 chỉ cần thêm `"tracks": []` và `volume_db: 0` cho clip.
- Item có **đúng một** trong hai: `start_ms` (tuyệt đối) hoặc `anchor` (neo).
- **Track video = cảnh chèn (cutaway) toàn khung:** b-roll che hình chính, tiếng nói vẫn chạy.
  Không có hình-trong-hình, vị trí, scale trong v2 (để sau nếu cần).
- **Âm lượng tính bằng dB** (0 = giữ nguyên, −6 ≈ nhỏ một nửa), đặt được ở clip, item và cả track.
- **Ducking (tự hạ nhạc khi có lời nói):** dùng chính kết quả VAD đã có ở giai đoạn 2 để dựng
  đường âm lượng cho track nhạc — kết quả **xác định trước** (preview và render giống nhau),
  không dùng sidechain compressor.
- Thứ tự các track trong mảng = thứ tự chồng lớp (video sau che video trước); số track tối đa: 8.

## 5. Operation mới

| Operation | Tham số chính |
|---|---|
| `add_track` / `remove_track` | `kind`, `name` / `track_id` |
| `set_track` | `track_id`, `name?`, `volume_db?`, `muted?`, `ducking?` |
| `add_item` | `track_id`, `asset_id`, `in_ms?`, `out_ms?`, `at_ms` (vị trí timeline), `placement: "anchored" \| "absolute"` (mặc định: video → neo, audio → tuyệt đối) |
| `move_item` | `item_id`, `at_ms` (neo lại theo vị trí mới nếu là item neo) |
| `trim_item` | `item_id`, `in_ms?`, `out_ms?` |
| `delete_item` | `item_id` |
| `set_item_audio` | `item_id`, `volume_db?`, `fade_in_ms?`, `fade_out_ms?` |
| `set_clip_volume` | `clip_id`, `volume_db` (track chính) |

Các operation v1 (`cut_range`, `split_clip`, `delete_clip`, `move_clip`) được cập nhật để xử lý item neo
theo mục 3. Có test cho từng operation mới và cho mọi tổ hợp cắt/tách với item neo.

## 6. Render và preview

- **Render:** thêm `overlay` (bật/tắt theo thời gian) cho b-roll và `amix` cho audio, đường âm lượng
  theo dB/ducking. Render theo lô (decision 0004) giữ nguyên: mỗi lô nhận phần track phụ nằm trong cửa sổ thời gian của nó.
- **Preview:** thêm một thẻ `<video>` cho b-roll và các thẻ `<audio>` cho track nhạc, đồng bộ theo đồng hồ
  của track chính. Preview âm thanh có thể lệch vài chục ms; render luôn chính xác.
- **Giao diện:** các làn track phụ dưới track chính; kéo file từ thư viện vào làn; kéo item để di chuyển,
  kéo mép để trim; thanh âm lượng/ducking theo track.

## 7. Ước lượng

Lớn hơn mọi phần đã làm: schema + migration + ~10 operation + render compositing + preview đa nguồn + UI làn.
Đề xuất chia 2 bước, mỗi bước chạy được và có test:

1. **Nhạc nền:** track audio tuyệt đối, âm lượng, fade, ducking theo VAD.
2. **B-roll:** track video neo theo clip, cutaway toàn khung.

## 8. Các quyết định (đã duyệt 2026-11-26)

1. Thêm `tracks` vào schema v2, giữ nguyên track chính nối tiếp.
2. **Hai kiểu vị trí:** b-roll/hiệu ứng **neo vào clip**; nhạc nền **tuyệt đối**. Quy tắc khi cắt/tách/xoá như mục 3.
3. B-roll v2 chỉ là **cảnh chèn toàn khung** (không hình-trong-hình).
4. Âm lượng bằng dB ở clip, item, track; **ducking dựa trên VAD** đã có.
5. Đưa vào lộ trình CLAUDE.md thành **giai đoạn 2b "Track phụ"**, trước agent (giai đoạn 3). (Ban đầu định làm sau transcribe; thực tế làm trước, vì transcribe cần máy chính có GPU) —
   để agent sau này chèn được b-roll/nhạc bằng chính các operation này. Làm theo 2 bước ở mục 7.
