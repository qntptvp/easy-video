# Ghi chú khảo sát hệ thống cũ

Khảo sát ngày 2026-11-26, chế độ chỉ đọc. Không sửa gì trong hai repo cũ.
Commit mới nhất lúc khảo sát: `tkr_nextjs` b734fee, `tkr_backend` 353d4cb.

## 0. Bối cảnh: hai repo cũ không phải "trình dựng video đơn giản"

Đây là điểm lệch lớn nhất so với CLAUDE.md (xem thêm mục 7).

- `tkr_nextjs` + `tkr_backend` là **TKR Platform**: nền tảng doanh nghiệp đa công ty
  (multi-tenant theo `company_id`), gồm nhiều module: SOP (quy trình đào tạo),
  bản vẽ kỹ thuật + 3D, chat AI/RAG, nhắn tin nội bộ (IM), PDF, dịch tài liệu,
  tra cứu hải quan, tích hợp Odoo/Keycloak... (`tkr_backend/ARCHITECTURE.md`).
- Trình dựng video chỉ là **một phần của module SOP**: dựng video đào tạo cho
  công nhân xem trên tablet ở xưởng, kèm phụ đề nhiều ngôn ngữ và giọng TTS.
- Hạ tầng cũ: FastAPI + **SQLModel (đồng bộ)** + Alembic, **Celery + Redis**,
  **MinIO (S3)**, một `ai_server` riêng trên máy DGX (Whisper, TTS, embedding) và vLLM.

Hệ quả: phần đáng tham khảo chỉ là một lát mỏng; phần lớn code cũ gắn với
tenant, SOP, S3, Odoo và không chép được.

## 1. Định dạng project/timeline

### Lưu ở đâu

- Toàn bộ trạng thái editor lưu thành **một cột JSON** `sop_attachments.clipjs_project_state`
  (`tkr_backend/app/models/sop_attachment.py:41`), gắn với một attachment video
  của một bước SOP. Không có bảng project riêng cho editor.
- FE lưu bằng `POST /sop-steps/{step_id}/save_clipjs_data`, đọc bằng
  `GET /sop-steps/{step_id}/clipjs_data` (`tkr_backend/app/api/v1/steps.py:935`).
  Mỗi lần lưu **ghi đè cả cục JSON** do client gửi lên; backend không validate
  nội dung (chỉ là `Dict[str, Any]`).
- Không có lịch sử phiên bản ở backend. Undo/redo chỉ nằm trong Redux của trình
  duyệt (mất khi F5). Có "phiên bản SOP" (`sop_versions.py`) nhưng đó là snapshot
  cả tài liệu SOP khi duyệt/xuất bản, không phải undo timeline.

### Cấu trúc (`tkr_nextjs/app/types/index.ts`, `app/store/slices/projectSlice.ts`)

`ProjectState` là một object phẳng, trộn lẫn dữ liệu dựng và trạng thái giao diện:

| Nhóm | Trường |
|---|---|
| Dữ liệu dựng | `mediaFiles[]`, `textElements[]`, `shapeElements[]`, `captionTracks[]`, `betweenClipTransitions{}`, `resolution`, `fps`, `aspectRatio` |
| Trạng thái UI (cũng bị lưu xuống DB) | `currentTime`, `isPlaying`, `zoomLevel`, `timelineZoom`, `selected*Ids`, `activeSection`, `visibleRows`, `exportSettings`... |
| Thư viện file | `uploadedFiles[]`, `filesID[]` |
| Lịch sử | `history[]`, `future[]` (snapshot nguyên state, tối đa 50; bị xoá trước khi lưu) |

Một clip (`MediaFile`) dùng **vị trí tuyệt đối**:

```ts
{ id, fileId: "remote:<attachment_uuid>", src: "/api/fastapi/media/<key>", type,
  startTime, endTime,          // đoạn trong file nguồn (giây)
  positionStart, positionEnd,  // vị trí trên timeline (giây)
  row, zIndex, playbackSpeed, volume /* 0–100 */, x, y, width, height, opacity,
  crop, chromaKey*, fadeIn, fadeOut, effects, transition, entranceTransition, ... }
```

Phiên bản schema: `_schemaVersion = 3`, validate bằng Zod ở **FE** khi load/save,
nhưng chỉ là "envelope" lỏng (`z.array(z.any())`) — mọi trường bên trong đi qua
không kiểm tra (`app/components/editor/state/project-state-schema.ts`).

### Vấn đề của định dạng cũ

1. **Đơn vị lẫn lộn**: clip tính bằng giây (float); transition tính bằng **mili-giây**;
   caption (kế thừa kiểu `Caption` của Remotion) dùng `startMs/endMs` nhưng vẫn còn
   `start/end` giây "legacy"; `volume` 0–100; `opacity` của text 0–1 còn của shape 0–100.
2. **Thông tin dư và có thể mâu thuẫn**: `endTime`, `positionEnd`, `playbackSpeed`
   phải thoả `endTime − startTime = (positionEnd − positionStart) × speed`, nhưng
   không ai kiểm tra. Render cũ bỏ qua `endTime` và tự tính lại; thao tác split ở FE
   thì lại dùng `endTime` (`useTimelineShortcuts.ts:116`). Hai chỗ có thể cho kết quả khác nhau.
3. **Trộn UI state vào dữ liệu dựng**, khiến hai lần lưu cùng nội dung vẫn khác nhau.
4. **Tham chiếu file bằng URL/chuỗi** (`src` là URL proxy, `fileId` là `"remote:<id>"`);
   render phải dò ngược `storage_key` từ URL bằng regex (`render_hls.py:89`).
5. Trường không dùng nữa vẫn nằm trong type (chroma key, animation, transition — tính
   năng đã gỡ 2026-07-09 nhưng type và dữ liệu cũ vẫn mang).
6. Mọi chỉnh sửa là reducer Redux chạy ở trình duyệt; backend chỉ nhận kết quả cuối.
   Không có lớp thao tác dùng chung, không validate từng thao tác.

## 2. Cách render

Lịch sử theo tài liệu trong repo FE (`docs/remotion-audit.md`,
`docs/remotion-replacement-plan.md`, `docs/native-video-engine-design.md`):

| Thời điểm | Preview | Xuất file |
|---|---|---|
| Trước 2026-07-09 | Remotion Player | Remotion SSR (đã "dormant") |
| 2026-07-09 | **Gỡ Remotion hoàn toàn** (lý do license). Thay bằng "NativeVideoEngine": nhiều thẻ `<video>` + đồng hồ theo `video.currentTime`, chữ/hình là DOM overlay | — |
| 2026-08-13 | — | **Gỡ task render MP4**. Chỉ còn `render_hls` |

Hiện trạng render phía server: `tkr_backend/app/worker/tasks/render_hls.py`

- Chỉ lấy clip `type == "video"`, sắp theo `positionStart`, **bỏ qua `row`**
  (không compositing nhiều track), bỏ qua audio/ảnh/text/shape/caption.
- Dựng một `filter_complex` FFmpeg: mỗi clip `trim → setpts → scale+pad → fps`,
  audio `atrim → atempo (chain) → volume → aresample`; khoảng trống thành
  `color=black` + `anullsrc`; ghép bằng `concat`. Encode libx264 (CPU), không NVENC.
- Sau đó trộn audio TTS từng ngôn ngữ và đóng gói **HLS** để phát trên tablet.
  Chữ và phụ đề **không** được burn vào video — chúng là overlay DOM ở client.
- Idempotent bằng fingerprint (hash của segment + tham số); trùng thì bỏ qua.

Hệ quả: **hệ thống cũ hiện không xuất được MP4 đúng với timeline**.
`DownloadModal.tsx` vẫn gọi `POST /sop-steps/{id}/attachments/{vid}/jobs/render`
với `render_engine: "remotion"`, nhưng endpoint này không còn trong backend
(chỉ còn `/attachments/{id}/jobs/render-hls`) — tức là nút tải về đang hỏng hoặc đã ẩn.

Không dùng ffmpeg.wasm hay canvas để xuất file.

## 3. Tính năng chỉnh sửa đang có (FE)

Còn hoạt động:

- Thêm video/ảnh/audio vào timeline nhiều hàng (`row`), kéo thả, snapping, zoom.
- Split tại playhead (phím S), trim bằng kéo mép clip, xoá, nhân bản.
- `playbackSpeed`, `volume` theo clip.
- Chữ (`TextElement`: font, màu, nền, viền, bóng, căn lề), hình khối (`ShapeElement`).
- Phụ đề: nhiều `CaptionTrack` theo ngôn ngữ, nhập SRT/VTT, highlight từ, emoji.
- TTS theo ngôn ngữ (backend, qua `ai_server`), sinh VTT tự động bằng Whisper từ xa / Gemini.
- Undo/redo trong trình duyệt (snapshot cả state, giới hạn 50).

Đã gỡ (2026-07-09): chroma key, animation chữ, transition giữa clip, kiểu phụ đề TikTok.
Type và một số UI còn sót lại.

## 4. API và model dữ liệu backend cũ (phần liên quan video)

| Thành phần | Mô tả | File |
|---|---|---|
| `SopAttachment` | Mọi file (video gốc, MP4, thumb, phụ đề, TTS sprite...) chung một bảng, phân biệt bằng `kind`; có `company_id`, `step_id`, `storage_bucket/key`, `meta` JSON, `clipjs_project_state` JSON | `app/models/sop_attachment.py` |
| `Job` | `type`, `status` (`pending, queued, running, waiting_children, success, failed, canceled`), `queue`, `priority`, `payload`, `result` (chứa `progress`, `message`), `attempts/max_attempts`, `external_task_id` (Celery id) | `app/models/job.py`, `app/models/enums.py` |
| Upload video | Upload nhiều phần (session/parts/complete) lên S3, rồi enqueue transcode | `app/api/v1/attachments_video.py` |
| Transcode | ffprobe; nếu cần thì encode x264 (tối đa 1080p, CRF 25, `-g 60`) và **ghi đè file gốc trên S3 cùng key**; tạo thumbnail | `app/worker/tasks/transcode.py:294` |
| Tiến độ job | Worker ghi `job.result.progress` (0..1); FE **poll** `GET /render_jobs/{id}` mỗi 2 giây (không SSE cho job) | `app/worker/job_progress.py`, `app/api/v1/render_jobs.py` |
| Hàng đợi | Celery + Redis; Postgres chỉ lưu bản ghi `Job` để hiển thị | `app/worker/celery_app.py` |

## 5. Chép lại gì, bỏ gì

### Đáng chép (viết lại cho hợp kiến trúc mới, ghi nguồn khi chép)

| Thứ | Nguồn | Ghi chú khi chép |
|---|---|---|
| Thuật toán dựng `filter_complex` trim/concat + scale/pad + `fps` | `render_hls.py::_bake_flat` | Đổi đầu vào từ dict lỏng sang model Pydantic; bỏ phần gap (timeline mới không có khoảng trống); thêm NVENC + lùi về x264; làm tròn ranh giới theo frame |
| `_atempo_chain` (atempo chỉ nhận 0.5–2.0) | `render_hls.py:66` | Chỉ cần khi có tốc độ clip — chưa có ở giai đoạn 1 |
| Ý tưởng fingerprint để render idempotent | `render_hls.py::_fingerprint` | Dùng hash của timeline version + tham số output làm khoá render |
| Ý tưởng `set_job_progress` (kẹp 0..1, không bao giờ làm hỏng job) | `job_progress.py` | Đẩy qua SSE thay vì poll |
| Tham số transcode proxy (`-g 60`, `+faststart`, giới hạn độ phân giải) | `transcode.py::_encode_x264` | Dùng cho **proxy**, không ghi đè file gốc |
| Bài học kiến trúc: "đồng hồ = phần tử video", migration theo bước, từ chối load schema mới hơn | `docs/native-video-engine-design.md`, `project-state-schema.ts` | Áp dụng cho migration timeline ở backend |

### Bỏ

- Multi-tenant, phân quyền, SSO, Odoo, Keycloak, mọi module ngoài video (CLAUDE.md mục 12).
- Celery, Redis, MinIO/S3 (CLAUDE.md dùng bảng `jobs` Postgres và file local trong `data/`).
- `ProjectState` và toàn bộ shape `mediaFiles/textElements/...` — thiết kế lại (xem `timeline-schema.md`).
- Lưu nguyên cục JSON từ client; undo chỉ ở trình duyệt.
- Transcode ghi đè file gốc.
- HLS, TTS, phụ đề đa ngôn ngữ, gọi `ai_server`/Gemini.
- Redux slice editor (33k LOC editor, `strict: false`) — giao diện mới viết lại tối thiểu.

## 6. Ghi chú bảo mật khi khảo sát

`tkr_nextjs` có `.env` và `.env.production` thật trong thư mục làm việc. Không mở,
không chép bất kỳ giá trị nào sang repo này.

## 7. Chỗ CLAUDE.md lệch với thực tế repo cũ (cần người dùng xác nhận)

1. **Mục 2 mô tả sai vai trò repo cũ.** `tkr_nextjs` không phải "trình chỉnh sửa video
   đơn giản" mà là nền tảng doanh nghiệp nhiều module; video editor phục vụ video đào
   tạo SOP, không phải kênh YouTube. Tôi đã chỉ khảo sát phần editor/video.
2. **Mục 3.2 liệt kê "Remotion, ffmpeg.wasm, canvas, hay render phía server"**: hệ cũ đã
   gỡ Remotion (2026-07-09) và gỡ cả render MP4 (2026-08-13). Hiện chỉ còn bake HLS bằng
   FFmpeg và chỉ ghép clip video, không có chữ/phụ đề. Không có đường render MP4 nào
   để tham khảo nguyên vẹn.
3. **Nguyên tắc 1 ("file gốc không bao giờ bị ghi đè")**: hệ cũ làm ngược lại — transcode
   ghi đè file gốc. Không chép hành vi này.
4. **Mục 6 chọn SQLAlchemy 2 async**: hệ cũ dùng SQLModel đồng bộ, nên code DB/worker
   cũ không chép thẳng được (đây không phải mâu thuẫn, chỉ là chi phí chép cao hơn).
5. **Mục 6 chọn pnpm**: FE cũ dùng npm (`package-lock.json`), Next.js 16.4.5 (không phải
   Next 14 như `ARCHITECTURE.md` ghi). `AGENTS.md` cũ cảnh báo Next 16 có thay đổi phá vỡ —
   cần kiểm tra phiên bản Next hiện hành khi dựng frontend mới.
6. **Mục 5 xếp "tạo proxy" vào `analysis` (giai đoạn 2)**, nhưng giai đoạn 1 cần preview
   video trên trình duyệt. File quay từ máy ảnh/OBS (HEVC, MKV, 4K, VFR) thường không phát
   mượt hoặc không phát được trong `<video>`. Cần quyết định: proxy có thuộc giai đoạn 1 không.
7. **Ví dụ `add_caption` ở nguyên tắc 2** trong khi tiêu chí xong giai đoạn 1 chỉ nói cắt/ghép.
   Cần xác nhận chữ/phụ đề có thuộc giai đoạn 1 không (đề xuất: không).
8. **Transcribe**: hệ cũ gửi sang `ai_server` từ xa (DGX) hoặc Gemini, không phải
   faster-whisper local như CLAUDE.md. Không có code transcribe local nào để chép (việc của giai đoạn 2).
