"""
pages/purchase_bills.py — Procurement Purchase Bills & Serials Intake for Falcon EV Showroom
Handles statutory supplier bills, multi-line items, EV scooter serial number tracking,
multi-state GST routing, proportional landed cost allocation down to the paise,
atomic single-transaction posting, and verified cancellation safeguards.
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QAbstractItemView, QTextEdit, QDoubleSpinBox, QSpinBox,
    QDateEdit, QFileDialog, QScrollArea, QSplitter, QInputDialog
)
from PyQt6.QtCore import Qt, QSize, QDate
from PyQt6.QtGui import QColor, QFont
from datetime import datetime, date
import os
import shutil
from pathlib import Path
from decimal import Decimal
import database as db
import icons
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit

COLOUR_OPTIONS = [
    "Pearl White",
    "Metallic Black",
    "Crimson Red",
    "Ocean Blue",
    "Titanium Silver",
    "Forest Green",
    "Matte Grey",
    "Golden Yellow",
    "Other"
]


def _fmt(val):
    return f"₹ {float(val or 0):,.2f}"


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(130)
    lbl.setStyleSheet(
        "font-size: 11px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.5px; border: none; background: transparent;"
    )
    return lbl


class ScooterSerialsDialog(QDialog):
    """
    Sub-modal dialog for entering unique physical serial numbers for an EV scooter line item.
    Enforces Chassis, Motor, and Battery uniqueness. Barcode scanner friendly.
    """

    def __init__(self, parent=None, product_name: str = "", quantity: int = 1,
                 existing_serials: list = None, read_only: bool = False):
        super().__init__(parent)
        self.product_name = product_name
        self.quantity = quantity
        self.existing_serials = existing_serials or []
        self.read_only = read_only
        self.serials_result = []

        self.setWindowTitle(f"Serial Numbers Intake — {product_name} ({quantity} Units)")
        self.setFixedWidth(860)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        header = QLabel(f"Vehicle Serial Numbers: {self.product_name}")
        header.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        sub = QLabel(
            f"Enter exact physical serials for {self.quantity} unit(s). "
            "Chassis, Motor & Battery numbers are mandatory and must be globally unique."
        )
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(header)
        root.addWidget(sub)

        # Table for serials
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "Unit #", "Chassis Number *", "Motor Number *",
            "Battery Number *", "Charger Number", "Colour"
        ])
        self.table.setRowCount(self.quantity)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
                gridline-color: #F1F5F9; font-size: 12px;
            }
            QHeaderView::section {
                background: #F8FAFC; color: #475569; font-weight: 700; font-size: 11px;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 6px;
            }
        """)

        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        self._row_widgets = []
        for i in range(self.quantity):
            ex = self.existing_serials[i] if i < len(self.existing_serials) else {}

            # Unit #
            it_idx = QTableWidgetItem(f"#{i + 1}")
            it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_idx.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(i, 0, it_idx)

            # Chassis
            chassis_edit = QLineEdit()
            chassis_edit.setPlaceholderText("Scan / enter chassis...")
            chassis_edit.setText(ex.get("chassis_no", ""))
            chassis_edit.setReadOnly(self.read_only)
            self.table.setCellWidget(i, 1, chassis_edit)

            # Motor
            motor_edit = QLineEdit()
            motor_edit.setPlaceholderText("Scan / enter motor...")
            motor_edit.setText(ex.get("motor_no", ""))
            motor_edit.setReadOnly(self.read_only)
            self.table.setCellWidget(i, 2, motor_edit)

            # Battery
            bat_edit = QLineEdit()
            bat_edit.setPlaceholderText("Scan / enter battery...")
            bat_edit.setText(ex.get("battery_no", ""))
            bat_edit.setReadOnly(self.read_only)
            self.table.setCellWidget(i, 3, bat_edit)

            # Charger
            chg_edit = QLineEdit()
            chg_edit.setPlaceholderText("Optional charger...")
            chg_edit.setText(ex.get("charger_no", ""))
            chg_edit.setReadOnly(self.read_only)
            self.table.setCellWidget(i, 4, chg_edit)

            # Colour
            color_combo = QComboBox()
            color_combo.setEditable(True)
            color_combo.addItems(COLOUR_OPTIONS)
            curr_col = ex.get("colour", "Pearl White")
            idx = color_combo.findText(curr_col)
            if idx >= 0:
                color_combo.setCurrentIndex(idx)
            else:
                color_combo.setEditText(curr_col)
            color_combo.setEnabled(not self.read_only)
            self.table.setCellWidget(i, 5, color_combo)

            self.table.setRowHeight(i, 36)
            self._row_widgets.append({
                "chassis": chassis_edit,
                "motor": motor_edit,
                "battery": bat_edit,
                "charger": chg_edit,
                "colour": color_combo
            })

        root.addWidget(self.table, 1)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        btn_cancel = QPushButton("Close" if self.read_only else "Cancel")
        btn_cancel.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 14px; font-weight: 600;")
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        if not self.read_only:
            btn_save = QPushButton("✓ Confirm Serials")
            btn_save.setStyleSheet("background: #059669; color: white; border: none; border-radius: 6px; padding: 6px 18px; font-weight: 700;")
            btn_save.clicked.connect(self._validate_and_save)
            btn_layout.addWidget(btn_save)

        root.addLayout(btn_layout)

    def _validate_and_save(self):
        serials = []
        seen_chassis = set()
        seen_motor = set()
        seen_battery = set()

        for i, rw in enumerate(self._row_widgets):
            chassis = rw["chassis"].text().strip().upper()
            motor = rw["motor"].text().strip().upper()
            battery = rw["battery"].text().strip().upper()
            charger = rw["charger"].text().strip().upper()
            colour = rw["colour"].currentText().strip()

            if not chassis:
                QMessageBox.warning(self, "Missing Chassis Number", f"Please enter Chassis Number for Unit #{i + 1}.")
                rw["chassis"].setFocus()
                return
            if not motor:
                QMessageBox.warning(self, "Missing Motor Number", f"Please enter Motor Number for Unit #{i + 1}.")
                rw["motor"].setFocus()
                return
            if not battery:
                QMessageBox.warning(self, "Missing Battery Number", f"Please enter Battery Number for Unit #{i + 1}.")
                rw["battery"].setFocus()
                return

            if chassis in seen_chassis:
                QMessageBox.warning(self, "Duplicate Chassis", f"Chassis '{chassis}' is repeated in this bill.")
                rw["chassis"].setFocus()
                return
            seen_chassis.add(chassis)

            if motor in seen_motor:
                QMessageBox.warning(self, "Duplicate Motor", f"Motor '{motor}' is repeated in this bill.")
                rw["motor"].setFocus()
                return
            seen_motor.add(motor)

            if battery in seen_battery:
                QMessageBox.warning(self, "Duplicate Battery", f"Battery '{battery}' is repeated in this bill.")
                rw["battery"].setFocus()
                return
            seen_battery.add(battery)

            serials.append({
                "chassis_no": chassis,
                "motor_no": motor,
                "battery_no": battery,
                "charger_no": charger,
                "colour": colour
            })

        self.serials_result = serials
        self.accept()


class PurchaseBillDialog(QDialog):
    """
    Comprehensive Purchase Bill Creation & Draft Editing Dialog.
    Features live supplier statutory detection, landed cost distribution,
    serial number integration, and single-click atomic posting.
    """

    def __init__(self, parent=None, bill_id: int = None):
        super().__init__(parent)
        self.bill_id = bill_id
        self._is_edit = bill_id is not None
        self.setWindowTitle("Edit Purchase Bill (Draft)" if self._is_edit else "Create New Purchase Bill")
        self.resize(1080, 720)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")

        self._suppliers = []
        self._products = []
        self._items = []
        self._serials_by_item = {} # item_idx -> list of serial dicts
        self._attachment_file = None

        self._load_master_data()
        self._build_ui()
        if self._is_edit:
            self._load_bill_data()
        else:
            self._add_default_item()

    def _load_master_data(self):
        self._suppliers = [dict(r) for r in db.fetchall("SELECT * FROM suppliers WHERE is_archived = 0 ORDER BY name ASC")]
        self._products = [dict(r) for r in db.fetchall("""
            SELECT p.*, c.name as category_name, c.type as category_type
            FROM products p
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE p.is_archived = 0
            ORDER BY p.name ASC
        """)]

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header Title
        title_box = QHBoxLayout()
        header = QLabel("Purchase Bill Intake (Draft)" if self._is_edit else "New Supplier Purchase Bill")
        header.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record vendor invoice, line items, scooter serials & proportional landed cost breakdown")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        header_v = QVBoxLayout()
        header_v.addWidget(header)
        header_v.addWidget(sub)
        title_box.addLayout(header_v)
        title_box.addStretch()

        self.fy_badge = QLabel(f"FY {db.get_current_fy()}")
        self.fy_badge.setStyleSheet("background: #F1F5F9; color: #475569; font-weight: 800; font-size: 12px; padding: 4px 10px; border-radius: 6px;")
        title_box.addWidget(self.fy_badge)
        root.addLayout(title_box)

        # Top Form Card: Supplier & Dates
        top_card = QFrame()
        top_card.setStyleSheet("QFrame { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px; }")
        top_layout = QVBoxLayout(top_card)
        top_layout.setSpacing(10)

        # Row 1: Supplier, Invoice No, Tax Type
        row1 = QHBoxLayout()
        row1.setSpacing(12)

        v_sup = QVBoxLayout()
        v_sup.addWidget(_field_label("Supplier *"))
        self.sup_combo = QComboBox()
        for s in self._suppliers:
            code = s.get("code") or f"SUP-{s['id']:04d}"
            self.sup_combo.addItem(f"{code} — {s['name']}", s["id"])
        self.sup_combo.currentIndexChanged.connect(self._on_supplier_changed)
        v_sup.addWidget(self.sup_combo)
        row1.addLayout(v_sup, 3)

        v_inv = QVBoxLayout()
        v_inv.addWidget(_field_label("Supplier Invoice # *"))
        self.inv_edit = QLineEdit()
        self.inv_edit.setPlaceholderText("e.g. INV-2026-9812")
        v_inv.addWidget(self.inv_edit)
        row1.addLayout(v_inv, 2)

        v_tax = QVBoxLayout()
        v_tax.addWidget(_field_label("Tax Type (GST Routing)"))
        self.tax_combo = QComboBox()
        self.tax_combo.addItem("Intra-State (CGST + SGST) [WB]", "INTRA_STATE")
        self.tax_combo.addItem("Inter-State (IGST) [Other State]", "INTER_STATE")
        self.tax_combo.currentIndexChanged.connect(self._recalculate_totals)
        v_tax.addWidget(self.tax_combo)
        row1.addLayout(v_tax, 2)

        top_layout.addLayout(row1)

        # Row 2: Invoice Date, Received Date, Due Date, Attachment
        row2 = QHBoxLayout()
        row2.setSpacing(12)

        v_idate = QVBoxLayout()
        v_idate.addWidget(_field_label("Invoice Date"))
        self.inv_date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="yyyy-MM-dd")
        self.inv_date_edit.dateChanged.connect(self._on_invoice_date_changed)
        v_idate.addWidget(self.inv_date_edit)
        row2.addLayout(v_idate, 1)

        v_rdate = QVBoxLayout()
        v_rdate.addWidget(_field_label("Received Date"))
        self.rec_date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="yyyy-MM-dd")
        v_rdate.addWidget(self.rec_date_edit)
        row2.addLayout(v_rdate, 1)

        v_ddate = QVBoxLayout()
        v_ddate.addWidget(_field_label("Due Date"))
        self.due_date_edit = DropdownCalendarEdit(QDate.currentDate().addDays(30), width=0, height=32, display_format="yyyy-MM-dd")
        v_ddate.addWidget(self.due_date_edit)
        row2.addLayout(v_ddate, 1)

        v_att = QVBoxLayout()
        v_att.addWidget(_field_label("Invoice Attachment (PDF / Image)"))
        att_row = QHBoxLayout()
        self.att_lbl = QLabel("No file attached")
        self.att_lbl.setStyleSheet("color: #64748B; font-size: 11px;")
        att_row.addWidget(self.att_lbl, 1)
        btn_attach = QPushButton("Browse...")
        btn_attach.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 10px; font-size: 11px;")
        btn_attach.clicked.connect(self._on_browse_attachment)
        att_row.addWidget(btn_attach)
        v_att.addLayout(att_row)
        row2.addLayout(v_att, 2)

        top_layout.addLayout(row2)
        root.addWidget(top_card)

        # Middle Section: Line Items Grid
        items_card = QFrame()
        items_card.setStyleSheet("QFrame { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; }")
        items_layout = QVBoxLayout(items_card)
        items_layout.setContentsMargins(12, 12, 12, 12)
        items_layout.setSpacing(8)

        items_hdr = QHBoxLayout()
        items_title = QLabel("Bill Line Items & Landed Cost Breakdown")
        items_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        items_hdr.addWidget(items_title)
        items_hdr.addStretch()

        btn_add_scooter = QPushButton("+ Add EV Scooter")
        btn_add_scooter.setStyleSheet("background: #ECFDF5; color: #059669; border: 1px solid #A7F3D0; border-radius: 5px; padding: 5px 12px; font-weight: 700; font-size: 11px;")
        btn_add_scooter.clicked.connect(lambda: self._add_item(is_scooter=True))
        items_hdr.addWidget(btn_add_scooter)

        btn_add_part = QPushButton("+ Add Spare Part / Other")
        btn_add_part.setStyleSheet("background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; border-radius: 5px; padding: 5px 12px; font-weight: 700; font-size: 11px;")
        btn_add_part.clicked.connect(lambda: self._add_item(is_scooter=False))
        items_hdr.addWidget(btn_add_part)

        items_layout.addLayout(items_hdr)

        self.table_items = QTableWidget()
        self.table_items.setColumnCount(11)
        self.table_items.setHorizontalHeaderLabels([
            "Type", "Product Model / Item *", "HSN", "Qty *",
            "Unit Rate (₹) *", "Discount (₹)", "Taxable (₹)",
            "GST Rate", "GST (₹)", "Serials / Action", "Landed Cost (₹)"
        ])
        self.table_items.verticalHeader().setVisible(False)
        self.table_items.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 6px;
                gridline-color: #F1F5F9; font-size: 11px;
            }
            QHeaderView::section {
                background: #F8FAFC; color: #475569; font-weight: 700; font-size: 11px;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 6px;
            }
        """)
        self.table_items.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        h = self.table_items.horizontalHeader()
        h.setStretchLastSection(False)
        for c in range(11):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table_items.setColumnWidth(1, max(195, h.sectionSizeHint(1) + 12))
        h.setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)
        self.table_items.setColumnWidth(9, 145)

        items_layout.addWidget(self.table_items, 1)
        root.addWidget(items_card, 1)

        # Bottom Calculations & Charges Card
        btm_card = QFrame()
        btm_card.setStyleSheet("QFrame { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px; }")
        btm_layout = QHBoxLayout(btm_card)
        btm_layout.setSpacing(16)

        # Left Column: Charges Inputs & Notes
        left_v = QVBoxLayout()
        left_v.setSpacing(8)

        charges_form = QFormLayout()
        charges_form.setSpacing(6)

        self.freight_spin = QDoubleSpinBox()
        self.freight_spin.setRange(0, 99_999_999_999.99)
        self.freight_spin.setMaximumWidth(220)
        self.freight_spin.setPrefix("₹ ")
        self.freight_spin.valueChanged.connect(self._recalculate_totals)
        charges_form.addRow(_field_label("Freight / Transport (₹)"), self.freight_spin)

        # Freight GST
        fr_gst_row = QHBoxLayout()
        self.freight_gst_combo = QComboBox()
        self.freight_gst_combo.addItem("0% (Exempt / Nil)", 0.0)
        self.freight_gst_combo.addItem("5% Transport GST", 5.0)
        self.freight_gst_combo.addItem("12% Transport GST", 12.0)
        self.freight_gst_combo.addItem("18% Standard GST", 18.0)
        self.freight_gst_combo.addItem("Custom...", -1.0)
        pol_fr = db.get_procurement_settings()
        def_fr_rate = float(pol_fr.get("default_freight_gst_rate", 0.0))
        def_fr_idx = self.freight_gst_combo.findData(def_fr_rate)
        if def_fr_idx >= 0:
            self.freight_gst_combo.setCurrentIndex(def_fr_idx)
        else:
            ins_i = self.freight_gst_combo.count() - 1
            self.freight_gst_combo.insertItem(ins_i, f"{def_fr_rate:g}% Custom", def_fr_rate)
            self.freight_gst_combo.setCurrentIndex(ins_i)
        self.freight_gst_combo.currentIndexChanged.connect(self._on_freight_gst_changed)
        fr_gst_row.addWidget(self.freight_gst_combo, 2)

        self.freight_rcm_combo = QComboBox()
        self.freight_rcm_combo.addItem("Forward Charge", 0)
        self.freight_rcm_combo.addItem("RCM (Reverse Charge)", 1)
        self.freight_rcm_combo.currentIndexChanged.connect(self._recalculate_totals)
        fr_gst_row.addWidget(self.freight_rcm_combo, 2)
        charges_form.addRow(_field_label("Freight GST"), fr_gst_row)

        self.other_charges_spin = QDoubleSpinBox()
        self.other_charges_spin.setRange(0, 99_999_999_999.99)
        self.other_charges_spin.setMaximumWidth(220)
        self.other_charges_spin.setPrefix("₹ ")
        self.other_charges_spin.valueChanged.connect(self._recalculate_totals)
        charges_form.addRow(_field_label("Other Charges (₹)"), self.other_charges_spin)

        self.bill_discount_spin = QDoubleSpinBox()
        self.bill_discount_spin.setRange(0, 99_999_999_999.99)
        self.bill_discount_spin.setMaximumWidth(220)
        self.bill_discount_spin.setPrefix("₹ ")
        self.bill_discount_spin.valueChanged.connect(self._recalculate_totals)
        charges_form.addRow(_field_label("Bill Discount (₹)"), self.bill_discount_spin)

        left_v.addLayout(charges_form)

        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(50)
        self.notes_edit.setPlaceholderText("Internal notes or vendor remarks...")
        left_v.addWidget(self.notes_edit)

        btm_layout.addLayout(left_v, 3)

        # Right Column: Financial Summary Breakdown
        right_v = QVBoxLayout()
        right_v.setSpacing(6)

        self.lbl_subtotal = QLabel("₹ 0.00")
        self.lbl_subtotal.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        self.lbl_gst = QLabel("₹ 0.00")
        self.lbl_gst.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        self.lbl_roundoff = QLabel("₹ 0.00")
        self.lbl_roundoff.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        self.lbl_grand_total = QLabel("₹ 0.00")
        self.lbl_grand_total.setStyleSheet("font-size: 22px; font-weight: 900; color: #059669;")

        sum_form = QFormLayout()
        sum_form.setSpacing(5)
        sum_form.addRow(_field_label("Taxable Subtotal:"), self.lbl_subtotal)
        sum_form.addRow(_field_label("Total Input GST:"), self.lbl_gst)
        sum_form.addRow(_field_label("Round Off (5050):"), self.lbl_roundoff)
        sum_form.addRow(_field_label("Grand Total (2010):"), self.lbl_grand_total)

        right_v.addLayout(sum_form)
        right_v.addStretch()
        btm_layout.addLayout(right_v, 2)

        root.addWidget(btm_card)

        # Footer Actions
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(10)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px 18px; font-weight: 600;")
        btn_cancel.clicked.connect(self.reject)
        btn_bar.addWidget(btn_cancel)

        btn_bar.addStretch()

        self.btn_save_draft = QPushButton("💾 Save as Draft")
        self.btn_save_draft.setStyleSheet("background: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px 18px; font-weight: 700;")
        self.btn_save_draft.clicked.connect(self._save_draft)
        btn_bar.addWidget(self.btn_save_draft)

        self.btn_post = QPushButton("✓ Post Purchase Bill")
        self.btn_post.setStyleSheet("background: #059669; color: white; border: none; border-radius: 6px; padding: 8px 24px; font-weight: 800; font-size: 13px;")
        self.btn_post.clicked.connect(self._post_bill)
        btn_bar.addWidget(self.btn_post)

        root.addLayout(btn_bar)

        # Auto-trigger supplier setup
        self._on_supplier_changed()

    def _on_supplier_changed(self):
        sup_id = self.sup_combo.currentData()
        if not sup_id:
            return
        sup = next((s for s in self._suppliers if s["id"] == sup_id), None)
        if not sup:
            return

        # Auto-detect Tax Type: if supplier state starts with 19 -> Intra-State, else Inter-State
        gstin = (sup.get("gstin") or "").strip().upper()
        state = (sup.get("state") or "").strip()
        is_wb = gstin.startswith("19") or state == "19" or "bengal" in state.lower()

        idx = self.tax_combo.findData("INTRA_STATE" if is_wb else "INTER_STATE")
        if idx >= 0:
            self.tax_combo.setCurrentIndex(idx)

        # Auto-calculate Due Date based on supplier credit period
        credit_days = sup.get("credit_period_days") or 30
        inv_qdate = self.inv_date_edit.date()
        self.due_date_edit.setDate(inv_qdate.addDays(credit_days))

    def _on_invoice_date_changed(self, qdate):
        sup_id = self.sup_combo.currentData()
        credit_days = 30
        if sup_id:
            sup = next((s for s in self._suppliers if s["id"] == sup_id), None)
            if sup:
                credit_days = sup.get("credit_period_days") or 30
        self.due_date_edit.setDate(qdate.addDays(credit_days))

    def _on_browse_attachment(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Invoice Attachment", "", "Files (*.pdf *.png *.jpg *.jpeg)"
        )
        if path:
            self._attachment_file = path
            self.att_lbl.setText(Path(path).name)

    def _add_default_item(self):
        self._add_item(is_scooter=True)

    def _add_item(self, is_scooter: bool = True):
        item_idx = len(self._items)
        # Find appropriate default product
        matching = [p for p in self._products if (p.get("category_type") == "scooter" if is_scooter else p.get("category_type") != "scooter")]
        default_prod = matching[0] if matching else (self._products[0] if self._products else None)

        dp = default_prod or {}
        item = {
            "item_idx": item_idx,
            "is_scooter": is_scooter,
            "product_id": dp.get("id") or 1,
            "hsn_code": dp.get("hsn_code") or ("8711" if is_scooter else "8714"),
            "quantity": 1,
            "unit_rate": float(dp.get("cost_price") or (65000.0 if is_scooter else 500.0)),
            "discount": 0.0,
            "gst_rate": float(dp.get("gst_rate") or (5.0 if is_scooter else 18.0)),
        }
        self._items.append(item)
        self._refresh_items_table()

    def _refresh_items_table(self):
        self.table_items.setRowCount(len(self._items))

        for row, it in enumerate(self._items):
            # 0. Type
            it_type = QTableWidgetItem("🛵 Scooter" if it["is_scooter"] else "⚙️ Part/Item")
            it_type.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            self.table_items.setItem(row, 0, it_type)

            # 1. Product Model
            prod_combo = QComboBox()
            filtered_prods = [p for p in self._products if (p.get("category_type") == "scooter" if it["is_scooter"] else p.get("category_type") != "scooter")]
            if not filtered_prods:
                filtered_prods = self._products
            for p in filtered_prods:
                prod_combo.addItem(p["name"], p["id"])
            p_idx = prod_combo.findData(it["product_id"])
            if p_idx >= 0:
                prod_combo.setCurrentIndex(p_idx)
            prod_combo.currentIndexChanged.connect(lambda _, r=row, c=prod_combo: self._on_product_changed(r, c))
            self.table_items.setCellWidget(row, 1, prod_combo)

            # 2. HSN
            hsn_edit = QLineEdit(it["hsn_code"])
            hsn_edit.textChanged.connect(lambda txt, r=row: self._on_hsn_changed(r, txt))
            self.table_items.setCellWidget(row, 2, hsn_edit)

            # 3. Qty
            qty_spin = QSpinBox()
            qty_spin.setRange(1, 10_000_000)
            qty_spin.setMaximumWidth(105)
            qty_spin.setValue(it["quantity"])
            qty_spin.valueChanged.connect(lambda val, r=row: self._on_qty_changed(r, val))
            self.table_items.setCellWidget(row, 3, qty_spin)

            # 4. Unit Rate
            rate_spin = QDoubleSpinBox()
            rate_spin.setRange(0, 99_999_999_999.99)
            rate_spin.setMaximumWidth(150)
            rate_spin.setValue(it["unit_rate"])
            rate_spin.setPrefix("₹ ")
            rate_spin.valueChanged.connect(lambda val, r=row: self._on_rate_changed(r, val))
            self.table_items.setCellWidget(row, 4, rate_spin)

            # 5. Discount
            disc_spin = QDoubleSpinBox()
            disc_spin.setRange(0, 99_999_999_999.99)
            disc_spin.setMaximumWidth(140)
            disc_spin.setValue(it["discount"])
            disc_spin.setPrefix("₹ ")
            disc_spin.valueChanged.connect(lambda val, r=row: self._on_disc_changed(r, val))
            self.table_items.setCellWidget(row, 5, disc_spin)

            # 6. Taxable (Calculated)
            taxable = max(0.0, (it["quantity"] * it["unit_rate"]) - it["discount"])
            it_taxable = QTableWidgetItem(_fmt(taxable))
            it_taxable.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(row, 6, it_taxable)

            # 7. GST Rate
            gst_combo = QComboBox()
            for r_val in [0.0, 5.0, 12.0, 18.0, 28.0]:
                gst_combo.addItem(f"{r_val:.0f}%", r_val)
            gst_combo.addItem("Custom...", -1.0)
            cur_rate = float(it.get("gst_rate") or 0.0)
            g_idx = gst_combo.findData(cur_rate)
            if g_idx >= 0:
                gst_combo.setCurrentIndex(g_idx)
            else:
                ins_idx = gst_combo.count() - 1
                gst_combo.insertItem(ins_idx, f"{cur_rate:g}%", cur_rate)
                gst_combo.setCurrentIndex(ins_idx)
            gst_combo.currentIndexChanged.connect(lambda _, r=row, c=gst_combo: self._on_gst_rate_changed(r, c))
            self.table_items.setCellWidget(row, 7, gst_combo)

            # 8. GST Amount
            gst_amt = taxable * (it["gst_rate"] / 100.0)
            it_gst = QTableWidgetItem(_fmt(gst_amt))
            it_gst.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(row, 8, it_gst)

            # 9. Serials / Action
            act_w = QWidget()
            act_l = QHBoxLayout(act_w)
            act_l.setContentsMargins(2, 2, 2, 2)
            act_l.setSpacing(4)

            if it["is_scooter"]:
                serials_recorded = len(self._serials_by_item.get(it["item_idx"], []))
                is_full = serials_recorded == it["quantity"]
                btn_serials = QPushButton(f"Serials ({serials_recorded}/{it['quantity']})")
                btn_serials.setObjectName("pbRowActBtn")
                if is_full:
                    btn_serials.setStyleSheet(
                        "QPushButton#pbRowActBtn { background: #D1FAE5; color: #065F46; border: 1px solid #A7F3D0; "
                        "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 10.5px; min-height: 20px; }"
                    )
                else:
                    btn_serials.setStyleSheet(
                        "QPushButton#pbRowActBtn { background: #FEF3C7; color: #92400E; border: 1px solid #FCD34D; "
                        "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 10.5px; min-height: 20px; }"
                    )
                btn_serials.setMinimumWidth(btn_serials.sizeHint().width())
                btn_serials.clicked.connect(lambda _, r=row: self._open_serials_dialog(r))
                act_l.addWidget(btn_serials)

            btn_del = QPushButton("✕")
            btn_del.setObjectName("pbRowActBtn")
            btn_del.setStyleSheet(
                "QPushButton#pbRowActBtn { background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; "
                "border-radius: 4px; padding: 3px 8px; font-weight: 700; font-size: 10.5px; min-height: 20px; }"
            )
            btn_del.setMinimumWidth(max(28, btn_del.sizeHint().width()))
            btn_del.clicked.connect(lambda _, r=row: self._delete_item(r))
            act_l.addWidget(btn_del)
            self.table_items.setColumnWidth(9, max(self.table_items.columnWidth(9), act_w.sizeHint().width() + 28))
            self.table_items.setCellWidget(row, 9, act_w)

            # 10. Landed Cost (populated during recalculation)
            it_landed = QTableWidgetItem(_fmt(taxable))
            it_landed.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_landed.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table_items.setItem(row, 10, it_landed)

            self.table_items.setRowHeight(row, 44)

        self._recalculate_totals()

    def _on_product_changed(self, row: int, combo: QComboBox):
        pid = combo.currentData()
        prod = next((p for p in self._products if p["id"] == pid), None)
        if prod:
            self._items[row]["product_id"] = pid
            self._items[row]["hsn_code"] = prod.get("hsn_code") or ("8711" if self._items[row]["is_scooter"] else "8714")
            self._items[row]["unit_rate"] = float(prod.get("cost_price") or self._items[row]["unit_rate"])
            self._items[row]["gst_rate"] = float(prod.get("gst_rate") or self._items[row]["gst_rate"])
            self._refresh_items_table()

    def _on_hsn_changed(self, row: int, val: str):
        self._items[row]["hsn_code"] = val.strip()

    def _on_qty_changed(self, row: int, val: int):
        self._items[row]["quantity"] = val
        self._recalculate_totals()

    def _on_rate_changed(self, row: int, val: float):
        self._items[row]["unit_rate"] = val
        self._recalculate_totals()

    def _on_disc_changed(self, row: int, val: float):
        self._items[row]["discount"] = val
        self._recalculate_totals()

    def _on_freight_gst_changed(self):
        val = self.freight_gst_combo.currentData()
        if val == -1.0:
            new_rate, ok = QInputDialog.getDouble(self, "Custom Freight GST Rate", "Enter Freight GST percentage (%):", 0.0, 0.0, 1000.0, 2)
            if ok:
                new_rate = round(float(new_rate), 2)
                idx = self.freight_gst_combo.findData(new_rate)
                self.freight_gst_combo.blockSignals(True)
                if idx >= 0:
                    self.freight_gst_combo.setCurrentIndex(idx)
                else:
                    ins = self.freight_gst_combo.count() - 1
                    self.freight_gst_combo.insertItem(ins, f"{new_rate:g}% Custom", new_rate)
                    self.freight_gst_combo.setCurrentIndex(ins)
                self.freight_gst_combo.blockSignals(False)
            else:
                self.freight_gst_combo.blockSignals(True)
                self.freight_gst_combo.setCurrentIndex(0)
                self.freight_gst_combo.blockSignals(False)
        self._recalculate_totals()

    def _on_gst_rate_changed(self, row: int, combo: QComboBox):
        val = combo.currentData()
        if val == -1.0:
            cur_rate = float(self._items[row].get("gst_rate") or 0.0)
            new_rate, ok = QInputDialog.getDouble(self, "Custom GST Rate", "Enter GST percentage (%):", cur_rate, 0.0, 1000.0, 2)
            if ok:
                new_rate = round(float(new_rate), 2)
                idx = combo.findData(new_rate)
                combo.blockSignals(True)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                else:
                    ins = combo.count() - 1
                    combo.insertItem(ins, f"{new_rate:g}%", new_rate)
                    combo.setCurrentIndex(ins)
                combo.blockSignals(False)
                self._items[row]["gst_rate"] = new_rate
            else:
                combo.blockSignals(True)
                old_idx = combo.findData(cur_rate)
                combo.setCurrentIndex(old_idx if old_idx >= 0 else 0)
                combo.blockSignals(False)
        else:
            self._items[row]["gst_rate"] = float(val or 0.0)
        self._recalculate_totals()

    def _delete_item(self, row: int):
        if len(self._items) <= 1:
            QMessageBox.warning(self, "Warning", "Bill must have at least one line item.")
            return
        del self._items[row]
        self._refresh_items_table()

    def _open_serials_dialog(self, row: int):
        it = self._items[row]
        prod = next((p for p in self._products if p["id"] == it["product_id"]), None)
        pname = prod["name"] if prod else "EV Scooter"
        existing = self._serials_by_item.get(it["item_idx"], [])

        dlg = ScooterSerialsDialog(self, product_name=pname, quantity=it["quantity"], existing_serials=existing)
        if dlg.exec():
            self._serials_by_item[it["item_idx"]] = dlg.serials_result
            self._refresh_items_table()

    def _recalculate_totals(self):
        items_payload = []
        for it in self._items:
            taxable = max(0.0, (it["quantity"] * it["unit_rate"]) - it["discount"])
            gst = taxable * (it["gst_rate"] / 100.0)
            items_payload.append({
                "taxable_amount_paise": int(round(taxable * 100)),
                "gst_amount_paise": int(round(gst * 100)),
                "quantity": it["quantity"]
            })

        fr_paise = int(round(self.freight_spin.value() * 100))
        oth_paise = int(round(self.other_charges_spin.value() * 100))
        disc_paise = int(round(self.bill_discount_spin.value() * 100))

        landed_res = db.calculate_bill_landed_costs(items_payload, fr_paise, oth_paise, disc_paise)

        # Update landed cost column
        for row, lr in enumerate(landed_res):
            landed_val = lr["landed_cost_paise"] / 100.0
            unit_landed = lr["unit_landed_cost_paise"] / 100.0
            it_l = QTableWidgetItem(f"{_fmt(landed_val)} ({_fmt(unit_landed)}/u)")
            it_l.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_l.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            self.table_items.setItem(row, 10, it_l)

        # Calculate Grand Totals
        tot_taxable = sum(lr["taxable_amount_paise"] for lr in landed_res) / 100.0
        tot_gst = sum(lr["gst_amount_paise"] for lr in landed_res) / 100.0

        # Freight GST
        fr_rate = self.freight_gst_combo.currentData() or 0.0
        is_rcm = bool(self.freight_rcm_combo.currentData())
        fr_gst = 0.0
        if fr_paise > 0 and fr_rate > 0 and not is_rcm:
            fr_gst = (fr_paise * fr_rate / 100.0) / 100.0
            tot_gst += fr_gst

        # Other Charges GST
        pol_calc = db.get_procurement_settings()
        oth_gst = 0.0
        if pol_calc.get("other_charges_taxable") and oth_paise > 0:
            oth_rate = float(pol_calc.get("other_charges_gst_rate", 0.0))
            if oth_rate > 0:
                oth_gst = (oth_paise * oth_rate / 100.0) / 100.0
                tot_gst += oth_gst

        net_charges = (fr_paise + oth_paise - disc_paise) / 100.0
        exact_gt = tot_taxable + net_charges + tot_gst
        rounded_gt = round(exact_gt)
        round_off = rounded_gt - exact_gt

        self.lbl_subtotal.setText(_fmt(tot_taxable))
        self.lbl_gst.setText(_fmt(tot_gst))
        self.lbl_roundoff.setText(_fmt(round_off))
        self.lbl_grand_total.setText(_fmt(rounded_gt))

    def _prepare_payload(self):
        sup_id = self.sup_combo.currentData()
        inv_no = self.inv_edit.text().strip()
        if not inv_no:
            raise ValueError("Supplier Invoice Number is required.")

        inv_date = self.inv_date_edit.date().toString("yyyy-MM-dd")
        rec_date = self.rec_date_edit.date().toString("yyyy-MM-dd")
        due_date = self.due_date_edit.date().toString("yyyy-MM-dd")
        tax_type = self.tax_combo.currentData()

        # Build items list
        items_list = []
        serials_list = []

        for row, it in enumerate(self._items):
            prod = next((p for p in self._products if p["id"] == it["product_id"]), None)
            taxable = max(0.0, (it["quantity"] * it["unit_rate"]) - it["discount"])
            gst_rate = it["gst_rate"]
            gst_amount = taxable * (gst_rate / 100.0)

            # CGST/SGST vs IGST
            if tax_type == "INTRA_STATE":
                cgst = gst_amount / 2.0
                sgst = gst_amount / 2.0
                igst = 0.0
            else:
                cgst = 0.0
                sgst = 0.0
                igst = gst_amount

            item_payload = {
                "item_idx": it["item_idx"],
                "product_id": it["product_id"],
                "item_type": "scooter" if it["is_scooter"] else "part",
                "hsn_code": it["hsn_code"],
                "quantity": it["quantity"],
                "unit_rate_paise": int(round(it["unit_rate"] * 100)),
                "discount_paise": int(round(it["discount"] * 100)),
                "gst_rate": gst_rate,
                "taxable_amount_paise": int(round(taxable * 100)),
                "gst_amount_paise": int(round(gst_amount * 100)),
                "cgst_paise": int(round(cgst * 100)),
                "sgst_paise": int(round(sgst * 100)),
                "igst_paise": int(round(igst * 100)),
                "line_total_paise": int(round((taxable + gst_amount) * 100))
            }
            items_list.append(item_payload)

            if it["is_scooter"]:
                recorded = self._serials_by_item.get(it["item_idx"], [])
                for s in recorded:
                    serials_list.append({
                        "item_idx": it["item_idx"],
                        "product_id": it["product_id"],
                        "chassis_no": s["chassis_no"],
                        "motor_no": s["motor_no"],
                        "battery_no": s["battery_no"],
                        "charger_no": s["charger_no"],
                        "colour": s["colour"]
                    })

        bill_dict = {
            "id": self.bill_id,
            "supplier_id": sup_id,
            "supplier_invoice_no": inv_no,
            "invoice_date": inv_date,
            "received_date": rec_date,
            "due_date": due_date,
            "tax_type": tax_type,
            "freight_charges_paise": int(round(self.freight_spin.value() * 100)),
            "freight_gst_rate": self.freight_gst_combo.currentData(),
            "is_freight_rcm": self.freight_rcm_combo.currentData(),
            "other_charges_paise": int(round(self.other_charges_spin.value() * 100)),
            "discount_paise": int(round(self.bill_discount_spin.value() * 100)),
            "attachment_path": self._attachment_file,
            "notes": self.notes_edit.toPlainText().strip()
        }

        return bill_dict, items_list, serials_list

    def _save_draft(self):
        try:
            bill_dict, items_list, serials_list = self._prepare_payload()
            bid = db.save_purchase_bill_draft(bill_dict, items_list, serials_list)
            QMessageBox.information(self, "Draft Saved", "Purchase bill draft saved successfully.")
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Failed to save draft", e)

    def _post_bill(self):
        try:
            bill_dict, items_list, serials_list = self._prepare_payload()

            # Verify serials for all scooters
            for it in items_list:
                if it["item_type"] == "scooter":
                    matching = [s for s in serials_list if s["item_idx"] == it["item_idx"]]
                    if len(matching) != it["quantity"]:
                        QMessageBox.warning(
                            self, "Missing Serials",
                            f"Product requires {it['quantity']} serial numbers, but only {len(matching)} are recorded.\n"
                            "Click 'Serials' button on the scooter row to input unique serial numbers."
                        )
                        return

            # Confirmation Dialog
            sup_name = self.sup_combo.currentText()
            gt_text = self.lbl_grand_total.text()
            reply = QMessageBox.question(
                self,
                "Confirm Posting Purchase Bill",
                f"Post this purchase bill from {sup_name} for {gt_text}?\n\n"
                "• Assigns official FY series sequence number (PB/26-27/XXXX)\n"
                "• Registers physical vehicle units into showroom inventory\n"
                "• Creates balanced GL double-entry journal entry to Inventory (1040) & Payable (2010)\n"
                "• Once posted, financial lines are immutable.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

            res = db.post_purchase_bill(
                bill_id=self.bill_id,
                bill_dict=bill_dict,
                items_list=items_list,
                serials_list=serials_list
            )

            QMessageBox.information(
                self, "Bill Posted",
                f"Purchase Bill {res['bill_no']} posted successfully!\n"
                f"Journal Entry #{res['journal_entry_id']} recorded."
            )
            self.accept()

        except Exception as e:
            show_friendly_error(self, "Failed to post purchase bill", e)

    def _load_bill_data(self):
        bill = db.fetchone("SELECT * FROM purchase_bills WHERE id = ?", (self.bill_id,))
        if not bill:
            return

        s_idx = self.sup_combo.findData(bill["supplier_id"])
        if s_idx >= 0:
            self.sup_combo.setCurrentIndex(s_idx)
        self.inv_edit.setText(bill["supplier_invoice_no"] or "")

        t_idx = self.tax_combo.findData(bill["tax_type"])
        if t_idx >= 0:
            self.tax_combo.setCurrentIndex(t_idx)

        if bill["invoice_date"]:
            self.inv_date_edit.setDate(QDate.fromString(bill["invoice_date"][:10], "yyyy-MM-dd"))
        if bill["received_date"]:
            self.rec_date_edit.setDate(QDate.fromString(bill["received_date"][:10], "yyyy-MM-dd"))
        if bill["due_date"]:
            self.due_date_edit.setDate(QDate.fromString(bill["due_date"][:10], "yyyy-MM-dd"))

        self.freight_spin.setValue(float((bill["freight_charges_paise"] or 0) / 100.0))
        fg_idx = self.freight_gst_combo.findData(float(bill["freight_gst_rate"] or 0.0))
        if fg_idx >= 0:
            self.freight_gst_combo.setCurrentIndex(fg_idx)
        rcm_idx = self.freight_rcm_combo.findData(int(bill["is_freight_rcm"] or 0))
        if rcm_idx >= 0:
            self.freight_rcm_combo.setCurrentIndex(rcm_idx)

        self.other_charges_spin.setValue(float((bill["other_charges_paise"] or 0) / 100.0))
        self.bill_discount_spin.setValue(float((bill["discount_paise"] or 0) / 100.0))
        self.notes_edit.setText(bill["notes"] or "")

        if bill["attachment_path"]:
            self._attachment_file = bill["attachment_path"]
            self.att_lbl.setText(Path(bill["attachment_path"]).name)

        # Load Items & Serials
        db_items = db.fetchall("SELECT * FROM purchase_bill_items WHERE purchase_bill_id = ? ORDER BY id ASC", (self.bill_id,))
        db_serials = db.fetchall("SELECT * FROM purchase_bill_serials WHERE purchase_bill_id = ? ORDER BY id ASC", (self.bill_id,))

        self._items = []
        self._serials_by_item = {}

        for row, itm in enumerate(db_items):
            prod = next((p for p in self._products if p["id"] == itm["product_id"]), None)
            is_scooter = (prod and prod.get("category_type") == "scooter")
            item_entry = {
                "item_idx": row,
                "is_scooter": is_scooter,
                "product_id": itm["product_id"],
                "hsn_code": itm["hsn_code"],
                "quantity": itm["quantity"],
                "unit_rate": float((itm["unit_rate_paise"] or 0) / 100.0),
                "discount": float((itm["discount_paise"] or 0) / 100.0),
                "gst_rate": float(itm["gst_rate"] or 0.0)
            }
            self._items.append(item_entry)

            # Match serials
            matching_serials = [
                {
                    "chassis_no": s["chassis_no"],
                    "motor_no": s["motor_no"],
                    "battery_no": s["battery_no"],
                    "charger_no": s["charger_no"],
                    "colour": s["colour"]
                }
                for s in db_serials if s["bill_item_id"] == itm["id"]
            ]
            self._serials_by_item[row] = matching_serials

        self._refresh_items_table()


class PurchaseBillDetailsDialog(QDialog):
    """Read-only details viewer for posted or cancelled purchase bills."""

    def __init__(self, parent=None, bill_id: int = None):
        super().__init__(parent)
        self.bill_id = bill_id
        self.setWindowTitle(f"Purchase Bill Details")
        self.resize(960, 680)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        bill = db.fetchone("""
            SELECT pb.*, s.name as supplier_name, s.code as supplier_code, s.gstin as supplier_gstin
            FROM purchase_bills pb
            JOIN suppliers s ON s.id = pb.supplier_id
            WHERE pb.id = ?
        """, (self.bill_id,))
        if not bill:
            return

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        v_h = QVBoxLayout()
        title = QLabel(f"Bill: {bill['bill_no'] or 'DRAFT'}")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A;")
        sub = QLabel(f"Supplier: {bill['supplier_code']} — {bill['supplier_name']} (GSTIN: {bill['supplier_gstin'] or 'None'})")
        sub.setStyleSheet("font-size: 12px; color: #64748B;")
        v_h.addWidget(title)
        v_h.addWidget(sub)
        hdr.addLayout(v_h)
        hdr.addStretch()

        st_lbl = QLabel(bill["status"])
        st_lbl.setStyleSheet(f"font-size: 12px; font-weight: 800; padding: 4px 12px; border-radius: 6px; background: {'#D1FAE5' if bill['status']=='POSTED' else '#FEE2E2'}; color: {'#065F46' if bill['status']=='POSTED' else '#991B1B'};")
        hdr.addWidget(st_lbl)
        root.addLayout(hdr)

        # Info Grid
        info_frame = QFrame()
        info_frame.setStyleSheet("background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 8px;")
        info_l = QHBoxLayout(info_frame)
        info_l.addWidget(QLabel(f"<b>Invoice #:</b> {bill['supplier_invoice_no']}"))
        info_l.addWidget(QLabel(f"<b>Invoice Date:</b> {bill['invoice_date']}"))
        info_l.addWidget(QLabel(f"<b>Due Date:</b> {bill['due_date']}"))
        info_l.addWidget(QLabel(f"<b>Tax Routing:</b> {bill['tax_type']}"))
        if bill["journal_entry_id"]:
            info_l.addWidget(QLabel(f"<b>GL Entry:</b> JE #{bill['journal_entry_id']}"))
        root.addWidget(info_frame)

        # Line Items Table
        items = db.fetchall("""
            SELECT pbi.*, p.name as product_name
            FROM purchase_bill_items pbi
            JOIN products p ON p.id = pbi.product_id
            WHERE pbi.purchase_bill_id = ?
        """, (self.bill_id,))

        tbl = QTableWidget()
        tbl.setColumnCount(7)
        tbl.setHorizontalHeaderLabels(["Product", "HSN", "Qty", "Unit Rate", "Taxable", "GST Amount", "Landed Cost"])
        tbl.setRowCount(len(items))
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

        for r, itm in enumerate(items):
            tbl.setItem(r, 0, QTableWidgetItem(itm["product_name"]))
            tbl.setItem(r, 1, QTableWidgetItem(itm["hsn_code"]))
            tbl.setItem(r, 2, QTableWidgetItem(str(itm["quantity"])))
            tbl.setItem(r, 3, QTableWidgetItem(_fmt((itm["unit_rate_paise"] or 0) / 100.0)))
            tbl.setItem(r, 4, QTableWidgetItem(_fmt((itm["taxable_amount_paise"] or 0) / 100.0)))
            tbl.setItem(r, 5, QTableWidgetItem(_fmt((itm["gst_amount_paise"] or 0) / 100.0)))
            tbl.setItem(r, 6, QTableWidgetItem(_fmt((itm["landed_cost_paise"] or 0) / 100.0)))
        root.addWidget(tbl, 1)

        # Serials Grid (if any)
        serials = db.fetchall("""
            SELECT pbs.*, vu.status as unit_status
            FROM purchase_bill_serials pbs
            LEFT JOIN vehicle_units vu ON vu.id = pbs.vehicle_unit_id
            WHERE pbs.purchase_bill_id = ?
        """, (self.bill_id,))

        if serials:
            s_title = QLabel(f"Registered Vehicle Units ({len(serials)} Serials)")
            s_title.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A;")
            root.addWidget(s_title)

            s_tbl = QTableWidget()
            s_tbl.setColumnCount(6)
            s_tbl.setHorizontalHeaderLabels(["Chassis Number", "Motor Number", "Battery Number", "Charger", "Colour", "Unit Status"])
            s_tbl.setRowCount(len(serials))
            s_tbl.verticalHeader().setVisible(False)
            s_tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)

            for r, s in enumerate(serials):
                s_tbl.setItem(r, 0, QTableWidgetItem(s["chassis_no"]))
                s_tbl.setItem(r, 1, QTableWidgetItem(s["motor_no"]))
                s_tbl.setItem(r, 2, QTableWidgetItem(s["battery_no"]))
                s_tbl.setItem(r, 3, QTableWidgetItem(s["charger_no"] or "—"))
                s_tbl.setItem(r, 4, QTableWidgetItem(s["colour"] or "—"))
                s_tbl.setItem(r, 5, QTableWidgetItem(s["unit_status"] or "voided"))
            root.addWidget(s_tbl, 1)

        # Financial Summary Row
        fin_frame = QFrame()
        fin_frame.setStyleSheet("background: #F1F5F9; border-radius: 6px; padding: 10px;")
        fin_l = QHBoxLayout(fin_frame)
        fin_l.addWidget(QLabel(f"<b>Taxable:</b> {_fmt((bill['taxable_amount_paise'] or 0) / 100.0)}"))
        fin_l.addWidget(QLabel(f"<b>Freight:</b> {_fmt((bill['freight_charges_paise'] or 0) / 100.0)}"))
        fin_l.addWidget(QLabel(f"<b>Total GST:</b> {_fmt(((bill['cgst_amount_paise'] or 0) + (bill['sgst_amount_paise'] or 0) + (bill['igst_amount_paise'] or 0)) / 100.0)}"))
        fin_l.addWidget(QLabel(f"<b>Round Off:</b> {_fmt((bill['round_off_paise'] or 0) / 100.0)}"))
        gt_lbl = QLabel(f"<b>Grand Total:</b> {_fmt((bill['grand_total_paise'] or 0) / 100.0)}")
        gt_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #059669;")
        fin_l.addWidget(gt_lbl)
        root.addWidget(fin_frame)

        # Close button
        btn_close = QPushButton("Close")
        btn_close.setStyleSheet("background: #0F172A; color: white; border-radius: 6px; padding: 7px 20px; font-weight: 700;")
        btn_close.clicked.connect(self.accept)
        root.addWidget(btn_close, 0, Qt.AlignmentFlag.AlignRight)


class PurchaseBillsPage(QWidget):
    """
    Dedicated Procurement Purchase Bills Workspace for Falcon EV Showroom.
    Features live procurement KPIs, searchable bills list, multi-state tax badges,
    draft management, posting workflow, and statutory cancellation safeguards.
    """

    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._data = []
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        # Top Header
        header_row = QHBoxLayout()
        header_text = QVBoxLayout()
        header_text.setSpacing(3)

        title = QLabel("Purchase Bills")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        subtitle = QLabel("Supplier purchases register, physical serial intake, landed cost distribution & GST input tax credit")
        subtitle.setStyleSheet("font-size: 12px; color: #64748B;")
        header_text.addWidget(title)
        header_text.addWidget(subtitle)
        header_row.addLayout(header_text)
        header_row.addStretch()

        self.btn_new_bill = QPushButton(" + New Purchase Bill")
        self.btn_new_bill.setStyleSheet("""
            QPushButton {
                background: #059669; color: white; border: none;
                border-radius: 6px; padding: 9px 18px; font-size: 13px; font-weight: 700;
            }
            QPushButton:hover { background: #047857; }
        """)
        self.btn_new_bill.clicked.connect(self._on_new_bill)
        header_row.addWidget(self.btn_new_bill)
        root.addLayout(header_row)

        # KPI Cards Row
        self.kpi_row = QHBoxLayout()
        self.kpi_row.setSpacing(14)
        self.card_total_bills = self._create_kpi_card("TOTAL BILLS", "0", "All purchase bills")
        self.card_fy_purchases = self._create_kpi_card(f"FY {db.get_current_fy()} PURCHASES", "₹ 0.00", "Posted bill volume", "#059669")
        self.card_outstanding = self._create_kpi_card("OUTSTANDING DUE", "₹ 0.00", "Unpaid supplier bills", "#DC2626")
        self.card_overdue = self._create_kpi_card("OVERDUE BILLS", "0", "Past payment terms", "#D97706")
        self.kpi_row.addWidget(self.card_total_bills)
        self.kpi_row.addWidget(self.card_fy_purchases)
        self.kpi_row.addWidget(self.card_outstanding)
        self.kpi_row.addWidget(self.card_overdue)
        root.addLayout(self.kpi_row)

        # Filter Bar
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍  Search by Bill #, Supplier Invoice #, Supplier Name, or Serials...")
        self.search_edit.setStyleSheet("""
            QLineEdit {
                background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 7px 12px; font-size: 12px; color: #1E293B;
            }
            QLineEdit:focus { border-color: #059669; }
        """)
        self.search_edit.textChanged.connect(self._apply_filters)
        filter_bar.addWidget(self.search_edit, 3)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", "ALL")
        self.status_filter.addItem("Draft Only", "DRAFT")
        self.status_filter.addItem("Posted (All)", "POSTED")
        self.status_filter.addItem("Unpaid", "UNPAID")
        self.status_filter.addItem("Part Paid", "PART_PAID")
        self.status_filter.addItem("Fully Paid", "PAID")
        self.status_filter.addItem("Overdue", "OVERDUE")
        self.status_filter.addItem("Cancelled", "CANCELLED")
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        self.status_filter.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        filter_bar.addWidget(self.status_filter, 1)

        self.supplier_filter = QComboBox()
        self.supplier_filter.addItem("All Suppliers", "ALL")
        suppliers = db.fetchall("SELECT id, name, code FROM suppliers WHERE is_archived = 0 ORDER BY name ASC")
        for s in suppliers:
            self.supplier_filter.addItem(f"{s['code']} - {s['name']}", s["id"])
        self.supplier_filter.currentIndexChanged.connect(self._apply_filters)
        self.supplier_filter.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        filter_bar.addWidget(self.supplier_filter, 2)

        btn_refresh = QPushButton("⟳ Refresh")
        btn_refresh.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 14px; font-weight: 600;")
        btn_refresh.clicked.connect(self.refresh)
        filter_bar.addWidget(btn_refresh)

        root.addLayout(filter_bar)

        # Master Table
        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "Bill No", "Date", "Supplier", "Supplier Inv #",
            "Tax Routing", "Grand Total", "Paid Amount", "Balance Due",
            "Status", "Actions"
        ])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;
                gridline-color: #F1F5F9; font-size: 12px;
            }
            QHeaderView::section {
                background: #F8FAFC; color: #475569; font-weight: 700; font-size: 11px;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 8px;
            }
            QTableWidget::item:selected {
                background: #ECFDF5; color: #065F46;
            }
        """)

        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents) # Bill No
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents) # Date
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)          # Supplier
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents) # Inv #
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents) # Tax
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents) # Total
        h.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents) # Paid
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents) # Due
        h.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents) # Status
        h.setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)            # Actions
        self.table.setColumnWidth(9, 250)

        self.table.doubleClicked.connect(self._on_table_double_clicked)
        root.addWidget(self.table, 1)

    def _create_kpi_card(self, title: str, value: str, subtext: str, val_color: str = "#0F172A") -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background: #FFFFFF; border: 1px solid #E2E8F0;
                border-radius: 8px; padding: 8px 14px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(3)

        lbl_title = QLabel(title)
        lbl_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.6px;")
        lbl_val = QLabel(value)
        lbl_val.setStyleSheet(f"font-size: 19px; font-weight: 800; color: {val_color};")
        lbl_sub = QLabel(subtext)
        lbl_sub.setStyleSheet("font-size: 10px; color: #94A3B8;")

        layout.addWidget(lbl_title)
        layout.addWidget(lbl_val)
        layout.addWidget(lbl_sub)

        card._val_label = lbl_val
        return card

    def refresh(self):
        try:
            kpis = db.get_purchase_bills_kpis()
            self.card_total_bills._val_label.setText(str(kpis.get("total_bills", 0)))
            self.card_fy_purchases._val_label.setText(_fmt(kpis.get("fy_purchases_rupees", 0)))
            self.card_outstanding._val_label.setText(_fmt(kpis.get("outstanding_due_rupees", 0)))
            self.card_overdue._val_label.setText(str(kpis.get("overdue_bills_count", 0)))
        except Exception as e:
            print("Error refreshing purchase bill KPIs:", e)

        try:
            rows = db.fetchall("""
                SELECT pb.*, s.name as supplier_name, s.code as supplier_code,
                       COALESCE((SELECT SUM(allocated_paise) FROM supplier_bill_allocations WHERE purchase_bill_id = pb.id AND reversed_at IS NULL), 0) as paid_paise
                FROM purchase_bills pb
                JOIN suppliers s ON s.id = pb.supplier_id
                ORDER BY pb.id DESC
            """)
            self._data = [dict(r) for r in rows]
            self._apply_filters()
        except Exception as e:
            print("Error fetching purchase bills:", e)

    def _apply_filters(self):
        q = self.search_edit.text().strip().lower()
        st_flt = self.status_filter.currentData()
        sup_flt = self.supplier_filter.currentData()
        today_str = date.today().isoformat()

        filtered = []
        for b in self._data:
            # Supplier filter
            if sup_flt != "ALL" and b.get("supplier_id") != sup_flt:
                continue

            status = b.get("status")
            total = b.get("grand_total_paise") or 0
            paid = b.get("paid_paise") or 0
            balance = max(0, total - paid)
            due_date = (b.get("due_date") or "")[:10]
            is_overdue = (status == "POSTED" and balance > 0 and due_date and due_date < today_str)

            # Status filter
            if st_flt == "DRAFT" and status != "DRAFT":
                continue
            elif st_flt == "POSTED" and status != "POSTED":
                continue
            elif st_flt == "UNPAID" and not (status == "POSTED" and paid == 0):
                continue
            elif st_flt == "PART_PAID" and not (status == "POSTED" and 0 < paid < total):
                continue
            elif st_flt == "PAID" and not (status == "POSTED" and balance == 0):
                continue
            elif st_flt == "OVERDUE" and not is_overdue:
                continue
            elif st_flt == "CANCELLED" and status != "CANCELLED":
                continue

            # Search query
            if q:
                b_no = (b.get("bill_no") or "").lower()
                inv_no = (b.get("supplier_invoice_no") or "").lower()
                s_name = (b.get("supplier_name") or "").lower()
                s_code = (b.get("supplier_code") or "").lower()
                if not (q in b_no or q in inv_no or q in s_name or q in s_code):
                    continue

            filtered.append(b)

        self._populate_table(filtered)

    def _populate_table(self, rows):
        self.table.setRowCount(len(rows))
        today_str = date.today().isoformat()

        max_act_w = 230
        for row_idx, b in enumerate(rows):
            bid = b["id"]
            bill_no = b.get("bill_no") or "DRAFT"
            inv_date = b.get("invoice_date") or "—"
            sup_str = f"{b.get('supplier_code')} — {b.get('supplier_name')}"
            inv_no = b.get("supplier_invoice_no") or "—"
            tax_type = b.get("tax_type") or "INTRA_STATE"
            tax_label = "Intra (CGST+SGST)" if tax_type == "INTRA_STATE" else "Inter (IGST)"
            grand_total_paise = b.get("grand_total_paise") or 0
            paid_paise = b.get("paid_paise") or 0
            bal_paise = max(0, grand_total_paise - paid_paise)
            status = b.get("status")
            due_date = (b.get("due_date") or "")[:10]

            # 0. Bill No
            it_no = QTableWidgetItem(bill_no)
            it_no.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            if status == "DRAFT":
                it_no.setForeground(QColor("#64748B"))
            elif status == "CANCELLED":
                it_no.setForeground(QColor("#94A3B8"))
                f = it_no.font()
                f.setStrikeOut(True)
                it_no.setFont(f)
            else:
                it_no.setForeground(QColor("#0F172A"))
            self.table.setItem(row_idx, 0, it_no)

            # 1. Date
            it_date = QTableWidgetItem(inv_date)
            self.table.setItem(row_idx, 1, it_date)

            # 2. Supplier
            it_sup = QTableWidgetItem(sup_str)
            it_sup.setFont(QFont("Arial", 11, QFont.Weight.DemiBold))
            self.table.setItem(row_idx, 2, it_sup)

            # 3. Inv #
            it_inv = QTableWidgetItem(inv_no)
            self.table.setItem(row_idx, 3, it_inv)

            # 4. Tax Routing
            it_tax = QTableWidgetItem(tax_label)
            it_tax.setFont(QFont("Arial", 10))
            if tax_type == "INTRA_STATE":
                it_tax.setForeground(QColor("#059669"))
            else:
                it_tax.setForeground(QColor("#2563EB"))
            self.table.setItem(row_idx, 4, it_tax)

            # 5. Grand Total
            it_gt = QTableWidgetItem(_fmt(grand_total_paise / 100.0))
            it_gt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_gt.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(row_idx, 5, it_gt)

            # 6. Paid Amount
            it_paid = QTableWidgetItem(_fmt(paid_paise / 100.0))
            it_paid.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row_idx, 6, it_paid)

            # 7. Balance Due
            it_due = QTableWidgetItem(_fmt(bal_paise / 100.0))
            it_due.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_due.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            if bal_paise > 0 and status == "POSTED":
                it_due.setForeground(QColor("#DC2626"))
            else:
                it_due.setForeground(QColor("#64748B"))
            self.table.setItem(row_idx, 7, it_due)

            # 8. Derived Status Badge
            if status == "DRAFT":
                st_text = "Draft"
                st_color = "#64748B"
            elif status == "CANCELLED":
                st_text = "Cancelled"
                st_color = "#94A3B8"
            elif bal_paise == 0:
                st_text = "Paid ✓"
                st_color = "#059669"
            elif due_date and due_date < today_str:
                st_text = "Overdue ⚠️"
                st_color = "#DC2626"
            elif paid_paise > 0:
                st_text = "Part Paid"
                st_color = "#D97706"
            else:
                st_text = "Unpaid"
                st_color = "#EA580C"

            it_st = QTableWidgetItem(st_text)
            it_st.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            it_st.setForeground(QColor(st_color))
            it_st.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row_idx, 8, it_st)

            # 9. Action Buttons Widget
            act_w = QWidget()
            act_w.setStyleSheet("background: transparent;")
            act_l = QHBoxLayout(act_w)
            act_l.setContentsMargins(4, 2, 4, 2)
            act_l.setSpacing(6)
            act_l.setAlignment(Qt.AlignmentFlag.AlignCenter)

            def _make_act_btn(label: str, css: str, tooltip: str = "") -> QPushButton:
                btn = QPushButton(label)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                if tooltip:
                    btn.setToolTip(tooltip)
                btn.setStyleSheet(css + " min-height: 22px; max-height: 26px; padding: 2px 10px; font-size: 11px; font-weight: 600; border-radius: 4px;")
                btn.setMinimumWidth(btn.sizeHint().width())
                return btn

            if status == "DRAFT":
                btn_edit = _make_act_btn("Edit", "background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;")
                btn_edit.clicked.connect(lambda _, b_id=bid: self._on_edit_draft(b_id))
                act_l.addWidget(btn_edit)

                btn_del = _make_act_btn("Delete", "background: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;")
                btn_del.clicked.connect(lambda _, b_id=bid: self._on_delete_draft(b_id))
                act_l.addWidget(btn_del)
            else:
                btn_view = _make_act_btn("View", "background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;", "View Purchase Bill Details")
                btn_view.clicked.connect(lambda _, b_id=bid: self._on_view_details(b_id))
                act_l.addWidget(btn_view)

                if status == "POSTED":
                    if bal_paise > 0:
                        btn_pay = _make_act_btn("Pay Bill", "background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE;", "Record Payment for this Bill")
                        btn_pay.clicked.connect(lambda _, b_id=bid, s_id=b.get("supplier_id"): self._on_record_payment(b_id, s_id))
                        act_l.addWidget(btn_pay)

                    btn_cancel = _make_act_btn("Cancel", "background: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;", "Cancel Purchase Bill")
                    btn_cancel.clicked.connect(lambda _, b_id=bid: self._on_cancel_bill(b_id))
                    act_l.addWidget(btn_cancel)

            max_act_w = max(max_act_w, act_w.sizeHint().width() + 24)
            self.table.setCellWidget(row_idx, 9, act_w)
            self.table.setRowHeight(row_idx, 46)

        self.table.setColumnWidth(9, max_act_w)

    def _on_new_bill(self):
        dlg = PurchaseBillDialog(self)
        if dlg.exec():
            self.refresh()

    def _on_edit_draft(self, bill_id: int):
        dlg = PurchaseBillDialog(self, bill_id=bill_id)
        if dlg.exec():
            self.refresh()

    def _on_view_details(self, bill_id: int):
        dlg = PurchaseBillDetailsDialog(self, bill_id=bill_id)
        dlg.exec()

    def _on_record_payment(self, bill_id: int, supplier_id: int):
        from pages.supplier_payments import PaymentVoucherDialog
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=supplier_id, preselected_bill_id=bill_id)
        if dlg.exec():
            self.refresh()

    def _on_table_double_clicked(self, index):
        row = index.row()
        item = self.table.item(row, 0)
        if not item or row >= len(self._data):
            return
        b = self._data[row]
        if b["status"] == "DRAFT":
            self._on_edit_draft(b["id"])
        else:
            self._on_view_details(b["id"])

    def _on_delete_draft(self, bill_id: int):
        reply = QMessageBox.question(
            self, "Confirm Delete Draft",
            "Are you sure you want to delete this unposted purchase bill draft?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                with db.transaction() as conn:
                    conn.execute("DELETE FROM purchase_bill_serials WHERE purchase_bill_id = ?", (bill_id,))
                    conn.execute("DELETE FROM purchase_bill_items WHERE purchase_bill_id = ?", (bill_id,))
                    conn.execute("DELETE FROM purchase_bills WHERE id = ? AND status = 'DRAFT'", (bill_id,))
                self.refresh()
            except Exception as e:
                show_friendly_error(self, "Failed to delete draft", e)

    def _on_cancel_bill(self, bill_id: int):
        bill = db.fetchone("SELECT * FROM purchase_bills WHERE id = ?", (bill_id,))
        if not bill:
            return

        # 1. Safety check: allocated payments
        alloc = db.fetchone("""
            SELECT COALESCE(SUM(allocated_paise), 0) as tot_alloc
            FROM supplier_bill_allocations
            WHERE purchase_bill_id = ? AND reversed_at IS NULL
        """, (bill_id,))
        if alloc and alloc["tot_alloc"] > 0:
            QMessageBox.warning(
                self, "Cancellation Blocked",
                f"Cannot cancel Bill {bill['bill_no']}: {_fmt(alloc['tot_alloc'] / 100.0)} is currently "
                "allocated from supplier payment vouchers.\n\n"
                "Please unapply or reverse the supplier payment allocations before cancelling this bill."
            )
            return

        # 2. Safety check: vehicle units status
        bad_units = db.fetchall("""
            SELECT id, chassis_no, status FROM vehicle_units
            WHERE purchase_bill_id = ? AND status != 'in_stock'
        """, (bill_id,))
        if bad_units:
            u = bad_units[0]
            QMessageBox.warning(
                self, "Cancellation Blocked",
                f"Cannot cancel Bill {bill['bill_no']}: Vehicle unit '{u['chassis_no']}' "
                f"is currently in status '{u['status']}'.\n\n"
                "Only bills whose physical scooter units are all 'in_stock' can be cancelled."
            )
            return

        # Prompt for reason
        from PyQt6.QtWidgets import QInputDialog
        reason, ok = QInputDialog.getText(
            self, "Confirm Bill Cancellation",
            f"Enter mandatory cancellation reason for Bill {bill['bill_no']}:\n"
            "(Reverses GL Journal Entry, voids physical serial numbers, and adjusts stock)"
        )
        if not ok or not reason.strip():
            return

        try:
            res = db.cancel_purchase_bill(bill_id=bill_id, reason=reason.strip())
            QMessageBox.information(
                self, "Bill Cancelled",
                f"Purchase Bill {bill['bill_no']} was cancelled successfully.\n"
                f"Reversal Journal Entry #{res['reversal_entry_id']} posted."
            )
            self.refresh()
        except Exception as e:
            show_friendly_error(self, "Failed to cancel bill", e)

