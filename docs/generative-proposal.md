# Đề xuất: lớp AI tạo sinh (kiểu Seedance), không gắn với nhà cung cấp nào

> Trạng thái: **ĐÃ DUYỆT** (2026-11-26) với điều chỉnh của người dùng: **chạy local trước** trên máy chính (RAM 32GB, GPU 6GB); nối API ngoài là lựa chọn về sau. Chưa có code. Định hướng chung: `docs/decisions/0006-product-direction.md`.

## 1. Tình hình (tra cứu 2026-11-26)

Nguồn tra được phần lớn là trang của bên bán lại API và blog xếp hạng, số liệu mâu thuẫn nhau — coi là **định hướng, chưa phải số đã kiểm chứng**. Trước khi làm thật phải đọc tài liệu chính thức của từng nhà cung cấp.

- **Mô hình thay đổi theo tháng.** Seedance (ByteDance) 2.0 → 2.1/2.5, Wan 3.0 (Alibaba), Veo 3.1 (Google), Kling 3.0/4.0, Runway Gen-4.5... Các bảng xếp hạng không thống nhất ai đứng đầu. ⇒ Không được thiết kế quanh một mô hình.
- **Điểm chung của thế hệ hiện tại** (đây mới là thứ nên thiết kế theo):
  - nhận **nhiều loại đầu vào tham chiếu** cùng lúc: chữ + ảnh + video + âm thanh (Seedance 2.0: tới 9 ảnh, 3 video, 3 audio mỗi lần);
  - sinh **hình kèm tiếng** trong một lần;
  - **nhiều shot** trong một lần sinh, mô tả theo từng shot;
  - mỗi lần chỉ được **vài giây đến vài chục giây** (15–60 s tuỳ nguồn);
  - gọi qua API, **bất đồng bộ** (gửi → chờ → tải về), tính tiền theo giây: khoảng **0,05–0,6 USD/giây** tuỳ mô hình.
- **Chạy local trên GPU 6GB:** làm được nhưng hạn chế — clip ngắn 480p, vài phút mỗi clip (FramePack, Wan 2.2 bản lượng tử hoá qua WanGP). Đủ cho b-roll nháp, không đủ cho chất lượng chính.
- **Các trình dựng "AI-native"** phần lớn đi cùng một mẫu: agent đặt trên một timeline thông thường mà người dùng vẫn nắm quyền; bước lập kế hoạch là **storyboard / danh sách shot**. Đây đúng là hướng kiến trúc của dự án này.

## 2. Ý tưởng cốt lõi

**Clip do AI tạo ra chỉ là một asset.** Một lần tạo sinh là một job: đầu vào (prompt + asset tham chiếu) → một file mới trong `data/originals` + bản ghi nguồn gốc. Timeline **không biết và không cần biết** clip được quay hay được sinh. Vì vậy:

- không phải đổi schema timeline;
- cắt, ghép, hoàn tác, render, tự cắt khoảng lặng dùng được ngay với clip sinh ra;
- kết quả sinh là **bất biến**: render không bao giờ sinh lại (mô hình không cho ra hai lần giống nhau).

## 3. Ba lớp

```
kịch bản / storyboard  ──►  shot (prompt, thời lượng, tham chiếu)  ──►  các "take" (asset)  ──►  timeline
        (lớp 3)                         (lớp 2)                              (lớp 1)
```

### Lớp 1 — `generation/`: interface nhà cung cấp

- Một interface `Generator` (giống cách LLM nằm sau `agent/`): khai báo **khả năng** (chữ→video, ảnh→video, tham chiếu→video, nối dài clip, có tiếng, thời lượng/độ phân giải tối đa, giá), và ba việc: gửi, hỏi trạng thái, tải kết quả.
- Mỗi nhà cung cấp là một adapter mỏng; thêm/bỏ mô hình không đụng tới phần còn lại. Có thể có adapter **local** (Wan/FramePack) bên cạnh adapter đám mây.
- Cùng interface dùng cho các việc "asset vào → asset ra" khác: nối dài clip, lấp chỗ cắt, upscale, lồng tiếng (TTS), nhạc.
- Job `generate_asset` chạy trong worker; hết hạn mức → `waiting_quota` (trạng thái đã có sẵn), không làm hỏng phần còn lại.
- Khoá API chỉ nằm trong `.env`.

### Lớp 2 — shot và take

- **Shot** = một yêu cầu tạo sinh có tên: prompt, thời lượng, tỉ lệ khung, danh sách asset tham chiếu, mô hình.
- Mỗi lần sinh cho ra một **take**; một shot có nhiều take, người dùng chọn take nào vào timeline (operation `insert_clip` thường).
- **Thư viện "nhân vật và phong cách"**: bộ ảnh/video/giọng tham chiếu đặt tên, dùng lại giữa các shot để giữ nhất quán — tận dụng đúng điểm mạnh nhiều-đầu-vào của các mô hình hiện tại.
- Mọi lần sinh ghi lại: nhà cung cấp, mô hình, prompt, seed, tham chiếu, chi phí (nguyên tắc 7).

### Lớp 3 — storyboard (đường tới dựng phim)

- Tài liệu kế hoạch tách khỏi timeline: **cảnh → shot**, mỗi shot ở một trạng thái (nháp → đã sinh → đã chọn → trên timeline) hoặc gắn với footage **quay thật**.
- Clip ngắn hôm nay: storyboard 3–10 shot. Phim sau này: nhiều cảnh, mỗi cảnh một chuỗi (cần "timeline lồng nhau" — chưa thiết kế, không chặn).
- Agent (giai đoạn 3) giúp ở lớp này: viết danh sách shot từ kịch bản, đề xuất prompt, xếp take lên timeline — vẫn chỉ qua operations.

## 4. Kiểm soát chi phí và quyền

- **Không lần sinh nào tự chạy.** Mỗi lần sinh (hoặc một lô) hiện ước tính chi phí và cần người dùng bấm duyệt; có hạn mức theo ngày/tháng trong cấu hình.
- Agent chỉ được **đề xuất** lần sinh; người dùng duyệt.
- Không gửi footage quay thật lên dịch vụ ngoài khi chưa được chọn rõ làm tham chiếu.

## 5. Thứ tự đề xuất

| Bước | Nội dung | Phụ thuộc |
|---|---|---|
| G1 | Lớp 1 + lớp 2 tối thiểu: **adapter local** (mô hình mã nguồn mở vừa 6GB VRAM, chạy trong hàng đợi `gpu`), form "tạo clip" (prompt + ảnh tham chiếu), take vào thư viện. Làm trên máy chính | Không phụ thuộc v2; sau giai đoạn 2 |
| G2 | Thư viện nhân vật/phong cách; nối dài clip; **adapter API ngoài (tuỳ chọn)**, kèm duyệt chi phí | G1 |
| G3 | Storyboard + agent lập shot | Giai đoạn 3 (agent) |
| G4 | Dự án dài: cảnh, timeline lồng nhau | v2, G3 |

## 6. Các quyết định (đã duyệt 2026-11-26)

Điều chỉnh khi duyệt: nhà cung cấp đầu tiên là **mô hình local**; quy tắc duyệt chi phí (mục 4) áp dụng cho adapter API ngoài khi có. Chọn mô hình local cụ thể khi bắt đầu G1 (thử trên máy chính, ghi vào `docs/decisions/`).

Nội dung đã duyệt:

1. Clip tạo sinh **là asset thường**; không đổi schema timeline cho việc này.
2. Nhà cung cấp nằm sau interface `generation/`; không chọn cứng mô hình nào.
3. Có lớp **shot / take** và thư viện **nhân vật – phong cách**.
4. **Mọi lần sinh phải được duyệt kèm ước tính chi phí**; có hạn mức.
5. Thứ tự G1–G4 và vị trí trong lộ trình (đề xuất: G1 sau khi xong giai đoạn 2 và track phụ).

Còn mở (quyết khi làm adapter API ngoài ở G2, không chặn G1):

- Nhà cung cấp API ngoài: gọi thẳng một hãng, hay qua một dịch vụ gom nhiều mô hình (đổi mô hình dễ hơn, nhưng thêm một bên trung gian)?
