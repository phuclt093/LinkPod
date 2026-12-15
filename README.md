# LinkPod

**LinkPod** là công cụ desktop tải video & âm thanh siêu nhẹ, miễn phí, không quảng cáo dành cho **Linux** (`.deb` GTK3) và **Windows** (`.exe` / Portable `.NET 4.8`), hỗ trợ **1.000+ nền tảng web** (YouTube 4K/1080p/MP3, Facebook, TikTok, Instagram, X/Twitter, Bilibili, Vimeo, luồng HLS `.m3u8` / `.mp4` trực tiếp).

## Tính năng chính
- **Tải hàng loạt nhiều link cùng lúc:** Dán 1 hoặc nhiều đường dẫn (mỗi dòng 1 link), tự nhận diện nền tảng, tải song song và hiển thị tiến trình, tốc độ, ETA theo thời gian thực.
- **Đầy đủ chất lượng & định dạng:** Tối ưu MP4 (Tốt nhất, 4K 2160p, 2K 1440p, Full HD 1080p, HD 720p, 480p) và tách âm thanh MP3 / M4A chất lượng cao.
- **Hỗ trợ phụ đề, playlist & cookie trình duyệt:** Tự tải phụ đề tiếng Việt/Anh, tùy chọn tải cả playlist hoặc chỉ 1 video, lấy cookie từ Firefox/Chrome/Edge/Brave cho video riêng tư.
- **Tự động cập nhật lõi `yt-dlp` & tự cập nhật ứng dụng 1 chạm:** Khi YouTube/TikTok/Facebook đổi thuật toán, chỉ cần nhấn *Cập nhật yt-dlp* ngay trong ứng dụng.
- **Quản lý lịch sử tải gọn gàng:** Mở video trực tiếp, mở thư mục chứa file, sao chép đường dẫn hoặc tải lại nhanh chóng.

## Cài đặt & Tải về
- Trang chủ: https://linkpod.pages.dev
- Bản phát hành GitHub: https://github.com/phuclt093/LinkPod/releases

## Phát triển & Kiểm thử
```bash
make test   # Kiểm tra cú pháp & chạy unit tests
make run    # Chạy ứng dụng GTK3 trực tiếp trên Linux
make deb    # Đóng gói file .deb vào dist/
```

## Giấy phép
MIT License — thuộc hệ sinh thái **Pod Tools** (OffitPod, SnapPod, KeyPod, Pod Browser, ConvertPod, LinkPod).
