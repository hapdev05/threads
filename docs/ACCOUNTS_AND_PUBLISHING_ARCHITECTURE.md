# Kiến Trúc Quản Lý Tài Khoản, Đa Browser Provider & Đăng Bài Đa Kênh

Tài liệu này tổng hợp toàn bộ kiến trúc và các tính năng đã triển khai cho hệ thống **Quản Lý Tài Khoản**, **Đa Browser Provider** (Camoufox & Donut Browser), **Cào Threads**, **Quét Kênh**, và **Đăng Bài Đa Nền Tảng** trong **Threads Studio Pro**.

---

## 1. Kiến trúc tổng thể & Nguyên tắc thiết kế

1. **Tách biệt 3 lớp độc lập:**
   - **`BrowserProvider` (`src/threadstudio/services/browser_provider.py`):** Lớp trừu tượng che giấu sự khác biệt giữa các trình duyệt (Camoufox Firefox native Playwright, Donut Browser qua CDP, hoặc các browser mở rộng sau này).
   - **`BrowserProfile`:** Môi trường trình duyệt cô lập (cookie, fingerprint, proxy) thuộc một `provider_id`.
   - **`SocialChannel` (`src/threadstudio/services/channel_store.py`):** Kênh/tài khoản MXH thực thụ đăng nhập bên trong 1 profile (`1 Profile → N Channels`, `1 Channel → 1 Profile`).
2. **Hợp đồng thống nhất `run_in_session(profile_id, task(context))`:**
   - Mọi tác vụ Playwright (cào Threads, quét kênh, đăng video) nhận trực tiếp một `playwright.sync_api.BrowserContext`, giúp tái sử dụng 100% logic Playwright sync trên mọi loại browser.
3. **Actor Pattern đảm bảo Thread-Affinity cho Playwright Sync:**
   - Với **Camoufox**, mỗi profile đang chạy (`Start`) sở hữu một **Actor Thread** (`_CamoufoxActor`) giữ `BrowserContext` sống cho tới khi bấm `Kill`. Mọi lệnh được đẩy qua `queue.Queue` để thực thi tuần tự trên đúng thread chủ của profile đó, tránh lỗi `greenlet` và tránh xung đột `user_data_dir`.

---

## 2. Các Module & Tính năng đã triển khai

### 2.1. Đa Browser Provider
- **Interface & Registry ([browser_provider.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/browser_provider.py)):**
  - `BrowserProfile`, `BrowserProvider` (`list_profiles`, `start_profile`, `kill_profile`, `run_in_session`), `register_provider`, `get_provider`, `list_providers`.
- **Camoufox Provider ([camoufox_provider.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/camoufox_provider.py)):**
  - Lưu profile cục bộ tại `user_data/camoufox_profiles/<profile_id>/` (`profile.json` + `browser_data/`).
  - Hỗ trợ `create_profile`, `delete_profile`, proxy (`http/socks5://user:pass@host:port`) tự động bật `geoip=True` và `humanize=True`, giả lập OS (`macos`, `windows`, `linux`).
  - Tự động dọn dẹp mọi phiên Camoufox đang mở khi đóng cửa sổ chính (`ThreadsStudioWindow.closeEvent`).
- **Donut Provider ([donut_provider.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/donut_provider.py) & [donut_client.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/donut_client.py)):**
  - Kết nối Donut Local REST API (`AppSettings.donut_api_host`, `AppSettings.donut_api_key` cấu hình trong **Cài Đặt · Đa Luồng**).
  - Xử lý an toàn gói Free/Pro: kiểm tra `is_running` trước khi Start, bắt lỗi `402` (`DonutPlanRequiredError`) hướng dẫn bật thủ công, hỗ trợ dò `--remote-debugging-port` từ `process_id`, và kết nối CDP với `no_defaults=True`.

### 2.2. Tích hợp Đăng nhập & Cào Threads qua Profile riêng (`threads`)
- **[threads_scraper.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/scrapers/threads_scraper.py):**
  - Tự động tìm hoặc tạo profile Camoufox tên **`threads`** (`_ensure_threads_profile()`).
  - `open_threads_login_session()` mở profile `threads` ở chế độ hiển thị tại `threads.com/login` để lưu cookie.
  - `scrape_threads_url()` chạy qua `CamoufoxProvider.run_in_session()` trên chính profile `threads`, chia sẻ cookie đăng nhập và an toàn đa luồng.

### 2.3. Quét Kênh & Lưu trữ Generic
- **Channel Store ([channel_store.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/channel_store.py)):**
  - `SocialChannel` (`uid`, `platform`, `account_id`, `display_name`, `handle`, `avatar_url`, `profile_id`, `provider_id`, `status`, `last_scanned_at`, `extra`) lưu tại `user_data/channels.json`.
  - Hỗ trợ upsert theo `uid` (`f"{platform}:{account_id}"`) và đăng ký scanner mở rộng qua `ChannelScanner` / `register_scanner()`.
- **Built-in Scanners ([scanners_builtin.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/scanners_builtin.py) & [channel_scanner.py](file:///Users/tranhung/programing/mmo/social_media_poster/uploaders/channel_scanner.py)):**
  - Tách `scan_channels_in_context(context, platforms)` chạy trực tiếp trên `BrowserContext` (đồng thời `scan_all_channels()` dùng chung cho CLI).
  - Hỗ trợ quét song song nhiều profile (cấu hình số luồng, mặc định `2`), log chi tiết từng bước lên Log Panel và cập nhật bảng kênh theo thời gian thực ngay khi từng profile quét xong.
  - **Xử lý triệt để các trạng thái biên thực tế (đã kiểm chứng trên đa profile Camoufox):**
    - **TikTok chưa đăng nhập vs đã đăng nhập:** Trên trang chưa đăng nhập, TikTok vẫn render `<a data-e2e="nav-profile" href="/@">` (rỗng username) song song với `top-login-button`. Scanner chỉ coi là đã đăng nhập khi `href` khớp `/@<username>` không rỗng, giúp thoát nhanh sau ~2.5s thay vì bị redirect về `/foryou` và chờ timeout; bọc đóng modal `edit-profile-popup` trong `try/except` sau khi đã lấy đủ dữ liệu.
    - **YouTube mới tạo kênh / chưa đăng nhập / chưa tạo kênh:** Phát hiện nhanh nút `Sign in` (~2s) khi chưa đăng nhập Google; bỏ qua an toàn nếu tài khoản mở hộp thoại `ytcp-channel-creation-dialog` (chưa tạo kênh); tự động đóng overlay chào mừng lần đầu (`ytcp-warm-welcome-dialog` / `tp-yt-iron-overlay-backdrop`) và điều hướng trực tiếp tới `/editing/profile` qua `href`.
    - **Tự phục hồi lỗi mạng tạm thời:** Hỗ trợ retry ngắn (`_goto_with_retry`) cho các lỗi reset kết nối tạm thời của Firefox/Camoufox.

### 2.4. Giao diện "Tài Khoản · Kênh" ([accounts_page.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/ui/accounts_page.py))
- **Tầng trên (Giãn chiếm không gian chính) — Bảng Kênh MXH:**
  - Bộ lọc nền tảng, ô tìm kiếm, nút **Quét Kênh** (`_ScanChannelsDialog` chọn profile, nền tảng, số luồng), **Thêm Thủ Công**, **Làm Mới**.
  - Hiển thị **Badge nền tảng**, **Avatar kênh** (tải bất đồng bộ & cache từ `avatar_url`), Handle, Account ID, Profile chủ quản (`[provider_id]`), thời gian quét và nút **Xóa**.
- **Tầng dưới (`CollapsiblePanel` ghim đáy trang) — Quản Lý Browser Profiles:**
  - Nút **Refresh** (`IconButton`) gắn trực tiếp trên góc phải header.
  - Bộ chọn **Browser Engine** (`Camoufox` / `Donut Browser`) lưu vào `AppSettings.browser_provider`.
  - Nút **Tạo Profile** (với Camoufox), **Start**, **Kill**, **Xóa** trên từng dòng.

### 2.5. Đăng Bài Đa Kênh & Hệ thống Uploader Không Phụ Thuộc Ngôn Ngữ (VI/EN)
- **Tab `Xem Thành Phẩm` ([main_window.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/ui/main_window.py)):**
  - Thanh action bar dưới `VideoPlayer` hiển thị tên file `.mp4` đang xem và nút **Đăng Bài Lên Kênh**.
- **Popup Cấu Hình Đăng Bài Desktop ([publish_dialog.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/ui/publish_dialog.py)):**
  - Danh sách kênh bố cục **4 cột thẳng trục dọc**: `Checkbox` (`24px`) → `Badge` nền tảng cố định độ rộng (`78px`) → `Avatar` tròn (`28×28`, tải bất đồng bộ qua `QThreadPool` + cache `_AVATAR_CACHE`) → Thông tin kênh (hỗ trợ click vào chữ để bật/tắt checkbox).
  - Bộ chọn lịch đăng trực quan gồm Checkbox **`Hẹn giờ đăng`** + `fluent_blue.DatePicker` + `TimePicker` (bước 5 phút, tự động ghép múi giờ hệ thống sang chuẩn ISO 8601 và kiểm tra thời điểm tương lai).
  - Hỗ trợ **Chế độ hiển thị** (`PRIVATE` mặc định, `PUBLIC`, `UNLISTED`), Từ khóa/Hashtags, Thumbnail và chế độ **Dry-run**.
- **YouTube Studio Uploader ([youtube_uploader.py](file:///Users/tranhung/programing/mmo/social_media_poster/uploaders/youtube_uploader.py)):**
  - Chạy ổn định trên cả giao diện Tiếng Việt và Tiếng Anh qua `test-id`, `name`, và Polymer selectors:
    - Mở menu `Create / Tạo` qua `tp-yt-paper-dialog:visible tp-yt-paper-item` và chờ phần tử con hiển thị bên trong `ytcp-uploads-dialog` (`tp-yt-paper-dialog#dialog, .title-row, #select-files-button`), đóng trước các modal chào mừng Studio lần đầu.
    - Nhập tiêu đề/mô tả và đóng popup gợi ý `#hashtag` (`ytcp-social-suggestions-dropdown`) bằng `blur()` + click mép header (tránh dùng phím `Escape` gây đóng hộp thoại upload).
    - Đọc `video_link` không chặn luồng cho cả bản giao diện cũ (`a#video-link`) lẫn bản mới (`ytcpVideoInfoUnified` khi đang ở trạng thái *"Đang tạo đường liên kết..."*).
    - **Phát hiện sớm giới hạn upload hằng ngày (`.error-short` / `.error-details`):** Khi gặp thông báo *"Đã đạt giới hạn tải video lên hằng ngày"* / *"Daily upload limit reached"*, script chủ động bấm đóng `ytcp-uploads-dialog` để giữ sạch phiên trình duyệt rồi trả lỗi rõ ràng ngay lập tức (không treo timeout 30s).
    - Tự động bước qua `2/3/4` màn hình wizard tới bước `Visibility`, chờ nút `#done-button` mở khóa với file lớn, và tự động đóng popup chia sẻ / đang xử lý (`ytcp-video-share-dialog`, `ytcp-uploads-still-processing-dialog`) sau khi bấm Lưu.
- **TikTok Studio Uploader ([tiktok_uploader.py](file:///Users/tranhung/programing/mmo/social_media_poster/uploaders/tiktok_uploader.py)):**
  - Nạp video qua `expect_file_chooser()` trên `select_video_button` (kèm fallback `<input type="file">`).
  - Xử lý tự động banner bản nháp cũ + modal xác nhận `TUXModal` (`TUXButton--primary`), tooltip hướng dẫn React Joyride, tự chuyển sang tab thứ 2 khi upload ảnh bìa trong modal Edit Cover, khớp `data-value*="{code}"` cho quyền xem (`Everyone` / `Friends` / `Only you`), và chờ hoàn tất điều hướng sau khi bấm Post.
- **Điều phối & Phân loại Lỗi ([publisher.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/publisher.py) & [multi_uploader.py](file:///Users/tranhung/programing/mmo/social_media_poster/uploaders/multi_uploader.py)):**
  - `UnifiedPostConfig` ánh xạ 1 bộ tham số đầu vào chung sang cấu hình chuẩn của từng sàn (`PRIVATE` → `PRIVATE` / `ONLY_YOU`; `UNLISTED` → `UNLISTED` / `FRIENDS`; `PUBLIC` → `PUBLIC` / `EVERYONE`; giới hạn tiêu đề YouTube `<= 100` ký tự không cắt ngang `#hashtag`; làm tròn giờ hẹn TikTok theo bước 5 phút).
  - `classify_publish_error()` phân loại lỗi giới hạn ngày đa ngôn ngữ (VI/EN) thành mã chuẩn `error_code = "quota_exceeded"` để đồng bộ trạng thái lên Web Portal và `ChannelStore`.
  - `publish_to_channels()` gom nhóm theo `(provider_id, profile_id)`: ghép cặp YouTube + TikTok cùng profile vào 1 phiên, các kênh cùng sàn trên cùng profile chạy tuần tự, các profile khác nhau chạy song song và cô lập lỗi độc lập từng kênh.
