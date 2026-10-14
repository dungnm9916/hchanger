# HChanger 0.3.1

Sửa ba lỗi phát hiện khi nghiệm thu S9:
- Toàn bộ dòng serial có thể click, kể cả khoảng trống bên phải.
- Chờ kết nối lại USB trong giai đoạn reboot Android/TWRP. Mất USB khi đang
  ghi vẫn dừng hàng đợi; không tự reboot hoặc phát lại lệnh ghi.
- Giữ serial đã chọn khi mất kết nối rồi cắm lại; không tự chọn máy khác.
- Ghi JSON atomic có retry ngắn khi OneDrive/Windows giữ handle file.

125 kiểm thử phần mềm đạt. Nghiệm thu thiết bị hiện mới từng phần:
Build/model/RAM/GPU/GPS đạt; restore app cùng UID và Undo Restore đạt;
cài lại base + split đạt, UID 10316 → 10318. SIM API vẫn rỗng trên máy không SIM.
Restore UID mới dừng trước thay dữ liệu do mất USB khi vào TWRP. Mirror và hệ thống
chưa chạy tới trong phiên này. Hai app thử còn cần cleanup khi S9 kết nối lại.
Xem DEVICE-ACCEPTANCE.json và báo cáo Acceptance trên PC. Không coi đây là nghiệm
thu hoàn tất hay chứng nhận mọi chức năng Pchanger.
