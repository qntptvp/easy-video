# Chuyển dự án sang máy chạy chính

Viết ngày 2026-11-26, khi giai đoạn 1 vừa xong trên máy dev (Windows, PG12 cài sẵn, không có Docker).

## 1. Copy cái gì

**Cách sạch nhất — qua GitHub** (tự bỏ qua mọi file không nên mang theo):

```powershell
# trên máy dev (một lần)
cd D:\code\easy-video
git remote add origin https://github.com/qntptvp/easy-video.git
git push -u origin main
# trên máy mới
git clone https://github.com/qntptvp/easy-video.git D:\code\easy-video
```

**Nếu copy cả thư mục**, KHÔNG mang theo (hoặc xoá sau khi copy):

| Thư mục/file | Lý do |
|---|---|
| `backend\.venv` | Chứa đường dẫn tuyệt đối của máy cũ → hỏng. `setup.ps1` tự phát hiện và tạo lại |
| `frontend\node_modules`, `frontend\.next` | Tạo lại bằng `pnpm install` |
| `.env` | Trên máy dev nó trỏ tới Postgres tạm ở cổng **5433**. Máy mới phải tạo lại từ `.env.example` (cổng 5432, Docker) |
| `data\` | Chỉ là media thử nghiệm. Không cần mang (DB máy mới trống, nên file cũ cũng không dùng được) |

## 2. Cài trên máy mới

Cần có (cài một lần, mở terminal mới sau khi cài):

| Công cụ | Lệnh cài gợi ý | Ghi chú |
|---|---|---|
| Git | `winget install Git.Git` | |
| uv | `winget install astral-sh.uv` | tự cài Python 3.12 cho dự án |
| Node.js ≥ 20 | `winget install OpenJS.NodeJS.LTS` | |
| pnpm 10 | `npm install -g pnpm@10` | |
| FFmpeg ≥ 7 | `winget install Gyan.FFmpeg` | phải nằm trong PATH; bản "full" có `h264_nvenc` |
| Docker Desktop | `winget install Docker.DockerDesktop` | chỉ để chạy Postgres 17 |
| Driver NVIDIA mới | | để NVENC chạy; không có thì render tự lùi về x264. **FFmpeg 9.x cần driver ≥ 610** (NVENC API 13.1); driver cũ hơn thì `h264_nvenc` vẫn hiện trong `ffmpeg -encoders` nhưng mở encoder bị lỗi. Kiểm tra: `ffmpeg -f lavfi -i testsrc2 -t 1 -c:v h264_nvenc -f null -`. Máy chính (RTX 1000 Ada Laptop): đã cài driver RTX Enterprise 610.88 từ trang NVIDIA, NVENC và transcribe GPU chạy đúng |
| Claude Code (trợ lý, tuỳ chọn) | theo hướng dẫn cài của Anthropic | Đăng nhập một lần bằng tài khoản Claude của bạn: trang **Hệ thống** → **Đăng nhập Claude Code** (mở cửa sổ `claude auth login`, đăng nhập trên trình duyệt), hoặc tự chạy `claude auth login`. App không đọc hay lưu thông tin đăng nhập. Không có thì chỉ thiếu trợ lý |
| YouTube (tuỳ chọn) | `docs/youtube-setup.md` | Chép `data/youtube/client_secret.json` sang máy mới rồi bấm **Kết nối kênh** ở trang YouTube (token mã hoá DPAPI gắn với tài khoản Windows, không chép được) |
| Giọng đọc (TTS, tuỳ chọn) | `cd tts; uv sync` | PyTorch + OmniVoice trong môi trường riêng (~4,8GB); model ~3,1GB tự tải vào `data\models\tts` lần đọc đầu. Không cài thì chỉ thiếu nút "Đọc phụ đề" |
| CUDA cho transcribe | (tự động) | `uv sync` cài cuBLAS (`nvidia-cublas-cu12`), không cần CUDA Toolkit. Model Whisper tự tải vào `data\models` lần đầu (~1,6 GB) |

Rồi:

```powershell
cd D:\code\easy-video
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

`setup.ps1`: kiểm tra công cụ → tạo `.env` và `frontend\.env.local` nếu chưa có → `uv sync` → `pnpm install` → bật Postgres (Docker) → `alembic upgrade head`.
`start.ps1`: bật ẩn 4 dịch vụ (API :8000, worker cpu, worker gpu, frontend :3000), ghi log vào `data\logs\<tên>.log`, rồi mở trình duyệt. Trang ngoài có 3 tab: **Project**, **Hệ thống** (`/system`: trạng thái dịch vụ và log; editor chỉ hiện cảnh báo đỏ khi có dịch vụ không chạy), **Trợ lý** (`/agent`: cách mở trợ lý và nhật ký việc trợ lý đã làm); tắt bằng `scripts\stop.ps1`. Muốn mỗi dịch vụ một cửa sổ như trước: `start.ps1 -Windows`.

Shortcut trên Desktop: `powershell -ExecutionPolicy Bypass -File scripts\install-shortcut.ps1` (thêm `-NoDocker` nếu Postgres cài sẵn) tạo **easy-video** (bật ẩn ở chế độ production — đo 2026-11-28: giao diện ~90 MB RAM so với ~400 MB của `next dev`; chỉ build lại khi code frontend đổi, build mất ~10 giây — hoặc chỉ mở trình duyệt nếu đang chạy; lỗi hiện trong hộp thông báo; `-Dev` nếu muốn chế độ dev) và **Tat easy-video**. Chuyển repo sang chỗ khác thì chạy lại.

### Nếu không dùng Docker mà dùng Postgres cài sẵn

Tạo user/DB (Postgres ≥ 12), sửa `DATABASE_URL` trong `.env`, rồi chạy `setup.ps1 -NoDocker`:

```
psql -U postgres -c "CREATE ROLE easyvideo LOGIN PASSWORD 'easyvideo';" -c "CREATE DATABASE easyvideo OWNER easyvideo;" -c "CREATE DATABASE easyvideo_test OWNER easyvideo;"
```

## 3. Kiểm tra máy mới đã chạy đúng

```powershell
cd backend
uv run pytest            # 254 test (2026-11-28); dùng DB easyvideo_test (TEST_DATABASE_URL, bị xoá sạch mỗi lần chạy)
cd ..\frontend
pnpm test; pnpm lint; pnpm typecheck
```

Với Docker, `setup.ps1` đã tự tạo DB `easyvideo_test`.

Thử tay: tạo project → kéo một video vào Thư viện → đợi "sẵn sàng" → `+ Cuối` → `I`/`O`/`X` để cắt, `S` để tách, kéo thả clip để đổi thứ tự → `Ctrl+Z` → `Render MP4` → `Tải MP4`.
Ô render ghi `nvenc` hay `x264` cho biết GPU có được dùng không.

Video test: bucket video mẫu của Google (`gtv-videos-bucket`) đã đóng (403 AccessDenied từ 2026), nên dùng
`powershell -ExecutionPolicy Bypass -File scripts\make-test-media.ps1 [-Minutes 10]` để sinh 7 file vào `data\test-media\`:
video dài có khoảng lặng, 4K60 HEVC, video điện thoại xoay dọc, VFR MKV, 29.97 fps 4:3 PCM, không tiếng, chỉ có tiếng.
Đã thử cả 7 qua ingest + render trên máy dev: đều đúng.

## 4. Trạng thái khi bàn giao

- Giai đoạn 1 đã chạy được toàn bộ tiêu chí trong CLAUDE.md §9 trên máy dev (thử qua giao diện thật, render NVENC, kiểm tra nội dung bằng PSNR).
- Backend: 110 test (operation, render tích hợp, API, hàng đợi job, phân tích, tự cắt khoảng lặng). Frontend: 15 test vitest, lint/typecheck sạch. (Lúc bàn giao giai đoạn 1; sau giai đoạn 2b: 145 backend, 25 frontend; sau transcribe: 159 backend, 29 frontend; sau phụ đề: 189 backend, 32 frontend.)
- Vài test cần giọng đọc Windows (SAPI) nên tự bỏ qua trên Linux/CI; trên Windows chúng chạy.
- Khi chạy pytest có thể thấy dòng `Windows fatal exception: access violation` lúc nạp PyAV — vô hại, xem `docs/decisions/0005-local-analysis.md`.
- Postgres 17 và Windows sạch: đã kiểm chứng qua CI GitHub Actions (cả 3 job xanh, commit 515ac08). Máy dev dùng PG12 — schema tương thích cả hai.
- Render timeline dài (hàng trăm clip) chạy theo lô — xem `docs/decisions/0004-job-queue.md`.
- Giới hạn đã biết: preview có thể khựng nhẹ ở ranh giới clip (render thì chính xác).

## 5. Memory của Claude Code

Bộ nhớ của Claude Code nằm ngoài repo (`%USERPROFILE%\.claude\projects\<tên-thư-mục>\memory\`), không đi theo khi copy repo.
Mọi thứ cần thiết để làm tiếp đã nằm trong repo: `CLAUDE.md`, `docs/`. Nếu muốn mang memory theo, copy thư mục
`C:\Users\<user>\.claude\projects\D--code-easy-video\memory\` sang cùng vị trí ở máy mới (giữ nguyên đường dẫn repo `D:\code\easy-video` để tên thư mục khớp).
