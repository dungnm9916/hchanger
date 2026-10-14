# HChanger UI preview

Mở `HChanger.cmd` tại thư mục tools_hchanger. Bản giao diện dùng Python/PySide6 đã có trên PC này.

Bố cục tham khảo tài nguyên FXML của Pchanger: danh sách máy bên trái, các nút Random Info / Change Info / Backup & Change / Restore ngay bên dưới, tab Change và Backup & Restore bên phải. Logo H được vẽ mới; giao diện nền tối / tím giống HChanger cũ, có tab Cài đặt và nhật ký hoạt động.

- Mở giao diện không tự quét USB hoặc chạy tác vụ.
- Reload Devices chỉ đọc danh sách USB khi người dùng bấm.
- Form và JSON đồng bộ. Hồ sơ vẫn được kiểm tra trước khi thêm ChangeInfo vào hàng đợi.
- Nút Restore ở cột trái mở thư viện backup; chọn bản cụ thể rồi bấm Restore bản đã chọn.
- Các thao tác với máy được thêm vào hàng đợi và chỉ chạy khi bấm Chạy hàng đợi.
- Tìm kiếm backup lọc ngay trên bảng. Mở thư mục dùng thư mục của bản đang chọn.
- File CMD hiện dùng Python cài trên PC này; bản EXE portable chưa được đóng gói trong bước UI.

Kiểm tra ngày 2026-10-14: 39 kiểm thử backend qua; smoke UI kiểm tra khởi động không truy cập thiết bị, đồng bộ form/JSON, tab và cửa sổ 1100×760 / 1000×700. Tham khảo UI cũ tại tools/HChanger/tool/hchanger/ui: thanh tiêu đề gọn, menu, thẻ máy, tab tiếng Việt và log thu gọn. Mã engine của bản cũ không được nhập vào dự án mới. Có ảnh hchanger-change.png và hchanger-backup.png trong build. Chưa chạy lại chức năng trên S9 trong bước này; chờ người dùng kết nối máy.

Các nút Xem / APK trên thẻ máy được giữ ở vị trí tương tự bản cũ nhưng đang vô hiệu hóa vì tiện ích độc lập thuộc giai đoạn sau.


## Bố cục Dchanger (bản hiện tại)

Tham khảo `tools/gchanger-py/ui/main_window.py`, `tab_change.py`, `device_card.py`, `tab_backup_restore.py` và `theme.qss` bằng phân tích tĩnh. Đây là mã UI Dchanger-py có sẵn, chưa đối chiếu trực tiếp cửa sổ EXE Dchanger-X. Giữ thương hiệu HChanger và engine mới độc lập.

Hai tab chính: Đổi thông tin và Sao lưu & Phục hồi. Form Brand/Model/Country/Sim, Option Clear/Backup; Information Device hiển thị hồ sơ xem trước. Mục Nâng cao chứa JSON, Build và GPS. Cài đặt nằm trong menu Tùy chọn. Thẻ máy dùng nút biểu tượng Random/Đổi/Xem/APK; Xem/APK chưa hỗ trợ. Country và Random từng trường vô hiệu hóa; dùng Random Info chọn cả hồ sơ nhất quán. Option Clear chỉ đổi thông tin; Option Backup chọn hồ sơ hoặc hồ sơ + app.

Bảng backup dùng Name, Date Created, Last Restore, Total, Type, Size, cộng máy nguồn và trạng thái toàn vẹn. Không đổi định dạng backup. Kiểm tra UI chạy hoàn toàn trên PC, không truy cập S9.


Cập nhật chức năng: icon Xem và APK đã bật trên Android; Always View đã nối mirror. Mirror dùng serial cố định, có log riêng và chỉ quản lý tiến trình do phiên HChanger này mở. Icon Backup/Restore dùng cùng kích thước/style như bốn nút trên. Chọn app mở danh sách ô chọn. Kiểm tra hash và hoàn tác restore app đã nối backend. Các ghi chú Xem/APK vô hiệu hóa ở các bản UI trước là lịch sử, không còn áp dụng.
