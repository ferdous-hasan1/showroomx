"""
pages/purchase_returns.py — Purchase Returns & Debit Notes for Falcon EV Showroom
Allows issuing statutory purchase returns against posted purchase bills, selecting
physical EV units (in_stock, damaged, demo), tracking unrecovered freight losses,
splitting credit between bill payable offset (Dr 2010) and supplier advance credit (Dr 1050),
and maintaining stock invariants.
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QAbstractItemView, QTextEdit, QDoubleSpinBox, QDateEdit,
    QFileDialog, QScrollArea, QSplitter, QCheckBox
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


class SelectReturnUnitsDialog(QDialog):
    """Sub-modal for selecting specific vehicle units to return."""

    def __init__(self, parent=None, product_name: str = "", needed_qty: int = 1,
                 available_units: list = None, selected_unit_ids: list = None):
        super().__init__(parent)
        self.product_name = product_name
        self.needed_qty = needed_qty
        self.available_units = available_units or []
        self.selected_unit_ids = set(selected_unit_ids or [])
        self.final_selected_units = []

        self.setWindowTitle(f"Select Vehicle Units to Return — {product_name}")
        self.setFixedWidth(700)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        title = QLabel(f"Select {self.needed_qty} Unit(s) for {self.product_name}")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Only units in 'in_stock', 'damaged', or 'demo' status may be returned.")
        sub.setStyleSheet("font-size: 12px; color: #64748B;")
        root.addWidget(title)
        root.addWidget(sub)

        self.lbl_count = QLabel(f"Selected: {len(self.selected_unit_ids)} / {self.needed_qty}")
        self.lbl_count.setStyleSheet("font-size: 12px; font-weight: 700; color: #059669;")
        root.addWidget(self.lbl_count)

        self.table = QTableWidget(len(self.available_units), 6)
        self.table.setHorizontalHeaderLabels(["Select", "Chassis No", "Motor No", "Battery No", "Colour", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet("border: 1px solid #E2E8F0; gridline-color: #F1F5F9;")

        for r, u in enumerate(self.available_units):
            chk = QCheckBox()
            chk.setChecked(u["id"] in self.selected_unit_ids)
            chk.toggled.connect(self._update_selection)
            self.table.setCellWidget(r, 0, chk)

            self.table.setItem(r, 1, QTableWidgetItem(u.get("chassis_no", "")))
            self.table.setItem(r, 2, QTableWidgetItem(u.get("motor_no", "")))
            self.table.setItem(r, 3, QTableWidgetItem(u.get("battery_no", "")))
            self.table.setItem(r, 4, QTableWidgetItem(u.get("colour", "")))

            st = u.get("status", "")
            if st == "in_stock":
                badge = _badge("In Stock", "#D1FAE5", "#065F46")
            elif st == "damaged":
                badge = _badge("Damaged", "#FEE2E2", "#991B1B")
            elif st == "demo":
                badge = _badge("Demo", "#FEF3C7", "#92400E")
            else:
                badge = _badge(st, "#E2E8F0", "#475569")
            self.table.setCellWidget(r, 5, badge)

        root.addWidget(self.table)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("padding: 8px 16px; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600;")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        self.btn_confirm = QPushButton(f"Confirm Selection ({self.needed_qty})")
        self.btn_confirm.setStyleSheet("padding: 8px 18px; background: #059669; color: white; border: none; border-radius: 6px; font-weight: 700;")
        self.btn_confirm.clicked.connect(self._confirm)
        btn_row.addWidget(self.btn_confirm)
        root.addLayout(btn_row)

        self._update_selection()

    def _update_selection(self):
        sel = []
        for r in range(self.table.rowCount()):
            chk = self.table.cellWidget(r, 0)
            if chk and chk.isChecked():
                sel.append(self.available_units[r])
        self.lbl_count.setText(f"Selected: {len(sel)} / {self.needed_qty}")
        if len(sel) == self.needed_qty:
            self.lbl_count.setStyleSheet("font-size: 12px; font-weight: 700; color: #059669;")
            self.btn_confirm.setEnabled(True)
        else:
            self.lbl_count.setStyleSheet("font-size: 12px; font-weight: 700; color: #DC2626;")
            self.btn_confirm.setEnabled(False)

    def _confirm(self):
        sel = []
        for r in range(self.table.rowCount()):
            chk = self.table.cellWidget(r, 0)
            if chk and chk.isChecked():
                sel.append(self.available_units[r])
        if len(sel) != self.needed_qty:
            QMessageBox.warning(self, "Invalid Selection", f"Please select exactly {self.needed_qty} unit(s). Currently selected: {len(sel)}.")
            return
        self.final_selected_units = sel
        self.accept()


class PurchaseReturnDialog(QDialog):
    """Creation dialog for a statutory Purchase Return against a posted purchase bill."""

    def __init__(self, parent=None, pre_bill_id: int = None):
        super().__init__(parent)
        self._pre_bill_id = pre_bill_id
        self._loaded_bill = None
        self._bill_items = []
        self._selected_serials = {}  # bill_item_id -> list of vehicle_unit dicts

        self.setWindowTitle("New Purchase Return (Debit Note)")
        self.resize(950, 750)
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
        top_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        tl = QVBoxLayout(top_card)
        tl.setSpacing(10)

        r1 = QHBoxLayout()
        title = QLabel("New Purchase Return")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        r1.addWidget(title)
        r1.addStretch()

        self.lbl_fy_badge = _badge("FY 2026-27", "#E0F2FE", "#0369A1")
        r1.addWidget(self.lbl_fy_badge)
        tl.addLayout(r1)

        # Form selectors: Supplier, Bill, Return Date
        f_row = QHBoxLayout()
        f_row.setSpacing(14)

        # Supplier
        v_s = QVBoxLayout()
        v_s.setSpacing(4)
        v_s.addWidget(QLabel("Supplier *"))
        self.sup_combo = QComboBox()
        self.sup_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.sup_combo.currentIndexChanged.connect(self._on_supplier_changed)
        v_s.addWidget(self.sup_combo)
        f_row.addLayout(v_s, 2)

        # Bill
        v_b = QVBoxLayout()
        v_b.setSpacing(4)
        v_b.addWidget(QLabel("Select Posted Purchase Bill *"))
        self.bill_combo = QComboBox()
        self.bill_combo.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.bill_combo.currentIndexChanged.connect(self._on_bill_changed)
        v_b.addWidget(self.bill_combo)
        f_row.addLayout(v_b, 2)

        # Return Date
        v_d = QVBoxLayout()
        v_d.setSpacing(4)
        v_d.addWidget(QLabel("Return Date *"))
        self.date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="dd-MM-yyyy")
        v_d.addWidget(self.date_edit)
        f_row.addLayout(v_d, 1)

        tl.addLayout(f_row)

        self.lbl_bill_info = QLabel("Select a supplier and bill to load returnable items.")
        self.lbl_bill_info.setStyleSheet("font-size: 11px; color: #64748B; padding-top: 4px;")
        tl.addWidget(self.lbl_bill_info)

        root.addWidget(top_card)

        # Items Table Card
        items_card = QFrame()
        items_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        il = QVBoxLayout(items_card)
        il.setSpacing(8)

        i_title = QLabel("Bill Line Items to Return")
        i_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        il.addWidget(i_title)

        self.table_items = QTableWidget(0, 9)
        self.table_items.setHorizontalHeaderLabels([
            "Product / Description", "Avail Qty", "Return Qty", "Serial Units",
            "Unit Rate (₹)", "Taxable (₹)", "GST (₹)", "Freight Loss (₹)", "Total Credit (₹)"
        ])
        self.table_items.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table_items.setColumnWidth(0, 200)
        for c in range(1, 9):
            self.table_items.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table_items.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table_items.verticalHeader().setVisible(False)
        self.table_items.setStyleSheet("border: 1px solid #E2E8F0; gridline-color: #F1F5F9;")
        il.addWidget(self.table_items)

        root.addWidget(items_card, 1)

        # Reason & Notes Frame
        rn_frame = QFrame()
        rn_frame.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px;")
        rnl = QHBoxLayout(rn_frame)
        rnl.setSpacing(12)

        v_r = QVBoxLayout()
        v_r.setSpacing(4)
        v_r.addWidget(QLabel("Return Reason * (Statutory Debit Note Requirement)"))
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("e.g. Factory transit damage, wrong variant delivered, defective batch...")
        self.reason_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        v_r.addWidget(self.reason_edit)
        rnl.addLayout(v_r, 2)

        v_n = QVBoxLayout()
        v_n.setSpacing(4)
        v_n.addWidget(QLabel("Internal Notes (Optional)"))
        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Additional logistics or vendor RMA references...")
        self.notes_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        v_n.addWidget(self.notes_edit)
        rnl.addLayout(v_n, 1)

        root.addWidget(rn_frame)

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

        self.lbl_sum_freight = QLabel("Freight Loss (5060):\n₹ 0.00")
        self.lbl_sum_freight.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_freight.setStyleSheet("font-weight: 700; font-size: 11px; color: #DC2626;")

        self.lbl_sum_credit = QLabel("Total Return Credit:\n₹ 0.00")
        self.lbl_sum_credit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_credit.setStyleSheet("font-weight: 800; font-size: 13px; color: #0F172A;")

        self.lbl_sum_split = QLabel("Payable Offset: ₹ 0.00\nSupplier Credit: ₹ 0.00")
        self.lbl_sum_split.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_sum_split.setStyleSheet("font-weight: 700; font-size: 11px; color: #059669;")

        sl.addWidget(self.lbl_sum_taxable)
        sl.addWidget(self.lbl_sum_gst)
        sl.addWidget(self.lbl_sum_freight)
        sl.addWidget(self.lbl_sum_credit)
        sl.addWidget(self.lbl_sum_split)
        sl.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("padding: 8px 16px; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600; background: white;")
        btn_cancel.clicked.connect(self.reject)
        sl.addWidget(btn_cancel)

        self.btn_submit = QPushButton("✓ Post Purchase Return")
        self.btn_submit.setStyleSheet("padding: 8px 22px; background: #DC2626; color: white; border: none; border-radius: 6px; font-weight: 800; font-size: 13px;")
        self.btn_submit.clicked.connect(self._post_return)
        sl.addWidget(self.btn_submit)

        root.addWidget(sum_card)

    def _load_suppliers(self):
        self.sup_combo.clear()
        self.sup_combo.addItem("Select Supplier...", None)
        sups = db.get_suppliers()
        for s in sups:
            self.sup_combo.addItem(f"{s['name']} ({s.get('code', '')})", s["id"])

        if self._pre_bill_id:
            b = db.get_purchase_bill(self._pre_bill_id)
            if b:
                idx = self.sup_combo.findData(b["supplier_id"])
                if idx >= 0:
                    self.sup_combo.setCurrentIndex(idx)

    def _on_supplier_changed(self):
        sup_id = self.sup_combo.currentData()
        self.bill_combo.clear()
        self.bill_combo.addItem("Select Posted Bill...", None)
        self.table_items.setRowCount(0)
        self._bill_items = []
        self._selected_serials = {}

        if not sup_id:
            self.lbl_bill_info.setText("Select a supplier to load bills.")
            return

        # Fetch posted bills for supplier
        bills = db.get_purchase_bills({"supplier_id": sup_id, "status": "POSTED"})
        for b in bills:
            out_rupees = float(b.get("outstanding_paise", 0) or 0) / 100.0
            tot_rupees = float(b.get("grand_total_paise", 0) or 0) / 100.0
            self.bill_combo.addItem(
                f"{b['bill_no']} — Inv {b['supplier_invoice_no']} (Total: {_fmt(tot_rupees)} | Out: {_fmt(out_rupees)})",
                b["id"]
            )

        if self._pre_bill_id:
            idx = self.bill_combo.findData(self._pre_bill_id)
            if idx >= 0:
                self.bill_combo.setCurrentIndex(idx)

    def _on_bill_changed(self):
        bill_id = self.bill_combo.currentData()
        self.table_items.setRowCount(0)
        self._bill_items = []
        self._selected_serials = {}

        if not bill_id:
            self.lbl_bill_info.setText("Select a posted purchase bill.")
            self._recalculate()
            return

        self._loaded_bill = db.get_purchase_bill(bill_id)
        if not self._loaded_bill:
            return

        out_paise = db.get_purchase_bill_outstanding(bill_id)
        tot_paise = self._loaded_bill["grand_total_paise"]
        self.lbl_bill_info.setText(
            f"Bill: <b>{self._loaded_bill['bill_no']}</b> | Date: {self._loaded_bill['invoice_date']} | "
            f"Tax Type: <b>{self._loaded_bill['tax_type']}</b> | Total: <b>{format_currency(tot_paise, from_paise=True)}</b> | "
            f"Outstanding: <b>{format_currency(out_paise, from_paise=True)}</b>"
        )

        self._bill_items = db.get_bill_returnable_items(bill_id)
        self.table_items.setRowCount(len(self._bill_items))

        for r, it in enumerate(self._bill_items):
            # 0: Product Name
            p_desc = f"{it['product_name']}"
            if it.get("sku"):
                p_desc += f" ({it['sku']})"
            it_prod = QTableWidgetItem(p_desc)
            it_prod.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            self.table_items.setItem(r, 0, it_prod)

            # 1: Avail Qty
            avail_q = it["returnable_qty"]
            it_avail = QTableWidgetItem(f"{avail_q:g}")
            it_avail.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table_items.setItem(r, 1, it_avail)

            # 2: Return Qty Spinbox
            spin_qty = QDoubleSpinBox()
            spin_qty.setRange(0.0, avail_q)
            if it["is_scooter"]:
                spin_qty.setDecimals(0)
                spin_qty.setSingleStep(1.0)
            else:
                spin_qty.setDecimals(2)
                spin_qty.setSingleStep(1.0)
            spin_qty.setValue(0.0)
            spin_qty.setStyleSheet("padding: 4px; border: 1px solid #CBD5E1; border-radius: 4px; font-weight: 700; color: #DC2626;")
            spin_qty.valueChanged.connect(lambda _, row=r: self._on_qty_changed(row))
            self.table_items.setCellWidget(r, 2, spin_qty)

            # 3: Serial Units Button (if scooter)
            if it["is_scooter"]:
                btn_ser = QPushButton("Select Units (0)")
                btn_ser.setEnabled(False)
                btn_ser.setStyleSheet("padding: 3px 8px; font-size: 11px; font-weight: 700; background: #E0E7FF; color: #3730A3; border: 1px solid #C7D2FE; border-radius: 4px;")
                btn_ser.clicked.connect(lambda _, row=r: self._open_serial_picker(row))
                self.table_items.setCellWidget(r, 3, btn_ser)
            else:
                it_na = QTableWidgetItem("N/A (Parts)")
                it_na.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_na.setForeground(QColor("#94A3B8"))
                self.table_items.setItem(r, 3, it_na)

            # 4: Unit Rate
            rate_r = float(paise_to_rupees(it["unit_rate_paise"]))
            it_rate = QTableWidgetItem(_fmt(rate_r))
            it_rate.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(r, 4, it_rate)

            # 5: Taxable (₹)
            it_taxable = QTableWidgetItem("₹ 0.00")
            it_taxable.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(r, 5, it_taxable)

            # 6: GST (₹)
            it_gst = QTableWidgetItem(f"₹ 0.00 ({it.get('gst_rate', 0)}%)")
            it_gst.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(r, 6, it_gst)

            # 7: Freight Loss (₹)
            it_fr = QTableWidgetItem("₹ 0.00")
            it_fr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table_items.setItem(r, 7, it_fr)

            # 8: Total Credit (₹)
            it_tot = QTableWidgetItem("₹ 0.00")
            it_tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_tot.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            self.table_items.setItem(r, 8, it_tot)

        self._recalculate()

    def _on_qty_changed(self, row: int):
        it = self._bill_items[row]
        spin_qty = self.table_items.cellWidget(row, 2)
        qty = spin_qty.value() if spin_qty else 0.0

        if it["is_scooter"]:
            btn_ser = self.table_items.cellWidget(row, 3)
            int_qty = int(round(qty))
            if btn_ser:
                btn_ser.setEnabled(int_qty > 0)
                # Check current serials
                cur_units = self._selected_serials.get(it["id"], [])
                if len(cur_units) != int_qty:
                    # Reset if count changed
                    self._selected_serials[it["id"]] = []
                    btn_ser.setText(f"Select Units (0/{int_qty})")
                    btn_ser.setStyleSheet("padding: 3px 8px; font-size: 11px; font-weight: 700; background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; border-radius: 4px;")
                else:
                    btn_ser.setText(f"Units Selected ({int_qty})")
                    btn_ser.setStyleSheet("padding: 3px 8px; font-size: 11px; font-weight: 700; background: #D1FAE5; color: #065F46; border: 1px solid #A7F3D0; border-radius: 4px;")

        self._update_row_calculations(row)
        self._recalculate()

    def _open_serial_picker(self, row: int):
        it = self._bill_items[row]
        spin_qty = self.table_items.cellWidget(row, 2)
        needed_qty = int(round(spin_qty.value())) if spin_qty else 0
        if needed_qty <= 0:
            return

        avail = it.get("available_units", [])
        if len(avail) < needed_qty:
            QMessageBox.warning(
                self, "Insufficient Units",
                f"Item only has {len(avail)} unit(s) in returnable state (in_stock, damaged, demo). Cannot return {needed_qty} units."
            )
            return

        cur_selected_ids = [u["id"] for u in self._selected_serials.get(it["id"], [])]
        dlg = SelectReturnUnitsDialog(
            parent=self,
            product_name=it["product_name"],
            needed_qty=needed_qty,
            available_units=avail,
            selected_unit_ids=cur_selected_ids
        )
        if dlg.exec():
            self._selected_serials[it["id"]] = dlg.final_selected_units
            btn_ser = self.table_items.cellWidget(row, 3)
            if btn_ser:
                btn_ser.setText(f"Units Selected ({needed_qty})")
                btn_ser.setStyleSheet("padding: 3px 8px; font-size: 11px; font-weight: 700; background: #D1FAE5; color: #065F46; border: 1px solid #A7F3D0; border-radius: 4px;")

    def _update_row_calculations(self, row: int):
        it = self._bill_items[row]
        spin_qty = self.table_items.cellWidget(row, 2)
        qty = spin_qty.value() if spin_qty else 0.0

        unit_rate = it["unit_rate_paise"]
        line_taxable = round(unit_rate * qty)
        gst_rate = float(it.get("gst_rate") or 0.0)
        line_gst = round(line_taxable * (gst_rate / 100.0))

        orig_freight = it.get("allocated_freight_paise", 0) or 0
        orig_qty = float(it["quantity"])
        unit_freight = round(orig_freight / orig_qty) if orig_qty > 0 else 0
        line_freight = min(orig_freight, round(unit_freight * qty))

        line_credit = line_taxable + line_gst

        self.table_items.item(row, 5).setText(_fmt(line_taxable / 100.0))
        self.table_items.item(row, 6).setText(f"{_fmt(line_gst / 100.0)} ({gst_rate}%)")
        self.table_items.item(row, 7).setText(_fmt(line_freight / 100.0))
        self.table_items.item(row, 8).setText(_fmt(line_credit / 100.0))

    def _recalculate(self):
        tot_taxable = 0
        tot_gst = 0
        tot_freight = 0
        tot_credit = 0

        for r in range(self.table_items.rowCount()):
            it = self._bill_items[r]
            spin_qty = self.table_items.cellWidget(r, 2)
            qty = spin_qty.value() if spin_qty else 0.0
            if qty <= 0:
                continue

            unit_rate = it["unit_rate_paise"]
            line_taxable = round(unit_rate * qty)
            gst_rate = float(it.get("gst_rate") or 0.0)
            line_gst = round(line_taxable * (gst_rate / 100.0))

            orig_freight = it.get("allocated_freight_paise", 0) or 0
            orig_qty = float(it["quantity"])
            unit_freight = round(orig_freight / orig_qty) if orig_qty > 0 else 0
            line_freight = min(orig_freight, round(unit_freight * qty))

            tot_taxable += line_taxable
            tot_gst += line_gst
            tot_freight += line_freight
            tot_credit += (line_taxable + line_gst)

        self.lbl_sum_taxable.setText(f"Taxable Value:\n{_fmt(tot_taxable / 100.0)}")
        self.lbl_sum_gst.setText(f"Reversed GST:\n{_fmt(tot_gst / 100.0)}")
        self.lbl_sum_freight.setText(f"Freight Loss (5060):\n{_fmt(tot_freight / 100.0)}")
        self.lbl_sum_credit.setText(f"Total Return Credit:\n{_fmt(tot_credit / 100.0)}")

        # Split into bill payable offset vs advance credit
        bill_id = self.bill_combo.currentData()
        bill_out = db.get_purchase_bill_outstanding(bill_id) if bill_id else 0
        alloc_bill = min(bill_out, tot_credit)
        adv_credit = max(0, tot_credit - alloc_bill)

        self.lbl_sum_split.setText(
            f"Payable Offset: {_fmt(alloc_bill / 100.0)}\nSupplier Credit: {_fmt(adv_credit / 100.0)}"
        )

    def _post_return(self):
        self.btn_submit.setEnabled(False)
        try:
            bill_id = self.bill_combo.currentData()
            if not bill_id:
                raise ValueError("Please select a purchase bill.")

            reason = self.reason_edit.text().strip()
            if not reason:
                raise ValueError("Return reason is mandatory for statutory debit notes.")

            ret_items = []
            for r in range(self.table_items.rowCount()):
                it = self._bill_items[r]
                spin_qty = self.table_items.cellWidget(r, 2)
                qty = spin_qty.value() if spin_qty else 0.0
                if qty <= 0:
                    continue

                it_dict = {
                    "purchase_bill_item_id": it["id"],
                    "quantity": qty
                }
                if it["is_scooter"]:
                    ser_units = self._selected_serials.get(it["id"], [])
                    needed_units = int(round(qty))
                    if len(ser_units) != needed_units:
                        raise ValueError(f"Please select exact vehicle serials for '{it['product_name']}' ({len(ser_units)} selected, {needed_units} required).")
                    it_dict["vehicle_unit_ids"] = [u["id"] for u in ser_units]

                ret_items.append(it_dict)

            if not ret_items:
                raise ValueError("Please specify return quantity > 0 for at least one line item.")

            ret_dict = {
                "purchase_bill_id": bill_id,
                "return_date": self.date_edit.date().toString("yyyy-MM-dd"),
                "reason": reason,
                "notes": self.notes_edit.text().strip(),
                "items": ret_items
            }

            res = db.post_purchase_return(ret_dict)

            QMessageBox.information(
                self, "Purchase Return Posted",
                f"Purchase Return / Debit Note <b>{res['return_no']}</b> posted successfully!\n\n"
                f"• Total Return Credit: {format_currency(res['total_credit_paise'], from_paise=True)}\n"
                f"• Allocated to Bill (Dr 2010): {format_currency(res['allocated_bill_paise'], from_paise=True)}\n"
                f"• Supplier Credit Created (Dr 1050): {format_currency(res['supplier_credit_paise'], from_paise=True)}\n"
                f"• Unrecovered Freight Loss (Dr 5060): {format_currency(res['freight_loss_paise'], from_paise=True)}\n"
                f"• Units Returned to Supplier: {res['units_returned_count']}\n"
                f"• Journal Entry: JE #{res['journal_entry_id']}"
            )
            self.accept()

        except Exception as e:
            self.btn_submit.setEnabled(True)
            show_friendly_error(self, e, title="Failed to Post Purchase Return")


class PurchaseReturnViewDialog(QDialog):
    """View and debit-note print dialog for a posted or cancelled purchase return."""

    def __init__(self, parent=None, return_id: int = None):
        super().__init__(parent)
        self.return_id = return_id
        self.ret_data = db.get_purchase_return(return_id)
        if not self.ret_data:
            raise ValueError(f"Purchase return #{return_id} not found.")

        self.setWindowTitle(f"Purchase Return / Debit Note — {self.ret_data['return_no']}")
        self.resize(850, 680)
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
        r_title = QLabel(f"Debit Note: {self.ret_data['return_no']}")
        r_title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A;")
        r1.addWidget(r_title)
        r1.addStretch()

        st = self.ret_data["status"]
        if st == "POSTED":
            r1.addWidget(_badge("POSTED", "#D1FAE5", "#065F46"))
        else:
            r1.addWidget(_badge("CANCELLED", "#FEE2E2", "#991B1B"))
        hl.addLayout(r1)

        info_grid = QHBoxLayout()
        info_grid.setSpacing(20)

        c1 = QVBoxLayout()
        c1.addWidget(QLabel(f"<b>Supplier:</b> {self.ret_data['supplier_name']}"))
        c1.addWidget(QLabel(f"<b>GSTIN:</b> {self.ret_data.get('supplier_gstin') or 'N/A'}"))
        c1.addWidget(QLabel(f"<b>Return Date:</b> {self.ret_data['return_date']}"))
        info_grid.addLayout(c1)

        c2 = QVBoxLayout()
        c2.addWidget(QLabel(f"<b>Original Bill:</b> {self.ret_data['bill_no']}"))
        c2.addWidget(QLabel(f"<b>Supplier Inv:</b> {self.ret_data['supplier_invoice_no']}"))
        c2.addWidget(QLabel(f"<b>Tax Type:</b> {self.ret_data['tax_type']}"))
        info_grid.addLayout(c2)

        c3 = QVBoxLayout()
        je_no = self.ret_data.get("journal_entry_no") or f"#{self.ret_data.get('journal_entry_id')}"
        c3.addWidget(QLabel(f"<b>Journal Entry:</b> {je_no}"))
        if self.ret_data.get("reversal_entry_no"):
            c3.addWidget(QLabel(f"<b>Reversal JE:</b> {self.ret_data['reversal_entry_no']}"))
        c3.addWidget(QLabel(f"<b>Reason:</b> {self.ret_data.get('reason', '')}"))
        info_grid.addLayout(c3)

        hl.addLayout(info_grid)
        root.addWidget(hdr_card)

        # Returned Items Table
        i_title = QLabel("Returned Items")
        i_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        root.addWidget(i_title)

        items = self.ret_data.get("items", [])
        table_i = QTableWidget(len(items), 6)
        table_i.setHorizontalHeaderLabels(["Product", "Qty", "Unit Rate (₹)", "Taxable (₹)", "GST (₹)", "Total Credit (₹)"])
        table_i.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 6):
            table_i.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        table_i.verticalHeader().setVisible(False)
        table_i.setStyleSheet("border: 1px solid #E2E8F0; gridline-color: #F1F5F9;")

        for r, it in enumerate(items):
            table_i.setItem(r, 0, QTableWidgetItem(it["product_name"]))
            q_it = QTableWidgetItem(f"{it['quantity']:g}")
            q_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table_i.setItem(r, 1, q_it)

            table_i.setItem(r, 2, QTableWidgetItem(_fmt(it["unit_rate_paise"] / 100.0)))
            table_i.setItem(r, 3, QTableWidgetItem(_fmt(it["taxable_amount_paise"] / 100.0)))
            table_i.setItem(r, 4, QTableWidgetItem(_fmt(it["gst_amount_paise"] / 100.0)))
            tot_it = QTableWidgetItem(_fmt(it["total_credit_paise"] / 100.0))
            tot_it.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            table_i.setItem(r, 5, tot_it)

        root.addWidget(table_i, 1)

        # Serials if any
        serials = self.ret_data.get("serials", [])
        if serials:
            s_title = QLabel(f"Physical Vehicle Serials Returned ({len(serials)} Units)")
            s_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
            root.addWidget(s_title)

            table_s = QTableWidget(len(serials), 5)
            table_s.setHorizontalHeaderLabels(["Chassis Number", "Motor Number", "Battery Number", "Colour", "Unit Status"])
            table_s.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            table_s.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            table_s.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            table_s.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            table_s.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
            table_s.verticalHeader().setVisible(False)
            table_s.setStyleSheet("border: 1px solid #E2E8F0; gridline-color: #F1F5F9;")

            for r, s in enumerate(serials):
                table_s.setItem(r, 0, QTableWidgetItem(s["chassis_no"]))
                table_s.setItem(r, 1, QTableWidgetItem(s["motor_no"]))
                table_s.setItem(r, 2, QTableWidgetItem(s.get("battery_no", "")))
                table_s.setItem(r, 3, QTableWidgetItem(s.get("colour", "")))
                table_s.setCellWidget(r, 4, _badge("Returned to Supplier", "#FEE2E2", "#991B1B"))
            root.addWidget(table_s, 1)

        # Financial Breakdown Summary
        f_card = QFrame()
        f_card.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 8px; padding: 12px;")
        fl = QHBoxLayout(f_card)
        fl.setSpacing(20)

        tot_cr = self.ret_data["total_credit_paise"]
        b_offset = self.ret_data["allocated_bill_paise"]
        adv_cr = self.ret_data["supplier_credit_paise"]
        adv_used = self.ret_data.get("supplier_credit_used_paise", 0)
        fr_loss = self.ret_data.get("freight_loss_paise", 0)

        fl.addWidget(QLabel(f"Total Debit Note: <b>{format_currency(tot_cr, from_paise=True)}</b>"))
        fl.addWidget(QLabel(f"Bill Offset (Dr 2010): <b>{format_currency(b_offset, from_paise=True)}</b>"))
        fl.addWidget(QLabel(f"Supplier Credit (Dr 1050): <b>{format_currency(adv_cr, from_paise=True)}</b>"))
        if adv_cr > 0:
            fl.addWidget(QLabel(f"Credit Utilised: <b>{format_currency(adv_used, from_paise=True)}</b>"))
        if fr_loss > 0:
            fl.addWidget(QLabel(f"Freight Loss (Dr 5060): <b>{format_currency(fr_loss, from_paise=True)}</b>"))
        fl.addStretch()

        root.addWidget(f_card)

        # Buttons
        b_row = QHBoxLayout()
        b_row.addStretch()

        if self.ret_data["status"] == "POSTED":
            btn_cancel = QPushButton("✕ Cancel / Reverse Return")
            btn_cancel.setStyleSheet("padding: 8px 16px; background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; border-radius: 6px; font-weight: 700;")
            btn_cancel.clicked.connect(self._cancel_return)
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

    def _cancel_return(self):
        reply = QMessageBox.question(
            self, "Confirm Reversal",
            f"Are you sure you want to cancel Purchase Return {self.ret_data['return_no']}?\n\n"
            "This will restore returned vehicle serials to in_stock status and reverse the accounting journal entry.\n"
            "Action is blocked if supplier credit was already applied to other bills or refunded.",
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
            res = db.cancel_purchase_return(self.return_id, reason=reason.strip())
            QMessageBox.information(
                self, "Purchase Return Cancelled",
                f"Purchase Return {self.ret_data['return_no']} has been cancelled and reversed successfully.\n\n"
                f"• Reversal Journal Entry: JE #{res['reversal_entry_id']}\n"
                f"• Vehicle Units Restored: {res['restored_units_count']}"
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, e, title="Failed to Cancel Purchase Return")

    def _export_pdf(self):
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Save Debit Note PDF",
            f"Debit_Note_{self.ret_data['return_no'].replace('/', '_')}.pdf",
            "PDF Files (*.pdf)"
        )
        if not out_path:
            return
        try:
            generate_purchase_return_pdf(self.return_id, out_path)
            QMessageBox.information(self, "PDF Generated", f"Debit Note exported successfully to:\n{out_path}")
        except Exception as e:
            show_friendly_error(self, e, title="PDF Export Failed")


def generate_purchase_return_pdf(return_id: int, output_path: str):
    """Generates professional A4 Debit Note PDF using ReportLab."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    ret = db.get_purchase_return(return_id)
    if not ret:
        raise ValueError(f"Purchase return #{return_id} not found.")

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

    # Header
    company = db.get_company_settings()
    comp_name = company.get("company_name", "FALCON EV SHOWROOM")
    comp_gstin = company.get("gstin", "")

    header_data = [
        [
            Paragraph(f"<b>{comp_name}</b><br/>EV Showroom & Service Hub<br/>GSTIN: {comp_gstin}", normal_style),
            Paragraph(f"<b>DEBIT NOTE / PURCHASE RETURN</b><br/><b>Return No:</b> {ret['return_no']}<br/><b>Date:</b> {ret['return_date']}<br/><b>Status:</b> {ret['status']}", normal_style)
        ]
    ]
    t_hdr = Table(header_data, colWidths=[300, 220])
    t_hdr.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('ALIGN', (1,0), (1,0), 'RIGHT'),
    ]))
    elements.append(t_hdr)
    elements.append(Spacer(1, 10))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#0284C7"), spaceAfter=12))

    # Supplier & Source Bill Details
    sup_bill_data = [
        [
            Paragraph(f"<b>To Supplier:</b><br/>{ret['supplier_name']}<br/>GSTIN: {ret.get('supplier_gstin') or 'N/A'}", normal_style),
            Paragraph(f"<b>Against Purchase Bill:</b> {ret['bill_no']}<br/><b>Supplier Inv No:</b> {ret['supplier_invoice_no']}<br/><b>Tax Type:</b> {ret['tax_type']}<br/><b>Reason:</b> {ret.get('reason', '')}", normal_style)
        ]
    ]
    t_sb = Table(sup_bill_data, colWidths=[260, 260])
    t_sb.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F8FAFC")),
        ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#CBD5E1")),
        ('PADDING', (0,0), (-1,-1), 8),
    ]))
    elements.append(t_sb)
    elements.append(Spacer(1, 14))

    # Items Table
    item_rows = [[
        Paragraph("<b>#</b>", bold_style),
        Paragraph("<b>Item Description</b>", bold_style),
        Paragraph("<b>Qty</b>", bold_style),
        Paragraph("<b>Unit Rate</b>", bold_style),
        Paragraph("<b>Taxable</b>", bold_style),
        Paragraph("<b>GST</b>", bold_style),
        Paragraph("<b>Total Credit</b>", bold_style),
    ]]
    for idx, it in enumerate(ret.get("items", []), 1):
        item_rows.append([
            Paragraph(str(idx), normal_style),
            Paragraph(f"{it['product_name']}<br/><font size=7 color='#64748B'>HSN: {it.get('hsn_code') or 'N/A'}</font>", normal_style),
            Paragraph(f"{it['quantity']:g}", normal_style),
            Paragraph(_fmt(it['unit_rate_paise'] / 100.0), normal_style),
            Paragraph(_fmt(it['taxable_amount_paise'] / 100.0), normal_style),
            Paragraph(f"{_fmt(it['gst_amount_paise'] / 100.0)} ({it.get('gst_rate', 0)}%)", normal_style),
            Paragraph(_fmt(it['total_credit_paise'] / 100.0), bold_style),
        ])

    t_items = Table(item_rows, colWidths=[25, 175, 40, 70, 70, 70, 70])
    t_items.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#F1F5F9")),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('ALIGN', (2,0), (-1,-1), 'RIGHT'),
    ]))
    elements.append(t_items)
    elements.append(Spacer(1, 12))

    # Serials list if any
    serials = ret.get("serials", [])
    if serials:
        elements.append(Paragraph(f"<b>Returned Vehicle Serial Numbers ({len(serials)} Units):</b>", bold_style))
        elements.append(Spacer(1, 4))
        ser_rows = [[
            Paragraph("<b>Chassis No</b>", bold_style),
            Paragraph("<b>Motor No</b>", bold_style),
            Paragraph("<b>Battery No</b>", bold_style),
            Paragraph("<b>Colour</b>", bold_style)
        ]]
        for s in serials:
            ser_rows.append([
                Paragraph(s["chassis_no"], normal_style),
                Paragraph(s["motor_no"], normal_style),
                Paragraph(s.get("battery_no", ""), normal_style),
                Paragraph(s.get("colour", ""), normal_style)
            ])
        t_ser = Table(ser_rows, colWidths=[150, 150, 140, 80])
        t_ser.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#F8FAFC")),
            ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
            ('PADDING', (0,0), (-1,-1), 4),
        ]))
        elements.append(t_ser)
        elements.append(Spacer(1, 12))

    # Summary Breakdown
    sum_data = [
        [Paragraph("Taxable Amount:", normal_style), Paragraph(_fmt(ret['taxable_amount_paise'] / 100.0), normal_style)],
        [Paragraph("Reversed Tax (CGST+SGST / IGST):", normal_style), Paragraph(_fmt((ret.get('cgst_amount_paise',0) + ret.get('sgst_amount_paise',0) + ret.get('igst_amount_paise',0)) / 100.0), normal_style)],
        [Paragraph("<b>Total Debit Note Amount:</b>", bold_style), Paragraph(f"<b>{_fmt(ret['total_credit_paise'] / 100.0)}</b>", bold_style)],
        [Paragraph("• Offset Against Bill Outstanding (Dr 2010):", normal_style), Paragraph(_fmt(ret['allocated_bill_paise'] / 100.0), normal_style)],
        [Paragraph("• Transferred to Supplier Advance Credit (Dr 1050):", normal_style), Paragraph(_fmt(ret['supplier_credit_paise'] / 100.0), normal_style)],
    ]
    t_sum = Table(sum_data, colWidths=[360, 160])
    t_sum.setStyle(TableStyle([
        ('ALIGN', (1,0), (1,-1), 'RIGHT'),
        ('BACKGROUND', (0,2), (1,2), colors.HexColor("#F1F5F9")),
        ('LINEBELOW', (0,2), (1,2), 1, colors.HexColor("#0F172A")),
        ('PADDING', (0,0), (-1,-1), 4),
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


class PurchaseReturnsPage(QWidget):
    """Main register view for Purchase Returns / Debit Notes."""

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
        title = QLabel("Purchase Returns & Debit Notes")
        title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record statutory purchase returns against posted bills, manage physical unit returns, and track supplier credits.")
        sub.setStyleSheet("font-size: 12px; color: #64748B;")
        v_t.addWidget(title)
        v_t.addWidget(sub)
        hdr_box.addLayout(v_t)
        hdr_box.addStretch()

        self.btn_export_csv = QPushButton("Export CSV")
        self.btn_export_csv.setStyleSheet("background: white; border: 1px solid #CBD5E1; border-radius: 6px; padding: 7px 14px; font-weight: 600; font-size: 12px;")
        self.btn_export_csv.clicked.connect(self._export_csv)
        hdr_box.addWidget(self.btn_export_csv)

        self.btn_new = QPushButton("+ New Purchase Return")
        self.btn_new.setStyleSheet("background: #DC2626; color: white; border: none; border-radius: 6px; padding: 7px 18px; font-weight: 800; font-size: 13px;")
        self.btn_new.clicked.connect(self._open_new_return)
        hdr_box.addWidget(self.btn_new)

        root.addLayout(hdr_box)

        # ── KPI Cards ────────────────────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        self.card_returns = self._create_kpi_card("Total Returns (FY)", "0", "#0284C7", "#E0F2FE")
        self.card_credit = self._create_kpi_card("Total Return Value", "₹ 0.00", "#DC2626", "#FEE2E2")
        self.card_units = self._create_kpi_card("Units Returned", "0 Units", "#7C3AED", "#EDE9FE")
        self.card_unutilised = self._create_kpi_card("Unutilised Supplier Credit", "₹ 0.00", "#059669", "#D1FAE5")

        kpi_row.addWidget(self.card_returns)
        kpi_row.addWidget(self.card_credit)
        kpi_row.addWidget(self.card_units)
        kpi_row.addWidget(self.card_unutilised)
        root.addLayout(kpi_row)

        # ── Filter Bar ───────────────────────────────────────────────────────
        flt_card = QFrame()
        flt_card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px 12px;")
        fl = QHBoxLayout(flt_card)
        fl.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 Search Return No, Bill No, Supplier, Reason...")
        self.search_edit.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.search_edit.textChanged.connect(self._apply_filters)
        fl.addWidget(self.search_edit, 3)

        self.sup_filter = QComboBox()
        self.sup_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px;")
        self.sup_filter.currentIndexChanged.connect(self._apply_filters)
        fl.addWidget(self.sup_filter, 2)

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
            "Return No", "Date", "Supplier", "Source Bill",
            "Taxable (₹)", "Freight Loss (₹)", "GST (₹)", "Total Credit (₹)",
            "Bill Offset (₹)", "Adv Credit (₹)", "Status"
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
        for c in range(4, 10):
            hi = self.table.horizontalHeaderItem(c)
            if hi is not None:
                hi.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.table.horizontalHeaderItem(10) is not None:
            self.table.horizontalHeaderItem(10).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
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
        kpis = db.get_purchase_returns_kpis()
        self.card_returns.lbl_val.setText(str(kpis.get("total_returns", 0)))
        self.card_credit.lbl_val.setText(format_currency(kpis.get("total_credit_paise", 0), from_paise=True))
        self.card_units.lbl_val.setText(f"{kpis.get('units_returned_count', 0)} Units")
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

        # Load returns
        self._all_records = db.get_purchase_returns()
        self._apply_filters()

    def _apply_filters(self):
        txt = self.search_edit.text().strip().lower()
        sup_id = self.sup_filter.currentData()
        st = self.status_filter.currentData()

        filtered = []
        for r in self._all_records:
            if sup_id and r["supplier_id"] != sup_id:
                continue
            if st and r["status"] != st:
                continue
            if txt:
                s_hay = f"{r.get('return_no','')} {r.get('bill_no','')} {r.get('supplier_name','')} {r.get('supplier_invoice_no','')} {r.get('reason','')}".lower()
                if txt not in s_hay:
                    continue
            filtered.append(r)

        self._populate_table(filtered)

    def _populate_table(self, records: list):
        self.table.setRowCount(len(records))
        for r_idx, r in enumerate(records):
            # 0: Return No
            it_no = QTableWidgetItem(r["return_no"])
            it_no.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_no.setData(Qt.ItemDataRole.UserRole, r["id"])
            self.table.setItem(r_idx, 0, it_no)

            # 1: Date
            self.table.setItem(r_idx, 1, QTableWidgetItem(r["return_date"]))

            # 2: Supplier
            self.table.setItem(r_idx, 2, QTableWidgetItem(r["supplier_name"]))

            # 3: Source Bill
            self.table.setItem(r_idx, 3, QTableWidgetItem(r["bill_no"]))

            # 4: Taxable
            it_tax = QTableWidgetItem(_fmt(r["taxable_amount_paise"] / 100.0))
            it_tax.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 4, it_tax)

            # 5: Freight Loss
            it_fr = QTableWidgetItem(_fmt(r.get("freight_loss_paise", 0) / 100.0))
            it_fr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 5, it_fr)

            # 6: GST
            gst_tot = (r.get("cgst_amount_paise", 0) + r.get("sgst_amount_paise", 0) + r.get("igst_amount_paise", 0)) / 100.0
            it_gst = QTableWidgetItem(_fmt(gst_tot))
            it_gst.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r_idx, 6, it_gst)

            # 7: Total Credit
            it_tot = QTableWidgetItem(_fmt(r["total_credit_paise"] / 100.0))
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
        """Dynamically fit columns to fill viewport with zero right-edge gap and dynamic row heights."""
        col_count = self.table.columnCount()
        if col_count == 0:
            return
        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(False)
        for c in range(col_count):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
        self.table.resizeColumnsToContents()

        hdr_mins = [
            max(hdr.sectionSizeHint(c) + 4, 120 if c == 2 else (106 if c == 10 else 64))
            for c in range(col_count)
        ]
        min_widths = [max(self.table.columnWidth(c), hdr_mins[c]) for c in range(col_count)]
        vw = self.table.viewport().width()
        if vw > 0:
            tot_min = sum(min_widths)
            if tot_min > vw and min_widths[2] > hdr_mins[2]:
                # Allow long Supplier names to wrap dynamically inside the viewport
                other_sum = tot_min - min_widths[2]
                min_widths[2] = max(hdr_mins[2], vw - other_sum)
                tot_min = sum(min_widths)
            if tot_min < vw:
                extra = vw - tot_min
                weights = [max(1, w * (2 if c == 2 else 1)) for c, w in enumerate(min_widths)]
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
        self.status_filter.setCurrentIndex(0)
        self._apply_filters()

    def _open_new_return(self):
        dlg = PurchaseReturnDialog(parent=self)
        if dlg.exec():
            self.refresh()

    def _on_row_double_clicked(self, index):
        row = index.row()
        it_no = self.table.item(row, 0)
        if not it_no:
            return
        ret_id = it_no.data(Qt.ItemDataRole.UserRole)
        dlg = PurchaseReturnViewDialog(parent=self, return_id=ret_id)
        if dlg.exec():
            self.refresh()

    def _export_csv(self):
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Purchase Returns CSV", "Purchase_Returns.csv", "CSV Files (*.csv)"
        )
        if not out_path:
            return
        try:
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Return No", "Date", "Supplier", "Source Bill", "Tax Type",
                    "Taxable (₹)", "Freight Loss (₹)", "CGST (₹)", "SGST (₹)", "IGST (₹)",
                    "Total Credit (₹)", "Bill Offset (₹)", "Supplier Credit (₹)",
                    "Status", "Reason"
                ])
                for r in self._all_records:
                    writer.writerow([
                        r["return_no"], r["return_date"], r["supplier_name"], r["bill_no"], r["tax_type"],
                        f"{r['taxable_amount_paise']/100.0:.2f}",
                        f"{r.get('freight_loss_paise',0)/100.0:.2f}",
                        f"{r.get('cgst_amount_paise',0)/100.0:.2f}",
                        f"{r.get('sgst_amount_paise',0)/100.0:.2f}",
                        f"{r.get('igst_amount_paise',0)/100.0:.2f}",
                        f"{r['total_credit_paise']/100.0:.2f}",
                        f"{r.get('allocated_bill_paise',0)/100.0:.2f}",
                        f"{r.get('supplier_credit_paise',0)/100.0:.2f}",
                        r["status"], r.get("reason", "")
                    ])
            QMessageBox.information(self, "Export Successful", f"Exported {len(self._all_records)} returns to:\n{out_path}")
        except Exception as e:
            show_friendly_error(self, e, title="CSV Export Failed")
