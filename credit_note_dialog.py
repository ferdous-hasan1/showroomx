"""
credit_note_dialog.py — UI Dialogs for Statutory GST Credit Notes and Customer Refunds.
Enforces mandatory return disposition, supervisor authorization, and refund eligibility caps.
"""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QTableWidget, QTableWidgetItem,
    QHeaderView, QDoubleSpinBox, QComboBox, QTextEdit, QMessageBox
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QColor
import database as db
import icons
import pdf_invoice
import os, subprocess, sys
from auth_dialog import SupervisorAuthDialog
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
        print("Cannot open file:", e)


class CreditNoteDialog(QDialog):
    """
    Statutory GST Credit Note Issuance Dialog.
    Allows line-by-line return selection and mandatory disposition assignment.
    """
    def __init__(self, invoice_id: int, parent=None):
        super().__init__(parent)
        self.invoice_id = invoice_id
        self.invoice = db.fetchone("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
        if not self.invoice:
            raise ValueError(f"Invoice ID {invoice_id} not found.")

        self.customer = db.fetchone("SELECT * FROM customers WHERE id = ?", (self.invoice["customer_id"],)) if self.invoice.get("customer_id") else {}
        self.items = db.fetchall("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,))

        self.setWindowTitle(f"Issue Credit Note — Invoice #{self.invoice['invoice_no']}")
        self.resize(760, 540)
        self.setModal(True)
        self.created_credit_note = None
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
                border-radius: 10px;
            }
            QLabel {
                font-family: "Segoe UI", "Helvetica Neue", Arial;
            }
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                gridline-color: #F1F5F9;
                font-size: 12px;
            }
            QHeaderView::section {
                background-color: #FEF3C7;
                color: #92400E;
                font-weight: 700;
                font-size: 11px;
                border: none;
                border-bottom: 1.5px solid #FDE68A;
                padding: 6px 8px;
            }
            QLineEdit, QTextEdit, QComboBox, QDoubleSpinBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 8px;
                font-size: 12px;
                color: #0F172A;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Header Banner
        hdr_frame = QFrame()
        hdr_frame.setStyleSheet("background-color: #FFFBEB; border: 1px solid #FDE68A; border-radius: 8px; padding: 12px;")
        h_lay = QHBoxLayout(hdr_frame)
        h_lay.setContentsMargins(12, 8, 12, 8)

        left_h = QVBoxLayout()
        left_h.setSpacing(2)
        t_lbl = QLabel(f"Statutory Credit Note for <b>#{self.invoice['invoice_no']}</b>")
        t_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #92400E;")
        c_lbl = QLabel(f"Customer: <b>{self.customer.get('name', 'Walk-in Customer')}</b> | Invoice Date: {self.invoice.get('created_at', '')[:10]}")
        c_lbl.setStyleSheet("font-size: 11px; color: #78350F;")
        left_h.addWidget(t_lbl)
        left_h.addWidget(c_lbl)
        h_lay.addLayout(left_h)
        h_lay.addStretch()

        right_h = QVBoxLayout()
        right_h.setSpacing(2)
        right_h.setAlignment(Qt.AlignmentFlag.AlignRight)
        inv_tot_lbl = QLabel(f"Invoice Total: ₹ {float(self.invoice.get('total') or 0):,.2f}")
        inv_tot_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #92400E;")
        right_h.addWidget(inv_tot_lbl)
        h_lay.addLayout(right_h)
        layout.addWidget(hdr_frame)

        # Items Table
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "Item Description", "Billed Qty", "Return Qty", "Disposition", "Unit Price", "Credit (₹)"
        ])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setRowCount(len(self.items))

        self.row_widgets = []
        for r, it in enumerate(self.items):
            # Item Name
            self.table.setItem(r, 0, QTableWidgetItem(it.get("product_name", "Item")))

            # Billed Qty
            billed_qty = float(it.get("qty", 1))
            self.table.setItem(r, 1, QTableWidgetItem(f"{billed_qty:g}"))

            # Return Qty Spinbox
            qty_spin = QDoubleSpinBox()
            qty_spin.setRange(0.0, billed_qty)
            qty_spin.setValue(0.0)
            qty_spin.setDecimals(1 if billed_qty % 1 != 0 else 0)
            qty_spin.setFixedWidth(70)
            self.table.setCellWidget(r, 2, qty_spin)

            # Disposition Combo
            disp_combo = QComboBox()
            disp_combo.addItem("Restockable (Restock to inventory)", "RESTOCKABLE")
            disp_combo.addItem("Damaged (Do not restock)", "DAMAGED")
            disp_combo.addItem("Inspection Required", "INSPECTION_REQUIRED")
            disp_combo.addItem("Warranty Return (To OEM)", "WARRANTY_RETURN")
            disp_combo.addItem("Allowance / Not Returned", "NOT_PHYSICALLY_RETURNED")
            disp_combo.setFixedWidth(200)
            self.table.setCellWidget(r, 3, disp_combo)

            # Unit Price
            price = float(it.get("unit_price") or 0)
            self.table.setItem(r, 4, QTableWidgetItem(f"₹ {price:,.2f}"))

            # Credit Label
            credit_item = QTableWidgetItem("₹ 0.00")
            credit_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 5, credit_item)

            row_info = {"item": it, "qty_spin": qty_spin, "disp_combo": disp_combo, "price": price}
            qty_spin.valueChanged.connect(lambda _, rw=r: self._update_row_total(rw))
            self.row_widgets.append(row_info)

        layout.addWidget(self.table)

        # Reason & Total Footer
        bot_row = QHBoxLayout()
        bot_row.setSpacing(14)

        reason_box = QVBoxLayout()
        reason_box.setSpacing(4)
        r_lbl = QLabel("MANDATORY REASON FOR CREDIT NOTE *")
        r_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569;")
        self.reason_edit = QLineEdit()
        self.reason_edit.setPlaceholderText("e.g. Returned defective mirror, Goodwill festival allowance...")
        self.reason_edit.setFixedHeight(34)
        reason_box.addWidget(r_lbl)
        reason_box.addWidget(self.reason_edit)
        bot_row.addLayout(reason_box, 2)

        tot_box = QVBoxLayout()
        tot_box.setSpacing(4)
        tot_box.setAlignment(Qt.AlignmentFlag.AlignRight)
        tot_title = QLabel("TOTAL CREDIT AMOUNT")
        tot_title.setStyleSheet("font-size: 11px; font-weight: 700; color: #92400E;")
        self.tot_lbl = QLabel("₹ 0.00")
        self.tot_lbl.setStyleSheet("font-size: 18px; font-weight: 800; color: #B45309;")
        tot_box.addWidget(tot_title)
        tot_box.addWidget(self.tot_lbl)
        bot_row.addLayout(tot_box, 1)

        layout.addLayout(bot_row)

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; padding: 8px 18px;")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.issue_btn = QPushButton("Issue Credit Note (Supervisor Required)")
        self.issue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.issue_btn.setStyleSheet("background-color: #B45309; color: #FFFFFF; border: none; padding: 8px 22px; font-weight: 700;")
        self.issue_btn.clicked.connect(self._issue_credit_note)
        btn_row.addWidget(self.issue_btn)

        layout.addLayout(btn_row)

    def _update_row_total(self, row_idx: int):
        rw = self.row_widgets[row_idx]
        q = rw["qty_spin"].value()
        p = rw["price"]
        tot = q * p
        self.table.item(row_idx, 5).setText(f"₹ {tot:,.2f}")

        grand = sum(r["qty_spin"].value() * r["price"] for r in self.row_widgets)
        self.tot_lbl.setText(f"₹ {grand:,.2f}")

    def _issue_credit_note(self):
        reason = self.reason_edit.text().strip()
        if not reason:
            QMessageBox.warning(self, "Validation", "Please provide a specific reason for this Credit Note.")
            self.reason_edit.setFocus()
            return

        selected_items = []
        for rw in self.row_widgets:
            q = rw["qty_spin"].value()
            if q > 0:
                it = rw["item"]
                disp = rw["disp_combo"].currentData()
                selected_items.append({
                    "product_id": it.get("product_id"),
                    "item_name": it.get("product_name", "Item"),
                    "qty": q,
                    "unit_price": rw["price"],
                    "unit_price_paise": db.rupees_to_paise(rw["price"]),
                    "tax_rate": float(self.invoice.get("tax_rate") or 0),
                    "disposition": disp
                })

        if not selected_items:
            QMessageBox.warning(self, "Validation", "Please specify return quantities for at least one item.")
            return

        # Prompt for supervisor verification
        auth_dlg = SupervisorAuthDialog(
            self,
            title="Supervisor Authorization Required — Issue Credit Note",
            action_description=f"Issue Credit Note for Invoice #{self.invoice['invoice_no']} (Items: {len(selected_items)})"
        )
        if auth_dlg.exec() != QDialog.DialogCode.Accepted or not auth_dlg.authorized_user:
            return

        try:
            cn_res = db.create_credit_note(
                invoice_id=self.invoice_id,
                items=selected_items,
                reason=reason,
                supervisor_user_id=auth_dlg.authorized_user["id"]
            )
            self.created_credit_note = cn_res

            # Offer to generate / open PDF
            reply = QMessageBox.question(
                self, "Credit Note Issued",
                f"Credit Note #{cn_res['credit_note_no']} has been successfully created.\n\n"
                f"Total Credit Amount: ₹ {float(cn_res['total_amount_paise'] / 100.0):,.2f}\n\n"
                f"Would you like to generate and view the official Credit Note PDF voucher now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                pdf_path = pdf_invoice.generate_credit_note_pdf(
                    credit_note=cn_res,
                    customer=self.customer,
                    items=selected_items,
                    original_invoice=self.invoice
                )
                _open_file(pdf_path)

            self.accept()
        except Exception as e:
            show_friendly_error(self, "Credit Note Error", e, context="issue credit note")


class CustomerRefundDialog(QDialog):
    """
    Formal Commercial ERP Customer Refund Dialog.
    Allows cash / bank payout capped at eligible customer credit balance.
    """
    def __init__(self, customer_id: int, parent=None):
        super().__init__(parent)
        self.customer_id = customer_id
        self.customer = db.fetchone("SELECT * FROM customers WHERE id = ?", (customer_id,))
        self.summary = db.get_customer_financial_summary(customer_id)
        self.avail_credit = float(self.summary.get("advance_credit") or 0)

        self.setWindowTitle("Customer Refund Disbursement")
        self.setFixedWidth(480)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
                border-radius: 10px;
            }
            QLabel {
                font-family: "Segoe UI", "Helvetica Neue", Arial;
            }
            QLineEdit, QComboBox, QDoubleSpinBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 13px;
                color: #0F172A;
            }
            QLineEdit:focus, QDoubleSpinBox:focus {
                border: 1.5px solid #059669;
                background-color: #F0FDF4;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Header Info Banner
        hdr_frame = QFrame()
        hdr_frame.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        h_lay = QHBoxLayout(hdr_frame)
        h_lay.setContentsMargins(12, 8, 12, 8)

        left_h = QVBoxLayout()
        left_h.setSpacing(2)
        c_lbl = QLabel(f"Customer: <b>{self.customer.get('name', 'Customer')}</b>")
        c_lbl.setStyleSheet("font-size: 13px; color: #1E293B;")
        bal_lbl = QLabel(f"Available Eligible Credit: <b>₹ {self.avail_credit:,.2f}</b>")
        bal_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #059669;")
        left_h.addWidget(c_lbl)
        left_h.addWidget(bal_lbl)
        h_lay.addLayout(left_h)
        layout.addWidget(hdr_frame)

        # Refund Amount
        amt_lbl = QLabel("REFUND DISBURSEMENT AMOUNT (MAX ₹ {:,.2f}) *".format(self.avail_credit))
        amt_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569;")
        self.amt_spin = QDoubleSpinBox()
        self.amt_spin.setRange(0.0, self.avail_credit)
        self.amt_spin.setValue(self.avail_credit)
        self.amt_spin.setPrefix("₹ ")
        self.amt_spin.setFixedHeight(36)
        layout.addWidget(amt_lbl)
        layout.addWidget(self.amt_spin)

        # Payment Method
        pm_lbl = QLabel("DISBURSEMENT METHOD *")
        pm_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569;")
        self.pm_combo = QComboBox()
        self.pm_combo.addItems(["Cash (Drawer Payout)", "Bank Transfer (NEFT/IMPS)", "UPI Payout"])
        self.pm_combo.setFixedHeight(36)
        layout.addWidget(pm_lbl)
        layout.addWidget(self.pm_combo)

        # Reference
        ref_lbl = QLabel("REFERENCE / TRANSACTION DETAILS")
        ref_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569;")
        self.ref_edit = QLineEdit()
        self.ref_edit.setPlaceholderText("Bank Cheque #, UTR #, or Cash Voucher No")
        self.ref_edit.setFixedHeight(36)
        layout.addWidget(ref_lbl)
        layout.addWidget(self.ref_edit)

        # Reason
        r_lbl = QLabel("REASON FOR REFUND *")
        r_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569;")
        self.reason_edit = QLineEdit()
        self.reason_edit.setText("Customer Advance Credit Refund")
        self.reason_edit.setFixedHeight(36)
        layout.addWidget(r_lbl)
        layout.addWidget(self.reason_edit)

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; padding: 8px 18px;")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        disburse_btn = QPushButton("Disburse Refund (Supervisor PIN)")
        disburse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        disburse_btn.setStyleSheet("background-color: #059669; color: #FFFFFF; border: none; padding: 8px 22px; font-weight: 700;")
        disburse_btn.clicked.connect(self._disburse_refund)
        btn_row.addWidget(disburse_btn)

        layout.addLayout(btn_row)

    def _disburse_refund(self):
        amt = self.amt_spin.value()
        if amt <= 0:
            QMessageBox.warning(self, "Validation", "Refund amount must be strictly positive.")
            return

        if amt > self.avail_credit:
            QMessageBox.warning(self, "Limit Exceeded", f"Refund amount cannot exceed eligible credit balance of ₹ {self.avail_credit:,.2f}.")
            return

        reason = self.reason_edit.text().strip()
        if not reason:
            QMessageBox.warning(self, "Validation", "Please specify a reason for this refund.")
            return

        # Prompt for supervisor verification
        auth_dlg = SupervisorAuthDialog(
            self,
            title="Supervisor Authorization — Customer Refund",
            action_description=f"Disburse ₹ {amt:,.2f} refund to {self.customer.get('name', 'Customer')}"
        )
        if auth_dlg.exec() != QDialog.DialogCode.Accepted or not auth_dlg.authorized_user:
            return

        pm_text = self.pm_combo.currentText()
        tender_type = "CASH" if "Cash" in pm_text else ("UPI" if "UPI" in pm_text else "BANK_TRANSFER")

        try:
            rfd_res = db.create_customer_refund(
                customer_id=self.customer_id,
                refund_lines=[{
                    "tender_type": tender_type,
                    "amount": amt,
                    "amount_paise": db.rupees_to_paise(amt),
                    "reference_no": self.ref_edit.text().strip()
                }],
                reason=reason,
                supervisor_user_id=auth_dlg.authorized_user["id"]
            )
            QMessageBox.information(
                self, "Refund Disbursed",
                f"Refund Voucher #{rfd_res['voucher_no']} has been successfully created and accounting posted.\n\n"
                f"Customer: {self.customer.get('name', 'Customer')}\n"
                f"Disbursed Amount: ₹ {amt:,.2f}\n"
                f"Payment Method: {tender_type}"
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Refund Error", e, context="disburse customer refund")

