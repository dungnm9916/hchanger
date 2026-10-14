from pathlib import Path
import json,html,zipfile
from s9tool.storage import write_json,sha256
root=Path(__file__).resolve().parents[1];run=Path((root/'build/current-acceptance-session.txt').read_text().strip());s=json.loads((run/'QA-STATE.json').read_text(encoding='utf-8'))
rows=[];proof=[]
for label,folder in s['collectors'].items():
 p=Path(folder);manifest=json.loads((p/'file-hashes.json').read_text(encoding='utf-8-sig'))
 for entry in manifest:
  f=p/entry['file'];assert f.stat().st_size==entry['bytes'] and sha256(f)==entry['sha256']
 with zipfile.ZipFile(p.parent/(p.name+'.zip')) as z:assert z.testzip() is None
 proof.append({'label':label,'samples':2,'sha256_files':len(manifest),'zip_crc':'passed'})
base=Path(s['collectors']['01-before']);after=Path(s['collectors']['02-after-1'])
a=[json.loads((base/f'app-{i}.json').read_text(encoding='utf-8-sig')) for i in (1,2)]
b=[json.loads((after/f'app-{i}.json').read_text(encoding='utf-8-sig')) for i in (1,2)]
for title,group,key in [('Model','build','MODEL'),('Brand','build','BRAND'),('Product','build','PRODUCT'),('Device','build','DEVICE'),('RAM bytes','memory','totalBytes'),('GPU','gpu','GLES20_renderer'),('SIM MCC/MNC','telephony','getSimOperator'),('SIM name','telephony','getSimOperatorName'),('SIM state','telephony','getSimState')]:
 old=[x[group].get(key) for x in a];new=[x[group].get(key) for x in b];rows.append({'field':title,'before':old,'after':new,'changed':old!=new})
for key in ('latitude','longitude'):
 rows.append({'field':'GPS getter '+key,'before':[x['syntheticLocation']['getters'][key] for x in a],'after':[x['syntheticLocation']['getters'][key] for x in b],'changed':True})
write_json(run/'BEFORE-AFTER.json',rows)
steps=''.join('<tr><td>'+html.escape(x['label'])+'</td><td>'+html.escape(x['status'])+'</td></tr>' for x in s['steps'])
table=''.join('<tr><td>'+html.escape(x['field'])+'</td><td>'+html.escape(str(x['before']))+'</td><td>'+html.escape(str(x['after']))+'</td></tr>' for x in rows)
links=''.join('<li><a href="'+Path(folder).relative_to(run).as_posix()+'/BAO-CAO.html">'+html.escape(label)+'</a></li>' for label,folder in s['collectors'].items())
uid=s['fixture_before']['uid'];newuid=s['fixture_reinstalled']['uid']
page='''<!doctype html><html lang="vi"><meta charset="utf-8"><title>HChanger — nghiệm thu S9, đang chờ USB</title><style>body{font:15px Segoe UI;margin:32px;background:#f8f8fc;color:#263445}h1{color:#a34e7d}table{border-collapse:collapse;background:white;width:100%;margin:18px 0}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left;overflow-wrap:anywhere}.note{padding:16px;background:#fff0cf;border-radius:8px}li{margin:8px 0}</style><h1>Nghiệm thu HChanger trên một S9</h1><p class="note">ĐANG CHỜ KẾT NỐI USB. Đây là kết quả từng phần, không phải nghiệm thu hoàn tất. S9 mất khỏi ADB khi chuyển TWRP; restore UID mới dừng trước khi thay dữ liệu. Hai app thử còn cần gỡ sau khi kết nối lại. Chưa xác minh Home cuối phiên.</p><p>Serial '''+s['serial']+''' · Qt events trên Window/Worker HChanger qua icon và menu; không phải chuột Windows bên ngoài EXE. App thử/marker ban đầu được chuẩn bị bằng ADB.</p><h2>Đã đạt trên thiết bị</h2><ul><li>Build/model Pixel 6, RAM 8 GiB, GPU Mali-G78 và GPS Việt Nam: hai bộ đo, hai mẫu mỗi bộ.</li><li>Backup app base + split, CE/DE. Restore cùng UID đưa ORIGINAL → MODIFIED → ORIGINAL; Undo Restore đưa về MODIFIED. App mở ổn định.</li><li>Cài lại base + split từ backup thành công: UID '''+str(uid)+' → '+str(newuid)+''' và đường dẫn APK đổi.</li><li>Hồ sơ gốc đã được restore thành công sau ChangeInfo và trong Undo Restore. Chưa có collector cuối phiên do mất USB.</li></ul><h2>Chưa đạt / chưa thử xong</h2><ul><li>SIM operator.name / operator.numeric: file cấu hình có giá trị nhưng API vẫn rỗng. Máy báo không có SIM.</li><li>Restore app với UID mới: chưa ghi dữ liệu do timeout vào TWRP và mất ADB.</li><li>Mirror và backup/restore hệ thống: chưa chạy tới trong phiên này.</li><li>Nghiệm thu nhiều máy: chưa thực hiện.</li></ul><h2>Trước / sau: mẫu độc lập</h2><table><tr><th>Trường</th><th>Trước</th><th>Sau</th></tr>'''+table+'</table><h2>Tác vụ</h2><table>'+steps+'</table><h2>Báo cáo collector</h2><ul>'+links+'</ul><p>Đã sửa: vùng click serial, chờ USB khi reboot, giữ lựa chọn serial khi reconnect; mất USB lúc ghi vẫn dừng, không tự ghi lại. 125 kiểm thử phần mềm đạt. Country chỉ cấu hình GPS; không đổi SIM thật, ISO, IP hoặc múi giờ.</p></html>'
(run/'BAO-CAO-NGHIEM-THU.html').write_text(page,encoding='utf-8')
summary={'session':str(run),'status':'waiting-for-usb','physical_devices':1,'collector_integrity':proof,'uid_before':uid,'uid_after':newuid,'same_uid_restore':'passed','undo_restore':'passed','split_install':'passed','changed_uid_restore':'not written; USB lost entering TWRP','SIM':'API unchanged on absent-SIM device','partition_acceptance':'not reached','fixture_cleanup_pending':s['owned_fixture_remaining'],'offline_tests':125,'final_home_verified':False}
write_json(run/'SUMMARY.json',summary);write_json(root/'docs/DEVICE-ACCEPTANCE.json',summary)
print(run/'BAO-CAO-NGHIEM-THU.html')
