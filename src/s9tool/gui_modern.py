"""Responsive HChanger workspace. Reuse existing controls and backend bindings."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,
    QLabel,QPushButton,QScrollArea,QSplitter,QSizePolicy,QLineEdit,QToolButton)
from . import __version__
from .gui_design import STYLE

MODERN_STYLE=STYLE+"""
QWidget {font-size:13px;color:#e7eaf2;}
QWidget#canvas,QMainWindow {background:#10141d;border:0;}
QDialog {background:#191f2c;}
QWidget#changeContent,QTabWidget::pane {background:#10141d;border:0;}
QFrame#card,QFrame#deviceCard {background:#191f2c;border:1px solid #2c3547;border-radius:12px;}
QFrame#deviceCard[selected="true"] {background:#222b3d;border:1px solid #2dd4bf;}
QFrame#sidebar {background:#141a25;border:1px solid #273043;border-radius:14px;}
QScrollArea,QScrollArea > QWidget > QWidget {background:transparent;border:0;}
QLabel#pageTitle {font-size:26px;font-weight:700;color:#f5f7fc;}
QLabel#dialogTitle {font-size:23px;font-weight:700;color:#f5f7fc;}
QLabel#dialogBody {font-size:14px;color:#c9d2e2;line-height:1.5;}
QLabel#eyebrow {color:#96a6cc;font-size:11px;font-weight:700;}
QLabel#muted {color:#929fb7;}
QLabel#section {color:#eef2fb;font-size:15px;font-weight:600;}
QLabel#valueLabel {color:#9aabc6;font-size:12px;}
QLabel#liveBadge {background:#183c36;color:#87dfc6;padding:5px 9px;border-radius:8px;}
QLabel#deviceStatus {color:#9aabc6;font-size:11px;}
QLineEdit,QComboBox {min-height:24px;padding:7px 10px;background:#111823;border:1px solid #364259;border-radius:8px;}
QLineEdit[readOnly="true"] {background:transparent;border:0;padding:0;min-height:22px;color:#e7eaf2;}
QPushButton {min-height:24px;padding:8px 14px;border-radius:8px;background:#263146;border:1px solid #394963;}
QPushButton:hover {background:#34445e;border-color:#8594ba;}
QPushButton#primary,QPushButton#apply_now {background:#5eead4;color:#0b1020;border:0;font-weight:700;}
QPushButton#primary:hover,QPushButton#apply_now:hover {background:#99f6e4;}
QPushButton#danger {background:#d95b72;color:white;border:0;}
QPushButton#cardAction {min-height:0;background:#28344b;border:0;padding:0;border-radius:8px;}
QPushButton:disabled {background:#242b39;color:#778298;border-color:#30394a;}
QFrame#notice {background:#322735;border:1px solid #915e72;border-radius:12px;}
QTabBar::tab {padding:10px 18px;color:#94a5bf;font-weight:600;border:0;}
QTabBar::tab:selected {color:#ccfbf1;border-bottom:2px solid #5eead4;}
QProgressBar {min-height:5px;max-height:5px;border-radius:2px;background:#29334b;}
QProgressBar::chunk {background:#2dd4bf;border-radius:2px;}
QInputDialog QLabel {font-size:14px;padding:6px;}
QInputDialog QLineEdit {min-width:340px;}
QToolButton {color:#b4c2e0;background:transparent;border:0;padding:8px;}
"""


def section(title,subtitle=None):
    frame=QFrame();frame.setObjectName('card');layout=QVBoxLayout(frame)
    layout.setContentsMargins(18,16,18,18);layout.setSpacing(12)
    heading=QLabel(title);heading.setObjectName('section');layout.addWidget(heading)
    if subtitle:
        caption=QLabel(subtitle);caption.setObjectName('muted');caption.setWordWrap(True);layout.addWidget(caption)
    return frame,layout


def values_grid(fields):
    grid=QGridLayout();grid.setHorizontalSpacing(14);grid.setVerticalSpacing(5)
    for row,(key,field) in enumerate(fields):
        caption=QLabel(key);caption.setObjectName('valueLabel');grid.addWidget(caption,row,0)
        field.setMinimumWidth(0);field.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        if isinstance(field,QLabel):field.setWordWrap(True)
        grid.addWidget(field,row,1)
    grid.setColumnStretch(1,1)
    return grid


def apply_shell(w,canvas,header,left,device_scroll,change,info,old_title,menus,minimize,close,old_version):
    w.setWindowFlag(Qt.WindowType.FramelessWindowHint,False)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,False)
    w.setWindowTitle('HChanger · Thiết bị & thông tin');w.setMinimumSize(1080,760);w.resize(1280,860)
    w.setStyleSheet(MODERN_STYLE+
        'QComboBox::down-arrow{image:url("'+(w.root/'data/ui/arrow.svg').as_posix()+'");width:9px;height:6px;}'+
        'QCheckBox::indicator:checked{image:url("'+(w.root/'data/ui/check.svg').as_posix()+'");}')
    minimize.hide();close.hide();old_title.hide();old_version.hide();info.hide()
    for child in header.findChildren(QLabel,options=Qt.FindChildOption.FindDirectChildrenOnly):child.hide()
    for child in change.findChildren(QLabel,options=Qt.FindChildOption.FindDirectChildrenOnly):
        if child is not w.status_label:child.hide()
    root=QVBoxLayout(canvas);root.setContentsMargins(18,14,18,16);root.setSpacing(14)
    header.setMinimumHeight(42);top=QHBoxLayout(header);top.setContentsMargins(4,0,4,0)
    brand=QLabel('HChanger');brand.setStyleSheet('font-size:22px;font-weight:700;color:#edf0ff;');top.addWidget(brand)
    version=QLabel(__version__);version.setObjectName('muted');top.addWidget(version);top.addStretch();top.addWidget(menus)
    menus.setMinimumWidth(170);menus.setMaximumWidth(220);root.addWidget(header)
    for action,text in zip(menus.actions(),('Tùy chọn','Hướng dẫn')):action.setText(text)
    split=QSplitter(Qt.Orientation.Horizontal);split.setChildrenCollapsible(False);root.addWidget(split,1)
    left.setMinimumWidth(300);left.setMaximumWidth(390);side=QVBoxLayout(left);side.setContentsMargins(12,16,12,12);side.setSpacing(12)
    row=QHBoxLayout();caption=QLabel('Thiết bị');caption.setObjectName('section');row.addWidget(caption)
    w.device_count.show();w.device_count.setObjectName('muted');row.addWidget(w.device_count);row.addStretch();side.addLayout(row)
    refresh=w.controls['refresh_devices'];refresh.setText('Làm mới kết nối');side.addWidget(refresh)
    hint=QLabel('Chọn điện thoại để xem thông tin và thao tác.');hint.setObjectName('muted');hint.setWordWrap(True);side.addWidget(hint)
    side.addWidget(device_scroll,1);split.addWidget(left);split.addWidget(w.tabs);split.setStretchFactor(1,1);split.setSizes([310,920])
    w.tabs.setMinimumWidth(700);w.tabs.setTabText(0,'Đổi thông tin');w.tabs.setTabText(1,'Sao lưu & khôi phục')
    page=QVBoxLayout(change);page.setContentsMargins(12,12,0,0);page.setSpacing(12)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
    content=QWidget();body=QVBoxLayout(content);body.setContentsMargins(0,0,10,8);body.setSpacing(14)
    heading=QHBoxLayout();texts=QVBoxLayout();title=QLabel('Đổi thông tin thiết bị');title.setObjectName('pageTitle');texts.addWidget(title)
    sub=QLabel('Xem máy hiện tại, tạo thông tin mới rồi áp dụng.');sub.setObjectName('muted');texts.addWidget(sub);heading.addLayout(texts,1)
    w.live_badge=QLabel('Chưa kết nối');w.live_badge.setObjectName('liveBadge');w.live_badge.setMinimumWidth(110);w.live_badge.setMaximumWidth(180);w.live_badge.setAlignment(Qt.AlignmentFlag.AlignCenter);w.live_badge.setWordWrap(True);heading.addWidget(w.live_badge);body.addLayout(heading)
    w.notice=QFrame();w.notice.setObjectName('notice');notice_layout=QVBoxLayout(w.notice);notice_layout.setContentsMargins(16,14,16,14)
    w.notice_title=QLabel();w.notice_title.setObjectName('section');w.notice_title.setWordWrap(True);notice_layout.addWidget(w.notice_title)
    w.notice_body=QLabel();w.notice_body.setWordWrap(True);w.notice_body.setTextFormat(Qt.TextFormat.PlainText);notice_layout.addWidget(w.notice_body)
    buttons=QHBoxLayout();w.recovery_button=QPushButton('Khôi phục bản an toàn');w.recovery_button.clicked.connect(w.recover_interrupted)
    buttons.addWidget(w.recovery_button);w.notice_report=QPushButton('Xem kết quả kiểm tra');w.notice_report.clicked.connect(w.open_latest_report);buttons.addWidget(w.notice_report);buttons.addStretch()
    dismiss=QPushButton('Đóng thông báo');dismiss.clicked.connect(w.notice.hide);buttons.addWidget(dismiss);notice_layout.addLayout(buttons);w.notice.hide();body.addWidget(w.notice)
    config,layout=section('1. Chọn thông tin mới','Các ô “Ngẫu nhiên” quyết định thông tin nào được chọn lại mỗi lần tạo hồ sơ.')
    grid=QGridLayout();grid.setHorizontalSpacing(18);grid.setVerticalSpacing(14)
    for index,(caption,field,check) in enumerate([
        ('Hãng',w.brand_combo,w.random_brand),('Model',w.catalog,w.random_model_choice),
        ('Quốc gia / vị trí',w.country_combo,w.random_country),('Nhà mạng',w.sim_combo,w.random_sim)]):
        col=index%2;row=index//2;holder=QWidget();group=QVBoxLayout(holder);group.setContentsMargins(0,0,0,0);group.setSpacing(6)
        labelrow=QHBoxLayout();labelrow.addWidget(QLabel(caption),1);check.setText('Ngẫu nhiên');labelrow.addWidget(check);group.addLayout(labelrow);group.addWidget(field);grid.addWidget(holder,row,col)
        field.setMinimumWidth(0);field.setMinimumContentsLength(8)
        field.setSizeAdjustPolicy(field.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    grid.setColumnStretch(0,1);grid.setColumnStretch(1,1);layout.addLayout(grid)
    advanced_toggle=QToolButton();advanced_toggle.setText('Tùy chọn dữ liệu và ứng dụng');advanced_toggle.setCheckable(True);advanced_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon);advanced_toggle.setArrowType(Qt.ArrowType.RightArrow)
    layout.addWidget(advanced_toggle);extra=QWidget();extra_layout=QGridLayout(extra);extra_layout.setContentsMargins(0,4,0,0)
    for col,(caption,field) in enumerate([('Dữ liệu ứng dụng',w.clear_option),('Chế độ sao lưu',w.backup_option)]):extra_layout.addWidget(QLabel(caption),0,col);extra_layout.addWidget(field,1,col)
    extra_layout.addWidget(w.always_view,2,0);w.always_view.setText('Mở màn hình điện thoại sau khi xong')
    extra_layout.addWidget(w.google_toggle,2,1);extra_layout.addWidget(w.auto_install,3,0);w.auto_install.setText('Cài APK đã chọn sau khi đổi')
    for index,text in enumerate(('Giữ dữ liệu · chỉ đổi thông tin','Xóa dữ liệu app đã chọn','Xóa Gmail và ứng dụng','Xóa toàn bộ dữ liệu (Format Data)')):w.clear_option.setItemText(index,text)
    w.backup_option.setItemText(0,'Thông tin máy');w.backup_option.setItemText(1,'Thông tin + dữ liệu ứng dụng')
    extra.hide();advanced_toggle.toggled.connect(extra.setVisible);advanced_toggle.toggled.connect(lambda on:advanced_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow));layout.addWidget(extra);body.addWidget(config)
    info_row=QHBoxLayout();info_row.setSpacing(14)
    current,current_layout=section('Máy đang kết nối','Đọc qua ADB. Trong TWRP, thông tin hiển thị là của recovery.')
    w.connected_fields={}
    for key in ('Model','Android / chế độ','Hãng','Product','Serial USB','Fingerprint'):
        value=QLineEdit('—');value.setReadOnly(True);w.connected_fields[key]=value
    current_layout.addLayout(values_grid(w.connected_fields.items()));w.device_source=QLabel('Kết nối và cho phép gỡ lỗi USB để xem thông tin.');w.device_source.setWordWrap(True);w.device_source.setObjectName('muted');current_layout.addWidget(w.device_source)
    w.current_probe_button=QPushButton('Kiểm tra bằng Probe');w.current_probe_button.setEnabled(False)
    w.current_probe_button.setToolTip('Cài và chạy Probe trên điện thoại; xóa kết quả đo Probe trước đó. Không phải phép đọc ADB thuần chỉ đọc.')
    w.current_probe_button.clicked.connect(lambda:w.run_now('verify'));current_layout.addWidget(w.current_probe_button)
    preview,preview_layout=section('Thông tin sẽ áp dụng','Đây là bản xem trước; máy chỉ thay đổi sau khi bạn xác nhận.')
    visible=[(key,w.info_fields[key]) for key in ('Model','Brand','Version','RAM','GPU','CPU','Display','Product','Fingerprint','Serial ID')]
    captions={'Brand':'Hãng','Display':'Màn hình','Version':'Android','Serial ID':'Serial mới'}
    preview_layout.addLayout(values_grid((captions.get(k,k),field) for k,field in visible));w.preview_state=QLabel('Chưa tạo thông tin ngẫu nhiên');w.preview_state.setObjectName('muted');w.preview_state.setWordWrap(True);preview_layout.addWidget(w.preview_state)
    info_row.addWidget(current,1);info_row.addWidget(preview,1);body.addLayout(info_row);body.addStretch()
    scroll.setWidget(content);page.addWidget(scroll,1)
    footer=QFrame();footer.setObjectName('card');footer_layout=QVBoxLayout(footer);footer_layout.setContentsMargins(14,10,14,12);footer_layout.setSpacing(8)
    w.status_label.setWordWrap(True);w.status_label.setText('Sẵn sàng · Chọn một S9 để bắt đầu');footer_layout.addWidget(w.status_label);footer_layout.addWidget(w.progress)
    actions=QHBoxLayout();random=w.controls['random_model'];random.setText('Tạo thông tin ngẫu nhiên');actions.addWidget(random);actions.addStretch()
    w.pending_summary.show();w.pending_summary.setObjectName('muted');actions.addWidget(w.pending_summary)
    run=w.controls['run'];run.setText('Chạy hàng đợi');actions.addWidget(run)
    apply=QPushButton('Đổi thông tin');apply.setObjectName('apply_now');apply.clicked.connect(w.change_now);w.controls['apply_now']=apply;actions.addWidget(apply)
    for item in (random,run):item.show()
    footer_layout.addLayout(actions);page.addWidget(footer)
    w.controls['verify'].setText('Kiểm tra bằng Probe')
    w.controls['verify'].setToolTip('Cài và chạy Probe trên điện thoại; xóa kết quả đo Probe trước đó. Không phải phép đọc ADB thuần chỉ đọc.')
    backup=w.tabs.widget(1);backup_actions=QHBoxLayout();backup_actions.setSpacing(8)
    restore=QPushButton('Khôi phục đã chọn');restore.setObjectName('primary')
    def restore_now():
        count=len(w.queue.jobs);w.restore_selected()
        if len(w.queue.jobs)>count:w.start_queue()
    restore.clicked.connect(restore_now);w.controls['restore_now']=restore;backup_actions.addWidget(restore)
    for key,text in (('refresh_backups','Làm mới'),('integrity','Kiểm tra bản sao'),('open_backup','Mở thư mục')):
        control=w.controls[key];control.setText(text);backup_actions.addWidget(control);control.show()
    backup_actions.addStretch();backup.layout().insertLayout(1,backup_actions)
    w.backups.setHorizontalHeaderLabels(['Bản sao','Ngày tạo','Khôi phục gần nhất','Số lần','Loại','Dung lượng','Máy nguồn','Trạng thái','Thư mục'])
    w.backups.setColumnHidden(7,False);w.backups.setColumnWidth(7,130)
    w.backup_search.setPlaceholderText('Tìm bản sao…')
    w.update_pending()
