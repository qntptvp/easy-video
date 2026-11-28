# Chạy app trên macOS (Apple Silicon): để người dùng duyệt

> Trạng thái: **CHỜ DUYỆT** (2026-11-29). Chưa viết code. Chưa có máy Mac để thử: mọi con số tốc độ trên Mac phải đo lại khi có máy.
> Lý do: máy hiện tại chỉ có 6GB VRAM (RTX 1000 Ada). Mac Apple Silicon có **RAM hợp nhất**: CPU và GPU dùng chung một bộ nhớ lớn, nên chạy được model to hơn. Mục tiêu là **một bộ code chạy cả Windows lẫn macOS**, không tách nhánh.

## 1. Cái gì chạy được ngay, cái gì phải đổi

| Phần | Windows hiện tại | Trên macOS | Việc phải làm |
|---|---|---|---|
| Backend Python, FastAPI, uv, Postgres (Docker), Next.js | Chạy | Chạy như nhau (Docker Desktop cho Mac, hoặc Postgres.app) | Không |
| Đường dẫn file | `pathlib` khắp nơi (CLAUDE.md §8) | Chạy | Không |
| Render (FFmpeg) | NVENC, tự lùi về x264 | Bộ mã hoá phần cứng của Apple: **VideoToolbox** (`h264_videotoolbox`, `hevc_videotoolbox`) | Thêm VideoToolbox vào phần chọn encoder `auto` (thử lần lượt NVENC → VideoToolbox → x264) |
| Chép lời (faster-whisper / CTranslate2) | GPU CUDA | CTranslate2 **không có GPU trên Mac**, chỉ chạy CPU (chậm hơn nhiều với large-v3-turbo) | Thêm bộ chép lời thứ hai chạy GPU của Apple (mục 2) |
| VAD (Silero ONNX) | Chạy | Chạy | Không |
| Giọng đọc (OmniVoice, môi trường `tts/`) | `cuda:0`, torch cu128 | README của OmniVoice ghi hỗ trợ Apple Silicon (`device_map="mps"`) | Chọn thiết bị tự động (cuda → mps → cpu); `tts/pyproject.toml` dùng torch thường trên Mac, không dùng bản cu128 |
| Mã hoá token YouTube | Windows DPAPI | Không có DPAPI | Dùng **Keychain** của macOS (lệnh `security`, không thêm thư viện) |
| Bật, tắt app, shortcut (`start.ps1`, `stop.ps1`, `launch.vbs`, `install-shortcut.ps1`) | PowerShell, VBScript | Không chạy | Viết `scripts/start.sh` và `stop.sh` (zsh), thêm **app nhỏ để bấm từ Dock/Launchpad** (`.app` gọi script) hoặc dịch vụ `launchd` |
| Claude Code (trợ lý, chat) | `claude.cmd` → `claude.exe` | Lệnh `claude` thường | Code đã xử lý được (chỉ dò `.cmd` trên Windows); kiểm tra lại cách tắt cả cây tiến trình (`taskkill` → nhóm tiến trình) |
| Nạp DLL CUDA (`load_cuda_libs`) | Cần | Không cần | Bỏ qua khi không phải Windows (đã có điều kiện) |
| Theo dõi GPU (trang Hệ thống) | `nvidia-smi` | Không có | Hiện chip Apple và dung lượng RAM hợp nhất (`sysctl`, `system_profiler`) |

## 2. Chép lời trên Mac

Hai lựa chọn chạy GPU của Apple:

| | `mlx-whisper` (Apple MLX) | `whisper.cpp` (Metal) |
|---|---|---|
| Cách dùng | Gói Python, gọi thẳng; model `mlx-community/whisper-large-v3-turbo` | Chương trình C++ chạy riêng, gọi như FFmpeg |
| Mốc thời gian từng từ | Có (`word_timestamps=True`), giống faster-whisper | Có, nhưng định dạng khác, phải chuyển đổi |
| Thêm phụ thuộc | Có (`mlx`, chỉ cài trên Mac) | Một file chạy, không thêm gói Python |

Đề xuất: **`mlx-whisper`**, đặt sau cùng interface với faster-whisper hiện tại (`analysis/transcribe.py` đã có `Runtime`, chỉ thêm một runtime). Kết quả trả về giống hệt (`TranscriptAnalysis`), nên làm sạch từ đệm, từ điển, phụ đề, cắt theo chữ đều không phải sửa. `WHISPER_BACKEND=auto` chọn faster-whisper khi có CUDA, mlx-whisper khi chạy trên Mac.

Cần đo trên máy thật: tốc độ, độ chính xác tiếng Việt so với faster-whisper (dùng đúng 2 video Kinmedai và Trứng cá muối), và khả năng nhận `hotwords` của từ điển (mlx-whisper có thể chỉ hỗ trợ `initial_prompt`).

## 3. Mac giúp được gì, không giúp được gì

- **Giúp được:**
  - Chép lời và giọng đọc chạy cùng lúc mà không phải giải phóng model như bây giờ (6GB quá chật).
  - Dùng được model Whisper lớn hơn.
  - Lớp AI tạo sinh sau này (`docs/generative-proposal.md`) chạy được model ảnh hay video to hơn hẳn 6GB.
- **Không chắc:**
  - Tốc độ tính toán của GPU Apple thường chậm hơn card NVIDIA cùng tầm giá, nên "chạy được" chưa chắc đã "nhanh".
  - Nhiều model tạo video vẫn viết chủ yếu cho CUDA; hỗ trợ GPU Apple (MPS/MLX) tuỳ từng model.
  - **Trước khi mua nên chọn sẵn 1–2 model định dùng và kiểm tra chúng có chạy trên Apple Silicon không.**
- **Ước lượng bộ nhớ cần**, theo những gì đã đo trên máy này:
  - Whisper large-v3-turbo khoảng 1,6GB;
  - OmniVoice khoảng 4GB;
  - app, Postgres và trình duyệt vài GB;
  - model tạo video tuỳ loại, thường từ vài chục GB trở lên.

  RAM càng lớn càng dư cho lớp tạo sinh. Giá các cấu hình phải tra lúc mua, tài liệu này không ghi.

## 4. Chuyển dữ liệu từ máy Windows sang Mac

- `data/` chép thẳng được: originals, derived, renders, models. Riêng model Whisper bản CTranslate2 không dùng được trên Mac (mlx dùng định dạng khác), nên Mac sẽ tải model mlx riêng.
- **DB:** `pg_dump` trên Windows, `pg_restore` trên Mac. Sẽ viết sẵn script `scripts/export-db` / `import-db`.
- **Token YouTube** mã hoá DPAPI **không mở được trên Mac**: chép `client_secret.json` sang, rồi bấm Kết nối kênh lại. Claude Code cũng đăng nhập lại trên Mac (trang Hệ thống → Đăng nhập Claude Code).
- Giọng đọc (`data/tts/voices`) và từ điển chép thẳng được.

## 5. Thứ tự làm

Phần lớn làm được **ngay trên máy Windows** mà không hỏng gì, vì mỗi phần đều có đường lùi:

| Bước | Nội dung | Cần Mac? |
|---|---|---|
| M1 | Tách phần phụ thuộc hệ điều hành: lưu bí mật (DPAPI ↔ Keychain), tắt cây tiến trình, thông tin GPU cho trang Hệ thống. Thêm test chạy giả lập "không phải Windows" | Không |
| M2 | Script bật, tắt cho macOS (`start.sh`, `stop.sh`, app bấm từ Dock); `setup.sh` | Không (viết sẵn), thử cần Mac |
| M3 | Encoder VideoToolbox trong `auto`; TTS chọn thiết bị cuda → mps → cpu; `tts/pyproject.toml` theo hệ điều hành | Viết sẵn được, đo cần Mac |
| M4 | Runtime chép lời `mlx-whisper` (chỉ cài trên Mac) sau cùng interface | Cần Mac để đo chất lượng |
| M5 | Trên máy Mac: cài theo `docs/handoff.md` (thêm phần macOS), chép dữ liệu, chạy toàn bộ test, đo tốc độ chép lời, TTS, render; ghi kết quả vào `docs/decisions/` | Cần |

## 6. Cần bạn quyết

1. Duyệt hướng "một bộ code cho cả hai hệ điều hành"?
2. Làm sẵn M1–M3 ngay bây giờ trên Windows (không ảnh hưởng gì máy hiện tại), hay đợi có Mac?
3. Lớp AI tạo sinh có phải lý do chính để mua Mac không? Nếu có, tôi tìm trước 2–3 model tạo video hay ảnh chạy được trên Apple Silicon và ghi yêu cầu RAM của chúng, để bạn chọn cấu hình máy.

## Nguồn (tra 2026-11-29)

- mlx-whisper (Apple MLX, có `word_timestamps`): https://pypi.org/project/mlx-whisper/
- OmniVoice hỗ trợ Apple Silicon (`device_map="mps"`): https://github.com/k2-fsa/OmniVoice
