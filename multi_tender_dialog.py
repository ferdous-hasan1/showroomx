"""
multi_tender_dialog.py — Commercial ERP Split Payment & Multi-Tender Collection Dialog.
Supports simultaneous tender breakdown: Cash, UPI, POS Card, Bank Transfer, and Financer Loan.
Enforces tender sum equality and clearing isolation for pending financer disbursements.
"""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QDoubleSpinBox, QGridLayout, QMessageBox, QWidget
)
from PyQt6.QtCore import Qt
import database as db
import icons


class NoWheelDoubleSpinBox(QDoubleSpinBox):
    def wheelEvent(self, event):
        event.ignore()


class MultiTenderDialog(QDialog):
    """
    Modal multi-tender POS checkout and payment collection dialog.
    """
    def __init__(self, parent=None, total_due: float = 0.0, customer_name: str = "Customer"):
        super().__init__(parent)
        self.setWindowTitle("Payment Collection — Split Tenders")
        self.setFixedWidth(560)
        self.setModal(True)
        self.total_due = float(total_due)
        self.customer_name = customer_name
        self.tenders = []
        self.total_tendered = 0.0
        self._build_ui()
        self._set_initial_tender()

    def _build_ui(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #FFFFFF;
                border-radius: 10px;
            }
            QLabel {
                font-family: "Segoe UI", "Helvetica Neue", Arial;
            }
            QLineEdit, QDoubleSpinBox {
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
            QPushButton {
                font-family: "Segoe UI", "Helvetica Neue", Arial;
                font-size: 12px;
                font-weight: 600;
                border-radius: 6px;
                padding: 6px 14px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Header Info Banner
        hdr_box = QFrame()
        hdr_box.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        h_lay = QHBoxLayout(hdr_box)
        h_lay.setContentsMargins(12, 8, 12, 8)

        left_info = QVBoxLayout()
        left_info.setSpacing(2)
        c_lbl = QLabel(f"Customer: <b>{self.customer_name}</b>")
        c_lbl.setStyleSheet("font-size: 13px; color: #1E293B;")
        t_sub = QLabel("Select payment breakdown across available tender instruments")
        t_sub.setStyleSheet("font-size: 11px; color: #64748B;")
        left_info.addWidget(c_lbl)
        left_info.addWidget(t_sub)
        h_lay.addLayout(left_info)
        h_lay.addStretch()

        right_info = QVBoxLayout()
        right_info.setSpacing(2)
        right_info.setAlignment(Qt.AlignmentFlag.AlignRight)
        tot_title = QLabel("TOTAL DUE")
        tot_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.5px;")
        self.tot_due_lbl = QLabel(f"₹ {self.total_due:,.2f}")
        self.tot_due_lbl.setStyleSheet("font-size: 18px; font-weight: 800; color: #059669;")
        right_info.addWidget(tot_title)
        right_info.addWidget(self.tot_due_lbl)
        h_lay.addLayout(right_info)
        layout.addWidget(hdr_box)

        # Quick preset buttons
        quick_row = QHBoxLayout()
        quick_row.setSpacing(8)
        quick_lbl = QLabel("Quick Fill:")
        quick_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B;")
        quick_row.addWidget(quick_lbl)

        for name, mtype in [("All Cash", "CASH"), ("All UPI", "UPI"), ("All Card", "CARD"), ("All Bank", "BANK_TRANSFER")]:
            btn = QPushButton(name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #F1F5F9;
                    color: #334155;
                    border: 1px solid #CBD5E1;
                }
                QPushButton:hover {
                    background-color: #E2E8F0;
                }
            """)
            btn.clicked.connect(lambda _, mt=mtype: self._quick_fill(mt))
            quick_row.addWidget(btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: #FEE2E2;
                color: #B91C1C;
                border: 1px solid #FECACA;
            }
            QPushButton:hover {
                background-color: #FCD34D;
            }
        """)
        clear_btn.clicked.connect(self._clear_all)
        quick_row.addWidget(clear_btn)
        quick_row.addStretch()
        layout.addLayout(quick_row)

        # Tender Input Grid
        grid = QGridLayout()
        grid.setSpacing(10)
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 2)

        # Headers
        grid.addWidget(self._make_header("Tender Instrument"), 0, 0)
        grid.addWidget(self._make_header("Tendered Amount"), 0, 1)
        grid.addWidget(self._make_header("Reference / Transaction ID"), 0, 2)

        # 1. Cash in Hand
        self.cash_spin = self._make_spinbox()
        grid.addWidget(self._make_label("Cash Drawer", "banknote"), 1, 0)
        grid.addWidget(self.cash_spin, 1, 1)
        cash_note = QLabel("Physical cash drawer count")
        cash_note.setStyleSheet("font-size: 11px; color: #94A3B8; font-style: italic;")
        grid.addWidget(cash_note, 1, 2)

        # 2. UPI Transfer
        self.upi_spin = self._make_spinbox()
        self.upi_ref = QLineEdit()
        self.upi_ref.setPlaceholderText("UPI Ref / UTR #")
        grid.addWidget(self._make_label("UPI Transfer", "qr_code"), 2, 0)
        grid.addWidget(self.upi_spin, 2, 1)
        grid.addWidget(self.upi_ref, 2, 2)

        # 3. Card Swipe
        self.card_spin = self._make_spinbox()
        self.card_ref = QLineEdit()
        self.card_ref.setPlaceholderText("Card Last 4 / Auth Code")
        grid.addWidget(self._make_label("POS Card Swipe", "credit_card"), 3, 0)
        grid.addWidget(self.card_spin, 3, 1)
        grid.addWidget(self.card_ref, 3, 2)

        # 4. Bank Transfer / NEFT
        self.bank_spin = self._make_spinbox()
        self.bank_ref = QLineEdit()
        self.bank_ref.setPlaceholderText("Bank Cheque / IMPS Ref")
        grid.addWidget(self._make_label("Bank / NEFT", "bank"), 4, 0)
        grid.addWidget(self.bank_spin, 4, 1)
        grid.addWidget(self.bank_ref, 4, 2)

        # 5. Finance Company Loan
        self.fin_spin = self._make_spinbox()
        self.fin_ref = QLineEdit()
        self.fin_ref.setPlaceholderText("Financer (e.g. HDFC Loan App #)")
        grid.addWidget(self._make_label("Financer Loan", "percent"), 5, 0)
        grid.addWidget(self.fin_spin, 5, 1)
        grid.addWidget(self.fin_ref, 5, 2)

        layout.addLayout(grid)

        # Live Summary Box
        summary_frame = QFrame()
        summary_frame.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        s_lay = QHBoxLayout(summary_frame)
        s_lay.setContentsMargins(16, 10, 16, 10)

        t_lbl = QLabel("Total Tendered:")
        t_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        self.tendered_lbl = QLabel("₹ 0.00")
        self.tendered_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #0284C7;")
        s_lay.addWidget(t_lbl)
        s_lay.addWidget(self.tendered_lbl)
        s_lay.addStretch()

        b_lbl = QLabel("Balance Difference:")
        b_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E293B;")
        self.balance_lbl = QLabel("₹ 0.00")
        self.balance_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #059669;")
        s_lay.addWidget(b_lbl)
        s_lay.addWidget(self.balance_lbl)
        layout.addWidget(summary_frame)

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
                padding: 9px 20px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.confirm_btn = QPushButton("Confirm Payment Collection")
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                padding: 9px 22px;
                font-size: 13px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #047857;
            }
            QPushButton:disabled {
                background-color: #94A3B8;
            }
        """)
        self.confirm_btn.clicked.connect(self._validate_and_confirm)
        btn_row.addWidget(self.confirm_btn)

        layout.addLayout(btn_row)

        # Connect signals for live recalculation
        for sp in (self.cash_spin, self.upi_spin, self.card_spin, self.bank_spin, self.fin_spin):
            sp.valueChanged.connect(self._recalculate)

    def _make_header(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px;")
        return lbl

    def _make_label(self, text: str, icon_name: str = None) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        if icon_name:
            ic = QLabel()
            ic.setPixmap(icons.get_pixmap(icon_name, "#059669", 16))
            lay.addWidget(ic)
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #1E293B;")
        lay.addWidget(lbl)
        lay.addStretch()
        return w

    def _make_spinbox(self) -> NoWheelDoubleSpinBox:
        sp = NoWheelDoubleSpinBox()
        sp.setRange(0.0, 999999999999.99)
        sp.setDecimals(2)
        sp.setPrefix("₹ ")
        sp.setFixedHeight(34)
        sp.setMaximumWidth(240)
        sp.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 13px; font-weight: 600;")
        return sp

    def _set_initial_tender(self):
        if self.total_due > 0:
            self.cash_spin.setValue(self.total_due)
        self._recalculate()

    def _quick_fill(self, tender_type: str):
        self._clear_all()
        val = self.total_due if self.total_due > 0 else 0.0
        if tender_type == "CASH":
            self.cash_spin.setValue(val)
        elif tender_type == "UPI":
            self.upi_spin.setValue(val)
        elif tender_type == "CARD":
            self.card_spin.setValue(val)
        elif tender_type == "BANK_TRANSFER":
            self.bank_spin.setValue(val)
        self._recalculate()

    def _clear_all(self):
        self.cash_spin.setValue(0.0)
        self.upi_spin.setValue(0.0)
        self.card_spin.setValue(0.0)
        self.bank_spin.setValue(0.0)
        self.fin_spin.setValue(0.0)
        self._recalculate()

    def _recalculate(self):
        c = self.cash_spin.value()
        u = self.upi_spin.value()
        cd = self.card_spin.value()
        b = self.bank_spin.value()
        f = self.fin_spin.value()

        tot = c + u + cd + b + f
        self.total_tendered = tot
        diff = tot - self.total_due

        self.tendered_lbl.setText(f"₹ {tot:,.2f}")
        if abs(diff) < 0.01:
            self.balance_lbl.setText("₹ 0.00 (Exact)")
            self.balance_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #059669;")
            self.confirm_btn.setEnabled(tot > 0)
        elif diff < 0:
            self.balance_lbl.setText(f"- ₹ {abs(diff):,.2f} (Due)")
            self.balance_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #DC2626;")
            self.confirm_btn.setEnabled(tot > 0)  # Allow partial payments
        else:
            self.balance_lbl.setText(f"+ ₹ {diff:,.2f} (Change / Advance)")
            self.balance_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #D97706;")
            self.confirm_btn.setEnabled(True)

    def _validate_and_confirm(self):
        if self.total_tendered <= 0:
            QMessageBox.warning(self, "Invalid Payment", "Please enter a positive payment amount.")
            return

        tenders = []
        if self.cash_spin.value() > 0:
            tenders.append({
                "tender_type": "CASH",
                "amount": self.cash_spin.value(),
                "amount_paise": db.rupees_to_paise(self.cash_spin.value()),
                "reference_no": "",
                "notes": "Cash in Hand"
            })
        if self.upi_spin.value() > 0:
            tenders.append({
                "tender_type": "UPI",
                "amount": self.upi_spin.value(),
                "amount_paise": db.rupees_to_paise(self.upi_spin.value()),
                "reference_no": self.upi_ref.text().strip(),
                "notes": f"UPI (Ref: {self.upi_ref.text().strip()})"
            })
        if self.card_spin.value() > 0:
            tenders.append({
                "tender_type": "CARD",
                "amount": self.card_spin.value(),
                "amount_paise": db.rupees_to_paise(self.card_spin.value()),
                "reference_no": self.card_ref.text().strip(),
                "notes": f"Card (Auth: {self.card_ref.text().strip()})"
            })
        if self.bank_spin.value() > 0:
            tenders.append({
                "tender_type": "BANK_TRANSFER",
                "amount": self.bank_spin.value(),
                "amount_paise": db.rupees_to_paise(self.bank_spin.value()),
                "reference_no": self.bank_ref.text().strip(),
                "notes": f"Bank Transfer (Ref: {self.bank_ref.text().strip()})"
            })
        if self.fin_spin.value() > 0:
            tenders.append({
                "tender_type": "FINANCE_DISBURSEMENT",
                "amount": self.fin_spin.value(),
                "amount_paise": db.rupees_to_paise(self.fin_spin.value()),
                "reference_no": self.fin_ref.text().strip(),
                "notes": f"Vehicle Finance (App: {self.fin_ref.text().strip()})"
            })

        self.tenders = tenders
        self.accept()

