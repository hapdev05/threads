# Kiến Trúc Standalone Web Publisher Portal (Port 8081)

Tài liệu này mô tả thiết kế kỹ thuật cho **Web Publisher Portal** — một server độc lập chạy tại cổng `8081` (tách biệt hoàn toàn khỏi tiến trình PyQt6 Desktop App), phục vụ giao diện **React + TypeScript** giúp người dùng upload video, chọn nền tảng/kênh mạng xã hội, theo dõi hàng đợi job theo thời gian thực và mở nhanh link video sau khi đăng.

---

## 1. Mục tiêu & Nguyên tắc Kiến trúc

1. **Tách tiến trình (Decoupled Standalone Server):**
   - Chạy độc lập qua `python run_web_publisher.py` hoặc `python -m threadstudio.web`.
   - Không khởi tạo `QApplication` hay import `PyQt6` / `fluent_blue`.
   - Chỉ tái sử dụng tầng dịch vụ headless sẵn có:
     - `threadstudio.core.config` (`AppSettings`, `project_root`)
     - `threadstudio.services.browser_provider` (`register_provider`, `get_provider`, `list_providers`)
     - `threadstudio.services.camoufox_provider` (`CamoufoxProvider`)
     - `threadstudio.services.donut_provider` (`DonutProvider`)
     - `threadstudio.services.channel_store` (`ChannelStore`, `SocialChannel`)
     - `threadstudio.services.publisher` (`publish_to_channels`, `PublishRequest`, `PublishChannelResult`)
     - `uploaders/*` (`multi_uploader.py`, `youtube_uploader.py`, `tiktok_uploader.py`)
2. **An toàn khi chạy song song với App Desktop:**
   - **Đồng bộ `channels.json`:** `ChannelStore` tự kiểm tra `mtime` của `user_data/channels.json` trước khi trả danh sách kênh qua API để nhận ngay các kênh mới vừa quét từ App Desktop.
   - **Xung đột Lock Profile Camoufox:** Một profile Camoufox (`user_data/camoufox_profiles/<id>/browser_data/`) chỉ cho phép 1 tiến trình Firefox giữ lock tại một thời điểm. Nếu profile đang mở bên App Desktop, Web Job báo lỗi rõ ràng để người dùng tắt profile bên Desktop trước khi đăng.
3. **Upload Stream & Async Job Queue:**
   - Video upload được stream trực tiếp xuống `user_data/web_uploads/` (không giữ toàn bộ file trong RAM).
   - `POST /api/publish` trả về `202 Accepted` kèm `job_id` ngay lập tức; quá trình đăng bài chạy nền qua `ThreadPoolExecutor` và đẩy log + trạng thái từng kênh theo thời gian thực qua **Server-Sent Events (SSE)**.
   - Trạng thái và lịch sử job được lưu bền vững tại `user_data/web_jobs.json` để người dùng F5 trình duyệt không bị mất danh sách job đang chạy hoặc link kết quả.
4. **Bảo mật Localhost:**
   - Mặc định bind `127.0.0.1:8081`.
   - Không nhận raw file path tùy ý từ client khi publish: client chỉ gửi `upload_id` (đối chiếu trong `user_data/web_uploads/`) hoặc `output_rel_path` (được kiểm tra nằm trong thư mục `output/`).

---

## 2. Cấu trúc Thư mục

```text
social_media_poster/
├── run_web_publisher.py                  # Entrypoint khởi chạy standalone server (8081) + mở browser
├── src/threadstudio/web/
│   ├── __init__.py
│   ├── __main__.py                       # Cho phép chạy `python -m threadstudio.web`
│   ├── upload_store.py                   # Quản lý stream upload, danh sách video output/ và validate path
│   ├── job_manager.py                    # Hàng đợi PublishJob, executor, lưu web_jobs.json & SSE pub/sub
│   └── server.py                         # aiohttp.web app, REST API, SSE & serve static React build
└── web/                                  # Frontend Vite + React + TypeScript
    ├── package.json
    ├── vite.config.ts                    # Dev proxy /api -> http://127.0.0.1:8081
    └── src/
        ├── types/api.ts
        ├── api/client.ts
        ├── components/
        │   ├── VideoPicker.tsx           # Kéo-thả upload (progress) + Quick Pick từ output/ + Preview 9:16
        │   ├── ChannelSelector.tsx       # Lọc theo nền tảng, chọn nhiều kênh, badge hỗ trợ
        │   ├── MetadataForm.tsx          # Title, Description, Tags chip, Visibility, Schedule, Dry-run, Presets
        │   └── JobQueuePanel.tsx         # Danh sách job (Đang chờ / Đang chạy / Đã xong), Live Log & Link kết quả
        └── App.tsx
```

---

## 3. Thiết kế API (`http://127.0.0.1:8081/api/*`)

| Method & Path | Mô tả | Payload / Response |
|---|---|---|
| `GET /api/health` | Kiểm tra server & các `BrowserProvider` đã đăng ký | `{ ok, providers: [...] }` |
| `GET /api/channels` | Lấy danh sách kênh từ `ChannelStore` (auto-reload nếu `channels.json` đổi) | `{ channels: [...], supported_platforms: ["youtube", "tiktok"] }` |
| `GET /api/outputs` | Liệt kê các file `.mp4` đã render sẵn trong `output/` | `{ files: [{ rel_path, name, size_bytes, modified_at, preview_url }] }` |
| `POST /api/uploads` | Stream multipart upload video vào `user_data/web_uploads/` | `{ upload_id, filename, size_bytes, preview_url }` |
| `GET /api/media/preview` | Serve video stream (hỗ trợ HTTP Range) để preview trên trình duyệt | Video bytes (`video/mp4`) |
| `GET /api/jobs` | Lấy toàn bộ danh sách job (mới nhất lên đầu) | `{ jobs: [...] }` |
| `POST /api/publish` | Tạo job đăng bài bất đồng bộ | Body: `{ source_type: "upload" \| "output", source_id, channel_uids[], title, description, keywords[], visibility, publish_at?, dry_run }` → `202 { job }` |
| `POST /api/jobs/{id}/retry` | Tạo job mới để đăng lại chỉ những kênh bị lỗi của job `{id}` | `202 { job }` |
| `GET /api/jobs/events` | SSE stream cập nhật realtime (`job_created`, `job_updated`, `job_log`) | `text/event-stream` |
| `GET /{path:.*}` | Serve static build từ `web/dist/` (SPA fallback về `index.html`) | HTML / JS / CSS |

---

## 4. Thiết kế UX/UI Frontend (React + TypeScript)

1. **Bố cục Studio 2 Cột (Responsive, Dark/Light Theme Toggle):**
   - **Header:** Logo **Threads Studio · Web Publisher**, trạng thái kết nối SSE (`Live`), nút đổi theme Dark/Light, nút `Làm mới kênh`.
   - **Cột Trái (Compose & Publish):**
     - **Video Source:** Chuyển đổi mượt giữa *"Tải video lên"* (kéo-thả file + thanh % upload) và *"Chọn từ thư mục Output"* (danh sách video render sẵn), đi kèm khung **Preview 9:16** và thông số file.
     - **Chọn Nền tảng & Kênh:** Filter chip theo nền tảng (`Tất cả`, `YouTube`, `TikTok`, `Facebook`, `Instagram`, `Threads`), nút chọn nhanh tất cả kênh hợp lệ theo nền tảng, hiển thị `@handle` và profile chủ quản. Nền tảng chưa có uploader được disable kèm nhãn `Chưa hỗ trợ`.
     - **Metadata & Cấu hình:** Title, Description, Hashtag/Keywords chip input, Visibility (`PUBLIC` / `PRIVATE` / `UNLISTED`), Lịch đăng (`publish_at`), toggle `Dry-run`, và **Metadata Presets** (lưu/áp dụng nhanh mẫu tiêu đề & hashtags).
   - **Cột Phải (Hàng đợi Job & Kết quả):**
     - Hiển thị rõ số lượng job **Đang chạy**, **Đang chờ**, **Hoàn tất**.
     - Mỗi Job Card hiển thị tiến độ kênh (`x/y`), trạng thái từng kênh (spinner khi đang chạy, xanh khi xong, đỏ khi lỗi).
     - Khi kênh hoàn tất và có `video_link`, hiển thị ngay **nút mở link tab mới** (`Xem video ↗`) và **nút Copy Link**.
     - Cho phép mở rộng **Live Terminal Log** của từng job và nút **Đăng lại kênh lỗi (Retry)** 1-click.

---

## 5. Kịch bản Kiểm thử (Testing Plan)

1. **Unit & API Tests (Python):**
   - Test `UploadStore` (stream upload, liệt kê `output/`, chặn path traversal).
   - Test `JobManager` (trạng thái `queued` → `running` → `completed`, mock `publish_to_channels` trả về `video_link`, test `retry_failed_channels`, test persist `web_jobs.json`).
   - Test HTTP endpoints với `aiohttp.test_utils` (`/api/health`, `/api/channels`, `/api/uploads`, `/api/publish`, `/api/jobs`).
2. **Frontend Build & Typecheck:**
   - Chạy `npm run build` (`tsc -b && vite build`) đảm bảo 0 lỗi TypeScript và xuất ra `web/dist/`.
3. **End-to-End Smoke Test trên Server thật (`8081`):**
   - Khởi động `run_web_publisher.py` trên port `8081`, kiểm tra `GET /` trả về HTML của React app, `GET /api/channels` trả dữ liệu từ `ChannelStore`, upload video mẫu và trigger `dry_run` job (hoặc mock/verify qua API).

---

## 6. Mở rộng Page 1: Tạo Video Threads & Video Grid Sidecar

### 6.1. Luồng nghiệp vụ End-to-End
1. Topbar có 2 tab điều hướng: **`Tạo Video Threads`** (Page 1) và **`Đăng Video Đa Kênh`** (Page 2).
2. Ở **Page 1**, người dùng dán danh sách link Threads (mỗi dòng 1 link), chọn cấu hình (*Chế độ lấy bình luận*, *Số bình luận*, *Tốc độ đọc*, *Che tên tài khoản*, *Duyệt & sửa từ viết tắt trước khi xuất*), và kéo-thả bố cục trên **Sân khấu `9:16`**.
3. Khi bấm **Tạo Video Đa Luồng**, các job được đẩy vào hàng đợi ở **cột bên phải** (cập nhật real-time qua SSE). Nếu bật *Duyệt trước khi xuất*, job dừng ở trạng thái `awaiting_review` để người dùng mở modal chỉnh sửa lời đọc rồi bấm tiếp tục render.
4. Khi mỗi video hoàn tất, backend tự động ghi **1 file JSON sidecar** (`<tên_video>.json`) nằm cạnh file `.mp4` trong `output/`, lưu metadata (`title`, `description`, `keywords`, `source_url`, `publish_status: "pending"`).
5. **Grid Video Đã Tạo** trên màn hình chỉ hiển thị **Video Preview `9:16`**, tên video, badge trạng thái **`Đang chờ`** / **`Đã đăng`** (đọc từ JSON sidecar, **không hiển thị raw JSON**), và nút **`Đăng bài`** 1-click để chuyển thẳng sang Page 2.

### 6.2. Kiến trúc Headless 100% không phụ thuộc PyQt6 / fluent_blue
- `src/threadstudio/web/card_renderer_pil.py`: Clone bộ vẽ thẻ Threads bằng **pure Pillow (`PIL`)** kết hợp supersampling `2x` + downscale Lanczos (vẽ khung bo góc, avatar tròn/gradient, `@ threads`, chữ tiếng Việt có dấu tự động xuống dòng, ảnh đính kèm và hàng icon tim/bình luận/repost/share) mà không cần `QImage` / `QPainter` / `QGuiApplication`.
- `src/threadstudio/web/headless_pipeline.py`: `HeadlessPipelineManager` điều phối 4 tầng đa luồng bằng pure Python callbacks, tách rời hoàn toàn khỏi `QObject` / `fluent_blue`.

### 6.3. API bổ sung cho Tạo Video & Grid
| Method & Path | Mô tả |
|---|---|
| `POST /api/generate` | Nhận `urls[]` + cấu hình + `layout`, tạo các `VideoJob` và trả `202 { jobs }` |
| `GET /api/generate/jobs` | Lấy danh sách các job tạo video |
| `POST /api/generate/jobs/{job_id}/approve` | Cập nhật `segments` đã duyệt và tiếp tục render MP4 |
| `POST /api/generate/jobs/{job_id}/cancel` | Dừng job tạo video đang chạy |
| `GET /api/generated-videos` | Quét các cặp `.mp4` + `.json` sidecar trong `output/`, trả danh sách cho Video Grid |

### 6.4. Biến môi trường chạy trình duyệt ẩn (`BROWSER_HEADLESS`)
- Hệ thống hỗ trợ biến môi trường `BROWSER_HEADLESS` (hoặc đặt trong file `.env` ở thư mục gốc theo mẫu `.env.example`):
  - `BROWSER_HEADLESS=true` (hoặc `1`, `yes`, `on`): Bắt buộc chạy ẩn mọi phiên trình duyệt Camoufox / Donut khi đăng bài và cào Threads.
  - `BROWSER_HEADLESS=false` (hoặc `0`, `no`, `off`): Hiển thị cửa sổ trình duyệt để quan sát/gỡ lỗi trực tiếp.
  - Không đặt: Đăng bài mặc định `headless=False`, cào Threads mặc định `headless=True`.
