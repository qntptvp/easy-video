# Đề xuất thiết kế giao diện trang dựng (sắp xếp lại trước khi thêm tính năng)

> Trạng thái: **ĐÃ DUYỆT** (2026-11-27). U1–U5 xong (2026-11-28). Đã làm trước 2 việc người dùng yêu cầu (commit `ae840b4`):
> - bấm vào preview không còn phát/dừng;
> - Delete xoá bất cứ thứ gì đang chọn.
>
> Yêu cầu của người dùng: bố trí giao diện cẩn thận ngay từ đầu, để mỗi lần thêm chức năng không làm rối thêm và vẫn dễ thao tác.

## 1. Hiện trạng: chỗ nào đang rối

Giao diện lớn dần theo từng giai đoạn, mỗi tính năng tự gắn nút vào chỗ còn trống:

| Khu vực | Đang có | Vấn đề |
|---|---|---|
| Thanh trên | Tên, hoàn tác/làm lại, nút thu panel, một dòng dài liệt kê phím tắt | Dòng phím tắt chiếm chỗ; không có nút Xuất video ở chỗ dễ thấy |
| Thư viện | Mỗi file có tới 5 nút (+Cuối, +Tại playhead, B-roll/Cảnh chèn, Lớp phủ, Nhạc nền) cộng trạng thái phân tích | Thẻ file cao, khó lướt; chưa kéo thả được từ thư viện vào timeline hay preview |
| Khung phải | 4 tab: "Clip & render", "Lời thoại", "Phụ đề", "Chữ" | Lẫn ba loại khác nhau: **thuộc tính** của thứ đang chọn (clip), **công cụ** (lời thoại, phụ đề), **xuất** (render, lịch sử) |
| Thuộc tính | Clip ở tab Clip; b-roll và lớp phủ ở thanh dưới timeline; chữ ở tab Chữ; phụ đề ở tab Phụ đề | Mỗi loại một chỗ, phải nhớ thứ nào chỉnh ở đâu |
| Thanh công cụ timeline | 10 nút cùng một hàng (tách, đánh dấu vào/ra, cắt vùng, xoá, Tạo Short, tự cắt khoảng lặng, bỏ tiếng đệm, zoom…) | Thao tác cơ bản, công cụ tự động và xuất Short trộn lẫn; màn hẹp thì tràn |
| Track phụ | Mỗi track một thanh ngang **trên** timeline (tên, tắt tiếng, âm lượng, ducking), cộng một thanh cho item đang chọn | Mất nhiều chiều cao; điều khiển track nằm xa làn của nó |

## 2. Bố cục đề xuất (theo kiểu trình dựng phổ biến)

```
┌─────────────────────────── Thanh trên ────────────────────────────────────────┐
│ ← Tên project   ↶ ↷        [Trình bày: ◧ ◨]   ? phím tắt      [Xuất video ▾]  │
├──────────────┬───────────────────────────────────────────┬────────────────────┤
│ Khung trái   │            Preview                        │ Khung phải         │
│ (tab):       │   ┌───────────────────────────┐           │ THUỘC TÍNH         │
│ • Thư viện   │   │ khung đầu ra, element kéo │           │ của thứ đang chọn  │
│ • Chữ        │   │ thả, xoay, đổi cỡ          │           │ (clip / b-roll /   │
│ • Lời thoại  │   └───────────────────────────┘           │ lớp phủ / chữ /    │
│ • Phụ đề     │  ▶ 00:12.300 / 04:56   [vừa khung] [lưới] │ phụ đề). Không     │
│              │                                           │ chọn gì: đầu ra    │
├──────────────┴───────────────────────────────────────────┴────────────────────┤
│ Thanh timeline: [✂ Tách][I][O][Cắt][Xoá] │ [Tự động ▾] │ [📱 Short] │ zoom     │
├──────────┬────────────────────────────────────────────────────────────────────┤
│ Đầu track│ thước thời gian                                                    │
│ Chữ   👁 │ ▭▭▭                                                                │
│ Lớp phủ👁│      ▭▭▭▭                                                          │
│ B-roll 🔇│   ▭▭▭▭▭                                                            │
│ Chính  🔊│ ████████████████████████████████                                   │
│ Phụ đề 👁│ ▭ ▭ ▭ ▭ ▭ ▭                                                         │
│ Nhạc  🔊 │ ════════════════════════════                                       │
└──────────┴────────────────────────────────────────────────────────────────────┘
```

### 2.1 Mỗi khu vực một vai trò

| Khu vực | Vai trò | Gồm |
|---|---|---|
| **Khung trái** | Thứ để **thêm** vào video | Tab Thư viện (file), Chữ (mẫu chữ), Sửa theo lời (đọc, tìm, chọn chữ để cắt), Phụ đề (tạo từ lời thoại, danh sách câu) |
| **Preview** | **Xem** và **đặt chỗ** trực tiếp | Khung đầu ra, element tự do, thanh phát nhỏ |
| **Khung phải** | **Thuộc tính** của đúng một thứ đang chọn | Nội dung đổi theo thứ được chọn; không chọn gì thì là thiết lập đầu ra (nền tảng, fps, cách lấp khung) |
| **Timeline** | **Thời gian**: cắt, sắp xếp, độ dài | Một thanh công cụ gọn, đầu track bên trái mỗi làn |
| **Thanh trên** | Việc của cả project | Hoàn tác, **Xuất video** (render, tải MP4/SRT, lịch sử phiên bản), trợ giúp phím tắt |

### 2.2 Khung thuộc tính: cùng một khuôn cho mọi loại

Thứ tự các nhóm luôn giống nhau. Nhóm nào không áp dụng cho loại đang chọn thì ẩn đi.

1. **Tiêu đề**: loại + tên (ví dụ "Lớp phủ · logo.png"), nút xoá.
2. **Thời gian**: bắt đầu, độ dài; vào/ra nguồn với video và nhạc.
3. **Biến đổi** (element trên hình): x, y, cỡ, góc, lật ngang/dọc, độ đậm; nút "đặt lại".
4. **Nội dung** (chữ): chữ, dòng phụ, mẫu kiểu, cỡ chữ.
5. **Âm thanh**: âm lượng, fade vào/ra; với track nhạc thêm ducking.
6. **Khung** (clip chính, khi lấp kiểu "cắt hai bên"): vị trí khung.

### 2.3 Quy tắc thao tác (áp dụng cho mọi tính năng mới)

| Quy tắc | Cách làm |
|---|---|
| Chọn | Mỗi lúc chỉ **một** thứ được chọn, trên timeline hoặc trên preview; chọn ở chỗ này thì chỗ kia sáng theo |
| Xoá | **Delete/Backspace** xoá thứ đang chọn; **Esc** bỏ chọn |
| Phát | **Space** hoặc nút ▶; bấm vào preview không bao giờ phát/dừng (đã làm) |
| Thêm | Kéo từ khung trái thả vào timeline hoặc preview. Nút "+" chỉ còn một cái cho mỗi thẻ (thêm tại playhead, kiểu hợp lý nhất cho loại file đó) |
| Thao tác phụ | Chuột phải: menu ngữ cảnh (tách, nhân đôi, chuyển thành lớp phủ hay cảnh chèn, xoá…) thay vì thêm nút |
| Công cụ tự động | Gom vào một menu **"Tự động ▾"** (tự cắt khoảng lặng, bỏ tiếng đệm, tạo phụ đề). Luôn xem trước rồi mới áp dụng |
| Thông báo | Một chỗ duy nhất (góc dưới); lỗi màu đỏ, thông tin màu xám; không chặn thao tác |
| Phím tắt | Danh sách trong nút "?", không viết thẳng lên thanh trên |

### 2.4 Quy ước hình thức (dùng chung, không mỗi chỗ một kiểu)

- **Khoảng cách:** theo thang 4 / 8 / 12 / 16 px.
- **Cỡ chữ:** 11 (phụ), 12 (thường), 13 (tiêu đề nhóm).
- **Nút:** cao 28 px. Nút chỉ có biểu tượng thì luôn có chú thích khi rê chuột. **Mỗi khu vực tối đa một nút chính (màu xanh).** Nút xoá màu đỏ.
- **Màu theo loại**, dùng giống nhau ở làn timeline, viền chọn trên preview và tiêu đề khung thuộc tính: clip chính, b-roll, lớp phủ, chữ, phụ đề, nhạc.
- **Thành phần dùng chung:** `IconButton`, `Field` (nhãn + ô số có đơn vị, kéo chuột để chỉnh số), `Section` (nhóm thuộc tính thu gọn được), `Menu`. Không viết lại kiểu riêng trong từng component.

## 3. Các bước (mỗi bước chạy được, có kiểm tra rồi mới sang bước sau)

| Bước | Nội dung | Cỡ |
|---|---|---|
| U1 ✅ | Bộ thành phần dùng chung (`IconButton`, `Field`, `Section`, `Menu`) và quy ước hình thức (CSS token); đầu track bên trái làn, bỏ các thanh track nằm trên timeline | Vừa |
| U2 ✅ | **Khung thuộc tính** theo ngữ cảnh (gom thuộc tính của clip, item, lớp phủ, chữ, phụ đề về một chỗ) | Vừa |
| U3 ✅ | Khung trái thành các tab (Thư viện, Chữ, Lời thoại, Phụ đề); thẻ file gọn lại; kéo thả từ thư viện vào timeline và preview | Vừa |
| U4 ✅ | Thanh trên: nút **Xuất video** (render, tải, lịch sử); menu **Tự động ▾**; nút **?** phím tắt; menu chuột phải | Vừa |
| U5 ✅ | Kiểm tra trên màn 1366×768 và 1920×1080; sửa chỗ tràn | Nhỏ |

Không đổi backend hay schema; chỉ sắp xếp lại frontend. Các test hiện có vẫn giữ nguyên; thêm test cho phần tính toán mới.

### Kết quả U1

- `components/ui/`:
  - `IconButton`: bắt buộc có nhãn.
  - `Field`: ô số có đơn vị. Ghi một lần khi Enter, rời ô, phím ↑↓ (giữ Shift ×10), hoặc kéo nhãn sang trái/phải. Gõ trong ô không kích hoạt phím tắt của trình dựng.
  - `Section`: nhóm thu gọn được.
  - `Menu` và `MenuItem`: Esc, bấm ra ngoài hoặc chọn mục thì đóng; focus trả về nút mở; menu tự lật lên khi bên dưới hết chỗ.
- Biến CSS: khoảng cách, cỡ chữ (chữ thường 12 px), nút cao 28 px, màu theo loại (`--kind-*`), viền `:focus-visible`, giảm chuyển động.
- Timeline:
  - Mỗi làn có phần đầu bên trái, đứng yên khi cuộn ngang.
  - Track phụ có nút tắt tiếng và menu "⋯" (âm lượng, hạ nhạc khi có lời nói, xoá track).
  - Làn phụ đề có nút in hay không in vào video.
  - Bỏ các thanh track nằm trên timeline.
  - Lớp phủ có màu riêng, khác cảnh chèn.
- Tắt biểu tượng dev của Next.js (`devIndicators: false`), vì nó che phần đầu track.
- Còn lại cho U2: thanh thuộc tính của item đang chọn vẫn nằm trên timeline và đẩy các làn xuống khi chọn. U2 chuyển nó sang khung phải.

### Kết quả U2

- Tab "Clip & render" đổi thành **"Thuộc tính"**. Chọn bất cứ thứ gì trên timeline hoặc khung hình thì tab này tự mở.
- `Inspector`: mọi loại dùng chung một khuôn.
  - Phần đầu có màu và biểu tượng theo loại, tên file, nút xoá (giống phím Delete) và nút bỏ chọn (giống phím Esc).
  - Các nhóm thu gọn được: Thời gian, Hình, Nội dung, Âm thanh, Khung.
- Thuộc tính theo từng loại:
  - **Clip:** vào/ra nguồn; cắt đầu/đuôi theo playhead; đổi thứ tự; âm lượng; vị trí khung (khi lấp kiểu cắt hai bên).
  - **Cảnh chèn / lớp phủ / âm thanh:** bắt đầu, độ dài; toàn khung hay lớp phủ; X, Y, cỡ, góc, độ đậm; lật ngang/dọc; nút bỏ xoay, lật và độ mờ; âm lượng, fade.
  - **Câu phụ đề:** chữ, bắt đầu, độ dài; tách tại playhead; gộp với câu sau. Kiểu chữ chung cho mọi câu vẫn ở tab Phụ đề.
  - **Chữ:** mẫu, chữ, dòng mô tả; bắt đầu, độ dài; X, Y, cỡ chữ, góc, độ đậm.
  - **Không chọn gì:** thiết lập đầu ra.
- Bỏ thanh thuộc tính nằm trên timeline (`TrackBar.tsx`). Chọn một thứ không còn đẩy các làn xuống.
- Danh sách ở tab Chữ chỉ còn để chọn; việc sửa làm ở khung thuộc tính.
- Thêm `TextField` (ô chữ, lưu một lần khi Enter hoặc rời ô; Shift+Enter xuống dòng).
- Sửa lỗi: trước đây bấm Esc trong ô số vẫn lưu giá trị vừa gõ; giờ Esc huỷ.
- Biểu tượng: dùng `lucide-react` 1.82.0 (ISC, không kéo theo thư viện khác) thay emoji ở đầu track, khung thuộc tính và nhóm thu gọn. Các nút ở thư viện và thanh công cụ timeline sẽ đổi ở U3 và U4.

### Dải biểu tượng bên trái và thanh trên (người dùng yêu cầu, 2026-11-27)

- **Cạnh trái** có một dải biểu tượng dọc gồm 4 mục: Thư viện, Sửa theo lời, Phụ đề, Chữ.
  - Bấm một biểu tượng thì panel của mục đó mở ở khung trái.
  - Bấm lại biểu tượng đang mở thì thu khung trái.
  - Mục đang mở được lưu trong localStorage (`layout.leftTab`).
- **Khung phải chỉ còn thuộc tính**, không còn tab nào.
- **Thanh trên:**
  - Nút **Xuất video** (màu chính) mở Render và Lịch sử phiên bản. Khi đang render, nút hiện "đang render…".
  - Nút **bàn phím** mở bảng phím tắt, thay cho dòng phím tắt dài trước đây.
  - Nút thu/mở khung thuộc tính.
  - Biểu tượng quay về, hoàn tác, làm lại dùng lucide.
### Kết quả phần còn lại của U3, U4

- **Thẻ file gọn:**
  - Một hàng gồm ảnh nhỏ, tên, loại, độ dài, cờ "lời" (đã chép lời) và trạng thái phân tích.
  - Một nút **+** làm việc hợp lý nhất cho từng loại: video thì thêm vào mạch chính tại playhead; ảnh thì làm lớp phủ; file chỉ có tiếng thì làm nhạc nền.
  - Menu **⋯** chứa mọi thao tác còn lại: thêm vào cuối, cảnh chèn, lớp phủ, nhạc nền, phân tích lại, ẩn hoặc hiện.
- **Kéo thả từ thư viện:**
  - Thả vào **mạch chính**: bám vào ranh giới clip gần nhất, nên không cắt đôi clip. Ảnh thả vào đây thành lớp phủ, file chỉ có tiếng thành nhạc nền.
  - Thả vào **làn b-roll hoặc làn nhạc**: đặt đúng vào làn đó tại chỗ thả. Nếu chỗ đó đã có đoạn khác thì hiện thông báo.
  - Thả vào **khung hình**: thành lớp phủ đặt ngay chỗ thả (file chỉ có tiếng thì thành nhạc nền).
  - Khi đang kéo, timeline hiện vạch xanh ở chỗ sẽ thả, khung hình hiện viền xanh.
- **Thanh công cụ timeline:** Tách, Vào (I), Ra (O), Cắt vùng, Xoá | Tạo Short, **Tự động ▾** (tự cắt khoảng lặng, bỏ tiếng đệm, tạo phụ đề từ lời thoại) | zoom. Tất cả có biểu tượng lucide.
- **Menu chuột phải** (`components/ui/ContextMenu.tsx`), trên timeline và trên khung hình; dùng phím mũi tên để chọn mục:
  - Clip: tách, cắt đầu/đuôi theo playhead, tạo Short từ clip, xoá.
  - Cảnh chèn / lớp phủ: chuyển giữa toàn khung và lớp phủ, dời về playhead, xoá.
  - Câu phụ đề: tách tại playhead, gộp với câu sau, xoá.
  - Chữ: nhân đôi, dời về playhead, xoá.

### Kết quả U5 (2026-11-28)

Đo bằng Chrome headless qua giao thức DevTools, ở đúng hai kích thước. Script đo nằm ngoài repo.

- **Không phần nào tràn:** trang không cuộn, thanh trên và thanh công cụ timeline nằm trên một hàng. Khung thuộc tính (kể cả nhóm Kiểu chữ) và panel Chữ (hai cột mẫu) vừa khít.
- **Đã sửa:** timeline trước đây cao cố định 260 px, nên làn Phụ đề và Chữ bị khuất ở cả hai màn.
  - Chiều cao mặc định giờ tính theo màn hình: `defaultTimelineHeight`, khoảng 323 px ở màn 768 và 420 px ở màn 1080.
  - Làn mạch chính thấp lại từ 90 xuống 72 px.
  - Kết quả: ở 1366×768 thấy đủ 6 làn, khung hình 628×353.
- Bố cục đã lưu mà vẫn đúng 260 px (mặc định cũ, chưa từng kéo) được nâng lên mặc định mới; chiều cao bạn đã tự kéo thì giữ nguyên. Bấm đúp thanh chia phía trên timeline là về mặc định theo màn hình.

## 4. Giữ cho gọn về sau (đã làm 2026-11-27)

- `.claude/skills/editor-ui/SKILL.md`: quy tắc ở mục 2.1–2.4, ở dạng Claude Code tự nạp khi sửa giao diện.
- `.claude/skills/frontend-design` (Apache 2.0) và `.claude/skills/web-design-guidelines` (MIT): chép nguyên từ `github.com/laguagu/claude-code-nextjs-skills`, có kèm file giấy phép. `command.md` có SHA-256 khớp với mã ghi trong skill.
  - Không cài cả plugin, vì plugin kèm một MCP server.
  - Không dùng các skill shadcn/Tailwind.
- Những chỗ dự án làm khác hai skill trên (ghi trong `editor-ui` mục 5):
  - Chữ trên giao diện viết hoa như câu thường, không viết hoa mọi chữ đầu từ (Title Case).
  - Trạng thái tab và kích thước panel không đưa lên URL.
  - Thao tác hoàn tác được thì không hỏi xác nhận.
  - Không theo hướng "thiết kế độc đáo cho trang giới thiệu" của `frontend-design`.
- Theo hướng dẫn Next.js cho AI agent (`nextjs.org/docs/app/guides/ai-agents`):
  - `frontend/AGENTS.md` do `next dev` sinh, yêu cầu đọc tài liệu đúng phiên bản trong `node_modules/next/dist/docs/`.
  - Thêm `frontend/CLAUDE.md` nhập file đó vào.
  - Không cài thêm các skill tối ưu của Vercel (`npx skills add`): chúng dành cho cache và prefetch, chưa cần.

## 5. Câu hỏi để chốt

1. Đồng ý bố cục ở mục 2 không? Nhất là: **khung trái để thêm, khung phải là thuộc tính, Xuất video lên thanh trên.**
2. Đồng ý thứ tự U1 → U5 không?
