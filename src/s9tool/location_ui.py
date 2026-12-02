"""Location actions update only the preview; Random freezes coordinates later."""
import json
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QCheckBox,QComboBox,QLineEdit,QPushButton
from .location import provinces,parse_maps
from .profile import validate


def add_location(w,tabs):
    page=QWidget();layout=QVBoxLayout(page);w.location_page=page
    w.gps_enabled=QCheckBox('Bật GPS trong hồ sơ');layout.addWidget(w.gps_enabled)
    row=QHBoxLayout();w.maps_link=QLineEdit();w.maps_link.setPlaceholderText('Dán liên kết Maps đầy đủ có tọa độ')
    w.parse_maps_button=QPushButton('Lấy tọa độ');row.addWidget(w.maps_link,1);row.addWidget(w.parse_maps_button);layout.addLayout(row)
    layout.addWidget(QLabel('Tỉnh/thành theo danh mục Pchanger'))
    w.province_combo=QComboBox();w.province_combo.addItem('Tọa độ tùy chỉnh',None);w.province_combo.addItem('All · Ngẫu nhiên tỉnh/thành','All')
    for value in provinces():w.province_combo.addItem(value['name'],value['name'])
    layout.addWidget(w.province_combo)
    w.latitude=QLineEdit();w.longitude=QLineEdit()
    layout.addWidget(QLabel('Vĩ độ'));layout.addWidget(w.latitude);layout.addWidget(QLabel('Kinh độ'));layout.addWidget(w.longitude)
    status=QLabel('Chỉ cập nhật bản xem trước. Bấm Random Info trước khi Change.');status.setWordWrap(True);layout.addWidget(status);layout.addStretch()
    def apply(latitude,longitude,province=None):
        try:
            data=validate(json.loads(w.editor.toPlainText()));ext=data.setdefault('extended',{})
            ext.update({'gps.enabled':'true','gps.latitude':latitude,'gps.longitude':longitude})
            if province:ext['gps.province']=province
            else:ext.pop('gps.province',None)
            if data.get('legacy',{}).get('generator'):data['legacy']['location_mode']='profile'
            validate(data);w.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
            status.setText('Đã cập nhật Location vào bản xem trước; bấm Random Info để cố định.')
        except (ValueError,TypeError) as exc:status.setText(str(exc))
    def parse():
        try:latitude,longitude=parse_maps(w.maps_link.text());apply(latitude,longitude)
        except ValueError as exc:status.setText(str(exc))
    def province_changed(index):
        name=w.province_combo.itemData(index)
        if name:
            row=next((r for r in provinces() if r['name']==name),provinces()[0])
            apply(row['latitude'],row['longitude'],name)
        else:
            data=json.loads(w.editor.toPlainText());data.get('extended',{}).pop('gps.province',None)
            w.editor.setPlainText(json.dumps(data,ensure_ascii=False,indent=2))
    w.parse_maps_button.clicked.connect(parse);w.province_combo.currentIndexChanged.connect(province_changed)
    w.gps_enabled.clicked.connect(w.form_to_profile);w.latitude.editingFinished.connect(w.form_to_profile);w.longitude.editingFinished.connect(w.form_to_profile)
    tabs.addTab(page,'Location')
