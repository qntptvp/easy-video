# easy-video

Hệ thống dựng video chạy trên máy cá nhân: dựng tay trên giao diện web, sau này giao cho agent dựng thô.
Timeline là JSON có phiên bản; mọi chỉnh sửa đi qua lớp `operations` dùng chung.

- Hướng dẫn cho Claude Code và nguyên tắc dự án: [`CLAUDE.md`](CLAUDE.md)
- Cài đặt / chuyển máy: [`docs/handoff.md`](docs/handoff.md)
- Schema timeline: [`docs/timeline-schema.md`](docs/timeline-schema.md)
- Quyết định kiến trúc: [`docs/decisions/`](docs/decisions/)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # lần đầu
powershell -ExecutionPolicy Bypass -File scripts\start.ps1   # mỗi lần dùng → http://localhost:3000
```
