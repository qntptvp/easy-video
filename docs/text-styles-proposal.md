# Đề xuất: kiểu chữ và mẫu chữ (schema timeline v5)

> Trạng thái: **ĐÃ DUYỆT VÀ LÀM XONG** (2026-11-27). Phông theo phương án A. Căn lề để sau (xem `docs/decisions/0010-text-styles.md`).
> Người dùng yêu cầu: "phần chữ cần nhiều template có tùy chọn fillback (nền chữ), màu chữ…".
> Việc này đổi schema timeline, nên theo CLAUDE.md §10 phải được duyệt trước khi làm.

## 1. Hiện trạng

- Một chữ (`Title`) gồm: mẫu (`title`, `lower_third`, `label`), nội dung, dòng mô tả, vị trí, góc, cỡ, độ đậm.
- **Kiểu chữ bị cố định theo mẫu:** chữ trắng, phông giống phụ đề, viền đen hoặc nền đen mờ. Người dùng không đổi màu, nền hay phông được.
- Render dùng ASS (libass), qua bộ lọc `ass` của FFmpeg. Preview dùng CSS để vẽ giống bản render.

## 2. Đề xuất schema v5

Thêm vào `Title` một trường không bắt buộc `style: TitleStyle | None`.

- `None`: giữ đúng hình như hiện nay. Timeline cũ không đổi gì.
- Migration v4 → v5 chỉ tăng số phiên bản.

| Trường | Kiểu | Mặc định | Ý nghĩa |
|---|---|---|---|
| `font` | tên phông | `Arial` | Chỉ phông có sẵn trên máy và đủ dấu tiếng Việt (mục 4) |
| `bold`, `italic` | bool | true, false | Đậm, nghiêng |
| `color` | `#RRGGBB` | `#FFFFFF` | Màu chữ |
| `outline` | 0–20 px | 4 | Độ dày viền chữ (tính theo khung cao 1080) |
| `outline_color` | `#RRGGBB` | `#000000` | Màu viền |
| `shadow` | 0–20 px | 0 | Khoảng lệch của bóng đổ |
| `shadow_color` | `#RRGGBB` | `#000000` | Màu bóng (vẽ mờ 50%) |
| `box` | bool | false | **Nền chữ** (hộp phía sau chữ) |
| `box_color` | `#RRGGBB` | `#000000` | Màu nền |
| `box_opacity` | 0–1 | 0.7 | Độ đậm của nền |
| `box_padding` | 0–60 px | 14 | Khoảng cách từ chữ tới mép nền |
| `align` | left / center / right | center | Căn lề khi có nhiều dòng |
| `fade_ms` | 0–1000 | 250 | Hiện dần và tắt dần (0 = hiện ngay) |

Ghi chú kỹ thuật:
- libass vẽ **nền hộp** bằng `BorderStyle=3`, khi đó không vẽ được viền chữ trong cùng lớp. Khi chọn cả nền và viền, render vẽ hai lớp: lớp nền phía dưới, lớp chữ có viền phía trên.
- Mỗi chữ có kiểu riêng sẽ có một dòng `Style:` riêng trong file ASS.

Thao tác:
- `add_title` nhận thêm `style`.
- `set_title` nhận `style` (thay toàn bộ kiểu) hoặc `style_reset: true` (về kiểu của mẫu).

Như mọi thao tác khác, mỗi thay đổi kiểu là một phiên bản, hoàn tác được, và agent gọi được giống giao diện.

## 3. Mẫu chữ (preset)

**Một mẫu = bố cục + kiểu ban đầu.** Thêm chữ từ mẫu nào thì chữ lấy kiểu của mẫu đó. Sau đó người dùng chỉnh tự do trong khung thuộc tính (nhóm "Kiểu chữ" mới).

Danh sách mẫu nằm ở **backend** (`GET /api/title-presets`), để giao diện và agent dùng chung một nguồn.

| Mẫu | Bố cục | Kiểu |
|---|---|---|
| Tiêu đề lớn | giữa, 100 px | trắng, đậm, viền đen 4 |
| Tiêu đề trên nền | giữa, 90 px | trắng trên nền xanh đặc |
| Highlight | giữa, 72 px | chữ đen trên nền vàng |
| Chữ vàng viền (kiểu Shorts) | trên, 84 px | vàng, viền đen 6, bóng |
| Lower-third | dưới trái, 54 px, có dòng mô tả | trắng trên nền đen 70% |
| Lower-third màu | dưới trái, 54 px, có dòng mô tả | trắng trên nền đỏ |
| Nhãn góc | trên trái, 38 px | trắng trên nền đen 70% |
| Trích dẫn | giữa, 60 px | nghiêng, phông có chân, bóng mờ |
| Chú thích nhỏ | dưới giữa, 40 px | trắng, viền mảnh |

Có thể thêm mẫu sau mà không đổi schema.

Sau này có thể thêm "Lưu kiểu này thành mẫu của tôi", lưu trong `data/` giống từ điển của kênh. Việc này để sau, nếu cần.

## 4. Phông chữ

- **Phương án A (đề xuất):** chỉ dùng phông Windows có sẵn và đủ dấu tiếng Việt: Arial, Segoe UI, Tahoma, Verdana, Times New Roman, Georgia, Bahnschrift, Cambria, Calibri. Không phải tải gì về. Preview trên trình duyệt và render dùng cùng phông của máy, nên giống nhau.
- **Phương án B:** tải thêm vài phông miễn phí (giấy phép OFL) có tiếng Việt, ví dụ Be Vietnam Pro, Montserrat, Roboto, để trong `data/fonts`. Render trỏ libass vào thư mục đó (`fontsdir`), preview nạp bằng `@font-face`. Đẹp hơn cho video, nhưng phải tải file về, và phải tự quản lý danh sách phông.

## 5. Giao diện

- Khung thuộc tính của chữ có thêm nhóm **"Kiểu chữ"**:
  - phông; đậm, nghiêng;
  - màu chữ;
  - viền (độ dày, màu);
  - bóng đổ;
  - **nền chữ** (bật/tắt, màu, độ đậm, khoảng đệm);
  - căn lề; hiệu ứng hiện dần;
  - nút "Về kiểu của mẫu".
- Chọn màu: ô màu của trình duyệt, cộng một hàng màu hay dùng (trắng, đen, vàng, đỏ, xanh…).
- Panel **Chữ** ở khung trái: các mẫu hiện thành ô xem trước nhỏ (đúng màu, đúng nền), bấm là thêm tại playhead. Sau này kéo thả vào khung hình cũng được.

## 6. Kiểm thử

- Test schema: giá trị sai (màu không phải hex, độ dày âm, phông không có trong danh sách).
- Test migration v4 → v5.
- Test sinh ASS: đúng màu và độ dày, có lớp nền khi bật nền.
- Test render pixel: chữ vàng trên nền xanh ra đúng màu ở vùng giữa khung.
- Test frontend cho phần chuyển đổi kiểu sang CSS.

## 7. Câu hỏi cần chốt

1. Đồng ý thêm `TitleStyle` vào schema (v5) như mục 2 không?
2. Phông: phương án A (phông có sẵn trên Windows) hay B (tải thêm phông OFL về `data/fonts`)?
3. Danh sách mẫu ở mục 3 được chưa, hay cần thêm hoặc bớt mẫu nào?
