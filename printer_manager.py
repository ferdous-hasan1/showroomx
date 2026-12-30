"""
printer_manager.py — Hardware Printing & Paper Configuration System for Falcon EV Showroom.
Supports direct printing and configuration for Thermal Roll (80mm, 58mm, Custom) and A4 / Letter.
"""

import os
import sys
import shutil
import tempfile
import subprocess
import warnings
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Tuple, Dict, Any

warnings.filterwarnings('ignore', category=DeprecationWarning, module='PyPDF2')

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QRadioButton,
    QButtonGroup, QTabWidget, QWidget, QFrame, QFormLayout,
    QMessageBox, QScrollArea
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QColor, QPixmap, QPainter, QPageLayout
from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo

import database as db
import icons
import icons
from animations import show_toast


# ── Default Printer Settings ──────────────────────────────────────────────────

DEFAULT_PRINTER_SETTINGS = {
    # Thermal Slip Printer
    "printer_thermal_name": "",                  # System default or specific device
    "printer_thermal_preset": "80mm",            # "80mm", "58mm", "Custom"
    "printer_thermal_width_mm": "80",            # 40 to 120 mm
    "printer_thermal_height_mode": "auto",       # "auto" (continuous roll) or "fixed"
    "printer_thermal_custom_height_mm": "200",   # mm if fixed height
    "printer_thermal_margin_left_mm": "3",
    "printer_thermal_margin_right_mm": "3",
    "printer_thermal_margin_top_mm": "4",
    "printer_thermal_margin_bottom_mm": "4",
    "printer_thermal_font_scale": "100",         # 85, 100, 115 (%)
    "printer_thermal_show_logo": "1",            # 1 = show, 0 = hide
    "printer_thermal_show_barcode": "1",         # 1 = show, 0 = hide
    "printer_thermal_auto_cut": "1",             # 1 = send cut, 0 = no cut

    # A4 Document Printer
    "printer_a4_name": "",                       # System default or specific device
    "printer_a4_template": "classic_emerald",    # "classic_emerald", "modern_sapphire", "prestige_gold"
    "printer_a4_size": "A4",                     # "A4", "Letter", "Legal"
    "printer_a4_orientation": "Portrait",        # "Portrait", "Landscape"
    "printer_a4_margin_mm": "10",                # 5 to 25 mm
    "printer_a4_color_mode": "Color",            # "Color", "Monochrome"

    # General Workflow
    "printer_default_copies": "1",               # 1 to 10
    "printer_flow": "preview",                   # "preview" or "direct"
}


def get_printer_settings() -> Dict[str, str]:
    """Retrieves all persistent printer settings, falling back to defaults."""
    cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
    settings = dict(DEFAULT_PRINTER_SETTINGS)
    for k in DEFAULT_PRINTER_SETTINGS:
        if k in cfg and cfg[k] is not None:
            settings[k] = str(cfg[k])
    if "invoice_a4_template" in cfg and not cfg.get("printer_a4_template"):
        settings["printer_a4_template"] = str(cfg["invoice_a4_template"])
    return settings


def save_printer_settings(new_settings: Dict[str, Any]):
    """Persists printer settings into company_settings."""
    if hasattr(db, "save_company_settings"):
        clean = {k: str(v) for k, v in new_settings.items()}
        db.save_company_settings(clean)


def get_available_printers() -> List[str]:
    """Returns detected system printer names across macOS, Windows, and Linux."""
    try:
        printers = list(QPrinterInfo.availablePrinterNames())
    except Exception:
        printers = []

    if not printers and (sys.platform == "darwin" or sys.platform.startswith("linux")):
        try:
            res = subprocess.run(["lpstat", "-a"], capture_output=True, text=True, timeout=2)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    parts = line.split()
                    if parts:
                        printers.append(parts[0])
        except Exception:
            pass
    return sorted(list(set(printers)))


def get_default_printer_name(printer_type: str = "a4") -> str:
    """Returns configured printer for document type, or the OS default."""
    pset = get_printer_settings()
    configured = pset.get(f"printer_{printer_type}_name", "").strip()
    if configured:
        return configured
    try:
        return QPrinterInfo.defaultPrinterName() or ""
    except Exception:
        return ""


def print_pdf_direct(pdf_path: str, printer_name: Optional[str] = None, copies: int = 1,
                     page_size: str = "A4", orientation: str = "Portrait") -> Tuple[bool, str]:
    """
    Submits a print job directly to a physical printer with the requested copy count.
    Works natively on macOS / Linux (CUPS) and Windows.
    """
    if not os.path.exists(pdf_path):
        return False, f"File does not exist: {pdf_path}"

    copies = max(1, int(copies or 1))

    # macOS and Linux direct printing via CUPS (lp / lpr)
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        cmd = ["lp"]
        if printer_name and str(printer_name).strip() and not str(printer_name).startswith("System Default"):
            cmd += ["-d", str(printer_name).strip()]
        if copies > 1:
            cmd += ["-n", str(copies)]
        cmd.append(pdf_path)

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
            if res.returncode == 0:
                job_info = res.stdout.strip()
                return True, f"Print job queued successfully ({job_info or f'{copies} copy/copies'})."
            else:
                err_msg = res.stderr.strip() or res.stdout.strip()
                return False, err_msg or "Printer returned error."
        except Exception as e:
            return False, f"Print execution failed: {e}"

    # Windows direct printing via Qt Spooler (rendered high-DPI pages) or OS Print verb
    elif sys.platform == "win32":
        try:
            page_imgs = render_pdf_to_images(pdf_path)
            if page_imgs:
                target_info = None
                p_clean = str(printer_name or "").strip()
                if p_clean and not p_clean.startswith("System Default"):
                    for info in QPrinterInfo.availablePrinters():
                        if info.printerName().lower() == p_clean.lower():
                            target_info = info
                            break
                if target_info is None:
                    target_info = QPrinterInfo.defaultPrinter()
                if not target_info.isNull():
                    printer = QPrinter(target_info, QPrinter.PrinterMode.HighResolution)
                    printer.setCopyCount(copies)
                    if str(orientation).lower().startswith("land"):
                        printer.setPageOrientation(QPageLayout.Orientation.Landscape)
                    else:
                        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
                    painter = QPainter(printer)
                    if painter.isActive():
                        rect = painter.viewport()
                        for i, img_p in enumerate(page_imgs):
                            if i > 0:
                                printer.newPage()
                            pix = QPixmap(img_p)
                            if not pix.isNull():
                                scaled = pix.scaled(
                                    rect.size(),
                                    Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation,
                                )
                                x = rect.x() + (rect.width() - scaled.width()) // 2
                                y = rect.y() + (rect.height() - scaled.height()) // 2
                                painter.drawPixmap(x, y, scaled)
                        painter.end()
                        return True, f"Dispatched {copies} copy/copies to Windows printer ({target_info.printerName()})."
        except Exception:
            pass
        try:
            no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            ps_safe = pdf_path.replace("'", "''")
            if printer_name and str(printer_name).strip() and not str(printer_name).startswith("System Default"):
                prn_safe = str(printer_name).strip().replace("'", "''")
                ps_cmd = f"Start-Process -FilePath '{ps_safe}' -Verb PrintTo -ArgumentList '{prn_safe}'"
            else:
                ps_cmd = f"Start-Process -FilePath '{ps_safe}' -Verb Print"
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True, text=True, timeout=15, creationflags=no_win,
            )
            return True, f"Dispatched {copies} copy/copies to Windows print spooler."
        except Exception as e:
            return False, f"Windows print failed: {e}"

    return False, "Operating system not supported for direct printing."


def render_pdf_to_images(pdf_path: str) -> List[str]:
    """
    Renders PDF pages into high-resolution PNG image files for the preview modal.
    Returns a list of image file paths: [page1.png, page2.png, ...]
    """
    if not os.path.exists(pdf_path):
        return []

    cache_dir = os.path.join(tempfile.gettempdir(), "falcon_pdf_previews")
    os.makedirs(cache_dir, exist_ok=True)
    base_name = os.path.splitext(os.path.basename(pdf_path))[0]
    mtime = int(os.path.getmtime(pdf_path))

    # Determine page count using PyPDF2
    num_pages = 1
    reader = None
    try:
        import PyPDF2
        reader = PyPDF2.PdfReader(pdf_path)
        num_pages = len(reader.pages)
    except Exception:
        pass

    # Windows 10/11 built-in WinRT PDF renderer (zero external dependencies)
    if sys.platform == "win32":
        try:
            target_names = [f"{base_name}_{mtime}_p{i}.png" for i in range(max(1, num_pages))]
            if all(os.path.exists(os.path.join(cache_dir, tn)) and os.path.getsize(os.path.join(cache_dir, tn)) > 1000 for tn in target_names):
                return [os.path.join(cache_dir, tn) for tn in target_names]

            pdf_esc = os.path.abspath(pdf_path).replace("'", "''")
            dir_esc = os.path.abspath(cache_dir).replace("'", "''")
            pfx_esc = f"{base_name}_{mtime}_p".replace("'", "''")
            ps_script = f"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
[Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{pdf_esc}')) ([Windows.Storage.StorageFile])
$pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
$opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
for ($i = 0; $i -lt $pdf.PageCount; $i++) {{
    $page = $pdf.GetPage($i)
    $opts.DestinationWidth = [uint32]([Math]::Max(800, $page.Size.Width * 2.0))
    $outFile = Join-Path '{dir_esc}' ('{pfx_esc}' + $i + '.png')
    $fs = [System.IO.File]::Open($outFile, [System.IO.FileMode]::Create)
    $ras = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
    $t = $page.RenderToStreamAsync($ras, $opts)
    $t.AsTask().Wait(-1) | Out-Null
    $ras.Dispose()
    $fs.Dispose()
    $page.Dispose()
}}
"""
            no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                capture_output=True, text=True, timeout=20, creationflags=no_win,
            )
            win_imgs = sorted(
                [
                    os.path.join(cache_dir, fn)
                    for fn in os.listdir(cache_dir)
                    if fn.startswith(f"{base_name}_{mtime}_p") and fn.endswith(".png")
                ],
                key=lambda p: int(os.path.splitext(p)[0].rsplit("_p", 1)[-1]),
            )
            if win_imgs:
                return win_imgs
        except Exception:
            pass

    image_paths = []

    for idx in range(num_pages):
        page_img_path = os.path.join(cache_dir, f"{base_name}_{mtime}_p{idx}.png")
        if os.path.exists(page_img_path) and os.path.getsize(page_img_path) > 1000:
            image_paths.append(page_img_path)
            continue

        # Extract single page if multi-page document
        src_pdf = pdf_path
        if reader and num_pages > 1:
            try:
                import PyPDF2
                writer = PyPDF2.PdfWriter()
                writer.add_page(reader.pages[idx])
                temp_single = os.path.join(cache_dir, f"{base_name}_{mtime}_single_{idx}.pdf")
                with open(temp_single, "wb") as f:
                    writer.write(f)
                src_pdf = temp_single
            except Exception:
                src_pdf = pdf_path

        rendered = False

        # Method 1: qlmanage (macOS QuickLook high-def Quartz renderer)
        if sys.platform == "darwin" and shutil.which("qlmanage"):
            try:
                subprocess.run(
                    ["qlmanage", "-t", "-s", "1400", "-o", cache_dir, src_pdf],
                    capture_output=True, timeout=6
                )
                ql_out = os.path.join(cache_dir, os.path.basename(src_pdf) + ".png")
                if os.path.exists(ql_out):
                    if ql_out != page_img_path:
                        shutil.move(ql_out, page_img_path)
                    rendered = True
            except Exception:
                rendered = False

        # Method 2: sips (macOS built-in command-line image tool)
        if not rendered and sys.platform == "darwin" and shutil.which("sips"):
            try:
                subprocess.run(
                    ["sips", "-s", "format", "png", src_pdf, "--out", page_img_path],
                    capture_output=True, timeout=6
                )
                if os.path.exists(page_img_path) and os.path.getsize(page_img_path) > 1000:
                    rendered = True
            except Exception:
                rendered = False

        # Method 3: pdftoppm (Linux / Poppler if available)
        if not rendered and shutil.which("pdftoppm"):
            try:
                prefix = os.path.join(cache_dir, f"ppm_{base_name}_{idx}")
                subprocess.run(
                    ["pdftoppm", "-png", "-r", "150", "-f", "1", "-l", "1", src_pdf, prefix],
                    capture_output=True, timeout=6
                )
                cand = prefix + "-1.png"
                if os.path.exists(cand):
                    shutil.move(cand, page_img_path)
                    rendered = True
            except Exception:
                rendered = False

        if os.path.exists(page_img_path) and os.path.getsize(page_img_path) > 500:
            image_paths.append(page_img_path)

    return image_paths


def generate_sample_thermal_slip() -> str:
    """Generates a test thermal receipt to verify hardware settings."""
    import pdf_invoice
    test_inv = {
        "id": 0,
        "invoice_no": "TEST-THERMAL-01",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "payment_method": "Cash",
        "subtotal": 1850.0,
        "discount": 150.0,
        "tax_amount": 306.0,
        "total": 2006.0,
        "paid_amount": 2006.0,
        "status": "Paid",
    }
    test_cust = {
        "name": "Walk-in Counter Customer",
        "phone": "+91 98765 00000",
        "email": "customer@example.com"
    }
    test_items = [
        {"product_name": "Front Brake Disc Assembly", "qty": 1, "unit_price": 1200.0, "total": 1200.0},
        {"product_name": "Brake Fluid DOT 4 (250ml)", "qty": 1, "unit_price": 250.0, "total": 250.0},
        {"product_name": "Showroom Fitting Labour", "qty": 1, "unit_price": 400.0, "total": 400.0},
    ]
    return pdf_invoice.generate_thermal_receipt(test_inv, test_cust, test_items)


def generate_sample_a4_invoice(template: Optional[str] = None) -> str:
    """Generates a sample A4 GST Tax Invoice to verify full-page printer settings and design templates."""
    import pdf_invoice
    test_inv = {
        "id": 0,
        "invoice_no": "TEST-A4-01",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "payment_method": "UPI",
        "subtotal": 85000.0,
        "discount": 2000.0,
        "tax_rate": 5.0,
        "tax_amount": 4150.0,
        "total": 87150.0,
        "paid_amount": 87150.0,
        "status": "Paid",
        "chassis_no": "ME4FEV2026TEST01",
        "motor_no": "MOT-FEV-1200W",
        "battery_serial": "BAT-LFP-60V30AH",
        "charger_serial": "CHG-60V-5A-9821",
        "color": "Racing Emerald Green",
        "key_no": "FK-8821",
        "financer_name": "HDFC Bank EV Loan",
        "loan_app_no": "EV-9921-2026"
    }
    test_cust = {
        "name": "Rahul Verma",
        "phone": "+91 98111 22334",
        "email": "rahul.verma@example.com",
        "address": "Flat 402, Green Valley Apartments, Pune - 411038",
        "gstin": "27AABCV1234F1Z1"
    }
    test_items = [
        {"product_name": "Falcon Speed X (EV Scooter)", "hsn_code": "8711", "qty": 1, "unit_price": 85000.0, "discount": 2000.0, "total": 83000.0, "serial_no": "ME4FEV2026TEST01"},
        {"product_name": "Smart Connected Helmet (DOT Certified)", "hsn_code": "6506", "qty": 1, "unit_price": 1500.0, "discount": 0.0, "total": 1500.0},
        {"product_name": "Falcon Fast Charger Kit 60V 5A", "hsn_code": "8504", "qty": 1, "unit_price": 2650.0, "discount": 0.0, "total": 2650.0, "serial_no": "CHG-60V-5A-9821"},
    ]
    return pdf_invoice.generate_invoice_pdf(test_inv, test_cust, test_items, template=template)


# ── Printer Settings Configuration Dialog ─────────────────────────────────────

class PrinterSettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Printer & Hardware Configuration — Falcon EV")
        self.resize(680, 620)
        self.setModal(True)
        self.setStyleSheet("""
            QDialog { background-color: #FFFFFF; }
            QLabel { font-family: 'Segoe UI', Arial, sans-serif; }
            QTabWidget::pane { border: 1px solid #E2E8F0; background: #FFFFFF; border-radius: 6px; }
            QTabBar::tab {
                background: #F1F5F9; color: #475569; padding: 10px 20px; font-weight: 700;
                border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 4px;
            }
            QTabBar::tab:selected { background: #FFFFFF; color: #059669; border-bottom: 2px solid #059669; }
            QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
                background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
                padding: 6px 10px; font-size: 13px; color: #0F172A;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
                border: 1.5px solid #059669; background-color: #F0FDF4;
            }
            QCheckBox { font-size: 12.5px; color: #334155; font-weight: 600; spacing: 8px; }
            QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1.5px solid #CBD5E1; }
            QCheckBox::indicator:checked { background-color: #059669; border-color: #059669; }
        """)
        self._build_ui()
        self._load()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header
        header = QFrame()
        header.setStyleSheet("background-color: #064E3B; border-bottom: 2px solid #059669;")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(24, 16, 24, 16)
        hl.setSpacing(4)
        t = QLabel("Printer & Hardware Configuration")
        t.setStyleSheet("font-size: 16px; font-weight: 800; color: #FFFFFF; border: none; background: transparent;")
        sub = QLabel("Customize thermal roll dimensions, A4 margins, target devices, and direct print behavior.")
        sub.setStyleSheet("font-size: 11px; color: #A7F3D0; border: none; background: transparent;")
        hl.addWidget(t)
        hl.addWidget(sub)
        root.addWidget(header)

        # Tabs Container
        tabs = QTabWidget()
        tabs.setContentsMargins(18, 14, 18, 14)

        # ── TAB 1: Thermal Slip Printer ───────────────────────────────────────
        t1 = QWidget()
        t1_lay = QVBoxLayout(t1)
        t1_lay.setContentsMargins(16, 16, 16, 16)
        t1_lay.setSpacing(14)

        f1 = QFormLayout()
        f1.setSpacing(12)
        f1.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.thermal_device_combo = QComboBox()
        f1.addRow(self._label("THERMAL PRINTER DEVICE"), self.thermal_device_combo)

        # Width Preset
        w_row = QHBoxLayout()
        w_row.setSpacing(10)
        self.thermal_preset_combo = QComboBox()
        self.thermal_preset_combo.addItems([
            "80mm (Standard POS Thermal Roll — 3.15\")",
            "58mm (Compact Mobile POS Roll — 2.28\")",
            "Custom Width (mm)"
        ])
        self.thermal_preset_combo.currentIndexChanged.connect(self._on_thermal_preset_changed)
        w_row.addWidget(self.thermal_preset_combo, 1)

        self.thermal_width_spin = QDoubleSpinBox()
        self.thermal_width_spin.setRange(40.0, 150.0)
        self.thermal_width_spin.setDecimals(1)
        self.thermal_width_spin.setValue(80.0)
        self.thermal_width_spin.setSuffix(" mm")
        self.thermal_width_spin.setFixedWidth(100)
        w_row.addWidget(self.thermal_width_spin)
        f1.addRow(self._label("PAPER ROLL WIDTH *"), w_row)

        # Height Mode
        h_row = QHBoxLayout()
        h_row.setSpacing(10)
        self.thermal_height_combo = QComboBox()
        self.thermal_height_combo.addItems([
            "Auto-Roll Length (Fit content dynamically)",
            "Fixed Sheet Length (Pre-cut paper)"
        ])
        self.thermal_height_combo.currentIndexChanged.connect(self._on_thermal_height_mode_changed)
        h_row.addWidget(self.thermal_height_combo, 1)

        self.thermal_height_spin = QDoubleSpinBox()
        self.thermal_height_spin.setRange(80.0, 500.0)
        self.thermal_height_spin.setDecimals(0)
        self.thermal_height_spin.setValue(200.0)
        self.thermal_height_spin.setSuffix(" mm")
        self.thermal_height_spin.setFixedWidth(100)
        self.thermal_height_spin.setEnabled(False)
        h_row.addWidget(self.thermal_height_spin)
        f1.addRow(self._label("ROLL HEIGHT / CUT MODE"), h_row)

        # Margins Row
        m_row = QHBoxLayout()
        m_row.setSpacing(8)
        self.th_m_left = QSpinBox(); self.th_m_left.setRange(0, 15); self.th_m_left.setValue(3); self.th_m_left.setSuffix(" mm")
        self.th_m_right = QSpinBox(); self.th_m_right.setRange(0, 15); self.th_m_right.setValue(3); self.th_m_right.setSuffix(" mm")
        self.th_m_top = QSpinBox(); self.th_m_top.setRange(0, 20); self.th_m_top.setValue(4); self.th_m_top.setSuffix(" mm")
        self.th_m_bot = QSpinBox(); self.th_m_bot.setRange(0, 20); self.th_m_bot.setValue(4); self.th_m_bot.setSuffix(" mm")

        m_row.addWidget(QLabel("Left:")); m_row.addWidget(self.th_m_left)
        m_row.addWidget(QLabel("Right:")); m_row.addWidget(self.th_m_right)
        m_row.addWidget(QLabel("Top:")); m_row.addWidget(self.th_m_top)
        m_row.addWidget(QLabel("Bottom:")); m_row.addWidget(self.th_m_bot)
        f1.addRow(self._label("THERMAL MARGINS"), m_row)

        # Font Scale
        self.thermal_scale_combo = QComboBox()
        self.thermal_scale_combo.addItems([
            "85% (Compact — For dense 58mm receipts)",
            "100% (Standard — Balanced for 80mm POS)",
            "115% (Enlarged — High readability / Large fonts)"
        ])
        f1.addRow(self._label("FONT SCALING & DENSITY"), self.thermal_scale_combo)

        # Toggles
        opts_box = QVBoxLayout()
        opts_box.setSpacing(6)
        self.chk_th_logo = QCheckBox("Print Showroom Shield Emblem & Logo on slip")
        self.chk_th_barcode = QCheckBox("Print Invoice Barcode at bottom of slip")
        self.chk_th_cut = QCheckBox("Trigger hardware roll auto-cut after printing")
        opts_box.addWidget(self.chk_th_logo)
        opts_box.addWidget(self.chk_th_barcode)
        opts_box.addWidget(self.chk_th_cut)
        f1.addRow(self._label("HARDWARE OPTIONS"), opts_box)

        t1_lay.addLayout(f1)
        t1_lay.addStretch()

        # Test Button for Thermal
        th_test_btn = QPushButton(" Test Thermal Receipt Preview...")
        th_test_btn.setIcon(icons.get_icon("printer", "#059669", "#047857", 16))
        th_test_btn.setFixedHeight(34)
        th_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        th_test_btn.setStyleSheet("background-color: #F0FDF4; color: #059669; border: 1px solid #A7F3D0; font-weight: 700; border-radius: 6px;")
        th_test_btn.clicked.connect(self._test_thermal)
        t1_lay.addWidget(th_test_btn)

        tabs.addTab(t1, icons.get_icon("receipt", "#059669"), "Thermal POS Slip")

        # ── TAB 2: A4 Document Printer ────────────────────────────────────────
        t2 = QWidget()
        t2_lay = QVBoxLayout(t2)
        t2_lay.setContentsMargins(16, 16, 16, 16)
        t2_lay.setSpacing(14)

        f2 = QFormLayout()
        f2.setSpacing(12)
        f2.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.a4_device_combo = QComboBox()
        f2.addRow(self._label("A4 / DOCUMENT PRINTER"), self.a4_device_combo)

        self.a4_template_combo = QComboBox()
        self.a4_template_combo.addItem("Classic Emerald (Falcon Signature EV Green)", "classic_emerald")
        self.a4_template_combo.addItem("Modern Sapphire (Tech Cobalt & Clean Slate)", "modern_sapphire")
        self.a4_template_combo.addItem("Prestige Luxury (Charcoal Onyx & Warm Gold)", "prestige_gold")
        f2.addRow(self._label("A4 INVOICE DESIGN"), self.a4_template_combo)

        self.a4_size_combo = QComboBox()
        self.a4_size_combo.addItems(["A4 (210 × 297 mm)", "Letter (8.5 × 11 in)", "Legal (8.5 × 14 in)"])
        f2.addRow(self._label("PAPER FORMAT"), self.a4_size_combo)

        self.a4_orient_combo = QComboBox()
        self.a4_orient_combo.addItems([
            "Portrait (Standard Vertical — Recommended for Invoices & Reports)",
            "Landscape (Wide Horizontal — For Ledgers & Spreadsheets)"
        ])
        f2.addRow(self._label("PAGE ORIENTATION"), self.a4_orient_combo)

        # Margin
        self.a4_margin_spin = QSpinBox()
        self.a4_margin_spin.setRange(5, 30)
        self.a4_margin_spin.setValue(10)
        self.a4_margin_spin.setSuffix(" mm")
        f2.addRow(self._label("BORDER MARGINS (ALL SIDES)"), self.a4_margin_spin)

        self.a4_color_combo = QComboBox()
        self.a4_color_combo.addItems(["Full Color (Emerald & Brand Accents)", "Monochrome / Grayscale (Fast Inkjet / Laser)"])
        f2.addRow(self._label("COLOR OUTPUT MODE"), self.a4_color_combo)

        t2_lay.addLayout(f2)
        t2_lay.addStretch()

        # Test Button for A4
        a4_test_btn = QPushButton(" Test A4 Tax Invoice Preview...")
        a4_test_btn.setIcon(icons.get_icon("printer", "#2563EB", "#1D4ED8", 16))
        a4_test_btn.setFixedHeight(34)
        a4_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        a4_test_btn.setStyleSheet("background-color: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE; font-weight: 700; border-radius: 6px;")
        a4_test_btn.clicked.connect(self._test_a4)
        t2_lay.addWidget(a4_test_btn)

        tabs.addTab(t2, icons.get_icon("file_text", "#2563EB"), "A4 Document & Reports")

        # ── TAB 3: Workflow & Default Copies ──────────────────────────────────
        t3 = QWidget()
        t3_lay = QVBoxLayout(t3)
        t3_lay.setContentsMargins(16, 16, 16, 16)
        t3_lay.setSpacing(14)

        f3 = QFormLayout()
        f3.setSpacing(12)
        f3.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.default_copies_spin = QSpinBox()
        self.default_copies_spin.setRange(1, 10)
        self.default_copies_spin.setValue(1)
        self.default_copies_spin.setSuffix(" copy / copies")
        f3.addRow(self._label("DEFAULT PRINT COPIES"), self.default_copies_spin)

        # Flow Radio
        flow_box = QVBoxLayout()
        self.rb_preview = QRadioButton("Always show interactive in-app print preview (Recommended)")
        self.rb_direct = QRadioButton("Direct print immediately to default printer without preview")
        self.rb_preview.setChecked(True)
        flow_box.addWidget(self.rb_preview)
        flow_box.addWidget(self.rb_direct)
        f3.addRow(self._label("PRINTING FLOW"), flow_box)

        t3_lay.addLayout(f3)
        t3_lay.addStretch()
        tabs.addTab(t3, icons.get_icon("settings", "#475569"), "Print Workflow")

        root.addWidget(tabs, 1)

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
                background-color: #FFFFFF; color: #334155; border: 1px solid #CBD5E1;
                border-radius: 6px; font-weight: 600;
            }
            QPushButton:hover { background-color: #F1F5F9; }
        """)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton(" Save Printer Settings")
        save_btn.setIcon(icons.get_icon("check", "#FFFFFF", "#FFFFFF", 14))
        save_btn.setFixedHeight(36)
        save_btn.setFixedWidth(190)
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setStyleSheet("""
            QPushButton {
                background-color: #059669; color: #FFFFFF; border: none;
                border-radius: 6px; font-weight: 700;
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
        lbl.setFixedWidth(175)
        lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: #475569; letter-spacing: 0.5px;")
        return lbl

    def _populate_printers(self):
        printers = get_available_printers()
        for combo in [self.thermal_device_combo, self.a4_device_combo]:
            combo.clear()
            combo.addItem("System Default Printer (Auto-Detect)", "")
            for p in printers:
                combo.addItem(icons.get_icon("printer", "#059669"), p, p)

    def _load(self):
        self._populate_printers()
        s = get_printer_settings()

        # Thermal
        th_name = s.get("printer_thermal_name", "")
        idx = self.thermal_device_combo.findData(th_name)
        if idx >= 0:
            self.thermal_device_combo.setCurrentIndex(idx)

        preset = s.get("printer_thermal_preset", "80mm")
        if "58" in preset:
            self.thermal_preset_combo.setCurrentIndex(1)
        elif "custom" in preset.lower():
            self.thermal_preset_combo.setCurrentIndex(2)
        else:
            self.thermal_preset_combo.setCurrentIndex(0)

        try:
            self.thermal_width_spin.setValue(float(s.get("printer_thermal_width_mm") or 80.0))
        except ValueError:
            self.thermal_width_spin.setValue(80.0)

        h_mode = s.get("printer_thermal_height_mode", "auto")
        self.thermal_height_combo.setCurrentIndex(0 if h_mode == "auto" else 1)
        try:
            self.thermal_height_spin.setValue(float(s.get("printer_thermal_custom_height_mm") or 200.0))
        except ValueError:
            self.thermal_height_spin.setValue(200.0)
        self.thermal_height_spin.setEnabled(h_mode != "auto")

        self.th_m_left.setValue(int(s.get("printer_thermal_margin_left_mm") or 3))
        self.th_m_right.setValue(int(s.get("printer_thermal_margin_right_mm") or 3))
        self.th_m_top.setValue(int(s.get("printer_thermal_margin_top_mm") or 4))
        self.th_m_bot.setValue(int(s.get("printer_thermal_margin_bottom_mm") or 4))

        scale = s.get("printer_thermal_font_scale", "100")
        if "85" in scale: self.thermal_scale_combo.setCurrentIndex(0)
        elif "115" in scale: self.thermal_scale_combo.setCurrentIndex(2)
        else: self.thermal_scale_combo.setCurrentIndex(1)

        self.chk_th_logo.setChecked(s.get("printer_thermal_show_logo", "1") == "1")
        self.chk_th_barcode.setChecked(s.get("printer_thermal_show_barcode", "1") == "1")
        self.chk_th_cut.setChecked(s.get("printer_thermal_auto_cut", "1") == "1")

        # A4
        a4_name = s.get("printer_a4_name", "")
        a4_idx = self.a4_device_combo.findData(a4_name)
        if a4_idx >= 0:
            self.a4_device_combo.setCurrentIndex(a4_idx)

        tpl_name = s.get("printer_a4_template") or s.get("invoice_a4_template") or "classic_emerald"
        tpl_idx = self.a4_template_combo.findData(tpl_name)
        if tpl_idx >= 0:
            self.a4_template_combo.setCurrentIndex(tpl_idx)

        a4_size = s.get("printer_a4_size", "A4")
        if "letter" in a4_size.lower(): self.a4_size_combo.setCurrentIndex(1)
        elif "legal" in a4_size.lower(): self.a4_size_combo.setCurrentIndex(2)
        else: self.a4_size_combo.setCurrentIndex(0)

        a4_orient = s.get("printer_a4_orientation", "Portrait")
        self.a4_orient_combo.setCurrentIndex(1 if "landscape" in a4_orient.lower() else 0)
        self.a4_margin_spin.setValue(int(s.get("printer_a4_margin_mm") or 10))

        color_m = s.get("printer_a4_color_mode", "Color")
        self.a4_color_combo.setCurrentIndex(1 if "mono" in color_m.lower() or "gray" in color_m.lower() else 0)

        # Workflow
        self.default_copies_spin.setValue(int(s.get("printer_default_copies") or 1))
        flow = s.get("printer_flow", "preview")
        if flow == "direct":
            self.rb_direct.setChecked(True)
        else:
            self.rb_preview.setChecked(True)

    def _on_thermal_preset_changed(self, idx):
        if idx == 0:    # 80mm
            self.thermal_width_spin.setValue(80.0)
            self.thermal_width_spin.setEnabled(False)
        elif idx == 1:  # 58mm
            self.thermal_width_spin.setValue(58.0)
            self.thermal_width_spin.setEnabled(False)
        else:           # Custom
            self.thermal_width_spin.setEnabled(True)

    def _on_thermal_height_mode_changed(self, idx):
        self.thermal_height_spin.setEnabled(idx == 1)

    def _save(self):
        preset_idx = self.thermal_preset_combo.currentIndex()
        preset_code = "80mm" if preset_idx == 0 else ("58mm" if preset_idx == 1 else "Custom")

        scale_idx = self.thermal_scale_combo.currentIndex()
        scale_val = "85" if scale_idx == 0 else ("115" if scale_idx == 2 else "100")

        a4_size_idx = self.a4_size_combo.currentIndex()
        a4_size_code = "Letter" if a4_size_idx == 1 else ("Legal" if a4_size_idx == 2 else "A4")

        a4_orient = "Landscape" if self.a4_orient_combo.currentIndex() == 1 else "Portrait"
        a4_color = "Monochrome" if self.a4_color_combo.currentIndex() == 1 else "Color"

        new_settings = {
            "printer_thermal_name": self.thermal_device_combo.currentData() or "",
            "printer_thermal_preset": preset_code,
            "printer_thermal_width_mm": str(self.thermal_width_spin.value()),
            "printer_thermal_height_mode": "fixed" if self.thermal_height_combo.currentIndex() == 1 else "auto",
            "printer_thermal_custom_height_mm": str(self.thermal_height_spin.value()),
            "printer_thermal_margin_left_mm": str(self.th_m_left.value()),
            "printer_thermal_margin_right_mm": str(self.th_m_right.value()),
            "printer_thermal_margin_top_mm": str(self.th_m_top.value()),
            "printer_thermal_margin_bottom_mm": str(self.th_m_bot.value()),
            "printer_thermal_font_scale": scale_val,
            "printer_thermal_show_logo": "1" if self.chk_th_logo.isChecked() else "0",
            "printer_thermal_show_barcode": "1" if self.chk_th_barcode.isChecked() else "0",
            "printer_thermal_auto_cut": "1" if self.chk_th_cut.isChecked() else "0",

            "printer_a4_name": self.a4_device_combo.currentData() or "",
            "printer_a4_template": self.a4_template_combo.currentData() or "classic_emerald",
            "invoice_a4_template": self.a4_template_combo.currentData() or "classic_emerald",
            "printer_a4_size": a4_size_code,
            "printer_a4_orientation": a4_orient,
            "printer_a4_margin_mm": str(self.a4_margin_spin.value()),
            "printer_a4_color_mode": a4_color,

            "printer_default_copies": str(self.default_copies_spin.value()),
            "printer_flow": "direct" if self.rb_direct.isChecked() else "preview",
        }

        save_printer_settings(new_settings)
        show_toast(self, "Printer Saved", "Hardware & paper settings updated successfully.", "check_circle")
        self.accept()

    def _test_thermal(self):
        try:
            self._save_to_memory_only()
            path = generate_sample_thermal_slip()
            from print_preview_dialog import show_print_preview
            show_print_preview(
                self, path, "Sample Thermal POS Slip", doc_type="thermal",
                regenerate_callback=lambda orient: generate_sample_thermal_slip()
            )
        except Exception as e:
            QMessageBox.warning(self, "Thermal Test Error", f"Could not generate thermal preview:\n{e}")

    def _test_a4(self):
        try:
            self._save_to_memory_only()
            chosen_tpl = self.a4_template_combo.currentData()
            path = generate_sample_a4_invoice(template=chosen_tpl)
            from print_preview_dialog import show_print_preview
            show_print_preview(
                self, path, f"Sample A4 Tax Invoice ({self.a4_template_combo.currentText().split('(')[0].strip()})", doc_type="a4",
                regenerate_callback=lambda orient: generate_sample_a4_invoice(template=self.a4_template_combo.currentData())
            )
        except Exception as e:
            QMessageBox.warning(self, "A4 Test Error", f"Could not generate A4 preview:\n{e}")

    def _save_to_memory_only(self):
        # Quick persist for sample preview
        p = self.thermal_width_spin.value()
        a4_size_idx = self.a4_size_combo.currentIndex()
        a4_size_code = "Letter" if a4_size_idx == 1 else ("Legal" if a4_size_idx == 2 else "A4")
        a4_orient = "Landscape" if self.a4_orient_combo.currentIndex() == 1 else "Portrait"
        chosen_tpl = self.a4_template_combo.currentData() or "classic_emerald"
        save_printer_settings({
            "printer_thermal_width_mm": str(p),
            "printer_thermal_margin_left_mm": str(self.th_m_left.value()),
            "printer_thermal_margin_right_mm": str(self.th_m_right.value()),
            "printer_a4_template": chosen_tpl,
            "invoice_a4_template": chosen_tpl,
            "printer_a4_size": a4_size_code,
            "printer_a4_orientation": a4_orient,
            "printer_a4_margin_mm": str(self.a4_margin_spin.value()),
        })

