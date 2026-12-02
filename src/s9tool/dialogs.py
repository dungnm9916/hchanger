"""Consistent, keyboard-accessible dialogs with no technical payload viewer."""
from PySide6.QtCore import Qt,QRect
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
                              QTextBrowser,QMessageBox,QFrame)


class MessageDialog(QDialog):
    def __init__(self,parent,title,message,*,confirm=False,danger=False,primary=None):
        super().__init__(parent)
        self.setWindowTitle(title);self.setMinimumWidth(420)
        available=self.screen().availableGeometry()
        width=min(560,available.width()-40)
        wrapped=self.fontMetrics().boundingRect(QRect(0,0,width-72,2000),Qt.TextFlag.TextWordWrap,message).height()
        self.resize(width,min(available.height()-60,max(260,wrapped+190)))
        self.setMaximumWidth(760);self.setModal(True)
        layout=QVBoxLayout(self);layout.setContentsMargins(28,24,28,24);layout.setSpacing(16)
        eyebrow=QLabel('XÁC NHẬN THAO TÁC' if confirm else 'HCHANGER');eyebrow.setObjectName('eyebrow');layout.addWidget(eyebrow)
        heading=QLabel(title);heading.setObjectName('dialogTitle');heading.setWordWrap(True)
        heading.setTextFormat(Qt.TextFormat.PlainText);layout.addWidget(heading)
        self.message=QTextBrowser();self.message.setPlainText(message)
        self.message.setOpenLinks(False);self.message.setFrameShape(QFrame.Shape.NoFrame)
        self.message.document().setDocumentMargin(0)
        # QLabel only wraps at spaces; backup paths also need intra-word wrapping.
        self.message.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.message.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.message.setObjectName('dialogBody');layout.addWidget(self.message,1)
        actions=QHBoxLayout();self.actions=actions;actions.addStretch()
        if confirm:
            cancel=QPushButton('Quay lại');cancel.clicked.connect(self.reject);actions.addWidget(cancel)
        self.primary=QPushButton(primary or ('Tiếp tục' if confirm else 'Đã hiểu'))
        self.primary.setObjectName('danger' if danger else 'primary');self.primary.clicked.connect(self.accept)
        self.primary.setDefault(not danger);self.primary.setAutoDefault(not danger)
        if confirm and danger:cancel.setDefault(True)
        actions.addWidget(self.primary);layout.addLayout(actions)
        if confirm:cancel.setFocus()
        else:self.primary.setFocus()


class MessageDialogs:
    StandardButton=QMessageBox.StandardButton
    @staticmethod
    def question(parent,title,message):
        danger=any(token in message for token in ('XÓA DỮ LIỆU','Cài sạch','THAY THẾ DỮ LIỆU','GHI ĐÈ PHÂN VÙNG'))
        primary='Khôi phục' if title=='Xác nhận khôi phục' else 'Sao lưu' if title=='Xác nhận sao lưu' else 'Tiếp tục'
        dialog=MessageDialog(parent,title,message,confirm=True,danger=danger,primary=primary)
        return QMessageBox.StandardButton.Yes if dialog.exec()==QDialog.DialogCode.Accepted else QMessageBox.StandardButton.No
    @staticmethod
    def information(parent,title,message):
        return MessageDialog(parent,title,message).exec()
    @staticmethod
    def error(parent,problem):
        dialog=MessageDialog(parent,problem.title,problem.body+'\n\n'+problem.next_step,primary='Đóng')
        if problem.report:
            report=QPushButton('Xem kết quả');report.clicked.connect(parent.open_latest_report)
            dialog.actions.insertWidget(1,report)
        if problem.snapshot:
            restore=QPushButton('Khôi phục bản an toàn…');restore.clicked.connect(lambda:dialog.done(2))
            restore.setObjectName('dialog_restore')
            restore.setAutoDefault(False);dialog.actions.insertWidget(1,restore)
        result=dialog.exec()
        if result==2:parent.recover_interrupted()
        return result
