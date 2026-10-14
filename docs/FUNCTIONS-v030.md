# HChanger 0.3.0 — chức năng và giới hạn nghiệm thu

## Random / nhiều S9
Random chỉ chọn model có đủ nhóm Build nhất quán, không chọn tham khảo thiếu Build
hoặc CPU khác 8 nhân. Mỗi máy nhận hồ sơ Random riêng, có seed riêng. Country GPS
và nhà mạng MCC/MNC chọn cùng vùng; xem danh sách hồ sơ sẽ ghi trong xác nhận.
500 lượt Random được kiểm thử offline. Chưa thay thế nghiệm thu trên hai S9 thật.

Hàng đợi chạy tuần tự. Khóa hệ điều hành theo serial dùng chung giữa các bản portable
và các thư mục backup của cùng người dùng Windows. Mỗi lần chạy lưu Queue/*.json
với tác vụ chờ, đang chạy và kết quả. Options → Tools → Tác vụ xem trạng thái.
Tool không tự phát lại tác vụ khi mở lại; checkpoint đang ghi cần kiểm tra riêng.
Lỗi USB, hết thời gian ADB và lỗi ổ đĩa dừng các tác vụ chưa bắt đầu.

## Backup / Restore app
Thu APK base và splits, kiểm tra hash với máy nguồn, force-stop, vào TWRP rồi thu
CE/DE và SELinux labels. Đối chiếu inventory SHA-256 độc lập. Thiếu quyền/CE bị khóa,
thiếu dung lượng hoặc lỗi hash giữ backup ở trạng thái chưa hoàn tất, ghi lỗi manifest.
Backup chứa snapshot hồ sơ độc lập; không chứa ảnh, Downloads hoặc bộ nhớ dùng chung.

Restore mặc định cùng máy, user 0, cùng Android API và đúng phiên bản app. Base/split
phải khớp toàn bộ bytes; app khác APK/chữ ký/phiên bản bị từ chối trước thay dữ liệu.
App chưa cài: chuột phải backup App → Cài APK từ backup (base + mọi split). Bước này
không ghi đè/downgrade app hiện có; kiểm tra package/version/hash sau cài.

Restore sao lưu dữ liệu hiện tại trước, lập ánh xạ UID hiện tại, lấy SELinux MCS từ
root app của safety backup vừa thu, sửa symlink thư viện sang vị trí APK hiện tại.
Không tính MCS theo công thức UID. Thiếu label/ánh xạ hoặc link sang package khác
thì dừng trước thay dữ liệu. Sau giải nén: kiểm tra ownership, label, inventory SHA,
boot/Home và app mở ổn định. Không cam kết Android Keystore hoặc phiên đăng nhập.

Chuột phải backup → Kiểm tra sau khôi phục dùng checkpoint đã ghi xong; không ghi lại.
Undo Restore khôi phục safety backup cùng máy. UID/path mapping mới đã kiểm thử mô
phỏng, cần nghiệm thu APK split và UID thay đổi trên S9 thật.

## Backup / Restore hệ thống
TWRP phát hiện block và dung lượng theo fstab. Boot/System/Vendor/Data là lựa chọn
mặc định; Recovery/EFS tùy chọn. Data không gồm shared storage. Không bootloader,
modem/PIT. Native TWRP hoặc cold raw gzip theo khả năng phân vùng đã phát hiện.

Trước backup: kiểm tra dung lượng PC và dung lượng điện thoại cho native TWRP.
Manifest ghi trạng thái từng phân vùng; chỉ hoàn tất sau hash và archive validation.
Restore kiểm tra toàn bộ gzip/tar, boot header, source serial trong recovery, block,
size, method và dung lượng staging trước khi ghi. EFS luôn cùng máy nguồn.
Checkpoint ghi phân vùng đang ghi/đã ghi. Mất USB không tự thử lại; không hủy cưỡng
bức giữa giao dịch. Sau ghi: readback image, boot/Home rồi cập nhật restore history.

Nếu đã ghi xong nhưng boot xác minh thất bại: Kiểm tra sau khôi phục xác nhận Home
mà không ghi lại. Nếu checkpoint còn writing, thao tác này từ chối.

## Kiểm chứng phiên bản
120 kiểm thử offline/Qt qua, gồm 500 Random, roundtrip app với dữ liệu biết trước,
base/split, UID và APK path thay đổi, sai APK/phiên bản, SELinux thiếu, archive traversal,
hash lỗi, backup thiếu, hết dung lượng PC/điện thoại, USB/timeouts, checkpoint gián đoạn,
khóa nhiều thư mục, hàng đợi nhiều serial, nút/confirm/cancel/progress/error của UI.

Đây là hoàn thiện triển khai phần mềm. Phiên này không ghi phân vùng hay đổi info máy
thật. Các kiểm chứng thiết bị của phiên bản trước vẫn được lưu riêng; không gán chúng
cho UID remap, preset SIM mới hoặc restore toàn bộ hệ thống ở 0.3.0.

Cần nghiệm thu tiếp: SIM API trước/sau; APK split + UID thay đổi; các phân vùng được
chọn trên S9 thử nghiệm; hai S9 USB đồng thời. Tắt Google, Auto Install APK và Option
Clear vẫn tắt vì chưa thuộc phạm vi chức năng đã triển khai.
