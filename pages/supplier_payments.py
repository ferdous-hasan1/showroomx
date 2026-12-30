"""
Supplier Payments Hub & Payment Voucher Management
Falcon EV Showroom ERP — Part C Procurement Core

Features:
- Sequential FY series PV/26-27/0001 assigned at posting time only
- Multi-tender payment entry (Cash, Bank Transfer, NEFT, RTGS, UPI, Card, Cheque, Existing Advance)
- Open bills allocation (oldest-first FIFO auto-allocation + manual override per bill)
- Section 40A(3) statutory cash limit rule (> Rs 10,000/day warning & confirmation)
- Advance generation from overpayment (Dr 1050)
- Advance application (Dr 2010 / Cr 1050) & unapply advance actions
- Payment reversal setting reversed_at (no hard deletes) and restoring bill outstandings
- ReportLab Payment Voucher PDF generation & CSV export
"""

import os
import csv
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict, Any

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QLineEdit, QComboBox, QDialog,
    QFormLayout, QMessageBox, QFrame, QScrollArea, QFileDialog,
    QDateEdit, QDoubleSpinBox, QTextEdit, QCheckBox, QAbstractItemView
)
from PyQt6.QtCore import Qt, QDate
from PyQt6.QtGui import QFont, QColor, QIcon

import database as db
import icons
from database import paise_to_rupees, rupees_to_paise, format_currency
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit


def _fmt(val: float) -> str:
    return f"₹ {val:,.2f}"


def _badge(text: str, bg: str, fg: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(f"""
        background-color: {bg};
        color: {fg};
        font-weight: 700;
        font-size: 10.5px;
        padding: 3px 8px;
        border-radius: 4px;
        border: none;
    """)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return lbl


class PaymentVoucherDialog(QDialog):
    """
    Modal dialog to record a new Supplier Payment Voucher with multi-tender support,
    FIFO open bills allocation, and Section 40A(3) cash limit enforcement.
    """
    def __init__(self, parent=None, preselected_supplier_id: Optional[int] = None,
                 preselected_bill_id: Optional[int] = None):
        super().__init__(parent)
        self.setWindowTitle("Record Supplier Payment Voucher")
        self.resize(1000, 600)
        self.setMinimumSize(800, 480)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #F8FAFC; }")

        self._pre_sup_id = preselected_supplier_id
        self._pre_bill_id = preselected_bill_id
        self._suppliers = db.list_suppliers(active_only=True)
        self._open_bills = []
        self._tenders = []  # list of dicts

        self._init_ui()
        self._load_supplier_data()

    def _init_ui(self):
        dialog_layout = QVBoxLayout(self)
        dialog_layout.setContentsMargins(0, 0, 0, 0)
        dialog_layout.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet("QScrollArea { background-color: #F8FAFC; border: none; }")

        container = QWidget()
        container.setObjectName("dialogContainer")
        container.setStyleSheet("QWidget#dialogContainer { background-color: #F8FAFC; }")
        root = QVBoxLayout(container)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        scroll.setWidget(container)
        dialog_layout.addWidget(scroll)

        # Header Title
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        h = QLabel("Record Supplier Payment Voucher")
        h.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px; border: none; background: transparent;")
        sub = QLabel("Record disbursements against open purchase bills, utilise advances, or record advance deposits.")
        sub.setStyleSheet("font-size: 11.5px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(h)
        title_box.addWidget(sub)
        root.addLayout(title_box)

        # ── Top Controls Card: Supplier & Payment Date & Live Balances ─────────
        top_card = QFrame()
        top_card.setObjectName("topCard")
        top_card.setStyleSheet("""
            QFrame#topCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 10px;
            }
        """)
        top_l = QHBoxLayout(top_card)
        top_l.setContentsMargins(14, 10, 14, 10)
        top_l.setSpacing(14)

        # Supplier selector
        sup_box = QVBoxLayout()
        sup_box.setSpacing(3)
        sup_lbl = QLabel("SUPPLIER / VENDOR")
        sup_lbl.setStyleSheet("font-weight: 800; color: #475569; font-size: 9.5px; letter-spacing: 0.5px; border: none; background: transparent;")
        self.sup_combo = QComboBox()
        self.sup_combo.setMinimumWidth(200)
        self.sup_combo.setFixedHeight(36)
        self.sup_combo.setStyleSheet("""
            QComboBox {
                background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 12px;
                font-weight: 600;
                color: #0F172A;
            }
            QComboBox:focus { border-color: #0284C7; background-color: #FFFFFF; }
            QComboBox::drop-down { border: none; width: 20px; }
        """)
        for s in self._suppliers:
            self.sup_combo.addItem(f"{s['name']} ({s.get('code') or 'SUP'})", s["id"])
        self.sup_combo.currentIndexChanged.connect(self._on_supplier_changed)
        sup_box.addWidget(sup_lbl)
        sup_box.addWidget(self.sup_combo)
        top_l.addLayout(sup_box, 3)

        # Payment Date
        dt_box = QVBoxLayout()
        dt_box.setSpacing(3)
        dt_lbl = QLabel("PAYMENT DATE")
        dt_lbl.setStyleSheet("font-weight: 800; color: #475569; font-size: 9.5px; letter-spacing: 0.5px; border: none; background: transparent;")
        self.date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=34, display_format="yyyy-MM-dd")
        self.date_edit.dateChanged.connect(self._recalculate_totals)
        dt_box.addWidget(dt_lbl)
        dt_box.addWidget(self.date_edit)
        top_l.addLayout(dt_box, 2)

        # Supplier Balance Indicators
        bal_cards_layout = QHBoxLayout()
        bal_cards_layout.setSpacing(8)

        # Card A: Outstanding Payable
        card_due = QFrame()
        card_due.setObjectName("cardDue")
        card_due.setStyleSheet("""
            QFrame#cardDue {
                background-color: #FEF2F2;
                border: 1.5px solid #FECACA;
                border-radius: 8px;
            }
        """)
        due_lay = QVBoxLayout(card_due)
        due_lay.setContentsMargins(10, 6, 10, 6)
        due_lay.setSpacing(1)
        lbl_due_title = QLabel("OUTSTANDING (GL 2010)")
        lbl_due_title.setWordWrap(True)
        lbl_due_title.setStyleSheet("font-size: 9px; font-weight: 800; color: #991B1B; border: none; background: transparent; letter-spacing: 0.3px;")
        self.lbl_due_val = QLabel("₹ 0.00")
        self.lbl_due_val.setStyleSheet("font-size: 14px; font-weight: 800; color: #DC2626; border: none; background: transparent;")
        due_lay.addWidget(lbl_due_title)
        due_lay.addWidget(self.lbl_due_val)
        bal_cards_layout.addWidget(card_due)

        # Card B: Available Advance & Credit
        card_adv = QFrame()
        card_adv.setObjectName("cardAdv")
        card_adv.setStyleSheet("""
            QFrame#cardAdv {
                background-color: #ECFDF5;
                border: 1.5px solid #A7F3D0;
                border-radius: 8px;
            }
        """)
        adv_lay = QVBoxLayout(card_adv)
        adv_lay.setContentsMargins(10, 6, 10, 6)
        adv_lay.setSpacing(1)
        lbl_adv_title = QLabel("AVAILABLE ADVANCE (GL 1050)")
        lbl_adv_title.setWordWrap(True)
        lbl_adv_title.setStyleSheet("font-size: 9px; font-weight: 800; color: #065F46; border: none; background: transparent; letter-spacing: 0.3px;")
        self.lbl_adv_val = QLabel("₹ 0.00")
        self.lbl_adv_val.setStyleSheet("font-size: 14px; font-weight: 800; color: #059669; border: none; background: transparent;")
        adv_lay.addWidget(lbl_adv_title)
        adv_lay.addWidget(self.lbl_adv_val)
        bal_cards_layout.addWidget(card_adv)

        # Maintain self.lbl_sup_balances hidden/accessible for backwards compatibility
        self.lbl_sup_balances = QLabel()
        self.lbl_sup_balances.setVisible(False)

        top_l.addLayout(bal_cards_layout, 4)
        root.addWidget(top_card)

        # Middle Content: Split Layout (Tenders on Left, Bill Allocations on Right)
        mid_layout = QHBoxLayout()
        mid_layout.setSpacing(14)

        # ── Section 1: Payment Tenders Grid (Left) ───────────────────────────
        tenders_frame = QFrame()
        tenders_frame.setObjectName("tendersFrame")
        tenders_frame.setStyleSheet("""
            QFrame#tendersFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 10px;
            }
        """)
        tl = QVBoxLayout(tenders_frame)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(8)

        t_hdr = QHBoxLayout()
        t_box = QVBoxLayout()
        t_box.setSpacing(1)
        t_title = QLabel("1. Payment Tenders (Disbursements)")
        t_title.setStyleSheet("font-weight: 800; color: #0F172A; font-size: 13px; border: none; background: transparent;")
        t_sub = QLabel("Disbursement instruments & accounts")
        t_sub.setStyleSheet("font-size: 10.5px; color: #64748B; border: none; background: transparent;")
        t_box.addWidget(t_title)
        t_box.addWidget(t_sub)
        t_hdr.addLayout(t_box)
        t_hdr.addStretch()

        btn_add_tender = QPushButton("+ Add Tender Line")
        btn_add_tender.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_tender.setStyleSheet("""
            QPushButton {
                background-color: #0284C7;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #0369A1; }
        """)
        btn_add_tender.clicked.connect(self._add_tender_line)
        t_hdr.addWidget(btn_add_tender)
        tl.addLayout(t_hdr)

        self.table_tenders = QTableWidget(0, 5)
        self.table_tenders.setHorizontalHeaderLabels(["PAYMENT INSTRUMENT", "GL ACCOUNT", "AMOUNT (₹)", "REF / UTR / CHEQUE", ""])
        self.table_tenders.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table_tenders.horizontalHeader().setMinimumSectionSize(28)
        self.table_tenders.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table_tenders.setColumnWidth(0, 170)
        self.table_tenders.setColumnHidden(1, True)
        self.table_tenders.setColumnWidth(2, 100)
        self.table_tenders.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.table_tenders.setColumnWidth(3, 155)
        self.table_tenders.setColumnWidth(4, 34)
        self.table_tenders.verticalHeader().setVisible(False)
        self.table_tenders.verticalHeader().setDefaultSectionSize(34)
        self.table_tenders.setShowGrid(False)
        self.table_tenders.setMinimumHeight(130)
        self.table_tenders.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                outline: none;
            }
            QTableWidget::item {
                border-bottom: 1px solid #F1F5F9;
                padding: 2px 4px;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-size: 9.5px;
                font-weight: 800;
                letter-spacing: 0.4px;
                border: none;
                border-bottom: 2px solid #E2E8F0;
                padding: 6px 6px;
            }
        """)
        tl.addWidget(self.table_tenders)
        mid_layout.addWidget(tenders_frame, 4)

        # ── Section 2: Open Bills Allocation (Right) ─────────────────────────
        alloc_frame = QFrame()
        alloc_frame.setObjectName("allocFrame")
        alloc_frame.setStyleSheet("""
            QFrame#allocFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 10px;
            }
        """)
        al = QVBoxLayout(alloc_frame)
        al.setContentsMargins(14, 12, 14, 12)
        al.setSpacing(8)

        a_hdr = QHBoxLayout()
        a_box = QVBoxLayout()
        a_box.setSpacing(1)
        a_title = QLabel("2. Bill Allocations (Oldest-First FIFO)")
        a_title.setStyleSheet("font-weight: 800; color: #0F172A; font-size: 13px; border: none; background: transparent;")
        a_sub = QLabel("Allocate funds and discount received")
        a_sub.setStyleSheet("font-size: 10.5px; color: #64748B; border: none; background: transparent;")
        a_box.addWidget(a_title)
        a_box.addWidget(a_sub)
        a_hdr.addLayout(a_box)
        a_hdr.addStretch()

        self.btn_auto_alloc = QPushButton("⚡ Auto-Allocate FIFO")
        self.btn_auto_alloc.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_auto_alloc.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 5px 12px;
                font-weight: 700;
                font-size: 11px;
            }
            QPushButton:hover { background-color: #047857; }
            QPushButton:disabled { background-color: #CBD5E1; color: #94A3B8; }
        """)
        self.btn_auto_alloc.clicked.connect(self._auto_allocate_fifo)
        a_hdr.addWidget(self.btn_auto_alloc)
        al.addLayout(a_hdr)

        self.table_bills = QTableWidget(0, 7)
        self.table_bills.setHorizontalHeaderLabels(["BILL / INV NO", "INV NO", "DUE DATE", "OUTSTANDING", "STATUS", "DISCOUNT (₹)", "ALLOCATE (₹)"])
        self.table_bills.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table_bills.horizontalHeader().setMinimumSectionSize(35)
        self.table_bills.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table_bills.setColumnWidth(0, 125)
        self.table_bills.setColumnHidden(1, True)
        self.table_bills.setColumnWidth(2, 92)
        self.table_bills.setColumnWidth(3, 112)
        self.table_bills.setColumnWidth(4, 72)
        self.table_bills.setColumnWidth(5, 105)
        self.table_bills.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        self.table_bills.setColumnWidth(6, 110)
        self.table_bills.verticalHeader().setVisible(False)
        self.table_bills.verticalHeader().setDefaultSectionSize(40)
        self.table_bills.setShowGrid(False)
        self.table_bills.setMinimumHeight(130)
        self.table_bills.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                outline: none;
            }
            QTableWidget::item {
                border-bottom: 1px solid #F1F5F9;
                padding: 2px 4px;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-size: 9.5px;
                font-weight: 800;
                letter-spacing: 0.4px;
                border: none;
                border-bottom: 2px solid #E2E8F0;
                padding: 6px 4px;
            }
        """)
        al.addWidget(self.table_bills)

        # Empty State placeholder for when vendor has zero unpaid bills
        self.empty_bills_box = QFrame()
        self.empty_bills_box.setObjectName("emptyBillsBox")
        self.empty_bills_box.setStyleSheet("""
            QFrame#emptyBillsBox {
                background-color: #F8FAFC;
                border: 1.5px dashed #CBD5E1;
                border-radius: 8px;
            }
        """)
        eb_layout = QVBoxLayout(self.empty_bills_box)
        eb_layout.setContentsMargins(20, 40, 20, 40)
        eb_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_layout.setSpacing(6)

        eb_icon = QLabel()
        eb_icon.setPixmap(icons.get_pixmap("check", "#059669", 32))
        eb_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_layout.addWidget(eb_icon)

        eb_title = QLabel("All Purchase Bills Fully Settled")
        eb_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        eb_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_layout.addWidget(eb_title)

        eb_desc = QLabel("There are no unpaid bills for this supplier.\nAny payment recorded will be stored as an unallocated advance deposit on GL 1050 (Supplier Advances).")
        eb_desc.setStyleSheet("font-size: 11.5px; color: #64748B; border: none; background: transparent;")
        eb_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_desc.setWordWrap(True)
        eb_layout.addWidget(eb_desc)

        self.empty_bills_box.setVisible(False)
        al.addWidget(self.empty_bills_box)

        mid_layout.addWidget(alloc_frame, 8)
        root.addLayout(mid_layout, 1)

        # Section 40A(3) Warning Card (Hidden by default, shown if cash > 10,000)
        self.cash_warning_box = QFrame()
        self.cash_warning_box.setObjectName("cashWarningBox")
        self.cash_warning_box.setStyleSheet("""
            QFrame#cashWarningBox {
                background-color: #FFFBEB;
                border: 1.5px solid #FCD34D;
                border-radius: 8px;
                padding: 12px 16px;
            }
        """)
        self.cash_warning_box.setVisible(False)
        cw_layout = QVBoxLayout(self.cash_warning_box)
        cw_layout.setSpacing(6)

        cw_title = QLabel("⚠️ Section 40A(3) Statutory Cash Payment Warning")
        cw_title.setStyleSheet("font-weight: 800; color: #B45309; font-size: 12px; border: none; background: transparent;")
        cw_text = QLabel(
            "Total cash payments to this supplier today exceed ₹ 10,000. Under Section 40A(3) of the Income Tax Act, "
            "cash expenditure exceeding ₹ 10,000 per person per day is disallowed as a business expense. "
            "Please confirm this cash payment and consult your Chartered Accountant."
        )
        cw_text.setStyleSheet("color: #78350F; font-size: 11px; border: none; background: transparent;")
        cw_text.setWordWrap(True)

        self.chk_cash_confirm = QCheckBox("I confirm this cash payment exceeds the ₹ 10,000 threshold (Action will be recorded in audit log).")
        self.chk_cash_confirm.setStyleSheet("color: #92400E; font-weight: 700; font-size: 11px; border: none; background: transparent;")

        cw_layout.addWidget(cw_title)
        cw_layout.addWidget(cw_text)
        cw_layout.addWidget(self.chk_cash_confirm)
        root.addWidget(self.cash_warning_box)

        # ── Bottom Bar: Two-Tier Layout (Full-Width KPIs + Actions) ─────────
        btm_card = QFrame()
        btm_card.setObjectName("btmCard")
        btm_card.setStyleSheet("""
            QFrame#btmCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 10px;
            }
        """)
        btm_vbox = QVBoxLayout(btm_card)
        btm_vbox.setContentsMargins(14, 10, 14, 10)
        btm_vbox.setSpacing(8)

        # Tier 1: 4 Professional Summary KPI Cards across full width
        sum_l = QHBoxLayout()
        sum_l.setSpacing(8)

        def _make_kpi_card(obj_name: str, bg: str, border: str, title: str, title_color: str, val_color: str):
            f = QFrame()
            f.setObjectName(obj_name)
            f.setStyleSheet(f"""
                QFrame#{obj_name} {{
                    background-color: {bg};
                    border: 1.5px solid {border};
                    border-radius: 6px;
                }}
            """)
            fl = QVBoxLayout(f)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(1)
            t = QLabel(title)
            t.setWordWrap(True)
            t.setStyleSheet(f"font-size: 9.5px; font-weight: 800; color: {title_color}; border: none; background: transparent; letter-spacing: 0.3px;")
            t.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v = QLabel("₹ 0.00")
            v.setStyleSheet(f"font-size: 14px; font-weight: 800; color: {val_color}; border: none; background: transparent;")
            v.setAlignment(Qt.AlignmentFlag.AlignCenter)
            fl.addWidget(t)
            fl.addWidget(v)
            return f, v

        card_tot, self.lbl_tot_tender_val = _make_kpi_card("kpiTot", "#F8FAFC", "#E2E8F0", "TOTAL PAYMENT", "#475569", "#0F172A")
        card_alloc, self.lbl_tot_alloc_val = _make_kpi_card("kpiAlloc", "#ECFDF5", "#A7F3D0", "ALLOCATED TO BILLS", "#065F46", "#059669")
        card_disc, self.lbl_tot_disc_val = _make_kpi_card("kpiDisc", "#FFFBEB", "#FDE68A", "DISCOUNT RECD", "#92400E", "#D97706")
        card_adv, self.lbl_advance_rem_val = _make_kpi_card("kpiAdv", "#EFF6FF", "#BFDBFE", "UNALLOCATED ADVANCE", "#1E40AF", "#2563EB")

        # Keep original labels for backwards compatibility
        self.lbl_tot_tender = QLabel()
        self.lbl_tot_tender.setVisible(False)
        self.lbl_tot_allocated = QLabel()
        self.lbl_tot_allocated.setVisible(False)
        self.lbl_tot_discount = QLabel()
        self.lbl_tot_discount.setVisible(False)
        self.lbl_advance_rem = QLabel()
        self.lbl_advance_rem.setVisible(False)

        sum_l.addWidget(card_tot, 1)
        sum_l.addWidget(card_alloc, 1)
        sum_l.addWidget(card_disc, 1)
        sum_l.addWidget(card_adv, 1)
        btm_vbox.addLayout(sum_l)

        # Tier 2: Notes on Left, Action Buttons on Right
        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        self.notes_edit = QLineEdit()
        self.notes_edit.setPlaceholderText("Payment remarks or payment voucher notes...")
        self.notes_edit.setFixedHeight(36)
        self.notes_edit.setStyleSheet("""
            QLineEdit {
                background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 12px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus { border-color: #0284C7; background-color: #FFFFFF; }
        """)
        action_row.addWidget(self.notes_edit, 1)

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setFixedHeight(36)
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 0 16px;
                font-weight: 700;
                font-size: 12px;
                color: #475569;
            }
            QPushButton:hover { background-color: #F8FAFC; border-color: #94A3B8; color: #0F172A; }
        """)
        btn_cancel.clicked.connect(self.reject)
        action_row.addWidget(btn_cancel)

        self.btn_submit = QPushButton("✓ Post Payment Voucher")
        self.btn_submit.setFixedHeight(36)
        self.btn_submit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_submit.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 0 20px;
                font-weight: 800;
                font-size: 12.5px;
                letter-spacing: -0.2px;
            }
            QPushButton:hover { background-color: #047857; }
            QPushButton:disabled { background-color: #94A3B8; }
        """)
        self.btn_submit.clicked.connect(self._post_payment)
        action_row.addWidget(self.btn_submit)

        btm_vbox.addLayout(action_row)
        root.addWidget(btm_card)

    def _load_supplier_data(self):
        if self._pre_sup_id:
            idx = self.sup_combo.findData(self._pre_sup_id)
            if idx >= 0:
                self.sup_combo.setCurrentIndex(idx)
        else:
            self._on_supplier_changed()

    def _on_supplier_changed(self):
        sup_id = self.sup_combo.currentData()
        if not sup_id:
            return

        # Fetch open bills
        self._open_bills = db.get_supplier_open_bills(sup_id)
        avail_adv = db.get_supplier_available_advance(sup_id)
        tot_outstanding = sum(b["outstanding_paise"] for b in self._open_bills)

        # Update balance KPI cards
        self.lbl_due_val.setText(format_currency(tot_outstanding, from_paise=True))
        if tot_outstanding > 0:
            self.lbl_due_val.setStyleSheet("font-size: 15px; font-weight: 800; color: #DC2626; border: none; background: transparent;")
        else:
            self.lbl_due_val.setStyleSheet("font-size: 15px; font-weight: 800; color: #64748B; border: none; background: transparent;")

        self.lbl_adv_val.setText(format_currency(avail_adv, from_paise=True))
        if avail_adv > 0:
            self.lbl_adv_val.setStyleSheet("font-size: 15px; font-weight: 800; color: #059669; border: none; background: transparent;")
        else:
            self.lbl_adv_val.setStyleSheet("font-size: 15px; font-weight: 800; color: #64748B; border: none; background: transparent;")

        self.lbl_sup_balances.setText(
            f"Outstanding Payable: <b>{format_currency(tot_outstanding, from_paise=True)}</b>  |  "
            f"Available Advance: <b>{format_currency(avail_adv, from_paise=True)}</b>"
        )

        # Empty state vs Table view
        if len(self._open_bills) == 0:
            self.table_bills.setVisible(False)
            self.empty_bills_box.setVisible(True)
            self.btn_auto_alloc.setEnabled(False)
        else:
            self.table_bills.setVisible(True)
            self.empty_bills_box.setVisible(False)
            self.btn_auto_alloc.setEnabled(True)

        # Refresh Open Bills Table
        self.table_bills.setRowCount(len(self._open_bills))
        for r, b in enumerate(self._open_bills):
            inv_str = f" • Inv: {b['supplier_invoice_no']}" if b.get("supplier_invoice_no") else ""
            it_bno = QTableWidgetItem(f"{b['bill_no']}\n{inv_str.strip(' •')}")
            it_bno.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            self.table_bills.setItem(r, 0, it_bno)

            it_inv = QTableWidgetItem(b["supplier_invoice_no"])
            self.table_bills.setItem(r, 1, it_inv)

            it_due = QTableWidgetItem(b["due_date"])
            self.table_bills.setItem(r, 2, it_due)

            it_out = QTableWidgetItem(_fmt(b["outstanding_rupees"]))
            it_out.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_out.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table_bills.setItem(r, 3, it_out)

            days = b["days_overdue"]
            if days > 0:
                w_badge = _badge(f"{days}d overdue", "#FEE2E2", "#991B1B")
            else:
                w_badge = _badge("Due", "#F1F5F9", "#475569")
            self.table_bills.setCellWidget(r, 4, w_badge)

            # Column 5: Discount (₹)
            spin_disc = QDoubleSpinBox()
            spin_disc.setRange(0.0, b["outstanding_rupees"])
            spin_disc.setDecimals(2)
            spin_disc.setSingleStep(100.0)
            spin_disc.setValue(0.0)
            spin_disc.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            spin_disc.setFixedHeight(30)
            spin_disc.setStyleSheet("""
                QDoubleSpinBox {
                    background-color: #FFFFFF;
                    border: 1.5px solid #CBD5E1;
                    border-radius: 6px;
                    padding: 2px 6px;
                    font-size: 12px;
                    font-weight: 700;
                    color: #D97706;
                }
                QDoubleSpinBox:focus { border-color: #D97706; }
            """)
            spin_disc.valueChanged.connect(self._recalculate_totals)
            self.table_bills.setCellWidget(r, 5, spin_disc)

            # Column 6: Allocate (₹)
            spin_alloc = QDoubleSpinBox()
            spin_alloc.setRange(0.0, b["outstanding_rupees"])
            spin_alloc.setDecimals(2)
            spin_alloc.setSingleStep(1000.0)
            spin_alloc.setValue(b["outstanding_rupees"] if (self._pre_bill_id and b["id"] == self._pre_bill_id) else 0.0)
            spin_alloc.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            spin_alloc.setFixedHeight(30)
            spin_alloc.setStyleSheet("""
                QDoubleSpinBox {
                    background-color: #F0FDF4;
                    border: 1.5px solid #86EFAC;
                    border-radius: 6px;
                    padding: 2px 6px;
                    font-size: 12px;
                    font-weight: 800;
                    color: #059669;
                }
                QDoubleSpinBox:focus { border-color: #059669; }
            """)
            spin_alloc.valueChanged.connect(self._recalculate_totals)
            self.table_bills.setCellWidget(r, 6, spin_alloc)

        # Add initial tender line if none exists
        if self.table_tenders.rowCount() == 0:
            def_amt = 0.0
            if self._pre_bill_id:
                matching = next((b for b in self._open_bills if b["id"] == self._pre_bill_id), None)
                if matching:
                    def_amt = matching["outstanding_rupees"]
            self._add_tender_line(mode="BANK_TRANSFER", amount=def_amt)

        self._recalculate_totals()

    def _add_tender_line(self, mode: str = "BANK_TRANSFER", amount: float = 0.0):
        row = self.table_tenders.rowCount()
        self.table_tenders.insertRow(row)

        combo_mode = QComboBox()
        combo_mode.setFixedHeight(30)
        combo_mode.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 11.5px;
                font-weight: 600;
                color: #0F172A;
            }
            QComboBox:focus { border-color: #0284C7; }
        """)
        modes = [
            ("Bank Transfer (1020)", "BANK_TRANSFER"),
            ("Cash in Hand (1010)", "CASH"),
            ("UPI Clearing (1036)", "UPI"),
            ("Card Clearing (1037)", "CARD"),
            ("Cheque (1020)", "CHEQUE"),
            ("Existing Advance (1050)", "EXISTING_ADVANCE")
        ]
        for label, m in modes:
            combo_mode.addItem(label, m)
        idx = combo_mode.findData(mode)
        if idx >= 0:
            combo_mode.setCurrentIndex(idx)
        combo_mode.currentIndexChanged.connect(lambda: self._on_tender_mode_changed(combo_mode))
        self.table_tenders.setCellWidget(row, 0, combo_mode)

        lbl_acc = QLabel("1020 Bank Account")
        lbl_acc.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 600; padding-left: 4px; border: none; background: transparent;")
        self.table_tenders.setCellWidget(row, 1, lbl_acc)

        spin_amt = QDoubleSpinBox()
        spin_amt.setRange(0.0, 99_999_999_999.99)
        spin_amt.setMaximumWidth(170)
        spin_amt.setDecimals(2)
        spin_amt.setSingleStep(1000.0)
        spin_amt.setValue(amount)
        spin_amt.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        spin_amt.setFixedHeight(30)
        spin_amt.setStyleSheet("""
            QDoubleSpinBox {
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 2px 6px;
                font-size: 12px;
                font-weight: 800;
                color: #0F172A;
            }
            QDoubleSpinBox:focus { border-color: #0284C7; }
        """)
        spin_amt.valueChanged.connect(self._recalculate_totals)
        self.table_tenders.setCellWidget(row, 2, spin_amt)

        ref_edit = QLineEdit()
        ref_edit.setPlaceholderText("Ref / UTR / Cheque No...")
        ref_edit.setFixedHeight(30)
        ref_edit.setStyleSheet("""
            QLineEdit {
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 11.5px;
                color: #0F172A;
            }
            QLineEdit:focus { border-color: #0284C7; }
        """)
        self.table_tenders.setCellWidget(row, 3, ref_edit)

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(26, 26)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setStyleSheet("""
            QPushButton {
                background-color: #FEE2E2;
                color: #DC2626;
                border: 1px solid #FECACA;
                border-radius: 6px;
                font-size: 11px;
                font-weight: 800;
            }
            QPushButton:hover { background-color: #FCA5A5; color: #991B1B; }
        """)

        cell_del = QWidget()
        cell_del_l = QHBoxLayout(cell_del)
        cell_del_l.setContentsMargins(0, 0, 0, 0)
        cell_del_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cell_del_l.addWidget(btn_del)
        btn_del.clicked.connect(lambda _, w=cell_del: self._delete_tender_line_by_widget(w))
        self.table_tenders.setCellWidget(row, 4, cell_del)

        self._on_tender_mode_changed(combo_mode)
        self._recalculate_totals()

    def _delete_tender_line_by_widget(self, widget: QWidget):
        if self.table_tenders.rowCount() <= 1:
            QMessageBox.warning(self, "Warning", "At least one tender line is required.")
            return
        for r in range(self.table_tenders.rowCount()):
            if self.table_tenders.cellWidget(r, 4) == widget:
                self.table_tenders.removeRow(r)
                break
        self._recalculate_totals()

    def _delete_tender_line(self, row: int):
        if self.table_tenders.rowCount() <= 1:
            QMessageBox.warning(self, "Warning", "At least one tender line is required.")
            return
        if 0 <= row < self.table_tenders.rowCount():
            self.table_tenders.removeRow(row)
        self._recalculate_totals()

    def _on_tender_mode_changed(self, combo_mode: QComboBox):
        row = -1
        for r in range(self.table_tenders.rowCount()):
            if self.table_tenders.cellWidget(r, 0) == combo_mode:
                row = r
                break
        if row < 0:
            return

        lbl_acc = self.table_tenders.cellWidget(row, 1)
        ref_edit = self.table_tenders.cellWidget(row, 3)
        if not lbl_acc:
            return

        mode = combo_mode.currentData()
        mode_account_desc = {
            "BANK_TRANSFER": "1020 Bank Account",
            "CASH": "1010 Cash in Hand",
            "UPI": "1036 UPI Clearing",
            "CARD": "1037 Card Clearing",
            "CHEQUE": "1020 Bank Account",
            "EXISTING_ADVANCE": "1050 Supplier Advances"
        }
        lbl_acc.setText(mode_account_desc.get(mode, "1020 Bank Account"))

        if ref_edit:
            if mode == "CASH":
                ref_edit.setPlaceholderText("Optional cash voucher ref...")
            elif mode == "CHEQUE":
                ref_edit.setPlaceholderText("Cheque No & Date (e.g. #123456)")
            elif mode == "EXISTING_ADVANCE":
                ref_edit.setPlaceholderText("Advance deduction")
            else:
                ref_edit.setPlaceholderText("Mandatory UTR / Transaction ID...")

        self._recalculate_totals()

    def _auto_allocate_fifo(self):
        """Auto-allocates available payment tenders to open bills in FIFO order (oldest first)."""
        tot_tender = 0.0
        for r in range(self.table_tenders.rowCount()):
            spin = self.table_tenders.cellWidget(r, 2)
            if spin:
                tot_tender += spin.value()

        remaining_to_alloc = tot_tender
        for r in range(self.table_bills.rowCount()):
            spin_disc = self.table_bills.cellWidget(r, 5)
            disc_val = spin_disc.value() if spin_disc else 0.0
            spin_b = self.table_bills.cellWidget(r, 6)
            out_val = max(0.0, self._open_bills[r]["outstanding_rupees"] - disc_val)
            if remaining_to_alloc > 0:
                alloc_val = min(out_val, remaining_to_alloc)
                spin_b.setValue(alloc_val)
                remaining_to_alloc -= alloc_val
            else:
                spin_b.setValue(0.0)

        self._recalculate_totals()

    def _recalculate_totals(self):
        tot_tender = 0.0
        cash_tender = 0.0
        for r in range(self.table_tenders.rowCount()):
            spin = self.table_tenders.cellWidget(r, 2)
            combo = self.table_tenders.cellWidget(r, 0)
            if spin:
                val = spin.value()
                tot_tender += val
                if combo and combo.currentData() == "CASH":
                    cash_tender += val

        tot_alloc = 0.0
        tot_disc = 0.0
        for r in range(self.table_bills.rowCount()):
            spin_disc = self.table_bills.cellWidget(r, 5)
            if spin_disc:
                tot_disc += spin_disc.value()
            spin_b = self.table_bills.cellWidget(r, 6)
            if spin_b:
                tot_alloc += spin_b.value()

        advance_rem = max(0.0, tot_tender - tot_alloc)

        self.lbl_tot_tender.setText(f"Total Payment:\n{_fmt(tot_tender)}")
        self.lbl_tot_allocated.setText(f"Allocated to Bills:\n{_fmt(tot_alloc)}")
        self.lbl_tot_discount.setText(f"Discount Recd:\n{_fmt(tot_disc)}")
        self.lbl_advance_rem.setText(f"Unallocated Advance:\n{_fmt(advance_rem)}")

        if hasattr(self, "lbl_tot_tender_val"):
            self.lbl_tot_tender_val.setText(_fmt(tot_tender))
            self.lbl_tot_alloc_val.setText(_fmt(tot_alloc))
            self.lbl_tot_disc_val.setText(_fmt(tot_disc))
            self.lbl_advance_rem_val.setText(_fmt(advance_rem))

        # Check Section 40A(3) Cash Limit
        sup_id = self.sup_combo.currentData()
        pay_date_str = self.date_edit.date().toString("yyyy-MM-dd")
        pol = db.get_procurement_settings()
        cash_warn_limit = pol.get("cash_warning_limit_paise", 0) / 100.0
        if sup_id and cash_tender > 0 and cash_warn_limit > 0:
            prior_cash_paise = db.get_supplier_daily_cash_paid(sup_id, pay_date_str)
            tot_cash_today = (prior_cash_paise / 100.0) + cash_tender
            if tot_cash_today > cash_warn_limit:
                self.cash_warning_box.setVisible(True)
            else:
                self.cash_warning_box.setVisible(False)
        else:
            self.cash_warning_box.setVisible(False)

    def _post_payment(self):
        self.btn_submit.setEnabled(False)
        try:
            sup_id = self.sup_combo.currentData()
            if not sup_id:
                raise ValueError("Please select a supplier.")

            pay_date = self.date_edit.date().toString("yyyy-MM-dd")

            # Collect tenders
            tenders = []
            for r in range(self.table_tenders.rowCount()):
                combo = self.table_tenders.cellWidget(r, 0)
                spin = self.table_tenders.cellWidget(r, 2)
                ref_edit = self.table_tenders.cellWidget(r, 3)

                mode = combo.currentData()
                amt_rupees = spin.value()
                ref = ref_edit.text().strip()

                if amt_rupees <= 0:
                    continue

                if mode not in ("CASH", "EXISTING_ADVANCE") and not ref:
                    raise ValueError(f"Reference / UTR is mandatory for {combo.currentText()}.")

                tenders.append({
                    "tender_mode": mode,
                    "amount_paise": rupees_to_paise(amt_rupees),
                    "reference_no": ref
                })

            if not tenders:
                raise ValueError("Please enter at least one valid tender line with amount > 0.")

            # Collect allocations
            allocations = []
            for r in range(self.table_bills.rowCount()):
                spin_disc = self.table_bills.cellWidget(r, 5)
                spin_alloc = self.table_bills.cellWidget(r, 6)
                amt_disc = spin_disc.value() if spin_disc else 0.0
                amt_alloc = spin_alloc.value() if spin_alloc else 0.0
                if amt_alloc > 0 or amt_disc > 0:
                    bill_id = self._open_bills[r]["id"]
                    allocations.append({
                        "purchase_bill_id": bill_id,
                        "allocated_paise": rupees_to_paise(amt_alloc),
                        "discount_paise": rupees_to_paise(amt_disc)
                    })

            is_cash_confirmed = 1
            pay_dict = {
                "supplier_id": sup_id,
                "payment_date": pay_date,
                "notes": self.notes_edit.text().strip(),
                "is_cash_over_limit_confirmed": is_cash_confirmed
            }

            res = db.post_supplier_payment(pay_dict, tenders, allocations)

            QMessageBox.information(
                self, "Payment Posted",
                f"Supplier Payment Voucher <b>{res['voucher_no']}</b> posted successfully!\n\n"
                f"• Total Paid: {format_currency(res['total_amount_paise'], from_paise=True)}\n"
                f"• Allocated: {format_currency(res['allocated_amount_paise'], from_paise=True)}\n"
                f"• Advance: {format_currency(res['advance_amount_paise'], from_paise=True)}\n"
                f"• Journal Entry: JE #{res['journal_entry_id']}"
            )
            self.accept()

        except Exception as e:
            err_str = str(e)
            if "CASH_LIMIT_EXCEEDED" in err_str:
                self.cash_warning_box.setVisible(True)
                pol = db.get_procurement_settings()
                limit_fmt = format_currency(pol.get("cash_warning_limit_paise", 1000000), from_paise=True)
                QMessageBox.warning(self, "Section 40A(3) Warning",
                                    f"Daily cash limit of {limit_fmt} exceeded. Please check the confirmation box to proceed.")
            elif "DUPLICATE_PAYMENT" in err_str:
                ret = QMessageBox.question(self, "Possible Duplicate Payment",
                                           f"{err_str}\n\nDo you want to confirm and proceed anyway?",
                                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
                if ret == QMessageBox.StandardButton.Yes:
                    pay_dict["confirm_duplicate"] = True
                    try:
                        res = db.post_supplier_payment(pay_dict, tenders, allocations)
                        QMessageBox.information(self, "Payment Posted", f"Payment Voucher <b>{res['voucher_no']}</b> posted successfully!")
                        self.accept()
                        return
                    except Exception as e2:
                        show_friendly_error(self, "Payment Error", e2)
            else:
                show_friendly_error(self, "Payment Posting Failed", e)
        finally:
            self.btn_submit.setEnabled(True)


class ApplyAdvanceDialog(QDialog):
    """Dialog to apply an unutilised supplier advance to open purchase bills."""
    def __init__(self, parent=None, supplier_id: Optional[int] = None):
        super().__init__(parent)
        self.setWindowTitle("Apply Supplier Advance")
        self.setMinimumSize(480, 320)
        self._sup_id = supplier_id
        self._suppliers = db.list_suppliers(active_only=True)
        self._init_ui()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("Apply Existing Advance to Purchase Bill")
        title.setFont(QFont("Arial", 14, QFont.Weight.Bold))
        root.addWidget(title)

        form = QFormLayout()
        form.setSpacing(10)

        self.sup_combo = QComboBox()
        for s in self._suppliers:
            self.sup_combo.addItem(f"{s['name']}", s["id"])
        if self._sup_id:
            idx = self.sup_combo.findData(self._sup_id)
            if idx >= 0:
                self.sup_combo.setCurrentIndex(idx)
        self.sup_combo.currentIndexChanged.connect(self._refresh_bills)
        form.addRow("Supplier:", self.sup_combo)

        self.lbl_avail_adv = QLabel("Available Advance: ₹ 0.00")
        self.lbl_avail_adv.setStyleSheet("font-weight: 700; color: #2563EB;")
        form.addRow("", self.lbl_avail_adv)

        self.bill_combo = QComboBox()
        self.bill_combo.currentIndexChanged.connect(self._on_bill_selected)
        form.addRow("Target Bill:", self.bill_combo)

        self.spin_amt = QDoubleSpinBox()
        self.spin_amt.setRange(0.0, 99_999_999_999.99)
        self.spin_amt.setDecimals(2)
        form.addRow("Amount to Apply (₹):", self.spin_amt)

        root.addLayout(form)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_cancel)

        btn_apply = QPushButton("✓ Apply Advance")
        btn_apply.setStyleSheet("background: #059669; color: white; padding: 6px 16px; font-weight: 700;")
        btn_apply.clicked.connect(self._apply)
        btn_box.addWidget(btn_apply)
        root.addLayout(btn_box)

        self._refresh_bills()

    def _refresh_bills(self):
        sup_id = self.sup_combo.currentData()
        if not sup_id:
            return
        avail_paise = db.get_supplier_available_advance(sup_id)
        self.lbl_avail_adv.setText(f"Available Advance: {format_currency(avail_paise, from_paise=True)}")

        self.bill_combo.clear()
        open_bills = db.get_supplier_open_bills(sup_id)
        for b in open_bills:
            self.bill_combo.addItem(f"{b['bill_no']} (Inv #{b['supplier_invoice_no']}) — Due: {_fmt(b['outstanding_rupees'])}", b)

        self._on_bill_selected()

    def _on_bill_selected(self):
        b = self.bill_combo.currentData()
        sup_id = self.sup_combo.currentData()
        if b and sup_id:
            avail_rupees = db.get_supplier_available_advance(sup_id) / 100.0
            max_apply = min(b["outstanding_rupees"], avail_rupees)
            self.spin_amt.setRange(0.0, max_apply)
            self.spin_amt.setValue(max_apply)

    def _apply(self):
        sup_id = self.sup_combo.currentData()
        b = self.bill_combo.currentData()
        amt = self.spin_amt.value()
        if not b or amt <= 0:
            QMessageBox.warning(self, "Invalid Input", "Please select a bill and enter a valid amount.")
            return

        try:
            res = db.apply_supplier_advance(sup_id, b["id"], rupees_to_paise(amt))
            QMessageBox.information(self, "Advance Applied", f"Successfully applied {_fmt(amt)} to bill <b>{b['bill_no']}</b>!\nJournal Entry: JE #{res['journal_entry_id']}")
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Failed to Apply Advance", e)


class PaymentVoucherDetailsDialog(QDialog):
    """Inspection modal to review voucher details, tenders, allocations, and journal entries."""
    def __init__(self, parent=None, payment_id: int = 0):
        super().__init__(parent)
        self.setWindowTitle(f"Payment Voucher Details")
        self.resize(800, 520)
        self.setMinimumSize(720, 460)
        self._pid = payment_id
        self._data = db.get_supplier_payment_details(payment_id)
        self._init_ui()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        if not self._data:
            root.addWidget(QLabel("Payment voucher details not found."))
            return

        d = self._data
        # Header info
        hdr_frame = QFrame()
        hdr_frame.setStyleSheet("background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        hl = QHBoxLayout(hdr_frame)

        v_info = QVBoxLayout()
        v_title = QLabel(f"<b>Voucher No:</b> {d['voucher_no']} ({d['fy']})")
        v_title.setFont(QFont("Arial", 14, QFont.Weight.Bold))
        v_sup = QLabel(f"<b>Supplier:</b> {d['supplier_name']} ({d.get('supplier_code') or 'SUP'})")
        v_dt = QLabel(f"<b>Payment Date:</b> {d['payment_date']}")
        v_info.addWidget(v_title)
        v_info.addWidget(v_sup)
        v_info.addWidget(v_dt)
        hl.addLayout(v_info, 3)

        v_nums = QVBoxLayout()
        st_badge = _badge(d["status"], "#D1FAE5" if d["status"] == "POSTED" else "#FEE2E2", "#065F46" if d["status"] == "POSTED" else "#991B1B")
        v_tot = QLabel(f"Total Paid: <b>{_fmt(d['total_rupees'])}</b>")
        v_tot.setStyleSheet("font-size: 13px; color: #059669;")
        v_nums.addWidget(st_badge)
        v_nums.addWidget(v_tot)
        v_nums.addWidget(QLabel(f"Allocated: {_fmt(d['allocated_rupees'])} | Advance: {_fmt(d['advance_rupees'])}"))
        hl.addLayout(v_nums, 2)

        root.addWidget(hdr_frame)

        # Tabs or sections: Tenders & Allocations
        t_lbl = QLabel("Payment Tenders:")
        t_lbl.setStyleSheet("font-weight: 700; color: #1E293B;")
        root.addWidget(t_lbl)

        tbl_tenders = QTableWidget(len(d.get("tenders", [])), 4)
        tbl_tenders.setHorizontalHeaderLabels(["Mode", "Account", "Amount", "Reference / Cheque"])
        tbl_tenders.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tbl_tenders.verticalHeader().setVisible(False)
        for r, t in enumerate(d.get("tenders", [])):
            tbl_tenders.setItem(r, 0, QTableWidgetItem(t["tender_mode"]))
            tbl_tenders.setItem(r, 1, QTableWidgetItem(f"{t['account_code']} {t['account_name']}"))
            it_amt = QTableWidgetItem(_fmt(t["amount_rupees"]))
            it_amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl_tenders.setItem(r, 2, it_amt)
            tbl_tenders.setItem(r, 3, QTableWidgetItem(t.get("reference_no") or t.get("cheque_no") or "—"))
        root.addWidget(tbl_tenders)

        a_lbl = QLabel("Bill Allocations:")
        a_lbl.setStyleSheet("font-weight: 700; color: #1E293B;")
        root.addWidget(a_lbl)

        tbl_alloc = QTableWidget(len(d.get("allocations", [])), 4)
        tbl_alloc.setHorizontalHeaderLabels(["Bill No", "Invoice No", "Invoice Date", "Allocated Amount"])
        tbl_alloc.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tbl_alloc.verticalHeader().setVisible(False)
        for r, a in enumerate(d.get("allocations", [])):
            tbl_alloc.setItem(r, 0, QTableWidgetItem(a["bill_no"]))
            tbl_alloc.setItem(r, 1, QTableWidgetItem(a["supplier_invoice_no"]))
            tbl_alloc.setItem(r, 2, QTableWidgetItem(a["invoice_date"]))
            it_amt = QTableWidgetItem(_fmt(a["allocated_rupees"]))
            it_amt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl_alloc.setItem(r, 3, it_amt)
        root.addWidget(tbl_alloc)

        # Journal Lines
        if d.get("journal_lines"):
            j_lbl = QLabel(f"Double-Entry Journal Entry (#{d.get('journal_entry_id')}):")
            j_lbl.setStyleSheet("font-weight: 700; color: #1E293B;")
            root.addWidget(j_lbl)

            tbl_j = QTableWidget(len(d["journal_lines"]), 4)
            tbl_j.setHorizontalHeaderLabels(["Account", "Debit (₹)", "Credit (₹)", "Description"])
            tbl_j.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            tbl_j.verticalHeader().setVisible(False)
            for r, l in enumerate(d["journal_lines"]):
                tbl_j.setItem(r, 0, QTableWidgetItem(f"{l['account_code']} {l['account_name']}"))
                it_dr = QTableWidgetItem(_fmt(l["debit_rupees"]) if l["debit_rupees"] > 0 else "")
                it_dr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl_j.setItem(r, 1, it_dr)
                it_cr = QTableWidgetItem(_fmt(l["credit_rupees"]) if l["credit_rupees"] > 0 else "")
                it_cr.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl_j.setItem(r, 2, it_cr)
                tbl_j.setItem(r, 3, QTableWidgetItem(l["description"]))
            root.addWidget(tbl_j)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        btn_box.addWidget(btn_close)
        root.addLayout(btn_box)


class SupplierPaymentsPage(QWidget):
    """
    Main Supplier Payments Register page:
    - Live KPI cards
    - Search & filter toolbar
    - Payments table with totals row
    - Voucher PDF generator & CSV export
    - Direct payment reversal action
    """
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._data = []
        self._suppliers = db.list_suppliers()
        self._init_ui()
        self._refresh()

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Title Area
        hdr_frame = QFrame()
        hdr_frame.setFixedHeight(74)
        hdr_frame.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        hl = QHBoxLayout(hdr_frame)
        hl.setContentsMargins(28, 0, 28, 0)

        title_l = QVBoxLayout()
        title_l.setSpacing(2)
        title = QLabel("Supplier Payments & Advances")
        title.setFont(QFont("Arial", 18, QFont.Weight.Bold))
        title.setStyleSheet("color: #0F172A;")
        sub = QLabel("Disbursement vouchers, FIFO bill allocations, advance tracking, and Section 40A(3) audit trail.")
        sub.setStyleSheet("color: #64748B; font-size: 12px;")
        title_l.addWidget(title)
        title_l.addWidget(sub)
        hl.addLayout(title_l)
        hl.addStretch()

        btn_apply_adv = QPushButton("⚡ Apply Advance")
        btn_apply_adv.setStyleSheet("background: #EEF2F6; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 6px; padding: 9px 16px; font-weight: 700; font-size: 12px;")
        btn_apply_adv.clicked.connect(self._open_apply_advance_dialog)
        hl.addWidget(btn_apply_adv)

        btn_csv = QPushButton("📥 Export CSV")
        btn_csv.setStyleSheet("background: #FFFFFF; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 6px; padding: 9px 16px; font-weight: 700; font-size: 12px;")
        btn_csv.clicked.connect(self._export_csv)
        hl.addWidget(btn_csv)

        btn_new_pay = QPushButton("+ Record Payment")
        btn_new_pay.setStyleSheet("background: #059669; color: white; border: none; border-radius: 6px; padding: 9px 20px; font-weight: 800; font-size: 13px;")
        btn_new_pay.clicked.connect(self._open_payment_dialog)
        hl.addWidget(btn_new_pay)

        root.addWidget(hdr_frame)

        # KPI Row
        kpi_row = QWidget()
        kpi_row.setStyleSheet("background-color: #F8FAFC;")
        kl = QHBoxLayout(kpi_row)
        kl.setContentsMargins(28, 14, 28, 4)
        kl.setSpacing(16)

        self.kpi_tot_paid = self._make_kpi("FY PAYMENTS MADE", "₹ 0.00", "#059669")
        self.kpi_tot_alloc = self._make_kpi("ALLOCATED TO BILLS", "₹ 0.00", "#2563EB")
        self.kpi_adv_bal = self._make_kpi("ACTIVE ADVANCES (GL 1050)", "₹ 0.00", "#D97706")
        self.kpi_rev_count = self._make_kpi("REVERSED VOUCHERS", "0 Vouchers", "#DC2626")

        kl.addWidget(self.kpi_tot_paid)
        kl.addWidget(self.kpi_tot_alloc)
        kl.addWidget(self.kpi_adv_bal)
        kl.addWidget(self.kpi_rev_count)
        root.addWidget(kpi_row)

        # Filter Toolbar
        tb_frame = QFrame()
        tb_frame.setStyleSheet("background: #F8FAFC; border-bottom: 1px solid #E2E8F0;")
        tbl = QHBoxLayout(tb_frame)
        tbl.setContentsMargins(28, 10, 28, 10)
        tbl.setSpacing(12)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search voucher no, supplier, ref/UTR, cheque...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setStyleSheet("padding: 7px 12px; border: 1px solid #CBD5E1; border-radius: 6px; background: white; font-size: 12px;")
        self.search_input.textChanged.connect(self._refresh)
        tbl.addWidget(self.search_input, 3)

        self.sup_filter = QComboBox()
        self.sup_filter.addItem("All Suppliers", None)
        for s in self._suppliers:
            self.sup_filter.addItem(s["name"], s["id"])
        self.sup_filter.currentIndexChanged.connect(self._refresh)
        self.sup_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px; background: white;")
        tbl.addWidget(self.sup_filter, 2)

        self.mode_filter = QComboBox()
        self.mode_filter.addItem("All Tender Modes", None)
        for m in ["BANK_TRANSFER", "CASH", "UPI", "CARD", "CHEQUE", "EXISTING_ADVANCE"]:
            self.mode_filter.addItem(m.replace("_", " "), m)
        self.mode_filter.currentIndexChanged.connect(self._refresh)
        self.mode_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px; background: white;")
        tbl.addWidget(self.mode_filter, 2)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", None)
        self.status_filter.addItem("Posted", "POSTED")
        self.status_filter.addItem("Cancelled / Reversed", "CANCELLED")
        self.status_filter.currentIndexChanged.connect(self._refresh)
        self.status_filter.setStyleSheet("padding: 6px; border: 1px solid #CBD5E1; border-radius: 6px; background: white;")
        tbl.addWidget(self.status_filter, 1)

        root.addWidget(tb_frame)

        # Table Area
        content_area = QWidget()
        content_area.setStyleSheet("background-color: #F8FAFC;")
        cl = QVBoxLayout(content_area)
        cl.setContentsMargins(28, 12, 28, 14)

        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels([
            "Voucher No", "Date", "Supplier", "Mode(s)", "Ref / UTR / Cheque",
            "Total (₹)", "Allocated (₹)", "Advance (₹)", "Status", "Actions"
        ])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                gridline-color: #F1F5F9;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-weight: 700;
                font-size: 12px;
                padding: 10px 8px;
                border: none;
                border-bottom: 2px solid #E2E8F0;
            }
        """)

        h = self.table.horizontalHeader()
        h.setStretchLastSection(False)
        for col in range(9):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(9, 210)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        cl.addWidget(self.table)
        root.addWidget(content_area, 1)

    def _make_kpi(self, title: str, value: str, color: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {color};
                border-radius: 8px;
                padding: 12px 16px;
            }}
        """)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        tl = QLabel(title)
        tl.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        vl = QLabel(value)
        vl.setStyleSheet(f"color: #0F172A; font-size: 20px; font-weight: 900;")
        cl.addWidget(tl)
        cl.addWidget(vl)
        card.val_label = vl
        return card

    def _refresh(self):
        filters = {}
        if self.sup_filter.currentData():
            filters["supplier_id"] = self.sup_filter.currentData()
        if self.mode_filter.currentData():
            filters["tender_mode"] = self.mode_filter.currentData()
        if self.status_filter.currentData():
            filters["status"] = self.status_filter.currentData()
        s_txt = self.search_input.text().strip()
        if s_txt:
            filters["search"] = s_txt

        self._data = db.list_supplier_payments(filters)

        # Update KPIs
        kpis = db.get_supplier_payments_kpis()
        self.kpi_tot_paid.val_label.setText(_fmt(kpis["fy_payments_rupees"]))
        self.kpi_tot_alloc.val_label.setText(_fmt(kpis["fy_allocated_rupees"]))
        self.kpi_adv_bal.val_label.setText(_fmt(kpis["active_advances_rupees"]))
        self.kpi_rev_count.val_label.setText(f"{kpis['reversed_vouchers_count']} Vouchers")

        # Populate Table
        n_rows = len(self._data)
        has_totals = n_rows > 0
        self.table.setRowCount(n_rows + (1 if has_totals else 0))

        tot_p = 0.0
        tot_a = 0.0
        tot_adv = 0.0
        max_act_w = 210

        def _make_row_btn(label: str, base_css: str, hover_css: str) -> QPushButton:
            btn = QPushButton(label)
            btn.setObjectName("spRowActBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton#spRowActBtn {{ {base_css} min-height: 22px; max-height: 26px; "
                f"padding: 3px 9px; font-size: 11px; font-weight: 600; border-radius: 4px; }}"
                f"QPushButton#spRowActBtn:hover {{ {hover_css} }}"
            )
            btn.setMinimumWidth(btn.sizeHint().width())
            return btn

        for r, p in enumerate(self._data):
            tot_p += p["total_rupees"] if p["status"] == "POSTED" else 0.0
            tot_a += p["allocated_rupees"] if p["status"] == "POSTED" else 0.0
            tot_adv += p["advance_rupees"] if p["status"] == "POSTED" else 0.0

            it_vno = QTableWidgetItem(p["voucher_no"])
            it_vno.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(r, 0, it_vno)

            it_dt = QTableWidgetItem(p["payment_date"])
            self.table.setItem(r, 1, it_dt)

            it_sup = QTableWidgetItem(f"{p['supplier_name']} ({p.get('supplier_code') or 'SUP'})")
            self.table.setItem(r, 2, it_sup)

            modes_str = (p.get("tender_modes") or "—").replace(",", ", ")
            self.table.setItem(r, 3, QTableWidgetItem(modes_str))

            ref_str = (p.get("reference_nos") or "—").replace(",", ", ")
            self.table.setItem(r, 4, QTableWidgetItem(ref_str))

            it_tot = QTableWidgetItem(_fmt(p["total_rupees"]))
            it_tot.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_tot.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(r, 5, it_tot)

            it_alloc = QTableWidgetItem(_fmt(p["allocated_rupees"]))
            it_alloc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 6, it_alloc)

            it_adv = QTableWidgetItem(_fmt(p["advance_rupees"]))
            it_adv.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 7, it_adv)

            st = p["status"]
            badge = _badge(st, "#D1FAE5" if st == "POSTED" else "#FEE2E2", "#065F46" if st == "POSTED" else "#991B1B")
            self.table.setCellWidget(r, 8, badge)

            # Row Action Buttons
            act_w = QWidget()
            act_w.setStyleSheet("background: transparent;")
            al = QHBoxLayout(act_w)
            al.setContentsMargins(4, 2, 4, 2)
            al.setSpacing(6)
            al.setAlignment(Qt.AlignmentFlag.AlignCenter)

            btn_view = _make_row_btn("View", "background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;", "background: #E2E8F0;")
            btn_view.clicked.connect(lambda _, pid=p["id"]: self._view_voucher(pid))
            al.addWidget(btn_view)

            btn_pdf = _make_row_btn("PDF", "background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1;", "background: #E2E8F0;")
            btn_pdf.clicked.connect(lambda _, pid=p["id"]: self._generate_pdf(pid))
            al.addWidget(btn_pdf)

            if st == "POSTED":
                btn_rev = _make_row_btn("↺ Reverse", "background: #FEE2E2; color: #991B1B; border: 1px solid #FECACA; font-weight: 700;", "background: #FECACA;")
                btn_rev.clicked.connect(lambda _, pid=p["id"], vno=p["voucher_no"]: self._reverse_voucher(pid, vno))
                al.addWidget(btn_rev)

            max_act_w = max(max_act_w, act_w.sizeHint().width() + 28)
            self.table.setCellWidget(r, 9, act_w)
            self.table.setRowHeight(r, 46)

        self.table.setColumnWidth(9, max_act_w)

        # Totals Row
        if has_totals:
            tot_row = n_rows
            it_lbl = QTableWidgetItem("Active FY Totals:")
            it_lbl.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            self.table.setItem(tot_row, 2, it_lbl)

            it_t = QTableWidgetItem(_fmt(tot_p))
            it_t.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_t.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(tot_row, 5, it_t)

            it_al = QTableWidgetItem(_fmt(tot_a))
            it_al.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_al.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(tot_row, 6, it_al)

            it_ad = QTableWidgetItem(_fmt(tot_adv))
            it_ad.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            it_ad.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(tot_row, 7, it_ad)

            for c in range(10):
                item = self.table.item(tot_row, c)
                if item:
                    item.setBackground(QColor("#F1F5F9"))
            self.table.setRowHeight(tot_row, 38)

    def _open_payment_dialog(self, supplier_id: Optional[int] = None, bill_id: Optional[int] = None):
        dlg = PaymentVoucherDialog(self, preselected_supplier_id=supplier_id, preselected_bill_id=bill_id)
        if dlg.exec():
            self._refresh()

    def _open_apply_advance_dialog(self):
        dlg = ApplyAdvanceDialog(self)
        if dlg.exec():
            self._refresh()

    def _view_voucher(self, pid: int):
        dlg = PaymentVoucherDetailsDialog(self, payment_id=pid)
        dlg.exec()

    def _reverse_voucher(self, pid: int, vno: str):
        from PyQt6.QtWidgets import QInputDialog
        reason, ok = QInputDialog.getText(self, "Reverse Payment Voucher", f"Enter reason for reversing payment voucher {vno}:")
        if ok and reason.strip():
            try:
                res = db.reverse_supplier_payment(pid, reason.strip())
                QMessageBox.information(self, "Payment Reversed", f"Voucher <b>{vno}</b> has been reversed!\nReversal JE: #{res['reversal_entry_id']}")
                self._refresh()
            except Exception as e:
                show_friendly_error(self, "Reversal Blocked", e)

    def _generate_pdf(self, pid: int):
        details = db.get_supplier_payment_details(pid)
        if not details:
            QMessageBox.warning(self, "Error", "Voucher details not found.")
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self, "Save Payment Voucher PDF",
            f"Voucher_{details['voucher_no'].replace('/', '_')}.pdf",
            "PDF Files (*.pdf)"
        )
        if not out_path:
            return

        try:
            generate_payment_voucher_pdf(pid, out_path)
            QMessageBox.information(self, "PDF Exported", f"Payment voucher saved to:\n{out_path}")
        except Exception as e:
            show_friendly_error(self, "PDF Generation Failed", e)

    def _export_csv(self):
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Payments CSV", "Supplier_Payments.csv", "CSV Files (*.csv)")
        if not out_path:
            return

        try:
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Voucher No", "Date", "Supplier", "Modes", "References", "Total (₹)", "Allocated (₹)", "Advance (₹)", "Status"])
                for p in self._data:
                    writer.writerow([
                        p["voucher_no"], p["payment_date"], p["supplier_name"],
                        p.get("tender_modes") or "", p.get("reference_nos") or "",
                        f"{p['total_rupees']:.2f}", f"{p['allocated_rupees']:.2f}",
                        f"{p['advance_rupees']:.2f}", p["status"]
                    ])
            QMessageBox.information(self, "CSV Exported", f"Successfully exported {len(self._data)} vouchers to CSV!")
        except Exception as e:
            show_friendly_error(self, "CSV Export Failed", e)


def generate_payment_voucher_pdf(payment_id: int, output_path: str):
    """Generates a professional branded A4 payment voucher PDF using ReportLab."""
    from reportlab.lib.pagesizes import letter, A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    d = db.get_supplier_payment_details(payment_id)
    if not d:
        raise ValueError(f"Payment voucher #{payment_id} not found.")

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "VoucherTitle",
        parent=styles["Heading1"],
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#0F172A"),
        fontName="Helvetica-Bold"
    )
    normal_style = ParagraphStyle(
        "NormalSmall",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#334155")
    )
    bold_style = ParagraphStyle(
        "BoldSmall",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#0F172A"),
        fontName="Helvetica-Bold"
    )

    elements = []

    # Showroom Header
    elements.append(Paragraph("<b>FALCON EV SHOWROOM & SERVICE CENTER</b>", title_style))
    elements.append(Paragraph("104 Falcon Avenue, EV Tech Park, Kolkata — 700091 | GSTIN: 19BUAPA4848M1ZD", normal_style))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#059669"), spaceBefore=8, spaceAfter=14))

    # Voucher Header Grid
    hdr_data = [
        [Paragraph(f"<b>PAYMENT VOUCHER</b><br/><font color='#64748B'>#{d['voucher_no']}</font>", title_style),
         Paragraph(f"<b>Date:</b> {d['payment_date']}<br/><b>FY:</b> {d['fy']}<br/><b>Status:</b> {d['status']}", normal_style)]
    ]
    hdr_table = Table(hdr_data, colWidths=[320, 200])
    elements.append(hdr_table)
    elements.append(Spacer(1, 14))

    # Supplier Box
    sup_data = [
        [Paragraph(f"<b>Paid To (Vendor):</b>", bold_style), Paragraph(f"<b>Payment Summary:</b>", bold_style)],
        [Paragraph(f"<b>{d['supplier_name']}</b><br/>Code: {d.get('supplier_code') or 'SUP'}<br/>GSTIN: {d.get('supplier_gstin') or 'Unregistered'}<br/>Phone: {d.get('supplier_phone') or '—'}", normal_style),
         Paragraph(f"Total Paid: <b>₹ {d['total_rupees']:,.2f}</b><br/>Allocated to Bills: ₹ {d['allocated_rupees']:,.2f}<br/>Advance Remainder: ₹ {d['advance_rupees']:,.2f}", normal_style)]
    ]
    sup_table = Table(sup_data, colWidths=[260, 260])
    sup_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E1")),
        ("PADDING", (0, 0), (-1, -1), 8),
    ]))
    elements.append(sup_table)
    elements.append(Spacer(1, 16))

    # Tenders Table
    elements.append(Paragraph("<b>Disbursement Tenders:</b>", bold_style))
    elements.append(Spacer(1, 4))
    t_rows = [["Mode", "Account", "Amount (₹)", "Reference / Cheque"]]
    for t in d.get("tenders", []):
        t_rows.append([t["tender_mode"], f"{t['account_code']} {t['account_name']}", f"₹ {t['amount_rupees']:,.2f}", t.get("reference_no") or t.get("cheque_no") or "—"])
    t_table = Table(t_rows, colWidths=[120, 150, 100, 150])
    t_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("ALIGN", (2, 1), (2, -1), "RIGHT"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    elements.append(t_table)
    elements.append(Spacer(1, 16))

    # Allocations Table
    if d.get("allocations"):
        elements.append(Paragraph("<b>Bills Allocated:</b>", bold_style))
        elements.append(Spacer(1, 4))
        a_rows = [["Bill No", "Supplier Invoice No", "Bill Date", "Allocated (₹)"]]
        for a in d["allocations"]:
            a_rows.append([a["bill_no"], a["supplier_invoice_no"], a["invoice_date"], f"₹ {a['allocated_rupees']:,.2f}"])
        a_table = Table(a_rows, colWidths=[130, 140, 110, 140])
        a_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1F5F9")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("ALIGN", (3, 1), (3, -1), "RIGHT"),
            ("PADDING", (0, 0), (-1, -1), 6),
        ]))
        elements.append(a_table)
        elements.append(Spacer(1, 24))

    # Signatures
    sig_data = [
        ["Prepared By: ________________", "Verified By: ________________", "Authorized Signatory: ________________"]
    ]
    sig_table = Table(sig_data, colWidths=[170, 170, 180])
    sig_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.HexColor("#475569")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("PADDING", (0, 0), (-1, -1), 10),
    ]))
    elements.append(sig_table)

    doc.build(elements)
