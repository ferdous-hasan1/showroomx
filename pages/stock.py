"""
pages/stock.py — Stock / Inventory Management page with Stock In, Stock Out & Audit Log
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit, QAbstractItemView,
    QDialog, QFormLayout, QComboBox, QDoubleSpinBox, QSpinBox,
    QTextEdit, QMessageBox, QFrame, QInputDialog, QFileDialog,
    QScrollArea, QTabWidget, QTabBar, QGraphicsOpacityEffect
)
from PyQt6.QtCore import Qt, QSize, QRectF, QPropertyAnimation, QEasingCurve, QVariantAnimation
from PyQt6.QtGui import QFont, QColor, QPainter, QBrush, QPen
import database as db
import icons
from barcode_utils import generate_barcode, next_barcode
from error_utils import show_friendly_error
import os, subprocess, sys, csv


# ── Non-Scrolling Numeric & Selection Controls ──────────────────────────────
# Suppresses accidental value changes when trackpad or mouse wheel is scrolled.

class NoWheelDoubleSpinBox(QDoubleSpinBox):
    def wheelEvent(self, event):
        event.ignore()

class NoWheelSpinBox(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()

class NoWheelComboBox(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


# ── Product Dialog (Add / Edit) ───────────────────────────────────────────────

class ProductDialog(QDialog):
    def __init__(self, parent=None, product: dict = None):
        super().__init__(parent)
        self._product = product
        self.setWindowTitle("Add Product" if not product else "Edit Product")
        self.setMinimumWidth(680)
        self.setMinimumHeight(640)
        self.setModal(True)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build()
        if product:
            self._populate(product)

    def _field_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFixedWidth(175)
        lbl.setStyleSheet(
            "font-size: 11px; font-weight: 700; color: #475569; "
            "letter-spacing: 0.5px; border: none; background: transparent;"
        )
        return lbl

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        hdr = QFrame()
        hdr.setStyleSheet("background: #F8FAFC; border-bottom: 1px solid #E2E8F0;")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(24, 18, 24, 18)
        title = QLabel("Add New Product" if not self._product else "Edit Product Details")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        hdr_lay.addWidget(title)
        root.addWidget(hdr)

        # Body Form in ScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: #FFFFFF; }")

        body = QWidget()
        body.setStyleSheet("background-color: #FFFFFF;")
        form_lay = QFormLayout(body)
        form_lay.setContentsMargins(24, 20, 24, 20)
        form_lay.setSpacing(14)
        form_lay.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form_lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        # Barcode
        bc_row = QHBoxLayout()
        self.bc_edit = QLineEdit()
        self.bc_edit.setPlaceholderText("Scan or generate barcode")
        gen_btn = QPushButton("Generate")
        gen_btn.setFixedWidth(90)
        gen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        gen_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                font-weight: 600;
                border-radius: 5px;
                padding: 6px;
            }
            QPushButton:hover { background-color: #E2E8F0; }
        """)
        gen_btn.clicked.connect(self._gen_barcode)
        bc_row.addWidget(self.bc_edit)
        bc_row.addWidget(gen_btn)
        form_lay.addRow(self._field_label("BARCODE *"), bc_row)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Falcon City Pro EV Scooter")
        form_lay.addRow(self._field_label("PRODUCT NAME *"), self.name_edit)

        cat_hsn_row = QHBoxLayout()
        self.cat_combo = NoWheelComboBox()
        self._load_cats()

        self.hsn_edit = QLineEdit("8711")
        self.hsn_edit.setPlaceholderText("HSN/SAC (8711 for EV)")
        self.hsn_edit.setFixedWidth(140)

        cat_hsn_row.addWidget(self.cat_combo, 1)
        cat_hsn_row.addWidget(QLabel("HSN Code:"))
        cat_hsn_row.addWidget(self.hsn_edit)
        form_lay.addRow(self._field_label("CATEGORY & HSN *"), cat_hsn_row)

        # Supplier / Vendor from whom product was bought
        sup_row = QHBoxLayout()
        self.sup_combo = NoWheelComboBox()
        self.sup_combo.setFixedHeight(34)
        self.sup_combo.setStyleSheet("font-size: 12px; font-weight: 600; color: #0F172A;")
        self._load_suppliers()

        add_sup_btn = QPushButton("+ New")
        add_sup_btn.setFixedWidth(64)
        add_sup_btn.setFixedHeight(34)
        add_sup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_sup_btn.setToolTip("Quickly register a new supplier / factory")
        add_sup_btn.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF;
                color: #2563EB;
                border: 1px solid #BFDBFE;
                border-radius: 6px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #DBEAFE;
                color: #1D4ED8;
            }
        """)
        add_sup_btn.clicked.connect(self._add_quick_supplier)
        sup_row.addWidget(self.sup_combo, 1)
        sup_row.addWidget(add_sup_btn)
        form_lay.addRow(self._field_label("BOUGHT FROM SUPPLIER"), sup_row)

        # Brand + Model
        bm_row = QHBoxLayout()
        self.brand_edit = QLineEdit()
        self.brand_edit.setPlaceholderText("Brand (e.g. Falcon)")
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("Model (e.g. Pro 2026)")
        bm_row.addWidget(self.brand_edit)
        bm_row.addWidget(self.model_edit)
        form_lay.addRow(self._field_label("BRAND / MODEL"), bm_row)

        # Color + Unit
        cu_row = QHBoxLayout()
        self.color_edit = QLineEdit()
        self.color_edit.setPlaceholderText("Color (e.g. Matte Black)")
        self.unit_combo = NoWheelComboBox()
        self.unit_combo.setEditable(True)
        self.unit_combo.addItems(["NOS", "pcs", "units", "set", "box", "pair", "kg", "metre", "litre", "job"])
        cu_row.addWidget(self.color_edit)
        cu_row.addWidget(self.unit_combo)
        form_lay.addRow(self._field_label("COLOR / UNIT"), cu_row)

        # ── Pricing & Tax Section ─────────────────────────────────────────────
        # 1. Purchase / Cost Price
        cost_row = QHBoxLayout()
        self.cost_spin = NoWheelDoubleSpinBox()
        self.cost_spin.setRange(0, 99_999_999_999.99)
        self.cost_spin.setMaximumWidth(220)
        self.cost_spin.setPrefix("₹ ")
        self.cost_spin.setDecimals(2)
        self.cost_spin.setSingleStep(500)
        self.cost_spin.setFixedHeight(34)
        self.cost_spin.setStyleSheet("font-size: 13px; font-weight: 600; color: #0F172A;")
        cost_sub = QLabel("Dealer procurement rate")
        cost_sub.setStyleSheet("font-size: 11px; color: #64748B;")
        cost_row.addWidget(self.cost_spin, 1)
        cost_row.addWidget(cost_sub)
        form_lay.addRow(self._field_label("PURCHASE PRICE (₹) *"), cost_row)

        # 2. Selling / Ex-Showroom Price
        price_row = QHBoxLayout()
        self.price_spin = NoWheelDoubleSpinBox()
        self.price_spin.setRange(0, 99_999_999_999.99)
        self.price_spin.setMaximumWidth(220)
        self.price_spin.setPrefix("₹ ")
        self.price_spin.setDecimals(2)
        self.price_spin.setSingleStep(500)
        self.price_spin.setFixedHeight(34)
        self.price_spin.setStyleSheet("font-size: 13px; font-weight: 700; color: #059669;")
        price_sub = QLabel("Base ex-showroom (pre-tax)")
        price_sub.setStyleSheet("font-size: 11px; color: #64748B;")
        price_row.addWidget(self.price_spin, 1)
        price_row.addWidget(price_sub)
        form_lay.addRow(self._field_label("SELLING PRICE (₹) *"), price_row)

        # 3. Applicable GST Rate
        gst_row = QHBoxLayout()
        self.gst_combo = NoWheelComboBox()
        self.gst_combo.setFixedHeight(34)
        self.gst_combo.addItems([
            "5% (Standard for EV Scooters & Vehicles)",
            "18% (Spare Parts, Accessories & Chargers)",
            "28% (Batteries & High-Tax Components)",
            "12% (Safety Gear & Helmets)",
            "0% (Tax Exempted Goods / Labor)",
            "Custom %"
        ])
        self.gst_combo.setStyleSheet("font-size: 12px; font-weight: 600;")
        self.gst_spin = NoWheelDoubleSpinBox()
        self.gst_spin.setRange(0, 1000)
        self.gst_spin.setValue(5.0)
        self.gst_spin.setSuffix(" %")
        self.gst_spin.setDecimals(1)
        self.gst_spin.setFixedWidth(85)
        self.gst_spin.setFixedHeight(34)
        self.gst_spin.setStyleSheet("font-size: 12px; font-weight: 700; color: #2563EB;")
        gst_row.addWidget(self.gst_combo, 1)
        gst_row.addWidget(self.gst_spin)
        form_lay.addRow(self._field_label("APPLICABLE GST RATE *"), gst_row)

        # 4. Profit Margin & Customer MRP Preview Card
        self.pricing_preview = QFrame()
        self.pricing_preview.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-radius: 6px;
            }
        """)
        pp_lay = QHBoxLayout(self.pricing_preview)
        pp_lay.setContentsMargins(12, 8, 12, 8)
        self.lbl_margin = QLabel("Projected Margin: ₹ 0.00 (0.0%)")
        self.lbl_margin.setStyleSheet("font-size: 11px; font-weight: 700; color: #059669; border: none; background: transparent;")
        self.lbl_inclusive = QLabel("Customer MRP (Incl. GST): ₹ 0.00")
        self.lbl_inclusive.setStyleSheet("font-size: 11px; font-weight: 700; color: #2563EB; border: none; background: transparent;")
        pp_lay.addWidget(self.lbl_margin)
        pp_lay.addStretch()
        pp_lay.addWidget(self.lbl_inclusive)
        form_lay.addRow(self._field_label("PRICING & TAX SUMMARY"), self.pricing_preview)

        # Connections for real-time calculations
        self.cost_spin.valueChanged.connect(self._update_pricing_preview)
        self.price_spin.valueChanged.connect(self._update_pricing_preview)
        self.gst_spin.valueChanged.connect(self._on_gst_spin_changed)
        self.gst_combo.currentIndexChanged.connect(self._on_gst_combo_changed)
        self.cat_combo.currentIndexChanged.connect(self._on_category_changed)

        if not self._product:
            # Default to EV Scooter category if available, else initial category
            ev_idx = -1
            for i in range(self.cat_combo.count()):
                t = self.cat_combo.itemText(i).lower()
                if "scooter" in t or "ev" in t:
                    ev_idx = i
                    break
            if ev_idx >= 0:
                self.cat_combo.setCurrentIndex(ev_idx)
            self._on_category_changed(self.cat_combo.currentIndex())

        # Stock + Alert Threshold
        sa_row = QHBoxLayout()
        self.qty_spin = NoWheelDoubleSpinBox()
        self.qty_spin.setRange(0, 10_000_000)
        self.qty_spin.setDecimals(0)
        self.qty_spin.setFixedHeight(34)
        self.qty_spin.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")

        self.alert_spin = NoWheelSpinBox()
        self.alert_spin.setRange(0, 1_000_000)
        self.alert_spin.setValue(2)
        self.alert_spin.setFixedHeight(34)
        self.alert_spin.setStyleSheet("font-size: 13px; font-weight: 600; color: #DC2626;")

        sa_row.addWidget(self.qty_spin, 1)
        sa_row.addWidget(QLabel("Min Alert:"))
        sa_row.addWidget(self.alert_spin)
        self.stock_lbl = self._field_label("INITIAL STOCK / ALERT MIN")
        form_lay.addRow(self.stock_lbl, sa_row)

        self.desc_edit = QTextEdit()
        self.desc_edit.setMaximumHeight(65)
        self.desc_edit.setPlaceholderText("Optional notes or specs…")
        form_lay.addRow(self._field_label("DESCRIPTION"), self.desc_edit)

        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        # Footer
        footer = QFrame()
        footer.setStyleSheet("background: #F8FAFC; border-top: 1px solid #E2E8F0;")
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(24, 14, 24, 14)
        foot_lay.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setFixedHeight(36)
        cancel_btn.setFixedWidth(90)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton("Save Product")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setFixedHeight(36)
        save_btn.setFixedWidth(130)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #047857; color: #FFFFFF; }
        """)
        save_btn.clicked.connect(self._save)

        foot_lay.addStretch()
        foot_lay.addWidget(cancel_btn)
        foot_lay.addWidget(save_btn)
        root.addWidget(footer)

    def _load_cats(self):
        cats = db.fetchall("SELECT id, name FROM categories ORDER BY name")
        for c in cats:
            self.cat_combo.addItem(c["name"], c["id"])

    def _load_suppliers(self):
        curr_id = self.sup_combo.currentData() if hasattr(self, "sup_combo") else None
        self.sup_combo.clear()
        self.sup_combo.addItem("— Select Showroom Supplier / Factory (Optional) —", None)
        sups = db.fetchall(
            "SELECT id, name, supplier_type FROM suppliers WHERE COALESCE(is_archived, 0) = 0 ORDER BY name"
        )
        for s in sups:
            stype = f" ({s['supplier_type']})" if s.get("supplier_type") else ""
            self.sup_combo.addItem(f"{s['name']}{stype}", s["id"])
        if curr_id:
            idx = self.sup_combo.findData(curr_id)
            if idx >= 0:
                self.sup_combo.setCurrentIndex(idx)

    def _add_quick_supplier(self):
        from pages.supplier_directory import SupplierDialog
        dlg = SupplierDialog(self)
        if dlg.exec():
            new_id = getattr(dlg, "supplier_id", None)
            self._load_suppliers()
            if new_id:
                idx = self.sup_combo.findData(new_id)
                if idx >= 0:
                    self.sup_combo.setCurrentIndex(idx)

    def _gen_barcode(self):
        self.bc_edit.setText(next_barcode())

    def _on_category_changed(self, idx):
        cat_text = self.cat_combo.currentText().lower()
        if "scooter" in cat_text or "ev" in cat_text or "vehicle" in cat_text:
            self.gst_combo.setCurrentIndex(0)  # 5%
            self.hsn_edit.setText("8711")
        elif "part" in cat_text or "accessor" in cat_text or "charger" in cat_text:
            self.gst_combo.setCurrentIndex(1)  # 18%
            self.hsn_edit.setText("8714")
        elif "battery" in cat_text:
            self.gst_combo.setCurrentIndex(2)  # 28%
            self.hsn_edit.setText("8507")

    def _on_gst_combo_changed(self, idx):
        preset_rates = [5.0, 18.0, 28.0, 12.0, 0.0]
        if 0 <= idx < len(preset_rates):
            self.gst_spin.blockSignals(True)
            self.gst_spin.setValue(preset_rates[idx])
            self.gst_spin.blockSignals(False)
        self._update_pricing_preview()

    def _on_gst_spin_changed(self, val):
        preset_rates = [5.0, 18.0, 28.0, 12.0, 0.0]
        self.gst_combo.blockSignals(True)
        if val in preset_rates:
            self.gst_combo.setCurrentIndex(preset_rates.index(val))
        else:
            self.gst_combo.setCurrentIndex(5)  # Custom %
        self.gst_combo.blockSignals(False)
        self._update_pricing_preview()

    def _update_pricing_preview(self):
        cost = self.cost_spin.value()
        price = self.price_spin.value()
        gst = self.gst_spin.value()

        margin = price - cost
        margin_pct = (margin / cost * 100.0) if cost > 0 else 0.0
        gst_amt = round(price * gst / 100.0, 2)
        inclusive = price + gst_amt

        if margin >= 0:
            self.lbl_margin.setText(f"Projected Margin: +₹ {margin:,.2f} (+{margin_pct:.1f}%)")
            self.lbl_margin.setStyleSheet("font-size: 11px; font-weight: 700; color: #059669; border: none; background: transparent;")
        else:
            self.lbl_margin.setText(f"Projected Margin: -₹ {abs(margin):,.2f} ({margin_pct:.1f}%)")
            self.lbl_margin.setStyleSheet("font-size: 11px; font-weight: 700; color: #DC2626; border: none; background: transparent;")

        self.lbl_inclusive.setText(f"Customer MRP (Incl. {gst:.1f}% GST): ₹ {inclusive:,.2f}")

    def _populate(self, p: dict):
        self.bc_edit.setText(p.get("barcode") or "")
        self.name_edit.setText(p.get("name") or "")
        self.hsn_edit.setText(p.get("hsn_code") or "8711")
        self.brand_edit.setText(p.get("brand") or "")
        self.model_edit.setText(p.get("model") or "")
        self.color_edit.setText(p.get("color") or "")
        self.cost_spin.setValue(float(p.get("cost_price") or 0))
        self.price_spin.setValue(float(p.get("selling_price") or 0))
        gst_val = float(p.get("gst_rate") if p.get("gst_rate") is not None else 5.0)
        self.gst_spin.setValue(gst_val)
        self._on_gst_spin_changed(gst_val)
        self.qty_spin.setValue(float(p.get("stock_qty") or 0))
        self.alert_spin.setValue(int(p.get("low_stock_alert") or 2))
        self.desc_edit.setPlainText(p.get("description") or "")
        idx = self.cat_combo.findData(p.get("category_id"))
        if idx >= 0:
            self.cat_combo.setCurrentIndex(idx)
        self.stock_lbl.setText("CURRENT STOCK / ALERT MIN")
        self.qty_spin.setToolTip("Current physical warehouse stock. Edit here to correct stock counts.")
        curr_u = (p.get("unit") or "NOS").strip()
        uidx = self.unit_combo.findText(curr_u, Qt.MatchFlag.MatchFixedString)
        if uidx >= 0:
            self.unit_combo.setCurrentIndex(uidx)
        else:
            self.unit_combo.setEditText(curr_u)
        if p.get("supplier_id"):
            s_idx = self.sup_combo.findData(p["supplier_id"])
            if s_idx >= 0:
                self.sup_combo.setCurrentIndex(s_idx)
        self._update_pricing_preview()

    def _save(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Validation", "Product name is required.")
            return

        bc = self.bc_edit.text().strip() or next_barcode()
        cat_id = self.cat_combo.currentData()
        supplier_id = self.sup_combo.currentData()
        brand = self.brand_edit.text().strip()
        model = self.model_edit.text().strip()
        color = self.color_edit.text().strip()
        hsn = self.hsn_edit.text().strip() or "8711"
        unit = self.unit_combo.currentText()
        cost = self.cost_spin.value()
        cost_p = db.rupees_to_paise(cost)
        price = self.price_spin.value()
        price_p = db.rupees_to_paise(price)
        gst = self.gst_spin.value()
        qty = self.qty_spin.value()
        alert = self.alert_spin.value()
        desc = self.desc_edit.toPlainText().strip()

        try:
            if not self._product:
                prod_id = db.execute(
                    """INSERT INTO products
                       (barcode, name, category_id, supplier_id, brand, model, color, unit, hsn_code,
                        cost_price, cost_price_paise, selling_price, selling_price_paise,
                        gst_rate, stock_qty, low_stock_alert, description)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (bc, name, cat_id, supplier_id, brand, model, color, unit, hsn,
                     cost, cost_p, price, price_p, gst, 0.0, alert, desc)
                )
                if qty > 0:
                    sup_name = self.sup_combo.currentText() if supplier_id else "Direct"
                    db.record_stock_movement(
                        prod_id, 'IN', qty,
                        reference="Initial Stock",
                        notes=f"Initial stock (Supplier: {sup_name})",
                        supplier_id=supplier_id,
                        purchase_cost=cost
                    )
            else:
                prod_id = self._product["id"]
                old_qty = float(self._product.get("stock_qty") or 0)
                db.execute(
                    """UPDATE products SET
                       barcode=?, name=?, category_id=?, supplier_id=?, brand=?, model=?, color=?,
                       unit=?, hsn_code=?, cost_price=?, cost_price_paise=?,
                       selling_price=?, selling_price_paise=?, gst_rate=?,
                       low_stock_alert=?, description=?
                       WHERE id=?""",
                    (bc, name, cat_id, supplier_id, brand, model, color, unit, hsn,
                     cost, cost_p, price, price_p, gst, alert, desc, prod_id)
                )
                if round(qty, 2) != round(old_qty, 2):
                    diff = qty - old_qty
                    diff_str = f"+{int(diff)}" if diff > 0 else f"{int(diff)}"
                    db.record_stock_movement(
                        prod_id, 'ADJUSTMENT', qty,
                        reference="Stock Correction",
                        notes=f"Physical stock adjusted from {int(old_qty)} to {int(qty)} {unit} ({diff_str}) via Edit Product",
                        purchase_cost=cost
                    )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Product Save Error", e, context="save product details")


# ── Stock In Dialog (Receive Inventory) ──────────────────────────────────────

class StockInDialog(QDialog):
    def __init__(self, parent=None, preselected_product_id=None):
        super().__init__(parent)
        self.setWindowTitle("Stock In — Receive Inventory")
        self.setFixedWidth(600)
        self.setModal(True)
        chevron_down_path = os.path.abspath("assets/chevron_down.svg")
        chevron_up_path = os.path.abspath("assets/chevron_up.svg")
        self.setStyleSheet(f"""
            QDialog {{
                background-color: #FFFFFF;
            }}
            QLabel {{
                font-family: "Segoe UI", "Helvetica Neue", Arial;
            }}
            QComboBox, QLineEdit, QDoubleSpinBox, QTextEdit {{
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 6px 12px;
                font-size: 13px;
                color: #0F172A;
            }}
            QComboBox:hover, QLineEdit:hover, QDoubleSpinBox:hover, QTextEdit:hover {{
                border: 1px solid #94A3B8;
            }}
            QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
                border: 1.5px solid #059669;
                background-color: #F8FAFC;
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 34px;
                border-left: 1px solid #E2E8F0;
                border-top-right-radius: 7px;
                border-bottom-right-radius: 7px;
                background-color: #F8FAFC;
            }}
            QComboBox::down-arrow {{
                image: url("{chevron_down_path}");
                width: 12px;
                height: 12px;
            }}
            QComboBox QAbstractItemView {{
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                selection-background-color: #ECFDF5;
                selection-color: #065F46;
                padding: 6px;
                border-radius: 6px;
            }}
            QDoubleSpinBox::up-button {{
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #E2E8F0;
                border-bottom: 1px solid #E2E8F0;
                border-top-right-radius: 7px;
                background: #F8FAFC;
            }}
            QDoubleSpinBox::down-button {{
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 24px;
                border-left: 1px solid #E2E8F0;
                border-bottom-right-radius: 7px;
                background: #F8FAFC;
            }}
            QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
                background: #E2E8F0;
            }}
            QDoubleSpinBox::up-arrow {{
                image: url("{chevron_up_path}");
                width: 10px;
                height: 10px;
            }}
            QDoubleSpinBox::down-arrow {{
                image: url("{chevron_down_path}");
                width: 10px;
                height: 10px;
            }}
        """)
        self._preselected_id = preselected_product_id
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Modern Header ──────────────────────────────────────
        hdr = QFrame()
        hdr.setStyleSheet("background-color: #F8FAFC; border-bottom: 1px solid #E2E8F0;")
        hdr_layout = QHBoxLayout(hdr)
        hdr_layout.setContentsMargins(24, 18, 24, 18)
        hdr_layout.setSpacing(14)

        # Icon box
        icon_box = QFrame()
        icon_box.setFixedSize(44, 44)
        icon_box.setStyleSheet("""
            background-color: #ECFDF5;
            border: 1px solid #A7F3D0;
            border-radius: 10px;
        """)
        ib_lay = QVBoxLayout(icon_box)
        ib_lay.setContentsMargins(0, 0, 0, 0)
        ib_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ib_lbl = QLabel()
        ib_lbl.setPixmap(icons.get_pixmap("inventory", "#059669", 22))
        ib_lay.addWidget(ib_lbl)
        hdr_layout.addWidget(icon_box)

        # Title + Subtitle
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_lbl = QLabel("Stock In — Receive Inventory")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        subtitle_lbl = QLabel("Inward showroom stock movement & supplier ledger recording")
        subtitle_lbl.setStyleSheet("font-size: 12px; font-weight: 500; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title_lbl)
        title_box.addWidget(subtitle_lbl)
        hdr_layout.addLayout(title_box, 1)

        # Badge
        badge = QLabel("LEDGER LINKED")
        badge.setStyleSheet("""
            background-color: #F0FDF4;
            color: #15803D;
            border: 1px solid #BBF7D0;
            border-radius: 12px;
            font-size: 10px;
            font-weight: 700;
            padding: 4px 10px;
        """)
        hdr_layout.addWidget(badge)
        root.addWidget(hdr)

        # ── 2. Content Area ───────────────────────────────────────
        content = QFrame()
        content.setStyleSheet("background-color: #FFFFFF;")
        c_lay = QVBoxLayout(content)
        c_lay.setContentsMargins(24, 20, 24, 20)
        c_lay.setSpacing(16)

        # Live Valuation & Stock Impact Banner Card
        self.preview_card = QFrame()
        self.preview_card.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #F0FDF4, stop:1 #ECFDF5);
                border: 1px solid #BBF7D0;
                border-radius: 10px;
            }
        """)
        pv_lay = QHBoxLayout(self.preview_card)
        pv_lay.setContentsMargins(16, 12, 16, 12)

        # Left impact preview
        pv_left = QVBoxLayout()
        pv_left.setSpacing(4)
        pv_left_tag = QLabel("PROJECTED STOCK IMPACT")
        pv_left_tag.setStyleSheet("font-size: 10px; font-weight: 800; color: #047857; letter-spacing: 0.5px; border: none; background: transparent;")
        self.pv_stock_lbl = QLabel("Current: 0  ➔  +1  ➔  New: 1 units")
        self.pv_stock_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #065F46; border: none; background: transparent;")
        pv_left.addWidget(pv_left_tag)
        pv_left.addWidget(self.pv_stock_lbl)
        pv_lay.addLayout(pv_left, 1)

        # Right valuation preview
        pv_right = QVBoxLayout()
        pv_right.setSpacing(2)
        pv_right.setAlignment(Qt.AlignmentFlag.AlignRight)
        pv_right_tag = QLabel("SHIPMENT VALUATION")
        pv_right_tag.setStyleSheet("font-size: 10px; font-weight: 800; color: #047857; letter-spacing: 0.5px; border: none; background: transparent;")
        self.pv_val_lbl = QLabel("₹ 0.00")
        self.pv_val_lbl.setStyleSheet("font-size: 17px; font-weight: 800; color: #047857; border: none; background: transparent;")
        pv_right.addWidget(pv_right_tag, 0, Qt.AlignmentFlag.AlignRight)
        pv_right.addWidget(self.pv_val_lbl, 0, Qt.AlignmentFlag.AlignRight)
        pv_lay.addLayout(pv_right)

        c_lay.addWidget(self.preview_card)

        # Product selection
        p_box = QVBoxLayout()
        p_box.setSpacing(6)
        p_lbl = QLabel("PRODUCT TO RECEIVE *")
        p_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.prod_combo = NoWheelComboBox()
        self.prod_combo.setFixedHeight(38)
        self._products = db.fetchall("SELECT id, name, stock_qty, cost_price, supplier_id FROM products ORDER BY name")
        selected_idx = 0
        for idx, p in enumerate(self._products):
            self.prod_combo.addItem(f"{p['name']}  (In Stock: {int(p['stock_qty'])})", p["id"])
            if self._preselected_id and p["id"] == self._preselected_id:
                selected_idx = idx
        if self._products:
            self.prod_combo.setCurrentIndex(selected_idx)
        self.prod_combo.currentIndexChanged.connect(self._on_product_changed)
        p_box.addWidget(p_lbl)
        p_box.addWidget(self.prod_combo)
        c_lay.addLayout(p_box)

        # 2-Column: Quantity to Add & Purchase Cost / Unit
        two_col = QHBoxLayout()
        two_col.setSpacing(14)

        # Qty
        qty_box = QVBoxLayout()
        qty_box.setSpacing(6)
        q_lbl = QLabel("QUANTITY TO ADD *")
        q_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.qty_spin = NoWheelDoubleSpinBox()
        self.qty_spin.setRange(1, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.setDecimals(0)
        self.qty_spin.setFixedHeight(38)
        self.qty_spin.valueChanged.connect(self._update_preview)
        qty_box.addWidget(q_lbl)
        qty_box.addWidget(self.qty_spin)
        two_col.addLayout(qty_box, 1)

        # Cost
        cost_box = QVBoxLayout()
        cost_box.setSpacing(6)
        c_lbl = QLabel("PURCHASE COST / UNIT (₹) *")
        c_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.cost_spin = NoWheelDoubleSpinBox()
        self.cost_spin.setRange(0, 99_999_999_999.99)
        self.cost_spin.setDecimals(2)
        self.cost_spin.setPrefix("₹ ")
        self.cost_spin.setFixedHeight(38)
        initial_cost = float(self._products[selected_idx].get("cost_price", 0) if self._products else 0)
        self.cost_spin.setValue(initial_cost)
        self.cost_spin.valueChanged.connect(self._update_preview)
        cost_box.addWidget(c_lbl)
        cost_box.addWidget(self.cost_spin)
        two_col.addLayout(cost_box, 1)

        c_lay.addLayout(two_col)

        # Supplier selection
        s_box = QVBoxLayout()
        s_box.setSpacing(6)
        s_lbl = QLabel("SUPPLIER / MANUFACTURER *")
        s_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.sup_combo = NoWheelComboBox()
        self.sup_combo.setFixedHeight(38)
        self._suppliers = db.fetchall("SELECT id, name, supplier_type FROM suppliers ORDER BY name")
        self.sup_combo.addItem("— Select Showroom Supplier / Factory —", None)
        for s in self._suppliers:
            stype = f" ({s.get('supplier_type')})" if s.get('supplier_type') else ""
            self.sup_combo.addItem(f"{s['name']}{stype}", s["id"])
        s_box.addWidget(s_lbl)
        s_box.addWidget(self.sup_combo)
        
        sup_hint = QLabel("Automatically records a purchase invoice & ledger credit to this supplier.")
        sup_hint.setStyleSheet("font-size: 11px; color: #64748B; font-weight: 500;")
        s_box.addWidget(sup_hint)
        c_lay.addLayout(s_box)

        # Bill / Challan Reference
        b_box = QVBoxLayout()
        b_box.setSpacing(6)
        b_lbl = QLabel("BILL / CHALLAN REFERENCE")
        b_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.bill_edit = QLineEdit()
        self.bill_edit.setPlaceholderText("e.g. INV-SUP-2026-904 / DC #441")
        self.bill_edit.setFixedHeight(38)
        b_box.addWidget(b_lbl)
        b_box.addWidget(self.bill_edit)
        c_lay.addLayout(b_box)

        # Notes
        n_box = QVBoxLayout()
        n_box.setSpacing(6)
        n_lbl = QLabel("BATCH / SERIAL / INSPECTION NOTES")
        n_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(54)
        self.notes_edit.setPlaceholderText("Battery batch serials, motor numbers, quality check remarks...")
        n_box.addWidget(n_lbl)
        n_box.addWidget(self.notes_edit)
        c_lay.addLayout(n_box)

        root.addWidget(content)

        # ── 3. Footer Action Bar ──────────────────────────────────
        footer = QFrame()
        footer.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(24, 14, 24, 14)
        f_lay.setSpacing(12)

        foot_hint = QLabel("Auto-logged to Inventory Audit Trail")
        foot_hint.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748B; border: none; background: transparent;")
        f_lay.addWidget(foot_hint)
        f_lay.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(38)
        cancel_btn.setFixedWidth(90)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #475569;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
                color: #0F172A;
                border-color: #94A3B8;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        f_lay.addWidget(cancel_btn)

        save_btn = QPushButton("Confirm Stock In")
        save_btn.setIcon(icons.get_icon("check", "#FFFFFF", "#FFFFFF", 16))
        save_btn.setFixedHeight(38)
        save_btn.setFixedWidth(160)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #059669, stop:1 #10B981);
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                font-size: 13px;
                font-weight: 700;
                padding-left: 10px;
                padding-right: 14px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #047857, stop:1 #059669);
            }
            QPushButton:pressed {
                background-color: #065F46;
            }
        """)
        save_btn.clicked.connect(self._save)
        f_lay.addWidget(save_btn)

        root.addWidget(footer)

        if self._products:
            self._on_product_changed(selected_idx)
        self._update_preview()

    def _on_product_changed(self, idx):
        if 0 <= idx < len(self._products):
            p = self._products[idx]
            self.cost_spin.setValue(float(p.get("cost_price") or 0))
            if p.get("supplier_id"):
                s_idx = self.sup_combo.findData(p["supplier_id"])
                if s_idx >= 0:
                    self.sup_combo.setCurrentIndex(s_idx)
            self._update_preview()

    def _update_preview(self):
        idx = self.prod_combo.currentIndex()
        cur_stock = 0
        if 0 <= idx < len(self._products):
            cur_stock = float(self._products[idx].get("stock_qty") or 0)
        add_qty = self.qty_spin.value()
        new_stock = cur_stock + add_qty
        unit_cost = self.cost_spin.value()
        total_val = add_qty * unit_cost

        self.pv_stock_lbl.setText(f"Current: {int(cur_stock)}  ➔  +{int(add_qty)}  ➔  New: {int(new_stock)} units")
        self.pv_val_lbl.setText(f"₹ {total_val:,.2f}")

    def _save(self):
        if not self._products:
            return
        prod_id = self.prod_combo.currentData()
        qty = self.qty_spin.value()
        unit_cost = self.cost_spin.value()
        bill_no = self.bill_edit.text().strip()
        sup_id = self.sup_combo.currentData()
        sup_name = self.sup_combo.currentText() if sup_id else ""
        notes = self.notes_edit.toPlainText().strip()
        ref = bill_no or "Stock In"
        full_notes = f"Supplier: {sup_name} | {notes}" if sup_name else notes

        try:
            # Update cost price on product if positive
            if unit_cost > 0:
                db.execute("UPDATE products SET cost_price = ? WHERE id = ?", (unit_cost, prod_id))

            # Record stock movement
            new_stock = db.record_stock_movement(prod_id, 'IN', qty, ref, full_notes)

            # Record purchase in supplier ledger if registered supplier selected
            if sup_id and unit_cost > 0:
                total_purchase = unit_cost * qty
                db.record_supplier_transaction(
                    supplier_id=sup_id,
                    tx_type="PURCHASE",
                    amount=total_purchase,
                    reference_no=bill_no or f"STOCK-IN-P{prod_id}",
                    payment_method="Inward Stock",
                    notes=f"Stock In {int(qty)} units @ ₹ {unit_cost:,.2f}"
                )

            QMessageBox.information(
                self, "Stock In Successful",
                f"Added {int(qty)} unit(s) to inventory.\nNew stock balance: {int(new_stock)} units."
                + (f"\n\nPosted ₹ {unit_cost * qty:,.2f} credit to {sup_name} ledger." if sup_id and unit_cost > 0 else "")
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Stock In Error", e, context="record incoming inventory")


# ── Stock Out Dialog (Issue / Damage / Adjustment) ───────────────────────────

class StockOutDialog(QDialog):
    def __init__(self, parent=None, preselected_product_id=None):
        super().__init__(parent)
        self.setWindowTitle("Stock Out — Issue / Remove Inventory")
        self.setFixedWidth(580)
        self.setModal(True)
        chevron_down_path = os.path.abspath("assets/chevron_down.svg")
        chevron_up_path = os.path.abspath("assets/chevron_up.svg")
        self.setStyleSheet(f"""
            QDialog {{
                background-color: #FFFFFF;
            }}
            QLabel {{
                font-family: "Segoe UI", "Helvetica Neue", Arial;
            }}
            QComboBox, QLineEdit, QDoubleSpinBox, QTextEdit {{
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 6px 12px;
                font-size: 13px;
                color: #0F172A;
            }}
            QComboBox:hover, QLineEdit:hover, QDoubleSpinBox:hover, QTextEdit:hover {{
                border: 1px solid #94A3B8;
            }}
            QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
                border: 1.5px solid #DC2626;
                background-color: #FEF2F2;
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 34px;
                border-left: 1px solid #E2E8F0;
                border-top-right-radius: 7px;
                border-bottom-right-radius: 7px;
                background-color: #F8FAFC;
            }}
            QComboBox::down-arrow {{
                image: url("{chevron_down_path}");
                width: 12px;
                height: 12px;
            }}
            QComboBox QAbstractItemView {{
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                selection-background-color: #FEE2E2;
                selection-color: #991B1B;
                padding: 6px;
                border-radius: 6px;
            }}
            QDoubleSpinBox::up-button {{
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #E2E8F0;
                border-bottom: 1px solid #E2E8F0;
                border-top-right-radius: 7px;
                background: #F8FAFC;
            }}
            QDoubleSpinBox::down-button {{
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 24px;
                border-left: 1px solid #E2E8F0;
                border-bottom-right-radius: 7px;
                background: #F8FAFC;
            }}
            QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
                background: #E2E8F0;
            }}
            QDoubleSpinBox::up-arrow {{
                image: url("{chevron_up_path}");
                width: 10px;
                height: 10px;
            }}
            QDoubleSpinBox::down-arrow {{
                image: url("{chevron_down_path}");
                width: 10px;
                height: 10px;
            }}
        """)
        self._preselected_id = preselected_product_id
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 1. Modern Header ──────────────────────────────────────
        hdr = QFrame()
        hdr.setStyleSheet("background-color: #FEF2F2; border-bottom: 1px solid #FECACA;")
        hdr_layout = QHBoxLayout(hdr)
        hdr_layout.setContentsMargins(24, 18, 24, 18)
        hdr_layout.setSpacing(14)

        icon_box = QFrame()
        icon_box.setFixedSize(44, 44)
        icon_box.setStyleSheet("""
            background-color: #FEE2E2;
            border: 1px solid #FCA5A5;
            border-radius: 10px;
        """)
        ib_lay = QVBoxLayout(icon_box)
        ib_lay.setContentsMargins(0, 0, 0, 0)
        ib_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ib_lbl = QLabel()
        ib_lbl.setPixmap(icons.get_pixmap("minus", "#DC2626", 20))
        ib_lay.addWidget(ib_lbl)
        hdr_layout.addWidget(icon_box)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_lbl = QLabel("Stock Out — Issue / Write-off")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #991B1B; border: none; background: transparent;")
        subtitle_lbl = QLabel("Deduct showroom inventory for display, jobs, or write-off")
        subtitle_lbl.setStyleSheet("font-size: 12px; font-weight: 500; color: #B91C1C; border: none; background: transparent;")
        title_box.addWidget(title_lbl)
        title_box.addWidget(subtitle_lbl)
        hdr_layout.addLayout(title_box, 1)

        badge = QLabel("INVENTORY DEDUCTION")
        badge.setStyleSheet("""
            background-color: #FEE2E2;
            color: #B91C1C;
            border: 1px solid #FCA5A5;
            border-radius: 12px;
            font-size: 10px;
            font-weight: 700;
            padding: 4px 10px;
        """)
        hdr_layout.addWidget(badge)
        root.addWidget(hdr)

        # ── 2. Content Area ───────────────────────────────────────
        content = QFrame()
        content.setStyleSheet("background-color: #FFFFFF;")
        c_lay = QVBoxLayout(content)
        c_lay.setContentsMargins(24, 20, 24, 20)
        c_lay.setSpacing(16)

        # Live Stock Impact Preview Card
        self.preview_card = QFrame()
        self.preview_card.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FEF2F2, stop:1 #FFF1F2);
                border: 1px solid #FECACA;
                border-radius: 10px;
            }
        """)
        pv_lay = QHBoxLayout(self.preview_card)
        pv_lay.setContentsMargins(16, 12, 16, 12)

        pv_left = QVBoxLayout()
        pv_left.setSpacing(4)
        pv_left_tag = QLabel("PROJECTED STOCK DEDUCTION")
        pv_left_tag.setStyleSheet("font-size: 10px; font-weight: 800; color: #B91C1C; letter-spacing: 0.5px; border: none; background: transparent;")
        self.pv_stock_lbl = QLabel("Current: 0  ➔  -1  ➔  New: 0 units")
        self.pv_stock_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #991B1B; border: none; background: transparent;")
        pv_left.addWidget(pv_left_tag)
        pv_left.addWidget(self.pv_stock_lbl)
        pv_lay.addLayout(pv_left, 1)
        c_lay.addWidget(self.preview_card)

        # Product selection
        p_box = QVBoxLayout()
        p_box.setSpacing(6)
        p_lbl = QLabel("PRODUCT TO DEDUCT *")
        p_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.prod_combo = NoWheelComboBox()
        self.prod_combo.setFixedHeight(38)
        self._products = db.fetchall("SELECT id, name, stock_qty FROM products ORDER BY name")
        selected_idx = 0
        for idx, p in enumerate(self._products):
            self.prod_combo.addItem(f"{p['name']}  (Available: {int(p['stock_qty'])})", p["id"])
            if self._preselected_id and p["id"] == self._preselected_id:
                selected_idx = idx
        if self._products:
            self.prod_combo.setCurrentIndex(selected_idx)
        self.prod_combo.currentIndexChanged.connect(self._update_preview)
        p_box.addWidget(p_lbl)
        p_box.addWidget(self.prod_combo)
        c_lay.addLayout(p_box)

        # 2-Column: Qty to Deduct & Reason
        two_col = QHBoxLayout()
        two_col.setSpacing(14)

        qty_box = QVBoxLayout()
        qty_box.setSpacing(6)
        q_lbl = QLabel("QTY TO DEDUCT *")
        q_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.qty_spin = NoWheelDoubleSpinBox()
        self.qty_spin.setRange(1, 10_000_000)
        self.qty_spin.setValue(1)
        self.qty_spin.setDecimals(0)
        self.qty_spin.setFixedHeight(38)
        self.qty_spin.valueChanged.connect(self._update_preview)
        qty_box.addWidget(q_lbl)
        qty_box.addWidget(self.qty_spin)
        two_col.addLayout(qty_box, 1)

        reason_box = QVBoxLayout()
        reason_box.setSpacing(6)
        r_lbl = QLabel("DEDUCTION REASON *")
        r_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.reason_combo = NoWheelComboBox()
        self.reason_combo.setFixedHeight(38)
        self.reason_combo.addItems([
            "Showroom Display / Demo Vehicle",
            "Damaged in Transit / Defective Battery",
            "Warranty Replacement Given",
            "Inventory Audit Correction (Missing)",
            "Returned to Manufacturer / Recall",
            "Internal Service / Workshop Job",
            "Other Write-off"
        ])
        reason_box.addWidget(r_lbl)
        reason_box.addWidget(self.reason_combo)
        two_col.addLayout(reason_box, 2)

        c_lay.addLayout(two_col)

        # Authorized by
        a_box = QVBoxLayout()
        a_box.setSpacing(6)
        a_lbl = QLabel("AUTHORIZED BY")
        a_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.auth_edit = QLineEdit()
        self.auth_edit.setPlaceholderText("Manager name or approval memo reference")
        self.auth_edit.setFixedHeight(38)
        a_box.addWidget(a_lbl)
        a_box.addWidget(self.auth_edit)
        c_lay.addLayout(a_box)

        # Notes
        n_box = QVBoxLayout()
        n_box.setSpacing(6)
        n_lbl = QLabel("INCIDENT / REMARKS")
        n_lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #334155; letter-spacing: 0.4px;")
        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(54)
        self.notes_edit.setPlaceholderText("Detailed reason or incident report…")
        n_box.addWidget(n_lbl)
        n_box.addWidget(self.notes_edit)
        c_lay.addLayout(n_box)

        root.addWidget(content)

        # ── 3. Footer Action Bar ──────────────────────────────────
        footer = QFrame()
        footer.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(24, 14, 24, 14)
        f_lay.setSpacing(12)

        foot_hint = QLabel("Deducts immediately from active count")
        foot_hint.setStyleSheet("font-size: 11px; font-weight: 600; color: #DC2626; border: none; background: transparent;")
        f_lay.addWidget(foot_hint)
        f_lay.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(38)
        cancel_btn.setFixedWidth(90)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #475569;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
                color: #0F172A;
                border-color: #94A3B8;
            }
        """)
        cancel_btn.clicked.connect(self.reject)
        f_lay.addWidget(cancel_btn)

        save_btn = QPushButton("Confirm Stock Out")
        save_btn.setIcon(icons.get_icon("minus", "#FFFFFF", "#FFFFFF", 16))
        save_btn.setFixedHeight(38)
        save_btn.setMinimumWidth(175)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #DC2626, stop:1 #EF4444);
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                font-size: 13px;
                font-weight: 700;
                padding-left: 10px;
                padding-right: 14px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #B91C1C, stop:1 #DC2626);
            }
            QPushButton:pressed {
                background-color: #991B1B;
            }
        """)
        save_btn.clicked.connect(self._save)
        f_lay.addWidget(save_btn)

        root.addWidget(footer)
        self._update_preview()

    def _update_preview(self):
        idx = self.prod_combo.currentIndex()
        cur_stock = 0
        if 0 <= idx < len(self._products):
            cur_stock = float(self._products[idx].get("stock_qty") or 0)
        deduct_qty = self.qty_spin.value()
        new_stock = max(0, cur_stock - deduct_qty)
        self.pv_stock_lbl.setText(f"Current: {int(cur_stock)}  ➔  -{int(deduct_qty)}  ➔  New: {int(new_stock)} units")

    def _save(self):
        if not self._products:
            return
        prod_id = self.prod_combo.currentData()
        prod = db.fetchone("SELECT name, stock_qty FROM products WHERE id=?", (prod_id,))
        qty = self.qty_spin.value()
        if not prod or qty > prod["stock_qty"]:
            QMessageBox.warning(
                self, "Insufficient Stock",
                f"Cannot remove {int(qty)} units. Only {int(prod['stock_qty'] if prod else 0)} unit(s) available in stock."
            )
            return

        reason = self.reason_combo.currentText()
        auth = self.auth_edit.text().strip()
        notes = self.notes_edit.toPlainText().strip()
        ref = f"{reason}" + (f" (Auth: {auth})" if auth else "")

        try:
            new_stock = db.record_stock_movement(prod_id, 'OUT', qty, ref, notes)
            QMessageBox.information(
                self, "Stock Out Recorded",
                f"Deducted {int(qty)} unit(s) from inventory.\nRemaining stock: {int(new_stock)} units."
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Stock In Error", e, context="record incoming inventory")


# ── Stock Audit Log Dialog ───────────────────────────────────────────────────

class StockLogDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Inventory Movement Audit Log")
        self.resize(920, 560)
        self.setStyleSheet("QDialog { background-color: #FFFFFF; }")
        self._build()
        self._refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Toolbar
        tb = QHBoxLayout()
        title = QLabel("Stock Movement History (Audit Trail)")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #0F172A;")
        tb.addWidget(title)
        tb.addStretch()

        self.type_filter = QComboBox()
        self.type_filter.addItems(["All Movements", "IN (Received)", "OUT (Issued)", "SALE (Sold)", "ADJUSTMENT"])
        self.type_filter.currentIndexChanged.connect(self._refresh)
        tb.addWidget(self.type_filter)

        export_btn = QPushButton(" Export CSV")
        export_btn.setIcon(icons.get_icon("download", "#334155", "#0F172A", 13))
        export_btn.setIconSize(QSize(13, 13))
        export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        export_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                padding: 6px 14px;
                border-radius: 6px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        export_btn.clicked.connect(self._export_csv)
        tb.addWidget(export_btn)

        root.addLayout(tb)

        # Table
        self.tbl = QTableWidget()
        self.tbl.setColumnCount(8)
        self.tbl.setHorizontalHeaderLabels([
            "Date & Time", "Product", "Type", "Qty", "Before", "After", "Reference / Reason", "Notes"
        ])
        self.tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tbl.setShowGrid(False)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.verticalHeader().setDefaultSectionSize(38)
        self.tbl.setStyleSheet("""
            QTableWidget {
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                alternate-background-color: #F8FAFC;
                font-size: 12px;
            }
            QTableWidget::item { padding: 4px 8px; }
            QHeaderView::section {
                background: #F8FAFC; font-weight: 700; color: #64748B;
                border: none; border-bottom: 1px solid #E2E8F0; padding: 6px 8px;
            }
        """)
        lhdr = self.tbl.horizontalHeader()
        for col, min_w in [(0, 125), (1, 175), (2, 85), (3, 65), (4, 85), (5, 85), (6, 175), (7, 130)]:
            lhdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.tbl.setColumnWidth(col, max(min_w, lhdr.sectionSizeHint(col) + 12))
        root.addWidget(self.tbl, 1)

        # Close
        close_btn = QPushButton("Close")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFixedWidth(100)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
                padding: 8px;
                border-radius: 6px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        close_btn.clicked.connect(self.accept)
        root.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

    def _refresh(self):
        f = self.type_filter.currentText()
        type_map = {
            "IN (Received)": "IN",
            "OUT (Issued)": "OUT",
            "SALE (Sold)": "SALE",
            "ADJUSTMENT": "ADJUSTMENT"
        }
        sql = """SELECT m.created_at, p.name as product_name, m.movement_type,
                        m.qty, m.stock_before, m.stock_after, m.reference, m.notes
                 FROM stock_movements m
                 LEFT JOIN products p ON p.id = m.product_id
                 WHERE 1=1"""
        params = []
        if f in type_map:
            sql += " AND m.movement_type = ?"
            params.append(type_map[f])
        sql += " ORDER BY m.id DESC LIMIT 200"

        rows = db.fetchall(sql, params)
        self._rows = rows
        self.tbl.setRowCount(len(rows))

        color_map = {
            "IN": "#059669",
            "OUT": "#DC2626",
            "SALE": "#2563EB",
            "ADJUSTMENT": "#D97706"
        }

        for ri, r in enumerate(rows):
            m_type = r["movement_type"]
            vals = [
                r["created_at"][:16],
                r["product_name"] or "—",
                m_type,
                str(int(r["qty"])),
                str(int(r["stock_before"])),
                str(int(r["stock_after"])),
                r["reference"] or "—",
                r["notes"] or "—"
            ]
            for ci, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if ci in (3, 4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if ci == 2:
                    item.setForeground(QColor(color_map.get(m_type, "#334155")))
                    f = QFont()
                    f.setWeight(QFont.Weight.Bold)
                    item.setFont(f)
                self.tbl.setItem(ri, ci, item)

    def _export_csv(self):
        if not getattr(self, "_rows", None):
            QMessageBox.information(self, "No Data", "No stock movements to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Stock Log", "", "CSV Files (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=self._rows[0].keys())
            writer.writeheader()
            writer.writerows(self._rows)
        QMessageBox.information(self, "Exported", f"Stock log saved successfully to:\n{path}")


# ── Quick Stock & Unit Adjustment Dialog ──────────────────────────────────────

class QuickAdjustStockDialog(QDialog):
    def __init__(self, parent=None, product: dict = None):
        super().__init__(parent)
        self._product = product or {}
        self.setWindowTitle("Adjust Stock & Unit — Falcon EV")
        self.setFixedWidth(520)
        self.setModal(True)
        self.setStyleSheet("""
            QDialog { background-color: #FFFFFF; }
            QLabel { font-family: 'Segoe UI', Arial, sans-serif; }
            QLineEdit, QComboBox, QDoubleSpinBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 13px;
                color: #0F172A;
            }
            QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {
                border: 1.5px solid #059669;
                background-color: #F0FDF4;
            }
        """)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Banner
        header = QFrame()
        header.setStyleSheet("background-color: #064E3B; border-bottom: 2px solid #059669;")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(24, 18, 24, 18)
        hl.setSpacing(4)
        t = QLabel("Adjust Stock & Unit")
        t.setStyleSheet("font-size: 16px; font-weight: 800; color: #FFFFFF; border: none; background: transparent;")
        sub = QLabel("Correct physical warehouse quantities, change stock units, or log count audits.")
        sub.setStyleSheet("font-size: 11px; color: #A7F3D0; border: none; background: transparent;")
        hl.addWidget(t)
        hl.addWidget(sub)
        root.addWidget(header)

        # Product Summary Card
        pname = self._product.get("name", "Unknown Product")
        pcode = self._product.get("barcode", "—")
        curr_qty = float(self._product.get("stock_qty") or 0)
        curr_unit = (self._product.get("unit") or "NOS").strip()

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(24, 18, 24, 18)
        bl.setSpacing(14)

        info_card = QFrame()
        info_card.setStyleSheet("background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px;")
        icl = QHBoxLayout(info_card)
        icl.setContentsMargins(14, 12, 14, 12)
        icl.setSpacing(12)

        prod_meta = QVBoxLayout()
        prod_meta.setSpacing(2)
        name_lbl = QLabel(pname)
        name_lbl.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A; border: none; background: transparent;")
        code_lbl = QLabel(f"Barcode: {pcode}  |  ID #{self._product.get('id', '—')}")
        code_lbl.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        prod_meta.addWidget(name_lbl)
        prod_meta.addWidget(code_lbl)
        icl.addLayout(prod_meta, 1)

        stk_box = QVBoxLayout()
        stk_box.setSpacing(1)
        stk_title = QLabel("CURRENT SYSTEM STOCK")
        stk_title.setStyleSheet("font-size: 9px; font-weight: 700; color: #64748B; border: none; background: transparent;")
        stk_val = QLabel(f"{int(curr_qty)} {curr_unit}")
        stk_val.setStyleSheet("font-size: 16px; font-weight: 800; color: #059669; border: none; background: transparent;")
        stk_box.addWidget(stk_title)
        stk_box.addWidget(stk_val)
        icl.addLayout(stk_box)
        bl.addWidget(info_card)

        # Form
        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        # 1. New Physical Stock
        qty_box = QHBoxLayout()
        self.qty_spin = NoWheelDoubleSpinBox()
        self.qty_spin.setRange(0, 10_000_000)
        self.qty_spin.setDecimals(0)
        self.qty_spin.setValue(curr_qty)
        self.qty_spin.setFixedHeight(36)
        self.qty_spin.setFixedWidth(130)
        self.qty_spin.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")

        self.diff_lbl = QLabel("No change in quantity")
        self.diff_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #64748B; padding-left: 8px;")

        self.qty_spin.valueChanged.connect(self._update_diff)

        qty_box.addWidget(self.qty_spin)
        qty_box.addWidget(self.diff_lbl, 1)
        form.addRow(self._label("NEW PHYSICAL STOCK *"), qty_box)

        # 2. Stock Unit
        self.unit_combo = NoWheelComboBox()
        self.unit_combo.setEditable(True)
        self.unit_combo.setFixedHeight(36)
        units = ["NOS", "pcs", "units", "set", "box", "pair", "kg", "metre", "litre", "job"]
        self.unit_combo.addItems(units)
        uidx = self.unit_combo.findText(curr_unit, Qt.MatchFlag.MatchFixedString)
        if uidx >= 0:
            self.unit_combo.setCurrentIndex(uidx)
        else:
            self.unit_combo.setEditText(curr_unit)
        form.addRow(self._label("STOCK UNIT *"), self.unit_combo)

        # 3. Adjustment Reason
        self.reason_combo = NoWheelComboBox()
        self.reason_combo.setFixedHeight(36)
        self.reason_combo.addItems([
            "Physical Stock Count Correction / Audit",
            "Accidental / Wrong Stock Entry Correction",
            "Wrong Unit Correction",
            "Damaged / Defective Stock Written Off",
            "Showroom Demo / Display Allocation",
            "Returned from Workshop / Customer",
            "Other / Custom Adjustment"
        ])
        form.addRow(self._label("REASON FOR ADJUSTMENT *"), self.reason_combo)

        # 4. Notes / Remarks
        self.notes_edit = QLineEdit()
        self.notes_edit.setFixedHeight(36)
        self.notes_edit.setPlaceholderText("Optional notes or verification remarks...")
        form.addRow(self._label("AUDIT NOTES"), self.notes_edit)

        bl.addLayout(form)
        root.addWidget(body, 1)

        # Footer
        footer = QFrame()
        footer.setStyleSheet("background-color: #F8FAFC; border-top: 1px solid #E2E8F0;")
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(24, 12, 24, 12)
        foot_lay.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(36)
        cancel_btn.setFixedWidth(90)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #334155;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #F1F5F9; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(" Confirm & Update Stock")
        save_btn.setIcon(icons.get_icon("check", "#FFFFFF", "#FFFFFF", 14))
        save_btn.setFixedHeight(36)
        save_btn.setFixedWidth(190)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        save_btn.clicked.connect(self._save)

        foot_lay.addStretch()
        foot_lay.addWidget(cancel_btn)
        foot_lay.addWidget(save_btn)
        root.addWidget(footer)

    def _label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setFixedWidth(160)
        lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px; border: none; background: transparent;")
        return lbl

    def _update_diff(self, new_val):
        curr_qty = float(self._product.get("stock_qty") or 0)
        diff = new_val - curr_qty
        if diff == 0:
            self.diff_lbl.setText("No change in quantity")
            self.diff_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #64748B; padding-left: 8px;")
        elif diff > 0:
            self.diff_lbl.setText(f"Adjustment: +{int(diff)} (Increase)")
            self.diff_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #059669; padding-left: 8px;")
        else:
            self.diff_lbl.setText(f"Adjustment: {int(diff)} (Decrease)")
            self.diff_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #DC2626; padding-left: 8px;")

    def _save(self):
        new_qty = self.qty_spin.value()
        new_unit = self.unit_combo.currentText().strip() or "NOS"
        reason = self.reason_combo.currentText()
        notes = self.notes_edit.text().strip()
        prod_id = self._product.get("id")
        old_qty = float(self._product.get("stock_qty") or 0)
        old_unit = (self._product.get("unit") or "NOS").strip()

        try:
            # Update unit in products table
            db.execute("UPDATE products SET unit = ? WHERE id = ?", (new_unit, prod_id))

            # If stock quantity changed, record audited adjustment
            if round(new_qty, 2) != round(old_qty, 2):
                diff = new_qty - old_qty
                diff_str = f"+{int(diff)}" if diff > 0 else f"{int(diff)}"
                audit_notes = f"Adjusted from {int(old_qty)} {old_unit} to {int(new_qty)} {new_unit} ({diff_str}). Reason: {reason}."
                if notes:
                    audit_notes += f" Notes: {notes}"
                db.record_stock_movement(
                    prod_id, 'ADJUSTMENT', new_qty,
                    reference=f"Stock Adjust ({reason})",
                    notes=audit_notes,
                    purchase_cost=float(self._product.get("cost_price") or 0)
                )

            QMessageBox.information(
                self, "Stock Updated",
                f"Successfully updated inventory for '{self._product.get('name')}':\n\n"
                f"• Physical Stock: {int(new_qty)} {new_unit}\n"
                f"• Previous Stock: {int(old_qty)} {old_unit}\n\n"
                "Audit log entry has been recorded."
            )
            self.accept()
        except Exception as e:
            show_friendly_error(self, "Stock Update Error", e, context="adjust product stock")


# ── Animated Full-Width Tab Bar ───────────────────────────────────────────────

class AnimatedExpandingTabBar(QTabBar):
    """
    Full-width modern segmented tab bar with smooth gliding indicator animation.
    Fills 100% of the screen width with zero gap after the last tab,
    providing responsive pixel-perfect distribution across all display sizes.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDrawBase(False)
        self.setExpanding(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(18, 18))
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_val)
        self._cur_rect = None
        self.currentChanged.connect(self._on_current_changed)

    def _on_current_changed(self, idx):
        if idx < 0 or idx >= self.count():
            return
        target = self.tabRect(idx)
        if not target.isValid():
            return
        if self._cur_rect is None:
            self._cur_rect = target
            self.update()
            return
        self._anim.stop()
        self._anim.setStartValue(self._cur_rect)
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_anim_val(self, val):
        self._cur_rect = val
        self.update()

    def tabSizeHint(self, index):
        count = self.count()
        if count == 0:
            return super().tabSizeHint(index)
        pw = self.parentWidget().width() if self.parentWidget() else self.width()
        if pw > 10:
            base_w = pw // count
            rem = pw % count
            w = base_w + (rem if index == count - 1 else 0)
            return QSize(max(60, w), 46)
        return super().tabSizeHint(index)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.currentIndex() >= 0:
            self._cur_rect = self.tabRect(self.currentIndex())
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        rect = self._cur_rect if self._cur_rect is not None else self.tabRect(self.currentIndex())
        if rect and rect.isValid():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            color = QColor("#DC2626") if self.currentIndex() == 3 else QColor("#059669")
            p.setBrush(QBrush(color))
            p.setPen(Qt.PenStyle.NoPen)
            indicator_h = 3
            y = self.height() - indicator_h
            p.drawRoundedRect(QRectF(rect.x() + 16, y, rect.width() - 32, indicator_h), 1.5, 1.5)
            p.end()


# ── Stock Page (Main View) ───────────────────────────────────────────────────

class StockPage(QWidget):
    """
    Inventory Management Hub — Organized into 4 focused topic sections:
      Tab 0: 🛵 EV Showroom Vehicles (Dedicated showcase for 2-wheelers, variants, pricing, stock)
      Tab 1: ⚙️ Spare Parts & Accessories (Batteries, chargers, helmets, spares with OEM & HSN)
      Tab 2: 📋 Stock Movement History (Full live audit trail of receipts, issues, sales, and adjustments)
      Tab 3: ⚠️ Low Stock & Reorder Queue (Dedicated triage for items below minimum threshold)
    """

    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self._data = []
        self._data_vehicles = []
        self._data_parts = []
        self._data_log = []
        self._data_low = []
        self._build_ui()
        self._refresh()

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
        tb_lay = QHBoxLayout(toolbar)
        tb_lay.setContentsMargins(28, 12, 28, 12)
        tb_lay.setSpacing(10)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Inventory Management")
        title.setFixedWidth(200)
        title.setStyleSheet("font-size: 18px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        self._count_lbl = QLabel("Loading warehouse records…")
        self._count_lbl.setStyleSheet("font-size: 11px; color: #64748B; border: none; background: transparent;")
        title_box.addWidget(title)
        title_box.addWidget(self._count_lbl)
        tb_lay.addLayout(title_box)

        tb_lay.addStretch()

        # Search Bar
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search products, models, barcode…")
        self.search_edit.setMinimumWidth(180)
        self.search_edit.setMaximumWidth(240)
        self.search_edit.setStyleSheet("""
            QLineEdit {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
                color: #0F172A;
            }
            QLineEdit:focus { border: 1.5px solid #059669; }
        """)
        self.search_edit.textChanged.connect(self._refresh)
        tb_lay.addWidget(self.search_edit)

        # Category Filter
        self.cat_filter = QComboBox()
        self.cat_filter.addItem("All Categories", None)
        cats = db.fetchall("SELECT id, name FROM categories ORDER BY name")
        for c in cats:
            self.cat_filter.addItem(c["name"], c["id"])
        self.cat_filter.currentIndexChanged.connect(self._refresh)
        self.cat_filter.setMinimumWidth(140)
        self.cat_filter.setMaximumWidth(170)
        self.cat_filter.setStyleSheet("""
            QComboBox {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 6px 12px;
                font-size: 12px;
                color: #0F172A;
            }
            QComboBox:hover { border-color: #94A3B8; }
            QComboBox::drop-down { border: none; width: 20px; }
        """)
        tb_lay.addWidget(self.cat_filter)

        # ── Stock In Button ──
        stock_in_btn = QPushButton(" Stock In (Intake)")
        stock_in_btn.setIcon(icons.get_icon("download", "#059669", "#047857", 14))
        stock_in_btn.setIconSize(QSize(14, 14))
        stock_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        stock_in_btn.setStyleSheet("""
            QPushButton {
                background-color: #ECFDF5;
                color: #059669;
                border: 1.5px solid #10B981;
                font-size: 12px;
                font-weight: 700;
                padding: 8px 14px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #D1FAE5; }
        """)
        stock_in_btn.clicked.connect(self._stock_in)
        tb_lay.addWidget(stock_in_btn)

        # ── Stock Out Button ──
        stock_out_btn = QPushButton(" Stock Out (Issue)")
        stock_out_btn.setIcon(icons.get_icon("edit", "#DC2626", "#B91C1C", 14))
        stock_out_btn.setIconSize(QSize(14, 14))
        stock_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        stock_out_btn.setStyleSheet("""
            QPushButton {
                background-color: #FEF2F2;
                color: #DC2626;
                border: 1.5px solid #F87171;
                font-size: 12px;
                font-weight: 700;
                padding: 8px 14px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #FEE2E2; }
        """)
        stock_out_btn.clicked.connect(self._stock_out)
        tb_lay.addWidget(stock_out_btn)

        # ── Add Product Button ──
        add_btn = QPushButton(" + Add Item")
        add_btn.setIcon(icons.get_icon("plus", "#FFFFFF", "#FFFFFF", 14))
        add_btn.setIconSize(QSize(14, 14))
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                font-size: 12px;
                font-weight: 700;
                padding: 8px 16px;
                border-radius: 6px;
            }
            QPushButton:hover { background-color: #047857; }
        """)
        add_btn.clicked.connect(self._add_product)
        tb_lay.addWidget(add_btn)

        root.addWidget(toolbar)

        # ── KPI Cards Row ─────────────────────────────────────────────────────
        kpi_row = QWidget()
        kpi_row.setStyleSheet("background-color: #F8FAFC;")
        kl = QHBoxLayout(kpi_row)
        kl.setContentsMargins(28, 14, 28, 4)
        kl.setSpacing(16)

        self._kpi_products = self._make_kpi("TOTAL MODELS", "0 Models", "#2563EB", "car", on_click=lambda: self.main_tabs.setCurrentIndex(0))
        self._kpi_units    = self._make_kpi("UNITS IN WAREHOUSE", "0 Units", "#0284C7", "inventory", on_click=lambda: self.main_tabs.setCurrentIndex(0))
        self._kpi_value    = self._make_kpi("WAREHOUSE VALUATION", "₹ 0.00", "#059669", "rupee", on_click=lambda: self.main_tabs.setCurrentIndex(0))
        self._kpi_low      = self._make_kpi("LOW STOCK ALERTS", "0 Alerts", "#DC2626", "alert_triangle", on_click=lambda: self.main_tabs.setCurrentIndex(3))

        kl.addWidget(self._kpi_products)
        kl.addWidget(self._kpi_units)
        kl.addWidget(self._kpi_value)
        kl.addWidget(self._kpi_low)
        root.addWidget(kpi_row)

        # ── Main Tabs Widget ──────────────────────────────────────────────────
        content_area = QWidget()
        content_area.setStyleSheet("background-color: #F8FAFC;")
        cl = QVBoxLayout(content_area)
        cl.setContentsMargins(28, 6, 28, 14)
        cl.setSpacing(0)

        self.main_tabs = QTabWidget()
        self._tab_bar = AnimatedExpandingTabBar(self.main_tabs)
        self.main_tabs.setTabBar(self._tab_bar)
        self.main_tabs.setDocumentMode(True)
        self.main_tabs.setUsesScrollButtons(False)
        self.main_tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 1px solid #E2E8F0;
                border-radius: 0 0 8px 8px;
                background-color: #FFFFFF;
                top: -1px;
            }
            QTabBar {
                background-color: #F8FAFC;
                border: 1px solid #E2E8F0;
                border-bottom: 2px solid #E2E8F0;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
            }
            QTabBar::tab {
                background-color: #FFFFFF;
                padding: 12px 16px;
                border: none;
                border-right: 1px solid #F1F5F9;
                border-bottom: 3px solid transparent;
                color: #64748B;
                font-size: 13px;
                font-weight: 600;
            }
            QTabBar::tab:last {
                border-right: none;
            }
            QTabBar::tab:selected {
                color: #059669;
                font-weight: 700;
                background-color: #F0FDF4;
            }
            QTabBar::tab:hover:!selected {
                color: #0F172A;
                background-color: #F8FAFC;
            }
        """)

        # Tab 0: EV Showroom Vehicles
        self._tab_vehicles = self._build_vehicles_tab()
        self.main_tabs.addTab(
            self._tab_vehicles,
            icons.get_icon("scooter", "#64748B", "#059669", 18),
            "EV Two-Wheelers"
        )

        # Tab 1: Spare Parts & Accessories
        self._tab_parts = self._build_parts_tab()
        self.main_tabs.addTab(
            self._tab_parts,
            icons.get_icon("tool", "#64748B", "#059669", 18),
            "Spares && Accessories"
        )

        # Tab 2: Stock Movement Audit Log
        self._tab_log = self._build_log_tab()
        self.main_tabs.addTab(
            self._tab_log,
            icons.get_icon("history", "#64748B", "#059669", 18),
            "Movement Audit Log"
        )

        # Tab 3: Low Stock & Reorder Queue
        self._tab_low = self._build_low_stock_tab()
        self.main_tabs.addTab(
            self._tab_low,
            icons.get_icon("alert_triangle", "#D97706", "#DC2626", 18),
            "Low Stock Queue"
        )

        self.main_tabs.currentChanged.connect(self._on_tab_changed)
        cl.addWidget(self.main_tabs)

        root.addWidget(content_area, 1)

    def _on_tab_changed(self, idx):
        # Sync self._tbl reference for legacy / test compatibility
        if idx == 0:
            self._tbl = self._tbl_vehicles
            self._data = self._data_vehicles
        elif idx == 1:
            self._tbl = self._tbl_parts
            self._data = self._data_parts
        elif idx == 3:
            self._tbl = self._tbl_low
            self._data = self._data_low

        # Smooth fade-in animation of newly active tab content
        w = self.main_tabs.widget(idx)
        if w:
            effect = QGraphicsOpacityEffect(w)
            w.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(160)
            anim.setStartValue(0.25)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.finished.connect(lambda: w.setGraphicsEffect(None))
            anim.start()
            self._tab_fade_anim = anim

    def _build_table_widget(self, headers: list[tuple[str, Qt.AlignmentFlag, int | None]]):
        tbl = QTableWidget()
        tbl.setColumnCount(len(headers))
        for col, (text, align, _) in enumerate(headers):
            item = QTableWidgetItem(text)
            item.setTextAlignment(align)
            tbl.setHorizontalHeaderItem(col, item)

        tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        tbl.setShowGrid(False)
        tbl.setAlternatingRowColors(True)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(42)
        tbl.setStyleSheet("""
            QTableWidget {
                border: none;
                background-color: #FFFFFF;
                alternate-background-color: #F8FAFC;
                font-size: 12.5px;
            }
            QTableWidget::item { padding: 6px 10px; border-bottom: 1px solid #F1F5F9; }
            QTableWidget::item:selected { background-color: #D1FAE5; color: #065F46; }
            QHeaderView::section {
                background: #F8FAFC; border: none; border-bottom: 1px solid #CBD5E1;
                font-size: 11px; font-weight: 700; color: #475569; padding: 8px 10px;
            }
        """)
        hdr = tbl.horizontalHeader()
        hdr.setStretchLastSection(False)
        for col, (_, _, w) in enumerate(headers):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            min_w = 200 if w is None else w
            tbl.setColumnWidth(col, max(min_w, hdr.sectionSizeHint(col) + 12))
        return tbl

    def _build_action_bar(self, edit_label: str = "Edit Details"):
        bar = QWidget()
        bar.setStyleSheet("background: #FFFFFF; border-top: 1px solid #E2E8F0;")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(8)

        hint = QLabel("Double-click row to edit details, or use actions:")
        hint.setStyleSheet("font-size: 11px; color: #94A3B8; border: none; background: transparent;")
        lay.addWidget(hint)
        lay.addStretch()

        log_btn = QPushButton(" Movement History")
        log_btn.setIcon(icons.get_icon("file_text", "#2563EB", "#1D4ED8", 13))
        log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        log_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #2563EB; border: 1px solid #BFDBFE;
                padding: 6px 12px; border-radius: 6px; font-weight: 700; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #EFF6FF; }
        """)
        log_btn.clicked.connect(lambda: self.main_tabs.setCurrentIndex(2))
        lay.addWidget(log_btn)

        bc_btn = QPushButton(" Barcode")
        bc_btn.setIcon(icons.get_icon("barcode", "#334155", "#0F172A", 13))
        bc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bc_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #334155; border: 1px solid #CBD5E1;
                padding: 6px 12px; border-radius: 6px; font-weight: 600; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #F1F5F9; }
        """)
        bc_btn.clicked.connect(self._view_barcode)
        lay.addWidget(bc_btn)

        adjust_btn = QPushButton(" Adjust Stock")
        adjust_btn.setIcon(icons.get_icon("refresh", "#059669", "#047857", 13))
        adjust_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        adjust_btn.setStyleSheet("""
            QPushButton {
                background-color: #ECFDF5; color: #059669; border: 1px solid #A7F3D0;
                padding: 6px 12px; border-radius: 6px; font-weight: 700; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #D1FAE5; }
        """)
        adjust_btn.clicked.connect(self._adjust_stock)
        lay.addWidget(adjust_btn)

        edit_btn = QPushButton(f" {edit_label}")
        edit_btn.setIcon(icons.get_icon("edit", "#334155", "#0F172A", 13))
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF; color: #334155; border: 1px solid #CBD5E1;
                padding: 6px 12px; border-radius: 6px; font-weight: 600; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #F1F5F9; }
        """)
        edit_btn.clicked.connect(self._edit_product)
        lay.addWidget(edit_btn)

        del_btn = QPushButton(" Delete")
        del_btn.setIcon(icons.get_icon("trash", "#DC2626", "#991B1B", 13))
        del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        del_btn.setStyleSheet("""
            QPushButton {
                background-color: #FEE2E2; color: #DC2626; border: 1px solid #FECACA;
                padding: 6px 12px; border-radius: 6px; font-weight: 600; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #FCA5A5; }
        """)
        del_btn.clicked.connect(self._delete_product)
        lay.addWidget(del_btn)

        return bar

    def _build_vehicles_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        headers = [
            ("ID", Qt.AlignmentFlag.AlignCenter, 50),
            ("Barcode", Qt.AlignmentFlag.AlignCenter, 105),
            ("EV Model Name", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, None),  # Stretch
            ("Brand & Variant", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 130),
            ("Cost Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 110),
            ("Selling Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 125),
            ("GST", Qt.AlignmentFlag.AlignCenter, 65),
            ("Units In Stock", Qt.AlignmentFlag.AlignCenter, 105),
            ("Min Alert", Qt.AlignmentFlag.AlignCenter, 75),
            ("Inventory Status", Qt.AlignmentFlag.AlignCenter, 135),
        ]
        self._tbl_vehicles = self._build_table_widget(headers)
        self._tbl_vehicles.doubleClicked.connect(self._edit_product)
        self._tbl = self._tbl_vehicles  # default alias
        lay.addWidget(self._tbl_vehicles, 1)

        lay.addWidget(self._build_action_bar(edit_label="Edit EV Model"))
        return w

    def _build_parts_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        headers = [
            ("ID", Qt.AlignmentFlag.AlignCenter, 50),
            ("Barcode", Qt.AlignmentFlag.AlignCenter, 105),
            ("Part / Accessory Name", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, None),  # Stretch
            ("Category", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 110),
            ("Supplier / OEM", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 140),
            ("HSN Code", Qt.AlignmentFlag.AlignCenter, 75),
            ("Cost Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 110),
            ("Selling Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 125),
            ("GST", Qt.AlignmentFlag.AlignCenter, 65),
            ("Stock Units", Qt.AlignmentFlag.AlignCenter, 100),
            ("Min Alert", Qt.AlignmentFlag.AlignCenter, 75),
        ]
        self._tbl_parts = self._build_table_widget(headers)
        self._tbl_parts.doubleClicked.connect(self._edit_product)
        lay.addWidget(self._tbl_parts, 1)

        lay.addWidget(self._build_action_bar(edit_label="Edit Part / Spares"))
        return w

    def _build_log_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Filter bar inside log tab
        filter_bar = QWidget()
        filter_bar.setStyleSheet("background: #FFFFFF; border-bottom: 1px solid #E2E8F0;")
        fbl = QHBoxLayout(filter_bar)
        fbl.setContentsMargins(16, 8, 16, 8)
        fbl.setSpacing(10)

        lbl = QLabel("Filter Movement Type:")
        lbl.setStyleSheet("font-size: 11.5px; font-weight: 700; color: #475569; border: none; background: transparent;")
        fbl.addWidget(lbl)

        self._log_filter = QComboBox()
        self._log_filter.addItems(["All Movements", "IN (Received)", "OUT (Issued)", "SALE (Sold)", "ADJUSTMENT"])
        self._log_filter.setFixedWidth(160)
        self._log_filter.currentIndexChanged.connect(self._refresh_log)
        fbl.addWidget(self._log_filter)

        fbl.addStretch()

        export_btn = QPushButton(" Export CSV Log")
        export_btn.setIcon(icons.get_icon("download", "#334155", "#0F172A", 13))
        export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        export_btn.setStyleSheet("""
            QPushButton {
                background-color: #F8FAFC; color: #334155; border: 1px solid #CBD5E1;
                padding: 6px 14px; border-radius: 6px; font-weight: 600; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #E2E8F0; color: #0F172A; }
        """)
        export_btn.clicked.connect(self._export_log_csv)
        fbl.addWidget(export_btn)

        lay.addWidget(filter_bar)

        headers = [
            ("Date & Time", Qt.AlignmentFlag.AlignCenter, 140),
            ("Product / Item", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 200),
            ("Movement Type", Qt.AlignmentFlag.AlignCenter, 130),
            ("Qty", Qt.AlignmentFlag.AlignCenter, 75),
            ("Stock Before", Qt.AlignmentFlag.AlignCenter, 95),
            ("Stock After", Qt.AlignmentFlag.AlignCenter, 95),
            ("Reference / Reason", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, None),  # Stretch
            ("Notes", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 180),
        ]
        self._tbl_log = self._build_table_widget(headers)
        lay.addWidget(self._tbl_log, 1)

        return w

    def _build_low_stock_tab(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Header notification strip
        strip = QWidget()
        strip.setStyleSheet("background-color: #FEF2F2; border-bottom: 1px solid #FECACA;")
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(16, 8, 16, 8)
        sl.setSpacing(8)

        warn_ic = QLabel()
        warn_ic.setPixmap(icons.get_pixmap("alert_triangle", "#DC2626", 16))
        sl.addWidget(warn_ic)

        msg = QLabel("<b>Low Stock Reorder Queue</b> — Items highlighted below have dropped to or below minimum threshold levels. Initiate intake orders promptly.")
        msg.setStyleSheet("font-size: 11.5px; color: #991B1B; border: none; background: transparent;")
        sl.addWidget(msg)
        sl.addStretch()

        reorder_btn = QPushButton(" + Stock In (Receive Items)")
        reorder_btn.setIcon(icons.get_icon("download", "#FFFFFF", "#FFFFFF", 13))
        reorder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reorder_btn.setStyleSheet("""
            QPushButton {
                background-color: #DC2626; color: #FFFFFF; border: none;
                padding: 6px 14px; border-radius: 6px; font-weight: 700; font-size: 11.5px;
            }
            QPushButton:hover { background-color: #B91C1C; }
        """)
        reorder_btn.clicked.connect(self._stock_in)
        sl.addWidget(reorder_btn)

        lay.addWidget(strip)

        headers = [
            ("ID", Qt.AlignmentFlag.AlignCenter, 50),
            ("Item / Model Name", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, None),  # Stretch
            ("Category", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 110),
            ("Supplier / OEM", Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, 140),
            ("Current Stock", Qt.AlignmentFlag.AlignCenter, 105),
            ("Min Threshold", Qt.AlignmentFlag.AlignCenter, 100),
            ("Deficit", Qt.AlignmentFlag.AlignCenter, 90),
            ("Cost Price (₹)", Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, 115),
            ("Action Needed", Qt.AlignmentFlag.AlignCenter, 130),
        ]
        self._tbl_low = self._build_table_widget(headers)
        self._tbl_low.doubleClicked.connect(self._edit_product)
        lay.addWidget(self._tbl_low, 1)

        lay.addWidget(self._build_action_bar(edit_label="Edit Item"))
        return w

    def _make_kpi(self, title: str, val: str, accent: str, icon_name: str = "inventory", on_click=None) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"background-color: #FFFFFF; border: 1px solid #E2E8F0; border-left: 4px solid {accent}; border-radius: 8px;")
        if on_click:
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.mousePressEvent = lambda e: on_click()
        l = QVBoxLayout(card)
        l.setContentsMargins(18, 12, 18, 12)
        l.setSpacing(4)
        top_row = QHBoxLayout()
        t = QLabel(title)
        t.setStyleSheet("font-size: 10px; font-weight: 700; color: #64748B; letter-spacing: 0.8px; border: none; background: transparent;")
        top_row.addWidget(t)
        top_row.addStretch()
        ic = QLabel()
        ic.setPixmap(icons.get_pixmap(icon_name, accent, 16))
        ic.setStyleSheet("border: none; background: transparent;")
        top_row.addWidget(ic)
        l.addLayout(top_row)
        v = QLabel(val)
        v.setObjectName("val")
        v.setStyleSheet(f"font-size: 19px; font-weight: 800; color: {accent}; border: none; background: transparent;")
        l.addWidget(v)
        return card

    def _refresh(self):
        # 1. Update overall warehouse KPI metrics
        all_prods = db.fetchall("""
            SELECT p.id, p.stock_qty, p.selling_price, p.low_stock_alert, c.name as category
            FROM products p
            LEFT JOIN categories c ON p.category_id=c.id
            WHERE COALESCE(p.is_archived, 0) = 0
        """)
        ev_models_count = sum(1 for p in all_prods if (p.get("category") or "") == "EV Scooter")
        total_units = sum(float(p["stock_qty"] or 0) for p in all_prods)
        total_val = sum(float(p["stock_qty"] or 0) * float(p["selling_price"] or 0) for p in all_prods)
        low_count = sum(1 for p in all_prods if float(p["stock_qty"] or 0) <= float(p["low_stock_alert"] or 0))

        v_prod = self._kpi_products.findChild(QLabel, "val")
        if v_prod:
            v_prod.setText(f"{ev_models_count} EV Model{'s' if ev_models_count != 1 else ''}")

        v_units = self._kpi_units.findChild(QLabel, "val")
        if v_units:
            v_units.setText(f"{int(total_units):,} Units")

        v_val = self._kpi_value.findChild(QLabel, "val")
        if v_val:
            v_val.setText(f"₹ {total_val:,.2f}")

        v_low = self._kpi_low.findChild(QLabel, "val")
        if v_low:
            v_low.setText(f"{low_count} Alert{'s' if low_count != 1 else ''}")
            if low_count == 0:
                v_low.setStyleSheet("font-size: 19px; font-weight: 800; color: #059669; border: none; background: transparent;")
            else:
                v_low.setStyleSheet("font-size: 19px; font-weight: 800; color: #DC2626; border: none; background: transparent;")

        q      = self.search_edit.text().strip()
        cat_id = self.cat_filter.currentData()

        # 2. Query products for vehicles and spares
        sql = """SELECT p.id, p.barcode, p.name, c.name as category, s.name as supplier_name,
                        p.hsn_code, p.brand, p.model, p.cost_price, p.selling_price,
                        COALESCE(p.gst_rate, 5.0) as gst_rate,
                        p.stock_qty, p.unit, p.low_stock_alert, p.supplier_id
                 FROM products p
                 LEFT JOIN categories c ON p.category_id=c.id
                 LEFT JOIN suppliers s ON p.supplier_id=s.id
                 WHERE COALESCE(p.is_archived, 0) = 0"""
        params = []
        if q:
            sql += " AND (p.name LIKE ? OR p.barcode LIKE ? OR p.brand LIKE ? OR s.name LIKE ?)"
            params += [f"%{q}%"] * 4
        if cat_id:
            sql += " AND p.category_id=?"
            params.append(cat_id)
        sql += " ORDER BY p.id DESC"

        all_rows = db.fetchall(sql, params)

        # Segregate into EV vehicles, spares, and low stock
        veh_rows = [r for r in all_rows if (r.get("category") or "") == "EV Scooter"]
        part_rows = [r for r in all_rows if (r.get("category") or "") != "EV Scooter"]
        low_rows = [r for r in all_rows if float(r.get("stock_qty") or 0) <= float(r.get("low_stock_alert") or 0)]

        # ── Populate Tab 0: EV Showroom Vehicles ──
        self._data_vehicles = veh_rows
        self._tbl_vehicles.setRowCount(len(veh_rows))
        for r_idx, row in enumerate(veh_rows):
            is_low = float(row["stock_qty"]) <= float(row["low_stock_alert"])
            brand_model = " · ".join(filter(None, [row["brand"] or "", row["model"] or ""]))
            gst_val = float(row["gst_rate"] or 5.0)
            gst_str = f"{int(gst_val)}%" if gst_val.is_integer() else f"{gst_val:.1f}%"
            st_text = "⚠️ Low Stock" if is_low else "✓ In Stock"

            vals = [
                str(row["id"]),
                row["barcode"] or "—",
                row["name"],
                brand_model or "Falcon EV",
                f"{float(row['cost_price'] or 0):,.2f}",
                f"{float(row['selling_price'] or 0):,.2f}",
                gst_str,
                f"{int(row['stock_qty'])} units",
                str(row["low_stock_alert"]),
                st_text
            ]
            for c_idx, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight if c_idx in (4, 5)
                         else Qt.AlignmentFlag.AlignCenter if c_idx in (0, 1, 6, 7, 8, 9)
                         else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                it = QTableWidgetItem(v)
                it.setTextAlignment(align)
                if c_idx == 2:  # Name bold
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 5:  # Price green
                    it.setForeground(QColor("#059669"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 7 and is_low:
                    it.setForeground(QColor("#DC2626"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 9:
                    it.setForeground(QColor("#DC2626" if is_low else "#059669"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                self._tbl_vehicles.setItem(r_idx, c_idx, it)

        # ── Populate Tab 1: Spare Parts & Accessories ──
        self._data_parts = part_rows
        self._tbl_parts.setRowCount(len(part_rows))
        for r_idx, row in enumerate(part_rows):
            is_low = float(row["stock_qty"]) <= float(row["low_stock_alert"])
            gst_val = float(row["gst_rate"] or 18.0)
            gst_str = f"{int(gst_val)}%" if gst_val.is_integer() else f"{gst_val:.1f}%"

            vals = [
                str(row["id"]),
                row["barcode"] or "—",
                row["name"],
                row["category"] or "Spare Part",
                row["supplier_name"] or "—",
                row["hsn_code"] or "8714",
                f"{float(row['cost_price'] or 0):,.2f}",
                f"{float(row['selling_price'] or 0):,.2f}",
                gst_str,
                f"{int(row['stock_qty'])} {row['unit'] or 'NOS'}",
                str(row["low_stock_alert"]),
            ]
            for c_idx, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight if c_idx in (6, 7)
                         else Qt.AlignmentFlag.AlignCenter if c_idx in (0, 1, 5, 8, 9, 10)
                         else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                it = QTableWidgetItem(v)
                it.setTextAlignment(align)
                if c_idx == 2:
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 7:
                    it.setForeground(QColor("#059669"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 9 and is_low:
                    it.setForeground(QColor("#DC2626"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                self._tbl_parts.setItem(r_idx, c_idx, it)

        # ── Populate Tab 3: Low Stock Alerts ──
        self._data_low = low_rows
        self._tbl_low.setRowCount(len(low_rows))
        for r_idx, row in enumerate(low_rows):
            cur_st = float(row["stock_qty"])
            min_st = float(row["low_stock_alert"])
            deficit = max(0, int(min_st - cur_st))

            vals = [
                str(row["id"]),
                row["name"],
                row["category"] or "—",
                row["supplier_name"] or "—",
                f"{int(cur_st)} {row['unit'] or 'units'}",
                f"{int(min_st)} {row['unit'] or 'units'}",
                f"-{deficit} units" if deficit > 0 else "At Min",
                f"{float(row['cost_price'] or 0):,.2f}",
                "Reorder Required"
            ]
            for c_idx, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight if c_idx == 7
                         else Qt.AlignmentFlag.AlignCenter if c_idx in (0, 4, 5, 6, 8)
                         else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                it = QTableWidgetItem(v)
                it.setTextAlignment(align)
                if c_idx == 1:
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 4:
                    it.setForeground(QColor("#DC2626"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif c_idx == 6:
                    it.setForeground(QColor("#B91C1C"))
                    f = it.font(); f.setWeight(QFont.Weight.DemiBold); it.setFont(f)
                elif c_idx == 8:
                    it.setForeground(QColor("#DC2626"))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                self._tbl_low.setItem(r_idx, c_idx, it)

        # Update tab labels with live counts
        self.main_tabs.setTabText(0, f"EV Two-Wheelers ({len(veh_rows)})")
        self.main_tabs.setTabText(1, f"Spares && Accessories ({len(part_rows)})")
        self.main_tabs.setTabText(2, "Movement Audit Log")
        self.main_tabs.setTabText(3, f"Low Stock Queue ({len(low_rows)})")

        self._count_lbl.setText(f"{len(veh_rows)} EV model(s), {len(part_rows)} spare part(s) in warehouse")

        # 3. Refresh Movement Log Tab
        self._refresh_log()

        # Sync active tab reference
        self._on_tab_changed(self.main_tabs.currentIndex())

    def _refresh_log(self):
        f = getattr(self, "_log_filter", None)
        type_str = f.currentText() if f else "All Movements"
        type_map = {
            "IN (Received)": "IN",
            "OUT (Issued)": "OUT",
            "SALE (Sold)": "SALE",
            "ADJUSTMENT": "ADJUSTMENT"
        }
        sql = """SELECT m.created_at, p.name as product_name, m.movement_type,
                        m.qty, m.stock_before, m.stock_after, m.reference, m.notes
                 FROM stock_movements m
                 LEFT JOIN products p ON p.id = m.product_id
                 WHERE 1=1"""
        params = []
        if type_str in type_map:
            sql += " AND m.movement_type = ?"
            params.append(type_map[type_str])
        sql += " ORDER BY m.id DESC LIMIT 300"

        rows = db.fetchall(sql, params)
        self._data_log = rows
        self._tbl_log.setRowCount(len(rows))

        color_map = {
            "IN": "#059669",
            "OUT": "#DC2626",
            "SALE": "#2563EB",
            "ADJUSTMENT": "#D97706"
        }

        for ri, r in enumerate(rows):
            m_type = str(r["movement_type"] or "IN")
            vals = [
                str(r["created_at"] or "")[:16],
                r["product_name"] or "—",
                m_type,
                str(int(r["qty"] or 0)),
                str(int(r["stock_before"] or 0)),
                str(int(r["stock_after"] or 0)),
                r["reference"] or "—",
                r["notes"] or "—"
            ]
            for ci, v in enumerate(vals):
                align = (Qt.AlignmentFlag.AlignCenter if ci in (0, 2, 3, 4, 5)
                         else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                it = QTableWidgetItem(v)
                it.setTextAlignment(align)
                if ci == 2:
                    it.setForeground(QColor(color_map.get(m_type, "#334155")))
                    f = it.font(); f.setWeight(QFont.Weight.Bold); it.setFont(f)
                elif ci == 1:
                    f = it.font(); f.setWeight(QFont.Weight.DemiBold); it.setFont(f)
                self._tbl_log.setItem(ri, ci, it)

    def _export_log_csv(self):
        if not getattr(self, "_data_log", None):
            QMessageBox.information(self, "No Data", "No stock movement records to export.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Stock Movement Audit Log", "", "CSV Files (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=self._data_log[0].keys())
                writer.writeheader()
                writer.writerows(self._data_log)
            QMessageBox.information(self, "Export Successful", f"Stock audit log exported successfully to:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "Export Error", f"Could not export CSV:\n{e}")

    def _selected_row(self):
        idx = self.main_tabs.currentIndex()
        if idx == 0:
            tbl = self._tbl_vehicles
            data = self._data_vehicles
        elif idx == 1:
            tbl = self._tbl_parts
            data = self._data_parts
        elif idx == 3:
            tbl = self._tbl_low
            data = self._data_low
        else:
            tbl = self._tbl_vehicles
            data = self._data_vehicles
        r = tbl.currentRow()
        return data[r] if 0 <= r < len(data) else None

    def _adjust_stock(self):
        prod = self._selected_row()
        if not prod:
            QMessageBox.information(self, "Select Item", "Please select an item from the list to adjust its stock or unit.")
            return
        full = db.fetchone("SELECT * FROM products WHERE id=?", (prod["id"],))
        if QuickAdjustStockDialog(self, dict(full)).exec():
            self._refresh()

    def _stock_in(self):
        sel = self._selected_row()
        pid = sel["id"] if sel else None
        if StockInDialog(self, pid).exec():
            self._refresh()

    def _stock_out(self):
        sel = self._selected_row()
        pid = sel["id"] if sel else None
        if StockOutDialog(self, pid).exec():
            self._refresh()

    def _view_log(self):
        self.main_tabs.setCurrentIndex(2)

    def _add_product(self):
        if ProductDialog(self).exec():
            self._refresh()

    def _edit_product(self):
        prod = self._selected_row()
        if not prod:
            QMessageBox.information(self, "Select Item", "Please select an item from the list to edit.")
            return
        full = db.fetchone("SELECT * FROM products WHERE id=?", (prod["id"],))
        if ProductDialog(self, dict(full)).exec():
            self._refresh()

    def _delete_product(self):
        prod = self._selected_row()
        if not prod:
            QMessageBox.information(self, "Select Item", "Please select an item from the list to delete.")
            return

        can_del, reason = db.can_delete_product(prod["id"])
        if not can_del:
            reply = QMessageBox.question(
                self, "Cannot Delete Product",
                f"{reason}\n\nWould you like to ARCHIVE product '{prod['name']}' instead?\n"
                f"Archiving preserves inventory transaction history while hiding it from active stock lists.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                db.archive_product(prod["id"])
                self._refresh()
                QMessageBox.information(self, "Archived", f"Product '{prod['name']}' has been archived.")
            return

        if QMessageBox.question(
            self, "Delete Product",
            f"Are you sure you want to delete '{prod['name']}'?\n\nThis action cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes:
            db.execute("DELETE FROM products WHERE id=?", (prod["id"],))
            self._refresh()

    def _view_barcode(self):
        prod = self._selected_row()
        if not prod or not prod.get("barcode"):
            QMessageBox.information(self, "No Barcode", "No barcode assigned to this product.")
            return
        bc_path = generate_barcode(prod["barcode"])
        if bc_path and os.path.exists(bc_path):
            if sys.platform == "darwin":
                subprocess.call(["open", bc_path])
            elif sys.platform == "win32":
                os.startfile(bc_path)
            else:
                subprocess.call(["xdg-open", bc_path])
        else:
            QMessageBox.warning(self, "Error", "Could not generate barcode image.")

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()
