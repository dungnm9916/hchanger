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

STYLE = """
QWidget {font-family:"Segoe UI"; font-size:13px; color:#ededed;}
QMainWindow, QWidget#canvas {background:#171918;}
QDialog, QMessageBox {background:#1c1d22;}
QListWidget {background:#202126; color:#ededed; border:1px solid #3a3b42; border-radius:8px; selection-background-color:#443050;}
QWidget#canvas {border:1px solid #33343a; border-radius:12px;}
QFrame#header {background:transparent; border:0;}
QLabel#brand {color:#f3f3f3; font-size:17px; font-weight:600;}
QLabel#brandH {color:#ba5de3; font-size:22px; font-weight:700;}
QLabel#badge, QLabel#muted {color:#8b93a7; font-size:12px;}
QLabel#section {color:#a9b4c4; font-size:13px; font-weight:600;}
QLabel#empty {color:#747885; padding:18px 8px;}
QFrame#card {background:#1e1f24; border:1px solid #2b2c32; border-radius:12px;}
QFrame#sidebar {background:#202126; border:0; border-radius:14px;}
QPushButton {background:#232428; color:#ededed; border:1px solid #3a3b42; border-radius:9px; padding:8px 15px; font-weight:500;}
QPushButton:hover {background:#33343a;}
QPushButton:pressed {background:#292a31;}
QPushButton:disabled {background:#2c2d33; color:#777b86; border-color:#2c2d33;}
QPushButton#primary, QPushButton#navy, QPushButton[role="primary"] {background:#ba5de3; color:white; border:0; font-weight:600;}
QPushButton#primary:hover, QPushButton#navy:hover {background:#c778e8;}
QPushButton#primary:pressed {background:#a244cf;}
QPushButton#quiet {background:#232428; color:#b9bcc6;}
QPushButton#windowControl {background:transparent; border:0; color:#b9bcc6; padding:2px; min-width:30px; max-width:30px;}
QPushButton#windowControl:hover {background:#33343a;}
QPushButton#closeControl {background:transparent; border:0; padding:2px; min-width:30px; max-width:30px;}
QPushButton#closeControl:hover {background:#e81123;}
QLineEdit, QComboBox {background:#262731; color:#ededed; border:1px solid #3a3b42; border-radius:8px; padding:7px 10px; selection-background-color:#ba5de3;}
QPlainTextEdit {background:#202126; color:#ededed; border:1px solid #3a3b42; border-radius:8px; padding:8px; selection-background-color:#ba5de3;}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {border-color:#ba5de3;}
QComboBox::drop-down {border:0; width:22px;}
QComboBox QAbstractItemView {background:#232428; color:#ededed; selection-background-color:#ba5de3;}
QTabWidget::pane {background:#1c1d22; border:0;}
QTabBar::tab {background:transparent; color:#8b8e99; border:0; padding:9px 19px 11px; margin-right:4px; font-size:14px; font-weight:600;}
QTabBar::tab:hover {color:#c4c6cf;}
QTabBar::tab:selected {color:#f3f3f3; border-bottom:2px solid #ba5de3;}
QTableWidget {background:#1e1f24; alternate-background-color:#232428; border:0; gridline-color:#2b2c32; selection-background-color:#443050; selection-color:#ededed;}
QHeaderView::section {background:#262731; color:#a9b4c4; border:0; padding:8px;}
QProgressBar {background:#2c2d33; border:0; border-radius:3px; min-height:4px; max-height:4px;}
QProgressBar::chunk {background:#ba5de3; border-radius:3px;}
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
QCheckBox::indicator:checked {background:#ba5de3; border-color:#ba5de3;}
QFrame#deviceCard {background:#1e1f24; border:1px solid #2b2c32; border-radius:12px;}
QFrame#deviceCard[selected="true"] {border-color:#ba5de3; background:#24202b;}
QPushButton#cardAction {background:#2a2b31; border:0; border-radius:10px; padding:0;}
QPushButton#cardAction:hover {background:#ba5de3;}
QMenuBar {background:transparent; color:#b9bcc6;}
QMenuBar::item {padding:5px 12px;}
QMenuBar::item:selected {background:#33343a;}
QMenu {background:#232428; border:1px solid #33343a; padding:6px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#ba5de3; color:white;}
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
    painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor('#b6a6ef'))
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
QPushButton {background:#b85c8e;color:#ffffff;border:0;border-radius:5px;padding:3px 8px;}
QPushButton:hover {background:#ca729f;}
QPushButton:pressed {background:#9f4878;}
QPushButton:disabled {background:#303b48;color:#777;}
QPushButton[role="deviceAction"] {background:#b85c8e;border-radius:20px;padding:0;}
QPushButton[role="deviceAction"]:hover {background:#ca729f;}
QPushButton[role="deviceAction"]:pressed {background:#9f4878;}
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
QCheckBox::indicator:checked {background:#b85c8e;}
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
QScrollBar::handle:vertical {background:#c676a4;border-radius:3px;min-height:20px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {background:#d8e7ee;color:#000;border:0;padding:5px;}
QProgressBar {background:#333;border:0;max-height:3px;}
QProgressBar::chunk {background:#b85c8e;}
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
    mark=label('H');mark.setParent(header);mark.setStyleSheet('color:#b6a6ef;font-size:32px;font-weight:bold;');mark.setGeometry(14,6,33,36)
    name=label('Changer');name.setParent(header);name.setStyleSheet('font-size:18px;');name.setGeometry(44,11,100,30)
    menus=QMenuBar(header);menus.setNativeMenuBar(False);menus.setGeometry(244,10,145,29)
    options=menus.addMenu('Options');help_menu=menus.addMenu('Help')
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
    w.all_catalog=[]
    for file in sorted((w.root/'profiles').glob('*.json')):
        try:w.all_catalog.append(validate(json.loads(file.read_text(encoding='utf-8'))))
        except (OSError,ValueError):pass
    if (w.root/'user-catalog.json').exists():
        try:w.all_catalog.extend(import_catalog(w.root/'user-catalog.json'))
        except (OSError,ValueError):pass
    w.brand_combo=QComboBox(change);w.brand_combo.addItem('All')
    w.brand_combo.addItems(sorted({p.get('build',{}).get('brand') or p.get('extended',{}).get('hardware.brand','') for p in w.all_catalog}-{''}))
    w.catalog=QComboBox(change);w.catalog.setEditable(True);w.catalog.setInsertPolicy(QComboBox.InsertPolicy.NoInsert);w.catalog.setMaxVisibleItems(14)
    for p in w.all_catalog:w.catalog.addItem(p.get('build',{}).get('model') or p.get('extended',{}).get('hardware.model') or 'Current',p)
    completion=QCompleter(w.catalog.model(),w.catalog);completion.setFilterMode(Qt.MatchFlag.MatchContains);completion.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive);w.catalog.setCompleter(completion)
    w.regions=json.loads((w.root/'data/regions.json').read_text(encoding='utf-8'))['countries']
    country=w.country_combo=QComboBox(change);country.addItem('Current',None)
    for region in w.regions:country.addItem(region['name'],region)
    country.setToolTip('Hồ sơ vị trí GPS; không đổi IP, ngôn ngữ hoặc múi giờ')
    sim=w.sim_combo=QComboBox(change);sim.setEditable(True);sim.addItem('Current',None);sim.setToolTip('Tên nhà mạng / MCC-MNC qua hook ROM; không đổi SIM thật. Chưa nghiệm thu trên máy.')
    w.fill_sim_presets()
    clear=QComboBox(change);clear.addItem('None');clear.setEnabled(False);clear.setToolTip('Không xóa dữ liệu trong ChangeInfo')
    w.backup_option=QComboBox(change);w.backup_option.addItems(['Profile','Profile + Apps'])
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
    for text,x,width in [('Tắt Google',132,94),('Auto Install Apk',231,140)]:
        check=QCheckBox(text,change);check.setGeometry(x,256,width,24);check.setEnabled(False);check.setToolTip('Chưa hỗ trợ')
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
    w.editor=QPlainTextEdit();w.editor.setFont(QFont('Consolas',10));detail.addTab(w.editor,'Profile')
    w.profile_fields={};build=QWidget();form=QGridLayout(build)
    for i,(caption,group,key) in enumerate([('Brand','build','brand'),('Model','build','model'),('Manufacturer','build','manufacturer'),('Product','build','product'),('Device','build','device'),('Operator','identity','operator.name'),('MCC/MNC','identity','operator.numeric')]):
        field=QLineEdit();w.profile_fields[(group,key)]=field;field.editingFinished.connect(w.form_to_profile);form.addWidget(QLabel(caption),i,0);form.addWidget(field,i,1)
    w.fingerprint=QLineEdit();w.fingerprint.editingFinished.connect(w.form_to_profile);form.addWidget(QLabel('Fingerprint'),7,0);form.addWidget(w.fingerprint,7,1);detail.addTab(build,'Build')
    gps=QWidget();gl=QVBoxLayout(gps);w.gps_enabled=QCheckBox('GPS');gl.addWidget(w.gps_enabled);w.latitude=QLineEdit();w.longitude=QLineEdit();gl.addWidget(w.latitude);gl.addWidget(w.longitude);w.gps_enabled.clicked.connect(w.form_to_profile);w.latitude.editingFinished.connect(w.form_to_profile);w.longitude.editingFinished.connect(w.form_to_profile);detail.addTab(gps,'Location')
    w.observed_summary=QLabel('');w.observed_summary.setWordWrap(True);detail.addTab(w.observed_summary,'Result')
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
    w.adb_path=QLineEdit(str(w.root/'data/adb/adb.exe'));w.backup_root=QLineEdit(str(w.root/'Backups'))
    for caption,field in [('ADB',w.adb_path),('Lưu backup',w.backup_root)]:
        sl.addWidget(QLabel(caption));row=QHBoxLayout();row.addWidget(field);row.addWidget(control('path_'+caption,'Edit',lambda _,f=field,t=caption:w.choose_path(f,t),settings));sl.addLayout(row)
    w.packages=QPlainTextEdit();w.packages.setPlaceholderText('Packages');sl.addWidget(w.packages)
    row=QHBoxLayout();row.addWidget(control('choose_apps','Select Apps',w.choose_apps,settings));row.addWidget(control('backup_apps','Backup Apps',lambda:w.enqueue('apps-backup'),settings));sl.addLayout(row)
    row=QHBoxLayout();w.partitions=QLineEdit('boot system vendor data');w.partitions.hide();w.partition_choices={}
    for name in ['boot','system','vendor','data','recovery','efs']:
        check=QCheckBox(name.upper() if name=='efs' else name.title());check.setChecked(name in ('boot','system','vendor','data'));w.partition_choices[name]=check;row.addWidget(check)
        check.toggled.connect(lambda *_:w.partitions.setText(' '.join(n for n,c in w.partition_choices.items() if c.isChecked())))
    sl.addLayout(row);row=QHBoxLayout();row.addWidget(control('discover_partitions','TWRP',lambda:w.enqueue('partitions'),settings));row.addWidget(control('backup_partitions','Backup System',lambda:w.enqueue('partitions-backup'),settings));sl.addLayout(row);w.partition_summary=QLabel('');sl.addWidget(w.partition_summary);sl.addStretch()
    log_dialog=QDialog(w);log_dialog.setWindowTitle('Log');log_dialog.resize(720,420);w.log_panel=log_dialog;ll=QVBoxLayout(log_dialog);w.log=QPlainTextEdit();w.log.setReadOnly(True);ll.addWidget(w.log);ll.addWidget(control('clear_log','Clear',w.log.clear,log_dialog))
    w.pending_summary=QLabel();w.pending_summary.hide()
    w.progress=QProgressBar(change);w.progress.setGeometry(20,309,373,3);w.progress.setTextVisible(False);w.progress.setRange(0,1);w.progress.hide()
    actions=[('random_model','Random Info',w.random_model),('random_profile','Random Data',w.random_profile),('open_profile','Open Profile',w.open_profile),('save_profile','Save Profile',w.save_profile),('backup_profile','Backup Profile',lambda:w.enqueue('profile-backup')),('change','Change Info',lambda:w.enqueue('change')),('verify','Kiểm tra thông tin',lambda:w.enqueue('verify')),('report','Report',w.open_latest_report),('advanced','Advanced',lambda:w.details.setVisible(not w.details.isVisible())),('refresh_backups','Reload Backup',w.refresh_backups),('integrity','Verify Backup',w.integrity_selected),('rollback','Undo Restore',w.rollback_selected),('open_backup','Open Folder',w.open_backup_folder),('restore','Restore',w.restore_selected),('settings','Settings',w.show_settings),('import_catalog','Import Models',w.import_catalog),('log','Log',w.toggle_log),('cancel','Cancel',w.cancel_pending),('run','Run Queue',w.start_queue),('help','Hướng dẫn',w.show_help)]
    for key,text,handler in actions:hidden_control(key,text,handler)
    w.controls['report'].setEnabled(False)
    for text,key in [('Location','advanced'),('Add Packages','settings')]:options.addAction(text,w.controls[key].click)
    update=options.addAction('Update Tool');update.setEnabled(False);update.setToolTip('Chưa có dịch vụ cập nhật')
    options.addAction('Chỉnh View',w.controls['log'].click)
    tools=options.addMenu('Tools')
    tools.addAction('Tác vụ',w.show_queue)
    for key in ['verify','report','open_profile','save_profile','import_catalog','backup_profile','refresh_backups','integrity','rollback','open_backup','restore','settings','run','cancel']:
        action=tools.addAction(w.controls[key].text(),w.controls[key].click);w.menu_controls.append((action,w.controls[key]))
    help_menu.addAction('Hướng dẫn',w.controls['help'].click)
    for text in ['Tele Admin','API']:
        action=help_menu.addAction(text);action.setEnabled(False);action.setToolTip('Không có dịch vụ tương ứng trong HChanger')
    class Anchors(QObject):
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Type.Resize:arrange(event.size().width(),event.size().height())
            return False
    def arrange(width,height):
        header.resize(width,47);minimize.move(width-90,10);close.move(width-46,10)
        left.setGeometry(10,47,320,height-57);device_scroll.setGeometry(0,34,320,height-91)
        tab_background.setGeometry(340,47,width-350,40)
        w.tabs.setGeometry(340,47,width-350,height-57)
    w.ui_anchors=Anchors(canvas);canvas.installEventFilter(w.ui_anchors);arrange(1069,651)
