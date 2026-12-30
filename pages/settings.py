"""
pages/settings.py — Showroom Company Profile & Invoice Settings
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTextEdit, QTextBrowser, QFrame, QScrollArea, QMessageBox,
    QFormLayout, QFileDialog, QTableWidget, QTableWidgetItem,
    QHeaderView, QTabWidget, QSpinBox, QDoubleSpinBox, QCheckBox,
    QComboBox, QDialog
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QPixmap, QFont
import database as db
import licensing
import icons
import printer_manager
from print_preview_dialog import show_print_preview
from animations import show_toast
from error_utils import show_friendly_error
from pages.supplier_directory import INDIAN_STATES
import os, subprocess, sys
from pathlib import Path
from datetime import datetime


class SettingsPage(QWidget):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._build_ui()
        self._load_settings()

    def _field_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFixedWidth(220)
        lbl.setStyleSheet(
            "font-size: 11px; font-weight: 700; color: #475569; "
            "letter-spacing: 0.5px; border: none; background: transparent;"
        )
        return lbl

    def _make_card(self, title_text: str, icon_name: str = None) -> tuple[QFrame, QFormLayout]:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
            }
        """)
        outer = QVBoxLayout(card)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(14)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        if icon_name:
            ic_lbl = QLabel()
            ic_lbl.setPixmap(icons.get_pixmap(icon_name, "#059669", 18))
            ic_lbl.setStyleSheet("border: none; background: transparent;")
            header_row.addWidget(ic_lbl)

        t_lbl = QLabel(title_text)
        t_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        header_row.addWidget(t_lbl)
        header_row.addStretch()
        outer.addLayout(header_row)

        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet("background-color: #F1F5F9; border: none;")
        outer.addWidget(div)

        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        outer.addLayout(form)

        return card, form

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Toolbar ───────────────────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setFixedHeight(72)
        toolbar.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border-bottom: 1px solid #E2E8F0;
            }
        """)
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(28, 12, 28, 12)
        tb.setSpacing(12)

        title = QLabel("Showroom & Company Settings")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        tb.addWidget(title)
        tb.addStretch()

        reset_btn = QPushButton("Reset Defaults")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #475569;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                padding: 8px 16px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        reset_btn.clicked.connect(self._reset_defaults)
        tb.addWidget(reset_btn)

        save_btn = QPushButton(" Save Settings")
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
                font-size: 13px;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        save_btn.clicked.connect(self._save_settings)
        tb.addWidget(save_btn)

        root.addWidget(toolbar)

        input_style = "border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px 12px; font-size: 13px; color: #0F172A; background-color: #FFFFFF;"

        # ── Card 1: Showroom Profile ──
        c1, f1 = self._make_card("Showroom & Company Profile", "building")

        # Company Logo & Emblem Row
        logo_row = QHBoxLayout()
        logo_row.setSpacing(14)

        self.logo_preview = QLabel()
        self.logo_preview.setFixedSize(54, 54)
        self.logo_preview.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 8px; background-color: #0B1329; padding: 2px;")
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._refresh_logo_preview()
        logo_row.addWidget(self.logo_preview)

        logo_text_box = QVBoxLayout()
        logo_text_box.setSpacing(2)
        l_t = QLabel("OFFICIAL COMPANY EMBLEM / LOGO")
        l_t.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px;")
        l_s = QLabel("Falcon EV shield emblem appears on Tax Invoices, thermal receipts & sidebar")
        l_s.setStyleSheet("font-size: 11px; color: #94A3B8;")
        logo_text_box.addWidget(l_t)
        logo_text_box.addWidget(l_s)
        logo_row.addLayout(logo_text_box, 1)

        change_logo_btn = QPushButton(" Change Logo...")
        change_logo_btn.setIcon(icons.get_icon("edit", "#2563EB", "#1D4ED8", 13))
        change_logo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        change_logo_btn.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 11.5px; font-weight: 700; padding: 6px 12px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #DBEAFE; color: #1D4ED8; }
        """)
        change_logo_btn.clicked.connect(self._change_logo)
        logo_row.addWidget(change_logo_btn)

        f1.addRow(self._field_label("SHOWROOM EMBLEM"), logo_row)

        self.name_edit = QLineEdit()
        self.name_edit.setStyleSheet(input_style)
        self.name_edit.setPlaceholderText("e.g. Falcon EV Motors Pvt Ltd")
        f1.addRow(self._field_label("COMPANY / SHOWROOM NAME *"), self.name_edit)

        self.tagline_edit = QLineEdit()
        self.tagline_edit.setStyleSheet(input_style)
        self.tagline_edit.setPlaceholderText("e.g. Authorized Electric Scooter Showroom & Service Center")
        f1.addRow(self._field_label("TAGLINE / SUBTITLE"), self.tagline_edit)

        contact_row = QHBoxLayout()
        contact_row.setSpacing(12)

        self.phone_edit = QLineEdit()
        self.phone_edit.setStyleSheet(input_style)
        self.phone_edit.setPlaceholderText("+91 98765 43210")

        self.email_edit = QLineEdit()
        self.email_edit.setStyleSheet(input_style)
        self.email_edit.setPlaceholderText("sales@falconev.com")

        contact_row.addWidget(self.phone_edit, 1)
        contact_row.addWidget(QLabel("Email:"))
        contact_row.addWidget(self.email_edit, 1)
        f1.addRow(self._field_label("PHONE & EMAIL *"), contact_row)

        self.addr_edit = QLineEdit()
        self.addr_edit.setStyleSheet(input_style)
        self.addr_edit.setPlaceholderText("Street Address / Landmark (e.g. 104 Falcon Avenue, EV Tech Park)")
        f1.addRow(self._field_label("SHOWROOM ADDRESS *"), self.addr_edit)

        self.city_edit = QLineEdit()
        self.city_edit.setStyleSheet(input_style)
        self.city_edit.setPlaceholderText("City, State & Pincode (e.g. Pune, Maharashtra - 411001)")
        f1.addRow(self._field_label("CITY, STATE & PINCODE *"), self.city_edit)

        # ── Card 2: GST & Tax Identification ──
        c2, f2 = self._make_card("Tax & Legal Identification", "file_text")

        tax_row = QHBoxLayout()
        tax_row.setSpacing(12)

        self.gstin_edit = QLineEdit()
        self.gstin_edit.setStyleSheet(input_style)
        self.gstin_edit.setMaxLength(32)
        self.gstin_edit.setPlaceholderText("e.g. 27AAACF1234A1Z5 (optional)")
        self.gstin_edit.textChanged.connect(self._on_gstin_changed)

        self.state_code_combo = QComboBox()
        self.state_code_combo.setStyleSheet(input_style)
        self.state_code_combo.setMinimumWidth(220)
        for code, label in INDIAN_STATES:
            self.state_code_combo.addItem(label, code)

        tax_row.addWidget(self.gstin_edit, 1)
        tax_row.addWidget(QLabel("State Code:"))
        tax_row.addWidget(self.state_code_combo)
        f2.addRow(self._field_label("GSTIN / TAX ID"), tax_row)

        # ── Card 3: Banking & UPI Details ──
        c3, f3 = self._make_card("Banking & Payment Details (Printed on Invoices)", "credit_card")

        bank_row1 = QHBoxLayout()
        bank_row1.setSpacing(12)

        self.bank_name_edit = QLineEdit()
        self.bank_name_edit.setStyleSheet(input_style)
        self.bank_name_edit.setPlaceholderText("e.g. HDFC Bank Ltd")

        self.bank_acc_edit = QLineEdit()
        self.bank_acc_edit.setStyleSheet(input_style)
        self.bank_acc_edit.setPlaceholderText("e.g. 50200012345678")

        bank_row1.addWidget(self.bank_name_edit, 1)
        bank_row1.addWidget(QLabel("A/C No:"))
        bank_row1.addWidget(self.bank_acc_edit, 1)
        f3.addRow(self._field_label("BANK NAME & A/C NUMBER"), bank_row1)

        bank_row2 = QHBoxLayout()
        bank_row2.setSpacing(12)

        self.bank_ifsc_edit = QLineEdit()
        self.bank_ifsc_edit.setStyleSheet(input_style)
        self.bank_ifsc_edit.setPlaceholderText("e.g. HDFC0001234")

        self.upi_id_edit = QLineEdit()
        self.upi_id_edit.setStyleSheet(input_style)
        self.upi_id_edit.setPlaceholderText("e.g. falconev@hdfcbank")

        bank_row2.addWidget(self.bank_ifsc_edit, 1)
        bank_row2.addWidget(QLabel("UPI ID / QR:"))
        bank_row2.addWidget(self.upi_id_edit, 1)
        f3.addRow(self._field_label("IFSC CODE & UPI ID"), bank_row2)

        # ── Card 4: Warranty Terms & Conditions ──
        c4, f4 = self._make_card("Invoice Warranty & Sale Terms", "shield")

        self.terms_edit = QTextEdit()
        self.terms_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 8px 12px; font-size: 12px; color: #0F172A; background-color: #FFFFFF;")
        self.terms_edit.setFixedHeight(95)
        self.terms_edit.setPlaceholderText("Terms printed at bottom of every customer invoice…")
        f4.addRow(self._field_label("TERMS & CONDITIONS"), self.terms_edit)

        # ── Card 5: Dedicated Printer & Hardware Configuration ──
        c_prn, f_prn = self._make_card("Printer & POS Hardware Settings", "printer")

        # Status Diagnostics Box
        self.prn_status_box = QFrame()
        self.prn_status_box.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 12px 16px;
            }
        """)
        prn_box_lay = QVBoxLayout(self.prn_status_box)
        prn_box_lay.setContentsMargins(8, 8, 8, 8)
        prn_box_lay.setSpacing(6)

        self.lbl_prn_thermal_summary = QLabel("Thermal Slip Roll: Loading...")
        self.lbl_prn_thermal_summary.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A; border: none; background: transparent;")
        
        self.lbl_prn_a4_summary = QLabel("A4 / Full Page Document: Loading...")
        self.lbl_prn_a4_summary.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A; border: none; background: transparent;")

        self.lbl_prn_flow_summary = QLabel("Print Workflow: In-App Interactive Preview (Copies configurable)")
        self.lbl_prn_flow_summary.setStyleSheet("font-size: 11.5px; color: #059669; font-weight: 700; border: none; background: transparent;")

        prn_box_lay.addWidget(self.lbl_prn_thermal_summary)
        prn_box_lay.addWidget(self.lbl_prn_a4_summary)
        prn_box_lay.addWidget(self.lbl_prn_flow_summary)

        f_prn.addRow(self._field_label("HARDWARE STATUS"), self.prn_status_box)

        # A4 Invoice Design Template Selector
        self.a4_template_combo = QComboBox()
        self.a4_template_combo.addItem("Classic Emerald (Falcon Signature EV Green)", "classic_emerald")
        self.a4_template_combo.addItem("Modern Sapphire (Tech Cobalt & Clean Slate)", "modern_sapphire")
        self.a4_template_combo.addItem("Prestige Luxury (Charcoal Onyx & Warm Gold)", "prestige_gold")
        self.a4_template_combo.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF; border: 1.5px solid #CBD5E1; border-radius: 6px;
                padding: 6px 12px; font-size: 13px; font-weight: 600; color: #0F172A; min-height: 24px;
            }
            QComboBox:focus { border: 1.5px solid #059669; background-color: #F0FDF4; }
        """)
        self.a4_template_combo.currentIndexChanged.connect(self._on_a4_template_changed)
        f_prn.addRow(self._field_label("A4 INVOICE DESIGN"), self.a4_template_combo)

        # Action Buttons Row
        prn_btn_box = QWidget()
        prn_b_lay = QHBoxLayout(prn_btn_box)
        prn_b_lay.setContentsMargins(0, 4, 0, 4)
        prn_b_lay.setSpacing(10)

        self.btn_open_printer_cfg = QPushButton(" Configure Printer && Slip Sizes...")
        self.btn_open_printer_cfg.setIcon(icons.get_icon("settings", "#FFFFFF", "#FFFFFF", 15))
        self.btn_open_printer_cfg.setFixedHeight(38)
        self.btn_open_printer_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_printer_cfg.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 16px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        self.btn_open_printer_cfg.clicked.connect(self._open_printer_settings)
        prn_b_lay.addWidget(self.btn_open_printer_cfg)

        self.btn_test_th = QPushButton(" Test Thermal Receipt")
        self.btn_test_th.setIcon(icons.get_icon("receipt", "#0284C7", "#FFFFFF", 15))
        self.btn_test_th.setFixedHeight(38)
        self.btn_test_th.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test_th.setStyleSheet("""
            QPushButton {
                background-color: #F0F9FF; color: #0284C7; border: 1px solid #BAE6FD;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #E0F2FE; }
        """)
        self.btn_test_th.clicked.connect(self._test_thermal_slip)
        prn_b_lay.addWidget(self.btn_test_th)

        self.btn_test_a4 = QPushButton(" Test A4 Invoice")
        self.btn_test_a4.setIcon(icons.get_icon("file_text", "#475569", "#FFFFFF", 15))
        self.btn_test_a4.setFixedHeight(38)
        self.btn_test_a4.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test_a4.setStyleSheet("""
            QPushButton {
                background-color: #F8FAFC; color: #475569; border: 1px solid #CBD5E1;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        self.btn_test_a4.clicked.connect(self._test_a4_invoice)
        prn_b_lay.addWidget(self.btn_test_a4)

        prn_b_lay.addStretch()
        f_prn.addRow(self._field_label("PRINTER ACTIONS"), prn_btn_box)

        # ── Card 6: Database Backup & System Safety ──
        c5, f5 = self._make_card("Database Backup & System Safety", "database")

        # Database Stats Banner
        self.db_stats_box = QFrame()
        self.db_stats_box.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                padding: 10px 14px;
            }
        """)
        stats_lay = QHBoxLayout(self.db_stats_box)
        stats_lay.setContentsMargins(10, 8, 10, 8)
        self.lbl_db_info = QLabel("Loading database diagnostics...")
        self.lbl_db_info.setStyleSheet("font-size: 12px; font-weight: 600; color: #1E293B; border: none; background: transparent;")
        stats_lay.addWidget(self.lbl_db_info, 1)

        f5.addRow(self._field_label("DATABASE STATUS"), self.db_stats_box)

        # Backup & Restore Action Buttons Row
        btn_box = QWidget()
        b_lay = QHBoxLayout(btn_box)
        b_lay.setContentsMargins(0, 4, 0, 4)
        b_lay.setSpacing(10)

        self.btn_instant_backup = QPushButton(" Create Backup Now")
        self.btn_instant_backup.setIcon(icons.get_icon("save", "#FFFFFF", "#FFFFFF", 15))
        self.btn_instant_backup.setFixedHeight(38)
        self.btn_instant_backup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_instant_backup.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        self.btn_instant_backup.clicked.connect(self._backup_instant)
        b_lay.addWidget(self.btn_instant_backup)

        self.btn_custom_backup = QPushButton(" Backup to USB / Pen Drive...")
        self.btn_custom_backup.setIcon(icons.get_icon("folder", "#2563EB", "#FFFFFF", 15))
        self.btn_custom_backup.setFixedHeight(38)
        self.btn_custom_backup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_custom_backup.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        self.btn_custom_backup.clicked.connect(self._backup_custom)
        b_lay.addWidget(self.btn_custom_backup)

        self.btn_restore = QPushButton(" Restore from Backup...")
        self.btn_restore.setIcon(icons.get_icon("history", "#DC2626", "#FFFFFF", 15))
        self.btn_restore.setFixedHeight(38)
        self.btn_restore.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_restore.setStyleSheet("""
            QPushButton {
                background-color: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #FEE2E2; }
        """)
        self.btn_restore.clicked.connect(self._restore_backup_file)
        b_lay.addWidget(self.btn_restore)

        self.btn_open_folder = QPushButton(" Open Folder")
        self.btn_open_folder.setIcon(icons.get_icon("folder_open", "#475569", "#0F172A", 15))
        self.btn_open_folder.setFixedHeight(38)
        self.btn_open_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_folder.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 12px;
            }
            QPushButton:hover { background-color: #F1F5F9; color: #0F172A; }
        """)
        self.btn_open_folder.clicked.connect(self._open_backup_folder)
        b_lay.addWidget(self.btn_open_folder)

        b_lay.addStretch()
        f5.addRow(self._field_label("BACKUP ACTIONS"), btn_box)

        # Recent Backups Table
        tbl_box = QWidget()
        tbl_lay = QVBoxLayout(tbl_box)
        tbl_lay.setContentsMargins(0, 4, 0, 0)
        tbl_lay.setSpacing(6)

        self.tbl_backups = QTableWidget()
        self.tbl_backups.setColumnCount(4)
        self.tbl_backups.setHorizontalHeaderLabels(["Backup File", "Timestamp", "Size", "Action"])
        bhdr = self.tbl_backups.horizontalHeader()
        bhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        bhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tbl_backups.setColumnWidth(1, 150)
        bhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl_backups.setColumnWidth(2, 85)
        bhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl_backups.setColumnWidth(3, 95)
        self.tbl_backups.setFixedHeight(160)
        self.tbl_backups.setShowGrid(False)
        self.tbl_backups.verticalHeader().setVisible(False)
        self.tbl_backups.verticalHeader().setDefaultSectionSize(38)
        self.tbl_backups.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_backups.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_backups.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0;
                border-radius: 6px;
                background-color: #FFFFFF;
                font-size: 12px;
            }
            QTableWidget::item { padding: 4px 10px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0;
                font-size: 11px; font-weight: 700; color: #64748B; padding: 6px 10px;
            }
        """)
        tbl_lay.addWidget(self.tbl_backups)
        f5.addRow(self._field_label("AVAILABLE BACKUPS"), tbl_box)

        # ── Card 6: Offline Licensing & Workstation Activation ──
        c6, f6 = self._make_card("Offline Licensing & Workstation Activation", "shield")

        # Hardware Fingerprint
        fp_row = QHBoxLayout()
        fp_row.setSpacing(10)
        self.fp_edit = QLineEdit(licensing.get_machine_fingerprint())
        self.fp_edit.setReadOnly(True)
        self.fp_edit.setStyleSheet(input_style + "background-color: #F8FAFC; font-family: 'Courier New', Courier; font-weight: 700;")

        btn_copy_fp = QPushButton(" Copy")
        btn_copy_fp.setIcon(icons.get_icon("clipboard_check", "#2563EB", "#FFFFFF", 14))
        btn_copy_fp.setFixedHeight(36)
        btn_copy_fp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_fp.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        btn_copy_fp.clicked.connect(self._copy_fingerprint)
        fp_row.addWidget(self.fp_edit, 1)
        fp_row.addWidget(btn_copy_fp)
        f6.addRow(self._field_label("MACHINE FINGERPRINT"), fp_row)

        # License Status Badge
        self.lbl_license_status = QLabel("Loading license status...")
        self.lbl_license_status.setStyleSheet("""
            background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px;
            padding: 8px 12px; font-size: 12px; font-weight: 600; color: #1E293B;
        """)
        f6.addRow(self._field_label("CURRENT LICENSE STATUS"), self.lbl_license_status)

        # Token Input
        self.token_edit = QTextEdit()
        self.token_edit.setStyleSheet(input_style)
        self.token_edit.setFixedHeight(75)
        self.token_edit.setPlaceholderText("Paste signed Base64 offline license token here to activate...")
        f6.addRow(self._field_label("ACTIVATE LICENSE TOKEN"), self.token_edit)

        # Apply / Load / Clear License Buttons
        lic_btn_row = QHBoxLayout()
        lic_btn_row.setSpacing(10)

        btn_apply_lic = QPushButton("  Verify & Activate License Token")
        btn_apply_lic.setIcon(icons.get_icon("check_circle", "#FFFFFF", "#FFFFFF", 14))
        btn_apply_lic.setFixedHeight(38)
        btn_apply_lic.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_apply_lic.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 16px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        btn_apply_lic.clicked.connect(self._activate_license_token)
        lic_btn_row.addWidget(btn_apply_lic)

        btn_load_lic = QPushButton(" Load .lic File...")
        btn_load_lic.setIcon(icons.get_icon("folder", "#2563EB", "#FFFFFF", 14))
        btn_load_lic.setFixedHeight(38)
        btn_load_lic.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_load_lic.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        btn_load_lic.clicked.connect(self._load_license_file)
        lic_btn_row.addWidget(btn_load_lic)

        self.btn_deactivate_lic = QPushButton("Deactivate License")
        self.btn_deactivate_lic.setFixedHeight(38)
        self.btn_deactivate_lic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_deactivate_lic.setStyleSheet("""
            QPushButton {
                background-color: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px;
            }
            QPushButton:hover { background-color: #FEE2E2; }
        """)
        self.btn_deactivate_lic.clicked.connect(self._deactivate_license_token)
        lic_btn_row.addWidget(self.btn_deactivate_lic)
        lic_btn_row.addStretch()

        f6.addRow("", lic_btn_row)

        # ── Card: Danger Zone: Reset to Production State ──
        c_reset, f_reset = self._make_card("Danger Zone: Reset Database to Production", "alert_triangle")
        c_reset.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #FECACA;
                border-radius: 8px;
            }
        """)

        reset_info = QLabel(
            "<b>⚠️ Permanent Operational Data Purge:</b><br>"
            "This action wipes all operational records (Purchase Bills, Invoices, Supplier & Customer Payments, "
            "Vehicle Units, Job Cards, CRM Leads, and Journal Entries) and resets serial numbers.<br><br>"
            "<b>Preserved Masters:</b> Company Profile, Users, Products/Models (quantities set to 0), "
            "Chart of Accounts, Categories, and Suppliers (balances zeroed).<br><br>"
            "<i>An automatic full safety backup is created immediately before purging data.</i>"
        )
        reset_info.setStyleSheet("color: #991B1B; font-size: 12px; line-height: 1.4; padding: 4px;")
        reset_info.setWordWrap(True)
        f_reset.addRow(self._field_label("PRODUCTION RESET"), reset_info)

        btn_reset_box = QWidget()
        br_lay = QHBoxLayout(btn_reset_box)
        br_lay.setContentsMargins(0, 4, 0, 4)

        self.btn_reset_prod = QPushButton("  Reset Database to Production State...")
        self.btn_reset_prod.setIcon(icons.get_icon("trash", "#FFFFFF", "#FFFFFF", 14))
        self.btn_reset_prod.setFixedHeight(40)
        self.btn_reset_prod.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_prod.setStyleSheet("""
            QPushButton {
                background-color: #DC2626; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 16px;
            }
            QPushButton:hover { background-color: #B91C1C; }
        """)
        self.btn_reset_prod.clicked.connect(self._reset_database_to_production)
        br_lay.addWidget(self.btn_reset_prod)
        br_lay.addStretch()
        f_reset.addRow(self._field_label("CONFIRM ACTION"), btn_reset_box)

        # ── Card: Procurement, Tax & Cash Policies ──
        c_tax_policy, f_tax = self._make_card("Procurement, Tax & Cash Policies", "receipt")

        # Cash limit
        self.spin_cash_limit = QSpinBox()
        self.spin_cash_limit.setStyleSheet(input_style)
        self.spin_cash_limit.setRange(0, 2_000_000_000)
        self.spin_cash_limit.setSingleStep(1000)
        self.spin_cash_limit.setPrefix("₹ ")
        self.spin_cash_limit.setToolTip("Optional informational cash threshold per supplier per day. Set to 0 for no warning (default).")
        f_tax.addRow(self._field_label("DAILY CASH WARNING LIMIT"), self.spin_cash_limit)

        cash_help = QLabel("Optional informational warning threshold for cash payments per supplier per day (default 0 = off, massive payments allowed freely).")
        cash_help.setStyleSheet("color: #64748B; font-size: 11px;")
        f_tax.addRow("", cash_help)

        # Default Freight GST Rate
        self.combo_def_freight_gst = QComboBox()
        self.combo_def_freight_gst.setStyleSheet(input_style)
        self.combo_def_freight_gst.addItem("0% (Exempt / Nil)", 0.0)
        self.combo_def_freight_gst.addItem("5% Transport GST", 5.0)
        self.combo_def_freight_gst.addItem("12% Transport GST", 12.0)
        self.combo_def_freight_gst.addItem("18% Standard GST", 18.0)
        f_tax.addRow(self._field_label("DEFAULT FREIGHT GST RATE"), self.combo_def_freight_gst)

        freight_help = QLabel("Default GST rate pre-selected when entering inward freight on new Purchase Bills.")
        freight_help.setStyleSheet("color: #64748B; font-size: 11px;")
        f_tax.addRow("", freight_help)

        # Other charges taxable
        self.chk_other_charges_taxable = QCheckBox("Apply GST to Inward Other / Incidental Charges by Default")
        self.chk_other_charges_taxable.setStyleSheet("font-size: 12px; font-weight: 600; color: #1E293B;")
        f_tax.addRow(self._field_label("OTHER CHARGES TAXABLE"), self.chk_other_charges_taxable)

        # Other charges GST rate
        self.combo_other_charges_gst = QComboBox()
        self.combo_other_charges_gst.setStyleSheet(input_style)
        self.combo_other_charges_gst.addItem("0% (Nil)", 0.0)
        self.combo_other_charges_gst.addItem("5% Inward Rate", 5.0)
        self.combo_other_charges_gst.addItem("12% Inward Rate", 12.0)
        self.combo_other_charges_gst.addItem("18% Standard Rate", 18.0)
        self.combo_other_charges_gst.addItem("28% High Rate", 28.0)
        self.chk_other_charges_taxable.toggled.connect(lambda chk: self.combo_other_charges_gst.setEnabled(chk))
        f_tax.addRow(self._field_label("OTHER CHARGES GST RATE"), self.combo_other_charges_gst)

        # Save Policy Button
        btn_pol_box = QWidget()
        b_pol_lay = QHBoxLayout(btn_pol_box)
        b_pol_lay.setContentsMargins(0, 4, 0, 4)
        btn_save_proc = QPushButton("  Save Procurement Policies")
        btn_save_proc.setIcon(icons.get_icon("check_circle", "#FFFFFF", "#FFFFFF", 14))
        btn_save_proc.setFixedHeight(38)
        btn_save_proc.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_proc.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 16px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        btn_save_proc.clicked.connect(self._save_procurement_policies)
        b_pol_lay.addWidget(btn_save_proc)
        b_pol_lay.addStretch()
        f_tax.addRow("", btn_pol_box)

        # ── Group into 4 Focused, Non-Crowded Topic Sections ──
        self.main_tabs = QTabWidget()
        self.main_tabs.setUsesScrollButtons(False)
        self.main_tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                background-color: #F8FAFC;
            }
            QTabBar::tab {
                background-color: transparent;
                padding: 10px 15px;
                border: none;
                border-bottom: 3px solid transparent;
                margin-right: 4px;
                color: #64748B;
                font-size: 12.5px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                color: #059669;
                border-bottom: 3px solid #059669;
                font-weight: 700;
            }
            QTabBar::tab:hover:!selected {
                color: #0F172A;
                background-color: #F1F5F9;
                border-radius: 4px;
            }
        """)

        tab1_w = self._wrap_tab_scroll([c1, c2, c3])
        tab2_w = self._wrap_tab_scroll([c4, c_prn])
        tab3_w = self._wrap_tab_scroll([c5, c6, c_reset])
        tab4_w = self._wrap_tab_scroll([c_tax_policy])
        tab5_w = self._build_help_tab()

        self.main_tabs.addTab(tab1_w, "🏢 Showroom Profile && Legal")
        self.main_tabs.addTab(tab2_w, "🖨️ Invoicing && Hardware")
        self.main_tabs.addTab(tab3_w, "🛡️ Database && Safety")
        self.main_tabs.addTab(tab4_w, "⚖️ Procurement && Tax Policies")
        self.main_tabs.addTab(tab5_w, "📖 Help && User Guide")

        tabs_container = QWidget()
        tabs_container.setStyleSheet("background-color: #F8FAFC;")
        tcl = QVBoxLayout(tabs_container)
        tcl.setContentsMargins(28, 14, 28, 14)
        tcl.addWidget(self.main_tabs)

        root.addWidget(tabs_container, 1)

    def _get_help_sections(self) -> list[tuple[str, str]]:
        """Return structured beginner-friendly tutorial and page-by-page reference sections."""
        return [
            ("all", "Complete Beginner's Guide & Every Page Reference"),
            ("quickstart", "0. Step-by-Step Workflow: What to Add First & How to Sell (Walk-In vs Customer)"),
            ("basics", "1. Business & Software Basics"),
            ("dashboard", "2. Dashboard (Daily Showroom Pulse)"),
            ("setup", "3. System > Settings (Profile, Printers, Backups & Rules)"),
            ("catalog", "4. Inventory (Vehicles & Stock Management)"),
            ("suppliers", "5. Suppliers (Directory, Ledger & Reports)"),
            ("purchase", "6. Purchases (Overview, Bills, Payments, Returns & Adjustments)"),
            ("sell", "7. Sales (POS / Sales, Invoices & Customers)"),
            ("aftersales", "8. After-Sales (Service & Warranty, CRM & Leads)"),
            ("finance", "9. Finance (Accounting Ledgers, Reports & GST)"),
        ]

    def _build_help_html(self, topic: str = "all") -> str:
        blocks = {
            "quickstart": """
            <div class='card'>
              <h2>0. Step-by-Step Workflow: First Add This &rarr; Then That</h2>
              <div class='why'><b>How to use this software from Day 1:</b> Follow these steps in order so every stock count, chassis number, GST report, and payment ledger stays 100% accurate automatically.</div>

              <div class='step-grid'>
                <div class='step-box'>
                  <b>Step 1 &mdash; Company Setup &amp; Opening Cash</b>
                  <br>&bull; Go to <b>System &rsaquo; Settings &rsaquo; Showroom Profile &amp; Legal</b>: fill Showroom Name, Address, Phone, State, optional GSTIN / Tax ID (any format up to 32 chars), Bank/UPI, and Logo &rarr; click <b>Save All Settings</b>.
                  <br>&bull; Open <b>Finance &rsaquo; Reports</b> &rarr; click <b>Opening Float</b> to enter morning cash drawer balance.
                </div>

                <div class='step-box'>
                  <b>Step 2 &mdash; Add Suppliers (Vendors) First</b>
                  <br>&bull; Go to <b>Suppliers &rsaquo; Supplier Directory &rsaquo; <code>+ Add Supplier</code></b>.
                  <br>&bull; Add your EV manufacturers, charger/battery distributors, and parts wholesalers (with optional GSTIN / Tax ID &amp; any Opening Payable/Advance from paper registers).
                </div>

                <div class='step-box'>
                  <b>Step 3 &mdash; Add EV Models &amp; Parts to Catalog</b>
                  <br>&bull; Go to <b>Inventory &rsaquo; Inventory &rsaquo; <code>+ Add Item</code></b>.
                  <br>&bull; For <b>EV Scooter</b> models: set Purchase Cost, Selling Price, GST %, and leave <b>Initial Stock = <code>0</code></b> (individual scooters come in with Chassis/Motor/Battery serials in Step 4).
                  <br>&bull; For <b>Spare Parts / Accessories</b>: enter Cost, Price, GST %, and existing opening quantity if already on shelves.
                </div>

                <div class='step-box'>
                  <b>Step 4 &mdash; Receive Stock via Purchase Bills</b>
                  <br>&bull; Go to <b>Purchases &rsaquo; Purchase Bills &rsaquo; <code>+ New Purchase Bill</code></b>.
                  <br>&bull; Select Supplier &rarr; enter Vendor Invoice # &rarr; click <b><code>+ Add EV Scooter</code></b> and click <b>Serials</b> to enter each scooter's <b>Chassis/VIN, Motor No, Battery No, Color</b> &rarr; add Parts/Freight &rarr; click <b>Post Purchase Bill</b>.
                  <br>&bull; <i>Already had scooters in stock before installing?</i> Register them once in <b>Inventory &rsaquo; Vehicles &rsaquo; <code>+ Add Vehicle Unit</code></b>.
                </div>

                <div class='step-box'>
                  <b>Step 5 &mdash; Record Supplier Payments</b>
                  <br>&bull; When paying vendors, go to <b>Purchases &rsaquo; Supplier Payments &rsaquo; <code>+ Record Payment</code></b>, choose Cash/UPI/Bank, and click <b>Auto-Allocate FIFO</b> (or <b>Apply Advance</b>).
                </div>
              </div>

              <h3>Step 6 &mdash; How to Sell at POS Counter (Walk-In vs. Named Customer)</h3>
              <p>Open <b>Sales &rsaquo; POS / Sales</b> and follow the matching workflow below:</p>

              <div class='walkin-box'>
                <b>Option A: Walk-In Customer Sale (Fast Counter Cash/UPI Sale — Spare Parts, Helmets, Quick Checkout)</b>
                <ol>
                  <li><b>Leave Customer on default <code>Walk-in Customer</code>:</b> No need to add a customer profile or phone number.</li>
                  <li><b>Add Items:</b> Click category pills (<i>Scooters</i>, <i>Batteries</i>, <i>Parts</i>, <i>Accessories</i>) or search/scan barcode and click <b><code>+ Add</code></b> (or click the item card).</li>
                  <li><b>Optional Edits:</b> Use <code>-</code> / <code>+</code> to change quantity, click the <b>Pen (&#9998;) icon</b> beside a line price or beside <i>Discount</i> to set any custom price/discount, or switch the <b>GST dropdown</b> (<code>0%–28%</code> or <b><code>Custom...</code></b>).</li>
                  <li><b>Collect Payment:</b> Under <i>Collect Payment</i> on the right, pick <b>Cash</b>, <b>UPI</b>, <b>Card</b>, or <b>Bank</b> (or click <i>Split Payment Across Multiple Modes</i>) and verify the received amount.</li>
                  <li><b>Finish &amp; Print:</b> Click <b><code>Complete Sale &amp; Generate Invoice</code></b> &rarr; Print Preview opens for <b>80mm Thermal Slip</b> or <b>A4 Tax Invoice PDF</b>.</li>
                </ol>
                <i>Tip: All anonymous counter bills share the <code>Walk-in Retail Customer</code> account. Use Option B whenever selling an EV Scooter for RTO/warranty or when the buyer needs a named bill or pending credit balance.</i>
              </div>

              <div class='cust-box'>
                <b>Option B: Registered / Named Customer Sale (EV Scooters, B2B/GST Bills, Split/Credit Pay, RTO &amp; Service)</b>
                <ol>
                  <li><b>Add or Pick the Customer:</b>
                    <br>&bull; <i>Already registered:</i> Select them from the <b>Customer</b> dropdown at the top of <b>POS / Sales</b> (shows their live <code>Ledger Bal</code>).
                    <br>&bull; <i>New customer right at the counter:</i> Click the green <b><code>+</code></b> button next to the Customer dropdown (or add them via <b>Sales &rsaquo; Customers &rsaquo; <code>+ Add Customer</code></b>), enter <b>Name</b>, <b>Phone</b>, optional Address &amp; any <b>GSTIN / Tax ID</b>, then save.</li>
                  <li><b>Select EV Scooter VIN &amp; Items:</b> Click an EV Scooter model &rarr; pick the exact physical scooter from the <code>in_stock</code> popup (displays <b>Chassis/VIN, Motor No, Battery No, Color</b>). Add accessories/helmets/chargers to the same bill if needed.</li>
                  <li><b>Add On-Road Charges &amp; Notes (if selling EV):</b> Open the right-hand <b>On-Road Price</b> tab to include <b>RTO, Insurance, RSA/Warranty, Accessories</b>, or deduct an <b>EV Govt Subsidy</b>. Use the <b>Notes</b> tab for financier/delivery remarks.</li>
                  <li><b>Collect Full, Split, or Partial Payment:</b> Pick one mode or click <b>Split Payment Across Multiple Modes</b> (e.g., Cash down-payment + UPI + Bank Finance/Loan). Enter full amount <i>or</i> enter less than Grand Total to automatically record the remainder as <b>Balance Due (Partial)</b> under this customer's ledger.</li>
                  <li><b>Complete &amp; Generate A4 Invoice:</b> Click <b><code>Complete Sale &amp; Generate Invoice</code></b> to deduct stock, mark that VIN <code>sold</code>, create the vehicle's ownership profile, and export the A4 Tax Invoice PDF.</li>
                  <li><b>After-Sale Tracking:</b> Update vehicle Plate #, Insurance &amp; RC/Delivery status in <b>Sales &rsaquo; Invoices &rsaquo; <code>Save Tracking Details</code></b>; collect pending EMIs/dues anytime in <b>Invoices</b> or <b>Finance &rsaquo; Accounting</b>; and open repair/warranty Job Cards against that VIN in <b>After-Sales &rsaquo; Service &amp; Warranty</b>.</li>
                </ol>
              </div>

              <div class='step-box'>
                <b>Step 7 &mdash; Daily Leads, Service &amp; Evening Closing</b>
                <br>&bull; Log test rides &amp; showroom visitors in <b>After-Sales &rsaquo; CRM &amp; Leads</b>.
                <br>&bull; Check <b>Finance &rsaquo; Reports &rsaquo; Cash &amp; Daily Register</b> at closing so physical drawer cash matches software cash.
                <br>&bull; Create a quick backup via <b>Settings &rsaquo; Database &amp; Safety &rsaquo; Create Backup Now</b> (or USB Backup).
              </div>
            </div>
            """,
            "basics": """
            <div class='card'>
              <h2>0. New to Business or Billing Software? Simple Concepts First</h2>
              <div class='why'><b>Why read this first:</b> Every page in Falcon EV follows simple real-world shop rules. Understanding these 7 terms makes the entire app effortless:</div>
              <ul>
                <li><b>Suppliers (Vendors) vs. Customers:</b> <i>Suppliers</i> are the factories/distributors you <b>buy</b> scooters and spare parts from. <i>Customers</i> are walk-in or retail buyers who <b>buy</b> scooters/parts/service from your showroom.</li>
                <li><b>Purchase Bill vs. Sales Invoice:</b> A <i>Purchase Bill</i> is the bill your supplier sends you when stock arrives (adds stock &amp; records money you owe). A <i>Sales Invoice</i> is the bill you give a buyer at checkout (deducts stock &amp; records money earned).</li>
                <li><b>Payable vs. Advance vs. Receivable:</b>
                  <br>&bull; <i>Supplier Payable:</i> Unpaid money you still owe a vendor for posted bills.
                  <br>&bull; <i>Supplier Advance:</i> Extra money you paid a vendor before receiving bills (like prepaid wallet credit you can apply later).
                  <br>&bull; <i>Customer Receivable (Due):</i> Pending balance a customer promised to pay later on a partial/credit invoice.</li>
                <li><b>GST (CGST+SGST vs. IGST) &amp; ITC:</b>
                  <br>&bull; Buying or selling <b>inside the same state</b> splits GST equally into <b>CGST + SGST</b> (e.g., 5% = 2.5% CGST + 2.5% SGST).
                  <br>&bull; Buying or selling <b>across state borders</b> uses single <b>IGST</b> (e.g., 5% IGST).
                  <br>&bull; <b>Input Tax Credit (ITC):</b> GST you already paid suppliers on purchases reduces the GST you pay the government on customer sales.</li>
                <li><b>Serialized Vehicles vs. Bulk Parts:</b> Spare parts (helmets, brake pads) are counted by <i>quantity</i> (e.g., 20 pcs). Every <b>EV Scooter</b> is unique and tracked one-by-one by its <b>Chassis/VIN</b>, <b>Motor No</b>, and <b>Battery No</b> for RTO registration, theft protection, and battery warranty.</li>
                <li><b>Debit Note vs. Credit Note:</b> A <i>Credit Note</i> reduces a customer's bill when they return an item or get a refund. A <i>Debit Note</i> reduces a supplier's bill when you return goods or claim a vendor price correction.</li>
                <li><b>Opening Cash Float:</b> Physical cash kept in the cash drawer every morning for making change so evening cash counts match the Daily Cash Register.</li>
              </ul>
            </div>
            """,
            "dashboard": """
            <div class='card'>
              <h2>1. Dashboard</h2>
              <div class='why'><b>Why this page exists:</b> Your morning 10-second health check. Instead of opening five reports, see today's sales, receivables, stock levels, and latest transactions on one uncluttered screen.</div>
              <ul>
                <li><b>Top 4 KPI Cards:</b> Show live headline metrics &mdash; Period Revenue / Sales, Units &amp; Orders, Pending Dues / Cash collected, and Ready-to-Sell Fleet / Stock status.</li>
                <li><b>Sales Trend Chart (<code>Revenue</code> / <code>Units Sold</code> toggle):</b> Switch between money earned (<code>Revenue</code>) and number of scooters/orders billed (<code>Units Sold</code>) to spot busy days or slow weeks.</li>
                <li><b>Reports &rarr; button:</b> Shortcut straight to <i>Finance &rsaquo; Reports</i> for detailed tax, cash drawer, and stock valuation sheets.</li>
                <li><b>Recent Activity &amp; <code>All Invoices &rarr;</code>:</b> Lists latest customer bills with status; click <code>All Invoices &rarr;</code> to jump directly to <i>Sales &rsaquo; Invoices</i>.</li>
                <li><b>Showroom Snapshot Strip:</b> Bottom summary bar showing quick operational counts (in-stock EVs, open service jobs, active leads, low-stock alerts).</li>
              </ul>
            </div>
            """,
            "setup": """
            <div class='card'>
              <h2>2. System &rsaquo; Settings (First-Time &amp; Store Control Center)</h2>
              <div class='why'><b>Why this page exists:</b> Set up your showroom identity, tax state, printers, backups, and purchase limits once so every invoice, ledger, and tax calculation works automatically.</div>

              <h3>Tab 1: Showroom Profile &amp; Legal</h3>
              <ul>
                <li><b>Showroom Name, Tagline, Address, Phone &amp; Email:</b> Printed cleanly at the top of every Customer A4 Invoice, Thermal Slip, Service Bill, and Statement PDF.</li>
                <li><b>GSTIN / Tax ID &amp; State Code Dropdown:</b> Select your state (e.g., <code>27 - Maharashtra</code>). Enter an optional standard 15-digit GSTIN (auto-selects matching state) or any custom Tax ID up to 32 characters without restrictions. This tells the software whether a customer/supplier bill is same-state (<b>CGST+SGST</b>) or out-of-state (<b>IGST</b>).</li>
                <li><b>Bank Name, Account No, IFSC &amp; UPI ID:</b> Printed on invoices so customers can pay by NEFT/RTGS or scan/pay via UPI.</li>
                <li><b><code>Change Logo...</code> &amp; <code>Reset Defaults</code>:</b> Upload your showroom logo for bills/receipts, or restore sample defaults.</li>
              </ul>

              <h3>Tab 2: Invoicing &amp; Hardware</h3>
              <ul>
                <li><b>Invoice Prefix (e.g., <code>INV</code>), Starting # &amp; Terms:</b> Controls auto-generated bill numbers (<code>INV-00001</code>) and warranty notes printed at the bottom of invoices.</li>
                <li><b><code>Configure Printer &amp; Slip Sizes...</code>:</b> Pick default printer and switch between <b>A4 Tax Invoice</b> (for scooters/RTO) and <b>80mm Thermal Roll</b> (fast counter spare-part slips).</li>
                <li><b><code>Test Thermal Receipt</code> / <code>Test A4 Invoice</code>:</b> Open/test print preview before billing real customers.</li>
              </ul>

              <h3>Tab 3: Database &amp; Safety</h3>
              <ul>
                <li><b><code>Create Backup Now</code> &amp; <code>Open Folder</code>:</b> Saves a safe timestamped copy of your entire database into <code>backups/</code>. Always click before major edits.</li>
                <li><b><code>Backup to USB / Pen Drive...</code>:</b> Copies a backup directly onto an external pen drive or folder in case of computer damage.</li>
                <li><b><code>Restore from Backup...</code>:</b> Replaces current data from an earlier backup file if someone deleted/entered wrong data.</li>
                <li><b>Offline Licensing (<code>Copy</code>, <code>Load .lic File...</code>, <code>Verify &amp; Activate License Token</code>, <code>Deactivate License</code>):</b> Locks commercial activation offline to this showroom PC using your Machine Fingerprint, without needing internet.</li>
                <li><b><code>Reset Database to Production State...</code>:</b> Danger zone! Wipes practice/test entries (leaving showroom settings clean) when starting live business. Protected by confirmation popup.</li>
              </ul>

              <h3>Tab 4: Procurement &amp; Tax Policies</h3>
              <ul>
                <li><b>Optional Daily Cash Warning Limit (default &#8377; 0 = Unlimited):</b> Payments of any cash amount are allowed without blocking. If desired, enter a per-supplier daily cash threshold so the voucher logs an informational note when exceeded.</li>
                <li><b>Default Freight GST % &amp; Other Charges Rules:</b> Saves time when entering transport/delivery GST on Purchase Bills, then click <b>Save Procurement Policies</b>.</li>
              </ul>

              <h3>Tab 5: Help &amp; User Guide</h3>
              <ul>
                <li><b>Topic Dropdown &amp; <code>Pop Out Guide Window</code>:</b> Filter help by module or pop out a floating window so you can read instructions side-by-side while billing or purchasing.</li>
              </ul>
            </div>
            """,
            "catalog": """
            <div class='card'>
              <h2>3. Inventory Module (Vehicles &amp; Stock Management)</h2>

              <h3>A. Inventory &rsaquo; Vehicles (<code>pages/vehicles</code>)</h3>
              <div class='why'><b>Why this page exists:</b> Every electric scooter has a unique Chassis/VIN, Motor number, Battery number, and Colour. This page tracks each physical scooter separately from bulk spare parts.</div>
              <ul>
                <li><b>Status Tracking (<code>in_stock</code>, <code>reserved</code>, <code>sold</code>, <code>demo</code>, <code>damaged</code>, <code>returned_to_supplier</code>):</b> Know instantly which scooters are ready to sell on the showroom floor vs. used for test drives (<code>demo</code>) or already sold.</li>
                <li><b><code>+ Add Vehicle Unit</code>:</b> Manually register an opening scooter if you already had scooters in stock before installing this software. <i>(New purchases should come via Purchase Bills so supplier payables and costs stay accurate.)</i></li>
                <li><b><code>Change Status</code>:</b> Mark an in-stock scooter as <code>demo</code> (for customer test rides), <code>reserved</code> (booking token taken), or <code>damaged</code> (not for sale).</li>
                <li><b><code>Export CSV</code>:</b> Download the full fleet serial register (VIN, Motor, Battery, Color, Status) for insurance, bank stock audits, or RTO records.</li>
              </ul>

              <h3>B. Inventory &rsaquo; Inventory (Stock Management)</h3>
              <div class='why'><b>Why this page exists:</b> Your master catalog of everything you sell &mdash; EV Scooter models, Spare Parts, Accessories, and Service charges &mdash; with pricing, GST %, stock counts, and barcodes.</div>
              <ul>
                <li><b><code>+ Add Item</code> / <code>Edit</code>:</b> Create products with Category (<b>EV Scooter</b>, <b>Spare Part</b>, <b>Accessory</b>, <b>Service</b>), <b>SKU/Barcode</b> (<code>Generate</code> auto-creates a barcode), <b>HSN Code</b> (government tax code, e.g., <code>8711</code> / <code>87116090</code>), <b>Purchase Cost</b>, <b>Selling Price</b>, <b>GST Rate %</b>, and <b>Low Stock Alert</b> level.</li>
                <li><i>Crucial Beginner Rule:</i> When creating a new <b>EV Scooter</b> model, keep Initial Stock at <code>0</code>! Receive actual scooters through a <b>Purchase Bill</b> so serial numbers and costs match automatically.</li>
                <li><b><code>Stock In (Intake)</code> &amp; <code>Stock Out (Issue)</code>:</b> Fast manual entry for spare parts/accessories arriving without a bill, or issuing workshop consumables/damaged items out of stock (never use this to cheat EV scooter serials).</li>
                <li><b><code>Adjust Stock</code>:</b> Correct physical shelf count after stock-taking (e.g., counted 18 instead of 20) with a mandatory audit reason.</li>
                <li><b><code>Movement History</code>:</b> Audit log showing every single +IN and -OUT change, who/what bill caused it, and before/after quantities.</li>
                <li><b><code>Barcode</code>:</b> Print/view scannable barcode stickers to paste on spare part boxes and helmets for 1-second POS scanning.</li>
                <li><b><code>Export CSV</code>:</b> Export entire inventory price list and current quantities to Excel.</li>
              </ul>
            </div>
            """,
            "suppliers": """
            <div class='card'>
              <h2>4. Suppliers Module (Vendor Master, Passbook &amp; Analytics)</h2>

              <h3>A. Suppliers &rsaquo; Supplier Directory</h3>
              <div class='why'><b>Why this page exists:</b> Your vendor address book and credit profile. Add each EV manufacturer, charger/battery distributor, or spare-part wholesaler once before recording bills.</div>
              <ul>
                <li><b>KPI Cards:</b> Show total registered vendors, active vendors, total unpaid payables across all suppliers, and total unadjusted vendor advances.</li>
                <li><b>Search &amp; Filters (Type / Status):</b> Quickly find OEM Manufacturers, Spare Part Distributors, or Active vs. Inactive vendors.</li>
                <li><b><code>+ Add Supplier</code> / <code>Edit</code>:</b> Save Company Name, Supplier Code, Type, Contact Person, Phone/Email, State, optional GSTIN / Tax ID (any format up to 32 chars, shows verified badge on valid 15-digit GSTIN), and optional <b>Opening Payable / Advance Balance</b> when migrating from registers.</li>
                <li><b>Row Actions &mdash; <code>Edit</code> / <code>Pay</code> / <code>Deactivate</code> (or <code>Activate</code>):</b> Update vendor details, jump directly into recording a payment to that vendor, or hide discontinued suppliers without deleting past history.</li>
              </ul>

              <h3>B. Suppliers &rsaquo; Supplier Ledger</h3>
              <div class='why'><b>Why this page exists:</b> Works like a bank passbook for a single supplier &mdash; verify opening balance, every bill, every payment, returns, and adjustments in date order.</div>
              <ul>
                <li><b>Supplier Dropdown &amp; Date Presets (<code>This Month</code>, <code>This FY</code>, <code>All Time</code>):</b> Filter transactions cleanly by period to match the vendor's monthly statement.</li>
                <li><b><code>+ New Bill</code> / <code>Record Payment</code>:</b> Shortcut buttons right from the vendor statement screen.</li>
                <li><b><code>Export PDF</code> / <code>Export CSV</code>:</b> Share a clean reconciliation statement with your supplier over WhatsApp/email if balances ever disagree.</li>
              </ul>

              <h3>C. Suppliers &rsaquo; Supplier Reports</h3>
              <div class='why'><b>Why this page exists:</b> Helps owners control cash outflow and claim full GST credits.</div>
              <ul>
                <li><b>Payables Ageing:</b> Breaks down unpaid vendor bills by age (<code>0-30</code>, <code>31-60</code>, <code>61-90</code>, <code>90+ days</code>) so overdue OEM bills never freeze your scooter supply.</li>
                <li><b>Purchase Register &amp; Input GST (ITC) Summary:</b> Summarizes all purchase taxable value, CGST/SGST/IGST credits earned for your CA/GSTR-2B check.</li>
                <li><b><code>Export CSV</code> / <code>Print PDF Report</code>:</b> Download or print vendor reports for your accountant.</li>
              </ul>
            </div>
            """,
            "purchase": """
            <div class='card'>
              <h2>5. Purchases Module (Buying Stock &amp; Paying Vendors)</h2>

              <h3>A. Purchases &rsaquo; Purchase Overview</h3>
              <div class='why'><b>Why this page exists:</b> Your daily purchasing dashboard &mdash; shows what bills came in, what payments went out, and which bills are overdue today.</div>
              <ul>
                <li><b><code>+ New Bill</code> &amp; <code>Record Payment</code>:</b> Quick launch buttons without switching pages.</li>
                <li><b>Date Filters (<code>From</code> / <code>To</code>, <code>This Month</code>, <code>This FY</code>, <code>All Time</code>, <code>Refresh</code>):</b> Filter summary cards and tables by period.</li>
                <li><b>3 Tabs:</b> <i>Recent Purchase Bills</i> (latest inward stock invoices), <i>Recent Supplier Payments</i> (vouchers paid), and <i>Overdue Bills Alert Queue</i> (click <code>Pay Now</code> right beside an overdue bill).</li>
              </ul>

              <h3>B. Purchases &rsaquo; Purchase Bills</h3>
              <div class='why'><b>Why this page exists:</b> The <b>most important inward screen</b>. Entering vendor bills here updates stock quantities, registers individual EV Scooter Chassis/VINs, calculates true landed cost, records Input GST ITC, and adds Vendor Payable all in one safe step.</div>
              <ul>
                <li><b><code>+ New Purchase Bill</code>:</b> Choose Supplier, enter their Bill/Invoice #, Bill Date, and Due Date. GST mode (<b>CGST+SGST</b> vs. <b>IGST</b>) auto-detects from Showroom State vs. Supplier State.</li>
                <li><b><code>+ Add EV Scooter</code>:</b> Add scooter models, quantity, cost rate, discount %, and click <b>Serials (0/N)</b> to type/scan each unit's <b>Chassis/VIN</b>, <b>Motor No</b>, <b>Battery No</b>, Charger No, and Colour.</li>
                <li><b><code>+ Add Spare Part / Other</code>:</b> Add non-serialized items (batteries, helmets, mirrors, chargers) along with Freight/Transport &amp; Other Charges.</li>
                <li><b><code>Save as Draft</code> vs. <code>Post Purchase Bill</code>:</b> <i>Save Draft</i> saves work-in-progress without changing stock or accounts (you can <code>Edit</code> or <code>Delete</code> drafts). <i>Post Purchase Bill</i> locks the inward entry and adds stock + accounting entries.</li>
                <li><b>Posted Row Actions &mdash; <code>View</code> / <code>Pay Bill</code> / <code>Cancel</code>:</b> Inspect bill breakdown, immediately settle that bill, or void a mistakenly posted bill (if units aren't already sold).</li>
              </ul>

              <h3>C. Purchases &rsaquo; Supplier Payments</h3>
              <div class='why'><b>Why this page exists:</b> Record money paid to vendors and apply advances against specific bills so every bill shows Paid / Partial / Unpaid accurately.</div>
              <ul>
                <li><b><code>+ Record Payment</code>:</b> Pick Supplier, add one or more payment methods via <code>+ Add Tender Line</code> (e.g., Bank Transfer + UPI + Cash), then either type bill amounts manually or click <code>Auto-Allocate FIFO</code> to automatically pay oldest unpaid bills first.</li>
                <li><b><code>Apply Advance</code>:</b> If you already paid a supplier extra advance earlier, use this button to knock off a new Purchase Bill without spending fresh cash.</li>
                <li><b>Row Actions &mdash; <code>View</code>, <code>PDF</code>, <code>Reverse</code> &amp; <code>Export CSV</code>:</b> Print/share payment voucher PDFs or reverse an erroneous payment voucher cleanly.</li>
              </ul>

              <h3>D. Purchases &rsaquo; Purchase Returns</h3>
              <div class='why'><b>Why this page exists:</b> Use when returning defective or unsold scooters/parts back to the supplier against a Debit Note.</div>
              <ul>
                <li><b><code>+ New Purchase Return</code>:</b> Pick the original posted Purchase Bill, enter return quantities for parts or click <b>Select Units</b> to pick exact defective Scooter Chassis/VINs, then click <b>Post Purchase Return</b>. Automatically deducts stock, marks vehicles <code>returned_to_supplier</code>, and reduces Supplier Payable + Input GST.</li>
                <li><b>Row Actions:</b> <code>Export Debit Note PDF</code> to send official return proof to the vendor, or <code>Cancel / Reverse Return</code> if created by mistake.</li>
              </ul>

              <h3>E. Purchases &rsaquo; Supplier Adjustments</h3>
              <div class='why'><b>Why this page exists:</b> Adjust supplier money balance <i>without moving physical stock</i> (for example: supplier gave a post-billing scheme discount, rate correction, or warranty credit).</div>
              <ul>
                <li><b><code>+ New Adjustment</code>:</b> Choose Supplier, Debit Note / Credit adjustment type, amount, GST effect, and reason, then Post.</li>
                <li><b><code>Export Debit Note PDF</code> / <code>Cancel / Reverse Adjustment</code> / <code>Export CSV</code>:</b> Download official PDF or cleanly reverse mistakes.</li>
              </ul>
            </div>
            """,
            "sell": """
            <div class='card'>
              <h2>6. Sales Module (POS / Sales Counter, Invoices &amp; Customers)</h2>

              <h3>A. Sales &rsaquo; POS / Sales (Point of Sale Counter)</h3>
              <div class='why'><b>Why this page exists:</b> Designed for fast counter checkout &mdash; build a customer bill in under a minute whether selling an EV Scooter with RTO/Insurance or a &#8377; 500 spare part.</div>
              <ul>
                <li><b>Customer Selector &amp; <code>+</code> Button:</b> Choose an existing customer, click <code>+</code> to quick-create a buyer right at the counter (no need to leave POS!), or keep <i>Walk-in Retail Customer</i> for small cash accessory sales.</li>
                <li><b>Quick-Add Item Bar, Category Filter &amp; Barcode Scan:</b> Filter by <i>All Categories</i>, <i>EV Scooters</i>, <i>Batteries</i>, <i>Spare Parts</i>, or <i>Accessories</i>, type a product name/model in the Quick-Add dropdown and click <b>+ Add</b> (or scan a barcode/chassis) to add items directly to the bill.</li>
                <li><b>Assigning EV Scooter VIN Popup:</b> Clicking any EV Scooter pops up a list of available <code>in_stock</code> scooters showing <b>Chassis/VIN</b>, <b>Motor No</b>, <b>Battery No</b>, and <b>Colour</b>. Pick the exact physical scooter being delivered &mdash; its row quantity stays locked to <code>1</code> because each VIN is unique.</li>
                <li><b>Cart Controls (<code>-</code> / <code>+</code> / Remove):</b> Adjust spare-part quantities easily. Clicking a non-scooter item adds/increments quantity.</li>
                <li><b>Right Panel Tabs &mdash; <code>Payment</code>, <code>On-Road Price</code>, <code>Notes</code>:</b>
                  <br>&bull; <b>Payment Tab:</b> Pick 1-click mode (<i>Cash</i>, <i>UPI</i>, <i>Card</i>, <i>Bank Transfer</i>, <i>Finance/Loan</i>) OR click <b>Split Payment Across Multiple Modes</b> (for example: &#8377; 20,000 Cash down-payment + &#8377; 15,000 UPI + &#8377; 60,000 Loan). Enter less than Grand Total to leave balance as Pending Due (use a Named Customer for easy per-buyer credit follow-up), or enter extra Cash tendered and the app calculates Customer Change automatically.
                  <br>&bull; <b>On-Road Price Tab:</b> When selling a scooter, add optional pass-through charges &mdash; <b>RTO Registration</b>, <b>Insurance</b>, <b>RSA / Extended Warranty</b>, <b>Extra Accessories</b> &mdash; or deduct an <b>EV Govt Subsidy</b>.
                  <br>&bull; <b>Notes Tab:</b> Add delivery terms, helmet/charger remarks, or financier details printed on the bill.</li>
                <li><b>Bill Summary, Price Edit, GST Dropdown &amp; Discount:</b> Click the <b>Pen (&#9998;) icon</b> beside any item's Price or Discount to adjust amounts (supports massive amounts too). GST % auto-syncs to the product's rate, or choose 0%/5%/12%/18%/28% or <b><code>Custom...</code></b> (up to 1000%).</li>
                <li><b>Bottom Action Buttons:</b>
                  <br>&bull; <code>Complete Sale &amp; Generate Invoice</code>: Saves final bill, deducts stock, marks scooter <code>sold</code>, posts accounting &amp; GST entries, and opens <b>Print Preview</b> (A4 PDF or 80mm Thermal Slip + Zoom/Orientation/Copies controls).
                  <br>&bull; <code>Save as Draft</code>: Holds a quotation/pending cart to complete later without deducting stock.
                  <br>&bull; <code>Clear All</code>: Empties the current cart to start fresh.</li>
              </ul>

              <h3>B. Sales &rsaquo; Invoices</h3>
              <div class='why'><b>Why this page exists:</b> Complete history of every sale &mdash; reprint bills, collect remaining balance on partial/loan invoices, update RTO registration numbers, or process returns.</div>
              <ul>
                <li><b>Search &amp; Filters:</b> Filter by invoice #, customer name, Paid / Partial / Unpaid / Draft status, or date.</li>
                <li><b><code>New Invoice</code>:</b> Create or edit custom/backdated invoices manually with <code>+ Add Item</code> / <code>Save &amp; Export PDF</code>.</li>
                <li><b>Pending Balance Collection (<code>Full</code> button):</b> On Partial/Unpaid bills, collect follow-up Cash/UPI/Loan payouts (click <code>Full</code> to auto-fill remaining balance).</li>
                <li><b><code>A4 Invoice PDF</code> &amp; <code>80mm Thermal Slip</code>:</b> Print or save clean Tax Invoices and counter slips anytime via Print Preview.</li>
                <li><b><code>Save Tracking Details</code> (RTO &amp; Delivery):</b> Enter vehicle registration plate number once RTO approves it, insurance policy #, RC card status, and delivery status.</li>
                <li><b><code>Vehicle Profile &amp; History</code> &amp; Credit Notes:</b> View complete ownership/service timeline for sold scooters, or issue a <b>Credit Note</b> when a buyer returns an item or cancels.</li>
              </ul>

              <h3>C. Sales &rsaquo; Customers</h3>
              <div class='why'><b>Why this page exists:</b> Permanent buyer directory for repeat spare-part buyers, EMI follow-ups, GST B2B invoicing, and service reminders.</div>
              <ul>
                <li><b><code>Add Customer</code> / View Details:</b> Store Name, Phone, Email, Address, State, and Customer GSTIN (for commercial fleet/B2B buyers), plus inspect purchase history and unpaid dues.</li>
              </ul>
            </div>
            """,
            "aftersales": """
            <div class='card'>
              <h2>7. After-Sales Module (Service Workshop &amp; Showroom CRM)</h2>

              <h3>A. After-Sales &rsaquo; Service &amp; Warranty</h3>
              <div class='why'><b>Why this page exists:</b> Manage post-sale scooter repairs, free/paid periodic servicing, battery/motor warranty jobs, and workshop billing in one place.</div>
              <ul>
                <li><b><code>New Job Card</code>:</b> Select Customer and their EV Scooter Chassis/VIN, record odometer km, customer complaints, technician name, work performed, and status (<code>OPEN</code>, <code>IN_PROGRESS</code>, <code>WAITING_PARTS</code>, <code>COMPLETED</code>, <code>DELIVERED</code>).</li>
                <li><b>Labor + <code>+ Add Part</code> + Discount &amp; GST %:</b> Bill workshop labor plus spare parts taken automatically from Inventory stock.</li>
                <li><b><code>Full Pay</code>, <code>Save Job Card</code> &amp; <code>Save &amp; Print Bill (PDF)</code>:</b> Keep an open job card while the mechanic works; once marked <code>COMPLETED</code>/<code>DELIVERED</code>, stock deducts, odometer updates, workshop revenue &amp; GST post to GL, and you can print a Service Tax Bill.</li>
                <li><b><code>Refresh</code> / <code>Export CSV</code>:</b> Review open workshop bay load or export service history.</li>
              </ul>

              <h3>B. After-Sales &rsaquo; CRM &amp; Leads</h3>
              <div class='why'><b>Why this page exists:</b> Most scooter buyers visit once, take a test ride, compare models, and buy days later. CRM stops walk-in leads from being forgotten.</div>
              <ul>
                <li><b>Tab 1 &mdash; Sales Pipeline &amp; Deals:</b> Click <code>Add Lead</code> to log visitor name, phone, interested EV model, expected budget, and follow-up date. Move prospects across stages (<code>NEW &rarr; CONTACTED &rarr; TEST_DRIVE &rarr; QUOTATION &rarr; WON / LOST</code>) and convert <b>WON</b> leads into Customers in one click.</li>
                <li><b>Tab 2 &mdash; Test Drives &amp; Vehicle Demos:</b> Click <code>Confirm Test Drive</code> to book a test ride against an available <code>demo</code> / <code>in_stock</code> scooter, recording rider ID/license and demo feedback.</li>
              </ul>
            </div>
            """,
            "finance": """
            <div class='card'>
              <h2>8. Finance Module (Accounting Ledgers, Reports &amp; GST Tax)</h2>

              <h3>A. Finance &rsaquo; Accounting</h3>
              <div class='why'><b>Why this page exists:</b> Track who owes you money and whom you owe money to &mdash; with clear debit/credit passbooks for every Customer and Supplier.</div>
              <ul>
                <li><b>Customer Ledger (Receivables) Tab:</b> Pick a customer, search or filter by dates (<code>This Month</code>, <code>This FY</code>, <code>All Time</code>), see every Invoice (Debit) and Payment/Credit Note (Credit), click <b>Record Customer Payment</b> with <code>Auto-Allocate (Oldest First)</code>, or export <b>PDF Statement</b> / <b>CSV</b>.</li>
                <li><b>Supplier Ledger (Payables) Tab:</b> Inspect vendor statement rows, total purchases vs. paid vs. due/advance, click <b>Record Supplier Payment</b>, or export <b>PDF Statement</b> / <b>CSV</b>.</li>
              </ul>

              <h3>B. Finance &rsaquo; Reports</h3>
              <div class='why'><b>Why this page exists:</b> End-of-day cash reconciliation, profit/model performance tracking, stock value reporting, and monthly GST/CA tax returns.</div>
              <ul>
                <li><b>Header Controls &mdash; Date Filters, <code>Refresh</code>, <code>Export CSV</code> &amp; <code>Opening Float</code>:</b> Pick any date range (Today, Month, FY, Custom) to analyze business numbers, and set your morning <b>Opening Float</b> cash baseline.</li>
                <li><b>Tab 1 &mdash; Cash &amp; Daily Register:</b> Balances physical drawer cash: <i>Opening Float + Cash Sales &minus; Cash Refunds &minus; Cash Paid to Suppliers = Expected Closing Drawer Cash</i>, plus digital collections (UPI/Card/Bank/Loan).</li>
                <li><b>Tab 2 &mdash; Sales Analytics:</b> Shows daily revenue trends, <i>By EV Model</i> performance, <i>By Category</i> split, <i>Top Customers</i>, and <i>Estimated Gross Profit</i>.</li>
                <li><b>Tab 3 &mdash; Stock Valuation:</b> Shows total capital locked in stock at Cost Price vs. potential Retail Sale Value, plus a <i>Low-Stock Alert</i> list telling you what to reorder.</li>
                <li><b>Tab 4 &mdash; Tax &amp; Financials (GL):</b> Built for your Chartered Accountant &mdash; <b>GSTR-1 Outward Supplies</b>, <b>HSN Summary</b>, <b>GST Output vs. Input Liability Reconciliation</b>, and the double-entry <b>Trial Balance</b> (verify Total Debit = Total Credit).</li>
              </ul>
            </div>
            """,
        }

        flow_banner = """
        <div class='flow'>
          <b>End-to-End Showroom Flow:</b>
          Configure <b>Settings</b> (Profile, State &amp; GSTIN) &rarr;
          Add <b>Suppliers</b> &amp; <b>Products</b> (EV qty = 0) &rarr;
          Post <b>Purchase Bills</b> (with Scooter VINs) &rarr;
          Pay Vendors in <b>Supplier Payments</b> &rarr;
          Bill Buyers in <b>POS / Sales</b> &rarr;
          Track <b>RTO, Service &amp; CRM</b> &rarr;
          Reconcile Cash &amp; GST in <b>Accounting &amp; Reports</b>
        </div>
        """

        if topic == "all":
            order = ["quickstart", "basics", "dashboard", "setup", "catalog", "suppliers", "purchase", "sell", "aftersales", "finance"]
            body_html = flow_banner + "".join(blocks[k] for k in order)
        else:
            body_html = flow_banner + blocks.get(topic, "")

        return f"""
        <html>
        <head>
          <style>
            body {{ font-family: -apple-system, 'Segoe UI', Arial, sans-serif; color: #1E293B; background: #F8FAFC; margin: 0; padding: 4px; font-size: 13px; line-height: 1.55; }}
            .flow {{ background: #ECFDF5; border: 1.5px solid #A7F3D0; color: #065F46; border-radius: 8px; padding: 10px 14px; margin-bottom: 14px; font-size: 12.5px; }}
            .why {{ background: #EFF6FF; border: 1px solid #BFDBFE; color: #1E3A8A; border-radius: 6px; padding: 8px 12px; margin: 6px 0 10px 0; font-size: 12.5px; }}
            .step-box {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-left: 4px solid #059669; border-radius: 6px; padding: 8px 12px; margin: 8px 0; }}
            .walkin-box {{ background: #F0FDF4; border: 1px solid #BBF7D0; border-left: 4px solid #16A34A; border-radius: 6px; padding: 10px 14px; margin: 8px 0; }}
            .cust-box {{ background: #EFF6FF; border: 1px solid #BFDBFE; border-left: 4px solid #2563EB; border-radius: 6px; padding: 10px 14px; margin: 8px 0; }}
            .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 14px 18px; margin-bottom: 12px; }}
            h2 {{ margin: 0 0 8px 0; font-size: 15px; color: #0F172A; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px; }}
            h3 {{ margin: 12px 0 4px 0; font-size: 13.5px; color: #047857; }}
            p {{ margin: 8px 0 4px 0; font-size: 13px; color: #0F172A; }}
            ul, ol {{ margin: 4px 0 8px 18px; padding: 0; }}
            li {{ margin-bottom: 6px; }}
            code {{ background: #F1F5F9; color: #0F172A; padding: 1px 5px; border-radius: 4px; font-family: Menlo, Consolas, monospace; font-size: 12px; }}
          </style>
        </head>
        <body>{body_html}</body>
        </html>
        """

    def _create_help_viewer_widget(self, include_popout: bool = True) -> QWidget:
        """Build a reusable help viewer with topic selector and optional pop-out button."""
        container = QWidget()
        container.setStyleSheet("background-color: #F8FAFC;")
        lay = QVBoxLayout(container)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)

        lbl = QLabel("Topic:")
        lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #334155;")
        top.addWidget(lbl)

        topic_combo = QComboBox()
        for key, label in self._get_help_sections():
            topic_combo.addItem(label, key)
        topic_combo.setMinimumWidth(300)
        topic_combo.setStyleSheet("background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px; padding: 5px 10px; font-weight: 600; color: #0F172A;")
        top.addWidget(topic_combo, 1)

        if include_popout:
            pop_btn = QPushButton("Pop Out Guide Window")
            pop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pop_btn.setStyleSheet("""
                QPushButton {
                    background-color: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE;
                    border-radius: 6px; padding: 6px 14px; font-size: 12px; font-weight: 700;
                }
                QPushButton:hover { background-color: #DBEAFE; }
            """)
            pop_btn.clicked.connect(lambda: self._open_help_window(topic_combo.currentData()))
            top.addWidget(pop_btn)

        lay.addLayout(top)

        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setStyleSheet("QTextBrowser { background-color: #F8FAFC; border: none; }")
        browser.setHtml(self._build_help_html("all"))
        topic_combo.currentIndexChanged.connect(
            lambda: browser.setHtml(self._build_help_html(topic_combo.currentData() or "all"))
        )
        lay.addWidget(browser, 1)

        container._topic_combo = topic_combo
        container._browser = browser
        return container

    def _build_help_tab(self) -> QWidget:
        return self._create_help_viewer_widget(include_popout=True)

    def _open_help_window(self, initial_topic: str = "all"):
        """Open a non-modal floating guide window so users can read steps while using any screen."""
        if getattr(self, "_help_dialog", None) is not None and self._help_dialog.isVisible():
            idx = self._help_dialog._viewer._topic_combo.findData(initial_topic)
            if idx >= 0:
                self._help_dialog._viewer._topic_combo.setCurrentIndex(idx)
            self._help_dialog.raise_()
            self._help_dialog.activateWindow()
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Falcon EV — Interactive User Guide")
        dlg.resize(720, 680)
        dlg.setModal(False)
        dlg.setStyleSheet("background-color: #F8FAFC;")
        v = QVBoxLayout(dlg)
        v.setContentsMargins(0, 0, 0, 0)
        viewer = self._create_help_viewer_widget(include_popout=False)
        idx = viewer._topic_combo.findData(initial_topic)
        if idx >= 0:
            viewer._topic_combo.setCurrentIndex(idx)
        v.addWidget(viewer)
        dlg._viewer = viewer
        self._help_dialog = dlg
        dlg.show()

    def _wrap_tab_scroll(self, cards: list[QWidget]) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background-color: #F8FAFC; border: none;")

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(24, 18, 24, 20)
        body_lay.setSpacing(16)
        for card in cards:
            body_lay.addWidget(card)
        body_lay.addStretch()

        bot_row = QHBoxLayout()
        bot_row.addStretch()
        b_save = QPushButton(" Save All Settings")
        b_save.setIcon(icons.get_icon("save", "#FFFFFF", "#FFFFFF", 15))
        b_save.setCursor(Qt.CursorShape.PointingHandCursor)
        b_save.setFixedHeight(40)
        b_save.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                border-radius: 6px; font-weight: 700; font-size: 13px; padding: 0 20px;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        b_save.clicked.connect(self._save_settings)
        bot_row.addWidget(b_save)
        body_lay.addLayout(bot_row)

        scroll.setWidget(body)
        return scroll

    def _load_settings(self):
        s = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
        self.name_edit.setText(s.get("company_name", "FALCON EV MOTORS"))
        self.tagline_edit.setText(s.get("tagline", "Authorized Electric Scooter Showroom & Service Center"))
        self.phone_edit.setText(s.get("phone", "+91 98765 43210"))
        self.email_edit.setText(s.get("email", "sales@falconev.com"))
        self.addr_edit.setText(s.get("address", "104 Falcon Avenue, EV Tech Park"))
        self.city_edit.setText(s.get("city_state", "Pune, Maharashtra - 411001"))
        gstin_val = s.get("gstin", "27AAACF1234A1Z5")
        self.gstin_edit.blockSignals(True)
        self.gstin_edit.setText(gstin_val)
        self.gstin_edit.blockSignals(False)
        self._select_state_code(s.get("state_code", "27 (MH)") or gstin_val[:2])
        self.bank_name_edit.setText(s.get("bank_name", "HDFC Bank Ltd"))
        self.bank_acc_edit.setText(s.get("bank_account", "50200012345678"))
        self.bank_ifsc_edit.setText(s.get("bank_ifsc", "HDFC0001234"))
        self.upi_id_edit.setText(s.get("upi_id", "falconev@hdfcbank"))
        self.terms_edit.setPlainText(s.get("warranty_terms", "1. Battery warranty valid only with authorized OEM chargers.\n2. Vehicle registration and insurance subject to State RTO approval.\n3. Goods once sold will not be returned."))
        
        tpl = s.get("printer_a4_template") or s.get("invoice_a4_template") or "classic_emerald"
        if hasattr(self, "a4_template_combo"):
            idx = self.a4_template_combo.findData(tpl)
            if idx >= 0:
                self.a4_template_combo.blockSignals(True)
                self.a4_template_combo.setCurrentIndex(idx)
                self.a4_template_combo.blockSignals(False)

        self._refresh_license_display()
        self._refresh_printer_status()

        # Load procurement policy settings
        try:
            pol = db.get_procurement_settings()
            self.spin_cash_limit.setValue(int(pol.get("cash_warning_limit_paise", 0) / 100))
            f_rate = float(pol.get("default_freight_gst_rate", 0.0))
            idx = self.combo_def_freight_gst.findData(f_rate)
            if idx >= 0:
                self.combo_def_freight_gst.setCurrentIndex(idx)
            is_oth_tax = bool(pol.get("other_charges_taxable", 0))
            self.chk_other_charges_taxable.setChecked(is_oth_tax)
            oth_rate = float(pol.get("other_charges_gst_rate", 0.0))
            idx_oth = self.combo_other_charges_gst.findData(oth_rate)
            if idx_oth >= 0:
                self.combo_other_charges_gst.setCurrentIndex(idx_oth)
            self.combo_other_charges_gst.setEnabled(is_oth_tax)
        except Exception:
            pass

    def _select_state_code(self, raw_val: str):
        """Select the state dropdown item matching the 2-digit GST state code."""
        digits = "".join(ch for ch in str(raw_val or "")[:2] if ch.isdigit())
        if len(digits) == 2:
            idx = self.state_code_combo.findData(digits)
            if idx >= 0:
                self.state_code_combo.setCurrentIndex(idx)

    def _on_gstin_changed(self, text: str):
        gstin = text.strip().upper()
        if len(gstin) >= 2 and gstin[:2].isdigit():
            self._select_state_code(gstin[:2])

    def _on_a4_template_changed(self, idx):
        self._refresh_printer_status()

    def _refresh_printer_status(self):
        try:
            pset = printer_manager.get_printer_settings()
            th_w = pset.get("printer_thermal_width_mm", "80")
            th_p = pset.get("printer_thermal_name") or "System Default"
            th_cut = "Auto-Cut Enabled" if str(pset.get("printer_thermal_auto_cut", "1")) in ("1", "true") else "Manual Tear"
            self.lbl_prn_thermal_summary.setText(
                f"Thermal Slip Roll: {int(float(th_w))}mm Width ({th_cut}) — Target Printer: [{th_p}]"
            )

            a4_sz = pset.get("printer_a4_size", "A4")
            a4_or = pset.get("printer_a4_orientation", "Portrait")
            a4_m = pset.get("printer_a4_margin_mm", "10")
            a4_p = pset.get("printer_a4_name") or "System Default"
            tpl_id = self.a4_template_combo.currentData() if hasattr(self, "a4_template_combo") else pset.get("printer_a4_template", "classic_emerald")
            tpl_name = "Classic Emerald"
            if "sapphire" in tpl_id: tpl_name = "Modern Sapphire"
            elif "gold" in tpl_id: tpl_name = "Prestige Luxury"
            self.lbl_prn_a4_summary.setText(
                f"A4 / Full Document: {a4_sz} {a4_or} ({a4_m}mm margins) — Design: {tpl_name} — Target: [{a4_p}]"
            )

            copies = pset.get("printer_default_copies", "1")
            flow = "Interactive Preview Dialog (Default)" if pset.get("printer_flow", "preview") == "preview" else "Instant Direct Print"
            self.lbl_prn_flow_summary.setText(
                f"Print Workflow: {flow} | Default Copies: {copies}"
            )
        except Exception as e:
            self.lbl_prn_thermal_summary.setText(f"Printer Status: {e}")

    def _open_printer_settings(self):
        try:
            dlg = printer_manager.PrinterSettingsDialog(self)
            if dlg.exec():
                self._load_settings()
                self._refresh_printer_status()
                show_toast(self, "Printer Saved", "Hardware & page formats updated successfully", "check_circle")
        except Exception as ex:
            show_friendly_error(self, "Printer Settings Error", ex, context="open printer hardware configuration")

    def _test_thermal_slip(self):
        try:
            pdf_path = printer_manager.generate_sample_thermal_slip()
            show_print_preview(self, pdf_path, "Thermal Receipt Slip (Test)", "thermal")
        except Exception as ex:
            show_friendly_error(self, "Thermal Print Preview Error", ex, context="generate and preview thermal test slip")

    def _test_a4_invoice(self):
        try:
            chosen_tpl = self.a4_template_combo.currentData() if hasattr(self, "a4_template_combo") else None
            pdf_path = printer_manager.generate_sample_a4_invoice(template=chosen_tpl)
            tpl_title = self.a4_template_combo.currentText().split("(")[0].strip() if hasattr(self, "a4_template_combo") else "A4"
            show_print_preview(
                self, pdf_path, f"A4 GST Tax Invoice ({tpl_title})", "a4",
                regenerate_callback=lambda orient: printer_manager.generate_sample_a4_invoice(
                    template=self.a4_template_combo.currentData() if hasattr(self, "a4_template_combo") else None
                )
            )
        except Exception as ex:
            show_friendly_error(self, "A4 Print Preview Error", ex, context="generate and preview A4 test invoice")

    def _save_settings(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Validation", "Company / Showroom name cannot be empty.")
            return

        chosen_tpl = self.a4_template_combo.currentData() if hasattr(self, "a4_template_combo") else "classic_emerald"
        settings = {
            "company_name":   name,
            "tagline":        self.tagline_edit.text().strip(),
            "phone":          self.phone_edit.text().strip(),
            "email":          self.email_edit.text().strip(),
            "address":        self.addr_edit.text().strip(),
            "city_state":     self.city_edit.text().strip(),
            "gstin":          self.gstin_edit.text().strip().upper(),
            "state_code":     self.state_code_combo.currentText().strip(),
            "bank_name":      self.bank_name_edit.text().strip(),
            "bank_account":   self.bank_acc_edit.text().strip(),
            "bank_ifsc":      self.bank_ifsc_edit.text().strip(),
            "upi_id":         self.upi_id_edit.text().strip(),
            "warranty_terms": self.terms_edit.toPlainText().strip(),
            "printer_a4_template": chosen_tpl,
            "invoice_a4_template": chosen_tpl,
        }

        db.save_company_settings(settings)

        # Also persist procurement policies if modified
        try:
            self._save_procurement_policies_internal()
        except Exception:
            pass

        # Update sidebar title if parent window available
        if self._parent_win and hasattr(self._parent_win, "_sidebar"):
            try:
                brand_lbl = self._parent_win._sidebar.findChild(QLabel, "brandTitle")
                if brand_lbl:
                    brand_lbl.setText(name.upper())
            except Exception:
                pass

        show_toast(self, "Settings Saved", "Company profile & invoice defaults updated", "check_circle")
        QMessageBox.information(
            self, "Settings Saved",
            "Company details and invoice settings have been updated successfully!\n"
            "All future generated bills and PDF invoices will use your new details."
        )

    def _save_procurement_policies_internal(self):
        cash_limit_paise = self.spin_cash_limit.value() * 100
        def_fr_rate = float(self.combo_def_freight_gst.currentData() or 0.0)
        oth_taxable = 1 if self.chk_other_charges_taxable.isChecked() else 0
        oth_rate = float(self.combo_other_charges_gst.currentData() or 0.0)

        db.save_procurement_settings({
            "cash_warning_limit_paise": cash_limit_paise,
            "default_freight_gst_rate": def_fr_rate,
            "other_charges_taxable": oth_taxable,
            "other_charges_gst_rate": oth_rate
        })

    def _save_procurement_policies(self):
        try:
            self._save_procurement_policies_internal()
            show_toast(self, "Policies Saved", "Procurement & Tax policies updated successfully", "check_circle")
            QMessageBox.information(self, "Policies Saved", "Procurement, Tax and Section 40A(3) Cash policies updated successfully.")
        except Exception as e:
            show_friendly_error(self, "Save Error", e, context="save procurement policies")

    def _reset_database_to_production(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Confirm Production Database Reset")
        dlg.setFixedSize(500, 290)
        dlg.setStyleSheet("background-color: #FFFFFF;")
        dlay = QVBoxLayout(dlg)
        dlay.setContentsMargins(24, 20, 24, 20)
        dlay.setSpacing(14)

        lbl_warn = QLabel(
            "<b>⚠️ EXTREME CAUTION: RESET TO PRODUCTION STATE</b><br><br>"
            "This will permanently delete all operational records (bills, invoices, payments, job cards, vehicle units, leads, journal entries). "
            "Master catalogues (company profile, accounts, products, suppliers) will be preserved.<br><br>"
            "An automatic pre-reset safety backup will be created.<br><br>"
            "To confirm, type <b>RESET PRODUCTION</b> in the box below:"
        )
        lbl_warn.setWordWrap(True)
        lbl_warn.setStyleSheet("font-size: 12px; color: #DC2626; line-height: 1.4;")
        dlay.addWidget(lbl_warn)

        txt_confirm = QLineEdit()
        txt_confirm.setPlaceholderText("Type 'RESET PRODUCTION' to confirm")
        txt_confirm.setStyleSheet("""
            QLineEdit {
                border: 2px solid #DC2626; border-radius: 6px;
                padding: 8px 12px; font-size: 13px; font-weight: bold; color: #1E293B;
            }
        """)
        dlay.addWidget(txt_confirm)

        btn_box = QHBoxLayout()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                font-size: 12px; font-weight: 600; border-radius: 6px; padding: 8px 16px;
            }
            QPushButton:hover { background-color: #E2E8F0; }
        """)
        btn_cancel.clicked.connect(dlg.reject)

        btn_confirm = QPushButton("Yes, Reset to Production State")
        btn_confirm.setEnabled(False)
        btn_confirm.setStyleSheet("""
            QPushButton {
                background-color: #DC2626; color: #FFFFFF; border: none;
                font-size: 12px; font-weight: 700; border-radius: 6px; padding: 8px 16px;
            }
            QPushButton:hover { background-color: #B91C1C; }
            QPushButton:disabled { background-color: #FCA5A5; color: #FFFFFF; }
        """)

        def _on_text_change(t):
            btn_confirm.setEnabled(t.strip() == "RESET PRODUCTION")

        txt_confirm.textChanged.connect(_on_text_change)
        btn_confirm.clicked.connect(dlg.accept)

        btn_box.addStretch()
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_confirm)
        dlay.addLayout(btn_box)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            try:
                res = db.reset_to_production()
                self._load_settings()
                self._refresh_backup_stats_and_table()
                QMessageBox.information(
                    self, "Production Reset Completed",
                    f"Database has been successfully reset to a pristine production state!\n\n"
                    f"• Automated Pre-Reset Safety Backup File:\n{res['safety_backup_path']}\n\n"
                    f"• Master Catalogues Preserved: Products, Accounts, Suppliers, Settings.\n"
                    f"• Security: All 13 immutability triggers verified active.\n"
                    f"• Operational tables cleared and auto-increment sequences reset."
                )
            except Exception as e:
                show_friendly_error(self, "Database Reset Failed", e, context="reset database to production state")

    def _reset_defaults(self):
        reply = QMessageBox.question(
            self, "Reset Defaults",
            "Reset all showroom settings back to factory defaults?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            defaults = {
                "company_name":   "FALCON EV MOTORS",
                "tagline":        "Authorized Electric Scooter Showroom & Service Center",
                "phone":          "+91 98765 43210",
                "email":          "sales@falconev.com",
                "address":        "104 Falcon Avenue, EV Tech Park",
                "city_state":     "Pune, Maharashtra - 411001",
                "gstin":          "27AAACF1234A1Z5",
                "state_code":     "27 (MH)",
                "bank_name":      "HDFC Bank Ltd",
                "bank_account":   "50200012345678",
                "bank_ifsc":      "HDFC0001234",
                "upi_id":         "falconev@hdfcbank",
                "warranty_terms": "1. Battery warranty valid only with authorized OEM chargers.\n2. Vehicle registration and insurance subject to State RTO approval.\n3. Goods once sold will not be returned.",
            }
            db.save_company_settings(defaults)
            self._load_settings()

    def _refresh_logo_preview(self):
        assets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")
        logo_file = os.path.join(assets_dir, "logo_transparent.png")
        if not os.path.exists(logo_file):
            logo_file = os.path.join(assets_dir, "logo.png")
        if os.path.exists(logo_file):
            pix = QPixmap(logo_file).scaled(
                48, 48,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            self.logo_preview.setPixmap(pix)
        else:
            self.logo_preview.setPixmap(icons.get_pixmap("bolt", "#10B981", 30))

    def _change_logo(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Company Logo", "", "Image Files (*.png *.jpg *.jpeg *.bmp *.webp *.ico)"
        )
        if not file_path:
            return
        try:
            from PIL import Image, ImageDraw
            assets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")
            os.makedirs(assets_dir, exist_ok=True)

            img = Image.open(file_path).convert("RGBA")
            dest_png = os.path.join(assets_dir, "logo.png")
            img.save(dest_png, format="PNG")

            w, h = img.size
            mask = Image.new("L", (w, h), 0)
            draw = ImageDraw.Draw(mask)
            draw.ellipse((4, 4, w - 4, h - 4), fill=255)
            img_trans = img.copy()
            img_trans.putalpha(mask)
            dest_trans = os.path.join(assets_dir, "logo_transparent.png")
            img_trans.save(dest_trans, format="PNG")

            dest_ico = os.path.join(assets_dir, "logo.ico")
            img_trans.save(dest_ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

            self._refresh_logo_preview()

            if self._parent_win and hasattr(self._parent_win, "_sidebar"):
                sb = self._parent_win._sidebar
                logo_lbl = sb.findChild(QLabel, "brandLogo")
                if logo_lbl:
                    pix = QPixmap(dest_trans).scaled(
                        38, 38,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation
                    )
                    logo_lbl.setPixmap(pix)

            show_toast(self, "Logo Updated", "Official emblem applied across invoices, sidebar & window", "check_circle")
        except Exception as e:
            show_friendly_error(self, "Logo Error", e, context="load selected logo")

    def _refresh_backup_stats_and_table(self):
        try:
            # Active DB info
            db_file = Path(db.DB_PATH)
            db_size_mb = round(db_file.stat().st_size / (1024 * 1024), 2) if db_file.exists() else 0.0

            # Counts
            n_inv = db.fetchone("SELECT COUNT(*) as c FROM invoices")["c"]
            n_cust = db.fetchone("SELECT COUNT(*) as c FROM customers")["c"]
            n_prod = db.fetchone("SELECT COUNT(*) as c FROM products WHERE COALESCE(is_archived, 0) = 0")["c"]
            n_jc = db.fetchone("SELECT COUNT(*) as c FROM job_cards")["c"] if db.fetchone("SELECT name FROM sqlite_master WHERE type='table' AND name='job_cards'") else 0

            backups = db.list_backups()
            last_bk_str = backups[0]["created_at"] if backups else "Never"

            self.lbl_db_info.setText(
                f"<b>File:</b> {db_file.name} ({db_size_mb} MB)  |  "
                f"<b>Records:</b> {n_inv} Invoices · {n_cust} Customers · {n_prod} Products · {n_jc} Job Cards  |  "
                f"<b>Total Backups:</b> {len(backups)} (Last: {last_bk_str})"
            )

            # Populate table
            self.tbl_backups.setRowCount(len(backups))
            for r_idx, bk in enumerate(backups):
                f_item = QTableWidgetItem(bk["filename"])
                f_item.setToolTip(bk["path"])
                t_item = QTableWidgetItem(bk["created_at"])
                s_item = QTableWidgetItem(f"{bk['size_mb']} MB")
                s_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                self.tbl_backups.setItem(r_idx, 0, f_item)
                self.tbl_backups.setItem(r_idx, 1, t_item)
                self.tbl_backups.setItem(r_idx, 2, s_item)

                btn_rest = QPushButton("Restore")
                btn_rest.setObjectName("rowRestoreBtn")
                btn_rest.setFixedHeight(26)
                btn_rest.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_rest.setStyleSheet("""
                    QPushButton#rowRestoreBtn {
                        background-color: #FEF2F2; color: #DC2626; border: 1px solid #FECACA;
                        font-size: 11px; font-weight: 700; border-radius: 4px;
                        padding: 2px 10px; min-height: 22px;
                    }
                    QPushButton#rowRestoreBtn:hover { background-color: #FEE2E2; }
                """)
                bk_path = bk["path"]
                btn_rest.clicked.connect(lambda _, p=bk_path: self._restore_backup_file(p))

                w = QWidget()
                wl = QHBoxLayout(w)
                wl.setContentsMargins(4, 2, 4, 2)
                wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                wl.addWidget(btn_rest)
                self.tbl_backups.setCellWidget(r_idx, 3, w)

        except Exception as e:
            self.lbl_db_info.setText(f"Database status error: {e}")

    def _backup_instant(self):
        try:
            bk_file = db.create_database_backup()
            self._refresh_backup_stats_and_table()
            show_toast(self, "Backup Created", f"Saved {os.path.basename(bk_file)}", "check_circle")
            QMessageBox.information(
                self, "Backup Successful",
                f"A complete, consistent snapshot of your showroom database was created successfully:\n\n"
                f"{bk_file}\n\n"
                f"You can restore from this point anytime."
            )
        except Exception as e:
            show_friendly_error(self, "Backup Failed", e, context="create database backup")

    def _backup_custom(self):
        try:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            default_name = f"FalconEV_Backup_{ts}.db"
            dest_file, _ = QFileDialog.getSaveFileName(
                self, "Select Backup Destination (USB / External Drive)",
                default_name,
                "SQLite Database (*.db)"
            )
            if not dest_file:
                return

            bk_file = db.create_database_backup(dest_path=dest_file)
            self._refresh_backup_stats_and_table()
            show_toast(self, "External Backup Created", f"Saved to {os.path.basename(bk_file)}", "check_circle")
            QMessageBox.information(
                self, "Backup Exported",
                f"Database successfully backed up to your selected external location:\n\n{dest_file}"
            )
        except Exception as e:
            show_friendly_error(self, "Backup Failed", e, context="export database backup")

    def _restore_backup_file(self, backup_file_path: str = None):
        if not backup_file_path:
            backup_file_path, _ = QFileDialog.getOpenFileName(
                self, "Select Backup File to Restore",
                str(db.BACKUP_DIR),
                "SQLite Database (*.db)"
            )
        if not backup_file_path:
            return

        reply = QMessageBox.warning(
            self, "Confirm Database Restore",
            f"Are you sure you want to restore the database from:\n\n"
            f"{os.path.basename(backup_file_path)}\n\n"
            f"⚠️ CAUTION: This will replace the active showroom database.\n"
            f"An automatic safety backup of your current database will be saved before restoring.\n\n"
            f"Do you want to proceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            db.restore_database_backup(backup_file_path)
            db.initialize_db()
            self._load_settings()
            self._refresh_backup_stats_and_table()
            show_toast(self, "Database Restored", "Showroom database restored successfully", "check_circle")
            QMessageBox.information(
                self, "Restore Complete",
                f"The database has been restored successfully from:\n{os.path.basename(backup_file_path)}\n\n"
                f"A safety snapshot of your previous database was preserved in the backups folder."
            )
        except Exception as e:
            show_friendly_error(self, "Restore Failed", e, context="restore database backup")

    def _copy_fingerprint(self):
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.fp_edit.text())
        show_toast(self, "Copied", "Machine fingerprint copied to clipboard", "check_circle")

    def _refresh_license_display(self):
        st = licensing.get_current_license_status()
        has_active_btn = hasattr(self, "btn_deactivate_lic")
        if st.get("is_valid"):
            self.lbl_license_status.setStyleSheet("""
                background-color: #ECFDF5; border: 1px solid #A7F3D0; border-radius: 6px;
                padding: 8px 12px; font-size: 12px; font-weight: 700; color: #047857;
            """)
            self.lbl_license_status.setText(
                f"✓ ACTIVE: {st['license_tier']}  |  Dealership: {st['dealership_name']} ({st['dealership_code']})  |  "
                f"Valid through {st['expiry_date']} ({st['days_remaining']} days remaining)"
            )
            if has_active_btn:
                self.btn_deactivate_lic.setVisible(True)
        else:
            self.lbl_license_status.setStyleSheet("""
                background-color: #FEF2F2; border: 1px solid #FECACA; border-radius: 6px;
                padding: 8px 12px; font-size: 12px; font-weight: 700; color: #DC2626;
            """)
            self.lbl_license_status.setText(f"⚠ {st.get('status', 'UNLICENSED')}: {st.get('message', 'No valid license')}")
            if has_active_btn:
                self.btn_deactivate_lic.setVisible(False)

    def _load_license_file(self):
        fpath, _ = QFileDialog.getOpenFileName(
            self, "Select Offline License File", "", "License Files (*.lic *.txt);;All Files (*)"
        )
        if not fpath:
            return
        try:
            content = Path(fpath).read_text(encoding="utf-8").strip()
            self.token_edit.setPlainText(content)
            self._activate_license_token()
        except Exception as e:
            show_friendly_error(self, "Load License Error", e, context="read license file")

    def _deactivate_license_token(self):
        ans = QMessageBox.question(
            self, "Deactivate License",
            "Clear the active workstation license and switch back to Community Evaluation mode?"
        )
        if ans == QMessageBox.StandardButton.Yes:
            licensing.deactivate_license()
            self._refresh_license_display()
            show_toast(self, "License Cleared", "Workstation returned to Evaluation mode", "info")

    def _activate_license_token(self):
        tok = self.token_edit.toPlainText().strip()
        if not tok:
            QMessageBox.warning(self, "Empty Token", "Please paste an offline license token to activate.")
            return

        try:
            res = licensing.activate_license(tok)
            self.token_edit.clear()
            self._refresh_license_display()
            show_toast(self, "License Activated", f"Activated for {res['dealership_name']}", "check_circle")
            QMessageBox.information(
                self, "License Activated",
                f"Commercial ERP License successfully verified and activated!\n\n"
                f"Dealership: {res['dealership_name']}\n"
                f"Tier: {res['license_tier']}\n"
                f"Expiry Date: {res['expiry_date']}"
            )
        except Exception as e:
            show_friendly_error(self, "Activation Failed", e, context="activate license token")

    def _open_backup_folder(self):
        bdir = str(db.BACKUP_DIR)
        os.makedirs(bdir, exist_ok=True)
        if sys.platform == "darwin":
            subprocess.call(["open", bdir])
        elif sys.platform == "win32":
            os.startfile(bdir)
        else:
            subprocess.call(["xdg-open", bdir])

    def showEvent(self, event):
        super().showEvent(event)
        self._load_settings()
        self._refresh_backup_stats_and_table()
        self._refresh_license_display()
