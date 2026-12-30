"""
pages/service.py — Modern After-Sales EV Workshop Service & Job Card Management
Falcon EV Showroom Management System
"""
import os
import sys
import csv
import subprocess
from datetime import datetime
from pathlib import Path

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QDoubleSpinBox,
    QTextEdit, QMessageBox, QFrame, QScrollArea, QMenu,
    QStackedWidget, QFileDialog, QTabWidget, QAbstractItemView
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QColor, QAction

import database as db
import icons
import pdf_invoice
from animations import show_toast
from error_utils import show_friendly_error
from vehicle_profile_dialog import VehicleProfileDialog, VehicleEditDialog


def _fmt(val: float) -> str:
    return f"₹ {float(val or 0):,.2f}"


def _open_file(filepath: str):
    """Opens a generated document in the OS default viewer."""
    if not filepath or not os.path.exists(filepath):
        return
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", filepath])
        elif sys.platform == "win32":
            os.startfile(filepath)
        else:
            subprocess.Popen(["xdg-open", filepath])
    except Exception as e:
        print(f"Error opening file {filepath}: {e}")


def _make_status_badge(status: str) -> QWidget:
    """Renders a modern rounded status badge pill for job cards with vector icon."""
    status_styles = {
        "OPEN": ("#FFFBEB", "#D97706", "#FDE68A", "Open", "clock"),
        "IN_PROGRESS": ("#EFF6FF", "#2563EB", "#BFDBFE", "In Progress", "wrench"),
        "WAITING_FOR_PARTS": ("#F5F3FF", "#7C3AED", "#DDD6FE", "Waiting Parts", "alert_triangle"),
        "COMPLETED": ("#ECFDF5", "#059669", "#A7F3D0", "Completed", "check_circle"),
        "DELIVERED": ("#F0FDF4", "#16A34A", "#BBF7D0", "Delivered", "truck"),
        "CANCELLED": ("#FEF2F2", "#DC2626", "#FECACA", "Cancelled", "close"),
    }
    bg, fg, border, label, icon_name = status_styles.get(status.upper(), ("#F1F5F9", "#64748B", "#CBD5E1", status, "info"))
    w = QWidget()
    w.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(1, 1, 1, 1)
    lay.setSpacing(0)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

    pill = QFrame()
    pill.setStyleSheet(f"""
        background-color: {bg}; border: 1px solid {border};
        border-radius: 10px;
    """)
    pl = QHBoxLayout(pill)
    pl.setContentsMargins(6, 2, 6, 2)
    pl.setSpacing(4)
    pl.setAlignment(Qt.AlignmentFlag.AlignCenter)

    ic = QLabel()
    ic.setPixmap(icons.get_pixmap(icon_name, fg, 12))
    ic.setStyleSheet("border: none; background: transparent;")
    pl.addWidget(ic)

    lbl = QLabel(label)
    lbl.setStyleSheet(f"color: {fg}; font-size: 11px; font-weight: 700; border: none; background: transparent;")
    pl.addWidget(lbl)

    lay.addWidget(pill)
    return w


def _make_badge(label: str, icon_name: str, fg: str, bg: str, border: str) -> QWidget:
    w = QWidget()
    w.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(1, 1, 1, 1)
    lay.setSpacing(0)
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

    pill = QFrame()
    pill.setStyleSheet(f"""
        background-color: {bg}; border: 1px solid {border};
        border-radius: 10px;
    """)
    pl = QHBoxLayout(pill)
    pl.setContentsMargins(6, 2, 6, 2)
    pl.setSpacing(4)
    pl.setAlignment(Qt.AlignmentFlag.AlignCenter)

    ic = QLabel()
    ic.setPixmap(icons.get_pixmap(icon_name, fg, 12))
    ic.setStyleSheet("border: none; background: transparent;")
    pl.addWidget(ic)

    lbl = QLabel(label)
    lbl.setStyleSheet(f"color: {fg}; font-size: 11px; font-weight: 700; border: none; background: transparent;")
    pl.addWidget(lbl)

    lay.addWidget(pill)
    return w


def _make_two_line_cell(title: str, subtitle: str, title_color: str = "#0F172A", sub_color: str = "#64748B") -> QWidget:
    w = QWidget()
    w.setStyleSheet("background: transparent; border: none;")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(6, 3, 6, 3)
    lay.setSpacing(1)

    t_lbl = QLabel(title)
    t_lbl.setStyleSheet(f"font-size: 11.5px; font-weight: 700; color: {title_color}; background: transparent; border: none;")
    s_lbl = QLabel(subtitle)
    s_lbl.setStyleSheet(f"font-size: 10px; font-weight: 500; color: {sub_color}; background: transparent; border: none;")

    lay.addWidget(t_lbl)
    lay.addWidget(s_lbl)
    return w


# ─────────────────────────────────────────────────────────────────────────────
# JobCardDialog: Create / Edit Job Card with Full Vehicle & Diagnostics Workflow
# ─────────────────────────────────────────────────────────────────────────────

class JobCardDialog(QDialog):
    def __init__(self, job_card_id: int = None, parent=None):
        super().__init__(parent)
        self.job_card_id = job_card_id
        self.setWindowTitle("Edit Job Card" if job_card_id else "New Service Job Card")
        self.setMinimumSize(940, 760)
        self.resize(980, 800)
        self.setModal(True)

        self._parts = []
        self._all_products = db.fetchall(
            "SELECT id, name, selling_price, stock_qty FROM products WHERE COALESCE(is_archived, 0) = 0 ORDER BY name"
        )
        self._calculated_totals = {}

        self._build_ui()
        if self.job_card_id:
            self._load_data()
        else:
            self._init_new()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # ── Header Title & Job Card Badge ──
        hdr = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(2)
        self.title_lbl = QLabel("New Service Job Card")
        self.title_lbl.setStyleSheet("font-size: 19px; font-weight: 800; color: #0F172A;")
        sub_lbl = QLabel("Record customer vehicle telemetry, diagnostic complaints, labor charges & spare parts")
        sub_lbl.setStyleSheet("font-size: 11px; color: #64748B;")
        t_box.addWidget(self.title_lbl)
        t_box.addWidget(sub_lbl)
        hdr.addLayout(t_box)
        hdr.addStretch()

        self.jc_no_lbl = QLabel(f"<b>JC #:</b> {db.next_job_card_no()}")
        self.jc_no_lbl.setStyleSheet("""
            QLabel {
                font-size: 13px; font-weight: 700; color: #065F46;
                background-color: #ECFDF5; border: 1.5px solid #A7F3D0;
                border-radius: 8px; padding: 6px 14px;
            }
        """)
        hdr.addWidget(self.jc_no_lbl)
        root.addLayout(hdr)

        # ── Scroll Area for Sections ──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background-color: transparent; border: none;")

        scroll_w = QWidget()
        scroll_lay = QVBoxLayout(scroll_w)
        scroll_lay.setContentsMargins(0, 0, 0, 0)
        scroll_lay.setSpacing(14)

        def _make_section(title_text: str, icon_name: str) -> tuple[QFrame, QFormLayout]:
            card = QFrame()
            cid = f"secCard_{abs(hash(title_text))}"
            card.setObjectName(cid)
            card.setStyleSheet(f"""
                QFrame#{cid} {{
                    background-color: #FFFFFF;
                    border: 1px solid #E2E8F0;
                    border-radius: 8px;
                }}
            """)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(18, 14, 18, 14)
            cl.setSpacing(10)

            h = QHBoxLayout()
            h.setSpacing(8)
            ic = QLabel()
            ic.setPixmap(icons.get_pixmap(icon_name, "#059669", 18))
            ic.setStyleSheet("border: none; background: transparent;")
            h.addWidget(ic)
            lbl = QLabel(title_text)
            lbl.setStyleSheet("font-size: 13px; font-weight: 800; color: #0F172A; border: none; background: transparent; letter-spacing: 0.3px;")
            h.addWidget(lbl)
            h.addStretch()
            cl.addLayout(h)

            div = QFrame()
            div.setFixedHeight(1)
            div.setStyleSheet("background-color: #F1F5F9; border: none;")
            cl.addWidget(div)

            fl = QFormLayout()
            fl.setContentsMargins(0, 4, 0, 0)
            fl.setSpacing(10)
            fl.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
            cl.addLayout(fl)
            return card, fl

        def _field_lbl(text):
            lbl = QLabel(text)
            lbl.setFixedWidth(160)
            lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px; border: none; background: transparent;")
            return lbl

        # ── Section 1: Customer & Vehicle Information ──
        c1, f1 = _make_section("1. Customer & Vehicle Information", "car")

        # Quick Customer Autofill Row
        autofill_row = QHBoxLayout()
        autofill_row.setSpacing(8)
        self.cust_autofill_combo = QComboBox()
        self.cust_autofill_combo.setFixedHeight(34)
        self.cust_autofill_combo.setStyleSheet("font-size: 12px; color: #0F172A; background-color: #F8FAFC;")
        self.cust_autofill_combo.addItem("— Quick Load Existing Customer / Vehicle (Optional) —", None)
        self._load_registered_customers()
        self.cust_autofill_combo.currentIndexChanged.connect(self._on_autofill_customer_selected)
        autofill_row.addWidget(self.cust_autofill_combo, 1)

        clear_auto_btn = QPushButton("Reset Fields")
        clear_auto_btn.setFixedHeight(34)
        clear_auto_btn.setMinimumWidth(100)
        clear_auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_auto_btn.setStyleSheet("background-color: #F1F5F9; color: #64748B; border: 1px solid #CBD5E1; border-radius: 6px; font-size: 11px; font-weight: 600;")
        clear_auto_btn.clicked.connect(self._clear_customer_fields)
        autofill_row.addWidget(clear_auto_btn)
        f1.addRow(_field_lbl("AUTOFILL / LOOKUP"), autofill_row)

        cust_row = QHBoxLayout()
        cust_row.setSpacing(10)
        self.cust_name_edit = QLineEdit()
        self.cust_name_edit.setPlaceholderText("Customer Full Name *")
        self.cust_name_edit.setFixedHeight(34)
        self.cust_name_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px;")
        cust_row.addWidget(self.cust_name_edit, 2)

        self.cust_phone_edit = QLineEdit()
        self.cust_phone_edit.setPlaceholderText("Mobile Phone Number *")
        self.cust_phone_edit.setFixedHeight(34)
        self.cust_phone_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px;")
        cust_row.addWidget(self.cust_phone_edit, 1)
        f1.addRow(_field_lbl("CUSTOMER *"), cust_row)

        veh_row = QHBoxLayout()
        veh_row.setSpacing(10)
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("EV Scooter Model (e.g. Falcon Speed X Pro)")
        self.model_edit.setFixedHeight(34)
        self.model_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px;")
        veh_row.addWidget(self.model_edit, 2)

        self.reg_no_edit = QLineEdit()
        self.reg_no_edit.setPlaceholderText("Reg Number (e.g. MH 12 AB 1234)")
        self.reg_no_edit.setFixedHeight(34)
        self.reg_no_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px; font-weight: 700; color: #2563EB;")
        veh_row.addWidget(self.reg_no_edit, 1)
        f1.addRow(_field_lbl("MODEL & REG NO"), veh_row)

        telemetry_row = QHBoxLayout()
        telemetry_row.setSpacing(10)
        self.chassis_edit = QLineEdit()
        self.chassis_edit.setPlaceholderText("Chassis / VIN / Battery Serial *")
        self.chassis_edit.setFixedHeight(34)
        self.chassis_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px; font-weight: 700; color: #0F172A;")
        telemetry_row.addWidget(self.chassis_edit, 2)

        self.odo_spin = QDoubleSpinBox()
        self.odo_spin.setRange(0, 999999)
        self.odo_spin.setDecimals(1)
        self.odo_spin.setSuffix(" km")
        self.odo_spin.setFixedHeight(34)
        self.odo_spin.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px;")
        telemetry_row.addWidget(self.odo_spin, 1)

        self.color_edit = QLineEdit()
        self.color_edit.setPlaceholderText("Color (e.g. Metallic Black)")
        self.color_edit.setFixedHeight(34)
        self.color_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px;")
        telemetry_row.addWidget(self.color_edit, 1)
        f1.addRow(_field_lbl("CHASSIS & ODOMETER *"), telemetry_row)

        scroll_lay.addWidget(c1)

        # ── Section 2: Service Diagnostics & Complaints ──
        c2, f2 = _make_section("2. Service Diagnostics & Inspection", "wrench")

        stype_row = QHBoxLayout()
        stype_row.setSpacing(10)
        self.stype_combo = QComboBox()
        self.stype_combo.addItems([
            "1st Free Service (500 km / 1 mo)",
            "2nd Free Service (3,000 km / 3 mo)",
            "3rd Free Service (6,000 km / 6 mo)",
            "General Periodic Service",
            "Battery Health & Diagnostic Check",
            "Brake & Suspension Overhaul",
            "Electrical & Wiring Repair",
            "Motor & Controller Inspection",
            "Accidental / Body Repair",
            "Running Repair"
        ])
        self.stype_combo.setFixedHeight(34)
        self.stype_combo.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A;")
        stype_row.addWidget(self.stype_combo, 2)

        self.tech_edit = QLineEdit()
        self.tech_edit.setPlaceholderText("Assigned Technician (e.g. Suresh - Master Tech)")
        self.tech_edit.setFixedHeight(34)
        self.tech_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; font-size: 12px;")
        stype_row.addWidget(self.tech_edit, 1)
        f2.addRow(_field_lbl("SERVICE CATEGORY & TECH"), stype_row)

        # Quick Complaint Presets Chips
        comp_chips_box = QVBoxLayout()
        comp_chips_box.setSpacing(4)
        chips_row1 = QHBoxLayout()
        chips_row1.setSpacing(6)
        chips_row1.addWidget(QLabel("<font color='#64748B' size='2'>Quick Add Issues:</font>"))
        for issue in [
            "+ Low Battery Range", "+ Brake Lever Spongy", "+ Throttle Lag",
            "+ Charger Not Connecting", "+ Suspension Noise", "+ Headlight / Wiring"
        ]:
            b = QPushButton(issue)
            b.setFixedHeight(24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("""
                QPushButton {
                    background-color: #F8FAFC; color: #475569; border: 1px solid #E2E8F0;
                    border-radius: 12px; font-size: 10px; font-weight: 600; padding: 0 8px;
                }
                QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
            """)
            b.clicked.connect(lambda _, t=issue[2:]: self._append_complaint(t))
            chips_row1.addWidget(b)
        chips_row1.addStretch()
        comp_chips_box.addLayout(chips_row1)

        self.complaints_edit = QTextEdit()
        self.complaints_edit.setFixedHeight(68)
        self.complaints_edit.setPlaceholderText("Customer reported issues: e.g. Front brake pads squealing during hard braking; battery drops from 40% quickly…")
        self.complaints_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        comp_chips_box.addWidget(self.complaints_edit)
        f2.addRow(_field_lbl("CUSTOMER COMPLAINTS"), comp_chips_box)

        # Quick Work Done Presets Chips
        work_chips_box = QVBoxLayout()
        work_chips_box.setSpacing(4)
        chips_row2 = QHBoxLayout()
        chips_row2.setSpacing(6)
        chips_row2.addWidget(QLabel("<font color='#64748B' size='2'>Quick Diagnostics:</font>"))
        for w_act in [
            "+ 32-Point EV Inspection", "+ Battery Balancing Tested", "+ Brake Calipers Cleaned",
            "+ Tire Pressure & Alignment", "+ Fasteners Torqued", "+ Road Test Passed"
        ]:
            b = QPushButton(w_act)
            b.setFixedHeight(24)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("""
                QPushButton {
                    background-color: #F0FDF4; color: #065F46; border: 1px solid #BBF7D0;
                    border-radius: 12px; font-size: 10px; font-weight: 600; padding: 0 8px;
                }
                QPushButton:hover { background-color: #DCFCE7; color: #047857; }
            """)
            b.clicked.connect(lambda _, t=w_act[2:]: self._append_work_done(t))
            chips_row2.addWidget(b)
        chips_row2.addStretch()
        work_chips_box.addLayout(chips_row2)

        self.work_done_edit = QTextEdit()
        self.work_done_edit.setFixedHeight(68)
        self.work_done_edit.setPlaceholderText("Technician inspection findings, battery cell voltage test, labor work completed…")
        self.work_done_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        work_chips_box.addWidget(self.work_done_edit)
        f2.addRow(_field_lbl("WORK PERFORMED"), work_chips_box)

        scroll_lay.addWidget(c2)

        # ── Section 3: Spare Parts & Consumables ──
        c3, f3 = _make_section("3. Spare Parts & Consumables Used", "receipt")

        parts_box = QWidget()
        pb_lay = QVBoxLayout(parts_box)
        pb_lay.setContentsMargins(0, 0, 0, 0)
        pb_lay.setSpacing(8)

        add_part_row = QHBoxLayout()
        add_part_row.setSpacing(8)

        self.part_combo = QComboBox()
        self.part_combo.addItem("— Select Spare Part from Inventory —", None)
        for p in self._all_products:
            self.part_combo.addItem(f"{p['name']} (₹{p['selling_price']:,.2f} | Stock: {int(p['stock_qty'])})", p["id"])
        self.part_combo.setFixedHeight(34)
        self.part_combo.currentIndexChanged.connect(self._on_part_selected)
        add_part_row.addWidget(self.part_combo, 3)

        self.part_price_spin = QDoubleSpinBox()
        self.part_price_spin.setRange(0, 99_999_999_999.99)
        self.part_price_spin.setPrefix("₹ ")
        self.part_price_spin.setFixedHeight(34)
        self.part_price_spin.setFixedWidth(130)
        add_part_row.addWidget(self.part_price_spin)

        self.part_qty_spin = QDoubleSpinBox()
        self.part_qty_spin.setRange(1, 10_000_000)
        self.part_qty_spin.setValue(1)
        self.part_qty_spin.setFixedHeight(34)
        self.part_qty_spin.setFixedWidth(75)
        add_part_row.addWidget(self.part_qty_spin)

        add_part_btn = QPushButton(" + Add Part")
        add_part_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 12))
        add_part_btn.setFixedHeight(34)
        add_part_btn.setMinimumWidth(122)
        add_part_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_part_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_part_btn.clicked.connect(self._add_spare_part)
        add_part_row.addWidget(add_part_btn)
        pb_lay.addLayout(add_part_row)

        self.parts_tbl = QTableWidget()
        self.parts_tbl.setColumnCount(5)
        self.parts_tbl.setHorizontalHeaderLabels(["Part / Item Name", "Qty", "Price (₹)", "Total (₹)", "Action"])
        ph = self.parts_tbl.horizontalHeader()
        ph.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ph.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.parts_tbl.setColumnWidth(1, 65)
        ph.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.parts_tbl.setColumnWidth(2, 95)
        ph.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.parts_tbl.setColumnWidth(3, 105)
        ph.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.parts_tbl.setColumnWidth(4, 86)
        self.parts_tbl.setFixedHeight(125)
        self.parts_tbl.setShowGrid(False)
        self.parts_tbl.verticalHeader().setVisible(False)
        self.parts_tbl.setStyleSheet("""
            QTableWidget { border: 1px solid #E2E8F0; border-radius: 6px; font-size: 12px; background: #FFFFFF; }
            QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section { background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0; font-size: 11px; font-weight: 700; color: #64748B; }
        """)
        pb_lay.addWidget(self.parts_tbl)
        f3.addRow(_field_lbl("SPARE PARTS CONSUMED"), parts_box)

        scroll_lay.addWidget(c3)

        # ── Section 4: Labor, Tax & Billing Settlement ──
        c4, f4 = _make_section("4. Labor Charges, GST & Billing Settlement", "rupee")

        fin_row = QHBoxLayout()
        fin_row.setSpacing(12)

        fin_row.addWidget(QLabel("<b>Labor Charges (₹):</b>"))
        self.labor_spin = QDoubleSpinBox()
        self.labor_spin.setRange(0, 99_999_999_999.99)
        self.labor_spin.setDecimals(2)
        self.labor_spin.setValue(0.0)
        self.labor_spin.setFixedHeight(34)
        self.labor_spin.setMaximumWidth(180)
        self.labor_spin.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px; font-weight: 600;")
        self.labor_spin.valueChanged.connect(self._recalc_totals)
        fin_row.addWidget(self.labor_spin, 1)

        fin_row.addWidget(QLabel("<b>Discount (₹):</b>"))
        self.disc_spin = QDoubleSpinBox()
        self.disc_spin.setRange(0, 99_999_999_999.99)
        self.disc_spin.setDecimals(2)
        self.disc_spin.setValue(0.0)
        self.disc_spin.setFixedHeight(34)
        self.disc_spin.setMaximumWidth(180)
        self.disc_spin.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px;")
        self.disc_spin.valueChanged.connect(self._recalc_totals)
        fin_row.addWidget(self.disc_spin, 1)

        fin_row.addWidget(QLabel("<b>GST (%):</b>"))
        self.tax_spin = QDoubleSpinBox()
        self.tax_spin.setRange(0, 1000)
        self.tax_spin.setValue(18.0)
        self.tax_spin.setFixedHeight(34)
        self.tax_spin.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px;")
        self.tax_spin.valueChanged.connect(self._recalc_totals)
        fin_row.addWidget(self.tax_spin, 1)

        # Quick GST pills
        for g_lbl, g_val in [("0%", 0), ("5%", 5), ("18%", 18), ("28%", 28)]:
            btn = QPushButton(g_lbl)
            btn.setFixedHeight(30)
            btn.setFixedWidth(56)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #F8FAFC; color: #475569; border: 1px solid #CBD5E1;
                    border-radius: 4px; font-size: 11px; font-weight: 600;
                    padding: 0 6px; min-width: 0px;
                }
                QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
            """)
            btn.clicked.connect(lambda _, v=g_val: self.tax_spin.setValue(v))
            fin_row.addWidget(btn)

        f4.addRow(_field_lbl("LABOR & TAX"), fin_row)

        # Summary Banner Card
        self.summary_box = QFrame()
        self.summary_box.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1.5px solid #E2E8F0;
                border-radius: 8px;
                padding: 10px 14px;
            }
        """)
        s_lay = QHBoxLayout(self.summary_box)
        s_lay.setContentsMargins(12, 10, 12, 10)
        self.lbl_totals = QLabel("Parts: ₹0.00 | Labor: ₹0.00 | Tax: ₹0.00 | Grand Total: ₹0.00")
        self.lbl_totals.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        s_lay.addWidget(self.lbl_totals, 1)
        f4.addRow(_field_lbl("BILLING TOTALS"), self.summary_box)

        # Status & Payment Row
        st_row = QHBoxLayout()
        st_row.setSpacing(10)
        self.status_combo = QComboBox()
        self.status_combo.addItems(["OPEN", "IN_PROGRESS", "WAITING_FOR_PARTS", "COMPLETED", "DELIVERED", "CANCELLED"])
        self.status_combo.setFixedHeight(34)
        self.status_combo.setStyleSheet("font-size: 12px; font-weight: 700;")
        self.status_combo.currentIndexChanged.connect(self._on_status_changed)
        st_row.addWidget(self.status_combo, 1)

        self.pay_method_combo = QComboBox()
        self.pay_method_combo.addItems(["Cash", "UPI", "Card", "Free Service / Warranty", "Credit / Due"])
        self.pay_method_combo.setFixedHeight(34)
        self.pay_method_combo.setStyleSheet("font-size: 12px; font-weight: 600;")
        st_row.addWidget(self.pay_method_combo, 1)

        self.paid_spin = QDoubleSpinBox()
        self.paid_spin.setRange(0, 99_999_999_999.99)
        self.paid_spin.setMaximumWidth(200)
        self.paid_spin.setDecimals(2)
        self.paid_spin.setPrefix("Paid: ₹ ")
        self.paid_spin.setFixedHeight(34)
        self.paid_spin.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px; font-weight: 700; color: #059669;")
        self.paid_spin.valueChanged.connect(self._recalc_change)
        st_row.addWidget(self.paid_spin, 1)

        full_pay_btn = QPushButton(" Full Pay")
        full_pay_btn.setIcon(icons.get_icon("check", "#2563EB", "#1D4ED8", 13))
        full_pay_btn.setFixedHeight(34)
        full_pay_btn.setMinimumWidth(105)
        full_pay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        full_pay_btn.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                border-radius: 6px; font-size: 11px; font-weight: 700;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        full_pay_btn.clicked.connect(self._set_full_payment)
        st_row.addWidget(full_pay_btn)

        f4.addRow(_field_lbl("STATUS & PAYMENT"), st_row)

        self.due_badge = QLabel("✓ Fully Settled (₹ 0.00 Due)")
        self.due_badge.setStyleSheet("""
            QLabel {
                background-color: #ECFDF5; color: #065F46; border: 1px solid #A7F3D0;
                border-radius: 6px; padding: 6px 12px; font-size: 11px; font-weight: 700;
            }
        """)
        f4.addRow(_field_lbl("PAYMENT STATUS"), self.due_badge)

        scroll_lay.addWidget(c4)

        scroll.setWidget(scroll_w)
        root.addWidget(scroll, 1)

        # ── Bottom Dialog Footer Buttons ──
        foot = QHBoxLayout()
        foot.setSpacing(10)
        foot.addStretch()

        b_cancel = QPushButton("Cancel")
        b_cancel.setFixedHeight(40)
        b_cancel.setFixedWidth(100)
        b_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cancel.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;
                border-radius: 6px; font-size: 12px; font-weight: 600;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        b_cancel.clicked.connect(self.reject)
        foot.addWidget(b_cancel)

        self.b_save = QPushButton(" Save Job Card")
        self.b_save.setIcon(icons.get_icon("save", "#FFFFFF", "#FFFFFF", 16))
        self.b_save.setFixedHeight(40)
        self.b_save.setFixedWidth(150)
        self.b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_save.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                border-radius: 6px; font-size: 13px; font-weight: 700;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        self.b_save.clicked.connect(lambda: self._save(print_pdf=False))
        foot.addWidget(self.b_save)

        self.b_save_print = QPushButton(" Save & Print Bill (PDF)")
        self.b_save_print.setIcon(icons.get_icon("printer", "#FFFFFF", "#FFFFFF", 16))
        self.b_save_print.setFixedHeight(40)
        self.b_save_print.setMinimumWidth(195)
        self.b_save_print.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_save_print.setStyleSheet("""
            QPushButton {
                background-color: #2563EB; color: #FFFFFF; border: none;
                border-radius: 6px; font-size: 13px; font-weight: 700;
            }
            QPushButton:hover { background-color: #1D4ED8; }
        """)
        self.b_save_print.clicked.connect(lambda: self._save(print_pdf=True))
        foot.addWidget(self.b_save_print)

        root.addLayout(foot)

    # ─── Customer Autofill Helpers ──────────────────────────────────────────

    def _load_registered_customers(self):
        rows = db.fetchall("""
            SELECT DISTINCT c.id, c.name, c.phone, ii.product_name AS vehicle_model, i.reg_number, i.chassis_no, i.color
            FROM customers c
            LEFT JOIN invoices i ON i.customer_id = c.id
            LEFT JOIN invoice_items ii ON ii.invoice_id = i.id
            WHERE COALESCE(c.is_archived, 0) = 0
            ORDER BY c.name
        """)
        self._registered_customers = []
        for r in rows:
            v_desc = ""
            if r.get("reg_number"):
                v_desc = f" — {r['reg_number']}"
            elif r.get("chassis_no"):
                v_desc = f" — {r['chassis_no']}"
            label = f"{r['name']} ({r.get('phone') or 'No phone'}){v_desc}"
            data = {
                "customer_id": r["id"],
                "name": r["name"],
                "phone": r.get("phone") or "",
                "vehicle_model": r.get("vehicle_model") or "",
                "reg_number": r.get("reg_number") or "",
                "chassis_no": r.get("chassis_no") or "",
                "color": r.get("color") or ""
            }
            self.cust_autofill_combo.addItem(label, data)
            self._registered_customers.append(data)

    def _on_autofill_customer_selected(self, idx: int):
        data = self.cust_autofill_combo.itemData(idx)
        if not data:
            return
        self.cust_name_edit.setText(data["name"])
        self.cust_phone_edit.setText(data["phone"])
        if data.get("vehicle_model"):
            self.model_edit.setText(data["vehicle_model"])
        if data.get("reg_number"):
            self.reg_no_edit.setText(data["reg_number"])
        if data.get("chassis_no"):
            self.chassis_edit.setText(data["chassis_no"])
        if data.get("color"):
            self.color_edit.setText(data["color"])

    def _clear_customer_fields(self):
        self.cust_autofill_combo.setCurrentIndex(0)
        self.cust_name_edit.clear()
        self.cust_phone_edit.clear()
        self.model_edit.clear()
        self.reg_no_edit.clear()
        self.chassis_edit.clear()
        self.color_edit.clear()
        self.odo_spin.setValue(0)

    def _append_complaint(self, text: str):
        cur = self.complaints_edit.toPlainText().strip()
        if cur:
            self.complaints_edit.setPlainText(f"{cur}\n• {text}")
        else:
            self.complaints_edit.setPlainText(f"• {text}")

    def _append_work_done(self, text: str):
        cur = self.work_done_edit.toPlainText().strip()
        if cur:
            self.work_done_edit.setPlainText(f"{cur}\n• {text}")
        else:
            self.work_done_edit.setPlainText(f"• {text}")

    def _on_part_selected(self, idx: int):
        prod_id = self.part_combo.currentData()
        if not prod_id:
            return
        prod = next((p for p in self._all_products if p["id"] == prod_id), None)
        if prod:
            self.part_price_spin.setValue(float(prod["selling_price"] or 0))

    # ─── Data Initialization & Loading ──────────────────────────────────────

    def _init_new(self):
        self.jc_no = db.next_job_card_no()
        self.jc_no_lbl.setText(f"<b>JC #:</b> {self.jc_no}")
        self._recalc_totals()

    def _load_data(self):
        card = db.get_job_card(self.job_card_id)
        if not card:
            return
        self.jc_no = card["job_card_no"]
        self.title_lbl.setText(f"Edit Job Card #{self.jc_no}")
        self.jc_no_lbl.setText(f"<b>JC #:</b> {self.jc_no}")

        self.cust_name_edit.setText(card.get("customer_name") or "")
        self.cust_phone_edit.setText(card.get("customer_phone") or "")
        self.model_edit.setText(card.get("vehicle_model") or "")
        self.reg_no_edit.setText(card.get("reg_number") or "")
        self.chassis_edit.setText(card.get("chassis_no") or "")
        self.odo_spin.setValue(float(card.get("odometer_km") or 0))

        idx_st = self.stype_combo.findText(card.get("service_type") or "")
        if idx_st >= 0:
            self.stype_combo.setCurrentIndex(idx_st)
        self.tech_edit.setText(card.get("technician_name") or "")
        self.complaints_edit.setPlainText(card.get("complaints") or "")
        self.work_done_edit.setPlainText(card.get("work_done") or "")

        self.labor_spin.setValue(float(card.get("labor_charges") or 0))
        self.disc_spin.setValue(float(card.get("discount") or 0))
        self.tax_spin.setValue(float(card.get("tax_rate") or 18.0))

        idx_stat = self.status_combo.findText(card.get("status") or "OPEN")
        if idx_stat >= 0:
            self.status_combo.setCurrentIndex(idx_stat)

        idx_pm = self.pay_method_combo.findText(card.get("payment_method") or "Cash")
        if idx_pm >= 0:
            self.pay_method_combo.setCurrentIndex(idx_pm)

        self._parts = [
            {
                "product_id": it.get("product_id"),
                "item_name": it["item_name"],
                "qty": float(it["qty"]),
                "unit_price": float(it["unit_price"]),
                "total": float(it["total"])
            }
            for it in card.get("items", [])
        ]
        self._render_parts_table()
        self._recalc_totals()
        self.paid_spin.setValue(float(card.get("paid_amount") or 0))
        self._recalc_change()

    # ─── Parts Table & Financial Calculations ───────────────────────────────

    def _add_spare_part(self):
        prod_id = self.part_combo.currentData()
        if not prod_id:
            QMessageBox.information(self, "Select Part", "Please select a spare part from the dropdown.")
            return

        prod = next((p for p in self._all_products if p["id"] == prod_id), None)
        if not prod:
            return

        qty = self.part_qty_spin.value()
        price = self.part_price_spin.value()
        tot = round(qty * price, 2)

        for p in self._parts:
            if p.get("product_id") == prod_id:
                p["qty"] += qty
                p["total"] = round(p["qty"] * p["unit_price"], 2)
                self._render_parts_table()
                self._recalc_totals()
                return

        self._parts.append({
            "product_id": prod_id,
            "item_name": prod["name"],
            "qty": qty,
            "unit_price": price,
            "total": tot
        })
        self._render_parts_table()
        self._recalc_totals()

    def _render_parts_table(self):
        self.parts_tbl.setRowCount(len(self._parts))
        for r, p in enumerate(self._parts):
            self.parts_tbl.setItem(r, 0, QTableWidgetItem(p["item_name"]))
            q_it = QTableWidgetItem(str(int(p["qty"])))
            q_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.parts_tbl.setItem(r, 1, q_it)

            pr_it = QTableWidgetItem(f"{p['unit_price']:,.2f}")
            pr_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.parts_tbl.setItem(r, 2, pr_it)

            t_it = QTableWidgetItem(f"{p['total']:,.2f}")
            t_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f = t_it.font()
            f.setBold(True)
            t_it.setFont(f)
            t_it.setForeground(QColor("#059669"))
            self.parts_tbl.setItem(r, 3, t_it)

            del_btn = QPushButton("✕")
            del_btn.setFixedSize(24, 24)
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setStyleSheet("""
                QPushButton {
                    background: #FEE2E2; color: #DC2626; border: 1px solid #FECACA;
                    border-radius: 4px; font-weight: bold;
                }
                QPushButton:hover { background: #FECACA; }
            """)
            del_btn.clicked.connect(lambda _, idx=r: self._remove_part(idx))

            w = QWidget()
            wl = QHBoxLayout(w)
            wl.setContentsMargins(0, 0, 0, 0)
            wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wl.addWidget(del_btn)
            self.parts_tbl.setCellWidget(r, 4, w)

    def _remove_part(self, idx: int):
        if 0 <= idx < len(self._parts):
            self._parts.pop(idx)
            self._render_parts_table()
            self._recalc_totals()

    def _recalc_totals(self):
        parts_tot = sum(p["total"] for p in self._parts)
        labor = self.labor_spin.value()
        sub = parts_tot + labor
        disc = min(self.disc_spin.value(), sub)
        taxable = max(0.0, sub - disc)
        tax_rate = self.tax_spin.value()
        tax_amt = round(taxable * tax_rate / 100.0, 2)
        grand = round(taxable + tax_amt, 2)

        self._calculated_totals = {
            "parts_total": parts_tot,
            "labor_charges": labor,
            "subtotal": sub,
            "discount": disc,
            "tax_rate": tax_rate,
            "tax_amount": tax_amt,
            "grand_total": grand
        }

        self.lbl_totals.setText(
            f"<b>Parts:</b> {_fmt(parts_tot)} &nbsp;|&nbsp; "
            f"<b>Labor:</b> {_fmt(labor)} &nbsp;|&nbsp; "
            f"<b>Tax ({tax_rate:g}%):</b> {_fmt(tax_amt)} &nbsp;|&nbsp; "
            f"<b>Grand Total:</b> <span style='font-size:16px; font-weight:800; color:#059669;'>{_fmt(grand)}</span>"
        )

        if not self.job_card_id and self.status_combo.currentText() in ("COMPLETED", "DELIVERED"):
            self.paid_spin.setValue(grand)
        self._recalc_change()

    def _on_status_changed(self):
        st = self.status_combo.currentText()
        if st in ("COMPLETED", "DELIVERED") and self.paid_spin.value() == 0:
            self._set_full_payment()

    def _set_full_payment(self):
        grand = self._calculated_totals.get("grand_total", 0.0)
        self.paid_spin.setValue(grand)
        self._recalc_change()

    def _recalc_change(self):
        grand = self._calculated_totals.get("grand_total", 0.0)
        paid = self.paid_spin.value()
        diff = grand - paid

        if diff <= 0:
            change = abs(diff)
            if change > 0:
                self.due_badge.setText(f"✓ Fully Settled (Return Change: {_fmt(change)})")
            else:
                self.due_badge.setText("✓ Fully Settled (₹ 0.00 Balance Due)")
            self.due_badge.setStyleSheet("""
                QLabel {
                    background-color: #ECFDF5; color: #065F46; border: 1.5px solid #A7F3D0;
                    border-radius: 6px; padding: 6px 12px; font-size: 11px; font-weight: 700;
                }
            """)
        else:
            self.due_badge.setText(f"⚠ Partial Payment (Balance Due: {_fmt(diff)})")
            self.due_badge.setStyleSheet("""
                QLabel {
                    background-color: #FEF2F2; color: #991B1B; border: 1.5px solid #FECACA;
                    border-radius: 6px; padding: 6px 12px; font-size: 11px; font-weight: 700;
                }
            """)

    # ─── Save & Generate PDF ────────────────────────────────────────────────

    def _save(self, print_pdf: bool = False):
        cname = self.cust_name_edit.text().strip()
        phone = self.cust_phone_edit.text().strip()
        chassis = self.chassis_edit.text().strip().upper()

        if not cname:
            QMessageBox.warning(self, "Validation Required", "Customer Name is required.")
            self.cust_name_edit.setFocus()
            return

        if not chassis:
            QMessageBox.warning(self, "Validation Required", "Vehicle Chassis / VIN is required for warranty tracking.")
            self.chassis_edit.setFocus()
            return

        self._recalc_totals()
        t = self._calculated_totals

        cust_id = None
        if phone:
            crow = db.fetchone("SELECT id FROM customers WHERE phone = ?", (phone,))
            if crow:
                cust_id = crow["id"]

        card_data = {
            "id": self.job_card_id,
            "job_card_no": self.jc_no,
            "customer_id": cust_id,
            "customer_name": cname,
            "customer_phone": phone,
            "chassis_no": chassis,
            "vehicle_model": self.model_edit.text().strip(),
            "reg_number": self.reg_no_edit.text().strip().upper(),
            "odometer_km": self.odo_spin.value(),
            "service_type": self.stype_combo.currentText(),
            "technician_name": self.tech_edit.text().strip(),
            "complaints": self.complaints_edit.toPlainText().strip(),
            "work_done": self.work_done_edit.toPlainText().strip(),
            "labor_charges": t["labor_charges"],
            "parts_total": t["parts_total"],
            "discount": t["discount"],
            "tax_rate": t["tax_rate"],
            "tax_amount": t["tax_amount"],
            "grand_total": t["grand_total"],
            "paid_amount": self.paid_spin.value(),
            "payment_method": self.pay_method_combo.currentText(),
            "status": self.status_combo.currentText(),
            "notes": ""
        }

        try:
            saved_id = db.save_job_card(card_data, self._parts)
            card_data["id"] = saved_id
            card_data["items"] = self._parts

            # Update vehicle odometer in permanent registry if available
            if chassis and self.odo_spin.value() > 0:
                try:
                    db.update_vehicle_odometer(chassis, self.odo_spin.value())
                except Exception as odo_ex:
                    print("Could not update vehicle odometer in registry:", odo_ex)

            if print_pdf:
                try:
                    pdf_path = pdf_invoice.generate_job_card_pdf(card_data)
                    from print_preview_dialog import show_print_preview
                    show_print_preview(self, pdf_path, f"Job Card #{card_data.get('job_card_no', '')}", "a4")
                except Exception as ex:
                    QMessageBox.warning(self, "PDF Warning", f"Saved job card, but PDF generation encountered an issue:\n{ex}")

            self.accept()
        except Exception as e:
            show_friendly_error(self, "Error Saving Job Card", e, context="save job card")


# ─────────────────────────────────────────────────────────────────────────────
# ServiceHistoryDialog: Full Vehicle Service & Maintenance History View
# ─────────────────────────────────────────────────────────────────────────────

class ServiceHistoryDialog(QDialog):
    def __init__(self, chassis_no: str, parent=None):
        super().__init__(parent)
        self.chassis_no = chassis_no.strip().upper()
        self.setWindowTitle(f"Service & Warranty History — VIN #{self.chassis_no}")
        self.setFixedSize(860, 560)
        self.setModal(True)
        self._build_ui()
        self._load_history()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header Info Banner
        hdr_frame = QFrame()
        hdr_frame.setObjectName("histHdrFrame")
        hdr_frame.setStyleSheet("""
            QFrame#histHdrFrame {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
            }
        """)
        hl = QHBoxLayout(hdr_frame)
        hl.setContentsMargins(16, 12, 16, 12)
        hl.setSpacing(12)

        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("history", "#2563EB", 24))
        ic.setStyleSheet("border: none; background: transparent;")
        hl.addWidget(ic)

        vb = QVBoxLayout()
        vb.setSpacing(2)
        title = QLabel(f"VEHICLE SERVICE & MAINTENANCE LOG — <font color='#2563EB'>{self.chassis_no}</font>")
        title.setStyleSheet("font-size: 14px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self.subtitle = QLabel("Complete lifecycle workshop records, diagnostic history and spare parts replaced")
        self.subtitle.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        vb.addWidget(title)
        vb.addWidget(self.subtitle)
        hl.addLayout(vb, 1)

        root.addWidget(hdr_frame)

        self.tbl = QTableWidget()
        self.tbl.setColumnCount(8)
        self.tbl.setHorizontalHeaderLabels([
            "JC #", "Date", "Service Category", "Odometer",
            "Technician", "Parts Used", "Cost (₹)", "Status"
        ])
        h = self.tbl.horizontalHeader()
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c, w in [(0, 115), (1, 95), (3, 85), (4, 115), (5, 85), (6, 95), (7, 100)]:
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            self.tbl.setColumnWidth(c, w)

        self.tbl.setShowGrid(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0; border-radius: 6px;
                background-color: #FFFFFF; alternate-background-color: #F8FAFC; font-size: 12px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0;
                font-size: 11px; font-weight: 700; color: #64748B; padding: 6px 10px;
            }
        """)
        root.addWidget(self.tbl, 1)

        foot = QHBoxLayout()
        self.summary_lbl = QLabel("0 past service record(s)")
        self.summary_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #64748B;")
        foot.addWidget(self.summary_lbl)
        foot.addStretch()

        b_close = QPushButton("Close")
        b_close.setFixedHeight(36)
        b_close.setFixedWidth(100)
        b_close.setCursor(Qt.CursorShape.PointingHandCursor)
        b_close.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                border-radius: 6px; font-size: 12px; font-weight: 600;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        root.addLayout(foot)

    def _load_history(self):
        rows = db.get_service_history_by_chassis(self.chassis_no)
        self.tbl.setRowCount(len(rows))
        total_spend = sum(float(r["grand_total"] or 0) for r in rows)

        for r, row in enumerate(rows):
            vals = [
                row["job_card_no"],
                row["created_at"][:10],
                row["service_type"],
                f"{int(float(row['odometer_km'] or 0)):,} km",
                row["technician_name"] or "—",
                f"{row.get('parts_count', 0)} item(s)",
                f"{float(row['grand_total'] or 0):,.2f}",
                row["status"]
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 1, 3, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif c == 6:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it.setForeground(QColor("#059669"))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                else:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.tbl.setItem(r, c, it)

            self.tbl.setCellWidget(r, 7, _make_status_badge(row["status"]))

        self.summary_lbl.setText(f"Total Visits: {len(rows)} | Lifetime Service Spend: {_fmt(total_spend)}")


# ─────────────────────────────────────────────────────────────────────────────
# ServicePage: Main Workshop Console View
# ─────────────────────────────────────────────────────────────────────────────

class ServicePage(QWidget):
    """
    Modern After-Sales Workshop Console & Sold Vehicle Registry.
    Clean, responsive dual-tab workspace:
    - Tab 0: Workshop Job Cards & Diagnostics Workflow
    - Tab 1: Sold Vehicles & Warranty Lifecycle Dossiers
    """
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._active_mode = "JC"  # "JC" (Job Cards) or "VEH" (Vehicle Profiles)
        self._data = []
        self._veh_data = []
        self._active_status_filter = "ALL"
        self._active_veh_filter = "ALL"
        self._filter_pills = {}
        self._veh_filter_pills = {}

        self._build_ui()
        self._refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Top Header Toolbar ─────────────────────────────────────────────
        tb_frame = QFrame()
        tb_frame.setFixedHeight(54)
        tb_frame.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        tb = QHBoxLayout(tb_frame)
        tb.setContentsMargins(24, 8, 24, 8)
        tb.setSpacing(12)

        # Left: Title & Subtitle
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        self._main_title = QLabel("Service & Warranty")
        self._main_title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self._sub_title = QLabel("Workshop service job cards, warranty diagnostics & customer vehicle lifecycle dossiers")
        self._sub_title.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(self._main_title)
        title_box.addWidget(self._sub_title)
        tb.addLayout(title_box)

        tb.addStretch(1)

        # Status Filter Combo
        self.status_combo = QComboBox()
        self.status_combo.setFixedHeight(32)
        self.status_combo.setMinimumWidth(160)
        self.status_combo.setStyleSheet("""
            QComboBox {
                background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 6px;
                padding: 0 10px; font-size: 11.5px; font-weight: 600; color: #0F172A;
            }
            QComboBox:hover { border-color: #94A3B8; }
            QComboBox::drop-down { border: none; width: 20px; }
            QComboBox QAbstractItemView {
                background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
                selection-background-color: #EFF6FF; selection-color: #1E40AF;
                padding: 4px; font-size: 11.5px;
            }
        """)
        self._populate_status_combo_for_mode("JC")
        self.status_combo.currentIndexChanged.connect(self._on_status_combo_changed)
        tb.addWidget(self.status_combo)

        # Search Bar
        search_card = QFrame()
        search_card.setStyleSheet("background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 6px;")
        s_lay = QHBoxLayout(search_card)
        s_lay.setContentsMargins(8, 0, 8, 0)
        s_lay.setSpacing(6)

        s_ic = QLabel()
        s_ic.setPixmap(icons.get_pixmap("search", "#64748B", 13))
        s_ic.setStyleSheet("border: none; background: transparent;")
        s_lay.addWidget(s_ic)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search JC #, Customer, Chassis, Reg #, Technician…")
        self.search_edit.setFixedWidth(270)
        self.search_edit.setFixedHeight(30)
        self.search_edit.setStyleSheet("border: none; background: transparent; font-size: 11.5px; color: #0F172A;")
        self.search_edit.textChanged.connect(self._refresh)
        s_lay.addWidget(self.search_edit)

        clear_s_btn = QPushButton("✕")
        clear_s_btn.setObjectName("clearSearchBtn")
        clear_s_btn.setFixedSize(22, 22)
        clear_s_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_s_btn.setStyleSheet(
            "QPushButton#clearSearchBtn { background: transparent; color: #94A3B8; border: none; "
            "font-weight: bold; font-size: 11px; padding: 0; min-height: 0; min-width: 0; }"
        )
        clear_s_btn.clicked.connect(lambda: self.search_edit.clear())
        s_lay.addWidget(clear_s_btn)
        tb.addWidget(search_card)

        # Refresh Button
        refresh_btn = QPushButton(" Refresh")
        refresh_btn.setIcon(icons.get_icon("refresh", "#475569", "#0F172A", 13))
        refresh_btn.setFixedHeight(32)
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #334155; border: 1px solid #CBD5E1;
                font-size: 11.5px; font-weight: 600; border-radius: 6px; padding: 0 13px;
            }
            QPushButton:hover { background-color: #F8FAFC; color: #0F172A; }
        """)
        refresh_btn.clicked.connect(self._refresh)
        tb.addWidget(refresh_btn)

        # Export CSV Button
        self.export_btn = QPushButton(" Export CSV")
        self.export_btn.setIcon(icons.get_icon("download", "#2563EB", "#1D4ED8", 13))
        self.export_btn.setFixedHeight(32)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 11.5px; font-weight: 700; border-radius: 6px; padding: 0 13px;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        self.export_btn.clicked.connect(self._on_export_click)
        tb.addWidget(self.export_btn)

        # Primary Action Button
        self.primary_add_btn = QPushButton(" New Job Card")
        self.primary_add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 13))
        self.primary_add_btn.setFixedHeight(32)
        self.primary_add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary_add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 15px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        self.primary_add_btn.clicked.connect(self._on_primary_add_click)
        tb.addWidget(self.primary_add_btn)

        root.addWidget(tb_frame)

        # ── 2. Primary Tabs (Dual Core Workspaces) ────────────────────────────
        self.main_tabs = QTabWidget()
        self.main_tabs.setStyleSheet("""
            QTabWidget::pane {
                border: none;
                background-color: #F8FAFC;
            }
            QTabBar::tab {
                background-color: #FFFFFF;
                padding: 10px 24px;
                border: none;
                border-bottom: 3px solid transparent;
                margin-right: 2px;
                color: #64748B;
                font-size: 13px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                color: #059669;
                border-bottom: 3px solid #059669;
                font-weight: 700;
            }
            QTabBar::tab:hover:!selected {
                color: #0F172A;
                background-color: #F8FAFC;
            }
        """)

        tbl_common_style = """
            QTableWidget {
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                font-size: 11.5px;
            }
            QTableWidget::item { padding: 3px 6px; border-bottom: 1px solid #F1F5F9; color: #1E293B; }
            QTableWidget::item:selected { background-color: #EFF6FF; color: #1E40AF; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0;
                font-size: 11px; font-weight: 700; color: #64748B; padding: 7px 6px;
                letter-spacing: 0.2px;
            }
        """

        # ======================================================================
        # TAB 0: WORKSHOP JOB CARDS WORKSPACE
        # ======================================================================
        page_jc = QWidget()
        pjc_lay = QVBoxLayout(page_jc)
        pjc_lay.setContentsMargins(24, 12, 24, 14)
        pjc_lay.setSpacing(10)

        # KPI Cards (Job Cards)
        kpi_lay = QHBoxLayout()
        kpi_lay.setSpacing(12)

        self.card_total = self._kpi_card("TOTAL JOB CARDS", "0", "clipboard_check", "#2563EB", "#EFF6FF", "All workshop tickets", on_click=lambda: self._set_filter_pill("ALL"))
        self.card_active = self._kpi_card("ACTIVE IN WORKSHOP", "0", "clock", "#D97706", "#FFFBEB", "Open & in progress", on_click=lambda: self._set_filter_pill("ACTIVE"))
        self.card_ready = self._kpi_card("READY FOR DELIVERY", "0", "check_circle", "#059669", "#ECFDF5", "Repairs completed", on_click=lambda: self._set_filter_pill("COMPLETED"))
        self.card_rev = self._kpi_card("SERVICE REVENUE", "₹ 0.00", "rupee", "#0F172A", "#F1F5F9", "Completed billing")

        kpi_lay.addWidget(self.card_total)
        kpi_lay.addWidget(self.card_active)
        kpi_lay.addWidget(self.card_ready)
        kpi_lay.addWidget(self.card_rev)
        pjc_lay.addLayout(kpi_lay)

        # Job Cards Table (Consolidated 8 spacious columns)
        self.tbl = QTableWidget()
        self.tbl.setColumnCount(8)
        self.tbl.setHorizontalHeaderLabels([
            "Job Card #", "Date", "Customer", "Vehicle & Reg No.",
            "Service Category", "Technician", "Bill Total", "Status"
        ])
        self.tbl.setShowGrid(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.verticalHeader().setDefaultSectionSize(44)
        self.tbl.setStyleSheet(tbl_common_style)
        hdr = self.tbl.horizontalHeader()
        hdr.setStretchLastSection(False)
        for col, w in [(0, 140), (1, 95), (2, 165), (3, 165), (4, 140), (5, 115), (6, 105), (7, 125)]:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.tbl.setColumnWidth(col, max(w, hdr.sectionSizeHint(col) + 12))
        self.tbl.cellDoubleClicked.connect(lambda r, c: self._edit_job_card())
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._show_context_menu)
        pjc_lay.addWidget(self.tbl, 1)

        # Action Bar (Job Cards)
        ab = QFrame()
        ab.setFixedHeight(48)
        ab.setStyleSheet("background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;")
        abl = QHBoxLayout(ab)
        abl.setContentsMargins(16, 6, 16, 6)
        abl.setSpacing(8)

        self.lbl_count = QLabel("0 job card(s)")
        self.lbl_count.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #475569;")
        abl.addWidget(self.lbl_count)
        abl.addStretch(1)

        for label, icon_name, slot, bg, fg, border, hbg in [
            ("Vehicle Dossier && History", "scooter", self._view_vehicle_history, "#ECFDF5", "#059669", "#A7F3D0", "#D1FAE5"),
            ("Edit Card",                  "edit",    self._edit_job_card,        "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9"),
            ("Update Status",              "check",   self._show_status_menu,     "#EFF6FF", "#2563EB", "#BFDBFE", "#DBEAFE"),
            ("Print Sheet",                "printer", self._print_job_sheet,      "#F8FAFC", "#0F172A", "#CBD5E1", "#F1F5F9"),
            ("Delete",                     "trash",   self._delete_job_card,      "#FEF2F2", "#DC2626", "#FECACA", "#FEE2E2"),
        ]:
            btn = QPushButton(f"  {label}")
            btn.setIcon(icons.get_icon(icon_name, fg, fg, 13))
            btn.setIconSize(QSize(13, 13))
            btn.setFixedHeight(30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg}; color: {fg}; border: 1px solid {border};
                    font-size: 11.5px; font-weight: 700; padding: 0 12px; border-radius: 6px;
                }}
                QPushButton:hover {{ background-color: {hbg}; }}
            """)
            btn.clicked.connect(slot)
            abl.addWidget(btn)

        pjc_lay.addWidget(ab)

        # ======================================================================
        # TAB 1: SOLD VEHICLES & WARRANTY REGISTRY
        # ======================================================================
        page_veh = QWidget()
        pveh_lay = QVBoxLayout(page_veh)
        pveh_lay.setContentsMargins(24, 12, 24, 14)
        pveh_lay.setSpacing(10)

        # KPI Cards (Vehicles)
        veh_kpi_lay = QHBoxLayout()
        veh_kpi_lay.setSpacing(12)

        self.card_veh_total = self._kpi_card("TOTAL SOLD VEHICLES", "0", "scooter", "#059669", "#ECFDF5", "Customer profiles", on_click=lambda: self._set_veh_filter_pill("ALL"))
        self.card_veh_warranty = self._kpi_card("UNDER WARRANTY", "0", "shield", "#16A34A", "#F0FDF4", "Coverage active", on_click=lambda: self._set_veh_filter_pill("UNDER_WARRANTY"))
        self.card_veh_rc = self._kpi_card("HSRP & RC DELIVERED", "0", "check_circle", "#2563EB", "#EFF6FF", "Registration complete", on_click=lambda: self._set_veh_filter_pill("RC_HANDED_OVER"))
        self.card_veh_pending = self._kpi_card("RTO IN PROGRESS", "0", "clock", "#D97706", "#FFFBEB", "Documents pending", on_click=lambda: self._set_veh_filter_pill("DOCUMENTS_PENDING"))

        veh_kpi_lay.addWidget(self.card_veh_total)
        veh_kpi_lay.addWidget(self.card_veh_warranty)
        veh_kpi_lay.addWidget(self.card_veh_rc)
        veh_kpi_lay.addWidget(self.card_veh_pending)
        pveh_lay.addLayout(veh_kpi_lay)

        # Vehicles Table (Consolidated 8 spacious columns)
        self.veh_tbl = QTableWidget()
        self.veh_tbl.setColumnCount(8)
        self.veh_tbl.setHorizontalHeaderLabels([
            "Vehicle Code", "Model & Variant", "Customer & Mobile", "Chassis / VIN",
            "Registration Plate", "Purchased", "Warranty Coverage", "RTO / RC Status"
        ])
        self.veh_tbl.setShowGrid(False)
        self.veh_tbl.setAlternatingRowColors(True)
        self.veh_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.veh_tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.veh_tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.veh_tbl.verticalHeader().setVisible(False)
        self.veh_tbl.verticalHeader().setDefaultSectionSize(44)
        self.veh_tbl.setStyleSheet(tbl_common_style)
        vhdr = self.veh_tbl.horizontalHeader()
        vhdr.setStretchLastSection(False)
        for col, w in [(0, 110), (1, 160), (2, 165), (3, 135), (4, 150), (5, 105), (6, 160), (7, 145)]:
            vhdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.veh_tbl.setColumnWidth(col, max(w, vhdr.sectionSizeHint(col) + 12))
        self.veh_tbl.cellDoubleClicked.connect(lambda r, c: self._open_selected_vehicle_profile())
        self.veh_tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.veh_tbl.customContextMenuRequested.connect(self._show_veh_context_menu)
        pveh_lay.addWidget(self.veh_tbl, 1)

        # Action Bar (Vehicles)
        v_ab = QFrame()
        v_ab.setFixedHeight(48)
        v_ab.setStyleSheet("background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;")
        v_abl = QHBoxLayout(v_ab)
        v_abl.setContentsMargins(16, 6, 16, 6)
        v_abl.setSpacing(8)

        self.lbl_veh_count = QLabel("0 vehicle profile(s)")
        self.lbl_veh_count.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #475569;")
        v_abl.addWidget(self.lbl_veh_count)
        v_abl.addStretch(1)

        for label, icon_name, slot, bg, fg, border, hbg in [
            ("Vehicle Dossier && History", "scooter", self._open_selected_vehicle_profile, "#ECFDF5", "#059669", "#A7F3D0", "#D1FAE5"),
            ("+ Book Service",             "wrench",  self._create_jc_for_selected_vehicle, "#EFF6FF", "#2563EB", "#BFDBFE", "#DBEAFE"),
            ("Edit Profile",               "edit",    self._edit_selected_vehicle,          "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9"),
            ("Export CSV",                 "download", self._export_vehicles_csv,           "#F8FAFC", "#0F172A", "#CBD5E1", "#F1F5F9"),
        ]:
            btn = QPushButton(f"  {label}")
            btn.setIcon(icons.get_icon(icon_name, fg, fg, 13))
            btn.setIconSize(QSize(13, 13))
            btn.setFixedHeight(30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg}; color: {fg}; border: 1px solid {border};
                    font-size: 11.5px; font-weight: 700; padding: 0 12px; border-radius: 6px;
                }}
                QPushButton:hover {{ background-color: {hbg}; }}
            """)
            btn.clicked.connect(slot)
            v_abl.addWidget(btn)

        pveh_lay.addWidget(v_ab)

        # Add both tabs to main_tabs
        self.main_tabs.addTab(page_jc, icons.get_icon("wrench", "#059669", "#059669", 15), "Workshop Job Cards")
        self.main_tabs.addTab(page_veh, icons.get_icon("scooter", "#059669", "#059669", 15), "Sold Vehicles && Warranty Registry")
        self.main_tabs.currentChanged.connect(self._on_tab_changed)

        root.addWidget(self.main_tabs, 1)

    def _on_tab_changed(self, idx: int):
        self._active_mode = "JC" if idx == 0 else "VEH"
        if idx == 0:
            self.search_edit.setPlaceholderText("Search JC #, Customer, Chassis, Reg #, Technician…")
            self.primary_add_btn.setText(" New Job Card")
            self.primary_add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 13))
            self.export_btn.setText(" Export CSV")
        else:
            self.search_edit.setPlaceholderText("Search Vehicle ID, Model, Chassis / VIN, Reg plate, Owner…")
            self.primary_add_btn.setText(" Register Vehicle")
            self.primary_add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 13))
            self.export_btn.setText(" Export CSV")
        self._populate_status_combo_for_mode("JC" if idx == 0 else "VEH")
        self._refresh()

    def _set_mode(self, mode: str):
        self._active_mode = mode
        self.main_tabs.setCurrentIndex(0 if mode == "JC" else 1)

    def _on_primary_add_click(self):
        if self._active_mode == "JC":
            self._new_job_card()
        else:
            dlg = VehicleEditDialog({}, self)
            if dlg.exec():
                show_toast(self, "Vehicle Registered", "New sold vehicle profile created", "check_circle")
                self._refresh()

    def _on_export_click(self):
        if self._active_mode == "JC":
            self._export_csv()
        else:
            self._export_vehicles_csv()

    # ─── Status Combo & Filter Helpers ───────────────────────────────────────
    def _populate_status_combo_for_mode(self, mode: str):
        if not hasattr(self, "status_combo"):
            return
        self.status_combo.blockSignals(True)
        self.status_combo.clear()
        if mode == "JC":
            items = [
                ("All Statuses", "ALL"),
                ("⚡ In Workshop", "ACTIVE"),
                ("⏳ Open", "OPEN"),
                ("🔧 In Progress", "IN_PROGRESS"),
                ("⚠️ Waiting Parts", "WAITING_FOR_PARTS"),
                ("✓ Completed", "COMPLETED"),
                ("🚚 Delivered", "DELIVERED"),
            ]
            for label, data in items:
                self.status_combo.addItem(label, data)
            target = getattr(self, "_active_status_filter", "ALL")
            for i in range(self.status_combo.count()):
                if self.status_combo.itemData(i) == target:
                    self.status_combo.setCurrentIndex(i)
                    break
        else:
            items = [
                ("All Sold Vehicles", "ALL"),
                ("🛡 Under Warranty", "UNDER_WARRANTY"),
                ("⚠️ Warranty Expired", "WARRANTY_EXPIRED"),
                ("✓ RC Delivered", "RC_HANDED_OVER"),
                ("⏳ RC Pending", "DOCUMENTS_PENDING"),
            ]
            for label, data in items:
                self.status_combo.addItem(label, data)
            target = getattr(self, "_active_veh_filter", "ALL")
            for i in range(self.status_combo.count()):
                if self.status_combo.itemData(i) == target:
                    self.status_combo.setCurrentIndex(i)
                    break
        self.status_combo.blockSignals(False)

    def _on_status_combo_changed(self, idx: int):
        data = self.status_combo.itemData(idx)
        if not data:
            return
        if self._active_mode == "JC":
            self._active_status_filter = data
        else:
            self._active_veh_filter = data
        self._refresh()

    def _set_filter_pill(self, key: str):
        self._active_status_filter = key
        if hasattr(self, "status_combo") and self._active_mode == "JC":
            for i in range(self.status_combo.count()):
                if self.status_combo.itemData(i) == key:
                    self.status_combo.blockSignals(True)
                    self.status_combo.setCurrentIndex(i)
                    self.status_combo.blockSignals(False)
                    break
        self._refresh()

    def _update_pills_style(self):
        pass

    def _set_veh_filter_pill(self, key: str):
        self._active_veh_filter = key
        if hasattr(self, "status_combo") and self._active_mode == "VEH":
            for i in range(self.status_combo.count()):
                if self.status_combo.itemData(i) == key:
                    self.status_combo.blockSignals(True)
                    self.status_combo.setCurrentIndex(i)
                    self.status_combo.blockSignals(False)
                    break
        self._refresh()

    def _update_veh_pills_style(self):
        pass

    def _kpi_card(self, title: str, val: str, icon_name: str, color: str, bg_color: str, sub: str = "", on_click=None) -> QFrame:
        c = QFrame()
        cid = f"kpi_{abs(hash(title))}"
        c.setObjectName(cid)
        hover_style = f"QFrame#{cid}:hover {{ background-color: #F8FAFC; border-color: {color}; }}" if on_click else ""
        c.setStyleSheet(f"""
            QFrame#{cid} {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {color};
                border-radius: 8px;
            }}
            {hover_style}
        """)
        if on_click:
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.mousePressEvent = lambda event: on_click()

        cl = QHBoxLayout(c)
        cl.setContentsMargins(16, 10, 16, 10)
        cl.setSpacing(12)

        vb = QVBoxLayout()
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(2)
        lbl_t = QLabel(title.upper())
        lbl_t.setStyleSheet("font-size: 9.5px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent; padding: 0px;")
        lbl_v = QLabel(val)
        lbl_v.setObjectName("val")
        lbl_v.setStyleSheet(f"font-size: 19px; font-weight: 800; color: {color}; border: none; background: transparent; padding: 0px;")
        lbl_s = QLabel(sub)
        lbl_s.setObjectName("sub")
        lbl_s.setStyleSheet("font-size: 10.5px; font-weight: 500; color: #94A3B8; border: none; background: transparent; padding: 0px;")
        if not sub:
            lbl_s.setVisible(False)
        vb.addWidget(lbl_t)
        vb.addWidget(lbl_v)
        vb.addWidget(lbl_s)
        cl.addLayout(vb, 1)

        # Vector Icon Container Box
        ic_box = QFrame()
        ic_box.setFixedSize(36, 36)
        ic_box.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_color};
                border: 1px solid {color}33;
                border-radius: 8px;
            }}
        """)
        ic_lay = QHBoxLayout(ic_box)
        ic_lay.setContentsMargins(0, 0, 0, 0)
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, color, 18))
        ic.setStyleSheet("border: none; background: transparent; padding: 0px;")
        ic_lay.addWidget(ic, alignment=Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(ic_box)

        return c

    # ─── Refresh & Table Population ──────────────────────────────────────────
    def _refresh(self):
        if getattr(self, "_active_mode", "JC") == "VEH":
            self._refresh_vehicles()
        else:
            self._refresh_job_cards()

    def _refresh_job_cards(self):
        q = self.search_edit.text().strip()
        st_filter = getattr(self, "_active_status_filter", "ALL")

        sql = """SELECT * FROM job_cards WHERE 1=1"""
        params = []
        if q:
            sql += " AND (job_card_no LIKE ? OR customer_name LIKE ? OR customer_phone LIKE ? OR chassis_no LIKE ? OR reg_number LIKE ? OR technician_name LIKE ?)"
            params += [f"%{q}%"] * 6

        if st_filter == "ACTIVE":
            sql += " AND status IN ('OPEN', 'IN_PROGRESS', 'WAITING_FOR_PARTS')"
        elif st_filter != "ALL":
            sql += " AND status = ?"
            params.append(st_filter)

        sql += " ORDER BY id DESC"

        rows = db.fetchall(sql, params)
        self._data = rows

        # Clear previous items & cell widgets to prevent ghost floating widgets
        self.tbl.clearContents()
        self.tbl.setRowCount(len(rows))

        # Calculate KPIs
        all_cards = db.fetchall("SELECT status, grand_total FROM job_cards")
        tot_cnt = len(all_cards)
        active_cnt = sum(1 for c in all_cards if c["status"] in ("OPEN", "IN_PROGRESS", "WAITING_FOR_PARTS"))
        ready_cnt = sum(1 for c in all_cards if c["status"] == "COMPLETED")
        rev_tot = sum(float(c["grand_total"] or 0) for c in all_cards if c["status"] in ("COMPLETED", "DELIVERED"))

        # Detailed breakdown for filter pills
        open_cnt = sum(1 for c in all_cards if c["status"] == "OPEN")
        in_prog_cnt = sum(1 for c in all_cards if c["status"] == "IN_PROGRESS")
        wait_cnt = sum(1 for c in all_cards if c["status"] == "WAITING_FOR_PARTS")
        deliv_cnt = sum(1 for c in all_cards if c["status"] == "DELIVERED")

        if "ALL" in self._filter_pills:
            self._filter_pills["ALL"].setText(f" All Job Cards ({tot_cnt})")
        if "ACTIVE" in self._filter_pills:
            self._filter_pills["ACTIVE"].setText(f" ⚡ In Workshop ({active_cnt})")
        if "OPEN" in self._filter_pills:
            self._filter_pills["OPEN"].setText(f" ⏳ Open ({open_cnt})")
        if "IN_PROGRESS" in self._filter_pills:
            self._filter_pills["IN_PROGRESS"].setText(f" 🔧 In Progress ({in_prog_cnt})")
        if "WAITING_FOR_PARTS" in self._filter_pills:
            self._filter_pills["WAITING_FOR_PARTS"].setText(f" ⚠️ Waiting Parts ({wait_cnt})")
        if "COMPLETED" in self._filter_pills:
            self._filter_pills["COMPLETED"].setText(f" ✓ Completed ({ready_cnt})")
        if "DELIVERED" in self._filter_pills:
            self._filter_pills["DELIVERED"].setText(f" 🚚 Delivered ({deliv_cnt})")

        self.card_total.findChild(QLabel, "val").setText(str(tot_cnt))
        self.card_active.findChild(QLabel, "val").setText(str(active_cnt))
        self.card_ready.findChild(QLabel, "val").setText(str(ready_cnt))
        self.card_rev.findChild(QLabel, "val").setText(_fmt(rev_tot))

        for r, row in enumerate(rows):
            # Col 0: Job Card #
            it0 = QTableWidgetItem(row["job_card_no"])
            it0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it0.setForeground(QColor("#059669"))
            f0 = it0.font(); f0.setBold(True); it0.setFont(f0)
            self.tbl.setItem(r, 0, it0)

            # Col 1: Date
            it1 = QTableWidgetItem(row["created_at"][:10])
            it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl.setItem(r, 1, it1)

            # Col 2: Customer (2-line)
            cname = row["customer_name"]
            cphone = row["customer_phone"] or "—"
            self.tbl.setCellWidget(r, 2, _make_two_line_cell(cname, cphone, "#0F172A", "#64748B"))

            # Col 3: Vehicle & Reg No. (2-line)
            vmodel = row.get("vehicle_model") or "Falcon EV"
            vsub = f"Plate: {row['reg_number']}" if row.get("reg_number") else f"Chassis: {row.get('chassis_no') or '—'}"
            vcol = "#2563EB" if row.get("reg_number") else "#64748B"
            self.tbl.setCellWidget(r, 3, _make_two_line_cell(vmodel, vsub, "#0F172A", vcol))

            # Col 4: Service Category
            it4 = QTableWidgetItem(row["service_type"])
            it4.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.tbl.setItem(r, 4, it4)

            # Col 5: Technician
            it5 = QTableWidgetItem(row["technician_name"] or "—")
            it5.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.tbl.setItem(r, 5, it5)

            # Col 6: Bill Total
            it6 = QTableWidgetItem(f"{float(row['grand_total'] or 0):,.2f}")
            it6.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it6.setForeground(QColor("#059669"))
            f6 = it6.font(); f6.setBold(True); it6.setFont(f6)
            self.tbl.setItem(r, 6, it6)

            # Col 7: Status Badge
            self.tbl.setCellWidget(r, 7, _make_status_badge(row["status"]))

        tot_val = sum(float(r["grand_total"] or 0) for r in rows)
        self.lbl_count.setText(f"Showing {len(rows)} job card(s)  •  Total: {_fmt(tot_val)}")

    def _refresh_vehicles(self):
        q = self.search_edit.text().strip()
        veh_filter = getattr(self, "_active_veh_filter", "ALL")
        rows = db.get_customer_vehicles(q=q, status=veh_filter)
        self._veh_data = rows

        # Clear previous items & cell widgets
        self.veh_tbl.clearContents()
        self.veh_tbl.setRowCount(len(rows))

        # KPI Metrics
        kpis = db.get_aftersales_kpis()
        tot_v = kpis.get("total_vehicles", 0)
        under_w = kpis.get("under_warranty", 0)
        rc_done = kpis.get("rc_delivered", 0)
        rto_pend = kpis.get("rto_pending", 0)

        self.card_veh_total.findChild(QLabel, "val").setText(str(tot_v))
        self.card_veh_warranty.findChild(QLabel, "val").setText(str(under_w))
        self.card_veh_rc.findChild(QLabel, "val").setText(str(rc_done))
        self.card_veh_pending.findChild(QLabel, "val").setText(str(rto_pend))

        # Update vehicle filter pills
        if "ALL" in self._veh_filter_pills:
            self._veh_filter_pills["ALL"].setText(f" All Sold Vehicles ({tot_v})")
        if "UNDER_WARRANTY" in self._veh_filter_pills:
            self._veh_filter_pills["UNDER_WARRANTY"].setText(f" 🛡 Under Warranty ({under_w})")
        if "WARRANTY_EXPIRED" in self._veh_filter_pills:
            self._veh_filter_pills["WARRANTY_EXPIRED"].setText(f" ⚠️ Expired ({max(0, tot_v - under_w)})")
        if "RC_HANDED_OVER" in self._veh_filter_pills:
            self._veh_filter_pills["RC_HANDED_OVER"].setText(f" ✓ RC Delivered ({rc_done})")
        if "DOCUMENTS_PENDING" in self._veh_filter_pills:
            self._veh_filter_pills["DOCUMENTS_PENDING"].setText(f" ⏳ RC Pending ({rto_pend})")

        for r, row in enumerate(rows):
            v_id = row.get("vehicle_code") or f"VEH-{row['id']:04d}"
            model_full = f"{row.get('model_name') or 'Falcon EV'} {row.get('variant') or ''}".strip()
            chassis = row.get("chassis_no") or "—"
            cname = row.get("cust_name") or row.get("customer_name") or "Walk-in Customer"
            cphone = row.get("cust_phone") or row.get("customer_phone") or "—"
            reg_plate = row.get("reg_number") or "Not Registered"
            pdate = row.get("purchase_date") or "—"

            # Col 0: Vehicle Code
            it0 = QTableWidgetItem(v_id)
            it0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it0.setForeground(QColor("#059669"))
            f0 = it0.font(); f0.setBold(True); it0.setFont(f0)
            self.veh_tbl.setItem(r, 0, it0)

            # Col 1: Model & Variant
            it1 = QTableWidgetItem(model_full)
            it1.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            it1.setForeground(QColor("#0F172A"))
            f1 = it1.font(); f1.setBold(True); it1.setFont(f1)
            self.veh_tbl.setItem(r, 1, it1)

            # Col 2: Customer & Mobile (2-line)
            self.veh_tbl.setCellWidget(r, 2, _make_two_line_cell(cname, cphone, "#0F172A", "#64748B"))

            # Col 3: Chassis / VIN
            it3 = QTableWidgetItem(chassis)
            it3.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it3.setForeground(QColor("#334155"))
            f3 = it3.font(); f3.setBold(True); it3.setFont(f3)
            self.veh_tbl.setItem(r, 3, it3)

            # Col 4: Registration Plate
            it4 = QTableWidgetItem(reg_plate)
            it4.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if reg_plate != "Not Registered":
                it4.setForeground(QColor("#1E40AF"))
                f4 = it4.font(); f4.setBold(True); it4.setFont(f4)
            else:
                it4.setForeground(QColor("#94A3B8"))
            self.veh_tbl.setItem(r, 4, it4)

            # Col 5: Purchased
            it5 = QTableWidgetItem(pdate)
            it5.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.veh_tbl.setItem(r, 5, it5)

            # Col 6: Warranty Coverage Badge
            w_st = (row.get("warranty_status") or "ACTIVE").upper()
            w_end = row.get("warranty_end_date") or ""
            today_str = datetime.now().strftime("%Y-%m-%d")
            if w_st == "ACTIVE" and (not w_end or w_end >= today_str):
                w_badge = _make_badge("Under Warranty", "shield", "#059669", "#ECFDF5", "#A7F3D0")
            elif w_st == "EXPIRED" or (w_end and w_end < today_str):
                w_badge = _make_badge("Expired", "alert_triangle", "#DC2626", "#FEF2F2", "#FECACA")
            elif w_st == "VOID":
                w_badge = _make_badge("Void", "close", "#DC2626", "#FEF2F2", "#FECACA")
            else:
                w_badge = _make_badge(w_st.title(), "shield", "#2563EB", "#EFF6FF", "#BFDBFE")
            self.veh_tbl.setCellWidget(r, 6, w_badge)

            # Col 7: RTO / RC Status Badge
            rc_st = (row.get("rto_status") or "DOCUMENTS_PENDING").upper()
            if rc_st == "RC_HANDED_OVER":
                rc_badge = _make_badge("RC Delivered", "check_circle", "#059669", "#ECFDF5", "#A7F3D0")
            elif rc_st == "NUMBER_ALLOCATED":
                rc_badge = _make_badge("Number Allocated", "tag", "#2563EB", "#EFF6FF", "#BFDBFE")
            elif rc_st == "SUBMITTED_TO_RTO":
                rc_badge = _make_badge("At RTO", "activity", "#7C3AED", "#F5F3FF", "#DDD6FE")
            else:
                rc_badge = _make_badge("Docs Pending", "clock", "#D97706", "#FFFBEB", "#FDE68A")
            self.veh_tbl.setCellWidget(r, 7, rc_badge)

        self.lbl_veh_count.setText(f"Showing {len(rows)} registered vehicle profile(s)")

    def _selected(self):
        r = self.tbl.currentRow()
        return self._data[r] if 0 <= r < len(self._data) else None

    # ─── Context Menu ────────────────────────────────────────────────────────
    def _show_context_menu(self, pos):
        jc = self._selected()
        if not jc:
            return
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #FFFFFF; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 4px; font-size: 12px;
            }
            QMenu::item { padding: 6px 18px; border-radius: 4px; }
            QMenu::item:selected { background-color: #EFF6FF; color: #1E40AF; }
        """)

        a_edit = menu.addAction(icons.get_icon("edit", "#059669"), "Edit Job Card")
        a_print = menu.addAction(icons.get_icon("printer", "#0284C7"), "Print Job Sheet & Bill (PDF)")
        a_history = menu.addAction(icons.get_icon("history", "#475569"), "View Vehicle Service History")
        menu.addSeparator()

        sub_st = menu.addMenu(icons.get_icon("activity", "#059669"), "Quick Status Update")
        sub_st.setStyleSheet(menu.styleSheet())
        a_open = sub_st.addAction(icons.get_icon("clock", "#D97706"), "Mark Open")
        a_prog = sub_st.addAction(icons.get_icon("wrench", "#2563EB"), "Mark In Progress")
        a_wait = sub_st.addAction(icons.get_icon("alert_triangle", "#7C3AED"), "Mark Waiting for Parts")
        a_comp = sub_st.addAction(icons.get_icon("check_circle", "#059669"), "Mark Completed")
        a_deliv = sub_st.addAction(icons.get_icon("truck", "#16A34A"), "Mark Delivered")
        a_cancel = sub_st.addAction(icons.get_icon("close", "#DC2626"), "Cancel Job Card")

        menu.addSeparator()
        a_delete = menu.addAction(icons.get_icon("trash", "#DC2626"), "Delete Job Card")

        action = menu.exec(self.tbl.viewport().mapToGlobal(pos))
        if action == a_edit:
            self._edit_job_card()
        elif action == a_print:
            self._print_job_sheet()
        elif action == a_history:
            self._view_vehicle_history()
        elif action == a_open:
            self._update_status_to("OPEN")
        elif action == a_prog:
            self._update_status_to("IN_PROGRESS")
        elif action == a_wait:
            self._update_status_to("WAITING_FOR_PARTS")
        elif action == a_comp:
            self._update_status_to("COMPLETED")
        elif action == a_deliv:
            self._update_status_to("DELIVERED")
        elif action == a_cancel:
            self._update_status_to("CANCELLED")
        elif action == a_delete:
            self._delete_job_card()

    # ─── Action Handlers ─────────────────────────────────────────────────────
    def _new_job_card(self):
        dlg = JobCardDialog(parent=self)
        if dlg.exec():
            show_toast(self, "Job Card Created", f"Job card #{dlg.jc_no} recorded", "check_circle")
            self._refresh()

    def _edit_job_card(self):
        jc = self._selected()
        if not jc:
            QMessageBox.information(self, "Select Job Card", "Please select a job card to view or edit.")
            return
        dlg = JobCardDialog(job_card_id=jc["id"], parent=self)
        if dlg.exec():
            show_toast(self, "Job Card Updated", f"Job card #{jc['job_card_no']} updated", "check_circle")
            self._refresh()

    def _view_vehicle_history(self):
        jc = self._selected()
        if not jc or not jc.get("chassis_no"):
            QMessageBox.information(self, "Select Vehicle", "Please select a job card with a recorded Chassis / VIN number.")
            return
        dlg = VehicleProfileDialog(jc["chassis_no"], self)
        dlg.exec()
        self._refresh()

    def _show_status_menu(self):
        jc = self._selected()
        if not jc:
            QMessageBox.information(self, "Select Job Card", "Please select a job card first.")
            return

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #FFFFFF; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 4px; font-size: 12px;
            }
            QMenu::item { padding: 6px 18px; border-radius: 4px; }
            QMenu::item:selected { background-color: #EFF6FF; color: #1E40AF; }
        """)

        a_open  = menu.addAction(icons.get_icon("clock", "#D97706"), "Mark Open")
        a_prog  = menu.addAction(icons.get_icon("wrench", "#2563EB"), "Mark In Progress")
        a_wait  = menu.addAction(icons.get_icon("alert_triangle", "#7C3AED"), "Mark Waiting for Parts")
        a_comp  = menu.addAction(icons.get_icon("check_circle", "#059669"), "Mark Completed (Ready for Pickup)")
        a_deliv = menu.addAction(icons.get_icon("truck", "#16A34A"), "Mark Delivered (Vehicle Handover)")
        menu.addSeparator()
        a_cancel = menu.addAction(icons.get_icon("close", "#DC2626"), "Cancel Job Card")

        sender_btn = self.sender()
        pos = sender_btn.mapToGlobal(sender_btn.rect().bottomLeft()) if sender_btn else self.cursor().pos()
        action = menu.exec(pos)

        if action == a_open:
            self._update_status_to("OPEN")
        elif action == a_prog:
            self._update_status_to("IN_PROGRESS")
        elif action == a_wait:
            self._update_status_to("WAITING_FOR_PARTS")
        elif action == a_comp:
            self._update_status_to("COMPLETED")
        elif action == a_deliv:
            self._update_status_to("DELIVERED")
        elif action == a_cancel:
            self._update_status_to("CANCELLED")

    def _update_status_to(self, new_status: str):
        jc = self._selected()
        if not jc:
            return
        db.update_job_card_status(jc["id"], new_status)
        show_toast(self, "Status Updated", f"Job Card #{jc['job_card_no']} is now {new_status}", "check_circle")
        self._refresh()

    def _mark_completed(self):
        self._update_status_to("COMPLETED")

    def _print_job_sheet(self):
        jc = self._selected()
        if not jc:
            QMessageBox.information(self, "Select Job Card", "Please select a job card to print.")
            return

        full_jc = db.get_job_card(jc["id"])
        if not full_jc:
            QMessageBox.warning(self, "Error", "Could not load full job card details.")
            return

        try:
            pdf_path = pdf_invoice.generate_job_card_pdf(full_jc)
            from print_preview_dialog import show_print_preview
            show_print_preview(self, pdf_path, f"Job Card #{full_jc.get('job_card_no', '')}", "a4")
        except Exception as e:
            show_friendly_error(self, "PDF Print Error", e, context="generate job sheet PDF")

    def _delete_job_card(self):
        jc = self._selected()
        if not jc:
            QMessageBox.information(self, "Select Job Card", "Please select a job card to delete.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Job Card Deletion",
            f"Are you sure you want to permanently delete Job Card #{jc['job_card_no']} for {jc['customer_name']}?\n\n"
            f"Vehicle VIN: {jc.get('chassis_no') or '—'}\nTotal: {_fmt(jc.get('grand_total') or 0)}\n\n"
            f"This will remove all associated diagnostics and spare parts records.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                db.delete_job_card(jc["id"])
                show_toast(self, "Job Card Deleted", f"Job Card #{jc['job_card_no']} removed", "trash")
                self._refresh()
            except Exception as e:
                show_friendly_error(self, "Delete Error", e, context="delete job card")

    def _export_csv(self):
        if not self._data:
            QMessageBox.information(self, "Export CSV", "No job cards to export in the current view.")
            return

        reports_dir = Path(__file__).resolve().parent.parent / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_file = reports_dir / f"Service_Job_Cards_{ts}.csv"

        try:
            with open(csv_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Job Card #", "Date", "Customer Name", "Customer Phone",
                    "Vehicle Model", "Reg Number", "Chassis / VIN", "Odometer (km)",
                    "Service Type", "Technician", "Labor Charges (Rs)", "Parts Total (Rs)",
                    "Discount (Rs)", "Tax Rate (%)", "Tax Amount (Rs)", "Grand Total (Rs)",
                    "Paid Amount (Rs)", "Payment Method", "Status", "Complaints", "Work Done"
                ])
                for r in self._data:
                    writer.writerow([
                        r.get("job_card_no", ""),
                        r.get("created_at", ""),
                        r.get("customer_name", ""),
                        r.get("customer_phone", ""),
                        r.get("vehicle_model", ""),
                        r.get("reg_number", ""),
                        r.get("chassis_no", ""),
                        r.get("odometer_km", 0),
                        r.get("service_type", ""),
                        r.get("technician_name", ""),
                        r.get("labor_charges", 0),
                        r.get("parts_total", 0),
                        r.get("discount", 0),
                        r.get("tax_rate", 18.0),
                        r.get("tax_amount", 0),
                        r.get("grand_total", 0),
                        r.get("paid_amount", 0),
                        r.get("payment_method", ""),
                        r.get("status", ""),
                        (r.get("complaints") or "").replace("\n", " "),
                        (r.get("work_done") or "").replace("\n", " ")
                    ])

            show_toast(self, "Export Complete", f"Exported {len(self._data)} job card(s) to CSV", "check_circle")
            _open_file(str(csv_file))
        except Exception as e:
            show_friendly_error(self, "Export Failed", e, context="export CSV report")

    # ─── Vehicle Registry Action Handlers ────────────────────────────────────
    def _selected_vehicle(self):
        r = self.veh_tbl.currentRow()
        data = getattr(self, "_veh_data", [])
        return data[r] if 0 <= r < len(data) else None

    def _open_selected_vehicle_profile(self):
        v = self._selected_vehicle()
        if not v:
            QMessageBox.information(self, "Select Vehicle", "Please select a vehicle profile to view its dossier.")
            return
        dlg = VehicleProfileDialog(v["chassis_no"], self)
        dlg.exec()
        self._refresh()

    def _create_jc_for_selected_vehicle(self):
        v = self._selected_vehicle()
        if not v:
            QMessageBox.information(self, "Select Vehicle", "Please select a vehicle to book service / create a job card.")
            return
        dlg = JobCardDialog(parent=self)
        dlg.chassis_edit.setText(v.get("chassis_no", ""))
        dlg.cust_name_edit.setText(v.get("cust_name") or v.get("customer_name") or "")
        dlg.cust_phone_edit.setText(v.get("cust_phone") or v.get("customer_phone") or "")
        dlg.model_edit.setText(f"{v.get('model_name', '')} {v.get('variant', '')}".strip())
        dlg.reg_no_edit.setText(v.get("reg_number") or "")
        dlg.odo_spin.setValue(float(v.get("current_odometer_km") or 0))
        if dlg.exec():
            show_toast(self, "Job Card Created", f"Service booked for VIN #{v.get('chassis_no')}", "check_circle")
            self._refresh()

    def _edit_selected_vehicle(self):
        v = self._selected_vehicle()
        if not v:
            QMessageBox.information(self, "Select Vehicle", "Please select a vehicle profile to edit.")
            return
        dlg = VehicleEditDialog(v, self)
        if dlg.exec():
            show_toast(self, "Vehicle Profile Updated", f"Vehicle #{v.get('vehicle_code')} saved", "check_circle")
            self._refresh()

    def _show_veh_context_menu(self, pos):
        v = self._selected_vehicle()
        if not v:
            return
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #FFFFFF; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 4px; font-size: 12px;
            }
            QMenu::item { padding: 6px 18px; border-radius: 4px; }
            QMenu::item:selected { background-color: #EFF6FF; color: #1E40AF; }
        """)

        a_dossier = menu.addAction(icons.get_icon("scooter", "#059669"), "View Vehicle Dossier & Service Logs")
        a_book = menu.addAction(icons.get_icon("wrench", "#2563EB"), "Book Service (Open Job Card)")
        a_edit = menu.addAction(icons.get_icon("edit", "#475569"), "Edit Vehicle / RC / Warranty Profile")
        menu.addSeparator()
        a_export = menu.addAction(icons.get_icon("download", "#0F172A"), "Export Registry to CSV")

        action = menu.exec(self.veh_tbl.viewport().mapToGlobal(pos))
        if action == a_dossier:
            self._open_selected_vehicle_profile()
        elif action == a_book:
            self._create_jc_for_selected_vehicle()
        elif action == a_edit:
            self._edit_selected_vehicle()
        elif action == a_export:
            self._export_vehicles_csv()

    def _export_vehicles_csv(self):
        data = getattr(self, "_veh_data", [])
        if not data:
            QMessageBox.information(self, "Export CSV", "No vehicle profiles to export in current view.")
            return

        reports_dir = Path(__file__).resolve().parent.parent / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_file = reports_dir / f"Customer_Vehicle_Registry_{ts}.csv"

        try:
            with open(csv_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Vehicle ID", "Model", "Variant", "Color", "Chassis / VIN",
                    "Motor Number", "Battery Serial", "Charger Serial", "Customer Name",
                    "Customer Phone", "Invoice No", "Purchase Date", "Delivery Date",
                    "Odometer (km)", "Reg Number", "RTO Office", "RTO Status",
                    "Warranty Status", "Warranty End Date", "Insurance Company", "Insurance Policy"
                ])
                for v in data:
                    writer.writerow([
                        v.get("vehicle_code", ""),
                        v.get("model_name", ""),
                        v.get("variant", ""),
                        v.get("color", ""),
                        v.get("chassis_no", ""),
                        v.get("motor_no", ""),
                        v.get("battery_serial", ""),
                        v.get("charger_serial", ""),
                        v.get("cust_name") or v.get("customer_name") or "",
                        v.get("cust_phone") or v.get("customer_phone") or "",
                        v.get("invoice_no", ""),
                        v.get("purchase_date", ""),
                        v.get("delivery_date", ""),
                        v.get("current_odometer_km", 0),
                        v.get("reg_number", ""),
                        v.get("rto_office", ""),
                        v.get("rto_status", ""),
                        v.get("warranty_status", ""),
                        v.get("warranty_end_date", ""),
                        v.get("insurance_company", ""),
                        v.get("insurance_policy_no", "")
                    ])
            show_toast(self, "Export Complete", f"Exported {len(data)} vehicle profile(s) to CSV", "check_circle")
            _open_file(str(csv_file))
        except Exception as e:
            show_friendly_error(self, "Export Failed", e, context="export vehicles CSV")
