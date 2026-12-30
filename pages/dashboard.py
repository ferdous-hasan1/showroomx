"""
pages/dashboard.py — Falcon EV Executive Showroom Dashboard
Clean, uncluttered automotive dealership cockpit:
- Compact Welcome Header with live date/time & 4 primary Quick Actions
- 4 Focused Executive KPI Cards (Today's Revenue, EV Stock Ready, Receivables, Payables)
- Sales & Revenue Trend Chart (62%) + Recent Activity Feed (38%)
- 4-Column Showroom Snapshot Strip (Workshop Jobs, Low Stock Alerts, Customers, Suppliers)
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QScrollArea, QSizePolicy, QGraphicsDropShadowEffect,
    QComboBox, QListView
)
from PyQt6.QtCore import (
    Qt, QTimer, QSize, QPointF, QRectF
)
from PyQt6.QtGui import (
    QFont, QColor, QPainter, QPen, QLinearGradient,
    QPainterPath, QPalette
)
import database as db
import icons
from animations import AnimatedCountLabel


def _format_time_ago(dt_str: str) -> str:
    """Format database timestamps into readable showroom times."""
    if not dt_str:
        return "Recent"
    try:
        dt = datetime.strptime(dt_str[:19], "%Y-%m-%d %H:%M:%S")
        now = datetime.now()
        diff = now - dt
        today = now.date()
        dt_date = dt.date()
        time_part = dt.strftime("%I:%M %p").lstrip("0")
        if dt_date == today:
            if diff.total_seconds() < 60:
                return "Just now"
            if diff.total_seconds() < 3600:
                return f"{int(diff.total_seconds() // 60)}m ago"
            return f"Today, {time_part}"
        if (today - dt_date).days == 1:
            return f"Yesterday, {time_part}"
        return f"{dt.strftime('%d %b')}, {time_part}"
    except Exception:
        return dt_str[:16]


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Clean Top Header Bar (Greeting + Quick Actions)
# ═══════════════════════════════════════════════════════════════════════════════

class DashboardHeaderBar(QFrame):
    """Compact executive header with live greeting, date/time, and 4 primary actions."""

    def __init__(self, on_navigate, parent=None):
        super().__init__(parent)
        self._on_navigate = on_navigate
        self.setObjectName("dashHeaderBar")
        self.setStyleSheet("""
            QFrame#dashHeaderBar {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
            }
        """)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 14)
        lay.setSpacing(12)

        # Left: Greeting + Date/Company Subtitle
        left = QVBoxLayout()
        left.setSpacing(3)
        left.setContentsMargins(0, 0, 0, 0)

        self._greet_lbl = QLabel("Showroom Overview")
        self._greet_lbl.setStyleSheet(
            "font-size: 19px; font-weight: 800; color: #0F172A; "
            "letter-spacing: -0.3px; border: none; background: transparent;"
        )
        left.addWidget(self._greet_lbl)

        self._sub_lbl = QLabel()
        self._sub_lbl.setStyleSheet(
            "font-size: 12px; font-weight: 500; color: #64748B; "
            "border: none; background: transparent;"
        )
        left.addWidget(self._sub_lbl)
        lay.addLayout(left, 1)

        # Right: 4 Clean Quick Actions (No emojis, crisp SVG icons)
        actions = [
            ("New Sale (POS)", "shopping_bag", "pos", True),
            ("Purchase Bill", "receipt", "purchase bills", False),
            ("Service Job", "wrench", "service", False),
            ("Reports", "bar_chart", "reports", False),
        ]

        for label, icon_name, target_page, is_primary in actions:
            btn = QPushButton(f"  {label}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(34)
            if is_primary:
                btn.setIcon(icons.get_icon(icon_name, "#FFFFFF", "#FFFFFF", 14))
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #059669; color: #FFFFFF; border: none;
                        border-radius: 7px; padding: 0 15px; min-height: 0px;
                        font-size: 12px; font-weight: 700;
                    }
                    QPushButton:hover { background-color: #047857; }
                """)
            else:
                btn.setIcon(icons.get_icon(icon_name, "#334155", "#0F172A", 14))
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #F8FAFC; color: #1E293B; border: 1px solid #CBD5E1;
                        border-radius: 7px; padding: 0 13px; min-height: 0px;
                        font-size: 12px; font-weight: 600;
                    }
                    QPushButton:hover {
                        background-color: #F1F5F9; border-color: #94A3B8; color: #0F172A;
                    }
                """)
            btn.setIconSize(QSize(14, 14))
            btn.setMinimumWidth(btn.sizeHint().width())
            btn.clicked.connect(lambda _, p=target_page: self._on_navigate(p))
            lay.addWidget(btn)

        self._company_name = "FALCON EV MOTORS"
        self._tick()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(30000)

    def set_company_name(self, name: str):
        if name:
            self._company_name = name
            self._tick()

    def _tick(self):
        now = datetime.now()
        h = now.hour
        greeting = "Good Morning" if h < 12 else ("Good Afternoon" if h < 17 else "Good Evening")
        self._greet_lbl.setText(f"{greeting} — {self._company_name}")
        time_str = now.strftime("%I:%M %p").lstrip("0")
        self._sub_lbl.setText(f"{now.strftime('%A, %d %b %Y')}  ·  {time_str}")


# ═══════════════════════════════════════════════════════════════════════════════
# 2. Clean Executive KPI Card
# ═══════════════════════════════════════════════════════════════════════════════

class KPICard(QFrame):
    """Focused KPI card with icon badge, large metric value, and 1-click navigation."""

    def __init__(self, label: str, accent: str = "#059669",
                 icon_name: str = "rupee", on_click=None, parent=None):
        super().__init__(parent)
        self._accent = accent
        self._on_click = on_click
        self.setObjectName("kpiCard")
        self.setFixedHeight(104)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._base_ss = """
            QFrame#kpiCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
            }
        """
        self._hover_ss = f"""
            QFrame#kpiCard {{
                background-color: #FFFFFF;
                border: 1.5px solid {accent};
                border-radius: 12px;
            }}
        """
        self.setStyleSheet(self._base_ss)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(10.0)
        shadow.setColor(QColor(15, 23, 42, 10))
        shadow.setOffset(0.0, 2.0)
        self.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(4)

        # Top row: Title + Soft Icon Pill
        top = QHBoxLayout()
        top.setSpacing(8)

        lbl = QLabel(label)
        lbl.setStyleSheet(
            "font-size: 11.5px; font-weight: 700; color: #64748B; "
            "border: none; background: transparent;"
        )
        top.addWidget(lbl, 1)

        ic_box = QFrame()
        ic_box.setFixedSize(28, 28)
        ic_box.setStyleSheet(
            f"background-color: {accent}15; border: none; border-radius: 7px;"
        )
        ic_lay = QHBoxLayout(ic_box)
        ic_lay.setContentsMargins(0, 0, 0, 0)
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, accent, 14))
        ic.setStyleSheet("border: none; background: transparent;")
        ic_lay.addWidget(ic, alignment=Qt.AlignmentFlag.AlignCenter)
        top.addWidget(ic_box)
        lay.addLayout(top)

        # Value
        self._val = AnimatedCountLabel("—")
        self._val.setStyleSheet(
            "font-size: 22px; font-weight: 800; color: #0F172A; "
            "letter-spacing: -0.4px; border: none; background: transparent;"
        )
        lay.addWidget(self._val)

        # Subtitle
        bot = QHBoxLayout()
        bot.setSpacing(6)
        self._sub = QLabel("")
        self._sub.setStyleSheet(
            "font-size: 11px; font-weight: 500; color: #64748B; "
            "border: none; background: transparent;"
        )
        bot.addWidget(self._sub, 1)

        arrow = QLabel("View →")
        arrow.setStyleSheet(
            f"font-size: 10.5px; font-weight: 700; color: {accent}; "
            "border: none; background: transparent;"
        )
        bot.addWidget(arrow)
        lay.addLayout(bot)

    def mousePressEvent(self, event):
        if self._on_click:
            self._on_click()
        if event is not None:
            super().mousePressEvent(event)

    def enterEvent(self, event):
        self.setStyleSheet(self._hover_ss)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.setStyleSheet(self._base_ss)
        super().leaveEvent(event)

    def animate_to(self, target_val: float, prefix="₹ ", suffix="", decimals=2):
        self._val.animate_to(target_val, prefix=prefix, suffix=suffix, decimals=decimals)

    def set_sub(self, text: str):
        self._sub.setText(text)


# ═══════════════════════════════════════════════════════════════════════════════
# 3. Sales & Revenue Trend Chart Card
# ═══════════════════════════════════════════════════════════════════════════════

class _TrendChartCanvas(QWidget):
    """Renders dotted horizontal gridlines, gradient bars, and smooth trend line."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(205)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._view_mode = "Revenue"
        self._months: list[str] = ["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        self._revenue_data: list[float] = [0.0] * 6
        self._units_data: list[int] = [0] * 6

    def set_data(self, months: list[str], revenue: list[float], units: list[int]):
        self._months = months
        self._revenue_data = revenue
        self._units_data = units
        self.update()

    def set_view_mode(self, mode: str):
        self._view_mode = mode
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()

        left_margin = 68
        right_margin = 16
        top_margin = 16
        bottom_margin = 30
        chart_w = max(10, w - left_margin - right_margin)
        chart_h = max(10, h - top_margin - bottom_margin)

        y_steps = 4
        if self._view_mode == "Revenue":
            max_in_data = max(self._revenue_data) if self._revenue_data else 0.0
            max_val = max(100_000.0, max_in_data * 1.2)
        else:
            max_in_data = max(self._units_data) if self._units_data else 0
            max_val = max(10.0, float(max_in_data) * 1.25)

        axis_font = QFont()
        axis_font.setPointSize(9)
        painter.setFont(axis_font)

        for i in range(y_steps + 1):
            ratio = i / y_steps
            y = int(top_margin + (1.0 - ratio) * chart_h)

            painter.setPen(QPen(QColor(226, 232, 240), 1.0, Qt.PenStyle.DotLine))
            painter.drawLine(left_margin, y, int(w - right_margin), y)

            painter.setPen(QColor(100, 116, 139))
            if self._view_mode == "Revenue":
                val = ratio * max_val
                if val >= 100_000:
                    label_str = f"₹ {val / 100_000:.1f}L"
                elif val >= 1_000:
                    label_str = f"₹ {val / 1_000:.0f}k"
                elif val > 0:
                    label_str = f"₹ {val:.0f}"
                else:
                    label_str = "₹ 0"
            else:
                val = int(round(ratio * max_val))
                label_str = f"{val}"
            painter.drawText(
                QRectF(0, y - 8, left_margin - 8, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                label_str,
            )

        n = len(self._months)
        if n == 0:
            painter.end()
            return

        col_w = chart_w / n
        bar_w = min(34.0, col_w * 0.42)
        spline_points: list[QPointF] = []
        active_data = self._revenue_data if self._view_mode == "Revenue" else [float(u) for u in self._units_data]

        x_font = QFont()
        x_font.setPointSize(9)
        x_font.setWeight(QFont.Weight.DemiBold)

        for i, month in enumerate(self._months):
            cx = left_margin + i * col_w + col_w / 2.0
            bx = cx - bar_w / 2.0

            val = active_data[i] if i < len(active_data) else 0.0
            if val > 0 and max_val > 0:
                bar_h = max(4.0, min(1.0, val / max_val) * chart_h)
                by = top_margin + chart_h - bar_h
                bar_rect = QRectF(bx, by, bar_w, bar_h)
                bar_path = QPainterPath()
                bar_path.addRoundedRect(bar_rect, 5.0, 5.0)
                grad = QLinearGradient(bx, by, bx, by + bar_h)
                grad.setColorAt(0.0, QColor(52, 211, 153))
                grad.setColorAt(1.0, QColor(5, 150, 105))
                painter.fillPath(bar_path, grad)
                spline_points.append(QPointF(cx, by))
            else:
                spline_points.append(QPointF(cx, top_margin + chart_h))

            painter.setFont(x_font)
            painter.setPen(QColor(100, 116, 139))
            painter.drawText(
                QRectF(cx - 28, h - bottom_margin + 6, 56, 18),
                Qt.AlignmentFlag.AlignCenter,
                month,
            )

        if len(spline_points) > 1:
            spline_path = QPainterPath()
            spline_path.moveTo(spline_points[0])
            for i in range(len(spline_points) - 1):
                p0, p1 = spline_points[i], spline_points[i + 1]
                dx = (p1.x() - p0.x()) * 0.45
                spline_path.cubicTo(p0.x() + dx, p0.y(), p1.x() - dx, p1.y(), p1.x(), p1.y())

            painter.setPen(QPen(QColor(6, 95, 70), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(spline_path)

            for pt in spline_points:
                painter.setPen(QPen(QColor(6, 95, 70), 1.8))
                painter.setBrush(QColor(255, 255, 255))
                painter.drawEllipse(pt, 3.5, 3.5)

        painter.end()


class SalesRevenueTrendCard(QFrame):
    """Interactive Sales & Revenue Trend Card with live DB metrics."""

    def __init__(self, on_open_reports=None, parent=None):
        super().__init__(parent)
        self._on_open_reports = on_open_reports
        self.setObjectName("trendCard")
        self.setStyleSheet("""
            QFrame#trendCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
            }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        # Header
        hb = QHBoxLayout()
        hb.setSpacing(8)

        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("trending_up", "#059669", 16))
        ic.setStyleSheet("border: none; background: transparent;")
        hb.addWidget(ic)

        title = QLabel("Sales & Revenue Trend")
        title.setStyleSheet(
            "font-size: 14px; font-weight: 800; color: #0F172A; "
            "border: none; background: transparent;"
        )
        hb.addWidget(title)
        hb.addStretch()

        # Segmented Pill: [ Revenue | Units Sold ]
        seg_frame = QFrame()
        seg_frame.setObjectName("trendSeg")
        seg_frame.setFixedHeight(28)
        seg_frame.setStyleSheet("""
            QFrame#trendSeg {
                background-color: #F1F5F9;
                border: 1px solid #E2E8F0;
                border-radius: 14px;
            }
        """)
        s_lay = QHBoxLayout(seg_frame)
        s_lay.setContentsMargins(2, 2, 2, 2)
        s_lay.setSpacing(2)

        self._btn_rev = QPushButton("Revenue")
        self._btn_units = QPushButton("Units Sold")
        for b in (self._btn_rev, self._btn_units):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(22)
        self._btn_rev.clicked.connect(self._toggle_rev)
        self._btn_units.clicked.connect(self._toggle_units)
        s_lay.addWidget(self._btn_rev)
        s_lay.addWidget(self._btn_units)
        self._update_toggle_styles("Revenue")
        hb.addWidget(seg_frame)

        # Timeframe Dropdown with clean arrow & readable popup
        arrow_svg = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "chevron_down.svg",
        ).replace("\\", "/")
        self._timeframe_combo = QComboBox()
        self._timeframe_combo.setFixedHeight(28)
        self._timeframe_combo.setFixedWidth(128)
        self._timeframe_combo.addItems(["Last 6 Months", "Last 30 Days", "This Year"])
        self._timeframe_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._timeframe_combo.setStyleSheet(f"""
            QComboBox {{
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 14px;
                padding: 0px 24px 0px 10px;
                min-height: 0px;
                color: #0F172A;
                font-size: 11px;
                font-weight: 600;
            }}
            QComboBox:hover {{ border-color: #059669; }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border: none;
            }}
            QComboBox::down-arrow {{
                image: url("{arrow_svg}");
                width: 10px;
                height: 10px;
            }}
        """)
        lv = QListView(self._timeframe_combo)
        pal = lv.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#0F172A"))
        lv.setPalette(pal)
        self._timeframe_combo.setView(lv)
        self._timeframe_combo.currentIndexChanged.connect(lambda: self.refresh_data())
        hb.addWidget(self._timeframe_combo)

        if on_open_reports:
            rep_btn = QPushButton("Reports →")
            rep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rep_btn.setStyleSheet("""
                QPushButton {
                    background: transparent; border: none; color: #059669;
                    font-size: 11.5px; font-weight: 700; padding: 0 4px; min-height: 0px;
                }
                QPushButton:hover { color: #047857; text-decoration: underline; }
            """)
            rep_btn.clicked.connect(on_open_reports)
            hb.addWidget(rep_btn)

        lay.addLayout(hb)

        self._canvas = _TrendChartCanvas()
        lay.addWidget(self._canvas, 1)

        # Compact legend
        leg = QHBoxLayout()
        leg.setSpacing(18)
        leg.setAlignment(Qt.AlignmentFlag.AlignCenter)

        for color_code, label_txt, hollow in [
            ("#10B981", "Bar Value", False),
            ("#065F46", "Trend Curve", True),
        ]:
            item_w = QWidget()
            item_w.setStyleSheet("background: transparent;")
            wl = QHBoxLayout(item_w)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setSpacing(5)
            dot = QFrame()
            dot.setFixedSize(9, 9)
            dot.setStyleSheet(
                f"background: transparent; border: 1.8px solid {color_code}; border-radius: 4px;"
                if hollow else f"background: {color_code}; border: none; border-radius: 4px;"
            )
            wl.addWidget(dot, alignment=Qt.AlignmentFlag.AlignVCenter)
            lbl = QLabel(label_txt)
            lbl.setStyleSheet(
                "color: #64748B; font-size: 10.5px; font-weight: 600; "
                "border: none; background: transparent;"
            )
            wl.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignVCenter)
            leg.addWidget(item_w)

        lay.addLayout(leg)
        self.refresh_data()

    def _update_toggle_styles(self, active: str):
        active_css = """
            QPushButton {
                background-color: #059669; color: #FFFFFF; font-size: 10.5px;
                font-weight: 700; border: none; border-radius: 11px; padding: 0 10px; min-height: 0px;
            }
        """
        idle_css = """
            QPushButton {
                background-color: transparent; color: #64748B; font-size: 10.5px;
                font-weight: 600; border: none; border-radius: 11px; padding: 0 10px; min-height: 0px;
            }
            QPushButton:hover { color: #0F172A; }
        """
        self._btn_rev.setStyleSheet(active_css if active == "Revenue" else idle_css)
        self._btn_units.setStyleSheet(active_css if active == "Units Sold" else idle_css)
        for b in (self._btn_rev, self._btn_units):
            b.setMinimumWidth(b.sizeHint().width() + 4)

    def _toggle_rev(self):
        self._update_toggle_styles("Revenue")
        self._canvas.set_view_mode("Revenue")

    def _toggle_units(self):
        self._update_toggle_styles("Units Sold")
        self._canvas.set_view_mode("Units Sold")

    def refresh_data(self):
        tf = self._timeframe_combo.currentText()
        today = datetime.now()
        months, revs, units = [], [], []

        try:
            if tf == "Last 30 Days":
                for i in range(5, -1, -1):
                    start = today - timedelta(days=(i + 1) * 5)
                    end = today - timedelta(days=i * 5)
                    months.append(start.strftime("%d %b"))
                    r = db.fetchone(
                        "SELECT COALESCE(SUM(total), 0) as s, COUNT(*) as c FROM invoices "
                        "WHERE status != 'CANCELLED' AND DATE(created_at) BETWEEN ? AND ?",
                        (start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")),
                    )
                    revs.append(float(r["s"] or 0))
                    units.append(int(r["c"] or 0))
            elif tf == "This Year":
                y = today.year
                for m in range(1, 13):
                    ym = f"{y:04d}-{m:02d}"
                    months.append(datetime(y, m, 1).strftime("%b"))
                    r = db.fetchone(
                        "SELECT COALESCE(SUM(total), 0) as s, COUNT(*) as c FROM invoices "
                        "WHERE status != 'CANCELLED' AND strftime('%Y-%m', created_at) = ?",
                        (ym,),
                    )
                    revs.append(float(r["s"] or 0))
                    units.append(int(r["c"] or 0))
            else:
                for i in range(5, -1, -1):
                    m = today.month - i
                    y = today.year
                    while m <= 0:
                        m += 12
                        y -= 1
                    ym = f"{y:04d}-{m:02d}"
                    months.append(datetime(y, m, 1).strftime("%b"))
                    r = db.fetchone(
                        "SELECT COALESCE(SUM(total), 0) as s, COUNT(*) as c FROM invoices "
                        "WHERE status != 'CANCELLED' AND strftime('%Y-%m', created_at) = ?",
                        (ym,),
                    )
                    revs.append(float(r["s"] or 0))
                    units.append(int(r["c"] or 0))

            self._canvas.set_data(months, revs, units)
        except Exception as e:
            print("Trend query warning:", e)


# ═══════════════════════════════════════════════════════════════════════════════
# 4. Recent Activity Feed Card
# ═══════════════════════════════════════════════════════════════════════════════

class RecentActivityCard(QFrame):
    """Scannable activity feed showing latest invoices, service jobs, and stock moves."""

    def __init__(self, on_navigate=None, parent=None):
        super().__init__(parent)
        self._on_navigate = on_navigate
        self.setObjectName("actCard")
        self.setStyleSheet("""
            QFrame#actCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
            }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        hb = QHBoxLayout()
        hb.setSpacing(8)

        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("activity", "#059669", 16))
        ic.setStyleSheet("border: none; background: transparent;")
        hb.addWidget(ic)

        title = QLabel("Recent Activity")
        title.setStyleSheet(
            "font-size: 14px; font-weight: 800; color: #0F172A; "
            "border: none; background: transparent;"
        )
        hb.addWidget(title)
        hb.addStretch()

        view_all = QPushButton("All Invoices →")
        view_all.setCursor(Qt.CursorShape.PointingHandCursor)
        view_all.setStyleSheet("""
            QPushButton {
                background: transparent; border: none; color: #059669;
                font-size: 11.5px; font-weight: 700; min-height: 0px; padding: 0px;
            }
            QPushButton:hover { color: #047857; text-decoration: underline; }
        """)
        if on_navigate:
            view_all.clicked.connect(lambda: on_navigate("invoices"))
        hb.addWidget(view_all)
        lay.addLayout(hb)

        self._rows_container = QVBoxLayout()
        self._rows_container.setSpacing(8)
        lay.addLayout(self._rows_container)
        lay.addStretch()

        self._render_rows()

    def refresh(self):
        self._render_rows()

    def _render_rows(self):
        while self._rows_container.count():
            item = self._rows_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        added = 0

        inv_rows = db.fetchall(
            """SELECT i.id, i.invoice_no, i.total, i.status, i.created_at,
                      COALESCE(c.name, 'Walk-in Customer') as cname
               FROM invoices i
               LEFT JOIN customers c ON c.id = i.customer_id
               ORDER BY i.id DESC LIMIT 2"""
        )
        for inv in inv_rows:
            st = str(inv["status"] or "PAID").upper()
            if st == "PAID":
                badge = ("Paid", "#ECFDF5", "#059669", "#A7F3D0")
            elif "PARTIAL" in st:
                badge = ("Partial", "#EFF6FF", "#2563EB", "#BFDBFE")
            elif st == "CANCELLED":
                badge = ("Cancelled", "#FEF2F2", "#DC2626", "#FECACA")
            else:
                badge = ("Unpaid", "#FFFBEB", "#D97706", "#FDE68A")

            title = f"Invoice #{inv['invoice_no']}"
            sub = f"{inv['cname']} · ₹ {float(inv['total'] or 0):,.0f}"
            self._rows_container.addWidget(
                self._make_row("invoices", title, sub, badge, _format_time_ago(inv.get("created_at")), "invoices")
            )
            added += 1

        jc_row = db.fetchone(
            """SELECT id, job_card_no, customer_name, vehicle_model, reg_number, status, created_at
               FROM job_cards ORDER BY id DESC LIMIT 1"""
        )
        if jc_row:
            st = str(jc_row["status"] or "OPEN").upper()
            badge_map = {
                "COMPLETED": ("Completed", "#ECFDF5", "#059669", "#A7F3D0"),
                "IN_PROGRESS": ("In Progress", "#EFF6FF", "#2563EB", "#BFDBFE"),
                "WAITING_FOR_PARTS": ("Parts Wait", "#F5F3FF", "#7C3AED", "#DDD6FE"),
                "DELIVERED": ("Delivered", "#F0FDF4", "#16A34A", "#BBF7D0"),
            }
            badge = badge_map.get(st, ("Open", "#FFFBEB", "#D97706", "#FDE68A"))
            reg_info = f" · {jc_row['reg_number']}" if jc_row.get("reg_number") else ""
            jc_sub = f"{jc_row.get('customer_name', 'Customer')} ({jc_row.get('vehicle_model', 'EV')}{reg_info})"
            self._rows_container.addWidget(
                self._make_row("wrench", f"Job Card #{jc_row['job_card_no']}", jc_sub, badge, _format_time_ago(jc_row.get("created_at")), "service")
            )
            added += 1

        sm_row = db.fetchone(
            """SELECT sm.id, sm.movement_type, sm.qty, sm.created_at, p.name
               FROM stock_movements sm
               JOIN products p ON p.id = sm.product_id
               ORDER BY sm.id DESC LIMIT 1"""
        )
        if sm_row:
            mtype = str(sm_row["movement_type"] or "SALE").upper()
            if mtype in ("IN", "PURCHASE"):
                badge = ("Intake", "#EFF6FF", "#2563EB", "#BFDBFE")
            elif mtype == "RETURN":
                badge = ("Return", "#FFFBEB", "#D97706", "#FDE68A")
            elif mtype == "OUT":
                badge = ("Out", "#FEF2F2", "#DC2626", "#FECACA")
            else:
                badge = ("Sold", "#ECFDF5", "#059669", "#A7F3D0")

            self._rows_container.addWidget(
                self._make_row(
                    "inventory",
                    f"Stock ({mtype.title()})",
                    f"{sm_row['name']} · {int(sm_row['qty'])} unit(s)",
                    badge,
                    _format_time_ago(sm_row.get("created_at")),
                    "inventory",
                )
            )
            added += 1

        if added == 0:
            empty = QLabel("No recent transactions yet.\nCreate a Purchase Bill or POS Sale to get started.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("font-size: 12px; color: #94A3B8; padding: 28px 12px; border: none; background: transparent;")
            self._rows_container.addWidget(empty)

    def _make_row(self, icon_name: str, title: str, subtitle: str,
                  badge_tuple: tuple[str, str, str, str], time_str: str,
                  target_page: str = "invoices") -> QWidget:
        row = QFrame()
        row.setObjectName("actRow")
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        row.setStyleSheet("""
            QFrame#actRow {
                background-color: #F8FAFC;
                border: 1px solid #F1F5F9;
                border-radius: 9px;
            }
            QFrame#actRow:hover {
                background-color: #F0FDF4;
                border: 1px solid #A7F3D0;
            }
        """)
        if self._on_navigate:
            row.mousePressEvent = lambda e=None, p=target_page: self._on_navigate(p)

        rl = QHBoxLayout(row)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(10)

        ib = QFrame()
        ib.setFixedSize(30, 30)
        ib.setStyleSheet("background-color: #ECFDF5; border: 1px solid #A7F3D0; border-radius: 7px;")
        il = QHBoxLayout(ib)
        il.setContentsMargins(0, 0, 0, 0)
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, "#059669", 14))
        ic.setStyleSheet("border: none; background: transparent;")
        il.addWidget(ic, alignment=Qt.AlignmentFlag.AlignCenter)
        rl.addWidget(ib)

        tb = QVBoxLayout()
        tb.setSpacing(1)
        tb.setContentsMargins(0, 0, 0, 0)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
        tb.addWidget(t_lbl)

        s_lbl = QLabel(subtitle)
        s_lbl.setStyleSheet("font-size: 10.5px; font-weight: 500; color: #64748B; border: none; background: transparent;")
        tb.addWidget(s_lbl)
        rl.addLayout(tb, 1)

        rb = QVBoxLayout()
        rb.setSpacing(2)
        rb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        badge_txt, bg, fg, border = badge_tuple
        badge = QLabel(badge_txt)
        badge.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
            "border-radius: 4px; font-size: 9.5px; font-weight: 700; padding: 1px 6px;"
        )
        rb.addWidget(badge, alignment=Qt.AlignmentFlag.AlignRight)

        tm = QLabel(time_str)
        tm.setStyleSheet("font-size: 9.5px; font-weight: 500; color: #94A3B8; border: none; background: transparent;")
        rb.addWidget(tm, alignment=Qt.AlignmentFlag.AlignRight)
        rl.addLayout(rb)

        return row


# ═══════════════════════════════════════════════════════════════════════════════
# 5. Clean 4-Column Showroom Snapshot Strip
# ═══════════════════════════════════════════════════════════════════════════════

class ShowroomSnapshotStrip(QFrame):
    """Single clean footer strip for Workshop Jobs, Low Stock Alerts, Customers & Suppliers."""

    def __init__(self, on_navigate=None, parent=None):
        super().__init__(parent)
        self._on_navigate = on_navigate
        self.setObjectName("snapshotStrip")
        self.setFixedHeight(74)
        self.setStyleSheet("""
            QFrame#snapshotStrip {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
            }
        """)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(8)

        self._items: dict[str, tuple[QLabel, QLabel]] = {}
        cols = [
            ("jobs", "Active Workshop Jobs", "0", "Workshop →", "wrench", "#D97706", "service"),
            ("alerts", "Low Stock Alerts", "0", "Inventory →", "alert_triangle", "#EF4444", "inventory"),
            ("customers", "Total Customers", "0", "Directory →", "customers", "#059669", "customers"),
            ("suppliers", "Total Suppliers", "0", "Directory →", "suppliers", "#2563EB", "suppliers"),
        ]

        for i, (key, title, init_val, hint, icon_name, accent, target) in enumerate(cols):
            if i > 0:
                div = QFrame()
                div.setFixedWidth(1)
                div.setStyleSheet("background-color: #E2E8F0; border: none;")
                lay.addWidget(div)

            val_lbl, hint_lbl, col_w = self._make_col(icon_name, accent, title, init_val, hint, target)
            self._items[key] = (val_lbl, hint_lbl)
            lay.addWidget(col_w, 1)

    def _make_col(self, icon_name: str, accent: str, title: str,
                  initial_val: str, hint_txt: str, target_page: str):
        col_frame = QFrame()
        col_frame.setObjectName("snapCol")
        col_frame.setCursor(Qt.CursorShape.PointingHandCursor)
        col_frame.setStyleSheet("""
            QFrame#snapCol { background: transparent; border: none; border-radius: 8px; }
            QFrame#snapCol:hover { background-color: #F8FAFC; }
        """)
        if self._on_navigate:
            col_frame.mousePressEvent = lambda e=None, p=target_page: self._on_navigate(p)

        hl = QHBoxLayout(col_frame)
        hl.setContentsMargins(10, 4, 10, 4)
        hl.setSpacing(10)

        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, accent, 18))
        ic.setStyleSheet("border: none; background: transparent;")
        hl.addWidget(ic)

        vb = QVBoxLayout()
        vb.setSpacing(1)
        vb.setContentsMargins(0, 0, 0, 0)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 10.5px; font-weight: 600; color: #64748B; border: none; background: transparent;")
        vb.addWidget(t_lbl)

        vr = QHBoxLayout()
        vr.setSpacing(6)
        val_lbl = QLabel(initial_val)
        val_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        vr.addWidget(val_lbl)

        hint_lbl = QLabel(hint_txt)
        hint_lbl.setStyleSheet(
            f"background-color: {accent}15; color: {accent}; font-size: 9.5px; "
            "font-weight: 700; border-radius: 4px; padding: 1px 6px; border: none;"
        )
        vr.addWidget(hint_lbl)
        vr.addStretch()
        vb.addLayout(vr)

        hl.addLayout(vb, 1)
        return val_lbl, hint_lbl, col_frame

    def update_values(self, jobs: int, alerts: int, customers: int, suppliers: int):
        self._items["jobs"][0].setText(f"{jobs:,}")
        self._items["alerts"][0].setText(f"{alerts:,}")
        alert_col = "#DC2626" if alerts > 0 else "#059669"
        self._items["alerts"][0].setStyleSheet(
            f"font-size: 17px; font-weight: 800; color: {alert_col}; border: none; background: transparent;"
        )
        self._items["customers"][0].setText(f"{customers:,}")
        self._items["suppliers"][0].setText(f"{suppliers:,}")


# ═══════════════════════════════════════════════════════════════════════════════
# 6. Main Dashboard Page Shell
# ═══════════════════════════════════════════════════════════════════════════════

class DashboardPage(QWidget):
    """Falcon EV Executive Dashboard — Clean, Spacious & Action-Focused."""

    def __init__(self, parent_win=None):
        super().__init__(parent_win)
        self._parent_win = parent_win

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: #F8FAFC; border: none; }")

        body = QWidget()
        body.setStyleSheet("background: #F8FAFC;")
        root = QVBoxLayout(body)
        root.setContentsMargins(24, 16, 24, 18)
        root.setSpacing(14)

        # ── 1. Compact Executive Header + Quick Actions ───────────────────────
        self._header_bar = DashboardHeaderBar(on_navigate=self._navigate)
        root.addWidget(self._header_bar)

        # ── 2. 4 Clean Executive KPI Cards ────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(14)

        self._cards: dict[str, KPICard] = {}
        card_defs = [
            ("revenue_today", "Today's Revenue", "#059669", "rupee", lambda: self._navigate("invoices")),
            ("ev_stock", "EV Units in Stock", "#7C3AED", "scooter", lambda: self._navigate("vehicles")),
            ("receivable", "Customer Receivables", "#D97706", "coins", lambda: self._navigate("invoices")),
            ("payable", "Supplier Payables", "#2563EB", "bank", lambda: self._navigate("suppliers")),
        ]
        for key, label, accent, icon_name, click_fn in card_defs:
            card = KPICard(label, accent, icon_name, on_click=click_fn)
            kpi_row.addWidget(card)
            self._cards[key] = card

        kpi_wrap = QWidget()
        kpi_wrap.setStyleSheet("background: transparent;")
        kpi_wrap.setLayout(kpi_row)
        root.addWidget(kpi_wrap)

        # ── 3. Middle Row: Sales Trend (62%) + Recent Activity (38%) ──────────
        mid_row = QHBoxLayout()
        mid_row.setSpacing(14)

        self._trend_card = SalesRevenueTrendCard(on_open_reports=lambda: self._navigate("reports"))
        mid_row.addWidget(self._trend_card, 62)

        self._activity_card = RecentActivityCard(on_navigate=self._navigate)
        mid_row.addWidget(self._activity_card, 38)

        mid_wrap = QWidget()
        mid_wrap.setStyleSheet("background: transparent;")
        mid_wrap.setLayout(mid_row)
        root.addWidget(mid_wrap, 1)

        # ── 4. Clean 4-Column Showroom Snapshot Strip ─────────────────────────
        self._snapshot_strip = ShowroomSnapshotStrip(on_navigate=self._navigate)
        root.addWidget(self._snapshot_strip)

        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def _navigate(self, page_name: str):
        if self._parent_win and hasattr(self._parent_win, "go_to_page"):
            self._parent_win.go_to_page(page_name)

    def _refresh(self):
        try:
            today = datetime.now().strftime("%Y-%m-%d")

            cfg = db.get_company_settings()
            self._header_bar.set_company_name(cfg.get("company_name", "FALCON EV MOTORS"))

            # 1. Today's Revenue & Bills
            r = db.fetchone(
                "SELECT COALESCE(SUM(total), 0) as s, COUNT(*) as c "
                "FROM invoices WHERE status != 'CANCELLED' AND DATE(created_at)=?",
                (today,),
            )
            rev_today = float(r["s"] or 0)
            bills_today = int(r["c"] or 0)
            self._cards["revenue_today"].animate_to(rev_today, prefix="₹ ", decimals=0)
            self._cards["revenue_today"].set_sub(f"{bills_today} bill{'s' if bills_today != 1 else ''} today")

            # 2. EV Units in Stock
            r_ev = db.fetchone(
                "SELECT COALESCE(SUM(p.stock_qty), 0) as s, COUNT(DISTINCT p.id) as models FROM products p "
                "JOIN categories c ON p.category_id=c.id "
                "WHERE c.type='scooter' AND COALESCE(p.is_archived, 0)=0"
            )
            ev_cnt = int(r_ev["s"] or 0) if r_ev else 0
            model_cnt = int(r_ev["models"] or 0) if r_ev else 0
            self._cards["ev_stock"].animate_to(float(ev_cnt), prefix="", decimals=0)
            self._cards["ev_stock"].set_sub(f"{model_cnt} model{'s' if model_cnt != 1 else ''} ready")

            # 3. Customer Receivables & Supplier Payables
            r_rec = db.fetchone(
                "SELECT COALESCE(SUM(total - paid_amount), 0) as s FROM invoices "
                "WHERE status != 'CANCELLED' AND status != 'Paid'"
            )
            rec_val = float(r_rec["s"] or 0) if r_rec else 0.0
            self._cards["receivable"].animate_to(rec_val, prefix="₹ ", decimals=0)
            self._cards["receivable"].set_sub("Pending customer dues")

            active_sups = db.fetchall("SELECT id FROM suppliers WHERE COALESCE(is_archived, 0)=0")
            pay_val = sum(db.get_supplier_financial_summary(s["id"])["outstanding_payable"] for s in active_sups)
            self._cards["payable"].animate_to(pay_val, prefix="₹ ", decimals=0)
            self._cards["payable"].set_sub("Pending supplier bills")

            # 4. Snapshot Strip
            r_jc = db.fetchone(
                "SELECT COUNT(*) as c FROM job_cards "
                "WHERE status IN ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_PARTS')"
            )
            active_jc = int(r_jc["c"] or 0) if r_jc else 0

            r_alert = db.fetchone(
                "SELECT COUNT(*) as c FROM products "
                "WHERE stock_qty <= low_stock_alert AND stock_qty >= 0 AND COALESCE(is_archived, 0)=0"
            )
            alerts_cnt = int(r_alert["c"] or 0) if r_alert else 0

            r_cust = db.fetchone("SELECT COUNT(*) as c FROM customers WHERE COALESCE(is_archived, 0)=0")
            cust_cnt = int(r_cust["c"] or 0) if r_cust else 0
            supp_cnt = len(active_sups)

            self._snapshot_strip.update_values(active_jc, alerts_cnt, cust_cnt, supp_cnt)

            # 5. Trend Chart & Recent Activity
            self._trend_card.refresh_data()
            self._activity_card.refresh()

        except Exception as e:
            print("Dashboard refresh warning:", e)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
