"""A panel that lies over the window."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

import style


class Sheet(QFrame):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setObjectName("sheet")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 14, 16, 16)
        self.box.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(style.label(title, "head"), 1)
        close = style.IconButton("close", "Close")
        close.clicked.connect(self.hide)
        top.addWidget(close)
        self.box.addLayout(top)
        self.hide()
