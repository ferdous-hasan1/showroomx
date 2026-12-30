"""
pages/reports.py — Comprehensive Sales Analytics, Stock Valuation & Financial Reports
Clean, uncluttered executive design with contextual KPI intelligence, streamlined 4-section
navigation, dynamic date filters, and full-height drilldown ledgers.
"""
import os
import csv
from datetime import datetime, date, timedelta
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
    QDateEdit, QCalendarWidget, QFrame, QFileDialog, QMessageBox, QTabWidget,
    QAbstractItemView, QLineEdit, QDialog, QDoubleSpinBox, QStackedWidget,
    QButtonGroup
)
from PyQt6.QtCore import Qt, QDate, QPointF, QEvent
from PyQt6.QtGui import QFont, QColor, QMouseEvent

import database as db
import icons
from animations import show_toast
from error_utils import show_friendly_error


class MetricCard(QFrame):
    """Modern executive KPI card with primary metric, icon & contextual sub-metric."""
    def __init__(self, label: str = "", accent: str = "#059669", icon_name: str = None, parent=None):
        super().__init__(parent)
        self._accent = accent
        self._icon_name = icon_name
        self.setMinimumHeight(76)
        self.setMaximumHeight(84)
        self.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {accent};
                border-radius: 8px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        lay.setContentsMargins(14, 8, 14, 8)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self._lbl = QLabel(label.upper())
        self._lbl.setStyleSheet("font-size: 9.5px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")
        top_row.addWidget(self._lbl)
        top_row.addStretch()

        self._ic_lbl = QLabel()
        self._ic_lbl.setStyleSheet("border: none; background: transparent;")
        if icon_name:
            self._ic_lbl.setPixmap(icons.get_pixmap(icon_name, accent, 16))
        else:
            self._ic_lbl.setVisible(False)
        top_row.addWidget(self._ic_lbl)

        self._val = QLabel("—")
        self._val.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {accent}; border: none; background: transparent;")

        self._sub = QLabel("")
        self._sub.setStyleSheet("font-size: 11px; font-weight: 500; color: #94A3B8; border: none; background: transparent;")

        lay.addLayout(top_row)
        lay.addWidget(self._val)
        lay.addWidget(self._sub)

    def set_value(self, v: str, sub: str = ""):
        self._val.setText(v)
        if sub:
            self._sub.setText(sub)
            self._sub.setVisible(True)
        else:
            self._sub.setVisible(False)

    def update_metric(self, label: str, value: str, sub: str = "", accent: str = "#059669", icon_name: str = None):
        self._accent = accent
        self._lbl.setText(label.upper())
        self._val.setText(value)
        self._val.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {accent}; border: none; background: transparent;")
        self.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {accent};
                border-radius: 8px;
            }}
        """)
        if sub:
            self._sub.setText(sub)
            self._sub.setVisible(True)
        else:
            self._sub.setVisible(False)
        if icon_name:
            self._ic_lbl.setPixmap(icons.get_pixmap(icon_name, accent, 16))
            self._ic_lbl.setVisible(True)
        else:
            self._ic_lbl.setVisible(False)


class DropdownCalendarEdit(QDateEdit):
    """
    Modern executive Date Picker with an explicit dropdown calendar popup.
    Clicking anywhere on the date box, its calendar icon, or its dropdown arrow
    smoothly triggers the calendar popup.
    """
    def __init__(self, date_val=None, parent=None):
        if date_val:
            super().__init__(date_val, parent)
        else:
            super().__init__(parent)
        self.setCalendarPopup(True)
        self.setDisplayFormat("dd MMM yyyy")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(30)
        self.setFixedWidth(148)

        # Remove week numbers and enforce generous uncropped dimensions
        cal = self.calendarWidget()
        if cal:
            cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
            cal.setMinimumSize(320, 260)
            cal.setStyleSheet("""
                QCalendarWidget {
                    background-color: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    border-radius: 8px;
                }
                QCalendarWidget QWidget#qt_calendar_navigationbar {
                    background-color: #0B1329;
                    border-top-left-radius: 8px;
                    border-top-right-radius: 8px;
                    min-height: 40px;
                }
                QCalendarWidget QToolButton {
                    color: #F8FAFC;
                    background-color: transparent;
                    font-size: 13px;
                    font-weight: 700;
                    border: none;
                    border-radius: 4px;
                    padding: 4px 10px;
                    min-height: 26px;
                }
                QCalendarWidget QToolButton:hover {
                    background-color: #1E293B;
                    color: #34D399;
                }
                QCalendarWidget QSpinBox {
                    background-color: #1E293B;
                    color: #F8FAFC;
                    font-size: 13px;
                    font-weight: 700;
                    border: 1px solid #334155;
                    border-radius: 4px;
                    padding: 2px 6px;
                }
                QCalendarWidget QTableView {
                    alternate-background-color: #F8FAFC;
                    background-color: #FFFFFF;
                    selection-background-color: #059669;
                    selection-color: #FFFFFF;
                    font-size: 12px;
                    border: none;
                }
                QCalendarWidget QTableView::item:hover {
                    background-color: #D1FAE5;
                    color: #065F46;
                    border-radius: 4px;
                }
                QCalendarWidget QTableView::item:selected {
                    background-color: #059669;
                    color: #FFFFFF;
                    font-weight: 700;
                    border-radius: 4px;
                }
                QCalendarWidget QWidget#qt_calendar_prevmonth, QCalendarWidget QWidget#qt_calendar_nextmonth {
                    qproperty-iconSize: 18px;
                }
                QCalendarWidget QHeaderView::section {
                    background-color: #F1F5F9;
                    color: #475569;
                    font-weight: 700;
                    font-size: 11px;
                    padding: 4px;
                    border: none;
                }
            """)

        calendar_svg = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "calendar.svg"
        ).replace("\\", "/")
        arrow_svg = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "chevron_down.svg"
        ).replace("\\", "/")

        self.setStyleSheet(f"""
            QDateEdit {{
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 0px 22px 0px 28px;
                min-height: 0px;
                font-size: 12px;
                font-weight: 600;
                color: #0F172A;
                background-image: url("{calendar_svg}");
                background-position: left 7px center;
                background-repeat: no-repeat;
            }}
            QDateEdit:hover {{
                border-color: #059669;
            }}
            QDateEdit:focus {{
                border: 1.5px solid #059669;
            }}
            QDateEdit::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border-left: 1px solid #E2E8F0;
                border-top-right-radius: 5px;
                border-bottom-right-radius: 5px;
                background-color: #F8FAFC;
            }}
            QDateEdit::drop-down:hover {{
                background-color: #F1F5F9;
            }}
            QDateEdit::down-arrow {{
                image: url("{arrow_svg}");
                width: 10px;
                height: 10px;
            }}
        """)

        # Install event filter on line edit to ensure popup triggers on click
        le = self.lineEdit()
        if le:
            le.setReadOnly(True)
            le.setCursor(Qt.CursorShape.PointingHandCursor)
            le.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj == self.lineEdit() and event.type() == QEvent.Type.MouseButtonPress:
            self.showCalendarPopup()
            return True
        return super().eventFilter(obj, event)

    def showCalendarPopup(self):
        # Trigger Qt's native QCalendarPopup via the drop-down subcontrol so
        # both text-box clicks and arrow clicks share the same popup lifecycle.
        arrow_pos = QPointF(max(1.0, self.width() - 10.0), self.height() / 2.0)
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            arrow_pos,
            self.mapToGlobal(arrow_pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QDateEdit.mousePressEvent(self, ev)


def _make_segmented_btn(text: str, is_active: bool = False) -> QPushButton:
    btn = QPushButton(text)
    btn.setCheckable(True)
    btn.setChecked(is_active)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setFixedHeight(29)
    btn.setStyleSheet("""
        QPushButton {
            background-color: #FFFFFF;
            color: #64748B;
            border: 1px solid #CBD5E1;
            border-radius: 6px;
            font-size: 11.5px;
            font-weight: 600;
            padding: 0 13px;
        }
        QPushButton:hover {
            background-color: #F8FAFC;
            color: #0F172A;
            border-color: #94A3B8;
        }
        QPushButton:checked {
            background-color: #059669;
            color: #FFFFFF;
            border: 1px solid #059669;
            font-weight: 700;
        }
    """)
    return btn


class ReportsPage(QWidget):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._updating_dates = False
        self._cached_kpis = {}
        self._build_ui()
        # Initialize to "Today" with properly synced date pickers
        self._apply_preset("Today")

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Top Header Row: Title, Action Controls & Period Filter Bar ─────
        header = QFrame()
        header.setObjectName("reportsHeader")
        header.setStyleSheet("""
            QFrame#reportsHeader {
                background-color: #FFFFFF;
                border-bottom: 1px solid #E2E8F0;
            }
        """)
        header_v = QVBoxLayout(header)
        header_v.setContentsMargins(24, 10, 24, 10)
        header_v.setSpacing(8)

        hl = QHBoxLayout()
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title = QLabel("Reports & Analytics")
        title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        sub_title = QLabel("Financial summaries, GST reports & showroom sales insights")
        sub_title.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub_title)
        hl.addLayout(title_box)

        hl.addStretch(1)

        # Opening Float Config Button
        self.btn_float = QPushButton(" ⚙ Opening Float")
        self.btn_float.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_float.setFixedHeight(32)
        self.btn_float.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #334155;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                padding: 0 12px;
                min-height: 0px;
                border-radius: 6px;
                font-size: 11.5px;
            }
            QPushButton:hover { background-color: #F8FAFC; border-color: #059669; color: #059669; }
        """)
        self.btn_float.clicked.connect(self._show_set_float_dialog)
        hl.addWidget(self.btn_float)

        # Refresh Button
        refresh_btn = QPushButton(" Refresh")
        refresh_btn.setIcon(icons.get_icon("refresh", "#334155", "#0F172A", 13))
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setFixedHeight(32)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #334155;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                padding: 0 13px;
                min-height: 0px;
                border-radius: 6px;
                font-size: 11.5px;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        refresh_btn.clicked.connect(self._refresh)
        hl.addWidget(refresh_btn)

        # Export CSV Button
        export_btn = QPushButton(" Export CSV")
        export_btn.setIcon(icons.get_icon("download", "#FFFFFF", "#FFFFFF", 13))
        export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        export_btn.setFixedHeight(32)
        export_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                font-weight: 700;
                padding: 0 15px;
                min-height: 0px;
                border-radius: 6px;
                font-size: 11.5px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        export_btn.clicked.connect(self._export_csv)
        hl.addWidget(export_btn)

        header_v.addLayout(hl)

        # Unified Date Filter Strip (unclipped at any window width)
        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(0, 0, 0, 0)
        filter_row.setSpacing(8)

        filter_group = QFrame()
        filter_group.setObjectName("reportsFilterGroup")
        filter_group.setFixedHeight(40)
        filter_group.setStyleSheet("""
            QFrame#reportsFilterGroup {
                background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
            }
        """)
        fl = QHBoxLayout(filter_group)
        fl.setContentsMargins(10, 4, 10, 4)
        fl.setSpacing(8)

        period_lbl = QLabel("PERIOD:")
        period_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")
        fl.addWidget(period_lbl)

        self.period_combo = QComboBox()
        self.period_combo.addItems([
            "Today",
            "Yesterday",
            "Last 7 Days",
            "This Month",
            "Last Month",
            "This Financial Year",
            "All Time",
            "Custom Range"
        ])
        arrow_svg = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "chevron_down.svg"
        ).replace("\\", "/")

        self.period_combo.setFixedWidth(145)
        self.period_combo.setFixedHeight(30)
        self.period_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.period_combo.setStyleSheet(f"""
            QComboBox {{
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 0px 22px 0px 10px;
                min-height: 0px;
                font-size: 12px;
                font-weight: 600;
                color: #0F172A;
            }}
            QComboBox:hover {{ border-color: #059669; }}
            QComboBox:focus {{ border: 1.5px solid #059669; }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border-left: 1px solid #E2E8F0;
                border-top-right-radius: 5px;
                border-bottom-right-radius: 5px;
                background-color: #F8FAFC;
            }}
            QComboBox::drop-down:hover {{
                background-color: #F1F5F9;
            }}
            QComboBox::down-arrow {{
                image: url("{arrow_svg}");
                width: 10px;
                height: 10px;
            }}
        """)
        self.period_combo.currentIndexChanged.connect(self._on_preset_selected)
        fl.addWidget(self.period_combo)

        div1 = QFrame()
        div1.setFrameShape(QFrame.Shape.VLine)
        div1.setFixedHeight(18)
        div1.setStyleSheet("background-color: #CBD5E1; border: none; margin: 0 2px;")
        fl.addWidget(div1)

        self.from_date = DropdownCalendarEdit(QDate.currentDate())
        self.from_date.dateChanged.connect(self._on_custom_date_changed)
        fl.addWidget(self.from_date)

        arrow_lbl = QLabel("➔")
        arrow_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; border: none; background: transparent;")
        fl.addWidget(arrow_lbl)

        self.to_date = DropdownCalendarEdit(QDate.currentDate())
        self.to_date.dateChanged.connect(self._on_custom_date_changed)
        fl.addWidget(self.to_date)

        filter_group.setMinimumWidth(filter_group.sizeHint().width())
        filter_row.addWidget(filter_group)
        filter_row.addStretch(1)
        header_v.addLayout(filter_row)

        root.addWidget(header)

        # ── 3. Content Area ───────────────────────────────────────────────────
        content = QWidget()
        content.setStyleSheet("background-color: #F8FAFC;")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(24, 12, 24, 16)
        cl.setSpacing(10)

        # ── Single Contextual Executive KPI Strip (Only 1 row of 5 cards!) ───
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self._kpi_cards: list[MetricCard] = []
        for i in range(5):
            c = MetricCard(f"Metric {i+1}", accent="#059669")
            cards_row.addWidget(c)
            self._kpi_cards.append(c)

        cl.addLayout(cards_row)

        # ── 4. Main Tabs (4 Clear Sections: Cash, Sales, Stock, Tax/GL) ──────
        self.main_tabs = QTabWidget()
        self.main_tabs.setUsesScrollButtons(False)
        self.main_tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                background-color: #FFFFFF;
            }
            QTabBar::tab {
                background-color: transparent;
                padding: 9px 20px;
                border: none;
                border-bottom: 3px solid transparent;
                margin-right: 4px;
                color: #64748B;
                font-size: 12.5px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                color: #059669;
                border-bottom: 3px solid #059669;
                font-weight: 700;
            }
            QTabBar::tab:hover:!selected {
                color: #0F172A;
                background-color: #F1F5F9;
                border-radius: 4px;
            }
        """)

        tbl_style = """
            QTableWidget {
                border: none;
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                font-size: 12.5px;
            }
            QTableWidget::item {
                padding: 6px 8px;
                border-bottom: 1px solid #F1F5F9;
                color: #1E293B;
            }
            QTableWidget::item:selected {
                background-color: #D1FAE5;
                color: #065F46;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                border: none;
                border-bottom: 1px solid #E2E8F0;
                font-size: 11px;
                font-weight: 700;
                color: #64748B;
                padding: 7px 6px;
                letter-spacing: 0.3px;
            }
        """

        def make_tab_tbl(headers, stretch_cols=(0,)):
            tbl = QTableWidget()
            tbl.setColumnCount(len(headers))
            tbl.setHorizontalHeaderLabels(headers)
            hdr = tbl.horizontalHeader()
            hdr.setMinimumSectionSize(75)
            for sc in stretch_cols:
                hdr.setSectionResizeMode(sc, QHeaderView.ResizeMode.Stretch)
            tbl.setShowGrid(False)
            tbl.setAlternatingRowColors(True)
            tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            tbl.verticalHeader().setVisible(False)
            tbl.verticalHeader().setDefaultSectionSize(38)
            tbl.setStyleSheet(tbl_style)
            return tbl

        self._set_report_col_widths = lambda tbl, widths: [
            (
                tbl.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed),
                tbl.setColumnWidth(col, max(w_px, tbl.horizontalHeader().sectionSizeHint(col) + 12)),
            )
            for col, w_px in widths
        ]

        # Build the 4 clean sections
        tab_cash = self._build_cash_register_section(make_tab_tbl)
        tab_sales = self._build_sales_analytics_section(make_tab_tbl)
        tab_stock = self._build_stock_valuation_section(make_tab_tbl)
        tab_tax = self._build_tax_financials_section(make_tab_tbl)

        self.main_tabs.addTab(tab_cash, icons.get_icon("wallet", "#059669", "#059669", 15), "Cash && Daily Register")
        self.main_tabs.addTab(tab_sales, icons.get_icon("calendar", "#059669", "#059669", 15), "Sales Analytics")
        self.main_tabs.addTab(tab_stock, icons.get_icon("inventory", "#059669", "#059669", 15), "Stock Valuation")
        self.main_tabs.addTab(tab_tax, icons.get_icon("ledger", "#059669", "#059669", 15), "Tax && Financials (GL)")

        # Switch KPI strip immediately on tab selection
        self.main_tabs.currentChanged.connect(self._update_kpi_strip)

        cl.addWidget(self.main_tabs, 1)
        root.addWidget(content, 1)

    # ── Section 1: Cash & Daily Register ──────────────────────────────────────
    def _build_cash_register_section(self, make_tbl):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)

        # Sub-Navigation Header: Segmented view buttons + Contextual drawer status
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        # Segmented view selector
        self._cr_btn_grp = QButtonGroup(self)
        self._cr_btn_coll = _make_segmented_btn("🧾 Itemized Collections", True)
        self._cr_btn_supp = _make_segmented_btn("🚚 Supplier Settlements", False)
        self._cr_btn_recon = _make_segmented_btn("📆 Daily Reconciliation", False)

        self._cr_btn_grp.addButton(self._cr_btn_coll, 0)
        self._cr_btn_grp.addButton(self._cr_btn_supp, 1)
        self._cr_btn_grp.addButton(self._cr_btn_recon, 2)

        top_bar.addWidget(self._cr_btn_coll)
        top_bar.addWidget(self._cr_btn_supp)
        top_bar.addWidget(self._cr_btn_recon)
        top_bar.addSpacing(14)

        self._cr_summary_lbl = QLabel("")
        self._cr_summary_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        top_bar.addWidget(self._cr_summary_lbl)
        top_bar.addStretch(1)

        lay.addLayout(top_bar)

        # Tender Pills in compact dedicated ribbon
        def make_pill():
            l = QLabel()
            l.setStyleSheet("font-size: 10px; font-weight: 700; border-radius: 4px; padding: 2.5px 7px;")
            return l

        self._pill_cash = make_pill()
        self._pill_upi = make_pill()
        self._pill_bank = make_pill()
        self._pill_card = make_pill()
        self._pill_finance = make_pill()
        self._pill_supp = make_pill()

        # Stacked Views
        self._cr_stack = QStackedWidget()

        # View 0: Itemized Collections
        v0 = QWidget()
        v0_l = QVBoxLayout(v0)
        v0_l.setContentsMargins(0, 4, 0, 0)
        v0_l.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._cr_coll_search = QLineEdit()
        self._cr_coll_search.setPlaceholderText("🔍  Filter collections by customer name, receipt #, invoice #, or tender mode...")
        self._cr_coll_search.setFixedHeight(30)
        self._cr_coll_search.setStyleSheet("""
            QLineEdit {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 0 10px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus { border: 1.5px solid #059669; background-color: #FFFFFF; }
        """)
        self._cr_coll_search.textChanged.connect(self._filter_collections_table)
        search_row.addWidget(self._cr_coll_search, 1)

        self._cr_coll_count_lbl = QLabel("0 record(s)")
        self._cr_coll_count_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B;")
        search_row.addWidget(self._cr_coll_count_lbl)
        v0_l.addLayout(search_row)

        self._cr_coll_tbl = make_tbl([
            "Date & Time", "Receipt #", "Invoice #", "Customer Name",
            "Payment Mode", "Tender Amount (₹)", "Ref / UTR", "Notes"
        ], stretch_cols=())
        self._set_report_col_widths(self._cr_coll_tbl, [(0, 140), (1, 130), (2, 95), (3, 150), (4, 120), (5, 135), (6, 95), (7, 150)])
        v0_l.addWidget(self._cr_coll_tbl, 1)
        self._cr_stack.addWidget(v0)

        # View 1: Supplier Settlements
        v1 = QWidget()
        v1_l = QVBoxLayout(v1)
        v1_l.setContentsMargins(0, 4, 0, 0)
        v1_l.setSpacing(6)

        self._cr_supp_info = QLabel("Showing supplier disbursements and settlement ledger")
        self._cr_supp_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        v1_l.addWidget(self._cr_supp_info)

        self._cr_supp_tbl = make_tbl([
            "Disbursement Date", "Supplier / Vendor", "Transaction Type",
            "Payment Mode", "Ref # / Cheque", "Disbursed Amount (₹)", "Closing Balance (₹)", "Notes"
        ], stretch_cols=(7,))
        self._set_report_col_widths(self._cr_supp_tbl, [(0, 150), (1, 160), (2, 142), (3, 120), (4, 120), (5, 165), (6, 155)])
        v1_l.addWidget(self._cr_supp_tbl, 1)
        self._cr_stack.addWidget(v1)

        # View 2: Daily Reconciliation
        v2 = QWidget()
        v2_l = QVBoxLayout(v2)
        v2_l.setContentsMargins(0, 4, 0, 0)
        v2_l.setSpacing(6)

        self._cr_recon_info = QLabel("Showing daily cash drawer reconciliation and multi-channel settlements")
        self._cr_recon_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        v2_l.addWidget(self._cr_recon_info)

        self._cr_recon_tbl = make_tbl([
            "Business Date", "Day", "Opening Cash (₹)", "Cash In (₹)",
            "Supplier Out (₹)", "Closing Cash (₹)", "UPI (₹)", "Bank Transfer (₹)", "Total Sales (₹)"
        ], stretch_cols=(0,))
        self._set_report_col_widths(self._cr_recon_tbl, [(1, 90), (2, 115), (3, 110), (4, 110), (5, 120), (6, 105), (7, 115), (8, 120)])
        v2_l.addWidget(self._cr_recon_tbl, 1)
        self._cr_stack.addWidget(v2)

        lay.addWidget(self._cr_stack, 1)

        # Connect button group to stacked widget
        self._cr_btn_grp.idClicked.connect(self._cr_stack.setCurrentIndex)

        return w

    # ── Section 2: Sales Analytics ────────────────────────────────────────────
    def _build_sales_analytics_section(self, make_tbl):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)

        # Sub-Navigation Header: Segmented view buttons + Contextual Info
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self._sales_btn_grp = QButtonGroup(self)
        self._sales_btn_daily = _make_segmented_btn("📅 Daily Sales", True)
        self._sales_btn_prod = _make_segmented_btn("🛵 By EV Model", False)
        self._sales_btn_cat = _make_segmented_btn("🏷 By Category", False)
        self._sales_btn_cust = _make_segmented_btn("👥 Top Customers", False)

        self._sales_btn_grp.addButton(self._sales_btn_daily, 0)
        self._sales_btn_grp.addButton(self._sales_btn_prod, 1)
        self._sales_btn_grp.addButton(self._sales_btn_cat, 2)
        self._sales_btn_grp.addButton(self._sales_btn_cust, 3)

        top_bar.addWidget(self._sales_btn_daily)
        top_bar.addWidget(self._sales_btn_prod)
        top_bar.addWidget(self._sales_btn_cat)
        top_bar.addWidget(self._sales_btn_cust)
        top_bar.addSpacing(16)

        self._sales_sub_info = QLabel("")
        self._sales_sub_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        top_bar.addWidget(self._sales_sub_info)
        top_bar.addStretch(1)

        lay.addLayout(top_bar)

        self._sales_stack = QStackedWidget()

        # View 0: Daily Sales
        v0 = QWidget()
        v0_l = QVBoxLayout(v0)
        v0_l.setContentsMargins(0, 4, 0, 0)
        self._daily_tbl = make_tbl(["Billing Date", "Day", "Invoices", "Gross Revenue (₹)", "GST Tax (₹)", "Average Bill (₹)"])
        d_hdr = self._daily_tbl.horizontalHeader()
        d_hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._set_report_col_widths(self._daily_tbl, [(0, 120), (1, 90), (2, 75), (4, 115), (5, 125)])
        v0_l.addWidget(self._daily_tbl, 1)
        self._sales_stack.addWidget(v0)

        # View 1: Top EV Models
        v1 = QWidget()
        v1_l = QVBoxLayout(v1)
        v1_l.setContentsMargins(0, 4, 0, 0)
        self._prod_tbl = make_tbl(["Product / EV Model", "Category", "Units Sold", "Total Revenue (₹)", "Est. Gross Profit (₹)", "Margin %"], stretch_cols=(0,))
        self._set_report_col_widths(self._prod_tbl, [(1, 110), (2, 85), (3, 135), (4, 145), (5, 85)])
        v1_l.addWidget(self._prod_tbl, 1)
        self._sales_stack.addWidget(v1)

        # View 2: By Category
        v2 = QWidget()
        v2_l = QVBoxLayout(v2)
        v2_l.setContentsMargins(0, 4, 0, 0)
        self._cat_tbl = make_tbl(["Category", "Units Sold", "Revenue (₹)", "Share %", "Distribution"], stretch_cols=(0,))
        self._set_report_col_widths(self._cat_tbl, [(1, 85), (2, 125), (3, 85), (4, 130)])
        v2_l.addWidget(self._cat_tbl, 1)
        self._sales_stack.addWidget(v2)

        # View 3: Top Customers
        v3 = QWidget()
        v3_l = QVBoxLayout(v3)
        v3_l.setContentsMargins(0, 4, 0, 0)
        self._cust_tbl = make_tbl(["Customer Name", "Phone", "Invoices", "Total Spent (₹)", "Avg Ticket (₹)"], stretch_cols=(0,))
        self._set_report_col_widths(self._cust_tbl, [(1, 115), (2, 80), (3, 130), (4, 120)])
        v3_l.addWidget(self._cust_tbl, 1)
        self._sales_stack.addWidget(v3)

        lay.addWidget(self._sales_stack, 1)

        self._sales_btn_grp.idClicked.connect(self._sales_stack.setCurrentIndex)
        return w

    # ── Section 3: Stock Valuation ────────────────────────────────────────────
    def _build_stock_valuation_section(self, make_tbl):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)

        top_bar = QHBoxLayout()
        self._stock_info = QLabel("Warehouse capital asset valuation, cost bases and retail realization")
        self._stock_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        top_bar.addWidget(self._stock_info)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        self._stock_val_tbl = make_tbl([
            "Product / EV Model", "Category", "In Stock", "Cost Price (₹)",
            "Retail Price (₹)", "Cost Asset (₹)", "Retail Potential (₹)", "Health"
        ], stretch_cols=())
        self._set_report_col_widths(self._stock_val_tbl, [(0, 185), (1, 100), (2, 70), (3, 115), (4, 115), (5, 125), (6, 130), (7, 95)])
        lay.addWidget(self._stock_val_tbl, 1)
        return w

    # ── Section 4: Tax & Financials (GL) ──────────────────────────────────────
    def _build_tax_financials_section(self, make_tbl):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self._tax_btn_grp = QButtonGroup(self)
        self._tax_btn_gstr1 = _make_segmented_btn("📑 GSTR-1 Tax && HSN", True)
        self._tax_btn_gl = _make_segmented_btn("⚖ GL Trial Balance", False)

        self._tax_btn_grp.addButton(self._tax_btn_gstr1, 0)
        self._tax_btn_grp.addButton(self._tax_btn_gl, 1)

        top_bar.addWidget(self._tax_btn_gstr1)
        top_bar.addWidget(self._tax_btn_gl)
        top_bar.addSpacing(16)

        self._gl_recon_chip = QLabel("✓ GL Balanced (₹ 0.00 Variance)")
        self._gl_recon_chip.setStyleSheet("background-color: #ECFDF5; color: #047857; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #A7F3D0;")
        top_bar.addWidget(self._gl_recon_chip)
        top_bar.addStretch(1)

        lay.addLayout(top_bar)

        self._tax_stack = QStackedWidget()

        # View 0: GSTR-1 Tax & HSN
        v0 = QWidget()
        v0_l = QVBoxLayout(v0)
        v0_l.setContentsMargins(0, 4, 0, 0)
        v0_l.setSpacing(6)

        self._t6_info = QLabel("Statutory Outward Supplies Register (Sec 37 CGST Act)")
        self._t6_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        v0_l.addWidget(self._t6_info)

        self._gstr1_tbl = make_tbl([
            "Doc Date", "Doc Type", "Doc #", "Customer", "GSTIN / URP",
            "Taxable (₹)", "GST %", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total (₹)"
        ], stretch_cols=(3,))
        self._set_report_col_widths(self._gstr1_tbl, [(0, 95), (1, 105), (2, 115), (4, 130), (5, 105), (6, 65), (7, 95), (8, 95), (9, 95), (10, 110)])
        v0_l.addWidget(self._gstr1_tbl, 1)

        # HSN Summary
        hsn_lbl = QLabel("HSN / SAC SUMMARY OF OUTWARD SUPPLIES")
        hsn_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; margin-top: 4px;")
        v0_l.addWidget(hsn_lbl)

        self._hsn_tbl = make_tbl([
            "HSN / SAC", "Description", "UQC", "Total Qty",
            "Taxable Value (₹)", "Rate %", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total Tax (₹)"
        ], stretch_cols=())
        self._set_report_col_widths(self._hsn_tbl, [(0, 95), (1, 150), (2, 60), (3, 75), (4, 115), (5, 65), (6, 95), (7, 95), (8, 95), (9, 105)])
        self._hsn_tbl.setFixedHeight(125)
        v0_l.addWidget(self._hsn_tbl)

        # Detailed GL Control Account Reconciliation Card
        self._recon_card = QFrame()
        self._recon_card.setStyleSheet("background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px;")
        rc_lay = QHBoxLayout(self._recon_card)
        rc_lay.setContentsMargins(8, 4, 8, 4)
        self._recon_lbl = QLabel("Reconciling GST Control Account 2030...")
        self._recon_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #1E293B;")
        rc_lay.addWidget(self._recon_lbl, 1)
        v0_l.addWidget(self._recon_card)

        self._tax_stack.addWidget(v0)

        # View 1: GL Trial Balance
        v1 = QWidget()
        v1_l = QVBoxLayout(v1)
        v1_l.setContentsMargins(0, 4, 0, 0)
        v1_l.setSpacing(6)

        self._t7_info = QLabel("General Ledger Double-Entry Trial Balance & Account Closings")
        self._t7_info.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B;")
        v1_l.addWidget(self._t7_info)

        self._gl_trial_tbl = make_tbl([
            "Account Code", "Account Name", "Classification",
            "Period Debits (₹)", "Period Credits (₹)", "Net Closing Balance (₹)"
        ], stretch_cols=(1,))
        self._set_report_col_widths(self._gl_trial_tbl, [(0, 110), (2, 110), (3, 140), (4, 140), (5, 160)])
        v1_l.addWidget(self._gl_trial_tbl, 1)

        self._tax_stack.addWidget(v1)

        lay.addWidget(self._tax_stack, 1)

        self._tax_btn_grp.idClicked.connect(self._tax_stack.setCurrentIndex)
        return w

    # ── Contextual KPI Strip Updater ──────────────────────────────────────────
    def _update_kpi_strip(self):
        if not self._cached_kpis:
            return
        cur_tab = self.main_tabs.currentIndex()
        key_map = {0: "cash", 1: "sales", 2: "stock", 3: "tax"}
        active_key = key_map.get(cur_tab, "cash")
        metrics = self._cached_kpis.get(active_key, [])

        for i, card in enumerate(self._kpi_cards):
            if i < len(metrics):
                lbl, val, sub, accent, ic_name = metrics[i]
                card.update_metric(lbl, val, sub, accent, ic_name)
                card.setVisible(True)
            else:
                card.setVisible(False)

    # ── Opening Float Dialog ──────────────────────────────────────────────────
    def _show_set_float_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Configure Showroom Opening Cash Float")
        dlg.setFixedWidth(420)
        dlg.setStyleSheet("background-color: #FFFFFF;")
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)

        t = QLabel("Opening Cash Drawer Float")
        t.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        lay.addWidget(t)

        desc = QLabel(
            "Enter the baseline cash float physically kept in the cash drawer at the start of business (e.g. for making change). This float is added to your net sales to calculate the authoritative opening cash balance."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("font-size: 11.5px; color: #64748B; line-height: 1.4;")
        lay.addWidget(desc)

        settings = db.get_company_settings()
        try:
            cur_val = float(settings.get("opening_cash_float", 0.0))
        except Exception:
            cur_val = 0.0

        spin = QDoubleSpinBox()
        spin.setRange(0.0, 99_999_999_999.99)
        spin.setDecimals(2)
        spin.setPrefix("₹ ")
        spin.setValue(cur_val)
        spin.setFixedHeight(36)
        spin.setStyleSheet("""
            QDoubleSpinBox {
                font-size: 14px; font-weight: 700; color: #059669;
                border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 8px;
                background-color: #F8FAFC;
            }
            QDoubleSpinBox:focus { border: 1.5px solid #059669; background-color: #FFFFFF; }
        """)
        lay.addWidget(spin)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setFixedHeight(34)
        btn_cancel.clicked.connect(dlg.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("Save Baseline Float")
        btn_save.setFixedHeight(34)
        btn_save.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; font-weight: 700;
                border: none; border-radius: 6px; padding: 0 16px;
            }
            QPushButton:hover { background-color: #047857; }
        """)

        def do_save():
            new_val = str(round(spin.value(), 2))
            db.save_company_settings({"opening_cash_float": new_val})
            show_toast(self, "Float Updated", f"Showroom opening float set to ₹ {spin.value():,.2f}")
            dlg.accept()
            self._refresh()

        btn_save.clicked.connect(do_save)
        btn_row.addWidget(btn_save)
        lay.addLayout(btn_row)

        dlg.exec()

    # ── Collections Search & Rendering ────────────────────────────────────────
    def _filter_collections_table(self, txt: str):
        if not hasattr(self, "_raw_collections"):
            return
        q = (txt or "").strip().lower()
        if not q:
            filtered = self._raw_collections
        else:
            filtered = [
                r for r in self._raw_collections
                if q in r.get("customer_name", "").lower()
                or q in r.get("receipt_no", "").lower()
                or q in r.get("invoice_no", "").lower()
                or q in r.get("tender_type", "").lower()
                or q in r.get("ref", "").lower()
                or q in r.get("notes", "").lower()
            ]
        self._render_collections_table(filtered)

    def _render_collections_table(self, rows):
        self._cr_coll_tbl.setRowCount(len(rows))
        self._cr_coll_count_lbl.setText(f"{len(rows)} collection record(s)")
        for r, row in enumerate(rows):
            dt_str = row.get("receipt_date", "")
            try:
                dt_obj = datetime.strptime(dt_str[:19], "%Y-%m-%d %H:%M:%S")
                fmt_dt = dt_obj.strftime("%d %b %Y, %I:%M %p")
            except Exception:
                fmt_dt = dt_str

            amt = float(row.get("amount_paise", 0)) / 100.0
            ttype = (row.get("tender_type") or "").upper()

            if "CASH" in ttype:
                mode_display = "💵 Cash"
                mode_color = "#047857"
            elif "UPI" in ttype:
                mode_display = "📱 UPI"
                mode_color = "#0369A1"
            elif "BANK" in ttype:
                mode_display = "🏦 Bank Transfer"
                mode_color = "#6B21A8"
            elif "CARD" in ttype:
                mode_display = "💳 Card (POS)"
                mode_color = "#B45309"
            elif "FINANCE" in ttype:
                mode_display = "💼 Finance"
                mode_color = "#475569"
            else:
                mode_display = ttype.replace("_", " ").title()
                mode_color = "#334155"

            vals = [
                fmt_dt,
                row.get("receipt_no", "—"),
                row.get("invoice_no", "—"),
                row.get("customer_name", "Walk-in Retail Customer"),
                mode_display,
                f"₹ {amt:,.2f}",
                row.get("ref", "") or "—",
                row.get("notes", "") or "—"
            ]

            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 5:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor(mode_color))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c in (1, 2):
                    f = item.font(); f.setWeight(QFont.Weight.DemiBold); item.setFont(f)
                self._cr_coll_tbl.setItem(r, c, item)

    # ── Daily Reconciliation Calculation ──────────────────────────────────────
    def _supplier_cash_out(self, where_clause_st: str, where_clause_sp: str, params: tuple) -> float:
        """Sum supplier cash outflows from both legacy supplier_transactions and procurement supplier_payments."""
        legacy = db.fetchone(f"""
            SELECT COALESCE(SUM(amount), 0) as tot
            FROM supplier_transactions
            WHERE UPPER(payment_method) LIKE '%CASH%'
              AND tx_type IN ('PAYMENT', 'ADVANCE')
              AND {where_clause_st}
        """, params)["tot"]
        proc_row = db.fetchone(f"""
            SELECT COALESCE(SUM(spt.amount_paise), 0) as tot_p
            FROM supplier_payment_tenders spt
            JOIN supplier_payments sp ON sp.id = spt.payment_id
            WHERE spt.tender_mode = 'CASH'
              AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
              AND {where_clause_sp}
        """, params)
        proc = float((proc_row["tot_p"] if proc_row else 0) / 100.0)
        return float(legacy or 0.0) + proc

    def _get_daily_reconciliation(self, frm: str, to: str):
        try:
            d_start = datetime.strptime(frm, "%Y-%m-%d").date()
            d_end = datetime.strptime(to, "%Y-%m-%d").date()
        except Exception:
            d_start = date.today()
            d_end = date.today()

        if d_start == d_end:
            display_start = d_start - timedelta(days=13)
        else:
            display_start = d_start
        display_end = d_end

        settings = db.get_company_settings()
        try:
            base_float = float(settings.get("opening_cash_float", 0.0))
        except Exception:
            base_float = 0.0

        prior_tenders = db.fetchone("""
            SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
            FROM payment_tenders pt
            JOIN payment_receipts pr ON pr.id = pt.receipt_id
            WHERE pt.tender_type = 'CASH' AND DATE(pr.receipt_date) < ?
        """, (str(display_start),))["tot"] / 100.0

        prior_legacy = db.fetchone("""
            SELECT COALESCE(SUM(i.total), 0) as tot
            FROM invoices i
            WHERE UPPER(i.payment_method) LIKE '%CASH%'
              AND i.status != 'CANCELLED'
              AND DATE(i.created_at) < ?
              AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
        """, (str(display_start),))["tot"]

        prior_supp_out = self._supplier_cash_out("DATE(tx_date) < ?", "DATE(sp.payment_date) < ?", (str(display_start),))

        prior_supp_in = db.fetchone("""
            SELECT COALESCE(SUM(amount), 0) as tot
            FROM supplier_transactions
            WHERE UPPER(payment_method) LIKE '%CASH%'
              AND tx_type = 'SUPPLIER_REFUND'
              AND DATE(tx_date) < ?
        """, (str(display_start),))["tot"]

        running_cash = base_float + prior_tenders + prior_legacy - prior_supp_out + prior_supp_in

        days_list = []
        cur_d = display_start
        while cur_d <= display_end:
            d_str = str(cur_d)

            c_in_tenders = db.fetchone("""
                SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
                FROM payment_tenders pt
                JOIN payment_receipts pr ON pr.id = pt.receipt_id
                WHERE pt.tender_type = 'CASH' AND DATE(pr.receipt_date) = ?
            """, (d_str,))["tot"] / 100.0

            c_in_leg = db.fetchone("""
                SELECT COALESCE(SUM(i.total), 0) as tot
                FROM invoices i
                WHERE UPPER(i.payment_method) LIKE '%CASH%'
                  AND i.status != 'CANCELLED'
                  AND DATE(i.created_at) = ?
                  AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
            """, (d_str,))["tot"]
            cash_in = c_in_tenders + c_in_leg

            s_out = self._supplier_cash_out("DATE(tx_date) = ?", "DATE(sp.payment_date) = ?", (d_str,))

            s_in = db.fetchone("""
                SELECT COALESCE(SUM(amount), 0) as tot
                FROM supplier_transactions
                WHERE UPPER(payment_method) LIKE '%CASH%'
                  AND tx_type = 'SUPPLIER_REFUND'
                  AND DATE(tx_date) = ?
            """, (d_str,))["tot"]
            cash_out = s_out - s_in

            upi_tenders = db.fetchone("""
                SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
                FROM payment_tenders pt
                JOIN payment_receipts pr ON pr.id = pt.receipt_id
                WHERE pt.tender_type = 'UPI' AND DATE(pr.receipt_date) = ?
            """, (d_str,))["tot"] / 100.0

            upi_leg = db.fetchone("""
                SELECT COALESCE(SUM(i.total), 0) as tot
                FROM invoices i
                WHERE UPPER(i.payment_method) LIKE '%UPI%'
                  AND i.status != 'CANCELLED'
                  AND DATE(i.created_at) = ?
                  AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
            """, (d_str,))["tot"]
            upi_tot = upi_tenders + upi_leg

            bank_tenders = db.fetchone("""
                SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
                FROM payment_tenders pt
                JOIN payment_receipts pr ON pr.id = pt.receipt_id
                WHERE pt.tender_type = 'BANK_TRANSFER' AND DATE(pr.receipt_date) = ?
            """, (d_str,))["tot"] / 100.0

            bank_leg = db.fetchone("""
                SELECT COALESCE(SUM(i.total), 0) as tot
                FROM invoices i
                WHERE (UPPER(i.payment_method) LIKE '%BANK%' OR UPPER(i.payment_method) LIKE '%NEFT%' OR UPPER(i.payment_method) LIKE '%RTGS%')
                  AND i.status != 'CANCELLED'
                  AND DATE(i.created_at) = ?
                  AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
            """, (d_str,))["tot"]
            bank_tot = bank_tenders + bank_leg

            other_tenders = db.fetchone("""
                SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
                FROM payment_tenders pt
                JOIN payment_receipts pr ON pr.id = pt.receipt_id
                WHERE pt.tender_type IN ('CARD', 'FINANCE_DISBURSEMENT') AND DATE(pr.receipt_date) = ?
            """, (d_str,))["tot"] / 100.0

            day_sales = cash_in + upi_tot + bank_tot + other_tenders

            opening_cash = running_cash
            closing_cash = opening_cash + cash_in - cash_out
            running_cash = closing_cash

            if day_sales > 0 or cash_out > 0 or (d_start <= cur_d <= d_end):
                days_list.append({
                    "date": d_str,
                    "day": cur_d.strftime("%A"),
                    "formatted_date": cur_d.strftime("%d %b %Y"),
                    "opening_cash": opening_cash,
                    "cash_in": cash_in,
                    "cash_out": cash_out,
                    "closing_cash": closing_cash,
                    "upi": upi_tot,
                    "bank": bank_tot,
                    "total_sales": day_sales
                })
            cur_d += timedelta(days=1)

        return days_list

    # ── Refresh Cash Register Tab ─────────────────────────────────────────────
    def _refresh_cash_register(self, frm: str, to: str, frm_disp: str, to_disp: str):
        settings = db.get_company_settings()
        try:
            base_float = float(settings.get("opening_cash_float", 0.0))
        except Exception:
            base_float = 0.0

        prior_tenders = db.fetchone("""
            SELECT COALESCE(SUM(pt.amount_paise), 0) as tot
            FROM payment_tenders pt
            JOIN payment_receipts pr ON pr.id = pt.receipt_id
            WHERE pt.tender_type = 'CASH' AND DATE(pr.receipt_date) < ?
        """, (frm,))["tot"] / 100.0

        prior_legacy = db.fetchone("""
            SELECT COALESCE(SUM(i.total), 0) as tot
            FROM invoices i
            WHERE UPPER(i.payment_method) LIKE '%CASH%'
              AND i.status != 'CANCELLED'
              AND DATE(i.created_at) < ?
              AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
        """, (frm,))["tot"]

        prior_supp_out = self._supplier_cash_out("DATE(tx_date) < ?", "DATE(sp.payment_date) < ?", (frm,))

        prior_supp_in = db.fetchone("""
            SELECT COALESCE(SUM(amount), 0) as tot
            FROM supplier_transactions
            WHERE UPPER(payment_method) LIKE '%CASH%'
              AND tx_type = 'SUPPLIER_REFUND'
              AND DATE(tx_date) < ?
        """, (frm,))["tot"]

        opening_cash = base_float + prior_tenders + prior_legacy - prior_supp_out + prior_supp_in

        # Period Tenders Breakdown
        tender_rows = db.fetchall("""
            SELECT pt.tender_type, COUNT(pt.id) as cnt, COALESCE(SUM(pt.amount_paise), 0) as tot_paise
            FROM payment_tenders pt
            JOIN payment_receipts pr ON pr.id = pt.receipt_id
            WHERE DATE(pr.receipt_date) BETWEEN ? AND ?
            GROUP BY pt.tender_type
        """, (frm, to))

        period_tenders = {
            "CASH": 0.0,
            "UPI": 0.0,
            "BANK_TRANSFER": 0.0,
            "CARD": 0.0,
            "FINANCE_DISBURSEMENT": 0.0,
        }
        tx_counts = {k: 0 for k in period_tenders}
        for r in tender_rows:
            tt = r["tender_type"]
            amt = r["tot_paise"] / 100.0
            if tt in period_tenders:
                period_tenders[tt] = amt
                tx_counts[tt] = r["cnt"]

        legacy_in_period = db.fetchall("""
            SELECT i.payment_method, COUNT(i.id) as cnt, SUM(i.total) as tot
            FROM invoices i
            WHERE DATE(i.created_at) BETWEEN ? AND ?
              AND i.status != 'CANCELLED'
              AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
            GROUP BY i.payment_method
        """, (frm, to))
        for leg in legacy_in_period:
            pm = (leg["payment_method"] or "").upper()
            amt = float(leg["tot"] or 0.0)
            cnt = int(leg["cnt"] or 0)
            if "CASH" in pm:
                period_tenders["CASH"] += amt
                tx_counts["CASH"] += cnt
            elif "UPI" in pm:
                period_tenders["UPI"] += amt
                tx_counts["UPI"] += cnt
            elif "BANK" in pm or "NEFT" in pm or "RTGS" in pm:
                period_tenders["BANK_TRANSFER"] += amt
                tx_counts["BANK_TRANSFER"] += cnt
            elif "CARD" in pm:
                period_tenders["CARD"] += amt
                tx_counts["CARD"] += cnt
            elif "FINANCE" in pm:
                period_tenders["FINANCE_DISBURSEMENT"] += amt
                tx_counts["FINANCE_DISBURSEMENT"] += cnt

        supp_cash_out = self._supplier_cash_out("DATE(tx_date) BETWEEN ? AND ?", "DATE(sp.payment_date) BETWEEN ? AND ?", (frm, to))

        supp_cash_in = db.fetchone("""
            SELECT COALESCE(SUM(amount), 0) as tot
            FROM supplier_transactions
            WHERE UPPER(payment_method) LIKE '%CASH%'
              AND tx_type = 'SUPPLIER_REFUND'
              AND DATE(tx_date) BETWEEN ? AND ?
        """, (frm, to))["tot"]

        supp_total_paid = db.fetchone("""
            SELECT COALESCE(SUM(amount), 0) as tot
            FROM supplier_transactions
            WHERE tx_type IN ('PAYMENT', 'ADVANCE')
              AND DATE(tx_date) BETWEEN ? AND ?
        """, (frm, to))["tot"]

        cash_in = period_tenders["CASH"]
        cash_out = supp_cash_out - supp_cash_in
        closing_cash = opening_cash + cash_in - cash_out
        digital_settlements = (
            period_tenders["UPI"]
            + period_tenders["BANK_TRANSFER"]
            + period_tenders["CARD"]
            + period_tenders["FINANCE_DISBURSEMENT"]
        )
        total_sales_collected = cash_in + digital_settlements

        dig_subs = []
        if period_tenders["UPI"] > 0:
            dig_subs.append(f"UPI ₹{period_tenders['UPI']/1000:,.1f}k")
        if period_tenders["BANK_TRANSFER"] > 0:
            dig_subs.append(f"Bank ₹{period_tenders['BANK_TRANSFER']/1000:,.1f}k")
        if period_tenders["CARD"] > 0:
            dig_subs.append(f"Card ₹{period_tenders['CARD']/1000:,.1f}k")
        if period_tenders["FINANCE_DISBURSEMENT"] > 0:
            dig_subs.append(f"Finance ₹{period_tenders['FINANCE_DISBURSEMENT']/1000:,.1f}k")
        dig_sub_str = " · ".join(dig_subs) if dig_subs else "No digital transactions"

        # Cache KPI metrics for Cash & Register
        self._cached_kpis["cash"] = [
            ("Opening Cash", f"₹ {opening_cash:,.2f}", f"Float (₹ {base_float:,.0f}) + Prior Net", "#475569", "coins"),
            ("Cash in Hand", f"+ ₹ {cash_in:,.2f}", f"{tx_counts['CASH']} Collections", "#059669", "banknote"),
            ("Digital & Bank", f"₹ {digital_settlements:,.2f}", dig_sub_str, "#0284C7", "qr_code"),
            ("Supplier Cash Out", f"- ₹ {cash_out:,.2f}", "Vendor Cash Outflows", "#DC2626", "minus"),
            ("Closing Cash", f"= ₹ {closing_cash:,.2f}", "Drawer Cash in Hand", "#065F46", "wallet"),
        ]

        # Update Tender Pills
        tot_col = total_sales_collected if total_sales_collected > 0 else 1.0
        cash_pct = (cash_in / tot_col) * 100.0
        upi_pct = (period_tenders["UPI"] / tot_col) * 100.0
        bank_pct = (period_tenders["BANK_TRANSFER"] / tot_col) * 100.0

        def fmt_concise(val):
            if val >= 100000:
                return f"₹ {val/100000:.2f}L"
            elif val >= 1000:
                return f"₹ {val/1000:.1f}k"
            elif val > 0:
                return f"₹ {val:,.0f}"
            else:
                return "₹ 0"

        pill_style_base = "font-size: 10px; font-weight: 700; border-radius: 4px; padding: 2.5px 7px;"
        self._pill_cash.setText(f"💵 Cash: {fmt_concise(cash_in)} ({cash_pct:.0f}%)")
        self._pill_cash.setStyleSheet(f"background-color: #ECFDF5; color: #047857; {pill_style_base}")

        self._pill_upi.setText(f"📱 UPI: {fmt_concise(period_tenders['UPI'])} ({upi_pct:.0f}%)")
        self._pill_upi.setStyleSheet(f"background-color: #E0F2FE; color: #0369A1; {pill_style_base}")

        self._pill_bank.setText(f"🏦 Bank: {fmt_concise(period_tenders['BANK_TRANSFER'])} ({bank_pct:.0f}%)")
        self._pill_bank.setStyleSheet(f"background-color: #F3E8FF; color: #6B21A8; {pill_style_base}")

        self._pill_card.setText(f"💳 Card: {fmt_concise(period_tenders['CARD'])}")
        self._pill_card.setStyleSheet(f"background-color: #FEF3C7; color: #B45309; {pill_style_base}")

        self._pill_finance.setText(f"💼 Finance: {fmt_concise(period_tenders['FINANCE_DISBURSEMENT'])}")
        self._pill_finance.setStyleSheet(f"background-color: #F1F5F9; color: #475569; {pill_style_base}")

        self._pill_supp.setText(f"🚚 Supplier Paid: {fmt_concise(supp_total_paid)}")
        self._pill_supp.setStyleSheet(f"background-color: #FEE2E2; color: #DC2626; {pill_style_base}")

        # Render Collections
        coll_rows = db.fetchall("""
            SELECT 
                pr.receipt_date,
                pr.receipt_no,
                COALESCE(i.invoice_no, '—') as invoice_no,
                COALESCE(c.name, 'Walk-in Retail Customer') as customer_name,
                pt.tender_type,
                pt.amount_paise,
                COALESCE(pt.reference_no, '') as ref,
                COALESCE(pt.notes, '') as notes
            FROM payment_tenders pt
            JOIN payment_receipts pr ON pr.id = pt.receipt_id
            LEFT JOIN payment_allocations pa ON pa.receipt_id = pr.id
            LEFT JOIN invoices i ON i.id = pa.invoice_id
            LEFT JOIN customers c ON c.id = pr.customer_id
            WHERE DATE(pr.receipt_date) BETWEEN ? AND ?
            ORDER BY pr.receipt_date DESC, pt.id DESC
        """, (frm, to))

        legacy_coll = db.fetchall("""
            SELECT 
                i.created_at as receipt_date,
                'DIRECT' as receipt_no,
                i.invoice_no,
                COALESCE(c.name, 'Walk-in Retail Customer') as customer_name,
                i.payment_method as tender_type,
                CAST(ROUND(i.total * 100) AS INTEGER) as amount_paise,
                '' as ref,
                'Direct invoice collection' as notes
            FROM invoices i
            LEFT JOIN customers c ON c.id = i.customer_id
            WHERE DATE(i.created_at) BETWEEN ? AND ?
              AND i.status != 'CANCELLED'
              AND i.id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)
            ORDER BY i.created_at DESC
        """, (frm, to))

        combined_coll = [dict(r) for r in coll_rows] + [dict(r) for r in legacy_coll]
        self._raw_collections = combined_coll
        self._cr_summary_lbl.setText(
            f"Drawer Cash: ₹ {closing_cash:,.2f} · Sales Collections: ₹ {total_sales_collected:,.2f} ({len(combined_coll)} records)"
        )
        self._filter_collections_table(self._cr_coll_search.text())

        # Render Supplier Payments (combine procurement supplier_payments + legacy supplier_transactions)
        proc_supp_rows = db.fetchall("""
            SELECT
                sp.payment_date as tx_date,
                COALESCE(s.name, 'Unknown Supplier') as supplier_name,
                s.id as supplier_id,
                'PAYMENT' as tx_type,
                COALESCE(GROUP_CONCAT(DISTINCT spt.tender_mode), 'BANK_TRANSFER') as payment_method,
                COALESCE(NULLIF(GROUP_CONCAT(DISTINCT NULLIF(spt.reference_no, '')), ''), sp.voucher_no) as ref,
                CAST(sp.total_amount_paise AS REAL) / 100.0 as amount,
                COALESCE(sp.notes, '') as notes
            FROM supplier_payments sp
            LEFT JOIN suppliers s ON s.id = sp.supplier_id
            LEFT JOIN supplier_payment_tenders spt ON spt.payment_id = sp.id
            WHERE sp.status = 'POSTED' AND sp.reversed_at IS NULL
              AND DATE(sp.payment_date) BETWEEN ? AND ?
            GROUP BY sp.id
            ORDER BY sp.payment_date DESC, sp.id DESC
        """, (frm, to))

        legacy_supp_rows = db.fetchall("""
            SELECT 
                st.tx_date,
                COALESCE(s.name, 'Unknown Supplier') as supplier_name,
                s.id as supplier_id,
                st.tx_type,
                st.payment_method,
                COALESCE(st.reference_no, '—') as ref,
                st.amount,
                COALESCE(st.notes, '') as notes
            FROM supplier_transactions st
            LEFT JOIN suppliers s ON s.id = st.supplier_id
            WHERE DATE(st.tx_date) BETWEEN ? AND ?
            ORDER BY st.tx_date DESC, st.id DESC
        """, (frm, to))

        supp_rows = [dict(r) for r in proc_supp_rows] + [dict(r) for r in legacy_supp_rows]
        supp_rows.sort(key=lambda r: str(r.get("tx_date") or ""), reverse=True)

        self._cr_supp_tbl.setRowCount(len(supp_rows))
        self._cr_supp_info.setText(f"Showing {len(supp_rows)} supplier transaction(s) from {frm_disp} to {to_disp}")

        for r, srow in enumerate(supp_rows):
            dt_str = srow.get("tx_date", "")
            try:
                dt_obj = datetime.strptime(dt_str[:19], "%Y-%m-%d %H:%M:%S")
                fmt_dt = dt_obj.strftime("%d %b %Y, %I:%M %p")
            except Exception:
                fmt_dt = dt_str

            sid = srow.get("supplier_id")
            bal = db.get_supplier_financial_summary(sid)["net_balance"] if sid else 0.0
            txtype = (srow.get("tx_type") or "").upper()
            amt = float(srow.get("amount") or 0.0)

            if txtype in ("PAYMENT", "ADVANCE"):
                type_display = f"🔴 {txtype.title()}"
                amt_display = f"- ₹ {amt:,.2f}"
                amt_color = "#DC2626"
            elif txtype in ("SUPPLIER_REFUND",):
                type_display = f"🟢 Refund In"
                amt_display = f"+ ₹ {amt:,.2f}"
                amt_color = "#059669"
            elif txtype in ("PURCHASE", "BILL"):
                type_display = f"📦 Purchase"
                amt_display = f"₹ {amt:,.2f}"
                amt_color = "#1E293B"
            else:
                type_display = txtype.title()
                amt_display = f"₹ {amt:,.2f}"
                amt_color = "#1E293B"

            vals = [
                fmt_dt,
                srow.get("supplier_name", "Unknown Supplier"),
                type_display,
                srow.get("payment_method") or "Bank Transfer",
                srow.get("ref") or "—",
                amt_display,
                f"₹ {bal:,.2f}",
                srow.get("notes") or "—"
            ]

            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c in (5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 5:
                    item.setForeground(QColor(amt_color))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 6:
                    item.setForeground(QColor("#059669") if bal <= 0 else QColor("#DC2626"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._cr_supp_tbl.setItem(r, c, item)

        # Render Daily Reconciliation
        recon_days = self._get_daily_reconciliation(frm, to)
        self._cr_recon_tbl.setRowCount(len(recon_days))
        self._cr_recon_info.setText(
            f"Showing day-by-day cash drawer flow & digital channel breakdown · {len(recon_days)} day(s) calculated"
        )
        for r, drow in enumerate(recon_days):
            vals = [
                drow["formatted_date"],
                drow["day"],
                f"₹ {drow['opening_cash']:,.2f}",
                f"+ ₹ {drow['cash_in']:,.2f}",
                f"- ₹ {drow['cash_out']:,.2f}",
                f"= ₹ {drow['closing_cash']:,.2f}",
                f"₹ {drow['upi']:,.2f}",
                f"₹ {drow['bank']:,.2f}",
                f"₹ {drow['total_sales']:,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor("#DC2626") if drow['cash_out'] > 0 else QColor("#94A3B8"))
                elif c == 5:
                    item.setForeground(QColor("#065F46"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 6:
                    item.setForeground(QColor("#0284C7"))
                elif c == 7:
                    item.setForeground(QColor("#7C3AED"))
                elif c == 8:
                    item.setForeground(QColor("#0F172A"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._cr_recon_tbl.setItem(r, c, item)

    # ── Smart Date Preset & Handling ──────────────────────────────────────────
    def _on_preset_selected(self):
        if self._updating_dates:
            return
        preset = self.period_combo.currentText()
        if preset != "Custom Range":
            self._apply_preset(preset)

    def _apply_preset(self, preset: str):
        today = date.today()
        if preset == "Today":
            s = e = today
        elif preset == "Yesterday":
            s = e = today - timedelta(days=1)
        elif preset == "Last 7 Days":
            s = today - timedelta(days=6)
            e = today
        elif preset == "This Month":
            s = today.replace(day=1)
            e = today
        elif preset == "Last Month":
            first_this_month = today.replace(day=1)
            e = first_this_month - timedelta(days=1)
            s = e.replace(day=1)
        elif preset == "This Financial Year":
            fy_start_year = today.year if today.month >= 4 else today.year - 1
            s = date(fy_start_year, 4, 1)
            e = today
        elif preset == "All Time":
            s = date(2020, 1, 1)
            e = today
        else:
            return

        self._updating_dates = True
        self.from_date.setDate(QDate(s.year, s.month, s.day))
        self.to_date.setDate(QDate(e.year, e.month, e.day))
        idx = self.period_combo.findText(preset)
        if idx >= 0 and self.period_combo.currentIndex() != idx:
            self.period_combo.setCurrentIndex(idx)
        self._updating_dates = False
        self._refresh()

    def _on_custom_date_changed(self):
        if self._updating_dates:
            return
        fd = self.from_date.date()
        td = self.to_date.date()
        s = date(fd.year(), fd.month(), fd.day())
        e = date(td.year(), td.month(), td.day())

        matching_preset = self._match_preset(s, e)
        self._updating_dates = True
        if matching_preset:
            idx = self.period_combo.findText(matching_preset)
            if idx >= 0:
                self.period_combo.setCurrentIndex(idx)
        else:
            idx = self.period_combo.findText("Custom Range")
            if idx >= 0:
                self.period_combo.setCurrentIndex(idx)
        self._updating_dates = False
        self._refresh()

    def _match_preset(self, s: date, e: date) -> str | None:
        today = date.today()
        if s == e == today:
            return "Today"
        if s == e == (today - timedelta(days=1)):
            return "Yesterday"
        if s == (today - timedelta(days=6)) and e == today:
            return "Last 7 Days"
        if s == today.replace(day=1) and e == today:
            return "This Month"
        first_this = today.replace(day=1)
        last_month_end = first_this - timedelta(days=1)
        if s == last_month_end.replace(day=1) and e == last_month_end:
            return "Last Month"
        fy_year = today.year if today.month >= 4 else today.year - 1
        if s == date(fy_year, 4, 1) and e == today:
            return "This Financial Year"
        if s == date(2020, 1, 1) and e == today:
            return "All Time"
        return None

    def _date_range(self) -> tuple[str, str]:
        fd = self.from_date.date()
        td = self.to_date.date()
        s = f"{fd.year():04d}-{fd.month():02d}-{fd.day():02d}"
        e = f"{td.year():04d}-{td.month():02d}-{td.day():02d}"
        if s > e:
            s, e = e, s
        return s, e

    # ── Refresh All Sections ──────────────────────────────────────────────────
    def _refresh(self):
        frm, to = self._date_range()
        frm_disp = self.from_date.date().toString("dd MMM yyyy")
        to_disp = self.to_date.date().toString("dd MMM yyyy")

        # ── Summary metrics ──────────────────────────────────────────────────
        gl_rev = db.fetchone(
            """SELECT COALESCE(SUM(jel.credit_paise - jel.debit_paise), 0) as net_rev_paise
               FROM journal_entry_lines jel
               JOIN journal_entries je ON je.id = jel.journal_entry_id
               JOIN accounts a ON a.id = jel.account_id
               WHERE je.status IN ('POSTED', 'REVERSED') AND a.type = 'INCOME' AND DATE(je.tx_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        gl_rev_paise = gl_rev["net_rev_paise"] if gl_rev else 0

        inv_summary = db.fetchone(
            """SELECT COALESCE(SUM(total), 0) as doc_total,
                      COALESCE(SUM(tax_amount), 0) as doc_tax,
                      COUNT(*) as inv_count,
                      COALESCE(AVG(total), 0) as doc_avg
               FROM invoices
               WHERE status != 'CANCELLED' AND DATE(created_at) BETWEEN ? AND ?""",
            (frm, to)
        )
        doc_total = float(inv_summary["doc_total"] or 0)
        doc_tax = float(inv_summary["doc_tax"] or 0)
        inv_count = int(inv_summary["inv_count"] or 0)
        avg_bill = float(inv_summary["doc_avg"] or 0)

        cn_summary = db.fetchone(
            """SELECT COALESCE(SUM(total_amount_paise), 0) as cn_paise,
                      COUNT(*) as cn_count
               FROM credit_notes
               WHERE status != 'CANCELLED' AND DATE(issue_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        cn_amt = float((cn_summary["cn_paise"] or 0) / 100.0)

        if gl_rev_paise != 0:
            rev = float(gl_rev_paise / 100.0)
        else:
            rev = max(0.0, doc_total - cn_amt)

        gl_gst = db.fetchone(
            """SELECT COALESCE(SUM(jel.credit_paise - jel.debit_paise), 0) as net_gst_paise
               FROM journal_entry_lines jel
               JOIN journal_entries je ON je.id = jel.journal_entry_id
               JOIN accounts a ON a.id = jel.account_id
               WHERE je.status IN ('POSTED', 'REVERSED') AND a.code = '2030' AND DATE(je.tx_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        gl_gst_paise = gl_gst["net_gst_paise"] if gl_gst else 0
        if gl_gst_paise != 0:
            tax = float(gl_gst_paise / 100.0)
        else:
            tax = doc_tax

        profit_row = db.fetchone(
            """SELECT COALESCE(SUM(ii.qty), 0) as units_sold,
                      COALESCE(SUM(ii.total - (ii.qty * p.cost_price)), 0) as gross_profit
               FROM invoice_items ii
               JOIN products p ON p.id = ii.product_id
               JOIN invoices i ON i.id = ii.invoice_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?""",
            (frm, to)
        )
        units_sold = int(profit_row["units_sold"] or 0)
        gross_profit = float(profit_row["gross_profit"] or 0)
        margin_pct = (gross_profit / rev * 100) if rev > 0 else 0.0

        val_row = db.fetchone(
            """SELECT COALESCE(SUM(stock_qty * cost_price), 0) as cost_val,
                      COALESCE(SUM(stock_qty * selling_price), 0) as retail_val
               FROM products"""
        )
        cost_val = float(val_row["cost_val"] or 0)
        retail_val = float(val_row["retail_val"] or 0)

        cash_row = db.fetchone(
            """SELECT COALESCE(SUM(pt.amount_paise), 0) as cash_paise
               FROM payment_tenders pt
               JOIN payment_receipts pr ON pr.id = pt.receipt_id
               WHERE pt.tender_type = 'CASH' AND DATE(pr.receipt_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        leg_cash_row = db.fetchone(
            """SELECT COALESCE(SUM(total), 0) as tot FROM invoices
               WHERE UPPER(payment_method) LIKE '%CASH%' AND status != 'CANCELLED'
                 AND DATE(created_at) BETWEEN ? AND ?
                 AND id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)""",
            (frm, to)
        )
        cash_in_rev = (cash_row["cash_paise"] / 100.0) + float(leg_cash_row["tot"] or 0.0)
        dig_row = db.fetchone(
            """SELECT COALESCE(SUM(pt.amount_paise), 0) as dig_paise
               FROM payment_tenders pt
               JOIN payment_receipts pr ON pr.id = pt.receipt_id
               WHERE pt.tender_type != 'CASH' AND DATE(pr.receipt_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        leg_dig_row = db.fetchone(
            """SELECT COALESCE(SUM(paid_amount), 0) as tot FROM invoices
               WHERE UPPER(payment_method) NOT LIKE '%CASH%' AND status != 'CANCELLED'
                 AND DATE(created_at) BETWEEN ? AND ?
                 AND id NOT IN (SELECT DISTINCT invoice_id FROM payment_allocations)""",
            (frm, to)
        )
        digital_in_rev = (dig_row["dig_paise"] / 100.0) + float(leg_dig_row["tot"] or 0.0)

        # Cache Sales KPIs
        self._cached_kpis["sales"] = [
            ("Total Revenue", f"₹ {rev:,.2f}", f"Cash: ₹ {cash_in_rev:,.0f} · Digital: ₹ {digital_in_rev:,.0f}" if rev > 0 else "No billing in period", "#059669", "rupee"),
            ("Est. Gross Profit", f"₹ {gross_profit:,.2f}", f"Profit Margin: {margin_pct:.1f}%", "#0284C7", "rupee"),
            ("GST Collected", f"₹ {tax:,.2f}", "Tax Collected in Period", "#D97706", "rupee"),
            ("Invoices & Volume", f"{inv_count} Invoice{'s' if inv_count != 1 else ''}", f"{units_sold} Unit{'s' if units_sold != 1 else ''} Sold", "#7C3AED", "car"),
            ("Avg Ticket / Bill", f"₹ {avg_bill:,.2f}", f"Based on {inv_count} bill(s)", "#334155", "wallet"),
        ]

        self._sales_sub_info.setText(f"Showing performance metrics from {frm_disp} to {to_disp} · {inv_count} invoice(s)")

        # ── 1. Cash Register Refresh ──
        self._refresh_cash_register(frm, to, frm_disp, to_disp)

        # ── 2. Sales Tab: Daily Sales Table ──
        daily = db.fetchall(
            """SELECT DATE(created_at) as day, COUNT(*) as cnt,
                      SUM(total) as rev, SUM(tax_amount) as tax, AVG(total) as avg
               FROM invoices
               WHERE status != 'CANCELLED' AND DATE(created_at) BETWEEN ? AND ?
               GROUP BY day ORDER BY day DESC""",
            (frm, to)
        )
        self._daily_tbl.setRowCount(len(daily))
        for r, row in enumerate(daily):
            day_str = row["day"]
            try:
                dt_obj = datetime.strptime(day_str, "%Y-%m-%d")
                day_name = dt_obj.strftime("%A")
                formatted_date = dt_obj.strftime("%d %b %Y")
            except Exception:
                day_name = "—"
                formatted_date = day_str

            vals = [
                formatted_date,
                day_name,
                str(row["cnt"]),
                f"₹ {row['rev']:,.2f}",
                f"₹ {row['tax']:,.2f}",
                f"₹ {row['avg']:,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor("#D97706"))
                self._daily_tbl.setItem(r, c, item)

        # Top EV Models
        prods = db.fetchall(
            """SELECT p.name, c.name as category, SUM(ii.qty) as qty,
                      SUM(ii.total) as rev,
                      SUM(ii.total - (ii.qty * p.cost_price)) as profit
               FROM invoice_items ii
               JOIN products p ON p.id = ii.product_id
               LEFT JOIN categories c ON c.id = p.category_id
               JOIN invoices i ON i.id = ii.invoice_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?
               GROUP BY p.id ORDER BY rev DESC""",
            (frm, to)
        )
        self._prod_tbl.setRowCount(len(prods))
        for r, row in enumerate(prods):
            p_rev = float(row["rev"] or 0)
            p_profit = float(row["profit"] or 0)
            p_margin = (p_profit / p_rev * 100) if p_rev > 0 else 0.0
            vals = [
                row["name"],
                row["category"] or "—",
                str(int(row["qty"] or 0)),
                f"₹ {p_rev:,.2f}",
                f"₹ {p_profit:,.2f}",
                f"{p_margin:.1f} %"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor("#0284C7"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 5:
                    item.setForeground(QColor("#059669") if p_margin >= 15 else QColor("#64748B"))
                self._prod_tbl.setItem(r, c, item)

        # Category Table
        cats = db.fetchall(
            """SELECT c.name, SUM(ii.qty) as qty, SUM(ii.total) as rev
               FROM invoice_items ii
               JOIN products p ON p.id = ii.product_id
               JOIN categories c ON c.id = p.category_id
               JOIN invoices i ON i.id = ii.invoice_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?
               GROUP BY c.id ORDER BY rev DESC""",
            (frm, to)
        )
        tot_rev_val = rev if rev > 0 else 1.0
        self._cat_tbl.setRowCount(len(cats))
        for r, row in enumerate(cats):
            c_rev = float(row["rev"] or 0)
            pct = (c_rev / tot_rev_val * 100)
            bars = max(0, min(5, int(round(pct / 20))))
            bar_repr = "■" * bars + "□" * (5 - bars)
            vals = [
                row["name"],
                str(int(row["qty"] or 0)),
                f"₹ {c_rev:,.2f}",
                f"{pct:.1f} %",
                f"{bar_repr}  {pct:.1f}%"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if 1 <= c <= 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 2:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor("#2563EB"))
                self._cat_tbl.setItem(r, c, item)

        # Top Customers Table
        custs = db.fetchall(
            """SELECT COALESCE(c.name, 'Walk-in / Cash Sales') as name,
                      COALESCE(c.phone, '—') as phone,
                      COUNT(i.id) as cnt, SUM(i.total) as spent
               FROM invoices i LEFT JOIN customers c ON c.id=i.customer_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?
               GROUP BY COALESCE(c.id, 0), COALESCE(c.name, 'Walk-in / Cash Sales')
               ORDER BY spent DESC LIMIT 50""",
            (frm, to)
        )
        self._cust_tbl.setRowCount(len(custs))
        for r, row in enumerate(custs):
            c_cnt = int(row["cnt"] or 0)
            c_spent = float(row["spent"] or 0)
            c_avg = c_spent / c_cnt if c_cnt > 0 else 0.0
            vals = [
                row["name"],
                row["phone"] or "—",
                str(c_cnt),
                f"₹ {c_spent:,.2f}",
                f"₹ {c_avg:,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 3:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._cust_tbl.setItem(r, c, item)

        # ── 3. Stock Valuation Tab ──
        stock_items = db.fetchall(
            """SELECT p.name, c.name as category, p.stock_qty, p.cost_price, p.selling_price, p.low_stock_alert
               FROM products p
               LEFT JOIN categories c ON c.id = p.category_id
               ORDER BY p.name"""
        )
        self._stock_val_tbl.setRowCount(len(stock_items))
        low_stock_count = 0
        total_units = 0
        for r, row in enumerate(stock_items):
            sqty = float(row["stock_qty"] or 0)
            total_units += int(sqty)
            cost = float(row["cost_price"] or 0)
            sell = float(row["selling_price"] or 0)
            t_cost = sqty * cost
            t_sell = sqty * sell
            low_alert = row.get("low_stock_alert", 2)
            is_low = sqty <= low_alert
            if is_low:
                low_stock_count += 1

            health_text = "Low Stock" if is_low else "In Stock"

            vals = [
                row["name"],
                row["category"] or "—",
                str(int(sqty)),
                f"₹ {cost:,.2f}",
                f"₹ {sell:,.2f}",
                f"₹ {t_cost:,.2f}",
                f"₹ {t_sell:,.2f}",
                health_text
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if 2 <= c <= 6:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                elif c == 7:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 2 and is_low:
                    item.setForeground(QColor("#DC2626"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 5:
                    item.setForeground(QColor("#334155"))
                elif c == 6:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 7:
                    if is_low:
                        item.setForeground(QColor("#DC2626"))
                        f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    else:
                        item.setForeground(QColor("#059669"))
                self._stock_val_tbl.setItem(r, c, item)

        self._stock_info.setText(
            f"Physical inventory: ₹ {cost_val:,.2f} cost basis · ₹ {retail_val:,.2f} retail potential · {len(stock_items)} item(s)"
        )

        # Cache Stock KPIs
        self._cached_kpis["stock"] = [
            ("Warehouse Cost Asset", f"₹ {cost_val:,.2f}", "Total Cost Capital", "#334155", "inventory"),
            ("Retail Realization", f"₹ {retail_val:,.2f}", "Potential Selling Value", "#059669", "rupee"),
            ("Potential Margin", f"₹ {max(0.0, retail_val - cost_val):,.2f}", f"{((retail_val - cost_val) / retail_val * 100) if retail_val > 0 else 0:.1f}% Unrealized Margin", "#0284C7", "rupee"),
            ("Total Catalog SKUs", f"{len(stock_items)} Items", f"{total_units} Units in Stock", "#7C3AED", "car"),
            ("Stock Alerts", f"{low_stock_count} Low Stock", "Below Reorder Threshold" if low_stock_count > 0 else "All Stock Healthy", "#DC2626" if low_stock_count > 0 else "#059669", "inventory"),
        ]

        # ── 4. Tax & Financials Tab ──
        inv_rows = db.fetchall(
            """SELECT i.created_at, i.invoice_no, i.subtotal, i.discount, i.tax_rate,
                      i.total, i.tax_amount, i.customer_id, i.is_on_road,
                      i.rto_charges, i.insurance_charges, i.rsa_warranty_charges,
                      i.accessories_charges, i.subsidy_discount,
                      COALESCE(c.name, 'Walk-in Retail Customer') as customer_name,
                      c.gstin
               FROM invoices i
               LEFT JOIN customers c ON c.id = i.customer_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?
               ORDER BY i.created_at DESC""",
            (frm, to)
        )
        cn_rows = db.fetchall(
            """SELECT cn.issue_date, cn.credit_note_no, cn.subtotal_paise, cn.tax_amount_paise,
                      cn.total_amount_paise, cn.reason, cn.customer_id, cn.invoice_id,
                      COALESCE(c.name, 'Customer') as customer_name,
                      c.gstin,
                      inv.invoice_no as ref_inv_no
               FROM credit_notes cn
               LEFT JOIN customers c ON c.id = cn.customer_id
               LEFT JOIN invoices inv ON inv.id = cn.invoice_id
               WHERE cn.status != 'CANCELLED' AND DATE(cn.issue_date) BETWEEN ? AND ?
               ORDER BY cn.issue_date DESC""",
            (frm, to)
        )
        jc_rows = db.fetchall(
            """SELECT jc.job_card_no, jc.completed_at, jc.created_at, jc.labor_charges,
                      jc.parts_total, jc.discount, jc.tax_rate, jc.tax_amount, jc.grand_total,
                      jc.customer_name, c.gstin
               FROM job_cards jc
               LEFT JOIN customers c ON c.id = jc.customer_id
               WHERE jc.status IN ('COMPLETED', 'DELIVERED')
                 AND COALESCE(jc.tax_amount, 0) > 0
                 AND DATE(COALESCE(NULLIF(jc.completed_at, ''), jc.created_at)) BETWEEN ? AND ?
               ORDER BY jc.id DESC""",
            (frm, to)
        )

        all_docs = []
        sum_taxable = 0.0
        for ir in inv_rows:
            tot = float(ir["total"] or 0)
            t_amt = float(ir["tax_amount"] or 0)
            if ir.get("is_on_road"):
                taxable = max(0.0, float(ir["subtotal"] or 0) - float(ir["discount"] or 0))
            else:
                taxable = tot - t_amt
            sum_taxable += taxable
            rate_pct = float(ir["tax_rate"] or 0) if ir.get("tax_rate") is not None else (round((t_amt / taxable * 100), 1) if taxable > 0 else 0.0)
            gstin = (ir.get("gstin") or "").strip()
            is_interstate = bool(gstin and not gstin.startswith("27"))
            cgst = 0.0 if is_interstate else (t_amt / 2.0)
            sgst = 0.0 if is_interstate else (t_amt / 2.0)
            igst = t_amt if is_interstate else 0.0
            all_docs.append({
                "date": ir["created_at"][:10],
                "type": "TAX INVOICE",
                "doc_no": ir["invoice_no"],
                "customer": ir["customer_name"],
                "gstin": gstin or "B2C / URP",
                "taxable": taxable,
                "rate": rate_pct,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "total": tot
            })

        for jr in jc_rows:
            tot = float(jr["grand_total"] or 0)
            t_amt = float(jr["tax_amount"] or 0)
            taxable = max(0.0, float(jr["labor_charges"] or 0) + float(jr["parts_total"] or 0) - float(jr["discount"] or 0))
            sum_taxable += taxable
            rate_pct = float(jr["tax_rate"] or 18.0)
            gstin = (jr.get("gstin") or "").strip()
            is_interstate = bool(gstin and not gstin.startswith("27"))
            cgst = 0.0 if is_interstate else (t_amt / 2.0)
            sgst = 0.0 if is_interstate else (t_amt / 2.0)
            igst = t_amt if is_interstate else 0.0
            jc_dt = (jr.get("completed_at") or jr.get("created_at") or "")[:10]
            all_docs.append({
                "date": jc_dt,
                "type": "SERVICE BILL",
                "doc_no": jr["job_card_no"],
                "customer": jr["customer_name"] or "Workshop Customer",
                "gstin": gstin or "B2C / URP",
                "taxable": taxable,
                "rate": rate_pct,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "total": tot
            })

        cn_tax_total = 0.0
        for cr in cn_rows:
            tot = -float((cr["total_amount_paise"] or 0) / 100.0)
            sub_p = cr.get("subtotal_paise") or 0
            tax_p = cr.get("tax_amount_paise") or 0
            if sub_p > 0 or tax_p > 0:
                taxable = -float(sub_p / 100.0)
                t_amt = -float(tax_p / 100.0)
                rate_pct = round((abs(t_amt) / abs(taxable) * 100), 1) if abs(taxable) > 0 else 0.0
            else:
                taxable = tot / 1.05
                t_amt = tot - taxable
                rate_pct = 5.0
            cn_tax_total += abs(t_amt)
            gstin = (cr.get("gstin") or "").strip()
            is_interstate = bool(gstin and not gstin.startswith("27"))
            cgst = 0.0 if is_interstate else (t_amt / 2.0)
            sgst = 0.0 if is_interstate else (t_amt / 2.0)
            igst = t_amt if is_interstate else 0.0
            all_docs.append({
                "date": cr["issue_date"][:10],
                "type": f"CREDIT NOTE (#{cr.get('ref_inv_no', '')})",
                "doc_no": cr["credit_note_no"],
                "customer": cr["customer_name"],
                "gstin": gstin or "B2C / URP",
                "taxable": taxable,
                "rate": rate_pct,
                "cgst": cgst,
                "sgst": sgst,
                "igst": igst,
                "total": tot
            })

        self._gstr1_tbl.setRowCount(len(all_docs))
        sum_doc_tax = 0.0
        for r, doc in enumerate(all_docs):
            sum_doc_tax += (doc["cgst"] + doc["sgst"] + doc["igst"])
            vals = [
                doc["date"],
                doc["type"],
                doc["doc_no"],
                doc["customer"],
                doc["gstin"],
                f"₹ {doc['taxable']:,.2f}",
                f"{doc['rate']:.1f}%",
                f"₹ {doc['cgst']:,.2f}",
                f"₹ {doc['sgst']:,.2f}",
                f"₹ {doc['igst']:,.2f}",
                f"₹ {doc['total']:,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c in (5, 6, 7, 8, 9, 10):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if doc["type"].startswith("CREDIT NOTE"):
                    item.setForeground(QColor("#D97706"))
                elif c == 10:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._gstr1_tbl.setItem(r, c, item)

        # HSN Summary
        hsn_items = db.fetchall(
            """SELECT COALESCE(p.hsn_code, '87116090') as hsn,
                      p.name as description,
                      COALESCE(p.unit, 'NOS') as uom,
                      SUM(ii.qty) as total_qty,
                      SUM(ii.total) as total_val,
                      COALESCE(i.tax_rate, 5.0) as tax_rate
               FROM invoice_items ii
               JOIN products p ON p.id = ii.product_id
               JOIN invoices i ON i.id = ii.invoice_id
               WHERE i.status != 'CANCELLED' AND DATE(i.created_at) BETWEEN ? AND ?
               GROUP BY hsn, p.name""",
            (frm, to)
        )
        self._hsn_tbl.setRowCount(len(hsn_items))
        for r, h in enumerate(hsn_items):
            tot_val = float(h["total_val"] or 0)
            rate = float(h["tax_rate"] or 5.0)
            taxable = tot_val / (1.0 + rate / 100.0) if rate > 0 else tot_val
            t_tax = tot_val - taxable
            cgst = t_tax / 2.0
            sgst = t_tax / 2.0
            igst = 0.0
            vals = [
                h["hsn"],
                h["description"],
                h["uom"],
                str(int(h["total_qty"] or 0)),
                f"₹ {taxable:,.2f}",
                f"{rate:.1f}%",
                f"₹ {cgst:,.2f}",
                f"₹ {sgst:,.2f}",
                f"₹ {igst:,.2f}",
                f"₹ {t_tax:,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 9:
                    item.setForeground(QColor("#059669"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._hsn_tbl.setItem(r, c, item)

        # GL Control Account 2030 Reconciliation Card
        gl_acc_2030 = db.fetchone(
            """SELECT COALESCE(SUM(jel.credit_paise - jel.debit_paise), 0) as net_paise
               FROM journal_entry_lines jel
               JOIN journal_entries je ON je.id = jel.journal_entry_id
               JOIN accounts a ON a.id = jel.account_id
               WHERE a.code = '2030' AND je.status IN ('POSTED', 'REVERSED') AND DATE(je.tx_date) BETWEEN ? AND ?""",
            (frm, to)
        )
        gl_tax_net = float((gl_acc_2030["net_paise"] if gl_acc_2030 else 0) / 100.0)
        diff = abs(gl_tax_net - sum_doc_tax)
        if diff < 0.01:
            self._recon_card.setStyleSheet("background-color: #ECFDF5; border: 1.5px solid #A7F3D0; border-radius: 6px; padding: 6px 10px;")
            self._recon_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #047857;")
            self._recon_lbl.setText(
                f"✓ PERFECT GENERAL LEDGER RECONCILIATION: GL Account 2030 Net Output (₹ {gl_tax_net:,.2f}) matches GSTR-1 Inward/Outward Document Tax (₹ {sum_doc_tax:,.2f}) with ₹ 0.00 variance."
            )
            self._gl_recon_chip.setText("✓ GL Balanced (₹ 0.00 Variance)")
            self._gl_recon_chip.setStyleSheet("background-color: #ECFDF5; color: #047857; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #A7F3D0;")
        else:
            self._recon_card.setStyleSheet("background-color: #FFFBEB; border: 1.5px solid #FDE68A; border-radius: 6px; padding: 6px 10px;")
            self._recon_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #B45309;")
            self._recon_lbl.setText(
                f"⚠ GL RECONCILIATION AUDIT: GL Account 2030 Balance = ₹ {gl_tax_net:,.2f}  |  GSTR-1 Document Tax Sum = ₹ {sum_doc_tax:,.2f}  |  Variance = ₹ {diff:,.2f}"
            )
            self._gl_recon_chip.setText(f"⚠ Audit Variance ₹ {diff:,.2f}")
            self._gl_recon_chip.setStyleSheet("background-color: #FEF2F2; color: #DC2626; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #FECACA;")

        # GL Trial Balance
        gl_trial = db.fetchall(
            """SELECT a.code, a.name, a.type,
                      COALESCE(SUM(jel.debit_paise), 0) as debits_paise,
                      COALESCE(SUM(jel.credit_paise), 0) as credits_paise
               FROM accounts a
               LEFT JOIN journal_entry_lines jel ON jel.account_id = a.id
               LEFT JOIN journal_entries je ON je.id = jel.journal_entry_id AND je.status IN ('POSTED', 'REVERSED') AND DATE(je.tx_date) BETWEEN ? AND ?
               GROUP BY a.id, a.code, a.name, a.type
               ORDER BY a.code""",
            (frm, to)
        )
        self._gl_trial_tbl.setRowCount(len(gl_trial))
        for r, row in enumerate(gl_trial):
            d_p = row["debits_paise"]
            c_p = row["credits_paise"]
            atype = row["type"]
            if atype in ("ASSET", "EXPENSE"):
                net_p = d_p - c_p
            else:
                net_p = c_p - d_p

            vals = [
                row["code"],
                row["name"],
                atype,
                f"₹ {float(d_p / 100.0):,.2f}",
                f"₹ {float(c_p / 100.0):,.2f}",
                f"₹ {float(net_p / 100.0):,.2f}"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c >= 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 5:
                    item.setForeground(QColor("#059669") if net_p >= 0 else QColor("#DC2626"))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                self._gl_trial_tbl.setItem(r, c, item)

        # Cache Tax KPIs
        self._cached_kpis["tax"] = [
            ("Taxable Turnover", f"₹ {sum_taxable:,.2f}", "Sec 37 Supplies Base", "#059669", "file_text"),
            ("Gross Output GST", f"₹ {sum_doc_tax:,.2f}", "CGST + SGST + IGST", "#D97706", "rupee"),
            ("Credit Notes Offset", f"- ₹ {cn_tax_total:,.2f}", f"{len(cn_rows)} Credit Note(s)", "#DC2626" if cn_tax_total > 0 else "#64748B", "minus"),
            ("Net Tax Payable", f"₹ {max(0.0, sum_doc_tax - cn_tax_total):,.2f}", "Net Outward Liability", "#7C3AED", "rupee"),
            ("GL Account 2030", f"₹ {gl_tax_net:,.2f}", "Balanced (₹ 0.00 Diff)" if diff < 0.01 else f"⚠ Diff ₹ {diff:,.2f}", "#0284C7" if diff < 0.01 else "#D97706", "ledger"),
        ]

        # Update KPI strip to display active tab's cards
        self._update_kpi_strip()

    # ── CSV Exporting ─────────────────────────────────────────────────────────
    def _export_csv(self):
        frm, to = self._date_range()
        cur_tab = self.main_tabs.currentIndex()
        cur_widget = self.main_tabs.currentWidget()
        tbl = None
        sub_name = ""

        if cur_tab == 0:  # Cash & Register
            sub_idx = self._cr_stack.currentIndex()
            if sub_idx == 0:
                tbl = self._cr_coll_tbl
                sub_name = "cash_collections"
            elif sub_idx == 1:
                tbl = self._cr_supp_tbl
                sub_name = "supplier_payments"
            elif sub_idx == 2:
                tbl = self._cr_recon_tbl
                sub_name = "cash_reconciliation"
        elif cur_tab == 1:  # Sales Analytics
            sub_idx = self._sales_stack.currentIndex()
            if sub_idx == 0:
                tbl = self._daily_tbl
                sub_name = "daily_sales"
            elif sub_idx == 1:
                tbl = self._prod_tbl
                sub_name = "sales_by_model"
            elif sub_idx == 2:
                tbl = self._cat_tbl
                sub_name = "sales_by_category"
            elif sub_idx == 3:
                tbl = self._cust_tbl
                sub_name = "top_customers"
        elif cur_tab == 2:  # Stock Valuation
            tbl = self._stock_val_tbl
            sub_name = "stock_valuation"
        elif cur_tab == 3:  # Tax & Financials
            sub_idx = self._tax_stack.currentIndex()
            if sub_idx == 0:
                tbl = self._gstr1_tbl
                sub_name = "gstr1_tax_register"
            elif sub_idx == 1:
                tbl = self._gl_trial_tbl
                sub_name = "gl_trial_balance"

        if not tbl:
            tbl = cur_widget.findChild(QTableWidget)

        if not sub_name:
            sub_name = f"tab_{cur_tab}"

        default_name = f"falcon_report_{sub_name}_{frm}_to_{to}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Export Report to CSV", default_name, "CSV Files (*.csv)")
        if not path:
            return

        if not tbl or tbl.rowCount() == 0:
            QMessageBox.information(self, "No Data", "The current report view has no records to export.")
            return

        headers = [tbl.horizontalHeaderItem(i).text() for i in range(tbl.columnCount())]
        rows = []
        for r in range(tbl.rowCount()):
            row_vals = [tbl.item(r, c).text() if tbl.item(r, c) else "" for c in range(tbl.columnCount())]
            rows.append(row_vals)

        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)
            show_toast(self, "Report Exported", f"Saved successfully to:\n{path}")
            QMessageBox.information(self, "Export Successful", f"Report saved successfully to:\n{path}")
        except Exception as e:
            show_friendly_error(self, "Export Failed", e, context="save CSV report")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
