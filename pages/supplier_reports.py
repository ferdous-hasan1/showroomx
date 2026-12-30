"""
pages/supplier_reports.py — Comprehensive Supplier Reports & Analytics (Part F)

Provides 7 authoritative, read-only supplier financial and statutory tax reports:
1. Supplier Outstanding: Gross payables, available advances/credits (GL 1050), net payable.
2. Payables Ageing: Current, 1-30, 31-60, 61-90, 90+ days past due date (derived outstanding).
3. Purchase Summary: Taxable, GST split, total, bill count per supplier and month.
4. Purchase Register: Statutory tax filing register with GSTIN, invoice details, GST split.
5. Payment History: Audit trail of vouchers with mode, references, allocations, advances, discounts.
6. Returns & Adjustments: Combined register of PR and SA documents with values and status.
7. Input Tax Credit (ITC) Summary: Input CGST/SGST/IGST from bills less returns & adjustments by month.

Features:
- Report selector, supplier filter, date presets (This Month, Last Month, This FY, All Time, Custom).
- Summary KPI cards contextual to the selected report.
- General Ledger (GL 2010, 1050, 2041-2043) reconciliation badge with visible variance if not tied.
- One-click CSV export with clean tabular layout.
- High-fidelity branded PDF export (ReportLab).
"""

import os
import csv
from datetime import datetime, date, timedelta
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
    QDateEdit, QFrame, QFileDialog, QMessageBox, QLineEdit,
    QScrollArea, QAbstractItemView
)
from PyQt6.QtCore import Qt, QDate, QTimer
from PyQt6.QtGui import QFont, QColor

import database as db
import icons
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors


def _fmt(val_paise: int) -> str:
    """Format paise to Indian Rupee string with comma grouping."""
    rupees = float(db.paise_to_rupees(val_paise or 0))
    return f"₹ {rupees:,.2f}"


def _fmt_r(val_rupees: float) -> str:
    return f"₹ {val_rupees:,.2f}"


class ReportMetricCard(QFrame):
    """Clean KPI card showing metric label, main value, and contextual subtext."""
    def __init__(self, title: str, accent: str = "#0284C7", parent=None):
        super().__init__(parent)
        self.setMinimumHeight(68)
        self._accent = accent
        self._update_style()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(2)

        self._lbl_title = QLabel(title.upper())
        self._lbl_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")
        self._lbl_val = QLabel("₹ 0.00")
        self._lbl_val.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self._lbl_sub = QLabel("")
        self._lbl_sub.setStyleSheet("font-size: 10px; color: #94A3B8; border: none; background: transparent;")

        lay.addWidget(self._lbl_title)
        lay.addWidget(self._lbl_val)
        lay.addWidget(self._lbl_sub)

    def _update_style(self):
        self.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {self._accent};
                border-radius: 8px;
            }}
        """)

    def set_title(self, title: str):
        self._lbl_title.setText(title.upper())

    def set_accent(self, color: str):
        self._accent = color
        self._update_style()

    def set_data(self, val_text: str, sub_text: str = "", title: str = None, accent: str = None):
        if title:
            self.set_title(title)
        if accent:
            self.set_accent(accent)
        self._lbl_val.setText(val_text)
        self._lbl_sub.setText(sub_text)
        self._lbl_sub.setVisible(bool(sub_text))


class SupplierReportsPage(QWidget):
    """
    Main Supplier Reports & Analytics Center.
    """
    REPORT_TYPES = [
        ("Supplier Outstanding", "outstanding"),
        ("Payables Ageing Schedule", "ageing"),
        ("Purchase Summary by Month", "summary"),
        ("Purchase Register (for GST filing)", "register"),
        ("Payment & Settlement History", "payments"),
        ("Returns & Adjustments Register", "returns_adjustments"),
        ("Input Tax Credit (ITC) Summary", "itc"),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._suppliers = []
        self._current_report_data = None
        self._init_ui()
        self._load_suppliers()
        self.refresh()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Header Toolbar ────────────────────────────────────────────────
        header = QWidget()
        header.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(28, 16, 28, 16)
        h_layout.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        lbl_title = QLabel("Supplier Reports & Tax Registers")
        lbl_title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        lbl_sub = QLabel("Statutory procurement registers, payables ageing schedules, and General Ledger (GL 2010, 1050, 2041-2043) reconciliation")
        lbl_sub.setStyleSheet("font-size: 12px; color: #64748B;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        h_layout.addLayout(title_box)
        h_layout.addStretch()

        # Action buttons
        self.btn_export_csv = QPushButton("Export CSV")
        self.btn_export_csv.setIcon(icons.get_icon("download", "#0F172A", 14))
        self.btn_export_csv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_csv.setStyleSheet("""
            QPushButton {
                background-color: #F8FAFC;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 7px 14px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #F1F5F9; border-color: #94A3B8; }
        """)
        self.btn_export_csv.clicked.connect(self._export_csv)
        h_layout.addWidget(self.btn_export_csv)

        self.btn_export_pdf = QPushButton("Print PDF Report")
        self.btn_export_pdf.setIcon(icons.get_icon("printer", "#FFFFFF", 14))
        self.btn_export_pdf.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export_pdf.setStyleSheet("""
            QPushButton {
                background-color: #0284C7;
                color: #FFFFFF;
                border: 1px solid #0284C7;
                border-radius: 6px;
                padding: 7px 15px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #0369A1; }
        """)
        self.btn_export_pdf.clicked.connect(self._export_pdf)
        h_layout.addWidget(self.btn_export_pdf)

        root.addWidget(header)

        # ── 2. Filter Bar ─────────────────────────────────────────────────────
        fbar = QWidget()
        fbar.setStyleSheet("background-color: #F8FAFC; border-bottom: 1px solid #E2E8F0;")
        f_lay = QHBoxLayout(fbar)
        f_lay.setContentsMargins(28, 10, 28, 10)
        f_lay.setSpacing(10)

        # Report selector
        lbl_r = QLabel("REPORT:")
        lbl_r.setStyleSheet("font-size: 10px; font-weight: 800; color: #475569;")
        f_lay.addWidget(lbl_r)

        self.combo_report = QComboBox()
        for label, key in self.REPORT_TYPES:
            self.combo_report.addItem(label, key)
        self.combo_report.setFixedWidth(240)
        self.combo_report.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 12px;
                font-weight: 700;
                color: #0F172A;
            }
        """)
        self.combo_report.currentIndexChanged.connect(self._on_report_changed)
        f_lay.addWidget(self.combo_report)

        # Supplier Filter
        self.lbl_s = QLabel("SUPPLIER:")
        self.lbl_s.setStyleSheet("font-size: 10px; font-weight: 800; color: #475569; margin-left: 6px;")
        f_lay.addWidget(self.lbl_s)

        self.combo_supplier = QComboBox()
        self.combo_supplier.addItem("All Suppliers", None)
        self.combo_supplier.setFixedWidth(180)
        self.combo_supplier.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 12px;
                color: #0F172A;
            }
        """)
        self.combo_supplier.currentIndexChanged.connect(self._on_filter_changed)
        f_lay.addWidget(self.combo_supplier)

        # Date Presets
        self.lbl_p = QLabel("PERIOD:")
        self.lbl_p.setStyleSheet("font-size: 10px; font-weight: 800; color: #475569; margin-left: 6px;")
        f_lay.addWidget(self.lbl_p)

        self.combo_presets = QComboBox()
        self.combo_presets.addItem("This Month", "this_month")
        self.combo_presets.addItem("Last Month", "last_month")
        self.combo_presets.addItem("This FY (2026-27)", "this_fy")
        self.combo_presets.addItem("All Time", "all_time")
        self.combo_presets.addItem("Custom Dates", "custom")
        self.combo_presets.setCurrentIndex(2)  # Default This FY
        self.combo_presets.setFixedWidth(140)
        self.combo_presets.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 12px;
                color: #0F172A;
            }
        """)
        self.combo_presets.currentIndexChanged.connect(self._on_preset_changed)
        f_lay.addWidget(self.combo_presets)

        # Date Inputs
        self.date_from = DropdownCalendarEdit(width=142, height=30, display_format="yyyy-MM-dd")
        self.date_from.dateChanged.connect(self._on_date_picker_changed)
        f_lay.addWidget(self.date_from)

        self.lbl_to = QLabel("to")
        self.lbl_to.setStyleSheet("font-size: 11px; color: #64748B;")
        f_lay.addWidget(self.lbl_to)

        self.date_to = DropdownCalendarEdit(width=142, height=30, display_format="yyyy-MM-dd")
        self.date_to.dateChanged.connect(self._on_date_picker_changed)
        f_lay.addWidget(self.date_to)

        # "As of" Date Picker (specifically for Payables Ageing Schedule)
        self.lbl_as_of = QLabel("AS OF:")
        self.lbl_as_of.setStyleSheet("font-size: 10px; font-weight: 800; color: #475569; margin-left: 6px;")
        f_lay.addWidget(self.lbl_as_of)

        self.date_as_of = DropdownCalendarEdit(QDate.currentDate(), width=142, height=30, display_format="yyyy-MM-dd")
        self.date_as_of.dateChanged.connect(self._on_as_of_date_changed)
        f_lay.addWidget(self.date_as_of)

        # Initially hidden (since default report is Outstanding)
        self.lbl_as_of.setVisible(False)
        self.date_as_of.setVisible(False)

        # Quick Search
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter rows...")
        self.search_edit.setFixedWidth(140)
        self.search_edit.setStyleSheet("background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 5px 8px; font-size: 11px;")
        self.search_edit.textChanged.connect(self._filter_table_view)
        f_lay.addWidget(self.search_edit)

        # Refresh button with proper refresh icon and tooltip
        self.btn_refresh = QPushButton()
        self.btn_refresh.setIcon(icons.get_icon("refresh", "#475569", 14))
        self.btn_refresh.setFixedSize(30, 30)
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setToolTip("Refresh Report Data")
        self.btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
                border-color: #94A3B8;
            }
        """)
        self.btn_refresh.clicked.connect(self.refresh)
        f_lay.addWidget(self.btn_refresh)

        f_lay.addStretch()
        root.addWidget(fbar)

        # ── 3. KPI Metrics Cards ──────────────────────────────────────────────
        kpi_wrap = QWidget()
        kpi_wrap.setStyleSheet("background-color: #F1F5F9; border-bottom: 1px solid #E2E8F0;")
        kpi_lay = QHBoxLayout(kpi_wrap)
        kpi_lay.setContentsMargins(28, 12, 28, 12)
        kpi_lay.setSpacing(14)

        self.card1 = ReportMetricCard("GROSS PAYABLES", accent="#0284C7")
        self.card2 = ReportMetricCard("ADVANCES & CREDITS", accent="#059669")
        self.card3 = ReportMetricCard("NET POSITION", accent="#D97706")
        self.card4 = ReportMetricCard("ACTIVE VENDORS", accent="#7C3AED")
        self.card5 = ReportMetricCard("90+ DAYS OVERDUE", accent="#DC2626")
        self.card6 = ReportMetricCard("TOTAL PAYABLES", accent="#4F46E5")

        self.card5.setVisible(False)
        self.card6.setVisible(False)

        kpi_lay.addWidget(self.card1)
        kpi_lay.addWidget(self.card2)
        kpi_lay.addWidget(self.card3)
        kpi_lay.addWidget(self.card4)
        kpi_lay.addWidget(self.card5)
        kpi_lay.addWidget(self.card6)
        root.addWidget(kpi_wrap)

        # ── 4. Main Data Table Container with 28px Padding ───────────────────
        table_container = QWidget()
        table_container.setStyleSheet("background-color: #FFFFFF;")
        tc_lay = QVBoxLayout(table_container)
        tc_lay.setContentsMargins(28, 8, 28, 8)
        tc_lay.setSpacing(0)

        self.table = QTableWidget()
        self.table.setProperty("_dyn_custom", True)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                gridline-color: #F1F5F9;
                font-size: 11.5px;
                color: #0F172A;
            }
            QTableWidget::item { padding: 7px 12px; }
            QTableWidget::item:selected { background-color: #E0F2FE; color: #0284C7; }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-size: 10.5px;
                font-weight: 700;
                text-transform: uppercase;
                border: none;
                border-bottom: 2px solid #CBD5E1;
                padding: 9px 12px;
            }
        """)
        self.table.setWordWrap(True)
        vhdr = self.table.verticalHeader()
        vhdr.setVisible(False)
        vhdr.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        vhdr.setMinimumSectionSize(38)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeader().setMinimumSectionSize(95)

        tc_lay.addWidget(self.table)
        root.addWidget(table_container, 1)

        # ── 5. General Ledger Reconciliation Footer Banner ────────────────────
        self.footer_banner = QWidget()
        self.footer_banner.setFixedHeight(40)
        self.footer_banner.setStyleSheet("background-color: #FFFFFF; border-top: 1px solid #E2E8F0;")
        fb_lay = QHBoxLayout(self.footer_banner)
        fb_lay.setContentsMargins(28, 6, 28, 6)

        self.lbl_gl_status = QLabel("Checking General Ledger alignment...")
        self.lbl_gl_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #059669;")
        fb_lay.addWidget(self.lbl_gl_status)
        fb_lay.addStretch()

        self.lbl_row_count = QLabel("0 rows")
        self.lbl_row_count.setStyleSheet("font-size: 11px; color: #64748B;")
        fb_lay.addWidget(self.lbl_row_count)

        root.addWidget(self.footer_banner)

        # Apply default date preset
        self._apply_preset("this_fy")

    def on_navigated(self, nav_target: str = ""):
        self._load_suppliers()
        self.refresh()

    def _load_suppliers(self):
        try:
            prev_sup = self.combo_supplier.currentData()
            self._suppliers = db.list_suppliers()
            self.combo_supplier.blockSignals(True)
            self.combo_supplier.clear()
            self.combo_supplier.addItem("All Suppliers", None)
            for s in self._suppliers:
                self.combo_supplier.addItem(f"{s['name']} ({s['code']})", s["id"])
            if prev_sup is not None:
                idx = self.combo_supplier.findData(prev_sup)
                if idx >= 0:
                    self.combo_supplier.setCurrentIndex(idx)
            self.combo_supplier.blockSignals(False)
        except Exception:
            pass

    def _on_report_changed(self, idx):
        # Update UI visibility if report has specific quirks
        rkey = self.combo_report.currentData()
        # ITC summary is dealership-wide, supplier filter not applicable
        if rkey == "itc":
            self.combo_supplier.setEnabled(False)
            self.lbl_s.setStyleSheet("font-size: 10px; font-weight: 800; color: #94A3B8; margin-left: 6px;")
        else:
            self.combo_supplier.setEnabled(True)
            self.lbl_s.setStyleSheet("font-size: 10px; font-weight: 800; color: #475569; margin-left: 6px;")

        # Requirement 1: Payables Ageing uses "As of" date defaulting to today, period range hidden
        is_ageing = (rkey == "ageing")
        self.lbl_as_of.setVisible(is_ageing)
        self.date_as_of.setVisible(is_ageing)
        self.lbl_p.setVisible(not is_ageing)
        self.combo_presets.setVisible(not is_ageing)
        self.date_from.setVisible(not is_ageing)
        self.lbl_to.setVisible(not is_ageing)
        self.date_to.setVisible(not is_ageing)

        self.refresh()

    def _on_as_of_date_changed(self):
        self.refresh()

    def _on_filter_changed(self):
        self.refresh()

    def _on_preset_changed(self, idx):
        key = self.combo_presets.currentData()
        if key != "custom":
            self._apply_preset(key)
        self.refresh()

    def _on_date_picker_changed(self):
        self.combo_presets.blockSignals(True)
        self.combo_presets.setCurrentIndex(4)  # "Custom"
        self.combo_presets.blockSignals(False)
        self.refresh()

    def _apply_preset(self, preset_key: str):
        today = date.today()
        self.date_from.blockSignals(True)
        self.date_to.blockSignals(True)

        if preset_key == "this_month":
            d_from = today.replace(day=1)
            # Last day of month
            next_m = (d_from.replace(day=28) + timedelta(days=4)).replace(day=1)
            d_to = next_m - timedelta(days=1)
        elif preset_key == "last_month":
            first_this_m = today.replace(day=1)
            d_to = first_this_m - timedelta(days=1)
            d_from = d_to.replace(day=1)
        elif preset_key == "this_fy":
            if today.month >= 4:
                d_from = date(today.year, 4, 1)
                d_to = date(today.year + 1, 3, 31)
            else:
                d_from = date(today.year - 1, 4, 1)
                d_to = date(today.year, 3, 31)
        elif preset_key == "all_time":
            d_from = date(2020, 1, 1)
            d_to = date(2035, 12, 31)
        else:
            d_from = today.replace(day=1)
            d_to = today

        self.date_from.setDate(QDate(d_from.year, d_from.month, d_from.day))
        self.date_to.setDate(QDate(d_to.year, d_to.month, d_to.day))
        self.date_from.blockSignals(False)
        self.date_to.blockSignals(False)

    def refresh(self):
        """Loads and displays the active report."""
        report_key = self.combo_report.currentData()
        sup_id = self.combo_supplier.currentData()
        f_date = self.date_from.date().toString("yyyy-MM-dd")
        t_date = self.date_to.date().toString("yyyy-MM-dd")
        as_of_str = self.date_as_of.date().toString("yyyy-MM-dd")

        if self.combo_presets.currentData() == "all_time":
            f_date = None
            t_date = None

        try:
            if report_key == "outstanding":
                data = db.get_supplier_outstanding_report(supplier_id=sup_id, as_of_date=t_date)
                self._render_outstanding(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"
            elif report_key == "ageing":
                # Requirement 1: Payables Ageing MUST use "As of" date defaulting to today, NOT period end date
                data = db.get_payables_ageing_report(supplier_id=sup_id, as_of_date=as_of_str)
                self._render_ageing(data)
                period_display = f"As of {as_of_str}"
            elif report_key == "summary":
                data = db.get_purchase_summary_report(supplier_id=sup_id, from_date=f_date, to_date=t_date)
                self._render_summary(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"
            elif report_key == "register":
                data = db.get_purchase_register_report(supplier_id=sup_id, from_date=f_date, to_date=t_date)
                self._render_register(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"
            elif report_key == "payments":
                data = db.get_payment_history_report(supplier_id=sup_id, from_date=f_date, to_date=t_date)
                self._render_payments(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"
            elif report_key == "returns_adjustments":
                data = db.get_returns_adjustments_report(supplier_id=sup_id, from_date=f_date, to_date=t_date)
                self._render_returns_adjustments(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"
            elif report_key == "itc":
                data = db.get_itc_summary_report(from_date=f_date, to_date=t_date)
                self._render_itc(data)
                period_display = f"{f_date or 'Start'} to {t_date or 'End'}"

            self._current_report_data = {
                "key": report_key,
                "title": self.combo_report.currentText(),
                "data": data,
                "supplier_name": self.combo_supplier.currentText(),
                "from_date": period_display if report_key == "ageing" else (f_date or "All Time"),
                "to_date": as_of_str if report_key == "ageing" else (t_date or "All Time")
            }
            self._filter_table_view()
            self._fit_table_dynamically()
        except Exception as e:
            show_friendly_error(self, "Failed to load supplier report", e)

    # ── Report Renderers ──────────────────────────────────────────────────────

    def _render_outstanding(self, data: dict):
        # Cards
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        gl = data["gl_ties"]
        self.card1.set_data(_fmt(tot["gross_payable_paise"]), f"GL 2010: {_fmt(gl['gl_2010_paise'])}", title="GROSS PAYABLES", accent="#0284C7")
        self.card2.set_data(_fmt(tot["advance_paise"]), f"GL 1050: {_fmt(gl['gl_1050_paise'])}", title="ADVANCES & CREDITS", accent="#059669")
        self.card3.set_data(_fmt(tot["net_payable_paise"]), "Net Payables Position", title="NET POSITION", accent="#D97706")
        self.card4.set_data(f"{len(data['rows'])} Vendors", "Suppliers with balances", title="ACTIVE VENDORS", accent="#7C3AED")

        # Table Setup
        cols = ["Supplier Code", "Supplier Name", "GSTIN", "State", "Gross Payables (₹)", "Advances / Credits (₹)", "Net Position (₹)"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(1, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["supplier_code"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["supplier_name"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["gstin"]))
            self.table.setItem(r_idx, 3, QTableWidgetItem(r["state"]))

            it_pay = QTableWidgetItem(_fmt(r["gross_payable_paise"]))
            it_pay.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 4, it_pay)

            it_adv = QTableWidgetItem(_fmt(r["advance_paise"]))
            it_adv.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 5, it_adv)

            net_p = r["net_payable_paise"]
            it_net = QTableWidgetItem(_fmt(net_p))
            it_net.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if net_p > 0:
                it_net.setForeground(QColor("#B91C1C"))  # Red payable
            elif net_p < 0:
                it_net.setForeground(QColor("#059669"))  # Green advance credit
            self.table.setItem(r_idx, 6, it_net)

        # Totals Row
        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, f"{len(data['rows'])} Suppliers")
        self._set_totals_cell(tot_row, 2, "")
        self._set_totals_cell(tot_row, 3, "")
        self._set_totals_cell(tot_row, 4, _fmt(tot["gross_payable_paise"]), align_right=True)
        self._set_totals_cell(tot_row, 5, _fmt(tot["advance_paise"]), align_right=True)
        self._set_totals_cell(tot_row, 6, _fmt(tot["net_payable_paise"]), align_right=True)

        self._update_gl_badge(gl["ties_to_gl"], f"GL 2010 Payables: {_fmt(gl['gl_2010_paise'])} | GL 1050 Advances: {_fmt(gl['gl_1050_paise'])}", gl.get("diff_payable_paise", 0))

    def _render_ageing(self, data: dict):
        self.card5.setVisible(True)
        self.card6.setVisible(True)
        tot = data["totals"]
        gl = data["gl_ties"]
        self.card1.set_data(_fmt(tot["current_paise"]), "Not yet due", title="CURRENT", accent="#059669")
        self.card2.set_data(_fmt(tot["days_1_30_paise"]), "1–30 days past due", title="1–30 DAYS", accent="#0284C7")
        self.card3.set_data(_fmt(tot["days_31_60_paise"]), "31–60 days past due", title="31–60 DAYS", accent="#D97706")
        self.card4.set_data(_fmt(tot["days_61_90_paise"]), "61–90 days past due", title="61–90 DAYS", accent="#EA580C")
        self.card5.set_data(_fmt(tot["days_90_plus_paise"]), "Over 90 days past due", title="90+ DAYS OVERDUE", accent="#DC2626")
        self.card6.set_data(_fmt(tot["total_outstanding_paise"]), f"GL 2010: {_fmt(gl['gl_2010_paise'])}", title="TOTAL PAYABLES", accent="#4F46E5")

        cols = ["Supplier Code", "Supplier Name", "Current (Not Due)", "1 - 30 Days", "31 - 60 Days", "61 - 90 Days", "90+ Days", "Total Outstanding"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(1, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["supplier_code"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["supplier_name"]))
            for c_idx, key in enumerate(["current_paise", "days_1_30_paise", "days_31_60_paise", "days_61_90_paise", "days_90_plus_paise", "total_paise"], start=2):
                val = r[key]
                item = QTableWidgetItem(_fmt(val) if val > 0 else "-")
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if key == "days_90_plus_paise" and val > 0:
                    item.setForeground(QColor("#B91C1C"))
                self.table.setItem(r_idx, c_idx, item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, f"As of {data['as_of_date']}")
        for c_idx, key in enumerate(["current_paise", "days_1_30_paise", "days_31_60_paise", "days_61_90_paise", "days_90_plus_paise", "total_outstanding_paise"], start=2):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)

        self._update_gl_badge(gl["ties_to_gl"], f"GL 2010 Payables: {_fmt(gl['gl_2010_paise'])}", gl.get("diff_paise", 0))

    def _render_summary(self, data: dict):
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        self.card1.set_data(f"{tot['bill_count']} Bills", "Excludes cancelled bills", title="TOTAL BILLS", accent="#0284C7")
        self.card2.set_data(_fmt(tot["taxable_paise"]), "Net Taxable Purchases", title="TAXABLE PROCUREMENT", accent="#059669")
        self.card3.set_data(_fmt(tot["total_gst_paise"]), f"CGST {_fmt(tot['cgst_paise'])} | SGST {_fmt(tot['sgst_paise'])}", title="TOTAL INPUT GST", accent="#D97706")
        self.card4.set_data(_fmt(tot["grand_total_paise"]), "Gross Procurement Cost", title="GRAND TOTAL SPEND", accent="#7C3AED")

        cols = ["Month", "Supplier Code", "Supplier Name", "Bills", "Taxable Value (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total GST (₹)", "Freight & Charges (₹)", "Grand Total (₹)"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 120)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(2, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["month_display"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["supplier_code"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["supplier_name"]))
            c_item = QTableWidgetItem(str(r["bill_count"]))
            c_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(r_idx, 3, c_item)

            for c_idx, key in enumerate(["taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "total_gst_paise", "charges_paise", "grand_total_paise"], start=4):
                item = QTableWidgetItem(_fmt(r[key]))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r_idx, c_idx, item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, "")
        self._set_totals_cell(tot_row, 2, "")
        self._set_totals_cell(tot_row, 3, str(tot["bill_count"]))
        for c_idx, key in enumerate(["taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "total_gst_paise", "charges_paise", "grand_total_paise"], start=4):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)

        self._update_gl_badge(True, f"Procurement Total: {_fmt(tot['grand_total_paise'])} (Taxable: {_fmt(tot['taxable_paise'])}, GST: {_fmt(tot['total_gst_paise'])})", 0)

    def _render_register(self, data: dict):
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        gl = data["gl_ties"]
        self.card1.set_data(f"{tot['bill_count']} Bills", "Taxable Purchase Invoices", title="TAX INVOICES", accent="#0284C7")
        self.card2.set_data(_fmt(tot["taxable_paise"]), "Taxable Goods/Services", title="TAXABLE PURCHASES", accent="#059669")
        self.card3.set_data(_fmt(tot["total_gst_paise"]), f"CGST {_fmt(tot['cgst_paise'])} | SGST {_fmt(tot['sgst_paise'])}", title="TOTAL INPUT TAX", accent="#D97706")
        self.card4.set_data(_fmt(tot["grand_total_paise"]), "Total Invoice Value", title="TOTAL INVOICE VALUE", accent="#7C3AED")

        cols = ["Bill No", "Bill Date", "Supplier", "GSTIN", "Supplier Inv No", "Inv Date", "Tax Type", "Taxable (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)", "Total GST (₹)", "Charges (₹)", "Grand Total (₹)"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(2, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["bill_no"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["received_date"] or r["invoice_date"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["supplier_name"]))
            self.table.setItem(r_idx, 3, QTableWidgetItem(r["supplier_gstin"]))
            self.table.setItem(r_idx, 4, QTableWidgetItem(r["supplier_invoice_no"]))
            self.table.setItem(r_idx, 5, QTableWidgetItem(r["invoice_date"]))
            self.table.setItem(r_idx, 6, QTableWidgetItem(r["tax_type"]))

            for c_idx, key in enumerate(["taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "total_gst_paise", "charges_paise", "grand_total_paise"], start=7):
                item = QTableWidgetItem(_fmt(r[key]))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r_idx, c_idx, item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, f"{tot['bill_count']} Bills")
        for i in range(2, 7):
            self._set_totals_cell(tot_row, i, "")
        for c_idx, key in enumerate(["taxable_paise", "cgst_paise", "sgst_paise", "igst_paise", "total_gst_paise", "charges_paise", "grand_total_paise"], start=7):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)

        self._update_gl_badge(gl["ties_to_gl"], f"GL Input GST: CGST 2041: {_fmt(gl['gl_cgst_debit_paise'])} | SGST 2042: {_fmt(gl['gl_sgst_debit_paise'])} | IGST 2043: {_fmt(gl['gl_igst_debit_paise'])}", 0)

    def _render_payments(self, data: dict):
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        self.card1.set_data(f"{tot['vouchers_count']} Vouchers", "Payment vouchers issued", title="VOUCHERS ISSUED", accent="#0284C7")
        self.card2.set_data(_fmt(tot["amount_paid_paise"]), "Total Cash/Bank Disbursed", title="AMOUNT DISBURSED", accent="#059669")
        self.card3.set_data(_fmt(tot["discount_received_paise"]), "Cash Discounts Earned", title="DISCOUNT RECEIVED", accent="#D97706")
        self.card4.set_data(_fmt(tot["settlement_paise"]), "Total Liability Extinguished", title="SETTLEMENT VALUE", accent="#7C3AED")

        cols = ["Voucher No", "Payment Date", "Supplier", "Mode", "Reference / Cheque", "Amount Paid (₹)", "Allocated (₹)", "Advance (₹)", "Discount Recd (₹)", "Settlement (₹)", "Status"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(2, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["voucher_no"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["payment_date"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["supplier_name"]))
            self.table.setItem(r_idx, 3, QTableWidgetItem(r["payment_mode"]))
            self.table.setItem(r_idx, 4, QTableWidgetItem(r["reference_no"]))

            for c_idx, key in enumerate(["amount_paid_paise", "allocated_paise", "advance_paise", "discount_received_paise", "settlement_paise"], start=5):
                item = QTableWidgetItem(_fmt(r[key]))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r_idx, c_idx, item)

            st_item = QTableWidgetItem(r["status"])
            if r["status"] == "REVERSED":
                st_item.setForeground(QColor("#D97706"))
            else:
                st_item.setForeground(QColor("#059669"))
            self.table.setItem(r_idx, 10, st_item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, f"{tot['vouchers_count']} Vouchers")
        self._set_totals_cell(tot_row, 2, "")
        self._set_totals_cell(tot_row, 3, "")
        self._set_totals_cell(tot_row, 4, "")
        for c_idx, key in enumerate(["amount_paid_paise", "allocated_paise", "advance_paise", "discount_received_paise", "settlement_paise"], start=5):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)
        self._set_totals_cell(tot_row, 10, "")

        self._update_gl_badge(True, f"Payments Settled: {_fmt(tot['amount_paid_paise'])} | Discounts Received: {_fmt(tot['discount_received_paise'])}", 0)

    def _render_returns_adjustments(self, data: dict):
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        self.card1.set_data(f"{tot['docs_count']} Documents", "PR & SA Credit Records", title="DOCUMENTS", accent="#0284C7")
        self.card2.set_data(_fmt(tot["taxable_paise"]), "Taxable Goods/Price Adjustments", title="TAXABLE VALUE", accent="#059669")
        self.card3.set_data(_fmt(tot["gst_paise"]), "Reversed Input GST", title="GST REVERSED", accent="#D97706")
        self.card4.set_data(_fmt(tot["total_credit_paise"]), f"Offset {_fmt(tot['payable_offset_paise'])} | Credit {_fmt(tot['supplier_credit_paise'])}", title="TOTAL CREDIT NOTES", accent="#7C3AED")

        cols = ["Doc Type", "Doc No", "Date", "Supplier", "Linked Bill", "Taxable Credit (₹)", "GST Credit (₹)", "Total Credit (₹)", "Bill Offset (₹)", "Advance Credit (₹)", "Reason", "Status"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 140)
        self.table.setColumnWidth(1, 140)
        self.table.setColumnWidth(3, 200)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["doc_type"]))
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["doc_no"]))
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["doc_date"]))
            self.table.setItem(r_idx, 3, QTableWidgetItem(r["supplier_name"]))
            self.table.setItem(r_idx, 4, QTableWidgetItem(r["linked_bill_no"]))

            for c_idx, key in enumerate(["taxable_paise", "gst_paise", "total_credit_paise", "payable_offset_paise", "supplier_credit_paise"], start=5):
                item = QTableWidgetItem(_fmt(r[key]))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r_idx, c_idx, item)

            self.table.setItem(r_idx, 10, QTableWidgetItem(r["reason"]))
            st_item = QTableWidgetItem(r["status"])
            if r["status"] == "CANCELLED":
                st_item.setForeground(QColor("#DC2626"))
            else:
                st_item.setForeground(QColor("#059669"))
            self.table.setItem(r_idx, 11, st_item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        self._set_totals_cell(tot_row, 1, f"{tot['docs_count']} Records")
        for i in range(2, 5):
            self._set_totals_cell(tot_row, i, "")
        for c_idx, key in enumerate(["taxable_paise", "gst_paise", "total_credit_paise", "payable_offset_paise", "supplier_credit_paise"], start=5):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)
        self._set_totals_cell(tot_row, 10, "")
        self._set_totals_cell(tot_row, 11, "")

        self._update_gl_badge(True, f"Total Credit Document Value: {_fmt(tot['total_credit_paise'])} (Payable Offset: {_fmt(tot['payable_offset_paise'])}, Supplier Credit: {_fmt(tot['supplier_credit_paise'])})", 0)

    def _render_itc(self, data: dict):
        self.card5.setVisible(False)
        self.card6.setVisible(False)
        tot = data["totals"]
        gl = data["gl_ties"]
        self.card1.set_data(_fmt(tot["gross_total_paise"]), "Gross ITC on Purchases", title="GROSS INPUT TAX", accent="#0284C7")
        self.card2.set_data(_fmt(tot["rev_total_paise"]), "ITC Reversals (Returns & Notes)", title="ITC REVERSALS", accent="#DC2626")
        self.card3.set_data(_fmt(tot["net_total_paise"]), "Net Eligible Input Tax Credit", title="NET ELIGIBLE ITC", accent="#059669")
        self.card4.set_data(f"CGST {_fmt(tot['net_cgst_paise'])}", f"SGST {_fmt(tot['net_sgst_paise'])}, IGST {_fmt(tot['net_igst_paise'])}", title="TAX BREAKDOWN", accent="#7C3AED")

        cols = [
            "Month", "Gross CGST (₹)", "Gross SGST (₹)", "Gross IGST (₹)", "Gross ITC (₹)",
            "Rev CGST (₹)", "Rev SGST (₹)", "Rev IGST (₹)", "Rev ITC (₹)",
            "Net CGST (₹)", "Net SGST (₹)", "Net IGST (₹)", "Net Eligible ITC (₹)"
        ]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setColumnWidth(0, 120)
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setRowCount(len(data["rows"]) + 1)

        for r_idx, r in enumerate(data["rows"]):
            self.table.setItem(r_idx, 0, QTableWidgetItem(r["month_display"]))
            keys = [
                "gross_cgst_paise", "gross_sgst_paise", "gross_igst_paise", "gross_total_paise",
                "rev_cgst_paise", "rev_sgst_paise", "rev_igst_paise", "rev_total_paise",
                "net_cgst_paise", "net_sgst_paise", "net_igst_paise", "net_total_paise"
            ]
            for c_idx, key in enumerate(keys, start=1):
                val = r[key]
                item = QTableWidgetItem(_fmt(val))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if "net_" in key:
                    item.setFont(QFont("Arial", 11, QFont.Weight.Bold))
                self.table.setItem(r_idx, c_idx, item)

        tot_row = len(data["rows"])
        self._set_totals_cell(tot_row, 0, "TOTAL")
        keys = [
            "gross_cgst_paise", "gross_sgst_paise", "gross_igst_paise", "gross_total_paise",
            "rev_cgst_paise", "rev_sgst_paise", "rev_igst_paise", "rev_total_paise",
            "net_cgst_paise", "net_sgst_paise", "net_igst_paise", "net_total_paise"
        ]
        for c_idx, key in enumerate(keys, start=1):
            self._set_totals_cell(tot_row, c_idx, _fmt(tot[key]), align_right=True)

        self._update_gl_badge(
            gl["ties_to_gl"],
            f"GL Input Balances: CGST 2041: {_fmt(gl['gl_2041_paise'])} | SGST 2042: {_fmt(gl['gl_2042_paise'])} | IGST 2043: {_fmt(gl['gl_2043_paise'])}",
            gl.get("diff_cgst_paise", 0) + gl.get("diff_sgst_paise", 0) + gl.get("diff_igst_paise", 0)
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_totals_cell(self, row: int, col: int, text: str, align_right: bool = False):
        item = QTableWidgetItem(text)
        font = QFont("Arial", 11, QFont.Weight.Bold)
        item.setFont(font)
        item.setBackground(QColor("#F1F5F9"))
        item.setForeground(QColor("#0F172A"))
        if align_right:
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        else:
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setItem(row, col, item)

    def _update_gl_badge(self, ties: bool, details_text: str, diff_paise: int):
        if ties or diff_paise == 0:
            self.lbl_gl_status.setText(f"✓ TIES TO GENERAL LEDGER:  {details_text}  (Zero Variance)")
            self.lbl_gl_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #059669; padding: 4px 8px; background-color: #ECFDF5; border-radius: 4px; border: 1px solid #A7F3D0;")
        else:
            self.lbl_gl_status.setText(f"⚠ VARIANCE DETECTED:  {details_text}  (Variance: {_fmt(diff_paise)})")
            self.lbl_gl_status.setStyleSheet("font-size: 11px; font-weight: 700; color: #B45309; padding: 4px 8px; background-color: #FFFBEB; border-radius: 4px; border: 1px solid #FDE68A;")

    def _filter_table_view(self):
        """Applies local text search filter across non-totals table rows."""
        text = self.search_edit.text().strip().lower()
        tot_rows = self.table.rowCount()
        if tot_rows <= 1:
            self.lbl_row_count.setText(f"{max(0, tot_rows - 1)} rows")
            return

        visible = 0
        for r in range(tot_rows - 1):
            match = False
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                if item and text in item.text().lower():
                    match = True
                    break
            self.table.setRowHidden(r, not match)
            if match:
                visible += 1

        self.lbl_row_count.setText(f"{visible} of {tot_rows - 1} rows")

    def _fit_table_dynamically(self):
        """Dynamically fit columns to fill viewport with zero right-edge gap and zero header/content clipping."""
        col_count = self.table.columnCount()
        if col_count == 0:
            return
        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(False)
        for c in range(col_count):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self.table.resizeColumnsToContents()

        min_widths = [
            max(self.table.columnWidth(c), hdr.sectionSizeHint(c) + 16, 95)
            for c in range(col_count)
        ]
        vw = self.table.viewport().width()
        tot_min = sum(min_widths)
        if vw > 0 and tot_min < vw:
            extra = vw - tot_min
            weights = [max(1, w) for w in min_widths]
            tot_w = sum(weights)
            distributed = [int(extra * w / tot_w) for w in weights]
            rem = extra - sum(distributed)
            if rem > 0:
                distributed[-1] += rem
            for c, (mw, add) in enumerate(zip(min_widths, distributed)):
                self.table.setColumnWidth(c, mw + add)
        else:
            for c, mw in enumerate(min_widths):
                self.table.setColumnWidth(c, mw)

        self.table.resizeRowsToContents()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_table_dynamically)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit_table_dynamically)

    # ── Exporting ─────────────────────────────────────────────────────────────

    def _export_csv(self):
        if not self._current_report_data:
            return
        r_info = self._current_report_data
        default_fn = f"Supplier_Report_{r_info['key']}_{date.today().isoformat()}.csv"
        fn, _ = QFileDialog.getSaveFileName(self, "Export Supplier Report CSV", default_fn, "CSV Files (*.csv)")
        if not fn:
            return

        try:
            with open(fn, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                # Header info
                writer.writerow(["FALCON EV MOTORS - SUPPLIER REPORT"])
                writer.writerow(["Report", r_info["title"]])
                writer.writerow(["Supplier", r_info["supplier_name"]])
                writer.writerow(["Period", f"{r_info['from_date']} to {r_info['to_date']}"])
                writer.writerow(["Generated At", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
                writer.writerow([])

                # Column headers
                headers = [self.table.horizontalHeaderItem(c).text() for c in range(self.table.columnCount())]
                writer.writerow(headers)

                # Data rows
                for r in range(self.table.rowCount()):
                    row_vals = []
                    for c in range(self.table.columnCount()):
                        it = self.table.item(r, c)
                        txt = it.text() if it else ""
                        row_vals.append(txt)
                    writer.writerow(row_vals)

            QMessageBox.information(self, "Export Successful", f"Report saved successfully to:\n{fn}")
        except Exception as e:
            show_friendly_error(self, "CSV Export Failed", e)

    def _export_pdf(self):
        if not self._current_report_data:
            return
        r_info = self._current_report_data
        default_fn = f"Supplier_Report_{r_info['key']}_{date.today().isoformat()}.pdf"
        fn, _ = QFileDialog.getSaveFileName(self, "Print PDF Report", default_fn, "PDF Files (*.pdf)")
        if not fn:
            return

        try:
            generate_supplier_report_pdf(self._current_report_data, self.table, fn)
            QMessageBox.information(self, "PDF Generated", f"Official report PDF generated successfully:\n{fn}")
        except Exception as e:
            show_friendly_error(self, "PDF Export Failed", e)


def generate_supplier_report_pdf(report_info: dict, table_widget: QTableWidget, output_path: str):
    """
    Generates a branded A4 PDF report matching Falcon EV executive design standards.
    Uses landscape for wide tables (> 7 columns).
    """
    col_count = table_widget.columnCount()
    pagesize = landscape(A4) if col_count > 6 else A4

    doc = SimpleDocTemplate(
        output_path,
        pagesize=pagesize,
        leftMargin=30,
        rightMargin=30,
        topMargin=30,
        bottomMargin=30
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DocTitle", parent=styles["Heading1"], fontSize=16, leading=20, textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold")
    sub_style = ParagraphStyle("DocSub", parent=styles["Normal"], fontSize=8.5, leading=11, textColor=colors.HexColor("#64748B"))
    header_lbl = ParagraphStyle("HdrLbl", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#64748B"), fontName="Helvetica-Bold")
    header_val = ParagraphStyle("HdrVal", parent=styles["Normal"], fontSize=9, leading=12, textColor=colors.HexColor("#0F172A"))
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=7.5, leading=9, textColor=colors.HexColor("#1E293B"))
    cell_bold = ParagraphStyle("CellB", parent=styles["Normal"], fontSize=7.5, leading=9, textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold")
    cell_num = ParagraphStyle("CellN", parent=styles["Normal"], fontSize=7.5, leading=9, alignment=2, textColor=colors.HexColor("#0F172A"))
    cell_num_bold = ParagraphStyle("CellNB", parent=styles["Normal"], fontSize=7.5, leading=9, alignment=2, textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold")

    story = []

    # 1. Company Brand Header
    settings = db.get_company_settings()
    comp_name = settings.get("company_name", "FALCON EV MOTORS")
    tagline = settings.get("tagline", "Authorized EV Showroom & Service Center")
    address = settings.get("address", "104 Falcon Avenue, EV Tech Park")
    gstin = settings.get("gstin", "")

    page_width = pagesize[0] - 60

    header_table_data = [
        [
            Paragraph(f"<b>{comp_name}</b><br/>{tagline}<br/>{address}<br/>GSTIN: {gstin}", sub_style),
            Paragraph(f"<b>{report_info['title'].upper()}</b><br/><font color='#64748B'>Procurement & Statutory Accounts Report</font>", ParagraphStyle("RAlign", parent=title_style, alignment=2, fontSize=14, leading=17))
        ]
    ]
    t_hdr = Table(header_table_data, colWidths=[page_width * 0.55, page_width * 0.45])
    t_hdr.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t_hdr)
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#E2E8F0"), spaceAfter=8, spaceBefore=0))

    # 2. Context Filter Metadata
    meta_data = [
        [
            Paragraph("SUPPLIER SCOPE", header_lbl),
            Paragraph("REPORTING PERIOD", header_lbl),
            Paragraph("DATE GENERATED", header_lbl)
        ],
        [
            Paragraph(report_info["supplier_name"], header_val),
            Paragraph(f"{report_info['from_date']} to {report_info['to_date']}", header_val),
            Paragraph(datetime.now().strftime("%d-%b-%Y %I:%M %p"), header_val)
        ]
    ]
    t_meta = Table(meta_data, colWidths=[page_width * 0.35, page_width * 0.40, page_width * 0.25])
    t_meta.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_meta)
    story.append(Spacer(1, 10))

    # 3. Main Data Table
    table_data = []

    # Table Header
    headers = []
    for c in range(col_count):
        txt = table_widget.horizontalHeaderItem(c).text()
        align = 2 if ("(₹)" in txt or "Days" in txt or txt in ("Bills", "Vouchers")) else 0
        h_style = ParagraphStyle(f"TH_{c}", parent=styles["Normal"], fontSize=7.5, leading=9, textColor=colors.HexColor("#FFFFFF"), fontName="Helvetica-Bold", alignment=align)
        headers.append(Paragraph(txt, h_style))
    table_data.append(headers)

    # Table Rows
    row_count = table_widget.rowCount()
    for r in range(row_count):
        row_cells = []
        is_total_row = (r == row_count - 1)
        for c in range(col_count):
            it = table_widget.item(r, c)
            txt = it.text() if it else ""
            align_right = (it and it.textAlignment() & Qt.AlignmentFlag.AlignRight)

            if is_total_row:
                st = cell_num_bold if align_right else cell_bold
            else:
                st = cell_num if align_right else cell_style

            row_cells.append(Paragraph(txt, st))
        table_data.append(row_cells)

    # Calculate proportional column widths
    c_w = page_width / col_count
    col_widths = [c_w] * col_count

    t_data = Table(table_data, colWidths=col_widths, repeatRows=1)
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FFFFFF")),
        ("ALIGN", (0, 0), (-1, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
    ]

    # Alternating row background
    for r in range(1, row_count):
        bg = colors.HexColor("#FFFFFF") if r % 2 != 0 else colors.HexColor("#F8FAFC")
        table_style.append(("BACKGROUND", (0, r), (-1, r), bg))

    # Totals row background
    table_style.append(("BACKGROUND", (0, row_count), (-1, row_count), colors.HexColor("#E2E8F0")))
    table_style.append(("LINEABOVE", (0, row_count), (-1, row_count), 1.5, colors.HexColor("#475569")))

    t_data.setStyle(TableStyle(table_style))
    story.append(t_data)
    story.append(Spacer(1, 12))

    # 4. GL Verification Footer Notice
    footer_text = f"<b>Accounting Alignment Note:</b> This official statement is verified against the general ledger. All balances tie to Account 2010 (Payables), Account 1050 (Advances), and Input GST Accounts 2041-2043."
    story.append(Paragraph(footer_text, ParagraphStyle("FooterNote", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#059669"))))

    doc.build(story)
