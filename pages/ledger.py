"""
pages/ledger.py — Customer & Supplier Double-Entry Ledger for Falcon EV Showroom.
Supports running balances, invoice-wise payment allocations, advance credit tracking,
date filtering, reference search, CSV/PDF statement exports, and persistent selector states.
"""
import os
import csv
from datetime import datetime
from decimal import Decimal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QTabWidget, QFileDialog, QAbstractItemView, QDateEdit,
    QScrollArea, QDoubleSpinBox, QTableWidgetSelectionRange,
    QCalendarWidget, QSizePolicy
)
from PyQt6.QtCore import Qt, QSize, QDate, QPointF, QEvent
from PyQt6.QtGui import QColor, QFont, QMouseEvent
import database as db
import icons
from error_utils import show_friendly_error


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
        self.setFixedWidth(155)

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
                    border: 1px solid #334155;
                    border-radius: 4px;
                    font-size: 12px;
                    font-weight: 600;
                }
                QCalendarWidget QTableView {
                    background-color: #FFFFFF;
                    selection-background-color: #059669;
                    selection-color: #FFFFFF;
                    font-size: 12px;
                    color: #1E293B;
                    alternate-background-color: #F8FAFC;
                }
                QCalendarWidget QTableView::item:hover {
                    background-color: #D1FAE5;
                    color: #065F46;
                }
                QCalendarWidget QTableView:disabled {
                    color: #94A3B8;
                }
            """)

        # Leading calendar icon inside line edit
        le = self.findChild(QLineEdit)
        if le:
            le.setCursor(Qt.CursorShape.PointingHandCursor)
            act = le.addAction(
                icons.get_icon("calendar", "#059669", "#059669", 14),
                QLineEdit.ActionPosition.LeadingPosition
            )
            act.triggered.connect(self.showCalendarPopup)
            le.installEventFilter(self)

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
                padding-left: 2px;
                padding-right: 22px;
                font-size: 12px;
                font-weight: 600;
                color: #0F172A;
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

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            self.showCalendarPopup()
            return True
        return super().eventFilter(obj, event)

    def showCalendarPopup(self):
        cal = self.calendarWidget()
        if cal and not cal.isVisible():
            arrow_pos = QPointF(self.width() - 8, self.height() / 2)
            evt_press = QMouseEvent(
                QEvent.Type.MouseButtonPress, arrow_pos,
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier
            )
            evt_release = QMouseEvent(
                QEvent.Type.MouseButtonRelease, arrow_pos,
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier
            )
            self.event(evt_press)
            self.event(evt_release)


def _fmt(val) -> str:
    return db.format_currency(val)


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(140)
    lbl.setStyleSheet(
        "font-size: 11px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.5px; border: none; background: transparent;"
    )
    return lbl


# ─── Customer Payment & Allocation Dialog ────────────────────────────────────

class CustomerPaymentDialog(QDialog):
    def __init__(self, parent=None, preselected_customer_id=None):
        super().__init__(parent)
        self._customer_id = preselected_customer_id
        self._unpaid_invoices = []
        self._alloc_spinboxes = {}
        self.setWindowTitle("Record Customer Payment & Invoice Allocation")
        self.setMinimumWidth(680)
        self.setMinimumHeight(540)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header Title
        t = QLabel("Record Customer Payment & Allocation")
        t.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record receipts, settle specific pending invoices, or register unallocated advance credits.")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(t)
        root.addWidget(sub)

        # Form
        form = QFormLayout()
        form.setSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.cust_combo = QComboBox()
        self.cust_combo.setFixedHeight(36)
        self._customers = db.fetchall("SELECT id, name, phone FROM customers WHERE is_archived = 0 ORDER BY name")
        sel_idx = 0
        for i, c in enumerate(self._customers):
            summary = db.get_customer_financial_summary(c["id"])
            net = summary["net_balance"]
            if net > 0:
                bal_str = f"Due: {_fmt(net)}"
            elif net < 0:
                bal_str = f"Advance: {_fmt(abs(net))}"
            else:
                bal_str = "Cleared"
            self.cust_combo.addItem(f"{c['name']} ({c.get('phone','')}) — {bal_str}", c["id"])
            if self._customer_id and c["id"] == self._customer_id:
                sel_idx = i

        if self._customers:
            self.cust_combo.setCurrentIndex(sel_idx)
        self.cust_combo.currentIndexChanged.connect(self._on_customer_changed)
        form.addRow(_field_label("CUSTOMER *"), self.cust_combo)

        # Amount Row
        amt_row = QHBoxLayout()
        amt_row.setSpacing(10)

        self.amt_edit = QLineEdit()
        self.amt_edit.setFixedHeight(36)
        self.amt_edit.setPlaceholderText("Total Payment Amount (₹)")
        self.amt_edit.textChanged.connect(self._update_allocation_summary)
        amt_row.addWidget(self.amt_edit, 1)

        auto_btn = QPushButton(" Auto-Allocate (Oldest First)")
        auto_btn.setFixedHeight(36)
        auto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        auto_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;
                font-weight: 700; font-size: 11px; padding: 0 12px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; }
        """)
        auto_btn.clicked.connect(self._auto_allocate)
        amt_row.addWidget(auto_btn)

        form.addRow(_field_label("AMOUNT (₹) *"), amt_row)

        self.method_combo = QComboBox()
        self.method_combo.setFixedHeight(36)
        self.method_combo.addItems(["Cash", "UPI / QR", "Credit / Debit Card", "Bank Transfer / NEFT", "Cheque"])
        form.addRow(_field_label("PAYMENT METHOD"), self.method_combo)

        self.ref_edit = QLineEdit()
        self.ref_edit.setFixedHeight(36)
        self.ref_edit.setPlaceholderText("Receipt # / UPI Ref # / Cheque #")
        form.addRow(_field_label("REFERENCE #"), self.ref_edit)

        self.notes_edit = QLineEdit()
        self.notes_edit.setFixedHeight(36)
        self.notes_edit.setPlaceholderText("e.g. Settle INV-001 / partial installment")
        form.addRow(_field_label("NOTES / PURPOSE"), self.notes_edit)

        root.addLayout(form)

        # Outstanding Invoices Table Section
        inv_sec_lbl = QLabel("OUTSTANDING INVOICES ALLOCATION")
        inv_sec_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px; margin-top: 6px;")
        root.addWidget(inv_sec_lbl)

        self.inv_table = QTableWidget()
        self.inv_table.setColumnCount(6)
        self.inv_table.setHorizontalHeaderLabels(["Invoice #", "Date", "Total (₹)", "Paid (₹)", "Due (₹)", "Allocate (₹)"])
        ih = self.inv_table.horizontalHeader()
        ih.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in [(1, 100), (2, 100), (3, 100), (4, 100), (5, 120)]:
            ih.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.inv_table.setColumnWidth(col, w)
        self.inv_table.setShowGrid(False)
        self.inv_table.setAlternatingRowColors(True)
        self.inv_table.verticalHeader().setVisible(False)
        self.inv_table.verticalHeader().setDefaultSectionSize(36)
        self.inv_table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1px solid #E2E8F0; border-radius: 6px; font-size: 12px;
            }
            QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid #F1F5F9; color: #1E293B; }
            QHeaderView::section {
                background-color: #F8FAFC; color: #64748B; font-size: 11px; font-weight: 700;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 6px 8px;
            }
        """)
        root.addWidget(self.inv_table, 1)

        # Allocation Summary Badge
        self.summary_badge = QLabel("Enter payment amount to allocate against invoices.")
        self.summary_badge.setStyleSheet(
            "background: #F1F5F9; color: #475569; font-size: 12px; font-weight: 600; "
            "padding: 8px 12px; border-radius: 6px; border: 1px solid #E2E8F0;"
        )
        root.addWidget(self.summary_badge)

        # Footer Buttons
        fl = QHBoxLayout()
        fl.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(36)
        cancel_btn.setStyleSheet("background:#F1F5F9; color:#334155; border:1px solid #CBD5E1; border-radius:6px; font-weight:600; padding: 0 18px;")
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(" Confirm Receipt && Post")
        save_btn.setIcon(icons.get_icon("rupee", "#FFFFFF", "#FFFFFF", 14))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setFixedHeight(36)
        save_btn.setStyleSheet("background:#059669; color:#FFFFFF; border:none; border-radius:6px; font-weight:700; padding: 0 22px;")
        save_btn.clicked.connect(self._save)

        fl.addWidget(cancel_btn)
        fl.addWidget(save_btn)
        root.addLayout(fl)

        self._load_unpaid_invoices()

    def _on_customer_changed(self):
        self._load_unpaid_invoices()
        self._update_allocation_summary()

    def _load_unpaid_invoices(self):
        cid = self.cust_combo.currentData()
        self._unpaid_invoices = []
        self._alloc_spinboxes.clear()
        if not cid:
            self.inv_table.setRowCount(0)
            return

        self._unpaid_invoices = db.get_customer_unpaid_invoices(cid)
        self.inv_table.setRowCount(len(self._unpaid_invoices))

        for ri, inv in enumerate(self._unpaid_invoices):
            self.inv_table.setItem(ri, 0, QTableWidgetItem(inv["invoice_no"]))
            self.inv_table.setItem(ri, 1, QTableWidgetItem(str(inv.get("created_at", ""))[:10]))

            tot_item = QTableWidgetItem(_fmt(inv["total_rupees"]))
            tot_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.inv_table.setItem(ri, 2, tot_item)

            paid_item = QTableWidgetItem(_fmt(inv["paid_rupees"]))
            paid_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            paid_item.setForeground(QColor("#059669"))
            self.inv_table.setItem(ri, 3, paid_item)

            due_item = QTableWidgetItem(_fmt(inv["due_rupees"]))
            due_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            due_item.setForeground(QColor("#DC2626"))
            self.inv_table.setItem(ri, 4, due_item)

            spin = QDoubleSpinBox()
            spin.setRange(0.0, inv["due_rupees"])
            spin.setDecimals(2)
            spin.setSingleStep(100.0)
            spin.setValue(0.0)
            spin.setStyleSheet("background: #FFFFFF; font-weight: 700; border: 1px solid #CBD5E1; border-radius: 4px; padding: 2px 4px;")
            spin.valueChanged.connect(self._update_allocation_summary)
            self._alloc_spinboxes[inv["id"]] = spin
            self.inv_table.setCellWidget(ri, 5, spin)

    def _auto_allocate(self):
        try:
            amt_text = self.amt_edit.text().strip().replace(",", "")
            amt = float(amt_text) if amt_text else 0.0
        except ValueError:
            amt = 0.0

        if amt <= 0:
            QMessageBox.warning(self, "Amount Required", "Please enter a valid payment amount first to auto-allocate.")
            return

        rem = amt
        for inv in self._unpaid_invoices:
            inv_id = inv["id"]
            due = inv["due_rupees"]
            spin = self._alloc_spinboxes.get(inv_id)
            if not spin:
                continue
            if rem <= 0:
                spin.setValue(0.0)
            elif rem >= due:
                spin.setValue(due)
                rem -= due
            else:
                spin.setValue(rem)
                rem = 0.0

        self._update_allocation_summary()

    def _update_allocation_summary(self):
        try:
            amt_text = self.amt_edit.text().strip().replace(",", "")
            tot_amt = float(amt_text) if amt_text else 0.0
        except ValueError:
            tot_amt = 0.0

        tot_alloc = sum(spin.value() for spin in self._alloc_spinboxes.values())
        unallocated = max(0.0, tot_amt - tot_alloc)

        if tot_amt <= 0:
            self.summary_badge.setText("Enter payment amount to allocate against invoices.")
            self.summary_badge.setStyleSheet("background: #F1F5F9; color: #475569; font-size: 12px; font-weight: 600; padding: 8px 12px; border-radius: 6px; border: 1px solid #E2E8F0;")
        elif tot_alloc > tot_amt:
            self.summary_badge.setText(f"⚠ Allocated ({_fmt(tot_alloc)}) exceeds Payment Amount ({_fmt(tot_amt)}) by {_fmt(tot_alloc - tot_amt)}!")
            self.summary_badge.setStyleSheet("background: #FEE2E2; color: #DC2626; font-size: 12px; font-weight: 700; padding: 8px 12px; border-radius: 6px; border: 1px solid #FECACA;")
        elif unallocated > 0:
            self.summary_badge.setText(f"✓ Allocated: {_fmt(tot_alloc)}  |  Unallocated Advance Credit: {_fmt(unallocated)}")
            self.summary_badge.setStyleSheet("background: #EFF6FF; color: #2563EB; font-size: 12px; font-weight: 700; padding: 8px 12px; border-radius: 6px; border: 1px solid #BFDBFE;")
        else:
            self.summary_badge.setText(f"✓ Fully Allocated: {_fmt(tot_alloc)} across selected invoices (0 remaining).")
            self.summary_badge.setStyleSheet("background: #ECFDF5; color: #059669; font-size: 12px; font-weight: 700; padding: 8px 12px; border-radius: 6px; border: 1px solid #A7F3D0;")

    def _save(self):
        cid = self.cust_combo.currentData()
        if not cid:
            return

        try:
            amt_text = self.amt_edit.text().strip().replace(",", "")
            amt = float(amt_text)
            if amt <= 0:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Validation", "Please enter a valid positive payment amount.")
            return

        tot_alloc = sum(spin.value() for spin in self._alloc_spinboxes.values())
        if tot_alloc > amt:
            QMessageBox.warning(self, "Allocation Limit", f"Total allocated ({_fmt(tot_alloc)}) cannot exceed the payment amount ({_fmt(amt)}).")
            return

        allocations = []
        for inv in self._unpaid_invoices:
            inv_id = inv["id"]
            spin = self._alloc_spinboxes.get(inv_id)
            if spin and spin.value() > 0:
                allocations.append({
                    "invoice_id": inv_id,
                    "amount": spin.value()
                })

        try:
            res = db.record_customer_payment_with_allocation(
                customer_id=cid,
                amount=amt,
                allocations=allocations,
                payment_method=self.method_combo.currentText(),
                reference_no=self.ref_edit.text().strip(),
                notes=self.notes_edit.text().strip()
            )
            adv_paise = res["unallocated_advance_paise"]
            adv_msg = f"\nUnallocated Advance Credit: {db.format_currency(adv_paise, from_paise=True)}" if adv_paise > 0 else ""
            QMessageBox.information(
                self, "Payment Recorded",
                f"Successfully recorded payment of {_fmt(amt)}!{adv_msg}\n"
                f"Invoices updated: {len(res['updated_invoices'])}"
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Payment Error", e, context="record customer payment and allocation")


# ─── Main Ledger Page ─────────────────────────────────────────────────────────

class LedgerPage(QWidget):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top Toolbar ───────────────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setFixedHeight(72)
        toolbar.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(28, 12, 28, 12)
        tb.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Financial Ledgers & Statements")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        sub = QLabel("General Ledger, Accounts Receivable, Accounts Payable & Invoice-Wise Allocations")
        sub.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        tb.addLayout(title_box)

        tb.addStretch()

        cust_pay_btn = QPushButton(" Record Customer Payment")
        cust_pay_btn.setIcon(icons.get_icon("rupee", "#FFFFFF", "#FFFFFF", 15))
        cust_pay_btn.setIconSize(QSize(15, 15))
        cust_pay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cust_pay_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 18px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        cust_pay_btn.clicked.connect(self._record_customer_payment)
        tb.addWidget(cust_pay_btn)

        sup_pay_btn = QPushButton(" Record Supplier Payment")
        sup_pay_btn.setIcon(icons.get_icon("rupee", "#FFFFFF", "#FFFFFF", 15))
        sup_pay_btn.setIconSize(QSize(15, 15))
        sup_pay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sup_pay_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563EB; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 18px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #1D4ED8; color: #FFFFFF; }
        """)
        sup_pay_btn.clicked.connect(self._record_supplier_payment)
        tb.addWidget(sup_pay_btn)

        root.addWidget(toolbar)

        # ── Tabs Container ────────────────────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background-color: #F8FAFC; }
            QTabBar::tab {
                background-color: #FFFFFF; color: #64748B; font-weight: 700;
                font-size: 13px; padding: 12px 24px; border: 1px solid #E2E8F0;
                border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px;
                margin-right: 4px;
            }
            QTabBar::tab:selected {
                background-color: #F8FAFC; color: #0F172A; border-bottom: 2px solid #059669;
            }
            QTabBar::tab:hover:!selected { background-color: #F1F5F9; }
        """)

        # Tab 1: Customer Ledger
        self.cust_tab = QWidget()
        self._build_customer_tab(self.cust_tab)
        self.tabs.addTab(self.cust_tab, icons.get_icon("customers", "#059669", "#059669", 16), "Customer Ledger (Receivables)")

        # Tab 2: Supplier Ledger
        self.sup_tab = QWidget()
        self._build_supplier_tab(self.sup_tab)
        self.tabs.addTab(self.sup_tab, icons.get_icon("suppliers", "#059669", "#059669", 16), "Supplier Ledger (Payables)")

        root.addWidget(self.tabs, 1)

    # ─── TAB 1: Customer Ledger ─────────────────────────────────────────────

    def _build_customer_tab(self, parent):
        lay = QVBoxLayout(parent)
        lay.setContentsMargins(28, 16, 28, 20)
        lay.setSpacing(12)

        # Unified Customer Ledger Controls Bar (Two-Row Responsive Layout)
        filter_bar = QFrame()
        filter_bar.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;")
        fb = QVBoxLayout(filter_bar)
        fb.setContentsMargins(14, 10, 14, 10)
        fb.setSpacing(8)

        # Row 1: Entity Selector + Search Box + Export Actions
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        c_lbl = QLabel("CUSTOMER:")
        c_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8; letter-spacing: 0.5px;")
        row1.addWidget(c_lbl)

        self.c_selector = QComboBox()
        self.c_selector.setFixedHeight(32)
        self.c_selector.setMinimumWidth(200)
        self.c_selector.currentIndexChanged.connect(self._refresh_customer_ledger)
        row1.addWidget(self.c_selector)

        self.c_search = QLineEdit()
        self.c_search.setFixedHeight(32)
        self.c_search.setPlaceholderText("Search ref / description / notes...")
        self.c_search.setStyleSheet("""
            QLineEdit {
                background: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 6px;
                padding: 0 10px; font-size: 12px; color: #0F172A;
            }
            QLineEdit:focus { border-color: #2563EB; background: #FFFFFF; }
        """)
        self.c_search.textChanged.connect(self._refresh_customer_ledger)
        row1.addWidget(self.c_search, 1)

        c_pdf_btn = QPushButton(" PDF Statement")
        c_pdf_btn.setIcon(icons.get_icon("printer", "#2563EB", "#1D4ED8", 13))
        c_pdf_btn.setFixedHeight(32)
        c_pdf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        c_pdf_btn.setStyleSheet("background:#EFF6FF; color:#2563EB; border:1px solid #BFDBFE; font-weight:700; padding:0 14px; border-radius:6px; font-size:11.5px;")
        c_pdf_btn.clicked.connect(self._export_customer_pdf)
        row1.addWidget(c_pdf_btn)

        c_export_btn = QPushButton(" CSV")
        c_export_btn.setIcon(icons.get_icon("download", "#334155", "#0F172A", 13))
        c_export_btn.setFixedHeight(32)
        c_export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        c_export_btn.setStyleSheet("background:#FFFFFF; color:#334155; border:1px solid #CBD5E1; font-weight:600; padding:0 14px; border-radius:6px; font-size:11.5px;")
        c_export_btn.clicked.connect(self._export_customer_statement)
        row1.addWidget(c_export_btn)

        fb.addLayout(row1)

        # Row 2: Date Range Filter + Quick Period Presets
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        dr_lbl = QLabel("PERIOD:")
        dr_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8; letter-spacing: 0.5px;")
        row2.addWidget(dr_lbl)

        self.c_from_date = DropdownCalendarEdit()
        self.c_from_date.setFixedHeight(28)
        self.c_from_date.setFixedWidth(120)
        self.c_from_date.setDate(QDate.currentDate().addYears(-1))
        self.c_from_date.dateChanged.connect(self._refresh_customer_ledger)
        row2.addWidget(self.c_from_date)

        lbl_arr = QLabel("➔")
        lbl_arr.setStyleSheet("color: #94A3B8; font-size: 11px;")
        row2.addWidget(lbl_arr)

        self.c_to_date = DropdownCalendarEdit()
        self.c_to_date.setFixedHeight(28)
        self.c_to_date.setFixedWidth(120)
        self.c_to_date.setDate(QDate.currentDate())
        self.c_to_date.dateChanged.connect(self._refresh_customer_ledger)
        row2.addWidget(self.c_to_date)

        for name, days in [("All Time", None), ("This Month", 30), ("Last 7D", 7)]:
            btn = QPushButton(name)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("background:#F1F5F9; color:#475569; border:1px solid #E2E8F0; font-size:11px; font-weight:600; padding:0 10px; border-radius:5px;")
            btn.clicked.connect(lambda _, d=days: self._set_c_preset(d))
            row2.addWidget(btn)

        row2.addStretch()
        fb.addLayout(row2)

        lay.addWidget(filter_bar)

        # 4 Summary Cards Row (Total Invoices, Total Payments, Outstanding Due, Advance Credit)
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self.c_card_billed  = self._make_card("TOTAL INVOICES", "₹ 0.00", "#2563EB")
        self.c_card_paid    = self._make_card("PAYMENTS RECEIVED", "₹ 0.00", "#059669")
        self.c_card_due     = self._make_card("OUTSTANDING DUE", "₹ 0.00", "#DC2626")
        self.c_card_advance = self._make_card("ADVANCE / CREDIT", "₹ 0.00", "#7C3AED")
        cards_row.addWidget(self.c_card_billed, 1)
        cards_row.addWidget(self.c_card_paid, 1)
        cards_row.addWidget(self.c_card_due, 1)
        cards_row.addWidget(self.c_card_advance, 1)
        lay.addLayout(cards_row)

        # Statement Table (7 columns)
        self.c_table = QTableWidget()
        self.c_table.setColumnCount(7)
        self.c_table.setHorizontalHeaderLabels([
            "Date & Time", "Transaction Type", "Invoice / Ref No", "Description / Notes",
            "Debit (₹)", "Credit (₹)", "Balance (₹)"
        ])

        self.c_table.setShowGrid(False)
        self.c_table.setAlternatingRowColors(True)
        self.c_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.c_table.verticalHeader().setVisible(False)
        self.c_table.verticalHeader().setDefaultSectionSize(38)
        self.c_table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1px solid #E2E8F0; border-radius: 8px; font-size: 12px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; color: #1E293B; }
            QHeaderView::section {
                background-color: #F8FAFC; color: #64748B; font-size: 11px; font-weight: 700;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 8px 10px;
            }
        """)
        self._configure_statement_table(self.c_table)
        lay.addWidget(self.c_table, 1)

    def _set_c_preset(self, days):
        self.c_from_date.blockSignals(True)
        self.c_to_date.blockSignals(True)
        today = QDate.currentDate()
        self.c_to_date.setDate(today)
        if days is None:
            self.c_from_date.setDate(QDate(2020, 1, 1))
        elif days == 30:
            self.c_from_date.setDate(QDate(today.year(), today.month(), 1))
        else:
            self.c_from_date.setDate(today.addDays(-days))
        self.c_from_date.blockSignals(False)
        self.c_to_date.blockSignals(False)
        self._refresh_customer_ledger()

    def _clear_c_filters(self):
        self.c_search.clear()
        self._set_c_preset(None)

    # ─── TAB 2: Supplier Ledger ─────────────────────────────────────────────

    def _build_supplier_tab(self, parent):
        lay = QVBoxLayout(parent)
        lay.setContentsMargins(28, 16, 28, 20)
        lay.setSpacing(12)

        # Unified Supplier Ledger Controls Bar (Two-Row Responsive Layout)
        filter_bar = QFrame()
        filter_bar.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px;")
        fb = QVBoxLayout(filter_bar)
        fb.setContentsMargins(14, 10, 14, 10)
        fb.setSpacing(8)

        # Row 1: Entity Selector + Search Box + Export Actions
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        s_lbl = QLabel("SUPPLIER:")
        s_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8; letter-spacing: 0.5px;")
        row1.addWidget(s_lbl)

        self.s_selector = QComboBox()
        self.s_selector.setFixedHeight(32)
        self.s_selector.setMinimumWidth(200)
        self.s_selector.currentIndexChanged.connect(self._refresh_supplier_ledger)
        row1.addWidget(self.s_selector)

        self.s_search = QLineEdit()
        self.s_search.setFixedHeight(32)
        self.s_search.setPlaceholderText("Search bill / description / notes...")
        self.s_search.setStyleSheet("""
            QLineEdit {
                background: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 6px;
                padding: 0 10px; font-size: 12px; color: #0F172A;
            }
            QLineEdit:focus { border-color: #2563EB; background: #FFFFFF; }
        """)
        self.s_search.textChanged.connect(self._refresh_supplier_ledger)
        row1.addWidget(self.s_search, 1)

        s_pdf_btn = QPushButton(" PDF Statement")
        s_pdf_btn.setIcon(icons.get_icon("printer", "#2563EB", "#1D4ED8", 13))
        s_pdf_btn.setFixedHeight(32)
        s_pdf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        s_pdf_btn.setStyleSheet("background:#EFF6FF; color:#2563EB; border:1px solid #BFDBFE; font-weight:700; padding:0 14px; border-radius:6px; font-size:11.5px;")
        s_pdf_btn.clicked.connect(self._export_supplier_pdf)
        row1.addWidget(s_pdf_btn)

        s_export_btn = QPushButton(" CSV")
        s_export_btn.setIcon(icons.get_icon("download", "#334155", "#0F172A", 13))
        s_export_btn.setFixedHeight(32)
        s_export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        s_export_btn.setStyleSheet("background:#FFFFFF; color:#334155; border:1px solid #CBD5E1; font-weight:600; padding:0 14px; border-radius:6px; font-size:11.5px;")
        s_export_btn.clicked.connect(self._export_supplier_statement)
        row1.addWidget(s_export_btn)

        fb.addLayout(row1)

        # Row 2: Date Range Filter + Quick Period Presets
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        dr_lbl = QLabel("PERIOD:")
        dr_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8; letter-spacing: 0.5px;")
        row2.addWidget(dr_lbl)

        self.s_from_date = DropdownCalendarEdit()
        self.s_from_date.setFixedHeight(28)
        self.s_from_date.setFixedWidth(120)
        self.s_from_date.setDate(QDate.currentDate().addYears(-1))
        self.s_from_date.dateChanged.connect(self._refresh_supplier_ledger)
        row2.addWidget(self.s_from_date)

        lbl_arr = QLabel("➔")
        lbl_arr.setStyleSheet("color: #94A3B8; font-size: 11px;")
        row2.addWidget(lbl_arr)

        self.s_to_date = DropdownCalendarEdit()
        self.s_to_date.setFixedHeight(28)
        self.s_to_date.setFixedWidth(120)
        self.s_to_date.setDate(QDate.currentDate())
        self.s_to_date.dateChanged.connect(self._refresh_supplier_ledger)
        row2.addWidget(self.s_to_date)

        for name, days in [("All Time", None), ("This Month", 30), ("Last 7D", 7)]:
            btn = QPushButton(name)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("background:#F1F5F9; color:#475569; border:1px solid #E2E8F0; font-size:11px; font-weight:600; padding:0 10px; border-radius:5px;")
            btn.clicked.connect(lambda _, d=days: self._set_s_preset(d))
            row2.addWidget(btn)

        row2.addStretch()
        fb.addLayout(row2)

        lay.addWidget(filter_bar)

        # 4 Summary Cards Row (Total Purchases, Total Paid, Outstanding Payable, Advance Credit)
        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        self.s_card_purchases = self._make_card("TOTAL PURCHASES", "₹ 0.00", "#2563EB")
        self.s_card_paid      = self._make_card("PAYMENTS MADE", "₹ 0.00", "#059669")
        self.s_card_due       = self._make_card("OUTSTANDING PAYABLE", "₹ 0.00", "#DC2626")
        self.s_card_advance   = self._make_card("ADVANCE / CREDIT", "₹ 0.00", "#7C3AED")
        cards_row.addWidget(self.s_card_purchases, 1)
        cards_row.addWidget(self.s_card_paid, 1)
        cards_row.addWidget(self.s_card_due, 1)
        cards_row.addWidget(self.s_card_advance, 1)
        lay.addLayout(cards_row)

        # Statement Table
        self.s_table = QTableWidget()
        self.s_table.setColumnCount(7)
        self.s_table.setHorizontalHeaderLabels([
            "Date & Time", "Transaction Type", "Bill / Ref No", "Description / Notes",
            "Debit (₹)", "Credit (₹)", "Balance (₹)"
        ])

        self.s_table.setShowGrid(False)
        self.s_table.setAlternatingRowColors(True)
        self.s_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.s_table.verticalHeader().setVisible(False)
        self.s_table.verticalHeader().setDefaultSectionSize(38)
        self.s_table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1px solid #E2E8F0; border-radius: 8px; font-size: 12px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; color: #1E293B; }
            QHeaderView::section {
                background-color: #F8FAFC; color: #64748B; font-size: 11px; font-weight: 700;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 8px 10px;
            }
        """)
        self._configure_statement_table(self.s_table)
        lay.addWidget(self.s_table, 1)

    @staticmethod
    def _configure_statement_table(table: QTableWidget):
        """Ensure statement columns fit full uppercase header labels without clipping."""
        hdr = table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        col_widths = [(0, 124), (1, 154), (2, 136), (4, 88), (5, 94), (6, 108)]
        for col, min_w in col_widths:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, max(min_w, hdr.sectionSizeHint(col) + 8))

    def _set_s_preset(self, days):
        self.s_from_date.blockSignals(True)
        self.s_to_date.blockSignals(True)
        today = QDate.currentDate()
        self.s_to_date.setDate(today)
        if days is None:
            self.s_from_date.setDate(QDate(2020, 1, 1))
        elif days == 30:
            self.s_from_date.setDate(QDate(today.year(), today.month(), 1))
        else:
            self.s_from_date.setDate(today.addDays(-days))
        self.s_from_date.blockSignals(False)
        self.s_to_date.blockSignals(False)
        self._refresh_supplier_ledger()

    def _clear_s_filters(self):
        self.s_search.clear()
        self._set_s_preset(None)

    # ─── Helpers & Card Factory ─────────────────────────────────────────────

    def _make_card(self, title: str, val: str, accent: str) -> QFrame:
        card = QFrame()
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        card.setStyleSheet(f"background-color: #FFFFFF; border: 1px solid #E2E8F0; border-left: 4px solid {accent}; border-radius: 8px;")
        l = QVBoxLayout(card)
        l.setContentsMargins(12, 10, 12, 10)
        l.setSpacing(3)
        top_row = QHBoxLayout()
        top_row.setSpacing(4)
        t = QLabel(title)
        t.setWordWrap(True)
        t.setStyleSheet("font-size: 9.5px; font-weight: 700; color: #64748B; letter-spacing: 0.3px; border: none; background: transparent;")
        top_row.addWidget(t, 1)
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("rupee", accent, 13))
        ic.setStyleSheet("border: none; background: transparent;")
        top_row.addWidget(ic)
        l.addLayout(top_row)
        v = QLabel(val)
        v.setObjectName("val")
        v.setStyleSheet(f"font-size: 16px; font-weight: 800; color: {accent}; border: none; background: transparent;")
        l.addWidget(v)
        return card

    # ─── Selector Loading with Persistent State ─────────────────────────────

    def _load_selectors(self):
        """Loads customer and supplier dropdowns while strictly preserving currently selected ID."""
        curr_c_id = self.c_selector.currentData()
        curr_s_id = self.s_selector.currentData()

        # Reload customers
        self.c_selector.blockSignals(True)
        self.c_selector.clear()
        custs = db.fetchall("SELECT id, name, phone FROM customers WHERE is_archived = 0 ORDER BY name")
        for c in custs:
            summary = db.get_customer_financial_summary(c["id"])
            net = summary["net_balance"]
            if net > 0:
                due_lbl = f"Due: {_fmt(net)}"
            elif net < 0:
                due_lbl = f"Advance: {_fmt(abs(net))}"
            else:
                due_lbl = "Cleared"
            self.c_selector.addItem(f"{c['name']} ({c.get('phone','')}) — {due_lbl}", c["id"])

        if curr_c_id is not None:
            idx = self.c_selector.findData(curr_c_id)
            if idx >= 0:
                self.c_selector.setCurrentIndex(idx)
        self.c_selector.blockSignals(False)

        # Reload suppliers
        self.s_selector.blockSignals(True)
        self.s_selector.clear()
        sups = db.fetchall("SELECT id, name, supplier_type FROM suppliers WHERE is_archived = 0 ORDER BY name")
        for s in sups:
            summary = db.get_supplier_financial_summary(s["id"])
            net = summary["net_balance"]
            if net > 0:
                pay_lbl = f"Payable: {_fmt(net)}"
            elif net < 0:
                pay_lbl = f"Advance: {_fmt(abs(net))}"
            else:
                pay_lbl = "Settled"
            self.s_selector.addItem(f"{s['name']} — {pay_lbl}", s["id"])

        if curr_s_id is not None:
            idx = self.s_selector.findData(curr_s_id)
            if idx >= 0:
                self.s_selector.setCurrentIndex(idx)
        self.s_selector.blockSignals(False)

    # ─── Refresh Customer Ledger ────────────────────────────────────────────

    def _refresh_customer_ledger(self):
        cid = self.c_selector.currentData()
        if not cid:
            self.c_table.setRowCount(0)
            self.c_card_billed.findChild(QLabel, "val").setText("₹ 0.00")
            self.c_card_paid.findChild(QLabel, "val").setText("₹ 0.00")
            self.c_card_due.findChild(QLabel, "val").setText("₹ 0.00")
            self.c_card_advance.findChild(QLabel, "val").setText("₹ 0.00")
            return

        # Overall summary cards
        summary = db.get_customer_financial_summary(cid)
        self.c_card_billed.findChild(QLabel, "val").setText(_fmt(summary["total_invoices"]))
        self.c_card_paid.findChild(QLabel, "val").setText(_fmt(summary["total_payments"]))
        self.c_card_due.findChild(QLabel, "val").setText(_fmt(summary["outstanding_due"]))
        self.c_card_advance.findChild(QLabel, "val").setText(_fmt(summary["advance_credit"]))

        # Filtered Statement
        from_str = self.c_from_date.date().toString("yyyy-MM-dd")
        to_str = self.c_to_date.date().toString("yyyy-MM-dd")
        if from_str > to_str:
            from_str, to_str = to_str, from_str
        search_txt = self.c_search.text().strip()

        statement = db.get_customer_statement(cid, start_date=from_str, end_date=to_str, search=search_txt)
        self.c_table.setRowCount(len(statement))

        # Color mapping for transaction badges
        color_map = {
            "INVOICE": "#2563EB",
            "PAYMENT": "#059669",
            "OPENING": "#475569",
            "CREDIT_NOTE": "#7C3AED",
            "ADVANCE": "#D97706",
            "ADVANCE_REFUND": "#E11D48",
        }

        for ri, row in enumerate(statement):
            ttype = row["tx_type"]
            self.c_table.setItem(ri, 0, QTableWidgetItem(str(row.get("tx_date", ""))[:16]))

            type_item = QTableWidgetItem(ttype)
            f = QFont(); f.setWeight(QFont.Weight.Bold); type_item.setFont(f)
            type_item.setForeground(QColor(color_map.get(ttype, "#2563EB")))
            self.c_table.setItem(ri, 1, type_item)

            self.c_table.setItem(ri, 2, QTableWidgetItem(row.get("reference_no", "") or "—"))
            self.c_table.setItem(ri, 3, QTableWidgetItem(f"{row.get('payment_method','')} {row.get('notes','')}".strip() or "—"))

            # Debit
            d_val = row["debit"]
            d_item = QTableWidgetItem(_fmt(d_val) if d_val > 0 else "")
            d_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.c_table.setItem(ri, 4, d_item)

            # Credit
            c_val = row["credit"]
            c_item = QTableWidgetItem(_fmt(c_val) if c_val > 0 else "")
            c_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            c_item.setForeground(QColor("#059669"))
            self.c_table.setItem(ri, 5, c_item)

            # Running Balance
            r_bal = row["running_balance"]
            b_item = QTableWidgetItem(_fmt(r_bal))
            b_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f_b = QFont(); f_b.setWeight(QFont.Weight.Bold); b_item.setFont(f_b)
            b_item.setForeground(QColor("#DC2626" if r_bal > 0 else "#059669"))
            self.c_table.setItem(ri, 6, b_item)

    # ─── Refresh Supplier Ledger ────────────────────────────────────────────

    def _refresh_supplier_ledger(self):
        sid = self.s_selector.currentData()
        if not sid:
            self.s_table.setRowCount(0)
            self.s_card_purchases.findChild(QLabel, "val").setText("₹ 0.00")
            self.s_card_paid.findChild(QLabel, "val").setText("₹ 0.00")
            self.s_card_due.findChild(QLabel, "val").setText("₹ 0.00")
            self.s_card_advance.findChild(QLabel, "val").setText("₹ 0.00")
            return

        summary = db.get_supplier_financial_summary(sid)
        self.s_card_purchases.findChild(QLabel, "val").setText(_fmt(summary["total_purchases"]))
        self.s_card_paid.findChild(QLabel, "val").setText(_fmt(summary["total_payments"]))
        self.s_card_due.findChild(QLabel, "val").setText(_fmt(summary["outstanding_payable"]))
        self.s_card_advance.findChild(QLabel, "val").setText(_fmt(summary["advance_credit"]))

        from_str = self.s_from_date.date().toString("yyyy-MM-dd")
        to_str = self.s_to_date.date().toString("yyyy-MM-dd")
        if from_str > to_str:
            from_str, to_str = to_str, from_str
        search_txt = self.s_search.text().strip()

        statement = db.get_supplier_statement(sid, start_date=from_str, end_date=to_str, search=search_txt)
        self.s_table.setRowCount(len(statement))

        color_map = {
            "PURCHASE": "#2563EB",
            "PAYMENT": "#059669",
            "OPENING": "#475569",
            "RETURN": "#DC2626",
            "SUPPLIER_CREDIT_NOTE": "#7C3AED",
            "SUPPLIER_ADVANCE": "#0284C7",
            "SUPPLIER_REFUND": "#E11D48",
        }

        for ri, row in enumerate(statement):
            ttype = row["tx_type"]
            self.s_table.setItem(ri, 0, QTableWidgetItem(str(row.get("tx_date", ""))[:16]))

            type_item = QTableWidgetItem(ttype)
            f = QFont(); f.setWeight(QFont.Weight.Bold); type_item.setFont(f)
            type_item.setForeground(QColor(color_map.get(ttype, "#7C3AED")))
            self.s_table.setItem(ri, 1, type_item)

            self.s_table.setItem(ri, 2, QTableWidgetItem(row.get("reference_no", "") or "—"))
            self.s_table.setItem(ri, 3, QTableWidgetItem(f"{row.get('payment_method','')} {row.get('notes','')}".strip() or "—"))

            # Debit
            d_val = row["debit"]
            d_item = QTableWidgetItem(_fmt(d_val) if d_val > 0 else "")
            d_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            d_item.setForeground(QColor("#059669"))
            self.s_table.setItem(ri, 4, d_item)

            # Credit
            c_val = row["credit"]
            c_item = QTableWidgetItem(_fmt(c_val) if c_val > 0 else "")
            c_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.s_table.setItem(ri, 5, c_item)

            # Running Balance
            r_bal = row["running_balance"]
            b_item = QTableWidgetItem(_fmt(r_bal))
            b_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            f_b = QFont(); f_b.setWeight(QFont.Weight.Bold); b_item.setFont(f_b)
            b_item.setForeground(QColor("#DC2626" if r_bal > 0 else "#059669"))
            self.s_table.setItem(ri, 6, b_item)

    # ─── Payment Actions ────────────────────────────────────────────────────

    def _record_customer_payment(self):
        cid = self.c_selector.currentData()
        dlg = CustomerPaymentDialog(self, preselected_customer_id=cid)
        if dlg.exec():
            self._load_selectors()
            self._refresh_customer_ledger()

    def _record_supplier_payment(self):
        from pages.supplier_payments import PaymentVoucherDialog
        sid = self.s_selector.currentData()
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=sid)
        if dlg.exec():
            self._load_selectors()
            self._refresh_supplier_ledger()

    def select_supplier(self, supplier_id):
        self.tabs.setCurrentIndex(1)
        for i in range(self.s_selector.count()):
            if self.s_selector.itemData(i) == supplier_id:
                self.s_selector.setCurrentIndex(i)
                break

    def select_customer(self, customer_id):
        self.tabs.setCurrentIndex(0)
        for i in range(self.c_selector.count()):
            if self.c_selector.itemData(i) == customer_id:
                self.c_selector.setCurrentIndex(i)
                break

    # ─── Export Statements (CSV & PDF) ──────────────────────────────────────

    def _export_customer_statement(self):
        cid = self.c_selector.currentData()
        if not cid:
            return
        cust = db.fetchone("SELECT * FROM customers WHERE id=?", (cid,))
        name = cust["name"].replace(" ", "_")
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export Customer Statement", f"Statement_{name}_{datetime.now().strftime('%Y%m%d')}.csv", "CSV Files (*.csv)"
        )
        if not filename:
            return

        with open(filename, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["FALCON EV MOTORS — CUSTOMER ACCOUNT STATEMENT"])
            w.writerow(["Customer:", cust["name"], "Phone:", cust.get("phone", "")])
            w.writerow(["Address:", cust.get("address", ""), "GSTIN:", cust.get("gstin", "")])
            w.writerow([])
            w.writerow(["Date & Time", "Transaction Type", "Invoice / Ref #", "Description / Notes", "Debit (₹)", "Credit (₹)", "Running Balance (₹)"])
            for r in range(self.c_table.rowCount()):
                w.writerow([self.c_table.item(r, c).text() if self.c_table.item(r, c) else "" for c in range(7)])

        QMessageBox.information(self, "Exported", f"Customer statement exported successfully to:\n{filename}")

    def _export_customer_pdf(self):
        cid = self.c_selector.currentData()
        if not cid:
            return
        cust = db.fetchone("SELECT * FROM customers WHERE id=?", (cid,))
        name = cust["name"].replace(" ", "_")
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export Customer Statement PDF", f"Statement_{name}_{datetime.now().strftime('%Y%m%d')}.pdf", "PDF Files (*.pdf)"
        )
        if not filename:
            return

        rows = []
        for r in range(self.c_table.rowCount()):
            rows.append([self.c_table.item(r, c).text() if self.c_table.item(r, c) else "" for c in range(7)])

        summary = db.get_customer_financial_summary(cid)
        _generate_statement_pdf(
            output_filepath=filename,
            is_customer=True,
            entity_name=cust["name"],
            entity_details=f"Phone: {cust.get('phone','—')} | GSTIN: {cust.get('gstin','—')}\nAddress: {cust.get('address','—')}",
            summary_cards=[
                ("TOTAL INVOICES", _fmt(summary["total_invoices"])),
                ("TOTAL RECEIVED", _fmt(summary["total_payments"])),
                ("OUTSTANDING DUE", _fmt(summary["outstanding_due"])),
                ("ADVANCE CREDIT", _fmt(summary["advance_credit"])),
            ],
            table_rows=rows
        )
        from print_preview_dialog import show_print_preview
        show_print_preview(self, filename, f"Customer Statement — {cust['name']}", "a4")

    def _export_supplier_statement(self):
        sid = self.s_selector.currentData()
        if not sid:
            return
        sup = db.fetchone("SELECT * FROM suppliers WHERE id=?", (sid,))
        name = sup["name"].replace(" ", "_")
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export Supplier Statement", f"Supplier_Statement_{name}_{datetime.now().strftime('%Y%m%d')}.csv", "CSV Files (*.csv)"
        )
        if not filename:
            return

        with open(filename, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["FALCON EV MOTORS — SUPPLIER ACCOUNT STATEMENT"])
            w.writerow(["Supplier:", sup["name"], "Contact:", sup.get("contact_person", "")])
            w.writerow(["GSTIN:", sup.get("gstin", ""), "Phone:", sup.get("phone", "")])
            w.writerow([])
            w.writerow(["Date & Time", "Transaction Type", "Bill / Ref #", "Description / Notes", "Debit (₹)", "Credit (₹)", "Running Balance (₹)"])
            for r in range(self.s_table.rowCount()):
                w.writerow([self.s_table.item(r, c).text() if self.s_table.item(r, c) else "" for c in range(7)])

        QMessageBox.information(self, "Exported", f"Supplier statement exported successfully to:\n{filename}")

    def _export_supplier_pdf(self):
        sid = self.s_selector.currentData()
        if not sid:
            return
        sup = db.fetchone("SELECT * FROM suppliers WHERE id=?", (sid,))
        name = sup["name"].replace(" ", "_")
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export Supplier Statement PDF", f"Supplier_Statement_{name}_{datetime.now().strftime('%Y%m%d')}.pdf", "PDF Files (*.pdf)"
        )
        if not filename:
            return

        rows = []
        for r in range(self.s_table.rowCount()):
            rows.append([self.s_table.item(r, c).text() if self.s_table.item(r, c) else "" for c in range(7)])

        summary = db.get_supplier_financial_summary(sid)
        _generate_statement_pdf(
            output_filepath=filename,
            is_customer=False,
            entity_name=sup["name"],
            entity_details=f"Contact: {sup.get('contact_person','—')} | Phone: {sup.get('phone','—')}\nGSTIN: {sup.get('gstin','—')} | Type: {sup.get('supplier_type','—')}",
            summary_cards=[
                ("TOTAL PURCHASES", _fmt(summary["total_purchases"])),
                ("TOTAL DISBURSED", _fmt(summary["total_payments"])),
                ("OUTSTANDING PAYABLE", _fmt(summary["outstanding_payable"])),
                ("ADVANCE CREDIT", _fmt(summary["advance_credit"])),
            ],
            table_rows=rows
        )
        from print_preview_dialog import show_print_preview
        show_print_preview(self, filename, f"Supplier Statement — {sup['name']}", "a4")

    def _refresh(self):
        self._load_selectors()
        self._refresh_customer_ledger()
        self._refresh_supplier_ledger()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()


# ─── PDF ReportLab Generation Helper ─────────────────────────────────────────

def _generate_statement_pdf(output_filepath: str, is_customer: bool, entity_name: str,
                            entity_details: str, summary_cards: list, table_rows: list):
    """Generates an A4 Account Statement PDF with ReportLab."""
    import os
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, Image as RLImage
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    doc = SimpleDocTemplate(
        output_filepath, pagesize=A4,
        leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=15, leading=18, textColor=colors.HexColor("#065F46"), fontName="Helvetica-Bold")
    sub_style = ParagraphStyle('SubStyle', parent=styles['Normal'], fontSize=8.5, leading=11.5, textColor=colors.HexColor("#64748B"), fontName="Helvetica")
    badge_style = ParagraphStyle('BadgeStyle', parent=styles['Normal'], fontSize=12, leading=15, fontName="Helvetica-Bold", textColor=colors.HexColor("#059669"))
    th_style = ParagraphStyle('TH', parent=styles['Normal'], fontSize=8, fontName="Helvetica-Bold", textColor=colors.HexColor("#1E293B"))
    td_style = ParagraphStyle('TD', parent=styles['Normal'], fontSize=8, leading=10, textColor=colors.HexColor("#334155"), fontName="Helvetica")

    elements = []

    # Showroom Header with Logo
    settings = db.get_company_settings()
    company_name = settings.get("company_name", "FALCON EV MOTORS")
    tagline = settings.get('tagline', 'Authorized Electric Scooter Showroom & Service Center')
    gstin = settings.get('gstin', '')
    address = settings.get('address', '')
    city_state = settings.get('city_state', '')
    phone = settings.get('phone', '')

    assets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")
    logo_candidates = [
        os.path.join(assets_dir, "logo_transparent.png"),
        os.path.join(assets_dir, "logo.png"),
        os.path.join(assets_dir, "falcon_logo.png")
    ]
    logo_file = next((p for p in logo_candidates if os.path.exists(p)), None)

    company_para = Paragraph(
        f"<b>{company_name.upper()}</b><br/>"
        f"<font size='8' color='#64748B'>{tagline}<br/>"
        f"{address}, {city_state}<br/>"
        f"Phone: {phone} &nbsp;|&nbsp; <b>GSTIN: {gstin}</b></font>",
        sub_style
    )

    doc_title = "CUSTOMER ACCOUNT STATEMENT" if is_customer else "SUPPLIER ACCOUNT STATEMENT"
    meta_para = Paragraph(
        f"<font size='13' color='#059669'><b>{doc_title}</b></font><br/>"
        f"<font size='8' color='#334155'><b>Account:</b> {entity_name}<br/>"
        f"<b>Generated At:</b> {datetime.now().strftime('%d %b %Y, %I:%M %p')}</font>",
        ParagraphStyle('MetaRight', fontSize=8.5, leading=12, alignment=2, textColor=colors.HexColor("#334155"))
    )

    if logo_file and os.path.exists(logo_file):
        try:
            logo_img = RLImage(logo_file, width=62, height=62)
            header_table = Table([[logo_img, company_para, meta_para]], colWidths=[70, 255, 195])
            header_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ]))
            elements.append(header_table)
        except Exception:
            header_table = Table([[company_para, meta_para]], colWidths=[320, 200])
            elements.append(header_table)
    else:
        header_table = Table([[company_para, meta_para]], colWidths=[320, 200])
        elements.append(header_table)

    elements.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#059669"), spaceAfter=10))

    if entity_details:
        elements.append(Paragraph(f"<b>Details / Contact:</b> {entity_details.replace(chr(10), ' | ')}", sub_style))
        elements.append(Spacer(1, 8))

    # Summary Cards Box (Clean 'Rs.' formatting without broken symbols)
    clean_summary = []
    for k, v in summary_cards:
        clean_v = str(v).replace("₹", "Rs.").strip()
        clean_summary.append((k, clean_v))

    sum_cols = len(clean_summary) if clean_summary else 1
    col_w = 520 // sum_cols
    sum_data = [[Paragraph(f"<b>{k}</b><br/><font size='11'><b>{v}</b></font>", ParagraphStyle('SumC', fontSize=8, leading=11, alignment=1, textColor=colors.HexColor("#0F172A"))) for k, v in clean_summary]]
    sum_table = Table(sum_data, colWidths=[col_w] * sum_cols)
    sum_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#E2E8F0")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
    ]))
    elements.append(sum_table)
    elements.append(Spacer(1, 14))

    # Transactions Table (Clean 'Rs.' headers and cells)
    headers = ["Date", "Type", "Ref #", "Notes", "Debit (Rs.)", "Credit (Rs.)", "Balance (Rs.)"]
    t_data = [[Paragraph(h, th_style) for h in headers]]
    for r in table_rows:
        t_data.append([
            Paragraph(r[0][:10], td_style),
            Paragraph(f"<b>{r[1]}</b>", td_style),
            Paragraph(r[2], td_style),
            Paragraph(r[3], td_style),
            Paragraph(str(r[4]).replace("₹", "Rs.").strip(), td_style),
            Paragraph(str(r[5]).replace("₹", "Rs. ").strip(), td_style),
            Paragraph(f"<b>{str(r[6]).replace('₹', 'Rs.').strip()}</b>", td_style),
        ])

    col_widths = [65, 65, 75, 135, 60, 60, 60]
    t = Table(t_data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.HexColor("#CBD5E1")),
        ('LINEBELOW', (0, 1), (-1, -1), 0.5, colors.HexColor("#F1F5F9")),
    ]))
    elements.append(t)
    doc.build(elements)
