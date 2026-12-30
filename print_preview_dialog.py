"""
print_preview_dialog.py — In-App Interactive Document Print Preview Dialog for Falcon EV.
Displays high-resolution rendered invoices, thermal slips, job cards, and financial statements
with direct printing, copy count controls, paper format badges, and live printer selection.
"""

import os
import sys
import shutil
import subprocess
from pathlib import Path
from typing import Optional, List

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QListView, QStyledItemDelegate, QStyle, QSpinBox, QAbstractSpinBox,
    QScrollArea, QFrame, QFileDialog, QMessageBox, QWidget, QSizePolicy
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QPixmap, QImage, QColor, QFont, QPainter, QPalette, QIcon

import icons
import printer_manager
from animations import show_toast


class _PopupComboDelegate(QStyledItemDelegate):
    """Paints QComboBox dropdown rows with explicit dark-on-light contrast and unclipped row height."""
    def sizeHint(self, option, index):
        sz = super().sizeHint(option, index)
        return QSize(max(sz.width() + 16, 120), max(sz.height(), 30))

    def paint(self, painter, option, index):
        painter.save()
        is_active = bool(option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver))
        bg = QColor("#059669") if is_active else QColor("#FFFFFF")
        fg = QColor("#FFFFFF") if is_active else QColor("#0F172A")

        rect = option.rect.adjusted(2, 1, -2, -1)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 4, 4)

        x_left = rect.left() + 8
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            pm = icon.pixmap(16, 16)
            iy = rect.top() + (rect.height() - pm.height()) // 2
            painter.drawPixmap(x_left, iy, pm)
            x_left += pm.width() + 6

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        painter.setPen(fg)
        f = QFont(option.font)
        f.setWeight(QFont.Weight.DemiBold if is_active else QFont.Weight.Medium)
        painter.setFont(f)
        text_rect = rect.adjusted(x_left - rect.left(), 0, -8, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class PrintPreviewDialog(QDialog):
    def __init__(self, parent=None, pdf_path: str = "", title: str = "Print Preview", doc_type: str = "a4", regenerate_callback=None):
        super().__init__(parent)
        self.pdf_path = pdf_path
        self.doc_title = title
        self.doc_type = doc_type.lower()   # "a4" or "thermal"
        self._regenerate_callback = regenerate_callback

        self.current_page = 0
        self.zoom_level = 1.0
        self.page_images: List[str] = []

        self.setWindowTitle(f"Print Preview — {title}")
        self.resize(1280, 840)
        self.setMinimumSize(1060, 620)
        self.setModal(True)
        self.setObjectName("PrintPreviewDialog")
        self.setStyleSheet("""
            QDialog#PrintPreviewDialog {
                background-color: #0F172A;
            }
            QDialog#PrintPreviewDialog QLabel {
                font-family: "Segoe UI", Arial, sans-serif;
            }
            QMessageBox {
                background-color: #FFFFFF;
                min-width: 440px;
            }
            QMessageBox QLabel {
                color: #0F172A;
                font-size: 13px;
                background-color: transparent;
            }
            QMessageBox QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                font-size: 12.5px;
                font-weight: 700;
                padding: 7px 18px;
                border: 1px solid #047857;
                border-radius: 6px;
                min-width: 85px;
            }
            QMessageBox QPushButton:hover {
                background-color: #047857;
            }
            QMessageBox QPushButton[text="Cancel"],
            QMessageBox QPushButton[text="&Cancel"] {
                background-color: #F1F5F9;
                color: #334155;
                border: 1px solid #CBD5E1;
            }
            QMessageBox QPushButton[text="Cancel"]:hover,
            QMessageBox QPushButton[text="&Cancel"]:hover {
                background-color: #E2E8F0;
                color: #0F172A;
            }
        """)

        self._build_ui()
        self._load_document()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        light_arrow_svg = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "assets",
            "chevron_down_light.svg"
        ).replace("\\", "/")

        # ── Top Control Toolbar ───────────────────────────────────────────────
        toolbar = QFrame()
        toolbar.setObjectName("previewToolbar")
        toolbar.setFixedHeight(56)
        toolbar.setStyleSheet(f"""
            QFrame#previewToolbar {{
                background-color: #1E293B;
                border: none;
                border-bottom: 1px solid #334155;
            }}
            QFrame#previewToolbar QLabel {{
                color: #CBD5E1;
                font-size: 11.5px;
                font-weight: 600;
                border: none;
                background: transparent;
            }}
            QFrame#previewToolbar QComboBox {{
                background-color: #0F172A;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 0px 26px 0px 8px;
                min-height: 0px;
                font-size: 12px;
                font-weight: 600;
                color: #F8FAFC;
                combobox-popup: 0;
            }}
            QFrame#previewToolbar QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border-left: 1px solid #334155;
                border-top-right-radius: 5px;
                border-bottom-right-radius: 5px;
                background-color: #1E293B;
            }}
            QFrame#previewToolbar QComboBox::drop-down:hover {{
                background-color: #334155;
            }}
            QFrame#previewToolbar QComboBox::down-arrow {{
                image: url("{light_arrow_svg}");
                width: 10px;
                height: 10px;
            }}
            QFrame#previewToolbar QComboBox QAbstractItemView {{
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                selection-background-color: #059669;
                selection-color: #FFFFFF;
                outline: none;
                padding: 4px;
            }}
            QFrame#previewToolbar QSpinBox {{
                background-color: #0F172A;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 0px;
                min-height: 0px;
                font-size: 12px;
                font-weight: 700;
                color: #F8FAFC;
            }}
            QFrame#previewToolbar QSpinBox::up-button,
            QFrame#previewToolbar QSpinBox::down-button {{
                subcontrol-origin: border;
                width: 0px;
                height: 0px;
                border: none;
            }}
            QFrame#previewToolbar QSpinBox QLineEdit {{
                background: transparent;
                border: none;
                padding: 0px;
                min-height: 0px;
                color: #F8FAFC;
                font-size: 12px;
                font-weight: 700;
                selection-background-color: #059669;
                selection-color: #FFFFFF;
            }}
            QFrame#previewToolbar QComboBox:focus, QFrame#previewToolbar QSpinBox:focus {{
                border: 1.5px solid #10B981;
            }}
            QFrame#previewToolbar QPushButton {{
                background-color: #334155;
                color: #F8FAFC;
                border: 1px solid #475569;
                border-radius: 6px;
                padding: 0px 10px;
                min-height: 0px;
                font-size: 11.5px;
                font-weight: 600;
            }}
            QFrame#previewToolbar QPushButton:hover {{
                background-color: #475569;
                color: #FFFFFF;
            }}
            QFrame#previewToolbar QPushButton[compact="true"] {{
                padding: 0px;
                font-size: 14px;
                font-weight: 700;
            }}
        """)
        tb_lay = QHBoxLayout(toolbar)
        tb_lay.setContentsMargins(12, 8, 12, 8)
        tb_lay.setSpacing(6)

        # 1. Document Format Pill Badge
        self.badge_lbl = QLabel()
        self.badge_lbl.setFixedHeight(28)
        self._update_format_badge()
        tb_lay.addWidget(self.badge_lbl)

        # Separator line
        sep1 = QFrame()
        sep1.setFixedSize(1, 22)
        sep1.setStyleSheet("background-color: #334155; border: none;")
        tb_lay.addWidget(sep1)

        # 2. Target Printer Selector
        tb_lay.addWidget(QLabel("Printer:"))
        self.printer_combo = QComboBox()
        self.printer_combo.setFixedWidth(185)
        self.printer_combo.setFixedHeight(28)
        self.printer_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_combo_popup(self.printer_combo)
        self._populate_printers()
        tb_lay.addWidget(self.printer_combo)

        # 3. Copies Selector (Default 1, easily incremented via +/- buttons or spinbox)
        tb_lay.addWidget(QLabel("Copies:"))
        copies_box = QHBoxLayout()
        copies_box.setSpacing(3)

        btn_c_minus = QPushButton("−")
        btn_c_minus.setProperty("compact", True)
        btn_c_minus.setFixedSize(26, 28)
        btn_c_minus.setToolTip("Decrease copy count")
        btn_c_minus.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_c_minus.clicked.connect(self._decrement_copies)
        copies_box.addWidget(btn_c_minus)

        self.copies_spin = QSpinBox()
        self.copies_spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.copies_spin.setRange(1, 99)
        pset = printer_manager.get_printer_settings()
        self.copies_spin.setValue(int(pset.get("printer_default_copies") or 1))
        self.copies_spin.setFixedWidth(40)
        self.copies_spin.setFixedHeight(28)
        self.copies_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if self.copies_spin.lineEdit():
            self.copies_spin.lineEdit().setStyleSheet(
                "color: #F8FAFC; background: transparent; border: none; padding: 0px; min-height: 0px; font-weight: 700;"
            )
        self.copies_spin.valueChanged.connect(self._update_print_btn_text)
        copies_box.addWidget(self.copies_spin)

        btn_c_plus = QPushButton("+")
        btn_c_plus.setProperty("compact", True)
        btn_c_plus.setFixedSize(26, 28)
        btn_c_plus.setToolTip("Increase copy count")
        btn_c_plus.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_c_plus.clicked.connect(self._increment_copies)
        copies_box.addWidget(btn_c_plus)

        tb_lay.addLayout(copies_box)

        # 4. Portrait / Landscape Orientation Selector for A4 Documents
        self.sep_orient = QFrame()
        self.sep_orient.setFixedSize(1, 22)
        self.sep_orient.setStyleSheet("background-color: #334155; border: none;")
        tb_lay.addWidget(self.sep_orient)

        self.orient_container = QWidget()
        self.orient_container.setStyleSheet("background: transparent; border: none;")
        orient_lay = QHBoxLayout(self.orient_container)
        orient_lay.setContentsMargins(0, 0, 0, 0)
        orient_lay.setSpacing(6)
        orient_lay.addWidget(QLabel("Orientation:"))

        self.orient_combo = QComboBox()
        self.orient_combo.addItems(["Portrait", "Landscape"])
        self.orient_combo.setFixedHeight(28)
        self.orient_combo.setFixedWidth(104)
        self.orient_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._style_combo_popup(self.orient_combo)
        cur_orient = pset.get("printer_a4_orientation", "Portrait")
        self.orient_combo.setCurrentIndex(1 if "landscape" in cur_orient.lower() else 0)
        self.orient_combo.currentIndexChanged.connect(self._on_orientation_changed)
        orient_lay.addWidget(self.orient_combo)
        tb_lay.addWidget(self.orient_container)

        if self.doc_type == "thermal":
            self.sep_orient.hide()
            self.orient_container.hide()

        # Separator line
        sep2 = QFrame()
        sep2.setFixedSize(1, 22)
        sep2.setStyleSheet("background-color: #334155; border: none;")
        tb_lay.addWidget(sep2)

        # 4. Zoom Controls
        zoom_box = QHBoxLayout()
        zoom_box.setSpacing(3)

        btn_zoom_out = QPushButton("−")
        btn_zoom_out.setProperty("compact", True)
        btn_zoom_out.setFixedSize(26, 28)
        btn_zoom_out.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_zoom_out.clicked.connect(self._zoom_out)
        zoom_box.addWidget(btn_zoom_out)

        self.zoom_lbl = QLabel("100%")
        self.zoom_lbl.setFixedWidth(38)
        self.zoom_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom_box.addWidget(self.zoom_lbl)

        btn_zoom_in = QPushButton("+")
        btn_zoom_in.setProperty("compact", True)
        btn_zoom_in.setFixedSize(26, 28)
        btn_zoom_in.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_zoom_in.clicked.connect(self._zoom_in)
        zoom_box.addWidget(btn_zoom_in)

        btn_fit_width = QPushButton("Fit")
        btn_fit_width.setFixedSize(40, 28)
        btn_fit_width.setStyleSheet("padding: 0px 6px; min-height: 0px;")
        btn_fit_width.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_fit_width.clicked.connect(self._fit_width)
        zoom_box.addWidget(btn_fit_width)

        tb_lay.addLayout(zoom_box)

        # 5. Page Navigation (if multi-page)
        self.nav_widget = QWidget()
        self.nav_widget.setStyleSheet("background: transparent; border: none;")
        nav_lay = QHBoxLayout(self.nav_widget)
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(3)

        self.btn_prev = QPushButton("◀")
        self.btn_prev.setProperty("compact", True)
        self.btn_prev.setFixedSize(26, 28)
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.clicked.connect(self._prev_page)
        nav_lay.addWidget(self.btn_prev)

        self.page_lbl = QLabel("1 / 1")
        self.page_lbl.setFixedWidth(44)
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav_lay.addWidget(self.page_lbl)

        self.btn_next = QPushButton("▶")
        self.btn_next.setProperty("compact", True)
        self.btn_next.setFixedSize(26, 28)
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.clicked.connect(self._next_page)
        nav_lay.addWidget(self.btn_next)

        tb_lay.addWidget(self.nav_widget)
        tb_lay.addStretch()

        # 6. Printer Hardware Settings Quick Action
        btn_settings = QPushButton(" Settings")
        btn_settings.setIcon(icons.get_icon("settings", "#CBD5E1", "#FFFFFF", 14))
        btn_settings.setFixedHeight(30)
        btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_settings.setToolTip("Configure thermal roll width, A4 margins, or default printers")
        btn_settings.clicked.connect(self._open_printer_settings)
        btn_settings.setMinimumWidth(btn_settings.sizeHint().width())
        tb_lay.addWidget(btn_settings)

        # 7. Save PDF Button
        btn_save = QPushButton(" Save PDF")
        btn_save.setIcon(icons.get_icon("save", "#CBD5E1", "#FFFFFF", 14))
        btn_save.setFixedHeight(30)
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._save_pdf_as)
        btn_save.setMinimumWidth(btn_save.sizeHint().width())
        tb_lay.addWidget(btn_save)

        # 8. Main Print Now Button
        self.print_btn = QPushButton(" Print Now (1 Copy)")
        self.print_btn.setIcon(icons.get_icon("printer", "#FFFFFF", "#FFFFFF", 15))
        self.print_btn.setFixedHeight(32)
        self.print_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.print_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-weight: 700;
                font-size: 12px;
                padding: 0 14px;
                min-height: 0px;
            }
            QPushButton:hover {
                background-color: #047857;
            }
        """)
        self.print_btn.clicked.connect(self._execute_print)
        self._update_print_btn_text()
        tb_lay.addWidget(self.print_btn)

        root.addWidget(toolbar)

        # ── Center Preview Scroll Area ────────────────────────────────────────
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("""
            QScrollArea {
                background-color: #0F172A;
                border: none;
            }
            QScrollBar:vertical, QScrollBar:horizontal {
                background: #1E293B;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
                background: #475569;
                border-radius: 4px;
            }
        """)

        # Container inside scroll
        self.canvas = QWidget()
        self.canvas.setStyleSheet("background-color: #0F172A;")
        self.canvas_lay = QVBoxLayout(self.canvas)
        self.canvas_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas_lay.setContentsMargins(40, 24, 40, 36)

        # Paper Container Frame (White page with subtle drop shadow)
        self.paper_frame = QFrame()
        self.paper_frame.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border-radius: 4px;
                border: 1px solid #475569;
            }
        """)
        pfl = QVBoxLayout(self.paper_frame)
        pfl.setContentsMargins(0, 0, 0, 0)
        pfl.setSpacing(0)

        self.img_lbl = QLabel()
        self.img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_lbl.setStyleSheet("background-color: #FFFFFF; border: none;")
        pfl.addWidget(self.img_lbl)

        self.canvas_lay.addWidget(self.paper_frame)
        self.scroll.setWidget(self.canvas)
        root.addWidget(self.scroll, 1)

    def _style_combo_popup(self, combo: QComboBox):
        """Use a QListView + custom item delegate so popup rows never render white-on-white on macOS."""
        view = QListView(combo)
        view.setUniformItemSizes(True)
        view.setSpacing(1)
        pal = view.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Window, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#059669"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        view.setPalette(pal)
        view.setStyleSheet("""
            QListView {
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1px solid #CBD5E1;
                outline: none;
                padding: 3px;
            }
        """)
        combo.setView(view)
        combo.setItemDelegate(_PopupComboDelegate(combo))

    def _update_format_badge(self):
        pset = printer_manager.get_printer_settings()
        if self.doc_type == "thermal":
            w = pset.get("printer_thermal_width_mm", "80")
            self.badge_lbl.setText(f"THERMAL ({int(float(w))}mm)")
            self.badge_lbl.setStyleSheet("""
                background-color: #064E3B; color: #34D399; border: 1px solid #059669;
                border-radius: 14px; padding: 2px 10px; font-size: 11px; font-weight: 700;
            """)
        else:
            sz = pset.get("printer_a4_size", "A4")
            orient = pset.get("printer_a4_orientation", "Portrait")
            self.badge_lbl.setText(f"{sz.upper()} ({orient.upper()})")
            self.badge_lbl.setStyleSheet("""
                background-color: #1E3A8A; color: #93C5FD; border: 1px solid #2563EB;
                border-radius: 14px; padding: 2px 10px; font-size: 11px; font-weight: 700;
            """)

    def _increment_copies(self):
        self.copies_spin.setValue(self.copies_spin.value() + 1)

    def _decrement_copies(self):
        self.copies_spin.setValue(max(1, self.copies_spin.value() - 1))

    def _on_orientation_changed(self, idx):
        new_orient = "Landscape" if idx == 1 else "Portrait"
        printer_manager.save_printer_settings({"printer_a4_orientation": new_orient})
        self._update_format_badge()
        if hasattr(self, "_regenerate_callback") and callable(self._regenerate_callback):
            try:
                new_pdf = self._regenerate_callback(new_orient)
                if new_pdf and os.path.exists(new_pdf):
                    self.pdf_path = new_pdf
                    self._load_document()
                    show_toast(self, "Orientation Changed", f"Page layout re-rendered in {new_orient}", "check_circle")
            except Exception as e:
                print("Could not dynamically re-render PDF:", e)
        else:
            show_toast(self, "Orientation Saved", f"Page layout set to {new_orient} for printing.", "check_circle")

    def _populate_printers(self):
        self.printer_combo.clear()
        printers = printer_manager.get_available_printers()
        def_p = printer_manager.get_default_printer_name(self.doc_type)

        if not printers:
            self.printer_combo.addItem("Direct Print / Spooler", "")
        else:
            self.printer_combo.addItem(f"Default ({def_p or 'OS'})", "")
            for p in printers:
                p_disp = p if len(p) <= 20 else p[:18] + "…"
                self.printer_combo.addItem(icons.get_icon("printer", "#059669"), p_disp, p)

        self.printer_combo.addItem(icons.get_icon("save", "#059669"), "Save PDF File...", "__SAVE_PDF__")

        # Select configured printer if in list
        if def_p:
            idx = self.printer_combo.findData(def_p)
            if idx >= 0:
                self.printer_combo.setCurrentIndex(idx)

    def _update_print_btn_text(self):
        copies = self.copies_spin.value()
        c_text = f"{copies} Copy" if copies == 1 else f"{copies} Copies"
        self.print_btn.setText(f"  Print Now ({c_text})")
        self.print_btn.setMinimumWidth(self.print_btn.sizeHint().width())

    def _load_document(self):
        if not self.pdf_path or not os.path.exists(self.pdf_path):
            self.img_lbl.setText("No PDF document available to preview.")
            self.img_lbl.setStyleSheet("color: #94A3B8; font-size: 14px; padding: 40px;")
            return

        self.page_images = printer_manager.render_pdf_to_images(self.pdf_path)
        self.current_page = 0
        self.nav_widget.setVisible(len(self.page_images) > 1)

        # Realistic initial display scale based on document format
        if self.doc_type == "thermal":
            self.zoom_level = 0.52
        else:
            self.zoom_level = 0.62

        self._render_current_page()

    def _render_current_page(self):
        if not self.page_images:
            self.img_lbl.setText(
                "Preview image unavailable — click 'Save PDF' to open externally or 'Print Now' to print."
            )
            self.img_lbl.setStyleSheet("color: #64748B; font-size: 13px; padding: 36px;")
            self.paper_frame.setFixedSize(480, 160)
            return

        idx = max(0, min(self.current_page, len(self.page_images) - 1))
        img_file = self.page_images[idx]

        pix = QPixmap(img_file)
        if pix.isNull():
            return

        orig_w = pix.width()
        orig_h = pix.height()

        target_w = int(orig_w * self.zoom_level)
        target_h = int(orig_h * self.zoom_level)

        scaled = pix.scaled(
            target_w, target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )

        self.img_lbl.setPixmap(scaled)
        self.paper_frame.setFixedSize(scaled.width(), scaled.height())
        self.zoom_lbl.setText(f"{int(self.zoom_level * 100)}%")

        total = len(self.page_images)
        self.page_lbl.setText(f"{idx + 1} / {total}")
        self.btn_prev.setEnabled(idx > 0)
        self.btn_next.setEnabled(idx < total - 1)

    def _zoom_in(self):
        self.zoom_level = min(2.5, self.zoom_level + 0.15)
        self._render_current_page()

    def _zoom_out(self):
        self.zoom_level = max(0.3, self.zoom_level - 0.15)
        self._render_current_page()

    def _fit_width(self):
        if not self.page_images:
            return
        pix = QPixmap(self.page_images[self.current_page])
        if pix.isNull():
            return
        scroll_w = self.scroll.viewport().width() - 80
        if self.doc_type == "thermal":
            # For thermal, cap fit width to reasonable preview scale
            scroll_w = min(scroll_w, 480)
        if pix.width() > 0:
            self.zoom_level = max(0.3, min(2.0, scroll_w / pix.width()))
            self._render_current_page()

    def _prev_page(self):
        if self.current_page > 0:
            self.current_page -= 1
            self._render_current_page()

    def _next_page(self):
        if self.current_page < len(self.page_images) - 1:
            self.current_page += 1
            self._render_current_page()

    def _open_printer_settings(self):
        dlg = printer_manager.PrinterSettingsDialog(self)
        if dlg.exec():
            self._populate_printers()
            self._update_format_badge()
            self._update_print_btn_text()

    def _save_pdf_as(self):
        if not self.pdf_path or not os.path.exists(self.pdf_path):
            return
        suggested = os.path.basename(self.pdf_path)
        dest, _ = QFileDialog.getSaveFileName(self, "Save Document as PDF", suggested, "PDF Files (*.pdf)")
        if dest:
            try:
                shutil.copy2(self.pdf_path, dest)
                show_toast(self, "PDF Saved", f"Saved to {os.path.basename(dest)}", "check_circle")
                QMessageBox.information(self, "Saved", f"Document PDF successfully saved to:\n{dest}")
            except Exception as e:
                QMessageBox.warning(self, "Save Error", f"Could not save PDF file:\n{e}")

    def _execute_print(self):
        selected_target = self.printer_combo.currentData()
        copies = self.copies_spin.value()

        # If user picked "Save PDF"
        if selected_target == "__SAVE_PDF__":
            self._save_pdf_as()
            return

        # Attempt direct physical print
        success, message = printer_manager.print_pdf_direct(
            pdf_path=self.pdf_path,
            printer_name=selected_target if selected_target else None,
            copies=copies
        )

        target_name = self.printer_combo.currentText()
        if success:
            show_toast(self, "Print Sent", f"{copies} copy/copies dispatched to {target_name}", "printer")
            QMessageBox.information(
                self, "Print Job Dispatched",
                f"Successfully sent {copies} copy/copies of '{self.doc_title}' to:\n\n"
                f"Printer: {target_name}\n\n"
                f"Status: {message}"
            )
            self.accept()
        else:
            # Physical printer not detected / OS returned error
            box = QMessageBox(self)
            box.setWindowTitle("Printer Status — Falcon EV")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText("<b>No Physical Printer Connected</b>")
            box.setInformativeText(
                f"Falcon EV could not communicate with a physical printer.\n"
                f"(Status: {message})\n\n"
                "Would you like to save this document as a PDF to file or open it in your system viewer?"
            )
            box.setStyleSheet("""
                QMessageBox {
                    background-color: #FFFFFF;
                }
                QMessageBox QLabel {
                    color: #0F172A;
                    font-size: 13px;
                    background: transparent;
                }
                QMessageBox QPushButton {
                    background-color: #059669;
                    color: #FFFFFF;
                    font-size: 12.5px;
                    font-weight: 700;
                    padding: 7px 18px;
                    border: 1px solid #047857;
                    border-radius: 6px;
                    min-width: 90px;
                }
                QMessageBox QPushButton:hover {
                    background-color: #047857;
                }
                QMessageBox QPushButton[text="Cancel"],
                QMessageBox QPushButton[text="&Cancel"] {
                    background-color: #F1F5F9;
                    color: #334155;
                    border: 1px solid #CBD5E1;
                }
                QMessageBox QPushButton[text="Cancel"]:hover,
                QMessageBox QPushButton[text="&Cancel"]:hover {
                    background-color: #E2E8F0;
                    color: #0F172A;
                }
            """)
            btn_save = box.addButton("Save PDF", QMessageBox.ButtonRole.AcceptRole)
            btn_open = box.addButton("Open in Viewer", QMessageBox.ButtonRole.ActionRole)
            btn_cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_save)
            box.exec()

            clicked = box.clickedButton()
            if clicked == btn_save:
                self._save_pdf_as()
            elif clicked == btn_open:
                if sys.platform == "darwin":
                    subprocess.call(["open", self.pdf_path])
                elif sys.platform == "win32":
                    os.startfile(self.pdf_path)
                else:
                    subprocess.call(["xdg-open", self.pdf_path])


def show_print_preview(parent, pdf_path: str, title: str = "Document Preview", doc_type: str = "a4", regenerate_callback=None) -> bool:
    """
    Authoritative print entry point across the application.
    Checks user workflow preferences (Preview first vs Direct).
    """
    if not pdf_path or not os.path.exists(pdf_path):
        QMessageBox.warning(parent, "Document Error", "Could not locate generated PDF document.")
        return False

    pset = printer_manager.get_printer_settings()
    flow = pset.get("printer_flow", "preview")

    if flow == "direct":
        # Direct print without preview
        copies = int(pset.get("printer_default_copies") or 1)
        printer_name = printer_manager.get_default_printer_name(doc_type)
        ok, msg = printer_manager.print_pdf_direct(pdf_path, printer_name, copies)
        if ok:
            show_toast(parent, "Print Sent", f"Printed {copies} copies directly.", "printer")
            return True

    # Default: Show interactive in-app preview dialog
    dlg = PrintPreviewDialog(parent, pdf_path=pdf_path, title=title, doc_type=doc_type, regenerate_callback=regenerate_callback)
    return dlg.exec() == QDialog.DialogCode.Accepted
