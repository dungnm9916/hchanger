# Giao thức và bằng chứng khảo sát

## Nguồn đọc

- JAR `Pchanger-4.4-Extended.jar`: tài nguyên FXML, constant pool và bytecode, không chạy luồng license.
- `Profiles`, `RecoveryIdentity`, `RecoveryTransaction`, `PreparedProfile`, `ModelHardware` và tài nguyên apply-profile.
- FXML có Backup & Change, Restore, Last Restore và Total. Lớp obfuscated V chứa đường `/sdcard/TWRP/BACKUPS` và lệnh tar; T chứa marker `/sdcard/restore`, `/sdcard/restoreDir`. Các chuỗi này không đủ chứng minh backup thương mại đầy đủ hoặc chuyển phiên đăng nhập sang máy khác.
- TWRP 3.7.0_9-0 trên S9 thật: `twrp --help`, `/etc/recovery.fstab`, mount table và Toybox. Nguồn CLI gốc: https://github.com/TeamWin/android_bootable_recovery/blob/android-9.0/openrecoveryscript.cpp

## ChangeInfo độc lập

ROM được nhận diện bằng 7 SHA-256 trong `rom.HASHES`; chỉ ghi khi TWRP nhận dạng starlte và SYSTEM được mount đúng block theo by-name. Không sửa framework/native hoặc license.

`schema=1` Java Properties được ghi đồng bộ vào `/system/Utils/PchangerExtra.properties` và `/system/etc/PchangerExtra.properties`. Identity riêng ở `/system/etc/PchangerIdentity.properties`. Build brand/manufacturer/model/name/device và fingerprint được sửa ở system build.prop và system_ext build.prop, không sửa API/Android version, bootloader, modem, vendor hoặc attestation.

Backup profile lưu các file gốc cùng mode, UID/GID và SELinux label, bao gồm trạng thái file chưa tồn tại. Ghi tạm, readback hash/label rồi rename. Snapshot người dùng không phải snapshot giao dịch thương mại Pchanger và không dùng để flash phân vùng.

## Backup/restore app

APK/base/splits được đọc trong Android user 0. Force-stop rồi reboot recovery, phát hiện CE `/data/data/<package>` hoặc `/data/user/0/<package>` và DE `/data/user_de/0/<package>`, lưu hash nội dung và label MCS. Trên S9 này CE ở /data/data; bind mount /data/user/0 chỉ có trong Android. Stream dùng exec-out để tránh CRLF làm hỏng tar. Không lấy shared storage, cache bên ngoài, Android Keystore hoặc file hệ thống toàn cục.

Restore mặc định cùng serial/API, chỉ khi app đã cài đúng APK và UID. Cần dữ liệu đã mở khóa trong recovery. UID khác bị chặn trước khi thay dữ liệu: chưa có mapping SELinux MCS được kiểm chứng. APK chưa cài có thể cài bằng CLI install-backup-apk, nhưng nếu UID được cấp lại khác thì chưa restore dữ liệu. Đây là giới hạn rõ ràng của preview, không hứa giữ login.

## Backup/restore phân vùng

TWRP CLI trên máy chỉ có cờ BSDR cho Boot/System/Data/Recovery. Fstab thực tế đánh dấu `/system` và `/vendor` backup=0, cung cấp `/system_image` và `/vendor_image` riêng. Tool không giả rằng cờ V/E là Vendor/EFS.

Boot/Data/Recovery dùng cơ chế archive TWRP, có marker thành công, digest do TWRP sinh và SHA-256 trên PC. System khi backup=0, Vendor và EFS dùng ảnh gzip của block được phát hiện từ fstab, đọc/ghi trong TWRP, kiểm tra kích thước và hash. Đây là chế độ kết hợp TWRP + cold images, hiển thị rõ method trong manifest. Không lấy PIT/bootloader/modem.

Restore chỉ về serial nguồn với bố cục và kích thước khớp; raw write chỉ khi unmount. Không tự retry dd/restore khi USB lỗi. Checkpoint nằm cạnh backup; chạy lại restore là thao tác người dùng chủ động, không tự replay giao dịch.

## Phạm vi hook

| Nhóm | Writer | Kiểm chứng |
|---|---|---|
| Build model/brand/manufacturer/product/device/fingerprint | build.prop | Java Build qua probe |
| GPS getter, ngày cài/update | Extended properties | Probe Location với đầu vào kiểm soát, PackageInfo |
| Display/RAM/kernel | Extended properties, yêu cầu tham chiếu | Java Display/MemoryInfo/Os.uname |
| CPU Java, bước chân | Khóa Extended quan sát được | Chưa đủ acceptance trên phần cứng; ghi rõ unverified |
| GPU, operator, metadata sensor | Identity properties | Writer có; chưa có phép đo đầy đủ trong probe preview |
| IMEI/IMSI/Android ID/MAC, camera, attestation | Chưa có writer độc lập xác minh | Không hỗ trợ; không tạo thông báo thành công giả |

Kho model của JAR không được phân phối trong EXE. Người dùng nhập hồ sơ JSON có nguồn/tham chiếu; không random các đặc tính phần cứng độc lập.


## Build properties và lỗi được tìm khi nghiệm thu

Hai file gốc chỉ có ro.product.system.* và ro.product.system_ext.*. Chỉ thay các giá trị đó không đủ đổi Java Build.MODEL/PRODUCT trên S9 này. Writer thêm các khóa base ro.product.brand/manufacturer/model/name/device rõ ràng, đồng thời cập nhật khóa partition và identity.model của ROM. Android 12 chỉ suy ra các trường base từ phân vùng nếu chúng chưa được đặt: https://raw.githubusercontent.com/aosp-mirror/platform_system_core/android-12.0.0_r1/init/property_service.cpp (property_initialize_ro_product_props). Không ghi vendor hoặc thay phiên bản Android/bootloader.

Require Data kiểm tra mount thật trước khi gọi twrp mount; một lệnh mount lặp đã treo trên máy thử. Inventory app lưu byte UTF-8 để tránh CRLF kép; parser bỏ dòng trống nhưng vẫn so từng hash và chặn đường dẫn trùng. Xác nhận app mở dùng resolve-activity/am start -W và hai lần PID liên tiếp, thay cho đọc PID ngay sau monkey.
