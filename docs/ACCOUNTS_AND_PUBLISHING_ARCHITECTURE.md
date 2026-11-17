# Kiến Trúc Quản Lý Tài Khoản, Đa Browser Provider & Đăng Bài Đa Kênh

Tài liệu này mô tả thiết kế kỹ thuật cho module **Quản Lý Tài Khoản**, lớp trừu tượng **Multi-Browser Provider** (hỗ trợ **Camoufox**, **Donut Browser** và mở rộng các browser khác), cùng lộ trình tích hợp **Đăng Bài Đa Nền Tảng** trong **Threads Studio Pro**.

---

## 1. Mục tiêu & Nguyên tắc thiết kế

1. **Tách biệt Browser Engine (`BrowserProvider`), Profile (`BrowserProfile`) và Tài khoản MXH (`SocialChannel`):**
   - `BrowserProvider`: Lớp trừu tượng che giấu sự khác biệt giữa các trình duyệt bên dưới (Camoufox Firefox native Playwright, Donut/AdsPower/Dolphin qua CDP, Chrome thường...).
   - `BrowserProfile`: Một môi trường trình duyệt cô lập (fingerprint, cookie, proxy) thuộc một `provider_id`.
   - `SocialChannel`: Kênh/tài khoản MXH thực thụ đăng nhập bên trong 1 profile (`1 Profile → N Channels`, `1 Channel → 1 Profile`).
2. **Hợp đồng thống nhất `run_in_session(profile_id, task(context))`:**
   - Thay vì ép mọi browser phải cung cấp `cdp_url` (không tương thích với Camoufox/Firefox), mọi tác vụ Playwright (`Quét Kênh`, `Đăng Bài`) nhận trực tiếp một `playwright.sync_api.BrowserContext`.
   - **Lợi ích:** Toàn bộ script trong `uploaders/` (`channel_scanner.py`, `multi_uploader.py`, `youtube_uploader.py`, `tiktok_uploader.py`) dùng `playwright.sync_api` đều chạy được trên mọi browser provider mà không phải viết lại logic.
3. **Đảm bảo Thread-Affinity cho Playwright Sync (`Actor Pattern`):**
   - `sync_playwright` gắn chặt với thread khởi tạo nó.
   - Với **Camoufox**, mỗi profile đang chạy (`Start`) sở hữu một **Actor Thread** riêng giữ `BrowserContext` sống cho tới khi bấm `Kill`. Mọi lệnh (`open_url`, `scan_channels`, `upload_video`, `kill`) được đẩy qua `queue.Queue` để thực thi trên đúng thread chủ của profile đó.
   - Nhiều **profile khác nhau** chạy song song trên các thread riêng; nhiều kênh trong **cùng 1 profile** mở tab riêng (`context.new_page()`) và chạy tuần tự an toàn trên thread của profile đó.

---

## 2. Kiến trúc Services

### 2.1. `BrowserProvider` (`src/threadstudio/services/browser_provider.py`)

```python
class BrowserProvider(Protocol):
    provider_id: str
    display_name: str
    supports_profile_crud: bool

    def list_profiles(self) -> list[BrowserProfile]: ...
    def start_profile(self, profile_id: str, *, headless: bool = False) -> None: ...
    def kill_profile(self, profile_id: str) -> None: ...
    def run_in_session(
        self,
        profile_id: str,
        task: Callable[[BrowserContext], T],
        *,
        auto_start: bool = True,
    ) -> T: ...
```

### 2.2. `CamoufoxProvider` (`src/threadstudio/services/camoufox_provider.py`)

- **Lưu trữ Profile cục bộ:** `user_data/camoufox_profiles/<profile_id>/`
  - `profile.json`: `id`, `name`, `proxy` (chuỗi `http://user:pass@host:port` hoặc `socks5://...`), `os` (`macos` | `windows` | `linux`), `created_at`, `last_launch`.
  - `browser_data/`: Thư mục `user_data_dir` truyền vào `Camoufox(persistent_context=True, user_data_dir=..., geoip=True, humanize=True)`.
- **Quản lý tiến trình (`_CamoufoxActor`):**
  - `start_profile()`: Tạo Actor Thread gọi `Camoufox(...).__enter__()`, giữ `BrowserContext` mở để người dùng đăng nhập thủ công hoặc chạy automation.
  - `run_in_session()`: Đẩy `task(context)` vào hàng đợi của Actor Thread và đợi `Future` trả kết quả. Nếu profile chưa mở và `auto_start=True`, tự động start trước.
  - `kill_profile()`: Gửi tín hiệu thoát vào queue để gọi `__exit__()` đóng Firefox sạch sẽ và giải phóng lock `browser_data/`.
- **CRUD Profile:** `create_profile(name, proxy, os_name)` và `delete_profile(profile_id)` (chỉ cho xóa khi đã tắt).

### 2.3. `DonutProvider` (`src/threadstudio/services/donut_provider.py`)

- Bọc `DonutClient` theo đúng interface `BrowserProvider`:
  - `list_profiles()`: Đồng bộ từ `GET /v1/profiles` + `GET /v1/proxies`.
  - `start_profile()` / `kill_profile()`: Gọi API `/run` và `/kill` (bắt lỗi `402` nhắc bật thủ công).
  - `run_in_session()`: Resolve `cdp_url` → `connect_over_cdp(cdp_url, no_defaults=True)` → chạy `task(context)` → ngắt kết nối.

### 2.4. `SocialChannel` & `ChannelScanner` (`channel_store.py`, `scanners_builtin.py`)

- `SocialChannel` bổ sung trường `provider_id` (mặc định `"camoufox"`) bên cạnh `profile_id` để biết chính xác kênh này thuộc browser engine nào.
- `ChannelScanner.scan(context: BrowserContext, profile: BrowserProfile) -> list[SocialChannel]`: Nhận `BrowserContext` trực tiếp thay vì `cdp_url`.
- `uploaders/channel_scanner.py` tách hàm `scan_channels_in_context(context, platforms=...)` để dùng chung cho cả CLI lẫn `CamoufoxProvider` / `DonutProvider`.

---

## 3. Giao diện "Quản Lý Tài Khoản" (`src/threadstudio/ui/accounts_page.py`)

1. **Tầng trên (Chính) — Danh sách Kênh MXH (`Social Channels`):**
   - Nút **Quét Kênh** (mở dialog chọn profile, nền tảng, số luồng quét song song mặc định `2`), nút **Thêm Thủ Công**, nút **Làm Mới**.
   - Bộ lọc nền tảng (`Tất cả`, `YouTube`, `TikTok`, `Facebook`, `Instagram`, `Threads`) + ô tìm kiếm.
   - Bảng hiển thị: `Nền tảng` | `Tên Kênh` | `Handle` | `Account ID` | `Profile Chủ Quản` | `Quét Lần Cuối` | `Thao tác`.
2. **Tầng dưới (`CollapsiblePanel`) — Quản Lý Browser Profiles:**
   - Bộ chọn **Browser Engine** (`Camoufox (Playwright Native)` / `Donut Browser (CDP)`), lưu vào `AppSettings.browser_provider`.
   - Khi chọn **Camoufox**: Hiện nút **+ Tạo Profile** (tên, proxy, OS giả lập) và nút **Xóa** trên từng dòng đã tắt.
   - Nút **Start** và **Kill** cho mỗi profile.

---

## 4. Lộ trình tích hợp Đăng Bài Đa Kênh (Giai đoạn tiếp theo)

1. Nút **"Đăng bài"** cạnh video đã render xong trên trang `Tạo Lô · Hàng Đợi`.
2. Dialog chọn **1 hoặc nhiều Kênh** từ `ChannelStore`, cấu hình `title`, `description`, `keywords`, `publish_at`.
3. **Gom nhóm theo `(provider_id, profile_id)`:**
   - Gọi `provider.run_in_session(profile_id, task)` → truyền `context` vào `uploaders/multi_uploader.py` (`run_multi_upload_in_context(context, cfg)`) để mở tab riêng cho từng kênh/nền tảng và thực hiện đăng bài.
