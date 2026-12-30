"""
pages/crm.py — Showroom CRM & Lead Management for Falcon EV ERP
Tracks prospect inquiries, test drives, quotations, follow-up reminders, and sales pipeline conversions.
"""
import os
from datetime import datetime, date
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QTextEdit, QMessageBox, QFrame,
    QComboBox, QDateEdit, QDoubleSpinBox, QAbstractItemView,
    QTabWidget
)
from PyQt6.QtCore import Qt, QDate, QSize
from PyQt6.QtGui import QColor, QFont
import database as db
import icons
from animations import show_toast
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit


STAGE_CONFIG = {
    "NEW": {
        "label": "New Inquiry",
        "pill": "🔵 New Inquiry",
        "bg": "#E0F2FE",
        "fg": "#0369A1",
    },
    "CONTACTED": {
        "label": "Contacted",
        "pill": "🟡 Contacted",
        "bg": "#FEF3C7",
        "fg": "#B45309",
    },
    "TEST_DRIVE": {
        "label": "Test Drive Scheduled",
        "pill": "🟣 Test Drive",
        "bg": "#F3E8FF",
        "fg": "#6B21A8",
    },
    "QUOTATION": {
        "label": "Quotation Sent",
        "pill": "🟠 Quotation",
        "bg": "#FFEDD5",
        "fg": "#C2410C",
    },
    "WON": {
        "label": "Won (Converted)",
        "pill": "🟢 Won / Converted",
        "bg": "#ECFDF5",
        "fg": "#047857",
    },
    "LOST": {
        "label": "Lost / Dropped",
        "pill": "⚫ Lost / Dropped",
        "bg": "#F1F5F9",
        "fg": "#475569",
    },
}

SOURCE_OPTIONS = [
    "Walk-in",
    "Website",
    "Phone",
    "Referral",
    "Social Media",
    "EV Expo / Event",
    "Other"
]


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(140)
    lbl.setStyleSheet(
        "font-size: 11px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.5px; border: none; background: transparent;"
    )
    return lbl


class LeadDialog(QDialog):
    """Create or Edit Prospect Lead in Showroom CRM Pipeline."""
    def __init__(self, parent=None, lead: dict = None):
        super().__init__(parent)
        self._lead = lead
        self.setWindowTitle("Add New Prospect Lead" if not lead else f"Edit Lead — {lead.get('name')}")
        self.setMinimumWidth(560)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()
        if lead:
            self._populate(lead)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        hdr = QWidget()
        hdr.setStyleSheet("background-color: #F8FAFC; border-bottom: 1px solid #E2E8F0;")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(24, 16, 24, 16)
        t_box = QVBoxLayout()
        t = QLabel("Add New Prospect Lead" if not self._lead else "Edit Prospect Details")
        t.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record prospective buyer interests, test drive bookings and quotation pipelines")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        t_box.addWidget(t)
        t_box.addWidget(sub)
        hl.addLayout(t_box, 1)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("crmCloseBtn")
        close_btn.setFixedSize(28, 28)
        close_btn.setStyleSheet("""
            QPushButton#crmCloseBtn {
                background: transparent; color: #94A3B8; font-size: 14px; font-weight: 700;
                border: none; border-radius: 4px; padding: 0px; min-height: 0px; min-width: 0px;
            }
            QPushButton#crmCloseBtn:hover { background: #E2E8F0; color: #0F172A; }
        """)
        close_btn.clicked.connect(self.reject)
        hl.addWidget(close_btn)
        root.addWidget(hdr)

        # Form content
        body = QWidget()
        fl = QFormLayout(body)
        fl.setContentsMargins(24, 20, 24, 20)
        fl.setHorizontalSpacing(16)
        fl.setVerticalSpacing(12)

        input_qss = """
            QLineEdit, QComboBox, QDateEdit, QDoubleSpinBox, QTextEdit {
                border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 6px 10px; font-size: 12.5px; color: #0F172A;
                background-color: #FFFFFF;
            }
            QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDoubleSpinBox:focus, QTextEdit:focus {
                border: 1.5px solid #059669;
            }
        """
        body.setStyleSheet(input_qss)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Full Name (e.g. Rohit Sharma)")
        fl.addRow(_field_label("PROSPECT NAME *"), self.name_edit)

        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("+91 98XXX XXXXX (Primary Contact)")
        fl.addRow(_field_label("PHONE NUMBER *"), self.phone_edit)

        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("email@domain.com (Optional)")
        fl.addRow(_field_label("EMAIL ADDRESS"), self.email_edit)

        self.city_edit = QLineEdit()
        self.city_edit.setPlaceholderText("Area / City (e.g. Kothrud, Pune)")
        fl.addRow(_field_label("LOCATION / CITY"), self.city_edit)

        # Interested Model
        self.model_combo = QComboBox()
        ev_models = ["Falcon Eco", "Falcon Pro", "Falcon Sport", "Falcon Max", "Falcon Cruiser"]
        try:
            prods = db.fetchall("SELECT name FROM products WHERE is_archived = 0 ORDER BY name")
            for p in prods:
                if p["name"] not in ev_models:
                    ev_models.append(p["name"])
        except Exception:
            pass
        self.model_combo.addItems(ev_models)
        self.model_combo.setEditable(True)
        fl.addRow(_field_label("INTERESTED MODEL"), self.model_combo)

        # Source
        self.source_combo = QComboBox()
        self.source_combo.addItems(SOURCE_OPTIONS)
        fl.addRow(_field_label("LEAD SOURCE"), self.source_combo)

        # Pipeline Stage
        self.stage_combo = QComboBox()
        for k, cfg in STAGE_CONFIG.items():
            self.stage_combo.addItem(f"{cfg['pill']} ({cfg['label']})", k)
        fl.addRow(_field_label("PIPELINE STAGE"), self.stage_combo)

        # Budget
        self.budget_spin = QDoubleSpinBox()
        self.budget_spin.setRange(0.0, 99_999_999_999.99)
        self.budget_spin.setMaximumWidth(240)
        self.budget_spin.setDecimals(2)
        self.budget_spin.setPrefix("₹ ")
        self.budget_spin.setValue(100000.0)
        fl.addRow(_field_label("EST. BUDGET"), self.budget_spin)

        # Follow-up Date
        self.followup_edit = DropdownCalendarEdit(QDate.currentDate().addDays(2), width=0, height=32, display_format="yyyy-MM-dd")
        fl.addRow(_field_label("FOLLOW-UP DATE"), self.followup_edit)

        # Sales Rep
        self.rep_edit = QLineEdit()
        self.rep_edit.setPlaceholderText("Assigned Sales Executive (e.g. Ferdous, Rajesh)")
        self.rep_edit.setText("Sales Team")
        fl.addRow(_field_label("SALES EXECUTIVE"), self.rep_edit)

        # Notes
        self.notes_edit = QTextEdit()
        self.notes_edit.setFixedHeight(65)
        self.notes_edit.setPlaceholderText("Requirements, test drive remarks, exchange queries or pricing discussion…")
        fl.addRow(_field_label("DISCUSSION NOTES"), self.notes_edit)

        root.addWidget(body)

        # Footer Buttons
        ftr = QWidget()
        ftr.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        flay = QHBoxLayout(ftr)
        flay.setContentsMargins(24, 14, 24, 14)
        flay.setSpacing(10)
        flay.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.setFixedHeight(34)
        btn_cancel.setStyleSheet("""
            QPushButton {
                background: #FFFFFF; color: #475569; border: 1px solid #CBD5E1;
                font-weight: 600; padding: 0 16px; border-radius: 6px;
            }
            QPushButton:hover { background: #F1F5F9; color: #0F172A; }
        """)
        btn_cancel.clicked.connect(self.reject)
        flay.addWidget(btn_cancel)

        btn_save = QPushButton("Save Prospect Lead" if not self._lead else "Update Lead")
        btn_save.setFixedHeight(34)
        btn_save.setStyleSheet("""
            QPushButton {
                background: #059669; color: #FFFFFF; border: none;
                font-weight: 700; padding: 0 20px; border-radius: 6px;
            }
            QPushButton:hover { background: #047857; }
        """)
        btn_save.clicked.connect(self._save)
        flay.addWidget(btn_save)

        root.addWidget(ftr)

    def _populate(self, l: dict):
        self.name_edit.setText(l.get("name", "") or "")
        self.phone_edit.setText(l.get("phone", "") or "")
        self.email_edit.setText(l.get("email", "") or "")
        self.city_edit.setText(l.get("city_address", "") or "")
        
        m = l.get("interested_model", "")
        idx = self.model_combo.findText(m)
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        elif m:
            self.model_combo.setEditText(m)

        src = l.get("source", "Walk-in")
        s_idx = self.source_combo.findText(src)
        if s_idx >= 0:
            self.source_combo.setCurrentIndex(s_idx)

        stage = l.get("stage", "NEW")
        for i in range(self.stage_combo.count()):
            if self.stage_combo.itemData(i) == stage:
                self.stage_combo.setCurrentIndex(i)
                break

        self.budget_spin.setValue(float(l.get("budget", 0.0) or 0.0))

        f_str = l.get("follow_up_date")
        if f_str:
            try:
                qd = QDate.fromString(f_str[:10], "yyyy-MM-dd")
                if qd.isValid():
                    self.followup_edit.setDate(qd)
            except Exception:
                pass

        self.rep_edit.setText(l.get("sales_rep", "") or "Sales Team")
        self.notes_edit.setPlainText(l.get("notes", "") or "")

    def _save(self):
        name = self.name_edit.text().strip()
        phone = self.phone_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Required", "Prospect Name is required.")
            self.name_edit.setFocus()
            return
        if not phone:
            QMessageBox.warning(self, "Required", "Phone Number is required.")
            self.phone_edit.setFocus()
            return

        stage_code = self.stage_combo.currentData() or "NEW"
        data = {
            "name": name,
            "phone": phone,
            "email": self.email_edit.text().strip() or None,
            "city_address": self.city_edit.text().strip() or None,
            "interested_model": self.model_combo.currentText().strip() or "Falcon Eco",
            "source": self.source_combo.currentText().strip() or "Walk-in",
            "stage": stage_code,
            "budget": self.budget_spin.value(),
            "follow_up_date": self.followup_edit.date().toString("yyyy-MM-dd"),
            "sales_rep": self.rep_edit.text().strip() or "Sales Team",
            "notes": self.notes_edit.toPlainText().strip() or None,
            "customer_id": self._lead.get("customer_id") if self._lead else None,
        }

        try:
            if self._lead:
                db.update_lead(self._lead["id"], data)
            else:
                db.create_lead(data)
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Save Error", e, context="save prospect lead")


class ScheduleTestDriveDialog(QDialog):
    """Schedule / Log Test Drive for a Lead."""
    def __init__(self, parent=None, lead: dict = None):
        super().__init__(parent)
        self._lead = lead or {}
        self.setWindowTitle(f"Schedule EV Test Drive — {self._lead.get('name')}")
        self.setFixedWidth(460)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        t = QLabel(f"Schedule Test Drive: {self._lead.get('name')}")
        t.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        root.addWidget(t)

        sub = QLabel("Select vehicle model, test drive date and demo appointment notes.")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(sub)

        fl = QFormLayout()
        fl.setSpacing(10)

        self.model_combo = QComboBox()
        models = ["Falcon Eco", "Falcon Pro", "Falcon Sport", "Falcon Max"]
        self.model_combo.addItems(models)
        cur_m = self._lead.get("interested_model")
        idx = self.model_combo.findText(cur_m or "")
        if idx >= 0:
            self.model_combo.setCurrentIndex(idx)
        fl.addRow(_field_label("DEMO MODEL"), self.model_combo)

        self.date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="yyyy-MM-dd")
        fl.addRow(_field_label("APPOINTMENT DATE"), self.date_edit)

        self.notes_edit = QTextEdit()
        self.notes_edit.setFixedHeight(60)
        self.notes_edit.setPlaceholderText("Time slot, helmet requirement, driving license verified…")
        fl.addRow(_field_label("REMARKS"), self.notes_edit)

        root.addLayout(fl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("Confirm Test Drive")
        btn_save.setStyleSheet("""
            QPushButton {
                background: #7C3AED; color: #FFFFFF; font-weight: 700;
                border: none; padding: 7px 16px; border-radius: 6px;
            }
            QPushButton:hover { background: #6D28D9; }
        """)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_save)

        root.addLayout(btn_row)

    def _save(self):
        dt = self.date_edit.date().toString("yyyy-MM-dd")
        model = self.model_combo.currentText()
        notes = self.notes_edit.toPlainText().strip()
        old_notes = self._lead.get("notes") or ""
        comb_notes = f"{old_notes}\n[Test Drive scheduled on {dt} for {model}: {notes}]".strip()

        update_data = {
            **self._lead,
            "interested_model": model,
            "stage": "TEST_DRIVE",
            "test_drive_status": "SCHEDULED",
            "test_drive_date": dt,
            "notes": comb_notes
        }
        db.update_lead(self._lead["id"], update_data)
        self.accept()


class CrmPage(QWidget):
    """
    Dedicated Showroom CRM & Lead Management Page.
    Tracks prospect pipeline, vehicle test drives, quotations, follow-up reminders, and sales conversions.
    Organized into 2 dedicated luxury showroom sub-tabs:
      - Tab 0: 🎯 Sales Pipeline & Deals
      - Tab 1: 🛵 Test Drives & Vehicle Demos
    """
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._data = []
        self._demos_data = []
        self._build_ui()
        self._refresh()

    def on_navigated(self, nav_label: str = ""):
        """Handle sidebar or top-level navigation."""
        nl = (nav_label or "").lower()
        if "test" in nl or "demo" in nl:
            self.main_tabs.setCurrentIndex(1)
        else:
            self.main_tabs.setCurrentIndex(0)
        self._refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Top Header Toolbar ─────────────────────────────────────────────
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
        title = QLabel("CRM & Lead Management")
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self._subtitle_lbl = QLabel("Showroom prospect pipeline, test drive tracking & deals")
        self._subtitle_lbl.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(self._subtitle_lbl)
        tb.addLayout(title_box)

        tb.addStretch()

        # Search Bar
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search lead name, phone, model…")
        self.search_edit.setFixedWidth(190)
        self.search_edit.setStyleSheet("""
            QLineEdit {
                background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 6px 12px; font-size: 12px; color: #0F172A;
            }
            QLineEdit:focus { border: 1.5px solid #059669; background: #FFFFFF; }
        """)
        self.search_edit.textChanged.connect(self._refresh)
        tb.addWidget(self.search_edit)

        # Stage Filter Dropdown
        self.stage_filter = QComboBox()
        self.stage_filter.addItem("All Stages", "ALL")
        for k, cfg in STAGE_CONFIG.items():
            self.stage_filter.addItem(cfg["label"], k)
        self.stage_filter.setFixedWidth(125)
        self.stage_filter.setStyleSheet("""
            QComboBox {
                background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 5px 10px; font-size: 12px; color: #0F172A; font-weight: 600;
            }
        """)
        self.stage_filter.currentIndexChanged.connect(self._refresh)
        tb.addWidget(self.stage_filter)

        # Source Filter Dropdown
        self.source_filter = QComboBox()
        self.source_filter.addItem("All Sources", "ALL")
        for s in SOURCE_OPTIONS:
            self.source_filter.addItem(s, s)
        self.source_filter.setFixedWidth(115)
        self.source_filter.setStyleSheet("""
            QComboBox {
                background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 5px 10px; font-size: 12px; color: #0F172A; font-weight: 600;
            }
        """)
        self.source_filter.currentIndexChanged.connect(self._refresh)
        tb.addWidget(self.source_filter)

        # Add Lead Button
        add_btn = QPushButton(" Add Lead")
        add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        add_btn.setIconSize(QSize(14, 14))
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-size: 12.5px; font-weight: 700; padding: 8px 18px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_btn.clicked.connect(self._add_lead)
        tb.addWidget(add_btn)

        root.addWidget(toolbar)

        # ── 2. Executive CRM Pipeline KPI Cards ────────────────────────────────
        kpi_row = QWidget()
        kpi_row.setStyleSheet("background-color: #F8FAFC;")
        kl = QHBoxLayout(kpi_row)
        kl.setContentsMargins(28, 14, 28, 8)
        kl.setSpacing(14)

        self._kpi_active = self._make_kpi("ACTIVE PROSPECTS", "0", "In sales pipeline", "#2563EB", "target", click_cb=self._jump_to_pipeline)
        self._kpi_test = self._make_kpi("TEST DRIVES", "0", "Scheduled vehicle demos", "#7C3AED", "car", click_cb=self._jump_to_test_drives)
        self._kpi_quote = self._make_kpi("QUOTATIONS / DEALS", "0", "Pending quotations", "#D97706", "file_text", click_cb=self._filter_quotations)
        self._kpi_won = self._make_kpi("WON CONVERSIONS", "0", "Converted to retail sales", "#059669", "badge_check", click_cb=self._filter_won)
        self._kpi_pipeline = self._make_kpi("PIPELINE VALUE", "₹ 0.00", "Estimated active deal flow", "#0F172A", "rupee")

        kl.addWidget(self._kpi_active)
        kl.addWidget(self._kpi_test)
        kl.addWidget(self._kpi_quote)
        kl.addWidget(self._kpi_won)
        kl.addWidget(self._kpi_pipeline)
        root.addWidget(kpi_row)

        # ── 3. Focused Topic Tabs ─────────────────────────────────────────────
        self.main_tabs = QTabWidget()
        self.main_tabs.setUsesScrollButtons(False)
        self.main_tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                background-color: #FFFFFF;
            }
            QTabBar::tab {
                background-color: transparent;
                padding: 9px 22px;
                border: none;
                border-bottom: 3px solid transparent;
                margin-right: 4px;
                color: #64748B;
                font-size: 13px;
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

        self.main_tabs.addTab(self._build_pipeline_tab(), "🎯 Sales Pipeline && Deals")
        self.main_tabs.addTab(self._build_demos_tab(), "🛵 Test Drives && Vehicle Demos")
        self.main_tabs.currentChanged.connect(self._on_tab_changed)

        tab_wrap = QWidget()
        tab_wrap.setStyleSheet("background-color: #F8FAFC;")
        tw_lay = QVBoxLayout(tab_wrap)
        tw_lay.setContentsMargins(28, 6, 28, 12)
        tw_lay.addWidget(self.main_tabs)
        root.addWidget(tab_wrap, 1)

        # ── 4. Bottom Action Bar ──────────────────────────────────────────────
        ab = QWidget()
        ab.setStyleSheet("background: #FFFFFF; border-top: 1px solid #E2E8F0;")
        abl = QHBoxLayout(ab)
        abl.setContentsMargins(28, 10, 28, 10)
        abl.setSpacing(10)

        self._count_lbl = QLabel()
        self._count_lbl.setStyleSheet("font-size: 11.5px; font-weight: 600; color: #64748B;")
        abl.addWidget(self._count_lbl)
        abl.addStretch()

        # Action Buttons
        for label, icon_name, slot, bg, fg, border, hbg, hfg in [
            ("Convert to Sale / POS", "shopping_cart", self._convert_lead, "#ECFDF5", "#059669", "#A7F3D0", "#D1FAE5", "#047857"),
            ("Schedule Test Drive",  "car",           self._schedule_test_drive, "#F5F3FF", "#7C3AED", "#DDD6FE", "#EDE9FE", "#6D28D9"),
            ("Edit Lead",            "edit",          self._edit_lead, "#FFFFFF", "#334155", "#CBD5E1", "#F1F5F9", "#0F172A"),
            ("Delete",               "trash",         self._delete_lead, "#FEE2E2", "#DC2626", "#FECACA", "#FCA5A5", "#991B1B"),
        ]:
            btn = QPushButton(f" {label}")
            btn.setIcon(icons.get_icon(icon_name, fg, hfg, 14))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg}; color: {fg}; border: 1px solid {border};
                    font-size: 12px; font-weight: 700; padding: 7px 15px; border-radius: 6px;
                }}
                QPushButton:hover {{ background-color: {hbg}; color: {hfg}; }}
            """)
            btn.clicked.connect(slot)
            abl.addWidget(btn)

        root.addWidget(ab)

    def _build_pipeline_tab(self) -> QWidget:
        container = QWidget(self)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)

        self._tbl = QTableWidget()
        headers = [
            ("ID", 40, Qt.AlignmentFlag.AlignCenter),
            ("Prospect Name", 145, Qt.AlignmentFlag.AlignLeft),
            ("Phone & Email", 135, Qt.AlignmentFlag.AlignLeft),
            ("Interested Model", 110, Qt.AlignmentFlag.AlignLeft),
            ("Source", 85, Qt.AlignmentFlag.AlignCenter),
            ("Pipeline Stage", 115, Qt.AlignmentFlag.AlignCenter),
            ("Est. Budget (₹)", 110, Qt.AlignmentFlag.AlignRight),
            ("Sales Rep", 90, Qt.AlignmentFlag.AlignLeft),
            ("Activity Notes", 0, Qt.AlignmentFlag.AlignLeft),
        ]
        self._tbl.setColumnCount(len(headers))
        self._tbl.setHorizontalHeaderLabels([h[0] for h in headers])

        self._tbl.setShowGrid(False)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.verticalHeader().setDefaultSectionSize(44)
        self._tbl.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                border: none;
                font-size: 12.5px;
            }
            QTableWidget::item {
                padding: 4px 8px;
                border-bottom: 1px solid #F1F5F9;
                color: #1E293B;
            }
            QTableWidget::item:selected {
                background-color: #EFF6FF;
                color: #1E40AF;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-size: 11px;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid #CBD5E1;
                padding: 8px 8px;
            }
        """)
        hdr = self._tbl.horizontalHeader()
        hdr.setStretchLastSection(False)
        for col, (_, w, _) in enumerate(headers):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            min_w = 200 if col == 8 else w
            self._tbl.setColumnWidth(col, max(min_w, hdr.sectionSizeHint(col) + 12))
        self._tbl.doubleClicked.connect(self._edit_lead)
        lay.addWidget(self._tbl)
        return container

    def _build_demos_tab(self) -> QWidget:
        container = QWidget(self)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)

        self._tbl_demos = QTableWidget()
        demo_headers = [
            ("ID", 40, Qt.AlignmentFlag.AlignCenter),
            ("Prospect Name", 145, Qt.AlignmentFlag.AlignLeft),
            ("Contact Phone", 115, Qt.AlignmentFlag.AlignLeft),
            ("Demo Model", 115, Qt.AlignmentFlag.AlignLeft),
            ("Appointment", 115, Qt.AlignmentFlag.AlignCenter),
            ("Follow-up Due", 95, Qt.AlignmentFlag.AlignCenter),
            ("Assigned Rep", 90, Qt.AlignmentFlag.AlignLeft),
            ("Demo Status", 120, Qt.AlignmentFlag.AlignCenter),
            ("Demo Notes & Feedback", 0, Qt.AlignmentFlag.AlignLeft),
        ]
        self._tbl_demos.setColumnCount(len(demo_headers))
        self._tbl_demos.setHorizontalHeaderLabels([h[0] for h in demo_headers])

        self._tbl_demos.setShowGrid(False)
        self._tbl_demos.setAlternatingRowColors(True)
        self._tbl_demos.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_demos.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_demos.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._tbl_demos.verticalHeader().setVisible(False)
        self._tbl_demos.verticalHeader().setDefaultSectionSize(44)
        self._tbl_demos.setStyleSheet("""
            QTableWidget {
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                border: none;
                font-size: 12.5px;
            }
            QTableWidget::item {
                padding: 4px 8px;
                border-bottom: 1px solid #F1F5F9;
                color: #1E293B;
            }
            QTableWidget::item:selected {
                background-color: #FAF5FF;
                color: #6B21A8;
            }
            QHeaderView::section {
                background-color: #F8FAFC;
                color: #475569;
                font-size: 11px;
                font-weight: 700;
                border: none;
                border-bottom: 1px solid #CBD5E1;
                padding: 8px 8px;
            }
        """)
        hdr = self._tbl_demos.horizontalHeader()
        hdr.setStretchLastSection(False)
        for col, (_, w, _) in enumerate(demo_headers):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            min_w = 210 if col == 8 else w
            self._tbl_demos.setColumnWidth(col, max(min_w, hdr.sectionSizeHint(col) + 12))
        self._tbl_demos.doubleClicked.connect(self._edit_lead)
        lay.addWidget(self._tbl_demos)
        return container

    def _jump_to_pipeline(self):
        self.main_tabs.setCurrentIndex(0)
        self.stage_filter.setCurrentIndex(0)

    def _jump_to_test_drives(self):
        self.main_tabs.setCurrentIndex(1)

    def _filter_quotations(self):
        self.main_tabs.setCurrentIndex(0)
        idx = self.stage_filter.findData("QUOTATION")
        if idx >= 0:
            self.stage_filter.setCurrentIndex(idx)

    def _filter_won(self):
        self.main_tabs.setCurrentIndex(0)
        idx = self.stage_filter.findData("WON")
        if idx >= 0:
            self.stage_filter.setCurrentIndex(idx)

    def _on_tab_changed(self, idx: int):
        self._update_footer_counts()

    def _update_footer_counts(self):
        idx = self.main_tabs.currentIndex()
        if idx == 1:
            self._count_lbl.setText(f"{len(self._demos_data)} vehicle demo / test drive appointment(s) registered")
        else:
            pipe_sum = sum(float(r.get("budget", 0) or 0) for r in self._data if r.get("stage") in ("NEW", "CONTACTED", "TEST_DRIVE", "QUOTATION"))
            self._count_lbl.setText(f"{len(self._data)} prospect lead(s) found · ₹ {pipe_sum:,.2f} filtered pipeline value")

    def _make_kpi(self, title: str, val: str, sub: str, accent: str, icon_name: str, click_cb=None) -> QFrame:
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

        if click_cb:
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            orig_press = card.mousePressEvent
            def _on_click(e=None):
                click_cb()
                if e is not None:
                    orig_press(e)
            card.mousePressEvent = _on_click

        return card

    # ── Refresh & Populate ────────────────────────────────────────────────────

    def _refresh(self):
        q = self.search_edit.text().strip()
        stage = self.stage_filter.currentData() or "ALL"
        src = self.source_filter.currentData() or "ALL"

        rows = db.get_leads(search=q, stage=stage, source=src)
        self._data = rows
        self._tbl.setRowCount(len(rows))

        # Filter demo / test drive appointments
        all_leads = db.get_leads(search=q, stage="ALL", source=src)
        demos = []
        for r in all_leads:
            td_dt = (r.get("test_drive_date") or "").strip()
            td_st = (r.get("test_drive_status") or "").upper()
            stg = (r.get("stage") or "").upper()
            notes = (r.get("notes") or "").lower()
            if td_dt or td_st in ("SCHEDULED", "COMPLETED") or stg == "TEST_DRIVE" or "test drive" in notes or "demo" in notes:
                demos.append(r)
        self._demos_data = demos
        self._tbl_demos.setRowCount(len(demos))

        # Update KPIs
        kpis = db.get_crm_kpis()
        self._kpi_active._val_lbl.setText(f"{kpis.get('active_leads', 0)} Active")
        self._kpi_active._sub_lbl.setText(f"{kpis.get('new_leads', 0)} New · {kpis.get('contacted_leads', 0)} Contacted")

        self._kpi_test._val_lbl.setText(f"{kpis.get('test_drive_leads', 0)} Demos")
        self._kpi_test._sub_lbl.setText("Scheduled vehicle demos")

        self._kpi_quote._val_lbl.setText(f"{kpis.get('quotation_leads', 0)} Deals")
        self._kpi_quote._sub_lbl.setText("Quotations in negotiation")

        self._kpi_won._val_lbl.setText(f"{kpis.get('won_leads', 0)} Converted")
        self._kpi_won._sub_lbl.setText(f"₹ {kpis.get('won_value', 0.0):,.0f} closed sales")

        self._kpi_pipeline._val_lbl.setText(f"₹ {kpis.get('pipeline_value', 0.0):,.0f}")
        self._kpi_pipeline._sub_lbl.setText(f"{kpis.get('total_leads', 0)} Total lifetime inquiries")

        self._subtitle_lbl.setText(f"Showroom prospect pipeline & vehicle demos · {kpis.get('total_leads', 0)} inquiry(s)")

        # Update tab labels with live counts
        self.main_tabs.setTabText(0, f"🎯 Sales Pipeline && Deals ({len(rows)})")
        self.main_tabs.setTabText(1, f"🛵 Test Drives && Vehicle Demos ({len(demos)})")

        self._populate_pipeline_table(rows)
        self._populate_demos_table(demos)
        self._update_footer_counts()

    def _populate_pipeline_table(self, rows: list):
        for r, row in enumerate(rows):
            stage_code = row.get("stage") or "NEW"
            scfg = STAGE_CONFIG.get(stage_code, STAGE_CONFIG["NEW"])

            name_text = row["name"]
            if row.get("city_address"):
                name_text += f"\n{row['city_address']}"

            contact_text = row.get("phone") or "—"
            if row.get("email"):
                contact_text += f"\n{row['email']}"

            budget_val = float(row.get("budget", 0.0) or 0.0)
            budget_str = f"₹ {budget_val:,.2f}" if budget_val > 0 else "—"

            timing_parts = []
            if row.get("follow_up_date"):
                timing_parts.append(f"📅 F/U: {row['follow_up_date']}")
            if row.get("notes"):
                timing_parts.append(row["notes"])
            rem_text = " · ".join(timing_parts) if timing_parts else "—"

            vals = [
                str(row["id"]),
                name_text,
                contact_text,
                row.get("interested_model") or "Falcon Eco",
                row.get("source") or "Walk-in",
                scfg["pill"],
                budget_str,
                row.get("sales_rep") or "Sales Team",
                rem_text
            ]

            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#64748B"))
                elif c == 1:
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    item.setForeground(QColor("#0F172A"))
                elif c == 4:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#475569"))
                elif c == 5:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor(scfg["fg"]))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 6:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    item.setForeground(QColor("#059669") if budget_val > 0 else QColor("#94A3B8"))
                    f = item.font(); f.setWeight(QFont.Weight.DemiBold); item.setFont(f)
                elif c in (2, 7):
                    item.setForeground(QColor("#334155"))

                self._tbl.setItem(r, c, item)

    def _populate_demos_table(self, rows: list):
        for r, row in enumerate(rows):
            stage_code = row.get("stage") or "NEW"
            scfg = STAGE_CONFIG.get(stage_code, STAGE_CONFIG["NEW"])

            td_date = row.get("test_drive_date") or "—"
            td_status = (row.get("test_drive_status") or "SCHEDULED").replace("_", " ").title()
            fu_date = row.get("follow_up_date") or "—"

            vals = [
                str(row["id"]),
                row["name"],
                row.get("phone") or "—",
                row.get("interested_model") or "Falcon Eco",
                f"🛵 {td_date}" if td_date != "—" else "Pending Date",
                fu_date,
                row.get("sales_rep") or "Sales Team",
                f"{td_status} ({scfg['label']})",
                row.get("notes") or "—"
            ]

            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#64748B"))
                elif c in (1, 3):
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    item.setForeground(QColor("#0F172A") if c == 1 else QColor("#7C3AED"))
                elif c in (4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#6D28D9") if c == 4 else QColor("#475569"))
                    if c == 4 and td_date != "—":
                        f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif c == 7:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor(scfg["fg"]))
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                else:
                    item.setForeground(QColor("#334155"))

                self._tbl_demos.setItem(r, c, item)

    def _selected_lead(self) -> dict | None:
        idx = self.main_tabs.currentIndex()
        if idx == 1:
            row = self._tbl_demos.currentRow()
            if row < 0 or row >= len(self._demos_data):
                return None
            return self._demos_data[row]
        else:
            row = self._tbl.currentRow()
            if row < 0 or row >= len(self._data):
                return None
            return self._data[row]

    # ── Actions ───────────────────────────────────────────────────────────────

    def _add_lead(self):
        dlg = LeadDialog(self)
        if dlg.exec():
            show_toast(self, "Lead Created", "New prospect lead added to pipeline.")
            self._refresh()

    def _edit_lead(self):
        lead = self._selected_lead()
        if not lead:
            QMessageBox.information(self, "Select Lead", "Please select a prospect lead to view or edit.")
            return
        dlg = LeadDialog(self, lead=lead)
        if dlg.exec():
            show_toast(self, "Lead Updated", f"Updated details for '{lead['name']}'.")
            self._refresh()

    def _schedule_test_drive(self):
        lead = self._selected_lead()
        if not lead:
            QMessageBox.information(self, "Select Lead", "Please select a prospect lead to schedule a test drive.")
            return
        dlg = ScheduleTestDriveDialog(self, lead=lead)
        if dlg.exec():
            show_toast(self, "Test Drive Booked", f"Test drive scheduled for {lead['name']}.")
            self._refresh()
            self.main_tabs.setCurrentIndex(1)

    def _convert_lead(self):
        lead = self._selected_lead()
        if not lead:
            QMessageBox.information(self, "Select Lead", "Please select a prospect lead to convert to a customer.")
            return

        if lead.get("stage") == "WON":
            QMessageBox.information(self, "Already Converted", f"Lead '{lead['name']}' has already been converted to customer #{lead.get('customer_id')}.")
            return

        reply = QMessageBox.question(
            self,
            "Convert Lead to Customer",
            f"Convert prospect '{lead['name']}' (Phone: {lead['phone']}) to a registered customer?\n\n"
            f"This will:\n"
            f"• Create or link their record in the Customer Directory\n"
            f"• Mark this CRM lead status as WON (Converted)\n"
            f"• Prepare their profile for retail EV sales & invoicing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            cid = db.convert_lead_to_customer(lead["id"])
            show_toast(self, "Lead Converted", f"'{lead['name']}' successfully converted to Customer #{cid}.")
            self._refresh()

            pos_reply = QMessageBox.question(
                self,
                "Proceed to POS / Sales?",
                f"Successfully converted '{lead['name']}' to Customer #{cid}.\n\n"
                f"Would you like to open POS / Sales now to generate an invoice for their {lead.get('interested_model') or 'EV Scooter'}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes
            )
            if pos_reply == QMessageBox.StandardButton.Yes and self._parent_win:
                self._parent_win.go_to_page("POS / Sales")
        except Exception as e:
            show_friendly_error(self, "Conversion Failed", e, context="convert lead to customer")

    def _delete_lead(self):
        lead = self._selected_lead()
        if not lead:
            QMessageBox.information(self, "Select Lead", "Please select a prospect lead to delete.")
            return

        reply = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Are you sure you want to remove prospect lead '{lead['name']}' from the CRM pipeline?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            db.delete_lead(lead["id"])
            show_toast(self, "Lead Deleted", f"Lead '{lead['name']}' removed.")
            self._refresh()
