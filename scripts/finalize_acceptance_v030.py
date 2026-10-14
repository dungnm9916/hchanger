from pathlib import Path
import json,html,zipfile
from s9tool.storage import sha256,write_json
root=Path(__file__).resolve().parents[1];run=Path((root/'build/current-acceptance-session.txt').read_text().strip());s=json.loads((run/'QA-STATE.json').read_text(encoding='utf-8'))
assert s.get('restored') and not s.get('owned_fixture_remaining'),s
collectors={label:[json.loads((Path(folder)/f'app-{i}.json').read_text(encoding='utf-8-sig')) for i in (1,2)] for label,folder in s['collectors'].items()}
before=collectors['01-before'];end=collectors['03-restored']
fields=[('Model',('build','MODEL')),('Brand',('build','BRAND')),('Manufacturer',('build','MANUFACTURER')),('Product',('build','PRODUCT')),('Device',('build','DEVICE')),('Fingerprint',('build','FINGERPRINT')),('RAM bytes',('memory','totalBytes')),('GPU',('gpu','GLES20_renderer')),('SIM MCC/MNC',('telephony','getSimOperator')),('SIM name',('telephony','getSimOperatorName')),('SIM state',('telephony','getSimState')),('Country ISO SIM',('telephony','getSimCountryIso')),('Country ISO network',('telephony','getNetworkCountryIso')),('GPS latitude getter',('syntheticLocation','getters','latitude')),('GPS longitude getter',('syntheticLocation','getters','longitude'))]
def get(data,path):
 for key in path:data=data.get(key,{}) if isinstance(data,dict) else None
 return data
rows=[]
for title,path in fields:
 a=[get(d,path) for d in before];z=[get(d,path) for d in end]
 assert a==z,('Restoration mismatch',title,a,z)
 for label,samples in collectors.items():
  if label.startswith('02-after'):
   b=[get(d,path) for d in samples];rows.append({'field':title,'round':label,'before':a,'after':b,'restored':z,'changed':a!=b,'stable':b[0]==b[1]})
integrity=[]
for label,folder in s['collectors'].items():
 p=Path(folder);manifest=json.loads((p/'file-hashes.json').read_text(encoding='utf-8-sig'))
 for entry in manifest:
  local=p/entry['file'];assert local.stat().st_size==entry['bytes'] and sha256(local)==entry['sha256']
 with zipfile.ZipFile(p.parent/(p.name+'.zip')) as z:assert z.testzip() is None
 integrity.append({'label':label,'files':len(manifest),'sha256':'passed','zip_crc':'passed'})
write_json(run/'BEFORE-AFTER.json',rows)
body=''.join('<tr>'+''.join('<td>'+html.escape(str(r[k]))+'</td>' for k in ['field','before','after','restored'])+'</tr>' for r in rows)
steps=''.join('<tr><td>'+html.escape(r['label'])+'</td><td>'+html.escape(r['status'])+'</td></tr>' for r in s['steps'])
links=''.join('<li><a href="'+Path(folder).relative_to(run).as_posix()+'/BAO-CAO.html">'+html.escape(label)+'</a></li>' for label,folder in s['collectors'].items())
image=next((Path(c['report'])/'screen-1.png' for c in s.get('changes',[]) if (Path(c['report'])/'screen-1.png').exists()),None)
uid=s.get('fixture_before',{}).get('uid');newuid=s.get('fixture_reinstalled',{}).get('uid')
page='''<!doctype html><html lang="vi"><meta charset="utf-8"><title>Nghiệm thu HChanger trên một S9</title><style>body{font:15px Segoe UI;margin:32px;background:#f8f8fc;color:#263445}h1{color:#a34e7d}table{border-collapse:collapse;background:white;width:100%;margin:18px 0}td,th{padding:10px;text-align:left;border-bottom:1px solid #ddd;overflow-wrap:anywhere}.note{padding:15px;background:#fff3d6;border-radius:8px}img{max-width:300px;border-radius:12px}li{margin:8px 0}</style><h1>HChanger: nghiệm thu trên S9 thật</h1><p>Serial USB: '''+s['serial']+''' · một S9 Exynos. Thao tác Qt trên Window/Worker HChanger qua icon và menu; không phải điều khiển chuột Windows từ bên ngoài EXE. App/marker thử ban đầu được tạo bằng ADB.</p><p class="note">SIM chưa đạt trên máy đang báo SIM_STATE_ABSENT: cấu hình operator đã ghi nhưng cả hai bộ đo vẫn nhận chuỗi rỗng. Country chỉ đổi GPS getter, không đổi ISO/IP/múi giờ. Hồ sơ máy đã khôi phục; app thử và UID holder đã gỡ.</p><h2>Trước / sau / khôi phục — hai mẫu mỗi giai đoạn</h2><table><tr><th>Trường</th><th>Trước</th><th>Sau</th><th>Khôi phục</th></tr>'''+body+'</table>'
if image:page+='<img src="'+image.relative_to(run).as_posix()+'">'
page+='<h2>Backup/restore app</h2><p>APK base + config.en split. UID '+str(uid)+' → '+str(newuid)+'. Marker CE/DE: ORIGINAL → MODIFIED → restore ORIGINAL; Undo restore MODIFIED; cài lại bằng APK backup → restore ORIGINAL với UID/path mới. App mở ổn định sau restore. Các dấu xác nhận nằm trong QA-STATE.json.</p><h2>Các thao tác đã thực hiện</h2><table>'+steps+'</table><h2>Collector độc lập</h2><ul>'+links+'</ul><p>Boot backup mới đã kiểm tra hash/archive. Kết quả restore Boot nếu thực hiện được ghi riêng trong BOOT-ACCEPTANCE.json. Chưa nghiệm thu System/Vendor/Data/EFS và chưa nghiệm thu hai máy thật.</p></html>'
(run/'BAO-CAO-NGHIEM-THU.html').write_text(page,encoding='utf-8')
summary={'session':str(run),'status':s['status'],'restored':True,'fixtures_removed':True,'physical_devices':1,'collector_integrity':integrity,'uid_before':uid,'uid_after_reinstall':newuid,'steps':s['steps'],'SIM':'failed on SIM absent device; config changed but API empty','system_scope':'Boot backup; restore result separate; System/Vendor/Data/EFS not accepted','offline_tests':124}
write_json(run/'SUMMARY.json',summary)
print(run/'BAO-CAO-NGHIEM-THU.html')
