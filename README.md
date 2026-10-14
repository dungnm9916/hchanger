# HChanger S9 v0.3.1 preview

Tool mới viết bằng Python/PySide6 để điều khiển Galaxy S9 Exynos starlte chạy **đúng ROM Extended Android API 32**. Không dùng JAR Pchanger để chạy chức năng và không có login/license server.

## Chạy

Trong gói portable, giải nén toàn bộ rồi chạy `HChanger.exe`. Từ mã nguồn, cần Python 3.12/PySide6; chạy `run.cmd`. ADB và probe ở `data/`.

1. Cột trái: Tìm thiết bị và đánh dấu S9 USB. Emulator và kết nối Wi-Fi được bỏ qua.
2. Tab Đổi thông tin: chọn hồ sơ/model, xem trước/chỉnh. Nhập danh mục JSON hoặc chọn JAR/properties có tham chiếu do bạn cung cấp. Random model chọn cả hồ sơ, không trộn các trường phần cứng độc lập. Có baseline tắt Extended và hồ sơ QA ngày/GPS.
3. Thêm tác vụ rồi bấm Bắt đầu. Nhiều máy chạy tuần tự; hủy chỉ tác động tác vụ chưa bắt đầu.
4. Tab Sao lưu và Khôi phục: bấm Chọn ứng dụng; chọn phân vùng bằng các ô đánh dấu. Danh sách backup có máy nguồn, loại, dung lượng và lịch sử restore.
5. Báo cáo HTML/JSON và log nằm trong thư mục backup. Backup incomplete hoặc sai hash không được restore.

## Phạm vi và giới hạn

ChangeInfo có snapshot trước ghi, không Format Data/flash ROM. Profile restore khôi phục file gốc, quyền và label. App restore có safety backup trước thay thế. Partition restore thay thế các phân vùng đã chọn, chỉ đúng máy nguồn; nếu USB lỗi, không tự ghi lại.

Backup app gồm APK splits và CE/DE, không gồm ảnh/Downloads/shared storage hay khóa Keystore. Hiện chỉ hỗ trợ app người dùng/user 0 và restore cùng máy, APK và API. Đã triển khai ánh xạ UID/SELinux/path mới; nghiệm thu thiết bị cho trường hợp UID mới chưa hoàn tất do mất USB. Không cam kết giữ phiên đăng nhập.

Backup phân vùng là chế độ kết hợp: archive TWRP cho phân vùng CLI hỗ trợ; System/Vendor/EFS có thể dùng cold images khi TWRP không hỗ trợ archive. Không có bootloader/modem/PIT. Data không phải toàn bộ bộ nhớ trong. Cần đủ dung lượng PC và staging trên máy.

Không kèm kho model bên thứ ba trong ZIP: có thể nhập hồ sơ JSON hoặc tham chiếu phần cứng từ JAR của bạn. Import không tự suy ra manufacturer/device/fingerprint; muốn đổi đầy đủ Build, nhập nhóm Build rõ ràng trong JSON. Danh mục nhập lưu cục bộ ở `user-catalog.json`, không đưa vào release. Trường chưa có writer sẽ bị từ chối. Xem `docs/PROTOCOL.md` và `docs/VALIDATION.json` để biết phạm vi bằng chứng.

## CLI

```powershell
$env:PYTHONPATH="$PWD/src"
python -m s9tool.cli --adb data/adb/adb.exe devices
python -m s9tool.cli --adb data/adb/adb.exe --serial SERIAL apps
python -m s9tool.cli --adb data/adb/adb.exe --probe data/probe/S9Probe.apk --serial SERIAL --yes change --profile profiles/s9-test-dates-gps.json
python -m s9tool.cli --adb data/adb/adb.exe --serial SERIAL --yes apps-backup --packages com.example.app
python -m s9tool.cli --adb data/adb/adb.exe --serial SERIAL --yes apps-restore --folder Backups/SERIAL/RUN
python -m s9tool.cli --adb data/adb/adb.exe --serial SERIAL --yes partitions-backup --partitions boot system vendor data
python -m s9tool.cli --adb data/adb/adb.exe --serial SERIAL --yes partitions-restore --folder Backups/SERIAL/RUN
```

## Build/test

`python -m unittest discover -s tests -v` với PYTHONPATH=src. `python build_probe.py` cần Android SDK/JDK có sẵn; không download tự động. `python build_release.py` cần PyInstaller/PySide6; không ghi đè release cũ.

APK probe tự viết, debug để xuất báo cáo qua run-as, không có quyền Internet. Probe tạm được gỡ sau kiểm chứng; app cùng tên đã có thì được giữ nguyên và probe dừng. Probe không đo Play Integrity hoặc native syscall.


## Các chức năng vừa bổ sung

- Icon Xem: mở/tắt scrcpy 3.2 theo đúng serial USB, điều khiển bằng chuột/bàn phím trong cửa sổ mirror. Mirror tự đóng trước khi chạy hàng đợi và khi thoát HChanger. Always View mở lại sau tác vụ thành công; Android phải sẵn sàng.
- Icon APK: chọn một file APK rồi thêm vào hàng đợi. Android kiểm tra chữ ký; không cho phép downgrade tự động. Chưa hỗ trợ XAPK/APKM hoặc tự cài cả thư mục.
- Chọn app: danh sách có ô chọn/tìm kiếm để backup. Kiểm tra hash: thêm tác vụ xác minh SHA-256 bản backup. Hoàn tác restore app: dùng safety backup đã tạo trước lần restore đó, không tự replay khi mất USB.
- CLI `apps-verify --folder ... --yes`: chỉ kiểm tra sau checkpoint written, khi Data/profile đã ghi xong nhưng bước boot/app chưa xác nhận; không ghi lại dữ liệu. Mỗi bước restore và rollback vẫn kiểm tra máy nguồn/API/APK/UID.
- Các tính năng chưa hỗ trợ đã được bỏ khỏi màn hình chính. Chọn model ngẫu nhiên chọn cả hồ sơ nhất quán; đổi thông tin không xóa dữ liệu app.

Nguồn scrcpy: https://github.com/Genymobile/scrcpy ; tài liệu lựa chọn serial: https://github.com/Genymobile/scrcpy/blob/master/doc/connection.md . Bộ scrcpy được lấy từ runtime sẵn có trên PC, không dùng mã engine HChanger/Dchanger cũ. Thông báo bên thứ ba nằm trong data/scrcpy/NOTICE.txt.


## Model và kiểm thử sâu

Danh mục người dùng đã nhập có 1.135 hồ sơ tham chiếu; ô chọn hỗ trợ tìm theo tên model/thương hiệu. Các hồ sơ là dữ liệu tham chiếu, chưa chứng nhận OEM và không chứng minh mọi trường đã mô phỏng được. Khi profile không có Build, probe vẫn đối chiếu model/product tham chiếu; không báo thành công chỉ vì file đã ghi.

Engine hiện cần số nhân CPU tham chiếu bằng CPU vật lý. Ví dụ Pixel 8 tham chiếu 9 nhân trên S9 8 nhân bị chặn trước khi ghi; có thể dùng hồ sơ chỉ đổi các trường khác với CPU override tắt rõ ràng. Runtime.availableProcessors và đường dẫn nhân không tồn tại chưa được engine ROM mô phỏng đầy đủ. Probe mới đo Runtime.availableProcessors.

Bộ kiểm thử sâu chạy collector schema 6 sau từng lượt và giữ app-1/app-2, JSON/HTML/ZIP, cấu hình đầu vào, snapshot, log và báo cáo tổng hợp. Hai mẫu được đối chiếu độc lập. Các kernel proc bị EACCES, GPU version không có tham chiếu, cảm biến không phát event đều được ghi unverified.


## Giao diện 0.2.0

Hồ sơ sẽ áp dụng và kết quả đo trên máy là hai phần riêng. Kiểm tra thông tin chạy app đo tạm trên S9 và mở báo cáo. Mỗi lần đổi đều đo trước và sau, mỗi trạng thái hai mẫu, lưu so sánh HTML/JSON và ảnh màn hình của app đo. Báo cáo phân biệt đã thay đổi, giữ nguyên, không ổn định và chưa đo đủ. Chỉ đo API ứng dụng, không chứng nhận danh tính phần cứng.

Các nút bị khóa khi giao dịch đang chạy. Hủy tác vụ chờ không cắt ngang thao tác đang ghi. Khi hàng đợi kết thúc, giao diện báo số tác vụ thành công hoặc chưa hoàn tất và giữ chi tiết lỗi. Chọn model khởi động và bản xem trước luôn đồng bộ. Hệ thống trả về Android sau khi khảo sát TWRP.

Tên thiết bị do người dùng đặt trong Cài đặt là một giá trị riêng; có thể vẫn là tên cũ dù Build.MODEL đã đổi. Android, board, chip thật và fingerprint giữ nguyên nếu hồ sơ không yêu cầu thay đổi.


## Giao diện Pchanger 4.4 (0.2.1)

Bố cục được dựng lại theo FXML/CSS có trong bộ Pchanger người dùng cung cấp: 1069 × 651, hai tab Change / Backup & Restore, cột máy rộng 320 px, form Brand/Model/Country/Sim/Option Clear/Option Backup và bảng sáu cột. Giữ logo H và phiên bản HChanger. Không sao chép controller hoặc cơ chế kích hoạt. Qt và JavaFX có thể khác nét font/viền; bản này đối chiếu với render tài nguyên gốc, chưa đo pixel với cửa sổ Pchanger đang chạy.

Sáu icon trên máy: Random Info, Change Info, View Phone, Backup & Change, Restore, Install APK. Change/Backup & Change/APK chạy sau xác nhận; Restore chuyển tới tab chọn bản sao. Chuột phải bản sao: Restore / Verify / Undo Restore / Open Folder. Options → Tools chứa kiểm tra thông tin, báo cáo, hồ sơ, cài đặt và hàng đợi. Country, random SIM, xóa dữ liệu, Tắt Google và Auto Install APK vẫn chưa hỗ trợ; hiển thị vô hiệu hóa cùng tooltip.

81 kiểm thử offline đạt, bao gồm hình học giao diện và hành vi click icon. Backend không thay đổi ROM trong lượt chỉnh UI này. Bằng chứng S9 thật thuộc lượt GUI 0.2.0 trước đó; không coi đó là test vật lý mới của giao diện 0.2.1.


## Style 0.2.2

Giữ bố cục Pchanger 4.4, đổi bảng màu sang xám xanh, teal và lavender. Toàn bộ icon trên máy, Reload Devices và hai tab dùng SVG riêng có cùng độ dày nét. Chỉ sửa giao diện; không đổi giao thức ROM hoặc quy trình backup/restore.


## Nút neon 0.2.3

Nút thao tác hồng neon #ff2b9e, hover #ff65b7, pressed #ed238b. Icon và chữ màu tối để dễ đọc. Các nút bị khóa giữ màu xám. Không thay đổi bố cục hoặc chức năng. Random SIM/Country vẫn bị vô hiệu hóa vì chưa có luồng random đã triển khai và kiểm chứng.

## Chuẩn bị từ source

Cài Python 3.12 và `pip install -e .`. Tự cung cấp Android platform-tools tại
`data/adb/`, scrcpy tại `data/scrcpy/` nếu dùng mirror. Các runtime/binary này
không nằm trong Git. Chạy `python build_probe.py` với Android SDK/JDK để tạo
`data/probe/S9Probe.apk`; keystore debug được tạo cục bộ và không commit.
Model catalog nhập riêng ở `user-catalog.json` không nằm trong repository.

Source kiểm thử thiết bị nằm trong `scripts/`. Đặt `HCHANGER_TEST_SERIAL` thành
serial S9 thử nghiệm và `HCHANGER_COLLECTOR_SCRIPT` thành đường dẫn collector
được phép sử dụng. Các script nghiệm thu có ghi hồ sơ/dữ liệu app thử và reboot;
đọc phạm vi script trước khi chạy. Backup, báo cáo và EXE được giữ cục bộ.

125 kiểm thử phần mềm đã đạt. Nghiệm thu một S9 mới đạt từng phần: model/RAM/GPU/GPS,
restore app cùng UID, Undo Restore và cài base/split. SIM API chưa đạt trên máy
không SIM. Restore UID mới và nghiệm thu hệ thống còn cần hoàn thành.
