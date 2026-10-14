# Country và SIM — HChanger 0.2.4

Country chọn tọa độ tham chiếu GPS của 8 quốc gia. Không đổi IP, locale,
múi giờ hoặc quốc gia của SIM thật. Current tắt override GPS.

SIM chọn tên nhà mạng và MCC/MNC cho PchangerIdentity.properties.
Random SIM chọn trong quốc gia đang chọn; nếu Country là Current thì chọn
trong toàn bộ danh sách. Tên nhập tay chỉ đổi operator.name; bỏ MCC/MNC cũ.
Current bỏ hai trường khỏi hồ sơ. Không đổi IMEI, IMSI, ICCID hoặc SIM thật.

Random Info tạo bản xem trước. Change/Backup & Change chọn theo các ô Random
trước khi xác nhận và đưa hồ sơ vào hàng đợi. Chọn model khác giữ GPS/SIM đã chọn.

Nguồn dữ liệu nhà mạng: bảng carrier_id chính thức AOSP, tải ngày 2026-10-14:
https://android.googlesource.com/platform/packages/providers/TelephonyProvider/+/refs/heads/main/assets/latest_carrier_id/carrier_list.textpb
Chỉ lấy quy tắc MCC/MNC không yêu cầu IMSI/GID/SPN. Phần trích dữ liệu thuộc
AOSP Apache-2.0; bản đóng gói giữ tên nguồn và SHA-256 trong data/regions.json.
Tọa độ thành phố là các điểm tham chiếu gần đúng cho hồ sơ kiểm thử.

Kiểm chứng: 85 kiểm thử offline/Qt đã qua. Tạo preset và hàng đợi được kiểm tra,
không phải bằng chứng SIM API đã đổi trên máy. Hook GPS đã có kiểm chứng ở các
phiên bản trước; preset mới cần thu thập trước/sau trên S9. Bản này không flash ROM.
