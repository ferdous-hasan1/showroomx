"""
pages/sell.py — Point of Sale (POS) & Billing for Falcon EV Showroom.
Modern 3-column layout matching showroom commercial ERP specifications:
- Left Column: Category Pills, Search & Barcode input, 2-Column Product Cards Grid
- Middle Column: Draft Bill Header, Customer Selector, Cart Items List, Bill Summary Card
- Right Column: Payment & Multi-Tender Panel (Cash, UPI, Bank, Card, Finance), On-Road & Notes Tabs, Actions
"""
from __future__ import annotations

import os
import sys
import subprocess
from datetime import datetime
from typing import Optional, Dict, Any, List

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QComboBox, QMessageBox, QDialog, QFormLayout,
    QAbstractItemView, QCheckBox, QInputDialog, QScrollArea,
    QGridLayout, QStackedWidget, QDoubleSpinBox, QCompleter, QListView
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QColor, QFont, QPixmap

import database as db
import pdf_invoice
import icons
from animations import show_toast
from error_utils import show_friendly_error


def _open_file(path: str):
    if not path or not os.path.exists(path):
        return
    try:
        if sys.platform == "darwin":
            subprocess.call(["open", path])
        elif sys.platform == "win32":
            os.startfile(path)
        else:
            subprocess.call(["xdg-open", path])
    except Exception as e:
        print("Error opening file:", e)


def _fmt(val: float) -> str:
    return f"₹ {float(val or 0):,.2f}"


def _next_invoice_no() -> str:
    """Generate a guaranteed-unique, gap-safe invoice number."""
    conn = db.get_connection()
    cur = conn.cursor()
    try:
        row = cur.execute("SELECT value FROM company_settings WHERE key='invoice_counter'").fetchone()
        if row:
            next_n = int(row["value"]) + 1
        else:
            mx = cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM invoices").fetchone()
            next_n = int(mx["m"]) + 1
        cur.execute(
            """INSERT INTO company_settings (key, value) VALUES ('invoice_counter', ?)
               ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            (str(next_n),)
        )
        pfx_row = cur.execute("SELECT value FROM company_settings WHERE key='invoice_prefix'").fetchone()
        prefix = pfx_row["value"].strip() if pfx_row and pfx_row["value"] else "INV"
        conn.commit()
    finally:
        conn.close()
    return f"{prefix}-{next_n:05d}"


# ──────────────────────── Customer Quick-Add Dialog ────────────────────────

class QuickCustomerDialog(QDialog):
    def __init__(self, parent=None, prefill_name=""):
        super().__init__(parent)
        self.setWindowTitle("Add New Customer")
        self.setFixedWidth(460)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self.customer_id = None
        self.customer_name = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("New Customer Registration")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        input_qss = """
            QLineEdit {
                background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 6px 10px; font-size: 12px; color: #0F172A;
            }
            QLineEdit:focus { border: 1.5px solid #059669; background: #FFFFFF; }
        """

        self.name_edit = QLineEdit(prefill_name)
        self.name_edit.setStyleSheet(input_qss)
        form.addRow("Full Name *:", self.name_edit)

        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("10-digit mobile number")
        self.phone_edit.setStyleSheet(input_qss)
        form.addRow("Phone *:", self.phone_edit)

        self.gst_edit = QLineEdit()
        self.gst_edit.setPlaceholderText("Optional (e.g. 29ABCDE1234F1Z5)")
        self.gst_edit.setStyleSheet(input_qss)
        form.addRow("GSTIN:", self.gst_edit)

        self.addr_edit = QLineEdit()
        self.addr_edit.setStyleSheet(input_qss)
        form.addRow("Address:", self.addr_edit)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 16px; font-weight: 600;")
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton("Save Customer")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("background: #059669; color: #FFFFFF; border: none; border-radius: 6px; padding: 6px 20px; font-weight: 700;")
        save_btn.clicked.connect(self._save)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _save(self):
        name = self.name_edit.text().strip()
        phone = self.phone_edit.text().strip()
        if not name or not phone:
            QMessageBox.warning(self, "Validation", "Please enter both customer Name and Phone number.")
            return

        try:
            cid = db.execute(
                """INSERT INTO customers (name, phone, gstin, address) VALUES (?, ?, ?, ?)""",
                (name, phone, self.gst_edit.text().strip(), self.addr_edit.text().strip())
            )
            self.customer_id = cid
            self.customer_name = name
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Customer Save Error", e, context="save customer")


# ──────────────────────── Modern Product Card Widget ────────────────────────

class ProductCard(QFrame):
    """
    Grid product card component for POS:
    Organized vector category badge & icon, clean typography, price,
    and stock status pill without bulky/cropped raster images.
    """
    def __init__(self, product: dict, is_in_cart: bool, on_click):
        super().__init__()
        self.product = product
        self.on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(145)
        self.setMinimumWidth(105)
        self._build_ui(is_in_cart)

    def _build_ui(self, is_in_cart: bool):
        border_col = "#10B981" if is_in_cart else "#E2E8F0"
        bg_col = "#F0FDF4" if is_in_cart else "#FFFFFF"
        self.setStyleSheet(f"""
            QFrame {{
                background-color: {bg_col};
                border: 1.5px solid {border_col};
                border-radius: 9px;
            }}
            QFrame:hover {{
                border: 1.5px solid #059669;
                background-color: #F8FAFC;
            }}
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        cat = (self.product.get("category") or "").lower()
        pname = (self.product.get("name") or "").lower()

        # Determine category badge style & vector icon
        if "battery" in cat or "battery" in pname:
            cat_tag = "BATTERY"
            cat_bg, cat_fg = "#FEF3C7", "#B45309"
            icon_name, icon_fg = "bolt", "#D97706"
        elif "helmet" in pname or "accessory" in cat:
            cat_tag = "ACCESSORY"
            cat_bg, cat_fg = "#EEF2FF", "#4338CA"
            icon_name, icon_fg = "shield", "#6366F1"
        elif "scooter" in cat or "falcon" in pname or "scooter" in pname:
            cat_tag = "EV SCOOTER"
            cat_bg, cat_fg = "#ECFDF5", "#059669"
            icon_name, icon_fg = "scooter", "#059669"
        else:
            cat_tag = "SPARE PART"
            cat_bg, cat_fg = "#F1F5F9", "#475569"
            icon_name, icon_fg = "wrench", "#0284C7"

        # Top Badge / Checkmark Row
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)

        tag_lbl = QLabel(cat_tag)
        tag_lbl.setStyleSheet(f"background-color: {cat_bg}; color: {cat_fg}; border-radius: 3px; font-size: 8.5px; font-weight: 800; padding: 2px 5px; border: none;")
        top_row.addWidget(tag_lbl)

        top_row.addStretch()
        if is_in_cart:
            chk = QLabel()
            chk.setPixmap(icons.get_pixmap("check", "#FFFFFF", 10))
            chk.setFixedSize(16, 16)
            chk.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk.setStyleSheet("background-color: #059669; border-radius: 8px; border: none;")
            top_row.addWidget(chk)
        else:
            ph = QLabel()
            ph.setFixedSize(16, 16)
            ph.setStyleSheet("border: none; background: transparent;")
            top_row.addWidget(ph)
        lay.addLayout(top_row)

        # Center: Elegant Vector Icon + Product Name
        mid_row = QHBoxLayout()
        mid_row.setSpacing(6)

        ic_box = QLabel()
        ic_box.setFixedSize(28, 28)
        ic_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic_box.setStyleSheet(f"background: {cat_bg}; border-radius: 14px; border: none;")
        ic_box.setPixmap(icons.get_pixmap(icon_name, icon_fg, 16))
        mid_row.addWidget(ic_box)

        name_lbl = QLabel(self.product["name"])
        name_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
        name_lbl.setWordWrap(True)
        mid_row.addWidget(name_lbl, 1)
        lay.addLayout(mid_row)

        lay.addStretch()

        # Price
        price_lbl = QLabel(_fmt(self.product["selling_price"]))
        price_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft)
        price_lbl.setStyleSheet("font-size: 12px; font-weight: 800; color: #047857; border: none; background: transparent;")
        lay.addWidget(price_lbl)

        # Stock status pill
        stock_qty = int(self.product.get("stock_qty") or 0)
        stock_pill = QLabel()
        stock_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stock_pill.setFixedHeight(18)

        if stock_qty <= 0:
            stock_pill.setText("Out of Stock")
            stock_pill.setStyleSheet("background-color: #FEF2F2; color: #DC2626; border-radius: 4px; font-size: 9px; font-weight: 700; padding: 1px 6px; border: none;")
        elif stock_qty <= 3:
            stock_pill.setText(f"{stock_qty} In Stock (Low)")
            stock_pill.setStyleSheet("background-color: #FEF3C7; color: #92400E; border-radius: 4px; font-size: 9px; font-weight: 700; padding: 1px 6px; border: none;")
        else:
            stock_pill.setText(f"{stock_qty} In Stock")
            stock_pill.setStyleSheet("background-color: #DCFCE7; color: #166534; border-radius: 4px; font-size: 9px; font-weight: 700; padding: 1px 6px; border: none;")
        lay.addWidget(stock_pill)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.on_click(self.product)


class SaleConfirmationDialog(QDialog):
    """
    Clear, high-contrast confirmation modal for completing sales and generating invoices.
    Prevents text clipping, clearly displays payment methods, VIN, customer, and grand total.
    """
    def __init__(self, parent, cart_len: int, grand_total: float, tenders: list, tot_paid: float, cust_name: str, chassis_no: str):
        super().__init__(parent)
        self.setWindowTitle("Confirm Sale & Invoice")
        self.setModal(True)
        self.setFixedWidth(460)
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
                border-radius: 12px;
            }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)

        # Header with Cart Icon
        hdr = QHBoxLayout()
        ic_lbl = QLabel()
        ic_lbl.setPixmap(icons.get_pixmap("shopping_cart", "#059669", 26))
        ic_lbl.setStyleSheet("border: none; background: transparent;")
        hdr.addWidget(ic_lbl)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        t_lbl = QLabel("Confirm Sale & Invoice")
        t_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        s_lbl = QLabel(f"Customer: {cust_name} • {cart_len} item(s)")
        s_lbl.setStyleSheet("font-size: 12px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(t_lbl)
        title_box.addWidget(s_lbl)
        hdr.addLayout(title_box)
        hdr.addStretch()
        lay.addLayout(hdr)

        # Amount Payable Card
        amt_card = QFrame()
        amt_card.setStyleSheet("background-color: #ECFDF5; border: 1.5px solid #A7F3D0; border-radius: 8px;")
        amt_lay = QHBoxLayout(amt_card)
        amt_lay.setContentsMargins(14, 10, 14, 10)
        a_lbl = QLabel("Total Amount")
        a_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #065F46; border: none; background: transparent;")
        amt_lay.addWidget(a_lbl)
        amt_lay.addStretch()
        tot_disp = QLabel(_fmt(grand_total))
        tot_disp.setStyleSheet("font-size: 20px; font-weight: 900; color: #047857; border: none; background: transparent;")
        amt_lay.addWidget(tot_disp)
        lay.addWidget(amt_card)

        # Payment Breakdown Card
        bd_card = QFrame()
        bd_card.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;")
        bd_lay = QVBoxLayout(bd_card)
        bd_lay.setContentsMargins(14, 10, 14, 10)
        bd_lay.setSpacing(6)

        bd_title = QLabel("PAYMENT BREAKDOWN")
        bd_title.setStyleSheet("font-size: 10.5px; font-weight: 800; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")
        bd_lay.addWidget(bd_title)

        for t in tenders:
            t_row = QHBoxLayout()
            t_name = QLabel(t["tender_type"].replace("_", " ").title())
            t_name.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155; border: none; background: transparent;")
            t_amt = QLabel(_fmt(t["amount"]))
            t_amt.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
            t_row.addWidget(t_name)
            t_row.addStretch()
            t_row.addWidget(t_amt)
            bd_lay.addLayout(t_row)

        if tot_paid < grand_total:
            due_row = QHBoxLayout()
            due_lbl = QLabel("Remaining Due (Partial):")
            due_lbl.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #DC2626; border: none; background: transparent;")
            due_amt = QLabel(_fmt(grand_total - tot_paid))
            due_amt.setStyleSheet("font-size: 12px; font-weight: 800; color: #DC2626; border: none; background: transparent;")
            due_row.addWidget(due_lbl)
            due_row.addStretch()
            due_row.addWidget(due_amt)
            bd_lay.addLayout(due_row)
        else:
            settled_lbl = QLabel("✓ Full Settlement Paid")
            settled_lbl.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #059669; border: none; background: transparent;")
            bd_lay.addWidget(settled_lbl)

        lay.addWidget(bd_card)

        # Vehicle VIN info if any
        if chassis_no:
            vin_box = QLabel(f"<b>Vehicle VIN / Chassis:</b> {chassis_no}")
            vin_box.setStyleSheet("font-size: 11.5px; color: #1E293B; background: #F1F5F9; border-radius: 6px; padding: 6px 10px; border: 1px solid #E2E8F0;")
            lay.addWidget(vin_box)

        # Buttons Row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(38)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                font-size: 13px;
                font-weight: 700;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 0 18px;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("✓  Complete Sale & Generate Invoice")
        confirm_btn.setFixedHeight(38)
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 700;
                border: 1px solid #047857;
                border-radius: 6px;
                padding: 0 20px;
            }
            QPushButton:hover {
                background-color: #047857;
            }
        """)
        confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(confirm_btn)

        lay.addLayout(btn_row)


# ──────────────────────── Vehicle Unit Selection Dialog ─────────────────────

class SelectVehicleUnitDialog(QDialog):
    """
    Dialog to select a specific in-stock physical vehicle unit when adding an EV scooter to cart.
    Displays Chassis No, Motor No, Battery No, Colour, and Stock Ageing Days.
    """
    def __init__(self, parent=None, product: dict = None, units: list = None):
        super().__init__(parent)
        self._product = product or {}
        self._units = units or []
        self.selected_unit = None
        self.setWindowTitle(f"Select Physical Vehicle Unit — {self._product.get('name', 'EV Scooter')}")
        self.setFixedWidth(680)
        self.setFixedHeight(480)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel(f"Assign Physical Unit for {self._product.get('name')}")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Select an in-stock scooter to link unique Chassis (VIN) and Motor serials to this sale:")
        sub.setStyleSheet("font-size: 11.5px; color: #64748B;")
        root.addWidget(title)
        root.addWidget(sub)

        # Units table
        self._tbl = QTableWidget()
        headers = ["Chassis No. (VIN)", "Motor No.", "Battery No.", "Colour", "Ageing"]
        self._tbl.setColumnCount(len(headers))
        self._tbl.setHorizontalHeaderLabels(headers)
        self._tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self._tbl.setShowGrid(False)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0; border-radius: 8px; background-color: #FFFFFF;
                alternate-background-color: #F8FAFC; font-size: 12px;
            }
            QTableWidget::item { padding: 8px 10px; border-bottom: 1px solid #F1F5F9; }
            QTableWidget::item:selected { background-color: #ECFDF5; color: #065F46; }
            QHeaderView::section {
                background-color: #F8FAFC; color: #475569; font-size: 11px; font-weight: 700;
                border: none; border-bottom: 1px solid #CBD5E1; padding: 8px;
            }
        """)
        self._tbl.setRowCount(len(self._units))
        for ri, u in enumerate(self._units):
            vals = [
                u["chassis_no"],
                u.get("motor_no") or "—",
                u.get("battery_no") or "—",
                u.get("colour") or "Standard",
                f"{u.get('days_in_stock', 0)} day(s)"
            ]
            for ci, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if ci == 0:
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                    it.setForeground(QColor("#059669"))
                self._tbl.setItem(ri, ci, it)

        if self._units:
            self._tbl.selectRow(0)
        self._tbl.doubleClicked.connect(self._on_select)
        root.addWidget(self._tbl, 1)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                font-weight: 700; padding: 8px 16px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #E2E8F0; }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        sel_btn = QPushButton("Assign Unit to Sale")
        sel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sel_btn.setStyleSheet("""
            QPushButton {
                background: #059669; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 20px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #047857; }
        """)
        sel_btn.clicked.connect(self._on_select)
        btn_box.addWidget(sel_btn)

        root.addLayout(btn_box)

    def _on_select(self):
        row = self._tbl.currentRow()
        if row < 0 or row >= len(self._units):
            QMessageBox.warning(self, "No Selection", "Please select a vehicle unit from the table.")
            return
        self.selected_unit = self._units[row]
        self.accept()


# ──────────────────────── Main Sell / POS Page ──────────────────────────────

class SellPage(QWidget):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._cart: List[Dict[str, Any]] = []
        self._products: List[Dict[str, Any]] = []
        self._selected_customer_id = None
        self._subtotal_val = 0.0
        self._disc_val = 0.0
        self._gst_pct_val = 18.0
        self._user_edited_gst = False
        self._gst_amt_val = 0.0
        self._grand_total_val = 0.0
        self._active_cat = "all"
        self._cat_buttons: Dict[str, QPushButton] = {}
        self._tender_edits: Dict[str, QLineEdit] = {}
        self._tender_chks: Dict[str, QCheckBox] = {}
        self._user_edited_received = False
        self._current_inv_no = _next_invoice_no()

        self.setObjectName("sellPage")
        self._build()
        self._load_customers()
        self._refresh_product_list()

    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(16)

        _arrow_svg = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets", "chevron_down.svg"
        ).replace("\\", "/")

        # ══════════════════════════════════════════════════════════════════════
        # COLUMN 1: Current Sale / Cart & Bill Summary (~56% width)
        # ══════════════════════════════════════════════════════════════════════
        col2 = QFrame()
        col2.setObjectName("posCartCol")
        col2.setStyleSheet(
            "QFrame#posCartCol { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 12px; }"
        )
        c2_lay = QVBoxLayout(col2)
        c2_lay.setContentsMargins(16, 14, 16, 14)
        c2_lay.setSpacing(12)

        # 1. Header Strip: "New Sale (Draft)" & High-Contrast Bill No Badge
        c2_hdr = QHBoxLayout()
        c2_hdr.setSpacing(10)
        draft_icon_box = QFrame()
        draft_icon_box.setObjectName("posHeaderBadge")
        draft_icon_box.setFixedSize(32, 32)
        draft_icon_box.setStyleSheet(
            "QFrame#posHeaderBadge { background-color: #ECFDF5; border: 1.5px solid #A7F3D0; border-radius: 8px; }"
        )
        dib_lay = QHBoxLayout(draft_icon_box)
        dib_lay.setContentsMargins(0, 0, 0, 0)
        draft_icon = QLabel()
        draft_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        draft_icon.setStyleSheet("border: none; background: transparent;")
        draft_icon.setPixmap(icons.get_pixmap("receipt", "#047857", 18))
        dib_lay.addWidget(draft_icon)
        c2_hdr.addWidget(draft_icon_box)

        c2_title = QLabel("New Sale (Draft)")
        c2_title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        c2_hdr.addWidget(c2_title)
        c2_hdr.addStretch()

        self._bill_no_lbl = QLabel(f"Bill No: {self._current_inv_no}")
        self._bill_no_lbl.setStyleSheet("""
            background-color: #0F172A; color: #FFFFFF; font-size: 12px;
            font-weight: 800; border: none; border-radius: 6px; padding: 4px 10px;
        """)
        c2_hdr.addWidget(self._bill_no_lbl)

        btn_cfg = QPushButton()
        btn_cfg.setIcon(icons.get_icon("settings", "#475569", "#0F172A", 16))
        btn_cfg.setFixedSize(30, 30)
        btn_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cfg.setToolTip("POS Tax & Cart Options")
        btn_cfg.setStyleSheet(
            "QPushButton { background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px; padding: 0; min-height: 0; min-width: 0; }"
            "QPushButton:hover { background: #E2E8F0; border-color: #94A3B8; }"
        )
        c2_hdr.addWidget(btn_cfg)
        c2_lay.addLayout(c2_hdr)

        # 2. Customer Selector Box
        cust_card = QFrame()
        cust_card.setObjectName("posCustCard")
        cust_card.setStyleSheet(
            "QFrame#posCustCard { background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        cc_lay = QVBoxLayout(cust_card)
        cc_lay.setContentsMargins(12, 9, 12, 10)
        cc_lay.setSpacing(6)

        cust_label_row = QHBoxLayout()
        cl_txt = QLabel("CUSTOMER")
        cl_txt.setStyleSheet(
            "font-size: 11px; font-weight: 800; letter-spacing: 0.6px; color: #334155; border: none; background: transparent;"
        )
        cust_label_row.addWidget(cl_txt)
        cust_label_row.addStretch()

        self._ledger_bal_badge = QLabel("Ledger Bal: ₹ 0.00")
        self._ledger_bal_badge.setStyleSheet("""
            background-color: #ECFDF5; color: #047857; font-size: 11.5px;
            font-weight: 700; border-radius: 5px; padding: 3px 9px; border: 1px solid #A7F3D0;
        """)
        cust_label_row.addWidget(self._ledger_bal_badge)
        cc_lay.addLayout(cust_label_row)

        cust_row = QHBoxLayout()
        cust_row.setSpacing(8)
        cust_icon = QLabel()
        cust_icon.setStyleSheet("border: none; background: transparent;")
        cust_icon.setPixmap(icons.get_pixmap("user", "#334155", 17))
        cust_row.addWidget(cust_icon)

        self._cust_combo = QComboBox()
        self._cust_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cust_combo.setMinimumContentsLength(10)
        self._cust_combo.setFixedHeight(34)
        self._cust_combo.setStyleSheet(f"""
            QComboBox {{
                border: 1.5px solid #94A3B8; border-radius: 6px; background: #FFFFFF;
                font-size: 13px; font-weight: 700; color: #0F172A; padding: 2px 28px 2px 10px;
            }}
            QComboBox:focus {{ border: 2px solid #059669; }}
            QComboBox::drop-down {{ border: none; width: 24px; }}
            QComboBox::down-arrow {{ image: url("{_arrow_svg}"); width: 10px; height: 10px; }}
        """)
        self._cust_combo.currentIndexChanged.connect(self._on_customer_selected)
        cust_row.addWidget(self._cust_combo, 1)

        btn_clear_cust = QPushButton()
        btn_clear_cust.setIcon(icons.get_icon("close", "#475569", "#0F172A", 14))
        btn_clear_cust.setFixedSize(34, 34)
        btn_clear_cust.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_cust.setStyleSheet(
            "QPushButton { border: 1.5px solid #CBD5E1; border-radius: 6px; background: #FFFFFF; padding: 0; min-height: 0; min-width: 0; }"
            "QPushButton:hover { background: #F1F5F9; border-color: #94A3B8; }"
        )
        btn_clear_cust.setToolTip("Reset to Walk-in customer")
        btn_clear_cust.clicked.connect(lambda: self._cust_combo.setCurrentIndex(0))
        cust_row.addWidget(btn_clear_cust)

        btn_add_cust = QPushButton("+")
        btn_add_cust.setFixedSize(34, 34)
        btn_add_cust.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_cust.setStyleSheet(
            "QPushButton { background: #059669; color: #FFFFFF; border: none; border-radius: 6px; "
            "font-size: 17px; font-weight: 800; padding: 0; min-height: 34px; max-height: 34px; min-width: 34px; max-width: 34px; }"
            "QPushButton:hover { background: #047857; }"
        )
        btn_add_cust.setToolTip("Add new customer")
        btn_add_cust.clicked.connect(self._add_new_customer)
        cust_row.addWidget(btn_add_cust)

        cc_lay.addLayout(cust_row)
        c2_lay.addWidget(cust_card)

        # 2b. Highlighted Quick Add Product / Barcode Strip
        add_card = QFrame()
        add_card.setObjectName("posQuickAddBar")
        add_card.setStyleSheet(
            "QFrame#posQuickAddBar { background-color: #ECFDF5; border: 1.5px solid #10B981; border-radius: 10px; }"
        )
        add_outer = QVBoxLayout(add_card)
        add_outer.setContentsMargins(12, 9, 12, 10)
        add_outer.setSpacing(6)

        add_hdr_row = QHBoxLayout()
        add_hdr_lbl = QLabel("ADD PRODUCT OR SCAN BARCODE")
        add_hdr_lbl.setStyleSheet(
            "font-size: 11px; font-weight: 800; letter-spacing: 0.6px; color: #065F46; border: none; background: transparent;"
        )
        add_hdr_row.addWidget(add_hdr_lbl)
        add_hdr_row.addStretch()
        add_hint_lbl = QLabel("Press Enter or click + Add")
        add_hint_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #047857; border: none; background: transparent;")
        add_hdr_row.addWidget(add_hint_lbl)
        add_outer.addLayout(add_hdr_row)

        ac_lay = QHBoxLayout()
        ac_lay.setContentsMargins(0, 0, 0, 0)
        ac_lay.setSpacing(8)

        self._cat_combo = QComboBox()
        self._cat_combo.setFixedHeight(36)
        self._cat_combo.setMinimumWidth(134)
        for c_key, c_lbl in [
            ("all", "All Categories"),
            ("scooter", "EV Scooters"),
            ("battery", "Batteries"),
            ("part", "Spare Parts"),
            ("accessory", "Accessories"),
        ]:
            self._cat_combo.addItem(c_lbl, c_key)
        cat_lv = QListView(self._cat_combo)
        cat_lv.setStyleSheet("background: #FFFFFF; color: #0F172A; selection-background-color: #D1FAE5; selection-color: #065F46;")
        self._cat_combo.setView(cat_lv)
        self._cat_combo.setStyleSheet(f"""
            QComboBox {{
                border: 1.5px solid #6EE7B7; border-radius: 6px; background: #FFFFFF;
                font-size: 12.5px; font-weight: 700; color: #0F172A; padding: 2px 26px 2px 10px;
            }}
            QComboBox:focus {{ border: 2px solid #047857; }}
            QComboBox::drop-down {{ border: none; width: 22px; }}
            QComboBox::down-arrow {{ image: url("{_arrow_svg}"); width: 10px; height: 10px; }}
        """)
        self._cat_combo.currentIndexChanged.connect(
            lambda: self._on_cat_filter_clicked(self._cat_combo.currentData() or "all")
        )
        ac_lay.addWidget(self._cat_combo)

        self._product_combo = QComboBox()
        self._product_combo.setEditable(True)
        self._product_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._product_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._product_combo.setMinimumContentsLength(16)
        self._product_combo.setFixedHeight(36)
        prod_lv = QListView(self._product_combo)
        prod_lv.setStyleSheet("background: #FFFFFF; color: #0F172A; selection-background-color: #D1FAE5; selection-color: #065F46;")
        self._product_combo.setView(prod_lv)
        comp = QCompleter(self._product_combo.model(), self._product_combo)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self._product_combo.setCompleter(comp)
        self._product_combo.lineEdit().setPlaceholderText("Search model or barcode...")
        self._product_combo.lineEdit().returnPressed.connect(self._on_search_enter)
        self._product_combo.setStyleSheet(f"""
            QComboBox {{
                border: 1.5px solid #6EE7B7; border-radius: 6px; background: #FFFFFF;
                font-size: 13px; font-weight: 600; color: #0F172A; padding: 2px 26px 2px 10px;
            }}
            QComboBox:focus {{ border: 2px solid #047857; }}
            QComboBox::drop-down {{ border: none; width: 22px; }}
            QComboBox::down-arrow {{ image: url("{_arrow_svg}"); width: 10px; height: 10px; }}
        """)
        self._search_bar = self._product_combo.lineEdit()
        ac_lay.addWidget(self._product_combo, 1)

        btn_scan = QPushButton()
        btn_scan.setObjectName("posScanBtn")
        btn_scan.setFixedSize(36, 36)
        btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_scan.setIcon(icons.get_icon("barcode", "#0F172A", "#047857", 18))
        btn_scan.setStyleSheet(
            "QPushButton#posScanBtn { background: #FFFFFF; border: 1.5px solid #6EE7B7; border-radius: 6px; "
            "padding: 0; min-height: 34px; max-height: 34px; min-width: 34px; max-width: 34px; }"
            "QPushButton#posScanBtn:hover { background: #D1FAE5; border-color: #059669; }"
        )
        btn_scan.setToolTip("Scan barcode or chassis number")
        btn_scan.clicked.connect(self._on_barcode_scan_prompt)
        ac_lay.addWidget(btn_scan)

        btn_add_item = QPushButton(" Add Item")
        btn_add_item.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        btn_add_item.setFixedHeight(36)
        btn_add_item.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_item.setStyleSheet(
            "QPushButton { background: #047857; color: #FFFFFF; border: none; border-radius: 6px; "
            "padding: 0 14px; font-size: 13px; font-weight: 800; min-height: 0; }"
            "QPushButton:hover { background: #065F46; }"
        )
        btn_add_item.clicked.connect(self._on_add_selected_product)
        ac_lay.addWidget(btn_add_item)

        add_outer.addLayout(ac_lay)
        c2_lay.addWidget(add_card)

        # 3. Cart Area (Helpful Empty State OR Crisp Items Table)
        self._cart_stack = QStackedWidget()
        self._cart_stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

        empty_cart = QFrame()
        empty_cart.setObjectName("posEmptyCart")
        empty_cart.setStyleSheet(
            "QFrame#posEmptyCart { background-color: #F8FAFC; border: 1.5px dashed #CBD5E1; border-radius: 10px; }"
        )
        ec_lay = QVBoxLayout(empty_cart)
        ec_lay.setContentsMargins(24, 24, 24, 24)
        ec_lay.setSpacing(10)
        ec_lay.addStretch(1)

        ec_badge = QFrame()
        ec_badge.setObjectName("posEmptyBadge")
        ec_badge.setFixedSize(56, 56)
        ec_badge.setStyleSheet(
            "QFrame#posEmptyBadge { background-color: #ECFDF5; border: 1.5px solid #A7F3D0; border-radius: 28px; }"
        )
        eb_lay = QHBoxLayout(ec_badge)
        eb_lay.setContentsMargins(0, 0, 0, 0)
        eb_ic = QLabel()
        eb_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eb_ic.setStyleSheet("border: none; background: transparent;")
        eb_ic.setPixmap(icons.get_pixmap("scooter", "#047857", 28))
        eb_lay.addWidget(eb_ic)
        ec_lay.addWidget(ec_badge, 0, Qt.AlignmentFlag.AlignCenter)

        ec_title = QLabel("Ready for a New Sale — Cart is Empty")
        ec_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ec_title.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        ec_lay.addWidget(ec_title)

        ec_sub = QLabel(
            "Pick an EV Scooter, Battery, Spare Part, or Accessory in the green bar above "
            "and click '+ Add Item' (or scan a barcode) to build this invoice."
        )
        ec_sub.setWordWrap(True)
        ec_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ec_sub.setStyleSheet("font-size: 12.5px; font-weight: 500; color: #475569; border: none; background: transparent;")
        ec_lay.addWidget(ec_sub)

        ec_tips = QHBoxLayout()
        ec_tips.setSpacing(8)
        ec_tips.addStretch()
        for tip_txt in ["1. Select Customer", "2. Add Vehicle / Parts", "3. Collect Payment & Print"]:
            tp = QLabel(tip_txt)
            tp.setStyleSheet(
                "background-color: #FFFFFF; color: #334155; border: 1px solid #CBD5E1; "
                "border-radius: 6px; padding: 5px 10px; font-size: 11px; font-weight: 700;"
            )
            ec_tips.addWidget(tp)
        ec_tips.addStretch()
        ec_lay.addLayout(ec_tips)
        ec_lay.addStretch(1)
        self._cart_stack.addWidget(empty_cart)

        self._cart_table = QTableWidget()
        self._cart_table.setColumnCount(6)
        self._cart_table.setHorizontalHeaderLabels(["#", "Item", "Price (₹)", "Qty", "Total (₹)", ""])
        self._cart_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._cart_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._cart_table.setAlternatingRowColors(True)
        self._cart_table.verticalHeader().setVisible(False)
        self._cart_table.verticalHeader().setDefaultSectionSize(52)
        self._cart_table.setShowGrid(False)
        self._cart_table.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1; border-radius: 8px; font-size: 12.5px;
            }
            QTableWidget::item { padding: 4px 6px; border-bottom: 1px solid #E2E8F0; color: #0F172A; font-weight: 600; }
            QTableWidget::item:selected { background-color: #ECFDF5; color: #0F172A; }
            QHeaderView::section {
                background: #F1F5F9; color: #334155; font-size: 11px; font-weight: 800;
                border: none; border-bottom: 1.5px solid #CBD5E1; padding: 8px 8px;
            }
        """)
        for col_idx, align in [
            (0, Qt.AlignmentFlag.AlignCenter),
            (1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            (2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (3, Qt.AlignmentFlag.AlignCenter),
            (4, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (5, Qt.AlignmentFlag.AlignCenter),
        ]:
            hi = self._cart_table.horizontalHeaderItem(col_idx)
            if hi is not None:
                hi.setTextAlignment(align)
        ch = self._cart_table.horizontalHeader()
        ch.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self._cart_table.setColumnWidth(0, 28)
        ch.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        ch.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._cart_table.setColumnWidth(2, 118)
        ch.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._cart_table.setColumnWidth(3, 98)
        ch.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self._cart_table.setColumnWidth(4, 92)
        ch.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._cart_table.setColumnWidth(5, 32)
        self._cart_stack.addWidget(self._cart_table)
        self._cart_stack.setCurrentIndex(0)
        c2_lay.addWidget(self._cart_stack, 1)

        # 4. Bill Summary Card (Bottom of Column 1)
        summary_card = QFrame()
        summary_card.setObjectName("posSummaryCard")
        summary_card.setStyleSheet(
            "QFrame#posSummaryCard { background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        sum_lay = QVBoxLayout(summary_card)
        sum_lay.setContentsMargins(14, 10, 14, 10)
        sum_lay.setSpacing(7)

        sum_hdr = QHBoxLayout()
        sh_lbl = QLabel("BILL SUMMARY")
        sh_lbl.setStyleSheet(
            "font-size: 11.5px; font-weight: 800; letter-spacing: 0.6px; color: #0F172A; border: none; background: transparent;"
        )
        sum_hdr.addWidget(sh_lbl)
        sum_hdr.addStretch()

        self._gst_combo = QComboBox()
        self._gst_combo.addItems(["GST @ 0%", "GST @ 5%", "GST @ 12%", "GST @ 18%", "GST @ 28%", "Custom..."])
        self._gst_combo.setCurrentText("GST @ 18%")
        self._gst_combo.setFixedHeight(28)
        self._gst_combo.setStyleSheet(f"""
            QComboBox {{
                border: 1.5px solid #6EE7B7; border-radius: 6px; background: #ECFDF5;
                font-size: 12px; font-weight: 800; color: #047857; padding: 2px 24px 2px 10px;
            }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox::down-arrow {{ image: url("{_arrow_svg}"); width: 9px; height: 9px; }}
        """)
        self._gst_combo.currentTextChanged.connect(self._on_gst_rate_changed)
        sum_hdr.addWidget(self._gst_combo)
        sum_lay.addLayout(sum_hdr)

        # 2-column breakdown (clean vertical alignment)
        grid_sum = QGridLayout()
        grid_sum.setHorizontalSpacing(14)
        grid_sum.setVerticalSpacing(5)
        grid_sum.setColumnStretch(0, 3)
        grid_sum.setColumnStretch(1, 2)
        grid_sum.setColumnStretch(2, 3)
        grid_sum.setColumnStretch(3, 2)

        lbl_style = "font-size: 12px; font-weight: 600; color: #334155; border: none; background: transparent;"
        val_style = "font-size: 12.5px; font-weight: 700; color: #0F172A; border: none; background: transparent;"

        # Left Column
        l_items = QLabel("Items")
        l_items.setStyleSheet(lbl_style)
        grid_sum.addWidget(l_items, 0, 0)
        self._sum_items_lbl = QLabel("0")
        self._sum_items_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_items_lbl.setStyleSheet(val_style)
        grid_sum.addWidget(self._sum_items_lbl, 0, 1)

        l_sub = QLabel("Subtotal")
        l_sub.setStyleSheet(lbl_style)
        grid_sum.addWidget(l_sub, 1, 0)
        self._sum_subtot_lbl = QLabel("₹ 0.00")
        self._sum_subtot_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_subtot_lbl.setStyleSheet(val_style)
        grid_sum.addWidget(self._sum_subtot_lbl, 1, 1)

        disc_wrap = QWidget()
        disc_wrap.setStyleSheet("background: transparent; border: none;")
        disc_row = QHBoxLayout(disc_wrap)
        disc_row.setContentsMargins(0, 0, 0, 0)
        disc_row.setSpacing(6)
        disc_lbl = QLabel("Discount (-)")
        disc_lbl.setStyleSheet(lbl_style)
        btn_disc_edit = QPushButton(" Edit")
        btn_disc_edit.setIcon(icons.get_icon("edit", "#047857", "#065F46", 11))
        btn_disc_edit.setFixedHeight(20)
        btn_disc_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_disc_edit.setStyleSheet(
            "QPushButton { background: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; border-radius: 4px; "
            "font-size: 10.5px; font-weight: 700; padding: 0 6px; min-height: 0; min-width: 0; }"
            "QPushButton:hover { background: #D1FAE5; }"
        )
        btn_disc_edit.setToolTip("Edit Discount")
        btn_disc_edit.clicked.connect(self._prompt_discount)
        disc_row.addWidget(disc_lbl)
        disc_row.addWidget(btn_disc_edit)
        disc_row.addStretch()
        grid_sum.addWidget(disc_wrap, 2, 0)

        self._sum_disc_lbl = QLabel("₹ 0.00")
        self._sum_disc_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_disc_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #D97706; border: none; background: transparent;")
        grid_sum.addWidget(self._sum_disc_lbl, 2, 1)

        l_tax = QLabel("Taxable Value")
        l_tax.setStyleSheet(lbl_style)
        grid_sum.addWidget(l_tax, 3, 0)
        self._sum_taxable_lbl = QLabel("₹ 0.00")
        self._sum_taxable_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_taxable_lbl.setStyleSheet(val_style)
        grid_sum.addWidget(self._sum_taxable_lbl, 3, 1)

        # Right Column
        self._lbl_cgst_title = QLabel("CGST (9%)")
        self._lbl_cgst_title.setStyleSheet(lbl_style)
        grid_sum.addWidget(self._lbl_cgst_title, 0, 2)
        self._sum_cgst_lbl = QLabel("₹ 0.00")
        self._sum_cgst_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_cgst_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155; border: none; background: transparent;")
        grid_sum.addWidget(self._sum_cgst_lbl, 0, 3)

        self._lbl_sgst_title = QLabel("SGST (9%)")
        self._lbl_sgst_title.setStyleSheet(lbl_style)
        grid_sum.addWidget(self._lbl_sgst_title, 1, 2)
        self._sum_sgst_lbl = QLabel("₹ 0.00")
        self._sum_sgst_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_sgst_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #334155; border: none; background: transparent;")
        grid_sum.addWidget(self._sum_sgst_lbl, 1, 3)

        l_tgst = QLabel("Total GST")
        l_tgst.setStyleSheet(lbl_style)
        grid_sum.addWidget(l_tgst, 2, 2)
        self._sum_tot_gst_lbl = QLabel("₹ 0.00")
        self._sum_tot_gst_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._sum_tot_gst_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #047857; border: none; background: transparent;")
        grid_sum.addWidget(self._sum_tot_gst_lbl, 2, 3)

        sum_lay.addLayout(grid_sum)

        # Grand Total High-Contrast Hero Bar
        gt_box = QFrame()
        gt_box.setObjectName("posGrandTotal")
        gt_box.setFixedHeight(48)
        gt_box.setStyleSheet(
            "QFrame#posGrandTotal { background-color: #064E3B; border: 1.5px solid #047857; border-radius: 8px; }"
        )
        gt_lay = QHBoxLayout(gt_box)
        gt_lay.setContentsMargins(16, 0, 16, 0)

        gt_title = QLabel("GRAND TOTAL")
        gt_title.setStyleSheet(
            "font-size: 13px; font-weight: 800; letter-spacing: 0.7px; color: #A7F3D0; border: none; background: transparent;"
        )
        gt_lay.addWidget(gt_title)
        gt_lay.addStretch()

        self._grand_total_lbl = QLabel("₹ 0.00")
        self._grand_total_lbl.setStyleSheet("font-size: 22px; font-weight: 900; color: #FFFFFF; border: none; background: transparent;")
        gt_lay.addWidget(self._grand_total_lbl)

        sum_lay.addWidget(gt_box)
        c2_lay.addWidget(summary_card)

        root.addWidget(col2, 56)

        # ══════════════════════════════════════════════════════════════════════
        # COLUMN 2: Payment & Checkout Panel (Right, 44% width)
        # ══════════════════════════════════════════════════════════════════════
        col3 = QFrame()
        col3.setObjectName("posCheckoutCol")
        col3.setStyleSheet(
            "QFrame#posCheckoutCol { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 12px; }"
        )
        c3_lay = QVBoxLayout(col3)
        c3_lay.setContentsMargins(16, 14, 16, 14)
        c3_lay.setSpacing(12)

        # 1. Mode Switcher Tabs
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(8)
        self._tab_btn_pay = QPushButton(" Payment")
        self._tab_btn_pay.setIcon(icons.get_icon("credit_card", "#047857", "#FFFFFF", 16))
        self._tab_btn_pay.setIconSize(QSize(16, 16))

        self._tab_btn_onr = QPushButton(" On-Road Price")
        self._tab_btn_onr.setIcon(icons.get_icon("car", "#047857", "#FFFFFF", 16))
        self._tab_btn_onr.setIconSize(QSize(16, 16))

        self._tab_btn_notes = QPushButton(" Notes")
        self._tab_btn_notes.setIcon(icons.get_icon("file_text", "#047857", "#FFFFFF", 16))
        self._tab_btn_notes.setIconSize(QSize(16, 16))

        for b in [self._tab_btn_pay, self._tab_btn_onr, self._tab_btn_notes]:
            b.setFixedHeight(34)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            tabs_row.addWidget(b)

        self._tab_btn_pay.clicked.connect(lambda: self._switch_tab(0))
        self._tab_btn_onr.clicked.connect(lambda: self._switch_tab(1))
        self._tab_btn_notes.clicked.connect(lambda: self._switch_tab(2))
        c3_lay.addLayout(tabs_row)

        # Stacked Container for Tabs
        self._stack = QStackedWidget()
        self._stack.setStyleSheet("QStackedWidget { background: transparent; border: none; }")

        # ── Page 0: Payment & Multi-Tender ──────────────────────────────────
        pay_page = QWidget()
        pay_page.setObjectName("posPayPage")
        pay_page.setStyleSheet("QWidget#posPayPage { background: transparent; border: none; }")
        pp_lay = QVBoxLayout(pay_page)
        pp_lay.setContentsMargins(0, 4, 0, 4)
        pp_lay.setSpacing(10)

        # Collect Payment Title & Dark Hero Amount Payable Banner
        cp_title = QLabel("COLLECT PAYMENT")
        cp_title.setFixedHeight(20)
        cp_title.setStyleSheet(
            "font-size: 11.5px; font-weight: 800; letter-spacing: 0.6px; color: #334155; border: none; background: transparent;"
        )
        pp_lay.addWidget(cp_title)

        ap_card = QFrame()
        ap_card.setObjectName("posPayableCard")
        ap_card.setFixedHeight(58)
        ap_card.setStyleSheet(
            "QFrame#posPayableCard { background-color: #0F172A; border: 1.5px solid #1E293B; border-radius: 10px; }"
        )
        ap_lay = QHBoxLayout(ap_card)
        ap_lay.setContentsMargins(16, 0, 16, 0)

        ap_lbl = QLabel("AMOUNT PAYABLE")
        ap_lbl.setStyleSheet(
            "font-size: 12px; font-weight: 800; letter-spacing: 0.7px; color: #CBD5E1; border: none; background: transparent;"
        )
        ap_lay.addWidget(ap_lbl)
        ap_lay.addStretch()

        self._payable_lbl = QLabel("₹ 0.00")
        self._payable_lbl.setStyleSheet("font-size: 24px; font-weight: 900; color: #34D399; border: none; background: transparent;")
        ap_lay.addWidget(self._payable_lbl)
        pp_lay.addWidget(ap_card)

        # Payment Tender Section (Quick 1-Click Modes + Multi-Tender Split)
        self._split_mode = False
        self._tender_rows = {}
        self._quick_pay_btns = {}
        self._quick_pay_meta = {}

        qpay_wrap = QWidget()
        qpay_wrap.setStyleSheet("background: transparent; border: none;")
        qpay_lay = QHBoxLayout(qpay_wrap)
        qpay_lay.setContentsMargins(0, 2, 0, 2)
        qpay_lay.setSpacing(6)

        for t_code, t_label, iname in [
            ("CASH", "Cash", "banknote"),
            ("UPI", "UPI", "qr_code"),
            ("CARD", "Card", "credit_card"),
            ("BANK_TRANSFER", "Bank", "bank"),
            ("FINANCE_DISBURSEMENT", "Loan", "percent"),
        ]:
            qb = QPushButton(f" {t_label}")
            qb.setObjectName(f"posPayBtn_{t_code}")
            qb.setFixedHeight(34)
            qb.setCursor(Qt.CursorShape.PointingHandCursor)
            qb.setIcon(icons.get_icon(iname, "#047857", "#FFFFFF", 13))
            qb.setIconSize(QSize(13, 13))
            qb.clicked.connect(lambda _, c=t_code: self._select_single_tender(c))
            qpay_lay.addWidget(qb)
            self._quick_pay_btns[t_code] = qb
            self._quick_pay_meta[t_code] = iname

        pp_lay.addWidget(qpay_wrap)

        self._tenders_box = QVBoxLayout()
        self._tenders_box.setSpacing(8)

        tender_defs = [
            ("CASH", "Cash", "banknote", True),
            ("UPI", "UPI", "qr_code", False),
            ("BANK_TRANSFER", "Bank Transfer", "bank", False),
            ("CARD", "Card (POS)", "credit_card", False),
            ("FINANCE_DISBURSEMENT", "Finance (Loan)", "percent", False),
        ]

        for t_code, t_name, icon_name, is_default in tender_defs:
            row_widget = QFrame()
            row_widget.setObjectName(f"posTenderRow_{t_code}")
            row_widget.setStyleSheet(
                f"QFrame#posTenderRow_{t_code} {{ background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 8px; }}"
            )
            t_row = QHBoxLayout(row_widget)
            t_row.setContentsMargins(10, 6, 10, 6)
            t_row.setSpacing(8)

            chk = QCheckBox()
            chk.setChecked(is_default)
            chk.setCursor(Qt.CursorShape.PointingHandCursor)
            chk.stateChanged.connect(lambda _, c=t_code: self._on_tender_checked(c))
            self._tender_chks[t_code] = chk
            t_row.addWidget(chk)

            ic = QLabel()
            ic.setStyleSheet("border: none; background: transparent;")
            ic.setPixmap(icons.get_pixmap(icon_name, "#047857", 17))
            t_row.addWidget(ic)

            lbl = QLabel(t_name)
            lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
            t_row.addWidget(lbl)
            t_row.addStretch()

            amt_edit = QLineEdit("0.00")
            amt_edit.setFixedWidth(120)
            amt_edit.setFixedHeight(32)
            amt_edit.setAlignment(Qt.AlignmentFlag.AlignRight)
            amt_edit.setStyleSheet("""
                QLineEdit {
                    background: #FFFFFF; border: 1.5px solid #94A3B8; border-radius: 6px;
                    padding: 4px 10px; font-size: 13.5px; font-weight: 800; color: #0F172A;
                }
                QLineEdit:focus { border: 2px solid #059669; background: #F0FDF4; }
            """)
            amt_edit.textEdited.connect(lambda txt, c=t_code: self._on_tender_amount_edited(c, txt))
            self._tender_edits[t_code] = amt_edit
            t_row.addWidget(amt_edit)

            self._tender_rows[t_code] = row_widget
            self._tenders_box.addWidget(row_widget)

        pp_lay.addLayout(self._tenders_box)

        # Toggle for Multi-Tender Split
        self._split_toggle_btn = QPushButton("⇄ Split Payment Across Multiple Modes")
        self._split_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._split_toggle_btn.setStyleSheet("""
            QPushButton {
                background: #EFF6FF; color: #0369A1; border: 1px solid #BFDBFE; border-radius: 6px;
                font-size: 11.5px; font-weight: 700; text-align: center; padding: 5px 10px; min-height: 0;
            }
            QPushButton:hover { background: #DBEAFE; color: #1D4ED8; }
        """)
        self._split_toggle_btn.clicked.connect(self._toggle_split_tenders)
        pp_lay.addWidget(self._split_toggle_btn)
        self._update_tender_visibility()

        # Total Received Pill
        rec_pill = QFrame()
        rec_pill.setObjectName("posReceivedCard")
        rec_pill.setFixedHeight(40)
        rec_pill.setStyleSheet(
            "QFrame#posReceivedCard { background-color: #ECFDF5; border: 1.5px solid #6EE7B7; border-radius: 8px; }"
        )
        rp_lay = QHBoxLayout(rec_pill)
        rp_lay.setContentsMargins(14, 0, 14, 0)
        rp_lbl = QLabel("Total Received")
        rp_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #065F46; border: none; background: transparent;")
        rp_lay.addWidget(rp_lbl)
        rp_lay.addStretch()
        self._total_received_lbl = QLabel("₹ 0.00")
        self._total_received_lbl.setStyleSheet("font-size: 15.5px; font-weight: 900; color: #047857; border: none; background: transparent;")
        rp_lay.addWidget(self._total_received_lbl)
        pp_lay.addWidget(rec_pill)

        # Change to Return / Due Card
        cr_card = QFrame()
        cr_card.setObjectName("posChangeCard")
        cr_card.setFixedHeight(40)
        cr_card.setStyleSheet(
            "QFrame#posChangeCard { background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 8px; }"
        )
        cr_lay = QHBoxLayout(cr_card)
        cr_lay.setContentsMargins(14, 0, 14, 0)
        self._change_title_lbl = QLabel("Change to Return")
        self._change_title_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #334155; border: none; background: transparent;")
        cr_lay.addWidget(self._change_title_lbl)
        cr_lay.addStretch()
        self._change_val_lbl = QLabel("₹ 0.00")
        self._change_val_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #047857; border: none; background: transparent;")
        cr_lay.addWidget(self._change_val_lbl)
        pp_lay.addWidget(cr_card)
        pp_lay.addStretch(1)

        self._stack.addWidget(pay_page)

        # ── Page 1: On-Road Pricing ─────────────────────────────────────────
        onr_page = QWidget()
        onr_page.setStyleSheet("QWidget { background: transparent; border: none; }")
        onr_lay = QVBoxLayout(onr_page)
        onr_lay.setContentsMargins(0, 4, 0, 4)
        onr_lay.setSpacing(8)

        self._onroad_chk = QCheckBox(" Include On-Road Registration && RTO")
        self._onroad_chk.setStyleSheet("font-size: 12px; font-weight: 700; color: #065F46; border: none; background: transparent;")
        self._onroad_chk.toggled.connect(self._recalc)
        onr_lay.addWidget(self._onroad_chk)

        form_onr = QFormLayout()
        form_onr.setSpacing(6)
        in_qss = "QLineEdit { background:#F8FAFC; border:1px solid #CBD5E1; border-radius:5px; padding:4px 8px; font-size:11.5px; font-weight:600; }"

        self._rto_edit = QLineEdit("0.00")
        self._rto_edit.setStyleSheet(in_qss)
        self._rto_edit.textEdited.connect(self._recalc)
        form_onr.addRow("RTO / Road Tax:", self._rto_edit)

        self._ins_edit = QLineEdit("0.00")
        self._ins_edit.setStyleSheet(in_qss)
        self._ins_edit.textEdited.connect(self._recalc)
        form_onr.addRow("Insurance (1+4 Yr):", self._ins_edit)

        self._rsa_edit = QLineEdit("0.00")
        self._rsa_edit.setStyleSheet(in_qss)
        self._rsa_edit.textEdited.connect(self._recalc)
        form_onr.addRow("RSA && Warranty:", self._rsa_edit)

        self._acc_edit = QLineEdit("0.00")
        self._acc_edit.setStyleSheet(in_qss)
        self._acc_edit.textEdited.connect(self._recalc)
        form_onr.addRow("Accessories Kit:", self._acc_edit)

        self._subsidy_edit = QLineEdit("0.00")
        self._subsidy_edit.setStyleSheet(in_qss)
        self._subsidy_edit.textEdited.connect(self._recalc)
        form_onr.addRow("Govt EV Subsidy (-):", self._subsidy_edit)

        onr_lay.addLayout(form_onr)
        onr_lay.addStretch()
        self._stack.addWidget(onr_page)

        # ── Page 2: Notes & Vehicle Serials ─────────────────────────────────
        notes_page = QWidget()
        notes_page.setStyleSheet("QWidget { background: transparent; border: none; }")
        np_lay = QVBoxLayout(notes_page)
        np_lay.setContentsMargins(0, 4, 0, 4)
        np_lay.setSpacing(6)

        form_notes = QFormLayout()
        form_notes.setSpacing(6)

        self._chassis_edit = QLineEdit()
        self._chassis_edit.setPlaceholderText("17-character VIN / Chassis")
        self._chassis_edit.setStyleSheet(in_qss)
        form_notes.addRow("Chassis #:", self._chassis_edit)

        self._motor_edit = QLineEdit()
        self._motor_edit.setStyleSheet(in_qss)
        form_notes.addRow("Motor #:", self._motor_edit)

        self._battery_edit = QLineEdit()
        self._battery_edit.setStyleSheet(in_qss)
        form_notes.addRow("Battery #:", self._battery_edit)

        self._charger_edit = QLineEdit()
        self._charger_edit.setStyleSheet(in_qss)
        form_notes.addRow("Charger #:", self._charger_edit)

        self._key_edit = QLineEdit()
        self._key_edit.setStyleSheet(in_qss)
        form_notes.addRow("Key #:", self._key_edit)

        self._color_edit = QLineEdit()
        self._color_edit.setStyleSheet(in_qss)
        form_notes.addRow("Color:", self._color_edit)

        np_lay.addLayout(form_notes)
        np_lay.addStretch()
        self._stack.addWidget(notes_page)

        c3_lay.addWidget(self._stack, 1)

        # Print / Output Options Card
        opts_card = QFrame()
        opts_card.setObjectName("posOptsCard")
        opts_card.setStyleSheet(
            "QFrame#posOptsCard { background-color: #F8FAFC; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        opts_box = QVBoxLayout(opts_card)
        opts_box.setContentsMargins(14, 10, 14, 10)
        opts_box.setSpacing(7)

        opts_hdr = QLabel("INVOICE & PRINT OPTIONS")
        opts_hdr.setStyleSheet(
            "font-size: 10.5px; font-weight: 800; letter-spacing: 0.6px; color: #334155; border: none; background: transparent;"
        )
        opts_box.addWidget(opts_hdr)

        _chk_qss = "QCheckBox { font-size: 12.5px; font-weight: 600; color: #0F172A; border: none; background: transparent; }"
        self._chk_pdf = QCheckBox(" Generate GST Tax Invoice (A4 PDF)")
        self._chk_pdf.setChecked(True)
        self._chk_pdf.setStyleSheet(_chk_qss)
        opts_box.addWidget(self._chk_pdf)

        try:
            import printer_manager
            _th_w = int(float(printer_manager.get_printer_settings().get("printer_thermal_width_mm") or 80))
            self._chk_thermal = QCheckBox(f" Print {_th_w}mm Thermal Receipt (Counter Slip)")
        except Exception:
            self._chk_thermal = QCheckBox(" Print Thermal Receipt (Counter Slip)")
        self._chk_thermal.setChecked(True)
        self._chk_thermal.setStyleSheet(_chk_qss)
        opts_box.addWidget(self._chk_thermal)

        self._chk_send = QCheckBox(" Send Invoice to Customer (PDF)")
        self._chk_send.setStyleSheet(_chk_qss)
        opts_box.addWidget(self._chk_send)

        c3_lay.addWidget(opts_card)

        # Action Buttons
        self._btn_complete = QPushButton(" Complete Sale && Generate Invoice")
        self._btn_complete.setIcon(icons.get_icon("check_circle", "#FFFFFF", "#FFFFFF", 19))
        self._btn_complete.setIconSize(QSize(19, 19))
        self._btn_complete.setFixedHeight(48)
        self._btn_complete.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_complete.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; font-size: 14.5px;
                font-weight: 800; border: 1.5px solid #047857; border-radius: 9px;
            }
            QPushButton:hover { background-color: #047857; }
            QPushButton:pressed { background-color: #065F46; }
        """)
        self._btn_complete.clicked.connect(self._complete_sale)
        c3_lay.addWidget(self._btn_complete)

        sec_btns = QHBoxLayout()
        sec_btns.setSpacing(10)

        btn_draft = QPushButton(" Save as Draft")
        btn_draft.setIcon(icons.get_icon("save", "#1E293B", "#0F172A", 15))
        btn_draft.setIconSize(QSize(15, 15))
        btn_draft.setFixedHeight(36)
        btn_draft.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_draft.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #1E293B; border: 1.5px solid #94A3B8;
                border-radius: 7px; font-size: 12.5px; font-weight: 700; min-height: 0;
            }
            QPushButton:hover { background-color: #F1F5F9; border-color: #64748B; color: #0F172A; }
        """)
        btn_draft.clicked.connect(self._save_draft)
        sec_btns.addWidget(btn_draft)

        btn_clear = QPushButton(" Clear All")
        btn_clear.setIcon(icons.get_icon("refresh", "#DC2626", "#B91C1C", 15))
        btn_clear.setIconSize(QSize(15, 15))
        btn_clear.setFixedHeight(36)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setStyleSheet("""
            QPushButton {
                background-color: #FEF2F2; color: #DC2626; border: 1.5px solid #FCA5A5;
                border-radius: 7px; font-size: 12.5px; font-weight: 700; min-height: 0;
            }
            QPushButton:hover { background-color: #FEE2E2; border-color: #F87171; }
        """)
        btn_clear.clicked.connect(self._clear_cart)
        sec_btns.addWidget(btn_clear)

        c3_lay.addLayout(sec_btns)

        root.addWidget(col3, 44)
        self._switch_tab(0)

    # ─── Navigation & Switchers ─────────────────────────────────────────────

    def _switch_tab(self, idx: int):
        self._stack.setCurrentIndex(idx)
        active_style = (
            "background-color: #047857; color: #FFFFFF; border: 1.5px solid #047857; "
            "border-radius: 7px; font-size: 12px; font-weight: 800; padding: 2px 6px; min-height: 0;"
        )
        normal_style = (
            "background-color: #F8FAFC; color: #334155; border: 1.5px solid #CBD5E1; "
            "border-radius: 7px; font-size: 12px; font-weight: 700; padding: 2px 6px; min-height: 0;"
        )

        self._tab_btn_pay.setStyleSheet(active_style if idx == 0 else normal_style)
        self._tab_btn_onr.setStyleSheet(active_style if idx == 1 else normal_style)
        self._tab_btn_notes.setStyleSheet(active_style if idx == 2 else normal_style)

        self._tab_btn_pay.setIcon(icons.get_icon("credit_card", "#FFFFFF" if idx == 0 else "#047857", "#FFFFFF", 16))
        self._tab_btn_onr.setIcon(icons.get_icon("car", "#FFFFFF" if idx == 1 else "#047857", "#FFFFFF", 16))
        self._tab_btn_notes.setIcon(icons.get_icon("file_text", "#FFFFFF" if idx == 2 else "#047857", "#FFFFFF", 16))

    def _on_cat_filter_clicked(self, cat_key: str):
        self._active_cat = cat_key
        self._update_cat_buttons_style()
        self._refresh_product_list()

    def _update_cat_buttons_style(self):
        active_cat = getattr(self, "_active_cat", "scooter")
        cat_icons = {
            "scooter": "scooter",
            "battery": "battery",
            "part": "wrench",
            "accessory": "shield",
        }
        for key, btn in self._cat_buttons.items():
            icon_name = cat_icons.get(key, "scooter")
            if key == active_cat:
                btn.setIcon(icons.get_icon(icon_name, "#FFFFFF", "#FFFFFF", 11))
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #046A47; color: #FFFFFF; border: none;
                        border-radius: 11px; padding: 1px 4px; font-size: 10px; font-weight: 700;
                    }
                """)
            else:
                btn.setIcon(icons.get_icon(icon_name, "#059669", "#FFFFFF", 11))
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;
                        border-radius: 11px; padding: 1px 4px; font-size: 10px; font-weight: 600;
                    }
                    QPushButton:hover { background-color: #F8FAFC; color: #0F172A; border-color: #94A3B8; }
                """)

    def _refresh(self):
        """Refresh customers, inventory products, and next bill number on page visit."""
        self._load_customers(preserve_selection=True)
        self._refresh_product_list()
        if not self._cart:
            self._current_inv_no = _next_invoice_no()
            self._bill_no_lbl.setText(f"Bill No: {self._current_inv_no}")

    def _load_customers(self, preserve_selection: bool = False):
        prev_cid = self._selected_customer_id if preserve_selection else None
        self._cust_combo.blockSignals(True)
        self._cust_combo.clear()
        self._cust_combo.addItem("Walk-in Customer", userData=None)
        rows = db.fetchall("SELECT id, name, phone FROM customers WHERE COALESCE(is_archived, 0) = 0 ORDER BY name")
        for r in rows:
            phone_str = f" ({r['phone']})" if r.get("phone") else ""
            self._cust_combo.addItem(f"{r['name']}{phone_str}", userData=r["id"])
        restored_cid = None
        if prev_cid is not None:
            idx = self._cust_combo.findData(prev_cid)
            if idx >= 0:
                self._cust_combo.setCurrentIndex(idx)
                restored_cid = prev_cid
        self._cust_combo.blockSignals(False)
        self._selected_customer_id = restored_cid
        self._update_customer_ledger_badge()

    def _on_customer_selected(self, idx: int):
        cid = self._cust_combo.currentData()
        self._selected_customer_id = cid
        self._update_customer_ledger_badge()

    def _update_customer_ledger_badge(self):
        cid = self._selected_customer_id
        if not cid:
            self._ledger_bal_badge.setText("Ledger Bal: ₹ 0.00")
            self._ledger_bal_badge.setStyleSheet("background-color: #ECFDF5; color: #047857; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #A7F3D0;")
            return
        summary = db.get_customer_financial_summary(cid)
        bal = float(summary.get("balance") or 0)
        adv = float(summary.get("advance_credit") or 0)
        if adv > 0:
            self._ledger_bal_badge.setText(f"Advance Credit: ₹ {adv:,.2f}")
            self._ledger_bal_badge.setStyleSheet("background-color: #EFF6FF; color: #2563EB; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #BFDBFE;")
        elif bal > 0:
            self._ledger_bal_badge.setText(f"Outstanding Due: ₹ {bal:,.2f}")
            self._ledger_bal_badge.setStyleSheet("background-color: #FEF2F2; color: #DC2626; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #FECACA;")
        else:
            self._ledger_bal_badge.setText("Ledger Bal: ₹ 0.00")
            self._ledger_bal_badge.setStyleSheet("background-color: #ECFDF5; color: #047857; font-size: 11px; font-weight: 700; border-radius: 4px; padding: 3px 8px; border: 1px solid #A7F3D0;")

    def _add_new_customer(self):
        dlg = QuickCustomerDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.customer_id:
            self._load_customers()
            idx = self._cust_combo.findData(dlg.customer_id)
            if idx >= 0:
                self._cust_combo.setCurrentIndex(idx)

    # ─── Product Catalog & Grid Population ──────────────────────────────────

    def _refresh_product_list(self):
        cat = getattr(self, "_active_cat", "all")
        cat_clause = ""
        if cat == "scooter":
            cat_clause = " AND (c.type = 'scooter' OR p.name LIKE '%scooter%' OR p.name LIKE '%falcon%') "
        elif cat == "battery":
            cat_clause = " AND (c.type = 'battery' OR c.name LIKE '%Batter%' OR p.name LIKE '%battery%' OR p.name LIKE '%lfp%' OR p.name LIKE '%ah%' OR p.name LIKE '%cell%') "
        elif cat == "part":
            cat_clause = " AND (c.type = 'part' OR p.name LIKE '%part%' OR p.name LIKE '%brake%' OR p.name LIKE '%tire%' OR p.name LIKE '%tyre%') AND c.name NOT LIKE '%Batter%' "
        elif cat == "accessory":
            cat_clause = " AND (c.type = 'accessory' OR p.name LIKE '%helmet%' OR p.name LIKE '%cover%' OR p.name LIKE '%guard%' OR p.name LIKE '%mat%') "

        order_clause = """
            ORDER BY CASE 
                WHEN p.name LIKE '%Speed X%' THEN 1 
                WHEN p.name LIKE '%Eco%' THEN 2 
                WHEN p.name LIKE '%City%' THEN 3 
                WHEN p.name LIKE '%Pro%' THEN 4 
                WHEN p.name LIKE '%Lite%' THEN 5 
                WHEN p.name LIKE '%Max%' THEN 6 
                ELSE 7 
            END, p.name
        """

        rows = db.fetchall(
            f"""SELECT p.id, p.barcode, p.name, c.name AS category, p.hsn_code,
                      p.selling_price, p.stock_qty, COALESCE(p.gst_rate, 18.0) AS gst_rate
               FROM products p
               LEFT JOIN categories c ON c.id = p.category_id
               WHERE COALESCE(p.is_archived, 0) = 0
                 {cat_clause}
               {order_clause}"""
        )
        self._products = rows
        self._populate_product_selector(rows)

    def _populate_product_selector(self, products: List[dict]):
        combo = getattr(self, "_product_combo", None)
        if combo is None:
            return
        cur_id = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for p in products:
            qty_val = int(p["stock_qty"]) if float(p["stock_qty"]).is_integer() else p["stock_qty"]
            stock_txt = f"In Stock: {qty_val}" if p["stock_qty"] > 0 else "Out of Stock"
            label = f"{p['name']} — ₹ {float(p['selling_price'] or 0):,.2f} ({stock_txt})"
            combo.addItem(label, p["id"])
        if cur_id is not None:
            idx = combo.findData(cur_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        else:
            combo.setCurrentIndex(-1)
            combo.lineEdit().clear()
        combo.blockSignals(False)

    def _on_add_selected_product(self):
        combo = getattr(self, "_product_combo", None)
        if combo is None:
            return
        pid = combo.currentData()
        prod = next((p for p in self._products if p["id"] == pid), None) if pid is not None else None
        if prod is None:
            txt = combo.currentText().strip().lower()
            if txt:
                prod = next(
                    (
                        p for p in self._products
                        if txt in p["name"].lower() or txt == (p.get("barcode") or "").strip().lower()
                    ),
                    None,
                )
        if prod:
            self._add_product_to_cart(prod)
            combo.setCurrentIndex(-1)
            combo.lineEdit().clear()

    def _on_search_enter(self):
        self._on_add_selected_product()

    def _on_barcode_scan_prompt(self):
        code, ok = QInputDialog.getText(self, "Scan Barcode / Chassis", "Enter barcode or chassis number:")
        if ok and code.strip():
            q = code.strip().lower()
            match = next(
                (
                    p for p in self._products
                    if q == (p.get("barcode") or "").strip().lower() or q in p["name"].lower()
                ),
                None,
            )
            if not match:
                # Search across all non-archived products regardless of current category filter
                row = db.fetchone(
                    """SELECT p.id, p.barcode, p.name, c.name AS category, p.hsn_code,
                              p.selling_price, p.stock_qty, COALESCE(p.gst_rate, 18.0) AS gst_rate
                       FROM products p
                       LEFT JOIN categories c ON c.id = p.category_id
                       WHERE COALESCE(p.is_archived, 0) = 0
                         AND (LOWER(p.barcode) = ? OR LOWER(p.name) LIKE ?)
                       LIMIT 1""",
                    (q, f"%{q}%"),
                )
                match = dict(row) if row else None
            if match:
                self._add_product_to_cart(match)
            else:
                QMessageBox.information(self, "Not Found", f"No matching product found for '{code.strip()}'.")

    # ─── Cart Operations ────────────────────────────────────────────────────

    def _add_product_to_cart(self, product: dict):
        if product["stock_qty"] <= 0:
            QMessageBox.warning(self, "Out of Stock", f"'{product['name']}' is currently out of stock.")
            return

        cat_disp = product.get("category")
        if not cat_disp or cat_disp in ("EV Item", "None"):
            pname_lower = product["name"].lower()
            if "scooter" in pname_lower or "falcon" in pname_lower:
                cat_disp = "EV Scooter"
            elif "battery" in pname_lower:
                cat_disp = "Battery"
            elif "helmet" in pname_lower or "cover" in pname_lower or "accessory" in pname_lower:
                cat_disp = "Accessory"
            else:
                cat_disp = "Spare Part"

        is_scooter = (cat_disp == "EV Scooter" or "scooter" in product["name"].lower() or "falcon" in product["name"].lower())

        picked_unit = None
        if is_scooter:
            avail_units = db.get_available_vehicle_units(product["id"])
            if avail_units:
                cart_unit_ids = {it.get("unit_id") for it in self._cart if it.get("unit_id")}
                unassigned = [u for u in avail_units if u["id"] not in cart_unit_ids]
                if not unassigned:
                    QMessageBox.warning(
                        self, "All Units Assigned",
                        f"All {len(avail_units)} available in-stock physical unit(s) of '{product['name']}' are already assigned to this cart."
                    )
                    return
                # If running in offscreen test mode, auto-select first unit to prevent blocking modal execution
                if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
                    picked_unit = unassigned[0]
                else:
                    dlg = SelectVehicleUnitDialog(self, product=product, units=unassigned)
                    if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected_unit:
                        return
                    picked_unit = dlg.selected_unit

        # Only group quantities for non-scooters
        if not is_scooter:
            for item in self._cart:
                if item["product_id"] == product["id"]:
                    if item["qty"] >= product["stock_qty"]:
                        QMessageBox.warning(self, "Stock Limit", f"Only {int(product['stock_qty'])} unit(s) available in inventory.")
                        return
                    item["qty"] += 1
                    item["total"] = item["unit_price"] * item["qty"]
                    self._render_cart()
                    self._recalc()
                    self._refresh_product_list()
                    return

        unit_id = picked_unit["id"] if picked_unit else None
        chassis = picked_unit["chassis_no"] if picked_unit else ""
        motor = picked_unit["motor_no"] if picked_unit else ""
        battery = picked_unit["battery_no"] if picked_unit else ""
        charger = picked_unit.get("charger_no", "") if picked_unit else ""
        col = picked_unit.get("colour", "") if picked_unit else ""

        if is_scooter and picked_unit:
            if not self._chassis_edit.text().strip():
                self._chassis_edit.setText(chassis)
            if not self._motor_edit.text().strip():
                self._motor_edit.setText(motor)
            if not self._battery_edit.text().strip():
                self._battery_edit.setText(battery)
            if not self._charger_edit.text().strip():
                self._charger_edit.setText(charger)
            if not self._color_edit.text().strip():
                self._color_edit.setText(col)

        self._cart.append({
            "product_id":   product["id"],
            "product_name": product["name"],
            "category":     cat_disp,
            "hsn_code":     product.get("hsn_code") or "8711",
            "unit_price":   product["selling_price"],
            "qty":          1,
            "total":        product["selling_price"],
            "max_stock":    product["stock_qty"],
            "unit_id":      unit_id,
            "chassis_no":   chassis,
            "motor_no":     motor,
            "battery_serial": battery,
            "charger_serial": charger,
            "color":        col,
            "serial_no":    chassis,
            "gst_rate":     float(product.get("gst_rate") if product.get("gst_rate") is not None else 18.0),
        })
        if len(self._cart) == 1 and not getattr(self, "_user_edited_gst", False):
            self._apply_cart_gst_rate(self._cart[0]["gst_rate"])
        self._render_cart()
        self._recalc()
        self._refresh_product_list()

    def _render_cart(self):
        if hasattr(self, "_cart_stack"):
            self._cart_stack.setCurrentIndex(1 if self._cart else 0)
        self._cart_table.clearContents()
        self._cart_table.setRowCount(len(self._cart))
        self._sum_items_lbl.setText(str(len(self._cart)))

        for i, item in enumerate(self._cart):
            # # (Index)
            idx_item = QTableWidgetItem(str(i + 1))
            idx_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._cart_table.setItem(i, 0, idx_item)

            # Item / Description with Subtitle & VIN/Chassis hint
            desc_w = QWidget()
            desc_w.setStyleSheet("background: transparent; border: none;")
            dl = QVBoxLayout(desc_w)
            dl.setContentsMargins(6, 4, 6, 4)
            dl.setSpacing(2)
            t_lbl = QLabel(item["product_name"])
            t_lbl.setStyleSheet("font-size: 13px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
            sub_txt = item.get("category", "EV Part")
            if item.get("chassis_no"):
                sub_txt += f" • VIN: {item['chassis_no']}"
            if item.get("price_edited"):
                sub_txt += " • Custom price"
            sub_lbl = QLabel(sub_txt)
            sub_lbl.setStyleSheet("font-size: 10.5px; font-weight: 600; color: #475569; border: none; background: transparent;")
            dl.addWidget(t_lbl)
            dl.addWidget(sub_lbl)
            self._cart_table.setCellWidget(i, 1, desc_w)

            # Unit Price + Inline Pen Edit Button
            price_w = QWidget()
            price_w.setStyleSheet("background: transparent; border: none;")
            pl = QHBoxLayout(price_w)
            pl.setContentsMargins(2, 0, 4, 0)
            pl.setSpacing(4)
            pl.addStretch()

            p_lbl = QLabel(f"{item['unit_price']:,.2f}")
            p_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            p_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
            pl.addWidget(p_lbl)

            edit_p_btn = QPushButton()
            edit_p_btn.setObjectName("posEditPriceBtn")
            edit_p_btn.setFixedSize(22, 22)
            edit_p_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            edit_p_btn.setIcon(icons.get_icon("edit", "#047857", "#065F46", 12))
            edit_p_btn.setToolTip("Edit unit price")
            edit_p_btn.setStyleSheet(
                "QPushButton#posEditPriceBtn { background: #ECFDF5; border: 1px solid #A7F3D0; border-radius: 5px; "
                "padding: 0; min-height: 20px; max-height: 20px; min-width: 20px; max-width: 20px; }"
                "QPushButton#posEditPriceBtn:hover { background: #D1FAE5; border-color: #059669; }"
            )
            edit_p_btn.clicked.connect(lambda _, idx=i: self._edit_item_price(idx))
            pl.addWidget(edit_p_btn)
            self._cart_table.setCellWidget(i, 2, price_w)

            # Qty Stepper Pill [-] 1 [+]
            qty_w = QWidget()
            qty_w.setStyleSheet("background: transparent; border: none;")
            ql = QHBoxLayout(qty_w)
            ql.setContentsMargins(4, 0, 4, 0)
            ql.setSpacing(4)
            ql.setAlignment(Qt.AlignmentFlag.AlignCenter)

            m_btn = QPushButton("-")
            m_btn.setFixedSize(22, 22)
            m_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            m_btn.setStyleSheet(
                "QPushButton { background: #F1F5F9; color: #0F172A; border: 1px solid #94A3B8; "
                "border-radius: 5px; font-size: 13px; font-weight: 800; padding: 0; "
                "min-height: 20px; max-height: 20px; min-width: 20px; max-width: 20px; }"
                "QPushButton:hover { background: #E2E8F0; }"
            )
            m_btn.clicked.connect(lambda _, idx=i: self._change_qty(idx, -1))

            q_lbl = QLabel(str(int(item["qty"])))
            q_lbl.setFixedWidth(20)
            q_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            q_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #0F172A; border: none; background: transparent;")

            p_btn = QPushButton("+")
            p_btn.setFixedSize(22, 22)
            p_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            p_btn.setStyleSheet(
                "QPushButton { background: #ECFDF5; border: 1px solid #6EE7B7; border-radius: 5px; "
                "font-size: 13px; font-weight: 800; color: #047857; padding: 0; "
                "min-height: 20px; max-height: 20px; min-width: 20px; max-width: 20px; }"
                "QPushButton:hover { background: #D1FAE5; }"
            )
            p_btn.clicked.connect(lambda _, idx=i: self._change_qty(idx, 1))

            ql.addWidget(m_btn)
            ql.addWidget(q_lbl)
            ql.addWidget(p_btn)
            self._cart_table.setCellWidget(i, 3, qty_w)

            # Total (crisp bold emerald numeral widget)
            tot_lbl = QLabel(f"{item['total']:,.2f}")
            tot_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tot_lbl.setStyleSheet(
                "font-size: 13px; font-weight: 800; color: #047857; padding: 0 8px 0 4px; "
                "border: none; background: transparent;"
            )
            self._cart_table.setCellWidget(i, 4, tot_lbl)

            # Delete Icon Button
            del_w = QWidget()
            del_w.setStyleSheet("background: transparent; border: none;")
            dw_lay = QHBoxLayout(del_w)
            dw_lay.setContentsMargins(0, 0, 0, 0)
            dw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            del_btn = QPushButton()
            del_btn.setIcon(icons.get_icon("trash", "#DC2626", "#991B1B", 15))
            del_btn.setFixedSize(28, 28)
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setStyleSheet(
                "QPushButton { border: none; border-radius: 6px; background: transparent; padding: 0; "
                "min-height: 26px; max-height: 26px; min-width: 26px; max-width: 26px; }"
                "QPushButton:hover { background: #FEE2E2; }"
            )
            del_btn.setToolTip("Remove item")
            del_btn.clicked.connect(lambda _, idx=i: self._remove_item(idx))
            dw_lay.addWidget(del_btn)
            self._cart_table.setCellWidget(i, 5, del_w)

    def _edit_item_price(self, idx: int):
        if not (0 <= idx < len(self._cart)):
            return
        item = self._cart[idx]
        val, ok = QInputDialog.getDouble(
            self,
            "Edit Unit Price",
            f"Enter unit price (₹) for {item['product_name']}:",
            float(item["unit_price"]),
            0.0,
            999_999_999_999.99,
            2,
        )
        if ok:
            new_price = round(float(val), 2)
            item["unit_price"] = new_price
            item["total"] = round(new_price * float(item["qty"]), 2)
            item["price_edited"] = True
            self._render_cart()
            self._recalc()

    def _change_qty(self, idx: int, delta: int):
        if not (0 <= idx < len(self._cart)):
            return
        item = self._cart[idx]
        if delta > 0 and item.get("unit_id"):
            QMessageBox.information(
                self, "Serialized Vehicle Unit",
                "Each EV scooter in the cart is linked to a unique Chassis/VIN number.\n"
                "Add the scooter again from the Quick-Add bar above to select another physical unit."
            )
            return
        new_q = item["qty"] + delta
        if new_q <= 0:
            self._remove_item(idx)
            return
        if new_q > item.get("max_stock", 9999):
            QMessageBox.warning(self, "Stock Limit", f"Only {int(item['max_stock'])} unit(s) available in inventory.")
            return
        item["qty"] = new_q
        item["total"] = item["unit_price"] * new_q
        self._render_cart()
        self._recalc()

    def _remove_item(self, idx: int):
        if 0 <= idx < len(self._cart):
            self._cart.pop(idx)
            self._render_cart()
            self._recalc()
            self._refresh_product_list()

    def _clear_cart(self):
        if not self._cart:
            return
        reply = QMessageBox.question(self, "Clear Sale", "Clear all items from the current sale draft?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self._cart.clear()
            self._disc_val = 0.0
            self._user_edited_received = False
            self._user_edited_gst = False
            for code, chk in self._tender_chks.items():
                chk.blockSignals(True)
                chk.setChecked(code == "CASH")
                chk.blockSignals(False)
            for code, edit in self._tender_edits.items():
                edit.setText("0.00")
            self._render_cart()
            self._recalc()
            self._refresh_product_list()

    # ─── Calculation & Multi-Tender Payment Re-calculation ─────────────────

    def _apply_cart_gst_rate(self, rate: float):
        """Sync the POS GST dropdown and labels to a numeric rate without marking it user-overridden."""
        rate = round(float(rate), 2)
        self._gst_pct_val = rate
        self._gst_combo.blockSignals(True)
        std_label = f"GST @ {rate:g}%"
        idx = self._gst_combo.findText(std_label)
        if idx >= 0:
            self._gst_combo.setCurrentIndex(idx)
        else:
            custom_item = f"Custom ({rate:g}%)"
            found = False
            for i in range(self._gst_combo.count()):
                if self._gst_combo.itemText(i).startswith("Custom ("):
                    self._gst_combo.setItemText(i, custom_item)
                    self._gst_combo.setCurrentIndex(i)
                    found = True
                    break
            if not found:
                ins_idx = max(0, self._gst_combo.count() - 1)
                self._gst_combo.insertItem(ins_idx, custom_item)
                self._gst_combo.setCurrentIndex(ins_idx)
        self._gst_combo.blockSignals(False)
        half_rate = self._gst_pct_val / 2.0
        self._lbl_cgst_title.setText(f"CGST ({half_rate:g}%)")
        self._lbl_sgst_title.setText(f"SGST ({half_rate:g}%)")

    def _on_gst_rate_changed(self, text: str):
        if not text:
            return
        self._user_edited_gst = True
        if text == "Custom...":
            current_rate = getattr(self, "_gst_pct_val", 18.0)
            val, ok = QInputDialog.getDouble(
                self, "Custom GST Rate",
                "Enter custom GST percentage rate (%):",
                current_rate, 0.0, 1000.0, 2
            )
            if ok:
                self._gst_pct_val = round(val, 2)
                custom_item = f"Custom ({self._gst_pct_val:g}%)"
                self._gst_combo.blockSignals(True)
                found = False
                for i in range(self._gst_combo.count()):
                    if self._gst_combo.itemText(i).startswith("Custom ("):
                        self._gst_combo.setItemText(i, custom_item)
                        self._gst_combo.setCurrentIndex(i)
                        found = True
                        break
                if not found:
                    ins_idx = max(0, self._gst_combo.count() - 1)
                    self._gst_combo.insertItem(ins_idx, custom_item)
                    self._gst_combo.setCurrentIndex(ins_idx)
                self._gst_combo.blockSignals(False)
            else:
                self._gst_combo.blockSignals(True)
                target = f"{self._gst_pct_val:g}%"
                restored = False
                for i in range(self._gst_combo.count()):
                    if target in self._gst_combo.itemText(i) and not self._gst_combo.itemText(i).endswith("..."):
                        self._gst_combo.setCurrentIndex(i)
                        restored = True
                        break
                if not restored:
                    self._gst_combo.setCurrentIndex(3)  # default GST @ 18%
                self._gst_combo.blockSignals(False)
                return
        elif text.startswith("Custom ("):
            try:
                rate_str = text.split("(")[1].replace("%)", "").strip()
                self._gst_pct_val = float(rate_str)
            except Exception:
                self._gst_pct_val = 18.0
        else:
            try:
                rate_str = text.split("@")[-1].replace("%", "").strip()
                self._gst_pct_val = float(rate_str)
            except Exception:
                self._gst_pct_val = 18.0

        half_rate = self._gst_pct_val / 2.0
        self._lbl_cgst_title.setText(f"CGST ({half_rate:g}%)")
        self._lbl_sgst_title.setText(f"SGST ({half_rate:g}%)")
        self._recalc()

    def _prompt_discount(self):
        val, ok = QInputDialog.getDouble(self, "Set Discount", "Enter discount amount in ₹:", self._disc_val, 0, 999_999_999_999.99, 2)
        if ok:
            self._disc_val = val
            self._recalc()

    def _recalc(self):
        subtotal = sum(it["total"] for it in self._cart)
        self._subtotal_val = subtotal

        # On-Road pricing additions
        onroad_add = 0.0
        if hasattr(self, "_onroad_chk") and self._onroad_chk.isChecked():
            try:
                rto = float(self._rto_edit.text() or 0)
                ins = float(self._ins_edit.text() or 0)
                rsa = float(self._rsa_edit.text() or 0)
                acc = float(self._acc_edit.text() or 0)
                sub = float(self._subsidy_edit.text() or 0)
                onroad_add = rto + ins + rsa + acc - sub
            except ValueError:
                pass

        taxable = max(0.0, subtotal - self._disc_val)
        gst_amt = taxable * (self._gst_pct_val / 100.0) if self._gst_pct_val > 0 else 0.0
        self._gst_amt_val = gst_amt
        grand_total = taxable + gst_amt + onroad_add
        self._grand_total_val = grand_total

        # Update Summary Labels
        self._sum_subtot_lbl.setText(_fmt(subtotal))
        self._sum_disc_lbl.setText(_fmt(self._disc_val))
        self._sum_taxable_lbl.setText(_fmt(taxable))
        self._sum_cgst_lbl.setText(_fmt(gst_amt / 2.0))
        self._sum_sgst_lbl.setText(_fmt(gst_amt / 2.0))
        self._sum_tot_gst_lbl.setText(_fmt(gst_amt))
        self._grand_total_lbl.setText(_fmt(grand_total))
        self._payable_lbl.setText(_fmt(grand_total))

        # Auto-adjust default active payment tender if only one checked and user hasn't typed manually
        if not getattr(self, "_user_edited_received", False):
            checked_tenders = [code for code, chk in self._tender_chks.items() if chk.isChecked()]
            if len(checked_tenders) == 1:
                primary_code = checked_tenders[0]
                for c, edit in self._tender_edits.items():
                    if c == primary_code:
                        edit.setText(f"{grand_total:.2f}")
                    else:
                        edit.setText("0.00")

        self._recalc_change_and_tenders()

    @property
    def _recv_edit(self):
        return self._tender_edits.get("CASH")

    def _on_tender_amount_edited(self, code: str, text: str = ""):
        self._user_edited_received = True

        if text and self._tender_edits[code].text() != text:
            self._tender_edits[code].blockSignals(True)
            self._tender_edits[code].setText(text)
            self._tender_edits[code].blockSignals(False)

        try:
            val = float(str(text or self._tender_edits[code].text()).replace(",", "").strip() or 0)
        except ValueError:
            val = 0.0

        # Auto check tender if amount > 0
        if val > 0 and not self._tender_chks[code].isChecked():
            self._tender_chks[code].blockSignals(True)
            self._tender_chks[code].setChecked(True)
            self._tender_chks[code].blockSignals(False)

        # Smart balance against exactly one other checked tender (e.g. Cash + UPI)
        other_checked = [c for c, chk in self._tender_chks.items() if chk.isChecked() and c != code]
        if len(other_checked) == 1:
            other_code = other_checked[0]
            remaining = max(0.0, round(self._grand_total_val - val, 2))
            self._tender_edits[other_code].blockSignals(True)
            self._tender_edits[other_code].setText(f"{remaining:,.2f}")
            self._tender_edits[other_code].blockSignals(False)

        self._recalc_change_and_tenders()

    def _on_recv_text_edited(self, text=""):
        self._on_tender_amount_edited("CASH", text)

    def _select_single_tender(self, code: str):
        self._user_edited_received = False
        self._split_mode = False
        for c, chk in self._tender_chks.items():
            chk.blockSignals(True)
            chk.setChecked(c == code)
            chk.blockSignals(False)
        for c, edit in self._tender_edits.items():
            if c == code:
                edit.setText(f"{self._grand_total_val:.2f}")
            else:
                edit.setText("0.00")
        self._update_tender_visibility()
        self._recalc_change_and_tenders()

    def _toggle_split_tenders(self):
        self._split_mode = not getattr(self, "_split_mode", False)
        self._update_tender_visibility()

    def _update_tender_visibility(self):
        split = getattr(self, "_split_mode", False)
        checked_codes = [c for c, chk in getattr(self, "_tender_chks", {}).items() if chk.isChecked()]
        if hasattr(self, "_split_toggle_btn"):
            if split:
                self._split_toggle_btn.setText("▲ Hide Split Breakdown (Keep Totals)")
            else:
                self._split_toggle_btn.setText("⇄ Split Payment Across Multiple Modes")

        for c, row in getattr(self, "_tender_rows", {}).items():
            if split or (c in checked_codes) or (not checked_codes and c == "CASH"):
                row.show()
            else:
                row.hide()

        # Update quick pay buttons styling & contrasting icons
        active_code = checked_codes[0] if len(checked_codes) == 1 and not split else None
        meta_map = getattr(self, "_quick_pay_meta", {})
        for c, btn in getattr(self, "_quick_pay_btns", {}).items():
            iname = meta_map.get(c, "banknote")
            if c == active_code:
                btn.setIcon(icons.get_icon(iname, "#FFFFFF", "#FFFFFF", 13))
                btn.setStyleSheet(
                    "background-color: #047857; color: #FFFFFF; border: 1.5px solid #047857; "
                    "border-radius: 7px; font-size: 12px; font-weight: 800; padding: 0 6px; "
                    "min-width: 0px; min-height: 0px;"
                )
            else:
                btn.setIcon(icons.get_icon(iname, "#047857", "#065F46", 13))
                btn.setStyleSheet(
                    "background-color: #FFFFFF; color: #1E293B; border: 1.5px solid #CBD5E1; "
                    "border-radius: 7px; font-size: 12px; font-weight: 700; padding: 0 6px; "
                    "min-width: 0px; min-height: 0px;"
                )

    def _set_full_payment(self):
        self._user_edited_received = False
        checked = [c for c, chk in self._tender_chks.items() if chk.isChecked()]
        target = checked[0] if checked else "CASH"
        for c, edit in self._tender_edits.items():
            if c == target:
                edit.setText(f"{self._grand_total_val:.2f}")
            else:
                edit.setText("0.00")
        self._recalc_change_and_tenders()

    def _on_tender_checked(self, code: str):
        is_chk = self._tender_chks[code].isChecked()
        if not is_chk:
            self._tender_edits[code].setText("0.00")
            # If only one other tender is checked, allocate full grand total to it
            other_checked = [c for c, chk in self._tender_chks.items() if chk.isChecked() and c != code]
            if len(other_checked) == 1:
                self._tender_edits[other_checked[0]].setText(f"{self._grand_total_val:,.2f}")
        else:
            # Checkbox turned ON
            other_checked = [c for c, chk in self._tender_chks.items() if chk.isChecked() and c != code]
            if not other_checked:
                # Sole active tender takes full grand total
                self._tender_edits[code].setText(f"{self._grand_total_val:,.2f}")
            else:
                curr_received = 0.0
                for c in other_checked:
                    try:
                        curr_received += float(str(self._tender_edits[c].text()).replace(",", "").strip() or 0)
                    except ValueError:
                        pass
                
                remaining = max(0.0, self._grand_total_val - curr_received)
                if remaining > 0:
                    self._tender_edits[code].setText(f"{remaining:,.2f}")
                else:
                    self._tender_edits[code].setText("0.00")

        self._update_tender_visibility()
        self._recalc_change_and_tenders()

    def _recalc_change_and_tenders(self):
        tot_received = 0.0
        for code, edit in self._tender_edits.items():
            if self._tender_chks[code].isChecked():
                try:
                    tot_received += float(str(edit.text()).replace(",", "").strip() or 0)
                except ValueError:
                    pass

        self._total_received_lbl.setText(_fmt(tot_received))
        diff = tot_received - self._grand_total_val
        if diff >= 0:
            self._change_title_lbl.setText("Change to Return")
            self._change_title_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #334155; border: none; background: transparent;")
            self._change_val_lbl.setText(_fmt(diff))
            self._change_val_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #047857; border: none; background: transparent;")
        else:
            self._change_title_lbl.setText("Balance Due (Partial)")
            self._change_title_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #B45309; border: none; background: transparent;")
            self._change_val_lbl.setText(_fmt(abs(diff)))
            self._change_val_lbl.setStyleSheet("font-size: 15px; font-weight: 900; color: #B45309; border: none; background: transparent;")

    # ─── Complete Sale & Draft Saving ───────────────────────────────────────

    def _save_draft(self):
        if not self._cart:
            QMessageBox.warning(self, "Empty Draft", "Please add items to cart before saving as draft.")
            return

        try:
            invoice_no = self._current_inv_no
            cust_id = self._selected_customer_id or db.get_or_create_walkin_customer()["id"]
            tot_p = db.rupees_to_paise(self._grand_total_val)

            db.execute("""
                INSERT INTO invoices
                (invoice_no, customer_id, subtotal, discount, tax_rate, tax_amount, total, total_paise,
                 paid_amount, paid_amount_paise, payment_method, status, is_draft, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.0, 0, 'DRAFT', 'DRAFT', 1, datetime('now', 'localtime'))
            """, (invoice_no, cust_id, self._subtotal_val, self._disc_val, self._gst_pct_val, self._gst_amt_val, self._grand_total_val, tot_p))

            show_toast(self, "Draft Saved", f"Invoice #{invoice_no} saved as draft.", "save")
            QMessageBox.information(self, "Draft Saved", f"Sale draft #{invoice_no} has been preserved.\nYou can open and finalize it anytime in Sales & Invoices.")
            self._reset_sale()
        except Exception as e:
            show_friendly_error(self, "Draft Save Error", e, context="save sale draft")

    def _complete_sale(self):
        if not self._cart:
            QMessageBox.warning(self, "Empty Cart", "Please add at least one vehicle or item to the cart.")
            return

        grand_total = self._grand_total_val

        # Collect active tenders
        tenders = []
        tot_paid = 0.0

        # Pass 1: Collect any tender with amount > 0, ensuring its checkbox is checked
        for code, edit in self._tender_edits.items():
            try:
                amt = float(str(edit.text()).replace(",", "").strip() or 0)
            except ValueError:
                amt = 0.0
            if amt > 0:
                if not self._tender_chks[code].isChecked():
                    self._tender_chks[code].blockSignals(True)
                    self._tender_chks[code].setChecked(True)
                    self._tender_chks[code].blockSignals(False)
                tenders.append({
                    "tender_type": code,
                    "amount": amt,
                    "amount_paise": db.rupees_to_paise(amt),
                    "notes": f"Sale POS collection via {code}"
                })
                tot_paid += amt

        # Pass 2: If total paid is less than grand total, check if the cashier explicitly checked
        # a tender checkbox that currently has 0.00 (e.g. checked UPI while Cash was reduced).
        # Auto-allocate the remaining due amount to that checked tender!
        if tot_paid < grand_total:
            zero_checked = [c for c, chk in self._tender_chks.items()
                            if chk.isChecked() and not any(t["tender_type"] == c for t in tenders)]
            if len(zero_checked) == 1:
                code = zero_checked[0]
                rem_due = round(grand_total - tot_paid, 2)
                if rem_due > 0:
                    self._tender_edits[code].setText(f"{rem_due:,.2f}")
                    tenders.append({
                        "tender_type": code,
                        "amount": rem_due,
                        "amount_paise": db.rupees_to_paise(rem_due),
                        "notes": f"Sale POS collection via {code}"
                    })
                    tot_paid += rem_due
                    self._recalc_change_and_tenders()

        if len(tenders) > 1:
            pay_method_label = "Split (" + " + ".join(t["tender_type"].title() for t in tenders) + ")"
        elif tenders:
            pay_method_label = tenders[0]["tender_type"].title()
        else:
            pay_method_label = "Unpaid"

        chassis_no = self._chassis_edit.text().strip()
        motor_no = self._motor_edit.text().strip()
        battery_serial = self._battery_edit.text().strip()
        charger_serial = self._charger_edit.text().strip()
        key_no = self._key_edit.text().strip()
        color = self._color_edit.text().strip()

        is_on_road = 1 if self._onroad_chk.isChecked() else 0
        try:
            rto_charges = float(self._rto_edit.text() or 0) if is_on_road else 0.0
            insurance_charges = float(self._ins_edit.text() or 0) if is_on_road else 0.0
            rsa_warranty_charges = float(self._rsa_edit.text() or 0) if is_on_road else 0.0
            accessories_charges = float(self._acc_edit.text() or 0) if is_on_road else 0.0
            subsidy_discount = float(self._subsidy_edit.text() or 0) if is_on_road else 0.0
        except ValueError:
            rto_charges = insurance_charges = rsa_warranty_charges = accessories_charges = subsidy_discount = 0.0

        cust_id = self._selected_customer_id
        if not cust_id:
            cust_id = db.get_or_create_walkin_customer()["id"]

        cust_row = db.fetchone("SELECT * FROM customers WHERE id = ?", (cust_id,)) or {}
        cust_name = cust_row.get("name", "Customer")

        dlg = SaleConfirmationDialog(
            self,
            cart_len=len(self._cart),
            grand_total=grand_total,
            tenders=tenders,
            tot_paid=tot_paid,
            cust_name=cust_name,
            chassis_no=chassis_no
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        invoice_no = self._current_inv_no

        try:
            with db.transaction() as conn:
                tot_p = db.rupees_to_paise(grand_total)
                raw_paid_p = db.rupees_to_paise(tot_paid)
                net_paid_p = min(raw_paid_p, tot_p)
                net_paid = float(db.paise_to_rupees(net_paid_p))

                # Deduct any Cash change returned to customer so receipts/GL record net collected cash only
                net_tenders = []
                excess_p = max(0, raw_paid_p - tot_p)
                for t in sorted(tenders, key=lambda x: 0 if x["tender_type"] == "CASH" else 1):
                    tp = int(t["amount_paise"])
                    if excess_p > 0:
                        deduct = min(tp, excess_p)
                        tp -= deduct
                        excess_p -= deduct
                    if tp > 0:
                        net_tenders.append({
                            **t,
                            "amount_paise": tp,
                            "amount": float(db.paise_to_rupees(tp)),
                        })

                # 1. Insert Invoice
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO invoices
                    (invoice_no, customer_id, subtotal, discount, tax_rate, tax_amount, total, total_paise,
                     paid_amount, paid_amount_paise, payment_method, status, chassis_no, motor_no,
                     battery_serial, charger_serial, color, key_no, is_on_road, ex_showroom,
                     rto_charges, insurance_charges, rsa_warranty_charges, accessories_charges, subsidy_discount,
                     created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, datetime('now', 'localtime'))
                """, (
                    invoice_no, cust_id, self._subtotal_val, self._disc_val, self._gst_pct_val, self._gst_amt_val,
                    grand_total, tot_p, net_paid, net_paid_p, pay_method_label,
                    "Paid" if net_paid_p >= tot_p else ("Partial" if net_paid_p > 0 else "Unpaid"),
                    chassis_no, motor_no, battery_serial, charger_serial, color, key_no, is_on_road,
                    self._subtotal_val if is_on_road else 0.0, rto_charges, insurance_charges,
                    rsa_warranty_charges, accessories_charges, subsidy_discount
                ))
                inv_id = cur.lastrowid

                # 2. Insert Items & Relieve Stock
                for i, it in enumerate(self._cart):
                    item_serial = it.get("serial_no", "").strip() or (chassis_no if i == 0 else "")
                    cur.execute("""
                        INSERT INTO invoice_items
                        (invoice_id, product_id, product_name, qty, unit_price, unit_price_paise, discount, total, total_paise, serial_no)
                        VALUES (?,?,?,?,?,?,?,?,?,?)
                    """, (
                        inv_id, it["product_id"], it["product_name"], it["qty"], it["unit_price"],
                        db.rupees_to_paise(it["unit_price"]), 0.0, it["total"], db.rupees_to_paise(it["total"]), item_serial
                    ))
                    db.record_stock_movement(
                        it["product_id"], 'SALE', it["qty"], invoice_no,
                        f"Sold to {cust_name} (VIN: {item_serial})", conn=conn
                    )
                    # Link physical vehicle unit as sold
                    u_id = it.get("unit_id")
                    if u_id:
                        db.mark_vehicle_unit_sold(u_id, inv_id, conn=conn)
                    elif item_serial:
                        v_match = cur.execute(
                            "SELECT id FROM vehicle_units WHERE UPPER(chassis_no) = UPPER(?) AND status = 'in_stock'",
                            (item_serial,)
                        ).fetchone()
                        if v_match:
                            db.mark_vehicle_unit_sold(v_match[0], inv_id, conn=conn)

                # 3. Double-entry Customer Ledger Debit & COGS
                db.record_customer_transaction(
                    customer_id=cust_id, tx_type='INVOICE', amount=grand_total,
                    reference_no=invoice_no, notes=f"EV Sale #{invoice_no}", invoice_id=inv_id, conn=conn
                )
                db.post_sale_cogs_entry(inv_id, conn=conn)

                # 4. Multi-Tender Receipt & Payment Allocation
                if net_paid_p > 0 and net_tenders:
                    db.create_payment_receipt(
                        customer_id=cust_id, tenders=net_tenders,
                        allocations=[{"invoice_id": inv_id, "amount_paise": net_paid_p}],
                        notes=f"POS payment collection for #{invoice_no}", conn=conn
                    )

                # 5. Permanent Individual Vehicle Profile for After-Sales Management
                if chassis_no:
                    v_model_name = "Falcon EV"
                    v_variant = "Standard"
                    for it in self._cart:
                        p_name = it.get("product_name", "")
                        if any(k in p_name.lower() for k in ["falcon", "scooter", "speed", "eco", "city", "pro", "max", "lite"]):
                            v_model_name = p_name
                            break
                    db.register_sold_vehicle_profile(
                        customer_id=cust_id,
                        invoice_id=inv_id,
                        invoice_no=invoice_no,
                        chassis_no=chassis_no,
                        motor_no=motor_no,
                        battery_serial=battery_serial,
                        charger_serial=charger_serial,
                        key_no=key_no,
                        model_name=v_model_name,
                        variant=v_variant,
                        color=color,
                        purchase_date=datetime.now().strftime("%Y-%m-%d"),
                        delivery_date=datetime.now().strftime("%Y-%m-%d") if is_on_road else "",
                        current_odometer_km=0.0,
                        conn=conn
                    )

            # Generate Outputs
            from print_preview_dialog import show_print_preview

            pdf_path = None
            if self._chk_pdf.isChecked():
                try:
                    inv_row = db.fetchone("SELECT * FROM invoices WHERE id = ?", (inv_id,))
                    items_rows = db.fetchall("SELECT * FROM invoice_items WHERE invoice_id = ?", (inv_id,))
                    pdf_path = pdf_invoice.generate_invoice_pdf(inv_row, cust_row, items_rows)
                    if pdf_path:
                        show_print_preview(
                            self, pdf_path, f"Tax Invoice #{invoice_no}", "a4",
                            regenerate_callback=lambda orient: pdf_invoice.generate_invoice_pdf(inv_row, cust_row, items_rows)
                        )
                except Exception as ex:
                    print("Could not generate A4 PDF:", ex)

            thermal_path = None
            if self._chk_thermal.isChecked():
                try:
                    inv_row = db.fetchone("SELECT * FROM invoices WHERE id = ?", (inv_id,))
                    items_rows = db.fetchall("SELECT * FROM invoice_items WHERE invoice_id = ?", (inv_id,))
                    thermal_path = pdf_invoice.generate_thermal_receipt(inv_row, cust_row, items_rows)
                    if thermal_path:
                        show_print_preview(self, thermal_path, f"Thermal Slip #{invoice_no}", "thermal")
                except Exception as ex:
                    print("Could not generate thermal slip:", ex)

            show_toast(self, "Sale Completed", f"Invoice #{invoice_no} created successfully.", "check_circle")
            QMessageBox.information(
                self, "Sale Completed",
                f"Invoice #{invoice_no} has been recorded and posted to accounts.\n\n"
                f"Customer: {cust_name}\n"
                f"Grand Total: {_fmt(grand_total)}\n"
                f"Amount Paid: {_fmt(tot_paid)}\n"
                f"Payment Method: {pay_method_label}"
            )
            self._reset_sale()
            return inv_id

        except Exception as e:
            show_friendly_error(self, "Sale Completion Error", e, context="complete sale and post transaction")
            return None

    def _reset_sale(self):
        self._cart.clear()
        self._disc_val = 0.0
        self._user_edited_received = False
        self._user_edited_gst = False
        self._current_inv_no = _next_invoice_no()
        self._bill_no_lbl.setText(f"Bill No: {self._current_inv_no}")
        self._chassis_edit.clear()
        self._motor_edit.clear()
        self._battery_edit.clear()
        self._charger_edit.clear()
        self._key_edit.clear()
        self._color_edit.clear()
        for code, chk in self._tender_chks.items():
            chk.blockSignals(True)
            chk.setChecked(code == "CASH")
            chk.blockSignals(False)
        for code, edit in self._tender_edits.items():
            edit.setText("0.00")
        self._render_cart()
        self._recalc()
        self._refresh_product_list()
