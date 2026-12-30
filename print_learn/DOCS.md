# Print Learn Server (HAOS add-on)

Kho mã lỗi tự học cho Zalo Print Bot. SQLite nằm ở `/data/print_learn.db`;
ảnh được lưu thành file trong `/data/images`. Cả hai đều nằm trong vùng dữ
liệu của add-on, tồn tại qua restart và được đưa vào backup add-on.

## API (cổng 8765)

- `POST /learn` — JSON `{"code":"E999","text":"...","group_id":"..."}`.
- `GET /lookup?code=E999` — tra một mã.
- `GET /list` — danh sách mã đã học.
- `DELETE /learn?code=E999` — xóa mã đã học.
- `POST /log` — thêm nhật ký sửa chữa.
- `GET /logs`, `GET /logs.csv` — xem / xuất nhật ký.
- `GET /health` — kiểm tra server.

## Lưu và lấy hình ảnh

Gửi nội dung ảnh nhị phân trực tiếp (không Base64) tới `POST /image` hoặc gửi URL ảnh Zalo qua `POST /image/from-url` (xem ví dụ bên dưới):
- Header `Content-Type: image/jpeg`, `image/png`, `image/gif` hoặc `image/webp`.
- Header tùy chọn `X-Image-Name: ten-anh.jpg`.
- Header tùy chọn `X-Image-Code: E999` để gắn ảnh với mã lỗi.
- Header tùy chọn `X-Image-Group: group-id` để gắn ảnh với nhóm Zalo.
- Header tùy chọn `X-Image-Log-Id: 123` để gắn ảnh với nhật ký sửa chữa.
- Kích thước tối đa: 10 MB mỗi ảnh.

Ví dụ:
```bash
curl -X POST "http://<IP-HA>:8765/image" \
  -H "Content-Type: image/jpeg" \
  -H "X-Image-Name: loi-may-in.jpg" \
  -H "X-Image-Code: E999" \
  --data-binary "@loi-may-in.jpg"
```

API trả về `id` và `url`. Dùng `GET /image/<id>` để xem/tải ảnh,
`GET /images` để liệt kê (có thể lọc bằng `?code=E999` hoặc
`?group_id=...`), và `DELETE /image?id=<id>` để xóa.

Chỉ chấp nhận ảnh có chữ ký JPEG, PNG, GIF hoặc WebP hợp lệ. File ảnh được
đặt tên ngẫu nhiên để tránh ghi đè và metadata được lưu trong SQLite.

## Tùy chọn bảo mật

Đặt `token` trong cấu hình add-on. Khi bật token, mọi request API phải gửi
header `X-Token` tương ứng. Nếu để trống, API không yêu cầu token; chỉ nên
dùng trong mạng nội bộ tin cậy.

## Home Assistant

Automation gọi add-on qua `http://<IP-LAN-cua-may-HA>:8765`.

### Nhận ảnh trực tiếp từ webhook Zalo

Home Assistant có thể gửi trường `data.content.href` cùng tiêu đề và group ID:

```yaml
rest_command:
  print_learn_save_image_url:
    url: "http://192.168.1.100:8765/image/from-url"
    method: POST
    content_type: "application/json"
    payload: >-
      {{ {"url": image_url, "title": image_title, "group_id": group_id} | to_json }}
```

Không gửi `previewThumb` hoặc `thumb`; dùng URL gốc trong `content.href`. API hiện allowlist đúng hostname Zalo đã quan sát trong trace: `photo-stal-13.zdn.vn`. Nếu Zalo thay CDN hostname, cần bổ sung hostname sau khi xác minh.
