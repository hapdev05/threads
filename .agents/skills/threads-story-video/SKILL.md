---
name: threads-story-video
description: Turn any Threads post URL into a 1080x1920 vertical story video with authentic Threads UI, consistent per-user local TTS voices, progressive chat reveals, zoomed plot twists, and reaction memes — rendered 100% locally via HyperFrames. Use when the user pastes a threads.com link and asks to make a story video or invokes /threads-story-video.
---

# Threads Story Video (100% Local Pipeline)

Turn any Threads URL into a polished 9:16 vertical comedy/story video using the local APIs (`http://127.0.0.1:8081`), `./assets/`, and the reusable generator `templates/threads-video/build_episode.py`.

Read `THREADS_VIDEO_RULES.md` at the workspace root for the full design & directing specification.

## Tư Duy Editor & Đạo Diễn Chuyên Nghiệp (Core Mindset)

**Luôn đặt mình vào vị trí của một editor kiêm đạo diễn video ngắn chuyên nghiệp** — không dựng video một cách cơ khí (cào sao đưa lên vậy, chèn meme cho đủ số lượng), mà phải có tư duy kể chuyện, tư duy hình ảnh và tư duy nhịp điệu để biến nội dung Threads có sẵn thành một video **thú vị, sống động và cuốn hút người xem từ đầu đến cuối**.

1. **Bám sát kịch bản nội dung gốc & Đọc vị đúng sắc thái chủ đề:**
   - Format của chúng ta là **đọc nội dung theo đúng kịch bản được cung cấp** từ bài post Threads và các comment nổi bật của nó — không tự chế/bịa lại nội dung làm lạc khỏi mạch gốc.
   - Chủ đề của các bài Threads rất đa dạng: **hài hước, tâm linh, tâm lý học, trầm cảm, học đường, đời sống...** Trước khi chọn video nền, nhạc nền, nhịp đọc hay meme, hãy đọc hiểu thật kỹ sắc thái cảm xúc của bài đó để chọn chất liệu tương xứng (không phải bài nào cũng cố ép hài hước; bài tâm linh cần sự rùng rợn/hồi hộp, bài tâm lý/trầm cảm cần sự đồng cảm/lắng đọng, bài hài cần nhịp gắt và bùng nổ).

2. **Tìm ra "điểm nhấn / plot twist" để khuếch đại cảm xúc:**
   - Những bài post được đưa vào thường có lượt tương tác rất cao — chính vì thế bên trong bài gốc **chắc chắn có một plot twist hoặc điểm nhấn đắt giá** khiến cộng đồng bình luận rôm rả. Tương tự, các comment nhiều like là những câu đã chạm trúng điểm cười, sự bất ngờ hoặc đúng tâm trạng của người xem.
   - Trước khi viết `episode.json`, hãy **luôn tự đặt câu hỏi**:
     - *Điểm ăn tiền (plot twist / câu chốt / chi tiết đắt giá) trong post này và từng top comment nằm ở đâu?*
     - *Người xem đang cảm thấy gì ở đúng khoảnh khắc đó?*
     - *Nên lồng meme nào, SFX nào, xen vào đúng nhịp nào và thể hiện hình ảnh ra sao (zoom, hé lộ từng bóng chat, nhấn giọng, caption...) để đẩy cảm xúc của điểm nhấn ấy lên cao nhất, khiến video thực sự thú vị?*

3. **Biên tập chọn lọc — Mạnh tay loại bỏ các reply "nhạt":**
   - Kịch bản cào về đôi khi lẫn những reply xã giao, "có cũng được mà không có cũng được" — ví dụ: *"cảm ơn bác nha"*, *"dạ em cảm ơn ạ"*, *"ủa tôi cũng vậy á"*, *"sao hay dữ trời"*, *"oke bạn"*, *"haha"*...
   - Những câu này không bổ sung giá trị, thông tin hay cảm xúc mới mà còn làm **nhịp độ video bị loãng và nhạt dần**. Hãy mạnh dạn loại bỏ chúng để giữ mạch video gọn gàng, chắc nhịp và cuốn hút.

4. **Kỹ thuật hình ảnh & âm thanh phục vụ tối đa trải nghiệm người xem:**
   - **Âm thanh sạch, không rối tai:** Meme có âm thanh (`has_audio: true`) hoàn toàn có thể **xen vào giữa các câu giọng đọc** (đặc biệt ngay tại các điểm plot twist) để tạo nhịp nghỉ bất ngờ và tăng sức hút, nhưng **bắt buộc phát sau khi câu giọng đọc phía trước kết thúc hoàn toàn** (không đè lên giọng đọc), **tuyệt đối không chồng 2 meme/SFX có âm thanh phát cùng lúc**, và đẩy âm lượng meme lên cao (`data-volume="1.45–1.5"`) để nghe rõ nét trên loa điện thoại.
   - **Zoom chuẩn từng pixel bằng `bbox` (Bounding Box):** Khi dùng hiệu ứng zoom vào plot twist trong ảnh chat/ảnh chụp màn hình, **bắt buộc phân tích ảnh (dùng lưới 10% ngang+dọc nếu cần) và cung cấp chính xác `bbox: [x, y, w, h]` (tính theo % từ 0–100)** của đúng dòng tin nhắn/chi tiết đang đọc. `build_episode.py` sẽ tự tính `scale + translate(x, y)` để đưa trọn vùng `bbox` vào chính giữa khung hiển thị (không bao giờ zoom mù ra giữa ảnh làm mất chữ), sau đó xác nhận lại qua `snapshot`.
   - **Ảnh trong thẻ Threads mở rộng `width` tự động (chặn trần chiều cao 9:16):** Không truyền `media_box` nhỏ cố định; để template tự động mở rộng ảnh full chiều rộng cột nội dung Threads (`auto`) với trần `height <= width * 16 / 9` và `object-fit: contain` để ảnh luôn to rõ, không bị cắt chữ hai bên.
   - **Meme lớn nổi bật (tối đa 90% rộng × 65% cao) & Quy tắc đè theo VO:** Không ép kích thước meme nhỏ (~420px). Để template tự phóng to meme (tối đa **90% width × 65% height**, tức $\le 972 \times 1248\text{px}$). Khi **đang phát giọng đọc (VO)**, meme **tuyệt đối không đè lên thẻ Threads**; khi **không phát giọng đọc** (nhịp nghỉ / punchline sau VO), meme được **thoải mái phóng to và đè lên (`overlay`)** thẻ Threads.

## Workflow (URL → Final MP4)

### 1. Scrape the Threads Post & Fetch Local Voices
Run both local API calls (`http://127.0.0.1:8081`):
```bash
curl -s -X POST http://127.0.0.1:8081/api/v1/threads/scrape \
  -H "Content-Type: application/json" \
  -d '{"url":"<POST_URL>","comment_mode":"top_likes_with_author","max_comments":10,"min_likes":2,"scroll_rounds":7}'

curl -s -X GET http://127.0.0.1:8081/api/v1/tts/voices
```
- Media & avatar files live under `/Users/tranhung/programing/mmo/social_media_poster/<local_path>`.

### 2. Inspect Media & Direct the Story (Editorial Judgment!)
- View every attached image in the root post and candidate top comments/replies using `read_file`.
- **Classify each attached image:**
  - `chat_reveal`: Conversation screenshots (Messenger/Zalo/DM) with multiple bubbles to read sequentially. Measure exact `bottom_clip_pct` for each bubble (generate a quick 10% red horizontal grid via `ffmpeg drawgrid` if needed) and crop phone status/nav bars via `"crop": [w, h, x, y]`.
  - `full_image`: Reaction memes, photos, or low-text visual payoffs — show full immediately without masking.
- **Curate ruthlessly (Editorial Curation):**
  - **Drop flat/filler replies** (e.g., `"dạ em cảm ơn ạ"`, `"oke bạn"`, `"haha"`) that add no humor, information, or story momentum.
- **Direct the Plot Twists creatively (not formulaic!):**
  - Identify the real plot twists (savory punchline text OR visual payoff like a changed avatar).
  - Use `"bbox": [x, y, w, h]` (measured in 0–100% from a 10%×10% grid on the actual image) together with optional `"zoom": {"max_scale": ..., "duration": ...}` so `build_episode.py` computes exact `scale + translate(x, y)` to center the exact twist line without clipping any text. Use `"zoom": "reset"` when returning to full view.
  - Optionally apply `"voice_override": "capcut:BV075_streaming_vibrato_dsp"` (*Việt Méo*) or another comedic voice on the twist line.
  - For short 3–7 word plot-twist punchlines, optionally set `"emphasize": true` (automatically appends a period `.` after every word sent to TTS, e.g. `"Ánh. mắt. có. khí. phách."`, creating dramatic word-by-word comedic emphasis while keeping on-screen text clean).
  - **Chỉ dùng 1 trong 2**: nhấn bằng giọng hài HOẶC nhấn mạnh từng chữ trên cùng 1 câu (nếu dùng cả hai sẽ khiến câu khó nghe).
  - Pick a fitting background video (`./assets/bg-video/`), BGM (`./assets/bg-music/`), reaction memes (`./assets/meme-video/`), and SFX (`./assets/meme-sfx/`).
  - **Auto-width Threads media, large memes & clean audio staging:** Omit hardcoded small `media_box` so embedded Threads images automatically expand to full column width (capped at 9:16 max height). Omit hardcoded small meme heights so memes auto-scale up to **90% screen width × 65% screen height** ($\le 972\times 1248\text{px}$): during VO playback memes strictly stay below the card without overlapping, while during non-VO punchline pauses (`after_vo: true` / `has_audio: true`) memes freely overlay the card. Add short punchy `"caption"` overlays on memes where funny, keep pauses tight (`0.06–0.12s`, Zero Dead Air), use `"has_audio": true` with boosted `"volume": 1.45–1.5` on meme clips with funny native sound (always scheduled **after** the VO finishes — including interleaved between voice lines — and never overlapping another audio meme/SFX).
- **Split long text into sentence/clause `segments[]`:** Each segment gets its own TTS audio clip so text reveal & meme hits sync to the exact millisecond.
- **Voice casting:** `build_episode.py` automatically picks and locks 1 random voice per `handle` / chat speaker across the whole video (post → comments → replies → chat bubbles). **Chỉ dùng 9 giọng được cho phép** (CapCut: Nhỏ Ngọt Ngào `BV421_vivn_streaming`, Giọng Nữ Phổ Thông `vi_female_huong`, Giọng Bé `BV074_streaming_dsp`, Cô Gái Hoạt Ngôn `BV074_streaming`, Việt Méo `BV075_streaming_vibrato_dsp`, Mai `BV562_streaming`, Thanh Niên Tự Tin `BV075_streaming`, Alex Đại Đế `BV560_streaming`; Edge: Nam Minh `vi-VN-NamMinhNeural`). Tuyệt đối không chọn giọng ngoài danh sách này.

### 3. Write `episode.json` & Run the Template Builder
- **Quy tắc thư mục lưu project:** Mọi video project bắt buộc lưu trong `threads/<index>-<slug>` (ví dụ `threads/1-threads-crush-rep-ghichu`), với **`index` = số lượng project đang có trong `threads/` + 1**. Khi truyền `"project_dir": "threads-<slug>"` vào `episode.json`, `build_episode.py` sẽ tự động tạo thư mục `threads/` (nếu chưa có), đếm số project hiện có và xuất vào `threads/<index>-threads-<slug>/` (khi rebuild chính `threads/<N>-.../episode.json` thì giữ nguyên index cũ).
- Follow `templates/threads-video/episode.example.json` to write `/tmp/threads_episode.json` (hoặc `<project_dir>/episode.json`), then run:
```bash
python3 templates/threads-video/build_episode.py /tmp/threads_episode.json
```
This automatically initializes the HyperFrames project under `threads/<index>-<slug>/`, loops the background video, synthesizes all TTS clips, computes exact millisecond timings, and writes `index.html` + all `compositions/scene-*.html` (with clean minimal Threads UI, 5 SVG icons, L-shaped reply connectors, zero-flash `clip-path` + `immediateRender: false`, and large borderless rounded memes).

### 4. Visual Verification Snapshot
Capture key frames (including mid-swipe transitions and zoomed plot twists listed in `threads/<index>-<slug>/build_summary.json`) and inspect `contact-sheet.jpg` with `read_file`:
```bash
cd threads/<index>-<slug> && node ../../.agents/skills/hyperframes/scripts/plugin-cli.mjs --cli-version 0.9.80 snapshot --at <times> -o <scratch_dir>
```
Fix any framing/clip/overlap issue before rendering.

### 5. Local Render, Generate `metadata.md` & Handover
```bash
mkdir -p threads/<index>-<slug>/out && cd threads/<index>-<slug> && node ../../.agents/skills/hyperframes/scripts/plugin-cli.mjs --cli-version 0.9.80 render -o out/<index>-<slug>.mp4
```
- **Tự sinh `threads/<index>-<slug>/metadata.md`:** Dựa trên nội dung thực tế của video và **Mục 7 trong `THREADS_VIDEO_RULES.md`**, Agent tự viết file `metadata.md` tối ưu High CTR cho **YouTube Shorts, TikTok, Facebook Reels** (luôn có 2 tag mặc định đứng đầu là **`#viral #threads`**).
- Hand over clickable `file://` links to both `threads/<index>-<slug>/out/<index>-<slug>.mp4` and `threads/<index>-<slug>/metadata.md`.
