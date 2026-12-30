"""
styles.py — Clean, professional enterprise theme for Falcon EV Showroom
"""
import os
import sys

_BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
_CHK_SVG = os.path.join(_BASE_DIR, "assets", "chk_white.svg").replace("\\", "/")
if not os.path.exists(_CHK_SVG):
    _alt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "chk_white.svg").replace("\\", "/")
    if os.path.exists(_alt):
        _CHK_SVG = _alt

APP_STYLE = """
/* ── Global defaults ──────────────────────────────────────────────────────── */
* {
    font-family: "Segoe UI", "Helvetica Neue", Arial;
    outline: none;
}

QMainWindow {
    background-color: #F4F7FB;
}

QDialog {
    background-color: #FFFFFF;
}

QWidget#centralWidget, QWidget#rightPanel, QStackedWidget#pageStack {
    background-color: #F4F7FB;
}

/* ── Sidebar (Dark Emerald Theme) ────────────────────────────────────────── */
QFrame#sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #02261C, stop:0.5 #032A20, stop:1 #011C15);
    border: none;
    border-right: 1px solid rgba(16, 185, 129, 0.15);
}

QFrame#sidebar QLabel#brandTitle {
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 800;
    letter-spacing: 0.8px;
    background: transparent;
}

QFrame#sidebar QLabel#brandSub {
    color: #94A3B8;
    font-size: 9.5px;
    font-weight: 700;
    letter-spacing: 1.2px;
    background: transparent;
}

QPushButton.navBtn, QPushButton#navBtn {
    background-color: transparent;
    color: #CBD5E1;
    border: none;
    border-radius: 8px;
    text-align: left;
    padding: 8px 12px;
    font-size: 13px;
    font-weight: 600;
    margin: 1px 10px;
}

QPushButton.navBtn:hover, QPushButton#navBtn:hover {
    background-color: rgba(255, 255, 255, 0.08);
    color: #FFFFFF;
}

QPushButton.navBtn:checked, QPushButton#navBtn:checked {
    background-color: #046A47;
    color: #FFFFFF;
    font-weight: 700;
}

/* ── Top Header Bar ───────────────────────────────────────────────────────── */
QFrame#topHeader {
    background-color: #FFFFFF;
    border: none;
    border-bottom: 1px solid #E2E8F0;
}

QLabel#headerTitle {
    color: #0F172A;
    font-size: 18px;
    font-weight: 800;
    letter-spacing: -0.3px;
    background: transparent;
}

QLabel#headerClock {
    color: #475569;
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}

/* ── Generic Buttons (Safe Default: High Contrast Dark Text) ─────────────── */
QPushButton {
    background-color: #F1F5F9;
    color: #0F172A;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 600;
    min-height: 22px;
}

QPushButton:hover {
    background-color: #E2E8F0;
    color: #0F172A;
    border-color: #94A3B8;
}

QPushButton:pressed {
    background-color: #CBD5E1;
}

/* Dialog & Message Box Buttons */
QMessageBox {
    background-color: #FFFFFF;
}

QMessageBox QLabel {
    color: #0F172A;
    font-size: 13px;
    font-weight: 500;
}

/* Ensure ALL buttons inside QMessageBox and QDialogButtonBox are clearly visible with high contrast */
QMessageBox QPushButton,
QMessageBox QDialogButtonBox QPushButton,
QDialogButtonBox QPushButton {
    background-color: #059669;
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 700;
    padding: 8px 24px;
    border: 1px solid #047857;
    border-radius: 6px;
    min-width: 80px;
    min-height: 28px;
}

QMessageBox QPushButton:hover,
QMessageBox QDialogButtonBox QPushButton:hover,
QDialogButtonBox QPushButton:hover {
    background-color: #047857;
    color: #FFFFFF;
    border-color: #065F46;
}

QMessageBox QPushButton:pressed,
QMessageBox QDialogButtonBox QPushButton:pressed,
QDialogButtonBox QPushButton:pressed {
    background-color: #065F46;
    color: #FFFFFF;
}

/* Secondary / Cancel / No buttons inside Dialogs */
QMessageBox QPushButton[text="Cancel"],
QMessageBox QPushButton[text="No"],
QMessageBox QPushButton[text="&Cancel"],
QMessageBox QPushButton[text="&No"],
QDialogButtonBox QPushButton[text="Cancel"],
QDialogButtonBox QPushButton[text="&Cancel"],
QDialogButtonBox QPushButton[text="No"],
QDialogButtonBox QPushButton[text="&No"] {
    background-color: #F1F5F9;
    color: #334155;
    border: 1px solid #CBD5E1;
}

QMessageBox QPushButton[text="Cancel"]:hover,
QMessageBox QPushButton[text="No"]:hover,
QMessageBox QPushButton[text="&Cancel"]:hover,
QMessageBox QPushButton[text="&No"]:hover,
QDialogButtonBox QPushButton[text="Cancel"]:hover,
QDialogButtonBox QPushButton[text="&Cancel"]:hover,
QDialogButtonBox QPushButton[text="No"]:hover,
QDialogButtonBox QPushButton[text="&No"]:hover {
    background-color: #E2E8F0;
    color: #0F172A;
    border-color: #94A3B8;
}

/* Secondary Button (Cancel, View, Dismiss) — High Contrast Dark Text */
QPushButton#secondaryBtn, QPushButton.btnSecondary {
    background-color: #F1F5F9;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    font-weight: 600;
    padding: 8px 16px;
}
QPushButton#secondaryBtn:hover, QPushButton.btnSecondary:hover {
    background-color: #E2E8F0;
    border-color: #94A3B8;
    color: #0F172A;
}
QPushButton#secondaryBtn:pressed, QPushButton.btnSecondary:pressed {
    background-color: #CBD5E1;
}

/* Primary Button (Save, Submit, Confirm) — Bold White on Emerald */
QPushButton#primaryBtn, QPushButton#saveBtn, QPushButton.btnPrimary {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #059669;
    font-weight: 700;
    padding: 8px 20px;
    border-radius: 6px;
}
QPushButton#primaryBtn:hover, QPushButton#saveBtn:hover, QPushButton.btnPrimary:hover {
    background-color: #047857;
    border-color: #047857;
}
QPushButton#primaryBtn:pressed, QPushButton#saveBtn:pressed, QPushButton.btnPrimary:pressed {
    background-color: #065F46;
}

/* Action Blue Button (Print, Export, Invoice) */
QPushButton#blueBtn, QPushButton.btnBlue {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #2563EB;
    font-weight: 700;
    padding: 8px 18px;
    border-radius: 6px;
}
QPushButton#blueBtn:hover, QPushButton.btnBlue:hover {
    background-color: #1D4ED8;
    border-color: #1D4ED8;
}

/* Danger Button (Delete, Remove) */
QPushButton#dangerBtn, QPushButton.btnDanger {
    background-color: #FEE2E2;
    color: #DC2626;
    border: 1px solid #FECACA;
    font-weight: 600;
    padding: 8px 16px;
    border-radius: 6px;
}
QPushButton#dangerBtn:hover, QPushButton.btnDanger:hover {
    background-color: #FCA5A5;
    color: #991B1B;
    border-color: #F87171;
}

/* Warning Button (Alerts, Overdue) */
QPushButton#warningBtn, QPushButton.btnWarning {
    background-color: #FEF3C7;
    color: #B45309;
    border: 1px solid #FCD34D;
    font-weight: 600;
    padding: 8px 14px;
    border-radius: 6px;
}
QPushButton#warningBtn:hover, QPushButton.btnWarning:hover {
    background-color: #FDE68A;
}
QPushButton#warningBtn:checked, QPushButton.btnWarning:checked {
    background-color: #DC2626;
    color: #FFFFFF;
    border-color: #DC2626;
}

/* ── Form Inputs ─────────────────────────────────────────────────────────── */
QLineEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {
    background-color: #FFFFFF;
    border: 1.5px solid #CBD5E1;
    border-radius: 6px;
    padding: 7px 12px;
    font-size: 13px;
    color: #0F172A;
    min-height: 22px;
}

QLineEdit:focus, QTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {
    border: 2px solid #059669;
}

QLineEdit::placeholder {
    color: #94A3B8;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    border: 1.5px solid #CBD5E1;
    border-radius: 6px;
    background: #FFFFFF;
    selection-background-color: #D1FAE5;
    selection-color: #065F46;
    padding: 4px;
}

/* ── Checkboxes ───────────────────────────────────────────────────────────── */
QCheckBox {
    background: transparent;
    border: none;
    color: #1E293B;
    font-size: 11.5px;
    spacing: 8px;
}

QCheckBox:focus {
    border: none;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border: 1.5px solid #CBD5E1;
    border-radius: 4px;
    background-color: #FFFFFF;
}

QCheckBox::indicator:hover {
    border: 1.5px solid #059669;
}

QCheckBox::indicator:checked {
    background-color: #059669;
    border: 1.5px solid #059669;
    image: url("__CHK_SVG__");
}

/* ── Group Boxes ──────────────────────────────────────────────────────────── */
QGroupBox {
    font-size: 11px;
    font-weight: 700;
    color: #475569;
    letter-spacing: 0.8px;
    border: 1.5px solid #E2E8F0;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 16px;
    background: #FFFFFF;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
    background: #FFFFFF;
}

/* ── Tables ───────────────────────────────────────────────────────────────── */
QTableWidget {
    background-color: #FFFFFF;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    gridline-color: #F1F5F9;
    selection-background-color: #ECFDF5;
    selection-color: #065F46;
    font-size: 13px;
}

QTableWidget::item {
    padding: 5px 8px;
    border-bottom: 1px solid #F1F5F9;
    color: #334155;
}

QTableWidget::item:selected {
    background-color: #ECFDF5;
    color: #065F46;
    font-weight: 600;
}

QTableWidget QPushButton {
    padding: 0px;
    min-height: 0px;
    min-width: 0px;
}

QHeaderView::section {
    background-color: #F8FAFC;
    color: #475569;
    font-weight: 700;
    font-size: 11px;
    padding: 10px 14px;
    border: none;
    border-bottom: 1px solid #E2E8F0;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}

/* ── Tab widget ───────────────────────────────────────────────────────────── */
QTabWidget::pane {
    border: 1px solid #E2E8F0;
    border-radius: 8px;
    background: #FFFFFF;
    top: -1px;
}

QTabBar::tab {
    background: transparent;
    padding: 10px 22px;
    border: none;
    border-bottom: 2px solid transparent;
    margin-right: 4px;
    color: #64748B;
    font-size: 13px;
    font-weight: 600;
}

QTabBar::tab:selected {
    color: #059669;
    border-bottom: 2px solid #059669;
}

QTabBar::tab:hover {
    color: #0F172A;
    background: #F8FAFC;
}

/* ── Scrollbars ───────────────────────────────────────────────────────────── */
QScrollBar:vertical {
    background: transparent;
    width: 6px;
}
QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 3px;
}
QScrollBar::handle:vertical:hover {
    background: #94A3B8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

/* ── Calendar Popup Widget (Modern SaaS Styling) ─────────────────────────── */
QCalendarWidget {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
}
QCalendarWidget QWidget#qt_calendar_navigationbar {
    background-color: #0B1329;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    min-height: 38px;
}
QCalendarWidget QToolButton {
    color: #F8FAFC;
    background-color: transparent;
    font-size: 12px;
    font-weight: 700;
    border: none;
    border-radius: 4px;
    padding: 4px 8px;
    min-height: 24px;
}
QCalendarWidget QToolButton:hover {
    background-color: #1E293B;
    color: #34D399;
}
QCalendarWidget QSpinBox {
    background-color: #1E293B;
    color: #F8FAFC;
    border: 1px solid #334155;
    border-radius: 4px;
    font-size: 12px;
    font-weight: 600;
}
QCalendarWidget QTableView {
    background-color: #FFFFFF;
    selection-background-color: #059669;
    selection-color: #FFFFFF;
    font-size: 11px;
    color: #1E293B;
    alternate-background-color: #F8FAFC;
}
QCalendarWidget QTableView::item:hover {
    background-color: #D1FAE5;
    color: #065F46;
}
QCalendarWidget QTableView:disabled {
    color: #94A3B8;
}
"""

APP_STYLE = APP_STYLE.replace("__CHK_SVG__", _CHK_SVG)

