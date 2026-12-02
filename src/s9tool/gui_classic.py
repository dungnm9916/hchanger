"""Keep the original compact HChanger shell and improve its interaction details."""
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtWidgets import QFrame,QLabel,QLineEdit,QPushButton,QVBoxLayout,QHBoxLayout,QScrollArea


def apply_shell(w,canvas,header,left,device_scroll,change,info,title,menus,minimize,close,version):
    # The original palette, custom header, sidebar and single-column form remain.
    w.setStyleSheet(w.styleSheet()+'''
        QLabel#dialogTitle {font-size:22px;font-weight:600;}
        QLabel#dialogBody {font-size:14px;color:#d0dbe7;}
        QLabel#eyebrow {font-size:11px;color:#b3c6dd;}
        QScrollArea {background:transparent;border:0;}
        QScrollArea > QWidget > QWidget {background:#1e2531;}
        QPushButton#danger {background:#b94f6d;color:white;}
        QFrame#notice {background:#342b39;border:1px solid #8d5c79;border-radius:10px;}
        QLineEdit[readOnly="true"] {color:#dce5ef;}
    ''')
    w.tabs.setTabText(0,'Change');w.tabs.setTabText(1,'Backup & Restore')
    version.setGeometry(170,11,150,19);version.setStyleSheet('font-size:11px;font-weight:bold;font-style:italic;')
    w.status_label.setText('Chọn máy → Random Info → Change Info')
    w.status_label.setFixedWidth(315)
    title.setText('Thông tin sẽ áp dụng');title.setToolTip('Bản xem trước. Chưa ghi lên máy.')
    w.preview_state=QLabel(change);w.preview_state.hide()
    w.live_badge=QLabel('Chưa kết nối',change);w.live_badge.setStyleSheet('color:#adccdc;font-size:12px;')
    current=QFrame(change);current.setObjectName('information')
    current_title=QLabel('Máy đang kết nối',change);current_title.setObjectName('infoTitle')
    w.connected_fields={}
    for index,key in enumerate(('Model','Android / chế độ','Hãng','Product','Serial USB','Fingerprint')):
        caption=QLabel(key,current);caption.setGeometry(12,12+index*31,112,25)
        caption.setStyleSheet('font-size:12px;color:#adbed2;')
        value=QLineEdit('—',current);value.setReadOnly(True);value.setGeometry(126,12+index*31,178,25)
        w.connected_fields[key]=value
    w.device_source=QLabel('Cắm USB và cho phép gỡ lỗi để đọc máy.',change)
    w.device_source.setWordWrap(True);w.device_source.setStyleSheet('font-size:11px;color:#adbed2;')
    w.current_probe_button=QPushButton('Kiểm tra bằng Probe',change);w.current_probe_button.setEnabled(False)
    w.current_probe_button.setToolTip('Cài và chạy Probe trên điện thoại; xóa kết quả đo Probe trước đó. Không phải phép đọc ADB thuần chỉ đọc.')
    w.current_probe_button.clicked.connect(lambda:w.run_now('verify'))
    w.notice=QFrame(change);w.notice.setObjectName('notice');notice=QVBoxLayout(w.notice)
    notice.setContentsMargins(12,10,12,10);notice.setSpacing(7)
    heading=QHBoxLayout();w.notice_title=QLabel();w.notice_title.setWordWrap(True)
    w.notice_title.setStyleSheet('font-weight:600;');heading.addWidget(w.notice_title,1)
    dismiss=QPushButton('×');dismiss.setFixedSize(22,22);dismiss.clicked.connect(w.notice.hide);heading.addWidget(dismiss);notice.addLayout(heading)
    w.notice_body=QLabel();w.notice_body.setWordWrap(True);w.notice_body.setTextFormat(Qt.TextFormat.PlainText)
    w.notice_body.setStyleSheet('font-size:12px;')
    explanation=QScrollArea();explanation.setWidgetResizable(True);explanation.setFrameShape(QFrame.Shape.NoFrame)
    explanation.setStyleSheet('QScrollArea,QWidget {background:#342b39;}')
    explanation.setWidget(w.notice_body);notice.addWidget(explanation,1)
    actions=QHBoxLayout();w.recovery_button=QPushButton('Khôi phục bản an toàn')
    w.recovery_button.clicked.connect(w.recover_interrupted);actions.addWidget(w.recovery_button)
    w.notice_report=QPushButton('Xem kết quả');w.notice_report.clicked.connect(w.open_latest_report);actions.addWidget(w.notice_report)
    notice.addLayout(actions);w.notice.hide()
    # Main controls keep the same preview/confirmation/queue implementation.
    random=w.controls['random_model'];random.setParent(change);random.setText('Random Info');random.show()
    run=w.controls['run'];run.setParent(change);run.setText('Chạy hàng đợi');run.show()
    apply=QPushButton('Change Info',change);apply.setObjectName('primary');apply.clicked.connect(w.change_now)
    w.controls['apply_now']=apply
    w.backup_search.setPlaceholderText('Tìm bản sao…')
    w.backups.setHorizontalHeaderLabels(['Bản sao','Ngày tạo','Khôi phục gần nhất','Số lần','Loại','Dung lượng','Máy nguồn','Trạng thái','Thư mục'])
    w.backups.setColumnHidden(7,False)

    def arrange(width,height):
        header.resize(width,47);minimize.move(width-90,10);close.move(width-46,10)
        left.setGeometry(10,47,320,height-57);device_scroll.setGeometry(0,34,320,height-91)
        w.tabs.setGeometry(340,47,width-350,height-57)
        # Keep old coordinates for the form. Use the formerly empty right side
        # for actual device data, so preview and measurements never get mixed.
        area=width-350;right=max(300,area-355)
        w.live_badge.setGeometry(355,12,right-15,22)
        current.setGeometry(350,48,right,208);current_title.setGeometry(364,38,135,20)
        for value in w.connected_fields.values():value.resize(max(145,right-138),25)
        w.device_source.setGeometry(350,264,right,32)
        w.current_probe_button.setGeometry(350,298,right,27)
        info.setGeometry(20,322,287,180);title.setGeometry(36,311,175,21)
        for index,key in enumerate(('Model','Version','Product','Fingerprint','Serial ID')):
            field=w.info_fields[key];field.setGeometry(110,10+index*32,155,25)
        captions=[label for label in info.findChildren(QLabel) if label.parent() is info]
        for index,caption in enumerate(captions):
            caption.setGeometry(15,10+index*32,92,25)
            if caption.text()=='Version':caption.setText('Android')
            elif caption.text()=='Serial ID':caption.setText('Serial mới')
        w.notice.setGeometry(350,338,right,164)
        bottom=height-138
        random.setGeometry(20,bottom,120,30);run.setGeometry(150,bottom,135,30);apply.setGeometry(area-140,bottom,120,30)
        w.progress.setGeometry(20,bottom-7,max(200,area-40),3)

    class Anchors(QObject):
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Type.Resize:arrange(event.size().width(),event.size().height())
            return False
    w.ui_anchors=Anchors(canvas);canvas.installEventFilter(w.ui_anchors)
    arrange(1069,651)

