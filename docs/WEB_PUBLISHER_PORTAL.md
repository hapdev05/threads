# Kiến Trúc Standalone Web Studio & Publisher Portal (Port 8081)

Tài liệu này mô tả thiết kế kỹ thuật hoàn chỉnh cho **Threads Studio · Web Portal** — một server độc lập chạy tại cổng `8081`, tách biệt **100% khỏi `PyQt6` và `fluent_blue`**, phục vụ giao diện **React + TypeScript** gồm 2 trang:
1. **Tạo Video Threads (Batch Generator):** Dán lô link Threads, kéo-thả bố cục `9:16`, duyệt từ viết tắt, xuất video `.mp4` kèm sidecar `.json` và hiển thị Grid thành phẩm.
2. **Đăng Video Đa Kênh (Multi-Platform Publisher):** Upload video & thumbnail (hoặc lấy trực tiếp từ video vừa tạo), chọn kênh YouTube / TikTok, theo dõi hàng đợi real-time và mở nhanh link video sau khi đăng.

---

## 1. Mục tiêu & Nguyên tắc Kiến trúc

1. **Tách tiến trình & Không phụ thuộc Qt (`0% PyQt6 / fluent_blue`):**
   - Khởi chạy độc lập qua `python run_web_publisher.py` hoặc `python -m threadstudio.web`.
   - Không import `PyQt6` hay `fluent_blue` ở bất kỳ luồng nào:
     - Vẽ thẻ bình luận Threads bằng **pure Pillow (`PIL`)** supersampling `2×` (`card_renderer_pil.py`), an toàn tuyệt đối trên mọi background worker thread (không gặp lỗi `QGuiApplication` / `abort` trên macOS/Linux headless).
     - Điều phối 4 tầng tạo video bằng pure Python callbacks (`headless_pipeline.py`).
   - Tái sử dụng tầng dịch vụ core/headless: `AppSettings`, `BrowserProvider` (`CamoufoxProvider`, `DonutProvider`), `ChannelStore`, `publish_to_channels()`, `threads_scraper`, `text_normalizer`, `TTSRouter`, `ffmpeg_compositor` và `uploaders/*`.
2. **An toàn khi chạy song song hoặc chạy từ xa (Cloudflare Tunnel / VPS):**
   - **Đồng bộ `channels.json`:** Tự kiểm tra `mtime` của `user_data/channels.json` ở mỗi request `/api/channels` để nhận ngay các kênh mới vừa quét.
   - **Biến môi trường `BROWSER_HEADLESS`:** Cho phép chạy ẩn toàn bộ trình duyệt Camoufox / Donut trên server không màn hình hoặc khi điều khiển từ máy khác.
   - **Xung đột Lock Profile Camoufox:** Một profile Camoufox (`browser_data/`) chỉ mở được trên 1 tiến trình tại một thời điểm; nếu bị khóa, lỗi được trả rõ về log của job.
3. **Upload Stream, Lưu trữ Job bền vững & Tự phục hồi khi Retry:**
   - Video (`<= 1 GB`) và Thumbnail (`<= 25 MB`) được stream theo chunk trực tiếp xuống `user_data/web_uploads/` và `user_data/web_thumbnails/`.
   - Lịch sử job đăng bài được lưu vào `user_data/web_jobs.json` qua `PublishJob.to_storage_dict()` (giữ đầy đủ `video_path` & `thumbnail_path` trên đĩa nhưng ẩn đường dẫn nội bộ khỏi JSON trả ra trình duyệt).
   - Khi bấm **Đăng lại kênh lỗi (`Retry`)** — kể cả sau khi khởi động lại server — hệ thống tự động đối chiếu lại `(source_type, source_id)` và `thumbnail_id` qua `UploadStore` để đảm bảo đường dẫn file luôn hợp lệ.
4. **Sidecar JSON cho từng Video tạo ra:**
   - Mỗi video sinh xong tạo cặp `<slug>.mp4` + `<slug>.json` trong `output/`.
   - File `.json` lưu metadata (`title`, `description`, `keywords`, `source_url`, `publish_status: "pending" | "publishing" | "published"`, `published_links`).
   - Giao diện Grid chỉ hiển thị **Video Preview `9:16` + Tiêu đề + Trạng thái** (ẩn hoàn toàn dữ liệu JSON thô), và tự động cập nhật sang `Đã đăng` kèm link khi đăng xong ở Page 2.

---

## 2. Biến Môi Trường & Cấu Hình (`.env`)

Server tự động nạp file `.env` tại thư mục gốc dự án (xem mẫu `.env.example`, không ghi đè biến môi trường đã truyền trực tiếp từ shell):

| Biến môi trường | Giá trị nhận | Hành vi |
|---|---|---|
| `BROWSER_HEADLESS` *(hoặc `HEADLESS`)* | `true`, `1`, `yes`, `on` | Chạy ẩn toàn bộ trình duyệt Camoufox / Donut khi đăng bài và cào Threads |
| `BROWSER_HEADLESS` | `false`, `0`, `no`, `off` | Luôn mở cửa sổ trình duyệt hiển thị trực quan để theo dõi / gỡ lỗi |
| *(Không đặt)* | — | Mặc định đăng bài `headless=False`, cào Threads `headless=True` |

Các tham số dòng lệnh của `run_web_publisher.py`:
- `--host` (mặc định `127.0.0.1`)
- `--port` (mặc định `8081`)
- `--no-browser` (không tự mở tab trình duyệt khi khởi động server)

---

## 3. Cấu trúc Thư mục

```text
social_media_poster/
├── .env.example                              # Mẫu cấu hình BROWSER_HEADLESS
├── run_web_publisher.py                      # Entrypoint khởi chạy standalone server (8081)
├── docs/
│   ├── ACCOUNTS_AND_PUBLISHING_ARCHITECTURE.md
│   └── WEB_PUBLISHER_PORTAL.md               # Tài liệu kiến trúc Web Portal (file này)
├── src/threadstudio/web/
│   ├── __init__.py
│   ├── __main__.py                           # Cho phép chạy `python -m threadstudio.web`
│   ├── card_renderer_pil.py                  # Bộ vẽ thẻ Threads bằng pure Pillow (2x supersampling, 0% Qt)
│   ├── headless_pipeline.py                  # Bộ điều phối 4 tầng tạo video thuần Python (0% QObject)
│   ├── generation_manager.py                 # Quản lý job tạo video, duyệt kịch bản & sidecar .json
│   ├── upload_store.py                       # Stream upload video/thumbnail, quét output/ & chặn path traversal
│   ├── job_manager.py                        # Hàng đợi PublishJob, lưu web_jobs.json, Retry & SSE pub/sub
│   └── server.py                             # aiohttp.web server, REST API, SSE & serve static React SPA
├── tests/
│   └── test_web_publisher.py                 # Bộ unit & API integration tests
└── web/                                      # Frontend Vite + React 19 + TypeScript
    ├── package.json
    ├── vite.config.ts                        # Dev proxy /api -> http://127.0.0.1:8081
    └── src/
        ├── types/api.ts                      # Kiểu dữ liệu TypeScript đồng bộ với Backend DTOs
        ├── api/client.ts                     # Fetch/XHR upload progress & API wrappers
        ├── styles/app.css                    # Design tokens Dark/Light, bố cục 2 cột, 3:7 split, Stage 9:16
        ├── components/
        │   ├── ThreadsGeneratorPage.tsx      # Page 1: Dán lô link Threads + cấu hình + Sân khấu + Grid
        │   ├── StageCanvasEditor.tsx         # Sân khấu 9:16 kéo-thả Thẻ bình luận & Video phụ
        │   ├── GeneratedVideosGrid.tsx       # Grid preview video đã tạo (ẩn JSON, chuyển sang Đăng bài 1-click)
        │   ├── ScriptReviewModal.tsx         # Modal duyệt & sửa từ viết tắt trước khi xuất MP4
        │   ├── VideoPicker.tsx               # Page 2 - Bước 1: Kéo-thả upload video hoặc chọn từ output/
        │   ├── ChannelSelector.tsx           # Page 2 - Bước 2: Lọc nền tảng & chọn nhiều kênh MXH
        │   ├── MetadataForm.tsx              # Page 2 - Bước 3: Bố cục 3:7 (Thumbnail | Metadata), Presets, Dry-run
        │   └── JobQueuePanel.tsx             # Cột phải dùng chung: Hàng đợi Tạo Video & Đăng Bài + Link kết quả
        └── App.tsx                           # Topbar chuyển Page, kết nối SSE realtime & quản lý state
```

---

## 4. Đặc tả API (`http://127.0.0.1:8081/api/*`)

| Method & Path | Mô tả | Payload / Response chính |
|---|---|---|
| `GET /api/health` | Trạng thái server, providers & `browser_headless` | `{ ok, providers, supported_platforms, browser_headless }` |
| `GET /api/channels` | Danh sách kênh từ `ChannelStore` (kèm cờ `quota_exhausted` 24h) | `{ channels: [..., { quota_exhausted, quota_exhausted_at }], supported_platforms }` |
| `GET /api/outputs` | Liệt kê file `.mp4` có sẵn trong `output/` | `{ files: [StoredVideo] }` |
| `POST /api/uploads` | Stream multipart upload video vào `user_data/web_uploads/` | `201 { upload_id, filename, size_bytes, video }` |
| `GET /api/media/preview` | Stream video preview (hỗ trợ HTTP Range cho `<video>`) | `video/mp4` |
| `POST /api/thumbnails` | Stream multipart upload ảnh bìa (`.png`, `.jpg`, `.webp`) | `201 { thumbnail: { thumbnail_id, filename, size_bytes, preview_url } }` |
| `GET /api/thumbnails/preview` | Xem ảnh thumbnail theo `thumbnail_id` | Image file |
| `POST /api/generate` | Tạo lô job sinh video từ danh sách URL Threads + `layout` | `202 { jobs: [GenerationJob] }` |
| `GET /api/generate/jobs` | Danh sách các job tạo video trong phiên | `{ jobs: [GenerationJob] }` |
| `POST /api/generate/jobs/{id}/approve` | Gửi `segments` đã sửa lời đọc để chạy tiếp TTS + FFmpeg | `{ job: GenerationJob }` |
| `POST /api/generate/jobs/{id}/cancel` | Dừng job tạo video đang chạy | `{ job: GenerationJob }` |
| `GET /api/generated-videos` | Quét các cặp `.mp4` + `.json` sidecar cho Video Grid | `{ videos: [GeneratedVideoItem] }` |
| `GET /api/jobs` | Danh sách lịch sử & hàng đợi job đăng bài | `{ jobs: [PublishJob] }` |
| `POST /api/publish` | Tạo job đăng bài bất đồng bộ (tự tách hashtags theo dấu `,`) | `202 { job: PublishJob }` |
| `POST /api/jobs/{id}/retry` | Smart Retry kênh lỗi (mặc định bỏ qua kênh hết lượt; thêm `?include_quota=1` để ép thử lại) | `202 { job: PublishJob }` |
| `GET /api/jobs/events` | Luồng SSE realtime (`snapshot`, `job_*`, `gen_job_*`, `generated_videos_updated`, `channels_updated`) | `text/event-stream` |
| `GET /{tail:.*}` | Serve static build từ `web/dist/` (SPA fallback về `index.html`) | HTML / JS / CSS |

---

## 5. Thiết kế UX/UI trên 2 Page

### 5.1. Thanh điều hướng (Topbar) & Cột Phải cố định
- **Topbar:** Chuyển nhanh giữa **`Tạo Video Threads`** (có badge đếm số video đang chờ đăng) và **`Đăng Video Đa Kênh`**, hiển thị đèn kết nối SSE (`Live Queue`) và nút đổi giao diện `Dark / Light`.
- **Cột Phải (`JobQueuePanel` — luôn hiển thị ở cả 2 Page):**
  - Theo dõi đồng thời **Job Tạo Video** (thanh tiến độ %, tên tầng *Đang cào → Chuẩn hóa → Tạo giọng → Ghép MP4*, nút **Duyệt & Sửa Từ Viết Tắt** khi tạm dừng ở `awaiting_review`, nút **Dừng**) và **Job Đăng Bài** (trạng thái từng kênh, log chi tiết, nút **Xem video ↗** + **Copy link** ngay khi hoàn tất).
  - **Cơ chế Nhận diện & Cảnh báo Hết lượt Upload (`quota_exceeded`):**
    - Tầng `publisher.py` → `job_manager.py` tự động phân loại lỗi giới hạn tải lên hằng ngày (cả tiếng Việt lẫn tiếng Anh, kể cả các job cũ nạp từ `web_jobs.json`) sang trạng thái riêng `status = "quota_exceeded"` (màu Cam cảnh báo, tách biệt khỏi lỗi kỹ thuật `status = "error"` màu Đỏ).
    - **Trên dòng kênh:** Hiển thị pill màu cam **`⚠ Đã hết lượt upload`** kèm hướng dẫn xác minh kênh / đợi 24 giờ.
    - **Trên Header thẻ Job:** Nếu toàn bộ kênh thất bại trong Job đều do hết lượt, badge tổng hiển thị thẳng **`Đã hết lượt upload`** (hoặc **`Xong một phần · Đã hết lượt upload`**).
    - **Smart Retry:** Nếu có lỗi kỹ thuật (`error`), nút **`Đăng lại kênh lỗi`** chỉ chạy lại các kênh lỗi kỹ thuật (bỏ qua kênh đã hết lượt). Nếu chỉ có kênh hết lượt, hiển thị nút phụ **`Thử lại (đã hết lượt)`** (`?include_quota=1`) phòng khi người dùng vừa xác minh kênh xong.
    - **Toast Realtime & Cooldown Kênh 24h:** SSE bắn Toast cảnh báo góc dưới phải ngay khi Job phát sinh `quota_exceeded`, đồng thời lưu dấu `quota_exhausted_at` vào `channels.json` và phát sự kiện `channels_updated` để gắn nhãn **`Đã hết lượt upload`** trên thẻ chọn kênh ở Bước 2 (nút *"Chọn tất cả hỗ trợ"* sẽ tự động bỏ qua kênh đang hết lượt, và tự xóa nhãn ngay khi kênh đăng thành công trở lại hoặc sau 24 giờ).

### 5.2. Page 1 — `Tạo Video Threads`
- **Hàng trên chia 2 cột `50/50`:**
  1. **Nhập Link Threads & Cấu hình:** Ô dán nhiều link (mỗi dòng 1 link), *Chế độ lấy bình luận*, *Số bình luận*, *Tốc độ đọc*, *Che tên tài khoản*, *Duyệt và sửa từ viết tắt trước khi xuất*, nút **Tạo Video Đa Luồng**.
  2. **Sân Khấu `9:16` Kéo-Thả:** Kéo trực tiếp *Thẻ bình luận* và *Video phụ* trên khung `9:16`, chỉnh `X%`, `Y%`, `Cỡ%`, `Bo góc (px)`, `Nền thẻ (Trắng/Tối)`.
- **Hàng dưới — `Video Đã Tạo` (Grid):**
  - Bộ lọc `Tất cả` / `Đang chờ` / `Đã đăng`.
  - Mỗi card chỉ hiển thị trình phát preview `9:16`, tiêu đề, dung lượng/thời lượng, badge trạng thái và nút **Đăng bài** (bấm vào tự chuyển sang Page 2 và điền sẵn video + tiêu đề + mô tả + hashtags từ sidecar JSON).

### 5.3. Page 2 — `Đăng Video Đa Kênh`
- **Bước 1:** Kéo-thả tải video từ máy (có thanh tiến độ %) hoặc chọn nhanh từ thư mục `output/`, kèm khung preview `9:16`.
- **Bước 2:** Lọc theo nền tảng (`YouTube`, `TikTok`, ...), chọn 1 hoặc nhiều kênh cùng lúc.
- **Bước 3 (`Nội dung & Cấu hình Đăng bài` — Bố cục 2 cột tỷ lệ `3:7`):**
  - **Cột trái (`3fr`):** Khung kéo-thả/chọn **Ảnh bìa (Thumbnail)** tỷ lệ `9:16`, nút *Chọn ảnh*, *Lấy frame* (chụp trực tiếp khung hình đang xem từ video preview) và *Xóa*.
  - **Cột phải (`7fr`):** *Tiêu đề*, *Mô tả*, *Hashtags / Từ khóa* (hỗ trợ gõ từng từ hoặc paste cả chuỗi cách nhau bằng dấu phẩy `,`), *Chế độ hiển thị* (`Public` / `Unlisted` / `Private`) và *Hẹn giờ đăng*.
  - **Phần dưới:** Lưu/chọn nhanh **Metadata Presets**, công tắc **Dry-run (Chạy thử)** và nút **Đăng Video Lên Các Kênh Đã Chọn**.

---

## 6. Hướng dẫn Khởi chạy & Kiểm thử

### Khởi chạy Server
```bash
# Chạy bình thường (tự mở trình duyệt tại http://127.0.0.1:8081)
.venv/bin/python run_web_publisher.py

# Hoặc chạy ẩn toàn bộ trình duyệt tự động hóa và không mở tab máy chủ
BROWSER_HEADLESS=true .venv/bin/python run_web_publisher.py --no-browser
```

### Build lại Frontend khi sửa giao diện React
```bash
cd web && npm run build
```

### Chạy bộ Kiểm thử Tự động
```bash
.venv/bin/python -m unittest discover -s tests -v
```
Bộ test trong `tests/test_web_publisher.py` kiểm tra tự động:
1. `test_upload_and_path_traversal_blocked`: Upload video & chặn tấn công path traversal.
2. `test_pure_pillow_card_renderer_has_zero_qt_dependency`: Vẽ thẻ tiếng Việt đa luồng bằng Pillow và xác nhận `PyQt6` / `fluent_blue` không tồn tại trong `sys.modules`.
3. `test_browser_headless_env_and_dotenv`: Kiểm tra `BROWSER_HEADLESS` từ biến môi trường và file `.env`.
4. `test_full_upload_publish_and_retry_flow`: Luồng upload video + thumbnail, preview, publish partial, trả `video_link`, và khôi phục đường dẫn file khi bấm Retry sau khi khởi động lại server.
5. `test_sidecar_json_and_generated_videos_grid_flow`: Sinh sidecar `.json`, hiển thị Grid ở trạng thái `pending` và tự động cập nhật sang `published` kèm `published_links` sau khi đăng.
6. `test_quota_exceeded_classification_cooldown_and_smart_retry`: Phân loại thông báo giới hạn ngày (VI/EN) thành `quota_exceeded`, đánh dấu `quota_exhausted=True` trên `/api/channels`, kiểm chứng Smart Retry tự bỏ qua kênh hết lượt khi đi kèm lỗi kỹ thuật, và tự xóa cờ `quota_exhausted` khi kênh đăng thành công trở lại.
