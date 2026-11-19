# Kiến Trúc Standalone Web Studio & Publisher Portal (Port 8081)

Tài liệu này mô tả thiết kế kỹ thuật hoàn chỉnh cho **Threads Studio** — một server độc lập chạy tại cổng `8081`, tách biệt **100% khỏi `PyQt6` và `fluent_blue`**, phục vụ giao diện **React + TypeScript** gồm **4 trang khép kín**:
1. **Tạo Video Threads (Batch Generator):** Dán lô link Threads, tùy chọn 5 công tắc xử lý độc lập (*Che tên*, *Từ điển offline*, *Gemini AI*, *Metadata High CTR*, *Duyệt kịch bản*), hai thanh trượt trộn âm lượng **Nhạc nền (BGM %)** & **Hiệu ứng chuyển cảnh (SFX %)** đồng bộ theo cài đặt mặc định, thanh tóm tắt giọng đọc đang chọn, kéo-thả bố cục `9:16`, theo dõi tiến độ từng bước kèm điều khiển *Tạm dừng / Tiếp tục từ checkpoint / Thử lại bước lỗi / Hủy & Xóa*, xuất video `.mp4` kèm sidecar `.json` và hiển thị Grid thành phẩm.
2. **Đăng Video Đa Kênh (Multi-Platform Publisher):** Upload video & thumbnail (hoặc lấy trực tiếp từ video vừa tạo), bấm nút **Generate (Gemini)** kèm prompt tùy chỉnh để tạo lại bộ *Title / Mô tả / Hashtags High CTR*, chọn kênh YouTube / TikTok, theo dõi hàng đợi real-time và mở nhanh link video sau khi đăng.
3. **Tài Khoản & Profile (Accounts & Browser Profiles Manager):** Quản lý toàn diện kênh MXH & đa Browser Provider (`Camoufox` / `Donut Browser`), quét kênh đa luồng realtime, cấu hình Donut API và đăng nhập phiên Threads ngay trên Web (chi tiết chuyên sâu tại [WEB_ACCOUNTS_PAGE.md](file:///Users/tranhung/programing/mmo/social_media_poster/docs/WEB_ACCOUNTS_PAGE.md)).
4. **Cài Đặt Studio (`SettingsPage.tsx`):** Trung tâm cấu hình tập trung cho **Gemini AI, Đa Luồng & Tăng Tốc Phần Cứng** (`Apple VideoToolbox` trên macOS / `NVIDIA NVENC` trên Windows), **Kho Nguồn Video / BGM / SFX**, và **Phòng Thu Giọng Đọc AI & Nhân Bản Giọng (Clone 3–8s)** kèm nghe thử trực tiếp từng giọng bằng nút loa có cache thông minh.

---

## 1. Mục tiêu & Nguyên tắc Kiến trúc

1. **Tách tiến trình & Không phụ thuộc Qt (`0% PyQt6 / fluent_blue`):**
   - Khởi chạy độc lập qua `python run_web_publisher.py` hoặc `python -m threadstudio.web`.
   - Không import `PyQt6` hay `fluent_blue` ở bất kỳ luồng nào:
     - Vẽ thẻ bình luận Threads bằng **`skia-python` + HarfBuzz** supersampling `2×` (`card_renderer_skia.py`), hỗ trợ đầy đủ **Color Emoji** (`Apple Color Emoji` / `Noto Color Emoji`), text shaping tiếng Việt chuẩn xác và an toàn tuyệt đối trên mọi background worker thread.
     - Điều phối đa tầng tạo video bằng pure Python callbacks, Semaphores theo công đoạn và Checkpoint State Machine (`headless_pipeline.py`).
   - Tái sử dụng tầng dịch vụ core/headless: `AppSettings`, `SettingsService`, `BrowserProvider` (`CamoufoxProvider`, `DonutProvider`), `ChannelStore`, `publish_to_channels()`, `threads_scraper`, `gemini_client`, `text_normalizer`, `metadata_generator`, `TTSRouter`, `ffmpeg_compositor` và `uploaders/*`.
2. **Định danh Chính xác Bài Post Gốc (`Post gốc` luôn hiển thị đầu tiên):**
   - **Tầng Scraper (`threads_scraper.py`):** Thu thập dữ liệu SSR `<script type="application/json">` ưu tiên trước các gói XHR/GraphQL bất đồng bộ; đối chiếu `shortcode` và `@username` của URL sau redirect; lần ngược lên phần tử đầu của `containing_thread` (`is_reply == False`) kể cả khi link gốc là link share của một bình luận con; tự động loại trừ các bài độc lập ở mục *"Related threads"* để không bị lẫn bài ngoài luồng.
   - **Bất biến toàn cục (`ensure_root_first`):** Khóa cứng quy tắc các segment `is_root_post=True` luôn nằm ở vị trí `0` tại mọi điểm chuyển giao (sau khi cào, sau khi duyệt kịch bản, khi vẽ thẻ Skia, khi ghép timeline TTS và khi render FFmpeg).
3. **Kiến trúc AI Thống nhất (`gemini-3.8-flash` + Smart Failover) & High-CTR Metadata Engine:**
   - **Unified Gemini Client (`ai/gemini_client.py`):** Tự động đọc `gemini_api_key` trực tiếp từ `user_data/settings.json` (live reload không cần khởi động lại server) hoặc biến môi trường `GEMINI_API_KEY` trong `.env`. Mặc định ưu tiên model **`gemini-3.8-flash`** (tự động nâng cấp các tên model cũ đã ngừng cấp như `gemini-2.5-flash`), kèm cơ chế chuyển tiếp tự động sang `gemini-3-flash-preview` / `gemini-3.1-flash-lite` khi cụm máy chủ chính bị quá tải (`HTTP 503` / timeout).
   - **Phân tách Rõ Ràng Trạng Thái Thành Công & Cảnh Báo:** Bước AI chỉ hiển thị tích xanh (`status = "done"`) khi gọi AI thành công thật sự; nếu phải lùi về bản dự phòng (offline / heuristic), giao diện hiển thị biểu tượng cảnh báo màu vàng cam (`status = "warning"` `⚠`) kèm nguyên nhân cụ thể.
   - **High-CTR Metadata (`ai/metadata_generator.py`):** Đọc kịch bản thực tế (Bài gốc + Top bình luận) để sinh `title` (`<= 95` ký tự, đánh trúng Curiosity Gap), `description` (có câu hỏi mở kéo tương tác bình luận) và `keywords` (kết hợp thẻ xu hướng & thẻ ngách). Dùng chung cho cả bước tự động trong Pipeline lẫn nút **Generate (Gemini)** trên trang Đăng Video Đa Kênh.
4. **Phối Giọng Nhất Quán Theo Tác Giả, Chống Nghẽn QPS & Phục hồi Đa Nhà Cung Cấp (`tts/router.py`):**
   - **Speaker-Consistent Per Author (`assign_voices` 2-pass):** Ở chế độ `random`, mọi đoạn thuộc cùng một tài khoản Threads (bài gốc và các bình luận của chính tác giả đó) dùng chung 1 giọng đọc ổn định xuyên suốt video; các tác giả khác được phân giọng riêng nhất quán. Ở chế độ `single`, toàn bộ video dùng cố định 1 giọng đầu tiên trong danh sách đã chọn.
   - **Global Rate-Limiter & Pacing:** Giới hạn số kết nối đồng thời tới `sami_text_to_speech` của CapCut trên toàn server kèm giãn nhịp khởi tạo giữa các request để tránh lỗi `err_code: 40200011 (ExceededQPSQuota)` khi chạy lô 30–50 video.
   - **Exponential Backoff + Cross-Provider Fallback:** Khi chạm giới hạn QPS hoặc lỗi mạng tạm thời, tự động retry với thời gian chờ tăng dần kèm jitter; nếu CapCut vẫn từ chối, tự động chuyển đoạn đó sang giọng **Microsoft Edge Neural TTS** cùng giới tính (`vi-VN-NamMinhNeural` / `vi-VN-HoaiMyNeural`) thay vì gọi lặp vào endpoint đang khóa.
   - **Error Sanitizer:** Chuẩn hóa mọi lỗi TTS thành câu tiếng Việt ngắn gọn, không tràn chuỗi JSON nội bộ ra thẻ giao diện.
5. **Tăng Tốc Phần Cứng Đa Nền Tảng (`render/ffmpeg_compositor.py`):**
   - **Tự nhận diện Encoder theo OS (`detect_hardware_encoder()`, `resolve_video_encoder_args()`):** Trên macOS (`darwin`), tự động ưu tiên **`Apple VideoToolbox` (`h264_videotoolbox`)** với `-q:v 65 -profile:v high -pix_fmt yuv420p` khi bật tăng tốc phần cứng; trên Windows/Linux, ưu tiên **`NVIDIA NVENC` (`h264_nvenc`)** và tự fallback an toàn về CPU `libx264` nếu không khả dụng.
6. **Checkpoint Resume, Tạm Dừng, Thử Lại & Lưu Bền Hàng Đợi (`web_gen_jobs.json` + `web_jobs.json`):**
   - **Lưu trữ bền vững cả 2 hàng đợi:** Lịch sử đăng bài lưu tại `user_data/web_jobs.json`, và hàng đợi tạo video lưu tại `user_data/web_gen_jobs.json`. Nếu khởi động lại server khi đang chạy dở lô lớn, các job đang chạy tự động chuyển sang trạng thái **`paused` (`Đã tạm dừng`)** giữ nguyên toàn bộ kết quả trung gian trên đĩa.
   - **Stage-Aware Checkpoint Resume:** Khi bấm **Tiếp tục (`Resume`)** hoặc **Thử lại bước lỗi (`Retry`)**, hệ thống bỏ qua mọi bước đã hoàn tất (`✓` Cào bài, Từ điển offline, Gemini AI, Metadata High CTR), tái sử dụng ngay các file `audio/*.wav` hợp lệ đã đọc xong trên đĩa (`0ms`), và chỉ thực thi nối tiếp từ đúng công đoạn bị dừng/lỗi. Hỗ trợ thêm tùy chọn **Chạy lại từ đầu (`from_scratch=true`)** khi người dùng muốn làm mới hoàn toàn.
   - **Ngắt an toàn tiến trình đang chạy (Cooperative Pause/Cancel + FFmpeg Subprocess Kill):** Bấm **Tạm dừng** hoặc **Hủy** sẽ dừng ngay vòng lặp đọc TTS và ngắt tức thì tiến trình con `ffmpeg` (`Popen.terminate()`), xóa file `.mp4` ghi dở để giải phóng CPU/GPU ngay lập tức.
7. **Sidecar JSON, Lịch phát hành & Đồng bộ Thumbnail Cover Art cho từng Video tạo ra:**
   - Mỗi video sinh xong tạo cặp `<slug>.mp4` + `<slug>.json` trong `output/` (cùng các file chẩn đoán nội bộ như `content.json`, `translation.json`, `ai-metadata.json`, `timeline.json`).
   - File `<slug>.json` lưu metadata High CTR (`title`, `description`, `keywords`, `source_url`, `publish_status: "pending" | "publishing" | "scheduled" | "published"`, `scheduled_at`, `published_links`, và tùy chọn `selected_thumbnail_id`) — tự đồng bộ hai chiều khi người dùng bấm nút **Generate (Gemini)**, chọn ảnh bìa ở Page 2, lên lịch đăng hoặc khi đăng bài hoàn tất.
   - **Tự động đối soát lịch đăng (`Scheduled -> Published`):** Nếu job đăng bài có `publish_at` ở tương lai, sidecar chuyển sang `publish_status = "scheduled"` kèm `scheduled_at`. Khi thời gian hiện tại vượt qua `scheduled_at`, cả bộ đọc on-read (`list_generated_videos`) lẫn tác vụ nền 15 giây trên server (`reconcile_scheduled_videos`) tự động nâng trạng thái sang `"published"` và đẩy sự kiện SSE cập nhật ngay lên giao diện.
8. **Dynamic `9:16` Layout Solver & Collision-Push (`sub_auto_adjust` — Đồng bộ UI & FFmpeg):**
   - Áp dụng chung một quy tắc hình học chuẩn hóa trên khung `9:16` (`1080x1920`) giữa **Sân Khấu Kéo-Thả** (`StageCanvasEditor.tsx`) và **Bộ ghép FFmpeg** (`core/models.py` + `render/ffmpeg_compositor.py`):
     - **Ưu tiên 1 — Thẻ bình luận không vượt biên màn hình:** Giữ `(card_x_pct, card_y_pct)` làm tâm ưu tiên nhưng kẹp chặt trong lề an toàn (`left`, `right`, `top`, `bottom`). Khi gặp bài gốc có ảnh đính kèm hoặc bình luận dài chạm đỉnh màn hình, đỉnh thẻ khóa tại lề trên an toàn và phần thân mở rộng đẩy xuống dưới (nếu chiều cao tự nhiên vượt khung an toàn sẽ tự thu phóng tỷ lệ để không bao giờ tràn màn hình).
     - **Ưu tiên 2 — Tự động tinh chỉnh Video phụ theo va chạm (`sub_auto_adjust = true`, Kiểu 1):** Khi thẻ bình luận ngắn không chạm Video phụ, Video phụ giữ nguyên tọa độ `(sub_x_pct, sub_y_pct)` đã đặt. Chỉ khi đáy thẻ bình luận mở rộng đè xuống vùng Video phụ (`card_bottom + gap > desired_sub_top`), Video phụ tự động trượt xuống dính sát dưới đáy thẻ bình luận (kèm kẹp biên dưới để không lọt khỏi khung hình).
     - **Đồng bộ theo từng phân đoạn thời gian (`per-segment timeline`) trong FFmpeg:** `_build_compositor_filter_graph()` đọc kích thước thực tế từng file PNG thẻ đã vẽ (`00_root.png`, `01_cmt_01.png`...), giải tọa độ từng đoạn và sinh biểu thức thời gian `y='if(lt(t,...), ...)'` cho lớp overlay Video phụ để thành phẩm MP4 khớp 100% với Sân Khấu.
9. **Hệ thống Cảnh Báo Đăng Bài Đa Năng (`Generic ChannelWarning[] Pipeline`):**
   - Tách biệt hoàn toàn trạng thái **Thành công nhưng có cảnh báo (`status = "success"`, `warnings: ChannelWarning[]`)** khỏi trạng thái lỗi kỹ thuật (`error`) để giữ nguyên link video vừa đăng và tránh upload trùng khi bấm *Đăng lại kênh lỗi*.
   - Mỗi phần tử `ChannelWarning` chuẩn hóa gồm `{ code, badge, message, scope: "job" | "channel" }`, cho phép một lần đăng chứa đồng thời nhiều cảnh báo và mở rộng thêm cảnh báo mới cho YouTube / TikTok / Facebook mà không cần sửa cấu trúc UI:
     - **Trên Bảng Hàng Đợi (`JobQueuePanel.tsx`):** Tự đổi badge header thẻ Job sang màu vàng hổ phách (`⚠ Hoàn tất · N cảnh báo`), gắn pill `w.badge` và khung giải thích `w.message` nổi bật ngay dưới từng kênh bị ảnh hưởng.
     - **Trên Vùng Thông Báo Nổi (`App.tsx` Toast Stack):** Đẩy thông báo vàng tức thì khi job hoàn tất kèm cơ chế tạm hoãn tự đóng khi người dùng đang đặt tiêu điểm bàn phím (`focus`) trong thông báo.
     - **Đồng bộ Trạng Thái Kênh (`scope = "channel"`):** Các cảnh báo cấp tài khoản (như `yt_thumb_phone_verify` khi gặp popup yêu cầu xác minh SĐT để mở Custom Thumbnail) tự động lưu vào `channels.json`, hiển thị sẵn pill cảnh báo trên thẻ Kênh ở Bước 2 (`ChannelSelector.tsx`) và Bảng Kênh ở Page 3 (`AccountsPage.tsx`), đồng thời tự gỡ ngay khi lần đăng kế tiếp gắn thumbnail thành công (hoặc gỡ thủ công qua API).

---

## 2. Biến Môi Trường & Cấu Hình (`.env` & `user_data/settings.json`)

Server tự động nạp file `.env` tại thư mục gốc dự án và đồng bộ nóng với `user_data/settings.json`:

| Biến / Cấu hình | Giá trị nhận | Hành vi |
|---|---|---|
| `BROWSER_HEADLESS` *(hoặc `HEADLESS`)* | `true`, `1`, `yes`, `on` | Chạy ẩn toàn bộ trình duyệt Camoufox / Donut cho mọi tác vụ (`Start` profile, `Quét Kênh`, `Đăng bài`, `Cào Threads`) |
| `BROWSER_HEADLESS` | `false`, `0`, `no`, `off` | Luôn mở cửa sổ trình duyệt hiển thị trực quan để đăng nhập / theo dõi / gỡ lỗi |
| `GEMINI_API_KEY` *(hoặc `gemini_api_key` trong `settings.json`)* | Chuỗi khóa API Google AI Studio | Kích hoạt chuẩn hóa từ viết tắt bằng AI, OCR ảnh đính kèm và tạo Metadata High CTR |
| `GEMINI_MODEL` *(hoặc `gemini_model` trong `settings.json`)* | Mặc định `gemini-3.8-flash` | Model chính xử lý ngôn ngữ & Vision OCR (kèm failover tự động khi quá tải `503`) |

Các tham số dòng lệnh của `run_web_publisher.py`:
- `--host` (mặc định `127.0.0.1`)
- `--port` (mặc định `8081`)
- `--no-browser` (không tự mở tab trình duyệt khi khởi động server)

---

## 3. Cấu trúc Thư mục

```text
social_media_poster/
├── .env.example                              # Mẫu cấu hình BROWSER_HEADLESS & GEMINI_API_KEY
├── run_web_publisher.py                      # Entrypoint khởi chạy standalone server (8081)
├── docs/
│   ├── ACCOUNTS_AND_PUBLISHING_ARCHITECTURE.md
│   ├── WEB_PUBLISHER_PORTAL.md               # Tài liệu kiến trúc Web Portal tổng thể (file này)
│   └── WEB_ACCOUNTS_PAGE.md                  # Đặc tả chi tiết Page 3: Tài Khoản & Browser Profiles
├── src/threadstudio/
│   ├── ai/
│   │   ├── gemini_client.py                  # Unified Gemini JSON client (gemini-3.8-flash + failover)
│   │   ├── metadata_generator.py             # Bộ sinh Title, Mô tả & Hashtags High CTR đa ngữ cảnh
│   │   └── text_normalizer.py                # Bộ bung từ viết tắt 2 lớp độc lập (Offline & Gemini AI)
│   ├── tts/
│   │   └── router.py                         # TTSRouter kèm Global QPS Limiter, WAV Cache & Edge Fallback
│   ├── render/
│   │   └── ffmpeg_compositor.py              # Ghép 1080x1920 MP4 (VideoToolbox/NVENC/libx264) hỗ trợ ngắt tức thì
│   └── web/
│       ├── __init__.py
│       ├── __main__.py                       # Cho phép chạy `python -m threadstudio.web`
│       ├── account_manager.py                # Quản lý Browser Profiles, Quét Kênh đa luồng & Donut/Threads config
│       ├── card_renderer_skia.py             # Bộ vẽ thẻ Threads bằng skia-python + HarfBuzz (Color Emoji, 2x, root-first)
│       ├── settings_service.py               # CRUD settings, test Gemini, danh mục giọng, cache preview WAV & clone upload
│       ├── headless_pipeline.py              # Bộ điều phối đa tầng hỗ trợ Checkpoint Resume, Pause & Cancel
│       ├── generation_manager.py             # Quản lý vòng đời job tạo video, lưu web_gen_jobs.json & sidecar .json
│       ├── upload_store.py                   # Stream upload video/thumbnail, quét output/ & chặn path traversal
│       ├── job_manager.py                    # Hàng đợi PublishJob, lưu web_jobs.json, Smart Retry & SSE pub/sub
│       └── server.py                         # aiohttp.web server, REST API, SSE & serve static React SPA
├── tests/
│   └── test_web_publisher.py                 # Bộ unit & API integration tests toàn diện
└── web/                                      # Frontend Vite + React 19 + TypeScript
    ├── package.json
    ├── vite.config.ts                        # Dev proxy /api -> http://127.0.0.1:8081
    └── src/
        ├── types/api.ts                      # Kiểu dữ liệu TypeScript đồng bộ với Backend DTOs
        ├── api/client.ts                     # Fetch/XHR upload progress & API wrappers
        ├── styles/app.css                    # Design tokens Dark/Light, Stepper, Gemini Bar, Stage 9:16
        ├── components/
        │   ├── ThreadsGeneratorPage.tsx      # Page 1: Dán lô link + 5 công tắc + BGM/SFX sliders + Sân khấu + Grid
        │   ├── StageCanvasEditor.tsx         # Sân khấu Thẻ bình luận & Video phụ
        │   ├── GeneratedVideosGrid.tsx       # Grid preview video đã tạo (ẩn JSON, chuyển sang Đăng bài 1-click)
        │   ├── ScriptReviewModal.tsx         # Modal duyệt & sửa từ viết tắt trước khi xuất MP4
        │   ├── GeminiIcon.tsx                # Biểu tượng sao 4 cánh Gemini gradient dùng chung
        │   ├── VideoPicker.tsx               # Page 2 - Bước 1: Kéo-thả upload video hoặc chọn từ output/
        │   ├── ChannelSelector.tsx           # Page 2 - Bước 2: Lọc nền tảng & chọn nhiều kênh MXH (kèm Avatar)
        │   ├── MetadataForm.tsx              # Page 2 - Bước 3: Preview 9:16, Nút Generate (Gemini) + Prompt, Thumbnail
        │   ├── AccountsPage.tsx              # Page 3: Bảng Kênh MXH, Quản lý Browser Profiles & Live Scan Console
        │   ├── AccountModals.tsx             # Các Modal native <dialog> cho Quét kênh, Tạo profile, Donut API...
        │   ├── SettingsPage.tsx              # Page 4: Gemini AI + Đa Luồng/Tăng tốc, Kho Media & BGM/SFX, Phòng Thu Giọng & Clone
        │   ├── ChannelAvatar.tsx             # Avatar kênh tròn chống chặn Referer + fallback chữ cái đầu
        │   └── JobQueuePanel.tsx             # Cột phải: Stepper trực quan, Tạm dừng/Tiếp tục/Thử lại/Xóa & Batch Bar
        └── App.tsx                           # Topbar 4 Page, đồng bộ Settings/Page 1, kết nối SSE realtime & quản lý state
```

---

## 4. Đặc tả API (`http://127.0.0.1:8081/api/*`)

| Method & Path | Mô tả | Payload / Response chính |
|---|---|---|
| `GET /api/health` | Trạng thái server, providers, `browser_headless` & `ai_configured` | `{ ok, providers, supported_platforms, browser_headless, ai_configured }` |
| `GET /api/settings` | Cấu hình Studio đầy đủ (AI, Voice, Media stats, Performance & OS HW Encoder) | `{ ai, voice, media, performance }` |
| `PUT /api/settings` | Cập nhật & ghi nóng vào `user_data/settings.json` (lọc `vieneu:*` nếu không khả dụng) | `{ ai, voice, media, performance }` |
| `POST /api/settings/test-gemini` | Kiểm tra kết nối trực tiếp tới Gemini API theo key & model chỉ định | `{ ok, model, message }` |
| `POST /api/settings/clone-sample` | Upload file âm thanh mẫu 3–8s cho VieNeu-TTS Instant Clone | `201 { filename, path, size_bytes }` |
| `GET /api/voices` | Danh sách giọng CapCut, Microsoft Edge & VieNeu-TTS kèm `vieneu_installed` | `{ voices, vieneu_installed }` |
| `POST /api/voices/preview` | Sinh/phát lại WAV nghe thử giọng đọc (cache SHA-256, header `X-Preview-Cache: hit\|miss`) | `audio/wav` |
| `GET /api/accounts/settings` | Cấu hình Browser Engine, Donut API & danh sách Scanners | `{ browser_provider, browser_headless, providers, donut_api_host, has_donut_api_key, scanners }` |
| `PUT /api/accounts/settings` | Cập nhật `browser_provider`, `donut_api_host`, `donut_api_key` | `{ settings, profiles_snapshot }` |
| `GET /api/profiles` | Liệt kê profiles của provider kèm map tên profile toàn cục | `{ provider_id, online, error, profiles, all_profile_names }` |
| `POST /api/profiles` | Tạo profile Camoufox mới (hỗ trợ chuẩn hóa proxy thông minh) | `201 { profile }` |
| `POST /api/profiles/{id}/start` | Bật profile (theo `BROWSER_HEADLESS` `.env`, hỗ trợ `open_url`) | `{ ok, profile, opened_url }` |
| `POST /api/profiles/{id}/kill` | Tắt profile đang chạy | `{ ok, profile }` |
| `DELETE /api/profiles/{id}` | Xóa profile Camoufox (`?delete_channels=1` xóa kèm kênh) | `{ ok, removed_channels }` |
| `POST /api/profiles/threads-login` | Khởi tạo/mở profile `threads` tới trang đăng nhập Threads | `{ ok, profile, message }` |
| `GET /api/channels` | Danh sách kênh từ `ChannelStore` (kèm `quota_exhausted` 24h & `warnings[]`) | `{ channels, supported_platforms }` |
| `POST /api/channels` | Thêm hoặc cập nhật kênh MXH thủ công | `201 { channel }` |
| `DELETE /api/channels/{uid}` | Xóa 1 kênh khỏi `channels.json` | `{ ok: true }` |
| `POST /api/channels/bulk-delete` | Xóa hàng loạt nhiều kênh theo `uids` | `{ ok: true, removed }` |
| `POST /api/channels/{uid}/clear-quota` | Gỡ thủ công cờ giới hạn upload 24h của kênh | `{ ok: true, channel }` |
| `POST /api/channels/{uid}/clear-warning` | Gỡ thủ công cảnh báo cấp kênh (`{"code": "..."}` hoặc toàn bộ) | `{ ok: true, channel }` |
| `POST /api/channels/scan` | Khởi chạy lô quét kênh đa luồng (`1–8` workers) | `202 { scan }` |
| `GET /api/channels/scan` | Trạng thái lô quét kênh hiện tại / gần nhất | `{ scan }` |
| `GET /api/outputs` | Liệt kê file `.mp4` có sẵn trong `output/` | `{ files: [StoredVideo] }` |
| `GET /api/outputs/thumbnails` | Lấy ảnh Threads (Post gốc trước, sau đó các comment `enabled`) | `{ thumbnails: [StoredThumbnail] }` |
| `POST /api/uploads` | Stream multipart upload video vào `user_data/web_uploads/` | `201 { upload_id, filename, size_bytes, video }` |
| `GET /api/media/preview` | Stream video preview (hỗ trợ HTTP Range cho `<video>`) | `video/mp4` |
| `POST /api/thumbnails` | Stream multipart upload ảnh bìa (`.png`, `.jpg`, `.webp`) | `201 { thumbnail }` |
| `GET /api/thumbnails/preview` | Xem ảnh thumbnail theo `thumbnail_id` | Image file |
| `POST /api/generate` | Tạo lô job sinh video kèm 5 cờ xử lý & `layout` | `202 { jobs: [GenerationJob] }` |
| `GET /api/generate/jobs` | Danh sách các job tạo video (đồng bộ bền vững với `web_gen_jobs.json`) | `{ jobs: [GenerationJob] }` |
| `GET /api/generate/jobs/{id}` | Chi tiết trạng thái, `steps` & `logs` của 1 job tạo video | `{ job: GenerationJob }` |
| `POST /api/generate/jobs/{id}/approve` | Duyệt/sửa `segments` ở trạng thái chờ duyệt để xuất tiếp MP4 | `{ job: GenerationJob }` |
| `POST /api/generate/jobs/{id}/pause` | Tạm dừng an toàn job đang chạy/chờ, bảo toàn các bước đã xong | `{ job: GenerationJob }` |
| `POST /api/generate/jobs/{id}/resume` | Chạy nối tiếp từ checkpoint bị dừng/lỗi (`{"from_scratch": true}` để chạy mới từ đầu) | `{ job: GenerationJob }` |
| `POST /api/generate/jobs/{id}/cancel` | Hủy job đang chạy/tạm dừng (ngắt tức thì cả tiến trình `ffmpeg`) | `{ job: GenerationJob }` |
| `DELETE /api/generate/jobs/{id}` | Xóa thẻ job khỏi danh sách hàng đợi (giữ nguyên `.mp4` thành phẩm) | `{ ok: true, job_id }` |
| `POST /api/generate/jobs/batch` | Thao tác hàng loạt (`retry_failed`, `pause_all`, `resume_paused`, `clear_finished`) | `{ ok: true, affected, jobs }` |
| `POST /api/ai/generate-metadata` | Sinh/tạo lại `Title`, `Mô tả`, `Hashtags` High CTR theo kịch bản & prompt riêng | `{ metadata: GeneratedMetadataDTO }` |
| `GET /api/generated-videos` | Quét các cặp `.mp4` + `.json` sidecar (tự đối soát lịch quá giờ) kèm `thumbnail_url` & `scheduled_at` cho Video Grid | `{ videos: [GeneratedVideoItem] }` |
| `DELETE /api/generated-videos` | Xóa video & toàn bộ thư mục dự án con cấp 1 (`output/threads-*/`), gỡ job liên quan khỏi hàng đợi (chặn `409` nếu đang upload) | `{ ok: true, video_rel_path, deleted_project_dir, deleted_job_id }` |
| `PUT /api/generated-videos/thumbnail` | Lưu lựa chọn `thumbnail_id` (hoặc bỏ chọn `""`) vào sidecar `.json` của video output | `{ ok: true, selected_thumbnail_id, thumbnail_url }` |
| `GET /api/jobs` | Danh sách lịch sử & hàng đợi job đăng bài | `{ jobs: [PublishJob] }` |
| `POST /api/publish` | Tạo job đăng bài bất đồng bộ | `202 { job: PublishJob }` |
| `POST /api/jobs/{id}/retry` | Smart Retry kênh lỗi (`?include_quota=1` để ép thử lại kênh hết lượt) | `202 { job: PublishJob }` |
| `GET /api/jobs/events` | Luồng SSE realtime (`snapshot`, `job_*`, `gen_job_*`, `gen_jobs_snapshot`, `generated_videos_updated`, `channels_updated`, `profiles_updated`, `scan_updated`) | `text/event-stream` |
| `GET /{tail:.*}` | Serve static build từ `web/dist/` (SPA fallback về `index.html`) | HTML / JS / CSS |

---

## 5. Thiết kế UX/UI trên 4 Page

### 5.1. Thanh điều hướng (Topbar) & Hàng Đợi Đa Năng (`JobQueuePanel`)
- **Topbar:** Chuyển nhanh giữa **`Tạo Video Threads`** (có badge số video chờ đăng), **`Đăng Video Đa Kênh`**, **`Tài Khoản & Profile`** và **`Cài Đặt`**, đèn kết nối SSE (`Live Queue`) và nút đổi giao diện `Dark / Light`.
- **Thanh thao tác Lô trên Header Hàng Đợi (`Batch Queue Actions`):**
  - Khi chạy lô lớn (20–50 video), tự động hiển thị các nút nhanh theo ngữ cảnh: **`↻ Thử lại lỗi (N)`**, **`▶ Tiếp tục (N)`**, **`⏸ Tạm dừng lô (N)`** và **`🧹 Dọn đã xong (N)`**.
- **Theo dõi từng bước & Điều khiển từng Item Tạo Video:**
  - Hiển thị danh sách bước trực quan (`Cào bài & bình luận` → `Từ điển offline` → `Gemini AI` → `Duyệt kịch bản` → `Metadata High CTR` → `Giọng đọc AI (1/N... N/N)` → `Ghép MP4`) với biểu tượng phân biệt rõ `✓ Hoàn tất`, `⟳ Đang chạy`, `⚠ Cảnh báo dự phòng`, `⏱ Tạm dừng/Chờ`, `! Lỗi` và `⊖ Đã tắt`, kèm khung `Xem log` chi tiết.
  - Đầy đủ nút điều khiển theo từng trạng thái:
    - *Đang chạy / Đang chờ:* **`⏸ Tạm dừng`** · **`✕ Hủy`**
    - *Đã tạm dừng (`paused`):* **`▶ Tiếp tục`** · **`✕ Hủy`** · **`🗑 Xóa`**
    - *Bị lỗi (`failed`):* **`↻ Thử lại bước lỗi`** · **`⟲ Chạy lại mới`** · **`🗑 Xóa`**
    - *Chờ duyệt (`awaiting_review`):* **`✎ Duyệt & Sửa`** · **`⏸ Tạm dừng`** · **`✕ Hủy`**
    - *Đã hủy / Hoàn tất:* **`↻ Chạy lại`** *(khi đã hủy)* · **`🗑 Xóa khỏi hàng đợi`**
- **Theo dõi Job Đăng Bài & Hiển thị Đa Cảnh Báo (`PublishJob` + `ChannelWarning[]`):**
  - Tự động phân biệt rõ 4 nhóm kết quả trên thẻ Job: **Hoàn tất sạch (`✓ Hoàn tất`)**, **Hoàn tất kèm cảnh báo (`⚠ Hoàn tất · N cảnh báo`)**, **Giới hạn lượt ngày (`⚠ Đã hết lượt upload`)**, và **Lỗi kỹ thuật (`! Thất bại` / `Xong một phần`)**.
  - Với các kênh đăng thành công nhưng có `warnings[]` (ví dụ chưa xác minh SĐT để bật Custom Thumbnail trên YouTube), dòng kênh giữ nguyên nút **Xem video** + **Copy link**, hiển thị pill vàng theo `badge` và khung callout chi tiết theo `message`.

### 5.2. Page 1 — `Tạo Video Threads`
- **Bố cục 2 cột trên cùng cao bằng nhau (`Equal-Height 50/50 Split`):**
  - Card 1 (`Nhập Link Threads`) và Card 2 (`Sân Khấu`) luôn giãn bằng chiều cao nhau trên màn hình desktop (`align-items: stretch`); vùng `<textarea>` nhập danh sách link/script tự mở rộng (`flex: 1`) lấp đầy khoảng trống còn lại, trong khi vùng điều khiển dưới sân khấu giữ `min-height` ổn định để chuyển tab không gây giật layout.
- **Cột cấu hình, Trộn Âm Thanh (BGM/SFX) & 5 Công tắc xử lý (lưu `localStorage`):**
  1. `[ ] Che tên tài khoản` *(Mặc định: Tắt)*
  2. `[x] Sửa từ viết tắt tự động (dùng từ điển offline)` *(Mặc định: Bật)*
  3. `[x] Sửa từ viết tắt bằng AI (dùng Gemini API)` *(Mặc định: Bật)*
  4. `[x] Tạo metadata High CTR` *(Mặc định: Bật)*
  5. `[ ] Duyệt kịch bản` *(Mặc định: Tắt — đặt cuối danh sách để bấm 1 click chạy tự động ra thẳng MP4 + Metadata High CTR)*
  - **Slider Nhạc nền (BGM %), Hiệu ứng chuyển cảnh (SFX %) & Tốc độ đọc:** Hai thanh trượt điều chỉnh trực tiếp `bgm_volume_pct` / `sfx_volume_pct` (`0–100%`, hỗ trợ đặt `0%` để tắt hẳn cho lô hiện tại), nút **`Theo cài đặt`** khôi phục theo cấu hình gốc, và tự động reset override `localStorage` (`ts_web_audio_mix_v1`, `ts_web_voice_speed_v1`) mỗi khi lưu ở trang Cài Đặt.
  - **Thanh tóm tắt giọng đọc (`.voice-summary-bar`):** Hiển thị bộ giọng đọc & chế độ phối giọng đang kích hoạt, bấm vào để mở nhanh sang Page 4 (`Cài Đặt`).
- **Sân Khấu `9:16` Kéo-Thả Dynamic (`StageCanvasEditor`):**
  - Đo chiều cao thực tế của thẻ trên sân khấu bằng `ResizeObserver`, kẹp biên an toàn 4 cạnh màn hình (chạm đỉnh tự mở rộng đẩy xuống dưới).
  - Tab **Video phụ** tích hợp công tắc **`[x] Tự động tinh chỉnh`** (`sub_auto_adjust`, mặc định Bật — Kiểu 1: giữ nguyên vị trí Video phụ khi thẻ ngắn, tự động trượt xuống và dính sát dưới đáy thẻ bình luận khi thẻ mở rộng va chạm), kèm nút thử nhanh thẻ dài ngay trên sân khấu và đồng bộ 100% xuống FFmpeg khi xuất MP4.
- **Grid `Video Đã Tạo` (`GeneratedVideosGrid`):**
  - **Thứ tự bộ lọc:** Mặc định mở **`Đang chờ`**, tiếp theo là **`Lên lịch`** (hiển thị badge kèm giờ phát hành dự kiến, tự chuyển sang `Đã đăng` khi qua giờ), **`Đã đăng`**, cuối cùng là **`Tất cả`**.
  - **Cover Art từ Thumbnail & Click-to-Play:** Hiển thị ảnh bìa từ thumbnail đã chọn của video (hoặc mặc định lấy ảnh đầu tiên cào từ bài Threads gốc); nếu bài Threads không có ảnh nào thì fallback hiển thị thẻ `<video>` trực tiếp. Click vào card sẽ phát video (chỉ 1 trình phát hoạt động tại một thời điểm).
  - **Overlay thông tin `absolute bottom` + Black Gradient & Xóa dự án an toàn:** Toàn bộ thông tin (`Title`, thời lượng/dung lượng, giờ lên lịch/trạng thái đăng, nút `Đăng bài` 1-click & link xem bài) nằm gọn dưới đáy bên trong khung `9:16` trên nền dải gradient đen chuyển sắc mượt (`oklab`), tự động ẩn đi khi video đang phát để không che thanh điều khiển `<video controls>`. Góc trên bên phải mỗi thẻ có nút xóa (`🗑`) kèm xác nhận inline 2 bước (hỗ trợ `Shift + Click` xóa nhanh) để xóa sạch cả video lẫn thư mục dự án `output/threads-.../`.

### 5.3. Page 2 — `Đăng Video Đa Kênh`
- **Tự động nạp Sidecar Metadata:** Chọn video từ `output/` (dù từ Grid Page 1 hay danh sách `VideoPicker`) đều tự động điền sẵn `Tiêu đề`, `Mô tả`, `Hashtags` High CTR và hàng ngang ảnh Thumbnail từ bài Threads (ảnh Post gốc ưu tiên đầu tiên).
- **Nút `Generate` (kèm biểu tượng sao Gemini) bên phải nút `Lưu mẫu`:**
  - Bấm vào xổ thanh nhập Prompt tùy chỉnh ngay dưới header Bước 3 (*để trống dùng công thức High CTR mặc định, hoặc nhập yêu cầu phong cách riêng rồi nhấn Enter / bấm Tạo High CTR*).
  - Đọc lại toàn bộ kịch bản gốc của video (hoặc ngữ cảnh nháp của video upload lẻ) để sinh lại `Title`, `Mô tả`, `Hashtags` và tự động lưu cập nhật ngược vào file sidecar `<slug>.json`.

### 5.4. Page 3 — `Tài Khoản & Profile` (Full-Width Workspace)
- Bảng Kênh MXH đa nền tảng, Quét Kênh Đa Luồng (`1–8` workers) kèm Live Scan Console, và quản lý `Camoufox` / `Donut Browser` profiles.

### 5.5. Page 4 — `Cài Đặt` (`SettingsPage.tsx`)
Bố cục 2 hàng cân đối (`align-items: stretch` cho hàng trên, full-width cho hàng dưới):
- **Thẻ 1 — Gemini AI, Đa Luồng & Tăng Tốc:**
  - Quản lý `GEMINI_API_KEY` (nhập/ẩn/xóa key lưu tại `user_data/settings.json`), chọn model (`gemini-3.8-flash`...) và nút **Kiểm tra kết nối Gemini**.
  - Khung **Đa Luồng Xử Lý & Tăng Tốc Phần Cứng** tích hợp ngay bên dưới (lưới `2×2` chỉnh `Luồng Cào Threads`, `Luồng Gemini AI`, `Luồng Voice TTS`, `Luồng Ghép FFmpeg`, ô `Thư mục lưu Video xuất ra`, badge trạng thái encoder và công tắc tăng tốc phần cứng tự thích ứng hệ điều hành: **`Apple VideoToolbox (h264_videotoolbox)`** trên macOS hoặc **`NVIDIA NVENC (h264_nvenc)`** trên Windows).
- **Thẻ 2 — Kho Nguồn Video, Nhạc Nền & SFX:**
  - Thiết lập 4 thư mục nguồn (*Video nền 9:16*, *Video phụ*, *Nhạc nền BGM*, *Hiệu ứng SFX*) kèm badge đếm số file hợp lệ và hai ô mặc định **`Nhạc nền mặc định (%)`** / **`SFX mặc định (%)`** *(tùy chọn khung `sub_fit` chỉ giữ tại Sân Khấu ở Page 1)*.
- **Thẻ 3 — Phòng Thu Giọng Đọc AI & Nhân Bản Giọng (Clone 3–8s):**
  - Chọn chế độ phối giọng (**`random`** giữ nhất quán cùng 1 giọng cho từng tác giả Threads hoặc **`single`** cố định 1 giọng cho toàn video) và tốc độ đọc mặc định.
  - Cấu hình & upload file mẫu **VieNeu-TTS Instant Clone** (tự động khóa checkbox và nút loa nhóm VieNeu khi chưa cài SDK `vieneu` / chưa cấu hình HTTP Server, đồng thời lọc bỏ `vieneu:*` không khả dụng khi lưu).
  - Danh sách chọn nhiều giọng đọc có tìm kiếm, nút chọn nhanh (*Mặc định*, *Chỉ giọng Nữ*, *Chỉ giọng Nam*), ô nhập **Câu thoại nghe thử** ngay dưới ô tìm kiếm và **nút loa nghe thử trực tiếp trên từng giọng** kết hợp cache 2 tầng (WAV SHA-256 `voice_previews/pv_<hash>.wav` qua header `X-Preview-Cache: hit|miss` và blob URL ở trình duyệt).

---

## 6. Hướng dẫn Khởi chạy & Kiểm thử

```bash
# 1. Khởi chạy Web Portal (tự mở trình duyệt tại http://127.0.0.1:8081)
.venv/bin/python run_web_publisher.py

# 2. Build lại Frontend khi sửa giao diện React
cd web && npm run build

# 3. Chạy toàn bộ bộ kiểm thử tự động (Unit + API Integration)
.venv/bin/python -m unittest discover -s tests -v
```
