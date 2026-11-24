# Quy Tắc Sản Xuất Video Đọc Post Threads (HyperFrames 100% Local)

Tài liệu này quy định các nguyên tắc và API chuẩn bắt buộc cho mọi video đọc bài Threads + comment + meme trong workspace này.

---

## 0. Bộ Local API Chuẩn (`http://127.0.0.1:8081`)

Không cần mở trình duyệt cào tay hay gọi TTS trả phí — dùng trực tiếp 3 endpoint local sau:

### 0.1. Cào bài Threads (Post, Comment, Reply, Avatar & Media gốc)
```bash
curl -s -X POST http://127.0.0.1:8081/api/v1/threads/scrape \
  -H "Content-Type: application/json" \
  -d '{
    "url": "POST_LINK",
    "comment_mode": "top_likes_with_author",
    "max_comments": 20,
    "min_likes": 2,
    "scroll_rounds": 8
  }'
```
- Trả về `storage_dir`, `thread_json_path` và cây `thread` (`root`, `author_comments`, `top_comments`, `children`).
- Mọi avatar (`avatar_local`) và ảnh/video đính kèm (`media[].local_path`) được lưu sẵn ở độ phân giải gốc trong thư mục `storage_dir` (gốc `/Users/tranhung/programing/mmo/social_media_poster/`).

### 0.2. Lấy danh sách toàn bộ giọng đọc có sẵn
```bash
curl -s -X GET http://127.0.0.1:8081/api/v1/tts/voices
```
- Trả về danh sách đầy đủ `voices[]` (`voice_id`, `provider`, `display_name`, `description`) gồm CapCut, Edge, VieNeu.

### 0.3. Tạo file giọng đọc theo từng câu / vế
```bash
curl -s -X POST http://127.0.0.1:8081/api/v1/tts/synthesize \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Nội dung câu cần đọc.",
    "voice_id": "capcut:BV421_vivn_streaming",
    "speed": 1.15
  }'
```
- Trả về JSON gồm `storage_dir` (đường dẫn tuyệt đối tới file `.wav` đã tạo) và **`duration_sec`** chính xác — dùng trực tiếp `duration_sec` này để xếp timeline khớp từng mili-giây mà không cần `ffprobe` hay convert PCM.

---

## 1. Giao diện Threads chuẩn thực tế & tối giản (Post, Comment, Reply)
- **Nền thẻ:** Dark mode chuẩn Threads (`#181818`, viền `1px solid #2c2c2e`, bo góc `20px–22px`).
- **Những thành phần PHẢI BỎ để giao diện sạch sẽ:**
  - **Không** hiển thị thanh `← Thread / views` ở trên đầu post.
  - **Không** hiển thị dòng `↓↑ Top ⌄` và `View activity ›` ở cuối post.
  - **Không** hiển thị ngày tháng (`06/06/26`, `09/07/26`...) cạnh tên user ở mọi post, comment, reply.
  - **Không** hiển thị chữ `Translate` ở cuối nội dung.
- **Post chính:**
  - Avatar thật của tác giả kèm badge dấu `+` (tròn trắng, dấu cộng đen) ở góc dưới phải.
  - Nội dung chữ trắng chuẩn (`#f3f5f7`), **không tô màu highlight nhân tạo**.
  - Thanh tương tác gồm đủ **5 icon SVG nét mảnh chuẩn Threads**: Tim, Bình luận, Repost, Chia sẻ, **Bookmark** (không dùng emoji, không kẻ đường ngang ngăn cách phía trên).
- **Comment:**
  - Bố cục 2 cột chuẩn Threads (cột trái avatar, cột phải header + nội dung + media đính kèm nếu có + thanh 5 icon).
  - Dùng avatar thật từ `avatar_local` của API scrape (nếu thiếu mới dùng avatar silhouette mặc định chuẩn Threads).
  - Nhãn tác giả dùng pill màu xanh dương mờ chuẩn Threads (`Author`, nền `rgba(56,151,240,0.16)`, chữ `#3897f0`) — **không tạo nhãn giả** kiểu "Top Comment #1", "Chủ thớt".
  - Comment được tác giả thả tim có huy hiệu **tim đỏ chồng lên avatar nhỏ của tác giả** ở góc trên bên phải cạnh nút `•••`.
- **Reply lồng nhau:**
  - Nằm chung trong cùng một khối thread, kết nối bằng **đường cong chữ L** (`2.5px solid #363636`, `border-bottom-left-radius: 16px`) kéo từ giữa avatar comment cha nối thẳng vào avatar của reply con thụt lề bên dưới.
  - Reply con cũng hỗ trợ nhúng media đính kèm trực tiếp bên trong (cả `full_image` lẫn `chat_reveal`).

---

## 2. Phân Vai Giọng Đọc & Tách Audio Theo Từng Câu / Vế

### 2.1. Quy tắc phân giọng đọc nhất quán (Voice Casting)
- **DANH SÁCH GIỌNG CHO PHÉP (Chỉ giới hạn sử dụng đúng 9 giọng được chọn dưới đây, TUYỆT ĐỐI KHÔNG dùng các giọng khác ngoài danh sách):**
  1. `capcut:BV421_vivn_streaming` — **Nhỏ Ngọt Ngào** (Nữ trẻ trung, ngọt ngào, nhẹ nhàng)
  2. `capcut:vi_female_huong` — **Giọng Nữ Phổ Thông** (Nữ tự nhiên, rõ ràng, phổ thông)
  3. `capcut:BV074_streaming_dsp` — **Giọng Bé** (Giọng em bé, ngây ngô, dễ thương)
  4. `capcut:BV074_streaming` — **Cô Gái Hoạt Ngôn** (Nữ lanh lợi, hoạt bát, biểu cảm)
  5. `capcut:BV075_streaming_vibrato_dsp` — **Việt Méo** (Giọng rung méo hài hước, rất hợp nhân vật nhây/bựa hoặc `voice_override` ở câu twist)
  6. `capcut:BV562_streaming` — **Mai** (Nữ trầm ấm, tự nhiên, kể chuyện)
  7. `capcut:BV075_streaming` — **Thanh Niên Tự Tin** (Nam trẻ trung, tự tin, năng động)
  8. `capcut:BV560_streaming` — **Alex Đại Đế** (Nam chững chạc, trầm khỏe, dứt khoát)
  9. `edge:vi-VN-NamMinhNeural` — **Nam Minh — Nam Miền Bắc** (Nam miền Bắc chuẩn, tự nhiên, tin cậy)
  *(Tuyệt đối không sử dụng các giọng chưa chọn như Hoài My, Nam bản tin, Ban Mai, hay các giọng VieNeu clone khác).*
- **1 user = 1 giọng xuyên suốt video:**
  - Mỗi user (`@handle`) khi xuất hiện lần đầu được **chọn ngẫu nhiên 1 giọng** từ danh sách 9 giọng trên.
  - Giọng đã chọn được **gán cố định cho user đó xuyên suốt toàn bộ video**, từ **post → comment → reply** (xuất hiện lại bao nhiêu lần vẫn giữ đúng giọng ban đầu).
- **Áp dụng tương tự cho nhân vật trong ảnh hội thoại / tin nhắn:**
  - Xác định số lượng người tham gia trong ảnh hội thoại (dựa vào bên trái/phải, avatar, tên người gửi):
    - **2 người nhắn tin:** Chọn ngẫu nhiên **2 giọng đọc khác nhau** từ 9 giọng trên (nếu một trong hai người chính là tác giả post thì giữ đúng giọng của tác giả, người còn lại random 1 giọng khác cố định suốt các ảnh chat).
    - **3 người trở lên (group chat):** Mỗi người được chọn ngẫu nhiên **1 giọng đọc riêng** trong 9 giọng trên và giữ cố định xuyên suốt đoạn chat.

### 2.2. Tách audio theo từng câu / vế để đồng bộ tuyệt đối
- **Không gộp nhiều câu dài vào 1 file audio** rồi chia ước lượng thời gian hiện chữ.
- Với mọi đoạn text có từ 2 câu/vế trở lên (hoặc từng bóng chat trong ảnh hội thoại):
  1. Tách thành **từng file audio riêng cho từng câu/vế** qua `POST /api/v1/tts/synthesize` (`speed: 1.15`).
  2. Lấy trực tiếp `duration_sec` từ response API để tính mốc thời gian chính xác.
  3. Thời điểm hiện mỗi câu text / mỗi block chat trong HTML/GSAP (`tl.fromTo`) phải đặt **trùng khớp chính xác** với `data-start` của file audio đọc câu đó.
  4. Đặt **meme video + SFX** trúng phóc vào đúng câu punchline.

---

## 3. Hiển Thị Ảnh / Video Đính Kèm Bên Trong Post, Comment, Reply
- **Vị trí bắt buộc:** Mọi ảnh/video của bài Threads gốc phải hiển thị **trực tiếp bên trong phần media của thẻ post, comment hoặc reply**, **không tách thành scene riêng** và **không tự vẽ lại giao diện chat giả**.
- **Kích thước hiển thị (Auto-Width, Max 9:16 Height):**
  - Ảnh trong nội dung Threads mặc định **mở rộng `width` tự động** theo toàn bộ chiều rộng khả dụng của cột nội dung (`post`: `812px`, `comment`: `742px`, `thread parent`: `748px`, `thread child`: `704px`) để chữ/chi tiết luôn to rõ, **không bóp bé bằng `media_box` cố định** và **không dùng `object-fit: cover` làm cắt chữ hai bên**.
  - Chiều cao (`height`) tự tính theo tỉ lệ ảnh gốc, nhưng **chặn trần tối đa không vượt quá tỉ lệ 9:16 so với chiều rộng** (`height <= width * 16 / 9`).
- Phân làm **2 loại xử lý rõ ràng**:
  1. **Ảnh dạng hội thoại / tin nhắn trò chuyện (nhiều dòng chữ cần đọc theo nhịp):**
     - Dùng **ảnh gốc thật** từ API scrape (crop gọn thanh status/điều hướng điện thoại nếu cần).
     - Dùng kỹ thuật **hé lộ dần dần từng block/dòng tin nhắn** từ trên xuống (`clip-path: inset(0% 0% X% 0%)`) khớp chính xác với từng file audio đọc từng tin nhắn.
     - **Zoom chuẩn xác theo `bbox` (Bounding Box):** Thay vì đoán `zoom_origin` rồi `scale` vào giữa ảnh gây cắt mất chữ, Agent **bắt buộc phân tích hình ảnh (vẽ lưới 10% ngang+dọc nếu cần) và xác định chính xác `bbox: [x, y, w, h]` (tính theo % từ 0–100)** của đúng dòng/vùng cần đọc. `build_episode.py` sẽ tự tính toán cả `scale` lẫn `translate(x, y)` để đưa trọn vẹn vùng `bbox` vào chính giữa khung hiển thị (có padding an toàn và edge clamping), tuyệt đối không cắt mất chữ. Hỗ trợ zoom chuyển tiếp giữa nhiều `bbox` khác nhau và `"zoom": "reset"` để trả về 1x.
     - **Chống nháy ảnh & chống nhảy slide (bắt buộc):**
       - Mọi ảnh cần hé lộ dần PHẢI đặt `clip-path: inset(0% 0% 100% 0%)` ngay trong **CSS mặc định** VÀ `tl.set(..., { clipPath: "inset(0% 0% 100% 0%)" }, 0)` ở `t = 0`.
       - Khi chuỗi nhiều `tl.fromTo` liên tiếp trên cùng 1 phần tử (carousel trượt nhiều slide `x: 0 → -W → -2W`, hoặc nhiều bước `clipPath` nối tiếp), **bắt buộc** đặt `tl.set` trạng thái đầu ở `t = 0` và thêm **`immediateRender: false`** cho mọi `tl.fromTo` nối tiếp để GSAP không tự ghi đè trạng thái ở `t = 0`.
     - Khi post/comment có **nhiều ảnh/video đính kèm**: sau khi hiển thị & đọc xong ảnh 1, chạy **animation vuốt ngang sang trái (carousel swipe left)** để chuyển mượt sang ảnh 2, ảnh 3...
  2. **Ảnh meme cảm xúc / ảnh minh họa ít thông tin (bổ sung hài hước):**
     - Hiển thị **đầy đủ nguyên ảnh ngay lập tức** trong post/comment/reply, **không cần** cắt dòng hay hiệu ứng hé lộ dần.

---

## 4. Bố Cục Cân Đối (Thẻ Threads + Meme) & Thiết Kế Âm Thanh (Zero Dead Air)

### 4.1. Kích thước Meme lớn & Quy tắc đè theo trạng thái giọng đọc (VO)
- **Tránh sát mép trên (`0%–10%`) và sát mép dưới (`90%–100%` dính UI TikTok/Shorts).**
- **Giới hạn kích thước tối đa của ảnh/video Meme:**
  - Cho phép ảnh/video meme **phóng to mạnh tay** (mặc định auto-size lớn nổi bật, không để nhỏ lọt thỏm), nhưng **không vượt quá 90% chiều rộng màn hình ($\le 972\text{px}$)** và **không vượt quá 65% chiều cao màn hình ($\le 1248\text{px}$)**, luôn giữ nguyên tỉ lệ gốc.
- **Quy tắc đè lên thẻ Threads theo trạng thái giọng đọc (VO):**
  - **Khi ĐANG phát giọng đọc (`after_vo: false`, `has_audio: false`):** Meme **TUYỆT ĐỐI KHÔNG được phép đè lên nội dung thẻ Threads** — bắt buộc nằm gọn trong khoảng trống bên dưới thẻ (`placement: "below"`), tự co kích thước vừa khoảng trống để không che chữ hay ảnh đang đọc.
  - **Khi KHÔNG phát giọng đọc (nhịp nghỉ / punchline sau khi đọc xong, `after_vo: true` hoặc `has_audio: true`):** Meme được **thoải mái phóng to (tới tối đa 90% rộng × 65% cao) và đè trực tiếp lên (`placement: "overlay"` / `"center"`)** thẻ Threads để đẩy cảm xúc bùng nổ tối đa!
- **Kiểu dáng Meme Reaction:**
  - Hỗ trợ cả **video meme** (`.mp4`) lẫn **ảnh/GIF meme** (`.png`, `.jpg`, `.webp`, `.gif`) từ `./assets/meme-video/`, **không viền trắng (`border: none`)**, giữ **bo góc mềm (`border-radius: 28px`)** và đổ bóng sạch.
  - Hỗ trợ thêm **`caption`** cà khịa ngắn (chữ trắng viền đen sắc nét trên meme) để tăng độ hài.
  - Hỗ trợ `has_audio: true` để giữ âm thanh gốc của các video meme có tiếng hay (tiếng cười, *BONK*, *Pew Pew*...).
- **Quy tắc chọn Meme & SFX từ `./assets/memes.json`:**
  - Luôn tra cứu danh mục `./assets/memes.json` (gồm 3 nhóm `images`, `audio`, `videos`, đường dẫn tương đối tính từ `./assets/`) trước khi chọn meme hoặc hiệu ứng âm thanh.
  - Đối chiếu ngữ cảnh câu chuyện/punchline với trường `description` và `use_case` để chọn đúng meme ảnh/GIF (`images`), video (`videos`), hoặc SFX (`audio`) phù hợp nhất.
  - Kiểm tra `duration` để căn thời lượng hiển thị khớp nhịp dựng, và kiểm tra `hasAudio` trên `videos` để quyết định bật/tắt âm thanh gốc của video meme (`has_audio: true/false`).

### 4.2. Nhịp dựng & Âm thanh chắc tiếng (chuẩn Shorts top view)
- **Zero Dead Air (không khoảng lặng chết):** Siết khoảng nghỉ giữa các câu/bóng chat còn **`0.06–0.12s`**; ngay khi giọng dừng ở punchline thì SFX hoặc âm thanh meme lấp đầy ngay lập tức.
- **Không phát meme có tiếng / SFX thoại đè lên giọng đọc:** Mọi meme có âm thanh gốc (`has_audio: true`) và SFX thoại bắt buộc phải bật **sau khi phần giọng đọc của câu đó kết thúc hoàn toàn**, và câu/cảnh kế tiếp phải chờ meme đó phát xong mới đọc tiếp. Có thể **xen meme có tiếng vào giữa các câu giọng đọc** (đặc biệt tại các điểm plot twist) để tăng nhịp hài hước và giữ chân người xem. Chỉ các meme không tiếng (`muted`) mới được hiện song song trong lúc đang đọc.
- **Không chồng 2 meme/SFX có âm thanh cùng lúc:** Tại một thời điểm chỉ phát tối đa **1 nguồn meme/SFX có tiếng** (nếu nối tiếp 2 hiệu ứng như SFX thoại rồi mới đến video meme có nhạc, phải đặt mốc bắt đầu của clip sau lớn hơn thời điểm kết thúc của clip trước).
- **Micro-SFX bóng chat:** Có thể gắn SFX cực ngắn, âm lượng nhỏ (`card_pop` / `ui_click`, vol `0.22–0.30`) khi bật từng bóng tin nhắn mới.
- **BGM Ducking / Music Drop:** Chủ động hạ hoặc ngắt nhạc nền đột ngột ngay trước/tại câu chốt twist để SFX và tiếng meme đập nổi bật.
- **Độ ồn dày, rõ trên loa điện thoại:** Đẩy gain giọng đọc (`data-volume="1.25"`), video meme có tiếng (`data-volume="1.45"` mặc định) và SFX punchline (`0.88–0.95`); giữ nhạc nền ổn định ở mức `0.13–0.15`.

---

## 5. Tổ Chức Thư Mục Project, Nền Video, Nhạc Nền & Render 100% Local
- **Thư mục lưu project chuẩn (`threads/<index>-<slug>`):**
  - Mọi project video Threads khi tạo ra **bắt buộc lưu bên trong thư mục `threads/`** thay vì thư mục gốc của workspace.
  - Tên thư mục project phải có **tiền tố số thứ tự `<index>-`** ở đầu, với **`index` = số lượng thư mục project đang có trong `threads/` + 1** (ví dụ: `threads/1-threads-crush-rep-ghichu`, `threads/2-threads-...`).
  - `build_episode.py` tự động xử lý quy tắc này: nếu `project_dir` chưa có tiền tố số sẽ tự đếm và gán `threads/<index>-<slug>`; nếu rebuild lại 1 project đã nằm trong `threads/<N>-<slug>` thì giữ nguyên đúng thư mục đó.
- Khung hình chuẩn dọc `1080×1920`, `30 fps`.
- Chọn video nền (`./assets/bg-video/`) và nhạc nền (`./assets/bg-music/`) phù hợp với sắc thái câu chuyện (vui nhộn, tâm sự đêm khuya, lofi...).
- Chụp `snapshot` đối chiếu trực quan các mốc quan trọng (kể cả giữa lúc vuốt carousel) rồi render hoàn toàn local qua HyperFrames CLI (`render -o out/<slug>.mp4`).

---

## 6. Đạo Diễn Plot Twist, Focus Hình Ảnh & Biên Tập Chọn Lọc (Sáng Tạo Linh Hoạt)

Đây là nguyên tắc đạo diễn mở — **không rập khuôn máy móc giữa các video**, mà agent phải tự đọc hiểu mạch truyện của từng bài Threads để đánh giá và dàn dựng sáng tạo:

### 6.1. Nhận diện & dàn dựng Plot Twist / Chi tiết đắt giá
- Với mỗi bài Threads, chủ động xác định các **điểm bẻ lái / cao trào (plot twist)** tạo nên diễn biến chính của video:
  - Có thể là **câu thoại/tin nhắn đắt giá** (ví dụ nhận xét bất ngờ, câu chốt hài).
  - Hoặc là **chi tiết hình ảnh bất ngờ** (ví dụ đổi avatar ngay theo lời mẹ, chi tiết ẩn trong ảnh).
- Tại các điểm twist này, **không để trôi qua đều đều** mà dẫn mắt người xem focus thẳng vào đúng chi tiết đó bằng các thủ pháp phù hợp ngữ cảnh:
  - **Zoom / Focus trực tiếp** vào đúng vùng ảnh hoặc cụm dòng tin nhắn chứa twist (`scale` + `transformOrigin` chính xác theo toạ độ thực tế của dòng chữ đang đọc để không bị zoom lệch ra giữa ảnh làm mất chữ, có thể kết hợp vòng nhấn/ánh sáng nhẹ).
  - **Nhấn bằng giọng hài có chủ đích** (ngoại lệ sáng tạo khỏi giọng thường của nhân vật ở đúng câu cao trào, ví dụ chuyển sang giọng **Việt Méo** `capcut:BV075_streaming_vibrato_dsp` hoặc giọng hài tương ứng từ `/api/v1/tts/voices`).
  - **Đọc nhấn mạnh từng chữ (Staccato Emphasis):** Với các câu plot twist ngắn khoảng **3–7 chữ**, có thể thêm **dấu chấm `.` vào cuối mỗi từ** trong chuỗi gửi TTS (hoặc bật `"emphasize": true` trong `episode.json`) — ví dụ `"Ánh. mắt. có. khí. phách."` — để TTS đọc ngắt nhịp nhấn mạnh từng từ cực hài, trong khi chữ hiển thị trên thẻ Threads (`display`) vẫn giữ nguyên gốc.
  - **Chỉ dùng 1 trong 2**: nhấn bằng giọng hài hoặc nhấn mạnh từng chữ trên cùng 1 câu. Nếu áp dụng cả hai sẽ khiến câu khó nghe.
  - **Ghép meme phản ứng + SFX đúng nhịp** để đẩy độ hài hước lên cao trào.

### 6.2. Tự đánh giá & lược bỏ Comment / Reply "nhạt" (Editorial Curation)
- Không đưa máy móc toàn bộ reply cào được vào video.
- Trước khi giữ bất kỳ comment hoặc reply nào, tự đánh giá: **nó có hài hước không? có bổ sung thông tin mới không? có đẩy diễn biến câu chuyện lên không?**
- Nếu là câu đáp xã giao/nhạt nhẽo (như *"dạ em cảm ơn ạ"*, *"oke bạn"*, *"haha"*...) làm loãng nhịp video → **mạnh dạn lược bỏ** để giữ nhịp nhanh, gọn và cuốn từ đầu đến cuối.

---

## 7. Tự Động Sinh File `metadata.md` Chuẩn High CTR (YouTube Shorts, TikTok, Facebook Reels)

Sau khi dựng/render xong mỗi video, Agent **bắt buộc tự phân tích nội dung bài Threads** (giọng điệu, cụm từ viral, plot twist, cảm xúc người xem) và **tự sáng tạo, ghi ra file `<project_dir>/metadata.md`** sẵn sàng copy-paste — không dùng template cứng rập khuôn.

### 7.1. Quy tắc bắt buộc về Tags / Hashtags
- **2 tag mặc định đứng đầu tiên:** Mọi danh sách hashtag ở cả 3 nền tảng **bắt buộc bắt đầu bằng `#viral #threads`** (và trên YouTube Studio Tags bắt đầu bằng `viral, threads, ...`).
- Theo sau `#viral #threads` là **3–4 hashtag ngách** bám sát đúng chủ đề & cảm xúc của bài viết (tổng khoảng **5–6 hashtag**, tuyệt đối không spam 15–20 thẻ làm loãng tệp khán giả).

### 7.2. Nguyên tắc viết High CTR riêng cho từng nền tảng
1. **YouTube Shorts (Tối ưu CTR trên Shorts Feed + YouTube Search):**
   - **Tiêu đề (gợi ý 3 lựa chọn):** Ngắn gọn `< 55` ký tự (không bị cắt `...`), tạo **Curiosity Gap** — nhắc mồi câu/tình huống đắt giá ở đầu và úp mở cú twist cuối, **không spoil hết cái kết** trong tiêu đề.
   - **Mô tả (Description):** 2–3 dòng đầu chứa từ khóa tự nhiên mô tả tình huống + câu hỏi CTA kéo bình luận + dòng hashtag bắt đầu bằng `#viral #threads`.
   - **Tags (YouTube Studio):** 8–12 từ khóa tìm kiếm tự nhiên, bắt đầu bằng `viral, threads, ...`.
2. **TikTok (Tối ưu TikTok SEO + Comment Bait / Xin Vía / Tag Bạn):**
   - **Caption:** Gọn 2 dòng trước nút `...more` — Dòng 1 là Hook bằng ngôn ngữ Gen Z/Threads (giữ nguyên các cụm từ viral trong bài); Dòng 2 là **Comment Bait** kích thích hành động cụ thể (*xin vía*, *hỏi ngược*, *tag bạn thân*) + dòng hashtag bắt đầu bằng `#viral #threads`.
   - **Bình luận ghim (Pinned Comment):** Viết sẵn 1 câu bình luận hài hước/gợi tranh luận để ghim ngay trong 30 phút đầu sau khi đăng nhằm mồi thuật toán đẩy tương tác.
3. **Facebook Reels (Tối ưu Share Messenger + Tám Chuyện / Cà Khịa):**
   - **Caption:** Ngắn gọn, tự nhiên như kể chuyện với bạn bè, đánh vào tâm lý FOMO hoặc trêu chọc để khuyến khích người xem **gửi qua Messenger cho bạn thân/crush** + dòng hashtag bắt đầu bằng `#viral #threads`.
