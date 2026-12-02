"""Supported View arguments, passed directly to scrcpy without a command shell."""
import re,shlex
from .app_preferences import load_preferences,_save_preferences

DEFAULT=['--max-size=1280']
FLAGS={'--always-on-top','--window-borderless','--fullscreen','--no-control','--stay-awake','--turn-screen-off'}
NUMBERS={'--max-size':(0,8192),'--max-fps':(1,240),'--window-width':(0,8192),'--window-height':(0,8192),
    '--window-x':(-32768,32767),'--window-y':(-32768,32767)}


def validate(arguments):
    if not isinstance(arguments,list) or len(arguments)>32 or any(not isinstance(v,str) or len(v)>128 for v in arguments):
        raise ValueError('Cấu hình View tối đa 32 tham số hợp lệ')
    result=[];seen=set();index=0
    while index<len(arguments):
        text=arguments[index];index+=1
        name,separator,value=text.partition('=')
        if name in seen:raise ValueError('Tham số View bị lặp: '+name)
        seen.add(name)
        if name in FLAGS and not separator:result.append(name);continue
        if name not in NUMBERS and name not in ('--video-bit-rate','--display-orientation'):
            raise ValueError('Tham số View chưa hỗ trợ: '+name+'; không đổi serial, ADB hoặc transport trong cấu hình View.')
        if not separator:
            if index>=len(arguments):raise ValueError('Thiếu giá trị cho '+name)
            value=arguments[index];index+=1
        if name in NUMBERS:
            low,high=NUMBERS[name]
            if not re.fullmatch('-?[0-9]+',value) or not low<=int(value)<=high:raise ValueError(name+' cần giá trị từ '+str(low)+' đến '+str(high))
        elif name=='--video-bit-rate':
            if not re.fullmatch('[1-9][0-9]{0,7}[KkMm]?',value):raise ValueError('Bitrate View cần dạng 8000000, 8000K hoặc 8M')
            multiplier=1000000 if value[-1:] in 'Mm' else 1000 if value[-1:] in 'Kk' else 1
            number=int(value[:-1] if multiplier!=1 else value)*multiplier
            if not 100000<=number<=100000000:raise ValueError('Bitrate View cần từ 100K đến 100M')
        elif value not in ('0','90','180','270','flip0','flip90','flip180','flip270'):
            raise ValueError('Góc View cần 0/90/180/270 hoặc flip0/flip90/flip180/flip270')
        result.append(name+'='+value)
    return result


def parse(text):
    if not isinstance(text,str) or len(text)>4096:raise ValueError('Cấu hình View quá dài')
    try:args=shlex.split(text)
    except ValueError:raise ValueError('Dấu nháy trong cấu hình View chưa khớp') from None
    return validate(args)


def load(root):return validate(load_preferences(root).get('mirror_arguments',DEFAULT))


def save(root,args):_save_preferences(root,{'mirror_arguments':validate(args)})


def configure(window):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPlainTextEdit,QDialogButtonBox
    dialog=QDialog(window);dialog.setWindowTitle('Chỉnh View · scrcpy');dialog.resize(620,400)
    layout=QVBoxLayout(dialog)
    hint=QLabel('Sửa tham số View rồi Lưu. Áp dụng ở lần mở View tiếp theo; cửa sổ đang chạy không tự đóng.\n'
        'Ví dụ: --max-size=1280 --max-fps=30 --window-width=360 --always-on-top\n'
        'Hỗ trợ kích thước, vị trí, bitrate, góc xoay, toàn màn hình và các cờ hiển thị.');hint.setWordWrap(True);layout.addWidget(hint)
    editor=QPlainTextEdit('\n'.join(load(window.root)));editor.setObjectName('view_arguments');layout.addWidget(editor)
    error=QLabel();error.setWordWrap(True);layout.addWidget(error)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);layout.addWidget(buttons)
    def accepted():
        try:
            save(window.root,parse(editor.toPlainText()));window.mirrors.settings_root=window.root;dialog.accept()
        except (ValueError,OSError) as exc:error.setText(str(exc))
    buttons.accepted.connect(accepted);buttons.rejected.connect(dialog.reject)
    return dialog.exec()==QDialog.DialogCode.Accepted
