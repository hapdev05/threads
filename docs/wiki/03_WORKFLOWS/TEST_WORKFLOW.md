# Test workflow

> 2026-12-14 · Status: DETECTED · Scope: testing · Source: bootstrap

## Developer → Agent → User

1. Agent xác định acceptance criteria.
2. Developer/agent thay đổi và chạy kiểm tra tập trung.
3. Trạng thái chuyển `PENDING_USER_TEST` nếu cần người dùng xác nhận.
4. Người dùng trả kết quả và môi trường.
5. Skill chuyển `VERIFIED` hoặc `REOPENED`.
6. Skill đồng bộ đúng trang liên quan.
7. Chỉ `CLOSED` sau audit tài liệu.

## Handoff format
