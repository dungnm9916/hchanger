"""Extended reference layout, using Qt layouts to fit smaller screens."""
from PySide6.QtCore import Qt,QTimer,QObject,QEvent
from PySide6.QtWidgets import (QWidget,QFrame,QLabel,QLineEdit,QPushButton,QVBoxLayout,
    QHBoxLayout,QGridLayout,QBoxLayout,QScrollArea,QSplitter,QSizePolicy,QMenu)


class Reflow(QObject):
    def __init__(self,w,viewport,columns,header):
        super().__init__(w);self.w=w;self.viewport=viewport;self.columns=columns;self.header=header
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.arrange)
        viewport.installEventFilter(self);w.installEventFilter(self)
    def eventFilter(self,obj,event):
        if not getattr(self.w,'_closing',False) and event.type()==QEvent.Type.Resize:self.timer.start(0)
        return False
    def arrange(self):
        if getattr(self.w,'_closing',False):return
        # Reference: selectors above Information Device, not two competing panels.
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom)
        self.header.setDirection(QBoxLayout.Direction.LeftToRight if self.w.width()>=980 else QBoxLayout.Direction.TopToBottom)
        self.w.reflow_device_actions()


def box(title):
    frame=QFrame();frame.setObjectName('information');layout=QVBoxLayout(frame)
    layout.setContentsMargins(14,12,14,14);layout.setSpacing(10)
    caption=QLabel(title);caption.setObjectName('section');layout.addWidget(caption)
    return frame,layout


def fields_grid(fields):
    grid=QGridLayout();grid.setHorizontalSpacing(12);grid.setVerticalSpacing(7)
    for row,(caption,field) in enumerate(fields):
        label=QLabel(caption);label.setStyleSheet('font-size:12px;color:#adbed2;')
        grid.addWidget(label,row,0);field.setMinimumWidth(0)
        field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        grid.addWidget(field,row,1)
    grid.setColumnStretch(1,1)
    return grid


def apply_shell(w,canvas,header,left,device_scroll,change,info,title,menus,minimize,close,version):
    from .gui_pchanger_theme import STYLE
    w.setMinimumSize(680,420);w.resize(1069,760)
    # Preserve only the asset rules from the construction layer; the active
    # theme is based on Extended CSS, not the previous blue/pink shell.
    w.setStyleSheet(STYLE+
        'QComboBox::down-arrow{image:url("'+(w.root/'data/ui/arrow.svg').as_posix()+'");width:8px;height:5px;}'+
        'QCheckBox::indicator:checked{image:url("'+(w.root/'data/ui/check.svg').as_posix()+'");}')
    root=QVBoxLayout(canvas);root.setContentsMargins(10,6,10,10);root.setSpacing(6)
    top=QHBoxLayout(header);top.setContentsMargins(4,0,0,0)
    for child in header.findChildren(QLabel,options=Qt.FindChildOption.FindDirectChildrenOnly):
        child.setMinimumHeight(32);top.addWidget(child)
    top.addSpacing(60);top.addWidget(menus);top.addStretch()
    maximize=QPushButton('□');maximize.setFixedSize(34,30);maximize.setProperty('role','windowControl')
    maximize.setAccessibleName('Phóng to / khôi phục cửa sổ');maximize.setToolTip('Phóng to / khôi phục')
    maximize.clicked.connect(lambda:w.showNormal() if w.isMaximized() else w.showMaximized())
    minimize.setAccessibleName('Thu nhỏ');close.setAccessibleName('Đóng HChanger')
    top.addWidget(minimize);top.addWidget(maximize);top.addWidget(close)
    root.addWidget(header)
    split=QSplitter(Qt.Orientation.Horizontal);split.setChildrenCollapsible(False);root.addWidget(split,1)
    left.setMinimumWidth(210);left.setMaximumWidth(355)
    side=QVBoxLayout(left);side.setContentsMargins(0,0,0,0);side.setSpacing(6)
    side_header=QBoxLayout(QBoxLayout.Direction.LeftToRight);side_header.setSpacing(6)
    refresh=w.controls['refresh_devices'];refresh.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    from . import __version__
    version.setText('v'+__version__.replace('.dev','-dev').replace('rc','-RC'));version.setToolTip('HChanger '+__version__+' · giao diện Extended')
    side_header.addWidget(refresh);version.setStyleSheet('font-size:11px;font-weight:bold;font-style:italic;');side_header.addWidget(version)
    side.addLayout(side_header);side.addWidget(device_scroll,1);split.addWidget(left);split.addWidget(w.tabs)
    split.setStretchFactor(1,1);split.setSizes([320,730]);w.tabs.setMinimumWidth(430)
    split.setObjectName('mainSplitter')
    w.tabs.setTabText(0,'Change');w.tabs.setTabText(1,'Backup & Restore')
    w.tabs.tabBar().setMinimumHeight(40);w.tabs.tabBar().setMaximumHeight(16777215)
    for child in change.findChildren(QLabel,options=Qt.FindChildOption.FindDirectChildrenOnly):child.hide()
    info.hide();title.hide()
    page=QVBoxLayout(change);page.setContentsMargins(20,14,16,12);page.setSpacing(8)
    w.notice=QFrame();w.notice.setObjectName('notice');notice=QVBoxLayout(w.notice);notice.setContentsMargins(10,8,10,8)
    line=QHBoxLayout();w.notice_title=QLabel();w.notice_title.setWordWrap(True);line.addWidget(w.notice_title,1)
    w.recovery_button=QPushButton('Khôi phục…');w.recovery_button.clicked.connect(w.recover_interrupted);line.addWidget(w.recovery_button)
    w.notice_report=QPushButton('Kết quả');w.notice_report.clicked.connect(w.open_latest_report);line.addWidget(w.notice_report)
    w.notice_details=QPushButton('Chi tiết');w.notice_details.clicked.connect(w.show_notice_details);line.addWidget(w.notice_details)
    dismiss=QPushButton('×');dismiss.setFixedSize(24,24);dismiss.clicked.connect(w.notice.hide);line.addWidget(dismiss);notice.addLayout(line)
    w.notice_body=QLabel();w.notice_body.setWordWrap(True);w.notice_body.setTextFormat(Qt.TextFormat.PlainText)
    w.notice_body.hide();w.notice.hide();page.addWidget(w.notice)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content=QWidget();body=QVBoxLayout(content);body.setContentsMargins(0,0,7,0);body.setSpacing(14)
    columns=QBoxLayout(QBoxLayout.Direction.TopToBottom);columns.setSpacing(12)
    form=QWidget();form.setObjectName('changeSelectors');form.setMaximumWidth(460)
    form_layout=QVBoxLayout(form);form_layout.setContentsMargins(0,0,0,0);form_layout.setSpacing(14)
    grid=QGridLayout();grid.setHorizontalSpacing(10);grid.setVerticalSpacing(8)
    rows=[('Brand',w.brand_combo,w.random_brand),('Model',w.catalog,w.random_model_choice),
        ('Country',w.country_combo,w.random_country),('Sim',w.sim_combo,w.random_sim),
        ('Option Clear',w.clear_option,None),('Option Backup',w.backup_option,None)]
    for row,(caption,field,check) in enumerate(rows):
        caption_label=QLabel(caption);caption_label.setMinimumWidth(88)
        grid.addWidget(caption_label,row,0);field.setMinimumWidth(0);field.setMinimumContentsLength(8)
        field.setMinimumHeight(30)
        field.setAccessibleName(caption)
        field.setSizeAdjustPolicy(field.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        field.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed);grid.addWidget(field,row,1)
        if check:
            grid.addWidget(check,row,2);check.toggled.connect(w.invalidate_random_preview)
    grid.setColumnStretch(1,1);form_layout.addLayout(grid)
    preferences=QHBoxLayout();preferences.setSpacing(10)
    for control in (w.always_view,w.google_toggle,w.auto_install):preferences.addWidget(control)
    preferences.addStretch();form_layout.addLayout(preferences)
    columns.addWidget(form,0)
    current,current_layout=box('Information Device');w.device_information=current;w.connected_fields={}
    current_layout.setContentsMargins(12,10,12,10);current_layout.setSpacing(6)
    heading=current_layout.takeAt(0).widget();heading_row=QHBoxLayout();heading_row.addWidget(heading)
    heading_row.addStretch();w.live_badge=QLabel('Chưa kết nối');heading_row.addWidget(w.live_badge)
    current_layout.addLayout(heading_row)
    previous_brand=w.info_fields['Brand']
    w.info_fields['Brand']=QLineEdit(previous_brand.text());w.info_fields['Brand'].setReadOnly(True)
    previous_brand.deleteLater()
    for key in ('Model','Android / chế độ','Hãng','Product','Serial USB','Fingerprint'):
        value=QLineEdit('—');value.setReadOnly(True);w.connected_fields[key]=value
    comparison=QGridLayout();comparison.setHorizontalSpacing(10);comparison.setVerticalSpacing(5)
    for col,text in ((1,'Hiện tại'),(2,'Sẽ áp dụng')):
        label=QLabel(text);label.setStyleSheet('font-size:12px;font-weight:600;color:#adbed2;');comparison.addWidget(label,0,col)
    for row,(caption,actual,planned) in enumerate([
        ('Model','Model','Model'),('Android','Android / chế độ','Version'),('Hãng','Hãng','Brand'),
        ('Product','Product','Product'),('Fingerprint','Fingerprint','Fingerprint'),('Serial','Serial USB','Serial ID')],1):
        label=QLabel(caption);label.setStyleSheet('font-size:12px;color:#adbed2;');comparison.addWidget(label,row,0)
        for col,field in ((1,w.connected_fields[actual]),(2,w.info_fields[planned])):
            field.setMinimumWidth(0);field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
            field.setFixedHeight(26)
            comparison.addWidget(field,row,col)
    comparison.setColumnStretch(1,1);comparison.setColumnStretch(2,1);current_layout.addLayout(comparison)
    w.preview_state=QLabel('Chọn thông tin rồi bấm Random Info');w.preview_state.setWordWrap(True)
    w.preview_state.setStyleSheet('color:#bbbbbb;font-size:11px;')
    w.device_source=QLabel('Cắm USB và cho phép gỡ lỗi để đọc máy.');w.device_source.setWordWrap(True)
    w.device_source.setStyleSheet('font-size:11px;color:#bbbbbb;');current_layout.addWidget(w.device_source)
    w.current_probe_button=QPushButton('Kiểm tra bằng Probe');w.current_probe_button.setEnabled(False)
    w.current_probe_button.setToolTip('Cài và chạy Probe trên điện thoại; xóa kết quả đo Probe trước đó. Không phải phép đọc ADB thuần chỉ đọc.')
    w.current_probe_button.clicked.connect(lambda:w.run_now('verify'))
    preview_row=QHBoxLayout();preview_row.addWidget(w.preview_state,1);preview_row.addWidget(w.current_probe_button)
    current_layout.addLayout(preview_row)
    current.setMaximumWidth(650)
    columns.addWidget(current,0);body.addLayout(columns);body.addStretch()
    scroll.setWidget(content);page.addWidget(scroll,1)
    w.status_label.setWordWrap(True);w.status_label.setMinimumWidth(0);w.status_label.show()
    w.status_label.setText('Chọn máy → Random Info → Change Info')
    # One shared task footer stays visible when either tab is selected.
    w.task_footer=QFrame(canvas);footer=QVBoxLayout(w.task_footer)
    footer.setContentsMargins(8,4,8,2);footer.setSpacing(4)
    footer.addWidget(w.status_label);footer.addWidget(w.progress);root.addWidget(w.task_footer)
    actions=QHBoxLayout();random=w.controls['random_model'];random.setText('Random Info');random.show();actions.addWidget(random)
    run=w.controls['run'];run.setText('Chạy hàng đợi');run.show();actions.addWidget(run);actions.addStretch()
    apply=QPushButton('Change Info');apply.setObjectName('primary');apply.clicked.connect(w.change_now)
    w.controls['apply_now']=apply;actions.addWidget(apply);page.addLayout(actions)
    # Secondary tools have a consistent entry point without crowding the form.
    extended=QPushButton('Extended');extended.setToolTip('Ngày cài, bước chân, kernel, màn hình và GPS')
    extended.clicked.connect(w.open_extended)
    w.controls['extended']=extended;top.insertWidget(top.count()-4,extended)
    backup=w.tabs.widget(1);backup.layout().setContentsMargins(12,12,12,12)
    oldbar=backup.layout().takeAt(0).widget();oldbar.hide()
    w.backup_toolbar=QWidget(backup);w.backup_toolbar.setObjectName('backupToolbar')
    toolbar=QVBoxLayout(w.backup_toolbar);toolbar.setContentsMargins(0,0,0,0);toolbar.setSpacing(8)
    first=QHBoxLayout();first.addWidget(w.backup_count)
    w.backup_count.setMinimumWidth(0);w.backup_count.setMaximumWidth(125)
    w.backup_search.setMinimumSize(0,30);w.backup_search.setMaximumSize(16777215,32)
    w.backup_search.setPlaceholderText('Search backup…');first.addWidget(w.backup_search,1);toolbar.addLayout(first)
    pathrow=QHBoxLayout();pathrow.addWidget(QLabel('Đường dẫn'))
    w.backup_display_path=QLineEdit(w.backup_root.text());w.backup_display_path.setReadOnly(True)
    w.backup_display_path.setMinimumWidth(0);pathrow.addWidget(w.backup_display_path,1);pathrow.addWidget(w.controls['backup_path']);toolbar.addLayout(pathrow)
    backup.layout().insertWidget(0,w.backup_toolbar);backup.layout().setSpacing(8)
    oldbar.hide();oldbar.deleteLater()
    backup_actions=QHBoxLayout()
    restore=QPushButton('Khôi phục đã chọn');restore.clicked.connect(w.restore_now)
    w.controls['restore_now']=restore;backup_actions.addWidget(restore)
    reload=w.controls['refresh_backups'];reload.setText('Làm mới');reload.show();backup_actions.addWidget(reload);backup_actions.addStretch()
    backup.layout().insertLayout(1,backup_actions)
    w.backups.setHorizontalHeaderLabels(['Name','Date Created','Last Restore','Total','Type','Size','Máy nguồn','Trạng thái','Thư mục'])
    w.backups.setColumnHidden(7,False);w.backups.itemSelectionChanged.connect(w.refresh_context_actions)
    from PySide6.QtWidgets import QAbstractItemView
    w.backups.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked|QAbstractItemView.EditTrigger.EditKeyPressed)
    w.backups.itemChanged.connect(w.backup_name_edited)
    w.tabs.currentChanged.connect(w.tab_changed)
    settings=w.tabs.widget(2);w.tabs.removeTab(2)
    settings_scroll=QScrollArea();settings_scroll.setWidgetResizable(True);settings_scroll.setWidget(settings)
    w.tabs.addTab(settings_scroll,'Settings');w.tabs.tabBar().setTabVisible(2,False)
    w.backup_root.textChanged.connect(lambda text:w.backup_display_path.setText(text))
    for menu in menus.findChildren(QMenu):menu.aboutToShow.connect(w.sync_menu_controls)
    w.responsive_shell=Reflow(w,scroll.viewport(),columns,side_header)
    split.splitterMoved.connect(lambda *_:w.responsive_shell.timer.start(0));w.responsive_shell.timer.start(0)
    for dialog in (w.details,w.log_panel):dialog.setMinimumSize(360,260)
    w.log_panel.resize(800,480)
    w.refresh_context_actions()
    w.update_pending()
