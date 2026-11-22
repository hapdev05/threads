# Kiến trúc Web Threads V2 — Scraper Cây, Card Tách Rời & Declarative Timeline

> **Phạm vi:** Dành riêng cho **Web Server** (`src/threadstudio/web/v2/` và Web UI `web/src/`). Không thay đổi hay làm ảnh hưởng tới Desktop App (`src/threadstudio/ui/`).

---

## 1. Mục tiêu thiết kế (Senior Architecture Principles)

1. **Tách biệt hoàn toàn nghiệp vụ và thực thi (Separation of Concerns):**
   * **Scraper V2** chỉ lo thu thập cấu trúc cây và tải media.
   * **Ranking Engine** là pure function (lọc/xếp hạng/cắt) -> test độc lập không cần trình duyệt.
   * **Card Renderer V2** chỉ lo render ảnh thẻ riêng biệt cho từng node (và tự cắt câu nếu quá cao).
   * **Script Compiler** chỉ tính toán toán học trên giây (`float`) và pixel (`int`) -> xuất ra một **mảng phẳng `timeline_script.json`**.
   * **FFmpeg Timeline Renderer** là executor thuần (stateless): đọc `timeline_script.json` và composite video, không biết gì về khái niệm Threads/Comment/Reply.
2. **Dễ mở rộng (Extensibility):**
   * Mô hình cây đệ quy `ThreadNode` cho phép mở rộng sang reply nhiều cấp hoặc nền tảng khác (Reddit, X, Facebook) mà không phải viết lại Compiler hay Renderer.
   * File `timeline_script.json` dạng mảng phẳng dễ debug, dễ replay, và sẵn sàng cho tính năng preview trực tiếp trên trình duyệt trong tương lai.

---

## 2. Cấu trúc thư mục module mới

```text
src/threadstudio/web/v2/
├── __init__.py
├── models.py             # ThreadNode, MediaAsset, TextChunk, TimelineItem, TimelineScript
├── ranking.py            # Pure functions: lọc spam, likes >= 10, phân 3 phần I-II-III, cắt max_comments
├── scraper.py            # Camoufox scraper giữ đúng thứ tự, giữ cây Comment -> Visible Replies, tải ảnh/video/audio
├── card_renderer.py      # Skia renderer tách thẻ Post/Comment/Reply kiểu Threads + cắt câu khi vượt 55%
├── script_compiler.py    # Layout solver (≤55% card zone, auto-fit, 75% media showcase) + xuất mảng phẳng timeline
└── timeline_renderer.py  # FFmpeg compositor thuần đọc timeline_script.json -> xuất MP4 1080x1920
```

---

## 3. Chi tiết từng tầng

### 3.1. Tầng Scraper & Ranking (`scraper.py` + `ranking.py`)

* **Giữ đúng thứ tự & cấu trúc cây:**
  * Không gộp phẳng reply vào danh sách comment. Mỗi comment giữ nguyên danh sách `children` chứa các reply **đang hiển thị trên màn hình** theo đúng thứ tự xuất hiện.
* **Cấu trúc dữ liệu 3 phần:**
  * **Phần I — Root Post:** Bài gốc của tác giả.
  * **Phần II — Author Comments:** Toàn bộ comment của chính tác giả bài gốc, **giữ nguyên thứ tự gốc**, không áp dụng lọc `likes < 10`, không sắp xếp lại.
  * **Phần III — High-Interaction Comments:** Các comment của người khác -> lọc bỏ spam và các comment có `likes < 10` -> **sắp xếp giảm dần theo `likes`**.
* **Cắt tuyệt đối theo `max_comments`:**
  * Ghép `Phần II + Phần III`, sau đó cắt cứng `[:max_comments]`. Nếu tác giả có nhiều comment hơn `max_comments` thì vẫn cắt đúng tại `max_comments`.
* **Tải đầy đủ Media:**
  * Bài gốc, tất cả comment được chọn sau khi cắt, và tất cả reply hiển thị của chúng đều được tải về đầy đủ **ảnh (`image`), video (`video`), audio (`audio`)** (kèm đo kích thước & thời lượng gốc bằng `ffprobe`).

---

### 3.2. Tầng Card Renderer & Quy tắc 55% (`card_renderer.py`)

* **Tách thẻ độc lập:** Mỗi Post, Comment và mỗi Reply được render thành 1 file PNG riêng biệt để TTS và Timeline tách bạch hoàn toàn.
* **Không vẽ media đính kèm bên trong thẻ:** Toàn bộ ảnh/video/audio của Post/Comment/Reply được hiển thị ở vùng Video Phụ / Showcase.
* **Giao diện Threads cho Reply:**
  * Thẻ Reply có đường nối dọc/cong (connector line) thụt lề bên trái giống giao diện Threads, hiển thị badge `Author` nếu người reply là tác giả bài gốc.
* **Giới hạn chiều cao vùng thẻ tối đa 55% màn hình (`1056px` trên canvas `1080x1920`):**
  * Nếu một thẻ đơn lẻ (sau khi đo bằng Skia) vượt quá `55%` chiều cao màn hình -> **cắt nội dung theo câu** (`.`, `!`, `?`, `…`, `\n`) thành 2 hoặc nhiều đoạn (`TextChunk`), mỗi đoạn render 1 ảnh thẻ và 1 file TTS riêng phát nối tiếp nhau (ẩn đoạn trước khi phát đoạn sau; media của node đó vẫn giữ quy tắc bình thường).
  * Khi xếp nối tiếp `Comment + Reply 1 + Reply 2...` từ trên xuống dưới: nếu reply mới làm tổng chiều cao cụm vượt quá `55%`, hệ thống **ẩn (kết thúc `duration`) các reply cũ bên trên** và đẩy/mở rộng reply đang đọc lên phía trên trong vùng `55%` để tập trung sự chú ý của người xem.

---

### 3.3. Tầng Script Compiler & Quy tắc Timeline (`script_compiler.py`)

Compiler dùng cấu trúc cây `ThreadNode` để tính toán thời gian và tọa độ, sau đó **trải phẳng thành một mảng `items` duy nhất** trong `timeline_script.json`.

#### Quy tắc phát Media cho mỗi Node (Post / Comment / Reply)
1. **Thứ tự danh sách media:** `[Images...] -> [Videos...] -> [Audios...]`.
2. **Tránh đè âm thanh:** Không bao giờ phát Video/Audio đính kèm song song với giọng đọc TTS.
3. **Trong lúc đang phát giọng đọc TTS:**
   * Vùng thẻ nằm trong `≤ 55%` chiều cao; vùng Video Phụ tuân theo **tự động tinh chỉnh (auto-fit)** tính trước trên bounding box cụm thẻ để không bị đè.
   * Nếu node **có Image**: `Images[0]` hiển thị ở vùng Video Phụ và giữ đến hết giọng đọc TTS (và kéo qua khoảng SFX để không chớp đen).
   * Nếu node **không có Image**:
     * Nếu bật checkbox **Video phụ nền (Meme/Anime)** trên Web UI -> chèn video meme nền vào vùng Video Phụ (`loop: true`, `volume: 0.0`).
     * Nếu tắt checkbox -> để trống vùng Video Phụ.
4. **Sau khi giọng đọc TTS kết thúc (Media Showcase Mode):**
   * Người xem không cần đọc thẻ nữa -> các media còn lại (`Images[1:]`, `Videos[:]`) **không bị giới hạn bởi auto-fit**, được phép bung rộng lên **tối đa 75% chiều cao màn hình (`1440px`)** và **đè lên thẻ comment** (nằm ở layer cao hơn trong mảng phẳng).
   * `Images[1:]`: mỗi ảnh hiển thị `1.5s`.
   * `Videos[:]`: phát **hết toàn bộ thời lượng gốc** (không giới hạn trần thời lượng), `volume: 1.0`, `loop: false`.
   * `Audios[:]`: phát **hết toàn bộ thời lượng gốc**, `volume: 1.0`, `loop: false`.
   * Giữa các lần chuyển media hoặc chuyển sang reply/comment kế tiếp: chèn **SFX** và chờ SFX phát xong mới chuyển tiếp. **Nếu SFX tắt hoặc `volume == 0` thì loại bỏ hẳn item SFX khỏi kịch bản** (thời gian chuyển = `0s`).
5. **Thời lượng của Thẻ (`card`):**
   * Thẻ Post kéo dài từ lúc bắt đầu đến hết TTS + toàn bộ media của Post (+ SFX chuyển cảnh).
   * Thẻ Comment kéo dài từ lúc bắt đầu đến hết TTS + media của chính nó + **toàn bộ các Reply con bên dưới** (+ SFX chuyển cảnh).
   * Thẻ Reply kéo dài từ lúc xuất hiện đến hết TTS + media của nó + các reply tiếp theo trong cùng cụm (trừ khi bị ẩn sớm để nhường vùng 55% cho reply sau).

#### Schema chuẩn của `timeline_script.json` (Mảng phẳng)

```json
{
  "version": 2,
  "canvas": { "width": 1080, "height": 1920, "fps": 30 },
  "total_duration": 45.8,
  "items": [
    {
      "kind": "video",
      "src": "/abs/path/bg_grid.mp4",
      "start_time": 0.0,
      "duration": 45.8,
      "x": 0, "y": 0, "width": 1080, "height": 1920,
      "loop": true,
      "volume": 0.0,
      "fit": "cover",
      "tag": "background"
    },
    {
      "kind": "image",
      "src": "/abs/path/card_root.png",
      "start_time": 0.0,
      "duration": 7.8,
      "x": 80, "y": 140, "width": 920, "height": 340,
      "loop": false,
      "volume": 0.0,
      "fit": "contain",
      "tag": "card:root"
    },
    {
      "kind": "video",
      "src": "/abs/path/post_vid_0.mp4",
      "start_time": 3.4,
      "duration": 4.0,
      "x": 40, "y": 240, "width": 1000, "height": 1440,
      "loop": false,
      "volume": 1.0,
      "fit": "contain",
      "tag": "showcase:root:vid_0"
    },
    {
      "kind": "audio",
      "src": "/abs/path/root_tts.wav",
      "start_time": 0.0,
      "duration": 3.0,
      "loop": false,
      "volume": 1.0,
      "tag": "tts:root"
    }
  ]
}
```

* Mỗi phần tử là **độc lập hoàn toàn**.
* Thứ tự xuất hiện của các item visual trong mảng `items` chính là thứ tự **Z-layer** (cái sau đè lên cái trước).
* Thuộc tính `loop`: `true` -> lặp media nếu độ dài gốc ngắn hơn `duration`; hết `duration` luôn cắt cứng.

---

### 3.4. Tầng FFmpeg Timeline Renderer (`timeline_renderer.py`)

* Đọc trực tiếp `timeline_script.json`.
* Tạo nền đen canvas `1080x1920`, duyệt tuần tự các item `image` / `video` theo đúng thứ tự mảng `items`:
  * Với `video` có `loop: true`: dùng `-stream_loop -1`.
  * Cắt đúng `duration` (`trim=duration=...`, `setpts=PTS-STARTPTS+start_time/TB`), scale theo `fit` (`contain` hoặc `cover`) về `(width, height)`, `overlay=x:y:enable='between(t,start_time,start_time+duration)'`.
* Duyệt toàn bộ item có âm thanh (`kind == "audio"`, hoặc `kind == "video"` có `volume > 0` và file có audio stream):
  * `atrim=duration=...`, `asetpts=PTS-STARTPTS`, `volume=...`, `adelay=ms|ms`, rồi trộn bằng `amix=inputs=N:normalize=0`.
* Hỗ trợ auto-detect hardware encoder (`h264_videotoolbox` / `h264_nvenc` / `libx264`) và cooperative abort.

---

### 3.5. Bước Hàng Đợi Độc Lập: `Tạo kịch bản Timeline` (`script`) & Tích hợp Web Server

Trong hàng đợi Web (`Hàng Đợi & Trạng Thái`), luồng chạy gồm **7 bước độc lập** (không migration/tương thích ngược với job cũ để giữ code sạch nhất):

1. `scrape` — Cào bài & bình luận Threads (cây `Root -> Comments -> Visible Replies` + tải ảnh/video/audio).
2. `offline_norm` — Sửa từ viết tắt (Từ điển offline).
3. `ai_norm` — Sửa từ viết tắt bằng AI (Gemini).
4. `metadata` — Tạo Metadata High CTR.
5. `tts` — Tạo giọng đọc AI & Thẻ (render PNG tách rời + cắt câu ≤ 55% + tổng hợp WAV cho từng chunk).
6. **`script` — Tạo kịch bản Timeline** *(nằm ngay sau `tts`, trước `render`)*:
   * Chỉ chạy khi đã có đủ 3 đầu vào thật: media gốc đã đo thời lượng, PNG thẻ đã đo pixel `(w, h)`, và WAV TTS đã đo giây thật.
   * **Asset Pinning**: chọn và chốt đường dẫn tuyệt đối của video nền, video meme phụ, BGM, SFX vào `timeline_script.json`.
   * **Pre-Render Validation Gate (`validate_timeline_script`)**: fail-fast kiểm tra mọi file tồn tại & `size > 0`, `start_time >= 0`, `duration > 0`, kích thước chẵn hợp lệ trong khung `1080x1920`, không còn item `sfx` khi `sfx_volume == 0`.
   * **Atomic Write**: ghi ra `timeline_script.json.tmp` rồi `os.replace` sang `timeline_script.json`.
   * **Checkpoint Resume**: nếu bước `render` bị dừng/lỗi, retry sẽ dùng thẳng `timeline_script.json` đã chốt mà không chạy lại AI/TTS/Compiler.
7. `render` — Ghép video MP4 (1080x1920) thuần túy từ `timeline_script.json`.

* **Web UI (`StageCanvasEditor.tsx` / `ThreadsGeneratorPage.tsx`)**:
  * Checkbox rõ ràng trong phần Video phụ: *"Phát video phụ nền (Meme/Anime) khi bài/bình luận không có media"* (điều khiển `layout.sub_enabled`).
