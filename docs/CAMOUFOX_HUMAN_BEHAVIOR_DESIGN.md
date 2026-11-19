# Thiết Kế Kỹ Thuật: Camoufox Persistent Fingerprint & Giả Lập Hành Vi Người Dùng (`HumanActor`)

> **Trạng thái:** Implemented & Verified (Phase 1–4 core)  
> **Phạm vi:** `src/threadstudio/services/camoufox_provider.py`, `uploaders/human_actor.py`, `uploaders/tiktok_uploader.py`, `uploaders/youtube_uploader.py`, `uploaders/channel_scanner.py`, `src/threadstudio/services/publisher.py`  
> **Yêu cầu phụ thuộc mới:** Không (tận dụng `camoufox>=0.5.9` và `numpy` đã có sẵn trong `requirements.txt`).

---

## 1. Mục Tiêu & Phạm Vi

### 1.1. Mục tiêu (Goals)
1. **Khóa cứng danh tính phần cứng theo từng Profile (`fingerprint.json`):** Khắc phục triệt để lỗ hổng hiện tại trong `camoufox_provider.py` — đảm bảo cùng một profile mở lại nhiều lần vẫn giữ nguyên 100% Canvas, WebGL, CPU cores, Screen, Fonts, Audio, User-Agent thay vì random lại ở mỗi phiên.
2. **Nhân cách hành vi cố định theo từng Profile (`persona.json`):** Mỗi profile có bộ tham số hành vi riêng (tốc độ gõ, tỷ lệ gõ nhầm, tốc độ chuột, thói quen cuộn) nhất quán dài hạn.
3. **Chuẩn hóa tầng tương tác người dùng (`uploaders/human_actor.py`):** Thay thế các lệnh Playwright thô (`.click()` đúng tâm 50/50, `.fill()` tức thì, `wait_for_timeout()` đều tăm tắp) bằng các thao tác có phân phối sinh trắc học (Gaussian offset, dwell time log-normal, nhịp gõ phím + typo QWERTY / Hybrid Paste cho tiếng Việt, cuộn quán tính).
4. **Tương thích hai chiều:**
   - Chạy mượt với cả **Camoufox (Firefox)** và **Donut (Chromium CDP)** — tự động tắt vẽ đường cong chuột ở Python khi chạy Camoufox để tránh **double-humanize**.
   - Hoạt động được cả trong **Web/Desktop App (`threadstudio`)** lẫn **CLI standalone** trong `uploaders/`.

### 1.2. Ngoài phạm vi (Non-Goals)
- Không can thiệp hay cố vượt CAPTCHA / 2FA tự động (giữ nguyên cơ chế dừng và báo người dùng xử lý thủ công).
- Không thay đổi User-Agent Firefox của Camoufox sang Chrome (sẽ gây lệch TLS JA3/JA4).
- Không cố giả lập bộ gõ Telex/VNI ở tầng IME hệ điều hành trong Playwright; với nội dung tiếng Việt dài sẽ dùng chiến lược **Hybrid Paste + chỉnh sửa tay**.

---

## 2. Kiến Trúc Tổng Thể

```mermaid
flowchart TB
    subgraph Storage["user_data/camoufox_profiles/<profile_id>/"]
        P1["profile.json (name, proxy, os, timestamps)"]
        P2["fingerprint.json (MỚI: khóa cứng phần cứng)"]
        P3["persona.json (MỚI: nhân cách hành vi)"]
        P4["browser_data/ (cookies, cache, storage)"]
    end

    subgraph Provider["src/threadstudio/services/camoufox_provider.py"]
        CP["CamoufoxProvider"]
        ACT["_CamoufoxActor (Thread riêng)"]
    end

    subgraph Behavior["uploaders/human_actor.py (MỚI)"]
        PER["HumanPersona"]
        HA["HumanActor(page, persona, engine='auto')"]
    end

    subgraph Uploaders["Uploaders & Scanners"]
        TT["tiktok_uploader.py"]
        YT["youtube_uploader.py"]
        CS["channel_scanner.py"]
    end

    P1 & P2 & P3 & P4 <--> CP
    CP -->|"fingerprint + enable_cache=True + humanize=mouse_speed"| ACT
    ACT -->|"BrowserContext + persona"| TT & YT & CS
    TT & YT & CS --> HA
    PER --> HA
```

### Quy tắc phụ thuộc (Dependency Rule)
- `uploaders/human_actor.py` **chỉ** phụ thuộc vào thư viện chuẩn Python, `numpy`, và `playwright.sync_api` — **không** import bất kỳ thứ gì từ `src/threadstudio/`.
- Nhờ vậy cả `src/threadstudio/services/` lẫn các script CLI độc lập trong `uploaders/` đều import được `HumanActor` và `HumanPersona` mà không bị circular import.

---

## 3. Thiết Kế Chi Tiết

### Phần A — Persistent Fingerprint & Persona trong `CamoufoxProvider`

#### A.1. Cấu trúc thư mục Profile
```text
user_data/camoufox_profiles/<profile_id>/
├── profile.json        # Metadata hiện có (id, name, proxy, os, created_at, last_launch)
├── fingerprint.json    # [MỚI] Dict trả về từ camoufox.fingerprints.generate_fingerprint()
├── persona.json        # [MỚI] Tham số hành vi cố định theo profile
└── browser_data/       # Firefox persistent user_data_dir (cookies, cache, IndexedDB)
```

#### A.2. Quy trình sinh và nạp `fingerprint.json`
- Khi gọi `create_profile(name, proxy, os_name)`:
  1. Gọi `camoufox.fingerprints.generate_fingerprint(os=norm_os, screen=Screen(min_width=1366, max_width=1920, min_height=768, max_height=1080))`.
  2. Lưu kết quả ra `fingerprint.json` (UTF-8, indent=2).
  3. Sinh `persona.json` từ `HumanPersona.generate(seed=profile_id)` và lưu ra đĩa.
- **Migration tự động cho profile cũ:** Khi `_get_or_start_actor()` mở một profile đã tạo trước đó chưa có `fingerprint.json` hoặc `persona.json`, tự động sinh mới 1 lần và lưu ngay ra đĩa để các phiên sau đó được khóa cố định.
- **Khởi chạy `_CamoufoxActor._run_loop()`:**
  ```python
  kwargs: dict[str, Any] = {
      "persistent_context": True,
      "user_data_dir": str(self.user_data_dir),
      "headless": self.headless,
      "humanize": self.persona.mouse_speed_max,  # thay cho True cứng (vd: 1.3 - 2.1s)
      "fingerprint": self.fingerprint,           # khóa cứng phần cứng
      "enable_cache": True,                      # giữ HTTP cache như trình duyệt thật
      "os": self.os_name,
  }
  if self.proxy_cfg:
      kwargs["proxy"] = self.proxy_cfg
      kwargs["geoip"] = True
  ```
- **Xử lý khi sửa `os_name` trong `update_profile()`:**
  - Nếu người dùng đổi `os_name` sang OS khác với `fingerprint.json` cũ → tái tạo `fingerprint.json` mới cho khớp OS (tránh lệch OS vs WebGL/Fonts), đồng thời ghi log cảnh báo rõ ràng.
  - Bổ sung helper `get_persona(profile_id) -> dict` và `regenerate_fingerprint(profile_id)` (chỉ cho chạy khi profile đang tắt).

#### A.3. Schema của `persona.json`
```json
{
  "version": 1,
  "seed": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "typing_wpm": 54.0,
  "key_hold_ms_mean": 72.0,
  "key_hold_ms_sigma": 0.25,
  "typo_rate": 0.024,
  "paste_threshold": 120,
  "mouse_speed_max": 1.65,
  "click_hover_ms_range": [75, 210],
  "click_dwell_ms_mean": 88.0,
  "scroll_burst_steps_range": [4, 7],
  "scroll_reverse_prob": 0.14,
  "think_scale": 1.0,
  "warmup_enabled": false,
  "warmup_seconds_range": [20, 45],
  "cooldown_seconds_range": [12, 25]
}
```
*Ghi chú:* `warmup_enabled` mặc định `false` ở giai đoạn đầu để không làm chậm bất ngờ các luồng đang chạy; bật dần theo cấu hình profile hoặc cờ trong uploader.

---

### Phần B — Module `uploaders/human_actor.py`

#### B.1. Dataclass `HumanPersona`
- `HumanPersona.generate(seed: str | None = None) -> HumanPersona`: Sinh bộ tham số ngẫu nhiên nhưng nằm trong biên độ thực tế của người thật (vd: `typing_wpm` trong `[38, 72]`, `typo_rate` trong `[0.012, 0.032]`, `mouse_speed_max` trong `[1.2, 2.2]`).
- `HumanPersona.from_dict(data)` / `to_dict()` / `load_or_create(path, seed)`.
- `HumanPersona.default()` dùng khi chạy CLI standalone hoặc Donut chưa có file persona.

#### B.2. Class `HumanActor` — API & Thuật toán chi tiết

```python
class HumanActor:
    def __init__(
        self,
        page: Page,
        persona: HumanPersona | None = None,
        *,
        engine: Literal["auto", "camoufox", "chromium"] = "auto",
    ) -> None: ...
```

- **Tự động nhận diện `engine`:** Khi `engine="auto"`, đọc `page.context.browser.browser_type.name` (hoặc UA). Nếu là `"firefox"` → `camoufox` (tận dụng C++ `humanize`, không vẽ thêm Bézier bằng Python). Nếu là `"chromium"` → `chromium` (bật vẽ đường cong Bézier 15–30 bước bằng `numpy` khi di chuột).

##### 1. `actor.click(target, *, ensure_visible=True, small_target_safe=True, timeout=15000)`
1. Resolve `target` (chấp nhận `Locator` hoặc CSS selector `str`).
2. Nếu `ensure_visible=True` và element đang nằm ngoài viewport → cuộn tới gần bằng `scroll_to_locator()` (dùng `mouse.wheel` quán tính, không giật cục).
3. Lấy `box = locator.bounding_box()`. Nếu `box is None` → fallback an toàn sang `locator.click(timeout=timeout)`.
4. Tính điểm click lệch tâm bằng phân phối chuẩn Gaussian:
   - Nếu `min(box["width"], box["height"]) < 24` và `small_target_safe=True`: clamp tỷ lệ trong `[0.35, 0.65]`.
   - Ngược lại: `rx = clamp(gauss(0.5, 0.14), 0.22, 0.78)`, `ry = clamp(gauss(0.5, 0.14), 0.22, 0.78)`.
   - Tọa độ đích: `(tx, ty) = (box["x"] + box["width"] * rx, box["y"] + box["height"] * ry)`.
5. Di chuột tới `(tx, ty)` (`_move_mouse(tx, ty)`).
6. **Pre-click hover pause:** nghỉ ngẫu nhiên trong `persona.click_hover_ms_range` (`75–210ms`).
7. `page.mouse.down()` → **dwell time** log-normal quanh `click_dwell_ms_mean` (`55–145ms`) → `page.mouse.up()`.

##### 2. `actor.type_text(target, text, *, clear_first=False, allow_typos=True, paste_threshold=None, is_contenteditable=False)`
1. Nếu có `target`: gọi `actor.click(target)` để focus tự nhiên, nghỉ `120–300ms`.
2. Nếu `clear_first=True`: nhấn `Meta+a` (macOS) hoặc `Control+a` (Windows/Linux) → nghỉ `80–160ms` → nhấn `Backspace` → nghỉ `100–220ms`.
3. **Chọn chiến lược nhập liệu thông minh:**
   - **Chế độ Typing từng phím** (khi `len(text) <= threshold` và chuỗi thuần ASCII):
     - Tính base delay từ `typing_wpm` (`base_ms = 12000 / wpm`).
     - Mỗi ký tự: tính `flight_ms` theo phân phối **Log-Normal**, cộng thêm pause `+80..280ms` sau dấu cách/dấu câu/xuống dòng, `+30..80ms` nếu cần phím `Shift`.
     - **Simulated Typo** (nếu `allow_typos=True` và ký tự nằm trong bản đồ hàng xóm QWERTY): với xác suất `persona.typo_rate`, gõ nhầm 1 phím kế bên → có 35% gõ lỡ thêm 1 ký tự → khựng `180–360ms` → nhấn `Backspace` (1–2 lần) → nghỉ `70–140ms` → gõ lại ký tự đúng.
     - Giữ phím `keydown` → `hold_ms` (`40–105ms`) → `keyup`.
   - **Chế độ Hybrid Paste** (khi `len(text) > threshold` hoặc chuỗi chứa ký tự Tiếng Việt có dấu/Emoji):
     - Tách chuỗi thành: `head` (85–95% nội dung chính) + `tail` (1–3 từ cuối hoặc hashtag ngắn).
     - Dán `head` an toàn (hỗ trợ cả `<input>/<textarea>` lẫn `contenteditable` / Draft.js bằng `keyboard.insert_text` hoặc clipboard paste tùy môi trường để tránh mất sự kiện React/Draft.js) → nghỉ `250–600ms`.
     - Gõ tay `tail` (hoặc từng cụm nhỏ nếu là tiếng Việt) để tạo dấu vết `keydown/keyup` tự nhiên ở cuối phiên nhập.

##### 3. `actor.scroll_by(delta_y)` & `actor.scroll_read(duration_sec, *, direction="down")`
- Chia `delta_y` thành `N` bước (`4–7` bước) theo đường cong giảm tốc (ease-out: bước đầu lớn, các bước sau nhỏ dần như quán tính bánh xe chuột/trackpad), khoảng cách giữa các bước `20–55ms`.
- `scroll_read(duration_sec)`: lặp lại chu kỳ `scroll_by(220..650px)` → nghỉ đọc log-normal (`1.5–4.5s`) → với xác suất `scroll_reverse_prob` (~14%) cuộn ngược lên `90–240px` như đọc lại.

##### 4. `actor.think_pause(min_s=0.6, max_s=1.8)` & `actor.idle_drift()`
- `think_pause`: sinh thời gian nghỉ theo phân phối log-normal kẹp trong `[min_s, max_s]`, nhân với `persona.think_scale` — thay thế toàn bộ `page.wait_for_timeout(2000)` cố định.
- `idle_drift`: ngay sau khi tải trang (tránh chuột khởi đầu từ `(0, 0)`) hoặc khi đang chờ upload video, di chuột nhẹ vào vùng nội dung hoặc nhích `20–90px` một cách tự nhiên.

##### 5. `actor.warmup(platform)` & `actor.cooldown(platform)`
- Chỉ dùng thao tác tổng quát (**không phụ thuộc CSS selector cứng dễ gãy**):
  - `warmup`: di chuột vào giữa viewport → `scroll_read()` trong `warmup_seconds_range` (20–45s) → dừng nhẹ.
  - `cooldown`: sau khi bấm Publish, giữ phiên mở `12–25s`, di chuột nhẹ / cuộn nhẹ xem trạng thái xử lý trước khi trả kết quả.

---

### Phần C — Kế Hoạch Tích Hợp Có Chọn Lọc Vào Uploaders

Nguyên tắc: **Không thay mù quáng 100% lệnh Playwright.** Phân loại rõ điểm nào nên thay và điểm nào phải giữ nguyên:

| Loại thao tác | Xử lý | Lý do |
| :--- | :--- | :--- |
| Nút chính hiển thị rõ (Next, Post/Publish, Visibility, Radio, Tab, Menu) | **Chuyển sang `actor.click()`** | Điểm anti-bot theo dõi tọa độ click & hành vi chuột kỹ nhất. |
| Ô nhập Caption, Title, Description, Tags | **Chuyển sang `actor.type_text()`** | Tránh dấu vết `.fill()` tức thì; dùng Hybrid Paste cho tiếng Việt & mô tả dài. |
| `wait_for_timeout(...)` / `time.sleep(...)` giữa các bước UI | **Chuyển sang `actor.think_pause()`** | Xóa nhịp thời gian cố định kiểu máy. |
| `set_input_files()` trên `<input type="file">` ẩn | **Giữ nguyên** | Input file bị ẩn CSS, không có bounding box; vẫn chèn `think_pause()` trước/sau khi chọn file. |
| Nút đóng popup/toast khẩn cấp hoặc JS fallback click khi bị overlay che | **Giữ nguyên hoặc fallback an toàn** | Đảm bảo độ ổn định (không tăng tỷ lệ fail upload). |

#### Cách truyền `persona` vào Uploaders (Backward-Compatible)
- Trong `TikTokUploadConfig` (`uploaders/tiktok_uploader.py`) và `UploadConfig` (`uploaders/youtube_uploader.py`), thêm trường tùy chọn:
  ```python
  persona: dict[str, Any] | None = None
  enable_humanize: bool = True
  enable_warmup: bool = False
  ```
- Trong [publisher.py](file:///Users/tranhung/programing/mmo/social_media_poster/src/threadstudio/services/publisher.py), khi lấy profile từ `CamoufoxProvider`, đọc `persona` của profile đó truyền thẳng vào `TikTokUploadConfig` / `UploadConfig`.
- Khi chạy CLI hoặc Donut không truyền `persona` → `HumanActor` tự dùng `HumanPersona.default()`.

---

## 4. Kế Hoạch Kiểm Thử & Xác Minh (Verification Plan)

### 4.1. Unit Tests (Chạy nhanh bằng `pytest`, không cần mạng)
1. **`tests/test_camoufox_fingerprint.py`**
   - Tạo profile mới → kiểm tra có đủ `profile.json`, `fingerprint.json`, `persona.json`.
   - Kiểm tra profile cũ (chỉ có `profile.json`) tự migrate sinh `fingerprint.json` và giữ nguyên qua các lần đọc sau.
   - Kiểm tra đổi `os` trong `update_profile()` tự cập nhật lại `fingerprint.json` khớp OS mới.
2. **`tests/test_human_actor.py`**
   - Mock Playwright `Page` / `Mouse` / `Keyboard` / `Locator`.
   - Kiểm tra 100 lần gọi `actor.click()`: mọi tọa độ đều nằm trong bounding box `[22%, 78%]`, không bao giờ lặp lại chính xác tâm `(50%, 50%)`, và `dwell_time` có độ lệch chuẩn $\sigma > 0$.
   - Kiểm tra `actor.type_text()` có bật `allow_typos=True`: chuỗi cuối cùng sau khi gõ nhầm + `Backspace` phải **khớp chính xác 100%** với `text` đầu vào.
   - Kiểm tra chuỗi tiếng Việt có dấu / chuỗi dài (> `paste_threshold`) tự chuyển sang nhánh **Hybrid Paste** và ra đúng nội dung.
   - Kiểm tra `engine="camoufox"` chỉ gọi 1 lệnh `mouse.move(tx, ty)` (nhường đường cong cho C++), còn `engine="chromium"` sinh nhiều bước Bézier.

### 4.2. Script Xác Minh Fingerprint Persistence (`scripts/verify_camoufox_stealth.py`)
- Mở cùng 1 profile Camoufox **2 lần liên tiếp** (đóng hẳn giữa 2 lần), thu thập bằng JS:
  - `navigator.userAgent`, `navigator.hardwareConcurrency`, `navigator.platform`
  - `screen.width`, `screen.height`, `window.devicePixelRatio`
  - WebGL `UNMASKED_VENDOR_WEBGL` & `UNMASKED_RENDERER_WEBGL`
  - Canvas 2D dataURL hash
  - `Intl.DateTimeFormat().resolvedOptions().timeZone`
- **Tiêu chí đạt (Pass):** 100% giá trị ở Lần 1 và Lần 2 **trùng khớp tuyệt đối**, `navigator.webdriver === false`.

### 4.3. Kiểm Thử Thực Tế (E2E Smoke Test)
- Mở 1 profile kiểm tra thủ công trên `https://www.browserscan.net/` và `https://bot.sannysoft.com/`.
- Upload thử 1 video Draft/Private trên TikTok và 1 video Unlisted trên YouTube có tiêu đề/mô tả tiếng Việt + hashtag để xác nhận không bị mất chữ, không bị trượt click, không vỡ timeout.

---

## 5. Lộ Trình Triển Khai & Definition of Done (DoD)

| Phase | Công việc | File tác động | Definition of Done (DoD) |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Khóa `fingerprint.json` + `persona.json` trong `CamoufoxProvider`, bật `enable_cache=True`, thêm script verify & unit test. | `src/threadstudio/services/camoufox_provider.py`, `tests/test_camoufox_fingerprint.py`, `scripts/verify_camoufox_stealth.py` | Unit test xanh 100%; mở profile 2 lần liên tiếp khớp 100% fingerprint. |
| **Phase 2** | Xây dựng `uploaders/human_actor.py` (`HumanPersona`, `HumanActor`) đầy đủ chuột, phím, Hybrid Paste, cuộn, pause, warm-up + unit test. | `uploaders/human_actor.py`, `tests/test_human_actor.py` | Unit test xanh 100%; test chuỗi tiếng Việt & typo không sai 1 ký tự. |
| **Phase 3** | Tích hợp `HumanActor` vào `tiktok_uploader.py`, `channel_scanner.py` và nối `persona` từ `publisher.py`. | `uploaders/tiktok_uploader.py`, `uploaders/channel_scanner.py`, `src/threadstudio/services/publisher.py` | Test upload TikTok thật (draft/private) & quét kênh chạy mượt không lỗi focus/Draft.js. |
| **Phase 4** | Tích hợp `HumanActor` vào `youtube_uploader.py` và (tùy chọn) thêm cấu hình Warm-up/Fingerprint trên UI. | `uploaders/youtube_uploader.py`, (UI nếu cần) | Test upload YouTube thật (unlisted) chạy mượt trên toàn bộ dialog YouTube Studio. |
