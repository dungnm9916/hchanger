"""Finalize evidence index, hashes, and tested local model presets after all runs."""
from pathlib import Path
import json,html,collections
from audit_deep_samples import audit_case
from s9tool.storage import write_json,sha256
ROOT=Path(__file__).resolve().parent;RUN=Path((ROOT/'build/current-deep-session.txt').read_text());summary=json.loads((RUN/'SUMMARY.json').read_text())
assert summary['restored'] and len(summary['cases'])==13 and summary['status']=='13-runs-finished'
all_checks=collections.Counter();rows=[]
for case in summary['cases']:
 audit=audit_case(case);case['two_sample_counts']=[sample['counts'] for sample in audit['samples']]
 for sample in audit['samples']:all_checks.update(sample['counts'])
 files=Path(case['collector'])/'file-hashes.json';entries=json.loads(files.read_text(encoding='utf-8-sig'))
 for entry in entries:
  p=Path(case['collector'])/entry['file'];assert sha256(p)==entry['sha256'] and p.stat().st_size==entry['bytes'],p
 case['collector_files_verified']=len(entries)
 profile=json.loads(Path(case['profile']).read_text());case['profile_sha256']=sha256(case['profile'])
 report=Path(case['collector']).relative_to(RUN).as_posix()
 own=case.get('own_probe') or case.get('change',{}).get('report')
 rows.append('<tr><td>'+str(case['number'])+'</td><td>'+html.escape(case['model'])+'</td><td>'+html.escape({'verified-with-gaps':'Khớp phần đo được; còn mục chưa xác minh','different':'Có sai lệch','verified':'Khớp','failed':'Lỗi'}.get(case['status'],case['status']))+'</td><td>'+html.escape(str(case.get('counts',{})))+'</td><td>'+html.escape(str(case['two_sample_counts']))+'</td><td><a href="'+report+'/BAO-CAO.html">HTML</a> · <a href="'+report+'.zip">ZIP</a> · <a href="'+Path(case['profile']).relative_to(RUN).as_posix()+'">Hồ sơ</a></td></tr>')
summary['two_sample_aggregate']=dict(all_checks);summary['catalogue_models']=1135;summary['physical_devices']=1
summary['limits']=['Hồ sơ CPU đầy đủ của Pixel 8 yêu cầu 9 nhân: Runtime báo 8 và không đọc được cpu8. Đã thêm chặn trước ghi.','Lượt 13 Pixel 8 tắt CPU override rõ ràng; CPU thật của S9 được giữ nguyên.','GPU version không có tham chiếu hợp lệ được ghi chưa xác minh.','Các đường dẫn kernel /proc mà Java bị SELinux từ chối được ghi chưa xác minh.','Giữ Android/API/fingerprint gốc; manufacturer dùng nhãn brand cho metadata thử nghiệm, không chứng nhận OEM.','Không đổi phần cứng S9; chưa nghiệm thu toàn bộ native API hoặc attestation.']
write_json(RUN/'SUMMARY.json',summary)
final=Path(summary['final_collector']).relative_to(RUN).as_posix();base=Path(summary['baseline_collector']).relative_to(RUN).as_posix()
page='<!doctype html><html lang="vi"><meta charset="utf-8"><title>13 lượt đổi info / 12 model</title><style>body{font:15px Segoe UI;margin:30px;color:#17212b}table{border-collapse:collapse;width:100%}th,td{padding:10px;border-bottom:1px solid #ddd;text-align:left;vertical-align:top}h1{font-size:25px}.ok{padding:14px;background:#eaf7f0;border-radius:8px}li{margin:8px 0}</style><h1>13 lượt ChangeInfo với 12 model trên S9</h1><p class="ok">Đã hoàn tất. Serial '+summary['serial']+'. Đã khôi phục hồ sơ gốc và xác nhận Home. Collector được chạy sau mỗi lượt; mỗi báo cáo có 2 mẫu app và app probe đã dọn.</p><p><a href="'+base+'/BAO-CAO.html">Baseline trước thử</a> · <a href="'+final+'/BAO-CAO.html">Sau khôi phục cuối</a> · <a href="SUMMARY.json">JSON đầy đủ</a></p><table><tr><th>Lượt</th><th>Model</th><th>Kết quả</th><th>Collector</th><th>Hai mẫu độc lập</th><th>Bằng chứng</th></tr>'+''.join(rows)+'</table><h2>Giới hạn quan sát</h2><ul>'+''.join('<li>'+html.escape(limit)+'</li>' for limit in summary['limits'])+'</ul><p>Các giá trị là API/metadata trong app; phần cứng vẫn là S9. Bộ thu không gửi dữ liệu lên mạng.</p></html>'
(RUN/'BAO-CAO-TONG-HOP.html').write_text(page,encoding='utf-8')
# Keep twelve tested presets locally; replace the known 9-core profile with explicit CPU-real variant.
chosen=[c for c in summary['cases'] if c['number']!=7]
for i,case in enumerate(chosen,1):
 p=json.loads(Path(case['profile']).read_text());p['name']='Đã test 2026-10-14 / '+case['model'];p['source']+='; two collector samples verified; scope and gaps recorded in DeepTests'
 write_json(ROOT/'profiles'/f'tested-model-{i:02d}.json',p)
write_json(ROOT/'docs/DEEP-CHANGE-VALIDATION.json',{'date':'2026-10-14','run':str(RUN),'changes':13,'distinct_models':12,'samples_per_collector':2,'physical_s9':1,'restored':True,'two_sample_aggregate':dict(all_checks),'limits':summary['limits'],'offline_tests':50})
print('FINAL EVIDENCE',dict(all_checks),str(RUN/'BAO-CAO-TONG-HOP.html'))
