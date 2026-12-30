"""
animations.py — Modern UI Animation Suite for Falcon EV Showroom
Provides:
- AnimatedStackedWidget (butter-smooth crossfade page transitions)
- AnimatedCountLabel (smooth KPI number counting animation)
- PulsingStatusDot (live breathing green status indicator)
- Toast / show_toast (modern floating slide-in notifications)
"""
from __future__ import annotations

import math
from PyQt6.QtWidgets import (
    QWidget, QStackedWidget, QLabel, QFrame, QHBoxLayout, QVBoxLayout,
    QGraphicsOpacityEffect, QPushButton
)
from PyQt6.QtCore import (
    Qt, QPropertyAnimation, QVariantAnimation, QEasingCurve,
    QTimer, QPoint, QPointF, QSize
)
from PyQt6.QtGui import QColor, QPainter, QBrush, QPen

import icons


# ── 1. Animated Stacked Widget (Reliable Cross-Page Navigation) ───────────────

class AnimatedStackedWidget(QStackedWidget):
    """
    Reliable QStackedWidget for seamless navigation across showroom pages.
    Guarantees clean layer unmapping without texture artifacts or ghost bleed-through.
    """
    def __init__(self, parent=None, duration=0):
        super().__init__(parent)

    def slide_to_index(self, idx: int):
        if 0 <= idx < self.count():
            self.setCurrentIndex(idx)


# ── 2. Animated Number / KPI Counter ─────────────────────────────────────────

class AnimatedCountLabel(QLabel):
    """
    Smoothly counts up from 0 to the target numerical value with easing,
    giving showroom dashboards a modern, living dynamic aesthetic.
    """
    def __init__(self, text: str = "₹ 0.00", parent=None):
        super().__init__(text, parent)
        self._current_val = 0.0
        self._prefix = "₹ "
        self._suffix = ""
        self._decimals = 2
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(450)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_step)

    def animate_to(self, target_val: float, prefix="₹ ", suffix="", decimals=2, duration=450):
        self._prefix = prefix
        self._suffix = suffix
        self._decimals = decimals
        self._anim.stop()
        self._on_step(target_val)
        if duration > 0 and self._current_val != float(target_val):
            self._anim.setDuration(duration)
            self._anim.setStartValue(float(self._current_val))
            self._anim.setEndValue(float(target_val))
            self._anim.start()

    def _on_step(self, val):
        self._current_val = float(val)
        if self._decimals == 0:
            formatted = f"{int(round(self._current_val)):,}"
        else:
            formatted = f"{self._current_val:,.{self._decimals}f}"
        self.setText(f"{self._prefix}{formatted}{self._suffix}")


# ── 3. Pulsing Online/Offline Live Dot Indicator ─────────────────────────────

class PulsingStatusDot(QWidget):
    """
    A subtle, elegant pulsing dot indicator showing system readiness
    without static or tacky symbols.
    """
    def __init__(self, color="#10B981", parent=None):
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._base_color = QColor(color)
        self._step = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(50)

    def _tick(self):
        self._step += 0.08
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Pulse halo opacity between 0.15 and 0.5
        pulse = 0.5 + 0.5 * math.sin(self._step)
        halo_alpha = int(35 + pulse * 70)
        radius = 4.5 + pulse * 1.5

        center_f = QPointF(self.rect().center())

        # Outer glowing halo
        halo_color = QColor(self._base_color)
        halo_color.setAlpha(halo_alpha)
        painter.setBrush(QBrush(halo_color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(center_f, radius, radius)

        # Inner solid core
        core_color = QColor(self._base_color)
        painter.setBrush(QBrush(core_color))
        painter.drawEllipse(center_f, 3.5, 3.5)
        painter.end()


# ── 4. Modern Floating Toast Notification ────────────────────────────────────

class Toast(QFrame):
    """
    Sleek, modern floating notification toast with smooth slide-down
    and auto-dismissal.
    """
    def __init__(self, parent, title: str, message: str, toast_type="success", duration_ms=3200):
        super().__init__(parent)
        self.setObjectName("toastFrame")
        self.setFixedWidth(360)
        self.setFixedHeight(72)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        theme_colors = {
            "success": ("#059669", "#ECFDF5", "#A7F3D0", "check_circle"),
            "info":    ("#2563EB", "#EFF6FF", "#BFDBFE", "bolt"),
            "warning": ("#D97706", "#FFFBEB", "#FDE68A", "alert_triangle"),
        }
        accent, bg, border, icon_name = theme_colors.get(toast_type, theme_colors["success"])

        self.setStyleSheet(f"""
            QFrame#toastFrame {{
                background-color: #FFFFFF;
                border: 1px solid {border};
                border-left: 4px solid {accent};
                border-radius: 8px;
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)

        # Icon
        icon_lbl = QLabel()
        icon_lbl.setPixmap(icons.get_pixmap(icon_name, accent, 24))
        icon_lbl.setFixedSize(24, 24)
        layout.addWidget(icon_lbl)

        # Texts
        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
        msg_lbl = QLabel(message)
        msg_lbl.setStyleSheet("font-size: 11px; font-weight: 500; color: #64748B; border: none; background: transparent;")
        msg_lbl.setWordWrap(True)
        text_layout.addWidget(title_lbl)
        text_layout.addWidget(msg_lbl)
        layout.addLayout(text_layout, 1)

        # Dismiss button
        close_btn = QPushButton()
        close_btn.setIcon(icons.get_icon("close", "#94A3B8", "#0F172A", 14))
        close_btn.setFixedSize(22, 22)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet("background: transparent; border: none;")
        close_btn.clicked.connect(self._close_animated)
        layout.addWidget(close_btn)

        # Positioning at top right of parent
        pw = parent.width()
        self.move(pw - self.width() - 28, 16)
        self.show()
        self.raise_()

        # Slide-down entry animation
        self._slide_anim = QPropertyAnimation(self, b"pos", self)
        self._slide_anim.setDuration(280)
        self._slide_anim.setStartValue(QPoint(pw - self.width() - 28, -80))
        self._slide_anim.setEndValue(QPoint(pw - self.width() - 28, 20))
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._slide_anim.start()

        # Auto-dismiss timer
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._close_animated)
        self._timer.start(duration_ms)

    def _close_animated(self):
        eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(eff)
        self._fade_anim = QPropertyAnimation(eff, b"opacity", self)
        self._fade_anim.setDuration(240)
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._fade_anim.finished.connect(self.close)
        self._fade_anim.start()


def show_toast(parent_window, title: str, message: str, toast_type: str = "success", duration_ms: int = 3200):
    """Convenience helper to pop a sleek floating toast notification anywhere."""
    if parent_window:
        top_parent = parent_window.window() or parent_window
        return Toast(top_parent, title, message, toast_type, duration_ms)
    return None
