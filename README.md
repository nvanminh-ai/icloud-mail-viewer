# Mail Viewer
Ứng dụng cá nhân. Người có VIEW_TOKEN có quyền đọc cả hai hộp thư theo UID. Chỉ dùng riêng, qua HTTPS. Dùng mã dài ngẫu nhiên, không dùng chung với mật khẩu iCloud. Không đưa bí mật vào Git.

## Render
Đưa nội dung thư mục này vào gốc repo hoặc đặt Root Directory tương ứng. Tạo Web Service Python mới hoặc dùng Blueprint render.yaml. Giữ dịch vụ Node cũ cho tới khi kiểm thử xong. Chọn gói phù hợp trước khi tạo.
- Python 3.13.9. Build bằng pip install -r requirements.txt
- Start bằng gunicorn --workers 1 --threads 6 --bind 0.0.0.0:$PORT app:app
- Environment bắt buộc gồm VIEW_TOKEN, ICLOUD_EMAIL, ICLOUD_APP_PASSWORD (mật khẩu dành riêng cho ứng dụng).
- Hộp thứ hai cần ICLOUD_EMAIL_2 và ICLOUD_APP_PASSWORD_2. MAILBOX mặc định INBOX.
- Health check /healthz chỉ kiểm tra web. Tìm một địa chỉ có thư gần đây và mở thử thư để xác minh IMAP. Xem stage trong Logs nếu lỗi.

## Chạy trên máy
Cài Python 3.13, chạy python -m pip install Flask==3.1.3 và python -m unittest -v. Đặt biến môi trường như trên trong terminal, chạy python app.py rồi mở http://127.0.0.1:8080. Không cần Gunicorn trên Windows.
## Giới hạn
Chỉ dò header người nhận của 100 thư mới nhất, có thể bỏ sót bí danh nếu thư chuyển tiếp không giữ địa chỉ. Cache header trong RAM 12 giây. Chỉ tải tối đa 256 KiB đầu mỗi thư khi mở, nên thư lớn có thể thiếu nội dung. Không hiển thị ảnh hay tệp đính kèm. Tự làm mới tắt khi mở thư. API trả lỗi sau 18 giây, tác vụ IMAP có thể còn chạy tới khi socket đóng. Trình duyệt chờ 25 giây, có thể cần thử lại khi Render khởi động nguội.
