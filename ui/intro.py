"""Full-screen start-up intro video.

The intro plays once at launch, on black, with no window frame or cursor. A
click or any key skips it. It never blocks the app from starting: a missing
file, an unplayable video or no Qt Multimedia simply skips straight to the
main window, and a safety timer ends it after MAX_SECONDS whatever happens.

The bundled video is ui/assets/intro.mp4. An intro.mp4 placed next to
ByteShift.exe (or in the repository root when running from source) replaces
it without a rebuild. Start with --no-intro to skip it entirely.
"""

import os
import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QVBoxLayout, QWidget

from src.paths import BASE_DIR

VIDEO_NAME = "intro.mp4"
MAX_SECONDS = 30
FADE_MS = 450


def intro_video_path():
    """The intro to play, or None if there is none."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(BASE_DIR, VIDEO_NAME),  # user override, next to the exe
        os.path.join(here, "assets", VIDEO_NAME),  # running from source
        os.path.join(getattr(sys, "_MEIPASS", here), "assets", VIDEO_NAME),  # bundled
    ]
    for path in candidates:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def multimedia_available():
    try:
        from PySide6 import QtMultimedia, QtMultimediaWidgets  # noqa: F401
    except ImportError:
        return False
    return True


class IntroScreen(QWidget):
    """Plays one video full screen, then emits `finished` exactly once."""

    finished = Signal()

    def __init__(self, video_path):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget

        self._done = False
        self.setWindowTitle("ByteShift")
        # Paint black ourselves: a plain top-level QWidget ignores a stylesheet
        # background, which would show white before the first video frame.
        black = QPalette()
        black.setColor(QPalette.Window, QColor("#000000"))
        self.setPalette(black)
        self.setAutoFillBackground(True)
        self.setCursor(Qt.BlankCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.video = QVideoWidget(self)
        self.video.setAspectRatioMode(Qt.KeepAspectRatio)
        self.video.setPalette(black)
        self.video.setAutoFillBackground(True)
        self.video.setCursor(Qt.BlankCursor)
        layout.addWidget(self.video)

        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.player.mediaStatusChanged.connect(self._status_changed)
        self.player.errorOccurred.connect(lambda *_: self._finish())
        self.player.setSource(QUrl.fromLocalFile(video_path))

        self._safety = QTimer(self, singleShot=True, interval=MAX_SECONDS * 1000)
        self._safety.timeout.connect(self._finish)

    def start(self):
        self.showFullScreen()
        self.activateWindow()
        self.player.play()
        self._safety.start()

    def _status_changed(self, status):
        from PySide6.QtMultimedia import QMediaPlayer

        if status in (QMediaPlayer.EndOfMedia, QMediaPlayer.InvalidMedia):
            self._finish()

    def _finish(self):
        if self._done:
            return
        self._done = True
        self._safety.stop()
        # Leave the player alone: at the end of the video the widget keeps
        # showing the last frame until the fade-out closes it. (pause() here
        # would jump back to frame 0, which Qt rewinds to on EndOfMedia.)
        self.finished.emit()

    def fade_out(self):
        """Fade away over the main window, then close and release the player."""
        self.raise_()
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(FADE_MS)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.setEasingCurve(QEasingCurve.InOutQuad)
        self._fade.finished.connect(self._close)
        self._fade.start()

    def _close(self):
        self.player.stop()
        self.close()
        self.deleteLater()

    def keyPressEvent(self, event):
        self._finish()

    def mousePressEvent(self, event):
        self._finish()
