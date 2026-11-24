# Local API v1 — Threads Data & TTS

Tài liệu đặc tả kiến trúc và hướng dẫn sử dụng bộ Local REST API v1 cho 2 tính năng:
1. **Cào dữ liệu Threads & tải toàn bộ media** (đồng bộ).
2. **Quản lý danh sách giọng đọc & tạo file giọng đọc TTS** (đồng bộ).

> **Phạm vi**: Chạy nội bộ trên local (`http://127.0.0.1:8081`), không yêu cầu API Key / JWT. Tất cả file media và audio được lưu trong thư mục `storage/` nằm ngay trong project và trả về dưới dạng **relative path** (tính từ thư mục gốc của project).

---

## 1. Kiến trúc & Cấu trúc thư mục

API v1 được thiết kế theo mô hình **Layered Architecture**, tách hoàn toàn tầng HTTP khỏi tầng Business Logic để dễ test và mở rộng về sau:

```text
src/threadstudio/
├── tts/
│   └── router.py                  # TTSRouter (Provider Registry / Strategy Pattern + VoiceOption.description)
├── services/
│   ├── threads_service.py         # ThreadsService: cào đồng bộ, tải media vào storage/threads/, chuẩn hóa relative path
│   └── tts_service.py             # TTSService: giữ warm TTSRouter, cache content-addressed vào storage/tts/
└── web/
    ├── server.py                  # Wire DI & mount api_v1_error_middleware + register_api_v1_routes
    └── api_v1/
        ├── __init__.py            # Entry point đăng ký toàn bộ router /api/v1/*
        ├── errors.py              # ApiError, ValidationError, ExternalServiceError + error middleware
        ├── threads.py             # POST /api/v1/threads/scrape
        └── tts.py                 # GET /api/v1/tts/voices, POST /api/v1/tts/synthesize
```

### Cấu trúc thư mục lưu trữ trong project
```text
<project_root>/
└── storage/
    ├── threads/
    │   └── <YYYYMMDD_HHMMSS>_<8hex>/
    │       ├── thread_tree.json   # Toàn bộ dữ liệu cây Threads đã chuẩn hóa relative path
    │       └── media/             # Avatar, ảnh, video, audio tải về từ bài viết & bình luận
    └── tts/
        └── tts_<sha256_16>.wav    # File âm thanh WAV 44.1kHz stereo đã chuẩn hóa âm lượng
```

---

## 2. Chuẩn định dạng lỗi (Error Format)

Mọi endpoint thuộc `/api/v1/*` đều trả lỗi qua `api_v1_error_middleware` theo cùng một cấu trúc JSON:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Thiếu trường 'text' hoặc nội dung văn bản rỗng.",
    "details": {}
  }
}
```

| HTTP Status | Error Code | Ý nghĩa |
| :---: | :--- | :--- |
| `400` | `VALIDATION_ERROR` | Payload JSON sai định dạng, thiếu trường bắt buộc hoặc giá trị không hợp lệ. |
| `502` | `THREADS_SCRAPE_FAILED` | Lỗi khi cào bài viết Threads (trình duyệt, mạng, bài viết không tồn tại...). |
| `502` | `TTS_SYNTHESIS_FAILED` | Lỗi từ nhà cung cấp TTS hoặc FFmpeg normalize. |
| `500` | `INTERNAL_ERROR` | Lỗi nội bộ không lường trước. |

---

## 3. Đặc tả API Endpoints

### 3.1. Cào dữ liệu Threads & Tải Media (Đồng bộ)

- **Endpoint**: `POST /api/v1/threads/scrape`
- **Content-Type**: `application/json`

#### Request Body
| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
| :--- | :--- | :---: | :--- | :--- |
| `url` | `string` | Có | — | Link bài viết Threads (`threads.net` hoặc `threads.com`). |
| `comment_mode` | `string` | Không | `"top_likes_with_author"` | Chế độ lọc bình luận: `top_likes_with_author`, `top_likes`, `author_only`, `newest`. |
| `max_comments` | `integer` | Không | `8` | Số lượng bình luận tối đa (`1` – `50`). |
| `min_likes` | `integer` | Không | `2` | Số lượt thích tối thiểu của bình luận (`>= 0`). |
| `scroll_rounds` | `integer` | Không | `7` | Số lần cuộn trang để tải thêm bình luận (`1` – `20`). |

#### Ví dụ `curl`
```bash
curl -X POST http://127.0.0.1:8081/api/v1/threads/scrape \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.threads.net/@example/post/C1234567890",
    "comment_mode": "top_likes_with_author",
    "max_comments": 8
  }'
```

#### Response (`200 OK`)
Toàn bộ đường dẫn `storage_dir`, `thread_json_path`, `avatar_local` và `media[].local_path` (bao gồm cả reply lồng nhau trong `children`) đều là **relative path** tính từ gốc project. Các trường URL gốc (`source_url`, `avatar_url`, `media[].url`) tạm thời được lược bỏ khỏi JSON response để giữ payload gọn nhẹ:

```json
{
  "storage_dir": "storage/threads/20261122_233000_a1b2c3d4",
  "thread_json_path": "storage/threads/20261122_233000_a1b2c3d4/thread_tree.json",
  "thread": {
    "slug": "bai_viet_mau",
    "root": {
      "node_id": "root",
      "role": "root",
      "username": "example",
      "is_author": true,
      "avatar_local": "storage/threads/20261122_233000_a1b2c3d4/media/root_avatar_1234567890.jpg",
      "raw_text": "Nội dung bài viết gốc...",
      "spoken_text": "Nội dung bài viết gốc...",
      "likes": 1200,
      "replies_count": 45,
      "reposts": 30,
      "media": [
        {
          "kind": "image",
          "local_path": "storage/threads/20261122_233000_a1b2c3d4/media/root_image_0_abcdef1234.jpg",
          "duration_sec": 0.0,
          "width": 1080,
          "height": 1350
        }
      ],
      "children": [],
      "chunks": [],
      "enabled": true
    },
    "author_comments": [],
    "top_comments": []
  }
}
```

---

### 3.2. Lấy danh sách tất cả giọng đọc TTS (kèm mô tả)

- **Endpoint**: `GET /api/v1/tts/voices`
- **Query Parameters**:
  - `provider` *(tùy chọn)*: Lọc theo nhà cung cấp (`capcut`, `edge`, `vieneu`).

#### Ví dụ `curl`
```bash
curl http://127.0.0.1:8081/api/v1/tts/voices
# Hoặc lọc theo provider:
curl "http://127.0.0.1:8081/api/v1/tts/voices?provider=edge"
```

#### Response (`200 OK`)
```json
{
  "total": 2,
  "voices": [
    {
      "voice_id": "edge:vi-VN-HoaiMyNeural",
      "provider": "edge",
      "raw_voice": "vi-VN-HoaiMyNeural",
      "display_name": "Hoài My — Nữ Miền Nam (Edge Free)",
      "badge": "Edge",
      "description": "Giọng nữ miền Nam miễn phí từ Microsoft Edge Neural, phát âm rõ ràng, ổn định, hỗ trợ chỉnh tốc độ trực tiếp."
    },
    {
      "voice_id": "edge:vi-VN-NamMinhNeural",
      "provider": "edge",
      "raw_voice": "vi-VN-NamMinhNeural",
      "display_name": "Nam Minh — Nam Miền Bắc (Edge Free)",
      "badge": "Edge",
      "description": "Giọng nam miền Bắc miễn phí từ Microsoft Edge Neural, trầm ấm, mạch lạc, phù hợp tin tức và thuyết minh."
    }
  ],
  "vieneu_installed": false,
  "vieneu_available": false
}
```

---

### 3.3. Tạo file giọng đọc TTS (Đồng bộ, trả JSON chứa relative file path)

- **Endpoint**: `POST /api/v1/tts/synthesize`
- **Content-Type**: `application/json`

#### Request Body
| Trường | Kiểu | Bắt buộc | Mặc định | Mô tả |
| :--- | :--- | :---: | :--- | :--- |
| `text` | `string` | Có | — | Đoạn văn bản cần đọc (không giới hạn 280 ký tự như preview cũ). |
| `voice_id` | `string` | Có | — | Mã giọng lấy từ `GET /api/v1/tts/voices` (VD: `edge:vi-VN-HoaiMyNeural`, `capcut:BV421_vivn_streaming`). |
| `speed` | `float` | Không | `settings.voice_speed` | Tốc độ đọc (`0.5` – `2.0`). |

#### Ví dụ `curl`
```bash
curl -X POST http://127.0.0.1:8081/api/v1/tts/synthesize \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Xin chào, đây là giọng đọc thử nghiệm từ Local API v1.",
    "voice_id": "edge:vi-VN-HoaiMyNeural"
  }'
```

#### Response (`200 OK`)
```json
{
  "file_path": "storage/tts/tts_9f8e7d6c5b4a3210.wav",
  "voice_id": "edge:vi-VN-HoaiMyNeural",
  "speed": 1.25,
  "duration_sec": 3.42,
  "cached": false
}
```
> Nếu gọi lại cùng `text`, `voice_id` và `speed`, server sẽ tái sử dụng file đã sinh trong `storage/tts/` và trả về `"cached": true`.

---

## 4. Hướng dẫn mở rộng (Extensibility)

1. **Thêm nhà cung cấp TTS mới** (VD: OpenAI TTS, ElevenLabs, FPT.AI):
   - Đăng ký qua `router.register_provider("openai", synth_fn, uses_native_speed=False)` mà không cần sửa logic `if/elif` trong `TTSRouter.synthesize_single()`.
2. **Thêm nhóm API mới** (VD: `/api/v1/normalizer/*`, `/api/v1/tts/batch`):
   - Viết service mới trong `src/threadstudio/services/`.
   - Thêm file route mới trong `src/threadstudio/web/api_v1/` và gọi đăng ký trong `register_api_v1_routes()`.
