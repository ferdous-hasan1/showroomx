"""
Purchase Overview & Procurement Dashboard
Falcon EV Showroom ERP — Part D Procurement Core

Features:
- Real-time KPIs with date filter:
  * Total Purchase Bills (Count & Value)
  * Outstanding Payables (GL 2010 balance)
  * Supplier Advances Held (GL 1050 balance)
  * Bills Due in 7 Days
  * Overdue Bills (Urgent queue)
  * Supplier Payments This Month
- Quick Actions: New Purchase Bill, Record Supplier Payment
- Three interactive activity lists:
  * Recent Purchase Bills (click opens details)
  * Recent Supplier Payments (click opens voucher)
  * Overdue Bills Queue (with direct pay action)
- No supplier directory duplication
"""

from datetime import date
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QFrame,
    QAbstractItemView, QDateEdit, QTabWidget
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QFont, QColor

import database as db
from error_utils import show_friendly_error
from pages.purchase_bills import PurchaseBillDetailsDialog, PurchaseBillDialog
from pages.supplier_payments import PaymentVoucherDetailsDialog, PaymentVoucherDialog
from pages.reports import DropdownCalendarEdit


def _fmt(val: float) -> str:
    return f"₹ {val:,.2f}"


class PurchaseOverviewPage(QWidget):
    """
    Real Procurement Overview Page driven by real schema data.
    """
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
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
        lbl_title = QLabel("Purchase Overview & Procurement")
        lbl_title.setStyleSheet("font-size: 20px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        lbl_sub = QLabel("Real-time procurement KPIs, cash outflows, vendor payables, and intake log")
        lbl_sub.setStyleSheet("font-size: 12px; color: #64748B;")
        title_box.addWidget(lbl_title)
        title_box.addWidget(lbl_sub)
        h_layout.addLayout(title_box)

        h_layout.addStretch()

        btn_new_bill = QPushButton("+ New Bill")
        btn_new_bill.setStyleSheet("""
            QPushButton {
                background: #0F172A; color: #FFFFFF; border: none;
                border-radius: 6px; padding: 7px 16px; font-weight: 700; font-size: 12px;
            }
            QPushButton:hover { background: #1E293B; }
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

        # Date Range Filter Bar
        filter_card = QFrame()
        filter_card.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px;")
        f_layout = QHBoxLayout(filter_card)
        f_layout.setContentsMargins(16, 10, 16, 10)
        f_layout.setSpacing(12)

        lbl_f = QLabel("Filter Period:")
        lbl_f.setStyleSheet("font-weight: 700; font-size: 12px; color: #334155;")
        f_layout.addWidget(lbl_f)

        self.date_from = DropdownCalendarEdit(QDate.currentDate().addMonths(-1))
        self.date_from.dateChanged.connect(self.refresh)
        f_layout.addWidget(self.date_from)

        lbl_t = QLabel("to")
        lbl_t.setStyleSheet("font-size: 12px; color: #64748B;")
        f_layout.addWidget(lbl_t)

        self.date_to = DropdownCalendarEdit(QDate.currentDate())
        self.date_to.dateChanged.connect(self.refresh)
        f_layout.addWidget(self.date_to)

        btn_m = QPushButton("This Month")
        btn_m.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 8px; font-size: 11px;")
        btn_m.clicked.connect(self._set_this_month)
        f_layout.addWidget(btn_m)

        btn_fy = QPushButton("This FY")
        btn_fy.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 8px; font-size: 11px;")
        btn_fy.clicked.connect(self._set_this_fy)
        f_layout.addWidget(btn_fy)

        btn_all = QPushButton("All Time")
        btn_all.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 4px; padding: 4px 8px; font-size: 11px;")
        btn_all.clicked.connect(self._set_all_time)
        f_layout.addWidget(btn_all)

        f_layout.addStretch()

        btn_ref = QPushButton("⟳ Refresh")
        btn_ref.setStyleSheet("background: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 6px; padding: 5px 12px; font-weight: 600;")
        btn_ref.clicked.connect(self.refresh)
        f_layout.addWidget(btn_ref)

        body_layout.addWidget(filter_card)

        # ── 6 KPI Cards Grid ──────────────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)

        self.kpi_bills = self._create_kpi_card("Purchase Bills", "0", "₹ 0.00 in period", "#0F172A")
        self.kpi_payables = self._create_kpi_card("Outstanding Payables", "₹ 0.00", "Total unpaid balances", "#DC2626")
        self.kpi_advances = self._create_kpi_card("Supplier Advances", "₹ 0.00", "Held with suppliers (1050)", "#7C3AED")
        self.kpi_due7 = self._create_kpi_card("Due in 7 Days", "0 bills", "₹ 0.00 upcoming", "#D97706")
        self.kpi_overdue = self._create_kpi_card("Overdue Bills", "0 bills", "₹ 0.00 past due", "#E11D48")
        self.kpi_paid_month = self._create_kpi_card("Paid This Month", "0 vouchers", "₹ 0.00 outgoing", "#059669")

        kpi_row.addWidget(self.kpi_bills)
        kpi_row.addWidget(self.kpi_payables)
        kpi_row.addWidget(self.kpi_advances)
        kpi_row.addWidget(self.kpi_due7)
        kpi_row.addWidget(self.kpi_overdue)
        kpi_row.addWidget(self.kpi_paid_month)

        body_layout.addLayout(kpi_row)

        # ── Tabbed Activity Tables ────────────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border: 1px solid #E2E8F0; border-radius: 8px; background: #FFFFFF; }
            QTabBar::tab {
                background: #F1F5F9; color: #475569; font-weight: 700; font-size: 12px;
                padding: 8px 18px; border-top-left-radius: 6px; border-top-right-radius: 6px;
                margin-right: 4px;
            }
            QTabBar::tab:selected { background: #FFFFFF; color: #0F172A; border-bottom: 2px solid #059669; }
        """)

        # Tab 1: Recent Purchase Bills
        self.table_bills = self._create_styled_table(["Bill #", "Supplier", "Invoice Date", "Due Date", "Grand Total", "Paid", "Balance Due", "Status"])
        self.table_bills.doubleClicked.connect(self._on_bill_double_clicked)
        self.tabs.addTab(self.table_bills, "📑 Recent Purchase Bills")

        # Tab 2: Recent Supplier Payments
        self.table_payments = self._create_styled_table(["Voucher #", "Supplier", "Date", "Tender Mode(s)", "Total Paid", "Allocated", "Advance Created", "Status"])
        self.table_payments.doubleClicked.connect(self._on_payment_double_clicked)
        self.tabs.addTab(self.table_payments, "💳 Recent Supplier Payments")

        # Tab 3: Overdue Bills Queue
        self.table_overdue = self._create_styled_table(["Bill #", "Supplier", "Invoice Date", "Due Date", "Grand Total", "Balance Overdue", "Actions"])
        self.table_overdue.doubleClicked.connect(self._on_overdue_double_clicked)
        self.tabs.addTab(self.table_overdue, "⚠️ Overdue Bills Alert Queue")

        body_layout.addWidget(self.tabs)
        root.addWidget(body)

    def _create_kpi_card(self, title: str, main_val: str, sub: str, val_color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;")
        l = QVBoxLayout(card)
        l.setContentsMargins(14, 12, 14, 12)
        l.setSpacing(2)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B; text-transform: uppercase;")
        l.addWidget(lbl_t)

        lbl_m = QLabel(main_val)
        lbl_m.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {val_color};")
        card.main_label = lbl_m
        l.addWidget(lbl_m)

        lbl_s = QLabel(sub)
        lbl_s.setStyleSheet("font-size: 11px; color: #94A3B8;")
        card.sub_label = lbl_s
        l.addWidget(lbl_s)

        return card

    def _create_styled_table(self, headers) -> QTableWidget:
        t = QTableWidget()
        t.setColumnCount(len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF; alternate-background-color: #F8FAFC;
                border: none; gridline-color: #F1F5F9;
            }
            QHeaderView::section {
                background-color: #F1F5F9; color: #475569; font-weight: 700;
                font-size: 11px; text-transform: uppercase; border: none;
                border-bottom: 2px solid #CBD5E1; padding: 6px 8px;
            }
            QTableWidget::item { padding: 6px 8px; font-size: 12px; }
            QTableWidget::item:selected { background-color: #E2E8F0; color: #0F172A; }
        """)
        t.horizontalHeader().setStretchLastSection(True)
        for i in range(len(headers) - 1):
            t.horizontalHeader().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        return t

    def _apply_date_range(self, d_from: QDate, d_to: QDate):
        self.date_from.blockSignals(True)
        self.date_to.blockSignals(True)
        self.date_from.setDate(d_from)
        self.date_to.setDate(d_to)
        self.date_from.blockSignals(False)
        self.date_to.blockSignals(False)
        self.refresh()

    def _set_this_month(self):
        today = QDate.currentDate()
        self._apply_date_range(QDate(today.year(), today.month(), 1), today)

    def _set_this_fy(self):
        today = QDate.currentDate()
        fy_year = today.year() if today.month() >= 4 else today.year() - 1
        self._apply_date_range(QDate(fy_year, 4, 1), today)

    def _set_all_time(self):
        self._apply_date_range(QDate(2020, 1, 1), QDate.currentDate().addYears(1))

    def refresh(self):
        from_str = self.date_from.date().toString("yyyy-MM-dd")
        to_str = self.date_to.date().toString("yyyy-MM-dd")

        try:
            data = db.get_purchase_overview_kpis(from_date=from_str, to_date=to_str)
        except Exception as e:
            show_friendly_error(self, "Failed to load overview data", e)
            return

        # 1. Update KPIs
        self.kpi_bills.main_label.setText(str(data["bills_count"]))
        self.kpi_bills.sub_label.setText(f"{_fmt(data['bills_val_rupees'])} in period")

        self.kpi_payables.main_label.setText(_fmt(data["outstanding_payables_rupees"]))

        self.kpi_advances.main_label.setText(_fmt(data["advances_held_rupees"]))

        self.kpi_due7.main_label.setText(f"{data['due_7_days_count']} bills")
        self.kpi_due7.sub_label.setText(f"{_fmt(data['due_7_days_val_rupees'])} due")

        self.kpi_overdue.main_label.setText(f"{data['overdue_bills_count']} bills")
        self.kpi_overdue.sub_label.setText(f"{_fmt(data['overdue_bills_val_rupees'])} overdue")

        self.kpi_paid_month.main_label.setText(f"{data['month_payments_count']} vouchers")
        self.kpi_paid_month.sub_label.setText(f"{_fmt(data['month_payments_val_rupees'])} paid")

        # 2. Populate Recent Bills
        recent_bills = data["recent_bills"]
        self.table_bills.setRowCount(len(recent_bills))
        for r, b in enumerate(recent_bills):
            it_no = QTableWidgetItem(b["bill_no"])
            it_no.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_no.setData(Qt.ItemDataRole.UserRole, b["id"])

            it_sup = QTableWidgetItem(b["supplier_name"])
            it_date = QTableWidgetItem(b["invoice_date"] or "—")
            it_due = QTableWidgetItem(b["due_date"] or "—")

            it_gt = QTableWidgetItem(_fmt(b["grand_total_rupees"]))
            it_gt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_gt.setFont(QFont("Arial", 11, QFont.Weight.DemiBold))

            it_pd = QTableWidgetItem(_fmt(b["paid_rupees"]))
            it_pd.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            it_bal = QTableWidgetItem(_fmt(b["balance_rupees"]))
            it_bal.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if b["balance_rupees"] > 0:
                it_bal.setForeground(QColor("#DC2626"))
                it_bal.setFont(QFont("Arial", 11, QFont.Weight.Bold))

            it_st = QTableWidgetItem(b["status"])
            it_st.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if b["status"] == "CANCELLED":
                it_st.setForeground(QColor("#94A3B8"))
            elif b["balance_rupees"] == 0:
                it_st.setForeground(QColor("#059669"))
            else:
                it_st.setForeground(QColor("#EA580C"))

            self.table_bills.setItem(r, 0, it_no)
            self.table_bills.setItem(r, 1, it_sup)
            self.table_bills.setItem(r, 2, it_date)
            self.table_bills.setItem(r, 3, it_due)
            self.table_bills.setItem(r, 4, it_gt)
            self.table_bills.setItem(r, 5, it_pd)
            self.table_bills.setItem(r, 6, it_bal)
            self.table_bills.setItem(r, 7, it_st)
            self.table_bills.setRowHeight(r, 36)

        # 3. Populate Recent Payments
        recent_pay = data["recent_payments"]
        self.table_payments.setRowCount(len(recent_pay))
        for r, p in enumerate(recent_pay):
            it_vno = QTableWidgetItem(p["voucher_no"])
            it_vno.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_vno.setData(Qt.ItemDataRole.UserRole, p["id"])

            it_sup = QTableWidgetItem(p["supplier_name"])
            it_date = QTableWidgetItem(p["payment_date"])
            it_mode = QTableWidgetItem(p["tender_modes"])

            it_tot = QTableWidgetItem(_fmt(p["total_amount_rupees"]))
            it_tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_tot.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_tot.setForeground(QColor("#059669"))

            it_alloc = QTableWidgetItem(_fmt(p["allocated_paise"] / 100.0))
            it_alloc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            it_adv = QTableWidgetItem(_fmt(p["advance_paise"] / 100.0) if p["advance_paise"] else "—")
            it_adv.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if p["advance_paise"] > 0:
                it_adv.setForeground(QColor("#7C3AED"))

            it_st = QTableWidgetItem(p["status"])
            it_st.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if p["status"] == "CANCELLED":
                it_st.setForeground(QColor("#94A3B8"))
            else:
                it_st.setForeground(QColor("#059669"))

            self.table_payments.setItem(r, 0, it_vno)
            self.table_payments.setItem(r, 1, it_sup)
            self.table_payments.setItem(r, 2, it_date)
            self.table_payments.setItem(r, 3, it_mode)
            self.table_payments.setItem(r, 4, it_tot)
            self.table_payments.setItem(r, 5, it_alloc)
            self.table_payments.setItem(r, 6, it_adv)
            self.table_payments.setItem(r, 7, it_st)
            self.table_payments.setRowHeight(r, 36)

        # 4. Populate Overdue Queue
        overdue_bills = data["overdue_bills"]
        self.table_overdue.setRowCount(len(overdue_bills))
        for r, ob in enumerate(overdue_bills):
            it_no = QTableWidgetItem(ob["bill_no"])
            it_no.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_no.setData(Qt.ItemDataRole.UserRole, ob["id"])

            it_sup = QTableWidgetItem(f"{ob['supplier_code']} — {ob['supplier_name']}")
            it_date = QTableWidgetItem(ob["invoice_date"])

            it_due = QTableWidgetItem(f"⚠️ {ob['due_date']}")
            it_due.setForeground(QColor("#DC2626"))
            it_due.setFont(QFont("Arial", 11, QFont.Weight.Bold))

            it_gt = QTableWidgetItem(_fmt(ob["grand_total_paise"] / 100.0))
            it_gt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            it_bal = QTableWidgetItem(_fmt(ob["balance_rupees"]))
            it_bal.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_bal.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_bal.setForeground(QColor("#DC2626"))

            # Quick Pay Action Widget
            act_w = QWidget()
            act_l = QHBoxLayout(act_w)
            act_l.setContentsMargins(4, 2, 4, 2)
            btn_pay = QPushButton("Pay Now")
            btn_pay.setStyleSheet("""
                background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE;
                border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 11px;
            """)
            btn_pay.clicked.connect(lambda _, b_id=ob["id"]: self._on_pay_bill(b_id))
            act_l.addWidget(btn_pay)

            self.table_overdue.setItem(r, 0, it_no)
            self.table_overdue.setItem(r, 1, it_sup)
            self.table_overdue.setItem(r, 2, it_date)
            self.table_overdue.setItem(r, 3, it_due)
            self.table_overdue.setItem(r, 4, it_gt)
            self.table_overdue.setItem(r, 5, it_bal)
            self.table_overdue.setCellWidget(r, 6, act_w)
            self.table_overdue.setRowHeight(r, 38)

    def _on_bill_double_clicked(self, index):
        row = index.row()
        item = self.table_bills.item(row, 0)
        if not item:
            return
        bid = item.data(Qt.ItemDataRole.UserRole)
        if bid:
            dlg = PurchaseBillDetailsDialog(self, bill_id=bid)
            dlg.exec()

    def _on_payment_double_clicked(self, index):
        row = index.row()
        item = self.table_payments.item(row, 0)
        if not item:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        if pid:
            dlg = PaymentVoucherDetailsDialog(self, payment_id=pid)
            dlg.exec()

    def _on_overdue_double_clicked(self, index):
        row = index.row()
        item = self.table_overdue.item(row, 0)
        if not item:
            return
        bid = item.data(Qt.ItemDataRole.UserRole)
        if bid:
            dlg = PurchaseBillDetailsDialog(self, bill_id=bid)
            dlg.exec()

    def _on_pay_bill(self, bill_id: int):
        bill = db.fetchone("SELECT supplier_id FROM purchase_bills WHERE id = ?", (bill_id,))
        sid = bill["supplier_id"] if bill else None
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=sid, preselected_bill_id=bill_id)
        if dlg.exec():
            self.refresh()

    def _on_new_bill(self):
        dlg = PurchaseBillDialog(self)
        if dlg.exec():
            self.refresh()

    def _on_record_payment(self):
        dlg = PaymentVoucherDialog(self)
        if dlg.exec():
            self.refresh()
