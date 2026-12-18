"""
A recording, opened at a moment, inside the app. The Stats tab's moments use it so that jumping to "the second before
this death" works on any PC, with no video player installed (integration/vod_player.py needs VLC or mpv to seek and
otherwise only opens the file at the start). Qt plays the recording itself, with the ffmpeg that comes with PySide6.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget


def _hms(ms: int) -> str:
    s = max(0, int(ms // 1000))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class VideoPlayer(QDialog):
    def __init__(self, path: Path, offset_s: float, title: str = "", parent: Optional[QWidget] = None):
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        super().__init__(parent)
        self.setWindowTitle(title or Path(path).name)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1100, 680)
        self._start_ms = int(max(0.0, offset_s) * 1000)
        self._seeked = False
        self._dragging = False

        layout = QVBoxLayout(self)
        self.video = QVideoWidget()
        layout.addWidget(self.video, 1)
        self.caption = QLabel(title)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet("color: #aaa;")
        layout.addWidget(self.caption)

        row = QHBoxLayout()
        self.back = QPushButton("◀ 10 s")
        self.play = QPushButton("Pause")
        self.ahead = QPushButton("10 s ▶")
        self.again = QPushButton("Back to the moment")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.clock = QLabel("0:00")
        for w in (self.back, self.play, self.ahead, self.again):
            row.addWidget(w)
        row.addWidget(self.slider, 1)
        row.addWidget(self.clock)
        layout.addLayout(row)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.durationChanged.connect(lambda d: self.slider.setRange(0, int(d)))
        self.player.positionChanged.connect(self._moved)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(lambda _e, text: self.caption.setText(f"Couldn't play the recording: {text}"))
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.slider.sliderReleased.connect(self._dropped)
        self.back.clicked.connect(lambda: self._jump(-10_000))
        self.ahead.clicked.connect(lambda: self._jump(10_000))
        self.again.clicked.connect(lambda: self.player.setPosition(self._start_ms))
        self.play.clicked.connect(self._toggle)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.play()

    def _status(self, status) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        # Seeking before the file is loaded is ignored, so it waits for the first frame to be ready.
        if not self._seeked and status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            self._seeked = True
            self.player.setPosition(self._start_ms)

    def _moved(self, ms: int) -> None:
        if not self._dragging:
            self.slider.setValue(int(ms))
        self.clock.setText(f"{_hms(ms)} / {_hms(self.player.duration())}")

    def _dropped(self) -> None:
        self._dragging = False
        self.player.setPosition(self.slider.value())

    def _jump(self, ms: int) -> None:
        self.player.setPosition(max(0, self.player.position() + ms))

    def _toggle(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            self.play.setText("Play")
        else:
            self.player.play()
            self.play.setText("Pause")

    def closeEvent(self, event) -> None:
        self.player.stop()
        super().closeEvent(event)


def open_recording(parent: QWidget, recordings_dir: Path, file_name: str, offset_s: float, title: str = "") -> str:
    """Plays the recording in the app at offset_s. Falls back to the PC's own player (integration/vod_player.py) when
    the app can't play video. Returns a line for the page to show, "" when it opened in the app."""
    path = Path(recordings_dir) / Path(str(file_name)).name
    if not path.exists():
        return f"The recording {path.name} isn't in {recordings_dir} any more."
    try:
        dialog = VideoPlayer(path, offset_s, title, parent)
    except Exception:                                           # noqa: BLE001 - no multimedia in this build or PC
        from integration.vod_player import open_vod_at
        res = open_vod_at(Path(recordings_dir), path.name, offset_s)
        if not res.get("opened"):
            return f"Couldn't open the recording: {res.get('error')}"
        return "" if res.get("seeked") else f"Opened {path.name}; skip to {res['offset_hms']}."
    dialog.show()
    return ""
