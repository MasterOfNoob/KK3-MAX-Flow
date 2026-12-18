from __future__ import annotations

import colorsys
import ctypes
import json
import logging
import math
import os
import sys
from functools import partial, lru_cache
from pathlib import Path
from typing import Callable, Optional

from audio_utils import SoundRateLimiter

from PySide6.QtCore import Qt, QSize, QRect, QRectF, QPoint, QPointF, QTimer, QThread, Signal, QObject, QElapsedTimer, QByteArray, Property, QEvent, QUrl
from PySide6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap, QImage, QAction, QKeySequence, QShortcut, QBrush, QConicalGradient, QFont, QFontDatabase, QLinearGradient, QRadialGradient
from PySide6.QtSvg import QSvgRenderer

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QSoundEffect
except Exception:
    QAudioOutput = None
    QMediaPlayer = None
    QSoundEffect = None
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QToolButton, QAbstractButton,
    QComboBox, QLineEdit, QSlider, QDoubleSpinBox, QVBoxLayout, QHBoxLayout,
    QGridLayout, QStackedWidget, QScrollArea, QDialog,
    QColorDialog, QFileDialog, QMessageBox, QSystemTrayIcon, QMenu, QSizePolicy, QProgressBar,
)

from gulikit_core import (
    ControllerFirmwareInfo, GulikitController, RAPID_FIRE_MAP, SHOULDER_MODE_MAP,
    PADDLE_MAP, PADDLE_REGISTER, RING_EFFECTS, MOTOR_MODES, MOTOR_LEVELS,
    STICK_SENSITIVITY, DIRECTION_MODES, LAYOUT_MODES,
)

APP_NAME = "KK3 MAX Flow"
APP_VERSION = "1.0.0"

def resource_dir() -> Path:

    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(__file__).resolve().parent

def asset_file(name: str) -> Path:
    return resource_dir() / "assets" / name

def load_application_fonts(app: QApplication):
    font_dir = resource_dir() / "fonts"
    for filename in ("Inter-Regular.otf", "Inter-Medium.otf", "Inter-SemiBold.otf", "Inter-Bold.otf"):
        font_path = font_dir / filename
        if font_path.is_file():
            QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Inter", 10))

@lru_cache(maxsize=256)
def make_lucide_icon(name: str, color: str, size: int = 18) -> QIcon:
    icon_path = asset_file(Path("icons") / f"{name}.svg")
    try:
        svg = icon_path.read_text(encoding="utf-8").replace("currentColor", color)
        renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        return QIcon(pixmap)
    except Exception:
        return QIcon()

def app_data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home() / ".config"))
    path = base / "KK3MaxControlStudioV2"
    path.mkdir(parents=True, exist_ok=True)
    return path

def hex_rgb(value: str) -> tuple[int, int, int]:
    raw = value.strip().lstrip("#")
    if len(raw) != 6:
        raise ValueError("Colour must be a six-digit RGB value")
    return tuple(int(raw[index:index + 2], 16) for index in (0, 2, 4))


def display_refresh_rate(widget=None) -> float:
    screen = None
    if widget is not None:
        try:
            screen = widget.screen()
        except Exception:
            screen = None
    if screen is None:
        app = QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
    if screen is not None:
        try:
            candidate = float(screen.refreshRate())
            if 30.0 <= candidate <= 240.0:
                return candidate
        except Exception:
            pass
    return 60.0


def frame_interval_for(refresh_rate: float, frame_index: int) -> int:
    rate = max(30.0, min(240.0, float(refresh_rate)))
    start = int(round(frame_index * 1000.0 / rate))
    end = int(round((frame_index + 1) * 1000.0 / rate))
    return max(1, end - start)

class AnimationClock(QObject):
    _shared = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = set()
        self._refresh_rate = 60.0
        self._frame_index = 0
        self._owner_widget = None
        self._window = None
        self._fallback_timer = QTimer(self)
        self._fallback_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._fallback_timer.setInterval(frame_interval_for(self._refresh_rate, self._frame_index))
        self._fallback_timer.timeout.connect(self._fallback_tick)

    @classmethod
    def shared(cls):
        app = QApplication.instance()
        if app is None:
            return None
        if cls._shared is None or cls._shared.parent() is not app:
            cls._shared = cls(app)
        return cls._shared

    def _detach_window(self):
        if self._window is not None:
            try:
                self._window.removeEventFilter(self)
            except Exception:
                pass
        self._window = None

    def _try_attach_window(self) -> bool:
        owner = self._owner_widget
        if owner is None:
            return False
        try:
            top_level = owner.window()
            handle = top_level.windowHandle()
        except Exception:
            handle = None
        if handle is None:
            return False
        if handle is not self._window:
            self._detach_window()
            self._window = handle
            self._window.installEventFilter(self)
        self._fallback_timer.stop()
        return True

    def register(self, animation, refresh_rate: float, owner=None):
        self._active.add(animation)
        self._refresh_rate = max(30.0, min(240.0, float(refresh_rate)))
        if owner is not None:
            self._owner_widget = owner
        if self._try_attach_window():
            self._window.requestUpdate()
        elif not self._fallback_timer.isActive():
            self._frame_index = 0
            self._fallback_timer.setInterval(frame_interval_for(self._refresh_rate, self._frame_index))
            self._fallback_timer.start()

    def unregister(self, animation):
        self._active.discard(animation)
        if not self._active:
            self._fallback_timer.stop()
            self._detach_window()
            self._owner_widget = None
            self._frame_index = 0

    def _tick(self):
        for animation in tuple(self._active):
            if animation._running:
                animation._step()
            else:
                self._active.discard(animation)
        self._frame_index += 1

    def _fallback_tick(self):
        if self._try_attach_window():
            if self._active and self._window is not None:
                self._window.requestUpdate()
            return
        self._tick()
        if not self._active:
            self._fallback_timer.stop()
            self._frame_index = 0
            return
        self._fallback_timer.setInterval(frame_interval_for(self._refresh_rate, self._frame_index))

    def eventFilter(self, watched, event):
        if watched is self._window and event.type() == QEvent.Type.UpdateRequest:
            self._tick()
            if self._active and self._window is not None:
                self._window.requestUpdate()
            return False
        return super().eventFilter(watched, event)


class FrameLoopAnimation(QObject):
    def __init__(self, duration_ms: int, setter: Callable[[float], None], parent=None):
        super().__init__(parent)
        self._duration_ms = max(1, int(duration_ms))
        self._setter = setter
        self._clock = QElapsedTimer()
        self._refresh_rate = display_refresh_rate(parent)
        self._base_phase = 0.0
        self._phase = 0.0
        self._running = False

    def isRunning(self) -> bool:
        return self._running

    def start(self):
        if self._running:
            return
        self._base_phase = self._phase
        self._clock.start()
        self._running = True
        self._setter(self._phase)
        clock = AnimationClock.shared()
        if clock is not None:
            clock.register(self, self._refresh_rate, self.parent())

    def _step(self):
        if not self._running:
            return
        elapsed = self._clock.elapsed()
        self._phase = (self._base_phase + elapsed / self._duration_ms) % 1.0
        self._setter(self._phase)

    def stop(self):
        if not self._running:
            return
        self._running = False
        clock = AnimationClock.shared()
        if clock is not None:
            clock.unregister(self)


class FrameProgressAnimation(QObject):
    finished = Signal()

    def __init__(self, duration_ms: int, setter: Callable[[float], None], parent=None,
                 easing: str = "in_out_cubic"):
        super().__init__(parent)
        self._duration_ms = max(1, int(duration_ms))
        self._setter = setter
        self._easing = easing
        self._clock = QElapsedTimer()
        self._refresh_rate = display_refresh_rate(parent)
        self._running = False

    def _ease(self, value: float) -> float:
        value = max(0.0, min(1.0, float(value)))
        if self._easing == "out_cubic":
            return 1.0 - (1.0 - value) ** 3
        if self._easing == "out_quint":
            return 1.0 - (1.0 - value) ** 5
        if self._easing == "in_out_sine":
            import math
            return -(math.cos(math.pi * value) - 1.0) / 2.0
        if value < 0.5:
            return 4.0 * value ** 3
        return 1.0 - ((-2.0 * value + 2.0) ** 3) / 2.0

    def start(self):
        if self._running:
            self.stop()
        self._clock.start()
        self._running = True
        self._setter(self._ease(0.0))
        clock = AnimationClock.shared()
        if clock is not None:
            clock.register(self, self._refresh_rate, self.parent())

    def _step(self):
        if not self._running:
            return
        raw = min(1.0, self._clock.elapsed() / self._duration_ms)
        self._setter(self._ease(raw))
        if raw >= 1.0:
            self.stop()
            self.finished.emit()

    def stop(self):
        if not self._running:
            return
        self._running = False
        clock = AnimationClock.shared()
        if clock is not None:
            clock.unregister(self)


class FunctionThread(QThread):

    def __init__(self, job_id: int, operation: Callable[[], object], parent=None):
        super().__init__(parent)
        self.job_id = int(job_id)
        self.operation = operation
        self.ok = False
        self.result = None

    def run(self):
        try:
            self.result = self.operation()
            self.ok = True
        except Exception as exc:
            self.result = f"{type(exc).__name__}: {exc}"
            self.ok = False

class StartupSplash(QWidget):
    finished = Signal()

    def __init__(self, geometry: QRect, parent=None, audio_enabled: bool = True):
        super().__init__(parent, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self._audio_enabled = bool(audio_enabled)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self._elapsed = 0
        self._flow_sound_played = False
        self._ready = False
        self._finishing = False
        self._clock = QElapsedTimer()
        self._clock.start()
        self._logo = QPixmap(str(asset_file("app_icon.png")))
        self._logo_display = QPixmap()
        self._background = QPixmap()
        self._title_font = QFont("Inter", 29, QFont.Weight.DemiBold)
        self._title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        self._flow_font = QFont("Inter", 11, QFont.Weight.DemiBold)
        self._flow_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 4.0)
        self._tagline_font = QFont("Inter", 8, QFont.Weight.Medium)
        self._tagline_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.25)
        self._version_font = QFont("Inter", 7, QFont.Weight.Medium)
        self._version_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        self._audio_players = {}
        self._load_splash_audio()
        self.setGeometry(geometry)
        self._build_cached_surfaces()
        self._frame_driver = FrameLoopAnimation(1000, lambda _phase: self._advance(), self)
        self._frame_driver.start()

    def _build_cached_surfaces(self):
        ratio = max(1.0, float(self.devicePixelRatioF()))
        pixel_width = max(1, int(round(self.width() * ratio)))
        pixel_height = max(1, int(round(self.height() * ratio)))
        background = QPixmap(pixel_width, pixel_height)
        background.setDevicePixelRatio(ratio)
        painter = QPainter(background)
        area = QRect(0, 0, self.width(), self.height())
        bg = QLinearGradient(0, 0, 0, self.height())
        bg.setColorAt(0.0, QColor("#06070A"))
        bg.setColorAt(0.55, QColor("#090B0F"))
        bg.setColorAt(1.0, QColor("#050608"))
        painter.fillRect(area, bg)
        center = QPointF(self.width() / 2.0, self.height() / 2.0 - 24.0)
        glow = QRadialGradient(center, max(self.width(), self.height()) * 0.56)
        glow.setColorAt(0.0, QColor(0, 194, 255, 22))
        glow.setColorAt(0.35, QColor(46, 255, 97, 8))
        glow.setColorAt(0.68, QColor(255, 255, 255, 3))
        glow.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(area, glow)
        painter.setPen(Qt.PenStyle.NoPen)
        step = 28
        max_r = min(self.width(), self.height()) * 0.48
        for x in range(step // 2, self.width(), step):
            for y in range(step // 2, self.height(), step):
                dx = x - center.x()
                dy = y - center.y()
                dist = math.hypot(dx, dy)
                if dist < max_r:
                    alpha = int(11 * (1.0 - dist / max_r))
                    if alpha > 0:
                        painter.setBrush(QColor(255, 255, 255, alpha))
                        painter.drawEllipse(QPointF(x, y), 1.0, 1.0)
        painter.end()
        self._background = background
        if not self._logo.isNull():
            size = max(1, int(round(68 * ratio)))
            self._logo_display = self._logo.scaled(
                size, size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._logo_display.setDevicePixelRatio(ratio)

    def resizeEvent(self, event):
        self._build_cached_surfaces()
        super().resizeEvent(event)

    def _load_splash_audio(self):
        if QMediaPlayer is None or QAudioOutput is None:
            return
        sound_dir = asset_file("sounds")
        for name, filename, volume in (
            ("open", "splash_open.mp3", 0.34),
            ("flow", "splash_flow.mp3", 0.28),
        ):
            path = sound_dir / filename
            if not path.is_file():
                continue
            output = QAudioOutput(self)
            output.setVolume(volume)
            player = QMediaPlayer(self)
            player.setAudioOutput(output)
            player.setSource(QUrl.fromLocalFile(str(path)))
            self._audio_players[name] = (player, output)

    def play_audio(self, name: str):
        if not self._audio_enabled:
            return
        item = self._audio_players.get(name)
        if item is None:
            return
        player, _output = item
        player.stop()
        player.setPosition(0)
        player.play()

    def mark_ready(self):
        self._ready = True
        self._finish_when_ready()

    def _finish_when_ready(self):
        if self._ready and self._elapsed >= 3060 and not self._finishing:
            self._finishing = True
            self._frame_driver.stop()
            self.finished.emit()

    def _advance(self):
        self._elapsed = self._clock.elapsed()
        if self._elapsed >= 1180 and not self._flow_sound_played:
            self._flow_sound_played = True
            self.play_audio("flow")
        self.update()
        self._finish_when_ready()

    def mousePressEvent(self, event):
        if self._ready and not self._finishing:
            self._finishing = True
            self._frame_driver.stop()
            self.finished.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return) and self._ready and not self._finishing:
            self._finishing = True
            self._frame_driver.stop()
            self.finished.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._background.isNull():
            painter.drawPixmap(0, 0, self._background)
        center_x = self.width() / 2.0
        center_y = self.height() / 2.0

        def ease(value: float) -> float:
            value = max(0.0, min(1.0, value))
            return value * value * (3.0 - 2.0 * value)

        ring_alpha = ease((self._elapsed - 40) / 700.0)
        ring_center = QPointF(center_x, center_y - 122.0)
        if ring_alpha > 0.0:
            painter.save()
            painter.setOpacity(ring_alpha)
            halo_r = 74.0 + 6.0 * math.sin(self._elapsed * 0.004)
            halo = QRadialGradient(ring_center, halo_r)
            halo.setColorAt(0.0, QColor(0, 194, 255, 34))
            halo.setColorAt(0.55, QColor(46, 255, 97, 12))
            halo.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(QRectF(ring_center.x() - halo_r, ring_center.y() - halo_r, halo_r * 2, halo_r * 2), halo)
            ring_rect = QRectF(ring_center.x() - 56.0, ring_center.y() - 56.0, 112.0, 112.0)
            painter.setPen(QPen(QColor(255, 255, 255, 20), 1.5))
            painter.drawEllipse(ring_rect)
            angle = (self._elapsed * 0.14) % 360.0
            conical = QConicalGradient(ring_center, -angle)
            conical.setColorAt(0.0, QColor(0, 194, 255, 230))
            conical.setColorAt(0.28, QColor(46, 255, 97, 180))
            conical.setColorAt(0.55, QColor(139, 92, 246, 120))
            conical.setColorAt(0.82, QColor(0, 194, 255, 0))
            conical.setColorAt(1.0, QColor(0, 194, 255, 230))
            painter.setPen(QPen(QBrush(conical), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring_rect, int((90 - angle) * 16), -int(250 * 16))
            painter.restore()

        logo_alpha = ease((self._elapsed - 70) / 760.0)
        if not self._logo_display.isNull() and logo_alpha > 0.0:
            painter.save()
            painter.setOpacity(logo_alpha)
            logo_scale = 0.90 + 0.10 * logo_alpha
            painter.translate(ring_center.x(), ring_center.y())
            painter.scale(logo_scale, logo_scale)
            painter.drawPixmap(
                int(-self._logo_display.width() / self._logo_display.devicePixelRatioF() / 2),
                int(-self._logo_display.height() / self._logo_display.devicePixelRatioF() / 2),
                self._logo_display,
            )
            painter.restore()

        title_alpha = ease((self._elapsed - 390) / 690.0)
        painter.save()
        painter.setOpacity(title_alpha)
        painter.setPen(QColor("#F4F5F6"))
        painter.setFont(self._title_font)
        title_y = int(center_y - 46 + (1.0 - title_alpha) * 7.0)
        painter.drawText(QRect(0, title_y, self.width(), 48), Qt.AlignmentFlag.AlignCenter, "KK3 MAX")
        painter.restore()

        flow_alpha = ease((self._elapsed - 1040) / 700.0)
        painter.save()
        painter.setOpacity(flow_alpha)
        painter.setPen(QColor("#00C2FF"))
        painter.setFont(self._flow_font)
        flow_y = int(center_y + 10 + (1.0 - flow_alpha) * 6.0)
        painter.drawText(QRect(0, flow_y, self.width(), 28), Qt.AlignmentFlag.AlignCenter, "FLOW")
        painter.restore()

        line_alpha = ease((self._elapsed - 1290) / 600.0)
        line_width = int(208 * line_alpha)
        if line_width > 4:
            line_grad = QLinearGradient(center_x - line_width / 2, 0, center_x + line_width / 2, 0)
            line_grad.setColorAt(0.0, QColor(0, 194, 255, 0))
            line_grad.setColorAt(0.5, QColor(255, 255, 255, int(125 * line_alpha)))
            line_grad.setColorAt(1.0, QColor(46, 255, 97, 0))
            painter.setPen(QPen(QBrush(line_grad), 1.5))
            painter.drawLine(int(center_x - line_width / 2), int(center_y + 52),
                             int(center_x + line_width / 2), int(center_y + 52))

        tagline_alpha = ease((self._elapsed - 1550) / 590.0)
        painter.save()
        painter.setOpacity(tagline_alpha)
        painter.setPen(QColor("#9299A3"))
        painter.setFont(self._tagline_font)
        painter.drawText(QRect(0, int(center_y + 72), self.width(), 22),
                         Qt.AlignmentFlag.AlignCenter, "PRECISION CONTROL STUDIO")
        painter.restore()

        bar_alpha = ease((self._elapsed - 900) / 500.0)
        if bar_alpha > 0.0:
            painter.save()
            painter.setOpacity(bar_alpha)
            bar_w = 210
            bar_x = int(center_x - bar_w / 2)
            bar_y = int(center_y + 114)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 20))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 3), 1.5, 1.5)
            fill_p = ease(self._elapsed / 2950.0)
            fill_w = max(4.0, bar_w * fill_p)
            bar_grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
            bar_grad.setColorAt(0.0, QColor("#00C2FF"))
            bar_grad.setColorAt(1.0, QColor("#2EFF61"))
            painter.setBrush(bar_grad)
            painter.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, 3), 1.5, 1.5)
            phase_text = (
                "INITIALIZING XINPUT ENGINE" if self._elapsed < 1200
                else "DISCOVERING CONTROLLER" if self._elapsed < 2200
                else "WORKSPACE READY"
            )
            painter.setPen(QColor("#6E7580"))
            painter.setFont(self._version_font)
            painter.drawText(QRect(0, bar_y + 12, self.width(), 18), Qt.AlignmentFlag.AlignCenter, phase_text)
            painter.restore()

        version_alpha = ease((self._elapsed - 2040) / 520.0)
        painter.save()
        painter.setOpacity(version_alpha)
        painter.setPen(QColor("#575D66"))
        painter.setFont(self._version_font)
        painter.drawText(QRect(0, self.height() - 42, self.width(), 18),
                         Qt.AlignmentFlag.AlignCenter, f"V{APP_VERSION}")
        painter.restore()
        painter.end()

class AnimatedButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._hover_progress = 0.0
        self._hover_animation = None
        self._outline_phase = 0.0
        self._outline_animation = None
        self._normal_background = None
        self._hover_background = None
        self._normal_border = QColor("#777777")
        self._hover_border = QColor("#777777")
        self._button_text_color = QColor("#FFFFFF")
        self._outline_colors = (QColor("#111111"), QColor("#FFFFFF"))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def setOutlineColor(self, background: str):
        base = QColor(background)
        if base.isValid() and base.lightness() > 154:
            self._outline_colors = (QColor("#FFFFFF"), QColor("#111111"))
        else:
            self._outline_colors = (QColor("#111111"), QColor("#FFFFFF"))
        self.update()

    def setButtonTheme(self, background: str, hover_background: str, border: str,
                       hover_border: str, text_color: str = "#FFFFFF"):
        self._normal_background = QColor(background)
        self._hover_background = QColor(hover_background)
        self._normal_border = QColor(border)
        self._hover_border = QColor(hover_border)
        self._button_text_color = QColor(text_color)
        if self.objectName() == "primary":
            self._ensure_outline_animation()
        self.update()

    def _ensure_outline_animation(self):
        if self.objectName() != "primary":
            return
        if self._outline_animation is None:
            self._outline_animation = FrameLoopAnimation(6400, self.setOutlinePhase, self)
        if self.isVisible() and not self._outline_animation.isRunning():
            self._outline_animation.start()

    def setOutlineAnimationActive(self, active: bool):
        if self.objectName() != "primary":
            return
        if active:
            self._ensure_outline_animation()
        elif self._outline_animation is not None and self._outline_animation.isRunning():
            self._outline_animation.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.setOutlineAnimationActive(True)

    def hideEvent(self, event):
        self.setOutlineAnimationActive(False)
        super().hideEvent(event)

    def _animate_hover(self, target: float, duration: int = 190):
        if self._hover_animation is not None:
            self._hover_animation.stop()
            self._hover_animation.deleteLater()
        start = self._hover_progress
        end = max(0.0, min(1.0, float(target)))
        animation = FrameProgressAnimation(
            duration, lambda progress: self.setHoverProgress(start + (end - start) * progress),
            self, "in_out_cubic",
        )
        def finish():
            if self._hover_animation is animation:
                self._hover_animation = None
            animation.deleteLater()
        animation.finished.connect(finish)
        self._hover_animation = animation
        animation.start()

    def getHoverProgress(self) -> float:
        return self._hover_progress

    def setHoverProgress(self, value: float):
        self._hover_progress = max(0.0, min(1.0, float(value)))
        self.update()

    hoverProgress = Property(float, getHoverProgress, setHoverProgress)

    def getOutlinePhase(self) -> float:
        return self._outline_phase

    def setOutlinePhase(self, value: float):
        self._outline_phase = float(value) % 1.0
        self.update()

    outlinePhase = Property(float, getOutlinePhase, setOutlinePhase)

    @staticmethod
    def _mix_color(first: QColor, second: QColor, amount: float) -> QColor:
        return QColor(
            round(first.red() + (second.red() - first.red()) * amount),
            round(first.green() + (second.green() - first.green()) * amount),
            round(first.blue() + (second.blue() - first.blue()) * amount),
            round(first.alpha() + (second.alpha() - first.alpha()) * amount),
        )

    def paintEvent(self, event):
        if self._normal_background is None:
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -2, -2)
        fill = self._mix_color(self._normal_background, self._hover_background, self._hover_progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 9, 9)

        if self.objectName() == "primary":
            gradient = QConicalGradient(QPointF(self.width() / 2.0, self.height() / 2.0),
                                        self._outline_phase * 360.0)
            dark_edge, light_edge = self._outline_colors
            gradient.setColorAt(0.00, dark_edge)
            gradient.setColorAt(0.18, self._mix_color(dark_edge, light_edge, 0.42))
            gradient.setColorAt(0.36, light_edge)
            gradient.setColorAt(0.52, self._mix_color(light_edge, dark_edge, 0.52))
            gradient.setColorAt(0.70, dark_edge)
            gradient.setColorAt(0.86, self._mix_color(dark_edge, light_edge, 0.38))
            gradient.setColorAt(1.00, dark_edge)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QBrush(gradient), 0.8))
            painter.drawRoundedRect(rect, 9, 9)
        else:
            border = self._mix_color(self._normal_border, self._hover_border, self._hover_progress)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(border, 1.0))
            painter.drawRoundedRect(rect, 9, 9)

        if self.objectName() == "primary":
            red, green, blue = (fill.redF(), fill.greenF(), fill.blueF())
            def linear_channel(channel):
                return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            luminance = (0.2126 * linear_channel(red) +
                         0.7152 * linear_channel(green) +
                         0.0722 * linear_channel(blue))
            text_color = QColor("#111111" if luminance > 0.179 else "#FFFFFF")
        else:
            text_color = QColor(self._button_text_color)
        if not self.isEnabled():
            text_color.setAlpha(125)
        painter.setPen(text_color)
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        if self.isDown():
            text_rect = self.rect().adjusted(10, 1, -10, 1)
        else:
            text_rect = self.rect().adjusted(10, 0, -10, 0)
        icon = self.icon()
        if not icon.isNull():
            mode = QIcon.Mode.Normal if self.isEnabled() else QIcon.Mode.Disabled
            icon_pixmap = icon.pixmap(self.iconSize(), mode)
            text_width = painter.fontMetrics().horizontalAdvance(self.text())
            content_width = icon_pixmap.width() + (8 if text_width else 0) + text_width
            start_x = max(8, (self.width() - content_width) // 2)
            icon_y = (self.height() - icon_pixmap.height()) // 2
            painter.drawPixmap(start_x, icon_y, icon_pixmap)
            if text_width:
                text_rect = QRect(start_x + icon_pixmap.width() + 8, 0,
                                  max(0, self.width() - start_x - icon_pixmap.width() - 16),
                                  self.height())
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft |
                                 Qt.TextFlag.TextSingleLine, self.text())
        else:
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextSingleLine, self.text())
        painter.end()

    def enterEvent(self, event):
        self._animate_hover(1.0, 210)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_hover(0.0, 190)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._animate_hover(0.62, 75)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._animate_hover(1.0 if self.underMouse() else 0.0, 150)

class ColorButton(QPushButton):
    colorChanged = Signal(str)
    hoverColor = Signal(str)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(118)
        self.setMinimumHeight(36)
        self.clicked.connect(lambda _checked=False: self._choose())
        self._refresh()

    def color(self) -> str:
        return self._color.name().upper()

    def setColor(self, value: str):
        color = QColor(value)
        if color.isValid():
            self._color = color
            self._refresh()

    def _refresh(self):
        swatch = QPixmap(18, 18)
        swatch.fill(Qt.transparent)
        painter = QPainter(swatch)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(0, 0, 0, 35), 1))
        painter.setBrush(self._color)
        painter.drawRoundedRect(1, 1, 16, 16, 4, 4)
        painter.end()
        self.setIcon(QIcon(swatch))
        self.setIconSize(QSize(18, 18))
        self.setText(self._color.name().upper())

    def enterEvent(self, event):
        self.hoverColor.emit(self.color())
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hoverColor.emit("")
        super().leaveEvent(event)

    def _choose(self):
        chosen = QColorDialog.getColor(self._color, self, "Choose colour")
        if chosen.isValid():
            self._color = chosen
            self._refresh()
            self.colorChanged.emit(self.color())

class SelectionPreview(QFrame):
    def __init__(self, filename: str, caption: str, width: int = 86,
                 height: int = 92, parent=None):
        super().__init__(parent)
        self._caption = caption
        self._filename = filename
        self._selection_progress = 0.0
        self._selection_animation = None
        self._base_background = QColor("#F8F8F8")
        self._selected_background = QColor("#EEEEEE")
        self._base_border = QColor("#DDDDDD")
        self._selected_border = QColor("#555555")
        self.setObjectName("selectionPreview")
        self.setProperty("selected", False)
        self.setFixedSize(width, height)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(2)
        self.image = QLabel()
        self.image.setObjectName("selectionImage")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setFixedSize(width - 12, height - 34)
        self.caption = QLabel(caption)
        self.caption.setObjectName("selectionCaption")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setWordWrap(False)
        self.caption.setProperty("selected", False)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.caption)
        self.set_image(filename)

    def set_image(self, filename: str):
        self._filename = filename
        pixmap = QPixmap(str(asset_file(filename)))
        if not pixmap.isNull():
            scaled = pixmap.scaled(self.image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            canvas = QPixmap(self.image.size())
            canvas.fill(Qt.GlobalColor.transparent)
            painter = QPainter(canvas)
            painter.drawPixmap((canvas.width() - scaled.width()) // 2,
                               (canvas.height() - scaled.height()) // 2, scaled)
            painter.end()
            self.image.setPixmap(canvas)
        self.setToolTip(self._caption)

    def getSelectionProgress(self) -> float:
        return self._selection_progress

    def setSelectionProgress(self, value: float):
        self._selection_progress = max(0.0, min(1.0, float(value)))
        self.update()

    selectionProgress = Property(float, getSelectionProgress, setSelectionProgress)

    def set_theme_colors(self, base_background: str, selected_background: str,
                         base_border: str, selected_border: str):
        self._base_background = QColor(base_background)
        self._selected_background = QColor(selected_background)
        self._base_border = QColor(base_border)
        self._selected_border = QColor(selected_border)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        progress = self._selection_progress
        background = AnimatedButton._mix_color(self._base_background, self._selected_background, progress)
        border = AnimatedButton._mix_color(self._base_border, self._selected_border, progress)
        painter.setPen(QPen(border, 1.0 + 0.45 * progress))
        painter.setBrush(background)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 10, 10)
        painter.end()

    def set_selected(self, selected: bool, marker: str = ""):
        selected = bool(selected)
        self.setProperty("selected", selected)
        self.caption.setProperty("selected", selected)
        label = f"● {self._caption}" if selected else self._caption
        if selected and marker:
            label += f" · {marker}"
        self.caption.setText(label)
        self.setToolTip(f"Current selection: {self._caption}" if selected else self._caption)
        if self._selection_animation is not None:
            self._selection_animation.stop()
            self._selection_animation.deleteLater()
        start = self._selection_progress
        end = 1.0 if selected else 0.0
        animation = FrameProgressAnimation(
            230, lambda progress: self.setSelectionProgress(start + (end - start) * progress),
            self, "out_cubic",
        )
        def finish():
            if self._selection_animation is animation:
                self._selection_animation = None
            animation.deleteLater()
        animation.finished.connect(finish)
        self._selection_animation = animation
        animation.start()
        self.caption.style().unpolish(self.caption)
        self.caption.style().polish(self.caption)
        self.caption.update()

class TintPreviewLabel(QLabel):
    def __init__(self, filename: str, parent=None):
        super().__init__(parent)
        self._source_image = QImage(str(asset_file(filename)))
        if not self._source_image.isNull():
            self._source_image = self._source_image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self._tint = QColor("#A7A7A7")
        self._strength = 0.0
        self._tint_animation = None
        self.setFixedSize(72, 72)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setObjectName("ringPreviewImage")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWidth(0)
        self.setMidLineWidth(0)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet("QLabel#ringPreviewImage { background: transparent; border: 0; border-radius: 0; padding: 0; margin: 0; }")
        self._update_tinted_pixmap()

    def getTint(self) -> QColor:
        return QColor(self._tint)

    def setAnimatedTint(self, value: QColor):
        color = QColor(value)
        if color.isValid():
            self._tint = color
            self._update_tinted_pixmap()

    tint = Property(QColor, getTint, setAnimatedTint)

    def getStrength(self) -> float:
        return self._strength

    def setAnimatedStrength(self, value: float):
        self._strength = max(0.0, min(0.85, float(value)))
        self._update_tinted_pixmap()

    tintStrength = Property(float, getStrength, setAnimatedStrength)

    def _update_tinted_pixmap(self):
        if self._source_image.isNull():
            self.clear()
            return
        image = self._source_image.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        if self._strength > 0.001:
            painter = QPainter(image)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
            tint = QColor(self._tint)
            tint.setAlphaF(self._strength)
            painter.fillRect(image.rect(), tint)
            painter.end()
        self.setPixmap(QPixmap.fromImage(image))

    def set_preview_tint(self, color: str, strength: float = 0.52):
        target = QColor(color)
        if not target.isValid():
            return
        if self._tint_animation is not None:
            self._tint_animation.stop()
            self._tint_animation.deleteLater()
        start_color = QColor(self._tint)
        start_strength = self._strength
        end_strength = max(0.0, min(0.85, float(strength)))
        def update_tint(progress: float):
            self.setAnimatedTint(AnimatedButton._mix_color(start_color, target, progress))
            self.setAnimatedStrength(start_strength + (end_strength - start_strength) * progress)
        animation = FrameProgressAnimation(250, update_tint, self, "out_cubic")
        def finish():
            if self._tint_animation is animation:
                self._tint_animation = None
            animation.deleteLater()
        animation.finished.connect(finish)
        self._tint_animation = animation
        animation.start()

class PageTransitionOverlay(QWidget):
    def __init__(self, parent=None, target_widget=None):
        super().__init__(parent)
        self._target_widget = target_widget
        if self._target_widget is not None:
            self._target_widget.installEventFilter(self)
            self.setGeometry(self._target_widget.geometry())
        self._frame = QPixmap()
        self._out_soft = QPixmap()
        self._out_deep = QPixmap()
        self._incoming = QPixmap()
        self._in_soft = QPixmap()
        self._in_deep = QPixmap()
        self._direction = 1
        self._bg = QColor("#111111")
        self._progress = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def getProgress(self) -> float:
        return self._progress

    def setProgress(self, value: float):
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    progress = Property(float, getProgress, setProgress)

    @staticmethod
    def _blur_pixmap(pixmap: QPixmap, factor: float) -> QPixmap:
        if pixmap.isNull():
            return QPixmap()
        size = pixmap.size()
        w = max(2, int(round(size.width() * factor)))
        h = max(2, int(round(size.height() * factor)))
        small = pixmap.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return small.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)

    def setFrame(self, frame: QPixmap, incoming: Optional[QPixmap] = None, direction: int = 1,
                 bg: Optional[QColor] = None):
        self._frame = QPixmap(frame)
        self._out_soft = self._blur_pixmap(self._frame, 0.22)
        self._out_deep = self._blur_pixmap(self._frame, 0.09)
        self._incoming = QPixmap(incoming) if incoming is not None else QPixmap()
        self._in_soft = self._blur_pixmap(self._incoming, 0.22)
        self._in_deep = self._blur_pixmap(self._incoming, 0.09)
        self._direction = 1 if direction >= 0 else -1
        self._bg = QColor(bg) if bg is not None else QColor("#111111")
        self._progress = 0.0
        if self._target_widget is not None:
            self.setGeometry(self._target_widget.geometry())
        self.show()
        self.raise_()
        self.update()

    def clearFrames(self):
        self.hide()
        self._frame = QPixmap()
        self._out_soft = QPixmap()
        self._out_deep = QPixmap()
        self._incoming = QPixmap()
        self._in_soft = QPixmap()
        self._in_deep = QPixmap()
        self._direction = 1
        self._bg = QColor("#111111")
        self._progress = 1.0
        self.update()

    def eventFilter(self, watched, event):
        if watched is self._target_widget and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.setGeometry(self._target_widget.geometry())
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        if self._frame.isNull():
            return
        p = self._progress
        painter = QPainter(self)
        painter.fillRect(self.rect(), self._bg)

        out_p = min(1.0, p * 1.45)
        out_alpha = max(0.0, 1.0 - out_p)
        if out_alpha > 0.005:
            out_dy = -int(round(self._direction * 6.0 * out_p))
            if out_p < 0.45:
                t = out_p / 0.45
                painter.setOpacity(out_alpha * (1.0 - t))
                painter.drawPixmap(0, out_dy, self._frame)
                painter.setOpacity(out_alpha * t)
                painter.drawPixmap(0, out_dy, self._out_soft)
            else:
                t = (out_p - 0.45) / 0.55
                painter.setOpacity(out_alpha * (1.0 - t))
                painter.drawPixmap(0, out_dy, self._out_soft)
                painter.setOpacity(out_alpha * t)
                painter.drawPixmap(0, out_dy, self._out_deep)

        if not self._incoming.isNull():
            in_p = min(1.0, max(0.0, (p - 0.14) / 0.86))
            if in_p > 0.005:
                in_dy = int(round(self._direction * 8.0 * (1.0 - in_p)))
                if in_p < 0.55:
                    t = in_p / 0.55
                    painter.setOpacity(in_p * (1.0 - t))
                    painter.drawPixmap(0, in_dy, self._in_deep)
                    painter.setOpacity(in_p * t)
                    painter.drawPixmap(0, in_dy, self._in_soft)
                else:
                    t = (in_p - 0.55) / 0.45
                    painter.setOpacity(in_p * (1.0 - t))
                    painter.drawPixmap(0, in_dy, self._in_soft)
                    painter.setOpacity(in_p * t)
                    painter.drawPixmap(0, in_dy, self._incoming)

        painter.end()


class ThemeTransitionOverlay(QWidget):
    firstPainted = Signal()

    def __init__(self, snapshot: QPixmap, parent=None):
        super().__init__(parent)
        self._snapshot = QPixmap(snapshot)
        self._progress = 0.0
        self._first_paint_done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(parent.rect() if parent is not None else QRect())

    def getProgress(self) -> float:
        return self._progress

    def setProgress(self, value: float):
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    progress = Property(float, getProgress, setProgress)

    def clearSnapshot(self):
        self.hide()
        self._snapshot = QPixmap()
        self.update()

    def paintEvent(self, event):
        if self._snapshot.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setOpacity(1.0 - self._progress)
        painter.drawPixmap(0, -int(round(self._progress * 5.0)), self._snapshot)
        painter.end()
        if not self._first_paint_done:
            self._first_paint_done = True
            self.firstPainted.emit()

class StickRingPreview(QLabel):
    def __init__(self, filename: str, parent=None):
        super().__init__(parent)
        self._pixmap = QPixmap(str(asset_file(filename)))
        self._display_pixmap = self._pixmap.scaled(102, 102, Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation)
        self._progress = 1.0
        self._progress_animation = None
        self._ring_color = QColor("#A7A7A7")
        self.setFixedSize(116, 116)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setObjectName("illustration")

    def getProgress(self) -> float:
        return self._progress

    def setAnimatedProgress(self, value: float):
        self._progress = max(0.0, min(1.5, float(value)))
        self.update()

    progress = Property(float, getProgress, setAnimatedProgress)

    def getRingColor(self) -> QColor:
        return QColor(self._ring_color)

    def setAnimatedRingColor(self, value: QColor):
        color = QColor(value)
        if color.isValid():
            self._ring_color = color
            self.update()

    ringColor = Property(QColor, getRingColor, setAnimatedRingColor)

    def setRingColor(self, value: str):
        target = QColor(value)
        if not target.isValid():
            return
        if self._ring_color == target:
            return
        if getattr(self, "_color_animation", None) is not None:
            self._color_animation.stop()
            self._color_animation.deleteLater()
        start = QColor(self._ring_color)
        animation = FrameProgressAnimation(
            320, lambda progress: self.setAnimatedRingColor(AnimatedButton._mix_color(start, target, progress)),
            self, "out_cubic",
        )
        def finish():
            if self._color_animation is animation:
                self._color_animation = None
            animation.deleteLater()
        animation.finished.connect(finish)
        self._color_animation = animation
        animation.start()

    def setProgress(self, value: float):
        target = max(0.0, min(1.5, float(value)))
        if self._progress_animation is not None:
            self._progress_animation.stop()
            self._progress_animation.deleteLater()
        start = self._progress
        animation = FrameProgressAnimation(
            560, lambda progress: self.setAnimatedProgress(start + (target - start) * progress),
            self, "out_cubic",
        )
        def finish():
            if self._progress_animation is animation:
                self._progress_animation = None
            animation.deleteLater()
        animation.finished.connect(finish)
        self._progress_animation = animation
        animation.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if not self._display_pixmap.isNull():
            image_x = (self.width() - self._display_pixmap.width()) // 2
            image_y = (self.height() - self._display_pixmap.height()) // 2
            painter.drawPixmap(image_x, image_y, self._display_pixmap)
        pen = QPen(self._ring_color, 3.0 + min(1.5, self._progress) * 2.0,
                   Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        diameter = min(self.width(), self.height()) - 13
        rect = QRect((self.width() - diameter) // 2, (self.height() - diameter) // 2, diameter, diameter)
        fill_ratio = min(1.0, self._progress / 1.5)
        painter.drawArc(rect, 90 * 16, -int(360 * fill_ratio * 16))
        painter.end()

class TitleBar(QFrame):
    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self._drag_offset = None
        self.setObjectName("topbar")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFixedHeight(58)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(19, 0, 0, 0)
        layout.setSpacing(7)

        self.brand_logo = QLabel()
        self.brand_logo.setObjectName("brandLogo")
        self.brand_logo.setFixedSize(110, 34)
        self.brand_logo.setAlignment(Qt.AlignCenter)
        self.brand_logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.brand_logo)

        separator = QFrame()
        separator.setObjectName("topbarSeparator")
        separator.setFixedSize(1, 26)
        layout.addWidget(separator)

        product = QVBoxLayout()
        product.setSpacing(1)
        product_name = QLabel("KK3 MAX")
        product_name.setObjectName("productName")
        product_sub = QLabel(f"FLOW  ·  V{APP_VERSION}")
        product_sub.setObjectName("brandSub")
        for label in (product_name, product_sub):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        product.addWidget(product_name)
        product.addWidget(product_sub)
        layout.addLayout(product)
        layout.addStretch(1)

        self.connection = QLabel("●  SEARCHING")
        self.connection.setObjectName("connectionPill")
        self.connection.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.connection)
        self.slot_combo = QComboBox()
        self.slot_combo.setObjectName("slotCombo")
        self.slot_combo.setFixedWidth(88)
        self.slot_combo.setToolTip("Select the XInput controller slot")
        self.slot_combo.addItems([f"Slot {i}" for i in range(4)])
        self.slot_combo.currentTextChanged.connect(main_window.select_slot)
        layout.addWidget(self.slot_combo)

        self.sound_button = QPushButton()
        self.sound_button.setObjectName("topAction")
        self.sound_button.setToolTip("Interface sounds")
        self.sound_button.setFixedSize(58, 58)
        self.sound_button.setContentsMargins(0, 0, 0, 0)
        self.sound_button.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.sound_button.setAutoDefault(False)
        self.sound_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sound_button.setIconSize(QSize(18, 18))
        self.sound_button.clicked.connect(main_window.toggle_sound)
        layout.addWidget(self.sound_button)

        self.theme_button = QPushButton()
        self.theme_button.setObjectName("topAction")
        self.theme_button.setToolTip("Switch appearance  ·  Ctrl+T")
        self.theme_button.setFixedSize(58, 58)
        self.theme_button.setContentsMargins(0, 0, 0, 0)
        self.theme_button.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.theme_button.setAutoDefault(False)
        self.theme_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.theme_button.setIconSize(QSize(18, 18))
        self.theme_button.clicked.connect(lambda _checked=False: main_window.toggle_theme())
        layout.addWidget(self.theme_button)
        self.theme_preset = QComboBox()
        self.theme_preset.setObjectName("themePreset")
        self.theme_preset.addItems(["Onyx", "Alloy", "Ivory", "Dune"])
        self.theme_preset.setFixedWidth(122)
        self.theme_preset.currentTextChanged.connect(main_window.set_theme_preset)
        layout.addWidget(self.theme_preset)

        self.window_buttons = {}
        for icon_name, tip, callback, object_name in (
            ("minimize", "Minimise", main_window.animate_minimize, "windowMin"),
            ("maximize", "Maximise / restore", main_window.toggle_maximise, "windowMax"),
            ("x", "Close to tray", main_window.animate_close, "windowClose"),
        ):
            button = QPushButton()
            button.setObjectName(object_name)
            button.setToolTip(tip)
            button.setFixedSize(58, 58)
            button.setContentsMargins(0, 0, 0, 0)
            button.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setIconSize(QSize(16, 16))
            button.clicked.connect(lambda _checked=False, action=callback: action())
            layout.addWidget(button)
            self.window_buttons[icon_name] = button
        self.set_brand_theme(main_window.dark)

    def set_icons(self, dark: bool, sidebar_collapsed: bool):
        color = "#929292" if dark else "#646464"
        self.theme_button.setIcon(make_lucide_icon("sun" if dark else "moon", color, 18))
        self.sound_button.setIcon(make_lucide_icon("volume-2" if self.main_window.sound_enabled else "volume-x", color, 17))
        for name, button in self.window_buttons.items():
            button.setIcon(make_lucide_icon(name, color, 16))

    def set_brand_theme(self, dark: bool):
        filename = "brand_wordmark_white.png" if dark else "brand_wordmark_black.png"
        pixmap = QPixmap(str(asset_file(filename)))
        if not pixmap.isNull():
            self.brand_logo.setPixmap(pixmap.scaled(108, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            if not self.main_window.isMaximized():
                handle = self.main_window.windowHandle()
                started = False
                if handle is not None:
                    try:
                        started = bool(handle.startSystemMove())
                    except Exception:
                        started = False
                if not started:
                    global_pos = event.globalPosition().toPoint()
                    self._drag_offset = global_pos - self.main_window.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.main_window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.main_window.toggle_maximise()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def set_connection(self, connected: bool, slot: Optional[int] = None):
        if connected:
            self.connection.setText("●  CONNECTED")
            self.connection.setProperty("connected", True)
        else:
            self.connection.setText("●  NOT CONNECTED")
            self.connection.setProperty("connected", False)
        self.connection.style().unpolish(self.connection)
        self.connection.style().polish(self.connection)

    def sync_slot(self, slot: Optional[int]):
        if slot is not None:
            self.slot_combo.blockSignals(True)
            self.slot_combo.setCurrentIndex(slot)
            self.slot_combo.blockSignals(False)

class MainWindow(QMainWindow):
    NAV_ITEMS = ("Controller", "Lighting", "Buttons", "Sticks", "Profiles", "Diagnostics")

    def __init__(self, defer_show: bool = False):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(asset_file("app_icon.ico"))))
        self.assets_dir = resource_dir() / "assets"
        self._page_animation = None
        self._page_transition_overlay = None
        self._theme_transition_animation = None
        self._theme_transition_overlay = None
        self._shortcuts = []
        self._window_restore_geometry = None
        self._window_action_animation = None
        self._window_action_callback = None
        self._window_close_action = None
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint |
                            Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint)
        self.setMinimumSize(1080, 720)
        self.resize(1240, 820)
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.move(available.center() - QPoint(self.width() // 2, self.height() // 2))
        self.data_path = app_data_dir() / "settings.json"
        self.log_path = app_data_dir() / "hardware.log"
        logging.basicConfig(filename=str(self.log_path), level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
        self.settings = self._load_settings()
        self.dark = bool(self.settings.get("dark", False))
        self.sound_enabled = bool(self.settings.get("sound_enabled", False))
        old_theme_names = {"Mono": "Onyx", "Paper": "Ivory", "Warm": "Dune", "Obsidian": "Onyx", "Graphite": "Alloy", "Porcelain": "Ivory", "Sandstone": "Dune", "Custom": "Onyx"}
        stored_theme = self.settings.get("theme_name", "Onyx")
        self.theme_name = old_theme_names.get(stored_theme, stored_theme)
        if self.theme_name not in ("Onyx", "Alloy", "Ivory", "Dune"):
            self.theme_name = "Onyx"
        self.settings["theme_name"] = self.theme_name
        for custom_key in ("custom_primary", "custom_secondary", "custom_accent"):
            self.settings.pop(custom_key, None)
        self._sidebar_animation = None
        self.controller: Optional[GulikitController] = None
        self.controller_error: Optional[str] = None
        self.connected_slots: list[int] = []
        self._firmware_by_slot: dict[int, Optional[ControllerFirmwareInfo]] = {}
        self._firmware_probed_slots: set[int] = set()
        self.busy = False
        self._next_job_id = 1
        self._action_threads: dict[int, tuple[FunctionThread, str, object, bool]] = {}
        self._pending_actions: list[tuple[str, Callable[[], object], object, bool]] = []
        self._pending_slot: Optional[int] = None
        self._quit_after_actions = False
        self._quit_finalized = False
        self.tray: Optional[QSystemTrayIcon] = None
        self.quitting = False
        self.profile_data = self.settings.get("profiles", {}) if isinstance(self.settings.get("profiles", {}), dict) else {}
        self.rumble_left = 40
        self.rumble_right = 40
        self.rumble_duration = 0.4

        self._make_controller()
        self._build_window()
        self._initialize_sounds()
        self._apply_theme()
        self.show_page("Controller")
        self._setup_tray()
        self._install_shortcuts()
        self._load_ui_values(self.settings.get("ui", {}))
        current_values = self._ui_values()
        stored_applied = self.settings.get("applied_ui", {})
        if not isinstance(stored_applied, dict):
            stored_applied = {}
        self._applied_ui_values = {key: stored_applied.get(key, value)
                                  for key, value in current_values.items()}
        self._connect_persistence()
        self._refresh_pending_state()
        self._refresh_profile_combo()
        self._scan_slots()

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._scan_slots)
        self.poll_timer.start(1800)
        self.input_monitor_timer = QTimer(self)
        self.input_monitor_timer.setInterval(50)
        self.input_monitor_timer.timeout.connect(self._poll_live_input)
        self._live_effect_phase = 0.0
        self._live_effect_active = False
        self.live_effect_timer = QTimer(self)
        self.live_effect_timer.setInterval(150)
        self.live_effect_timer.timeout.connect(self._tick_live_effect)
        if "--tray" in sys.argv and self.tray is not None:
            self.hide()
        elif not defer_show:
            self.show()

    def _initialize_sounds(self):
        self._sound_effects = {}
        self._sound_voice_index = {}
        self._sound_rate_limiter = SoundRateLimiter({
            "select": 0.085,
            "click": 0.055,
            "toggle": 0.12,
        })
        if QSoundEffect is None:
            self.sound_enabled = False
            self.titlebar.sound_button.setVisible(False)
            self.titlebar.set_icons(self.dark, self.sidebar_collapsed)
            return
        sound_dir = asset_file("sounds")
        sound_specs = (
            ("click", "ui_toggle_on.wav", 0.20, 2),
            ("toggle", "ui_toggle_on.wav", 0.20, 2),
            ("select", "ui_select.wav", 0.15, 3),
        )
        for name, filename, volume, voice_count in sound_specs:
            path = sound_dir / filename
            if not path.is_file():
                continue
            voices = []
            for _ in range(voice_count):
                effect = QSoundEffect(self)
                effect.setSource(QUrl.fromLocalFile(str(path)))
                effect.setVolume(volume)
                voices.append(effect)
            if voices:
                self._sound_effects[name] = voices
                self._sound_voice_index[name] = 0
        if not self._sound_effects:
            self.sound_enabled = bool(self.settings.get("sound_enabled", True))
            self.titlebar.sound_button.setVisible(False)
            self.titlebar.set_icons(self.dark, self.sidebar_collapsed)
            return
        self.sound_enabled = bool(self.settings.get("sound_enabled", True))
        self.titlebar.sound_button.setVisible(True)
        self.titlebar.sound_button.setToolTip("Toggle interface sounds")
        for combo in self.findChildren(QComboBox):
            combo.activated.connect(lambda _index, self=self: self.play_sound("select"))
            combo.setProperty("selectionSound", True)
            view = combo.view()
            view.setProperty("selectionSound", True)
            view.viewport().setProperty("selectionSound", True)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def play_sound(self, name: str):
        if not self.sound_enabled:
            return
        voices = self._sound_effects.get(name)
        if not voices and name == "select":
            name = "click"
            voices = self._sound_effects.get(name)
        if not voices or not self._sound_rate_limiter.allow(name):
            return
        start = self._sound_voice_index.get(name, 0)
        selected = None
        for offset in range(len(voices)):
            index = (start + offset) % len(voices)
            effect = voices[index]
            if effect.isLoaded() and not effect.isPlaying():
                selected = (index, effect)
                break
        if selected is None:
            return
        index, effect = selected
        self._sound_voice_index[name] = (index + 1) % len(voices)
        effect.play()

    def toggle_sound(self):
        if not self._sound_effects:
            return
        enable = not self.sound_enabled
        if enable:
            self.sound_enabled = True
            self.play_sound("toggle")
        else:
            self.play_sound("toggle")
            self.sound_enabled = False
        self.settings["sound_enabled"] = self.sound_enabled
        self.titlebar.set_icons(self.dark, self.sidebar_collapsed)
        self._save_settings()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and isinstance(watched, QWidget) and bool(watched.property("selectionSound")):
            self.play_sound("select")
        if isinstance(watched, QAbstractButton) and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton:
                if watched is self.titlebar.sound_button:
                    pass
                elif watched is self.titlebar.theme_button:
                    self.play_sound("toggle")
                elif watched.isCheckable() and watched.objectName() != "navButton":
                    self.play_sound("toggle")
                else:
                    self.play_sound("click")
        return super().eventFilter(watched, event)

    def _load_settings(self):
        try:
            data = json.loads(self.data_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _make_controller(self):
        try:
            self.controller = GulikitController()
        except Exception as exc:
            self.controller_error = str(exc)
            logging.warning("XInput unavailable: %s", exc)

    def _build_window(self):
        center = QWidget()
        center.setObjectName("windowRoot")
        root = QVBoxLayout(center)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)
        self.titlebar = TitleBar(self)
        root.addWidget(self.titlebar)

        body = QHBoxLayout()
        body.setSpacing(0)
        body.setContentsMargins(0, 0, 0, 0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(206)
        nav = QVBoxLayout(self.sidebar)
        nav.setContentsMargins(12, 20, 12, 14)
        nav.setSpacing(4)
        sidebar_head = QHBoxLayout()
        cap = QLabel("MENU")
        cap.setObjectName("navCaption")
        self.sidebar_caption = cap
        sidebar_head.addWidget(cap, 1)
        self.sidebar_toggle = QToolButton()
        self.sidebar_toggle.setObjectName("sidebarToggle")
        self.sidebar_toggle.setToolTip("Collapse sidebar")
        self.sidebar_toggle.setIconSize(QSize(18, 18))
        self.sidebar_toggle.clicked.connect(self.toggle_sidebar)
        sidebar_head.addWidget(self.sidebar_toggle)
        nav.addLayout(sidebar_head)
        self.nav_search = QLineEdit()
        self.nav_search.setObjectName("navSearch")
        self.nav_search.setPlaceholderText("Search pages  ·  Ctrl+K")
        self.nav_search.textChanged.connect(self._filter_navigation)
        nav.addWidget(self.nav_search)
        self.nav_icon_names = {
            "Controller": "gamepad-2",
            "Lighting": "lightbulb",
            "Buttons": "keyboard",
            "Sticks": "sliders-horizontal",
            "Profiles": "folder",
            "Diagnostics": "activity",
        }
        self.nav_buttons = {}
        for name in self.NAV_ITEMS:
            button = AnimatedButton(name)
            button.setObjectName("navButton")
            button.setIconSize(QSize(17, 17))
            button.setIcon(make_lucide_icon(self.nav_icon_names[name], "#777777", 17))
            button.setCheckable(True)
            button.setMinimumHeight(40)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, page_name=name: self.show_page(page_name))
            nav.addWidget(button)
            self.nav_buttons[name] = button
        nav.addStretch(1)
        self.sidebar_collapsed = False
        body.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("pageStack")
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self.statusbar = QFrame()
        self.statusbar.setObjectName("statusbar")
        status_layout = QHBoxLayout(self.statusbar)
        status_layout.setContentsMargins(16, 6, 16, 6)
        self.feedback = QLabel("Ready")
        self.feedback.setObjectName("muted")
        status_layout.addWidget(self.feedback)
        status_layout.addStretch(1)
        self.pending_status = QLabel("0 pending")
        self.pending_status.setObjectName("pendingStatus")
        self.pending_status.hide()
        status_layout.addWidget(self.pending_status)
        self.pending_button = AnimatedButton("Review changes")
        self.pending_button.setObjectName("secondary")
        self.pending_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pending_button.clicked.connect(self.show_pending_changes)
        self.pending_button.hide()
        status_layout.addWidget(self.pending_button)
        self.pending_apply_button = self._button("Apply all", self.apply_all_pending, True)
        self.pending_apply_button.hide()
        status_layout.addWidget(self.pending_apply_button)
        self.activity_indicator = QProgressBar()
        self.activity_indicator.setObjectName("activityIndicator")
        self.activity_indicator.setRange(0, 0)
        self.activity_indicator.setTextVisible(False)
        self.activity_indicator.setFixedSize(66, 4)
        self.activity_indicator.hide()
        status_layout.addWidget(self.activity_indicator)
        self.status_right = QLabel(f"XINPUT  ·  V{APP_VERSION}")
        self.status_right.setObjectName("statusMeta")
        status_layout.addWidget(self.status_right)
        root.addWidget(self.statusbar)
        self.setCentralWidget(center)

        self._build_pages()
        self._page_transition_overlay = PageTransitionOverlay(center, self.stack)

    def toggle_sidebar(self):
        target = 66 if not self.sidebar_collapsed else 206
        self.sidebar_collapsed = not self.sidebar_collapsed
        start = self.sidebar.width()
        if self._sidebar_animation is not None:
            self._sidebar_animation.stop()
            self._sidebar_animation.deleteLater()
            self._sidebar_animation = None
        self.sidebar.setMinimumWidth(start)
        self.sidebar.setMaximumWidth(start)
        def update_sidebar_width(progress: float):
            width = int(round(start + (target - start) * progress))
            self.sidebar.setMinimumWidth(width)
            self.sidebar.setMaximumWidth(width)
        group = FrameProgressAnimation(360, update_sidebar_width, self, "in_out_cubic")
        if self.sidebar_collapsed:
            self.sidebar_caption.hide()
            self.nav_search.hide()
            for name, button in self.nav_buttons.items():
                button.setText("")
                button.setToolTip(name)
                button.setIconSize(QSize(21, 21))
                button.setStyleSheet("text-align: center; padding: 9px 0px;")
        else:
            self.sidebar_caption.show()
            self.nav_search.show()
            for name, button in self.nav_buttons.items():
                button.setText(name)
                button.setToolTip("")
                button.setIconSize(QSize(17, 17))
                button.setStyleSheet("")
        group.finished.connect(lambda target=target, anim=group: self._finish_sidebar_animation(target, anim))
        self._sidebar_animation = group
        group.start()
        self.titlebar.set_icons(self.dark, self.sidebar_collapsed)
        self.sidebar_toggle.setIcon(make_lucide_icon("chevron-right" if self.sidebar_collapsed else "chevron-left", self._theme_colors["muted"], 18))
        group.start()

    def _finish_sidebar_animation(self, target: int, animation):
        self.sidebar.setMinimumWidth(target)
        self.sidebar.setMaximumWidth(target)
        if self._sidebar_animation is animation:
            self._sidebar_animation = None
        animation.deleteLater()

    def _make_page(self, title: str, subtitle: str = ""):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setObjectName("pageScroll")
        page = QWidget()
        page.setMinimumWidth(0)
        page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 25, 28, 26)
        layout.setSpacing(16)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("pageSubtitle")
            layout.addWidget(sub)
        scroll.setWidget(page)
        return scroll, layout

    def _card(self, layout, title: str, note: str = ""):
        frame = QFrame()
        frame.setObjectName("card")
        card_layout = QVBoxLayout(frame)
        card_layout.setContentsMargins(18, 16, 18, 18)
        card_layout.setSpacing(12)
        title_label = QLabel(title)
        title_label.setObjectName("cardTitle")
        card_layout.addWidget(title_label)
        if note:
            note_label = QLabel(note)
            note_label.setObjectName("muted")
            note_label.setWordWrap(True)
            card_layout.addWidget(note_label)
        if layout is not None:
            layout.addWidget(frame)
        return frame, card_layout

    def _field_label(self, text: str):
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    def _combo(self, values, current=None, width=None):
        combo = QComboBox()
        combo.addItems(list(values))
        if current in values:
            combo.setCurrentText(current)
        if width:
            combo.setFixedWidth(width)
        return combo

    def _button(self, text, callback, primary=False):
        if text.strip().lower().startswith(("apply", "run test", "save current", "scan controller")):
            primary = True
        button = AnimatedButton(text)
        button.setObjectName("primary" if primary else "secondary")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda _checked=False: callback())
        return button

    def _row_field(self, layout, title, widget):
        column = QVBoxLayout()
        column.setSpacing(6)
        column.addWidget(self._field_label(title))
        column.addWidget(widget)
        layout.addLayout(column)

    def _image_label(self, filename: str, width: int, height: int) -> QLabel:
        label = QLabel()
        label.setObjectName("illustration")
        label.setAlignment(Qt.AlignCenter)
        label.setFixedSize(width, height)
        pixmap = QPixmap(str(asset_file(filename)))
        if not pixmap.isNull():
            label.setPixmap(pixmap.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        return label

    def _selection_tile(self, parent_layout, filename: str, caption: str,
                        width: int = 86, height: int = 92):
        tile = SelectionPreview(filename, caption, width, height)
        parent_layout.addWidget(tile, 0, Qt.AlignmentFlag.AlignVCenter)
        return tile

    def _filter_navigation(self, query: str):
        query = query.strip().casefold()
        aliases = {
            "Controller": "overview home connection device", "Lighting": "led logo ring colour rgb rainbow wave",
            "Buttons": "button rapid fire shoulder paddle rear g1 g2 g3 g4",
            "Sticks": "stick deadzone sensitivity dpad motor vibration layout",
            "Profiles": "profile save load preset settings", "Diagnostics": "diagnostic scan xinput rumble reset log",
        }
        for name, button in self.nav_buttons.items():
            visible = not query or query in name.casefold() or query in aliases.get(name, "")
            button.setVisible(visible)

    def _install_shortcuts(self):
        shortcuts = [
            ("Ctrl+1", lambda: self.show_page("Controller")),
            ("Ctrl+2", lambda: self.show_page("Lighting")),
            ("Ctrl+3", lambda: self.show_page("Buttons")),
            ("Ctrl+4", lambda: self.show_page("Sticks")),
            ("Ctrl+5", lambda: self.show_page("Profiles")),
            ("Ctrl+6", lambda: self.show_page("Diagnostics")),
            ("Ctrl+R", self._scan_slots), ("F5", self._scan_slots),
            ("Ctrl+T", self.toggle_theme), ("Ctrl+K", lambda: self.nav_search.setFocus()),
            ("Ctrl+W", self.hide), ("Ctrl+Q", self.quit_app),
            ("F1", self.show_shortcuts_dialog),
        ]
        for sequence, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _build_pages(self):
        self._build_overview()
        self._build_lighting()
        self._build_buttons()
        self._build_sticks()
        self._build_profiles()
        self._build_diagnostics()

    def _build_overview(self):
        page, layout = self._make_page("Controller", "KK3 Max  /  NS39")
        self.page_indices = {"Controller": self.stack.addWidget(page)}

        card, card_layout = self._card(layout, "Connection")
        row = QHBoxLayout()
        row.setSpacing(20)
        controller_image = self._image_label("setting-pc-buttom.png", 390, 258)
        controller_image.setObjectName("controllerHero")
        row.addWidget(controller_image, 1)
        right = QVBoxLayout()
        right.setSpacing(8)
        self.overview_state = QLabel("Searching for controller")
        self.overview_state.setObjectName("overviewState")
        right.addWidget(self.overview_state)
        self.overview_detail = QLabel("Connect the controller in PC / XInput mode.")
        self.overview_detail.setObjectName("muted")
        self.overview_detail.setWordWrap(True)
        right.addWidget(self.overview_detail)
        telemetry = QHBoxLayout()
        telemetry.setSpacing(10)
        self.overview_slot = QLabel("—")
        self.overview_connection = QLabel("—")
        self.overview_firmware = QLabel("—")
        for caption, value_label in (
            ("SLOT", self.overview_slot),
            ("CONNECTION", self.overview_connection),
            ("FIRMWARE", self.overview_firmware),
        ):
            cell = QFrame()
            cell.setObjectName("subCard")
            cell_layout = QVBoxLayout(cell)
            cell_layout.setContentsMargins(12, 9, 12, 9)
            cell_layout.setSpacing(2)
            cap = QLabel(caption)
            cap.setObjectName("specLabel")
            value_label.setObjectName("specValue")
            cell_layout.addWidget(cap)
            cell_layout.addWidget(value_label)
            telemetry.addWidget(cell, 1)
        right.addLayout(telemetry)
        right.addStretch(1)
        overview_actions = QHBoxLayout()
        overview_actions.setSpacing(10)
        scan_button = self._button("Scan controller", self._scan_slots, True)
        scan_button.setIcon(QIcon(str(asset_file("refresh.png"))))
        scan_button.setIconSize(QSize(16, 16))
        overview_actions.addWidget(scan_button)
        overview_actions.addWidget(self._button("Detect firmware", self.detect_firmware))
        overview_actions.addWidget(self._button("Sync all", self.sync_all_to_controller))
        overview_actions.addStretch(1)
        right.addLayout(overview_actions)
        row.addLayout(right, 1)
        card_layout.addLayout(row)

        quick = QGridLayout()
        quick.setSpacing(12)
        quick_items = [
            ("Lighting", "Logo and stick rings", "Open lighting", "Lighting"),
            ("Buttons", "Rapid fire and paddles", "Open buttons", "Buttons"),
            ("Sticks", "Response and vibration", "Open sticks", "Sticks"),
        ]
        for i, (title, caption, button, target) in enumerate(quick_items):
            box = QFrame()
            box.setObjectName("card")
            b = QVBoxLayout(box)
            b.setContentsMargins(16, 15, 16, 15)
            t = QLabel(title)
            t.setObjectName("cardTitle")
            c = QLabel(caption)
            c.setObjectName("muted")
            c.setWordWrap(True)
            b.addWidget(t)
            b.addWidget(c)
            b.addStretch(1)
            b.addWidget(self._button(button, partial(self.show_page, target)))
            quick.addWidget(box, 0, i)
        layout.addLayout(quick)
        layout.addStretch(1)
        self.stack.widget(self.page_indices["Controller"]).setObjectName("controllerPage")

    def _build_lighting(self):
        scroll, layout = self._make_page("Lighting", "Logo  /  Stick rings")
        shell = QWidget()
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        sticky = QWidget()
        sticky.setObjectName("lightingPreviewStrip")
        sticky.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        sticky.setAutoFillBackground(False)
        sticky.setStyleSheet("background: transparent; border: 0; padding: 0; margin: 0;")
        sticky_layout = QHBoxLayout(sticky)
        sticky_layout.setContentsMargins(26, 5, 26, 5)
        sticky_layout.setSpacing(16)
        sticky_caption = QLabel("STICK RING PREVIEW")
        sticky_caption.setObjectName("statusMeta")
        sticky_layout.addWidget(sticky_caption)
        self.ring_previews = {}
        self.ring_preview_effects = {}
        self.ring_preview_labels = {}
        for side in ("left", "right"):
            group = QHBoxLayout()
            group.setSpacing(9)
            preview = TintPreviewLabel("ouer-ring-five.png")
            preview.setToolTip(f"{side.title()} ring colour preview · 100% response")
            self.ring_previews[side] = preview
            self.ring_preview_effects[side] = preview
            label = QLabel(f"{side.upper()} RING · 100%")
            label.setObjectName("fieldLabel")
            label.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            label.setAutoFillBackground(False)
            self.ring_preview_labels[side] = label
            group.addWidget(preview)
            group.addWidget(label)
            sticky_layout.addLayout(group)
        sticky_layout.addStretch(1)
        shell_layout.addWidget(sticky)
        shell_layout.addWidget(scroll, 1)
        self.page_indices["Lighting"] = self.stack.addWidget(shell)

        logo, ll = self._card(layout, "Logo")
        logo_row = QHBoxLayout()
        logo_row.setSpacing(20)
        logo_row.addWidget(self._image_label("lamp-setting.png", 220, 150), 0, Qt.AlignVCenter)
        logo_controls = QVBoxLayout()
        logo_controls.setSpacing(12)
        self.logo_normal = ColorButton("#FFFFFF")
        self.logo_special = ColorButton("#00A3B0")
        self.logo_mode = self._combo(["Normal", "Special"], "Normal", 150)
        self._row_field(logo_controls, "Normal colour", self.logo_normal)
        self._row_field(logo_controls, "Special colour", self.logo_special)
        self._row_field(logo_controls, "Active mode", self.logo_mode)
        logo_controls.addWidget(self._button("Apply logo colour", self.apply_logo, True), 0, Qt.AlignLeft)
        logo_controls.addStretch(1)
        logo_row.addLayout(logo_controls, 1)
        ll.addLayout(logo_row)

        self.ring_colors = {}
        defaults = {
            "left_50": "#FF4242", "left_100": "#00C2FF", "left_150": "#2EFF61",
            "right_50": "#FF4242", "right_100": "#00C2FF", "right_150": "#2EFF61",
        }
        ring_cards = QHBoxLayout()
        ring_cards.setSpacing(12)
        for side in ("left", "right"):
            ring, rl = self._card(None, f"{side.title()} stick ring")
            fields = QVBoxLayout()
            fields.setSpacing(8)
            for percent in ("50", "100", "150"):
                color = ColorButton(defaults[f"{side}_{percent}"])
                color.setFixedWidth(126)
                self.ring_colors[f"{side}_{percent}"] = color
                color.hoverColor.connect(
                    lambda value, preview=self.ring_previews[side], ring_side=side:
                    self._preview_ring_color(
                        preview,
                        value or self._current_ring_color(ring_side).color(),
                        0.78 if value else 0.52,
                    )
                )
                color.colorChanged.connect(lambda _value, ring_side=side: self._refresh_ring_preview(ring_side))
                line = QHBoxLayout()
                line.addWidget(self._field_label(f"{percent}%"))
                line.addStretch(1)
                line.addWidget(color)
                fields.addLayout(line)
            rl.addLayout(fields)
            ring_actions = QHBoxLayout()
            ring_actions.addWidget(self._button(f"Apply {side} ring", partial(self.apply_ring, side), True))
            other = "right" if side == "left" else "left"
            ring_actions.addWidget(self._button(f"Copy to {other}", partial(self.copy_ring_colors, side, other)))
            ring_actions.addStretch(1)
            rl.addLayout(ring_actions)
            ring_cards.addWidget(ring, 1)
        layout.addLayout(ring_cards)

        effect, el = self._card(layout, "Ring effect")
        effect_row = QHBoxLayout()
        effect_row.setSpacing(7)
        ring_effect_assets = (
            ("Static", "ouer-ring-five.png", "Static"),
            ("Joystick flow", "ouer-ring-two.png", "Joystick"),
            ("Vibration reactive", "ouer-ring-three.png", "Vibration"),
            ("Trigger flow", "ouer-ring-four.png", "Trigger"),
            ("Off", "ouer-ring-one.png", "Off"),
        )
        self.ring_effect_tiles = {}
        for mode, filename, caption in ring_effect_assets:
            self.ring_effect_tiles[mode] = self._selection_tile(effect_row, filename, caption, 78, 88)
        self.ring_effect = self._combo(list(RING_EFFECTS), "Static", 190)
        self._row_field(effect_row, "Mode", self.ring_effect)
        self.ring_effect.currentTextChanged.connect(self._update_ring_effect_selection)
        effect_row.addStretch(1)
        effect_row.addWidget(self._button("Apply mode", self.apply_ring_effect, True), 0, Qt.AlignBottom)
        el.addLayout(effect_row)
        self._update_ring_effect_selection()
        self._refresh_ring_previews()

        live_card, lcl = self._card(layout, "Live PC effects")
        live_row = QHBoxLayout()
        live_row.setSpacing(12)
        self.live_effect_mode = self._combo(
            ["Rainbow wave", "Spectrum cycle", "Breathing", "Dual pulse"],
            "Rainbow wave",
            170,
        )
        self.live_effect_speed = QSlider(Qt.Horizontal)
        self.live_effect_speed.setRange(20, 200)
        self.live_effect_speed.setValue(100)
        self.live_effect_speed.setFixedWidth(130)
        self.live_effect_button = self._button("Start effect", self.toggle_live_effect, True)
        self._row_field(live_row, "Effect", self.live_effect_mode)
        self._row_field(live_row, "Speed", self.live_effect_speed)
        live_row.addStretch(1)
        live_row.addWidget(self.live_effect_button)
        lcl.addLayout(live_row)
        live_hint = QLabel("Streams real-time RGB frames over XInput while connected to this PC.")
        live_hint.setObjectName("muted")
        live_hint.setWordWrap(True)
        lcl.addWidget(live_hint)
        layout.addStretch(1)

    def _build_buttons(self):
        page, layout = self._make_page("Buttons", "Rapid fire  /  Shoulder keys  /  Rear paddles")
        self.page_indices["Buttons"] = self.stack.addWidget(page)

        rapid, rl = self._card(layout, "Rapid fire")
        intro = QHBoxLayout()
        intro.addWidget(self._image_label("finger.png", 135, 96), 0, Qt.AlignVCenter)
        intro.addWidget(self._image_label("finger-one.png", 105, 88), 0, Qt.AlignVCenter)
        intro.addWidget(self._image_label("finger-two.png", 105, 88), 0, Qt.AlignVCenter)
        intro.addWidget(self._image_label("finger-three.png", 105, 88), 0, Qt.AlignVCenter)
        intro_text = QLabel("Set semi-auto or full-auto firing for each supported button.")
        intro_text.setObjectName("muted")
        intro_text.setWordWrap(True)
        intro.addWidget(intro_text, 1)
        rl.addLayout(intro)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)
        self.rapid_controls = {}
        for i, button in enumerate(RAPID_FIRE_MAP):
            item = QFrame()
            item.setObjectName("subCard")
            v = QVBoxLayout(item)
            v.setContentsMargins(12, 11, 12, 12)
            head = QLabel(button)
            head.setObjectName("cardTitle")
            cb = self._combo(list(RAPID_FIRE_MAP[button][1]))
            self.rapid_controls[button] = cb
            v.addWidget(head)
            v.addWidget(cb)
            v.addWidget(self._button("Apply", partial(self.apply_rapid, button)))
            grid.addWidget(item, i // 3, i % 3)
        rl.addLayout(grid)

        shoulders, sl = self._card(layout, "Shoulder keys")
        shoulder_intro = QHBoxLayout()
        shoulder_intro.setSpacing(8)
        shoulder_intro.addWidget(self._image_label("shoulder.png", 138, 96), 0, Qt.AlignVCenter)
        self.shoulder_preview_tiles = {}
        for mode, filename in (
            ("Mode 1", "shoulder-four.png"),
            ("Mode 2", "shoulder-three.png"),
            ("Mode 3", "shoulder-two.png"),
            ("Mode 4", "shoulder-one.png"),
        ):
            self.shoulder_preview_tiles[mode] = self._selection_tile(shoulder_intro, filename, mode, 88, 92)
        shoulder_text = QLabel("The outline marks the mode currently assigned to either shoulder pair.")
        shoulder_text.setObjectName("muted")
        shoulder_text.setWordWrap(True)
        shoulder_intro.addWidget(shoulder_text, 1)
        sl.addLayout(shoulder_intro)
        shoulder_row = QHBoxLayout()
        self.shoulder_controls = {}
        for side in SHOULDER_MODE_MAP:
            combo = self._combo(list(SHOULDER_MODE_MAP[side]))
            self.shoulder_controls[side] = combo
            combo.currentTextChanged.connect(self._update_shoulder_previews)
            self._row_field(shoulder_row, side, combo)
            shoulder_row.addWidget(self._button(f"Apply {side}", partial(self.apply_shoulder, side)))
        shoulder_row.addStretch(1)
        self._update_shoulder_previews()
        sl.addLayout(shoulder_row)

        paddles, pl = self._card(layout, "Rear paddles")
        pl.addWidget(self._image_label("assistant.png", 220, 118), 0, Qt.AlignHCenter)
        paddle_grid = QGridLayout()
        self.paddle_controls = {}
        for i, paddle in enumerate(PADDLE_REGISTER):
            combo = self._combo(list(PADDLE_MAP))
            self.paddle_controls[paddle] = combo
            holder = QVBoxLayout()
            holder.setSpacing(5)
            holder.addWidget(self._field_label(paddle))
            holder.addWidget(combo)
            paddle_grid.addLayout(holder, i // 2, i % 2)
        pl.addLayout(paddle_grid)
        paddle_actions = QHBoxLayout()
        paddle_actions.addWidget(self._button("Apply all paddles", self.apply_paddles, True))
        paddle_actions.addWidget(self._button("Reset button defaults", self.reset_buttons_defaults))
        paddle_actions.addStretch(1)
        pl.addLayout(paddle_actions)
        layout.addStretch(1)

    def _build_sticks(self):
        page, layout = self._make_page("Sticks", "Sensitivity  /  D-pad  /  Vibration")
        self.page_indices["Sticks"] = self.stack.addWidget(page)

        stick_grid = QGridLayout()
        stick_grid.setHorizontalSpacing(12)
        stick_grid.setVerticalSpacing(12)
        stick_grid.setColumnStretch(0, 1)
        stick_grid.setColumnStretch(1, 1)
        self.stick_controls = {}
        for i, side in enumerate(("left", "right")):
            card, cl = self._card(None, f"{side.title()} stick")
            row = QHBoxLayout()
            row.setSpacing(12)
            ring_preview = StickRingPreview("ouer-ring-five.png")
            ring_preview.setFixedSize(92, 92)
            row.addWidget(ring_preview, 0, Qt.AlignmentFlag.AlignVCenter)
            fields = QVBoxLayout()
            fields.setSpacing(8)
            sensitivity = self._combo(list(STICK_SENSITIVITY), "100%", 138)
            deadzone = self._combo(["Enabled", "Disabled"], "Enabled", 138)
            self.stick_controls[side] = {"sensitivity": sensitivity, "deadzone": deadzone, "preview": ring_preview}
            self._row_field(fields, "Sensitivity", sensitivity)
            self._row_field(fields, "Inner dead-zone", deadzone)
            row.addLayout(fields, 1)
            cl.addLayout(row)
            sensitivity.currentTextChanged.connect(
                lambda value, image=ring_preview, ring_side=side: (
                    image.setToolTip(f"Stick response: {value}"),
                    image.setProgress(float(value.replace("%", "")) / 100.0),
                    self._refresh_ring_preview(ring_side)
                )
            )
            cl.addWidget(self._button(f"Apply {side} stick", partial(self.apply_stick, side), True), 0, Qt.AlignmentFlag.AlignLeft)
            stick_grid.addWidget(card, 0, i)
        layout.addLayout(stick_grid)

        settings_grid = QGridLayout()
        settings_grid.setHorizontalSpacing(12)
        settings_grid.setVerticalSpacing(12)
        settings_grid.setColumnStretch(0, 1)
        settings_grid.setColumnStretch(1, 1)

        misc, ml = self._card(None, "D-pad and layout")
        misc_previews = QHBoxLayout()
        misc_previews.setSpacing(10)
        self.dpad_preview = self._selection_tile(misc_previews, "direction-two.png", "8-way", 102, 98)
        self.layout_preview = self._selection_tile(misc_previews, "setting-pc.png", "PC", 102, 98)
        misc_previews.addStretch(1)
        ml.addLayout(misc_previews)
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        self.dpad = self._combo(list(DIRECTION_MODES), "8-way", 138)
        self.layout_mode = self._combo(list(LAYOUT_MODES), "PC", 138)
        self._row_field(mrow, "D-pad", self.dpad)
        self._row_field(mrow, "Button layout", self.layout_mode)
        self.dpad.currentTextChanged.connect(self._update_sticks_previews)
        self.layout_mode.currentTextChanged.connect(self._update_sticks_previews)
        ml.addLayout(mrow)
        action_row = QHBoxLayout()
        action_row.addWidget(self._button("Apply D-pad", self.apply_dpad))
        action_row.addWidget(self._button("Apply layout", self.apply_layout))
        action_row.addStretch(1)
        ml.addLayout(action_row)
        settings_grid.addWidget(misc, 0, 0)

        motor, motl = self._card(None, "Motor")
        motor_previews = QHBoxLayout()
        motor_previews.setSpacing(10)
        self.motor_type_preview = self._selection_tile(motor_previews, "motor-hd.png", "HD", 102, 98)
        self.motor_strength_preview = self._selection_tile(motor_previews, "motor-three.png", "Level 2", 102, 98)
        motor_previews.addStretch(1)
        motl.addLayout(motor_previews)
        mot_row = QHBoxLayout()
        mot_row.setSpacing(10)
        self.motor_mode = self._combo(list(MOTOR_MODES), "HD", 138)
        self.motor_level = self._combo(list(MOTOR_LEVELS), "Level 2", 138)
        self._row_field(mot_row, "Type", self.motor_mode)
        self._row_field(mot_row, "Strength", self.motor_level)
        self.motor_mode.currentTextChanged.connect(self._update_sticks_previews)
        self.motor_level.currentTextChanged.connect(self._update_sticks_previews)
        motl.addLayout(mot_row)
        motl.addWidget(self._button("Apply motor", self.apply_motor, True), 0, Qt.AlignmentFlag.AlignLeft)
        settings_grid.addWidget(motor, 0, 1)
        layout.addLayout(settings_grid)
        layout.addStretch(1)
        self._update_sticks_previews()
        self._refresh_ring_previews()

    def _update_ring_effect_selection(self, *_):
        if not hasattr(self, "ring_effect_tiles") or not hasattr(self, "ring_effect"):
            return
        selected = self.ring_effect.currentText()
        for mode, tile in self.ring_effect_tiles.items():
            tile.set_selected(mode == selected)

    def _update_shoulder_previews(self, *_):
        if not hasattr(self, "shoulder_preview_tiles") or not hasattr(self, "shoulder_controls"):
            return
        assigned = {}
        for side, combo in self.shoulder_controls.items():
            assigned.setdefault(combo.currentText(), []).append("L" if side == "L/ZL" else "R")
        for mode, tile in self.shoulder_preview_tiles.items():
            sides = assigned.get(mode, [])
            tile.set_selected(bool(sides), "/".join(sides))

    def _update_sticks_previews(self, *_):
        if not all(hasattr(self, name) for name in ("dpad", "layout_mode", "motor_mode", "motor_level")):
            return
        dpad = self.dpad.currentText()
        layout = self.layout_mode.currentText()
        motor_type = self.motor_mode.currentText()
        strength = self.motor_level.currentText()

        dpad_assets = {"4-way": "direction-one.png", "8-way": "direction-two.png"}
        layout_assets = {"Switch": "setting-switch.png", "PC": "setting-pc.png"}
        motor_type_assets = {
            "HD": "motor-hd.png",
            "Haptic": "motor-three.png",
            "Rotor": "motor-semicircle.png",
        }
        strength_assets = {
            "Off": "motor-one.png",
            "Level 1": "motor-two.png",
            "Level 2": "motor-three.png",
            "Level 3": "motor-four.png",
        }
        self.dpad_preview.set_image(dpad_assets.get(dpad, "direction-two.png"))
        self.dpad_preview._caption = dpad
        self.dpad_preview.set_selected(True)
        self.layout_preview.set_image(layout_assets.get(layout, "setting-pc.png"))
        self.layout_preview._caption = layout
        self.layout_preview.set_selected(True)
        self.motor_type_preview.set_image(motor_type_assets.get(motor_type, "motor-hd.png"))
        self.motor_type_preview._caption = motor_type
        self.motor_type_preview.set_selected(True)
        self.motor_strength_preview.set_image(strength_assets.get(strength, "motor-three.png"))
        self.motor_strength_preview._caption = strength
        self.motor_strength_preview.set_selected(True)
        self.motor_type_preview.setToolTip(f"Motor type: {motor_type}")
        self.motor_strength_preview.setToolTip(f"Motor strength: {strength}")

    def _build_profiles(self):
        page, layout = self._make_page("Profiles", "Saved on this PC")
        self.page_indices["Profiles"] = self.stack.addWidget(page)
        card, cl = self._card(layout, "Profile library")
        intro = QHBoxLayout()
        intro.addWidget(self._image_label("setting-switch.png", 220, 100), 0, Qt.AlignLeft)
        intro_text = QLabel("Save your current control setup locally, then load it whenever you reconnect.")
        intro_text.setObjectName("muted")
        intro_text.setWordWrap(True)
        intro.addWidget(intro_text, 1)
        cl.addLayout(intro)
        row = QHBoxLayout()
        self.profile_name = QLineEdit("My profile")
        self.profile_name.setPlaceholderText("Profile name")
        row.addWidget(self.profile_name, 1)
        row.addWidget(self._button("Save current", self.save_profile, True))
        cl.addLayout(row)
        second = QHBoxLayout()
        self.profile_combo = QComboBox()
        self.profile_combo.setMinimumWidth(220)
        second.addWidget(self.profile_combo, 1)
        second.addWidget(self._button("Load & Apply", self.load_and_apply_profile, True))
        second.addWidget(self._button("Load", self.load_profile))
        second.addWidget(self._button("Delete", self.delete_profile))
        cl.addLayout(second)
        transfer = QHBoxLayout()
        transfer.addWidget(self._button("Export JSON…", self.export_profile))
        transfer.addWidget(self._button("Import JSON…", self.import_profile))
        transfer.addStretch(1)
        cl.addLayout(transfer)
        info = QLabel("Use Load & Apply to send a saved profile directly to your connected controller.")
        info.setObjectName("muted")
        info.setWordWrap(True)
        cl.addWidget(info)
        layout.addStretch(1)

    def _build_diagnostics(self):
        page, layout = self._make_page("Diagnostics", "Connection  /  Motor test  /  Reset")
        self.page_indices["Diagnostics"] = self.stack.addWidget(page)
        connection, c = self._card(layout, "XInput")
        row = QHBoxLayout()
        self.diagnostic_state = QLabel("Waiting for controller")
        self.diagnostic_state.setObjectName("overviewState")
        row.addWidget(self.diagnostic_state, 1)
        row.addWidget(self._button("Scan slots", self._scan_slots, True))
        row.addWidget(self._button("Detect firmware", self.detect_firmware))
        row.addWidget(self._button("Open log", self.open_log))
        c.addLayout(row)

        rumble, r = self._card(layout, "Motor test")
        r.addWidget(self._image_label("motor-shake.png", 170, 132), 0, Qt.AlignLeft)
        sliders = QGridLayout()
        sliders.setHorizontalSpacing(14)
        self.left_rumble_slider = QSlider(Qt.Horizontal)
        self.left_rumble_slider.setRange(0, 100)
        self.left_rumble_slider.setValue(40)
        self.right_rumble_slider = QSlider(Qt.Horizontal)
        self.right_rumble_slider.setRange(0, 100)
        self.right_rumble_slider.setValue(40)
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(0.1, 2.0)
        self.duration_spin.setSingleStep(0.1)
        self.duration_spin.setValue(0.4)
        sliders.addWidget(self._field_label("Left motor"), 0, 0)
        sliders.addWidget(self._field_label("Right motor"), 0, 1)
        sliders.addWidget(self.left_rumble_slider, 1, 0)
        sliders.addWidget(self.right_rumble_slider, 1, 1)
        sliders.addWidget(self._field_label("Duration (s)"), 2, 0)
        sliders.addWidget(self.duration_spin, 3, 0)
        r.addLayout(sliders)
        rb = QHBoxLayout()
        rb.addWidget(self._button("Run test", self.run_rumble_test, True))
        rb.addWidget(self._button("Stop motors", self.stop_motors))
        rb.addStretch(1)
        r.addLayout(rb)

        reset, rs = self._card(layout, "Factory reset")
        rs.addWidget(QLabel("Resets controller settings."))
        rs.addWidget(self._button("Factory reset…", self.factory_reset))

        monitor, ml = self._card(layout, "Live input monitor")
        mg = QGridLayout()
        mg.setHorizontalSpacing(14)
        mg.setVerticalSpacing(8)
        self.diag_left_stick = QLabel("0, 0")
        self.diag_left_stick.setObjectName("specValue")
        self.diag_right_stick = QLabel("0, 0")
        self.diag_right_stick.setObjectName("specValue")
        self.diag_buttons = QLabel("None")
        self.diag_buttons.setObjectName("specValue")
        self.diag_lt_bar = QProgressBar()
        self.diag_lt_bar.setRange(0, 255)
        self.diag_lt_bar.setValue(0)
        self.diag_lt_bar.setFormat("LT %v")
        self.diag_rt_bar = QProgressBar()
        self.diag_rt_bar.setRange(0, 255)
        self.diag_rt_bar.setValue(0)
        self.diag_rt_bar.setFormat("RT %v")
        mg.addWidget(self._field_label("Left stick (X, Y)"), 0, 0)
        mg.addWidget(self._field_label("Right stick (X, Y)"), 0, 1)
        mg.addWidget(self.diag_left_stick, 1, 0)
        mg.addWidget(self.diag_right_stick, 1, 1)
        mg.addWidget(self._field_label("Left trigger"), 2, 0)
        mg.addWidget(self._field_label("Right trigger"), 2, 1)
        mg.addWidget(self.diag_lt_bar, 3, 0)
        mg.addWidget(self.diag_rt_bar, 3, 1)
        mg.addWidget(self._field_label("Active buttons"), 4, 0, 1, 2)
        mg.addWidget(self.diag_buttons, 5, 0, 1, 2)
        ml.addLayout(mg)
        layout.addStretch(1)

    def _cancel_page_transition(self):
        animation = self._page_animation
        if animation is not None:
            animation.stop()
            animation.deleteLater()
            self._page_animation = None
        overlay = self._page_transition_overlay
        if overlay is not None:
            overlay.clearFrames()

    def _animate_page_transition(self, old_frame: QPixmap, new_frame: Optional[QPixmap] = None, direction: int = 1):
        overlay = self._page_transition_overlay
        if overlay is None or old_frame.isNull():
            return
        bg_hex = self._theme_colors.get("page", "#111111") if hasattr(self, "_theme_colors") else "#111111"
        overlay.setFrame(old_frame, new_frame, direction, QColor(bg_hex))
        animation = FrameProgressAnimation(320, overlay.setProgress, self, "out_quint")

        def finish():
            if self._page_animation is animation:
                self._page_animation = None
            overlay.clearFrames()
            animation.deleteLater()

        animation.finished.connect(finish)
        self._page_animation = animation
        animation.start()

    def show_page(self, name: str):
        if name not in self.page_indices:
            return
        target_index = self.page_indices[name]
        current_index = self.stack.currentIndex()
        if current_index != target_index:
            theme_transition_active = self._theme_transition_animation is not None
            old_frame = QPixmap() if theme_transition_active else self.stack.grab()
            self._cancel_page_transition()
            self.stack.setCurrentIndex(target_index)
            if not old_frame.isNull():
                new_frame = self.stack.grab()
                direction = 1 if target_index > current_index else -1
                self._animate_page_transition(old_frame, new_frame, direction)
            for animated_button in self.findChildren(AnimatedButton):
                animated_button.setOutlineAnimationActive(animated_button.isVisible())
        for item, button in self.nav_buttons.items():
            is_active = item == name
            button.setChecked(is_active)
            icon_color = self._theme_colors["buttonText"] if is_active else self._theme_colors["muted"]
            button.setIcon(make_lucide_icon(self.nav_icon_names[item], icon_color, 20 if self.sidebar_collapsed else 17))
        self.current_page = name
        if hasattr(self, "input_monitor_timer"):
            if name == "Diagnostics":
                self.input_monitor_timer.start()
            else:
                self.input_monitor_timer.stop()

    def _apply_theme(self):
        preset = getattr(self, "theme_name", self.settings.get("theme_name", "Onyx"))
        if self.dark:
            colors = {
                "root": "#090909", "surface": "#101010", "sidebar": "#0C0C0C",
                "page": "#111111", "card": "#181818", "sub": "#202020",
                "ink": "#F4F4F4", "muted": "#929292", "line": "#2B2B2B",
                "field": "#121212", "accent": "#292929", "accent2": "#484848",
                "hover": "#242424", "pill": "#242424", "buttonText": "#FFFFFF",
            }
        else:
            colors = {
                "root": "#F1F1F1", "surface": "#FFFFFF", "sidebar": "#FAFAFA",
                "page": "#F5F5F5", "card": "#FFFFFF", "sub": "#F8F8F8",
                "ink": "#151515", "muted": "#666666", "line": "#E2E2E2",
                "field": "#FFFFFF", "accent": "#111111", "accent2": "#454545",
                "hover": "#EEEEEE", "pill": "#EEEEEE", "buttonText": "#FFFFFF",
            }
        if preset == "Alloy":
            colors.update({"root": "#101216" if self.dark else "#E8EAED", "surface": "#171A20" if self.dark else "#F5F6F8", "sidebar": "#13161B" if self.dark else "#EEF0F3", "page": "#14171D" if self.dark else "#F0F2F5", "card": "#1B1F26" if self.dark else "#FFFFFF", "sub": "#222832" if self.dark else "#F8F9FB", "accent": "#343A44" if self.dark else "#252A33", "accent2": "#596273" if self.dark else "#535E70"})
        elif preset == "Ivory":
            colors.update({"root": "#090909" if self.dark else "#F8F8F6", "surface": "#111111" if self.dark else "#FFFFFF", "sidebar": "#0C0C0C" if self.dark else "#F2F2EF", "page": "#111111" if self.dark else "#F7F7F4", "card": "#181818" if self.dark else "#FFFFFF", "accent": "#292929" if self.dark else "#171717"})
        elif preset == "Dune":
            colors.update({"root": "#151311" if self.dark else "#F4F0E9", "surface": "#1C1916" if self.dark else "#FCFAF6", "sidebar": "#181512" if self.dark else "#EEE9E0", "page": "#1C1916" if self.dark else "#F8F5EF", "card": "#24201C" if self.dark else "#FCFAF6", "sub": "#2B2621" if self.dark else "#F2EDE4", "accent": "#3A332B" if self.dark else "#25211C", "accent2": "#706354" if self.dark else "#766B5E"})
        def contrast_text(value: str) -> str:
            color = QColor(value)
            channels = [color.redF(), color.greenF(), color.blueF()]
            linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
                      for channel in channels]
            luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
            white_contrast = 1.05 / (luminance + 0.05)
            black_contrast = (luminance + 0.05) / 0.05
            return "#FFFFFF" if white_contrast >= black_contrast else "#171717"

        colors["buttonText"] = contrast_text(colors["accent"])
        colors["hoverButtonText"] = contrast_text(colors["accent2"])
        colors["outline"] = colors["accent2"]
        self._theme_colors = dict(colors)
        c = colors
        self.setStyleSheet(f"""
            QWidget {{ background: {c['page']}; color: {c['ink']}; font-family: 'Inter'; font-size: 10pt; }}
            #windowRoot {{ background: {c['root']}; border: 1px solid {c['line']}; }}
            #topbar {{ background: {c['surface']}; border-bottom: 1px solid {c['line']}; }}
            #brandLogo {{ background: transparent; }}
            #topbarSeparator {{ background: {c['line']}; }}
            #productName {{ background: transparent; font-size: 9pt; font-weight: 750; letter-spacing: 1.1px; }}
            #brandSub {{ background: transparent; color: {c['muted']}; font-size: 7pt; font-weight: 600; letter-spacing: 1.3px; }}
            #connectionPill {{ background: transparent; color: {c['muted']}; border: none; padding: 4px 2px; font-size: 8pt; font-weight: 700; }}
            #connectionPill[connected="true"] {{ color: {c['ink']}; }}
            #sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['line']}; }}
            QToolButton#sidebarToggle {{ background: transparent; color: {c['muted']}; border: 0; border-radius: 7px; min-width: 28px; min-height: 28px; }}
            QToolButton#sidebarToggle:hover {{ background: {c['hover']}; color: {c['ink']}; }}
            QComboBox#themePreset {{ min-height: 18px; padding: 4px 7px; border-radius: 7px; }}
            #navCaption {{ background: transparent; color: {c['muted']}; font-size: 8pt; font-weight: 750; letter-spacing: 1.2px; padding: 3px 8px 8px 8px; }}
            #navSearch {{ background: {c['field']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 8px 10px; min-height: 20px; }}
            #navSearch:focus {{ border-color: {c['accent2']}; }}
            #navButton {{ background: transparent; color: {c['muted']}; border: 1px solid transparent; border-radius: 8px; text-align: left; padding: 10px 12px; font-size: 9.5pt; }}
            #navButton:hover {{ background: {c['hover']}; color: {c['ink']}; }}
            #navButton:checked {{ background: {c['accent']}; color: {c['buttonText']}; font-weight: 650; }}
            #pageStack, #pageScroll {{ background: {c['page']}; border: none; }}
            #pageTitle {{ background: transparent; font-size: 23pt; font-weight: 680; letter-spacing: -0.5px; }}
            #pageSubtitle {{ background: transparent; color: {c['muted']}; font-size: 9pt; }}
            #card {{ background: {c['card']}; border: 1px solid {c['line']}; border-radius: 13px; }}
            #subCard {{ background: {c['sub']}; border: 1px solid {c['line']}; border-radius: 9px; }}
            #lightingPreviewStrip {{ background: transparent; border: 0; }}
            #ringPreviewImage {{ background: transparent; border: 0; }}
            #cardTitle {{ background: transparent; font-size: 10.5pt; font-weight: 680; }}
            #overviewState {{ background: transparent; font-size: 17pt; font-weight: 680; }}
            #specLabel {{ background: transparent; color: {c['muted']}; font-size: 7pt; font-weight: 650; letter-spacing: 0.9px; }}
            #specValue {{ background: transparent; color: {c['ink']}; font-size: 10.5pt; font-weight: 650; }}
            #muted {{ background: transparent; color: {c['muted']}; font-size: 9pt; }}
            #fieldLabel {{ background: transparent; color: {c['muted']}; font-size: 8.5pt; }}
            #statusbar {{ background: {c['surface']}; border-top: 1px solid {c['line']}; }}
            #statusMeta {{ background: transparent; color: {c['muted']}; font-size: 7.5pt; letter-spacing: 1px; }}
            QProgressBar#activityIndicator {{ background: {c['line']}; border: 0; border-radius: 2px; }}
            QProgressBar#activityIndicator::chunk {{ background: {c['ink']}; border-radius: 2px; }}
            #illustration {{ background: transparent; border: 0; }}
            QFrame#selectionPreview {{ background: transparent; border: 0; }}
            QLabel#selectionImage {{ background: transparent; border: 0; }}
            QLabel#selectionCaption {{ background: transparent; color: {c['muted']}; font-size: 7.5pt; font-weight: 650; }}
            QLabel#selectionCaption[selected="true"] {{ color: {c['ink']}; }}
            #pendingStatus {{ background: transparent; color: {c['muted']}; font-size: 8pt; font-weight: 650; }}
            #card:hover {{ border-color: {c['accent2']}; }}
            QPushButton#primary {{ background: transparent; color: {c['buttonText']}; border: 0; border-radius: 9px; padding: 9px 16px; font-weight: 650; }}
            QPushButton#primary:hover {{ background: transparent; color: {c['buttonText']}; border: 0; }}
            QPushButton#primary:focus {{ outline: none; border: 0; }}
            QPushButton#primary:pressed {{ padding-top: 10px; padding-bottom: 8px; }}
            QPushButton#secondary {{ background: transparent; color: {c['ink']}; border: 0; border-radius: 8px; padding: 8px 14px; }}
            QPushButton#secondary:hover {{ background: transparent; border: 0; }}
            QPushButton#secondary:pressed {{ background: transparent; }}
            QPushButton#windowMin, QPushButton#windowMax, QPushButton#windowClose, QPushButton#topAction {{ background: transparent; color: {c['muted']}; border: none; border-radius: 0px; padding: 0px; margin: 0px; min-width: 58px; max-width: 58px; min-height: 58px; max-height: 58px; }}
            QPushButton#windowMin:hover, QPushButton#windowMax:hover, QPushButton#topAction:hover {{ background: {c['hover']}; color: {c['ink']}; }}
            QPushButton#windowClose:hover {{ background: #D9363E; color: white; }}
            QPushButton#topAction:pressed, QPushButton#windowMin:pressed, QPushButton#windowMax:pressed {{ background: {c['sub']}; }}
            QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 22px; background: {c['sub']}; border: 0; border-left: 1px solid {c['line']}; }}
            QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c['hover']}; }}
            QComboBox, QLineEdit, QDoubleSpinBox {{ background: {c['field']}; color: {c['ink']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 7px 9px; min-height: 20px; selection-background-color: {c['accent']}; selection-color: {c['buttonText']}; }}
            QComboBox:hover, QLineEdit:hover, QDoubleSpinBox:hover {{ border-color: {c['accent2']}; }}
            QComboBox::drop-down {{ border: 0; width: 22px; }}
            QComboBox QAbstractItemView {{ background: {c['surface']}; color: {c['ink']}; border: 1px solid {c['line']}; selection-background-color: {c['hover']}; selection-color: {c['ink']}; outline: 0; }}
            QSlider::groove:horizontal {{ height: 5px; background: {c['line']}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: {c['accent']}; width: 14px; margin: -5px 0; border-radius: 7px; }}
            QScrollBar:vertical {{ width: 8px; background: transparent; margin: 4px; }}
            QScrollBar::handle:vertical {{ background: {c['line']}; border-radius: 4px; min-height: 26px; }}
            QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar:horizontal {{ height: 0px; background: transparent; }}
            QScrollBar::handle:horizontal, QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ height: 0px; width: 0px; }}
            QDialog {{ background: {c['page']}; }}
            #dialogTitle {{ background: transparent; font-size: 18pt; font-weight: 680; }}
            QDialogButtonBox QPushButton {{ min-width: 90px; }}
            QToolTip {{ background: {c['surface']}; color: {c['ink']}; border: 1px solid {c['line']}; padding: 5px 7px; }}
        """)
        for page in self.stack.findChildren(QScrollArea):
            page.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            page.viewport().setStyleSheet(f"background: {c['page']};")
        for button in self.findChildren(AnimatedButton):
            button.setOutlineColor(c["outline"])
            if button.objectName() == "primary":
                button.setButtonTheme(c["accent"], c["accent2"], c["accent"], c["accent2"], c["buttonText"])
            elif button.objectName() == "secondary":
                button.setButtonTheme(c["sub"], c["hover"], c["line"], c["accent2"], c["ink"])
        for tile in self.findChildren(SelectionPreview):
            tile.set_theme_colors(c["sub"], c["hover"], c["line"], c["accent2"])
        self.titlebar.set_brand_theme(self.dark)
        self.titlebar.set_icons(self.dark, self.sidebar_collapsed)
        self.sidebar_toggle.setIcon(make_lucide_icon("chevron-right" if self.sidebar_collapsed else "chevron-left", c["muted"], 18))
        for name, button in self.nav_buttons.items():
            icon_color = c["buttonText"] if button.isChecked() else c["muted"]
            button.setIcon(make_lucide_icon(self.nav_icon_names[name], icon_color, 20 if self.sidebar_collapsed else 17))
        if hasattr(self.titlebar, "theme_preset"):
            self.titlebar.theme_preset.blockSignals(True)
            self.titlebar.theme_preset.setCurrentText(self.theme_name)
            self.titlebar.theme_preset.blockSignals(False)

    def _cancel_theme_transition(self):
        animation = self._theme_transition_animation
        if animation is not None:
            animation.stop()
            animation.deleteLater()
            self._theme_transition_animation = None
        overlay = self._theme_transition_overlay
        if overlay is not None:
            overlay.clearSnapshot()
            overlay.deleteLater()
            self._theme_transition_overlay = None

    def _animate_theme_change(self):
        surface = self.centralWidget()
        snapshot = surface.grab() if surface is not None and self.isVisible() else QPixmap()
        self._cancel_page_transition()
        self._cancel_theme_transition()
        if surface is None or snapshot.isNull():
            self._apply_theme()
            return
        overlay = ThemeTransitionOverlay(snapshot, surface)
        self._theme_transition_overlay = overlay
        overlay.setGeometry(surface.rect())

        def apply_theme_and_animate():
            if self._theme_transition_overlay is not overlay:
                return
            self._apply_theme()
            animation = FrameProgressAnimation(410, overlay.setProgress, self, "out_quint")

            def finish():
                if self._theme_transition_animation is animation:
                    self._theme_transition_animation = None
                if self._theme_transition_overlay is overlay:
                    self._theme_transition_overlay = None
                overlay.clearSnapshot()
                overlay.deleteLater()
                animation.deleteLater()

            animation.finished.connect(finish)
            self._theme_transition_animation = animation
            animation.start()

        overlay.firstPainted.connect(lambda: QTimer.singleShot(0, apply_theme_and_animate))
        overlay.show()
        overlay.raise_()
        overlay.update()

    def set_theme_preset(self, name: str):
        if name not in ("Onyx", "Alloy", "Ivory", "Dune"):
            return
        self.theme_name = name
        self.settings["theme_name"] = name
        self._animate_theme_change()
        QTimer.singleShot(0, self._save_settings)

    def toggle_theme(self):
        self.dark = not self.dark
        self._animate_theme_change()
        QTimer.singleShot(0, self._save_settings)

    def _setup_tray(self):
        icon = QIcon(str(asset_file("app_icon.ico")))
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip("KK3 MAX Flow · KK3 Max")
        menu = QMenu()
        open_action = QAction("Open KK3 MAX Flow", self)
        open_action.triggered.connect(lambda _checked=False: self.open_window())
        scan_action = QAction("Scan controller", self)
        scan_action.triggered.connect(lambda _checked=False: self._scan_slots())
        folder_action = QAction("Open settings folder", self)
        folder_action.triggered.connect(lambda _checked=False: self.open_settings_folder())
        exit_action = QAction("Exit", self)
        exit_action.triggered.connect(lambda _checked=False: self.quit_app())
        menu.addAction(open_action)
        menu.addSeparator()
        menu.addAction(scan_action)
        menu.addAction(folder_action)
        menu.addSeparator()
        menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def open_settings_folder(self):
        try:
            folder = app_data_dir()
            if sys.platform == "win32":
                os.startfile(str(folder))
            else:
                from PySide6.QtGui import QDesktopServices
                from PySide6.QtCore import QUrl
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except Exception as exc:
            self._feedback(f"Could not open settings folder: {exc}", True)

    def _start_window_opacity_animation(self, target: float, duration: int, callback):
        current = self._window_action_animation
        if current is not None:
            current.stop()
            current.deleteLater()
            self._window_action_animation = None
        start = float(self.windowOpacity())
        end = max(0.0, min(1.0, float(target)))
        animation = FrameProgressAnimation(
            duration, lambda progress: self.setWindowOpacity(start + (end - start) * progress),
            self, "in_out_cubic",
        )
        def finish():
            if self._window_action_animation is animation:
                self._window_action_animation = None
            animation.deleteLater()
            if callback is not None:
                callback()
        animation.finished.connect(finish)
        self._window_action_animation = animation
        animation.start()

    def _reset_window_opacity(self):
        self.setWindowOpacity(1.0)

    def _finish_minimize(self):
        self.showMinimized()
        QTimer.singleShot(0, self._reset_window_opacity)

    def _finish_window_close(self):
        action = self._window_close_action
        self._window_close_action = None
        self.hide()
        QTimer.singleShot(0, self._reset_window_opacity)
        if action == "tray":
            if self.tray is not None:
                self.tray.showMessage(APP_NAME, "Still running in the system tray.",
                                      QSystemTrayIcon.MessageIcon.Information, 1600)
        elif not self._action_threads:
            self._finish_quit()

    def animate_minimize(self):
        if self.isMinimized() or self.quitting or self._window_action_animation is not None:
            return
        self._window_restore_geometry = QRect(self.geometry())
        self._window_restore_maximized = self.isMaximized()
        self._start_window_opacity_animation(0.0, 145, self._finish_minimize)

    def animate_close(self):
        if self.quitting or self._window_action_animation is not None:
            return
        action = "tray" if self.tray is not None else "quit"
        self._window_close_action = action
        if action == "tray":
            self._window_restore_geometry = QRect(self.geometry())
            self._window_restore_maximized = self.isMaximized()
        else:
            self.quitting = True
            self._quit_after_actions = True
            if hasattr(self, "poll_timer"):
                self.poll_timer.stop()
        self._start_window_opacity_animation(0.0, 175, self._finish_window_close)

    def center_on_screen(self):
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.move(available.center() - QPoint(self.width() // 2, self.height() // 2))

    def open_window(self):
        target = self._window_restore_geometry
        if target is not None:
            self.setGeometry(target)
        self.setWindowOpacity(0.0)
        if getattr(self, "_window_restore_maximized", False):
            self.showMaximized()
        else:
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self._start_window_opacity_animation(1.0, 190, None)
        if self.tray is not None:
            self.tray.setToolTip("KK3 MAX Flow · KK3 Max")

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self.open_window()

    def closeEvent(self, event):
        event.ignore()
        self.animate_close()

    def quit_app(self):
        if self.quitting:
            return
        if self.isVisible():
            self.animate_close()
            if self.tray is not None:
                self._window_close_action = "quit"
                self.quitting = True
                self._quit_after_actions = True
                if hasattr(self, "poll_timer"):
                    self.poll_timer.stop()
                if hasattr(self, "input_monitor_timer"):
                    self.input_monitor_timer.stop()
                self._stop_live_effect()
            return
        self.quitting = True
        self._quit_after_actions = True
        if hasattr(self, "poll_timer"):
            self.poll_timer.stop()
        if not self._action_threads:
            self._finish_quit()

    def _finish_quit(self):
        if self._quit_finalized:
            return
        self._quit_finalized = True
        self._save_settings()
        if self.tray is not None:
            self.tray.hide()
        try:
            if self.controller is not None and self.connected_slots:
                self.controller.stop_rumble()
        except Exception as exc:
            logging.debug("Motor stop during exit was unavailable: %s", exc)
        QApplication.quit()

    def toggle_maximise(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def select_slot(self, text: str):

        if self.controller is None or not text.startswith("Slot ") or self.quitting:
            return
        try:
            slot = int(text.split()[-1])
            if slot not in self.connected_slots:
                current = self.controller.user_index
                self.titlebar.sync_slot(current)
                self._feedback(f"Slot {slot} is not connected", True)
                return
            if slot == self.controller.user_index and self._pending_slot is None:
                return

            logging.info("Slot switch requested: %s -> %s", self.controller.user_index, slot)
            self._pending_actions.clear()
            self._pending_slot = slot
            if self.busy or self._action_threads:
                logging.info("Deferring slot %s until the current command finishes", slot)
                self._feedback(f"Switching to slot {slot} after the current command…")
                return
            self._commit_pending_slot()
        except Exception as exc:
            self._pending_slot = None
            self._feedback(f"Could not select slot: {exc}", True)
            logging.exception("XInput slot selection failed")

    def _commit_pending_slot(self):
        if self._pending_slot is None or self.controller is None or self._action_threads:
            return
        slot = self._pending_slot
        self._pending_slot = None
        try:
            live_slots = self.controller.scan_slots()
            self.connected_slots = live_slots
            if slot not in live_slots:
                self.controller.refresh_slot()
                self._feedback(f"Slot {slot} disconnected before the switch", True)
            else:
                self.controller.select_slot(slot)
                self._feedback(f"Slot {slot} selected")
            self._scan_slots()
        except Exception as exc:
            logging.exception("Could not commit XInput slot change")
            self._feedback(f"Slot switch failed: {exc}", True)
            self._scan_slots()

    def _apply_firmware_display(self, slot: Optional[int]):
        if slot is None or not self.connected_slots:
            self.overview_connection.setText("—")
            self.overview_firmware.setText("—")
            self.status_right.setText(f"XINPUT  ·  V{APP_VERSION}")
            return
        info = self._firmware_by_slot.get(slot)
        if info is not None:
            detail = (
                f"{info.model_name} detected"
                if len(self.connected_slots) == 1
                else f"{info.model_name} · {len(self.connected_slots)} XInput devices"
            )
            self.overview_detail.setText(detail)
            self.overview_connection.setText(info.connection_type)
            self.overview_firmware.setText(info.version_label)
            self.diagnostic_state.setText(
                f"Connected · {info.model_name} {info.version_label} ({info.connection_type}) · slots {', '.join(map(str, self.connected_slots))}"
            )
            self.status_right.setText(f"{info.connection_type.upper()}  ·  FW {info.version_label}  ·  V{APP_VERSION}")
            if self.tray is not None:
                self.tray.setToolTip(f"KK3 MAX Flow · {info.model_name} {info.version_label} on slot {slot}")
            return
        if slot in self._firmware_probed_slots:
            self.overview_connection.setText("XInput")
            self.overview_firmware.setText("Unavailable")
        else:
            self.overview_connection.setText("—")
            self.overview_firmware.setText("—")
        self.status_right.setText(f"XINPUT  ·  V{APP_VERSION}")

    def detect_firmware(self, _checked: bool = False, quiet: bool = False):
        if self.controller is None or not self.connected_slots:
            if not quiet:
                self._feedback("No controller detected", True)
            return False
        slot = self.controller.user_index
        if slot is None:
            return False
        self._firmware_probed_slots.add(slot)
        if not quiet:
            self.overview_firmware.setText("Detecting…")

        def run_detect():
            return slot, self.controller.detect_firmware(slot=slot)

        def on_success(result):
            detected_slot, info = result
            self._firmware_probed_slots.add(detected_slot)
            self._firmware_by_slot[detected_slot] = info
            if self.controller is not None and self.controller.user_index == detected_slot:
                self._apply_firmware_display(detected_slot)
            if not quiet:
                if info is not None:
                    self._feedback(f"{info.model_name} {info.version_label} ({info.connection_type})")
                else:
                    self._feedback("Controller did not report a GuliKit firmware version", True)

        return self._run_action("Detect firmware", run_detect, on_success=on_success, quiet=quiet)

    def _scan_slots(self):

        if self.busy or self._pending_slot is not None or self.quitting:
            return
        if self.controller is None:
            self._set_connection(False, None)
            if self.tray is not None:
                self.tray.setToolTip("KK3 MAX Flow · XInput unavailable")
            self.overview_state.setText("XInput unavailable")
            self.overview_detail.setText(self.controller_error or "Windows XInput could not be loaded.")
            self.overview_slot.setText("—")
            self.overview_connection.setText("—")
            self.overview_firmware.setText("—")
            self.diagnostic_state.setText("XInput unavailable")
            self.status_right.setText(f"XINPUT  ·  V{APP_VERSION}")
            return
        try:
            old = list(self.connected_slots)
            old_selected = self.controller.user_index
            self.connected_slots = self.controller.refresh_slot()
            active_set = set(self.connected_slots)
            for stale_slot in list(self._firmware_by_slot):
                if stale_slot not in active_set:
                    self._firmware_by_slot.pop(stale_slot, None)
            self._firmware_probed_slots.intersection_update(active_set)
            slot = self.controller.user_index if self.connected_slots else None
            if old_selected is not None and slot != old_selected:
                self._pending_actions.clear()
                logging.warning("Selected XInput slot %s disappeared; selected fallback %s",
                                old_selected, slot)
            connected = bool(self.connected_slots)
            self._set_connection(connected, slot)
            if connected:
                if self.tray is not None:
                    self.tray.setToolTip(f"KK3 MAX Flow · Connected on slot {slot}")
                label = "KK3 Max detected" if len(self.connected_slots) == 1 else f"{len(self.connected_slots)} XInput devices"
                self.overview_state.setText("Connected")
                self.overview_detail.setText(label)
                self.overview_slot.setText(f"Slot {slot}")
                self.diagnostic_state.setText(f"Connected · slots {', '.join(map(str, self.connected_slots))}")
                self.titlebar.set_connection(True, slot)
                self.titlebar.sync_slot(slot)
                self._apply_firmware_display(slot)
                if slot is not None and slot not in self._firmware_probed_slots:
                    self.detect_firmware(quiet=True)
            else:
                self._stop_live_effect()
                if self.tray is not None:
                    self.tray.setToolTip("KK3 MAX Flow · Controller not connected")
                self.overview_state.setText("Not connected")
                self.overview_detail.setText("Connect in PC / XInput mode, then scan again.")
                self.overview_slot.setText("—")
                self.overview_connection.setText("—")
                self.overview_firmware.setText("—")
                self.diagnostic_state.setText("No connected XInput device")
                self.status_right.setText(f"XINPUT  ·  V{APP_VERSION}")
                self.titlebar.set_connection(False)
            if old != self.connected_slots:
                logging.info("XInput slots changed: %s", self.connected_slots)
        except Exception as exc:
            logging.exception("XInput slot scan failed")
            self._feedback(f"Slot scan failed: {exc}", True)

    def _set_connection(self, connected: bool, slot: Optional[int]):
        self.titlebar.set_connection(connected, slot)

    def _feedback(self, message: str, error: bool = False, animate: bool = True):
        if self.feedback.text() == message and bool(self.feedback.property("error")) == bool(error):
            return
        self.feedback.setText(message)
        self.feedback.setProperty("error", error)
        self.feedback.style().unpolish(self.feedback)
        self.feedback.style().polish(self.feedback)
        self.feedback.update()

    def _run_action(self, label: str, operation: Callable[[], object], on_success=None,
                    quiet: bool = False):

        if self.quitting:
            return False
        if self.controller is None:
            self._feedback(self.controller_error or "XInput unavailable", True)
            return False
        if not self.connected_slots:
            self._feedback("No controller detected", True)
            return False
        if self._pending_slot is not None:
            self._feedback("Wait for the controller slot switch to finish", True)
            return False
        action = (label, operation, on_success, bool(quiet))
        if self.busy or self._action_threads:
            if len(self._pending_actions) >= 32:
                self._feedback("Controller command queue is full", True)
                return False
            self._pending_actions.append(action)
            logging.info("Queued controller action %s", label)
            if not quiet:
                self._feedback(label + " queued")
            return True
        return self._start_action(action)

    def _start_action(self, action):
        label, operation, on_success, quiet = action
        if self.quitting or self._pending_slot is not None:
            return False
        if self.controller is None or not self.connected_slots:
            if not quiet:
                self._feedback("No controller detected", True)
            return False

        job_id = self._next_job_id
        self._next_job_id += 1
        thread = FunctionThread(job_id, operation, self)
        thread.finished.connect(self._action_thread_finished, Qt.ConnectionType.QueuedConnection)
        self._action_threads[job_id] = (thread, label, on_success, bool(quiet))
        logging.info("Starting controller action '%s' on slot %s (job %s)",
                     label, self.controller.user_index, job_id)
        self.busy = True
        self.activity_indicator.show()
        if not quiet:
            self._feedback(label + "…")
        try:
            thread.start()
            return True
        except Exception:
            self._action_threads.pop(job_id, None)
            thread.deleteLater()
            self.busy = False
            self.activity_indicator.hide()
            logging.exception("Could not start controller worker")
            self._feedback(f"Could not start {label}", True)
            return False

    def _drain_action_queue(self):
        if self.busy or self._action_threads or self._pending_slot is not None or self.quitting:
            return
        while self._pending_actions:
            action = self._pending_actions.pop(0)
            if self._start_action(action):
                return
        self._scan_slots()

    def _action_thread_finished(self):

        thread = self.sender()
        if not isinstance(thread, FunctionThread):
            return
        job_id = thread.job_id
        action = self._action_threads.pop(job_id, None)
        ok, result = thread.ok, thread.result
        thread.deleteLater()
        logging.info("Controller action job %s finished: %s", job_id, "ok" if ok else result)

        self.busy = bool(self._action_threads)
        if not self.busy:
            self.activity_indicator.hide()

        if action is not None:
            _worker, label, on_success, quiet = action
            if not self.quitting:
                if ok:
                    if not quiet:
                        self._feedback(label + " complete")
                    if on_success is not None:
                        try:
                            on_success(result)
                        except Exception as exc:
                            logging.exception("Post-action callback failed")
                            self._feedback(f"{label} applied, but UI update failed: {exc}", True)
                else:
                    logging.error("%s failed: %s", label, result)
                    self._feedback(str(result), True)
        if self._quit_after_actions and not self._action_threads:
            self._pending_actions.clear()
            self._finish_quit()
            return
        if self._pending_slot is not None and not self._action_threads:
            self._commit_pending_slot()
            return
        self._drain_action_queue()

    def _preview_ring_color(self, preview, value: str, strength: float = 0.72):
        if preview is not None:
            preview.set_preview_tint(value, strength)

    def _current_ring_color(self, side: str):
        percent = "100"
        controls = getattr(self, "stick_controls", {}).get(side)
        if controls is not None:
            percent = controls["sensitivity"].currentText().replace("%", "")
        return self.ring_colors[f"{side}_{percent}"]

    def _refresh_ring_preview(self, side: str):
        preview = self.ring_preview_effects.get(side)
        controls = getattr(self, "stick_controls", {}).get(side)
        percent = controls["sensitivity"].currentText() if controls is not None else "100%"
        color_key = f"{side}_{percent.replace('%', '')}"
        color = self.ring_colors.get(color_key, self.ring_colors[f"{side}_100"])
        if side in self.ring_preview_labels:
            self.ring_preview_labels[side].setText(f"{side.upper()} RING · {percent}")
        if preview is not None:
            self._preview_ring_color(preview, color.color(), 0.52)
        if controls is not None:
            controls["preview"].setRingColor(color.color())
            controls["preview"].setProgress(float(percent.replace("%", "")) / 100.0)

    def _refresh_ring_previews(self):
        for side in ("left", "right"):
            self._refresh_ring_preview(side)

    def apply_logo(self):
        values = self._ui_values()
        normal = hex_rgb(values["logo_normal"])
        special = hex_rgb(values["logo_special"])
        special_active = values["logo_mode"] == "Special"
        keys = ("logo_normal", "logo_special", "logo_mode")
        self._run_group_action("Applying logo", keys,
                               lambda: self.controller.apply_logo_colors(normal, special, special_active))

    def apply_ring(self, side: str):
        values = self._ui_values()
        colors = [hex_rgb(values[f"{side}_{percent}"]) for percent in ("50", "100", "150")]
        keys = tuple(f"{side}_{percent}" for percent in ("50", "100", "150"))
        self._run_group_action(f"Applying {side} ring", keys,
                               lambda: self.controller.apply_ring_colors(side, colors))

    def apply_ring_effect(self):
        effect = self.ring_effect.currentText()
        self._run_group_action("Applying ring effect", ("ring_effect",),
                               lambda: self.controller.set_ring_effect(effect))

    def apply_rapid(self, button: str):
        mode = self.rapid_controls[button].currentText()
        self._run_group_action(f"Applying {button}", ("rapid_" + button,),
                               lambda: self.controller.set_rapid_fire(button, mode))

    def apply_shoulder(self, side: str):
        mode = self.shoulder_controls[side].currentText()
        self._run_group_action(f"Applying {side}", ("shoulder_" + side,),
                               lambda: self.controller.set_shoulder_mode(side, mode))

    def apply_paddles(self):
        assignments = {name: combo.currentText() for name, combo in self.paddle_controls.items()}
        keys = tuple("paddle_" + name for name in self.paddle_controls)
        self._run_group_action("Applying paddles", keys,
                               lambda: self.controller.set_all_paddles(assignments))

    def apply_stick(self, side: str):
        controls = self.stick_controls[side]
        sensitivity = controls["sensitivity"].currentText()
        deadzone = controls["deadzone"].currentText()
        keys = (f"{side}_sensitivity", f"{side}_deadzone")
        self._run_group_action(f"Applying {side} stick", keys,
                               lambda: self.controller.set_stick(side, sensitivity, deadzone))

    def apply_dpad(self):
        mode = self.dpad.currentText()
        self._run_group_action("Applying D-pad", ("dpad",),
                               lambda: self.controller.set_dpad(mode))

    def apply_layout(self):
        mode = self.layout_mode.currentText()
        self._run_group_action("Applying layout", ("layout",),
                               lambda: self.controller.set_layout(mode))

    def apply_motor(self):
        mode, level = self.motor_mode.currentText(), self.motor_level.currentText()
        self._run_group_action("Applying motor", ("motor_mode", "motor_level"),
                               lambda: self.controller.set_motor(mode, level))

    def _run_group_action(self, label: str, keys, operation, snapshot=None):
        if snapshot is None:
            values = self._ui_values()
            snapshot = {key: values[key] for key in keys}
        else:
            snapshot = dict(snapshot)

        def mark_applied(_result=None):
            self._applied_ui_values.update(snapshot)
            self._save_settings()
            self._refresh_pending_state()

        return self._run_action(label, operation, on_success=mark_applied)

    def _pending_groups(self):
        values = self._ui_values()
        applied = getattr(self, "_applied_ui_values", values)
        groups = []

        def add(label, keys, operation, summary):
            keys = tuple(keys)
            if any(values.get(key) != applied.get(key) for key in keys):
                groups.append({"label": label, "keys": keys, "operation": operation,
                               "summary": summary, "snapshot": {key: values.get(key) for key in keys}})

        logo_keys = ("logo_normal", "logo_special", "logo_mode")
        add("Logo lighting", logo_keys,
            lambda v=values: self.controller.apply_logo_colors(
                hex_rgb(v["logo_normal"]), hex_rgb(v["logo_special"]), v["logo_mode"] == "Special"),
            f"{values['logo_mode']} · {values['logo_normal']} / {values['logo_special']}")

        for side in ("left", "right"):
            keys = tuple(f"{side}_{percent}" for percent in ("50", "100", "150"))
            colours = [hex_rgb(values[key]) for key in keys]
            add(f"{side.title()} stick ring", keys,
                lambda side=side, colours=colours: self.controller.apply_ring_colors(side, colours),
                " · ".join(values[key] for key in keys))

        add("Ring effect", ("ring_effect",),
            lambda v=values: self.controller.set_ring_effect(v["ring_effect"]), values["ring_effect"])

        for button in RAPID_FIRE_MAP:
            key = "rapid_" + button
            mode = values[key]
            add(f"Rapid fire · {button}", (key,),
                lambda button=button, mode=mode: self.controller.set_rapid_fire(button, mode), mode)

        for side in SHOULDER_MODE_MAP:
            key = "shoulder_" + side
            mode = values[key]
            add(f"Shoulder keys · {side}", (key,),
                lambda side=side, mode=mode: self.controller.set_shoulder_mode(side, mode), mode)

        paddle_keys = tuple("paddle_" + name for name in self.paddle_controls)
        paddle_values = {name: values["paddle_" + name] for name in self.paddle_controls}
        add("Rear paddles", paddle_keys,
            lambda assignments=paddle_values: self.controller.set_all_paddles(assignments),
            " · ".join(f"{name}: {value}" for name, value in paddle_values.items()))

        for side in ("left", "right"):
            keys = (f"{side}_sensitivity", f"{side}_deadzone")
            sensitivity, deadzone = values[keys[0]], values[keys[1]]
            add(f"{side.title()} stick", keys,
                lambda side=side, sensitivity=sensitivity, deadzone=deadzone:
                self.controller.set_stick(side, sensitivity, deadzone),
                f"{sensitivity} · inner dead-zone {deadzone.lower()}")

        add("D-pad", ("dpad",), lambda v=values: self.controller.set_dpad(v["dpad"]), values["dpad"])
        add("Button layout", ("layout",), lambda v=values: self.controller.set_layout(v["layout"]), values["layout"])
        add("Motor", ("motor_mode", "motor_level"),
            lambda v=values: self.controller.set_motor(v["motor_mode"], v["motor_level"]),
            f"{values['motor_mode']} · {values['motor_level']}")
        return groups

    def _refresh_pending_state(self):
        if not hasattr(self, "pending_status"):
            return
        groups = self._pending_groups()
        count = len(groups)
        self.pending_status.setText(f"{count} pending")
        self.pending_status.setVisible(count > 0)
        self.pending_button.setVisible(count > 0)
        self.pending_button.setText("Review changes")
        self.pending_button.setToolTip(f"Review and apply {count} pending controller changes")
        if hasattr(self, "pending_apply_button"):
            self.pending_apply_button.setVisible(count > 0)

    def show_pending_changes(self):
        groups = self._pending_groups()
        if not groups:
            self._feedback("Everything is up to date")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Pending changes")
        dialog.setMinimumSize(520, min(640, 210 + len(groups) * 58))
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(12)
        heading = QLabel("Pending changes")
        heading.setObjectName("dialogTitle")
        outer.addWidget(heading)
        detail = QLabel("These selections are saved locally and have not yet been sent to the controller.")
        detail.setObjectName("muted")
        detail.setWordWrap(True)
        outer.addWidget(detail)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        rows = QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(7)
        for group in groups:
            row = QFrame()
            row.setObjectName("subCard")
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(12, 9, 12, 9)
            row_layout.setSpacing(3)
            name = QLabel(group["label"])
            name.setObjectName("cardTitle")
            value = QLabel(group["summary"])
            value.setObjectName("muted")
            value.setWordWrap(True)
            row_layout.addWidget(name)
            row_layout.addWidget(value)
            rows.addWidget(row)
        rows.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = self._button("Close", dialog.reject)
        apply_button = self._button("Apply all", lambda: (self.apply_all_pending(), dialog.accept()), True)
        footer.addWidget(close_button)
        footer.addWidget(apply_button)
        outer.addLayout(footer)
        for button in (close_button, apply_button):
            if button.objectName() == "primary":
                button.setOutlineColor(self._theme_colors["outline"])
                button.setButtonTheme(self._theme_colors["accent"], self._theme_colors["accent2"],
                                      self._theme_colors["accent"], self._theme_colors["accent2"],
                                      self._theme_colors["buttonText"])
            else:
                button.setButtonTheme(self._theme_colors["sub"], self._theme_colors["hover"],
                                      self._theme_colors["line"], self._theme_colors["accent2"],
                                      self._theme_colors["ink"])
        dialog.exec()

    def apply_all_pending(self):
        groups = self._pending_groups()
        if not groups:
            self._refresh_pending_state()
            return
        if self.controller is None or not self.connected_slots:
            self._feedback(self.controller_error or "No controller detected", True)
            return
        accepted = 0
        for group in groups:
            if self._run_group_action(
                    group["label"], group["keys"], group["operation"], group["snapshot"]):
                accepted += 1
        if accepted:
            self._feedback(f"Applying {accepted} pending changes")

    def _ui_values(self) -> dict:
        data = {
            "logo_normal": self.logo_normal.color(), "logo_special": self.logo_special.color(),
            "logo_mode": self.logo_mode.currentText(), "ring_effect": self.ring_effect.currentText(),
            "motor_mode": self.motor_mode.currentText(), "motor_level": self.motor_level.currentText(),
            "dpad": self.dpad.currentText(), "layout": self.layout_mode.currentText(),
        }
        for key, button in self.ring_colors.items():
            data[key] = button.color()
        for key, combo in self.rapid_controls.items():
            data["rapid_" + key] = combo.currentText()
        for key, combo in self.shoulder_controls.items():
            data["shoulder_" + key] = combo.currentText()
        for key, combo in self.paddle_controls.items():
            data["paddle_" + key] = combo.currentText()
        for side, fields in self.stick_controls.items():
            data[f"{side}_sensitivity"] = fields["sensitivity"].currentText()
            data[f"{side}_deadzone"] = fields["deadzone"].currentText()
        return data

    def _load_ui_values(self, data: dict):
        if not isinstance(data, dict):
            return
        for key in ("logo_normal", "logo_special"):
            if key in data:
                getattr(self, key).setColor(data[key])
        for key in ("logo_mode", "motor_mode", "motor_level", "dpad", "layout"):
            if key in data:
                widget = self.layout_mode if key == "layout" else getattr(self, key)
                widget.setCurrentText(data[key])
        ring_effect = data.get("ring_effect", data.get("ring_mode"))
        if ring_effect:
            self.ring_effect.setCurrentText(ring_effect)
        for key, button in self.ring_colors.items():
            if key in data:
                button.setColor(data[key])
        for key, combo in self.rapid_controls.items():
            if "rapid_" + key in data:
                combo.setCurrentText(data["rapid_" + key])
        for key, combo in self.shoulder_controls.items():
            value = data.get("shoulder_" + key, data.get("gyro_" + key))
            if value:
                combo.setCurrentText("Mode 1" if value == "Off" else value)
        for key, combo in self.paddle_controls.items():
            if "paddle_" + key in data:
                combo.setCurrentText(data["paddle_" + key])
        for side, fields in self.stick_controls.items():
            for name in ("sensitivity", "deadzone"):
                key = f"{side}_{name}"
                if key in data:
                    fields[name].setCurrentText(data[key])
        self._refresh_ring_previews()

    def _connect_persistence(self):

        combos = [self.logo_mode, self.ring_effect, self.motor_mode, self.motor_level,
                  self.dpad, self.layout_mode, *self.rapid_controls.values(),
                  *self.shoulder_controls.values(), *self.paddle_controls.values()]
        for combo in combos:
            combo.currentTextChanged.connect(self._on_ui_values_changed)
        colours = [self.logo_normal, self.logo_special, *self.ring_colors.values()]
        for button in colours:
            button.colorChanged.connect(self._on_ui_values_changed)
        for controls in self.stick_controls.values():
            controls["sensitivity"].currentTextChanged.connect(self._on_ui_values_changed)
            controls["deadzone"].currentTextChanged.connect(self._on_ui_values_changed)

    def _on_ui_values_changed(self, *_):
        self._save_settings()
        self._refresh_pending_state()

    def _save_settings(self, *_):
        try:
            self.settings["dark"] = self.dark
            self.settings["sound_enabled"] = self.sound_enabled
            self.settings["theme_name"] = self.theme_name
            self.settings.pop("custom_primary", None)
            self.settings.pop("custom_secondary", None)
            self.settings.pop("custom_accent", None)
            self.settings["ui"] = self._ui_values()
            self.settings["applied_ui"] = dict(getattr(self, "_applied_ui_values", self.settings["ui"]))
            self.settings.pop("custom_modes", None)
            self.settings["profiles"] = self.profile_data
            self.data_path.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logging.warning("Could not save settings: %s", exc)

    def _refresh_profile_combo(self, selected: str = ""):
        if not hasattr(self, "profile_combo"):
            return
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItems(sorted(self.profile_data))
        if selected:
            self.profile_combo.setCurrentText(selected)
        self.profile_combo.blockSignals(False)

    def save_profile(self):
        name = self.profile_name.text().strip()
        if not name:
            self._feedback("Enter a profile name", True)
            return
        self.profile_data[name] = self._ui_values()
        self._refresh_profile_combo(name)
        self._save_settings()
        self._feedback(f"Saved {name}")

    def load_profile(self):
        name = self.profile_combo.currentText()
        data = self.profile_data.get(name)
        if not data:
            return
        self._load_ui_values(data)
        self._save_settings()
        self._feedback(f"Loaded {name} · apply each section to send")

    def load_and_apply_profile(self):
        name = self.profile_combo.currentText()
        data = self.profile_data.get(name)
        if not data:
            return
        self._load_ui_values(data)
        self._save_settings()
        self.sync_all_to_controller(label=f"Applying {name}")

    def export_profile(self):
        name = self.profile_combo.currentText() or self.profile_name.text().strip() or "kk3_profile"
        data = self.profile_data.get(name) or self._ui_values()
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", f"{name}.json", "JSON files (*.json)")
        if not path:
            return
        try:
            Path(path).write_text(json.dumps({"name": name, "values": data}, indent=2), encoding="utf-8")
            self._feedback(f"Exported {Path(path).name}")
        except Exception as exc:
            self._feedback(f"Export failed: {exc}", True)

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "JSON files (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            values = payload.get("values") if isinstance(payload, dict) and "values" in payload else payload
            if not isinstance(values, dict):
                raise ValueError("Invalid profile format")
            name = str(payload.get("name") or Path(path).stem).strip() or "Imported profile"
            self.profile_data[name] = values
            self.profile_name.setText(name)
            self._refresh_profile_combo(name)
            self._load_ui_values(values)
            self._save_settings()
            self._feedback(f"Imported {name}")
        except Exception as exc:
            self._feedback(f"Import failed: {exc}", True)

    def sync_all_to_controller(self, _checked: bool = False, label: str = "Syncing all settings"):
        if self.controller is None or not self.connected_slots:
            self._feedback(self.controller_error or "No controller detected", True)
            return
        snapshot = self._ui_values()

        def apply_full():
            self.controller.apply_led_frame(
                logo_rgb=hex_rgb(snapshot["logo_normal"]),
                special_active=snapshot["logo_mode"] == "Special function active",
                left_ring=[
                    hex_rgb(snapshot["left_50"]),
                    hex_rgb(snapshot["left_100"]),
                    hex_rgb(snapshot["left_150"]),
                ],
                right_ring=[
                    hex_rgb(snapshot["right_50"]),
                    hex_rgb(snapshot["right_100"]),
                    hex_rgb(snapshot["right_150"]),
                ],
            )
            self.controller.set_ring_effect(snapshot["ring_effect"])
            for key in self.rapid_controls:
                self.controller.set_rapid_fire(key, snapshot["rapid_" + key])
            for key in self.shoulder_controls:
                self.controller.set_shoulder_mode(key, snapshot["shoulder_" + key])
            self.controller.set_all_paddles({key: snapshot["paddle_" + key] for key in self.paddle_controls})
            for side in ("left", "right"):
                self.controller.set_stick(side, snapshot[f"{side}_sensitivity"], snapshot[f"{side}_deadzone"])
            self.controller.set_motor(snapshot["motor_mode"], snapshot["motor_level"])
            self.controller.set_dpad(snapshot["dpad"])
            self.controller.set_layout(snapshot["layout"])

        def on_synced(_result):
            self._applied_ui_values.update(snapshot)
            self._save_settings()
            self._refresh_pending_state()

        self._run_action(label, apply_full, on_success=on_synced)

    def _poll_live_input(self):
        if self.current_page != "Diagnostics" or self.controller is None or not self.connected_slots or self.busy or self.quitting:
            return
        state = self.controller.read_state()
        if state is None:
            return
        buttons, lt, rt, lx, ly, rx, ry = state
        self.diag_lt_bar.setValue(lt)
        self.diag_rt_bar.setValue(rt)
        self.diag_left_stick.setText(f"{lx:+d}, {ly:+d}")
        self.diag_right_stick.setText(f"{rx:+d}, {ry:+d}")
        names = [
            label for bit, label in (
                (0x0001, "Up"), (0x0002, "Down"), (0x0004, "Left"), (0x0008, "Right"),
                (0x0010, "Start"), (0x0020, "Back"), (0x0040, "L3"), (0x0080, "R3"),
                (0x0100, "L"), (0x0200, "R"), (0x1000, "A"), (0x2000, "B"),
                (0x4000, "X"), (0x8000, "Y"),
            )
            if buttons & bit
        ]
        self.diag_buttons.setText(" · ".join(names) if names else "None")

    def copy_ring_colors(self, source_side: str, target_side: str):
        for percent in ("50", "100", "150"):
            src = self.ring_colors[f"{source_side}_{percent}"].color()
            self.ring_colors[f"{target_side}_{percent}"].setColor(src)
        self._refresh_ring_preview(target_side)
        self._feedback(f"Copied {source_side} ring colours to {target_side}")

    def reset_buttons_defaults(self):
        for combo in self.rapid_controls.values():
            combo.setCurrentText("Off")
        for combo in self.shoulder_controls.values():
            combo.setCurrentText("Mode 1")
        for combo in self.paddle_controls.values():
            combo.setCurrentText("None")
        self._feedback("Reset button controls to defaults · apply each section to send")

    def _stop_live_effect(self):
        if getattr(self, "_live_effect_active", False):
            self._live_effect_active = False
            if hasattr(self, "live_effect_timer"):
                self.live_effect_timer.stop()
            if hasattr(self, "live_effect_button"):
                self.live_effect_button.setText("Start effect")

    def toggle_live_effect(self):
        if self._live_effect_active:
            self._stop_live_effect()
            self._feedback("Live PC effect stopped")
            return
        if self.controller is None or not self.connected_slots:
            self._feedback(self.controller_error or "No controller detected", True)
            return
        self._live_effect_active = True
        self.live_effect_button.setText("Stop effect")
        self.live_effect_timer.start()
        self._feedback(f"Live effect running: {self.live_effect_mode.currentText()}")

    @staticmethod
    def _hsv_rgb(hue: float, sat: float = 1.0, val: float = 1.0) -> tuple[int, int, int]:
        r, g, b = colorsys.hsv_to_rgb(hue % 1.0, max(0.0, min(1.0, sat)), max(0.0, min(1.0, val)))
        return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))

    def _tick_live_effect(self):
        if not self._live_effect_active or self.controller is None or not self.connected_slots or self.quitting:
            self._stop_live_effect()
            return
        if self.busy or self._pending_slot is not None:
            return
        speed = self.live_effect_speed.value() / 100.0
        self._live_effect_phase = (self._live_effect_phase + 0.028 * speed) % 1.0
        p = self._live_effect_phase
        mode = self.live_effect_mode.currentText()
        if mode == "Rainbow wave":
            logo = self._hsv_rgb(p)
            left = (self._hsv_rgb(p + 0.12), self._hsv_rgb(p + 0.24), self._hsv_rgb(p + 0.36))
            right = (self._hsv_rgb(p + 0.50), self._hsv_rgb(p + 0.62), self._hsv_rgb(p + 0.74))
        elif mode == "Spectrum cycle":
            c = self._hsv_rgb(p)
            logo = c
            left = (c, c, c)
            right = (c, c, c)
        elif mode == "Breathing":
            base_r, base_g, base_b = hex_rgb(self.logo_normal.color())
            h, s, _ = colorsys.rgb_to_hsv(base_r / 255.0, base_g / 255.0, base_b / 255.0)
            v = 0.12 + 0.88 * (0.5 - 0.5 * math.cos(p * 2.0 * math.pi))
            c = self._hsv_rgb(h, s, v)
            logo = c
            left = (c, c, c)
            right = (c, c, c)
        else:
            wave = 0.5 + 0.5 * math.sin(p * 2.0 * math.pi)
            c1 = self._hsv_rgb(0.55, 1.0, wave)
            c2 = self._hsv_rgb(0.95, 1.0, 1.0 - wave)
            logo = c1
            left = (c1, c1, c1)
            right = (c2, c2, c2)
        special_active = self.logo_mode.currentText() == "Special"
        self._preview_ring_color(self.ring_previews["left"], "#%02X%02X%02X" % left[1], 0.78)
        self._preview_ring_color(self.ring_previews["right"], "#%02X%02X%02X" % right[1], 0.78)
        self._run_action(
            "Live effect frame",
            lambda: self.controller.apply_led_frame(
                logo_rgb=logo,
                special_active=special_active,
                left_ring=left,
                right_ring=right,
            ),
            quiet=True,
        )

    def show_shortcuts_dialog(self):
        lines = [
            "Ctrl+1 .. Ctrl+6   Switch pages",
            "Ctrl+K             Focus sidebar search",
            "Ctrl+R / F5        Scan controller slots",
            "Ctrl+T             Toggle dark / light theme",
            "Ctrl+W             Minimize to tray / hide",
            "Ctrl+Q             Quit application",
            "F1                 Show keyboard shortcuts",
        ]
        QMessageBox.information(self, "Keyboard shortcuts", "\n".join(lines))

    def delete_profile(self):
        name = self.profile_combo.currentText()
        if not name or name not in self.profile_data:
            return
        answer = QMessageBox.question(self, "Delete profile", f"Delete '{name}'?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            del self.profile_data[name]
            self._refresh_profile_combo()
            self._save_settings()
            self._feedback("Profile deleted")

    def run_rumble_test(self):
        left = round(self.left_rumble_slider.value() / 100 * 65535)
        right = round(self.right_rumble_slider.value() / 100 * 65535)
        duration = self.duration_spin.value()
        self._run_action("Motor test", lambda: self.controller.rumble_pulse(left, right, duration))

    def stop_motors(self):
        self._run_action("Stopping motors", lambda: self.controller.stop_rumble())

    def open_log(self):
        try:
            if not self.log_path.exists():
                self.log_path.write_text("KK3 MAX Flow log\n", encoding="utf-8")
            if sys.platform == "win32":
                os.startfile(str(self.log_path))
            else:
                from PySide6.QtGui import QDesktopServices
                from PySide6.QtCore import QUrl
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_path)))
        except Exception as exc:
            self._feedback(f"Could not open log: {exc}", True)

    def factory_reset(self):
        first = QMessageBox.warning(
            self, "Factory reset", "This clears controller settings. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.critical(
            self, "Confirm reset", "Reset the KK3 Max to factory settings?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if second == QMessageBox.StandardButton.Yes:
            self._run_action("Factory reset", lambda: self.controller.factory_reset())

    def nativeEvent(self, event_type, message):

        if sys.platform == "win32" and not self.isMaximized():
            try:
                from ctypes import wintypes
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0084:
                    pos = QCursor.pos()
                    rect = self.frameGeometry()
                    x, y = pos.x(), pos.y()
                    left = abs(x - rect.left()) <= 6
                    right = abs(x - rect.right()) <= 6
                    top = abs(y - rect.top()) <= 6
                    bottom = abs(y - rect.bottom()) <= 6
                    if left and top: return True, 13
                    if right and top: return True, 14
                    if left and bottom: return True, 16
                    if right and bottom: return True, 17
                    if left: return True, 10
                    if right: return True, 11
                    if top: return True, 12
                    if bottom: return True, 15
            except Exception:
                pass
        return super().nativeEvent(event_type, message)

def set_windows_app_user_model_id():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GuliKit.KK3MaxFlow")
    except Exception:
        pass


def main():
    set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(asset_file("app_icon.ico"))))
    load_application_fonts(app)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("GuliKit")
    app.setQuitOnLastWindowClosed(False)
    if "--tray" in sys.argv:
        window = MainWindow()
        return app.exec()
    window = MainWindow(defer_show=True)
    window.ensurePolished()
    window.center_on_screen()
    splash = StartupSplash(window.geometry(), audio_enabled=bool(window.settings.get("sound_enabled", True)))
    splash.finished.connect(lambda: _finish_splash(splash, window))
    splash.show()
    splash.raise_()
    window.setWindowOpacity(0.0)
    app.processEvents()
    window.show()
    splash.raise_()
    splash.play_audio("open")
    splash.mark_ready()
    return app.exec()


def _finish_splash(splash: StartupSplash, window: MainWindow):
    def update_handoff(progress: float):
        splash.setWindowOpacity(1.0 - progress)
        window.setWindowOpacity(progress)

    animation = FrameProgressAnimation(560, update_handoff, splash, "in_out_sine")

    def finish():
        splash._frame_driver.stop()
        splash.close()
        splash.deleteLater()
        window.setWindowOpacity(1.0)
        window.raise_()
        window.activateWindow()
        animation.deleteLater()

    animation.finished.connect(finish)
    splash._finish_animation = animation
    animation.start()

if __name__ == "__main__":
    raise SystemExit(main())
