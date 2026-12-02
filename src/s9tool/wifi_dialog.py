"""Wi-Fi settings contain secrets; jobs carry only a selected device, never the profile."""
from PySide6.QtWidgets import QDialog,QFormLayout,QLineEdit,QComboBox,QCheckBox,QDialogButtonBox,QLabel
from .wifi_store import WifiStore
from .device_wifi import SECURITIES,validate


def configure(window,key=None):
    window.wifi_connect_requested=False;window.wifi_saved_key=key
    store=WifiStore(window.root)
    problem=''
    try:
        migration=store.migrate_legacy();profile=store.load(key)
        if migration['pending']:problem='Còn '+str(migration['pending'])+' cấu hình Wi-Fi cũ chưa chuyển đổi. Mở tool trên tài khoản Windows đã lưu để chuyển đổi.'
    except (ValueError,OSError) as exc:profile=None;problem=str(exc)
    profile=profile or {'ssid':'','password':'','security':'wpa2'}
    dialog=QDialog(window);dialog.setWindowTitle('Wi-Fi · '+(key or 'Mặc định'));dialog.setMinimumWidth(420)
    layout=QFormLayout(dialog);ssid=QLineEdit(profile['ssid']);password=QLineEdit(profile['password']);password.setEchoMode(QLineEdit.EchoMode.Password)
    security=QComboBox()
    for value,label in SECURITIES.items():security.addItem(label,value)
    security.setCurrentIndex(security.findData(profile['security']))
    hidden=QCheckBox('Mạng ẩn');hidden.setChecked(profile.get('hidden',False))
    automatic=QCheckBox('Tự kết nối khi nhận máy và sau tác vụ');automatic.setChecked(profile.get('automatic',False))
    default=QCheckBox('Lưu làm cấu hình mặc định cho các máy chưa cấu hình riêng');default.setChecked(key is None)
    layout.addRow('Tên mạng',ssid);layout.addRow('Bảo mật',security);layout.addRow('Mật khẩu',password)
    reveal=QCheckBox('Hiện mật khẩu');reveal.setObjectName('wifi_reveal')
    reveal.toggled.connect(lambda show:password.setEchoMode(QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password))
    layout.addRow(reveal)
    layout.addRow(hidden);layout.addRow(automatic);layout.addRow(default)
    note=QLabel('Wi-Fi được mã hóa portable. Khi đổi laptop, chép cả thư mục HChanger-Data/Wifi gồm portable.key. Ai có cả thư mục này có thể đọc cấu hình. Không thay đổi kết nối ADB USB.');note.setWordWrap(True);layout.addRow(note)
    error=QLabel(problem);error.setWordWrap(True);layout.addRow(error)
    def update():password.setEnabled(security.currentData() in ('wpa2','wpa3','wep'))
    security.currentIndexChanged.connect(update);update()
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);layout.addRow(buttons)
    connect_button=buttons.addButton('Lưu và kết nối',QDialogButtonBox.ButtonRole.ActionRole)
    def save(connect_after=False):
        try:
            values=validate({'ssid':ssid.text(),'password':password.text(),'security':security.currentData(),'hidden':hidden.isChecked(),'automatic':automatic.isChecked()})
            store.save(None if default.isChecked() else key,values)
            window.wifi_saved_key=None if default.isChecked() else key
            window.wifi_connect_requested=connect_after
            dialog.accept()
        except (ValueError,OSError) as exc:error.setText(str(exc))
    buttons.accepted.connect(save);buttons.rejected.connect(dialog.reject)
    connect_button.clicked.connect(lambda:save(True))
    return dialog.exec()==QDialog.DialogCode.Accepted
