"""
pages/supplier_directory.py — Supplier Directory & Vendor Management for Falcon EV Showroom
Dedicated management workspace for OEM manufacturers, battery suppliers, parts vendors,
credit terms, statutory GSTIN & banking details, opening equity balances, and live payables.
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QAbstractItemView, QTextEdit, QDoubleSpinBox, QSpinBox,
    QScrollArea
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QColor, QFont
from decimal import Decimal
import os
import database as db
import icons
from error_utils import show_friendly_error

INDIAN_STATES = [
    ("01", "01 - Jammu and Kashmir"), ("02", "02 - Himachal Pradesh"), ("03", "03 - Punjab"),
    ("04", "04 - Chandigarh"), ("05", "05 - Uttarakhand"), ("06", "06 - Haryana"),
    ("07", "07 - Delhi"), ("08", "08 - Rajasthan"), ("09", "09 - Uttar Pradesh"),
    ("10", "10 - Bihar"), ("11", "11 - Sikkim"), ("12", "12 - Arunachal Pradesh"),
    ("13", "13 - Nagaland"), ("14", "14 - Manipur"), ("15", "15 - Mizoram"),
    ("16", "16 - Tripura"), ("17", "17 - Meghalaya"), ("18", "18 - Assam"),
    ("19", "19 - West Bengal"), ("20", "20 - Jharkhand"), ("21", "21 - Odisha"),
    ("22", "22 - Chhattisgarh"), ("23", "23 - Madhya Pradesh"), ("24", "24 - Gujarat"),
    ("25", "25 - Daman and Diu"), ("26", "26 - Dadra and Nagar Haveli"), ("27", "27 - Maharashtra"),
    ("28", "28 - Andhra Pradesh (Old)"), ("29", "29 - Karnataka"), ("30", "30 - Goa"),
    ("31", "31 - Lakshadweep"), ("32", "32 - Kerala"), ("33", "33 - Tamil Nadu"),
    ("34", "34 - Puducherry"), ("35", "35 - Andaman and Nicobar Islands"), ("36", "36 - Telangana"),
    ("37", "37 - Andhra Pradesh (New)"), ("38", "38 - Ladakh"), ("97", "97 - Other Territory")
]

SUPPLIER_TYPES = [
    "OEM Manufacturer",
    "EV Distributor",
    "Battery Supplier",
    "Spare Parts Supplier",
    "Accessories Supplier",
    "Service Vendor",
    "Other Vendor"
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


class SupplierDialog(QDialog):
    """Dialog for creating or editing a supplier record with GSTIN validation and banking."""

    def __init__(self, parent=None, supplier_id: int = None):
        super().__init__(parent)
        self.supplier_id = supplier_id
        self._is_edit = supplier_id is not None
        self.setWindowTitle("Edit Supplier" if self._is_edit else "Add New Supplier")
        self.setFixedWidth(660)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._legacy_gstin_invalid = False
        self._orig_gstin = ""
        self._build_ui()
        if self._is_edit:
            self._load_supplier_data()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QLabel("Edit Supplier Profile" if self._is_edit else "Register New Supplier")
        header.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record vendor information, statutory GSTIN, banking coordinates & credit period")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(header)
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_content = QWidget()
        form = QFormLayout(scroll_content)
        form.setSpacing(10)
        form.setContentsMargins(4, 4, 12, 4)

        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setStyleSheet("background-color: #F8FAFC; color: #64748B; font-weight: 700;")
        if not self._is_edit:
            try:
                self.code_edit.setText(f"{db.get_next_supplier_code()} (Auto-assigned)")
            except Exception:
                self.code_edit.setText("SUP-XXXX")
        form.addRow(_field_label("Supplier Code"), self.code_edit)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Falcon EV OEM Factory")
        form.addRow(_field_label("Company Name *"), self.name_edit)

        self.type_combo = QComboBox()
        self.type_combo.addItems(SUPPLIER_TYPES)
        form.addRow(_field_label("Supplier Type *"), self.type_combo)

        self.contact_edit = QLineEdit()
        self.contact_edit.setPlaceholderText("Primary contact person")
        form.addRow(_field_label("Contact Person"), self.contact_edit)

        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("10-digit mobile or landline")
        form.addRow(_field_label("Phone Number"), self.phone_edit)

        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("vendor@example.com")
        form.addRow(_field_label("Email Address"), self.email_edit)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.Shape.HLine)
        sep1.setStyleSheet("color: #E2E8F0; margin: 6px 0;")
        form.addRow(sep1)

        gstin_box = QVBoxLayout()
        gstin_row = QHBoxLayout()
        self.gstin_edit = QLineEdit()
        self.gstin_edit.setPlaceholderText("GSTIN / Tax ID (optional, any format)")
        self.gstin_edit.setMaxLength(32)
        self.gstin_edit.textChanged.connect(self._on_gstin_changed)
        gstin_row.addWidget(self.gstin_edit)

        self.gstin_badge = QLabel("")
        self.gstin_badge.setStyleSheet("font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px;")
        self.gstin_badge.setVisible(False)
        gstin_row.addWidget(self.gstin_badge)
        gstin_box.addLayout(gstin_row)

        self.gstin_warn_lbl = QLabel("")
        self.gstin_warn_lbl.setStyleSheet("font-size: 10px; color: #D97706; font-style: italic;")
        self.gstin_warn_lbl.setVisible(False)
        gstin_box.addWidget(self.gstin_warn_lbl)
        form.addRow(_field_label("GSTIN"), gstin_box)

        self.pan_edit = QLineEdit()
        self.pan_edit.setPlaceholderText("10-character PAN")
        self.pan_edit.setMaxLength(10)
        form.addRow(_field_label("PAN"), self.pan_edit)

        self.state_combo = QComboBox()
        for code, label in INDIAN_STATES:
            self.state_combo.addItem(label, code)
        idx_wb = self.state_combo.findData("19")
        if idx_wb >= 0:
            self.state_combo.setCurrentIndex(idx_wb)
        form.addRow(_field_label("State *"), self.state_combo)

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText("City name")
        form.addRow(_field_label("City"), self.city_edit)

        self.address_edit = QLineEdit()
        self.address_edit.setPlaceholderText("Premises / Street address")
        form.addRow(_field_label("Address"), self.address_edit)

        self.pincode_edit = QLineEdit()
        self.pincode_edit.setPlaceholderText("6-digit PIN code")
        self.pincode_edit.setMaxLength(6)
        form.addRow(_field_label("PIN Code"), self.pincode_edit)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color: #E2E8F0; margin: 6px 0;")
        form.addRow(sep2)

        self.bank_name_edit = QLineEdit()
        self.bank_name_edit.setPlaceholderText("Bank name (e.g. HDFC Bank Ltd)")
        form.addRow(_field_label("Bank Name"), self.bank_name_edit)

        self.bank_acc_edit = QLineEdit()
        self.bank_acc_edit.setPlaceholderText("Account number")
        form.addRow(_field_label("Bank Account"), self.bank_acc_edit)

        self.bank_ifsc_edit = QLineEdit()
        self.bank_ifsc_edit.setPlaceholderText("IFSC code (e.g. HDFC0001234)")
        self.bank_ifsc_edit.setMaxLength(11)
        form.addRow(_field_label("IFSC Code"), self.bank_ifsc_edit)

        self.credit_period_spin = QSpinBox()
        self.credit_period_spin.setRange(0, 365)
        self.credit_period_spin.setValue(30)
        self.credit_period_spin.setSuffix(" days")
        form.addRow(_field_label("Credit Period"), self.credit_period_spin)

        op_box = QHBoxLayout()
        self.op_amount_spin = QDoubleSpinBox()
        self.op_amount_spin.setRange(0, 99_999_999_999.99)
        self.op_amount_spin.setMaximumWidth(240)
        self.op_amount_spin.setPrefix("₹ ")
        self.op_amount_spin.setDecimals(2)
        op_box.addWidget(self.op_amount_spin)

        self.op_side_combo = QComboBox()
        self.op_side_combo.addItem("Payable (Showroom owes vendor)", "PAYABLE")
        self.op_side_combo.addItem("Advance (Showroom paid vendor)", "ADVANCE")
        op_box.addWidget(self.op_side_combo)
        form.addRow(_field_label("Opening Balance"), op_box)

        self.op_status_lbl = QLabel("")
        self.op_status_lbl.setStyleSheet("font-size: 10px; color: #059669; font-weight: 600;")
        self.op_status_lbl.setVisible(False)
        form.addRow("", self.op_status_lbl)

        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(60)
        self.notes_edit.setPlaceholderText("Additional notes or terms...")
        form.addRow(_field_label("Notes"), self.notes_edit)

        scroll.setWidget(scroll_content)
        root.addWidget(scroll, 1)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("""
            QPushButton {
                background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 7px 16px; font-weight: 600;
            }
            QPushButton:hover { background: #E2E8F0; }
        """)
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        self.btn_save = QPushButton("Save Supplier" if self._is_edit else "Create Supplier")
        self.btn_save.setStyleSheet("""
            QPushButton {
                background: #059669; color: white; border: none;
                border-radius: 6px; padding: 7px 20px; font-weight: 700;
            }
            QPushButton:hover { background: #047857; }
        """)
        self.btn_save.clicked.connect(self._save)
        btn_layout.addWidget(self.btn_save)

        root.addLayout(btn_layout)

    def _on_gstin_changed(self, text: str):
        gstin = text.strip().upper()
        if len(gstin) >= 2:
            st_code = gstin[:2]
            idx = self.state_combo.findData(st_code)
            if idx >= 0:
                self.state_combo.setCurrentIndex(idx)

        if len(gstin) >= 12:
            pan = gstin[2:12]
            if not self.pan_edit.text() or len(self.pan_edit.text()) < 10:
                self.pan_edit.setText(pan)

        if len(gstin) == 15:
            is_valid = db.validate_gstin_checksum(gstin)
            if is_valid:
                self.gstin_badge.setText("✓ Valid GSTIN")
                self.gstin_badge.setStyleSheet("background: #D1FAE5; color: #065F46; font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px;")
                self.gstin_badge.setVisible(True)
                self.gstin_warn_lbl.setVisible(False)
            else:
                if self._legacy_gstin_invalid and gstin == self._orig_gstin:
                    self.gstin_badge.setText("⚠️ Legacy Unverified")
                    self.gstin_badge.setStyleSheet("background: #FEF3C7; color: #92400E; font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px;")
                    self.gstin_badge.setVisible(True)
                    self.gstin_warn_lbl.setText("Legacy supplier GSTIN with invalid checksum. Edits allowed without blocking.")
                    self.gstin_warn_lbl.setVisible(True)
                else:
                    self.gstin_badge.setText("ℹ️ Custom Tax ID")
                    self.gstin_badge.setStyleSheet("background: #FEF3C7; color: #92400E; font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px;")
                    self.gstin_badge.setVisible(True)
                    self.gstin_warn_lbl.setText("Non-standard GSTIN checksum (allowed without blocking).")
                    self.gstin_warn_lbl.setVisible(True)
        else:
            self.gstin_badge.setVisible(False)
            self.gstin_warn_lbl.setVisible(False)

    def _load_supplier_data(self):
        sup = db.fetchone("SELECT * FROM suppliers WHERE id = ?", (self.supplier_id,))
        if not sup:
            QMessageBox.critical(self, "Error", "Supplier not found.")
            self.reject()
            return

        self.code_edit.setText(sup["code"] or "")
        self.name_edit.setText(sup["name"] or "")
        idx = self.type_combo.findText(sup["supplier_type"] or "")
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.contact_edit.setText(sup["contact_person"] or "")
        self.phone_edit.setText(sup["phone"] or "")
        self.email_edit.setText(sup["email"] or "")

        self._orig_gstin = (sup["gstin"] or "").strip().upper()
        if self._orig_gstin and len(self._orig_gstin) == 15 and not db.validate_gstin_checksum(self._orig_gstin):
            self._legacy_gstin_invalid = True

        self.gstin_edit.setText(self._orig_gstin)
        self.pan_edit.setText(sup["pan"] or "")
        self.city_edit.setText(sup["city"] or "")
        self.address_edit.setText(sup["address"] or "")
        self.pincode_edit.setText(sup["pincode"] or "")

        st = sup["state"] or ""
        st_idx = self.state_combo.findData(st)
        if st_idx >= 0:
            self.state_combo.setCurrentIndex(st_idx)
        else:
            txt_idx = self.state_combo.findText(st, Qt.MatchFlag.MatchContains)
            if txt_idx >= 0:
                self.state_combo.setCurrentIndex(txt_idx)

        self.bank_name_edit.setText(sup["bank_name"] or "")
        self.bank_acc_edit.setText(sup["bank_account"] or "")
        self.bank_ifsc_edit.setText(sup["bank_ifsc"] or "")
        self.credit_period_spin.setValue(sup["credit_period_days"] or 30)

        op_paise = sup["opening_balance_paise"] or 0
        self.op_amount_spin.setValue(float(op_paise / 100.0))
        op_side = sup["opening_balance_side"] or "PAYABLE"
        side_idx = self.op_side_combo.findData(op_side)
        if side_idx >= 0:
            self.op_side_combo.setCurrentIndex(side_idx)

        if sup["opening_posted"]:
            self.op_amount_spin.setEnabled(False)
            self.op_side_combo.setEnabled(False)
            self.op_status_lbl.setText("✓ Opening balance has been posted to GL Equity (Locked)")
            self.op_status_lbl.setVisible(True)

        self.notes_edit.setText(sup["notes"] or "")

    def _save(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Validation Error", "Company name is required.")
            self.name_edit.setFocus()
            return

        gstin = self.gstin_edit.text().strip().upper()

        sup_type = self.type_combo.currentText()
        contact = self.contact_edit.text().strip()
        phone = self.phone_edit.text().strip()
        email = self.email_edit.text().strip()
        pan = self.pan_edit.text().strip().upper()
        state_code = self.state_combo.currentData()
        city = self.city_edit.text().strip()
        address = self.address_edit.text().strip()
        pincode = self.pincode_edit.text().strip()
        bank_name = self.bank_name_edit.text().strip()
        bank_acc = self.bank_acc_edit.text().strip()
        bank_ifsc = self.bank_ifsc_edit.text().strip().upper()
        credit_days = self.credit_period_spin.value()
        op_amount = self.op_amount_spin.value()
        op_paise = int(round(op_amount * 100))
        op_side = self.op_side_combo.currentData()
        notes = self.notes_edit.toPlainText().strip()

        try:
            with db.transaction() as conn:
                cur = conn.cursor()
                if self._is_edit:
                    cur.execute("""
                        UPDATE suppliers SET
                            name = ?, supplier_type = ?, contact_person = ?, phone = ?, email = ?,
                            gstin = ?, pan = ?, address = ?, city = ?, state = ?, pincode = ?,
                            bank_name = ?, bank_account = ?, bank_ifsc = ?, credit_period_days = ?,
                            notes = ?
                        WHERE id = ?
                    """, (
                        name, sup_type, contact, phone, email,
                        gstin, pan, address, city, state_code, pincode,
                        bank_name, bank_acc, bank_ifsc, credit_days,
                        notes, self.supplier_id
                    ))
                    sup_id = self.supplier_id
                    sup_code = self.code_edit.text()
                else:
                    sup_code = db.get_next_supplier_code(conn=conn)
                    cur.execute("""
                        INSERT INTO suppliers (
                            code, name, supplier_type, contact_person, phone, email,
                            gstin, pan, address, city, state, pincode,
                            bank_name, bank_account, bank_ifsc, credit_period_days,
                            is_active, is_archived, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?)
                    """, (
                        sup_code, name, sup_type, contact, phone, email,
                        gstin, pan, address, city, state_code, pincode,
                        bank_name, bank_acc, bank_ifsc, credit_days, notes
                    ))
                    sup_id = cur.lastrowid

                sup_row = cur.execute("SELECT opening_posted FROM suppliers WHERE id = ?", (sup_id,)).fetchone()
                if op_paise > 0 and (not sup_row or not sup_row["opening_posted"]):
                    db.post_supplier_opening_balance(
                        supplier_id=sup_id,
                        amount_paise=op_paise,
                        side=op_side,
                        conn=conn
                    )

            QMessageBox.information(self, "Success", f"Supplier {sup_code} - {name} saved successfully.")
            self.accept()

        except Exception as e:
            show_friendly_error(self, "Failed to save supplier", e)


class SupplierDirectoryPage(QWidget):
    """
    Dedicated Supplier Directory & Vendor Master Workspace.
    Features live KPI cards, quick search & filters, statutory GSTIN validation,
    bank details, and one-click active/deactivate toggle.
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

        header_row = QHBoxLayout()
        header_text = QVBoxLayout()
        header_text.setSpacing(3)

        title = QLabel("Supplier Directory")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        subtitle = QLabel("Vendor master register: OEM manufacturers, battery & parts vendors, credit terms & live balances")
        subtitle.setStyleSheet("font-size: 12px; color: #64748B;")
        header_text.addWidget(title)
        header_text.addWidget(subtitle)
        header_row.addLayout(header_text)
        header_row.addStretch()

        self.btn_add = QPushButton(" + Add Supplier")
        self.btn_add.setStyleSheet("""
            QPushButton {
                background: #059669; color: white; border: none;
                border-radius: 6px; padding: 9px 18px; font-size: 13px; font-weight: 700;
            }
            QPushButton:hover { background: #047857; }
        """)
        self.btn_add.clicked.connect(self._on_add_supplier)
        header_row.addWidget(self.btn_add)
        root.addLayout(header_row)

        self.kpi_row = QHBoxLayout()
        self.kpi_row.setSpacing(14)
        self.card_registered = self._create_kpi_card("REGISTERED SUPPLIERS", "0", "Total vendor accounts")
        self.card_active = self._create_kpi_card("ACTIVE SUPPLIERS", "0", "Eligible for procurement", "#059669")
        self.card_payable = self._create_kpi_card("TOTAL PAYABLE", "₹ 0.00", "Outstanding bills & payables", "#DC2626")
        self.card_advances = self._create_kpi_card("TOTAL ADVANCES", "₹ 0.00", "Unallocated advance credits", "#2563EB")
        self.kpi_row.addWidget(self.card_registered)
        self.kpi_row.addWidget(self.card_active)
        self.kpi_row.addWidget(self.card_payable)
        self.kpi_row.addWidget(self.card_advances)
        root.addLayout(self.kpi_row)

        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍  Search by code, supplier name, contact, phone, or GSTIN...")
        self.search_edit.setStyleSheet("""
            QLineEdit {
                background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 7px 12px; font-size: 12px; color: #1E293B;
            }
            QLineEdit:focus { border-color: #059669; }
        """)
        self.search_edit.textChanged.connect(self._apply_filters)
        filter_bar.addWidget(self.search_edit, 3)

        self.type_filter = QComboBox()
        self.type_filter.addItem("All Supplier Types", "ALL")
        for st in SUPPLIER_TYPES:
            self.type_filter.addItem(st, st)
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        self.type_filter.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        filter_bar.addWidget(self.type_filter, 1)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", "ALL")
        self.status_filter.addItem("Active Only", "ACTIVE")
        self.status_filter.addItem("Inactive Only", "INACTIVE")
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        self.status_filter.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        filter_bar.addWidget(self.status_filter, 1)

        btn_refresh = QPushButton("⟳ Refresh")
        btn_refresh.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 14px; font-weight: 600;")
        btn_refresh.clicked.connect(self.refresh)
        filter_bar.addWidget(btn_refresh)

        root.addLayout(filter_bar)

        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "Code", "Supplier Name", "Type", "Contact Person",
            "Phone / Email", "City / State", "GSTIN",
            "Outstanding Payable", "Advance Balance", "Actions"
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

        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        for col in range(9):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(9, 205)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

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
            kpis = db.get_supplier_kpis()
            self.card_registered._val_label.setText(str(kpis.get("registered_suppliers", 0)))
            self.card_active._val_label.setText(str(kpis.get("active_suppliers", 0)))
            self.card_payable._val_label.setText(_fmt(kpis.get("total_payable_rupees", 0)))
            self.card_advances._val_label.setText(_fmt(kpis.get("total_advances_rupees", 0)))
        except Exception as e:
            print("Error refreshing supplier KPIs:", e)

        try:
            rows = db.fetchall("""
                SELECT s.*
                FROM suppliers s
                WHERE s.is_archived = 0
                ORDER BY s.id ASC
            """)
            self._data = [dict(r) for r in rows]
            self._apply_filters()
        except Exception as e:
            print("Error fetching suppliers:", e)

    def _apply_filters(self):
        q = self.search_edit.text().strip().lower()
        type_flt = self.type_filter.currentData()
        status_flt = self.status_filter.currentData()

        filtered = []
        for s in self._data:
            if type_flt != "ALL" and s.get("supplier_type") != type_flt:
                continue

            is_active = bool(s.get("is_active", 1))
            if status_flt == "ACTIVE" and not is_active:
                continue
            if status_flt == "INACTIVE" and is_active:
                continue

            if q:
                code = (s.get("code") or "").lower()
                name = (s.get("name") or "").lower()
                contact = (s.get("contact_person") or "").lower()
                phone = (s.get("phone") or "").lower()
                gstin = (s.get("gstin") or "").lower()
                city = (s.get("city") or "").lower()
                if not (q in code or q in name or q in contact or q in phone or q in gstin or q in city):
                    continue

            filtered.append(s)

        self._populate_table(filtered)

    def _populate_table(self, rows):
        self.table.setRowCount(len(rows))
        max_act_w = 210

        def _make_act_btn(label: str, base_css: str, hover_css: str) -> QPushButton:
            btn = QPushButton(label)
            btn.setObjectName("rowActBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton#rowActBtn {{ {base_css} min-height: 22px; max-height: 26px; "
                f"padding: 3px 10px; font-size: 11px; font-weight: 600; border-radius: 4px; }}"
                f"QPushButton#rowActBtn:hover {{ {hover_css} }}"
            )
            btn.setMinimumWidth(btn.sizeHint().width())
            return btn

        for row_idx, s in enumerate(rows):
            sup_id = s["id"]
            code = s.get("code") or f"SUP-{sup_id:04d}"
            name = s.get("name") or "Unnamed Supplier"
            stype = s.get("supplier_type") or "Vendor"
            contact = s.get("contact_person") or "—"
            phone = s.get("phone") or ""
            email = s.get("email") or ""
            contact_str = phone if phone else (email if email else "—")
            city = s.get("city") or ""
            state = s.get("state") or ""
            loc = f"{city}, {state}".strip(", ") if (city or state) else "—"
            gstin = (s.get("gstin") or "").strip().upper()
            is_active = bool(s.get("is_active", 1))

            try:
                summ = db.get_supplier_procurement_summary(sup_id)
                payable_paise = summ["outstanding_payable_paise"]
                advance_paise = summ["advance_balance_paise"]
            except Exception:
                payable_paise = 0
                advance_paise = 0

            it_code = QTableWidgetItem(code)
            it_code.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_code.setForeground(QColor("#0F172A"))
            self.table.setItem(row_idx, 0, it_code)

            it_name = QTableWidgetItem(name)
            it_name.setFont(QFont("Arial", 11, QFont.Weight.DemiBold))
            if not is_active:
                it_name.setForeground(QColor("#94A3B8"))
            self.table.setItem(row_idx, 1, it_name)

            it_type = QTableWidgetItem(stype)
            it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row_idx, 2, it_type)

            it_contact = QTableWidgetItem(contact)
            self.table.setItem(row_idx, 3, it_contact)

            it_phone = QTableWidgetItem(contact_str)
            it_phone.setForeground(QColor("#475569"))
            self.table.setItem(row_idx, 4, it_phone)

            it_loc = QTableWidgetItem(loc)
            it_loc.setForeground(QColor("#475569"))
            self.table.setItem(row_idx, 5, it_loc)

            gstin_display = gstin or "Unregistered"
            if gstin and len(gstin) == 15 and not db.validate_gstin_checksum(gstin):
                gstin_display += "  ⚠️"
            it_gst = QTableWidgetItem(gstin_display)
            it_gst.setFont(QFont("Courier New", 10))
            if "⚠️" in gstin_display:
                it_gst.setForeground(QColor("#D97706"))
            self.table.setItem(row_idx, 6, it_gst)

            it_pay = QTableWidgetItem(_fmt(payable_paise / 100.0))
            it_pay.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_pay.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            if payable_paise > 0:
                it_pay.setForeground(QColor("#DC2626"))
            else:
                it_pay.setForeground(QColor("#64748B"))
            self.table.setItem(row_idx, 7, it_pay)

            it_adv = QTableWidgetItem(_fmt(advance_paise / 100.0))
            it_adv.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_adv.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            if advance_paise > 0:
                it_adv.setForeground(QColor("#2563EB"))
            else:
                it_adv.setForeground(QColor("#64748B"))
            self.table.setItem(row_idx, 8, it_adv)

            act_widget = QWidget()
            act_widget.setStyleSheet("background: transparent;")
            act_layout = QHBoxLayout(act_widget)
            act_layout.setContentsMargins(4, 2, 4, 2)
            act_layout.setSpacing(6)
            act_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_edit = _make_act_btn(
                "Edit",
                "background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;",
                "background: #E2E8F0;",
            )
            btn_edit.clicked.connect(lambda _, sid=sup_id: self._on_edit_supplier(sid))
            act_layout.addWidget(btn_edit)

            if is_active:
                btn_pay = _make_act_btn(
                    "Pay",
                    "background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE;",
                    "background: #DBEAFE;",
                )
                btn_pay.clicked.connect(lambda _, sid=sup_id: self._on_record_payment(sid))
                act_layout.addWidget(btn_pay)

            btn_toggle = _make_act_btn(
                "Deactivate" if is_active else "Activate",
                (
                    "background: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;"
                    if is_active
                    else "background: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;"
                ),
                "background: #FEE2E2;" if is_active else "background: #D1FAE5;",
            )
            btn_toggle.clicked.connect(lambda _, sid=sup_id, act=is_active: self._on_toggle_active(sid, act))
            act_layout.addWidget(btn_toggle)

            max_act_w = max(max_act_w, act_widget.sizeHint().width() + 28)
            self.table.setCellWidget(row_idx, 9, act_widget)
            self.table.setRowHeight(row_idx, 46)

        self.table.setColumnWidth(9, max_act_w)

    def _on_add_supplier(self):
        dlg = SupplierDialog(self)
        if dlg.exec():
            self.refresh()

    def _on_edit_supplier(self, supplier_id: int):
        dlg = SupplierDialog(self, supplier_id=supplier_id)
        if dlg.exec():
            self.refresh()

    def _on_record_payment(self, supplier_id: int):
        from pages.supplier_payments import PaymentVoucherDialog
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=supplier_id)
        if dlg.exec():
            self.refresh()

    def _on_table_double_clicked(self, index):
        row = index.row()
        item = self.table.item(row, 0)
        if not item:
            return
        code = item.text()
        for s in self._data:
            if s.get("code") == code:
                self._on_edit_supplier(s["id"])
                break

    def _on_toggle_active(self, supplier_id: int, currently_active: bool):
        sup = db.fetchone("SELECT name, code FROM suppliers WHERE id = ?", (supplier_id,))
        if not sup:
            return

        action_word = "deactivate" if currently_active else "activate"
        reply = QMessageBox.question(
            self,
            f"Confirm {action_word.capitalize()}",
            f"Are you sure you want to {action_word} supplier {sup['code']} ({sup['name']})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            new_val = 0 if currently_active else 1
            db.execute("UPDATE suppliers SET is_active = ? WHERE id = ?", (new_val, supplier_id))
            self.refresh()
