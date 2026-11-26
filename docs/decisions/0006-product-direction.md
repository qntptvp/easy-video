# 0006 — Định hướng sản phẩm dài hạn

- Ngày: 2026-11-26
- Trạng thái: Đã duyệt (người dùng nêu định hướng; phần AI tạo sinh đã duyệt sau đó — `docs/generative-proposal.md`, local trước)

## Định hướng

1. **Trước mắt làm clip ngắn, về sau dựng được phim.** Mọi quyết định thiết kế phải chạy tốt cho clip ngắn hôm nay và không chặn đường dự án dài (nhiều cảnh, nhiều nguồn) sau này.
2. **Không bám vào một phần mềm cụ thể nào.** Không đặt mục tiêu "bằng X% Premiere/After Effects". Lấy ý tưởng tốt ở đâu cũng được (mạch chính + clip gắn kèm kiểu Final Cut; quy trình kịch bản → cảnh → shot của làm phim; mô hình tạo sinh kiểu Seedance), đo bằng câu hỏi "video của mình cần gì".
3. **Schema v2 theo mô hình Final Cut Pro** (đã duyệt): mạch chính nối tiếp; b-roll/hiệu ứng âm thanh neo vào clip; nhạc nền đặt tuyệt đối. Chi tiết: `docs/timeline-schema-v2-proposal.md`.
4. **Đồ hoạ chuyển động: template trước, keyframe tự do sau.** Các hiệu ứng hay dùng (tiêu đề, lower-third, zoom) làm thành template có tham số để người và agent điền; chỉ xây trình keyframe tự do khi danh sách nhu cầu thật sự dài.
5. **Bộ render là phần thay được.** Timeline JSON, operations, lịch sử phiên bản và agent không phụ thuộc cách render. Hiện tại: FFmpeg. Khi cần đồ hoạ nhiều lớp/keyframe, thêm một bộ dựng hình dùng chung cho preview và xuất file — là quyết định riêng, chưa làm.
6. **Hướng hiện đại: AI tạo sinh là một nguồn footage nữa**, đứng sau một interface, không gắn với nhà cung cấp nào. Đề xuất chi tiết: `docs/generative-proposal.md` (đã duyệt, local trước).

## Hệ quả với các nguyên tắc ở CLAUDE.md §4

Không nguyên tắc nào đổi. Clip do AI tạo ra vẫn là một asset bất biến trong `data/`; timeline vẫn là nguồn sự thật duy nhất; mọi chỉnh sửa vẫn qua operations; hệ thống vẫn dựng tay được khi không có mạng hay hết hạn mức.
