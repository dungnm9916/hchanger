"""HChanger teal / slate branding for the compact responsive Qt interface."""

STYLE = '''
QWidget {font-family:"Segoe UI";font-size:13px;color:#f3f3f3;}
QWidget#canvas {background:#0b141b;border:1px solid #29404c;border-radius:10px;}
QWidget#changeContent,QTabWidget::pane {background:#111f29;border:0;border-radius:0 0 10px 10px;}
QTabWidget {background:#172a35;}
QTabWidget::pane {top:0;margin:0;}
QTabBar {background:#172a35;border-bottom:1px solid #0b141b;}
QTabBar::tab {background:#172a35;color:#9bb1bc;padding:8px 14px;border:0;font-size:14px;}
QTabBar::tab:selected {color:white;}
QTabBar::tab:hover {background:#203541;color:white;}
QFrame#header,QFrame#sidebar {background:transparent;border:0;}
QScrollArea,QScrollArea > QWidget > QWidget {background:#111f29;border:0;}
QScrollArea#deviceScroll,QWidget#deviceHolder {background:#172a35;border:0;border-radius:12px;}
QScrollArea#deviceScroll > QWidget > QWidget {background:#172a35;}
QFrame#deviceCard {background:#111f29;border:1px solid transparent;border-radius:10px;}
QFrame#deviceCard:hover {background:#1b3440;}
QFrame#deviceCard[selected="true"] {border-color:#2dd4bf;}
QPushButton {background:#203541;border:1px solid #38505c;border-radius:5px;padding:5px 10px;color:#f3f3f3;}
QPushButton:hover {background:#2a4552;border-color:#57717d;}
QPushButton:pressed {background:#172a35;}
QPushButton:disabled {background:#1b2c36;color:#81949e;border-color:#29404c;}
QPushButton#primary,QPushButton#apply_now {background:#0f766e;border-color:#0f766e;}
QPushButton#primary:hover,QPushButton#apply_now:hover {background:#0e8278;}
QPushButton#primary:disabled,QPushButton#apply_now:disabled {background:#1b2c36;border-color:#29404c;color:#81949e;}
QPushButton[role="deviceAction"] {background:#0f766e;border:0;border-radius:20px;padding:0;}
QPushButton[role="deviceAction"]:hover {background:#0e8278;}
QPushButton[role="deviceAction"]:pressed {background:#ccfbf1;color:black;}
QPushButton[role="deviceAction"]:disabled {background:#203541;}
QPushButton#refresh_devices,QPushButton[role="windowControl"] {background:transparent;border:0;}
QPushButton#refresh_devices:hover,QPushButton[role="windowControl"]:hover {background:#2a4552;}
QComboBox,QLineEdit {background:#172a35;border:1px solid #38505c;border-radius:5px;padding:4px 8px;color:#eeeeee;}
QLineEdit:focus,QComboBox:focus {border-color:#2dd4bf;}
QComboBox:disabled,QLineEdit:disabled {color:#81949e;}
QComboBox QLineEdit {background:transparent;border:0;padding:0;}
QComboBox::drop-down {border:0;width:20px;}
QComboBox QAbstractItemView {background:#172a35;color:#eeeeee;selection-background-color:#164e48;}
QLineEdit[readOnly="true"] {color:#dddddd;}
QFrame#information {background:#111f29;border:1px solid #38505c;border-radius:12px;}
QLabel#section,QLabel#infoTitle {color:#a8bec8;font-size:12px;}
QLabel#muted,QLabel#eyebrow {color:#a8bec8;font-size:11px;}
QLabel#deviceStatus {color:#99f6e4;font-size:11px;}
QCheckBox {spacing:6px;font-size:12px;}
QCheckBox::indicator {width:13px;height:13px;background:#57717d;border:1px solid grey;border-radius:3px;}
QCheckBox::indicator:checked {background:#0f766e;border-color:#0f766e;}
QCheckBox:disabled {color:#81949e;}
QCheckBox::indicator:disabled {background:#29404c;}
QTableWidget {background:#172a35;alternate-background-color:#38505c;border:0;gridline-color:#38505c;selection-background-color:#0f766e;selection-color:white;font-size:13px;}
QHeaderView::section {background:#203541;color:#d1e1e8;border:0;padding:8px 6px;}
QMenuBar {background:#172a35;}
QMenuBar::item {padding:5px 10px;}
QMenuBar::item:selected {background:#164e48;}
QMenu {background:#172a35;border:1px solid #38505c;padding:4px;}
QMenu::item {padding:7px 18px;}
QMenu::item:selected {background:#164e48;}
QMenu::item:disabled {color:#888888;}
QDialog,QMessageBox {background:#111f29;}
QPlainTextEdit,QListWidget {background:#172a35;color:#eeeeee;border:1px solid #38505c;border-radius:5px;}
QScrollBar:vertical {background:transparent;width:7px;}
QScrollBar:horizontal {background:transparent;height:7px;}
QScrollBar::handle {background:#2dd4bf;border-radius:3px;min-height:20px;min-width:20px;}
QScrollBar::handle:hover {background:#5eead4;}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QProgressBar {background:#29404c;border:0;max-height:3px;}
QProgressBar::chunk {background:#0f766e;}
QSplitter::handle {background:#0b141b;width:8px;}
QToolTip {background:#ccfbf1;color:#111111;border:0;padding:5px;}
QFrame#notice {background:#302a1b;border:1px solid #9a7b35;border-radius:6px;}
QPushButton#danger {background:#a33b42;border-color:#a33b42;}
QLabel#dialogTitle {font-size:19px;font-weight:600;}
QTextBrowser#dialogBody {background:#172a35;color:#eeeeee;font-size:13px;selection-background-color:#0f766e;selection-color:white;}
'''

# Focus, selection and brand use the same palette in every dialog and tab.
STYLE += """
QMainWindow {background:#0b141b;}
QTabBar::tab:selected {color:#99f6e4;border-bottom:2px solid #2dd4bf;}
QPushButton#primary:pressed,QPushButton#apply_now:pressed,QPushButton[role="deviceAction"]:pressed {background:#115e59;color:white;}
QPushButton:focus {border-color:#2dd4bf;}
QLineEdit,QPlainTextEdit {selection-background-color:#0f766e;selection-color:white;}
QListWidget {selection-background-color:#164e48;selection-color:white;}
QLabel#brandH {color:#5eead4;}
QPushButton#danger:hover {background:#b8444d;}
"""
