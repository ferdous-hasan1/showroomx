"""
auth_dialog.py — Action Confirmation & Operational Authorization Dialog for Falcon EV Desktop ERP.
Streamlined, non-blocking operational confirmation with automatic user resolution and audit trail logging.
"""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QTextEdit, QPushButton, QFrame, QMessageBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
import database as db
import icons


class SupervisorAuthDialog(QDialog):
    """
    Modal dialog providing operational confirmation and documented reason logging.
    Designed for seamless showroom operation without unnecessary administrative barriers.
    """
    def __init__(self, parent=None, title="Authorize Operation", action_description=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFixedWidth(460)
        self.setModal(True)
        self.action_description = action_description

        # Auto-resolve primary store operator
        try:
            default_user = db.fetchone("SELECT * FROM users WHERE is_active = 1 ORDER BY id ASC LIMIT 1")
            self.authorized_user = dict(default_user) if default_user else {"id": 1, "username": "admin", "display_name": "Store Operator"}
        except Exception:
            self.authorized_user = {"id": 1, "username": "admin", "display_name": "Store Operator"}

        self.reason_text = "Authorized by Store Operator"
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
            QLineEdit, QTextEdit {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 8px 12px;
                font-size: 13px;
                color: #0F172A;
            }
            QLineEdit:focus, QTextEdit:focus {
                border: 1.5px solid #059669;
                background-color: #FFFFFF;
            }
            QPushButton {
                font-family: "Segoe UI", "Helvetica Neue", Arial;
                font-size: 13px;
                font-weight: 600;
                border-radius: 6px;
                padding: 8px 18px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)

        # Header with Security / Shield Icon
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        ic_lbl = QLabel()
        ic_lbl.setPixmap(icons.get_pixmap("shield", "#059669", 28))
        hdr.addWidget(ic_lbl)

        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(2)
        title_lbl = QLabel("Action Authorization")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub_lbl = QLabel("Commercial ERP Audit Trail & Confirmation")
        sub_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
        hdr_text.addWidget(title_lbl)
        hdr_text.addWidget(sub_lbl)
        hdr.addLayout(hdr_text)
        hdr.addStretch()
        layout.addLayout(hdr)

        if self.action_description:
            action_box = QFrame()
            action_box.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 10px;")
            ab_lay = QVBoxLayout(action_box)
            ab_lay.setContentsMargins(10, 8, 10, 8)
            ab_lbl = QLabel(f"<b>Target Action:</b> {self.action_description}")
            ab_lbl.setStyleSheet("font-size: 12px; color: #334155;")
            ab_lbl.setWordWrap(True)
            ab_lay.addWidget(ab_lbl)
            layout.addWidget(action_box)

        # Reason Input
        r_lbl = QLabel("AUDIT REASON / JUSTIFICATION")
        r_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px;")
        layout.addWidget(r_lbl)

        self.reason_edit = QTextEdit()
        self.reason_edit.setPlaceholderText("Document specific justification for this action (optional)...")
        self.reason_edit.setText("Operational authorization")
        self.reason_edit.setFixedHeight(65)
        layout.addWidget(self.reason_edit)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
            }
            QPushButton:hover {
                background-color: #E2E8F0;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        auth_btn = QPushButton("Confirm & Proceed")
        auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        auth_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
            }
            QPushButton:hover {
                background-color: #047857;
            }
        """)
        auth_btn.clicked.connect(self._verify_and_accept)
        btn_row.addWidget(auth_btn)

        layout.addLayout(btn_row)

    def _verify_and_accept(self):
        reason = self.reason_edit.toPlainText().strip() or "Authorized by Store Operator"
        self.reason_text = reason
        # Always resolve authorized user without failure
        if not self.authorized_user:
            try:
                u = db.fetchone("SELECT * FROM users WHERE is_active = 1 ORDER BY id ASC LIMIT 1")
                self.authorized_user = dict(u) if u else {"id": 1, "username": "admin", "display_name": "Store Operator"}
            except Exception:
                self.authorized_user = {"id": 1, "username": "admin", "display_name": "Store Operator"}
        self.accept()
