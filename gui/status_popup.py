"""
A small box in the top left corner of every screen that says whether the session is recording.

It is an ordinary window kept on top that never takes the keyboard or mouse away from the game. Some PCs run Siege in
real fullscreen, where Windows may not draw other windows over it: that is why it goes on every screen, and why a
problem also makes a sound.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.session_status import BAD, GOOD, WARN

_COLOR = {GOOD: "#55e07a", WARN: "#e0a830", BAD: "#ff5c5c"}
_WIDTH, _MARGIN = 420, 24


class _Box(QWidget):
    def __init__(self, on_click) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("statusBox")
        self._on_click = on_click
        self._head, self._body = QLabel(), QLabel()
        self._body.setWordWrap(True)
        self._body.setTextFormat(Qt.TextFormat.PlainText)
        self._body.setStyleSheet("color: #e8e8e8; font-size: 13px;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(self._head)
        layout.addWidget(self._body)
        self.setFixedWidth(_WIDTH)

    def fill(self, level: str, headline: str, lines: list[str]) -> None:
        color = _COLOR[level]
        self.setStyleSheet(f"#statusBox {{ background: #16181c; border-left: 6px solid {color}; }}")
        self._head.setStyleSheet(f"color: {color}; font-size: 18px; font-weight: bold;")
        self._head.setText(headline)
        self._body.setText("\n".join(lines))
        self._body.setVisible(bool(lines))
        height = self.layout().totalHeightForWidth(_WIDTH)
        self.setFixedHeight(height if height > 0 else self.sizeHint().height())

    def mousePressEvent(self, _event) -> None:
        self._on_click()


class StatusPopup(QObject):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._boxes: list[_Box] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    @property
    def visible(self) -> bool:
        return any(b.isVisible() for b in self._boxes)

    def show(self, level: str, headline: str, lines: list[str], seconds: float = 10, sound: bool = False) -> None:
        screens = QGuiApplication.screens()
        while len(self._boxes) < len(screens):
            self._boxes.append(_Box(self.hide))
        for box in self._boxes[len(screens):]:
            box.hide()
        for box, screen in zip(self._boxes, screens):
            box.fill(level, headline, lines)
            corner = screen.geometry().topLeft()
            box.move(corner.x() + _MARGIN, corner.y() + _MARGIN)
            box.show()
            box.raise_()
        self._timer.start(int(seconds * 1000))
        if sound:
            try:
                import winsound
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except Exception:                                           # noqa: BLE001 - no sound device
                pass

    def hide(self) -> None:
        self._timer.stop()
        for box in self._boxes:
            box.hide()