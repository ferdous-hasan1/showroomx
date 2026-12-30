"""
Supplier Ledger & Statement Hub
Falcon EV Showroom ERP — Part D Procurement Core

Features:
- Supplier selector and customizable date range (This Month, FY, All Time)
- Opening balance (Payable or Advance) and running balance for every bill, payment,
  advance creation, advance utilisation, and reversal
- Double-click to open source document (PurchaseBillDetailsDialog or PaymentVoucherDetailsDialog)
- Live General Ledger Reconciliation Panel (GL 2010 vs Sum of Payables, GL 1050 vs Advances)
- ReportLab branded Statement of Account PDF generator
- CSV Export and quick procurement action buttons
"""

import os
import csv
from datetime import date, datetime
from typing import Optional

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QComboBox, QMessageBox, QFrame, QAbstractItemView, QFileDialog,
    QDateEdit
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QFont, QColor

import database as db
import icons
from error_utils import show_friendly_error
from pages.purchase_bills import PurchaseBillDetailsDialog, PurchaseBillDialog
from pages.supplier_payments import PaymentVoucherDetailsDialog, PaymentVoucherDialog
from pages.reports import DropdownCalendarEdit

from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors


def _fmt(val: float) -> str:
    return f"₹ {val:,.2f}"


class SupplierLedgerPage(QWidget):
    """
    Dedicated Supplier Ledger & Statement Page.
    """
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._suppliers = db.list_suppliers()
        self._current_subledger = None

        self._init_ui()
        self.refresh()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Header Toolbar ────────────────────────────────────────────────────
        header = QWidget()
        header.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(28, 16, 28, 16)
        h_layout.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        lbl_title = QLabel("Supplier Ledger & Statement of Account")
        lbl_title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        lbl_sub = QLabel("Itemized transaction audit, running balances, and General Ledger (GL 2010 & 1050) reconciliation")
        lbl_sub.setStyleSheet("font-size: 12px; color: #64748B;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        h_layout.addLayout(title_box)

        h_layout.addStretch()

        btn_new_bill = QPushButton("+ New Bill")
        btn_new_bill.setStyleSheet("""
            QPushButton {
                background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 7px 14px; font-weight: 700; font-size: 12px;
            }
            QPushButton:hover { background: #E2E8F0; }
        """)
        btn_new_bill.clicked.connect(self._on_new_bill)
        h_layout.addWidget(btn_new_bill)

        btn_record_pay = QPushButton("💳 Record Payment")
        btn_record_pay.setStyleSheet("""
            QPushButton {
                background: #059669; color: #FFFFFF; border: none;
                border-radius: 6px; padding: 7px 16px; font-weight: 700; font-size: 12px;
            }
            QPushButton:hover { background: #047857; }
        """)
        btn_record_pay.clicked.connect(self._on_record_payment)
        h_layout.addWidget(btn_record_pay)

        root.addWidget(header)

        # ── Body Content ──────────────────────────────────────────────────────
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(28, 18, 28, 24)
        body_layout.setSpacing(16)

        # 1. Reconciliation Panel
        self.recon_card = QFrame()
        self.recon_card.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;
            }
        """)
        rc_layout = QHBoxLayout(self.recon_card)
        rc_layout.setContentsMargins(18, 12, 18, 12)
        rc_layout.setSpacing(20)

        # GL 2010 Status
        b2010 = QVBoxLayout()
        b2010.setSpacing(2)
        lbl_2010_t = QLabel("GL 2010 (Payables)")
        lbl_2010_t.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; text-transform: uppercase;")
        self.lbl_2010_v = QLabel("₹ 0.00")
        self.lbl_2010_v.setStyleSheet("font-size: 14px; font-weight: 800; color: #0F172A;")
        b2010.addWidget(lbl_2010_t)
        b2010.addWidget(self.lbl_2010_v)
        rc_layout.addLayout(b2010)

        # GL 1050 Status
        b1050 = QVBoxLayout()
        b1050.setSpacing(2)
        lbl_1050_t = QLabel("GL 1050 (Advances)")
        lbl_1050_t.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; text-transform: uppercase;")
        self.lbl_1050_v = QLabel("₹ 0.00")
        self.lbl_1050_v.setStyleSheet("font-size: 14px; font-weight: 800; color: #0F172A;")
        b1050.addWidget(lbl_1050_t)
        b1050.addWidget(self.lbl_1050_v)
        rc_layout.addLayout(b1050)

        rc_layout.addStretch()

        # Status Pill
        self.lbl_recon_badge = QLabel("Checking GL Reconciliation...")
        self.lbl_recon_badge.setStyleSheet("""
            padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 12px;
            background: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
        """)
        rc_layout.addWidget(self.lbl_recon_badge)

        body_layout.addWidget(self.recon_card)

        # 2. Controls & Date Filter Bar
        ctrl_card = QFrame()
        ctrl_card.setObjectName("supplierLedgerCtrlCard")
        ctrl_card.setFixedHeight(96)
        ctrl_card.setStyleSheet("""
            QFrame#supplierLedgerCtrlCard {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
            }
        """)
        ctrl_vbox = QVBoxLayout(ctrl_card)
        ctrl_vbox.setContentsMargins(16, 10, 16, 10)
        ctrl_vbox.setSpacing(10)

        # Row 1: Supplier Selector + Export / Refresh Actions
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        lbl_sup = QLabel("Supplier:")
        lbl_sup.setStyleSheet("font-weight: 700; font-size: 12px; color: #334155; border: none; background: transparent;")
        row1.addWidget(lbl_sup)

        self.sup_combo = QComboBox()
        self.sup_combo.setMinimumWidth(280)
        self.sup_combo.setFixedHeight(32)
        self.sup_combo.setStyleSheet("""
            QComboBox {
                background: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 6px;
                padding: 0px 10px; min-height: 0px; font-size: 12px; font-weight: 600; color: #0F172A;
            }
            QComboBox:hover { border-color: #059669; }
        """)
        self.sup_combo.currentIndexChanged.connect(self._on_supplier_changed)
        row1.addWidget(self.sup_combo, 1)

        row1.addStretch(1)

        action_btn_css = """
            QPushButton {
                background: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1;
                border-radius: 6px; padding: 0 12px; min-height: 0px; font-size: 11.5px; font-weight: 600;
            }
            QPushButton:hover { background: #F1F5F9; border-color: #94A3B8; }
        """
        btn_pdf = QPushButton("📄 Export PDF")
        btn_pdf.setFixedHeight(30)
        btn_pdf.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_pdf.setStyleSheet(action_btn_css)
        btn_pdf.clicked.connect(self._export_pdf)
        row1.addWidget(btn_pdf)

        btn_csv = QPushButton("📊 Export CSV")
        btn_csv.setFixedHeight(30)
        btn_csv.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_csv.setStyleSheet(action_btn_css)
        btn_csv.clicked.connect(self._export_csv)
        row1.addWidget(btn_csv)

        btn_ref = QPushButton("⟳ Refresh")
        btn_ref.setFixedHeight(30)
        btn_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref.setStyleSheet(action_btn_css)
        btn_ref.clicked.connect(self.refresh)
        row1.addWidget(btn_ref)

        ctrl_vbox.addLayout(row1)

        # Row 2: Date Pickers + Quick Presets
        row2 = QHBoxLayout()
        row2.setSpacing(10)

        lbl_from = QLabel("From:")
        lbl_from.setStyleSheet("font-weight: 600; font-size: 12px; color: #64748B; border: none; background: transparent;")
        row2.addWidget(lbl_from)

        self.date_from = DropdownCalendarEdit(QDate.currentDate().addMonths(-1))
        self.date_from.dateChanged.connect(self._load_subledger)
        row2.addWidget(self.date_from)

        lbl_to = QLabel("To:")
        lbl_to.setStyleSheet("font-weight: 600; font-size: 12px; color: #64748B; border: none; background: transparent;")
        row2.addWidget(lbl_to)

        self.date_to = DropdownCalendarEdit(QDate.currentDate())
        self.date_to.dateChanged.connect(self._load_subledger)
        row2.addWidget(self.date_to)

        row2.addSpacing(6)

        preset_btn_css = """
            QPushButton {
                background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1;
                border-radius: 5px; padding: 0 10px; min-height: 0px; font-size: 11px; font-weight: 600;
            }
            QPushButton:hover { background: #E2E8F0; color: #0F172A; }
        """
        btn_month = QPushButton("This Month")
        btn_month.setFixedHeight(28)
        btn_month.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_month.setStyleSheet(preset_btn_css)
        btn_month.clicked.connect(self._set_range_this_month)
        row2.addWidget(btn_month)

        btn_fy = QPushButton("This FY")
        btn_fy.setFixedHeight(28)
        btn_fy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_fy.setStyleSheet(preset_btn_css)
        btn_fy.clicked.connect(self._set_range_this_fy)
        row2.addWidget(btn_fy)

        btn_all = QPushButton("All Time")
        btn_all.setFixedHeight(28)
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_all.setStyleSheet(preset_btn_css)
        btn_all.clicked.connect(self._set_range_all_time)
        row2.addWidget(btn_all)

        row2.addStretch(1)
        ctrl_vbox.addLayout(row2)

        body_layout.addWidget(ctrl_card)

        # 3. Supplier Summary KPI Cards
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        self.kpi_op = self._create_summary_card("Opening Balance", "₹ 0.00", "At start of period", "#0F172A")
        self.kpi_billed = self._create_summary_card("Total Invoiced", "₹ 0.00", "Bills & charges (Cr)", "#2563EB")
        self.kpi_paid = self._create_summary_card("Total Paid", "₹ 0.00", "Payments & credits (Dr)", "#059669")
        self.kpi_closing = self._create_summary_card("Closing Balance", "₹ 0.00", "Net position", "#DC2626")
        self.kpi_adv = self._create_summary_card("Advances Held", "₹ 0.00", "Unutilised advance (1050)", "#7C3AED")

        kpi_row.addWidget(self.kpi_op)
        kpi_row.addWidget(self.kpi_billed)
        kpi_row.addWidget(self.kpi_paid)
        kpi_row.addWidget(self.kpi_closing)
        kpi_row.addWidget(self.kpi_adv)

        body_layout.addLayout(kpi_row)

        # 4. Master Ledger Table
        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Date", "Doc / Voucher #", "Particulars", "Reference",
            "Debit (₹)", "Credit (₹)", "Running Balance", "Type"
        ])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1px solid #E2E8F0; border-radius: 8px; gridline-color: #F1F5F9;
            }
            QHeaderView::section {
                background-color: #F1F5F9; color: #475569; font-weight: 700;
                font-size: 11px; text-transform: uppercase; border: none;
                border-bottom: 2px solid #CBD5E1; padding: 6px 8px;
            }
            QTableWidget::item { padding: 6px 8px; font-size: 12px; }
            QTableWidget::item:selected { background-color: #E2E8F0; color: #0F172A; }
        """)
        shdr = self.table.horizontalHeader()
        shdr.setStretchLastSection(False)
        for col in range(8):
            shdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        self.table.doubleClicked.connect(self._on_table_double_clicked)
        body_layout.addWidget(self.table, 1)

        root.addWidget(body)

    def _create_summary_card(self, title: str, value: str, sub: str, val_color: str) -> QFrame:
        card = QFrame()
        card.setObjectName("supplierSummaryCard")
        card.setStyleSheet("QFrame#supplierSummaryCard { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; }")
        l = QVBoxLayout(card)
        l.setContentsMargins(14, 10, 14, 10)
        l.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; text-transform: uppercase;")
        l.addWidget(lbl_t)

        lbl_v = QLabel(value)
        lbl_v.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {val_color};")
        card.val_label = lbl_v
        l.addWidget(lbl_v)

        lbl_s = QLabel(sub)
        lbl_s.setStyleSheet("font-size: 10px; color: #94A3B8;")
        card.sub_label = lbl_s
        l.addWidget(lbl_s)

        return card

    def refresh(self):
        # 1. Update Reconciliation Panel
        recon = db.get_procurement_reconciliation()
        self.lbl_2010_v.setText(f"{_fmt(recon['gl_2010_rupees'])} (GL)")
        self.lbl_1050_v.setText(f"{_fmt(recon['gl_1050_rupees'])} (GL)")

        if recon["is_reconciled"]:
            self.lbl_recon_badge.setText("✓ Fully Reconciled with General Ledger")
            self.lbl_recon_badge.setStyleSheet("""
                padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 12px;
                background: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
            """)
        else:
            diff_str = []
            if recon["diff_2010_paise"] != 0:
                diff_str.append(f"2010 Diff: {_fmt(recon['diff_2010_paise']/100.0)}")
            if recon["diff_1050_paise"] != 0:
                diff_str.append(f"1050 Diff: {_fmt(recon['diff_1050_paise']/100.0)}")
            self.lbl_recon_badge.setText(f"⚠️ Discrepancy: {', '.join(diff_str)}")
            self.lbl_recon_badge.setStyleSheet("""
                padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 12px;
                background: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;
            """)

        # 2. Populate suppliers combo
        self._suppliers = db.list_suppliers()
        curr_sup_id = self.sup_combo.currentData()
        self.sup_combo.blockSignals(True)
        self.sup_combo.clear()
        sel_idx = 0
        for i, s in enumerate(self._suppliers):
            self.sup_combo.addItem(f"{s['code']} — {s['name']}", s["id"])
            if curr_sup_id and s["id"] == curr_sup_id:
                sel_idx = i
        self.sup_combo.setCurrentIndex(sel_idx)
        self.sup_combo.blockSignals(False)

        self._load_subledger()

    def _on_supplier_changed(self):
        self._load_subledger()

    def _apply_date_range(self, d_from: QDate, d_to: QDate):
        self.date_from.blockSignals(True)
        self.date_to.blockSignals(True)
        self.date_from.setDate(d_from)
        self.date_to.setDate(d_to)
        self.date_from.blockSignals(False)
        self.date_to.blockSignals(False)
        self._load_subledger()

    def _set_range_this_month(self):
        today = QDate.currentDate()
        self._apply_date_range(QDate(today.year(), today.month(), 1), today)

    def _set_range_this_fy(self):
        today = QDate.currentDate()
        fy_year = today.year() if today.month() >= 4 else today.year() - 1
        self._apply_date_range(QDate(fy_year, 4, 1), today)

    def _set_range_all_time(self):
        self._apply_date_range(QDate(2020, 1, 1), QDate.currentDate().addYears(1))

    def _load_subledger(self):
        sup_id = self.sup_combo.currentData()
        if not sup_id:
            self.table.setRowCount(0)
            return

        from_str = self.date_from.date().toString("yyyy-MM-dd")
        to_str = self.date_to.date().toString("yyyy-MM-dd")

        try:
            res = db.get_supplier_subledger(sup_id, start_date=from_str, end_date=to_str)
            self._current_subledger = res
            self._populate_table(res)
        except Exception as e:
            show_friendly_error(self, "Failed to load supplier subledger", e)

    def _populate_table(self, res: dict):
        # Update summary cards
        op_fmt = f"{_fmt(abs(res['opening_balance_rupees']))} {res['opening_side']}"
        self.kpi_op.val_label.setText(op_fmt)
        self.kpi_billed.val_label.setText(_fmt(res["total_credits_paise"] / 100.0))
        self.kpi_paid.val_label.setText(_fmt(res["total_debits_paise"] / 100.0))

        cl_fmt = f"{_fmt(abs(res['closing_balance_rupees']))} {res['closing_side']}"
        self.kpi_closing.val_label.setText(cl_fmt)
        if res["closing_side"] == "Cr":
            self.kpi_closing.val_label.setStyleSheet("font-size: 16px; font-weight: 800; color: #DC2626;")
            self.kpi_closing.sub_label.setText("Net Payable (Owed to Supplier)")
        else:
            self.kpi_closing.val_label.setStyleSheet("font-size: 16px; font-weight: 800; color: #059669;")
            self.kpi_closing.sub_label.setText("Net Advance (Supplier holds credit)")

        self.kpi_adv.val_label.setText(_fmt(res["available_advance_rupees"]))

        entries = res["entries"]
        has_opening = (res["opening_balance_paise"] != 0)
        total_rows = len(entries) + (1 if has_opening else 0)
        self.table.setRowCount(total_rows)

        row_offset = 0
        if has_opening:
            it_date = QTableWidgetItem(self.date_from.date().toString("yyyy-MM-dd"))
            it_doc = QTableWidgetItem("—")
            it_part = QTableWidgetItem("Opening Balance")
            it_part.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_ref = QTableWidgetItem("—")
            it_dr = QTableWidgetItem("—")
            it_cr = QTableWidgetItem("—")
            it_bal = QTableWidgetItem(op_fmt)
            it_bal.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_type = QTableWidgetItem("OPENING")

            for col, item in enumerate([it_date, it_doc, it_part, it_ref, it_dr, it_cr, it_bal, it_type]):
                item.setBackground(QColor("#F8FAFC"))
                self.table.setItem(0, col, item)
            row_offset = 1

        for idx, row in enumerate(entries):
            r_idx = idx + row_offset
            it_date = QTableWidgetItem(row["date"])
            it_doc = QTableWidgetItem(row["doc_no"])
            it_doc.setFont(QFont("Arial", 11, QFont.Weight.DemiBold))
            it_part = QTableWidgetItem(row["particulars"])
            it_ref = QTableWidgetItem(row["reference"])

            dr_str = _fmt(row["debit_paise"] / 100.0) if row["debit_paise"] > 0 else "—"
            it_dr = QTableWidgetItem(dr_str)
            it_dr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row["debit_paise"] > 0:
                it_dr.setForeground(QColor("#059669"))

            cr_str = _fmt(row["credit_paise"] / 100.0) if row["credit_paise"] > 0 else "—"
            it_cr = QTableWidgetItem(cr_str)
            it_cr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if row["credit_paise"] > 0:
                it_cr.setForeground(QColor("#DC2626"))

            bal_str = f"{_fmt(abs(row['running_balance_rupees']))} {row['balance_side']}"
            it_bal = QTableWidgetItem(bal_str)
            it_bal.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_bal.setFont(QFont("Arial", 11, QFont.Weight.Bold))

            it_type = QTableWidgetItem("REVERSAL" if row["is_reversal"] else row["doc_type"])
            if row["is_reversal"]:
                it_type.setForeground(QColor("#94A3B8"))
                f = it_doc.font()
                f.setStrikeOut(True)
                it_doc.setFont(f)

            # Store document mapping on row items
            it_doc.setData(Qt.ItemDataRole.UserRole, {
                "doc_type": row["doc_type"],
                "doc_id": row["doc_id"]
            })

            self.table.setItem(r_idx, 0, it_date)
            self.table.setItem(r_idx, 1, it_doc)
            self.table.setItem(r_idx, 2, it_part)
            self.table.setItem(r_idx, 3, it_ref)
            self.table.setItem(r_idx, 4, it_dr)
            self.table.setItem(r_idx, 5, it_cr)
            self.table.setItem(r_idx, 6, it_bal)
            self.table.setItem(r_idx, 7, it_type)
            self.table.setRowHeight(r_idx, 38)

    def _on_table_double_clicked(self, index):
        row = index.row()
        item = self.table.item(row, 1)
        if not item:
            return
        meta = item.data(Qt.ItemDataRole.UserRole)
        if not meta:
            return

        dtype = meta.get("doc_type")
        did = meta.get("doc_id")

        if dtype == "PURCHASE_BILL" and did:
            dlg = PurchaseBillDetailsDialog(self, bill_id=did)
            dlg.exec()
        elif dtype == "SUPPLIER_PAYMENT" and did:
            dlg = PaymentVoucherDetailsDialog(self, payment_id=did)
            dlg.exec()

    def _on_new_bill(self):
        sup_id = self.sup_combo.currentData()
        dlg = PurchaseBillDialog(self)
        if sup_id:
            idx = dlg.supplier_combo.findData(sup_id)
            if idx >= 0:
                dlg.supplier_combo.setCurrentIndex(idx)
        if dlg.exec():
            self.refresh()

    def _on_record_payment(self):
        sup_id = self.sup_combo.currentData()
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=sup_id)
        if dlg.exec():
            self.refresh()

    def _export_csv(self):
        if not self._current_subledger:
            return
        res = self._current_subledger
        fn, _ = QFileDialog.getSaveFileName(
            self, "Export Supplier Ledger CSV",
            f"Supplier_Ledger_{res['supplier_code']}_{date.today().isoformat()}.csv",
            "CSV Files (*.csv)"
        )
        if not fn:
            return

        try:
            with open(fn, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["FALCON EV SHOWROOM ERP — SUPPLIER LEDGER STATEMENT"])
                writer.writerow(["Supplier:", f"{res['supplier_code']} — {res['supplier_name']}"])
                writer.writerow(["GSTIN:", res['gstin'] or "N/A"])
                writer.writerow(["Date Range:", f"{self.date_from.date().toString('yyyy-MM-dd')} to {self.date_to.date().toString('yyyy-MM-dd')}"])
                writer.writerow(["Opening Balance:", f"{res['opening_balance_rupees']:.2f} {res['opening_side']}"])
                writer.writerow(["Closing Balance:", f"{res['closing_balance_rupees']:.2f} {res['closing_side']}"])
                writer.writerow([])
                writer.writerow(["Date", "Doc No", "Particulars", "Reference", "Debit (Rs)", "Credit (Rs)", "Running Balance", "Type"])

                if res["opening_balance_paise"] != 0:
                    writer.writerow([self.date_from.date().toString("yyyy-MM-dd"), "—", "Opening Balance", "—", "", "", f"{res['opening_balance_rupees']:.2f} {res['opening_side']}", "OPENING"])

                for it in res["entries"]:
                    writer.writerow([
                        it["date"], it["doc_no"], it["particulars"], it["reference"],
                        f"{it['debit_paise']/100.0:.2f}" if it["debit_paise"] else "",
                        f"{it['credit_paise']/100.0:.2f}" if it["credit_paise"] else "",
                        f"{it['running_balance_rupees']:.2f} {it['balance_side']}",
                        "REVERSAL" if it["is_reversal"] else it["doc_type"]
                    ])
            QMessageBox.information(self, "Export Successful", f"Supplier statement saved to:\n{fn}")
        except Exception as e:
            show_friendly_error(self, "CSV Export Failed", e)

    def _export_pdf(self):
        if not self._current_subledger:
            return
        res = self._current_subledger
        fn, _ = QFileDialog.getSaveFileName(
            self, "Export Supplier Statement PDF",
            f"Supplier_Statement_{res['supplier_code']}_{date.today().isoformat()}.pdf",
            "PDF Files (*.pdf)"
        )
        if not fn:
            return

        try:
            generate_supplier_statement_pdf(res, fn)
            QMessageBox.information(self, "PDF Generated", f"Statement of Account saved to:\n{fn}")
        except Exception as e:
            show_friendly_error(self, "PDF Export Failed", e)


def generate_supplier_statement_pdf(ledger_data: dict, output_path: str):
    """
    Generates a branded A4 Supplier Statement of Account PDF using ReportLab.
    """
    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DocTitle", parent=styles["Heading1"], fontSize=18, leading=22, textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold")
    sub_style = ParagraphStyle("DocSub", parent=styles["Normal"], fontSize=9, leading=12, textColor=colors.HexColor("#64748B"))
    header_lbl = ParagraphStyle("HdrLbl", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#64748B"), fontName="Helvetica-Bold")
    header_val = ParagraphStyle("HdrVal", parent=styles["Normal"], fontSize=10, leading=13, textColor=colors.HexColor("#0F172A"))
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#334155"))
    cell_bold = ParagraphStyle("CellB", parent=styles["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#0F172A"), fontName="Helvetica-Bold")
    cell_num = ParagraphStyle("CellN", parent=styles["Normal"], fontSize=8, leading=10, alignment=2, textColor=colors.HexColor("#0F172A"))

    story = []

    # 1. Company Brand Header
    settings = db.get_company_settings()
    comp_name = settings.get("company_name", "FALCON EV")
    tagline = settings.get("tagline", "Authorized EV Showroom & Service Center")
    address = settings.get("address", "")
    gstin = settings.get("gstin", "")

    header_table_data = [
        [
            Paragraph(f"<b>{comp_name}</b><br/>{tagline}<br/>{address}<br/>GSTIN: {gstin}", sub_style),
            Paragraph("<b>STATEMENT OF ACCOUNT</b><br/>Supplier Subledger Audit", ParagraphStyle("RAlign", parent=title_style, alignment=2, fontSize=15, leading=18))
        ]
    ]
    t_hdr = Table(header_table_data, colWidths=[320, 203])
    t_hdr.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(t_hdr)
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#059669"), spaceBefore=2, spaceAfter=12))

    # 2. Supplier & Statement Metadata Box
    sup_box = [
        [
            Paragraph("SUPPLIER DETAILS", header_lbl),
            Paragraph("STATEMENT SUMMARY", header_lbl)
        ],
        [
            Paragraph(f"<b>{ledger_data['supplier_name']}</b><br/>Code: {ledger_data['supplier_code']}<br/>GSTIN: {ledger_data.get('gstin') or 'N/A'}<br/>Phone: {ledger_data.get('phone') or 'N/A'}", header_val),
            Paragraph(f"Opening: <b>{_fmt(abs(ledger_data['opening_balance_rupees']))} {ledger_data['opening_side']}</b><br/>Total Billed: <b>{_fmt(ledger_data['total_credits_paise']/100.0)}</b><br/>Total Paid: <b>{_fmt(ledger_data['total_debits_paise']/100.0)}</b><br/>Closing Balance: <b>{_fmt(abs(ledger_data['closing_balance_rupees']))} {ledger_data['closing_side']}</b>", header_val)
        ]
    ]
    t_sup = Table(sup_box, colWidths=[261, 262])
    t_sup.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(t_sup)
    story.append(Spacer(1, 14))

    # 3. Transactions Table
    tx_headers = ["Date", "Doc #", "Particulars", "Ref #", "Debit (₹)", "Credit (₹)", "Running Bal"]
    tx_data = [[Paragraph(h, header_lbl) for h in tx_headers]]

    if ledger_data["opening_balance_paise"] != 0:
        op_str = f"{_fmt(abs(ledger_data['opening_balance_rupees']))} {ledger_data['opening_side']}"
        tx_data.append([
            Paragraph("—", cell_style),
            Paragraph("—", cell_style),
            Paragraph("<b>Opening Balance</b>", cell_style),
            Paragraph("—", cell_style),
            Paragraph("—", cell_num),
            Paragraph("—", cell_num),
            Paragraph(f"<b>{op_str}</b>", cell_num)
        ])

    for it in ledger_data["entries"]:
        dr = _fmt(it["debit_paise"] / 100.0) if it["debit_paise"] else "—"
        cr = _fmt(it["credit_paise"] / 100.0) if it["credit_paise"] else "—"
        bal = f"{_fmt(abs(it['running_balance_rupees']))} {it['balance_side']}"
        tx_data.append([
            Paragraph(it["date"], cell_style),
            Paragraph(it["doc_no"], cell_bold),
            Paragraph(it["particulars"], cell_style),
            Paragraph(it["reference"] or "—", cell_style),
            Paragraph(dr, cell_num),
            Paragraph(cr, cell_num),
            Paragraph(bal, cell_num)
        ])

    t_tx = Table(tx_data, colWidths=[60, 80, 155, 68, 54, 54, 52])
    t_tx.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(t_tx)
    story.append(Spacer(1, 24))

    # 4. Sign-off block
    sign_table = [
        [
            Paragraph("Prepared By:<br/><br/>_____________________<br/>Accountant", sub_style),
            Paragraph("Verified & Approved By:<br/><br/>_____________________<br/>Authorized Signatory", ParagraphStyle("RSign", parent=sub_style, alignment=2))
        ]
    ]
    t_sign = Table(sign_table, colWidths=[261, 262])
    t_sign.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(KeepTogether(t_sign))

    doc.build(story)

