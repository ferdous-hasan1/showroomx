"""
pages/vehicles.py — Unit-Level Physical Vehicle Inventory Register for Falcon EV Showroom
Tracks each individual physical scooter by Chassis No, Motor No, Battery No, Charger No,
Colour, Lifecycle Status, Valuation in Paise, and Stock-Ageing Days.
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit,
    QDialog, QFormLayout, QComboBox, QMessageBox, QFrame,
    QAbstractItemView, QTextEdit, QDoubleSpinBox, QDateEdit,
    QFileDialog
)
from PyQt6.QtCore import Qt, QSize, QDate
from PyQt6.QtGui import QColor, QFont
from datetime import datetime
from decimal import Decimal
import database as db
import icons
from error_utils import show_friendly_error
from ui_utils import DropdownCalendarEdit


def _field_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setFixedWidth(140)
    lbl.setStyleSheet(
        "font-size: 11px; font-weight: 700; color: #475569; "
        "letter-spacing: 0.5px; border: none; background: transparent;"
    )
    return lbl


class AddVehicleUnitDialog(QDialog):
    """Dialog to register a new physical vehicle unit with serial numbers and valuation."""

    def __init__(self, parent=None, preselected_product_id: int = None):
        super().__init__(parent)
        self.setWindowTitle("Register New Physical Vehicle Unit")
        self.setFixedWidth(540)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._preselected_product_id = preselected_product_id
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QLabel("Add Vehicle Unit (Physical Stock)")
        header.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Record unique Chassis, Motor & Battery serials for physical showroom inventory")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(header)
        root.addWidget(sub)

        form = QFormLayout()
        form.setSpacing(10)

        # 1. EV Model Dropdown
        self.model_combo = QComboBox()
        models = db.fetchall("""
            SELECT id, name, brand, cost_price FROM products
            WHERE category_id IN (SELECT id FROM categories WHERE type='scooter')
               OR name LIKE '%Falcon%'
            ORDER BY name ASC
        """)
        for m in models:
            self.model_combo.addItem(f"{m['name']} ({m.get('brand') or 'Falcon'})", m["id"])
        if self._preselected_product_id:
            idx = self.model_combo.findData(self._preselected_product_id)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)
        form.addRow(_field_label("EV MODEL *"), self.model_combo)

        # 2. Chassis No. (VIN)
        self.chassis_edit = QLineEdit()
        self.chassis_edit.setPlaceholderText("e.g. ME4FEV104TB000891")
        form.addRow(_field_label("CHASSIS NO. (VIN) *"), self.chassis_edit)

        # 3. Motor No.
        self.motor_edit = QLineEdit()
        self.motor_edit.setPlaceholderText("e.g. MOT-800W-2026-0891")
        form.addRow(_field_label("MOTOR NO. *"), self.motor_edit)

        # 4. Battery No.
        self.battery_edit = QLineEdit()
        self.battery_edit.setPlaceholderText("e.g. BAT-LFP-60V-0891")
        form.addRow(_field_label("BATTERY NO. *"), self.battery_edit)

        # 5. Charger No.
        self.charger_edit = QLineEdit()
        self.charger_edit.setPlaceholderText("e.g. CHG-60V-0891 (Optional)")
        form.addRow(_field_label("CHARGER NO."), self.charger_edit)

        # 6. Colour
        self.colour_combo = QComboBox()
        self.colour_combo.setEditable(True)
        self.colour_combo.addItems([
            "Stealth Black", "Arctic White", "Crimson Red",
            "Ocean Blue", "Sunset Orange", "Titanium Grey", "Emerald Green"
        ])
        form.addRow(_field_label("COLOUR"), self.colour_combo)

        # 7. Status
        self.status_combo = QComboBox()
        self.status_combo.addItems([
            "In Stock", "Reserved", "Demo", "Damaged", "Returned to Supplier"
        ])
        self._status_map = {
            "In Stock": "in_stock",
            "Reserved": "reserved",
            "Demo": "demo",
            "Damaged": "damaged",
            "Returned to Supplier": "returned_to_supplier"
        }
        form.addRow(_field_label("INITIAL STATUS"), self.status_combo)

        # 8. Cost Price (₹)
        self.cost_spin = QDoubleSpinBox()
        self.cost_spin.setRange(0, 99_999_999_999.99)
        self.cost_spin.setMaximumWidth(240)
        self.cost_spin.setDecimals(2)
        self.cost_spin.setPrefix("₹  ")
        # Pre-fill cost price from selected model
        cur_prod = next((m for m in models if m["id"] == self.model_combo.currentData()), None)
        if cur_prod and cur_prod.get("cost_price"):
            self.cost_spin.setValue(float(cur_prod["cost_price"]))
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        form.addRow(_field_label("COST PRICE (₹) *"), self.cost_spin)

        # 9. Received Date
        self.date_edit = DropdownCalendarEdit(QDate.currentDate(), width=0, height=32, display_format="yyyy-MM-dd")
        form.addRow(_field_label("RECEIVED DATE *"), self.date_edit)

        # 10. Notes
        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(65)
        self.notes_edit.setPlaceholderText("Consignment, OEM lot number, or storage bay location…")
        form.addRow(_field_label("NOTES"), self.notes_edit)

        root.addLayout(form)

        # Button Row
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                font-weight: 700; padding: 8px 18px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #E2E8F0; }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        save_btn = QPushButton("Save Vehicle Unit")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background: #059669; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 22px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #047857; }
        """)
        save_btn.clicked.connect(self._on_save)
        btn_box.addWidget(save_btn)

        root.addLayout(btn_box)

    def _on_model_changed(self):
        prod_id = self.model_combo.currentData()
        prod = db.fetchone("SELECT cost_price FROM products WHERE id = ?", (prod_id,))
        if prod and prod.get("cost_price"):
            self.cost_spin.setValue(float(prod["cost_price"]))

    def _on_save(self):
        prod_id = self.model_combo.currentData()
        chassis = self.chassis_edit.text().strip().upper()
        motor = self.motor_edit.text().strip().upper()
        battery = self.battery_edit.text().strip().upper()
        charger = self.charger_edit.text().strip().upper()
        colour = self.colour_combo.currentText().strip()
        status_key = self._status_map.get(self.status_combo.currentText(), "in_stock")
        cost = self.cost_spin.value()
        rec_date = self.date_edit.date().toString("yyyy-MM-dd")
        notes = self.notes_edit.toPlainText().strip()

        if not prod_id:
            QMessageBox.warning(self, "Validation Error", "Please select an EV model.")
            return
        if not chassis:
            QMessageBox.warning(self, "Validation Error", "Chassis Number (VIN) is strictly required.")
            return
        if not motor:
            QMessageBox.warning(self, "Validation Error", "Motor Number is strictly required.")
            return
        if not battery:
            QMessageBox.warning(self, "Validation Error", "Battery Serial Number is strictly required.")
            return

        try:
            db.create_vehicle_unit({
                "product_id": prod_id,
                "chassis_no": chassis,
                "motor_no": motor,
                "battery_no": battery,
                "charger_no": charger,
                "colour": colour,
                "status": status_key,
                "cost_price": cost,
                "received_date": rec_date,
                "notes": notes
            })
            QMessageBox.information(self, "Unit Registered", f"Vehicle unit '{chassis}' registered successfully!")
            self.accept()
        except ValueError as ve:
            QMessageBox.warning(self, "Duplicate or Validation Error", str(ve))
        except Exception as e:
            show_friendly_error(self, "Vehicle Unit Registration Error", e, context="save vehicle unit")


class ChangeVehicleStatusDialog(QDialog):
    """Dialog to change a vehicle unit's status with a mandatory audit reason."""

    def __init__(self, parent=None, unit: dict = None):
        super().__init__(parent)
        self.setWindowTitle("Change Vehicle Status")
        self.setFixedWidth(480)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._unit = unit or {}
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        header = QLabel("Update Vehicle Unit Lifecycle Status")
        header.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        sub = QLabel("Status changes require a clear reason for compliance & inventory audit logging")
        sub.setStyleSheet("font-size: 11px; color: #64748B;")
        root.addWidget(header)
        root.addWidget(sub)

        # Vehicle Info Summary Card
        info_card = QFrame()
        info_card.setStyleSheet("background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px 12px;")
        icl = QVBoxLayout(info_card)
        icl.setSpacing(4)
        chassis_str = self._unit.get("chassis_no", "—")
        model_str = self._unit.get("model_name", "Falcon EV")
        cur_status = str(self._unit.get("status", "in_stock")).upper().replace("_", " ")

        icl.addWidget(QLabel(f"<b>Chassis:</b> {chassis_str}  •  <b>Model:</b> {model_str}"))
        icl.addWidget(QLabel(f"<b>Current Status:</b> <span style='color: #059669; font-weight: 700;'>{cur_status}</span>"))
        root.addWidget(info_card)

        form = QFormLayout()
        form.setSpacing(10)

        self.status_combo = QComboBox()
        self.status_combo.addItems([
            "In Stock", "Reserved", "Demo", "Damaged", "Returned to Supplier", "Sold"
        ])
        self._status_map = {
            "In Stock": "in_stock",
            "Reserved": "reserved",
            "Demo": "demo",
            "Damaged": "damaged",
            "Returned to Supplier": "returned_to_supplier",
            "Sold": "sold"
        }
        # Pre-select matching status
        cur_key = self._unit.get("status", "in_stock")
        for txt, k in self._status_map.items():
            if k == cur_key:
                self.status_combo.setCurrentText(txt)
                break
        form.addRow(_field_label("NEW STATUS *"), self.status_combo)

        self.reason_edit = QTextEdit()
        self.reason_edit.setMaximumHeight(85)
        self.reason_edit.setPlaceholderText("Mandatory reason: e.g. Customer booking confirmed, allocated to test-drive fleet, transit damage identified…")
        form.addRow(_field_label("REASON *"), self.reason_edit)

        root.addLayout(form)

        # Button Box
        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        btn_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1;
                font-weight: 700; padding: 8px 18px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #E2E8F0; }
        """)
        cancel_btn.clicked.connect(self.reject)
        btn_box.addWidget(cancel_btn)

        confirm_btn = QPushButton("Apply Status Change")
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setStyleSheet("""
            QPushButton {
                background: #2563EB; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 20px; border-radius: 6px; font-size: 12px;
            }
            QPushButton:hover { background: #1D4ED8; }
        """)
        confirm_btn.clicked.connect(self._on_confirm)
        btn_box.addWidget(confirm_btn)

        root.addLayout(btn_box)

    def _on_confirm(self):
        new_st_key = self._status_map.get(self.status_combo.currentText(), "in_stock")
        reason = self.reason_edit.toPlainText().strip()
        if not reason:
            QMessageBox.warning(self, "Reason Required", "Please provide a valid reason for this vehicle status change.")
            return

        try:
            db.change_vehicle_unit_status(self._unit["id"], new_st_key, reason)
            QMessageBox.information(
                self, "Status Updated",
                f"Vehicle #{self._unit.get('chassis_no')} status updated to '{self.status_combo.currentText()}'."
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Status Update Error", e, context="change vehicle unit status")


class VehiclesPage(QWidget):
    """
    Unit-Level Physical Vehicles Inventory Register.
    Manages physical scooters with serial numbers, colour, status, cost, and stock ageing.
    """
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

        # ── Header Toolbar ────────────────────────────────────────────────────
        toolbar = QWidget()
        toolbar.setStyleSheet("background-color: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        tb_layout = QVBoxLayout(toolbar)
        tb_layout.setContentsMargins(28, 14, 28, 14)
        tb_layout.setSpacing(10)

        # Row 1: Title & Main Action Button
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title_lbl = QLabel("Vehicles Register (Unit-Level Physical Stock)")
        self.title_lbl.setStyleSheet("font-size: 19px; font-weight: 800; color: #0F172A; letter-spacing: -0.3px;")
        self.sub_lbl = QLabel("Track each physical scooter by VIN / Chassis, Motor, Battery, Status & Stock-Ageing")
        self.sub_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
        title_box.addWidget(self.title_lbl)
        title_box.addWidget(self.sub_lbl)
        row1.addLayout(title_box)

        row1.addStretch()

        # Add Vehicle Unit Button
        add_btn = QPushButton(" + Add Vehicle Unit")
        add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        add_btn.setIconSize(QSize(14, 14))
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                font-weight: 700; padding: 8px 18px; border-radius: 6px; font-size: 12.5px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_btn.clicked.connect(self._add_unit)
        row1.addWidget(add_btn)
        tb_layout.addLayout(row1)

        # Row 2: Search Bar & Multi-Dimensional Filters
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(10)

        # Search bar (any serial number)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search chassis, motor, battery, model…")
        self.search_edit.setFixedWidth(280)
        self.search_edit.setStyleSheet("""
            QLineEdit {
                background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 7px 12px; font-size: 12.5px; color: #0F172A;
            }
            QLineEdit:focus { border: 1.5px solid #10B981; background: #FFFFFF; }
        """)
        self.search_edit.textChanged.connect(self._refresh)
        row2.addWidget(self.search_edit)

        # Filter: EV Model
        self.model_filter = QComboBox()
        self.model_filter.addItem("All Models", "All Models")
        models = db.fetchall("""
            SELECT id, name FROM products
            WHERE category_id IN (SELECT id FROM categories WHERE type='scooter')
               OR name LIKE '%Falcon%'
            ORDER BY name ASC
        """)
        for m in models:
            self.model_filter.addItem(m["name"], m["id"])
        self.model_filter.setFixedWidth(160)
        self.model_filter.currentIndexChanged.connect(self._refresh)
        row2.addWidget(self.model_filter)

        # Filter: Status
        self.status_filter = QComboBox()
        self.status_filter.addItems([
            "All Statuses", "In Stock", "Reserved", "Sold", "Demo", "Damaged", "Returned to Supplier"
        ])
        self.status_filter.setFixedWidth(140)
        self.status_filter.currentIndexChanged.connect(self._refresh)
        row2.addWidget(self.status_filter)

        # Filter: Colour
        self.colour_filter = QComboBox()
        self.colour_filter.addItem("All Colours", "All Colours")
        self.colour_filter.setFixedWidth(130)
        self.colour_filter.currentIndexChanged.connect(self._refresh)
        row2.addWidget(self.colour_filter)

        row2.addStretch()
        tb_layout.addLayout(row2)

        root.addWidget(toolbar)

        # ── KPI Cards Row ─────────────────────────────────────────────────────
        kpi_row = QWidget()
        kpi_row.setStyleSheet("background-color: #F8FAFC;")
        kl = QHBoxLayout(kpi_row)
        kl.setContentsMargins(28, 14, 28, 8)
        kl.setSpacing(16)

        self._kpi_total = self._make_kpi("TOTAL REGISTERED", "0", "#2563EB", "scooter")
        self._kpi_instock = self._make_kpi("IN-STOCK AVAILABLE", "0", "#059669", "check_circle")
        self._kpi_demo = self._make_kpi("DEMO / RESERVED", "0", "#D97706", "target")
        self._kpi_val = self._make_kpi("STOCK VALUATION", "₹ 0.00", "#7C3AED", "rupee")

        kl.addWidget(self._kpi_total)
        kl.addWidget(self._kpi_instock)
        kl.addWidget(self._kpi_demo)
        kl.addWidget(self._kpi_val)
        root.addWidget(kpi_row)

        # ── Vehicles Table ────────────────────────────────────────────────────
        table_wrap = QWidget()
        table_wrap.setStyleSheet("background-color: #F8FAFC;")
        tw_lay = QVBoxLayout(table_wrap)
        tw_lay.setContentsMargins(28, 6, 28, 14)
        tw_lay.setSpacing(0)

        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
            }
        """)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(0, 0, 0, 0)
        card_lay.setSpacing(0)

        headers = [
            ("Chassis No. (VIN)", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            ("Motor No.", Qt.AlignmentFlag.AlignCenter),
            ("Battery No.", Qt.AlignmentFlag.AlignCenter),
            ("EV Model", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            ("Colour", Qt.AlignmentFlag.AlignCenter),
            ("Status", Qt.AlignmentFlag.AlignCenter),
            ("Cost Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            ("Stock Ageing", Qt.AlignmentFlag.AlignCenter),
        ]
        self._tbl = QTableWidget()
        self._tbl.setColumnCount(len(headers))
        for col, (text, align) in enumerate(headers):
            item = QTableWidgetItem(text)
            item.setTextAlignment(align)
            self._tbl.setHorizontalHeaderItem(col, item)

        hdr = self._tbl.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hdr.setStretchLastSection(True)
        widths = [(0, 200), (1, 160), (2, 160), (3, 170), (4, 120), (5, 120), (6, 130), (7, 120)]
        for col, col_w in widths:
            self._tbl.setColumnWidth(col, col_w)

        self._tbl.setShowGrid(False)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.verticalHeader().setDefaultSectionSize(44)
        self._tbl.setStyleSheet("""
            QTableWidget {
                border: none; background-color: #FFFFFF;
                alternate-background-color: #F8FAFC; font-size: 12.5px;
            }
            QTableWidget::item { padding: 4px 8px; border-bottom: 1px solid #F1F5F9; color: #1E293B; }
            QTableWidget::item:selected { background-color: #EFF6FF; color: #1E40AF; }
            QHeaderView::section {
                background-color: #F8FAFC; color: #475569; font-size: 11px; font-weight: 700;
                border: none; border-bottom: 1px solid #CBD5E1; padding: 8px 8px;
            }
        """)
        self._tbl.doubleClicked.connect(self._change_status)
        card_lay.addWidget(self._tbl, 1)

        # Bottom Action Bar
        action_bar = QWidget()
        action_bar.setStyleSheet("background: #FFFFFF; border-top: 1px solid #E2E8F0; border-radius: 0 0 8px 8px;")
        abl = QHBoxLayout(action_bar)
        abl.setContentsMargins(16, 8, 16, 8)
        abl.setSpacing(8)

        self._count_lbl = QLabel()
        self._count_lbl.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 600; border: none; background: transparent;")
        abl.addWidget(self._count_lbl)
        abl.addStretch()

        csv_btn = QPushButton(" Export CSV")
        csv_btn.setIcon(icons.get_icon("download", "#2563EB", "#1D4ED8", 13))
        csv_btn.setIconSize(QSize(13, 13))
        csv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        csv_btn.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE;
                font-size: 11.5px; font-weight: 700; padding: 6px 14px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #DBEAFE; }
        """)
        csv_btn.clicked.connect(self._export_csv)
        abl.addWidget(csv_btn)

        status_btn = QPushButton(" Change Status")
        status_btn.setIcon(icons.get_icon("refresh", "#D97706", "#B45309", 13))
        status_btn.setIconSize(QSize(13, 13))
        status_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        status_btn.setStyleSheet("""
            QPushButton {
                background-color: #FEF3C7; color: #D97706; border: 1px solid #FDE68A;
                font-size: 11.5px; font-weight: 700; padding: 6px 14px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #FDF6B2; }
        """)
        status_btn.clicked.connect(self._change_status)
        abl.addWidget(status_btn)

        add_btn2 = QPushButton(" + Add Vehicle Unit")
        add_btn2.setIcon(icons.get_icon("plus", "#059669", "#047857", 13))
        add_btn2.setIconSize(QSize(13, 13))
        add_btn2.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn2.setStyleSheet("""
            QPushButton {
                background-color: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
                font-size: 11.5px; font-weight: 700; padding: 6px 14px; border-radius: 6px;
            }
            QPushButton:hover { background-color: #D1FAE5; }
        """)
        add_btn2.clicked.connect(self._add_unit)
        abl.addWidget(add_btn2)

        card_lay.addWidget(action_bar)
        tw_lay.addWidget(card, 1)
        root.addWidget(table_wrap, 1)

    def _make_kpi(self, title: str, value: str, accent: str, icon_key: str = "scooter"):
        card = QFrame()
        card.setFixedHeight(74)
        card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
            }
        """)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(icons.get_pixmap(icon_key, accent, 20))
        icon_lbl.setStyleSheet("border: none; background: transparent;")
        lay.addWidget(icon_lbl)

        txt_lay = QVBoxLayout()
        txt_lay.setSpacing(2)
        txt_lay.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        t_lbl = QLabel(title)
        t_lbl.setStyleSheet("font-size: 10.5px; font-weight: 700; color: #64748B; letter-spacing: 0.5px; border: none; background: transparent;")

        v_lbl = QLabel(value)
        v_lbl.setObjectName("val")
        v_lbl.setStyleSheet(f"font-size: 18px; font-weight: 800; color: {accent}; border: none; background: transparent;")

        txt_lay.addWidget(t_lbl)
        txt_lay.addWidget(v_lbl)
        lay.addLayout(txt_lay, 1)
        return card

    def _selected_row(self):
        row = self._tbl.currentRow()
        if row < 0 or row >= len(self._data):
            return None
        return self._data[row]

    def _refresh(self):
        q = self.search_edit.text().strip()
        mod_val = self.model_filter.currentData()
        st_text = self.status_filter.currentText()
        st_val = {
            "In Stock": "in_stock",
            "Reserved": "reserved",
            "Sold": "sold",
            "Demo": "demo",
            "Damaged": "damaged",
            "Returned to Supplier": "returned_to_supplier"
        }.get(st_text, st_text)

        colour_val = self.colour_filter.currentText()

        filters = {}
        if q:
            filters["search"] = q
        if mod_val and mod_val != "All Models":
            filters["product_id"] = mod_val
        if st_val and st_val != "All Statuses":
            filters["status"] = st_val
        if colour_val and colour_val != "All Colours":
            filters["colour"] = colour_val

        rows = db.list_vehicle_units(filters)
        self._data = rows
        self._tbl.setRowCount(len(rows))

        # Dynamic colour filter options update
        colours_in_db = sorted(list({r["colour"] for r in rows if r.get("colour")}))
        if self.colour_filter.count() <= 1 and colours_in_db:
            for c in colours_in_db:
                self.colour_filter.addItem(c, c)

        for ri, r in enumerate(rows):
            st = str(r.get("status") or "in_stock").lower()
            days = int(r.get("days_in_stock") or 0)
            cost_p = float(r.get("cost_price") or 0.0)

            # Format status badge text
            st_display = {
                "in_stock": "✓ In Stock",
                "reserved": "⏳ Reserved",
                "sold": "● Sold",
                "demo": "⚡ Demo Unit",
                "damaged": "⚠️ Damaged",
                "returned_to_supplier": "↩ Returned"
            }.get(st, st.title())

            ageing_display = f"{days} day(s)" if st != "sold" else "Sold"

            vals = [
                r["chassis_no"],
                r.get("motor_no") or "—",
                r.get("battery_no") or "—",
                r.get("model_name") or "Falcon EV",
                r.get("colour") or "Standard",
                st_display,
                f"₹ {cost_p:,.2f}",
                ageing_display
            ]

            for ci, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter if ci == 6
                         else Qt.AlignmentFlag.AlignCenter if ci in (1, 2, 4, 5, 7)
                         else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                item = QTableWidgetItem(v)
                item.setTextAlignment(align)

                if ci == 0:
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    item.setForeground(QColor("#0F172A"))
                elif ci == 3:
                    f = item.font(); f.setWeight(QFont.Weight.DemiBold); item.setFont(f)
                elif ci == 5:
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    color_map = {
                        "in_stock": "#059669", "reserved": "#2563EB", "sold": "#64748B",
                        "demo": "#7C3AED", "damaged": "#DC2626", "returned_to_supplier": "#D97706"
                    }
                    item.setForeground(QColor(color_map.get(st, "#0F172A")))
                elif ci == 6:
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                elif ci == 7:
                    f = item.font(); f.setWeight(QFont.Weight.Bold); item.setFont(f)
                    if st != "sold":
                        if days < 30:
                            item.setForeground(QColor("#059669"))
                        elif days <= 90:
                            item.setForeground(QColor("#D97706"))
                        else:
                            item.setForeground(QColor("#DC2626"))
                    else:
                        item.setForeground(QColor("#94A3B8"))

                self._tbl.setItem(ri, ci, item)

        # Refresh KPI Cards
        kpi_data = db.get_vehicle_unit_kpis()
        self._kpi_total.findChild(QLabel, "val").setText(str(kpi_data.get("total_units", 0)))
        self._kpi_instock.findChild(QLabel, "val").setText(str(kpi_data.get("in_stock", 0)))
        demo_res = int(kpi_data.get("demo", 0)) + int(kpi_data.get("reserved", 0))
        self._kpi_demo.findChild(QLabel, "val").setText(str(demo_res))
        val_rupees = float(kpi_data.get("valuation_rupees", 0.0))
        self._kpi_val.findChild(QLabel, "val").setText(f"₹ {val_rupees:,.2f}")

        self._count_lbl.setText(f"{len(rows)} vehicle unit(s) registered")

    def _add_unit(self):
        cur_prod_id = self.model_filter.currentData()
        pre_id = cur_prod_id if (cur_prod_id and cur_prod_id != "All Models") else None
        dlg = AddVehicleUnitDialog(self, preselected_product_id=pre_id)
        if dlg.exec():
            self._refresh()

    def _change_status(self):
        unit = self._selected_row()
        if not unit:
            QMessageBox.information(self, "Select Vehicle Unit", "Please select a vehicle unit from the table first.")
            return
        dlg = ChangeVehicleStatusDialog(self, unit=unit)
        if dlg.exec():
            self._refresh()

    def _export_csv(self):
        if not getattr(self, "_data", None):
            QMessageBox.information(self, "No Data", "No vehicle units to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Vehicle Inventory Register", "", "CSV Files (*.csv)")
        if not path:
            return
        import csv
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self._data[0].keys())
                writer.writeheader()
                writer.writerows(self._data)
            QMessageBox.information(self, "Exported", f"Vehicle register exported successfully to:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "Export Error", f"Could not export CSV:\n{e}")
