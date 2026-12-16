# LinkPod Remote Server (Docker / VPS)

Backend siêu nhẹ (chỉ dùng Python stdlib + `yt-dlp` + `ffmpeg`) cho phép bạn tự host API tải video trên **Oracle Cloud Free Tier** hoặc bất kỳ VPS Ubuntu/Debian nào để sử dụng trực tiếp trên **https://linkpod.pages.dev** và **LinkPod Browser Extension** mà không cần cài ứng dụng desktop.

## 1. Chạy nhanh bằng Docker (3 dòng lệnh)
```bash
git clone https://github.com/phuclt093/LinkPod.git
cd LinkPod/server
docker compose up -d --build
```
Kiểm tra hoạt động:
```bash
curl http://localhost:17890/api/ping
```

## 2. Bật HTTPS miễn phí để nối vào `https://linkpod.pages.dev`
Trình duyệt yêu cầu kết nối **HTTPS** khi gọi từ trang `https://linkpod.pages.dev` sang VPS từ xa. Cách nhanh nhất là dùng **Caddy** hoặc **Cloudflare Tunnel (`cloudflared`)**:
```bash
# Cách nhanh không cần mua tên miền (Cloudflare Quick Tunnel):
cloudflared tunnel --url http://127.0.0.1:17890
```
Sau đó copy đường dẫn `https://xxxx.trycloudflare.com` (hoặc tên miền riêng của bạn) dán vào mục **⚙ Kết nối Server VPS** trên `https://linkpod.pages.dev` hoặc trong **Extension LinkPod**.

## 3. Biến môi trường hỗ trợ
| Biến | Mặc định | Mô tả |
|---|---|---|
| `LINKPOD_PORT` | `17890` | Cổng lắng nghe |
| `LINKPOD_API_KEY` | *(rỗng)* | Khóa bảo mật gửi qua header `X-LinkPod-Key` |
| `LINKPOD_COOKIES_FILE` | *(rỗng)* | Đường dẫn `cookies.txt` (khuyên dùng nếu VPS bị YouTube yêu cầu xác minh) |
| `LINKPOD_MAX_CONCURRENT` | `2` | Số luồng tải song song tối đa |
| `LINKPOD_FILE_TTL` | `1800` | Tự xóa file tạm sau số giây (mặc định 30 phút) |
