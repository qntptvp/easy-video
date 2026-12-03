# Schema timeline

> Trạng thái: **đang dùng v8** (`schema_version: 8`, `backend/app/schemas/timeline.py`).
> - v1 — đã duyệt 2026-11-26 (`docs/decisions/0001`): mục 1–8 bên dưới, vẫn đúng cho track chính.
> - v2 — đã duyệt và đã làm 2026-11-26 (`docs/decisions/0006`): thêm track phụ, xem **mục 9**.
>   Thiết kế chi tiết và lý do: `docs/timeline-schema-v2-proposal.md`.
> - v3 — đã làm 2026-11-26 (`docs/decisions/0008-captions.md`): thêm phụ đề, xem **mục 10**.
> - v4 — đã làm 2026-11-27 (`docs/editing-v4-proposal.md`): cách lấp khung, vị trí cắt ngang, ảnh, lớp phủ, chữ. Xem **mục 11**.
> Khảo sát hệ cũ: `docs/legacy-notes.md`.

## 1. Mục tiêu

Schema phải đủ cho tiêu chí xong giai đoạn 1 (tạo project, nhập video, cắt và ghép
vài đoạn, hoàn tác, render MP4 đúng timeline) và không chặn đường các giai đoạn sau
(phụ đề, nhạc, overlay, agent). Mọi thứ chưa cần thì **không có trong schema**;
thêm sau bằng cách tăng `schema_version` kèm migration.

## 2. Schema v1

### Ví dụ

```json
{
  "schema_version": 1,
  "output": {
    "width": 1920,
    "height": 1080,
    "fps": { "num": 30, "den": 1 }
  },
  "assets": {
    "ast_7Kq2": {
      "duration_ms": 734512,
      "has_video": true,
      "has_audio": true,
      "width": 3840,
      "height": 2160,
      "fps": { "num": 30000, "den": 1001 }
    }
  },
  "main": {
    "clips": [
      { "id": "clp_a1", "asset_id": "ast_7Kq2", "in_ms": 0,      "out_ms": 12500 },
      { "id": "clp_b2", "asset_id": "ast_7Kq2", "in_ms": 15200,  "out_ms": 98000 },
      { "id": "clp_c3", "asset_id": "ast_7Kq2", "in_ms": 120000, "out_ms": 130000 }
    ]
  }
}
```

Timeline trên có thời lượng 12,5 + 82,8 + 10 = 105,3 giây. Clip thứ hai bắt đầu ở
giây 12,5 trên timeline — vị trí **suy ra từ thứ tự**, không lưu.

### Mô hình Pydantic (phác thảo, chưa phải code thật)

```python
class Rational(BaseModel):          # fps chính xác, vd 30000/1001
    num: PositiveInt
    den: PositiveInt

class OutputSettings(BaseModel):
    width: int  = Field(ge=16, le=7680, multiple_of=2)
    height: int = Field(ge=16, le=4320, multiple_of=2)
    fps: Rational

class AssetRef(BaseModel):          # ảnh chụp kết quả ffprobe, bất biến
    duration_ms: PositiveInt
    has_video: bool
    has_audio: bool
    width: PositiveInt | None
    height: PositiveInt | None
    fps: Rational | None

class Clip(BaseModel):
    id: ClipId                      # "clp_" + chuỗi ngắn, duy nhất trong timeline
    asset_id: AssetId
    in_ms: NonNegativeInt           # đoạn [in_ms, out_ms) trong file nguồn
    out_ms: PositiveInt

class MainTrack(BaseModel):
    clips: list[Clip]

class Timeline(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1]
    output: OutputSettings
    assets: dict[AssetId, AssetRef]
    main: MainTrack
```

### Bất biến (kiểm tra sau **mỗi** operation, không chỉ khi load)

1. `0 ≤ in_ms < out_ms ≤ assets[asset_id].duration_ms`.
2. Độ dài clip `out_ms − in_ms` ≥ 1 frame của `output.fps`.
3. `asset_id` của mọi clip có trong `assets`; asset không còn clip nào dùng thì được dọn khỏi `assets`.
4. `id` clip duy nhất.
5. `extra="forbid"`: trường lạ là lỗi, không lặng lẽ bỏ qua.

## 3. Lý do cho từng lựa chọn (và khác gì hệ cũ)

### 3.1 Thời gian: số nguyên mili-giây (`*_ms`)

- **Hệ cũ**: float giây cho clip, mili-giây cho transition, `startMs` cho caption.
- **Lý do**: số nguyên không có sai số cộng dồn khi so sánh/cộng; một đơn vị duy nhất
  cho mọi trường; dễ đọc cho người và cho LLM ở giai đoạn 3 ("cắt 12500–15200").
  Mili-giây mịn hơn một frame (33 ms ở 30 fps) đủ nhiều; timestamp của Whisper/VAD
  ở giai đoạn 2 cũng ở cỡ chục mili-giây.
- **Frame-accurate ở đâu**: khi render, ranh giới **cộng dồn** của các clip được làm
  tròn về frame gần nhất (làm tròn điểm cuối cộng dồn, không làm tròn từng độ dài),
  nên lệch tối đa nửa frame và không trôi dần.
- **Phương án khác đã cân nhắc**: số frame (phụ thuộc fps, đổi fps là phải đổi dữ liệu);
  micro-giây (chính xác hơn nhưng khó đọc, không có lợi ích thực tế ở giai đoạn 1);
  RationalTime kiểu OpenTimelineIO (chuẩn nhưng nặng cho một người dùng).

### 3.2 Track chính "nam châm" (magnetic): clip nối tiếp, vị trí suy ra từ thứ tự

- **Hệ cũ**: mỗi clip có `positionStart/positionEnd` tuyệt đối và `row`; có thể có
  khoảng trống và chồng lấn; render bỏ qua `row`.
- **Lý do**: video YouTube kiểu nói trước máy quay chủ yếu là một chuỗi đoạn được giữ
  lại. Với track nối tiếp:
  - "Cắt" luôn là ripple delete — không có khoảng trống, không chồng lấn, không cần
    bất biến nào về vị trí.
  - Không thể có dữ liệu mâu thuẫn kiểu `positionEnd` lệch với `endTime`.
  - Tự cắt khoảng lặng ở giai đoạn 2 chỉ là một loạt `cut_range`.
  - Render là `trim` + `concat`, đúng thuật toán đã kiểm chứng của hệ cũ.
- **Đánh đổi**: chưa làm được b-roll đè lên, nhạc nền, chữ. Các thứ đó sẽ là track
  **bổ sung** có thời điểm tuyệt đối (thêm ở giai đoạn sau bằng một version schema mới),
  không thay đổi track chính.

### 3.3 Clip chỉ có `asset_id`, `in_ms`, `out_ms`

- **Hệ cũ**: ~40 trường mỗi clip (vị trí, crop, chroma, hiệu ứng, transition, z-index...).
- **Lý do**: giai đoạn 1 chỉ cắt/ghép. Mỗi trường thêm vào là một thứ render phải
  làm đúng và test phải phủ. Không có `speed`, `volume`, `mute`, `fade` — thêm khi có nhu
  cầu thật, kèm migration (giá trị mặc định cho timeline cũ là đơn giản).
- Clip mang cả hình lẫn tiếng của nguồn. Asset chỉ có audio cũng chèn được (render
  phủ hình đen); asset chỉ có hình thì render chèn im lặng.

### 3.4 `assets` là ảnh chụp metadata ngay trong timeline

- **Hệ cũ**: tham chiếu bằng URL (`src`) và chuỗi `"remote:<id>"`; render dò ngược key bằng regex.
- **Lý do**: operation là hàm thuần — cần biết thời lượng asset để validate mà không
  truy vấn DB. Vì file gốc không bao giờ bị ghi đè (nguyên tắc 1), metadata probe là
  bất biến, ảnh chụp không bao giờ lỗi thời.
- Đường dẫn file, proxy, thumbnail **không** nằm trong timeline — chúng ở bảng `assets`
  trong DB. Timeline chỉ biết `asset_id`, nên di chuyển thư mục `data/` không phải sửa timeline.

### 3.5 Không có trạng thái giao diện trong timeline

- **Hệ cũ**: `currentTime`, zoom, selection, panel đang mở... đều bị lưu xuống DB.
- **Lý do**: timeline là nguồn sự thật để render và để agent đọc. Playhead, zoom,
  selection thuộc về frontend (có thể lưu riêng trong localStorage nếu cần).

### 3.6 `output` thuộc timeline, cấu hình encode thì không

- Độ phân giải và fps quyết định nội dung (làm tròn frame, scale/pad) nên nằm trong
  timeline. Codec, CRF, NVENC/x264, bitrate là tham số của **job render**.
- Nguồn khác tỉ lệ khung hình: scale giữ tỉ lệ + pad đen (như hệ cũ). Crop/fit chọn
  được là việc của giai đoạn sau.

## 4. Phiên bản, hoàn tác, đồng thời

### Lưu trữ

```
projects(id, name, head_version, created_at, ...)
timeline_versions(
  project_id, version,            -- version tăng dần trong project, PK kép
  parent_version,                 -- null với bản đầu tiên
  timeline JSONB,                 -- snapshot đầy đủ, đã validate
  ops JSONB,                      -- danh sách operation đã tạo ra version này
  actor,                          -- "user" | "agent" | "system"
  created_at)
```

- **Snapshot đầy đủ mỗi version**, không lưu diff. Timeline giai đoạn 1 cỡ vài KB;
  snapshot đơn giản, đọc O(1), không có lỗi khi phát lại diff.
- Version **không bao giờ bị sửa hay xoá** khi chỉnh sửa bình thường.

### Hoàn tác

- Undo = chuyển `head_version` về `parent_version`. Redo = chuyển về con mới nhất của head.
- Undo/redo **không phải operation** và không tạo version mới — nó chỉ dời con trỏ.
- Sau khi undo rồi làm thao tác mới, nhánh cũ vẫn còn trong DB nhưng không redo tới được
  nữa (giống mọi trình chỉnh sửa thông thường).
- Khác hệ cũ: lịch sử nằm ở backend, sống sót qua F5, và agent dùng chung với người.

### Đồng thời (người và agent cùng sửa)

- Mỗi request áp dụng operation phải gửi `base_version`. Khác `head_version` → **409**,
  client tải lại rồi thử lại. Không gộp tự động.

## 5. Danh sách operation giai đoạn 1

Quy ước chung:

- Mọi thời điểm `*_ms` trên timeline tính theo timeline (sau khi đã cắt), không theo file nguồn.
  Riêng `in_ms/out_ms` là thời điểm trong file nguồn.
- Mọi thao tác là hàm thuần `apply(timeline, op, ctx) -> Timeline`. `ctx` cung cấp bộ
  sinh id (test dùng bộ sinh cố định) và tra metadata asset (cho `insert_clip`).
- Lỗi trả mã có cấu trúc (`clip_not_found`, `range_out_of_bounds`, `clip_too_short`,
  `asset_not_found`, `no_op`...) để UI hiển thị và agent tự sửa tham số.
- Thao tác không làm thay đổi gì (vd cắt một khoảng rỗng) là lỗi `no_op`, không tạo version.

| Operation | Tham số | Hành vi |
|---|---|---|
| `insert_clip` | `asset_id`, `in_ms?` (mặc định 0), `out_ms?` (mặc định hết file), `at_ms?` (mặc định cuối timeline) | Chèn đoạn nguồn vào vị trí `at_ms`. Nếu `at_ms` rơi giữa một clip thì tách clip đó trước. Thêm asset vào `assets` nếu chưa có |
| `cut_range` | `start_ms`, `end_ms` | Xoá khoảng `[start, end)` trên timeline, dồn phần sau lên (ripple). Tách clip ở hai đầu nếu cần. **Thao tác cắt chính** |
| `split_clip` | `at_ms` | Tách clip đang chứa `at_ms` thành hai. Lỗi nếu `at_ms` trùng ranh giới clip |
| `delete_clip` | `clip_id` | Xoá cả clip, dồn lên |
| `move_clip` | `clip_id`, `to_index` | Đổi thứ tự clip (ghép theo thứ tự khác) |
| `trim_clip` | `clip_id`, `in_ms?`, `out_ms?` | Đặt lại đoạn nguồn của một clip (kéo mép clip trên UI) |
| `set_output` | `width?`, `height?`, `fps?` | Đổi thiết lập đầu ra |

Gom thao tác: API nhận **một danh sách** operation, áp dụng tuần tự và nguyên tử
(lỗi ở bất kỳ bước nào thì không có gì được ghi), tạo **một** version. Một cú kéo trên
UI hay "cắt 40 khoảng lặng" ở giai đoạn 2 là một lần undo.

Định dạng gửi lên (discriminated union theo trường `op`):

```json
{
  "base_version": 12,
  "ops": [
    { "op": "cut_range", "start_ms": 12500, "end_ms": 15200 },
    { "op": "move_clip", "clip_id": "clp_c3", "to_index": 0 }
  ]
}
```

Không có trong giai đoạn 1: chữ, phụ đề, nhạc, overlay, tốc độ, âm lượng, transition,
fade. Không có thao tác "thay toàn bộ timeline".

## 6. Migration

- `schema_version` là số nguyên. Mỗi lần đổi schema: tăng số, viết hàm
  `migrate_v{n}_to_v{n+1}`, có test với timeline mẫu của version cũ, cập nhật tài liệu này.
- Migration chạy khi **load** (lazy) và kết quả chỉ được ghi thành version mới khi có
  chỉnh sửa tiếp theo; version cũ trong DB giữ nguyên. Gặp `schema_version` lớn hơn bản
  code hiện tại → từ chối load (học từ `project-state-schema.ts` của hệ cũ).
- Không có migration từ `clipjs_project_state` của hệ cũ: hai hệ khác mục đích, không có
  dữ liệu cũ cần chuyển. (Cần xác nhận — xem mục 8, câu 7.)

## 7. Tóm tắt khác biệt với hệ cũ

| Khía cạnh | Hệ cũ | Đề xuất |
|---|---|---|
| Nơi sửa timeline | Reducer Redux ở trình duyệt | Operation thuần ở backend, UI và agent dùng chung |
| Lưu | Ghi đè cả cục JSON client gửi | Mỗi thao tác tạo một version mới, snapshot bất biến |
| Validate | Envelope Zod lỏng ở FE | Pydantic `extra="forbid"` + bất biến sau mỗi thao tác, ở backend |
| Undo | Trong RAM trình duyệt, mất khi F5 | Con trỏ version trong DB |
| Đơn vị thời gian | Giây float + ms + 0–100 lẫn lộn | Số nguyên ms ở mọi nơi |
| Vị trí clip | Tuyệt đối, nhiều hàng, có gap/chồng lấn | Nối tiếp trên một track chính |
| Tham chiếu file | URL + `"remote:<id>"` | `asset_id` + ảnh chụp metadata |
| UI state | Lưu chung với dữ liệu | Không có trong timeline |
| Render | HLS, chỉ ghép clip video, không MP4 | MP4 từ đúng timeline, NVENC → x264 |

## 8. Quyết định chờ duyệt

1. **Đơn vị thời gian**: số nguyên mili-giây, làm tròn về frame khi render.
2. **Track chính nối tiếp (magnetic)** thay cho vị trí tuyệt đối nhiều hàng như hệ cũ.
3. **Clip tối giản** (`asset_id`, `in_ms`, `out_ms`): chưa có speed/volume/mute/fade.
4. **Ảnh chụp metadata asset nằm trong timeline**; đường dẫn file chỉ nằm trong DB.
5. **Snapshot đầy đủ mỗi version**; undo/redo là dời con trỏ; làm thao tác mới sau undo thì bỏ nhánh redo.
6. **Áp dụng một danh sách operation nguyên tử thành một version**, có `base_version` và trả 409 khi lệch.
7. **Không chuyển dữ liệu** từ `clipjs_project_state` của hệ cũ.
8. **Phạm vi giai đoạn 1**: chỉ 7 operation ở mục 5; chữ/phụ đề để sau.

## 9. Schema v2

Thêm vào v1, không đổi ý nghĩa của bất kỳ trường hay operation v1 nào.

- `schema_version: 2`.
- Clip có thêm `volume_db` (mặc định 0).
- `tracks`: tối đa 8 track phụ, thứ tự trong mảng = thứ tự chồng lớp. Mỗi track:
  `id`, `kind` (`audio` | `video`), `name`, `volume_db`, `muted`, `ducking?`
  (`under_speech_db`, `fade_ms` — hạ track khi có lời nói, dựa trên VAD), `items`.
- Item: `id`, `asset_id`, `in_ms`, `out_ms`, `volume_db`, `fade_in_ms`, `fade_out_ms` và
  **đúng một** trong hai: `start_ms` (vị trí tuyệt đối — nhạc nền) hoặc
  `anchor {clip_id, offset_ms}` (neo vào clip của track chính — b-roll; đi theo clip khi cắt,
  tách, trim, đổi thứ tự; bị xoá theo khi clip bị xoá).
- Track `video` là cảnh chèn toàn khung (không hình-trong-hình), tiếng tắt mặc định.
- Item trong một track được sắp theo vị trí bắt đầu; schema **cho phép** item chồng nhau
  (sau khi cắt, hai điểm neo có thể dồn về một chỗ) — chỉ các thao tác thêm/dời/trim item mới cấm chồng.
  Khi chồng, item bắt đầu sau che item trước.
- Operation mới: `set_clip_volume`, `add_track`, `remove_track`, `set_track`, `add_item`,
  `move_item`, `trim_item`, `delete_item`, `set_item_audio`.
- (2026-11-28, không đổi schema) `add_track.track_id` và `add_item.item_id` tuỳ chọn: id do bên gọi
  chọn (phải chưa dùng, lỗi `id_in_use`), để một lô thao tác vừa tạo track vừa thêm item vào nó.
- Migration v1 → v2 (`backend/app/services/migrations.py`): thêm `"tracks": []` và
  `volume_db: 0` cho mỗi clip; chạy khi load như mục 6.

## 10. Schema v3

Thêm vào v2, không đổi ý nghĩa của bất kỳ trường hay operation nào đã có.

```json
"captions": {
  "muted": false,
  "style": { "font": "Arial", "size": 48, "bold": false, "color": "#FFFFFF",
             "outline_color": "#000000", "outline": 3, "box": false,
             "position": "bottom", "margin_v": 60 },
  "items": [
    { "id": "cap_a1", "anchor": { "clip_id": "clp_a1", "offset_ms": 6700 }, "duration_ms": 2600,
      "text": "Xin chào các bạn",
      "words": [ { "offset_ms": 0, "duration_ms": 400, "text": "Xin" } ] }
  ]
}
```

- **Một track phụ đề**, nằm ở trường riêng `captions`, không nằm trong `tracks`. Lý do xem 0008.
- **Câu phụ đề luôn neo vào một clip** của track chính, không có vị trí tuyệt đối.
- `words` là tuỳ chọn, chỉ có khi câu được tạo từ transcript. Offset của từng từ tính từ đầu câu.
- `style` có cỡ chữ và lề tính cho khung cao 1080 px; khi render thì co giãn theo chiều cao đầu ra. `muted` = không in chữ vào video khi render.
- **Bất biến:** câu được sắp theo thời điểm bắt đầu; điểm neo phải nằm trong clip của nó; từ phải nằm trong câu.
- Schema cho phép hai câu chồng lên nhau, vì sau khi cắt các câu có thể dồn sát vào nhau. Chỉ các thao tác thêm, dời, sửa câu mới từ chối chồng (`caption_overlap`).
- **Khi track chính bị sửa:**
  - `cut_range`, `delete_clip`, `trim_clip` (phần bị bỏ): câu nằm trọn trong phần bị bỏ thì bị xoá; câu bị chạm một phần thì ngắn lại, và bỏ những từ có điểm giữa nằm trong phần bị bỏ, `text` dựng lại từ các từ còn lại. Câu mất hết từ thì bị xoá.
  - Câu bắt đầu trong phần bị cắt thì dời về điểm cắt.
  - `split_clip`, `insert_clip`, `move_clip`: câu đi theo clip, giống b-roll.
- **Operation mới:** `add_caption`, `set_caption` (sửa chữ thì bỏ `words`), `move_caption`, `delete_caption`, `split_caption` (cần có `words`), `merge_captions`, `set_caption_track`, `clear_captions`.
- **Migration v2 → v3:** không phải đổi dữ liệu, vì `captions` có giá trị mặc định.

## 11. Schema v4

- `output.fit`: `contain` (mặc định, viền đen, như v3) | `cover` (đầy khung, cắt bớt) | `blur` (toàn bộ hình trên nền là chính hình đó, phóng to và làm mờ). Áp dụng cho cả clip chính và b-roll.
- `clip.frame_x` (0..1, mặc định 0,5): khi `cover`, chọn phần nào của hình quá rộng được giữ lại (0 = trái, 1 = phải). Đi theo clip qua cắt, tách, trim (vì chép nguyên clip).
- **Operation:**
  - `set_output` nhận thêm `fit`.
  - Thêm `set_clip_frame`.
  - `insert_clip` nhận thêm `volume_db`, `frame_x` (tuỳ chọn), để tạo Short giữ được thiết lập của clip gốc.
- **Migration v3 → v4:** không phải đổi dữ liệu, vì các trường mới đều có giá trị mặc định và mặc định cho kết quả render giống v3.
- **Tạo Short** (`POST /api/projects/{id}/shorts`):
  - Tạo **project mới** 1080×1920, `fit=blur`, giữ fps của project gốc.
  - Dựng bằng các operation thường: clip của đoạn đã chọn, cộng phụ đề trong đoạn đó (cắt theo đoạn, kiểu chữ to và cao hơn cho video dọc).
  - Không chép nhạc và b-roll. Project gốc không đổi.
- **Ảnh** (E3a):
  - `AssetRef.still = true`, thời lượng danh nghĩa `STILL_DURATION_MS` (1 giờ), để vào/ra/trim dùng chung cơ chế với video.
  - Chỉ đặt trên track video. `insert_clip` lên track chính bị từ chối (`still_on_main`).
  - `add_item` mặc định cho ảnh dài 5 giây.
  - Preview là ảnh PNG (giữ nền trong suốt). Render là input lặp (`-loop 1`).
- **Lớp phủ** (E3b):
  - `TrackItem.transform {x, y, scale, opacity}` (tỷ lệ theo khung: tâm, bề rộng, độ đậm). Chỉ có trên track video.
  - Không có `transform` = cảnh chèn toàn khung như v2.
  - Operation: `add_item` nhận `transform`; thêm `set_item_transform` (`null` = về toàn khung).
  - Render: scale theo bề rộng, giữ alpha, đặt theo tâm.
- **Chữ** (E3c):
  - `timeline.titles[]`, mỗi mục gồm `id`, `anchor`, `duration_ms`, `template` (`title` | `lower_third` | `label`), `text`, `subtitle?`.
  - Neo vào clip như b-roll: đi theo khi cắt hoặc dời clip; bị xoá cùng clip.
  - Operation: `add_title`, `set_title`, `move_title`, `delete_title`.
  - Render bằng libass, chung một file ASS với phụ đề.
- Các trường của E3 đều có giá trị mặc định nên **không cần tăng số phiên bản**: timeline v4 lưu trước khi có E3 vẫn đọc được bình thường.
- **Element tự do** (người dùng yêu cầu 2026-11-27: element đặt ở bất kỳ đâu, xoay được):
  - `Transform` có thêm `rotation` (độ, theo chiều kim đồng hồ, −180..180), `flip_h`, `flip_v`.
  - `x`, `y` được phép lệch ra ngoài khung tới nửa khung; `scale` tối đa 3.
  - Render: lật, rồi xoay quanh tâm; phần góc trống sau khi xoay vẫn trong suốt.
  - `Title` có thêm `x`, `y`, `rotation`, `size` (cỡ chữ ở 1080p), `opacity`. Chữ mới thêm bắt đầu ở vị trí mẫu (`TEMPLATE_PLACE`), sau đó kéo đi đâu cũng được; mẫu chỉ còn quyết định kiểu dáng.
  - Chữ đã lưu từ trước mà không có `x`/`y` vẫn render theo bố cục cố định cũ của mẫu.
  - ASS: `\an5\pos(x,y)\frz(-góc)\fs\alpha`.
  - Phụ đề không phải element tự do: vẫn dùng chung một vị trí cho cả track, chỉnh trong tab Phụ đề.

## 12. Schema v5

Chữ có kiểu riêng (`docs/text-styles-proposal.md`, `docs/decisions/0010-text-styles.md`).

- `Title.style: TitleStyle | None`.
  - `None` = kiểu có sẵn của mẫu, như v4.
  - Migration v4 → v5 không đổi dữ liệu.
- `TitleStyle`:
  - `font`: một trong 9 phông có sẵn trên Windows, đủ dấu tiếng Việt (`TITLE_FONTS`);
  - `bold`, `italic`, `color`;
  - `outline` (0–20 px, khung 1080), `outline_color`;
  - `shadow` (độ lệch, 0–20 px), `shadow_color`;
  - `box` (nền chữ), `box_color`, `box_opacity`, `box_padding` (0–60 px);
  - `fade_ms` (0–1000).
- Thao tác:
  - `add_title` nhận `style`.
  - `set_title` nhận `style` (thay toàn bộ kiểu) hoặc `style_reset: true` (về kiểu của mẫu). Không được gửi cả hai cùng lúc.
- Mẫu chữ (preset): `GET /api/title-presets`, định nghĩa ở `app/schemas/title_presets.py`. Mỗi mẫu gồm bố cục và kiểu ban đầu. Thêm mẫu mới không cần đổi schema.
- Render (ASS):
  - Mỗi chữ có kiểu riêng có một dòng `Style: T<n>` riêng.
  - Nền chữ dùng `BorderStyle 3`, nên khi có cả nền lẫn viền thì vẽ hai lớp: `T<n>b` là lớp nền (chữ trong suốt), `T<n>` là lớp chữ có viền.
  - Độ đậm của chữ được gộp vào từng màu, không dùng thẻ `\alpha`.
- Chưa có: căn lề trái/phải. libass căn chữ theo điểm neo, còn element tự do lấy tâm chữ làm điểm neo.

## 13. Schema v6

Phụ đề tô sáng từng từ (kiểu karaoke), mục 2d.3 của `docs/next-phases-plan.md`.

- `CaptionStyle.highlight: HexColor | None`. `None` = không tô, như v5. Migration v5 → v6 không đổi dữ liệu.
- Chỉ câu nào còn mốc thời gian từng từ (`Caption.words`) và các từ ghép lại đúng bằng `text` mới được tô. Câu đã sửa chữ bằng tay (`set_caption` với `text` mới xoá `words`) hiện bình thường.
- Một từ đổi màu từ lúc bắt đầu đến lúc kết thúc của nó; khoảng lặng giữa hai từ thì không từ nào được tô.
- Render (ASS): mỗi từ có cặp thẻ `\t(a,a+1,\1c<màu tô>)\t(b,b+1,\1c<màu chữ>)`, thời gian tính từ đầu dòng. Khi render chia đoạn, dòng bắt đầu giữa câu thì các mốc được dời theo.
- Preview dùng cùng quy tắc (`frontend/lib/caption-words.ts`).
- SRT không đổi (SRT không có màu).

## 14. Schema v7

Chuyển cảnh giữa hai clip chính (`docs/editor-next-proposal.md` mục A1, chủ kênh duyệt 2026-12-01).

- `Clip.transition_in: Transition | None`. `None` = cắt thẳng, như v6. Migration v6 → v7 không đổi dữ liệu.
- `Transition`:
  - `kind`: `dissolve` | `dip_black` | `dip_white` | `slide_left` | `slide_right` | `slide_up` | `wipe` | `zoom`;
  - `duration_ms`: 100–2000.
- **Kiểu chồng:** clip có chuyển cảnh bắt đầu sớm hơn chỗ clip trước kết thúc đúng `duration_ms`, nên hai clip chồng lên nhau trong lúc chuyển. Video ngắn đi đúng bằng tổng thời lượng các chuyển cảnh. Vị trí được tính bởi `clip_spans` (backend) và `placeClips` (frontend), cùng một quy tắc.
- **Bất biến:**
  - clip đầu không có chuyển cảnh;
  - `duration_ms` ≤ một nửa của clip ngắn hơn trong hai clip nó nối (`max_transition_ms`).
- **Sau mỗi lần sửa mạch chính** (`_rebuild` → `fit_transitions`), chuyển cảnh tự ngắn lại cho vừa, hoặc mất nếu còn dưới 100 ms. Cụ thể:
  - tách clip: phần bên phải là cắt thẳng;
  - `cut_range` cắt mất đầu clip: chuyển cảnh của clip đó mất. Nếu phần còn lại bên trái chỉ là đoạn đang hiện dần lên clip trước, phần đó cũng bị cắt luôn.
- **Operation** `set_transition {clip_id, kind | null, duration_ms}`.
  - Mã lỗi `first_clip`: đặt chuyển cảnh vào clip đầu.
  - Mã lỗi `transition_too_long`: quá dài; `details.max_ms` cho biết độ dài tối đa.
- **Render:**
  - Hình dùng `xfade` (`fade`, `fadeblack`, `fadewhite`, `slideleft`, `slideright`, `slideup`, `wipeleft`, `zoomin`); tiếng dùng `acrossfade`. Vị trí làm tròn theo khung hình trên timeline.
  - Khi render chia đoạn, ranh giới đoạn không bao giờ rơi vào giữa một chuyển cảnh (`chunk_ranges(…, joined)`).
- **Xem trước:**
  - Clip sau bắt đầu phát trên thẻ video thứ hai trong lúc clip trước vẫn chạy.
  - Hai hình được vẽ bằng CSS: độ đậm, dịch, phóng, độ sáng, `clip-path` (`frontend/lib/transitions.ts`). Tiếng cũng chuyển dần.
  - Gần giống bản render, không giống từng điểm ảnh.

### v7, bổ sung E5c: hiệu ứng trên clip chính

- `Clip.effects: ClipEffects | None`. Các trường đều có giá trị mặc định nên **không tăng số phiên bản**: timeline v7 lưu trước khi có E5c vẫn đọc bình thường.
- `ClipEffects`:
  - `color: ColorFx | None`, gồm `brightness` (−0,5..0,5), `contrast` (0,5..2), `saturation` (0..3; 0 = đen trắng), `warmth` (−1 lạnh .. 1 ấm);
  - `blur` (0..1), `vignette` (0..1);
  - `zoom: SlowZoom | None`, gồm `from_scale`/`to_scale` (1..2) và tâm khung nhìn `from_x/from_y` → `to_x/to_y`, tính từ khung đầu tới khung cuối của clip.
- **Operation** `set_clip_effects {clip_id, effects | null}`: thay toàn bộ hiệu ứng của clip. Giá trị trung tính thì lưu thành `None`.
- Khi tách clip, cả hai phần giữ nguyên hiệu ứng. Riêng zoom chậm thì chạy lại từ đầu ở mỗi phần.
- **Render:** chạy trên hình đã vừa khung, sau khi cắt đúng số khung hình (`effects_chain`).
  - Zoom: `scale` ×2 rồi `zoompan` (để hình không rung).
  - Màu: `eq`; độ ấm dùng `colortemperature` (10000 K..4000 K).
  - Làm mờ: `gblur`. Viền tối: `vignette`.
- **Xem trước:**
  - CSS `filter` (độ sáng, tương phản, bão hoà; độ ấm bằng `sepia` cộng `hue-rotate`);
  - zoom bằng `transform`, giữ khung nhìn trong hình như bản render;
  - viền tối là một lớp `radial-gradient` (`frontend/lib/effects.ts`).
  - Gần giống bản render, không giống từng điểm ảnh.
- Bộ lọc dựng sẵn (Ấm, Lạnh, Rực, Nhạt, Đen trắng, Cổ điển, Món ăn) và zoom dựng sẵn (Phóng vào, Lùi ra, Lia trái/phải/lên) chỉ điền giá trị; timeline lưu giá trị.
- Chưa có: hiệu ứng cho b-roll và lớp phủ (track phụ).

### v7, bổ sung E5d: hoạt ảnh vào và ra

- `Title.animation_in`, `Title.animation_out`, `TrackItem.animation_in`, `TrackItem.animation_out`: kiểu `Animation | None`.
  - `Animation`: `kind` cộng `duration_ms` (100–3000, mặc định 400).
  - Mặc định là `None`, nên không tăng số phiên bản.
- Kiểu hoạt ảnh:
  - Chữ: `fade`, `pop` (từ 70%), `zoom_in` (từ 160%), `slide_up`, `slide_down`, `slide_left`, `slide_right`.
  - Ảnh và b-roll trên track video: `fade` và các `slide_*` (không đổi cỡ). Track âm thanh không có hoạt ảnh (bất biến của `Timeline`).
- Lúc ra chạy ngược chuyển động lúc vào. Hoạt ảnh nào cũng mờ dần theo chuyển động.
- Mỗi hoạt ảnh được rút ngắn còn tối đa nửa thời gian hiện của phần tử, lúc render và lúc xem trước.
- Chữ có hoạt ảnh được đặt tự do (`Title.placed`): chữ chưa có vị trí dùng chỗ của mẫu (`TEMPLATE_PLACE`).
- **Operation** `set_animation {target_id: ttl_… | itm_…, animation_in, animation_out}`: thay cả hai. Mã lỗi `animation_not_supported` khi đặt `pop`/`zoom_in` cho ảnh, hoặc đặt hoạt ảnh cho âm thanh.
- **Render:**
  - Chữ dùng thẻ ASS: `\fad`, `\move` (chữ trượt cả lúc vào lẫn lúc ra thì chia làm hai dòng, vì ASS chỉ cho một `\move` mỗi dòng), `\fscx`/`\fscy` với `\t`.
  - Ảnh dùng `fade=…:alpha=1` trên luồng ảnh, và biểu thức `x`/`y` theo `t` của `overlay`. Khoảng trượt: cảnh chèn toàn khung trượt cả khung hình; lớp phủ trượt 15% khung.
- **Xem trước:** cùng các con số (`frontend/lib/animations.ts`).

## 15. Schema v8 (đang dùng)

Chiều rộng khung chữ (chủ kênh duyệt 2026-12-03). Trước v8, chữ chỉ xuống dòng ở mép khung hình. Vì vậy chữ đặt lệch sang một bên bị tràn ra ngoài: video dài cá rô đỏ đã đăng với dòng chữ giá bị cắt ở mép trái. Khung xem trước còn xuống dòng khác với bản render.

- **`Title.width: float | None`** (0,05–1): chiều rộng khung chữ, tính theo phần của chiều ngang khung hình, đặt giữa tại `x`. Chữ tự xuống dòng trong khung này, cả lúc xem trước lẫn lúc render.
  - `None`: chữ xuống dòng ở mép khung hình, như v7.
  - Migration v7 → v8 không đổi dữ liệu, chữ cũ giữ nguyên.
  - Đặt `width` thì chữ thành phần tử tự do (`Title.placed`).
- **Operation:**
  - `add_title` nhận `width`. Nếu không đặt, mặc định là 0,9. Chữ đặt gần mép thì hẹp hơn để vừa khung: `default_title_width(x) = min(0,9; 2·min(x, 1−x))`, ví dụ lower third ở `x` 0,25 rộng 0,5.
  - `set_title` cũng nhận `width`.
- **Render:**
  - Dòng ASS của chữ có lề trái và lề phải `(1 − width) · W / 2`. Khi dùng `\pos`, libass xuống dòng theo chiều ngang khung hình trừ hai lề này.
  - Thêm `\q1` để xuống dòng kiểu tham lam như trình duyệt. `WrapStyle 0` của ASS chia các dòng đều nhau, nên sẽ khác với xem trước.
  - Từ dài hơn khung không bị cắt giữa chừng, ở cả hai bên.
- **Xem trước:** phần tử có `width: <width·100>%` và `white-space: pre-wrap`. Hai tay kéo ở cạnh bên đổi chiều rộng, tâm đứng yên (`dragWidth` trong `frontend/lib/element-math.ts`). Tay kéo ở góc vẫn đổi cỡ chữ. Bảng bên phải có ô "Chiều rộng %".
- **Kiểm tra tràn khung** (`backend/app/render/text_fit.py`, hàm thuần):
  - Ước lượng bề ngang chữ theo bề rộng trung bình của ký tự (chữ đậm không chân), chia dòng như bản render, tính cả góc xoay.
  - Báo chữ tràn mép nào: trái, phải, trên hoặc dưới. Chữ theo bố cục cố định của mẫu thì bỏ qua.
  - `TimelineStateOut.warnings: [{target_id, message}]` đi kèm mọi lần đọc và sửa timeline:
    - Trình dựng vẽ chữ đó bằng viền đỏ nét đứt và ghi lý do ở bảng bên phải.
    - `apply_ops` của trợ lý trả về `warnings` để trợ lý sửa trước khi render.
