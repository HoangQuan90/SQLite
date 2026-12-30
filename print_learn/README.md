# Print Learn Server 1.3.0

Kho mã lỗi tự học và lưu hình ảnh cho Zalo Print Bot.

- SQLite tại `/data/print_learn.db`, API cổng **8765**.
- API cũ được giữ nguyên: `POST /learn`, `GET /lookup?code=`, `GET /list`, `POST /log`, `GET /logs`, `GET /health`.
- Lưu ảnh JPEG, PNG, GIF, WebP tối đa 10 MB/ảnh: `POST /image` hoặc `POST /image/from-url` (Zalo CDN HTTPS allowlist).
- Xem ảnh: `GET /image/<id>`; danh sách: `GET /images`; xóa: `DELETE /image?id=<id>`.
- File ảnh được lưu tại `/data/images`, metadata nằm trong SQLite.
- Mã học mới được bot tra trước kho 194 mã gốc trong automation.
- Đặt `token` trong Configuration của add-on để yêu cầu header `X-Token`.
- Chi tiết API và ví dụ upload: xem [DOCS.md](DOCS.md).
