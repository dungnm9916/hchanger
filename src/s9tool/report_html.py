"""Readable verification reports; raw JSON evidence remains a separate file."""
import html
import json
from pathlib import Path


def readable_report_path(path):
    """Render old reports without changing their original evidence files."""
    path=Path(path);source=path.parent/'report.json'
    if not source.is_file():return path
    if source.stat().st_size>32*1024**2:raise ValueError('Báo cáo quá lớn để hiển thị')
    report=json.loads(source.read_text(encoding='utf-8'))
    if isinstance(report.get('samples'), list):
        from .otistx_observations import summarize
        report['observation_review']=summarize(report['samples'])
    result=path.parent/'report-readable.html'
    text=verification_html(report)
    if (path.parent/'comparison.html').is_file():
        text+='<p><a href="comparison.html">Xem bảng thông tin trước và sau</a></p>'
    result.write_text(text,encoding='utf-8')
    return result

LABELS={'cpu.maxFrequenciesKHz':'Tần số tối đa theo lõi CPU','cpu.identities':'Định danh lõi CPU',
    'cpu.streamMaxFrequenciesKHz':'Tần số CPU qua luồng đọc Java',
    'cpu.randomAccessMaxFrequenciesKHz':'Tần số CPU qua đọc truy cập ngẫu nhiên',
    'operator.networkNumeric':'Mã nhà mạng ứng dụng đọc qua API mạng',
    'operator.networkName':'Tên nhà mạng ứng dụng đọc qua API mạng',
    'kernel.uptimeBaseMillis':'Mốc thời gian hoạt động đã cấu hình',
    'gps.verticalAccuracy':'Độ chính xác độ cao thử nghiệm',
    'gps.speedAccuracy':'Độ chính xác tốc độ thử nghiệm','gps.bearingAccuracy':'Độ chính xác hướng thử nghiệm',
    'cpu.runtimeAvailableProcessors':'Số lõi CPU ứng dụng đọc được','operator.numeric':'Mã nhà mạng',
    'operator.name':'Tên nhà mạng','gpu.vendor':'Hãng GPU','gpu.renderer':'Tên GPU','gpu.version':'Phiên bản OpenGL',
    'display.size':'Kích thước màn hình','display.dpi':'Mật độ điểm ảnh','memory.totalBytes':'Dung lượng RAM (byte)',
    'kernel.release':'Phiên bản kernel','kernel.version':'Thông tin kernel','gps.latitude':'Vĩ độ thử nghiệm',
    'gps.longitude':'Kinh độ thử nghiệm','gps.altitude':'Độ cao thử nghiệm','gps.speed':'Tốc độ thử nghiệm',
    'gps.accuracy':'Độ chính xác thử nghiệm','gps.bearing':'Hướng thử nghiệm',
    'install.firstMillis':'Thời điểm cài đặt','install.updateMillis':'Thời điểm cập nhật',
    'build.brand':'Hãng','build.manufacturer':'Nhà sản xuất','build.model':'Model','build.product':'Product',
    'build.device':'Device','build.fingerprint':'Fingerprint','legacy.values.SerialNo':'Serial ứng dụng',
    'legacy.values.IMEI':'IMEI','legacy.values.Meid':'MEID','legacy.values.SimOperator':'Mã nhà mạng native',
    'legacy.values.SimOperatorName':'Tên nhà mạng native'}


def field_title(key):return LABELS.get(key,key.replace('legacy.values.','').replace('legacy.kernel.','Kernel · '))


def readable(value):
    if value is None or value==[]:return 'Chưa đo được'
    if isinstance(value,bool):return 'Bật' if value else 'Tắt'
    if isinstance(value,list):
        return ' · '.join(dict.fromkeys(readable(item) for item in value))
    if isinstance(value,dict):return 'Thông tin tổng hợp'
    return str(value) if value!='' else 'Giá trị rỗng'


def verification_html(report):
    esc=lambda value:html.escape(str(value))
    checks=report.get('checks',[]);count=lambda status:sum(c['status']==status for c in checks)
    labels={'match':'Khớp','different':'Không khớp','unverified':'Chưa xác minh'}
    body=[]
    for check in sorted(checks,key=lambda c:{'different':0,'unverified':1,'match':2}.get(c['status'],3)):
        status=check['status']
        body.append('<tr><td>'+esc(field_title(check['key']))+'</td><td>'+esc(readable(check.get('expected')))+
            '</td><td>'+esc(readable(check.get('observed')))+
            '</td><td class="'+esc(status)+'">'+esc(labels.get(status,'Chưa xác minh'))+'</td></tr>')
    components=''.join('<li>'+esc(name)+' — '+esc(labels.get(row.get('status'),'Chưa khớp'))+'</li>' for name,row in report.get('components',{}).items())
    issue=''
    if report.get('error'):
        from .presentation import describe_error
        problem=describe_error(report['error'])
        issue='<p><strong>Phép đo chưa hoàn tất · '+esc(problem.title)+'</strong><br>'+esc(problem.body)+' '+esc(problem.next_step)+'</p>'
    elif report.get('status')=='partial':issue='<p><strong>Chưa thu đủ mẫu hoặc chưa gỡ xong ứng dụng kiểm tra.</strong></p>'
    note='Có thông tin chưa khớp. Xem từng trường và Log để xử lý; không tự Change/Clear/Format hoặc Restore chỉ để xóa cảnh báo.' if count('different') else 'Các mục chưa xác minh cần kiểm tra thêm; không coi là đã đổi thành công.' if count('unverified') else 'Báo cáo chỉ xác nhận các phép đo đã thực hiện.'
    style='body{font:15px Segoe UI,Arial;background:#f4f6fb;color:#202b40;max-width:1200px;margin:32px auto;padding:0 24px}header,section{background:white;border:1px solid #dde3ef;border-radius:12px;padding:24px;margin-bottom:18px}h1{margin-top:0}p{line-height:1.6;color:#506079}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:13px 10px;border-bottom:1px solid #e6ebf3;overflow-wrap:anywhere}th{background:#eef2f9}td.different{color:#ae2944;font-weight:600}td.match{color:#16765d}td.unverified{color:#86631a}.counts{font-size:18px}li{padding:5px}'
    observations = observation_html(report.get('observation_review'))
    if 'consistency_comparison' in report or 'consistency_policy' in report:
        observations += comparison_policy_html(report.get('consistency_comparison'), report.get('consistency_policy'))
    return ''.join(('<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
        '<title>HChanger · Kết quả kiểm tra</title><style>',style,'</style><header><h1>Kết quả kiểm tra thiết bị</h1><p>Máy: ',
        esc(report.get('device',{}).get('serial','—')),'</p>',issue,'<div class="counts">',str(count('match')),' khớp · ',
        str(count('different')),' không khớp · ',str(count('unverified')),' chưa xác minh</div><p>',esc(note),
        '</p><p>Đo qua API ứng dụng. Location là phép thử getter, không phải vị trí GPS thật.</p></header>',
        '<section><h2>Thông tin đã đối chiếu</h2><table><thead><tr><th>Thông tin</th><th>Mong muốn</th><th>Đọc trên máy</th><th>Kết quả</th></tr></thead><tbody>',
        ''.join(body) or '<tr><td colspan="4">Chưa chọn hồ sơ để đối chiếu. Báo cáo này lưu phép đo baseline.</td></tr>',
        '</tbody></table></section>', observations, '<section><h2>Thành phần ROM</h2><ul>',components,'</ul></section></html>'))


def observation_html(review):
    if not isinstance(review, dict):
        return ''
    esc = lambda value: html.escape(str(value))
    rows = []
    for row in review.get('rows', []):
        detail = row.get('error', row.get('value'))
        if row.get('error_code') or row.get('errno') not in (None, 0):
            detail = {key: row[key] for key in ('value', 'error_code', 'errno', 'truncated', 'return_code') if key in row}
        rows.append('<tr><td>'+esc(row.get('sample_index'))+' · '+esc(row.get('key'))+
                    '</td><td>'+esc(row.get('source'))+'<br>'+esc(row.get('layer'))+
                    '</td><td>'+esc(row.get('status'))+'</td><td><pre style="white-space:pre-wrap">'+
                    esc(json.dumps(detail, ensure_ascii=False))+'</pre></td></tr>')
    issues = ''.join('<li>'+esc(issue)+'</li>' for issue in review.get('issues', []))
    native = ''.join('<li>'+esc(json.dumps(context, ensure_ascii=False))+'</li>'
                     for context in review.get('native_contexts', []))
    gpu = ''.join('<li>'+esc(json.dumps(context, ensure_ascii=False))+'</li>'
                  for context in review.get('gpu_contexts', []))
    return (gpu_source_html(review) + '<section><h2>Nguồn đọc và lỗi của Probe</h2><p>OBSERVED nghĩa là đọc được giá trị; '
            'chưa đối chiếu và không phải PASS. Phần này không cấp nghiệm thu profile hoặc thiết bị.</p><p>'+
            esc(review.get('context_status'))+'</p><ul>'+issues+'</ul><h3>Trạng thái collector native</h3><ul>'+native+'</ul><h3>Trạng thái collector GPU</h3><ul>'+gpu+'</ul><table><thead><tr>'+
            '<th>Mẫu / trường</th><th>Nguồn / lớp</th><th>Trạng thái thu thập</th><th>Giá trị / lỗi</th>'+
            '</tr></thead><tbody>'+(''.join(rows) or '<tr><td colspan="4">Chưa có observations.</td></tr>')+
            '</tbody></table></section>')


def gpu_source_html(review):
    """Literal source readings only; never a GPU/profile correctness verdict."""
    comparisons = review.get('gpu_source_comparisons')
    if not isinstance(comparisons, list) or not comparisons:
        return ''
    esc = lambda value: html.escape(str(value))
    labels = {'SOURCE_VALUES_DIFFER': 'Các nguồn trả chuỗi khác nhau',
              'IDENTICAL_OBSERVED_STRINGS': 'Các nguồn trả cùng chuỗi',
              'INSUFFICIENT_OBSERVATIONS': 'Chưa đủ nguồn quan sát'}
    blocks = []
    for item in comparisons:
        if not isinstance(item, dict):
            continue
        status = item.get('status')
        if not isinstance(status, str):
            status = 'INSUFFICIENT_OBSERVATIONS'
        sources = item.get('sources', [])
        rows = ''.join('<tr><td>'+esc(row.get('layer', ''))+' · '+esc(row.get('source', ''))+
                       '</td><td>'+esc(row.get('value', ''))+'</td></tr>'
                       for row in sources if isinstance(row, dict)) if isinstance(sources, list) else ''
        blocks.append('<h3>Mẫu '+esc(item.get('sample_index', ''))+' · '+
                      labels.get(status, labels['INSUFFICIENT_OBSERVATIONS'])+
                      '</h3><table><thead><tr><th>Nguồn GPU</th><th>Chuỗi đọc được</th></tr></thead><tbody>'+
                      (rows or '<tr><td colspan="2">Chưa có nguồn đủ điều kiện.</td></tr>')+'</tbody></table>')
    return ('<section><h2>GPU qua các nguồn đọc</h2><p>Chỉ so sánh chuỗi trong cùng một mẫu. '
            'Tên OpenGL và Vulkan có thể khác cách biểu diễn; chưa kết luận nguồn nào đúng, '
            'chưa đối chiếu profile hoặc cấp nghiệm thu thiết bị. NOT_EVALUATED.</p>'+''.join(blocks)+'</section>')


def comparison_policy_html(comparison, policy):
    """Recompute the supplied policy; never render a caller-provided score as validation."""
    from .otistx_report_policy import evaluate
    try:
        review = evaluate(comparison, policy)
    except ValueError:
        return ('<section><h2>Độ khớp và độ phủ</h2><p>POLICY_UNAVAILABLE: dữ liệu hoặc chính sách '
                'không hợp lệ. Chưa tính điểm; không cấp nghiệm thu thiết bị.</p></section>')
    esc = lambda value: html.escape(str(value))
    def score(value):
        return 'Chưa có dữ liệu đối chiếu' if value is None else esc(format(value, '.2f')) + '%'
    consistency, coverage = review['consistency'], review['coverage']
    rows = ''.join('<tr><td>'+esc(row['field'])+'</td><td>'+esc(row['source'])+' / '+esc(row['layer'])+
                   '</td><td>'+esc(row['severity'])+'</td><td>'+esc(row['status'])+'</td></tr>' for row in review['rows'])
    blockers = ''.join('<li>'+esc(row['reason'])+'</li>' for row in review['blockers'])
    return ('<section><h2>Độ khớp và độ phủ</h2><p>'+esc(review['review_status'])+' · Chính sách '+
            esc(review['policy_id'])+' / '+esc(review['policy_version'])+'</p><p>Độ khớp: '+
            score(consistency['percent'])+' ('+str(consistency['passed'])+'/'+str(consistency['compared'])+
            ' phép so sánh). Độ phủ: '+score(coverage['percent'])+' ('+str(coverage['covered'])+'/'+
            str(coverage['total'])+' nguồn yêu cầu).</p><p>Nguồn chưa phân loại: '+str(review['unclassified_count'])+
            '. Chính sách và nguồn dữ liệu do bên gọi cung cấp, chưa xác thực độc lập. '
            'POLICY_CHECKS_SATISFIED không cấp nghiệm thu thiết bị; overall_device_result=NOT_EVALUATED.</p>'+
            '<ul>'+blockers+'</ul><table><thead><tr><th>Trường</th><th>Nguồn / lớp</th><th>Mức độ</th><th>Trạng thái</th>'+
            '</tr></thead><tbody>'+rows+'</tbody></table></section>')
