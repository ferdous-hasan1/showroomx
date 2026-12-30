"""
pages/billing.py — Billing / Invoice creation page  (redesigned)
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QDoubleSpinBox,
    QTextEdit, QMessageBox, QFrame, QScrollArea, QGroupBox,
    QCheckBox, QGridLayout
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QColor
import database as db
import pdf_invoice
import icons
from animations import show_toast
from auth_dialog import SupervisorAuthDialog
from multi_tender_dialog import MultiTenderDialog
from credit_note_dialog import CreditNoteDialog
from error_utils import show_friendly_error
import os, subprocess, sys
from datetime import datetime


def _next_invoice_no():
    row = db.fetchone("SELECT COUNT(*) as c FROM invoices")
    n = (row["c"] if row else 0) + 1
    return f"FEV-{datetime.now().strftime('%Y%m')}-{n:04d}"


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(130)
    lbl.setStyleSheet(
        "font-size: 10px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.8px; border: none; background: transparent;"
    )
    return lbl


def _divider() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("background: #F3F4F6; border: none;")
    f.setFixedHeight(1)
    return f


# ── New Bill Dialog ───────────────────────────────────────────────────────────

class NewBillDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Invoice")
        self.setMinimumSize(960, 700)
        self.setModal(True)
        self._items = []
        self._cust_id = None
        self._all_customers = []
        self._all_products = db.fetchall(
            "SELECT id, name, barcode, selling_price, stock_qty, unit FROM products ORDER BY name"
        )
        self._totals = {}
        self._build()
        self._calc_totals()

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header strip
        hdr = QWidget()
        hdr.setStyleSheet("background: #F9FAFB; border-bottom: 1px solid #E5E7EB;")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(28, 16, 28, 16)
        t = QLabel("New Invoice")
        t.setStyleSheet(
            "font-size: 15px; font-weight: 600; color: #111827; border: none; background: transparent;"
        )
        self.inv_no_lbl = QLabel(_next_invoice_no())
        self.inv_no_lbl.setStyleSheet(
            "font-size: 13px; font-weight: 600; color: #16A34A; "
            "background: #DCFCE7; border-radius: 5px; "
            "padding: 3px 10px; border: none;"
        )
        hdr_lay.addWidget(t)
        hdr_lay.addStretch()
        hdr_lay.addWidget(QLabel("Invoice #:"))
        hdr_lay.addWidget(self.inv_no_lbl)
        root.addWidget(hdr)

        # Scroll body
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: white; border: none;")

        body = QWidget()
        body.setStyleSheet("background: white;")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(28, 20, 28, 20)
        body_lay.setSpacing(20)

        # ── Row 1: Invoice meta + Customer ───────────────────────────────────
        top_row = QHBoxLayout()
        top_row.setSpacing(16)

        inv_box = self._make_section("Invoice Details")
        inv_form = QFormLayout()
        inv_form.setSpacing(10)
        inv_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        inv_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.pay_combo = QComboBox()
        self.pay_combo.addItems(["Cash", "UPI", "Card", "Bank Transfer", "EMI"])
        inv_form.addRow(_field_label("PAYMENT METHOD"), self.pay_combo)

        self.status_combo = QComboBox()
        self.status_combo.addItems(["Paid", "Partial", "Unpaid"])
        inv_form.addRow(_field_label("STATUS"), self.status_combo)

        self.tax_spin = QDoubleSpinBox()
        self.tax_spin.setRange(0, 1000)
        self.tax_spin.setSuffix("  %")
        self.tax_spin.setDecimals(1)
        self.tax_spin.valueChanged.connect(self._calc_totals)
        inv_form.addRow(_field_label("GST / TAX"), self.tax_spin)

        self.inv_disc_spin = QDoubleSpinBox()
        self.inv_disc_spin.setRange(0, 99_999_999_999.99)
        self.inv_disc_spin.setMaximumWidth(220)
        self.inv_disc_spin.setPrefix("₹  ")
        self.inv_disc_spin.valueChanged.connect(self._calc_totals)
        inv_form.addRow(_field_label("INVOICE DISCOUNT"), self.inv_disc_spin)

        paid_row = QHBoxLayout()
        self.paid_spin = QDoubleSpinBox()
        self.paid_spin.setRange(0, 99_999_999_999.99)
        self.paid_spin.setMaximumWidth(220)
        self.paid_spin.setPrefix("₹  ")
        self.paid_spin.valueChanged.connect(self._on_paid_spin_changed)
        full_btn = QPushButton("Full")
        full_btn.setFixedWidth(50)
        full_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        full_btn.setStyleSheet("background:#EFF6FF; color:#2563EB; border:1px solid #BFDBFE; border-radius:4px; font-weight:700; font-size:11px; padding:4px;")
        full_btn.clicked.connect(self._set_full_bill_paid)
        paid_row.addWidget(self.paid_spin, 1)
        paid_row.addWidget(full_btn)
        inv_form.addRow(_field_label("AMOUNT PAID"), paid_row)

        inv_box.layout().addLayout(inv_form)
        top_row.addWidget(inv_box, 1)

        cust_box = self._make_section("Customer")
        cust_form = QFormLayout()
        cust_form.setSpacing(10)
        cust_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        cust_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.cust_list = QComboBox()
        self.cust_list.setPlaceholderText("Select existing customer")
        self._load_customers()
        self.cust_list.currentIndexChanged.connect(self._fill_customer)
        cust_form.addRow(_field_label("EXISTING CUSTOMER"), self.cust_list)

        self.cust_name  = QLineEdit(); self.cust_name.setPlaceholderText("Full name")
        self.cust_phone = QLineEdit(); self.cust_phone.setPlaceholderText("+91 XXXXXXXXXX")
        self.cust_email = QLineEdit(); self.cust_email.setPlaceholderText("email@example.com")
        self.cust_addr  = QLineEdit(); self.cust_addr.setPlaceholderText("Address")

        cust_form.addRow(_field_label("NAME"), self.cust_name)
        cust_form.addRow(_field_label("PHONE"), self.cust_phone)
        cust_form.addRow(_field_label("EMAIL"), self.cust_email)
        cust_form.addRow(_field_label("ADDRESS"), self.cust_addr)

        new_cust_btn = QPushButton(" Save as New Customer")
        new_cust_btn.setIcon(icons.get_icon("customers", "#1E293B", "#1E293B", 14))
        new_cust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_cust_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #1E293B;
                border: 1px solid #CBD5E1;
                font-size: 12px;
                font-weight: 600;
                padding: 6px 12px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; }
        """)
        new_cust_btn.clicked.connect(self._create_customer)
        cust_form.addRow("", new_cust_btn)

        cust_box.layout().addLayout(cust_form)
        top_row.addWidget(cust_box, 1)
        body_lay.addLayout(top_row)

        # ── Add item bar ──────────────────────────────────────────────────────
        add_box = self._make_section("Add Line Item")
        add_row = QHBoxLayout()
        add_row.setSpacing(10)

        self.prod_search = QLineEdit()
        self.prod_search.setPlaceholderText("Search product by name or barcode…")
        self.prod_search.textChanged.connect(self._search_products)
        add_row.addWidget(self.prod_search, 2)

        self.prod_combo = QComboBox()
        self._fill_prod_combo(self._all_products)
        self.prod_combo.currentIndexChanged.connect(self._on_product_selected)
        add_row.addWidget(self.prod_combo, 2)

        self.item_qty = QDoubleSpinBox()
        self.item_qty.setRange(0.01, 10_000_000)
        self.item_qty.setValue(1)
        self.item_qty.setPrefix("Qty: ")
        add_row.addWidget(self.item_qty, 1)

        self.item_price = QDoubleSpinBox()
        self.item_price.setRange(0, 99_999_999_999.99)
        self.item_price.setMaximumWidth(180)
        self.item_price.setPrefix("₹ ")
        add_row.addWidget(self.item_price, 1)

        self.item_disc = QDoubleSpinBox()
        self.item_disc.setRange(0, 99_999_999_999.99)
        self.item_disc.setMaximumWidth(180)
        self.item_disc.setPrefix("Disc ₹ ")
        add_row.addWidget(self.item_disc, 1)

        add_btn = QPushButton("＋ Add Item")
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                font-size: 12px;
                font-weight: 700;
                padding: 7px 16px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_btn.clicked.connect(self._add_item)
        add_row.addWidget(add_btn)

        add_box.layout().addLayout(add_row)
        body_lay.addWidget(add_box)

        # ── Items table ───────────────────────────────────────────────────────
        items_box = self._make_section("Line Items")
        self._items_tbl = QTableWidget()
        self._items_tbl.setColumnCount(6)
        self._items_tbl.setHorizontalHeaderLabels(
            ["#", "Product", "Qty", "Unit Price (₹)", "Discount (₹)", "Total (₹)"]
        )
        self._items_tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in [(0, 40), (2, 70), (3, 120), (4, 110), (5, 120)]:
            self._items_tbl.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self._items_tbl.setColumnWidth(col, w)
        self._items_tbl.setShowGrid(False)
        self._items_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._items_tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._items_tbl.verticalHeader().setVisible(False)
        self._items_tbl.setFixedHeight(180)
        self._items_tbl.setStyleSheet("""
            QTableWidget { border: 1px solid #E2E8F0; border-radius: 6px; background: white; }
            QTableWidget::item { padding: 8px 12px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section {
                background: #F8FAFC;
                border: none;
                border-bottom: 1px solid #E2E8F0;
                font-size: 11px;
                font-weight: 700;
                color: #475569;
                padding: 8px 12px;
            }
        """)
        items_box.layout().addWidget(self._items_tbl)

        rm_btn = QPushButton(" Remove Selected Item")
        rm_btn.setIcon(icons.get_icon("trash", "#DC2626", "#DC2626", 14))
        rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rm_btn.setStyleSheet("""
            QPushButton {
                background-color: #FEE2E2;
                color: #DC2626;
                border: 1px solid #FECACA;
                font-size: 12px;
                font-weight: 600;
                padding: 6px 14px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #FCA5A5; color: #991B1B; }
        """)
        rm_btn.clicked.connect(self._remove_item)
        items_box.layout().addWidget(rm_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        body_lay.addWidget(items_box)

        # ── Totals + Notes ────────────────────────────────────────────────────
        bot_row = QHBoxLayout()
        bot_row.setSpacing(16)

        notes_box = self._make_section("Notes / Terms")
        self.notes_edit = QTextEdit()
        self.notes_edit.setPlaceholderText(
            "Enter notes, warranty info, or terms…"
        )
        self.notes_edit.setMaximumHeight(100)
        notes_box.layout().addWidget(self.notes_edit)
        bot_row.addWidget(notes_box, 2)

        totals_box = self._make_section("Summary")
        tl = QFormLayout()
        tl.setSpacing(8)
        tl.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        tl.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.sub_lbl   = self._total_lbl()
        self.disc_lbl  = self._total_lbl()
        self.tax_lbl   = self._total_lbl()
        self.total_lbl = self._total_lbl(big=True)
        self.paid_lbl  = self._total_lbl()

        tl.addRow(_field_label("SUBTOTAL"),  self.sub_lbl)
        tl.addRow(_field_label("DISCOUNT"),  self.disc_lbl)
        tl.addRow(_field_label("TAX"),       self.tax_lbl)
        tl.addRow(_field_label("TOTAL"),     self.total_lbl)
        tl.addRow(_field_label("PAID"),      self.paid_lbl)
        totals_box.layout().addLayout(tl)
        bot_row.addWidget(totals_box, 1)
        body_lay.addLayout(bot_row)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # Footer
        footer = QFrame()
        footer.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(28, 14, 28, 14)
        foot_lay.setSpacing(12)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #1E293B;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                font-size: 13px;
                padding: 8px 20px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(" Save Invoice")
        save_btn.setIcon(icons.get_icon("save", "#FFFFFF", "#FFFFFF", 15))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                font-weight: 700;
                font-size: 13px;
                padding: 8px 22px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        save_btn.clicked.connect(lambda: self._save(open_pdf=False))

        pdf_btn = QPushButton(" Save && Export PDF")
        pdf_btn.setIcon(icons.get_icon("printer", "#FFFFFF", "#FFFFFF", 15))
        pdf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pdf_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: none;
                font-weight: 700;
                font-size: 13px;
                padding: 8px 22px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #1D4ED8; color: #FFFFFF; }
        """)
        pdf_btn.clicked.connect(lambda: self._save(open_pdf=True))

        foot_lay.addStretch()
        foot_lay.addWidget(cancel_btn)
        foot_lay.addWidget(save_btn)
        foot_lay.addWidget(pdf_btn)
        root.addWidget(footer)

    def _make_section(self, title: str) -> QGroupBox:
        box = QGroupBox(title.upper())
        box.setStyleSheet("""
            QGroupBox {
                font-size: 10px;
                font-weight: 600;
                color: #9CA3AF;
                letter-spacing: 0.8px;
                border: 1px solid #E5E7EB;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 14px;
                background: white;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
                background: white;
            }
        """)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        return box

    def _total_lbl(self, big=False) -> QLabel:
        lbl = QLabel("₹ 0.00")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        if big:
            lbl.setStyleSheet(
                "font-size: 20px; font-weight: 700; color: #16A34A; "
                "border: none; background: transparent;"
            )
        else:
            lbl.setStyleSheet(
                "font-size: 13px; color: #111827; border: none; background: transparent;"
            )
        return lbl

    # ── Customer helpers ──────────────────────────────────────────────────────
    def _load_customers(self):
        self.cust_list.clear()
        self.cust_list.addItem("— Walk-in / New —", None)
        self._all_customers = db.fetchall(
            "SELECT id, name, phone FROM customers ORDER BY name"
        )
        for c in self._all_customers:
            self.cust_list.addItem(f"{c['name']}  {c['phone'] or ''}", c["id"])

    def _fill_customer(self):
        cid = self.cust_list.currentData()
        self._cust_id = cid
        if cid:
            c = db.fetchone("SELECT * FROM customers WHERE id=?", (cid,))
            if c:
                self.cust_name.setText(c["name"])
                self.cust_phone.setText(c["phone"] or "")
                self.cust_email.setText(c["email"] or "")
                self.cust_addr.setText(c["address"] or "")

    def _create_customer(self):
        name = self.cust_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Name Required", "Enter customer name first.")
            return
        cid = db.execute(
            "INSERT INTO customers (name, phone, email, address) VALUES (?,?,?,?)",
            (name, self.cust_phone.text().strip(),
             self.cust_email.text().strip(), self.cust_addr.text().strip())
        )
        self._cust_id = cid
        self._load_customers()
        idx = self.cust_list.findData(cid)
        if idx >= 0:
            self.cust_list.setCurrentIndex(idx)
        QMessageBox.information(self, "Saved", f"Customer '{name}' saved.")

    # ── Product helpers ───────────────────────────────────────────────────────
    def _fill_prod_combo(self, products):
        self.prod_combo.clear()
        self.prod_combo.addItem("— Select product —", None)
        for p in products:
            self.prod_combo.addItem(
                f"{p['name']}   [{p['barcode'] or ''}]   ₹{p['selling_price']:,.0f}",
                p
            )

    def _search_products(self):
        q = self.prod_search.text().strip().lower()
        self._fill_prod_combo([
            p for p in self._all_products
            if q in (p["name"] or "").lower() or q in (p["barcode"] or "").lower()
        ])

    def _on_product_selected(self):
        prod = self.prod_combo.currentData()
        if prod:
            self.item_price.setValue(prod["selling_price"])

    # ── Item management ───────────────────────────────────────────────────────
    def _add_item(self):
        prod = self.prod_combo.currentData()
        if not prod:
            QMessageBox.warning(self, "No Product", "Please select a product.")
            return
        qty   = self.item_qty.value()
        price = self.item_price.value()
        disc  = self.item_disc.value()
        self._items.append({
            "product_id":   prod["id"],
            "product_name": prod["name"],
            "qty":          qty,
            "unit_price":   price,
            "discount":     disc,
            "total":        qty * price - disc,
        })
        self._refresh_items()
        self._calc_totals()
        self.prod_search.clear()
        self.item_qty.setValue(1)
        self.item_disc.setValue(0)

    def _remove_item(self):
        r = self._items_tbl.currentRow()
        if 0 <= r < len(self._items):
            self._items.pop(r)
            self._refresh_items()
            self._calc_totals()

    def _refresh_items(self):
        self._items_tbl.setRowCount(len(self._items))
        align_r = {2, 3, 4, 5}
        for i, it in enumerate(self._items):
            for c, v in enumerate([
                str(i + 1), it["product_name"],
                str(it["qty"]), f"{it['unit_price']:,.2f}",
                f"{it['discount']:,.2f}", f"{it['total']:,.2f}"
            ]):
                align = (Qt.AlignmentFlag.AlignVCenter |
                         (Qt.AlignmentFlag.AlignRight if c in align_r
                          else Qt.AlignmentFlag.AlignLeft))
                item = QTableWidgetItem(v)
                item.setTextAlignment(align)
                self._items_tbl.setItem(i, c, item)

    def _calc_totals(self):
        sub     = sum(it["total"] for it in self._items)
        disc    = self.inv_disc_spin.value()
        taxable = max(0, sub - disc)
        tax_pct = self.tax_spin.value()
        tax_amt = taxable * tax_pct / 100
        total   = taxable + tax_amt

        self.paid_spin.setMaximum(max(total + 0.01, 99_999_999_999.99))
        if not getattr(self, "_user_edited_paid", False):
            self.paid_spin.blockSignals(True)
            self.paid_spin.setValue(total)
            self.paid_spin.blockSignals(False)

        self.sub_lbl.setText(f"₹ {sub:,.2f}")
        self.disc_lbl.setText(f"₹ {disc:,.2f}")
        self.tax_lbl.setText(f"₹ {tax_amt:,.2f} ({tax_pct:.1f}%)")
        self.total_lbl.setText(f"₹ {total:,.2f}")
        self.paid_lbl.setText(f"₹ {self.paid_spin.value():,.2f}")
        self._totals = {
            "subtotal": sub, "discount": disc,
            "tax_rate": tax_pct, "tax_amount": tax_amt, "total": total
        }

    def _on_paid_spin_changed(self, val):
        total = self._totals.get("total", 0.0) if hasattr(self, "_totals") else 0.0
        if abs(val - total) > 0.01:
            self._user_edited_paid = True
        self.paid_lbl.setText(f"₹ {val:,.2f}")

    def _set_full_bill_paid(self):
        self._user_edited_paid = False
        total = self._totals.get("total", 0.0) if hasattr(self, "_totals") else 0.0
        self.paid_spin.blockSignals(True)
        self.paid_spin.setValue(total)
        self.paid_spin.blockSignals(False)
        self.paid_lbl.setText(f"₹ {total:,.2f}")

    # ── Save ──────────────────────────────────────────────────────────────────
    def _save(self, open_pdf=False):
        if not self._items:
            QMessageBox.warning(self, "Empty Invoice", "Add at least one item.")
            return

        cname = self.cust_name.text().strip()
        cust_id = self._cust_id
        if not cust_id:
            if not cname:
                walkin = db.get_or_create_walkin_customer()
                cust_id = walkin["id"]
                cname = walkin["name"]
            else:
                cust_id = db.execute(
                    "INSERT INTO customers (name, phone, email, address) VALUES (?,?,?,?)",
                    (cname, self.cust_phone.text().strip(),
                     self.cust_email.text().strip(), self.cust_addr.text().strip())
                )

        t = self._totals
        total_p = db.rupees_to_paise(t["total"])
        paid_p = db.rupees_to_paise(self.paid_spin.value())
        inv_id = db.execute(
            """INSERT INTO invoices
               (invoice_no, customer_id, subtotal, discount, tax_rate, tax_amount,
                total, total_paise, paid_amount, paid_amount_paise, payment_method, status, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                self.inv_no_lbl.text(), cust_id,
                t["subtotal"], t["discount"], t["tax_rate"], t["tax_amount"], t["total"],
                total_p, self.paid_spin.value(), paid_p, self.pay_combo.currentText(),
                self.status_combo.currentText(), self.notes_edit.toPlainText().strip()
            )
        )
        for it in self._items:
            unit_p = db.rupees_to_paise(it["unit_price"])
            it_tot_p = db.rupees_to_paise(it["total"])
            db.execute(
                """INSERT INTO invoice_items
                   (invoice_id, product_id, product_name, qty, unit_price, unit_price_paise, discount, total, total_paise, serial_no)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (inv_id, it["product_id"], it["product_name"],
                 it["qty"], it["unit_price"], unit_p, it["discount"], it["total"], it_tot_p,
                 it.get("serial_no", ""))
            )
            # Record audited stock movement
            db.record_stock_movement(
                it["product_id"], 'SALE', it["qty"],
                self.inv_no_lbl.text(), f"Sold to {cname}"
            )

        # Record Customer Ledger Transactions and Payment Allocations
        if cust_id:
            try:
                db.record_customer_transaction(
                    customer_id=cust_id,
                    tx_type='INVOICE',
                    amount=t["total"],
                    reference_no=self.inv_no_lbl.text(),
                    notes=f"Invoice #{self.inv_no_lbl.text()}",
                    invoice_id=inv_id
                )
                paid_val = self.paid_spin.value()
                if paid_val > 0:
                    allocations = [{"invoice_id": inv_id, "amount": min(paid_val, t["total"])}]
                    db.record_customer_payment_with_allocation(
                        customer_id=cust_id,
                        amount=paid_val,
                        allocations=allocations,
                        reference_no=self.inv_no_lbl.text(),
                        payment_method=self.pay_combo.currentText(),
                        notes=f"Payment via {self.pay_combo.currentText()} (Inv #{self.inv_no_lbl.text()})"
                    )
            except Exception as e:
                print("Customer ledger auto-post error:", e)

        if open_pdf:
            inv_row  = db.fetchone("SELECT * FROM invoices WHERE id=?", (inv_id,))
            cust_row = db.fetchone("SELECT * FROM customers WHERE id=?", (cust_id,)) or {}
            items_r  = db.fetchall(
                """SELECT ii.*, p.hsn_code
                   FROM invoice_items ii
                   LEFT JOIN products p ON p.id = ii.product_id
                   WHERE ii.invoice_id = ?""",
                (inv_id,)
            )
            path = pdf_invoice.generate_invoice_pdf(dict(inv_row), dict(cust_row), items_r)
            if os.path.exists(path):
                from print_preview_dialog import show_print_preview
                show_print_preview(self, path, f"Tax Invoice #{inv_row.get('invoice_no', '')}", "a4")
        self.accept()


# ── Vehicle Delivery & RTO Registration Dialog ────────────────────────────────

class RTODeliveryDialog(QDialog):
    def __init__(self, invoice_id: int, parent=None):
        super().__init__(parent)
        self.invoice_id = invoice_id
        self.setWindowTitle("Vehicle Delivery & RTO Tracking")
        self.setFixedSize(620, 680)
        self.setModal(True)
        self._load_data()
        self._build_ui()

    def _load_data(self):
        sql = """
            SELECT i.*, c.name as customer_name, c.phone as customer_phone
            FROM invoices i
            LEFT JOIN customers c ON i.customer_id = c.id
            WHERE i.id = ?
        """
        self.data = db.fetchone(sql, (self.invoice_id,)) or {}

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header Banner
        banner = QFrame()
        banner.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 12px 16px;
            }
        """)
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.setSpacing(6)

        inv_no = self.data.get("invoice_no", "—")
        cust_str = self.data.get("customer_name") or "Walk-in Customer"
        phone_str = f" · {self.data.get('customer_phone')}" if self.data.get("customer_phone") else ""
        chassis = self.data.get("chassis_no") or "—"
        motor = self.data.get("motor_no") or "—"

        title_lbl = QLabel(f"<b>Invoice:</b> {inv_no} &nbsp;|&nbsp; <b>Buyer:</b> {cust_str}{phone_str}")
        title_lbl.setStyleSheet("font-size: 13px; color: #0F172A; border: none; background: transparent;")
        bl.addWidget(title_lbl)

        sub_lbl = QLabel(f"<b>Chassis / VIN:</b> <span style='color:#2563EB;'>{chassis}</span> &nbsp;|&nbsp; <b>Motor:</b> {motor}")
        sub_lbl.setStyleSheet("font-size: 12px; color: #475569; border: none; background: transparent;")
        bl.addWidget(sub_lbl)
        root.addWidget(banner)

        # Form Scroll Area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        form_w = QWidget()
        form_l = QFormLayout(form_w)
        form_l.setContentsMargins(4, 4, 4, 4)
        form_l.setSpacing(12)
        form_l.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        def _flbl(t):
            lbl = QLabel(t)
            lbl.setFixedWidth(180)
            lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px;")
            return lbl

        # Delivery Section
        self.delivery_combo = QComboBox()
        self.delivery_combo.addItems(["DELIVERED", "BOOKED", "PDI_DONE"])
        cur_deliv = (self.data.get("delivery_status") or "DELIVERED").upper()
        idx_d = self.delivery_combo.findText(cur_deliv)
        if idx_d >= 0:
            self.delivery_combo.setCurrentIndex(idx_d)
        self.delivery_combo.setFixedHeight(34)
        self.delivery_combo.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A;")
        form_l.addRow(_flbl("VEHICLE DELIVERY STATUS *"), self.delivery_combo)

        self.deliv_date_edit = QLineEdit(self.data.get("delivery_date") or datetime.now().strftime("%Y-%m-%d"))
        self.deliv_date_edit.setFixedHeight(34)
        self.deliv_date_edit.setPlaceholderText("YYYY-MM-DD")
        self.deliv_date_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 10px; font-size: 12px;")
        form_l.addRow(_flbl("DELIVERY DATE"), self.deliv_date_edit)

        # RTO Status Section
        self.rto_combo = QComboBox()
        self.rto_combo.addItem("DOCUMENTS_PENDING — Customer Documents Pending", "DOCUMENTS_PENDING")
        self.rto_combo.addItem("SUBMITTED_TO_RTO — Application & Tax Paid at RTO", "SUBMITTED_TO_RTO")
        self.rto_combo.addItem("NUMBER_ALLOCATED — Permanent Reg Plate Assigned", "NUMBER_ALLOCATED")
        self.rto_combo.addItem("RC_HANDED_OVER — RC Smart Card Delivered to Customer", "RC_HANDED_OVER")
        cur_rto = (self.data.get("rto_status") or "DOCUMENTS_PENDING").upper()
        for i in range(self.rto_combo.count()):
            if self.rto_combo.itemData(i) == cur_rto:
                self.rto_combo.setCurrentIndex(i)
                break
        self.rto_combo.setFixedHeight(34)
        self.rto_combo.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A;")
        form_l.addRow(_flbl("RTO REGISTRATION STATUS *"), self.rto_combo)

        self.reg_no_edit = QLineEdit(self.data.get("reg_number") or "")
        self.reg_no_edit.setFixedHeight(34)
        self.reg_no_edit.setPlaceholderText("e.g. MH 12 AB 1234 (Permanent Number)")
        self.reg_no_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 700; color: #2563EB;")
        form_l.addRow(_flbl("PERMANENT REG NO. (RC)"), self.reg_no_edit)

        # Insurance Details
        self.ins_no_edit = QLineEdit(self.data.get("insurance_policy_no") or "")
        self.ins_no_edit.setFixedHeight(34)
        self.ins_no_edit.setPlaceholderText("e.g. DIGIT-EV-982342 / ICICI Lombard")
        self.ins_no_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 10px; font-size: 12px;")
        form_l.addRow(_flbl("INSURANCE POLICY NO."), self.ins_no_edit)

        self.ins_exp_edit = QLineEdit(self.data.get("insurance_expiry_date") or "")
        self.ins_exp_edit.setFixedHeight(34)
        self.ins_exp_edit.setPlaceholderText("YYYY-MM-DD")
        self.ins_exp_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 10px; font-size: 12px;")
        form_l.addRow(_flbl("INSURANCE EXPIRY DATE"), self.ins_exp_edit)

        # HSRP plate fitted checkbox
        self.hsrp_chk = QCheckBox("High Security Registration Plate (HSRP) fitted on vehicle")
        self.hsrp_chk.setChecked(bool(self.data.get("hsrp_fitted", 0)))
        self.hsrp_chk.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A;")
        form_l.addRow(_flbl("HSRP PLATE STATUS"), self.hsrp_chk)

        # RTO Notes
        self.rto_notes_edit = QTextEdit()
        self.rto_notes_edit.setPlainText(self.data.get("rto_notes") or "")
        self.rto_notes_edit.setFixedHeight(75)
        self.rto_notes_edit.setPlaceholderText("RTO application receipt #, tax token, or specific delivery remarks…")
        self.rto_notes_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px 10px; font-size: 12px;")
        form_l.addRow(_flbl("TRACKING REMARKS / NOTES"), self.rto_notes_edit)

        scroll.setWidget(form_w)
        root.addWidget(scroll, 1)

        # Footer Buttons
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        btn_box.addStretch()

        b_cancel = QPushButton("Cancel")
        b_cancel.setFixedHeight(38)
        b_cancel.setFixedWidth(90)
        b_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        b_cancel.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;
                border-radius: 6px; font-weight: 600; font-size: 12px;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        b_cancel.clicked.connect(self.reject)
        btn_box.addWidget(b_cancel)

        b_save = QPushButton(" Save Tracking Details")
        b_save.setIcon(icons.get_icon("check", "#FFFFFF", "#FFFFFF", 14))
        b_save.setFixedHeight(38)
        b_save.setFixedWidth(175)
        b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save.setStyleSheet("""
            QPushButton {
                background-color: #2563EB; color: #FFFFFF; border: none;
                border-radius: 6px; font-weight: 700; font-size: 12px;
            }
            QPushButton:hover { background-color: #1D4ED8; }
        """)
        b_save.clicked.connect(self._save)
        btn_box.addWidget(b_save)

        root.addLayout(btn_box)

    def _save(self):
        deliv = self.delivery_combo.currentText()
        deliv_date = self.deliv_date_edit.text().strip()
        rto_st = self.rto_combo.currentData() or "DOCUMENTS_PENDING"
        reg_no = self.reg_no_edit.text().strip().upper()
        ins_no = self.ins_no_edit.text().strip()
        ins_exp = self.ins_exp_edit.text().strip()
        hsrp = 1 if self.hsrp_chk.isChecked() else 0
        notes = self.rto_notes_edit.toPlainText().strip()

        try:
            db.update_invoice_rto_delivery(
                invoice_id=self.invoice_id,
                delivery_status=deliv,
                delivery_date=deliv_date,
                rto_status=rto_st,
                reg_number=reg_no,
                insurance_policy_no=ins_no,
                insurance_expiry_date=ins_exp,
                hsrp_fitted=hsrp,
                rto_notes=notes
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Update Error", e, context="update RTO and delivery details")

class BillingPage(QWidget):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._data = []
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Toolbar
        toolbar = QFrame()
        toolbar.setFixedHeight(68)
        toolbar.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border-bottom: 1px solid #E2E8F0;
            }
        """)
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(28, 12, 28, 12)
        tb.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Invoices & Printed Bills")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        sub = QLabel("Search, review & re-print showroom invoices and thermal slips")
        sub.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        tb.addLayout(title_box)

        tb.addStretch(1)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search invoice, customer, chassis...")
        self.search_edit.setFixedWidth(280)
        self.search_edit.textChanged.connect(self._refresh)
        tb.addWidget(self.search_edit)

        self.status_filter = QComboBox()
        self.status_filter.addItems(["All Payment", "Paid", "Partial", "Unpaid"])
        self.status_filter.currentIndexChanged.connect(self._refresh)
        self.status_filter.setFixedWidth(125)
        tb.addWidget(self.status_filter)

        new_btn = QPushButton(" New Invoice")
        new_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        new_btn.setIconSize(QSize(14, 14))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563EB;
                color: #FFFFFF;
                border: 1px solid #2563EB;
                font-size: 13px;
                font-weight: 700;
                padding: 8px 18px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #1D4ED8; }
        """)
        new_btn.clicked.connect(self._new_invoice)
        tb.addWidget(new_btn)
        root.addWidget(toolbar)

        # Table area
        wrap = QWidget()
        wrap.setStyleSheet("background: #F9FAFB;")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(28, 20, 28, 0)

        self._tbl = QTableWidget()
        self._tbl.setColumnCount(6)
        self._tbl.setHorizontalHeaderLabels([
            "Invoice #", "Customer", "Date", "Items",
            "Total (₹)", "Payment"
        ])
        hdr = self._tbl.horizontalHeader()
        for c in range(6):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)

        # Align header text cleanly with column contents
        for c in range(self._tbl.columnCount()):
            item = self._tbl.horizontalHeaderItem(c)
            if item:
                if c == 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
                elif c == 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter)

        self._tbl.setShowGrid(False)
        self._tbl.setAlternatingRowColors(False)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.verticalHeader().setDefaultSectionSize(44)
        self._tbl.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E5E7EB;
                border-radius: 10px;
                background: white;
            }
            QTableWidget::item { padding: 6px 12px; border-bottom: 1px solid #F3F4F6; }
            QTableWidget::item:selected { background: #DCFCE7; color: #111827; }
            QHeaderView::section {
                background: #F3F4F6; border: none;
                border-bottom: 1px solid #E5E7EB;
                font-size: 11px; font-weight: 600; color: #6B7280;
                padding: 10px 12px; letter-spacing: 0.5px;
            }
        """)
        wl.addWidget(self._tbl)
        root.addWidget(wrap, 1)

        # Action bar
        ab = QWidget()
        ab.setStyleSheet("background: white; border-top: 1px solid #E5E7EB;")
        abl = QHBoxLayout(ab)
        abl.setContentsMargins(28, 10, 28, 10)
        abl.setSpacing(6)

        self._count_lbl = QLabel()
        self._count_lbl.setStyleSheet(
            "font-size: 12px; color: #9CA3AF; border: none; background: transparent;"
        )
        abl.addWidget(self._count_lbl)
        abl.addStretch()

        for label, icon_name, slot, bg, fg, border, hbg, hfg in [
            ("Details",            "invoices",    self._view_items,          "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9", "#0F172A"),
            ("Preview & Print A4", "printer",     self._export_pdf,          "#059669", "#FFFFFF", "#047857", "#047857", "#FFFFFF"),
            ("Print Thermal 80mm", "receipt",     self._export_thermal_slip, "#0284C7", "#FFFFFF", "#0284C7", "#0369A1", "#FFFFFF"),
            ("Collect",            "credit_card", self._collect_payment,     "#ECFDF5", "#059669", "#A7F3D0", "#D1FAE5", "#047857"),
            ("Credit Note",        "refresh",     self._issue_credit_note,   "#FEF3C7", "#D97706", "#FDE68A", "#FDF6B2", "#B45309"),
            ("Status",             "edit",        self._change_status,       "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9", "#0F172A"),
            ("Void",               "trash",       self._delete_invoice,      "#FEE2E2", "#DC2626", "#FECACA", "#FCA5A5", "#991B1B"),
        ]:
            btn = QPushButton(f" {label}")
            btn.setIcon(icons.get_icon(icon_name, fg, hfg, 13))
            btn.setIconSize(QSize(13, 13))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg};
                    color: {fg};
                    border: 1px solid {border};
                    font-size: 11.5px;
                    font-weight: 700;
                    padding: 6px 10px;
                    border-radius: 6px;
                }}
                QPushButton:hover {{
                    background-color: {hbg};
                    color: {hfg};
                }}
            """)
            btn.clicked.connect(slot)
            abl.addWidget(btn)

        root.addWidget(ab)

        self._tbl.cellDoubleClicked.connect(self._on_table_double_clicked)

    def _on_table_double_clicked(self, row: int, col: int):
        self._view_items()

    def _update_rto_delivery(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice from the list to track vehicle delivery & RTO.")
            return
        dlg = RTODeliveryDialog(inv["id"], self)
        if dlg.exec():
            show_toast(self, "RTO & Delivery Updated", f"Invoice #{inv['invoice_no']} tracking saved", "check_circle")
            self._refresh()

    def _refresh(self):
        q = self.search_edit.text().strip()
        pay_st = self.status_filter.currentText()

        sql = """SELECT i.id, i.invoice_no, c.name as customer, i.created_at,
                        (SELECT COUNT(*) FROM invoice_items WHERE invoice_id=i.id) as item_count,
                        i.subtotal, i.discount, i.total, i.status,
                        COALESCE(i.delivery_status, 'DELIVERED') as delivery_status,
                        COALESCE(i.rto_status, 'DOCUMENTS_PENDING') as rto_status,
                        COALESCE(i.reg_number, '') as reg_number,
                        COALESCE(i.chassis_no, '') as chassis_no
                 FROM invoices i LEFT JOIN customers c ON i.customer_id=c.id WHERE 1=1"""
        params = []
        if q:
            sql += " AND (i.invoice_no LIKE ? OR c.name LIKE ? OR i.chassis_no LIKE ? OR i.reg_number LIKE ?)"
            params += [f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"]
        if pay_st != "All Payment":
            sql += " AND i.status=?"
            params.append(pay_st)
        sql += " ORDER BY i.id DESC"

        rows = db.fetchall(sql, params)
        self._data = rows
        self._tbl.setRowCount(len(rows))

        pay_colors = {"Paid": "#16A34A", "Partial": "#D97706", "Unpaid": "#DC2626"}

        for r, row in enumerate(rows):
            vals = [
                row["invoice_no"],
                row["customer"] or "Walk-in",
                row["created_at"][:10],
                str(row["item_count"]),
                f"{row['total']:,.2f}",
                row["status"],
            ]

            for c, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignVCenter |
                         (Qt.AlignmentFlag.AlignRight if c == 4
                          else Qt.AlignmentFlag.AlignCenter if c in (0, 2, 3, 5)
                          else Qt.AlignmentFlag.AlignLeft))
                item = QTableWidgetItem(v)
                item.setTextAlignment(align)

                if c == 0:
                    item.setForeground(QColor("#059669"))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                elif c == 1:
                    item.setForeground(QColor("#0F172A"))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                elif c == 4:
                    item.setForeground(QColor("#0F172A"))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                elif c == 5:
                    item.setForeground(QColor(pay_colors.get(v, "#6B7280")))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)

                self._tbl.setItem(r, c, item)

        self._count_lbl.setText(f"{len(rows)} invoice(s)")

    def _open_vehicle_profile_by_vin(self, chassis_no: str):
        if not chassis_no:
            return
        from vehicle_profile_dialog import VehicleProfileDialog
        dlg = VehicleProfileDialog(chassis_no, self)
        dlg.exec()

    def _selected(self):
        r = self._tbl.currentRow()
        return self._data[r] if 0 <= r < len(self._data) else None

    def _new_invoice(self):
        if NewBillDialog(self).exec():
            self._refresh()

    def _export_pdf(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice from the list.")
            return
        inv_row  = db.fetchone("SELECT * FROM invoices WHERE id=?", (inv["id"],))
        cust_row = db.fetchone("SELECT * FROM customers WHERE id=?", (inv_row["customer_id"],)) if inv_row.get("customer_id") else {
            "name": "Walk-in Customer", "phone": "—", "email": "—", "address": "—", "gstin": "—"
        }
        items = db.fetchall(
            """SELECT ii.*, p.hsn_code
               FROM invoice_items ii
               LEFT JOIN products p ON p.id = ii.product_id
               WHERE ii.invoice_id = ?""",
            (inv["id"],)
        )
        path = pdf_invoice.generate_invoice_pdf(dict(inv_row), dict(cust_row), items)
        if os.path.exists(path):
            from print_preview_dialog import show_print_preview
            show_print_preview(
                self, path, f"Tax Invoice #{inv['invoice_no']}", "a4",
                regenerate_callback=lambda orient: pdf_invoice.generate_invoice_pdf(dict(inv_row), dict(cust_row), items)
            )

    def _export_thermal_slip(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice from the list.")
            return
        inv_row  = db.fetchone("SELECT * FROM invoices WHERE id=?", (inv["id"],))
        cust_row = db.fetchone("SELECT * FROM customers WHERE id=?", (inv_row["customer_id"],)) if inv_row.get("customer_id") else {
            "name": "Walk-in Customer", "phone": "—", "email": "—", "address": "—", "gstin": "—"
        }
        items = db.fetchall(
            """SELECT ii.*, p.hsn_code
               FROM invoice_items ii
               LEFT JOIN products p ON p.id = ii.product_id
               WHERE ii.invoice_id = ?""",
            (inv["id"],)
        )
        path = pdf_invoice.generate_thermal_receipt(dict(inv_row), dict(cust_row), items)
        if path and os.path.exists(path):
            from print_preview_dialog import show_print_preview
            show_print_preview(self, path, f"Thermal Slip #{inv['invoice_no']}", "thermal")

    def _change_status(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice to change status.")
            return
        from PyQt6.QtWidgets import QInputDialog
        statuses = ["Paid", "Partial", "Unpaid"]
        cur = inv.get("status", "Paid")
        idx = statuses.index(cur) if cur in statuses else 0
        new_status, ok = QInputDialog.getItem(
            self, "Update Invoice Status",
            f"Select payment status for Invoice {inv['invoice_no']}:",
            statuses, idx, False
        )
        if ok and new_status:
            db.execute("UPDATE invoices SET status=? WHERE id=?", (new_status, inv["id"]))
            self._refresh()

    def _collect_payment(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice to collect payment.")
            return

        if str(inv.get("status", "")).upper() in ("PAID", "CANCELLED"):
            QMessageBox.information(self, "Payment Notice", f"Invoice #{inv['invoice_no']} is already marked as {inv['status']}.")
            return

        inv_row = db.fetchone("SELECT * FROM invoices WHERE id=?", (inv["id"],))
        tot = float(inv_row.get("total") or 0)
        paid = float(inv_row.get("paid_amount") or 0)
        due = max(0.0, tot - paid)
        cust_row = db.fetchone("SELECT * FROM customers WHERE id=?", (inv_row.get("customer_id"),)) if inv_row.get("customer_id") else {}
        cname = cust_row.get("name", "Walk-in Customer")

        dlg = MultiTenderDialog(self, total_due=due, customer_name=cname)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.tenders:
            return

        try:
            cust_id = inv_row.get("customer_id")
            if not cust_id:
                walkin = db.get_or_create_walkin_customer()
                cust_id = walkin["id"]

            res = db.create_payment_receipt(
                customer_id=cust_id,
                tenders=dlg.tenders,
                allocations=[{"invoice_id": inv["id"], "amount": min(dlg.total_tendered, due)}],
                notes=f"Collected for Invoice #{inv['invoice_no']}",
                created_by_user="BILLING_CONSOLE"
            )
            self._refresh()
            show_toast(self, "Payment Collected", f"Receipt #{res['receipt_no']} issued successfully.", "check_circle")
            QMessageBox.information(
                self, "Payment Receipt Issued",
                f"Receipt #{res['receipt_no']} recorded successfully.\n\n"
                f"Customer: {cname}\n"
                f"Amount Collected: ₹ {dlg.total_tendered:,.2f}\n"
                f"Allocated to #{inv['invoice_no']}: ₹ {float(db.paise_to_rupees(res['allocated_paise'])):,.2f}\n"
                f"Advance Credit: ₹ {float(db.paise_to_rupees(res['advance_paise'])):,.2f}"
            )
        except Exception as e:
            show_friendly_error(self, "Payment Collection Error", e, context="record payment collection")

    def _issue_credit_note(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice to issue a Credit Note.")
            return

        if str(inv.get("status", "")).upper() == "CANCELLED":
            QMessageBox.warning(self, "Cancelled Invoice", f"Cannot issue a Credit Note against cancelled Invoice #{inv['invoice_no']}.")
            return

        try:
            dlg = CreditNoteDialog(inv["id"], self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._refresh()
        except Exception as e:
            show_friendly_error(self, "Credit Note Error", e, context="issue credit note")

    def _delete_invoice(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice to cancel.")
            return

        if str(inv.get("status", "")).upper() == "CANCELLED":
            QMessageBox.information(self, "Already Cancelled", f"Invoice #{inv['invoice_no']} is already marked as CANCELLED.")
            return

        # Prompt for supervisor authorization & mandatory audit reason
        auth_dlg = SupervisorAuthDialog(
            self,
            title="Supervisor Authorization Required — Void Invoice",
            action_description=f"Void & Cancel Invoice #{inv['invoice_no']} (Total: ₹ {float(inv['total'] or 0):,.2f})"
        )
        if auth_dlg.exec() != QDialog.DialogCode.Accepted or not auth_dlg.authorized_user:
            return

        # Ask if items should be returned to inventory
        reply = QMessageBox.question(
            self, "Inventory Restock",
            f"Do you want to RESTOCK and return the items from Invoice #{inv['invoice_no']} back to inventory stock?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return

        return_stock = (reply == QMessageBox.StandardButton.Yes)

        try:
            db.cancel_invoice(
                inv["id"],
                reason=auth_dlg.reason_text,
                supervisor_user_id=auth_dlg.authorized_user["id"],
                return_to_stock=return_stock
            )
            self._refresh()
            QMessageBox.information(
                self, "Invoice Cancelled",
                f"Invoice #{inv['invoice_no']} has been successfully cancelled and its accounting reversed.\n\n"
                f"Supervisor: {auth_dlg.authorized_user['display_name']}\n"
                f"Reason: {auth_dlg.reason_text}\n"
                f"Inventory Restocked: {'Yes' if return_stock else 'No'}"
            )
        except Exception as e:
            show_friendly_error(self, "Cancellation Error", e, context="cancel invoice")

    def _view_items(self):
        inv = self._selected()
        if not inv:
            QMessageBox.information(self, "Select Invoice", "Please select an invoice to view details.")
            return
        inv_row = db.fetchone("SELECT * FROM invoices WHERE id=?", (inv["id"],)) or {}
        cust_row = db.fetchone("SELECT * FROM customers WHERE id=?", (inv_row.get("customer_id"),)) if inv_row.get("customer_id") else {}
        items = db.fetchall("""
            SELECT ii.*,
                   COALESCE(p.hsn_code, '') AS hsn_code,
                   COALESCE(c.name, '') AS category_name,
                   COALESCE(c.type, '') AS category_type
            FROM invoice_items ii
            LEFT JOIN products p ON p.id = ii.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE ii.invoice_id = ?
            ORDER BY ii.id ASC
        """, (inv["id"],))

        # Fetch payment allocations + tender breakdown for this invoice
        pay_rows = db.fetchall("""
            SELECT pa.allocated_amount, pa.allocated_amount_paise, pa.receipt_id,
                   pr.receipt_no, pr.receipt_date,
                   pt.tender_type, pt.amount_paise AS tender_paise, pt.reference_no,
                   ct.payment_method AS tx_method, ct.reference_no AS tx_ref
            FROM payment_allocations pa
            LEFT JOIN payment_receipts pr ON pr.id = pa.receipt_id
            LEFT JOIN payment_tenders pt ON pt.receipt_id = pr.id
            LEFT JOIN customer_transactions ct ON ct.id = pa.customer_transaction_id
            WHERE pa.invoice_id = ?
            ORDER BY pa.id ASC, pt.id ASC
        """, (inv["id"],))

        dlg = QDialog(self)
        dlg.setWindowTitle(f"Invoice Details — #{inv['invoice_no']}")
        dlg.resize(880, 690)
        dlg.setStyleSheet("QDialog { background-color: #F8FAFC; }")
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(12)

        # 1. Top Title & Status Banner
        top_bar = QFrame()
        top_bar.setObjectName("invDetTopBar")
        top_bar.setStyleSheet(
            "QFrame#invDetTopBar { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(16, 10, 16, 10)
        tb_lay.setSpacing(12)

        inv_ic = QLabel()
        inv_ic.setStyleSheet("border: none; background: transparent;")
        inv_ic.setPixmap(icons.get_pixmap("receipt", "#047857", 20))
        tb_lay.addWidget(inv_ic)

        title_lbl = QLabel(f"Invoice #{inv_row.get('invoice_no', inv['invoice_no'])}")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        tb_lay.addWidget(title_lbl)

        dt_str = str(inv_row.get("created_at") or "—")[:16]
        date_pill = QLabel(f"Date: {dt_str}")
        date_pill.setStyleSheet(
            "background-color: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 3px 10px; font-size: 11.5px; font-weight: 700;"
        )
        tb_lay.addWidget(date_pill)
        tb_lay.addStretch()

        status_txt = str(inv_row.get("status") or "Paid")
        st_lower = status_txt.lower()
        if st_lower == "paid":
            st_bg, st_fg, st_bd = "#ECFDF5", "#047857", "#A7F3D0"
        elif st_lower == "partial":
            st_bg, st_fg, st_bd = "#FEF3C7", "#B45309", "#FDE68A"
        elif st_lower in ("cancelled", "unpaid"):
            st_bg, st_fg, st_bd = "#FEF2F2", "#DC2626", "#FECACA"
        else:
            st_bg, st_fg, st_bd = "#F1F5F9", "#334155", "#CBD5E1"
        st_pill = QLabel(status_txt.upper())
        st_pill.setStyleSheet(
            f"background-color: {st_bg}; color: {st_fg}; border: 1px solid {st_bd}; "
            "border-radius: 6px; padding: 4px 12px; font-size: 11.5px; font-weight: 800;"
        )
        tb_lay.addWidget(st_pill)
        outer.addWidget(top_bar)

        # 2. Customer & Payment Breakdown Cards (side by side)
        info_row = QHBoxLayout()
        info_row.setSpacing(12)

        cust_box = QFrame()
        cust_box.setObjectName("invDetCustCard")
        cust_box.setStyleSheet(
            "QFrame#invDetCustCard { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        cl = QVBoxLayout(cust_box)
        cl.setContentsMargins(14, 11, 14, 11)
        cl.setSpacing(4)
        c_hdr = QLabel("CUSTOMER & DELIVERY DETAILS")
        c_hdr.setStyleSheet("font-size: 10.5px; font-weight: 800; letter-spacing: 0.6px; color: #334155; border: none; background: transparent;")
        cl.addWidget(c_hdr)

        cname = cust_row.get("name") or "Walk-in Customer"
        cphone = cust_row.get("phone") or "—"
        cemail = cust_row.get("email") or ""
        caddr = ", ".join(p for p in [cust_row.get("address"), cust_row.get("state")] if p)
        cgstin = cust_row.get("gstin") or ""

        c_lines = [f"<b>Customer:</b> {cname} &nbsp;({cphone})"]
        if cemail:
            c_lines.append(f"<b>Email:</b> {cemail}")
        if caddr:
            c_lines.append(f"<b>Address:</b> {caddr}")
        if cgstin:
            c_lines.append(f"<b>GSTIN:</b> {cgstin}")
        deliv = inv_row.get("delivery_status") or "DELIVERED"
        rto_st = inv_row.get("rto_status") or ""
        reg_no = inv_row.get("reg_number") or ""
        extra_meta = f"<b>Delivery:</b> {deliv.replace('_', ' ').title()}"
        if reg_no:
            extra_meta += f" &nbsp;|&nbsp; <b>Reg No:</b> {reg_no}"
        elif rto_st and inv_row.get("chassis_no"):
            extra_meta += f" &nbsp;|&nbsp; <b>RTO:</b> {rto_st.replace('_', ' ').title()}"
        c_lines.append(extra_meta)

        c_lbl = QLabel("<br/>".join(c_lines))
        c_lbl.setWordWrap(True)
        c_lbl.setStyleSheet("font-size: 12px; color: #0F172A; line-height: 1.35; border: none; background: transparent;")
        cl.addWidget(c_lbl)
        cl.addStretch()
        info_row.addWidget(cust_box, 1)

        pay_box = QFrame()
        pay_box.setObjectName("invDetPayCard")
        pay_box.setStyleSheet(
            "QFrame#invDetPayCard { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        pl = QVBoxLayout(pay_box)
        pl.setContentsMargins(14, 11, 14, 11)
        pl.setSpacing(4)
        p_hdr = QLabel("PAYMENT & SETTLEMENT BREAKDOWN")
        p_hdr.setStyleSheet("font-size: 10.5px; font-weight: 800; letter-spacing: 0.6px; color: #334155; border: none; background: transparent;")
        pl.addWidget(p_hdr)

        tot_amt = float(inv_row.get("total") or 0.0)
        paid_amt = float(inv_row.get("paid_amount") or 0.0)
        due_amt = max(0.0, round(tot_amt - paid_amt, 2))
        pm_txt = inv_row.get("payment_method") or "Cash"

        p_lines = [
            f"<b>Payment Mode:</b> {pm_txt}",
            f"<b>Amount Paid:</b> <font color='#047857'>₹ {paid_amt:,.2f}</font> &nbsp;|&nbsp; "
            f"<b>Balance Due:</b> <font color='{'#DC2626' if due_amt > 0 else '#047857'}'>₹ {due_amt:,.2f}</font>",
        ]

        # Build crisp tender/receipt list
        tender_parts = []
        seen_tenders = set()
        for pr in pay_rows:
            if pr.get("tender_type"):
                tkey = (pr.get("receipt_no"), pr.get("tender_type"), pr.get("tender_paise"), pr.get("reference_no"))
                if tkey in seen_tenders:
                    continue
                seen_tenders.add(tkey)
                t_amt = float(pr.get("tender_paise") or 0) / 100.0
                t_lbl = str(pr["tender_type"]).replace("_", " ").title()
                ref_s = f" (Ref: {pr['reference_no']})" if pr.get("reference_no") else ""
                rcp_s = f"[{pr['receipt_no']}] " if pr.get("receipt_no") else ""
                tender_parts.append(f"{rcp_s}{t_lbl}: <b>₹ {t_amt:,.2f}</b>{ref_s}")
            elif pr.get("tx_method"):
                a_amt = float(pr.get("allocated_amount") or (float(pr.get("allocated_amount_paise") or 0) / 100.0))
                ref_s = f" (Ref: {pr['tx_ref']})" if pr.get("tx_ref") else ""
                tender_parts.append(f"{pr['tx_method']}: <b>₹ {a_amt:,.2f}</b>{ref_s}")
        if tender_parts:
            p_lines.append("<b>Receipts:</b> " + " &nbsp;•&nbsp; ".join(tender_parts))
        elif inv_row.get("financer_name"):
            p_lines.append(f"<b>Financer:</b> {inv_row['financer_name']} ({inv_row.get('loan_app_no') or '—'})")

        p_lbl = QLabel("<br/>".join(p_lines))
        p_lbl.setWordWrap(True)
        p_lbl.setStyleSheet("font-size: 12px; color: #0F172A; line-height: 1.35; border: none; background: transparent;")
        pl.addWidget(p_lbl)
        pl.addStretch()
        info_row.addWidget(pay_box, 1)

        outer.addLayout(info_row)

        # 3. EV Technical & Finance Details Box (if available)
        has_ev = any(inv_row.get(k) for k in ["chassis_no", "motor_no", "battery_serial", "charger_serial", "color", "key_no"])
        if has_ev:
            ev_box = QFrame()
            ev_box.setObjectName("invDetEvBox")
            ev_box.setStyleSheet(
                "QFrame#invDetEvBox { background-color: #ECFDF5; border: 1.5px solid #A7F3D0; border-radius: 10px; }"
            )
            ev_lay = QVBoxLayout(ev_box)
            ev_lay.setContentsMargins(14, 10, 14, 10)
            ev_lay.setSpacing(5)
            ev_title = QLabel("VEHICLE IDENTIFICATION (RTO & WARRANTY)")
            ev_title.setStyleSheet("font-size: 10.5px; font-weight: 800; color: #065F46; letter-spacing: 0.6px; border: none; background: transparent;")
            ev_lay.addWidget(ev_title)

            ev_info_row = QHBoxLayout()
            ev_info_row.setSpacing(16)
            col1 = QLabel(f"<b>VIN / Chassis:</b> {inv_row.get('chassis_no') or '—'}<br/><b>Motor No:</b> {inv_row.get('motor_no') or '—'}")
            col2 = QLabel(f"<b>Battery Serial:</b> {inv_row.get('battery_serial') or '—'}<br/><b>Charger Serial:</b> {inv_row.get('charger_serial') or '—'}")
            col3 = QLabel(f"<b>Color:</b> {inv_row.get('color') or '—'}<br/><b>Key No:</b> {inv_row.get('key_no') or '—'}")
            for ev_l in (col1, col2, col3):
                ev_l.setStyleSheet("font-size: 12px; color: #0F172A; border: none; background: transparent;")
                ev_info_row.addWidget(ev_l, 1)
            ev_lay.addLayout(ev_info_row)
            outer.addWidget(ev_box)

        # 4. Line Items Table (Fixed widths on Price & Total so amounts NEVER clip to ₹ ...)
        tbl = QTableWidget(len(items), 7)
        tbl.setHorizontalHeaderLabels(["#", "Product / Category", "HSN", "VIN / Serial #", "Qty", "Unit Price (₹)", "Total (₹)"])
        tbl.setShowGrid(False)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(44)
        tbl.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF; alternate-background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1; border-radius: 10px; font-size: 12.5px;
            }
            QTableWidget::item {
                padding: 4px 8px; border-bottom: 1px solid #E2E8F0; color: #0F172A; font-weight: 600;
            }
            QHeaderView::section {
                background: #F1F5F9; color: #334155; font-size: 11px; font-weight: 800;
                border: none; border-bottom: 1.5px solid #CBD5E1; padding: 8px 8px;
            }
        """)
        for c_idx, c_align in [
            (0, Qt.AlignmentFlag.AlignCenter),
            (1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            (2, Qt.AlignmentFlag.AlignCenter),
            (3, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            (4, Qt.AlignmentFlag.AlignCenter),
            (5, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (6, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        ]:
            hi = tbl.horizontalHeaderItem(c_idx)
            if hi is not None:
                hi.setTextAlignment(c_align)

        th = tbl.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(0, 36)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(2, 96)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(4, 58)
        th.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(5, 128)
        th.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        tbl.setColumnWidth(6, 134)

        for r, it in enumerate(items):
            it_idx = QTableWidgetItem(str(r + 1))
            it_idx.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(r, 0, it_idx)

            prod_w = QWidget()
            prod_w.setStyleSheet("background: transparent; border: none;")
            pw_l = QVBoxLayout(prod_w)
            pw_l.setContentsMargins(6, 3, 6, 3)
            pw_l.setSpacing(1)
            pn_lbl = QLabel(it["product_name"])
            pn_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
            cat_txt = it.get("category_name") or "EV Item"
            sub_lbl = QLabel(cat_txt)
            sub_lbl.setStyleSheet("font-size: 10.5px; color: #64748B; border: none; background: transparent;")
            pw_l.addWidget(pn_lbl)
            pw_l.addWidget(sub_lbl)
            tbl.setCellWidget(r, 1, prod_w)

            hsn_it = QTableWidgetItem(it.get("hsn_code") or "—")
            hsn_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(r, 2, hsn_it)

            serial_val = (it.get("serial_no") or "").strip()
            if not serial_val and r == 0 and inv_row.get("chassis_no"):
                serial_val = str(inv_row["chassis_no"]).strip()
            ser_it = QTableWidgetItem(serial_val or "—")
            ser_it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            tbl.setItem(r, 3, ser_it)

            qty_num = it.get("qty") or 0
            qty_str = str(int(qty_num)) if float(qty_num).is_integer() else f"{qty_num:g}"
            qty_it = QTableWidgetItem(qty_str)
            qty_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(r, 4, qty_it)

            price_it = QTableWidgetItem(f"₹ {float(it.get('unit_price') or 0):,.2f}")
            price_it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl.setItem(r, 5, price_it)

            tot_cell = QLabel(f"₹ {float(it.get('total') or 0):,.2f}")
            tot_cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tot_cell.setStyleSheet(
                "font-size: 12.5px; font-weight: 800; color: #047857; padding: 0 10px 0 4px; "
                "border: none; background: transparent;"
            )
            tbl.setCellWidget(r, 6, tot_cell)

        outer.addWidget(tbl, 1)

        # 5. On-Road Pricing Breakdown Row (if applicable)
        if inv_row.get("is_on_road"):
            onr_box = QFrame()
            onr_box.setObjectName("invDetOnrBox")
            onr_box.setStyleSheet(
                "QFrame#invDetOnrBox { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 8px; }"
            )
            onr_l = QHBoxLayout(onr_box)
            onr_l.setContentsMargins(14, 8, 14, 8)
            for lbl_html in [
                f"<b>RTO / Road Tax:</b> ₹ {float(inv_row.get('rto_charges') or 0):,.2f}",
                f"<b>Insurance:</b> ₹ {float(inv_row.get('insurance_charges') or 0):,.2f}",
                f"<b>RSA / Warranty:</b> ₹ {float(inv_row.get('rsa_warranty_charges') or 0):,.2f}",
                f"<b>Accessories:</b> ₹ {float(inv_row.get('accessories_charges') or 0):,.2f}",
                f"<b>EV Subsidy:</b> -₹ {float(inv_row.get('subsidy_discount') or 0):,.2f}",
            ]:
                ol = QLabel(lbl_html)
                ol.setStyleSheet("font-size: 11.5px; color: #0F172A; border: none; background: transparent;")
                onr_l.addWidget(ol)
            outer.addWidget(onr_box)

        # 6. Financial Summary Card + Grand Total Banner
        sum_card = QFrame()
        sum_card.setObjectName("invDetSumCard")
        sum_card.setStyleSheet(
            "QFrame#invDetSumCard { background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 10px; }"
        )
        sc_lay = QVBoxLayout(sum_card)
        sc_lay.setContentsMargins(14, 10, 14, 10)
        sc_lay.setSpacing(8)

        sub_amt = float(inv_row.get("subtotal") or 0.0)
        disc_amt = float(inv_row.get("discount") or 0.0)
        taxable_amt = max(0.0, sub_amt - disc_amt)
        tax_rate = float(inv_row.get("tax_rate") or 0.0)
        tax_amt = float(inv_row.get("tax_amount") or 0.0)
        half_rate = tax_rate / 2.0

        sum_grid = QGridLayout()
        sum_grid.setHorizontalSpacing(24)
        sum_grid.setVerticalSpacing(4)
        sum_grid.setColumnStretch(1, 1)
        sum_grid.setColumnStretch(3, 1)

        s_lbl_qss = "font-size: 12px; font-weight: 600; color: #475569; border: none; background: transparent;"
        s_val_qss = "font-size: 12.5px; font-weight: 700; color: #0F172A; border: none; background: transparent;"

        for row_i, (l_txt, r_val, l2_txt, r2_val) in enumerate([
            ("Items", str(len(items)), f"CGST ({half_rate:g}%)", f"₹ {tax_amt / 2.0:,.2f}"),
            ("Subtotal", f"₹ {sub_amt:,.2f}", f"SGST ({half_rate:g}%)", f"₹ {tax_amt / 2.0:,.2f}"),
            ("Discount (-)", f"₹ {disc_amt:,.2f}", f"Total Tax ({tax_rate:g}%)", f"₹ {tax_amt:,.2f}"),
            ("Taxable Value", f"₹ {taxable_amt:,.2f}", "Paid / Balance", f"₹ {paid_amt:,.2f} / ₹ {due_amt:,.2f}"),
        ]):
            la = QLabel(l_txt)
            la.setStyleSheet(s_lbl_qss)
            va = QLabel(r_val)
            va.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            va.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #D97706; border: none; background: transparent;" if "Discount" in l_txt else s_val_qss)
            lb = QLabel(l2_txt)
            lb.setStyleSheet(s_lbl_qss)
            vb = QLabel(r2_val)
            vb.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            vb.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #047857; border: none; background: transparent;" if "Total Tax" in l2_txt else s_val_qss)
            sum_grid.addWidget(la, row_i, 0)
            sum_grid.addWidget(va, row_i, 1)
            sum_grid.addWidget(lb, row_i, 2)
            sum_grid.addWidget(vb, row_i, 3)

        sc_lay.addLayout(sum_grid)

        gt_banner = QFrame()
        gt_banner.setObjectName("invDetGrandTotal")
        gt_banner.setFixedHeight(44)
        gt_banner.setStyleSheet(
            "QFrame#invDetGrandTotal { background-color: #064E3B; border-radius: 8px; }"
        )
        gt_lay = QHBoxLayout(gt_banner)
        gt_lay.setContentsMargins(16, 0, 16, 0)
        gt_t = QLabel("GRAND TOTAL")
        gt_t.setStyleSheet("font-size: 12.5px; font-weight: 800; letter-spacing: 0.7px; color: #A7F3D0; border: none; background: transparent;")
        gt_v = QLabel(f"₹ {tot_amt:,.2f}")
        gt_v.setStyleSheet("font-size: 20px; font-weight: 900; color: #FFFFFF; border: none; background: transparent;")
        gt_lay.addWidget(gt_t)
        gt_lay.addStretch()
        gt_lay.addWidget(gt_v)
        sc_lay.addWidget(gt_banner)

        outer.addWidget(sum_card)

        if inv_row.get("notes"):
            notes_lbl = QLabel(f"<b>Notes:</b> {inv_row['notes']}")
            notes_lbl.setWordWrap(True)
            notes_lbl.setStyleSheet(
                "background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; "
                "padding: 6px 10px; font-size: 11.5px; color: #334155;"
            )
            outer.addWidget(notes_lbl)

        # 7. Action Buttons
        foot = QHBoxLayout()
        foot.setSpacing(10)

        print_btn = QPushButton(" A4 Invoice PDF")
        print_btn.setIcon(icons.get_icon("printer", "#FFFFFF", "#FFFFFF", 15))
        print_btn.setIconSize(QSize(15, 15))
        print_btn.setFixedHeight(38)
        print_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        print_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563EB; color: #FFFFFF; border: none;
                padding: 8px 18px; border-radius: 7px; font-weight: 700; min-height: 0;
            }
            QPushButton:hover { background-color: #1D4ED8; color: #FFFFFF; }
        """)
        print_btn.clicked.connect(lambda: (dlg.accept(), self._export_pdf()))
        foot.addWidget(print_btn)

        thermal_btn = QPushButton(" 80mm Thermal Slip")
        thermal_btn.setIcon(icons.get_icon("receipt", "#FFFFFF", "#FFFFFF", 15))
        thermal_btn.setIconSize(QSize(15, 15))
        thermal_btn.setFixedHeight(38)
        thermal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        thermal_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                padding: 8px 18px; border-radius: 7px; font-weight: 700; min-height: 0;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        thermal_btn.clicked.connect(lambda: (dlg.accept(), self._export_thermal_slip()))
        foot.addWidget(thermal_btn)

        if has_ev and inv_row.get("chassis_no"):
            veh_btn = QPushButton(" Vehicle Profile && History")
            veh_btn.setIcon(icons.get_icon("scooter", "#FFFFFF", "#FFFFFF", 15))
            veh_btn.setIconSize(QSize(15, 15))
            veh_btn.setFixedHeight(38)
            veh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            veh_btn.setStyleSheet("""
                QPushButton {
                    background-color: #0F172A; color: #FFFFFF; border: none;
                    padding: 8px 18px; border-radius: 7px; font-weight: 700; min-height: 0;
                }
                QPushButton:hover { background-color: #1E293B; }
            """)
            vin_val = inv_row["chassis_no"]
            veh_btn.clicked.connect(lambda _, ch=vin_val: self._open_vehicle_profile_by_vin(ch))
            foot.addWidget(veh_btn)

        foot.addStretch()
        close_btn = QPushButton(" Close")
        close_btn.setIcon(icons.get_icon("close", "#334155", "#0F172A", 12))
        close_btn.setIconSize(QSize(12, 12))
        close_btn.setFixedHeight(38)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #334155; border: 1.5px solid #94A3B8;
                padding: 8px 18px; border-radius: 7px; font-weight: 700; min-height: 0;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        close_btn.clicked.connect(dlg.accept)
        foot.addWidget(close_btn)
        outer.addLayout(foot)

        dlg.exec()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
