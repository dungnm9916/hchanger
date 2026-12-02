"""Structured Extended profile controls backed by HChanger's validated profile."""
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
    QLineEdit,QCheckBox,QPushButton,QScrollArea,QFrame)
from .profile import validate


GROUPS = (
    ('CPU theo hồ sơ model', (
        ('cpu.enabled','Bật thông tin CPU theo hồ sơ model đã chọn',True),)),
    ('RAM theo hồ sơ model', (
        ('memory.enabled','Bật dung lượng RAM theo hồ sơ model đã chọn',True),)),
    ('Ngày cài / cập nhật', (
        ('install.enabled','Bật ngày cài và cập nhật',True),
        ('install.perPackage','Ngày riêng cho từng package',True),
        ('install.minDays','Số ngày trước hiện tại · tối thiểu',False),
        ('install.maxDays','Số ngày trước hiện tại · tối đa',False))),
    ('Bước chân', (
        ('step.enabled','Bật bộ đếm bước chân',True),
        ('step.shared','Dùng mốc chung giữa app / lần khởi động',True),
        ('step.base','Số bước ban đầu',False),
        ('step.perSecond','Nhịp tăng (bước / giây)',False))),
    ('Kernel / uptime', (
        ('kernel.legacyEnabled','Bật kernel / uptime qua cấu hình ROM legacy',True),
        ('kernel.enabled','Bật kernel / uptime qua đường đọc Java',True),
        ('kernel.release','Kernel release',False),
        ('kernel.version','Kernel version',False),
        ('kernel.builder','Build user / host',False),
        ('kernel.uptimeBaseMillis','Uptime nền (mili giây)',False))),
    ('Màn hình', (
        ('display.enabled','Bật kích thước và DPI sau khởi động',True),
        ('display.width','Chiều rộng (px)',False),
        ('display.height','Chiều cao (px)',False),
        ('display.dpi','DPI',False))),
    ('GPS bổ sung', (
        ('gps.altitude','Độ cao (m)',False),
        ('gps.speed','Tốc độ (m/s)',False),
        ('gps.bearing','Hướng (độ)',False),
        ('gps.accuracy','Sai số ngang (m)',False),
        ('gps.verticalAccuracy','Sai số cao độ (m)',False),
        ('gps.speedAccuracy','Sai số tốc độ (m/s)',False),
        ('gps.bearingAccuracy','Sai số hướng (độ)',False))),
)


def add_extended_tab(w,tabs):
    page=QWidget();outer=QVBoxLayout(page);outer.setContentsMargins(10,10,10,10)
    hint=QLabel('Chỉnh cấu hình rồi lưu vào bản xem trước. Bấm Random Info lại trước khi Change. '
        'Model, CPU và RAM tham chiếu theo hồ sơ đã chọn; tọa độ nằm ở tab Location. '
        'Tắt Extended bỏ mô phỏng của nhóm đó ở lần Change mới, không khôi phục hồ sơ trước. '
        'Kernel Java và kernel legacy là hai đường riêng; bỏ chọn cả hai để tắt cả hai.')
    hint.setWordWrap(True);outer.addWidget(hint)
    scroll=QScrollArea();scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content=QWidget();body=QVBoxLayout(content);body.setContentsMargins(0,0,8,0)
    w.extended_fields={};w.extended_baseline={}
    for title,entries in GROUPS:
        frame=QFrame();frame.setObjectName('information');group=QVBoxLayout(frame)
        heading=QLabel(title);heading.setStyleSheet('font-weight:600;');group.addWidget(heading)
        grid=QGridLayout();grid.setColumnStretch(1,1)
        for row,(key,caption,is_bool) in enumerate(entries):
            if is_bool:
                field=QCheckBox(caption);grid.addWidget(field,row,0,1,2)
            else:
                label=QLabel(caption);label.setWordWrap(True);grid.addWidget(label,row,0)
                field=QLineEdit();field.setMinimumWidth(0);field.setPlaceholderText('Giữ nguyên nếu để trống')
                grid.addWidget(field,row,1)
            field.setObjectName('extended_'+key);w.extended_fields[key]=field
        group.addLayout(grid);body.addWidget(frame)
    body.addStretch();scroll.setWidget(content);outer.addWidget(scroll,1)
    w.extended_status=QLabel();w.extended_status.setWordWrap(True);outer.addWidget(w.extended_status)
    w.verify_after_change=QCheckBox('Sau Change: đo thông tin và tạo báo cáo kết quả')
    w.verify_after_change.setChecked(True);outer.addWidget(w.verify_after_change)
    w.verify_after_reboot=QCheckBox('Reboot thêm một lần để đo độ bền của hồ sơ');outer.addWidget(w.verify_after_reboot)
    w.quality_manual_evidence=QCheckBox('Kèm JSON quan sát bổ sung đã điền');outer.addWidget(w.quality_manual_evidence)
    quality=QPushButton('Kiểm tra kết quả lần Change gần nhất')
    quality.clicked.connect(lambda:w.enqueue('quality-check'));outer.addWidget(quality)
    actions=QHBoxLayout()
    reload=QPushButton('Đọc lại bản xem trước');actions.addWidget(reload)
    save=QPushButton('Lưu vào bản xem trước');save.setObjectName('primary');actions.addWidget(save)
    outer.addLayout(actions);w.extended_save=save;w.extended_reload=reload

    def load():
        try:
            profile=validate(json.loads(w.editor.toPlainText()));ext=dict(profile.get('extended',{}))
            original_ext=dict(ext)
            if 'kernel.legacyEnabled' not in ext:ext['kernel.legacyEnabled']='true' if profile.get('legacy',{}).get('kernel') else 'false'
            for key,field in w.extended_fields.items():
                if isinstance(field,QCheckBox):field.setChecked(ext.get(key)=='true')
                else:field.setText(ext.get(key,''))
            w.extended_baseline={key:original_ext.get(key) for key in w.extended_fields}
            w.extended_status.setText('Đang chỉnh bản xem trước; chưa ghi lên điện thoại.')
        except (ValueError,TypeError) as exc:w.extended_status.setText(str(exc))

    def apply():
        try:
            profile=json.loads(w.editor.toPlainText());ext=profile.setdefault('extended',{})
            for key,field in w.extended_fields.items():
                value=('true' if field.isChecked() else 'false') if isinstance(field,QCheckBox) else field.text().strip()
                before=w.extended_baseline.get(key)
                if key=='kernel.legacyEnabled' and before is None:
                    effective='true' if profile.get('legacy',{}).get('kernel') else 'false'
                    if value!=effective:ext[key]=value
                    continue
                # Untouched, absent flags stay absent; opening the editor is lossless.
                if before is None and value in ('','false'):continue
                if value:ext[key]=value
                else:ext.pop(key,None)
            validate(profile)
            w.editor.setPlainText(json.dumps(profile,ensure_ascii=False,indent=2))
            w.invalidate_random_preview();load()
            w.extended_status.setText('Đã lưu bản xem trước. Bấm Random Info để tạo lại thông tin trước khi Change.')
        except (ValueError,TypeError) as exc:
            w.extended_status.setText('Chưa lưu: '+str(exc))
    reload.clicked.connect(load);save.clicked.connect(apply)
    # Refresh on entry, not on every keystroke in an unrelated form.
    tabs.insertTab(0,page,'Extended')
    tabs.setCurrentIndex(0)
    tabs.currentChanged.connect(lambda index:load() if tabs.widget(index) is page else None)
    w.details.finished.connect(lambda _:load())
    w.load_extended_form=load;load()
    return page
