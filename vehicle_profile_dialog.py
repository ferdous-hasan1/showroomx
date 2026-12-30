"""
vehicle_profile_dialog.py — Permanent Individual Vehicle Profile & Aftersales Dossier
Tracks all 14 vehicle lifecycle fields:
1. Vehicle ID (e.g. VEH-0001)
2. Customer ID
3. Invoice number
4. Chassis / VIN
5. Motor number
6. Battery serial number
7. Charger serial number
8. Model and variant
9. Colour
10. Purchase date
11. Delivery date
12. Odometer reading
13. Warranty information
14. Registration information
Plus searchable service & maintenance history.
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Optional, Dict, Any, List

from PyQt6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame, QComboBox, QMessageBox, QTabWidget, QScrollArea,
    QGridLayout, QDoubleSpinBox, QTextEdit, QCheckBox, QInputDialog
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QColor, QFont, QPixmap

import database as db
import icons
from animations import show_toast


def _fmt(val: float) -> str:
    return f"₹ {val:,.2f}"


def _badge(text: str, bg: str, fg: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setStyleSheet(f"""
        background-color: {bg};
        color: {fg};
        font-size: 11px;
        font-weight: 700;
        border-radius: 5px;
        padding: 5px 12px;
        border: none;
    """)
    return lbl


def _format_warranty_badge(vehicle: dict, is_warranty_valid: bool = True):
    """
    Computes dynamic warranty badge text and styling based on actual
    warranty_start_date, warranty_end_date, and warranty_status.
    """
    w_st = (vehicle.get("warranty_status") or "ACTIVE").upper()
    w_end_str = (vehicle.get("warranty_end_date") or "").strip()
    w_start_str = (vehicle.get("warranty_start_date") or vehicle.get("purchase_date") or "").strip()

    today = datetime.now().date()

    if w_st == "VOID":
        return "⚠ WARRANTY VOID", "#FEF2F2", "#DC2626"
    if w_st == "CLAIMED":
        return "✓ WARRANTY CLAIMED", "#EFF6FF", "#2563EB"

    end_date = None
    if w_end_str and len(w_end_str) >= 10:
        try:
            end_date = datetime.strptime(w_end_str[:10], "%Y-%m-%d").date()
        except Exception:
            end_date = None

    if w_st == "EXPIRED" or (end_date and end_date < today) or not is_warranty_valid:
        if end_date:
            return f"⚠ WARRANTY EXPIRED (ended {w_end_str})", "#FEF2F2", "#DC2626"
        return "⚠ WARRANTY EXPIRED", "#FEF2F2", "#DC2626"

    start_date = None
    if w_start_str and len(w_start_str) >= 10:
        try:
            start_date = datetime.strptime(w_start_str[:10], "%Y-%m-%d").date()
        except Exception:
            start_date = None

    term_label = ""
    if start_date and end_date and end_date > start_date:
        days = (end_date - start_date).days
        years = days / 365.25
        if abs(years - round(years)) < 0.15:
            r_yr = round(years)
            term_label = f"{r_yr}-YR" if r_yr > 0 else ""
        elif abs(years - (round(years * 2) / 2)) < 0.1:
            term_label = f"{years:.1f}-YR"
        elif days >= 30:
            months = round(days / 30.4)
            term_label = f"{months}-MO"
    elif vehicle.get("battery_warranty_months"):
        bm = int(vehicle.get("battery_warranty_months") or 36)
        if bm % 12 == 0:
            term_label = f"{bm // 12}-YR"
        else:
            term_label = f"{bm}-MO"

    if term_label and w_end_str:
        text = f"✓ {term_label} WARRANTY ACTIVE (until {w_end_str})"
    elif w_end_str:
        text = f"✓ WARRANTY ACTIVE (until {w_end_str})"
    elif term_label:
        text = f"✓ {term_label} WARRANTY ACTIVE"
    else:
        text = "✓ WARRANTY ACTIVE"

    return text, "#DCFCE7", "#166534"


class VehicleEditDialog(QDialog):
    """
    Modal to edit vehicle registration, insurance, odometer, warranty, and hardware serials.
    """
    def __init__(self, vehicle: dict, parent=None):
        super().__init__(parent)
        self.vehicle = vehicle
        self.setWindowTitle(f"Edit Vehicle Profile — {vehicle.get('vehicle_code', 'VEH')} ({vehicle.get('chassis_no', '')})")
        self.setFixedSize(660, 720)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Title
        hdr = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("edit", "#059669", 22))
        hdr.addWidget(ic)
        t_lbl = QLabel("Edit Vehicle Record & Aftersales Details")
        t_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        hdr.addWidget(t_lbl)
        hdr.addStretch()
        root.addLayout(hdr)

        # Scroll area for form
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QFrame()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(12)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        lbl_s = "font-size: 11px; font-weight: 700; color: #475569;"
        edit_s = "border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 8px; font-size: 12px; height: 32px; background: #FFFFFF;"

        # Row 0: Model & Variant
        l0 = QLabel("MODEL NAME *"); l0.setStyleSheet(lbl_s); grid.addWidget(l0, 0, 0)
        self.model_edit = QLineEdit(self.vehicle.get("model_name", "")); self.model_edit.setStyleSheet(edit_s)
        grid.addWidget(self.model_edit, 0, 1)

        l0b = QLabel("VARIANT"); l0b.setStyleSheet(lbl_s); grid.addWidget(l0b, 0, 2)
        self.variant_edit = QLineEdit(self.vehicle.get("variant", "")); self.variant_edit.setStyleSheet(edit_s)
        grid.addWidget(self.variant_edit, 0, 3)

        # Row 1: Chassis / VIN (read-only key) & Color
        l1 = QLabel("CHASSIS / VIN *"); l1.setStyleSheet(lbl_s); grid.addWidget(l1, 1, 0)
        self.vin_edit = QLineEdit(self.vehicle.get("chassis_no", "")); self.vin_edit.setStyleSheet(edit_s)
        grid.addWidget(self.vin_edit, 1, 1)

        l1b = QLabel("COLOUR"); l1b.setStyleSheet(lbl_s); grid.addWidget(l1b, 1, 2)
        self.color_edit = QLineEdit(self.vehicle.get("color", "")); self.color_edit.setStyleSheet(edit_s)
        grid.addWidget(self.color_edit, 1, 3)

        # Row 2: Motor No & Battery Serial
        l2 = QLabel("MOTOR NUMBER"); l2.setStyleSheet(lbl_s); grid.addWidget(l2, 2, 0)
        self.motor_edit = QLineEdit(self.vehicle.get("motor_no", "")); self.motor_edit.setStyleSheet(edit_s)
        grid.addWidget(self.motor_edit, 2, 1)

        l2b = QLabel("BATTERY SERIAL"); l2b.setStyleSheet(lbl_s); grid.addWidget(l2b, 2, 2)
        self.battery_edit = QLineEdit(self.vehicle.get("battery_serial", "")); self.battery_edit.setStyleSheet(edit_s)
        grid.addWidget(self.battery_edit, 2, 3)

        # Row 3: Charger Serial & Key No
        l3 = QLabel("CHARGER SERIAL"); l3.setStyleSheet(lbl_s); grid.addWidget(l3, 3, 0)
        self.charger_edit = QLineEdit(self.vehicle.get("charger_serial", "")); self.charger_edit.setStyleSheet(edit_s)
        grid.addWidget(self.charger_edit, 3, 1)

        l3b = QLabel("KEY NUMBER"); l3b.setStyleSheet(lbl_s); grid.addWidget(l3b, 3, 2)
        self.key_edit = QLineEdit(self.vehicle.get("key_no", "")); self.key_edit.setStyleSheet(edit_s)
        grid.addWidget(self.key_edit, 3, 3)

        # Row 4: Registration Number & RTO Office
        l4 = QLabel("REG NUMBER (PLATE)"); l4.setStyleSheet(lbl_s); grid.addWidget(l4, 4, 0)
        self.reg_edit = QLineEdit(self.vehicle.get("reg_number", "")); self.reg_edit.setStyleSheet(edit_s + "font-weight: bold; color: #2563EB;")
        grid.addWidget(self.reg_edit, 4, 1)

        l4b = QLabel("RTO OFFICE"); l4b.setStyleSheet(lbl_s); grid.addWidget(l4b, 4, 2)
        self.rto_edit = QLineEdit(self.vehicle.get("rto_office", "")); self.rto_edit.setStyleSheet(edit_s)
        grid.addWidget(self.rto_edit, 4, 3)

        # Row 5: RTO Status & RC Delivery Date
        l5 = QLabel("RC / RTO STATUS"); l5.setStyleSheet(lbl_s); grid.addWidget(l5, 5, 0)
        self.rto_status_combo = QComboBox()
        self.rto_status_combo.addItems(["DOCUMENTS_PENDING", "SUBMITTED_TO_RTO", "NUMBER_ALLOCATED", "RC_HANDED_OVER"])
        self.rto_status_combo.setCurrentText(self.vehicle.get("rto_status", "DOCUMENTS_PENDING"))
        self.rto_status_combo.setStyleSheet(edit_s)
        grid.addWidget(self.rto_status_combo, 5, 1)

        l5b = QLabel("RC HANDOVER DATE"); l5b.setStyleSheet(lbl_s); grid.addWidget(l5b, 5, 2)
        self.rc_date_edit = QLineEdit(self.vehicle.get("rc_delivery_date", "")); self.rc_date_edit.setPlaceholderText("YYYY-MM-DD"); self.rc_date_edit.setStyleSheet(edit_s)
        grid.addWidget(self.rc_date_edit, 5, 3)

        # Row 6: Insurance Policy & Provider
        l6 = QLabel("INSURANCE POLICY #"); l6.setStyleSheet(lbl_s); grid.addWidget(l6, 6, 0)
        self.ins_policy_edit = QLineEdit(self.vehicle.get("insurance_policy_no", "")); self.ins_policy_edit.setStyleSheet(edit_s)
        grid.addWidget(self.ins_policy_edit, 6, 1)

        l6b = QLabel("INSURANCE COMPANY"); l6b.setStyleSheet(lbl_s); grid.addWidget(l6b, 6, 2)
        self.ins_company_edit = QLineEdit(self.vehicle.get("insurance_company", "")); self.ins_company_edit.setStyleSheet(edit_s)
        grid.addWidget(self.ins_company_edit, 6, 3)

        # Row 7: Insurance Expiry & Odometer Reading
        l7 = QLabel("INSURANCE EXPIRY"); l7.setStyleSheet(lbl_s); grid.addWidget(l7, 7, 0)
        self.ins_exp_edit = QLineEdit(self.vehicle.get("insurance_expiry_date", "")); self.ins_exp_edit.setPlaceholderText("YYYY-MM-DD"); self.ins_exp_edit.setStyleSheet(edit_s)
        grid.addWidget(self.ins_exp_edit, 7, 1)

        l7b = QLabel("CURRENT ODOMETER (KM)"); l7b.setStyleSheet(lbl_s); grid.addWidget(l7b, 7, 2)
        self.odo_spin = QDoubleSpinBox()
        self.odo_spin.setRange(0, 999999)
        self.odo_spin.setValue(float(self.vehicle.get("current_odometer_km", 0.0) or 0.0))
        self.odo_spin.setSuffix(" km")
        self.odo_spin.setStyleSheet(edit_s)
        grid.addWidget(self.odo_spin, 7, 3)

        # Row 8: Purchase Date & Delivery Date
        l8 = QLabel("PURCHASE DATE"); l8.setStyleSheet(lbl_s); grid.addWidget(l8, 8, 0)
        self.pur_date_edit = QLineEdit(self.vehicle.get("purchase_date", "")); self.pur_date_edit.setPlaceholderText("YYYY-MM-DD"); self.pur_date_edit.setStyleSheet(edit_s)
        grid.addWidget(self.pur_date_edit, 8, 1)

        l8b = QLabel("DELIVERY DATE"); l8b.setStyleSheet(lbl_s); grid.addWidget(l8b, 8, 2)
        self.deliv_date_edit = QLineEdit(self.vehicle.get("delivery_date", "")); self.deliv_date_edit.setPlaceholderText("YYYY-MM-DD"); self.deliv_date_edit.setStyleSheet(edit_s)
        grid.addWidget(self.deliv_date_edit, 8, 3)

        # Row 9: Warranty Start Date & Warranty Expiry Date
        l9a = QLabel("WARRANTY START DATE"); l9a.setStyleSheet(lbl_s); grid.addWidget(l9a, 9, 0)
        start_def = self.vehicle.get("warranty_start_date") or self.vehicle.get("purchase_date") or ""
        self.w_start_edit = QLineEdit(start_def); self.w_start_edit.setPlaceholderText("YYYY-MM-DD"); self.w_start_edit.setStyleSheet(edit_s)
        grid.addWidget(self.w_start_edit, 9, 1)

        l9 = QLabel("WARRANTY EXPIRY DATE"); l9.setStyleSheet(lbl_s); grid.addWidget(l9, 9, 2)
        self.w_exp_edit = QLineEdit(self.vehicle.get("warranty_end_date", "")); self.w_exp_edit.setPlaceholderText("YYYY-MM-DD"); self.w_exp_edit.setStyleSheet(edit_s + "font-weight: bold; color: #059669;")
        self.w_exp_edit.textChanged.connect(self._on_warranty_expiry_changed)
        grid.addWidget(self.w_exp_edit, 9, 3)

        # Row 10: Quick Warranty Tenure Presets
        l10 = QLabel("QUICK WARRANTY PRESETS"); l10.setStyleSheet(lbl_s); grid.addWidget(l10, 10, 0)
        preset_box = QHBoxLayout()
        preset_box.setSpacing(6)
        for yr_label, yrs in [("1 Year (12m)", 1), ("2 Years (24m)", 2), ("3 Years (36m)", 3), ("5 Years (60m)", 5)]:
            btn = QPushButton(yr_label)
            btn.setFixedHeight(26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
                    border-radius: 4px; font-size: 11px; font-weight: 700; padding: 2px 8px;
                }
                QPushButton:hover { background-color: #D1FAE5; }
            """)
            btn.clicked.connect(lambda _, y=yrs: self._apply_warranty_years_preset(y))
            preset_box.addWidget(btn)
        preset_box.addStretch()
        grid.addLayout(preset_box, 10, 1, 1, 3)

        # Row 11: Battery / Motor Warranty Months & KM Limit
        l11a = QLabel("BATTERY / MOTOR (MOS)"); l11a.setStyleSheet(lbl_s); grid.addWidget(l11a, 11, 0)
        self.w_months_spin = QDoubleSpinBox()
        self.w_months_spin.setRange(1, 120)
        self.w_months_spin.setDecimals(0)
        self.w_months_spin.setValue(float(self.vehicle.get("battery_warranty_months") or 36))
        self.w_months_spin.setSuffix(" Months")
        self.w_months_spin.setStyleSheet(edit_s)
        grid.addWidget(self.w_months_spin, 11, 1)

        l11b = QLabel("WARRANTY KM LIMIT"); l11b.setStyleSheet(lbl_s); grid.addWidget(l11b, 11, 2)
        self.w_km_spin = QDoubleSpinBox()
        self.w_km_spin.setRange(1000, 500000)
        self.w_km_spin.setSingleStep(5000)
        self.w_km_spin.setDecimals(0)
        self.w_km_spin.setValue(float(self.vehicle.get("battery_warranty_km") or 30000.0))
        self.w_km_spin.setSuffix(" km")
        self.w_km_spin.setStyleSheet(edit_s)
        grid.addWidget(self.w_km_spin, 11, 3)

        # Row 12: Warranty Status
        l12 = QLabel("WARRANTY STATUS"); l12.setStyleSheet(lbl_s); grid.addWidget(l12, 12, 0)
        self.w_status_combo = QComboBox()
        self.w_status_combo.addItems(["ACTIVE", "EXPIRED", "VOID", "CLAIMED"])
        self.w_status_combo.setCurrentText(self.vehicle.get("warranty_status", "ACTIVE"))
        self.w_status_combo.setStyleSheet(edit_s)
        grid.addWidget(self.w_status_combo, 12, 1)

        lay.addLayout(grid)

        # HSRP Checkbox
        self.hsrp_chk = QCheckBox("HSRP (High Security Registration Plate) Fitted & Validated")
        self.hsrp_chk.setChecked(bool(self.vehicle.get("hsrp_fitted", 0)))
        self.hsrp_chk.setStyleSheet("font-size: 12px; font-weight: 600; color: #1E293B; margin-top: 4px;")
        lay.addWidget(self.hsrp_chk)

        # Notes
        n_lbl = QLabel("AFTER-SALES & SERVICE NOTES")
        n_lbl.setStyleSheet(lbl_s)
        lay.addWidget(n_lbl)
        self.notes_edit = QTextEdit(self.vehicle.get("notes", ""))
        self.notes_edit.setFixedHeight(70)
        self.notes_edit.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 6px; font-size: 12px;")
        lay.addWidget(self.notes_edit)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Buttons
        btns = QHBoxLayout()
        btns.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(36)
        cancel_btn.setStyleSheet("background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 16px; font-weight: 600;")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        save_btn = QPushButton("✓ Save Vehicle Profile")
        save_btn.setFixedHeight(36)
        save_btn.setStyleSheet("background: #059669; color: #FFFFFF; border: none; border-radius: 6px; padding: 0 20px; font-weight: 700;")
        save_btn.clicked.connect(self._save)
        btns.addWidget(save_btn)

        root.addLayout(btns)

    def _apply_warranty_years_preset(self, yrs: int):
        s_text = self.w_start_edit.text().strip() or self.pur_date_edit.text().strip() or datetime.now().strftime("%Y-%m-%d")
        try:
            st = datetime.strptime(s_text[:10], "%Y-%m-%d").date()
            new_end = st.replace(year=st.year + yrs)
            self.w_exp_edit.setText(new_end.strftime("%Y-%m-%d"))
        except Exception:
            try:
                y = int(s_text[:4]) + yrs
                self.w_exp_edit.setText(f"{y}{s_text[4:10]}")
            except Exception:
                pass
        self.w_months_spin.setValue(yrs * 12)
        self.w_status_combo.setCurrentText("ACTIVE")

    def _on_warranty_expiry_changed(self, text: str):
        t = text.strip()
        if len(t) == 10:
            try:
                end_dt = datetime.strptime(t, "%Y-%m-%d").date()
                today = datetime.now().date()
                if end_dt < today:
                    self.w_status_combo.setCurrentText("EXPIRED")
                else:
                    self.w_status_combo.setCurrentText("ACTIVE")

                s_text = self.w_start_edit.text().strip() or self.pur_date_edit.text().strip()
                if s_text and len(s_text) >= 10:
                    start_dt = datetime.strptime(s_text[:10], "%Y-%m-%d").date()
                    if end_dt > start_dt:
                        months = max(1, round((end_dt - start_dt).days / 30.4))
                        self.w_months_spin.setValue(months)
            except Exception:
                pass

    def _save(self):
        mname = self.model_edit.text().strip()
        vin = self.vin_edit.text().strip().upper()
        if not mname or not vin:
            QMessageBox.warning(self, "Validation", "Model Name and Chassis / VIN are required.")
            return

        data = dict(self.vehicle)
        data.update({
            "model_name": mname,
            "variant": self.variant_edit.text().strip() or "Standard",
            "chassis_no": vin,
            "color": self.color_edit.text().strip(),
            "motor_no": self.motor_edit.text().strip(),
            "battery_serial": self.battery_edit.text().strip(),
            "charger_serial": self.charger_edit.text().strip(),
            "key_no": self.key_edit.text().strip(),
            "reg_number": self.reg_edit.text().strip().upper(),
            "rto_office": self.rto_edit.text().strip(),
            "rto_status": self.rto_status_combo.currentText(),
            "rc_delivery_date": self.rc_date_edit.text().strip(),
            "insurance_policy_no": self.ins_policy_edit.text().strip(),
            "insurance_company": self.ins_company_edit.text().strip(),
            "insurance_expiry_date": self.ins_exp_edit.text().strip(),
            "current_odometer_km": self.odo_spin.value(),
            "purchase_date": self.pur_date_edit.text().strip(),
            "delivery_date": self.deliv_date_edit.text().strip(),
            "warranty_start_date": self.w_start_edit.text().strip(),
            "warranty_end_date": self.w_exp_edit.text().strip(),
            "battery_warranty_months": int(self.w_months_spin.value()),
            "motor_warranty_months": int(self.w_months_spin.value()),
            "battery_warranty_km": float(self.w_km_spin.value()),
            "motor_warranty_km": float(self.w_km_spin.value()),
            "warranty_status": self.w_status_combo.currentText(),
            "hsrp_fitted": 1 if self.hsrp_chk.isChecked() else 0,
            "notes": self.notes_edit.toPlainText().strip()
        })

        try:
            db.save_customer_vehicle(data)
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Error Saving Vehicle", str(e))


class VehicleProfileDialog(QDialog):
    """
    Permanent Individual Vehicle Profile & Dossier dialog.
    Displays all 14 lifecycle fields and a searchable history of workshop maintenance and warranty records.
    """
    def __init__(self, chassis_no_or_id, parent=None):
        super().__init__(parent)
        self.chassis_no_or_id = chassis_no_or_id
        self._history_data = None
        self._job_cards = []
        self.setMinimumSize(960, 700)
        self.resize(1000, 720)
        self.setModal(True)
        self._root_lay = QVBoxLayout(self)
        self._root_lay.setContentsMargins(24, 20, 24, 20)
        self._root_lay.setSpacing(14)
        self._load_data()
        self._build_ui()

    def _clear_layout_recursively(self, lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            l = item.layout()
            if l is not None:
                self._clear_layout_recursively(l)

    def _load_data(self):
        if isinstance(self.chassis_no_or_id, int):
            v = db.get_customer_vehicle(vehicle_id=self.chassis_no_or_id)
            chassis = v.get("chassis_no") if v else ""
        else:
            chassis = str(self.chassis_no_or_id).strip()

        self._history_data = db.get_vehicle_full_history(chassis) if chassis else {}
        self._vehicle = self._history_data.get("vehicle") or {}
        self._customer = self._history_data.get("customer") or {}
        self._invoice = self._history_data.get("invoice") or {}
        self._job_cards = self._history_data.get("job_cards") or []

    def _build_ui(self):
        # Clear previous UI widgets so updates happen cleanly and immediately
        while self._root_lay.count():
            item = self._root_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            l = item.layout()
            if l is not None:
                self._clear_layout_recursively(l)

        v = self._vehicle
        c = self._customer
        vin = v.get("chassis_no", "UNKNOWN")
        v_code = v.get("vehicle_code", "VEH")
        model = v.get("model_name", "Falcon EV")

        self.setWindowTitle(f"Permanent Vehicle Dossier — {v_code} • {model} ({vin})")

        # ── Header Dossier Banner ─────────────────────────────────────────────
        hdr_frame = QFrame()
        hdr_frame.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F0FDF4, stop:1 #ECFDF5);
                border: 1.5px solid #A7F3D0;
                border-radius: 10px;
            }
        """)
        hl = QHBoxLayout(hdr_frame)
        hl.setContentsMargins(18, 14, 18, 14)
        hl.setSpacing(14)

        ic_lbl = QLabel()
        ic_lbl.setPixmap(icons.get_pixmap("scooter", "#059669", 36))
        ic_lbl.setStyleSheet("background: #FFFFFF; border: 1.5px solid #10B981; border-radius: 20px; padding: 4px;")
        hl.addWidget(ic_lbl)

        vb = QVBoxLayout()
        vb.setSpacing(3)
        v_title = QLabel(f"<font color='#059669'><b>{v_code}</b></font> &nbsp;•&nbsp; <b>{model}</b> <font color='#64748B'>({v.get('variant', 'Standard')})</font>")
        v_title.setStyleSheet("font-size: 17px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        c_sub = QLabel(f"Registered Owner: <b>{v.get('cust_name') or 'Customer'}</b> &nbsp;•&nbsp; Mobile: <b>{v.get('cust_phone') or '—'}</b> &nbsp;•&nbsp; Customer ID: <b>CUST-{v.get('customer_id') or 0:04d}</b>")
        c_sub.setStyleSheet("font-size: 12px; color: #475569; border: none; background: transparent;")
        vb.addWidget(v_title)
        vb.addWidget(c_sub)
        hl.addLayout(vb, 1)

        # Badges Column
        bb_wrap = QWidget()
        bb_wrap.setStyleSheet("background: transparent; border: none;")
        bb = QVBoxLayout(bb_wrap)
        bb.setContentsMargins(0, 0, 0, 0)
        bb.setSpacing(6)
        bb.setAlignment(Qt.AlignmentFlag.AlignRight)

        # Warranty Status Badge (Dynamically calculated based on actual dates & policy)
        is_w_valid = self._history_data.get("is_warranty_valid", True)
        badge_text, bg_col, fg_col = _format_warranty_badge(v, is_w_valid)
        bb.addWidget(_badge(badge_text, bg_col, fg_col))

        # Registration Plate Badge
        reg_no = v.get("reg_number") or ""
        if reg_no:
            bb.addWidget(_badge(f"PLATE: {reg_no}", "#DBEAFE", "#1E40AF"))
        else:
            bb.addWidget(_badge("RTO REGISTRATION PENDING", "#FEF3C7", "#92400E"))

        hl.addWidget(bb_wrap)
        self._root_lay.addWidget(hdr_frame)

        # ── Tabbed View: Specifications vs Searchable Service History ─────────
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #E2E8F0;
                background: #FFFFFF;
                border-radius: 8px;
            }
            QTabBar::tab {
                font-size: 12.5px;
                font-weight: 700;
                color: #64748B;
                padding: 8px 20px;
                border: none;
                border-bottom: 2px solid transparent;
            }
            QTabBar::tab:selected {
                color: #059669;
                border-bottom: 2.5px solid #059669;
            }
        """)

        # Tab 1: Vehicle Specifications & Coverage Dossier
        self.tabs.addTab(self._build_spec_tab(), " Vehicle Profile && Identifiers")

        # Tab 2: Searchable Maintenance & Service History
        self.tabs.addTab(self._build_history_tab(), f" Service && Maintenance Logs ({len(self._job_cards)})")

        self._root_lay.addWidget(self.tabs, 1)

        # ── Footer Actions ───────────────────────────────────────────────────
        foot = QHBoxLayout()
        foot.setSpacing(10)

        # Quick stats on left
        tot_spend = self._history_data.get("total_service_spend", 0.0)
        km_disp = f"{int(float(v.get('current_odometer_km') or 0)):,} km"
        foot_info = QLabel(f"<b>Current Odometer:</b> <font color='#059669'>{km_disp}</font> &nbsp;|&nbsp; <b>Lifetime Maintenance:</b> {_fmt(tot_spend)}")
        foot_info.setStyleSheet("font-size: 12px; color: #475569;")
        foot.addWidget(foot_info)

        foot.addStretch()

        btn_edit = QPushButton(" Edit Profile Details")
        btn_edit.setIcon(icons.get_icon("edit", "#334155", "#0F172A", 14))
        btn_edit.setFixedHeight(36)
        btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_edit.setStyleSheet("background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 14px; font-weight: 700; font-size: 12px;")
        btn_edit.clicked.connect(self._edit_profile)
        foot.addWidget(btn_edit)

        btn_service = QPushButton(" + Book Service / Job Card")
        btn_service.setIcon(icons.get_icon("wrench", "#FFFFFF", "#FFFFFF", 14))
        btn_service.setFixedHeight(36)
        btn_service.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_service.setStyleSheet("background: #059669; color: #FFFFFF; border: none; border-radius: 6px; padding: 0 18px; font-weight: 700; font-size: 12px;")
        btn_service.clicked.connect(self._create_job_card)
        foot.addWidget(btn_service)

        btn_close = QPushButton("Close")
        btn_close.setFixedHeight(36)
        btn_close.setFixedWidth(80)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("background: #F8FAFC; color: #475569; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600; font-size: 12px;")
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)

        self._root_lay.addLayout(foot)

    def _build_spec_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(12)

        v = self._vehicle
        c = self._customer

        # Section 1: Hardware Identifiers
        c1 = self._make_card("HARDWARE SPECIFICATIONS & SERIAL NUMBERS", "tool")
        g1 = QGridLayout()
        g1.setHorizontalSpacing(14)
        g1.setVerticalSpacing(8)

        self._add_field(g1, 0, 0, "Chassis / VIN", v.get("chassis_no", "—"), is_bold=True, fg="#0F172A")
        self._add_field(g1, 0, 1, "Motor Number", v.get("motor_no") or "—")
        self._add_field(g1, 1, 0, "Battery Serial", v.get("battery_serial") or "—")
        self._add_field(g1, 1, 1, "Charger Serial", v.get("charger_serial") or "—")
        self._add_field(g1, 2, 0, "Body Colour", v.get("color") or "Emerald Green")
        self._add_field(g1, 2, 1, "Key Number", v.get("key_no") or "—")
        c1.layout().addLayout(g1)
        cl.addWidget(c1)

        # Section 2: Ownership & Purchase Details
        c2 = self._make_card("OWNERSHIP, SALE & DELIVERY RECORDS", "calendar")
        g2 = QGridLayout()
        g2.setHorizontalSpacing(14)
        g2.setVerticalSpacing(8)

        self._add_field(g2, 0, 0, "Customer ID & Name", f"CUST-{v.get('customer_id') or 0:04d} • {v.get('cust_name') or 'Customer'}", is_bold=True)
        self._add_field(g2, 0, 1, "Sales Invoice #", v.get("invoice_no") or "—", fg="#059669", is_bold=True)
        self._add_field(g2, 1, 0, "Purchase Date", v.get("purchase_date") or "—")
        self._add_field(g2, 1, 1, "Handover / Delivery Date", v.get("delivery_date") or "—")

        # Current Odometer with inline update button
        odo_val = f"{int(float(v.get('current_odometer_km') or 0)):,} km"
        self._add_field(g2, 2, 0, "Current Odometer", odo_val, is_bold=True, fg="#0284C7")
        self._add_field(g2, 2, 1, "Owner Address", v.get("cust_address") or "Showroom Retail Client")
        c2.layout().addLayout(g2)
        cl.addWidget(c2)

        # Section 3: Warranty & Registration Coverage
        c3 = self._make_card("WARRANTY & RTO REGISTRATION COMPLIANCE", "shield")
        g3 = QGridLayout()
        g3.setHorizontalSpacing(14)
        g3.setVerticalSpacing(8)

        b_mos = v.get('battery_warranty_months') or 36
        b_km = v.get('battery_warranty_km') or 30000.0
        m_mos = v.get('motor_warranty_months') or 36
        m_km = v.get('motor_warranty_km') or 30000.0

        bat_w = f"{int(b_mos)} Mos / {int(float(b_km)):,} km"
        mot_w = f"{int(m_mos)} Mos / {int(float(m_km)):,} km"
        w_start = v.get('warranty_start_date') or v.get('purchase_date') or '—'
        w_end = v.get('warranty_end_date') or '—'
        w_range = f"{w_start} to {w_end}"

        self._add_field(g3, 0, 0, "Battery Warranty Policy", bat_w, fg="#166534", is_bold=True)
        self._add_field(g3, 0, 1, "Motor Warranty Policy", mot_w, fg="#166534", is_bold=True)
        self._add_field(g3, 1, 0, "Warranty Active Period", w_range)
        self._add_field(g3, 1, 1, "Warranty Status", (v.get("warranty_status") or "ACTIVE").upper(), is_bold=True)

        reg_val = v.get("reg_number") or "— Pending Allocation —"
        self._add_field(g3, 2, 0, "RTO Registration Plate", reg_val, fg="#1E40AF", is_bold=True)
        self._add_field(g3, 2, 1, "RTO Stage / Status", v.get("rto_status", "DOCUMENTS_PENDING").replace("_", " ").title())

        ins_val = f"{v.get('insurance_company', '')} #{v.get('insurance_policy_no', '—')}"
        self._add_field(g3, 3, 0, "Insurance Policy", ins_val)
        self._add_field(g3, 3, 1, "Insurance Valid Till", v.get("insurance_expiry_date") or "—")
        c3.layout().addLayout(g3)
        cl.addWidget(c3)

        scroll.setWidget(content)
        lay.addWidget(scroll)
        return tab

    def _build_history_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        # Search Bar for service records
        top_bar = QHBoxLayout()
        s_ic = QLabel()
        s_ic.setPixmap(icons.get_pixmap("search", "#64748B", 14))
        top_bar.addWidget(s_ic)

        self.hist_search = QLineEdit()
        self.hist_search.setPlaceholderText("Filter service records by complaint, technician, work done, or parts replaced…")
        self.hist_search.setStyleSheet("border: 1px solid #CBD5E1; border-radius: 6px; padding: 0 10px; height: 32px; font-size: 12px;")
        self.hist_search.textChanged.connect(self._filter_history)
        top_bar.addWidget(self.hist_search, 1)

        btn_add_jc = QPushButton("+ New Job Card")
        btn_add_jc.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 12))
        btn_add_jc.setStyleSheet("background: #059669; color: #FFFFFF; font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 14px; height: 32px;")
        btn_add_jc.clicked.connect(self._create_job_card)
        top_bar.addWidget(btn_add_jc)
        lay.addLayout(top_bar)

        # Service History Table
        self.tbl_hist = QTableWidget()
        self.tbl_hist.setColumnCount(8)
        self.tbl_hist.setHorizontalHeaderLabels([
            "JC #", "Date", "Service Category", "Odometer",
            "Technician", "Parts Used", "Total (₹)", "Status"
        ])
        h = self.tbl_hist.horizontalHeader()
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for c, w in [(0, 110), (1, 95), (3, 85), (4, 110), (5, 80), (6, 95), (7, 100)]:
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            self.tbl_hist.setColumnWidth(c, w)

        self.tbl_hist.setShowGrid(False)
        self.tbl_hist.setAlternatingRowColors(True)
        self.tbl_hist.verticalHeader().setVisible(False)
        self.tbl_hist.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0; border-radius: 6px;
                background-color: #FFFFFF; alternate-background-color: #F8FAFC; font-size: 12px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0;
                font-size: 11px; font-weight: 700; color: #64748B; padding: 6px 10px;
            }
        """)
        lay.addWidget(self.tbl_hist, 1)
        self._populate_history_table(self._job_cards)

        return tab

    def _filter_history(self, text: str):
        q = text.strip().lower()
        if not q:
            self._populate_history_table(self._job_cards)
            return

        filtered = []
        for jc in self._job_cards:
            match_str = (
                f"{jc.get('job_card_no', '')} {jc.get('service_type', '')} "
                f"{jc.get('technician_name', '')} {jc.get('complaints', '')} "
                f"{jc.get('work_done', '')}"
            ).lower()
            if q in match_str:
                filtered.append(jc)
        self._populate_history_table(filtered)

    def _populate_history_table(self, rows: list):
        self.tbl_hist.setRowCount(len(rows))
        for r, row in enumerate(rows):
            vals = [
                row.get("job_card_no", "—"),
                (row.get("created_at") or "")[:10],
                row.get("service_type", "General Service"),
                f"{int(float(row.get('odometer_km') or 0)):,} km",
                row.get("technician_name") or "—",
                f"{row.get('parts_count', 0)} item(s)",
                f"{float(row.get('grand_total') or 0.0):,.2f}",
                row.get("status", "OPEN")
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 1, 3, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif c == 6:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    it.setForeground(QColor("#059669"))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                else:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                self.tbl_hist.setItem(r, c, it)

            st = row.get("status", "OPEN")
            st_colors = {
                "COMPLETED": ("#DCFCE7", "#166534"),
                "DELIVERED": ("#DCFCE7", "#166534"),
                "IN_PROGRESS": ("#DBEAFE", "#1E40AF"),
                "WAITING_FOR_PARTS": ("#FEF3C7", "#92400E"),
                "OPEN": ("#FEF3C7", "#92400E"),
                "CANCELLED": ("#FEE2E2", "#991B1B"),
            }
            bg, fg = st_colors.get(st, ("#F1F5F9", "#475569"))
            self.tbl_hist.setCellWidget(r, 7, _badge(st, bg, fg))

    def _make_card(self, title: str, icon_name: str) -> QFrame:
        card = QFrame()
        card.setStyleSheet("background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(10)

        th = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, "#059669", 16))
        th.addWidget(ic)
        tl = QLabel(title)
        tl.setStyleSheet("font-size: 11px; font-weight: 800; color: #475569; letter-spacing: 0.5px;")
        th.addWidget(tl)
        th.addStretch()
        lay.addLayout(th)
        return card

    def _add_field(self, grid: QGridLayout, r: int, c: int, label: str, value: str, is_bold: bool = False, fg: str = "#1E293B"):
        vb = QVBoxLayout()
        vb.setSpacing(2)
        lbl = QLabel(label.upper())
        lbl.setStyleSheet("font-size: 9.5px; font-weight: 700; color: #94A3B8; letter-spacing: 0.4px;")
        val = QLabel(value)
        weight = "800" if is_bold else "500"
        val.setStyleSheet(f"font-size: 12px; font-weight: {weight}; color: {fg};")
        vb.addWidget(lbl)
        vb.addWidget(val)
        grid.addLayout(vb, r, c)

    def _edit_profile(self):
        dlg = VehicleEditDialog(self._vehicle, self)
        if dlg.exec():
            show_toast(self, "Profile Updated", f"Vehicle #{self._vehicle.get('vehicle_code')} saved", "check_circle")
            self._load_data()
            self._build_ui()

    def _create_job_card(self):
        from pages.service import JobCardDialog
        dlg = JobCardDialog(parent=self)
        # Pre-fill vehicle and customer info
        v = self._vehicle
        dlg.cust_name_edit.setText(v.get("cust_name", ""))
        dlg.cust_phone_edit.setText(v.get("cust_phone", ""))
        dlg.chassis_edit.setText(v.get("chassis_no", ""))
        dlg.model_edit.setText(v.get("model_name", ""))
        dlg.reg_no_edit.setText(v.get("reg_number", ""))
        dlg.color_edit.setText(v.get("color", ""))
        dlg.odo_spin.setValue(float(v.get("current_odometer_km") or 0.0))
        if dlg.exec():
            self._load_data()
            self._job_cards = self._history_data.get("job_cards") or []
            self._populate_history_table(self._job_cards)


class CustomerVehiclesDialog(QDialog):
    """
    Shows all vehicles owned by a specific customer with quick action to open each vehicle's full dossier.
    """
    def __init__(self, customer_id: int, parent=None):
        super().__init__(parent)
        self.customer_id = customer_id
        self.setFixedSize(920, 520)
        self.setModal(True)
        self._load_customer()
        self._build_ui()

    def _load_customer(self):
        self.cust = db.fetchone("SELECT * FROM customers WHERE id = ?", (self.customer_id,)) or {}
        self.vehicles = db.get_customer_vehicles(customer_id=self.customer_id)

    def _build_ui(self):
        cname = self.cust.get("name", "Customer")
        self.setWindowTitle(f"Customer Vehicles & Aftersales Dossier — {cname}")

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header Info Card
        hdr = QFrame()
        hdr.setStyleSheet("background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px;")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(14, 8, 14, 8)
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap("customers", "#059669", 26))
        hl.addWidget(ic)

        vb = QVBoxLayout()
        vb.setSpacing(2)
        t = QLabel(f"<b>{cname}</b> &nbsp;•&nbsp; Registered Vehicles ({len(self.vehicles)})")
        t.setStyleSheet("font-size: 15px; font-weight: 800; color: #0F172A;")
        sub = QLabel(f"Phone: {self.cust.get('phone', '—')}  •  Email: {self.cust.get('email', '—')}  •  Customer ID: CUST-{self.customer_id:04d}")
        sub.setStyleSheet("font-size: 11.5px; color: #64748B;")
        vb.addWidget(t)
        vb.addWidget(sub)
        hl.addLayout(vb, 1)
        root.addWidget(hdr)

        # Vehicles Table
        self.tbl = QTableWidget()
        self.tbl.setColumnCount(8)
        self.tbl.setHorizontalHeaderLabels([
            "Vehicle ID", "Model & Variant", "Chassis / VIN",
            "Reg Plate", "Odometer", "Warranty", "RC Status", "Action"
        ])
        h = self.tbl.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, w in [(0, 100), (2, 135), (3, 115), (4, 90), (5, 85), (6, 120), (7, 110)]:
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.tbl.setColumnWidth(col, w)

        self.tbl.setShowGrid(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0; border-radius: 6px; background: #FFFFFF; font-size: 12px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #E2E8F0;
                font-size: 11px; font-weight: 700; color: #64748B; padding: 6px 10px;
            }
        """)
        root.addWidget(self.tbl, 1)

        self._populate_table()

        # Footer
        foot = QHBoxLayout()
        foot.addStretch()

        b_close = QPushButton("Close")
        b_close.setFixedHeight(36)
        b_close.setFixedWidth(90)
        b_close.setStyleSheet("background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; border-radius: 6px; font-weight: 600;")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_close)
        root.addLayout(foot)

    def _populate_table(self):
        self.tbl.setRowCount(len(self.vehicles))
        for r, v in enumerate(self.vehicles):
            km_s = f"{int(float(v.get('current_odometer_km') or 0)):,} km"
            vals = [
                v.get("vehicle_code", "VEH"),
                f"{v.get('model_name', '')} ({v.get('variant', 'Std')})",
                v.get("chassis_no", ""),
                v.get("reg_number") or "— Pending —",
                km_s,
                v.get("warranty_status", "ACTIVE"),
                v.get("rto_status", "PENDING").replace("_", " ").title()
            ]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if c in (0, 2, 3, 4):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl.setItem(r, c, it)

            btn = QPushButton("View Dossier")
            btn.setStyleSheet("""
                QPushButton {
                    background: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
                    border-radius: 4px; font-size: 11px; font-weight: 700; padding: 3px 8px;
                }
                QPushButton:hover { background: #D1FAE5; }
            """)
            vin = v.get("chassis_no")
            btn.clicked.connect(lambda _, ch=vin: self._open_vehicle_profile(ch))
            self.tbl.setCellWidget(r, 7, btn)

    def _open_vehicle_profile(self, chassis_no: str):
        dlg = VehicleProfileDialog(chassis_no, self)
        dlg.exec()
        self._load_customer()
        self._populate_table()
