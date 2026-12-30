"""
pages/supplier_adjustments.py — Supplier Adjustments & Debit Notes for Falcon EV Showroom
Allows issuing statutory supplier adjustments (rate corrections, price differences,
quality rebates, freight rebates, and post-invoice discounts).
Enforces accounting rules:
- Sold vehicle unit adjustments credit Account 5010 (Cost of Goods Sold)
- In-stock units / general adjustments credit Account 1040 (Inventory)
- Reverses GST (Cr 2041/2042 or Cr 2043)
- Handles part-paid bill split between bill payable offset (Dr 2010) and supplier advance credit (Dr 1050).
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QAbstractItemView, QTextEdit, QDoubleSpinBox, QDateEdit,
    QFileDialog, QScrollArea, QSplitter, QInputDialog
)
from PyQt6.QtCore import Qt, QDate, QTimer
from PyQt6.QtGui import QColor, QFont
from datetime import datetime, date
import os
import csv
from pathlib import Path

import database as db
from database import format_currency, rupees_to_paise, paise_to_rupees
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit


def _fmt(val):
    return f"₹ {float(val or 0):,.2f}"


def _badge(text: str, bg_color: str, fg_color: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(f"""
        background-color: {bg_color};
        color: {fg_color};
        font-weight: 700;
        font-size: 11px;
        padding: 3px 8px;
        border-radius: 4px;
    """)
    return lbl


ADJUSTMENT_TYPES = [
    ("Price Difference", "PRICE_DIFFERENCE"),
    ("Rate Correction", "RATE_CORRECTION"),
    ("Post-Invoice Discount", "POST_INVOICE_DISCOUNT"),
    ("Quality / Defect Rebate", "QUALITY_REBATE"),
    ("Freight Rebate", "FREIGHT_REBATE"),
    ("Other Commercial Adjustment", "OTHER")
]


class SupplierAdjustmentDialog(QDialog):
    """Creation dialog for a statutory Supplier Adjustment / Commercial Debit Note."""

    def __init__(self, parent=None, pre_sup_id: int = None, pre_bill_id: int = None):
        super().__init__(parent)
        self._pre_sup_id = pre_sup_id
        self._pre_bill_id = pre_bill_id
        self._available_units = []

        self.setWindowTitle("New Supplier Adjustment (Debit Note)")
        self.resize(780, 680)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #F8FAFC; }")
        self._init_ui()
        self._load_suppliers()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # Header Card
        top_card = QFrame()
        top_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px;")
        tl = QVBoxLayout(top_card)
        tl.setSpacing(10)

        r1 = QHBoxLayout()
        title = QLabel("New Supplier Adjustment")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        r1.addWidget(title)
        r1.addStretch()
        r1.addWidget(_badge("FY 2026-27", "#E0F2FE", "#0369A1"))
        tl.addLayout(r1)

        # Form Row 1: Supplier & Date
        f1 = QHBoxLayout()
        f1.setSpacing(12)

        v_s = QVBoxLayout()
        v_s.setSpacing(4)
        v_s.addWidget(QLabel("Supplier *"))
        self.sup_combo = QComboBox()
        self.sup_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.sup_combo.currentIndexChanged.connect(self._on_supplier_changed)
        v_s.addWidget(self.sup_combo)
        f1.addLayout(v_s, 2)

        v_d = QVBoxLayout()
        v_d.setSpacing(4)
        v_d.addWidget(QLabel("Adjustment Date *"))
        self.date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="dd-MM-yyyy")
        v_d.addWidget(self.date_edit)
        f1.addLayout(v_d, 1)

        tl.addLayout(f1)

        # Form Row 2: Bill & Vehicle Unit
        f2 = QHBoxLayout()
        f2.setSpacing(12)

        v_b = QVBoxLayout()
        v_b.setSpacing(4)
        v_b.addWidget(QLabel("Associated Purchase Bill (Optional)"))
        self.bill_combo = QComboBox()
        self.bill_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.bill_combo.currentIndexChanged.connect(self._on_bill_changed)
        v_b.addWidget(self.bill_combo)
        f2.addLayout(v_b, 1)

        v_u = QVBoxLayout()
        v_u.setSpacing(4)
        v_u.addWidget(QLabel("Specific Vehicle Unit (Optional)"))
        self.unit_combo = QComboBox()
        self.unit_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.unit_combo.currentIndexChanged.connect(self._on_unit_changed)
        v_u.addWidget(self.unit_combo)
        f2.addLayout(v_u, 1)

        tl.addLayout(f2)

        # Target Account Highlight Card
        self.acc_target_card = QFrame()
        self.acc_target_card.setStyleSheet("background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 6px; padding: 8px 12px;")
        at_l = QHBoxLayout(self.acc_target_card)
        at_l.setSpacing(8)
        self.lbl_acc_target = QLabel("🎯 GL Credit Target: Account 1040 (Inventory / Merchandise) — General or unsold unit adjustment")
        self.lbl_acc_target.setStyleSheet("font-size: 11px; font-weight: 700; color: #166534;")
        at_l.addWidget(self.lbl_acc_target)
        tl.addWidget(self.acc_target_card)

        root.addWidget(top_card)

        # Financial Inputs Card
        fin_card = QFrame()
        fin_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px;")
        fl = QVBoxLayout(fin_card)
        fl.setSpacing(10)

        f_title = QLabel("Adjustment Commercials & Tax")
        f_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        fl.addWidget(f_title)

        f3 = QHBoxLayout()
        f3.setSpacing(12)

        # Type
        v_t = QVBoxLayout()
        v_t.setSpacing(4)
        v_t.addWidget(QLabel("Adjustment Type *"))
        self.type_combo = QComboBox()
        for label, val in ADJUSTMENT_TYPES:
            self.type_combo.addItem(label, val)
        self.type_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        v_t.addWidget(self.type_combo)
        f3.addLayout(v_t, 2)

        # Tax Type
        v_tt = QVBoxLayout()
        v_tt.setSpacing(4)
        v_tt.addWidget(QLabel("Tax Type *"))
        self.tax_type_combo = QComboBox()
        self.tax_type_combo.addItem("Intra-State (CGST + SGST)", "INTRA_STATE")
        self.tax_type_combo.addItem("Inter-State (IGST)", "INTER_STATE")
        self.tax_type_combo.addItem("No GST (Zero Tax)", "NONE")
        self.tax_type_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.tax_type_combo.currentIndexChanged.connect(self._recalculate)
        v_tt.addWidget(self.tax_type_combo)
        f3.addLayout(v_tt, 2)

        fl.addLayout(f3)

        f4 = QHBoxLayout()
        f4.setSpacing(12)

        # Taxable Amount
        v_amt = QVBoxLayout()
        v_amt.setSpacing(4)
        v_amt.addWidget(QLabel("Taxable Amount (₹) *"))
        self.spin_taxable = QDoubleSpinBox()
        self.spin_taxable.setRange(0.01, 99_999_999_999.99)
        self.spin_taxable.setMaximumWidth(240)
        self.spin_taxable.setDecimals(2)
        self.spin_taxable.setSingleStep(500.0)
        self.spin_taxable.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px; font-size: 13px; font-weight: 700; color: #0F172A;")
        self.spin_taxable.valueChanged.connect(self._recalculate)
        v_amt.addWidget(self.spin_taxable)
        f4.addLayout(v_amt, 2)

        # GST Rate
        v_gst = QVBoxLayout()
        v_gst.setSpacing(4)
        v_gst.addWidget(QLabel("GST Rate (%)"))
        self.gst_combo = QComboBox()
        self.gst_combo.addItem("5 %", 5.0)
        self.gst_combo.addItem("12 %", 12.0)
        self.gst_combo.addItem("18 %", 18.0)
        self.gst_combo.addItem("28 %", 28.0)
        self.gst_combo.addItem("0 % (Nil)", 0.0)
        self.gst_combo.addItem("Custom...", -1.0)
        self.gst_combo.setCurrentIndex(0)  # default 5% for EV scooters
        self.gst_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.gst_combo.currentIndexChanged.connect(self._on_gst_combo_changed)
        v_gst.addWidget(self.gst_combo)
        f4.addLayout(v_gst, 1)

        fl.addLayout(f4)

        # Reason & Notes
        v_rsn = QVBoxLayout()
        v_rsn.setSpacing(4)
        v_rsn.addWidget(QLabel("Reason * (Statutory Commercial Debit Note Requirement)"))
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("e.g. Price protection rebate on chassis ME4..., quarterly volume bonus, battery price correction...")
        self.reason_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        v_rsn.addWidget(self.reason_edit)
        fl.addLayout(v_rsn)

        v_nts = QVBoxLayout()
        v_nts.setSpacing(4)
        v_nts.addWidget(QLabel("Internal Notes (Optional)"))
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("RMA reference, manufacturer debit memo number...")
        self.notes_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        v_nts.addWidget(self.notes_edit)
        fl.addLayout(v_nts)

        root.addWidget(fin_card)

        # Bottom Summary Card
        sum_card = QFrame()
        sum_card.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px;")
        sl = QHBoxLayout(sum_card)
        sl.setSpacing(16)

        self.lbl_sum_taxable = QLabel("Taxable Value:\n₹ 0.00")
        self.lbl_sum_taxable.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_taxable.setStyleSheet("font-weight: 700; font-size: 11px; color: #334155;")

        self.lbl_sum_gst = QLabel("Reversed GST:\n₹ 0.00")
        self.lbl_sum_gst.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_gst.setStyleSheet("font-weight: 700; font-size: 11px; color: #334155;")

        self.lbl_sum_total = QLabel("Total Adjustment:\n₹ 0.00")
        self.lbl_sum_total.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_total.setStyleSheet("font-weight: 800; font-size: 13px; color: #0F172A;")

        self.lbl_sum_split = QLabel("Payable Offset: ₹ 0.00\nSupplier Credit: ₹ 0.00")
        self.lbl_sum_split.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_split.setStyleSheet("font-weight: 700; font-size: 11px; color: #059669;")

        sl.addWidget(self.lbl_sum_taxable)
        sl.addWidget(self.lbl_sum_gst)
        sl.addWidget(self.lbl_sum_total)
        sl.addWidget(self.lbl_sum_split)
        sl.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("padding: 8px 16px; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600; background: white;")
        btn_cancel.clicked.connect(self.reject)
        sl.addWidget(btn_cancel)

        self.btn_submit = QPushButton("✓ Post Supplier Adjustment")
        self.btn_submit.setStyleSheet("padding: 8px 22px; background: #D97706; color: white; border: none; border-radius: 6px; font-weight: 800; font-size: 13px;")
        self.btn_submit.clicked.connect(self._post_adjustment)
        sl.addWidget(self.btn_submit)

        root.addWidget(sum_card)

    def _load_suppliers(self):
        self.sup_combo.clear()
        self.sup_combo.addItem("Select Supplier...", None)
        sups = db.get_suppliers()
        for s in sups:
            self.sup_combo.addItem(f"{s['name']} ({s.get('code', '')})", s["id"])

        if self._pre_sup_id:
            idx = self.sup_combo.findData(self._pre_sup_id)
            if idx >= 0:
                self.sup_combo.setCurrentIndex(idx)
        elif self._pre_bill_id:
            b = db.get_purchase_bill(self._pre_bill_id)
            if b:
                idx = self.sup_combo.findData(b["supplier_id"])
                if idx >= 0:
                    self.sup_combo.setCurrentIndex(idx)

    def _on_supplier_changed(self):
        sup_id = self.sup_combo.currentData()
        self.bill_combo.clear()
        self.bill_combo.addItem("None (Standalone Adjustment)", None)
        self.unit_combo.clear()
        self.unit_combo.addItem("None (General Adjustment)", None)

        if not sup_id:
            return

        # Auto-detect default tax type for supplier
        derived_tax = db.derive_supplier_tax_type(sup_id)
        idx_tt = self.tax_type_combo.findData(derived_tax)
        if idx_tt >= 0:
            self.tax_type_combo.setCurrentIndex(idx_tt)

        # Load posted bills for supplier
        bills = db.get_purchase_bills({"supplier_id": sup_id, "status": "POSTED"})
        for b in bills:
            out_rupees = float(b.get("outstanding_paise", 0) or 0) / 100.0
            self.bill_combo.addItem(f"{b['bill_no']} — Inv {b['supplier_invoice_no']} (Out: {_fmt(out_rupees)})", b["id"])

        if self._pre_bill_id:
            idx_b = self.bill_combo.findData(self._pre_bill_id)
            if idx_b >= 0:
                self.bill_combo.setCurrentIndex(idx_b)

        self._load_units()
        self._recalculate()

    def _on_bill_changed(self):
        bill_id = self.bill_combo.currentData()
        if bill_id:
            b = db.get_purchase_bill(bill_id)
            if b and b.get("tax_type"):
                idx = self.tax_type_combo.findData(b["tax_type"])
                if idx >= 0:
                    self.tax_type_combo.setCurrentIndex(idx)

        self._load_units()
        self._recalculate()

    def _load_units(self):
        sup_id = self.sup_combo.currentData()
        bill_id = self.bill_combo.currentData()
        self.unit_combo.clear()
        self.unit_combo.addItem("None (General Adjustment)", None)

        if not sup_id:
            return

        units = db.get_supplier_vehicle_units(sup_id, bill_id=bill_id)
        self._available_units = units
        for u in units:
            st_text = u.get("status", "")
            lbl = f"{u['chassis_no']} — {u['product_name']} [{st_text}]"
            self.unit_combo.addItem(lbl, u["id"])

        self._on_unit_changed()

    def _on_unit_changed(self):
        unit_id = self.unit_combo.currentData()
        if not unit_id:
            self.acc_target_card.setStyleSheet("background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 6px; padding: 8px 12px;")
            self.lbl_acc_target.setText("🎯 GL Credit Target: Account 1040 (Inventory / Merchandise) — General adjustment")
            self.lbl_acc_target.setStyleSheet("font-size: 11px; font-weight: 700; color: #166534;")
            return

        matching = next((u for u in self._available_units if u["id"] == unit_id), None)
        if matching and matching.get("status") == "sold":
            self.acc_target_card.setStyleSheet("background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px; padding: 8px 12px;")
            self.lbl_acc_target.setText("🎯 GL Credit Target: Account 5010 (Cost of Goods Sold) — Vehicle unit is already SOLD")
            self.lbl_acc_target.setStyleSheet("font-size: 11px; font-weight: 700; color: #1D4ED8;")
        else:
            self.acc_target_card.setStyleSheet("background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 6px; padding: 8px 12px;")
            self.lbl_acc_target.setText("🎯 GL Credit Target: Account 1040 (Inventory / Merchandise) — Vehicle unit is in stock")
            self.lbl_acc_target.setStyleSheet("font-size: 11px; font-weight: 700; color: #166534;")

    def _on_gst_combo_changed(self):
        val = self.gst_combo.currentData()
        if val == -1.0:
            new_rate, ok = QInputDialog.getDouble(self, "Custom GST Rate", "Enter GST percentage (%):", 5.0, 0.0, 1000.0, 2)
            if ok:
                new_rate = round(float(new_rate), 2)
                idx = self.gst_combo.findData(new_rate)
                self.gst_combo.blockSignals(True)
                if idx >= 0:
                    self.gst_combo.setCurrentIndex(idx)
                else:
                    ins = self.gst_combo.count() - 1
                    self.gst_combo.insertItem(ins, f"{new_rate:g} %", new_rate)
                    self.gst_combo.setCurrentIndex(ins)
                self.gst_combo.blockSignals(False)
            else:
                self.gst_combo.blockSignals(True)
                self.gst_combo.setCurrentIndex(0)
                self.gst_combo.blockSignals(False)
        self._recalculate()

    def _recalculate(self):
        taxable_r = self.spin_taxable.value()
        taxable_p = rupees_to_paise(taxable_r)

        tt = self.tax_type_combo.currentData()
        raw_gst = self.gst_combo.currentData()
        gst_rate = float(raw_gst) if (tt != "NONE" and raw_gst is not None and raw_gst >= 0) else 0.0

        if tt == "INTRA_STATE":
            half_rate = gst_rate / 2.0
            cgst_p = round(taxable_p * (half_rate / 100.0))
            sgst_p = round(taxable_p * (half_rate / 100.0))
            igst_p = 0
            gst_p = cgst_p + sgst_p
        elif tt == "INTER_STATE":
            cgst_p = 0
            sgst_p = 0
            igst_p = round(taxable_p * (gst_rate / 100.0))
            gst_p = igst_p
        else:
            gst_p = 0

        tot_adj_p = taxable_p + gst_p

        self.lbl_sum_taxable.setText(f"Taxable Value:\n{_fmt(taxable_r)}")
        self.lbl_sum_gst.setText(f"Reversed GST:\n{_fmt(gst_p / 100.0)}")
        self.lbl_sum_total.setText(f"Total Adjustment:\n{_fmt(tot_adj_p / 100.0)}")

        bill_id = self.bill_combo.currentData()
        if bill_id:
            bill_out = db.get_purchase_bill_outstanding(bill_id)
            alloc_bill = min(tot_adj_p, max(0, bill_out))
            adv_credit = max(0, tot_adj_p - alloc_bill)
        else:
            alloc_bill = 0
            adv_credit = tot_adj_p

        self.lbl_sum_split.setText(
            f"Payable Offset: {_fmt(alloc_bill / 100.0)}\nSupplier Credit: {_fmt(adv_credit / 100.0)}"
        )

    def _post_adjustment(self):
        self.btn_submit.setEnabled(False)
        try:
            sup_id = self.sup_combo.currentData()
            if not sup_id:
                raise ValueError("Please select a supplier.")

            reason = self.reason_edit.text().strip()
            if not reason:
                raise ValueError("Adjustment reason is mandatory.")

            taxable_r = self.spin_taxable.value()
            if taxable_r <= 0:
                raise ValueError("Taxable amount must be greater than zero.")

            adj_dict = {
                "supplier_id": sup_id,
                "purchase_bill_id": self.bill_combo.currentData(),
                "vehicle_unit_id": self.unit_combo.currentData(),
                "adjustment_date": self.date_edit.date().toString("yyyy-MM-dd"),
                "adjustment_type": self.type_combo.currentData(),
                "tax_type": self.tax_type_combo.currentData(),
                "taxable_amount_paise": rupees_to_paise(taxable_r),
                "gst_rate": self.gst_combo.currentData() if self.tax_type_combo.currentData() != "NONE" else 0.0,
                "reason": reason,
                "notes": self.notes_edit.text().strip()
            }

            res = db.post_supplier_adjustment(adj_dict)

            QMessageBox.information(
                self, "Supplier Adjustment Posted",
                f"Supplier Adjustment <b>{res['adjustment_no']}</b> posted successfully!\n\n"
                f"• Total Adjustment: {format_currency(res['total_adjustment_paise'], from_paise=True)}\n"
                f"• Credited Account: {res['credit_account_code']} ({res['credit_description']})\n"
                f"• Allocated to Bill (Dr 2010): {format_currency(res['allocated_bill_paise'], from_paise=True)}\n"
                f"• Supplier Credit Created (Dr 1050): {format_currency(res['supplier_credit_paise'], from_paise=True)}\n"
                f"• Journal Entry: JE #{res['journal_entry_id']}"
            )
            self.accept()

        except Exception as e:
            self.btn_submit.setEnabled(True)
            show_friendly_error(self, e, title="Failed to Post Supplier Adjustment")


class SupplierAdjustmentViewDialog(QDialog):
    """View and debit-note print dialog for a posted or cancelled supplier adjustment."""

    def __init__(self, parent=None, adjustment_id: int = None):
        super().__init__(parent)
        self.adjustment_id = adjustment_id
        self.adj_data = db.get_supplier_adjustment(adjustment_id)
        if not self.adj_data:
            raise ValueError(f"Supplier adjustment #{adjustment_id} not found.")

        self.setWindowTitle(f"Supplier Adjustment / Debit Note — {self.adj_data['adjustment_no']}")
        self.resize(750, 600)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # Header Info Card
        hdr_card = QFrame()
        hdr_card.setStyleSheet("background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px;")
        hl = QVBoxLayout(hdr_card)
        hl.setSpacing(8)

        r1 = QHBoxLayout()
        r_title = QLabel(f"Debit Note: {self.adj_data['adjustment_no']}")
        r_title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A;")
        r1.addWidget(r_title)
        r1.addStretch()

        st = self.adj_data["status"]
        if st == "POSTED":
            r1.addWidget(_badge("POSTED", "#D1FAE5", "#065F46"))
        else:
            r1.addWidget(_badge("CANCELLED", "#FEE2E2", "#991B1B"))
        hl.addLayout(r1)

        info_grid = QHBoxLayout()
        info_grid.setSpacing(20)

        c1 = QVBoxLayout()
        c1.addWidget(QLabel(f"<b>Supplier:</b> {self.adj_data['supplier_name']}"))
        c1.addWidget(QLabel(f"<b>GSTIN:</b> {self.adj_data.get('supplier_gstin') or 'N/A'}"))
        c1.addWidget(QLabel(f"<b>Date:</b> {self.adj_data['adjustment_date']}"))
        info_grid.addLayout(c1)

        c2 = QVBoxLayout()
        b_no = self.adj_data.get("bill_no") or "None (Standalone)"
        c2.addWidget(QLabel(f"<b>Bill Ref:</b> {b_no}"))
        chassis = self.adj_data.get("chassis_no") or "None (General)"
        c2.addWidget(QLabel(f"<b>Vehicle Unit:</b> {chassis}"))
        c2.addWidget(QLabel(f"<b>Adjustment Type:</b> {self.adj_data['adjustment_type']}"))
        info_grid.addLayout(c2)

        c3 = QVBoxLayout()
        je_no = self.adj_data.get("journal_entry_no") or f"#{self.adj_data.get('journal_entry_id')}"
        c3.addWidget(QLabel(f"<b>Journal Entry:</b> {je_no}"))
        if self.adj_data.get("reversal_entry_no"):
            c3.addWidget(QLabel(f"<b>Reversal JE:</b> {self.adj_data['reversal_entry_no']}"))
        c3.addWidget(QLabel(f"<b>Reason:</b> {self.adj_data.get('reason', '')}"))
        info_grid.addLayout(c3)

        hl.addLayout(info_grid)
        root.addWidget(hdr_card)

        # Financial Breakdown Table
        f_card = QFrame()
        f_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px;")
        fl = QVBoxLayout(f_card)
        fl.setSpacing(10)

        fl.addWidget(QLabel("Commercials & Credit Destination:"))

        taxable = self.adj_data["taxable_amount_paise"]
        cgst = self.adj_data.get("cgst_amount_paise", 0)
        sgst = self.adj_data.get("sgst_amount_paise", 0)
        igst = self.adj_data.get("igst_amount_paise", 0)
        tot_adj = self.adj_data["total_adjustment_paise"]
        b_offset = self.adj_data.get("allocated_bill_paise", 0)
        adv_cr = self.adj_data.get("supplier_credit_paise", 0)

        target_acc = "5010 (Cost of Goods Sold)" if self.adj_data.get("unit_status") == "sold" else "1040 (Inventory / Merchandise)"

        table_vals = [
            ("Taxable Adjustment Amount", format_currency(taxable, from_paise=True)),
            ("Reversed CGST / SGST / IGST", format_currency(cgst + sgst + igst, from_paise=True)),
            ("Total Commercial Debit Note", format_currency(tot_adj, from_paise=True)),
            ("Accounting Credit Relieved Account", target_acc),
            ("Allocated to Purchase Bill (Dr 2010)", format_currency(b_offset, from_paise=True)),
            ("Transferred to Supplier Advance (Dr 1050)", format_currency(adv_cr, from_paise=True)),
        ]

        table = QTableWidget(len(table_vals), 2)
        table.setHorizontalHeaderLabels(["Financial Component", "Amount / Account"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.verticalHeader().setVisible(False)
        table.setStyleSheet("border: 1px solid #E2E8F0; gridline-color: #F1F5F9;")

        for r, (k, v) in enumerate(table_vals):
            table.setItem(r, 0, QTableWidgetItem(k))
            it_v = QTableWidgetItem(v)
            it_v.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            table.setItem(r, 1, it_v)

        fl.addWidget(table)
        root.addWidget(f_card, 1)

        # Action Buttons
        b_row = QHBoxLayout()
        b_row.addStretch()

        if self.adj_data["status"] == "POSTED":
            btn_cancel = QPushButton("✕ Cancel / Reverse Adjustment")
            btn_cancel.setStyleSheet("padding: 8px 16px; background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; border-radius: 6px; font-weight: 700;")
            btn_cancel.clicked.connect(self._cancel_adjustment)
            b_row.addWidget(btn_cancel)

        btn_pdf = QPushButton("📄 Export Debit Note PDF")
        btn_pdf.setStyleSheet("padding: 8px 16px; background: #0284C7; color: white; border: none; border-radius: 6px; font-weight: 700;")
        btn_pdf.clicked.connect(self._export_pdf)
        b_row.addWidget(btn_pdf)

        btn_close = QPushButton("Close")
        btn_close.setStyleSheet("padding: 8px 16px; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600; background: white;")
        btn_close.clicked.connect(self.accept)
        b_row.addWidget(btn_close)

        root.addLayout(b_row)

    def _cancel_adjustment(self):
        reply = QMessageBox.question(
            self, "Confirm Reversal",
            f"Are you sure you want to cancel Supplier Adjustment {self.adj_data['adjustment_no']}?\n\n"
            "This will reverse the double-entry journal entry.\n"
            "Blocked if created supplier credit was already utilised on other bills or refunded.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        reason, ok = QLineEdit.getText(self, "Cancellation Reason", "Enter cancellation reason (mandatory):")
        if not ok or not reason.strip():
            QMessageBox.warning(self, "Reason Required", "Cancellation reason is mandatory.")
            return

        try:
            res = db.cancel_supplier_adjustment(self.adjustment_id, reason=reason.strip())
            QMessageBox.information(
                self, "Adjustment Cancelled",
                f"Supplier Adjustment {self.adj_data['adjustment_no']} has been cancelled and reversed successfully.\n\n"
                f"• Reversal Journal Entry: JE #{res['reversal_entry_id']}"
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, e, title="Failed to Cancel Adjustment")

    def _export_pdf(self):
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Save Debit Note PDF",
            f"Debit_Note_{self.adj_data['adjustment_no'].replace('/', '_')}.pdf",
            "PDF Files (*.pdf)"
        )
        if not out_path:
            return
        try:
            generate_supplier_adjustment_pdf(self.adjustment_id, out_path)
            QMessageBox.information(self, "PDF Generated", f"Debit Note exported successfully to:\n{out_path}")
        except Exception as e:
            show_friendly_error(self, e, title="PDF Export Failed")


def generate_supplier_adjustment_pdf(adjustment_id: int, output_path: str):
    """Generates professional A4 Commercial Debit Note PDF using ReportLab."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    adj = db.get_supplier_adjustment(adjustment_id)
    if not adj:
        raise ValueError(f"Supplier adjustment #{adjustment_id} not found.")

    doc = SimpleDocTemplate(
        output_path, pagesize=A4,
        rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DNTitle", parent=styles["Heading1"], fontSize=18, leading=22,
        textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold"
    )
    normal_style = ParagraphStyle(
        "NormalSmall", parent=styles["Normal"], fontSize=9, leading=13,
        textColor=colors.HexColor("#334155")
    )
    bold_style = ParagraphStyle(
        "BoldSmall", parent=styles["Normal"], fontSize=9, leading=13,
        textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold"
    )

    elements = []

    # Company Header
    company = db.get_company_settings()
    comp_name = company.get("company_name", "FALCON EV SHOWROOM")
    comp_gstin = company.get("gstin", "")

    header_data = [
        [
            Paragraph(f"<b>{comp_name}</b><br/>EV Showroom & Commercial Operations<br/>GSTIN: {comp_gstin}", normal_style),
            Paragraph(f"<b>COMMERCIAL DEBIT NOTE</b><br/><b>Adjustment No:</b> {adj['adjustment_no']}<br/><b>Date:</b> {adj['adjustment_date']}<br/><b>Status:</b> {adj['status']}", normal_style)
        ]
    ]
    t_hdr = Table(header_data, colWidths=[300, 220])
    t_hdr.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('ALIGN', (1,0), (1,0), 'RIGHT'),
    ]))
    elements.append(t_hdr)
    elements.append(Spacer(1, 10))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#D97706"), spaceAfter=12))

    # Details
    b_no = adj.get("bill_no") or "None (Standalone)"
    chassis = adj.get("chassis_no") or "None (General)"
    sup_data = [
        [
            Paragraph(f"<b>To Supplier:</b><br/>{adj['supplier_name']}<br/>GSTIN: {adj.get('supplier_gstin') or 'N/A'}", normal_style),
            Paragraph(f"<b>Adjustment Type:</b> {adj['adjustment_type']}<br/><b>Source Bill:</b> {b_no}<br/><b>Vehicle Unit:</b> {chassis}<br/><b>Reason:</b> {adj.get('reason', '')}", normal_style)
        ]
    ]
    t_sd = Table(sup_data, colWidths=[260, 260])
    t_sd.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F8FAFC")),
        ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#CBD5E1")),
        ('PADDING', (0,0), (-1,-1), 8),
    ]))
    elements.append(t_sd)
    elements.append(Spacer(1, 14))

    # Financial Summary Table
    taxable = adj["taxable_amount_paise"] / 100.0
    cgst = adj.get("cgst_amount_paise", 0) / 100.0
    sgst = adj.get("sgst_amount_paise", 0) / 100.0
    igst = adj.get("igst_amount_paise", 0) / 100.0
    tot_adj = adj["total_adjustment_paise"] / 100.0

    sum_rows = [
        [Paragraph("<b>Component</b>", bold_style), Paragraph("<b>Details / Basis</b>", bold_style), Paragraph("<b>Amount (₹)</b>", bold_style)],
        [Paragraph("Taxable Adjustment Value", normal_style), Paragraph(f"Base commercial value ({adj['adjustment_type']})", normal_style), Paragraph(_fmt(taxable), normal_style)],
        [Paragraph("CGST Reversal", normal_style), Paragraph(f"Tax Type: {adj['tax_type']}", normal_style), Paragraph(_fmt(cgst), normal_style)],
        [Paragraph("SGST Reversal", normal_style), Paragraph(f"Tax Type: {adj['tax_type']}", normal_style), Paragraph(_fmt(sgst), normal_style)],
        [Paragraph("IGST Reversal", normal_style), Paragraph(f"Tax Type: {adj['tax_type']}", normal_style), Paragraph(_fmt(igst), normal_style)],
        [Paragraph("<b>Total Debit Note Value</b>", bold_style), Paragraph("Statutory amount to debit supplier account", normal_style), Paragraph(f"<b>{_fmt(tot_adj)}</b>", bold_style)],
        [Paragraph("• Offset Against Bill Outstanding", normal_style), Paragraph("Account 2010 (Supplier Accounts Payable)", normal_style), Paragraph(_fmt(adj.get('allocated_bill_paise',0)/100.0), normal_style)],
        [Paragraph("• Transferred to Supplier Advance", normal_style), Paragraph("Account 1050 (Supplier Advances)", normal_style), Paragraph(_fmt(adj.get('supplier_credit_paise',0)/100.0), normal_style)],
    ]
    t_sum = Table(sum_rows, colWidths=[180, 220, 120])
    t_sum.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#F1F5F9")),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('ALIGN', (2,0), (2,-1), 'RIGHT'),
        ('BACKGROUND', (0,5), (-1,5), colors.HexColor("#FEF3C7")),
        ('PADDING', (0,0), (-1,-1), 5),
    ]))
    elements.append(t_sum)
    elements.append(Spacer(1, 30))

    # Signatures
    sig_data = [
        [
            Paragraph("____________________________<br/><b>Prepared By</b>", normal_style),
            Paragraph("____________________________<br/><b>Authorized Signatory</b><br/>For " + comp_name, normal_style)
        ]
    ]
    t_sig = Table(sig_data, colWidths=[260, 260])
    t_sig.setStyle(TableStyle([
        ('ALIGN', (1,0), (1,0), 'RIGHT'),
    ]))
    elements.append(t_sig)

    doc.build(elements)


class SupplierAdjustmentsPage(QWidget):
    """Main register view for Supplier Adjustments & Debit Notes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()
        self.refresh()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # ── Header & Action Bar ──────────────────────────────────────────────
        hdr_box = QHBoxLayout()

        v_t = QVBoxLayout()
        v_t.setSpacing(2)
        title = QLabel("Supplier Adjustments & Commercial Debit Notes")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record price differences, rate corrections, volume rebates, and post-invoice discounts.")
        sub.setStyleSheet("font-size: 12px; color: #64748B;")
        v_t.addWidget(title)
        v_t.addWidget(sub)
        hdr_box.addLayout(v_t)
        hdr_box.addStretch()

        self.btn_export_csv = QPushButton("Export CSV")
        self.btn_export_csv.setStyleSheet("background: white; border: 1px solid #CBD5E1; border-radius: 6px; padding: 7px 14px; font-weight: 600; font-size: 12px;")
        self.btn_export_csv.clicked.connect(self._export_csv)
        hdr_box.addWidget(self.btn_export_csv)

        self.btn_new = QPushButton("+ New Adjustment")
        self.btn_new.setStyleSheet("background: #D97706; color: white; border: none; border-radius: 6px; padding: 7px 18px; font-weight: 800; font-size: 13px;")
        self.btn_new.clicked.connect(self._open_new_adjustment)
        hdr_box.addWidget(self.btn_new)

        root.addLayout(hdr_box)

        # ── KPI Cards ────────────────────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        self.card_total = self._create_kpi_card("Total Adjustments (FY)", "0", "#D97706", "#FEF3C7")
        self.card_value = self._create_kpi_card("Total Adjustment Value", "₹ 0.00", "#DC2626", "#FEE2E2")
        self.card_price_diff = self._create_kpi_card("Price Differences", "0", "#0284C7", "#E0F2FE")
        self.card_unutilised = self._create_kpi_card("Unutilised Supplier Credit", "₹ 0.00", "#059669", "#D1FAE5")

        kpi_row.addWidget(self.card_total)
        kpi_row.addWidget(self.card_value)
        kpi_row.addWidget(self.card_price_diff)
        kpi_row.addWidget(self.card_unutilised)
        root.addLayout(kpi_row)

        # ── Filter Bar ───────────────────────────────────────────────────────
        flt_card = QFrame()
        flt_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px 12px;")
        fl = QHBoxLayout(flt_card)
        fl.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 Search Adjustment No, Supplier, Reason, Bill...")
        self.search_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.search_edit.textChanged.connect(self._apply_filters)
        fl.addWidget(self.search_edit, 3)

        self.sup_filter = QComboBox()
        self.sup_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.sup_filter.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.sup_filter, 2)

        self.type_filter = QComboBox()
        self.type_filter.addItem("All Types", None)
        for label, val in ADJUSTMENT_TYPES:
            self.type_filter.addItem(label, val)
        self.type_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.type_filter, 2)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", None)
        self.status_filter.addItem("POSTED", "POSTED")
        self.status_filter.addItem("CANCELLED", "CANCELLED")
        self.status_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.status_filter, 1)

        btn_reset = QPushButton("Reset Filters")
        btn_reset.setStyleSheet("padding: 6px 12px; border: 1px solid #CBD5E1; border-radius: 6px; background: #F8FAFC;")
        btn_reset.clicked.connect(self._reset_filters)
        fl.addWidget(btn_reset)

        root.addWidget(flt_card)

        # ── Register Table ───────────────────────────────────────────────────
        self.table = QTableWidget(0, 11)
        self.table.setProperty("_dyn_custom", True)
        self.table.setHorizontalHeaderLabels([
            "Adj No", "Date", "Supplier", "Type", "Source Bill / Unit",
            "Taxable (₹)", "GST (₹)", "Total (₹)", "Bill Offset (₹)", "Adv Credit (₹)", "Status"
        ])
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)

        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setMinimumSectionSize(38)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.doubleClicked.connect(self._on_row_double_clicked)
        self.table.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1px solid #CBD5E1; border-radius: 6px;
                gridline-color: #F1F5F9; font-size: 12px;
            }
            QTableWidget::item {
                padding: 6px 8px; border-bottom: 1px solid #F1F5F9; color: #0F172A;
            }
            QHeaderView::section {
                background: #F8FAFC; color: #475569; font-weight: 700; font-size: 11px;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 8px 6px;
            }
        """)
        for c in (3, 10):
            if self.table.horizontalHeaderItem(c) is not None:
                self.table.horizontalHeaderItem(c).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        for c in range(5, 10):
            if self.table.horizontalHeaderItem(c) is not None:
                self.table.horizontalHeaderItem(c).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.table, 1)

        self._all_records = []

    def _create_kpi_card(self, title: str, initial_val: str, accent_color: str, bg_color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"background: #FFFFFF; border: 1px solid #E2E8F0; border-left: 4px solid {accent_color}; border-radius: 6px; padding: 10px 14px;")
        l = QVBoxLayout(card)
        l.setSpacing(4)
        t = QLabel(title)
        t.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B;")
        v = QLabel(initial_val)
        v.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A;")
        l.addWidget(t)
        l.addWidget(v)
        card.lbl_val = v
        return card

    def refresh(self):
        # Refresh KPI cards
        kpis = db.get_supplier_adjustments_kpis()
        self.card_total.lbl_val.setText(str(kpis.get("total_adjustments", 0)))
        self.card_value.lbl_val.setText(format_currency(kpis.get("total_adjustment_val_paise", 0), from_paise=True))
        self.card_price_diff.lbl_val.setText(str(kpis.get("price_difference_count", 0)))
        self.card_unutilised.lbl_val.setText(format_currency(kpis.get("unutilised_credit_paise", 0), from_paise=True))

        # Refresh Suppliers Combo
        cur_sup = self.sup_filter.currentData()
        self.sup_filter.blockSignals(True)
        self.sup_filter.clear()
        self.sup_filter.addItem("All Suppliers", None)
        for s in db.get_suppliers():
            self.sup_filter.addItem(f"{s['name']}", s["id"])
        idx = self.sup_filter.findData(cur_sup)
        if idx >= 0:
            self.sup_filter.setCurrentIndex(idx)
        self.sup_filter.blockSignals(False)

        # Load adjustments
        self._all_records = db.get_supplier_adjustments()
        self._apply_filters()

    def _apply_filters(self):
        txt = self.search_edit.text().strip().lower()
        sup_id = self.sup_filter.currentData()
        adj_type = self.type_filter.currentData()
        st = self.status_filter.currentData()

        filtered = []
        for r in self._all_records:
            if sup_id and r["supplier_id"] != sup_id:
                continue
            if adj_type and r["adjustment_type"] != adj_type:
                continue
            if st and r["status"] != st:
                continue
            if txt:
                s_hay = f"{r.get('adjustment_no','')} {r.get('bill_no','')} {r.get('supplier_name','')} {r.get('reason','')} {r.get('chassis_no','')}".lower()
                if txt not in s_hay:
                    continue
            filtered.append(r)

        self._populate_table(filtered)

    def _populate_table(self, records: list):
        self.table.setRowCount(len(records))
        for r_idx, r in enumerate(records):
            # 0: Adj No
            it_no = QTableWidgetItem(r["adjustment_no"])
            it_no.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_no.setData(Qt.ItemDataRole.UserRole, r["id"])
            self.table.setItem(r_idx, 0, it_no)

            # 1: Date
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["adjustment_date"]))

            # 2: Supplier
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["supplier_name"]))

            # 3: Type
            t_wrap = QWidget()
            t_wrap.setStyleSheet("background: transparent; border: none;")
            tw_lay = QHBoxLayout(t_wrap)
            tw_lay.setContentsMargins(4, 4, 4, 4)
            tw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tw_lay.addWidget(_badge(r["adjustment_type"], "#FEF3C7", "#92400E"))
            self.table.setCellWidget(r_idx, 3, t_wrap)

            # 4: Source Bill / Unit
            src_str = r.get("bill_no") or "Standalone"
            if r.get("chassis_no"):
                src_str += f" | {r['chassis_no']}"
            self.table.setItem(r_idx, 4, QTableWidgetItem(src_str))

            # 5: Taxable
            it_tax = QTableWidgetItem(_fmt(r["taxable_amount_paise"] / 100.0))
            it_tax.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 5, it_tax)

            # 6: GST
            gst_tot = (r.get("cgst_amount_paise", 0) + r.get("sgst_amount_paise", 0) + r.get("igst_amount_paise", 0)) / 100.0
            it_gst = QTableWidgetItem(_fmt(gst_tot))
            it_gst.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 6, it_gst)

            # 7: Total
            it_tot = QTableWidgetItem(_fmt(r["total_adjustment_paise"] / 100.0))
            it_tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_tot.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(r_idx, 7, it_tot)

            # 8: Bill Offset
            it_bo = QTableWidgetItem(_fmt(r.get("allocated_bill_paise", 0) / 100.0))
            it_bo.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 8, it_bo)

            # 9: Adv Credit
            it_adv = QTableWidgetItem(_fmt(r.get("supplier_credit_paise", 0) / 100.0))
            it_adv.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_adv.setForeground(QColor("#059669") if r.get("supplier_credit_paise", 0) > 0 else QColor("#475569"))
            self.table.setItem(r_idx, 9, it_adv)

            # 10: Status
            st = r["status"]
            st_wrap = QWidget()
            st_wrap.setStyleSheet("background: transparent; border: none;")
            sw_lay = QHBoxLayout(st_wrap)
            sw_lay.setContentsMargins(4, 4, 4, 4)
            sw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if st == "POSTED":
                sw_lay.addWidget(_badge("POSTED", "#D1FAE5", "#065F46"))
            else:
                sw_lay.addWidget(_badge("CANCELLED", "#FEE2E2", "#991B1B"))
            self.table.setCellWidget(r_idx, 10, st_wrap)

        self._fit_table_dynamically()

    def _fit_table_dynamically(self):
        """Dynamically fit columns to fill viewport with balanced widths, unclipped badges, and dynamic row heights."""
        col_count = self.table.columnCount()
        if col_count == 0:
            return
        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(False)
        for c in range(col_count):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self.table.resizeColumnsToContents()

        # Respect inner badge text width + padding for Type (col 3) & Status (col 10)
        badge_w = [0] * col_count
        for r in range(self.table.rowCount()):
            for c in (3, 10):
                cw = self.table.cellWidget(r, c)
                if cw is not None:
                    inner = cw.findChild(QLabel)
                    fm_w = (inner.fontMetrics().horizontalAdvance(inner.text()) + 34) if inner is not None else 0
                    badge_w[c] = max(badge_w[c], cw.sizeHint().width() + 12, fm_w)

        hdr_mins = [
            max(
                hdr.sectionSizeHint(c) + 4,
                badge_w[c],
                150 if c == 2 else (106 if c == 10 else 64),
            )
            for c in range(col_count)
        ]
        min_widths = [max(self.table.columnWidth(c), hdr_mins[c]) for c in range(col_count)]
        vw = self.table.viewport().width()
        if vw > 0:
            tot_min = sum(min_widths)
            # Wrap Supplier (2) & Source Bill/Unit (4) cleanly inside viewport if total exceeds vw
            for wrap_col in (2, 4):
                if tot_min > vw and min_widths[wrap_col] > hdr_mins[wrap_col]:
                    other_sum = tot_min - min_widths[wrap_col]
                    min_widths[wrap_col] = max(hdr_mins[wrap_col], vw - other_sum)
                    tot_min = sum(min_widths)
            if tot_min < vw:
                extra = vw - tot_min
                weights = [max(1, w * (2 if c in (2, 4) else 1)) for c, w in enumerate(min_widths)]
                tot_w = sum(weights)
                distributed = [int(extra * w / tot_w) for w in weights]
                rem = extra - sum(distributed)
                if rem > 0:
                    distributed[2] += rem
                for c, (mw, add) in enumerate(zip(min_widths, distributed)):
                    self.table.setColumnWidth(c, mw + add)
            else:
                for c, mw in enumerate(min_widths):
                    self.table.setColumnWidth(c, mw)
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

    def _reset_filters(self):
        self.search_edit.clear()
        self.sup_filter.setCurrentIndex(0)
        self.type_filter.setCurrentIndex(0)
        self.status_filter.setCurrentIndex(0)
        self._apply_filters()

    def _open_new_adjustment(self):
        dlg = SupplierAdjustmentDialog(parent=self)
        if dlg.exec():
            self.refresh()

    def _on_row_double_clicked(self, index):
        row = index.row()
        it_no = self.table.item(row, 0)
        if not it_no:
            return
        adj_id = it_no.data(Qt.ItemDataRole.UserRole)
        dlg = SupplierAdjustmentViewDialog(parent=self, adjustment_id=adj_id)
        if dlg.exec():
            self.refresh()

    def _export_csv(self):
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Supplier Adjustments CSV", "Supplier_Adjustments.csv", "CSV Files (*.csv)"
        )
        if not out_path:
            return
        try:
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Adjustment No", "Date", "Supplier", "Type", "Source Bill", "Vehicle Unit",
                    "Tax Type", "Taxable (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)",
                    "Total Adjustment (₹)", "Bill Offset (₹)", "Supplier Credit (₹)",
                    "Status", "Reason"
                ])
                for r in self._all_records:
                    writer.writerow([
                        r["adjustment_no"], r["adjustment_date"], r["supplier_name"], r["adjustment_type"],
                        r.get("bill_no", ""), r.get("chassis_no", ""), r["tax_type"],
                        f"{r['taxable_amount_paise']/100.0:.2f}",
                        f"{r.get('cgst_amount_paise',0)/100.0:.2f}",
                        f"{r.get('sgst_amount_paise',0)/100.0:.2f}",
                        f"{r.get('igst_amount_paise',0)/100.0:.2f}",
                        f"{r['total_adjustment_paise']/100.0:.2f}",
                        f"{r.get('allocated_bill_paise',0)/100.0:.2f}",
                        f"{r.get('supplier_credit_paise',0)/100.0:.2f}",
                        r["status"], r.get("reason", "")
                    ])
            QMessageBox.information(self, "Export Successful", f"Exported {len(self._all_records)} adjustments to:\n{out_path}")
        except Exception as e:
            show_friendly_error(self, e, title="CSV Export Failed")
