# Backend

> 2026-12-14 · Status: PENDING_USER_TEST · Scope: settings configuration · Source: AppSettings.load and test_config.py

## Services và responsibilities

`AppSettings.load()` trong `src/threadstudio/core/config.py` đọc
`user_data/settings.json`. Nếu không thể đọc tệp hoặc nội dung UTF-8/JSON
không hợp lệ, hàm ghi cảnh báo kèm đường dẫn rồi trả về cấu hình media và
preset mặc định. Nếu tệp chưa tồn tại, hàm tạo tệp và trả về cấu hình mặc định.

## Endpoints

## Business rules

## Configuration

## Jobs/workers

## Mapping đến data, integration và test
