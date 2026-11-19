# Thiết Kế Kỹ Thuật & UX/UI: Trang Quản Lý Tài Khoản & Browser Profile Trên Web (Page 3)

Tài liệu này đặc tả toàn bộ kiến trúc Backend, hợp đồng API/SSE, quy tắc môi trường `.env` và thiết kế UX/UI cho trang **`Tài Khoản & Profile`** trên **Threads Studio (`Port 8081`)**, đảm bảo **clone 100% tính năng từ phần mềm Desktop** ([accounts_page.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/ui/accounts_page.py)) đồng thời nâng cấp trải nghiệm vận hành dàn kênh MMO độc lập hoàn toàn trên trình duyệt.

---

## 1. Mục tiêu & Nguyên tắc Kiến trúc Cốt lõi

1. **Độc lập 100% khỏi Desktop (`0% PyQt6 / fluent_blue`):**
   - Tái sử dụng trực tiếp tầng dịch vụ lõi (`BrowserProvider`, `CamoufoxProvider`, `DonutProvider`, `ChannelStore`, `scanners_builtin`, `threads_scraper`).
   - Tích hợp luôn **Cấu hình Donut Local API (`Host` + `API Key`)** và tiện ích **Đăng nhập Threads (Cào bài)** ngay trên trang để người vận hành không bao giờ phải mở lại app Desktop.
2. **Quy tắc `BROWSER_HEADLESS` từ `.env` & Ngoại lệ Bắt Buộc Hiển Thị (`Force Headed`):**
   - Các tác vụ nền và nút **`Start`** mặc định — bao gồm bấm **`Start`** chính trên dòng profile, **`Quét Kênh`**, **`Đăng Bài`**, và cào bài nền — **tuân theo biến môi trường `BROWSER_HEADLESS` (hoặc `HEADLESS`) trong `.env`** thông qua `resolve_browser_headless(default=False)`:
     - `BROWSER_HEADLESS=true` → chạy ẩn hoàn toàn (`headless=True`).
     - `BROWSER_HEADLESS=false` *(hoặc không khai báo)* → mở cửa sổ trình duyệt hiển thị (`headless=False`).
   - **Ngoại lệ tương tác trực tiếp (`Force Headed` — chỉ áp dụng cho Camoufox):**
     - Các mục trong **Popup Quick Open** cạnh nút `Start` (`Mở YouTube Studio`, `Mở TikTok Studio`, `Mở Đăng nhập Threads`) và nút **`Đăng nhập Threads`** (`POST /api/profiles/threads-login`) là thao tác để người dùng đăng nhập/xử lý thủ công → **luôn bắt buộc chạy `headed` (`headless=False`)**, bất kể `.env`.
     - **Tự động Kill & Restart (`headless → headed`):** Nếu profile Camoufox đang chạy ở chế độ `headless=True` mà nhận yêu cầu `headless=False`, `CamoufoxProvider` sẽ đóng sạch actor headless cũ (ngoài `_lock` để tránh deadlock, đợi `cm.__exit__()` flush cookie và nhả lock `browser_data/`), sau đó khởi chạy lại ở chế độ `headed` và mở URL đích.
     - **Chỉ nâng cấp 1 chiều:** Nếu profile đã chạy `headed` thì tái sử dụng phiên hiện tại (dùng lại tab 0 nếu là `about:blank`, ngược lại mở tab mới + `bring_to_front()`). Các tác vụ nền (`headless=None`) tuyệt đối **không** kill cửa sổ `headed` đang mở của người dùng để hạ cấp về `headless`.
   - **Phạm vi Browser Provider:** **Donut Provider đã được loại khỏi lộ trình phát triển tính năng mới**; mọi cải tiến về quản lý profile, proxy và vòng đời phiên chỉ tập trung cho **Camoufox Provider**.
   - Giao diện Web **không tạo công tắc `headless` rời rạc gây xung đột với `.env`**, chỉ hiển thị **Badge trạng thái chỉ đọc** (đọc từ `/api/health`) để người vận hành nắm rõ chế độ mặc định hiện tại của server.
3. **Bất đồng bộ hoàn toàn trên `aiohttp` (`AccountManager`):**
   - Mọi tác vụ blocking (`list_profiles`, `start_profile`, `kill_profile`, `scan_channels`, `test_donut`) đều chạy trên worker thread (`asyncio.to_thread` / `ThreadPoolExecutor`), tuyệt đối không chặn `asyncio` event loop phục vụ SSE và video preview.
4. **An toàn Trạng thái, Dọn dẹp Tiến trình & Bảo mật:**
   - **Bảo toàn Cooldown 24h (`quota_exhausted_at`) & Cảnh báo cấp kênh (`extra["warnings"]`):** Khi quét lại kênh (`upsert_scanned`), hệ thống merge giữ lại `extra["quota_exhausted_at"]` và `extra["warnings"]` của kênh cũ thay vì ghi đè trắng dữ liệu `extra`, đồng thời cung cấp nút gỡ giới hạn / gỡ cảnh báo thủ công ngay khi người dùng đã xác minh kênh (hoặc tự động gỡ khi lần đăng sau thành công).
   - **Đóng sạch trình duyệt khi tắt Web Server:** Hook `app.on_cleanup` tự động gọi `AccountManager.shutdown()` và `CamoufoxProvider.kill_all()` để giải phóng file lock và flush cookie xuống đĩa.
   - **Che thông tin nhạy cảm:** Mật khẩu trong chuỗi Proxy (`http://user:••••@ip:port`) và `donut_api_key` (`••••abcd`) luôn được che trước khi trả JSON ra trình duyệt.
   - **Chuẩn hóa thông minh Proxy MMO:** Hỗ trợ nhập cả định dạng chuẩn `http://user:pass@ip:port`, `socks5://user:pass@ip:port` lẫn định dạng phổ biến `ip:port:user:pass` (tự chuẩn hóa sang URL hợp lệ cho Playwright/Camoufox).

---

## 2. 8 Bài Toán UX/UI Thực Chiến & Giải Pháp Thiết Kế

| # | Câu hỏi từ thực tế vận hành dàn kênh | Giải pháp UX/UI trên trang `Tài Khoản & Profile` |
|---|---|---|
| **1** | *Lần đầu mở trang trắng (`0 kênh`), người dùng biết bấm gì trước?* | Đặt **4 thẻ KPI Tổng Quan** đầu trang + **Onboarding Card 3 bước trực quan** (*1. Tạo/Bật Profile → 2. Đăng nhập MXH → 3. Quét Kênh*) có nút hành động trực tiếp; tự mở sẵn khu vực Browser Profiles khi chưa có kênh. |
| **2** | *Có 20 Profile & 50 Kênh, làm sao biết Profile nào chứa kênh nào?* | Bảng Profile có cột **`Kênh liên kết`** đếm số kênh theo sàn (`2 YT · 1 TT`). Click vào đó sẽ **lọc chéo 1-click** bảng Kênh phía trên theo đúng Profile đó (kèm bộ lọc Profile trên thanh công cụ). |
| **3** | *Vừa login thêm 1 kênh vào 1 Profile, phải mở lại Modal Quét chọn từ đầu sao?* | Gắn nút **`Quét nhanh` 1-click** ngay trên từng dòng Profile để quét riêng đúng profile đó tức thì. |
| **4** | *Hiển thị dữ liệu kênh thế nào cho giàu thông tin mà vẫn thoáng?* | Khai thác dữ liệu có sẵn trong `ch.extra`: hiển thị **Avatar tròn** (`referrerPolicy="no-referrer"` + fallback vòng chữ cái đầu phối màu), **Subscribers / Followers**, nút `↗` mở thẳng trang kênh, **1-click Copy** cho `@handle` & `Account ID`, và **Sortable Table Headers** (sắp xếp theo Kênh, Nền tảng, Profile, Lần quét cuối). |
| **5** | *Nhập Proxy mua ngoài dạng `ip:port:user:pass` hay bị báo lỗi định dạng?* | Form tạo Profile Camoufox tự nhận diện & chuẩn hóa cả `ip:port:user:pass` lẫn `scheme://user:pass@ip:port` kèm dòng preview trực tiếp. |
| **6** | *Bấm `Start`/`Kill` hay `Quét 10 Profile` mất 20s làm sao không cảm giác bị đơ?* | Spinner độc lập trên từng dòng Profile (`Đang bật...` / `Đang tắt...`) + Menu phụ mở thẳng trang đích (`YouTube Studio`, `TikTok Studio`, `Threads`). Lô quét kênh có **Live Scan Console** hiển thị thanh `%`, nhảy kênh mới realtime qua SSE và khung Terminal Log thu/mở. |
| **7** | *Làm sao nối nhanh sang trang Đăng Bài và xử lý kênh hết quota 24h?* | Hỗ trợ **Bulk Select (Chọn nhiều kênh)** → bấm **`Đăng video với N kênh đã chọn →`** chuyển thẳng sang Page 2 tích sẵn kênh, hoặc **Xóa hàng loạt**. Kênh dính `quota_exceeded` có nút **`Gỡ giới hạn`** ngay trên dòng. |
| **8** | *Chống bấm nhầm xóa mất sạch Cookie Profile & hỗ trợ Donut gói Free 402?* | Dùng `<dialog>` chuẩn native top-layer cho Modal xác nhận xóa (tự focus nút *Hủy*, báo rõ số kênh liên kết và cho chọn xóa kèm kênh mồ côi). Bắt riêng mã lỗi `donut_plan_required` (`HTTP 402`) để hiện hướng dẫn bật thủ công trên app Donut. |

---

## 3. Đặc tả REST API & Sự kiện SSE Mới

### 3.1. REST Endpoints (`src/threadstudio/web/server.py` & `account_manager.py`)

| Method & Path | Mô tả | Payload / Response chính |
|---|---|---|
| `GET /api/accounts/settings` | Cấu hình Browser Engine, Donut API & danh sách Scanners | `{ browser_provider, browser_headless, providers, donut_api_host, has_donut_api_key, donut_api_key_masked, scanners, platform_labels }` |
| `PUT /api/accounts/settings` | Lưu `browser_provider`, `donut_api_host`, `donut_api_key` & kiểm tra kết nối | `{ settings, profiles_snapshot }` |
| `GET /api/profiles` | Danh sách profiles (`?provider_id=...` kèm map tên toàn cục) | `{ provider_id, online, error, profiles: [BrowserProfileDTO], all_profile_names }` |
| `POST /api/profiles` | Tạo Profile Camoufox mới (hỗ trợ chuẩn hóa proxy thông minh) | `201 { profile: BrowserProfileDTO }` |
| `PATCH /api/profiles/{id}` | Cập nhật Tên, Proxy, Fingerprint OS cho Profile Camoufox đang tắt (bỏ trống `proxy` giữ nguyên proxy cũ; truyền `""` để xóa về Direct IP) | `{ profile: BrowserProfileDTO }` |
| `POST /api/profiles/{id}/start` | Bật Profile (mặc định theo `BROWSER_HEADLESS`; hỗ trợ `open_url` và `headless: false` để ép `headed`, tự kill & restart nếu đang chạy `headless`) | `{ ok, profile, opened_url, browser_headless, restarted_headed }` *(hoặc `402` `{ error, error_code: "donut_plan_required" }`)* |
| `POST /api/profiles/{id}/kill` | Tắt Profile đang chạy | `{ ok, profile }` |
| `DELETE /api/profiles/{id}` | Xóa Profile Camoufox đã tắt (`?delete_channels=1` xóa kèm kênh) | `{ ok, removed_channels }` |
| `POST /api/profiles/threads-login` | Khởi tạo/mở profile `threads` vào `https://www.threads.com/login` (**luôn ép `headed`**, tự kill & restart nếu đang chạy `headless`) | `{ ok, profile, browser_headless: false, restarted_headed, message }` |
| `POST /api/channels` | Thêm hoặc cập nhật kênh MXH thủ công | `201 { channel: SocialChannelDTO }` |
| `DELETE /api/channels/{uid}` | Xóa 1 kênh theo `uid` | `{ ok: true }` |
| `POST /api/channels/bulk-delete` | Xóa nhanh danh sách kênh theo `uids` | `{ ok: true, removed: number }` |
| `POST /api/channels/{uid}/clear-quota` | Gỡ thủ công cờ giới hạn upload 24h (`quota_exhausted_at`) | `{ ok: true, channel }` |
| `POST /api/channels/{uid}/clear-warning` | Gỡ thủ công cảnh báo cấp kênh (`extra.warnings`) sau khi đã xác minh kênh | `{ ok: true, channel }` |
| `POST /api/channels/scan` | Khởi chạy lô quét kênh đa luồng (`provider_id`, `profile_ids`, `platforms`, `concurrency`) | `202 { scan: ScanStateDTO }` |
| `GET /api/channels/scan` | Trạng thái lô quét kênh hiện tại / gần nhất | `{ scan: ScanStateDTO }` |

### 3.2. Sự kiện Realtime trên luồng SSE `/api/jobs/events`
- `snapshot`: Bổ sung trường `scan_state` vào gói dữ liệu khởi tạo.
- `profiles_updated`: `{ provider_id, online, error, profiles, all_profile_names }` — phát ngay khi tạo/xóa/bật/tắt profile hoặc đổi engine.
- `scan_updated`: `{ scanning, provider_id, total_profiles, completed_profiles, progress_pct, found_count, status_text, logs, errors, started_at, finished_at }` — phát liên tục từng bước quét.
- `channels_updated`: `{ channels }` — phát tức thì ngay khi mỗi profile quét xong (incremental upsert) hoặc khi thêm/xóa/gỡ quota kênh, tự đồng bộ sang cả Page 2 (`ChannelSelector`) và Page 3 (`AccountsPage`).

---

## 4. Kiến trúc Giao diện Frontend (`web/src/`)

- **Không gian Full-Width (`workspace workspace-full`)**: Khi mở tab **`Tài Khoản & Profile`**, layout mở rộng toàn khung `1480px` (`grid-template-columns: 1fr`) để bảng Kênh MXH và bảng Browser Profiles hiển thị trọn vẹn các cột không bị bó hẹp.
- **Tách Component rõ ràng, dễ bảo trì**:
  - `web/src/components/ChannelAvatar.tsx`: Avatar tròn chống chặn Referer + fallback chữ cái đầu phối màu định danh (dùng chung cho cả `AccountsPage` và `ChannelSelector`).
  - `web/src/components/AccountsPage.tsx`: Trang điều hành chính gồm KPI Strip, Card Kênh MXH (Filter/Search/Sort/Bulk Actions/Live Scan Console) và Card Browser Profiles (Segmented Provider Switcher, Split Start Menu, Quick Scan).
  - `web/src/components/AccountModals.tsx`: Bộ hộp thoại trên nền tảng `<dialog>` chuẩn native (`ScanChannelsModal`, `ManualChannelModal`, `CreateProfileModal` — dùng chung cho cả Tạo mới & Chỉnh sửa Profile, `DonutSettingsModal`, `ConfirmDeleteProfileModal`, `DonutPlanNoticeModal`).

---

## 5. Tổng Hợp Nâng Cấp Camoufox Profile (Đã Hoàn Thành)

> **Lưu ý phạm vi:** Không phát triển thêm tính năng mới cho **Donut Provider**; toàn bộ nâng cấp dưới đây áp dụng cho **Camoufox Provider**.

### 5.1. Chỉnh sửa Profile & Setup Proxy (`Edit Profile`)
- Backend: Thêm `CamoufoxProvider.update_profile()`, `AccountManager.update_profile()`, và endpoint `PATCH /api/profiles/{profile_id}` (chặn sửa khi profile đang chạy, chuẩn hóa proxy MMO, che mật khẩu khi trả về).
- Frontend: Thêm nút **`Edit`** nằm giữa nút **`Quét`** và nút **`Xóa`** trên bảng Browser Profiles; tái sử dụng `CreateProfileModal` cho cả 2 chế độ Tạo mới và Chỉnh sửa (giữ nguyên proxy cũ nếu bỏ trống, nhập mới để thay thế, hoặc bấm **Xóa proxy** để chuyển sang Direct IP).
- Test & Build: Đã kiểm chứng qua `unittest` (`PATCH /api/profiles/{id}`) và `npm --prefix web run build`.

### 5.2. Force Headed & Auto Kill-Restart từ Headless (`Quick Open` & `Đăng nhập Threads`)
1. **Backend (`CamoufoxProvider`, `AccountManager`, `server.py`):**
   - `CamoufoxProvider._get_or_start_actor(profile_id, headless=..., restart_if_headless_mismatch=False)` và `start_profile(profile_id, headless=...)`:
     - Khi caller yêu cầu tường minh `headless=False` mà actor hiện tại đang chạy `headless=True`: pop actor cũ khỏi `_actors` trong lock → nhả lock → gọi `actor.stop()` (chờ thoát sạch & giải phóng `browser_data/`) → khởi chạy actor mới với `headless=False`.
     - Khi actor hiện tại đã chạy `headless=False`: giữ nguyên phiên, không restart.
     - Khi caller truyền `headless=None` (theo `.env`): giữ nguyên phiên đang chạy (không hạ cấp `headed → headless`).
   - `AccountManager.start_profile(..., headless: bool | None = None)`:
     - Truyền `headless` xuống provider, trả về `browser_headless` theo trạng thái thực tế của phiên vừa chạy và cờ `restarted_headed: bool`.
     - Cải tiến `_open_page`: dùng lại `pages[0]` nếu đang là `about:blank`, ngược lại tạo tab mới `ctx.new_page()` và `bring_to_front()`.
   - `AccountManager.open_threads_login()`: luôn gọi `start_profile(..., headless=False, open_url="https://www.threads.com/login")` để đảm bảo đăng nhập Threads luôn hiển thị cửa sổ.
   - `handle_start_profile` (`POST /api/profiles/{id}/start`): đọc thêm tham số tùy chọn `headless` (boolean) từ JSON body.
2. **Frontend (`client.ts`, `AccountsPage.tsx`):**
   - `startBrowserProfile()` hỗ trợ truyền `headless?: boolean`.
   - Nút **`Start`** chính: không truyền `headless` (giữ nguyên theo `.env`).
   - Popup **Quick Open** (`Mở YouTube Studio`, `Mở TikTok Studio`, `Mở Đăng nhập Threads`): truyền `headless: false`, hiển thị toast rõ ràng khi hệ thống vừa khởi động lại từ chế độ ẩn sang chế độ hiển thị.
   - Nút **`Đăng nhập Threads`**: gọi `POST /api/profiles/threads-login` (backend tự ép `headed`).
3. **Kiểm thử (`tests/test_web_publisher.py`):**
   - Unit test cho `CamoufoxProvider` (restart từ `headless=True` sang `headless=False`, giữ nguyên khi đã `headed`, không hạ cấp `headed → headless`).
   - API test cho `POST /api/profiles/{id}/start` (nút `Start` thường vẫn theo `BROWSER_HEADLESS`, Quick Open truyền `headless: false` ép chạy headed & trả `restarted_headed=True` khi đang headless) và `POST /api/profiles/threads-login` (luôn chạy `headless=False` ngay cả khi `BROWSER_HEADLESS=true`).
