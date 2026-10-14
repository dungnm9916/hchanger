"""Customer-facing API comparison, preserving raw evidence alongside it."""
import html
import json
from pathlib import Path

FIELDS=[('build.brand','Thương hiệu'),('build.manufacturer','Nhà sản xuất'),('build.model','Model'),
    ('build.product','Product'),('build.device','Device'),('build.fingerprint','Fingerprint'),
    ('build.release','Android'),('build.api','API'),('gpuVendor','Hãng GPU'),('gpuRenderer','Tên GPU'),
    ('gpuVersion','OpenGL'),('memoryTotal','RAM (bytes)'),('runtimeAvailableProcessors','Số lõi CPU'),
    ('width','Chiều rộng'),('height','Chiều cao'),('dpi','DPI'),('kernelRelease','Kernel'),
    ('latitude','Vĩ độ thử nghiệm'),('longitude','Kinh độ thử nghiệm'),('simOperator','Mã nhà mạng')]

def value(sample,key):
    for part in key.split('.'):
        sample=sample.get(part) if isinstance(sample,dict) else None
    return sample

def comparison(before,after):
    before,after=Path(before),Path(after)
    a=json.loads((before/'report.json').read_text(encoding='utf-8'))
    b=json.loads((after/'report.json').read_text(encoding='utf-8'))
    rows=[]
    for key,title in FIELDS:
        old=[value(s,key) for s in a['samples']];new=[value(s,key) for s in b['samples']]
        status='Chưa đo đủ' if len(old)!=2 or len(new)!=2 or None in old+new else 'Không ổn định' if old[0]!=old[1] or new[0]!=new[1] else 'Đã thay đổi' if old[-1]!=new[-1] else 'Giữ nguyên'
        rows.append({'key':key,'title':title,'before':old,'after':new,'status':status})
    (after/'comparison.json').write_text(json.dumps({'before':str(before),'after':str(after),'rows':rows},ensure_ascii=False,indent=2),encoding='utf-8')
    body=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in (r['title'],r['before'][-1] if r['before'] else '—',r['after'][-1] if r['after'] else '—',r['status']))+'</tr>' for r in rows)
    (after/'comparison.html').write_text('<!doctype html><meta charset="utf-8"><title>HChanger · Trước và sau</title><style>body{font:15px Segoe UI;background:#f7f7fb;color:#252334;margin:40px}table{border-collapse:collapse;background:white;width:100%}td,th{padding:14px;border-bottom:1px solid #eee;text-align:left;overflow-wrap:anywhere}h1{color:#703c99}</style><h1>Thông tin trước và sau khi đổi</h1><p>Máy: '+html.escape(b['device']['serial'])+'</p><p>Đo qua API ứng dụng, hai mẫu mỗi trạng thái. Phần cứng vẫn là S9. GPS là phép thử getter, không phải vị trí GPS thực.</p><table><tr><th>Thông tin</th><th>Trước</th><th>Sau</th><th>Kết quả</th></tr>'+body+'</table><p><a href="report.html">Bằng chứng sau đổi</a></p>',encoding='utf-8')
    return rows
