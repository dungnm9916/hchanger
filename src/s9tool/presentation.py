"""Plain-language text for the desktop UI. Structured records stay on disk."""
from __future__ import annotations
import re
from dataclasses import dataclass


def model_label(profile):
    model=profile.get('build',{}).get('model') or profile.get('extended',{}).get('hardware.model')
    if not model:return 'Giữ nguyên · '+profile.get('name','Thông tin hiện tại')
    name=profile.get('model_reference',{}).get('model_name') or profile.get('extended',{}).get('hardware.preview')
    label=name+' · '+model if name and name!=model else model
    return label+' · Tham khảo' if not profile.get('build') else label


def normalize_warnings(warnings):
    normalized=[];invalid=False
    if not isinstance(warnings,(list,tuple)):
        warnings=[];invalid=True
    for item in warnings:
        if (not isinstance(item,dict) or not isinstance(item.get('action'),str)
                or not isinstance(item.get('error',''),str)):
            invalid=True;continue
        normalized.append({'action':item['action'],'error':item.get('error','')})
    if invalid:normalized.append({'action':'invalid-warning','error':'Có mục cảnh báo trong journal không đọc được; xem Log gốc.'})
    return normalized


def post_boot_warning_names(warnings):
    warnings=normalize_warnings(warnings)
    labels={'locale':'Ngôn ngữ','timezone':'Múi giờ','auto-timezone':'Múi giờ tự động','quiet':'Tắt âm và rung','android-setup':'Thiết lập Android lần đầu',
            'uninstall':'Gỡ ứng dụng','workflow':'Thiết lập sau khởi động',
            'wifi':'Wi-Fi','mobile_data':'Dữ liệu di động','brightness':'Độ sáng',
            'auto_rotate':'Tự xoay','navigation':'Điều hướng','do_not_disturb':'Không làm phiền',
            'restrict_background':'Dữ liệu nền','install-apk':'Cài ứng dụng',
            'google':'Ứng dụng Google','install-cleanup':'Dọn file tạm ứng dụng',
            'backup-history':'Cập nhật lịch sử bản sao','restore-options':'Kiểm tra lựa chọn sau Restore',
            'property-verification':'Đối chiếu thông tin sau boot','property-reference':'Tham chiếu nền tảng/SoC',
            'acceptance':'Kiểm tra kết quả','api-verification':'Đo qua ứng dụng',
            'invalid-warning':'Nhật ký cảnh báo chưa đọc được đầy đủ'}
    return list(dict.fromkeys(labels.get(item.get('action'),'Thiết lập ứng dụng') for item in warnings))


def completion_warning_text(warnings):
    """Human-readable next steps shared by Change and Restore results."""
    warnings=normalize_warnings(warnings)
    lines=['Còn mục chưa hoàn tất: '+', '.join(post_boot_warning_names(warnings))+'.']
    if any(item.get('action')=='install-apk' for item in warnings):
        partial=any('APK đã cài; dữ liệu ' in item.get('error','') for item in warnings)
        lines.append('APK đã cài nhưng dữ liệu OBB/XAPK chưa chép đủ.' if partial else
                     'Có ứng dụng chưa cài xong; xem Log để xác định file và nguyên nhân.')
        lines.append('Kiểm tra kết nối, dung lượng và Log trước khi cài riêng ứng dụng còn thiếu. Không chạy lại Change, Clear hoặc Format để sửa lỗi cài app.')
    if any(item.get('action')=='wifi' for item in warnings):
        lines.append('Kiểm tra cấu hình Wi-Fi rồi dùng nút Wi-Fi để kết nối riêng.')
    if any(item.get('action')=='install-cleanup' for item in warnings):
        lines.append('Ứng dụng và dữ liệu đã cài; chưa xác nhận dọn file tạm XAPK. Không cần cài lại hoặc Change/Clear/Restore để xử lý cảnh báo dọn tạm.')
    lines.append('Các cảnh báo này không tự yêu cầu Restore profile. Chi tiết từng bước nằm trong Log.')
    return '\n'.join(lines)


def task_completion_text(action,warnings=(),verification=None,*,acceptance=None):
    warnings=normalize_warnings(warnings)
    captions={'quality-check':'Đã thực hiện kiểm tra kết quả','install-apk':'Cài ứng dụng đã hoàn tất','change':'Đổi thông tin đã hoàn tất','backup-change':'Backup & Change đã hoàn tất',
        'session-restore':'Khôi phục bản sao đã hoàn tất',
        'session-resume':'Tiếp tục kiểm tra và khôi phục đã hoàn tất',
        'session-undo':'Khôi phục bản an toàn đã hoàn tất',
        'profile-backup':'Sao lưu thông tin đã hoàn tất',
        'apps-backup':'Sao lưu ứng dụng đã hoàn tất',
        'partitions-backup':'Sao lưu phân vùng đã hoàn tất',
        'profile-restore':'Khôi phục thông tin đã hoàn tất',
        'apps-restore':'Khôi phục ứng dụng đã hoàn tất',
        'apps-rollback':'Khôi phục bản an toàn ứng dụng đã hoàn tất',
        'partitions-restore':'Khôi phục phân vùng đã hoàn tất'}
    text=captions.get(action,'Đã hoàn tất tác vụ')
    if action in ('change','backup-change'):
        if (acceptance or {}).get('status')=='failed':
            text='Đã ghi thông tin · có mục kiểm tra không đạt'
        elif any(w['action']=='acceptance' for w in warnings):
            text='Đã ghi hồ sơ, Android đã khởi động · cần kiểm tra kết quả'
    if warnings:
        bookkeeping=action=='install-apk' or any(item.get('action') in ('backup-history','restore-options','install-cleanup') for item in warnings)
        text+=(' · còn mục cần xem lại: ' if bookkeeping or any(item.get('action') in ('property-verification','property-reference') for item in warnings) else ' · còn thiết lập sau boot chưa hoàn tất: ')
        text+=', '.join(post_boot_warning_names(warnings))
    elif verification=='verified-with-gaps':text+=' · còn thông tin chưa xác minh'
    return text


def change_operation_warnings(warnings):
    return [warning for warning in normalize_warnings(warnings)
            if warning['action'] not in ('acceptance', 'api-verification',
                                         'property-verification', 'property-reference')]


def post_change_text(warnings,*,acceptance=None):
    text = task_completion_text('change', acceptance=acceptance) + '.'
    if (acceptance or {}).get('status')=='failed' and acceptance.get('report'):
        text += ' Mở Báo cáo để xem chi tiết.'
    names = post_boot_warning_names(change_operation_warnings(warnings))
    if names:
        text += '\nChưa hoàn tất: ' + ', '.join(names) + '.'
    return text


def workflow_text(config):
    lines=[]
    labels={'wifi':'Wi-Fi','mobile_data':'Dữ liệu di động','auto_rotate':'Tự xoay màn hình',
            'do_not_disturb':'Không làm phiền','restrict_background':'Hạn chế dữ liệu nền'}
    for key,label in labels.items():
        if key in config:lines.append(label+': '+('Bật' if config[key] else 'Tắt'))
    for key,label in (('locale','Ngôn ngữ'),('timezone','Múi giờ'),('brightness','Độ sáng')):
        if key in config:lines.append(label+': '+str(config[key]))
    if config.get('navigation')=='three-button':lines.append('Điều hướng: Ba nút')
    if config.get('google') in ('enable','disable'):
        lines.append('Ứng dụng Google: '+('Bật' if config['google']=='enable' else 'Tắt cho người dùng hiện tại'))
    if config.get('install_apks'):lines.append('Cài thêm '+str(len(config['install_apks']))+' file APK / XAPK đã chọn')
    return '\n'.join(lines) or 'Giữ nguyên thiết lập sau khởi động'


@dataclass
class Problem:
    title:str
    body:str
    next_step:str
    snapshot:str|None=None
    report:str|None=None
    action:str=''


def describe_error(error):
    text=str(error);lower=text.lower()
    if lower.startswith('tác vụ đã kết thúc nhưng không lưu được checkpoint'):
        return Problem('Tác vụ đã xong; chưa lưu được checkpoint',
            'Bước thực thi đã trả kết quả hoàn tất nhưng lưu lịch sử hàng đợi trên PC gặp lỗi. Không thể dùng riêng lỗi này để kết luận cần ghi lại điện thoại.',
            'Kiểm tra quyền ghi/dung lượng PC và log, journal giao dịch. Không chạy lại Change/Clear/Format/Restore chỉ để sửa lịch sử.')
    if lower.startswith('apk đã cài; dữ liệu '):
        return Problem('Ứng dụng đã cài; dữ liệu XAPK chưa hoàn tất',
            'Bộ APK đã cài thành công, nhưng bước chép hoặc kiểm tra OBB/dữ liệu ngoài ứng dụng gặp lỗi. Một phần dữ liệu có thể đã được chép.',
            'Xem Log để biết file lỗi. Kiểm tra kết nối và dung lượng trước khi xử lý riêng ứng dụng; không chạy lại Change, Clear hoặc Format. Tool không tự gỡ app hoặc xóa dữ liệu.')
    if lower.startswith('twrp backup chưa có marker'):
        return Problem('Chưa xác nhận Backup TWRP hoàn tất',
            'Không có marker thành công thuộc lần chạy hiện tại. Bản sao chưa được công nhận hoàn chỉnh.',
            'Giữ kết nối và xem Log. Không chạy Change/Clear dựa trên bản sao chưa hoàn tất.')
    if lower.startswith('twrp restore chưa có marker'):
        return Problem('Chưa xác nhận Restore TWRP hoàn tất',
            'Lệnh khôi phục đã chạy nhưng chưa có bằng chứng hoàn tất mới; dữ liệu có thể đã được ghi.',
            'Giữ máy ở TWRP, kiểm tra Log và journal. Không chạy lại Format hoặc Restore để thử.')
    if lower.startswith(('twrp backup báo lỗi trong phiên hiện tại:','twrp restore báo lỗi trong phiên hiện tại:')):
        restore=lower.startswith('twrp restore')
        return Problem('TWRP báo lỗi khi '+('khôi phục' if restore else 'sao lưu'),
            text.split(':',1)[-1].strip(),
            'Xem Log để xử lý lỗi gốc. '+('Không tự ghi hoặc Format lại.' if restore else 'Bản sao chưa được công nhận; chưa tiếp tục Change/Clear.'))
    if lower.startswith('phân vùng đích không đủ dung lượng ước tính'):
        return Problem('Dừng trước Format Data: không đủ dung lượng dự trù',
            'Dung lượng phân vùng đích không đủ cho staging, dữ liệu dự kiến sau giải nén và phần dự phòng.',
            'Chưa Format Data trong lần chạy này. Kiểm tra bản sao và dung lượng thiết bị đích trước khi thực hiện lại.')
    if lower.startswith('restore phân vùng trước chưa kết thúc;'):
        return Problem('Restore phân vùng trước còn gián đoạn',
            'Journal chưa xác nhận hoàn tất. Tool giữ nguyên trạng thái và không tự ghi lại phân vùng.',
            'Xem Log và journal. Nếu đã ghi xong, chỉ thực hiện bước xác minh; không chạy lại Format/Restore.')
    if lower.startswith('đã ghi thông tin và boot android; kết nối sau boot bị gián đoạn:'):
        return Problem('Thông tin đã ghi; kết nối sau boot bị gián đoạn',
            'Máy đã áp dụng thông tin và khởi động Android. Kết nối hoặc bước xử lý sau boot gặp lỗi; xem Log để biết bước cụ thể.',
            'Kiểm tra kết nối và Log. Không cần Restore chỉ vì lỗi sau boot; không chạy lại Change/Clear để sửa thiết lập.')
    if lower.startswith('format data đã hoàn tất;'):
        return Problem('Format Data xong, bước chuẩn bị sau đó gặp lỗi',
            'Phân vùng Data đã bị xóa. Tool chưa hoàn tất tác vụ; không tự chạy Format Data lại.',
            'Giữ máy ở TWRP và xem Log để xử lý bước còn thiếu. Restore profile chỉ khôi phục thông tin máy, không khôi phục ứng dụng, tài khoản hoặc ảnh đã xóa.')
    if lower.startswith('format data đã bắt đầu nhưng'):
        return Problem('Chưa xác minh được Format Data',
            'Lệnh Format Data đã được gửi nhưng chưa xác minh thành công. Dữ liệu có thể đã bị xóa một phần hoặc toàn bộ.',
            'Giữ máy ở TWRP để kiểm tra Log; không tự chạy lặp Format Data. Restore profile không phục hồi dữ liệu đã xóa.')
    if 'máy đang ở twrp; chọn reboot' in lower:
        return Problem('Cần vào Android trước khi Change',
            'Máy đang ở TWRP. Bước chuẩn bị và tắt âm/rung cần chạy trong Android.',
            'Trên điện thoại chọn Reboot → System, chờ vào màn hình chính rồi Reload Devices và Change Info. Lần dừng này chưa ghi profile, không cần Restore.')
    if 'twrp không sẵn sàng' in lower:
        return Problem('Chưa nối lại được điện thoại trong TWRP',
            'HChanger đã chờ nhưng chưa xác minh được kết nối recovery. Máy có thể đã vào TWRP và đổi serial USB.',
            'Giữ nguyên cáp và cổng USB, kiểm tra driver ADB trong TWRP rồi Reload Devices. Chi tiết nguyên nhân cuối được lưu trong Log.')
    if 'cập nhật engine đã được hoàn tác' in lower:
        return Problem('Cập nhật engine đã được hoàn tác',
            'Cập nhật chưa thành công. Tool đã khôi phục snapshot và giữ điện thoại ở TWRP.',
            'Giữ kết nối để kiểm tra nguyên nhân. Không chạy Change hoặc lặp cập nhật khi lỗi chưa được xử lý.')
    if 'không cài engine sim/cpu cũ lên rom này' in lower:
        return Problem('Engine tích hợp chưa khớp ROM',
            'ROM snapshot cần đúng bộ thư viện tích hợp; không dùng bản cập nhật engine SIM/CPU cũ.',
            'Kiểm tra bộ ROM/HChanger đi kèm và Log. Lần dừng này chưa ghi profile, không cần khôi phục.')
    if 'chưa có bản vá sim/cpu' in lower:
        return Problem('Cần cập nhật engine SIM/CPU','Hồ sơ yêu cầu cơ chế áp dụng SIM/CPU mới. Máy chưa có đủ hai thư viện tương thích.',
            'Mở Options → Cập nhật engine SIM/CPU. Lần dừng này chưa ghi profile và không cần khôi phục.')
    report_match=re.search(r';\s*report:\s*(.+)',text)
    if lower.startswith(('probe chưa hoàn tất:', 'đã ghi thông tin; probe chưa hoàn tất:')):
        return Problem('Chưa đo xong bằng Probe','Có thể đo lại thông tin trên máy.',
                       'Chọn “Đo lại bằng Probe”.',
                       report=report_match[1].strip() if report_match else None,action='probe')
    if lower.startswith('giao dịch chưa kết thúc;'):
        return Problem('Chưa xác nhận trạng thái ghi',
                       'HChanger đang chặn lần đổi mới vì lần trước chưa có kết quả ghi rõ ràng.',
                       'Kiểm tra kết nối và nhật ký giao dịch.')
    if 'cập nhật engine lỗi' in lower:
        found=re.search(r'Snapshot:\s*(.+?)(?:;\s*report:|$)',text)
        return Problem('Cần khôi phục engine trong TWRP',
            'Cập nhật gặp lỗi và khôi phục tự động chưa hoàn tất.',
            'Giữ điện thoại ở TWRP và khôi phục snapshot engine trước khi khởi động Android.',
            found[1].strip() if found else None)
    if 'bấm random info' in lower:
        return Problem('Tạo lại bản xem trước','Các lựa chọn đã thay đổi sau lần tạo thông tin ngẫu nhiên gần nhất.',
                       'Bấm “Tạo thông tin ngẫu nhiên”, xem lại thông tin rồi chọn “Đổi thông tin”.')
    if 'probe yêu cầu' in lower:
        return Problem('Cần vào Android để kiểm tra','Phép đo bằng ứng dụng chưa thể chạy trong TWRP.',
                       'Khởi động điện thoại vào Android, chờ kết nối lại rồi chọn kiểm tra bằng ứng dụng.')
    if 'rom không khớp' in lower:
        return Problem('ROM chưa khớp bản được hỗ trợ','Một thành phần ROM không khớp phiên bản HChanger đã kiểm tra.',
                       'Giữ nguyên máy và xem nhật ký kiểm tra ROM trước khi chạy tác vụ ghi.')
    if 'unauthorized' in lower or 'ủy quyền' in lower:
        return Problem('Điện thoại chưa cho phép kết nối','Máy tính đã nhận USB nhưng chưa có quyền gỡ lỗi.',
                       'Mở khóa điện thoại, chọn “Cho phép gỡ lỗi USB”, sau đó làm mới thiết bị.')
    if any(v in lower for v in ('device offline','device not found','no devices','mất kết nối','chưa kết nối','chọn s9','chọn đúng một','usb disconnected')):
        return Problem('Chưa chọn được điện thoại','Thiết bị chưa sẵn sàng hoặc chưa được chọn.',
                       'Kiểm tra cáp USB và quyền gỡ lỗi, rồi chọn S9 trong danh sách bên trái.')
    if 'kiểm tra dữ liệu restore thất bại' in lower or ('sha256sum' in lower and "can't open" in lower):
        return Problem('Chưa xác minh được dữ liệu khôi phục',
            'Dữ liệu đã giải nén nhưng bước kiểm tra file chưa hoàn tất. Tool chưa tiếp tục khôi phục Info hoặc khởi động Android.',
            'Giữ nguyên kết nối và kiểm tra journal Restore cùng bản sao an toàn. Không tự chạy lại Restore; lỗi này không phải lỗi hồ sơ JSON.')
    if 'readback' in lower or 'sai hash' in lower:
        return Problem('Dữ liệu ghi chưa được xác minh','Dữ liệu đọc lại chưa khớp với cấu hình cần ghi.',
                       'Giữ kết nối và kiểm tra bản an toàn trước khi khôi phục. Không chạy lặp phần ghi đang lỗi.')
    if 'cpu profile yêu cầu' in lower:
        return Problem('Hồ sơ CPU chưa phù hợp','Số nhân yêu cầu khác cấu trúc CPU mà máy có thể báo cho ứng dụng.',
                       'Chọn hồ sơ phù hợp hoặc tắt tùy chọn đổi CPU rồi tạo lại thông tin ngẫu nhiên.')
    if 'kiểm chứng api chưa đạt' in lower:
        return Problem('Một số thông tin chưa đổi đúng','Điện thoại đã khởi động nhưng kết quả đo chưa khớp hồ sơ.',
                       'Xem kết quả kiểm tra và khôi phục bản an toàn trước khi thử hồ sơ khác.')
    if any(v in lower for v in ('json','expecting value','delimiter','hồ sơ có nhóm','schema')) or text.lstrip().startswith(('{','[','Traceback')):
        return Problem('Không đọc được hồ sơ','Dữ liệu hồ sơ không đúng định dạng hoặc thiếu thông tin cần thiết.',
                       'Chọn lại một hồ sơ trong danh sách hoặc mở một file hồ sơ hợp lệ.')
    if any(v in lower for v in ('thiếu','không hợp lệ','chưa','chọn','đợi','không có')) and len(text)<450 and not any(v in text for v in ('{','}','Traceback')):
        return Problem('Chưa thể thực hiện',text,'Kiểm tra lựa chọn rồi thử lại. Chi tiết kỹ thuật được lưu trong nhật ký.')
    return Problem('Tác vụ chưa hoàn tất','HChanger không thể hoàn thành bước vừa yêu cầu.',
                   'Kiểm tra trạng thái điện thoại trước khi chạy lại. Nhật ký đã giữ thông tin để chẩn đoán.')


def cleanup_scope_text(cleanup):
    mode=cleanup['mode']
    if mode=='none':return 'Chỉ đổi thông tin; không chạy bước Clear.'
    if mode=='format-data':return 'Format Data: xóa dữ liệu ứng dụng, tài khoản và bộ nhớ trong gồm ảnh/Download. Restore profile không phục hồi dữ liệu đã xóa.'
    lines=['Clear App: xóa dữ liệu các app đã chọn và trạng thái hệ thống dùng chung, gồm thiết lập/SSAID, system CE/DE.' if mode=='apps' else
           'Clear Gmail & Apps: xóa dữ liệu nhóm Google/Gmail, app đã chọn, dữ liệu tài khoản và trạng thái hệ thống dùng chung.']
    if cleanup.get('relocate_google'):lines.append('Di chuyển APK GMS/Play Store/WebView; chỉ xóa bản cũ sau khi kiểm tra bản copy.')
    lines.append('Có xóa bộ nhớ chung: ảnh/Download và các mục ngoài phạm vi giữ lại.' if cleanup.get('shared_cleanup') else
                 'Không chạy bước xóa rộng bộ nhớ chung; dữ liệu ngoài của app trong phạm vi Clear vẫn có thể bị xóa.')
    lines.append('Restore profile không phục hồi dữ liệu đã xóa.')
    return '\n'.join(lines)


def plan_text(plan):
    p=plan['profile'];b=p.get('build',{});i=p.get('identity',{});ext=p.get('extended',{})
    clear={'none':'Chỉ đổi thông tin, giữ dữ liệu ứng dụng','apps':'Xóa dữ liệu các ứng dụng đã chọn',
           'gmail-apps':'Xóa Gmail và dữ liệu ứng dụng','format-data':'Xóa toàn bộ phân vùng Data và bộ nhớ trong'}
    lines=['Thông tin sẽ áp dụng','Model: '+b.get('model','Giữ nguyên'),
           'Nhà mạng: '+i.get('operator.name','Giữ nguyên'),
           'Dữ liệu: '+clear[plan['cleanup']['mode']],
           'Sao lưu: Tạo snapshot các file profile trước khi ghi']
    if plan.get('runtime_required'):lines.append('Engine: cần cài bản vá SIM/CPU qua Options trước Change')
    lines.append(cleanup_scope_text(plan['cleanup']))
    lines.append('Chế độ nhà mạng: '+('Định danh ảo, kể cả khi không lắp SIM' if plan.get('sim_mode')=='virtual' else 'Theo trạng thái khe SIM của ROM'))
    if ext.get('gps.enabled')=='true':lines.append('Vị trí: '+ext['gps.latitude']+', '+ext['gps.longitude'])
    lines+=['','Thiết lập sau khởi động',workflow_text(p.get('workflow',{})),
            '',str(len(plan['targets']))+' file cấu hình nằm trong phạm vi ghi.',
            'Máy sẽ khởi động qua TWRP rồi chờ Android sẵn sàng. Phép đo API chỉ chạy khi bạn chọn Kiểm tra thông tin.']
    return '\n'.join(lines)
