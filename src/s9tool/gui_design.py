from __future__ import annotations
import json
from pathlib import Path
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon, QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
    QPushButton, QLineEdit, QPlainTextEdit, QComboBox, QTabWidget, QTableWidget,
    QAbstractItemView, QHeaderView, QProgressBar, QFrame, QSplitter, QCheckBox, QScrollArea, QMenuBar, QSizeGrip, QCompleter)
from . import __version__
from .profile import validate
from .catalog import import_catalog
from .presentation import model_label

STYLE = """
QWidget {font-family:"Segoe UI"; font-size:13px; color:#ededed;}
QMainWindow, QWidget#canvas {background:#171918;}
QDialog, QMessageBox {background:#1c1d22;}
QListWidget {background:#202126; color:#ededed; border:1px solid #3a3b42; border-radius:8px; selection-background-color:#164e48;}
QWidget#canvas {border:1px solid #33343a; border-radius:12px;}
QFrame#header {background:transparent; border:0;}
QLabel#brand {color:#f3f3f3; font-size:17px; font-weight:600;}
QLabel#brandH {color:#0f766e; font-size:22px; font-weight:700;}
QLabel#badge, QLabel#muted {color:#8b93a7; font-size:12px;}
QLabel#section {color:#a9b4c4; font-size:13px; font-weight:600;}
QLabel#empty {color:#747885; padding:18px 8px;}
QFrame#card {background:#1e1f24; border:1px solid #2b2c32; border-radius:12px;}
QFrame#sidebar {background:#202126; border:0; border-radius:14px;}
QPushButton {background:#232428; color:#ededed; border:1px solid #3a3b42; border-radius:9px; padding:8px 15px; font-weight:500;}
QPushButton:hover {background:#33343a;}
QPushButton:pressed {background:#292a31;}
QPushButton:disabled {background:#2c2d33; color:#777b86; border-color:#2c2d33;}
QPushButton#primary, QPushButton#navy, QPushButton[role="primary"] {background:#0f766e; color:white; border:0; font-weight:600;}
QPushButton#primary:hover, QPushButton#navy:hover {background:#0e8278;}
QPushButton#primary:pressed {background:#115e59;}
QPushButton#quiet {background:#232428; color:#b9bcc6;}
QPushButton#windowControl {background:transparent; border:0; color:#b9bcc6; padding:2px; min-width:30px; max-width:30px;}
QPushButton#windowControl:hover {background:#33343a;}
QPushButton#closeControl {background:transparent; border:0; padding:2px; min-width:30px; max-width:30px;}
QPushButton#closeControl:hover {background:#e81123;}
QLineEdit, QComboBox {background:#262731; color:#ededed; border:1px solid #3a3b42; border-radius:8px; padding:7px 10px; selection-background-color:#0f766e;}
QPlainTextEdit {background:#202126; color:#ededed; border:1px solid #3a3b42; border-radius:8px; padding:8px; selection-background-color:#0f766e;}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {border-color:#0f766e;}
QComboBox::drop-down {border:0; width:22px;}
QComboBox QAbstractItemView {background:#232428; color:#ededed; selection-background-color:#0f766e;}
QTabWidget::pane {background:#1c1d22; border:0;}
QTabBar::tab {background:transparent; color:#8b8e99; border:0; padding:9px 19px 11px; margin-right:4px; font-size:14px; font-weight:600;}
QTabBar::tab:hover {color:#c4c6cf;}
QTabBar::tab:selected {color:#f3f3f3; border-bottom:2px solid #0f766e;}
QTableWidget {background:#1e1f24; alternate-background-color:#232428; border:0; gridline-color:#2b2c32; selection-background-color:#164e48; selection-color:#ededed;}
QHeaderView::section {background:#262731; color:#a9b4c4; border:0; padding:8px;}
QProgressBar {background:#2c2d33; border:0; border-radius:3px; min-height:4px; max-height:4px;}
QProgressBar::chunk {background:#0f766e; border-radius:3px;}
QScrollArea, QWidget#changeContent {background:#1c1d22; border:0;}
QScrollBar:vertical {background:#1c1d22; width:10px;}
QScrollBar::handle:vertical {background:#484953; border-radius:5px; min-height:25px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QScrollBar:horizontal {background:#1c1d22; height:9px;}
QScrollBar::handle:horizontal {background:#484953; border-radius:4px; min-width:25px;}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QSplitter::handle {background:transparent; width:12px;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:17px; height:17px; border:1px solid #454650; border-radius:5px; background:#262731;}
QCheckBox::indicator:checked {background:#0f766e; border-color:#0f766e;}
QFrame#deviceCard {background:#1e1f24; border:1px solid #2b2c32; border-radius:12px;}
QFrame#deviceCard[selected="true"] {border-color:#0f766e; background:#123c39;}
QPushButton#cardAction {background:#2a2b31; border:0; border-radius:10px; padding:0;}
QPushButton#cardAction:hover {background:#0f766e;}
QMenuBar {background:transparent; color:#b9bcc6;}
QMenuBar::item {padding:5px 12px;}
QMenuBar::item:selected {background:#33343a;}
QMenu {background:#232428; border:1px solid #33343a; padding:6px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#0f766e; color:white;}
"""

class Header(QFrame):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemMove()
    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            window.showNormal() if window.isMaximized() else window.showMaximized()


def action_icon(name):
    from PySide6.QtSvg import QSvgRenderer
    shapes = {
        'backup': '<path d="M4 14v6h16v-6M12 3v12M8 11l4 4 4-4"/>',
        'restore': '<path d="M4 14v6h16v-6M12 15V3M8 7l4-4 4 4"/>',
        'random': '<path d="M3 6h3l12 12h3M17 15l4 3-4 3M3 18h3l5-5M13 11l5-5h3M17 3l4 3-4 3"/>',
        'change': '<path d="M13 3L5 14h6l-1 7 9-12h-6z"/>',
        'view': '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
        'apk': '<path d="M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 5 9-5M12 12v9"/>',
    }
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="#ededed" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'+shapes[name]+'</g></svg>').encode()
    pix = QPixmap(48,48); pix.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pix); QSvgRenderer(svg).render(painter); painter.end(); pix.setDevicePixelRatio(2)
    return QIcon(pix)


def logo(size=52):
    # Original H mark, drawn as vector geometry at twice resolution.
    pix = QPixmap(size*2, size*2); pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor('#5eead4'))
    painter.drawRoundedRect(0, 0, size*2, size*2, 22, 22)
    painter.setBrush(QColor('#ffffff'))
    unit = size*2/100
    for x,y,w,h in ((26,22,12,56),(62,22,12,56),(38,43,24,12)):
        painter.drawRect(int(x*unit),int(y*unit),int(w*unit),int(h*unit))
    painter.end(); pix.setDevicePixelRatio(2)
    return pix


def label(text, name=None):
    item = QLabel(text)
    if name: item.setObjectName(name)
    return item


def button(text, handler, name=None):
    item = QPushButton(text)
    if name: item.setObjectName(name)
    item.clicked.connect(handler)
    return item


def card(title):
    frame = QFrame(); frame.setObjectName('card'); layout = QVBoxLayout(frame)
    layout.setContentsMargins(16,14,16,14); layout.setSpacing(12)
    if title: layout.addWidget(label(title,'section'))
    return frame,layout


def table(columns):
    t = QTableWidget(0,len(columns)); t.setHorizontalHeaderLabels(columns)
    t.setAlternatingRowColors(True); t.verticalHeader().hide()
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().setDefaultSectionSize(38)
    return t


# Pchanger 4.4 geometry and palette, independently implemented with Qt.
PCHANGER_STYLE = """
QWidget {font-family:"Segoe UI";font-size:13px;color:#f3f3f3;}
QMainWindow {background:transparent;}
QWidget#canvas {background:#171c26;border-radius:10px;}
QWidget#changeContent,QTabWidget::pane {background:#1e2531;border:0;border-radius:10px;}
QTabWidget {background:#202938;border-radius:10px;}
QTabWidget::pane {top:2px;}
QFrame#sidebar {background:transparent;}
QScrollArea#deviceScroll,QWidget#deviceHolder {background:#293545;border:0;border-radius:15px;}
QScrollArea#deviceScroll > QWidget > QWidget {background:#293545;}
QFrame#deviceCard {background:#1e2531;border:0;border-radius:10px;}
QFrame#deviceCard:hover {background:#263544;}
QFrame#deviceCard[selected="true"] {border:1px solid #485974;}
QPushButton {background:#0f766e;color:#ffffff;border:0;border-radius:5px;padding:3px 8px;}
QPushButton:hover {background:#0e8278;}
QPushButton:pressed {background:#115e59;}
QPushButton:disabled {background:#303b48;color:#777;}
QPushButton[role="deviceAction"] {background:#0f766e;border-radius:20px;padding:0;}
QPushButton[role="deviceAction"]:hover {background:#0e8278;}
QPushButton[role="deviceAction"]:pressed {background:#115e59;}
QPushButton[role="deviceAction"]:disabled {background:#303b48;}
QPushButton[role="windowControl"] {background:transparent;color:#ddd;}
QPushButton[role="windowControl"]:hover {background:#34475b;}
QComboBox,QLineEdit {background:#273242;border:1px solid #405168;border-radius:6px;padding:3px 8px;color:#dce5ef;}
QComboBox:disabled {color:#777;}
QComboBox QLineEdit {background:transparent;border:0;padding:0;}
QComboBox::drop-down {border:0;width:20px;}
QComboBox QAbstractItemView {background:#273242;color:#dce5ef;selection-background-color:#3c3f41;}
QTabBar {background:#202938;border-bottom:1px solid black;}
QTabBar::tab {background:#202938;color:#8293ab;padding:6px 12px;border:0;font-size:14px;}
QTabBar::tab:selected {color:#fff;}
QTabBar::tab:hover {color:#bccbdd;}
QFrame#information {border:1px solid #485974;border-radius:15px;background:#1e2531;}
QLabel#infoTitle {background:#1e2531;color:#afbdd0;font-size:12px;}
QLabel#deviceStatus,QCheckBox#serialChoice {color:#c3d7e6;font-size:11px;font-weight:bold;}
QCheckBox {spacing:7px;font-size:12px;}
QCheckBox::indicator {width:13px;height:13px;background:#555;border:1px solid #707070;border-radius:3px;}
QCheckBox::indicator:checked {background:#0f766e;}
QCheckBox::indicator:disabled {background:#293545;border-color:#555;}
QCheckBox#serialChoice::indicator {width:0;height:0;border:0;background:transparent;}
QCheckBox:disabled {color:#777;}
QTableWidget {background:#293545;alternate-background-color:#405168;border:0;gridline-color:#777;selection-background-color:#315c68;font-size:14px;}
QHeaderView::section {background:#344357;color:#d2d0d0;border:0;padding:8px 4px;font-size:13px;}
QMenuBar {background:#202938;}
QMenuBar::item {padding:5px 10px;}
QMenuBar::item:selected {background:#365366;}
QMenu {background:#253747;border:0;padding:4px;}
QMenu::item {padding:7px 18px;}
QMenu::item:selected {background:#365366;}
QMenu::item:disabled {color:#777;}
QDialog,QMessageBox {background:#1e2531;}
QPlainTextEdit,QListWidget {background:#273242;color:#dce5ef;border:1px solid #405168;border-radius:5px;}
QScrollBar:vertical {background:transparent;width:7px;}
QScrollBar::handle:vertical {background:#2dd4bf;border-radius:3px;min-height:20px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {background:#d8e7ee;color:#000;border:0;padding:5px;}
QProgressBar {background:#333;border:0;max-height:3px;}
QProgressBar::chunk {background:#0f766e;}
"""

def build_ui(w):
    from PySide6.QtCore import QObject,QEvent
    from PySide6.QtWidgets import QDialog
    w.setWindowTitle('HChanger');w.resize(1069,651);w.setMinimumSize(1069,651)
    w.setWindowFlag(Qt.WindowType.FramelessWindowHint,True);w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    w.setWindowIcon(QIcon(logo()));w.setStyleSheet(PCHANGER_STYLE+
        'QComboBox::down-arrow{image:url("'+(w.root/'data/ui/arrow.svg').as_posix()+'");width:8px;height:5px;}'+
        'QCheckBox::indicator:checked{image:url("'+(w.root/'data/ui/check.svg').as_posix()+'");}')
    canvas=QWidget();canvas.setObjectName('canvas');w.setCentralWidget(canvas);w.controls={};w.menu_controls=[]
    def control(key,text,handler,parent=None):
        b=button(text,handler);b.setParent(parent or canvas);b.setObjectName(key);w.controls[key]=b;return b
    def hidden_control(key,text,handler):
        b=control(key,text,handler);b.hide();return b
    header=Header(canvas);header.setGeometry(0,0,1069,47)
    mark=label('H');mark.setParent(header);mark.setStyleSheet('color:#5eead4;font-size:32px;font-weight:bold;');mark.setGeometry(14,6,33,36)
    name=label('Changer');name.setParent(header);name.setStyleSheet('font-size:18px;');name.setGeometry(44,11,100,30)
    menus=QMenuBar(header);menus.setNativeMenuBar(False);menus.setGeometry(244,10,145,29)
    options=menus.addMenu('Options');logs_menu=menus.addMenu('Logs');help_menu=menus.addMenu('Help')
    from .app_preferences import quiet_change_enabled
    w.quiet_change=options.addAction('Tắt âm và rung khi Change')
    w.quiet_change.setCheckable(True);w.quiet_change.setChecked(quiet_change_enabled(w.root))
    w.quiet_change.setToolTip('Mặc định bật: giữ Android im lặng trước/sau Change, chặn cả báo thức và media. '
        'Bỏ chọn không tự bật tiếng lại. Rung từ bootloader/TWRP không thuộc cài đặt này.')
    w.quiet_change.triggered.connect(w.save_quiet_preference)
    options.addAction('Khôi phục âm và rung trước Change',lambda:w.enqueue('quiet-restore'))
    options.addAction('Hoàn tác Change gần nhất',w.undo_last_change)
    options.addAction('Hoàn tất thiết lập sau boot',lambda:w.run_now('post-boot'))
    options.addSeparator()
    minimize=button('—',w.showMinimized);minimize.setParent(header);minimize.setFixedSize(34,30);minimize.setProperty('role','windowControl')
    close=button('×',w.close);close.setParent(header);close.setStyleSheet('QPushButton:hover{background:#e81123;}');close.setFixedSize(34,30)
    close.setProperty('role','windowControl')
    left=QFrame(canvas);left.setObjectName('sidebar')
    reload=control('refresh_devices','Reload Devices',w.refresh_devices,left);reload.setGeometry(14,5,135,30);reload.setIcon(QIcon(str(w.root/'data/ui/reload.svg')));reload.setIconSize(QSize(20,20))
    version=label(f'Version: {__version__}');version.setParent(left);version.setGeometry(201,11,119,19);version.setStyleSheet('font-weight:bold;font-style:italic;')
    w.device_count=QLabel();w.device_count.hide()
    w.devices=table(['Chọn','Serial USB','Trạng thái','Máy']);w.devices.setParent(canvas);w.devices.hide()
    device_scroll=QScrollArea(left);device_scroll.setObjectName('deviceScroll');device_scroll.setWidgetResizable(True);device_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w.device_holder=QWidget();w.device_holder.setObjectName('deviceHolder');w.device_cards=QVBoxLayout(w.device_holder);w.device_cards.setContentsMargins(10,5,10,5);w.device_cards.setSpacing(5);device_scroll.setWidget(w.device_holder)
    w.empty_devices=QLabel('');w.device_cards.addWidget(w.empty_devices);w.device_cards.addStretch()
    tab_background=QFrame(canvas);tab_background.setStyleSheet('background:#202938;border-top-left-radius:10px;border-top-right-radius:10px;')
    w.tabs=QTabWidget(canvas);w.tabs.setIconSize(QSize(22,25));w.tabs.tabBar().setFixedHeight(40)
    change=QWidget();change.setObjectName('changeContent');w.tabs.addTab(change,QIcon(str(w.root/'data/ui/tab-change.svg')),'Change')
    from .catalog import load_builtin
    from .catalog_store import models,regions
    try:w.all_catalog=models(w.root)
    except (OSError,ValueError):w.all_catalog=load_builtin(w.root)
    w.brand_combo=QComboBox(change);w.brand_combo.addItem('Tất cả')
    w.brand_combo.addItems(sorted({p.get('build',{}).get('brand') or p.get('extended',{}).get('hardware.brand','') for p in w.all_catalog}-{''}))
    w.catalog=QComboBox(change);w.catalog.setEditable(True);w.catalog.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);w.catalog.setMaxVisibleItems(14)
    for p in w.all_catalog:w.catalog.addItem(model_label(p),p)
    completion=QCompleter(w.catalog.model(),w.catalog);completion.setFilterMode(Qt.MatchFlag.MatchContains);completion.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive);w.catalog.setCompleter(completion)
    w.regions=json.loads((w.root/'data/regions.json').read_text(encoding='utf-8'))['countries']
    try:w.regions=regions(w.root,w.regions)
    except (OSError,ValueError,TypeError,KeyError):pass
    country=w.country_combo=QComboBox(change);country.addItem('Giữ nguyên',None)
    for region in w.regions:country.addItem(region['name'],region)
    country.setToolTip('GPS và locale/timezone trong preview; không đổi IP')
    sim=w.sim_combo=QComboBox(change);sim.setEditable(True);sim.addItem('Current',None);sim.setToolTip('Tên nhà mạng / MCC-MNC qua hook ROM; không đổi SIM thật. Cần kiểm tra kết quả trên máy.')
    w.fill_sim_presets()
    clear=w.clear_option=QComboBox(change)
    for text,mode in [('Chỉ Info','none'),('Clear App','apps'),('Clear Gmail & Apps','gmail-apps'),('Format Data','format-data')]:clear.addItem(text,mode)
    clear.setToolTip('Clear có thể xóa app, tài khoản, dữ liệu hệ thống và bộ nhớ trong; xem kế hoạch và xác nhận riêng theo serial')
    clear.activated.connect(w.cleanup_mode_changed)
    w.backup_option=QComboBox(change);w.backup_option.addItems(['Full Data','Gmail','App']);w.backup_option.setCurrentIndex(2)
    w.random_brand=QCheckBox('Random',change);w.random_model_choice=QCheckBox('Random',change)
    w.random_country=QCheckBox('Random',change);w.random_sim=QCheckBox('Random',change)
    random_checks=[w.random_brand,w.random_model_choice,w.random_country,w.random_sim]
    for i,(title,field,y) in enumerate([('Brand',w.brand_combo,20),('Model',w.catalog,57),('Country',country,94),('Sim',sim,125),('Option Clear',clear,162),('Option Backup',w.backup_option,199)]):
        caption=QLabel(title,change);caption.setGeometry(20,y,90,30);field.setGeometry(120,y,150,22 if title=='Country' else 30)
        if i<4:
            check=random_checks[i]
            check.setGeometry(280,y,90,30)
            check.setObjectName(('random_brand','random_model','random_country','random_sim')[i])
    w.always_view=QCheckBox('Always View',change);w.always_view.setGeometry(20,256,105,24)
    w.google_toggle=QCheckBox('Tắt Google',change);w.google_toggle.setGeometry(132,256,94,24)
    w.google_toggle.setToolTip('Gỡ Play Store, Play services và Google Search cho user 0 sau khi đổi info đạt')
    w.google_toggle.toggled.connect(w.workflow_google_changed)
    w.auto_install=QCheckBox('Auto Install Apk',change);w.auto_install.setGeometry(231,256,140,24)
    w.auto_install.setToolTip('Chọn APK và cố định SHA-256; chỉ cài sau khi đổi info đạt')
    w.auto_install.toggled.connect(w.workflow_apks_changed)
    w.status_label=QLabel('',change);w.status_label.setGeometry(20,287,500,22)
    info=QFrame(change);info.setObjectName('information');info.setGeometry(20,322,287,208)
    title=QLabel('Information Device',change);title.setObjectName('infoTitle');title.setGeometry(36,313,115,21);title.setToolTip('Hồ sơ đang chọn. Options → Kiểm tra để đo trên máy.')
    w.info_fields={}
    for i,key in enumerate(['Model','Version','Product','Fingerprint','Serial ID']):
        caption=QLabel(key,info);caption.setGeometry(20,16+i*37,90,26);caption.setStyleSheet('font-weight:600;')
        field=QLineEdit(info);field.setReadOnly(True);field.setGeometry(110,15+i*37,155,26);w.info_fields[key]=field
    for key in ['Brand','RAM','GPU','CPU','Display']:w.info_fields[key]=QLabel()
    w.profile_summary=QLabel();w.profile_summary.hide()
    # Advanced tools remain available through menus; no explanatory cards on Change.
    advanced=QDialog(w);advanced.setWindowTitle('Advanced');advanced.resize(650,480);w.details=advanced;dl=QVBoxLayout(advanced);detail=QTabWidget();dl.addWidget(detail)
    w.editor=QPlainTextEdit(advanced);w.editor.hide()
    w.profile_fields={};build=QWidget();form=QGridLayout(build)
    for i,(caption,group,key) in enumerate([('Brand','build','brand'),('Model','build','model'),('Manufacturer','build','manufacturer'),('Product','build','product'),('Device','build','device'),('Operator','identity','operator.name'),('MCC/MNC','identity','operator.numeric')]):
        field=QLineEdit();w.profile_fields[(group,key)]=field;field.editingFinished.connect(w.form_to_profile);form.addWidget(QLabel(caption),i,0);form.addWidget(field,i,1)
    w.fingerprint=QLineEdit();w.fingerprint.editingFinished.connect(w.form_to_profile);form.addWidget(QLabel('Fingerprint'),7,0);form.addWidget(w.fingerprint,7,1);detail.addTab(build,'Build')
    from .location_ui import add_location
    add_location(w,detail)
    w.observed_summary=QLabel('');w.observed_summary.setWordWrap(True);detail.addTab(w.observed_summary,'Result')
    advanced.setWindowTitle('HChanger Extended');advanced.resize(720,680)
    from .gui_extended import add_extended_tab
    extended_page = add_extended_tab(w,detail)

    def show_details(page):
        from .window_placement import fit_window

        detail.setCurrentWidget(page)
        available = w.screen().availableGeometry()
        # Qt can request a larger layout after the dialog first becomes visible.
        advanced.setMaximumSize(max(advanced.minimumWidth(), available.width() - 40),
                                max(advanced.minimumHeight(), available.height() - 60))
        advanced.resize(720, 680)
        advanced.show()
        fit_window(advanced, owner=w, center=True)
        advanced.raise_()

    def open_extended():
        w.load_extended_form()
        show_details(extended_page)

    w.open_extended = open_extended
    w.editor.textChanged.connect(w.profile_to_form);w.catalog.currentIndexChanged.connect(w.select_catalog)
    w.brand_combo.currentTextChanged.connect(w.filter_models)
    country.activated.connect(w.country_selected)
    sim.activated.connect(w.sim_selected)
    sim.lineEdit().editingFinished.connect(w.sim_selected)
    if w.catalog.count():w.select_catalog(w.catalog.currentIndex())
    else:w.editor.setPlainText('{"schema":1,"extended":{}}')
    backup=QWidget();backup.setObjectName('changeContent');w.tabs.addTab(backup,QIcon(str(w.root/'data/ui/tab-backup.svg')),'Backup && Restore')
    bl=QVBoxLayout(backup);bl.setContentsMargins(15,0,10,10);bl.setSpacing(0)
    toolbar=QHBoxLayout();toolbar.setContentsMargins(0,0,0,0);w.backup_count=QLabel('Tổng Số: 0');w.backup_count.setFixedWidth(105);toolbar.addWidget(w.backup_count)
    w.backup_search=QLineEdit();w.backup_search.setPlaceholderText('Search');w.backup_search.setFixedSize(168,32);w.backup_search.textChanged.connect(w.filter_backups);toolbar.addWidget(w.backup_search)
    path_label=QLabel('Đường Dẫn');path_label.setToolTip(str(w.root/'Backups'));toolbar.addWidget(path_label,1);edit_path=control('backup_path','Edit',w.show_settings,backup);edit_path.setFixedSize(58,25);toolbar.addWidget(edit_path);bar=QWidget();bar.setFixedHeight(46);bar.setLayout(toolbar);bl.addWidget(bar)
    w.backups=table(['Name','Date Created','Last Restore','Total','Type','Size','Máy nguồn','Trạng thái','Thư mục']);w.backups.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    w.backups.verticalHeader().setDefaultSectionSize(30);w.backups.setWordWrap(False)
    for col,width in enumerate([200,150,150,40,49,100]):w.backups.setColumnWidth(col,width)
    for col in (6,7,8):w.backups.setColumnHidden(col,True)
    w.backups.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);w.backups.customContextMenuRequested.connect(w.backup_context_menu);bl.addWidget(w.backups)
    settings=QWidget();sl=QVBoxLayout(settings);w.tabs.addTab(settings,'Settings');w.tabs.tabBar().setTabVisible(2,False)
    from .app_preferences import default_backup_root
    w.adb_path=QLineEdit(str(w.root/'data/adb/adb.exe'));w.backup_root=QLineEdit(str(default_backup_root(w.root)))
    w.backup_root.editingFinished.connect(w.save_user_paths)
    for caption,field in [('ADB',w.adb_path),('Lưu backup',w.backup_root)]:
        sl.addWidget(QLabel(caption));row=QHBoxLayout();row.addWidget(field);row.addWidget(control('path_'+caption,'Edit',lambda _,f=field,t=caption:w.choose_path(f,t),settings));sl.addLayout(row)
    w.packages=QPlainTextEdit();w.packages.setPlaceholderText('Packages');sl.addWidget(w.packages)
    row=QHBoxLayout();row.addWidget(control('choose_apps','Select Apps',w.choose_apps,settings));row.addWidget(control('backup_apps','Backup Apps',lambda:w.enqueue('apps-backup'),settings));sl.addLayout(row)
    row=QHBoxLayout();w.partitions=QLineEdit('boot system vendor data');w.partitions.hide();w.partition_choices={}
    for name in ['boot','system','vendor','data','recovery','efs']:
        check=QCheckBox(name.upper() if name=='efs' else name.title());check.setChecked(name in ('boot','system','vendor','data'));w.partition_choices[name]=check;row.addWidget(check)
        check.toggled.connect(lambda *_:w.partitions.setText(' '.join(n for n,c in w.partition_choices.items() if c.isChecked())))
    sl.addLayout(row);row=QHBoxLayout();row.addWidget(control('discover_partitions','TWRP',lambda:w.enqueue('partitions'),settings));row.addWidget(control('backup_partitions','Backup System',lambda:w.enqueue('partitions-backup'),settings));sl.addLayout(row);w.partition_summary=QLabel('');sl.addWidget(w.partition_summary);sl.addStretch()
    log_dialog=QDialog(w);log_dialog.setWindowTitle('Logs · Phiên hiện tại');log_dialog.resize(720,420);w.log_panel=log_dialog;ll=QVBoxLayout(log_dialog);w.log=QPlainTextEdit();w.log.setReadOnly(True);ll.addWidget(w.log);ll.addWidget(control('clear_log','Xóa nội dung cửa sổ log',w.log.clear,log_dialog))
    w.pending_summary=QLabel();w.pending_summary.hide()
    w.progress=QProgressBar(change);w.progress.setGeometry(20,309,373,3);w.progress.setTextVisible(False);w.progress.setRange(0,1);w.progress.hide()
    actions=[('random_model','Random Info',w.random_info),('random_profile','Random Data',w.random_profile),('open_profile','Open Profile',w.open_profile),('save_profile','Save Profile',w.save_profile),('backup_profile','Backup Profile',lambda:w.enqueue('profile-backup')),('change','Change Info',lambda:w.enqueue('change')),('verify','Kiểm tra thông tin',lambda:w.enqueue('verify')),('report','Report',w.open_latest_report),('advanced','Advanced',lambda:w.details.hide() if w.details.isVisible() else w.open_extended()),('refresh_backups','Reload Backup',w.refresh_backups),('integrity','Verify Backup',w.integrity_selected),('rollback','Undo Restore',w.rollback_selected),('open_backup','Open Folder',w.open_backup_folder),('restore','Restore',w.restore_selected),('settings','Settings',w.show_settings),('import_catalog','Import Models',w.import_catalog),('log','Log',w.toggle_log),('cancel','Cancel',w.cancel_pending),('run','Run Queue',w.start_queue),('help','Hướng dẫn',w.show_help)]
    for key,text,handler in actions:hidden_control(key,text,handler)
    w.controls['report'].setEnabled(False)
    options.addAction('Extended',w.open_extended)
    options.addAction('Location',lambda:show_details(w.location_page))
    options.addAction('Chế độ nhà mạng SIM',w.configure_sim_mode)
    options.addAction('Cập nhật engine SIM/CPU',w.update_runtime)
    options.addAction('Thư mục APK / XAPK',w.choose_install_folder)
    options.addAction('Wi-Fi mặc định',lambda:w.configure_wifi())
    options.addAction('Add Packages',w.show_cleanup_packages)
    update=options.addAction('Update Tool');update.setEnabled(False);update.setToolTip('Chưa có dịch vụ cập nhật')
    options.addAction('Chỉnh View',w.configure_view)
    tools=options.addMenu('Tools')
    tools.addAction('Xem kế hoạch Change offline',w.show_change_plan)
    tools.addAction('Nhập backup Pchanger — App / Gmail / Full Data',w.import_pchanger_backup)
    tools.addAction('Random Build Pchanger trong preview',w.random_pchanger_build)
    tools.addAction('Cấu hình Random đầy đủ từ Pchanger gốc',w.configure_original_random)
    tools.addAction('Nhập country/nhà mạng Pchanger',w.import_region_catalog)
    w.cookie_export_action=tools.addAction('Xuất cookie Shopee/TikTok trước Change')
    w.cookie_export_action.setCheckable(True);w.cookie_export_action.toggled.connect(w.cookie_export_changed)
    tools.addAction('Thêm thiết lập sau boot Pchanger vào preview',w.use_pchanger_post_boot)
    installer_menu=tools.addMenu('Bộ cài ROM EXP1')
    from .installer import MODES, MODE_LABELS
    for mode in MODES:
        installer_menu.addAction(MODE_LABELS[mode],lambda checked=False,m=mode:w.run_installer(m))
    tools.addAction('Tác vụ',w.show_queue)
    for key in ['verify','report','open_profile','save_profile','import_catalog','backup_profile','refresh_backups','integrity','rollback','open_backup','restore','settings','run','cancel']:
        action=tools.addAction(w.controls[key].text(),w.controls[key].click);w.menu_controls.append((action,w.controls[key]))
    help_menu.addAction('Hướng dẫn',w.controls['help'].click)
    show_logs=logs_menu.addAction('Xem log hiện tại',w.show_log);show_logs.setShortcut('Ctrl+L')
    logs_menu.addAction('Mở thư mục log',w.open_logs_folder)
    logs_menu.addAction('Lưu log ra file…',w.export_log)
    logs_menu.addAction('Lịch sử tác vụ và cảnh báo…',w.show_queue)
    for text in ['Tele Admin','API']:
        action=help_menu.addAction(text);action.setEnabled(False);action.setToolTip('Không có dịch vụ tương ứng trong HChanger')
    tab_background.hide()
    from .gui_responsive import apply_shell
    apply_shell(w,canvas,header,left,device_scroll,change,info,title,menus,minimize,close,version)
