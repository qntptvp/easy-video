# CLAUDE.md

Hướng dẫn cho Claude Code khi làm việc trong repo này. Trả lời và viết tài liệu bằng tiếng Việt; code, tên biến, commit message bằng tiếng Anh.

## 1. Dự án này là gì

Hệ thống dựng video có agent hỗ trợ, phục vụ một người dùng duy nhất (chủ kênh YouTube), chạy trên máy cá nhân.

- Người dùng dựng video bằng tay trên giao diện web, hoặc giao cho agent (Claude) dựng thô rồi sửa lại.
- Agent không bao giờ đụng trực tiếp vào file video. Agent chỉ chỉnh **timeline dạng JSON** thông qua đúng các thao tác mà giao diện dùng.
- Hệ thống phải dùng được hoàn toàn bằng tay khi không có LLM (hết hạn mức, mất mạng).

Đây là repo **xây mới** (monorepo gồm backend và frontend). Hai repo cũ chỉ để tham khảo.

## 2. Repo tham khảo (CHỈ ĐỌC)

| Repo | Đường dẫn | Vai trò |
|---|---|---|
| Frontend cũ | `D:\code\tkr_nextjs` | Trình chỉnh sửa video đơn giản bằng Next.js |
| Backend cũ | `D:\code\tkr_backend` | Backend của hệ thống cũ |

Quy tắc:

- Không sửa, không tạo, không xóa file nào trong hai repo này. Không chạy lệnh ghi (install, build, git commit) ở đó.
- Không import chéo sang repo cũ. Logic nào đáng dùng lại thì chép sang repo này, viết lại cho hợp kiến trúc mới, và ghi nguồn trong `docs/legacy-notes.md`.
- Không mặc định repo cũ là đúng. Nếu thiết kế cũ mâu thuẫn với các nguyên tắc ở mục 4, theo mục 4.

## 3. Việc đầu tiên phải làm

Trước khi viết code, khảo sát hai repo cũ và ghi kết quả vào `docs/legacy-notes.md`:

1. Định dạng project/timeline hiện tại (cấu trúc dữ liệu, lưu ở đâu).
2. Cách render (Remotion, ffmpeg.wasm, canvas, hay render phía server).
3. Các tính năng chỉnh sửa đang có (cắt, ghép, chữ, nhạc, transition...).
4. API và model dữ liệu của backend cũ.
5. Phần nào đáng chép lại, phần nào bỏ.

Sau đó đề xuất schema timeline (mục 5) và **dừng lại chờ người dùng duyệt** trước khi triển khai. Schema timeline là quyết định khó đổi nhất của dự án.

## 4. Nguyên tắc bất biến

1. **Timeline là nguồn sự thật duy nhất.** Mọi chỉnh sửa là thay đổi trên timeline JSON; file video gốc không bao giờ bị ghi đè.
2. **Một lớp thao tác dùng chung.** Mọi chỉnh sửa đi qua lớp `operations` (ví dụ `cut_range`, `add_caption`, `insert_clip`). Giao diện gọi qua REST, agent gọi qua tool, cả hai dùng cùng một hàm. Không có tính năng nào chỉ agent mới làm được.
3. **Thao tác nhỏ, có kiểm tra, hoàn tác được.** Mỗi operation được validate bằng Pydantic trước khi áp dụng và tạo một phiên bản timeline mới. Không bao giờ thay toàn bộ timeline bằng một JSON do LLM sinh ra.
4. **Việc nặng chạy trong worker.** Transcribe, phân tích, render, upload không chạy trong request của API.
5. **Phần không cần LLM thì không gọi LLM.** Transcribe, tìm khoảng lặng, tìm chuyển cảnh, render đều chạy local.
6. **LLM nằm sau một interface.** Code nghiệp vụ không gọi thẳng SDK của Claude; chỉ module `agent/` biết đến nó. Hết hạn mức thì job chuyển sang trạng thái chờ, không làm hỏng phần còn lại.
7. **Ghi log mọi hành động của agent:** tool nào, tham số gì, kết quả ra sao, phiên bản timeline trước và sau.

## 5. Kiến trúc

```
frontend (Next.js)  ──REST/SSE──►  api (FastAPI)  ──►  operations  ──►  Postgres
                                        │                  ▲
                                        ▼                  │
                                   bảng jobs  ◄──  worker (cpu) / worker (gpu)
                                                           ▲
                                                    agent (giai đoạn 3)
```

- **api:** REST cho project, asset, timeline, job; SSE để đẩy tiến độ job.
- **operations:** các hàm thuần nhận timeline + tham số, trả timeline mới. Không phụ thuộc FastAPI hay SDK nào.
- **worker:** lấy việc từ bảng `jobs` trong Postgres (`SELECT ... FOR UPDATE SKIP LOCKED`). Hai hàng đợi: `gpu` (chạy tuần tự, mỗi lần một job) và `cpu`.
- **analysis:** tạo proxy, tách audio, transcribe, tìm khoảng lặng, tìm chuyển cảnh, trích khung hình.
- **render:** dựng lệnh FFmpeg từ timeline, encode bằng NVENC nếu có, tự lùi về x264.
- **agent:** để trống đến giai đoạn 3, nhưng mọi thứ ở trên phải thiết kế sao cho agent gắn vào không cần sửa lõi.

Trạng thái job: `queued`, `running`, `succeeded`, `failed`, `waiting_quota`, `cancelled`. Job phải chạy lại được an toàn.

## 6. Công nghệ

| Phần | Lựa chọn |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic |
| Quản lý gói | uv |
| CSDL | Postgres (chạy bằng Docker Compose) |
| Hàng đợi | Bảng `jobs` trong Postgres, chưa dùng Redis |
| Media | FFmpeg, faster-whisper; Silero VAD dùng bản ONNX có sẵn trong faster-whisper (không torch); chuyển cảnh bằng bộ lọc `scene` của FFmpeg (không PySceneDetect/OpenCV) — xem `docs/decisions/0005-local-analysis.md` |
| Frontend | Next.js (App Router), TypeScript, pnpm |
| Kiểu dữ liệu dùng chung | Sinh type TypeScript từ OpenAPI của backend, không viết tay hai lần |
| Kiểm thử | pytest (backend), vitest (frontend) |
| Lint/format | ruff, mypy; eslint, prettier |

Trước khi thêm thư viện mới, kiểm tra phiên bản hiện hành và khả năng chạy trên Windows.

## 7. Cấu trúc thư mục

```
backend/
  app/
    api/           # router FastAPI
    operations/    # thao tác trên timeline (hàm thuần)
    schemas/       # Pydantic: timeline, operation, job
    models/        # SQLAlchemy
    jobs/          # hàng đợi và worker
    analysis/      # proxy, transcribe, silence, scene, frames
    render/        # timeline -> FFmpeg
    services/      # timeline_service: điểm vào DUY NHẤT để sửa timeline (REST và agent cùng gọi)
    media/         # chạy ffmpeg/ffprobe (tiến độ, huỷ)
    agent/         # mcp_server.py: tool của app cho Claude Code (decision 0011); chat.py: khung chat chạy claude -p (decision 0013)
    youtube/       # OAuth (PKCE, token DPAPI), client REST, job youtube_upload (decision 0014)
  tests/
  alembic/
frontend/
  lib/api-types.ts # SINH TỰ ĐỘNG bằng `pnpm gen:api`, không sửa tay
agent/            # CLAUDE.md + settings.json của agent, scripts/agent.ps1 chép sang thư mục làm việc ngoài repo
.claude/skills/    # editor-ui (quy tắc giao diện), frontend-design, web-design-guidelines (chép từ laguagu/claude-code-nextjs-skills)
scripts/           # setup.ps1, start.ps1, stop.ps1 (services.ps1: hàm dùng chung), launch.vbs + install-shortcut.ps1, agent.ps1
docs/
  legacy-notes.md
  timeline-schema.md
  decisions/       # mỗi quyết định kiến trúc một file ngắn
data/              # file media, KHÔNG commit
docker-compose.yml
```

## 8. Môi trường máy

- Windows 11, CPU Intel Core Ultra 7 165H (laptop), RAM 32GB, GPU NVIDIA RTX 1000 Ada Laptop 6GB VRAM
  (giới hạn 31W, compute 8.9: có fp16/int8), SSD 1TB. Driver NVIDIA phải ≥ 610 để NVENC của FFmpeg 9.x chạy (đã cài RTX Enterprise 610.88 ngày 2026-11-26).
- API và worker chạy trực tiếp trên máy (để dùng GPU); chỉ Postgres chạy trong Docker.
- Chỉ một job GPU chạy tại một thời điểm. Chọn model Whisper vừa với 6GB VRAM và cho phép cấu hình.
- Dùng `pathlib` cho mọi đường dẫn; không viết cứng dấu `\` hay `/`.
- File media nằm trong `data/` (cấu hình qua biến môi trường). File trung gian phải dọn được bằng một lệnh.
- Cấu hình qua `.env`; có `.env.example`. Không commit `.env`, token, hay file media.

## 9. Lộ trình

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 1. Nền tảng | Schema timeline, operations, API, hệ thống job, render, giao diện dựng tay tối thiểu | Xong (2026-11-26, chờ kiểm chứng trên máy chính) |
| 2. Phân tích local | Transcribe, khoảng lặng, chuyển cảnh, nút tự cắt khoảng lặng theo quy tắc | Xong (2026-11-26): khoảng lặng, chuyển cảnh, tự cắt; transcribe trên GPU (`docs/decisions/0007-transcription.md`). Tiếp theo: xem `docs/next-phases-plan.md` (chờ duyệt) |
| 2b. Track phụ | Schema timeline v2 kiểu Final Cut: nhạc nền (bước 1), b-roll neo vào clip (bước 2) — `docs/timeline-schema-v2-proposal.md` | Xong (2026-11-26): nhạc nền, b-roll neo vào clip |
| 2c. Lời thoại & phụ đề | Chép lời sạch hơn, cắt theo chữ, bỏ tiếng đệm, phụ đề (schema v3) in vào video, xuất SRT — `docs/captions-proposal.md`, `docs/decisions/0008-captions.md` | Xong (2026-11-26), người dùng xác nhận 2026-11-27 |
| 2d. Chất lượng lời thoại | Làm sạch từ khi chép lời, từ điển của kênh — `docs/next-phases-plan.md` mục 1 | Xong 2026-11-27 (`docs/decisions/0009-glossary.md`); 2026-11-28: phụ đề tô sáng từng từ (schema v6); chép kỹ tiếng đệm thử không có ích, bỏ |
| 2e. Chỉnh sửa nâng cao | Panel đổi kích thước, preset nền tảng + video Short, lớp phủ ảnh/video/chữ (schema v4), trim item — `docs/editing-v4-proposal.md` | Xong 2026-11-27 (E1–E4) |
| 2f. Giao diện & kiểu chữ | Bố cục U1–U4 (`docs/ui-design-proposal.md`, skill `editor-ui`); kiểu chữ + 9 mẫu (schema v5, `docs/decisions/0010-text-styles.md`) | Xong 2026-11-27 |
| 3. Agent | A1–A4 bằng Claude Code của người dùng qua MCP server (`docs/agent-scope-proposal.md` mục 7, `docs/decisions/0011-agent-via-claude-code.md`) | Xong 2026-11-28 (bước 1–4; người dùng thử trên Kinmedai) |
| 4. YouTube | Upload, hẹn lịch, bình luận, có bước duyệt — `docs/youtube-proposal.md`, `docs/decisions/0014-youtube.md`, cài đặt `docs/youtube-setup.md` | **Đang làm** (2026-11-29): Y1–Y4 xong (kết nối, đăng có duyệt, trợ lý soạn nháp, bình luận tự trả lời theo `docs/youtube-comment-rules.md`); 2026-11-29: hồ sơ kênh P1–P5 (`docs/decisions/0015-channel-profiles.md`: mỗi hồ sơ một kênh, trợ lý theo hồ sơ, wizard `/setup`); kế hoạch nội dung G1–G3 mức B (`docs/decisions/0016-content-planner.md`: số liệu kênh, trợ lý đề xuất Short và video tiếp theo, app tự dựng bản nháp, chủ kênh bấm Đăng); chờ dùng thật; xoá bản render (từng bản hoặc dọn bản đã đăng, `docs/decisions/0017-render-cleanup.md`); 2026-12-01: giao diện sáng/tối, thiết kế lại các trang ngoài trình dựng (`docs/outer-pages-ui-proposal.md`); hiệu ứng, ảnh thu nhỏ, âm thanh miễn phí E5a–E5f (`docs/editor-next-proposal.md`); 2026-12-05: trợ lý tự nhập video từ ổ D:, tự cập nhật số liệu, tự dựng tới bản nháp (`docs/decisions/0018-agent-local-files.md`) |

Lời đọc cho video không tiếng (AI xem hình → phụ đề → TTS OmniVoice): `docs/narration-proposal.md`, `docs/decisions/0012-narration-tts.md` (N1, N2a, N2b xong 2026-11-28; N3 chờ quyết).

Đề xuất chờ duyệt (2026-11-29): chạy trên macOS — `docs/macos-proposal.md`. Chiến lược kênh (trợ lý đọc khi lên kế hoạch): `docs/channel-growth.md`.

Định hướng dài hạn: `docs/decisions/0006-product-direction.md`. Lớp AI tạo sinh: `docs/generative-proposal.md` (đã duyệt: local trước, API ngoài tuỳ chọn; làm sau giai đoạn 2b, trên máy chính).

Chỉ làm giai đoạn đang ghi "Đang làm". Không dựng sẵn code cho giai đoạn sau, trừ việc giữ đúng các nguyên tắc ở mục 4.

Giai đoạn 1 xong khi: tạo project, nhập video, cắt và ghép vài đoạn trên giao diện, hoàn tác được, render ra file MP4 đúng với timeline, và có test cho từng operation.

## 10. Cách làm việc

- Chia việc thành bước nhỏ; mỗi bước chạy được và có test rồi mới sang bước sau.
- Mỗi operation phải có test đơn vị, gồm cả trường hợp tham số sai.
- Render phải có test tích hợp với một video mẫu ngắn sinh bằng FFmpeg (không commit video thật).
- Thay đổi schema timeline phải kèm migration cho timeline cũ và cập nhật `docs/timeline-schema.md`.
- Quyết định kiến trúc đáng kể thì ghi vào `docs/decisions/`.
- Sửa giao diện frontend: theo skill `editor-ui` (`.claude/skills/editor-ui/SKILL.md`); soát bằng skill `web-design-guidelines`. Viết code Next.js: đọc tài liệu đúng phiên bản trong `frontend/node_modules/next/dist/docs/` (xem `frontend/AGENTS.md`).
- Hỏi người dùng trước khi: đổi schema timeline, thêm dịch vụ hạ tầng mới (Redis, object storage...), thêm phụ thuộc nặng, hoặc xóa dữ liệu trong `data/`.
- Commit nhỏ, message theo Conventional Commits. Không push hay tạo PR khi chưa được yêu cầu.

## 11. Lệnh thường dùng

Cập nhật mục này ngay khi các lệnh thật sự chạy được; không để lệnh chưa tồn tại.

Đã kiểm chứng ngày 2026-11-26. Chuyển sang máy mới: xem `docs/handoff.md`.

```
# cài đặt lần đầu (Windows, chạy lại được):
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1            # Postgres bằng Docker
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -NoDocker  # Postgres cài sẵn trên máy
# chạy tất cả (API + 2 worker + frontend), chạy ẩn, log ở data\logs\<tên>.log; trạng thái và log: trang Hệ thống (http://localhost:3000/system):
powershell -ExecutionPolicy Bypass -File scripts\start.ps1   [-Prod: giao diện production, ~90 MB RAM thay vì ~400 MB, chỉ build lại khi code frontend đổi] [-Windows: mỗi dịch vụ một cửa sổ]
powershell -ExecutionPolicy Bypass -File scripts\stop.ps1    # tắt các dịch vụ start.ps1 đã bật ẩn
powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1   [-NoDocker] [-Dev] [-Remove]   # shortcut "easy-video" / "Tat easy-video" trên Desktop (chạy ẩn qua scripts\launch.vbs)

# chạy Postgres:            docker compose up -d --wait postgres
# migration DB:             cd backend; uv run alembic upgrade head
# chạy API:                 cd backend; uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
# chạy worker cpu / gpu:    cd backend; uv run python -m app.jobs.worker --queue cpu   (gpu: --queue gpu)
# chạy frontend:            cd frontend; pnpm dev        (http://localhost:3000)
# test backend:             cd backend; uv run pytest    (test DB: TEST_DATABASE_URL trong .env, DB sẽ bị xoá sạch)
# test frontend:            cd frontend; pnpm test
# lint + type check:        cd backend; uv run ruff check app tests; uv run ruff format --check app tests; uv run mypy app
#                           cd frontend; pnpm lint; pnpm typecheck; pnpm format:check
# sinh lại type TS từ API:  cd frontend; pnpm gen:api    (sau mỗi lần đổi schema/API backend)
# mở trợ lý (Claude Code, chỉ có tool của app; cần API đang chạy):
#                           powershell -ExecutionPolicy Bypass -File scripts\agent.ps1   [-Prompt "..."]
# môi trường TTS (PyTorch + OmniVoice, ~5GB, tuỳ chọn): cd tts; uv sync
#                           thử giọng: uv run python try_voice.py <mẫu.wav> "<chữ của mẫu>" <thư mục ra>
# dọn file trung gian:      cd backend; uv run python -m app.cli clean [--renders] [--models]   (--models: xoá model Whisper và TTS đã tải)
# phân tích + chép lời bù:  cd backend; uv run python -m app.cli analyze-missing
```

## 12. Không làm

- Không sửa hai repo cũ ở mục 2.
- Không thêm xác thực nhiều người dùng, phân quyền, hay multi-tenant.
- Không gọi LLM trong giai đoạn 1 và 2.
- Không đưa API key hay thông tin đăng nhập Claude vào code hoặc repo.
- Không tự động đăng hay xóa gì trên YouTube khi chưa có bước duyệt của người dùng. Riêng **trả lời bình luận**: trợ lý chỉ được tự trả lời theo `docs/youtube-comment-rules.md`, khi công tắc "Tự trả lời" đang bật, trong giới hạn app áp dụng (người dùng duyệt 2026-11-29); mọi trường hợp khác vẫn soạn nháp để người dùng duyệt.
