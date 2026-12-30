"""
pages/customers.py — Customer Records page  (redesigned)
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QTextEdit, QMessageBox, QFrame
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QColor
import database as db
import icons
from animations import show_toast
from credit_note_dialog import CustomerRefundDialog


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(130)
    lbl.setStyleSheet(
        "font-size: 10px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.8px; border: none; background: transparent;"
    )
    return lbl


class CustomerDialog(QDialog):
    def __init__(self, parent=None, customer: dict = None):
        super().__init__(parent)
        self._customer = customer
        self.setWindowTitle("Add Customer" if not customer else "Edit Customer")
        self.setMinimumWidth(500)
        self.setModal(True)
        self._build()
        if customer:
            self._populate(customer)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        hdr = QWidget()
        hdr.setStyleSheet("background: #F9FAFB; border-bottom: 1px solid #E5E7EB;")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(24, 18, 24, 18)
        t = QLabel("Add Customer" if not self._customer else "Edit Customer")
        t.setStyleSheet(
            "font-size: 15px; font-weight: 600; color: #111827; "
            "border: none; background: transparent;"
        )
        hl.addWidget(t)
        root.addWidget(hdr)

        # Form
        body = QWidget()
        body.setStyleSheet("background: white;")
        form = QFormLayout(body)
        form.setContentsMargins(24, 20, 24, 20)
        form.setSpacing(14)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.name_edit  = QLineEdit(); self.name_edit.setPlaceholderText("Full name")
        self.phone_edit = QLineEdit(); self.phone_edit.setPlaceholderText("+91 XXXXXXXXXX")
        self.email_edit = QLineEdit(); self.email_edit.setPlaceholderText("email@example.com")
        self.addr_edit  = QTextEdit(); self.addr_edit.setMaximumHeight(80)
        self.addr_edit.setPlaceholderText("Address")
        self.gstin_edit   = QLineEdit(); self.gstin_edit.setPlaceholderText("22AAAAA0000A1Z5 / Tax ID  (optional)")
        self.gstin_edit.setMaxLength(32)
        self.aadhaar_edit = QLineEdit(); self.aadhaar_edit.setPlaceholderText("XXXX XXXX XXXX  (optional)")
        self.aadhaar_edit.setMaxLength(14)
        self.pan_edit     = QLineEdit(); self.pan_edit.setPlaceholderText("AAAAA0000A  (optional)")
        self.pan_edit.setMaxLength(10)

        field_style = (
            "border: 1px solid #CBD5E1; border-radius: 6px; padding: 7px 12px;"
            "font-size: 13px; color: #0F172A; background-color: #F8FAFC;"
        )
        for w in [self.name_edit, self.phone_edit, self.email_edit,
                  self.gstin_edit, self.aadhaar_edit, self.pan_edit]:
            w.setStyleSheet(field_style)
            w.setFixedHeight(36)
        self.addr_edit.setStyleSheet(field_style)

        form.addRow(_field_label("FULL NAME *"), self.name_edit)
        form.addRow(_field_label("PHONE"),       self.phone_edit)
        form.addRow(_field_label("EMAIL"),       self.email_edit)
        form.addRow(_field_label("ADDRESS"),     self.addr_edit)

        # ── GST / KYC section separator ──────────────────────────────────
        sep_lbl = QLabel("GST / KYC Details  (optional — required for B2B tax invoices)")
        sep_lbl.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #94A3B8; "
            "letter-spacing: 0.8px; border: none; background: transparent; margin-top: 4px;"
        )
        form.addRow(sep_lbl)
        form.addRow(_field_label("GSTIN"),       self.gstin_edit)
        form.addRow(_field_label("AADHAAR NO."), self.aadhaar_edit)
        form.addRow(_field_label("PAN NO."),     self.pan_edit)
        root.addWidget(body)

        # Footer
        footer = QFrame()
        footer.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(24, 14, 24, 14)
        fl.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #1E293B;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                padding: 8px 18px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(" Save Customer")
        save_btn.setIcon(icons.get_icon("save", "#FFFFFF", "#FFFFFF", 15))
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                font-weight: 700;
                padding: 8px 22px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        save_btn.clicked.connect(self._save)

        fl.addStretch()
        fl.addWidget(cancel_btn)
        fl.addWidget(save_btn)
        root.addWidget(footer)

    def _populate(self, c):
        self.name_edit.setText(c.get("name", "") or "")
        self.phone_edit.setText(c.get("phone", "") or "")
        self.email_edit.setText(c.get("email", "") or "")
        self.addr_edit.setPlainText(c.get("address", "") or "")
        self.gstin_edit.setText(c.get("gstin", "") or "")
        self.aadhaar_edit.setText(c.get("aadhaar_no", "") or "")
        self.pan_edit.setText(c.get("pan_no", "") or "")

    def _save(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Required", "Name is required.")
            return
        gstin = self.gstin_edit.text().strip().upper()
        data = {
            "name":       name,
            "phone":      self.phone_edit.text().strip() or None,
            "email":      self.email_edit.text().strip() or None,
            "address":    self.addr_edit.toPlainText().strip() or None,
            "gstin":      gstin or None,
            "aadhaar_no": self.aadhaar_edit.text().strip() or None,
            "pan_no":     self.pan_edit.text().strip().upper() or None,
        }
        if self._customer:
            db.execute(
                """UPDATE customers
                   SET name=:name, phone=:phone, email=:email, address=:address,
                       gstin=:gstin, aadhaar_no=:aadhaar_no, pan_no=:pan_no
                   WHERE id=:id""",
                {**data, "id": self._customer["id"]}
            )
        else:
            db.execute(
                """INSERT INTO customers (name, phone, email, address, gstin, aadhaar_no, pan_no)
                   VALUES (:name, :phone, :email, :address, :gstin, :aadhaar_no, :pan_no)""",
                data
            )
        self.accept()


class CustomersPage(QWidget):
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
        title = QLabel("Customer Directory & Accounts")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self._subtitle_lbl = QLabel("Showroom buyer registry, tax profiles & purchase histories")
        self._subtitle_lbl.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(self._subtitle_lbl)
        tb.addLayout(title_box)

        tb.addStretch()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search customer name or phone…")
        self.search_edit.setFixedWidth(240)
        self.search_edit.textChanged.connect(self._refresh)
        tb.addWidget(self.search_edit)

        add_btn = QPushButton(" Add Customer")
        add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: 1px solid #059669;
                font-size: 13px;
                font-weight: 700;
                padding: 8px 18px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_btn.clicked.connect(self._add)
        tb.addWidget(add_btn)
        root.addWidget(toolbar)

        # ── KPI Cards Row ─────────────────────────────────────────────────────
        kpi_row = QWidget()
        kpi_row.setStyleSheet("background-color: #F8FAFC;")
        kl = QHBoxLayout(kpi_row)
        kl.setContentsMargins(28, 14, 28, 8)
        kl.setSpacing(16)

        self._kpi_count = self._make_kpi("REGISTERED BUYERS", "0", "Directory database", "#2563EB", "customers")
        self._kpi_spent = self._make_kpi("TOTAL PURCHASES (ALL TIME)", "₹ 0.00", "Showroom retail billing", "#059669", "rupee")
        self._kpi_active = self._make_kpi("INVOICED ACCOUNTS", "0", "Repeat & active customers", "#7C3AED", "file_text")

        kl.addWidget(self._kpi_count)
        kl.addWidget(self._kpi_spent)
        kl.addWidget(self._kpi_active)
        root.addWidget(kpi_row)

        # Table
        wrap = QWidget()
        wrap.setStyleSheet("background: #F8FAFC;")
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(28, 10, 28, 0)

        self._tbl = QTableWidget()
        self._tbl.setColumnCount(7)
        self._tbl.setHorizontalHeaderLabels(
            ["ID", "Customer Name", "Phone", "Email", "Vehicles Owned", "Address", "Total Spent (₹)"]
        )
        hdr = self._tbl.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for col, w in [(0, 50), (2, 130), (4, 142), (5, 160), (6, 135)]:
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self._tbl.setColumnWidth(col, max(w, hdr.sectionSizeHint(col) + 10))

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
        self._tbl.doubleClicked.connect(self._edit)
        wl.addWidget(self._tbl)
        root.addWidget(wrap, 1)

        # Action bar
        ab = QWidget()
        ab.setStyleSheet("background: white; border-top: 1px solid #E5E7EB;")
        abl = QHBoxLayout(ab)
        abl.setContentsMargins(28, 10, 28, 10)
        abl.setSpacing(8)

        self._count_lbl = QLabel()
        self._count_lbl.setStyleSheet(
            "font-size: 12px; color: #9CA3AF; border: none; background: transparent;"
        )
        abl.addWidget(self._count_lbl)
        abl.addStretch()

        for label, icon_name, slot, bg, fg, border, hbg, hfg in [
            ("Vehicles (After-Sales)", "scooter",  self._view_customer_vehicles, "#ECFDF5", "#059669", "#A7F3D0", "#D1FAE5", "#047857"),
            ("Purchase History",      "invoices", self._history,                "#FFFFFF", "#2563EB", "#BFDBFE", "#EFF6FF", "#1D4ED8"),
            ("Disburse Refund",       "wallet",   self._disburse_refund,        "#F8FAFC", "#475569", "#CBD5E1", "#F1F5F9", "#0F172A"),
            ("Edit Customer",         "edit",     self._edit,                   "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9", "#0F172A"),
            ("Delete",                "trash",    self._delete,                 "#FEE2E2", "#DC2626", "#FECACA", "#FCA5A5", "#991B1B"),
        ]:
            btn = QPushButton(f" {label}")
            btn.setIcon(icons.get_icon(icon_name, fg, hfg, 14))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg};
                    color: {fg};
                    border: 1px solid {border};
                    font-size: 12px;
                    font-weight: 700;
                    padding: 7px 10px;
                    border-radius: 6px;
                }}
                QPushButton:hover {{
                    background-color: {hbg};
                    color: {hfg};
                }}
            """)
            btn.setMinimumWidth(btn.sizeHint().width())
            btn.clicked.connect(slot)
            abl.addWidget(btn)

        root.addWidget(ab)

    def _make_kpi(self, title: str, val: str, sub: str, accent: str, icon_name: str) -> QFrame:
        card = QFrame()
        card.setFixedHeight(82)
        card.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-left: 4px solid {accent};
                border-radius: 8px;
            }}
        """)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)

        tr = QHBoxLayout()
        lbl = QLabel(title.upper())
        lbl.setStyleSheet("font-size: 9.5px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")
        tr.addWidget(lbl)
        tr.addStretch()
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, accent, 14))
        ic.setStyleSheet("border: none; background: transparent;")
        tr.addWidget(ic)
        lay.addLayout(tr)

        v = QLabel(val)
        v.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {accent}; border: none; background: transparent;")
        card._val_lbl = v
        lay.addWidget(v)

        s = QLabel(sub)
        s.setStyleSheet("font-size: 10.5px; color: #94A3B8; border: none; background: transparent;")
        card._sub_lbl = s
        lay.addWidget(s)

        return card

    def _refresh(self):
        q = self.search_edit.text().strip()
        sql = """SELECT c.id, c.name, c.phone, c.email, c.address,
                        COALESCE(SUM(i.total), 0) as total_purchases,
                        (SELECT COUNT(*) FROM customer_vehicles WHERE customer_id=c.id) as vehicle_count
                 FROM customers c LEFT JOIN invoices i ON i.customer_id=c.id
                 WHERE COALESCE(c.is_archived, 0) = 0"""
        params = []
        if q:
            sql += " AND (c.name LIKE ? OR c.phone LIKE ?)"
            params += [f"%{q}%", f"%{q}%"]
        sql += " GROUP BY c.id ORDER BY c.id DESC"

        rows = db.fetchall(sql, params)
        self._data = rows
        self._tbl.setRowCount(len(rows))

        total_spent = sum(float(r["total_purchases"] or 0) for r in rows)
        active_buyers = sum(1 for r in rows if float(r["total_purchases"] or 0) > 0)
        self._kpi_count._val_lbl.setText(f"{len(rows)} Buyers")
        self._kpi_spent._val_lbl.setText(f"₹ {total_spent:,.2f}")
        self._kpi_active._val_lbl.setText(f"{active_buyers} Invoiced")

        self._subtitle_lbl.setText(f"Showroom buyer registry, tax profiles & purchase history · {len(rows)} registered buyer(s)")
        self._count_lbl.setText(f"{len(rows)} customer(s) found · Total purchases: ₹ {total_spent:,.2f}")

        for r, row in enumerate(rows):
            tot = float(row["total_purchases"] or 0.0)
            tot_str = f"₹ {tot:,.2f}" if tot > 0 else "₹ 0.00"
            v_cnt = int(row.get("vehicle_count", 0) or 0)
            veh_disp = f"{v_cnt} Vehicle(s)" if v_cnt > 0 else "—"

            vals = [
                str(row["id"]), row["name"], row["phone"] or "—",
                row["email"] or "—", veh_disp, row["address"] or "—",
                tot_str
            ]
            align_r = {6}
            for c, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignVCenter |
                         (Qt.AlignmentFlag.AlignRight if c in align_r
                          else Qt.AlignmentFlag.AlignCenter if c in (0, 4)
                          else Qt.AlignmentFlag.AlignLeft))
                item = QTableWidgetItem(v)
                item.setTextAlignment(align)
                if c == 0:
                    item.setForeground(QColor("#9CA3AF"))
                elif c == 1:
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                    item.setForeground(QColor("#0F172A"))
                elif c == 4 and v_cnt > 0:
                    item.setForeground(QColor("#059669"))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                elif c == 6 and tot > 0:
                    item.setForeground(QColor("#059669"))
                    f = item.font()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                self._tbl.setItem(r, c, item)

    def _selected(self):
        r = self._tbl.currentRow()
        return self._data[r] if 0 <= r < len(self._data) else None

    def _view_customer_vehicles(self):
        c = self._selected()
        if not c:
            QMessageBox.information(self, "Select Customer", "Please select a customer to view their registered vehicle profiles.")
            return
        from vehicle_profile_dialog import CustomerVehiclesDialog
        dlg = CustomerVehiclesDialog(c["id"], self)
        dlg.exec()
        self._refresh()

    def _add(self):
        if CustomerDialog(self).exec():
            self._refresh()

    def _edit(self):
        c = self._selected()
        if not c:
            QMessageBox.information(self, "Select", "Please select a customer.")
            return
        full = db.fetchone("SELECT * FROM customers WHERE id=?", (c["id"],))
        if CustomerDialog(self, dict(full)).exec():
            self._refresh()

    def _delete(self):
        c = self._selected()
        if not c:
            QMessageBox.information(self, "Select", "Please select a customer.")
            return
        can_del, reason = db.can_delete_customer(c["id"])
        if not can_del:
            reply = QMessageBox.question(
                self, "Cannot Delete Customer",
                f"{reason}\n\nWould you like to ARCHIVE customer '{c['name']}' instead?\n"
                f"Archiving preserves all historical accounting and audit records.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                db.archive_customer(c["id"])
                self._refresh()
                QMessageBox.information(self, "Archived", f"Customer '{c['name']}' has been archived.")
            return

        if QMessageBox.question(
            self, "Delete Customer",
            f"Are you sure you want to permanently delete customer '{c['name']}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            db.execute("DELETE FROM customers WHERE id=?", (c["id"],))
            self._refresh()

    def _disburse_refund(self):
        c = self._selected()
        if not c:
            QMessageBox.information(self, "Select Customer", "Please select a customer to disburse a refund.")
            return

        summary = db.get_customer_financial_summary(c["id"])
        adv_p = summary.get("advance_credit_paise", 0)
        if adv_p <= 0:
            QMessageBox.information(
                self, "No Eligible Credit",
                f"Customer '{c['name']}' has no eligible credit or advance balance available for refund disbursement."
            )
            return

        dlg = CustomerRefundDialog(c["id"], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh()

    def _history(self):
        c = self._selected()
        if not c:
            QMessageBox.information(self, "Select", "Please select a customer.")
            return
        invs = db.fetchall(
            "SELECT invoice_no, created_at, total, status FROM invoices "
            "WHERE customer_id=? ORDER BY id DESC",
            (c["id"],)
        )
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Purchase History — {c['name']}")
        dlg.setMinimumWidth(560)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(14)

        info = QLabel(f"Customer: {c['name']}  ·  {len(invs)} invoice(s)")
        info.setStyleSheet("font-weight: 600; font-size: 13px; color: #111827; border: none;")
        lay.addWidget(info)

        tbl = QTableWidget(len(invs), 4)
        tbl.setHorizontalHeaderLabels(["Invoice #", "Date", "Total (₹)", "Status"])
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setShowGrid(False)
        tbl.verticalHeader().setVisible(False)
        status_colors = {"Paid": "#16A34A", "Partial": "#D97706", "Unpaid": "#DC2626"}
        for r, inv in enumerate(invs):
            for col, v in enumerate([
                inv["invoice_no"], inv["created_at"][:10],
                f"₹ {inv['total']:,.2f}", inv["status"]
            ]):
                item = QTableWidgetItem(v)
                if col == 3:
                    item.setForeground(QColor(status_colors.get(v, "#6B7280")))
                tbl.setItem(r, col, item)
        lay.addWidget(tbl)

        total_spent = sum(i['total'] for i in invs)
        total_box = QHBoxLayout()
        total_box.addStretch()
        r_ic = QLabel()
        r_ic.setPixmap(icons.get_pixmap("rupee", "#16A34A", 16))
        r_ic.setStyleSheet("border: none; background: transparent;")
        total_box.addWidget(r_ic)
        total_lbl = QLabel(f"Total Lifetime Spent:  ₹ {total_spent:,.2f}")
        total_lbl.setStyleSheet(
            "font-size: 15px; font-weight: 700; color: #16A34A; "
            "padding: 6px 0; border: none;"
        )
        total_box.addWidget(total_lbl)
        lay.addLayout(total_box)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                font-weight: 700;
                padding: 7px 18px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; }
        """)
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
