"""
main.py — Falcon EV Showroom Management System
Unified Showroom ERP with Unit-Level Vehicle Tracking & Collapsible Grouped Navigation.
"""
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))

def get_assets_dir() -> str:
    if hasattr(sys, '_MEIPASS'):
        p = os.path.join(sys._MEIPASS, "assets")
        if os.path.exists(p):
            return p
    if getattr(sys, 'frozen', False):
        p = os.path.join(os.path.dirname(sys.executable), "assets")
        if os.path.exists(p):
            return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QStackedWidget, QFrame, QScrollArea, QLineEdit, QMenu
)
from PyQt6.QtCore import (
    Qt, QTimer, QSize, QObject, QEvent, QPropertyAnimation, QParallelAnimationGroup,
    QEasingCurve, QPoint
)
from PyQt6.QtGui import QFont, QIcon, QPixmap, QKeySequence, QShortcut, QPainter, QPainterPath

import database as db
import icons
from animations import AnimatedStackedWidget, PulsingStatusDot, show_toast
from ui_utils import ApplicationDynamicTableGuard


def _load_app_icon() -> QIcon:
    """Return the application icon preferring the bundled ShowroomX app emblem."""
    assets_dir = get_assets_dir()
    for fname in ("app_icon.png", "logo.ico", "logo_transparent.png", "logo.png"):
        path = os.path.join(assets_dir, fname)
        if os.path.exists(path):
            return QIcon(path)
    return QIcon()
from styles import APP_STYLE

from pages.dashboard import DashboardPage
from pages.sell import SellPage
from pages.billing import BillingPage
from pages.customers import CustomersPage
from pages.vehicles import VehiclesPage
from pages.stock import StockPage
from pages.purchase_overview import PurchaseOverviewPage
from pages.supplier_directory import SupplierDirectoryPage
from pages.purchase_bills import PurchaseBillsPage
from pages.supplier_payments import SupplierPaymentsPage
from pages.purchase_returns import PurchaseReturnsPage
from pages.supplier_adjustments import SupplierAdjustmentsPage
from pages.supplier_ledger import SupplierLedgerPage
from pages.supplier_reports import SupplierReportsPage
from pages.service import ServicePage
from pages.crm import CrmPage
from pages.ledger import LedgerPage
from pages.reports import ReportsPage
from pages.settings import SettingsPage
from pages.placeholder import PlaceholderPage


# ═══════════════════════════════════════════════════════════════════════════════
# MENU & NAVIGATION CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

MENU_CONFIG = [
    {
        "group_id": "dashboard",
        "group_label": "Dashboard",
        "icon": "dashboard",
        "is_expandable": False,
        "items": [
            {
                "key": "dashboard",
                "label": "Dashboard",
                "icon": "dashboard",
                "breadcrumb": "Dashboard",
                "factory": lambda win: DashboardPage(parent_win=win),
            }
        ]
    },
    {
        "group_id": "sales",
        "group_label": "Sales",
        "icon": "shopping_cart",
        "is_expandable": True,
        "items": [
            {
                "key": "sales.pos",
                "label": "POS / Sales",
                "icon": "shopping_cart",
                "breadcrumb": "Sales › POS / Sales",
                "factory": lambda win: SellPage(parent_win=win),
            },
            {
                "key": "sales.invoices",
                "label": "Invoices",
                "icon": "receipt",
                "breadcrumb": "Sales › Invoices",
                "factory": lambda win: BillingPage(parent_win=win),
            },
            {
                "key": "sales.customers",
                "label": "Customers",
                "icon": "customers",
                "breadcrumb": "Sales › Customers",
                "factory": lambda win: CustomersPage(parent_win=win),
            },
        ]
    },
    {
        "group_id": "inventory",
        "group_label": "Inventory",
        "icon": "inventory",
        "is_expandable": True,
        "items": [
            {
                "key": "inventory.vehicles",
                "label": "Vehicles",
                "icon": "scooter",
                "breadcrumb": "Inventory › Vehicles",
                "factory": lambda win: VehiclesPage(parent_win=win),
            },
            {
                "key": "inventory.stock",
                "label": "Inventory",
                "icon": "inventory",
                "breadcrumb": "Inventory › Stock Management",
                "factory": lambda win: StockPage(parent_win=win),
            },
        ]
    },
    {
        "group_id": "purchases",
        "group_label": "Purchases",
        "icon": "shopping_bag",
        "is_expandable": True,
        "items": [
            {
                "key": "purchases.overview",
                "label": "Purchase Overview",
                "icon": "shopping_bag",
                "breadcrumb": "Purchases › Purchase Overview",
                "factory": lambda win: PurchaseOverviewPage(parent_win=win),
            },
            {
                "key": "purchases.bills",
                "label": "Purchase Bills",
                "icon": "receipt",
                "breadcrumb": "Purchases › Purchase Bills",
                "factory": lambda win: PurchaseBillsPage(parent_win=win),
            },
            {
                "key": "purchases.payments",
                "label": "Supplier Payments",
                "icon": "wallet",
                "breadcrumb": "Purchases › Supplier Payments",
                "factory": lambda win: SupplierPaymentsPage(parent_win=win),
            },
            {
                "key": "purchases.returns",
                "label": "Purchase Returns",
                "icon": "rotate_ccw",
                "breadcrumb": "Purchases › Purchase Returns",
                "factory": lambda win: PurchaseReturnsPage(parent=win),
            },
            {
                "key": "purchases.adjustments",
                "label": "Supplier Adjustments",
                "icon": "sliders",
                "breadcrumb": "Purchases › Supplier Adjustments",
                "factory": lambda win: SupplierAdjustmentsPage(parent=win),
            },
        ]
    },
    {
        "group_id": "suppliers",
        "group_label": "Suppliers",
        "icon": "suppliers",
        "is_expandable": True,
        "items": [
            {
                "key": "suppliers.directory",
                "label": "Supplier Directory",
                "icon": "suppliers",
                "breadcrumb": "Suppliers › Supplier Directory",
                "factory": lambda win: SupplierDirectoryPage(parent_win=win),
            },
            {
                "key": "suppliers.ledger",
                "label": "Supplier Ledger",
                "icon": "ledger",
                "breadcrumb": "Suppliers › Supplier Ledger",
                "factory": lambda win: SupplierLedgerPage(parent_win=win),
            },
            {
                "key": "suppliers.reports",
                "label": "Supplier Reports",
                "icon": "reports",
                "breadcrumb": "Suppliers › Supplier Reports",
                "factory": lambda win: SupplierReportsPage(parent=win),
            },
        ]
    },
    {
        "group_id": "aftersales",
        "group_label": "After-Sales",
        "icon": "wrench",
        "is_expandable": True,
        "items": [
            {
                "key": "aftersales.service",
                "label": "Service & Warranty",
                "icon": "wrench",
                "breadcrumb": "After-Sales › Service & Warranty",
                "factory": lambda win: ServicePage(parent_win=win),
            },
            {
                "key": "aftersales.crm",
                "label": "CRM & Leads",
                "icon": "target",
                "breadcrumb": "After-Sales › CRM & Leads",
                "factory": lambda win: CrmPage(parent_win=win),
            },
        ]
    },
    {
        "group_id": "finance",
        "group_label": "Finance",
        "icon": "ledger",
        "is_expandable": True,
        "items": [
            {
                "key": "finance.accounting",
                "label": "Accounting",
                "icon": "ledger",
                "breadcrumb": "Finance › Accounting",
                "factory": lambda win: LedgerPage(parent_win=win),
            },
            {
                "key": "finance.reports",
                "label": "Reports",
                "icon": "reports",
                "breadcrumb": "Finance › Reports",
                "factory": lambda win: ReportsPage(parent_win=win),
            },
        ]
    },
    {
        "group_id": "system",
        "group_label": "System",
        "icon": "settings",
        "is_expandable": False,
        "items": [
            {
                "key": "system.settings",
                "label": "Settings",
                "icon": "settings",
                "breadcrumb": "System › Settings",
                "factory": lambda win: SettingsPage(parent_win=win),
            }
        ]
    },
]

# Fast lookup by key
MENU_ENTRIES = {}
KEY_TO_GROUP = {}
for group in MENU_CONFIG:
    for it in group["items"]:
        MENU_ENTRIES[it["key"]] = it
        KEY_TO_GROUP[it["key"]] = group["group_id"]

# Backwards compatibility flattened list for existing test suites
NAV_ITEMS = [
    ("Dashboard",          DashboardPage,         "dashboard"),
    ("POS / Sales",        SellPage,              "shopping_cart"),
    ("Invoices",           BillingPage,           "receipt"),
    ("Customers",          CustomersPage,         "customers"),
    ("Vehicles",           VehiclesPage,          "scooter"),
    ("Inventory",          StockPage,             "inventory"),
    ("Purchase Overview",  PurchaseOverviewPage,  "shopping_bag"),
    ("Supplier Directory", SupplierDirectoryPage, "suppliers"),
    ("Service & Warranty", ServicePage,           "wrench"),
    ("CRM & Leads",        CrmPage,               "target"),
    ("Accounting",         LedgerPage,            "ledger"),
    ("Reports",            ReportsPage,           "reports"),
    ("Settings",           SettingsPage,          "settings"),
]

# Explicit alias table mapping old callers & natural names directly to keys
ALIAS_MAP = {
    # Dashboard
    "dashboard": "dashboard",

    # Sales
    "sell": "sales.pos",
    "pos": "sales.pos",
    "pos / sales": "sales.pos",
    "pos/sales": "sales.pos",
    "sales": "sales.pos",
    "invoices": "sales.invoices",
    "invoice": "sales.invoices",
    "bills": "sales.invoices",
    "bill": "sales.invoices",
    "billing": "sales.invoices",
    "sales invoices": "sales.invoices",
    "customers": "sales.customers",
    "customer": "sales.customers",

    # Inventory
    "vehicles": "inventory.vehicles",
    "vehicle": "inventory.vehicles",
    "unit": "inventory.vehicles",
    "units": "inventory.vehicles",
    "inventory": "inventory.stock",
    "stock": "inventory.stock",
    "products": "inventory.stock",
    "parts": "inventory.stock",
    "spares": "inventory.stock",

    # Purchases
    "purchases": "purchases.overview",
    "purchases.overview": "purchases.overview",
    "purchase overview": "purchases.overview",
    "procurement": "purchases.overview",
    "purchase bills": "purchases.bills",
    "purchases.bills": "purchases.bills",
    "supplier payments": "purchases.payments",
    "purchases.payments": "purchases.payments",
    "purchase returns": "purchases.returns",
    "purchases.returns": "purchases.returns",
    "supplier adjustments": "purchases.adjustments",
    "purchases.adjustments": "purchases.adjustments",

    # Suppliers
    "suppliers": "suppliers.directory",
    "supplier directory": "suppliers.directory",
    "suppliers.directory": "suppliers.directory",
    "vendors": "suppliers.directory",
    "vendor": "suppliers.directory",
    "supplier ledger": "suppliers.ledger",
    "suppliers.ledger": "suppliers.ledger",
    "supplier reports": "suppliers.reports",
    "suppliers.reports": "suppliers.reports",
    "purchase reports": "suppliers.reports",
    "vendor reports": "suppliers.reports",

    # After-Sales
    "service": "aftersales.service",
    "service & warranty": "aftersales.service",
    "service && warranty": "aftersales.service",
    "warranty": "aftersales.service",
    "jobs": "aftersales.service",
    "job cards": "aftersales.service",
    "crm": "aftersales.crm",
    "crm & leads": "aftersales.crm",
    "crm && leads": "aftersales.crm",
    "leads": "aftersales.crm",
    "lead": "aftersales.crm",
    "test drive": "aftersales.crm",
    "test drives": "aftersales.crm",
    "demos": "aftersales.crm",

    # Finance
    "accounting": "finance.accounting",
    "ledger": "finance.accounting",
    "accounts": "finance.accounting",
    "reports": "finance.reports",
    "report": "finance.reports",

    # System
    "settings": "system.settings",
    "setting": "system.settings",
}


# ═══════════════════════════════════════════════════════════════════════════════
# SIDEBAR WITH EXPANDABLE / COLLAPSIBLE GROUPS & SMOOTH ANIMATIONS
# ═══════════════════════════════════════════════════════════════════════════════

class Sidebar(QFrame):
    EXPANDED_WIDTH = 252
    COLLAPSED_WIDTH = 72

    def __init__(self, on_navigate):
        super().__init__()
        self.setObjectName("sidebar")
        self.setFixedWidth(self.EXPANDED_WIDTH)
        self.setStyleSheet("""
            QFrame#sidebar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #02261C, stop:0.5 #032A20, stop:1 #011C15);
                border: none;
                border-right: 1px solid rgba(16, 185, 129, 0.15);
            }
        """)
        self._on_navigate = on_navigate
        self._group_widgets = {}   # gid -> dict with header_row, label_btn, chevron_btn, container, items, expanded
        self._item_buttons = {}    # item_key -> QPushButton
        self._item_meta = {}       # item_key -> dict(label, icon)
        self._anim_cache = {}      # gid -> QPropertyAnimation
        self._width_anim = None
        self._is_collapsed = False
        self._active_key = "dashboard"
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ── Brand Header & Collapse Toggle ────────────────────────────────────
        self._brand_w = QWidget()
        self._brand_w.setMinimumHeight(76)
        brand_vbox = QVBoxLayout(self._brand_w)
        brand_vbox.setContentsMargins(12, 12, 10, 12)
        brand_vbox.setSpacing(8)
        self._brand_vbox = brand_vbox

        self._brand_top_row = QHBoxLayout()
        self._brand_top_row.setContentsMargins(0, 0, 0, 0)
        self._brand_top_row.setSpacing(10)

        # Logo with crisp HiDPI dark shield container
        logo_container = QFrame()
        logo_container.setFixedSize(44, 44)
        logo_container.setStyleSheet("""
            QFrame {
                background-color: #16161B;
                border: 1.5px solid rgba(16, 185, 129, 0.55);
                border-radius: 22px;
            }
        """)
        lc_lay = QHBoxLayout(logo_container)
        lc_lay.setContentsMargins(0, 0, 0, 0)
        lc_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        logo_lbl = QLabel()
        logo_lbl.setObjectName("brandLogo")
        assets_dir = get_assets_dir()
        logo_candidates = [
            os.path.join(assets_dir, "logo_transparent.png"),
            os.path.join(assets_dir, "logo.png"),
            os.path.join(assets_dir, "falcon_logo.png"),
            os.path.join(assets_dir, "falcon_green_wings.png")
        ]
        chosen_logo = next((p for p in logo_candidates if os.path.exists(p)), None)
        if chosen_logo:
            raw_pix = QPixmap(chosen_logo)
            # Built-in 1024x1024 circular emblem has tiny bottom text; crop just the shield for sidebar clarity
            if raw_pix.width() == 1024 and raw_pix.height() == 1024:
                raw_pix = raw_pix.copy(225, 88, 570, 570)
            dpr = max(2.0, float(self.devicePixelRatioF() or 2.0))
            target_px = int(round(40 * dpr))
            scaled = raw_pix.scaled(
                target_px, target_px,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            # Clip cleanly to a circle so square edges never poke past the 22px radius ring
            circular_pix = QPixmap(target_px, target_px)
            circular_pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(circular_pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            clip_path = QPainterPath()
            clip_path.addEllipse(0.0, 0.0, float(target_px), float(target_px))
            painter.setClipPath(clip_path)
            sx = (scaled.width() - target_px) // 2
            sy = (scaled.height() - target_px) // 2
            painter.drawPixmap(0, 0, scaled, sx, sy, target_px, target_px)
            painter.end()
            circular_pix.setDevicePixelRatio(dpr)
            logo_lbl.setPixmap(circular_pix)
            logo_lbl.setFixedSize(40, 40)
        else:
            logo_lbl.setPixmap(icons.get_pixmap("bolt", "#10B981", 24))
            logo_lbl.setFixedSize(24, 24)
        logo_lbl.setStyleSheet("border: none; background: transparent;")
        lc_lay.addWidget(logo_lbl)
        self._brand_top_row.addWidget(logo_container, 0, Qt.AlignmentFlag.AlignCenter)

        cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
        comp_name = cfg.get("company_name", "FALCON EV")

        self._title_widget = QWidget()
        self._title_widget.setStyleSheet("background: transparent; border: none;")
        title_box = QVBoxLayout(self._title_widget)
        title_box.setContentsMargins(0, 0, 0, 0)
        title_box.setSpacing(2)
        title_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        name = QLabel(comp_name.upper())
        name.setObjectName("brandTitle")
        name.setWordWrap(True)
        name.setStyleSheet(
            "color: #FFFFFF; font-size: 13px; font-weight: 800; "
            "letter-spacing: 0.4px; border: none; background: transparent;"
        )

        sub = QLabel("SHOWROOM ERP")
        sub.setObjectName("brandSub")
        sub.setStyleSheet("color: #94A3B8; font-size: 9px; font-weight: 700; letter-spacing: 1.2px; border: none; background: transparent;")

        title_box.addWidget(name)
        title_box.addWidget(sub)
        self._brand_top_row.addWidget(self._title_widget, 1)

        self._toggle_btn = QPushButton()
        self._toggle_btn.setObjectName("sidebarToggleBtn")
        self._toggle_btn.setFixedSize(30, 30)
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.setIcon(icons.get_icon("panel_left_close", normal_color="#A7F3D0", active_color="#FFFFFF", size=16))
        self._toggle_btn.setIconSize(QSize(16, 16))
        self._toggle_btn.setToolTip("Shrink Sidebar (Ctrl+B)")
        self._toggle_btn.setStyleSheet("""
            QPushButton#sidebarToggleBtn {
                background-color: rgba(16, 185, 129, 0.14);
                border: 1px solid rgba(16, 185, 129, 0.40);
                border-radius: 7px;
                padding: 0;
                min-height: 30px; max-height: 30px;
                min-width: 30px; max-width: 30px;
            }
            QPushButton#sidebarToggleBtn:hover {
                background-color: #047857;
                border-color: #34D399;
            }
        """)
        self._toggle_btn.clicked.connect(self.toggle_collapse)
        self._brand_top_row.addWidget(self._toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        brand_vbox.addLayout(self._brand_top_row)

        self._collapsed_toggle_row = QHBoxLayout()
        self._collapsed_toggle_row.setContentsMargins(0, 0, 0, 0)
        self._collapsed_toggle_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_vbox.addLayout(self._collapsed_toggle_row)

        lay.addWidget(self._brand_w)

        # Subtle Header Divider
        d = QFrame()
        d.setFixedHeight(1)
        d.setStyleSheet("background: rgba(255, 255, 255, 0.1); margin: 0 16px;")
        lay.addWidget(d)

        # ── Navigation Scroll Area ────────────────────────────────────────────
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll_area.setStyleSheet("background: transparent; border: none;")

        nav_content = QWidget()
        nav_content.setStyleSheet("background: transparent;")
        nl = QVBoxLayout(nav_content)
        nl.setContentsMargins(0, 8, 0, 8)
        nl.setSpacing(2)

        for group in MENU_CONFIG:
            gid = group["group_id"]
            glabel = group["group_label"]
            gicon = group["icon"]
            items = group["items"]
            is_expandable = group["is_expandable"]

            if not is_expandable:
                # Top-level standalone item (e.g. Dashboard, Settings)
                item = items[0]
                disp_text = item["label"].replace("&", "&&")
                btn = QPushButton(f"  {disp_text}")
                btn.setObjectName(f"navBtn_{item['key']}")
                btn.setCheckable(True)
                btn.setFixedHeight(38)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setIcon(icons.get_icon(item["icon"], normal_color="#CBD5E1", active_color="#FFFFFF", size=18))
                btn.setIconSize(QSize(18, 18))
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #CBD5E1;
                        border: none;
                        border-radius: 8px;
                        margin: 1px 10px;
                        text-align: left;
                        padding-left: 10px;
                        font-size: 13px;
                        font-weight: 600;
                    }
                    QPushButton:hover {
                        background-color: rgba(255, 255, 255, 0.08);
                        color: #FFFFFF;
                    }
                    QPushButton:checked {
                        background-color: #046A47;
                        color: #FFFFFF;
                        font-weight: 700;
                    }
                """)
                btn.setToolTip(item["label"])
                btn.clicked.connect(lambda checked, k=item["key"]: self._handle_item_click(k))
                nl.addWidget(btn)
                self._item_buttons[item["key"]] = btn
                self._item_meta[item["key"]] = {"label": disp_text, "icon": item["icon"]}
                self._group_widgets[gid] = {
                    "is_expandable": False,
                    "btn": btn,
                    "label": disp_text,
                    "icon": item["icon"],
                    "items": items,
                    "expanded": True
                }
            else:
                # Group with expandable/collapsible children
                gw = QWidget()
                gl = QVBoxLayout(gw)
                gl.setContentsMargins(0, 0, 0, 0)
                gl.setSpacing(1)

                header_row = QFrame()
                header_row.setFixedHeight(38)
                header_row.setStyleSheet("""
                    QFrame {
                        background: transparent;
                        border-left: 3px solid transparent;
                        border-radius: 6px;
                        margin: 1px 6px;
                    }
                """)
                hl = QHBoxLayout(header_row)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.setSpacing(0)

                disp_glabel = glabel.replace("&", "&&")
                lbl_btn = QPushButton(f"  {disp_glabel}")
                lbl_btn.setFixedHeight(38)
                lbl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                lbl_btn.setIcon(icons.get_icon(gicon, normal_color="#CBD5E1", active_color="#FFFFFF", size=18))
                lbl_btn.setIconSize(QSize(18, 18))
                lbl_btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #CBD5E1;
                        border: none;
                        text-align: left;
                        padding-left: 8px;
                        font-size: 13px;
                        font-weight: 600;
                    }
                    QPushButton:hover {
                        background-color: rgba(255, 255, 255, 0.08);
                        color: #FFFFFF;
                    }
                """)
                lbl_btn.setToolTip(glabel)
                lbl_btn.clicked.connect(lambda _, g=gid: self._on_parent_label_clicked(g))
                hl.addWidget(lbl_btn, 1)

                chv_btn = QPushButton()
                chv_btn.setFixedSize(32, 38)
                chv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                chv_btn.setIcon(icons.get_icon("chevron_right", normal_color="#94A3B8", size=14))
                chv_btn.setIconSize(QSize(14, 14))
                chv_btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        border: none;
                        padding-right: 6px;
                    }
                    QPushButton:hover {
                        background-color: rgba(255, 255, 255, 0.08);
                    }
                """)
                chv_btn.clicked.connect(lambda _, g=gid: self._on_chevron_clicked(g))
                hl.addWidget(chv_btn)
                gl.addWidget(header_row)

                children_container = QWidget()
                children_container.setStyleSheet("background: transparent;")
                cl = QVBoxLayout(children_container)
                cl.setContentsMargins(0, 0, 0, 0)
                cl.setSpacing(2)

                child_btns = []
                for it in items:
                    c_disp = it["label"].replace("&", "&&")
                    cbtn = QPushButton(f"  {c_disp}")
                    cbtn.setCheckable(True)
                    cbtn.setFixedHeight(38)
                    cbtn.setCursor(Qt.CursorShape.PointingHandCursor)
                    cbtn.setIcon(icons.get_icon(it["icon"], normal_color="#94A3B8", active_color="#FFFFFF", size=16))
                    cbtn.setIconSize(QSize(16, 16))
                    cbtn.setStyleSheet("""
                        QPushButton {
                            background-color: transparent;
                            color: #CBD5E1;
                            border: none;
                            border-radius: 8px;
                            margin: 1px 10px 1px 20px;
                            text-align: left;
                            padding-left: 8px;
                            font-size: 12.5px;
                            font-weight: 500;
                        }
                        QPushButton:hover {
                            background-color: rgba(255, 255, 255, 0.08);
                            color: #FFFFFF;
                        }
                        QPushButton:checked {
                            background-color: #046A47;
                            color: #FFFFFF;
                            font-weight: 700;
                        }
                    """)
                    cbtn.clicked.connect(lambda checked, k=it["key"]: self._handle_item_click(k))
                    cl.addWidget(cbtn)
                    self._item_buttons[it["key"]] = cbtn
                    child_btns.append(cbtn)

                target_height = len(items) * 42
                children_container.setMaximumHeight(0)  # initially collapsed
                gl.addWidget(children_container)
                nl.addWidget(gw)

                self._group_widgets[gid] = {
                    "is_expandable": True,
                    "header_row": header_row,
                    "label_btn": lbl_btn,
                    "label": disp_glabel,
                    "icon": gicon,
                    "chevron_btn": chv_btn,
                    "children_container": children_container,
                    "items": items,
                    "target_height": target_height,
                    "expanded": False,
                }

        nl.addStretch()
        scroll_area.setWidget(nav_content)
        lay.addWidget(scroll_area, 1)

    def _handle_item_click(self, key: str):
        if self._on_navigate:
            self._on_navigate(key)

    def _on_parent_label_clicked(self, group_id: str):
        info = self._group_widgets.get(group_id)
        if not info:
            return
        if self._is_collapsed:
            self._show_collapsed_group_menu(group_id, info)
            return
        if not info["expanded"]:
            self.expand_group(group_id, animated=True)
        # Open its first child
        first_key = info["items"][0]["key"]
        self._handle_item_click(first_key)

    def _show_collapsed_group_menu(self, group_id: str, info: dict):
        """Show a sleek dark-emerald popup menu next to a group icon when the sidebar is shrunk."""
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #032A20;
                border: 1.5px solid #10B981;
                border-radius: 8px;
                padding: 6px 4px;
            }
            QMenu::item {
                color: #E2E8F0;
                font-size: 12.5px;
                font-weight: 600;
                padding: 8px 16px 8px 12px;
                border-radius: 6px;
                margin: 1px 4px;
            }
            QMenu::item:selected {
                background-color: #047857;
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background: rgba(255, 255, 255, 0.12);
                margin: 4px 10px;
            }
        """)
        title_act = menu.addAction(info.get("label", "").replace("&&", "&"))
        title_act.setEnabled(False)
        menu.addSeparator()
        for it in info["items"]:
            act = menu.addAction(icons.get_icon(it["icon"], normal_color="#A7F3D0", active_color="#FFFFFF", size=16), it["label"])
            act.triggered.connect(lambda _, k=it["key"]: self._handle_item_click(k))
        btn = info["label_btn"]
        menu.exec(btn.mapToGlobal(QPoint(btn.width() + 8, 0)))

    def toggle_collapse(self):
        self.set_collapsed(not self._is_collapsed, animated=True)

    def set_collapsed(self, collapsed: bool, animated: bool = True):
        if collapsed == self._is_collapsed:
            return
        self._is_collapsed = collapsed
        target_w = self.COLLAPSED_WIDTH if collapsed else self.EXPANDED_WIDTH

        if self._width_anim is not None:
            self._width_anim.stop()

        if collapsed:
            # Switch labels/widgets cleanly right before shrinking so text never wraps mid-slide
            self._apply_collapsed_visuals(True)
            if animated:
                self._animate_width(self.width(), target_w)
            else:
                self.setFixedWidth(target_w)
        else:
            if animated:
                self._animate_width(
                    self.width(),
                    target_w,
                    on_done=lambda: None if self._is_collapsed else self._apply_collapsed_visuals(False),
                )
            else:
                self.setFixedWidth(target_w)
                self._apply_collapsed_visuals(False)

    def _animate_width(self, start_w: int, end_w: int, on_done=None):
        grp = QParallelAnimationGroup(self)
        for prop in (b"minimumWidth", b"maximumWidth"):
            anim = QPropertyAnimation(self, prop, self)
            anim.setDuration(190)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(start_w)
            anim.setEndValue(end_w)
            grp.addAnimation(anim)

        def _finish():
            self.setFixedWidth(end_w)
            if on_done:
                on_done()

        grp.finished.connect(_finish)
        self._width_anim = grp
        grp.start()

    def _apply_collapsed_visuals(self, collapsed: bool):
        if collapsed:
            self._title_widget.setVisible(False)
            self._brand_vbox.setContentsMargins(10, 12, 10, 10)
            if self._brand_top_row.indexOf(self._toggle_btn) >= 0:
                self._brand_top_row.removeWidget(self._toggle_btn)
                self._collapsed_toggle_row.addWidget(self._toggle_btn)
            self._toggle_btn.setFixedSize(44, 26)
            self._toggle_btn.setStyleSheet("""
                QPushButton#sidebarToggleBtn {
                    background-color: rgba(16, 185, 129, 0.14);
                    border: 1px solid rgba(16, 185, 129, 0.40);
                    border-radius: 7px;
                    padding: 0;
                    min-height: 26px; max-height: 26px;
                    min-width: 44px; max-width: 44px;
                }
                QPushButton#sidebarToggleBtn:hover {
                    background-color: #047857;
                    border-color: #34D399;
                }
            """)
            self._toggle_btn.setIcon(icons.get_icon("panel_left_open", normal_color="#A7F3D0", active_color="#FFFFFF", size=15))
            self._toggle_btn.setToolTip("Expand Sidebar (Ctrl+B)")
        else:
            if self._collapsed_toggle_row.indexOf(self._toggle_btn) >= 0:
                self._collapsed_toggle_row.removeWidget(self._toggle_btn)
                self._brand_top_row.addWidget(self._toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)
            self._toggle_btn.setFixedSize(30, 30)
            self._toggle_btn.setStyleSheet("""
                QPushButton#sidebarToggleBtn {
                    background-color: rgba(16, 185, 129, 0.14);
                    border: 1px solid rgba(16, 185, 129, 0.40);
                    border-radius: 7px;
                    padding: 0;
                    min-height: 30px; max-height: 30px;
                    min-width: 30px; max-width: 30px;
                }
                QPushButton#sidebarToggleBtn:hover {
                    background-color: #047857;
                    border-color: #34D399;
                }
            """)
            self._toggle_btn.setIcon(icons.get_icon("panel_left_close", normal_color="#A7F3D0", active_color="#FFFFFF", size=16))
            self._toggle_btn.setToolTip("Shrink Sidebar (Ctrl+B)")
            self._brand_vbox.setContentsMargins(12, 12, 10, 12)
            self._title_widget.setVisible(True)

        for gid, info in self._group_widgets.items():
            if not info["is_expandable"]:
                btn = info["btn"]
                if collapsed:
                    btn.setText("")
                    btn.setIconSize(QSize(20, 20))
                    btn.setStyleSheet("""
                        QPushButton {
                            background-color: transparent;
                            color: #CBD5E1;
                            border: none;
                            border-radius: 8px;
                            margin: 2px 12px;
                            padding: 0px;
                            text-align: center;
                        }
                        QPushButton:hover {
                            background-color: rgba(255, 255, 255, 0.10);
                            color: #FFFFFF;
                        }
                        QPushButton:checked {
                            background-color: #046A47;
                            color: #FFFFFF;
                        }
                    """)
                else:
                    btn.setText(f"  {info['label']}")
                    btn.setIconSize(QSize(18, 18))
                    btn.setStyleSheet("""
                        QPushButton {
                            background-color: transparent;
                            color: #CBD5E1;
                            border: none;
                            border-radius: 8px;
                            margin: 1px 10px;
                            text-align: left;
                            padding-left: 10px;
                            font-size: 13px;
                            font-weight: 600;
                        }
                        QPushButton:hover {
                            background-color: rgba(255, 255, 255, 0.08);
                            color: #FFFFFF;
                        }
                        QPushButton:checked {
                            background-color: #046A47;
                            color: #FFFFFF;
                            font-weight: 700;
                        }
                    """)
            else:
                lbl_btn = info["label_btn"]
                info["chevron_btn"].setVisible(not collapsed)
                info["children_container"].setVisible(not collapsed)
                if collapsed:
                    lbl_btn.setText("")
                    lbl_btn.setIconSize(QSize(20, 20))
                else:
                    lbl_btn.setText(f"  {info['label']}")
                    lbl_btn.setIconSize(QSize(18, 18))

        self.set_active(self._active_key)

    def _on_chevron_clicked(self, group_id: str):
        # Chevron click ONLY toggles collapse/expand; does NOT navigate
        self.toggle_group(group_id)

    def toggle_group(self, group_id: str):
        info = self._group_widgets.get(group_id)
        if not info or not info["is_expandable"]:
            return
        if info["expanded"]:
            self.collapse_group(group_id, animated=True)
        else:
            self.expand_group(group_id, animated=True)

    def expand_group(self, group_id: str, animated: bool = True):
        info = self._group_widgets.get(group_id)
        if not info or not info["is_expandable"] or info["expanded"]:
            return
        info["expanded"] = True
        info["chevron_btn"].setIcon(icons.get_icon("chevron_down", normal_color="#CBD5E1", size=14))
        container = info["children_container"]
        target_h = info["target_height"]
        if animated:
            anim = QPropertyAnimation(container, b"maximumHeight", self)
            anim.setDuration(180)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(container.maximumHeight())
            anim.setEndValue(target_h)
            def on_finished():
                if info.get("expanded"):
                    container.setMaximumHeight(16777215)
            anim.finished.connect(on_finished)
            self._anim_cache[group_id] = anim
            anim.start()
        else:
            container.setMaximumHeight(16777215)

    def collapse_group(self, group_id: str, animated: bool = True):
        info = self._group_widgets.get(group_id)
        if not info or not info["is_expandable"] or not info["expanded"]:
            return
        info["expanded"] = False
        info["chevron_btn"].setIcon(icons.get_icon("chevron_right", normal_color="#94A3B8", size=14))
        container = info["children_container"]
        if animated:
            anim = QPropertyAnimation(container, b"maximumHeight", self)
            anim.setDuration(180)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.setStartValue(container.height())
            anim.setEndValue(0)
            self._anim_cache[group_id] = anim
            anim.start()
        else:
            container.setMaximumHeight(0)

    def set_active(self, key_or_idx):
        if isinstance(key_or_idx, int):
            if 0 <= key_or_idx < len(NAV_ITEMS):
                lbl = NAV_ITEMS[key_or_idx][0].lower().strip()
                key = ALIAS_MAP.get(lbl, "dashboard")
            else:
                key = "dashboard"
        else:
            key = str(key_or_idx)

        self._active_key = key
        active_gid = KEY_TO_GROUP.get(key)

        # Update checked state on all individual item buttons
        for k, btn in self._item_buttons.items():
            btn.setChecked(k == key)

        # Update parent group rows: active marker and keep expanded (when sidebar is expanded)
        for gid, info in self._group_widgets.items():
            if not info["is_expandable"]:
                continue
            is_active_parent = (gid == active_gid)
            if self._is_collapsed:
                info["header_row"].setStyleSheet("""
                    QFrame {
                        background: transparent;
                        border: none;
                        border-radius: 8px;
                        margin: 2px 12px;
                    }
                """)
                if is_active_parent:
                    info["label_btn"].setStyleSheet("""
                        QPushButton {
                            background-color: #046A47;
                            color: #FFFFFF;
                            border: none;
                            border-radius: 8px;
                            padding: 0px;
                            text-align: center;
                        }
                        QPushButton:hover {
                            background-color: #047857;
                            color: #FFFFFF;
                        }
                    """)
                else:
                    info["label_btn"].setStyleSheet("""
                        QPushButton {
                            background-color: transparent;
                            color: #CBD5E1;
                            border: none;
                            border-radius: 8px;
                            padding: 0px;
                            text-align: center;
                        }
                        QPushButton:hover {
                            background-color: rgba(255, 255, 255, 0.10);
                            color: #FFFFFF;
                        }
                    """)
                continue

            if is_active_parent:
                if not info["expanded"]:
                    self.expand_group(gid, animated=False)
                info["header_row"].setStyleSheet("""
                    QFrame {
                        background: rgba(16, 185, 129, 0.12);
                        border-left: 3px solid #10B981;
                        border-radius: 6px;
                        margin: 1px 6px;
                    }
                """)
                info["label_btn"].setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #FFFFFF;
                        border: none;
                        text-align: left;
                        padding-left: 8px;
                        font-size: 13px;
                        font-weight: 700;
                    }
                    QPushButton:hover {
                        background-color: transparent;
                        color: #FFFFFF;
                    }
                """)
            else:
                info["header_row"].setStyleSheet("""
                    QFrame {
                        background: transparent;
                        border-left: 3px solid transparent;
                        border-radius: 6px;
                        margin: 1px 6px;
                    }
                """)
                info["label_btn"].setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #CBD5E1;
                        border: none;
                        text-align: left;
                        padding-left: 8px;
                        font-size: 13px;
                        font-weight: 600;
                    }
                    QPushButton:hover {
                        background-color: rgba(255, 255, 255, 0.08);
                        color: #FFFFFF;
                    }
                """)


# ═══════════════════════════════════════════════════════════════════════════════
# TOP HEADER BAR WITH BREADCRUMB, SEARCH & USER CONTROLS
# ═══════════════════════════════════════════════════════════════════════════════

class HeaderBar(QFrame):
    def __init__(self, parent_win=None):
        super().__init__()
        self._parent_win = parent_win
        self.setObjectName("topHeader")
        self.setFixedHeight(62)
        self.setStyleSheet("""
            QFrame#topHeader {
                background-color: #FFFFFF;
                border: none;
                border-bottom: 1px solid #E2E8F0;
            }
        """)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 0, 24, 0)
        lay.setSpacing(18)

        # ── 1. Page Title (Left) ───────────────────────────────────────────────
        self._title = QLabel("Dashboard")
        self._title.setObjectName("headerTitle")
        self._title.setStyleSheet(
            "color: #0F172A; font-size: 18px; font-weight: 800; letter-spacing: -0.3px; border: none; background: transparent;"
        )
        lay.addWidget(self._title)

        # Retain _breadcrumb attribute for backward-compatibility with tests / hooks (hidden to eliminate duplicate header)
        self._breadcrumb = QLabel("Dashboard", self)
        self._breadcrumb.setObjectName("headerBreadcrumb")
        self._breadcrumb.setVisible(False)

        lay.addStretch(1)

        # ── 2. Global Search Pill (Center) ────────────────────────────────────
        self._search_pill = QFrame()
        self._search_pill.setFixedWidth(380)
        self._search_pill.setFixedHeight(36)
        self._search_pill.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 18px;
            }
            QFrame:focus-within {
                border: 1.5px solid #10B981;
            }
        """)
        sc_lay = QHBoxLayout(self._search_pill)
        sc_lay.setContentsMargins(12, 0, 10, 0)
        sc_lay.setSpacing(8)

        s_ico = QLabel()
        s_ico.setPixmap(icons.get_pixmap("search", "#94A3B8", 14))
        s_ico.setStyleSheet("border: none; background: transparent;")
        sc_lay.addWidget(s_ico)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Search vehicles, serials, customers, invoices...")
        self._search_input.setStyleSheet("""
            QLineEdit {
                border: none;
                background: transparent;
                color: #0F172A;
                font-size: 12.5px;
                padding: 0;
            }
        """)
        self._search_input.returnPressed.connect(self._on_search)
        sc_lay.addWidget(self._search_input, 1)

        cmd_k = QLabel("⌘K")
        cmd_k.setStyleSheet("""
            background-color: #F1F5F9;
            color: #64748B;
            font-size: 10px;
            font-weight: 700;
            border: 1px solid #E2E8F0;
            border-radius: 4px;
            padding: 2px 6px;
        """)
        sc_lay.addWidget(cmd_k)
        lay.addWidget(self._search_pill)

        lay.addStretch(1)

        # ── 3. Notification Bell (Right) ──────────────────────────────────────
        self._notif_btn = QPushButton()
        self._notif_btn.setFixedSize(36, 36)
        self._notif_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._notif_btn.setIcon(icons.get_icon("bell", normal_color="#334155", active_color="#059669", size=18))
        self._notif_btn.setIconSize(QSize(18, 18))
        self._notif_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 18px;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
            }
        """)
        self._notif_btn.setToolTip("Notifications")
        self._notif_btn.clicked.connect(self._show_notifications)
        lay.addWidget(self._notif_btn)

        # ── 4. Help Icon Button (Right) ───────────────────────────────────────
        self._help_btn = QPushButton()
        self._help_btn.setFixedSize(36, 36)
        self._help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._help_btn.setIcon(icons.get_icon("help_circle", normal_color="#334155", active_color="#059669", size=18))
        self._help_btn.setIconSize(QSize(18, 18))
        self._help_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                border: none;
                border-radius: 18px;
            }
            QPushButton:hover {
                background-color: #F1F5F9;
            }
        """)
        self._help_btn.setToolTip("Open Step-by-Step User Guide")
        self._help_btn.clicked.connect(self._show_help)
        lay.addWidget(self._help_btn)

        # ── 5. User Profile Pill (Right) ──────────────────────────────────────
        self._profile_pill = QFrame()
        self._profile_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._profile_pill.setStyleSheet("""
            QFrame {
                background-color: transparent;
                border-radius: 8px;
                padding: 2px 6px;
            }
            QFrame:hover {
                background-color: #F8FAFC;
            }
        """)
        pr_lay = QHBoxLayout(self._profile_pill)
        pr_lay.setContentsMargins(4, 2, 4, 2)
        pr_lay.setSpacing(10)

        avatar = QLabel("F")
        avatar.setFixedSize(32, 32)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar.setStyleSheet("""
            QLabel {
                background-color: #10B981;
                color: #FFFFFF;
                font-size: 14px;
                font-weight: 800;
                border-radius: 16px;
            }
        """)
        pr_lay.addWidget(avatar)

        txt_lay = QVBoxLayout()
        txt_lay.setSpacing(0)
        txt_lay.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        name_lbl = QLabel("Ferdous")
        name_lbl.setStyleSheet("color: #0F172A; font-size: 13px; font-weight: 700; border: none; background: transparent;")
        role_lbl = QLabel("Falcon EV Showroom")
        role_lbl.setStyleSheet("color: #64748B; font-size: 10px; font-weight: 500; border: none; background: transparent;")
        txt_lay.addWidget(name_lbl)
        txt_lay.addWidget(role_lbl)
        pr_lay.addLayout(txt_lay)

        u_ch = QLabel()
        u_ch.setPixmap(icons.get_pixmap("chevron_down", "#64748B", 11))
        u_ch.setStyleSheet("border: none; background: transparent;")
        pr_lay.addWidget(u_ch)

        self._profile_pill.mousePressEvent = self._show_profile_menu
        lay.addWidget(self._profile_pill)

    def _show_profile_menu(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 8px;
                padding: 6px;
                font-size: 12.5px;
            }
            QMenu::item {
                padding: 6px 16px;
                border-radius: 4px;
                color: #0F172A;
            }
            QMenu::item:selected {
                background-color: #ECFDF5;
                color: #065F46;
                font-weight: 600;
            }
        """)
        s_act = menu.addAction(icons.get_icon("settings", "#059669"), "Company & Dealership Settings")
        menu.addSeparator()
        b_act = menu.addAction(icons.get_icon("database", "#059669"), "Database Backup & Export")
        act = menu.exec(self._profile_pill.mapToGlobal(self._profile_pill.rect().bottomLeft()))
        if act == s_act and self._parent_win:
            self._parent_win.go_to_page("Settings")
        elif act == b_act:
            _auto_backup_database()
            if self._parent_win:
                self._parent_win.show_toast("Backup", "Database safely backed up to backups/", "success")

    def _show_notifications(self):
        if self._parent_win:
            self._parent_win.show_toast("Alerts", "All showroom systems operating nominally. Workshop active.", "info")

    def _show_help(self):
        if self._parent_win:
            self._parent_win.open_user_guide("quickstart")

    def _on_search(self):
        txt = self._search_input.text().strip()
        if not txt:
            return
        if not self._parent_win:
            return

        # Check if text matches any vehicle serial number in vehicle_units
        is_vehicle_serial = False
        try:
            match = db.fetchone(
                "SELECT id FROM vehicle_units WHERE chassis_no LIKE ? OR motor_no LIKE ? OR battery_no LIKE ? OR charger_no LIKE ? LIMIT 1",
                (f"%{txt}%", f"%{txt}%", f"%{txt}%", f"%{txt}%")
            )
            if match:
                is_vehicle_serial = True
        except Exception:
            pass

        if is_vehicle_serial:
            self._parent_win.go_to_page("inventory.vehicles")
            cur = self._parent_win._stack.currentWidget()
            if hasattr(cur, "search_edit"):
                cur.search_edit.setText(txt)
            elif hasattr(cur, "_search_input"):
                cur._search_input.setText(txt)
            if hasattr(cur, "_refresh"):
                cur._refresh()
        else:
            self._parent_win.go_to_page("inventory.stock")
            cur = self._parent_win._stack.currentWidget()
            if hasattr(cur, "_search_input"):
                cur._search_input.setText(txt)
                if hasattr(cur, "_filter"):
                    cur._filter()

    def set_title(self, title: str):
        if hasattr(self, "_title"):
            self._title.setText(title)

    def set_breadcrumb(self, breadcrumb: str):
        if hasattr(self, "_breadcrumb"):
            self._breadcrumb.setText(breadcrumb)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN WINDOW WITH LAZY PAGE LOADING & KEY-BASED ROUTING
# ═══════════════════════════════════════════════════════════════════════════════

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Falcon EV — Showroom Management System")
        self.setMinimumSize(1024, 600)
        self.resize(1180, 720)
        app_icon = _load_app_icon()
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)

        self._page_cache: dict[str, QWidget] = {}
        self._pages: list[QWidget] = []

        self._build_ui()
        self._setup_shortcuts()
        app_inst = QApplication.instance()
        if app_inst is not None and not app_inst.property("_dyn_table_guard"):
            tbl_guard = ApplicationDynamicTableGuard(app_inst)
            app_inst.installEventFilter(tbl_guard)
            app_inst.setProperty("_dyn_table_guard", tbl_guard)
        self._navigate("dashboard")

    def _setup_shortcuts(self):
        # Global search shortcut (Ctrl+K on Windows/Linux, Cmd+K on macOS)
        self._shortcut_ctrl_k = QShortcut(QKeySequence("Ctrl+K"), self)
        self._shortcut_ctrl_k.activated.connect(self._focus_search)
        # Toggle shrink/expand sidebar (Ctrl+B on Windows/Linux, Cmd+B on macOS)
        self._shortcut_ctrl_b = QShortcut(QKeySequence("Ctrl+B"), self)
        self._shortcut_ctrl_b.activated.connect(self._sidebar.toggle_collapse)

    def _focus_search(self):
        cur = self._stack.currentWidget()
        if hasattr(cur, "search_edit") and hasattr(cur.search_edit, "setFocus"):
            cur.search_edit.setFocus()
            cur.search_edit.selectAll()
        elif hasattr(cur, "_search_input") and hasattr(cur._search_input, "setFocus"):
            cur._search_input.setFocus()
            cur._search_input.selectAll()
        elif hasattr(self, "_header") and hasattr(self._header, "_search_input"):
            self._header._search_input.setFocus()
            self._header._search_input.selectAll()

    def closeEvent(self, event):
        try:
            db.remove_app_lock()
            if hasattr(self, "_header") and hasattr(self._header, "_timer"):
                self._header._timer.stop()
            for page in self._page_cache.values():
                if hasattr(page, "_timer"):
                    page._timer.stop()
        except Exception:
            pass
        event.accept()

    def show_toast(self, title: str, message: str, toast_type: str = "success"):
        return show_toast(self, title, message, toast_type)

    def _build_ui(self):
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._sidebar = Sidebar(self._navigate)
        root.addWidget(self._sidebar)

        right = QWidget()
        right.setObjectName("rightPanel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        # Retain _header instance for programmatic access / tests, but do NOT add it to layout
        # (Top HeaderBar removed so no page displays it: title, search pill, bell, help, profile)
        self._header = HeaderBar(parent_win=self)
        self._header.setVisible(False)

        # Smooth Animated Stacked Widget
        self._stack = AnimatedStackedWidget(self, duration=200)
        self._stack.setObjectName("pageStack")
        rl.addWidget(self._stack, 1)

        root.addWidget(right, 1)

        # Eagerly instantiate Dashboard at startup
        dash_entry = MENU_ENTRIES["dashboard"]
        dash_page = dash_entry["factory"](self)
        self._stack.addWidget(dash_page)
        self._page_cache["dashboard"] = dash_page
        self._pages = [dash_page]

    def _navigate(self, key_or_idx, nav_target: str = ""):
        if isinstance(key_or_idx, int):
            if 0 <= key_or_idx < len(NAV_ITEMS):
                lbl = NAV_ITEMS[key_or_idx][0].lower().strip()
                key = ALIAS_MAP.get(lbl, "dashboard")
            else:
                key = "dashboard"
        else:
            key = str(key_or_idx)

        if key not in MENU_ENTRIES:
            print(f"[Navigation] Error: key '{key}' not in menu entries.")
            return

        entry = MENU_ENTRIES[key]

        # Lazy creation: create page on first visit and cache it
        if key not in self._page_cache:
            factory = entry["factory"]
            page = factory(self)
            self._stack.addWidget(page)
            self._page_cache[key] = page
            self._pages = list(self._page_cache.values())

        page = self._page_cache[key]
        self._stack.setCurrentWidget(page)

        # Update sidebar active highlights and header breadcrumb
        self._sidebar.set_active(key)
        self._header.set_breadcrumb(entry["breadcrumb"])
        self._header.set_title(entry["label"])

        # Call on_navigated or _refresh/refresh on every visit (including the first)
        if hasattr(page, "on_navigated"):
            page.on_navigated(nav_target or entry["label"])
        elif hasattr(page, "_refresh"):
            page._refresh()
        elif hasattr(page, "refresh"):
            page.refresh()

    def open_user_guide(self, topic: str = "quickstart"):
        """Ensure SettingsPage exists and pop out the non-modal Step-by-Step User Guide."""
        key = "system.settings"
        if key not in self._page_cache and key in MENU_ENTRIES:
            page = MENU_ENTRIES[key]["factory"](self)
            self._stack.addWidget(page)
            self._page_cache[key] = page
            self._pages = list(self._page_cache.values())
        settings_page = self._page_cache.get(key)
        if settings_page and hasattr(settings_page, "_open_help_window"):
            settings_page._open_help_window(topic)

    def go_to_page(self, page_name: str):
        target = page_name.lower().strip()
        if target in ALIAS_MAP:
            key = ALIAS_MAP[target]
        elif target in MENU_ENTRIES:
            key = target
        else:
            matched_key = None
            for k, entry in MENU_ENTRIES.items():
                if entry["label"].lower().strip() == target:
                    matched_key = k
                    break
            if matched_key:
                key = matched_key
            else:
                print(f"[Navigation] Unknown target page: '{page_name}'")
                return

        self._navigate(key, page_name)


def _handle_exception(exctype, value, tb):
    import traceback
    traceback.print_exception(exctype, value, tb)


def _auto_backup_database():
    """Copy falcon_ev.db → backups/falcon_ev_YYYY-MM-DD.db on startup.
    Keeps the last 7 daily backups, deletes older ones automatically.
    """
    import shutil
    from pathlib import Path

    db_path = Path(db.DB_PATH)
    if not db_path.exists():
        return

    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(exist_ok=True)

    today_stamp = datetime.now().strftime("%Y-%m-%d")
    dest = backup_dir / f"falcon_ev_{today_stamp}.db"
    if not dest.exists():
        try:
            shutil.copy2(str(db_path), str(dest))
            print(f"[Backup] Database backed up to {dest.name}")
        except Exception as e:
            print(f"[Backup] Warning: Could not back up database: {e}")

    # Prune: keep only the most-recent 7 backups
    all_backups = sorted(backup_dir.glob("falcon_ev_*.db"), reverse=True)
    for old in all_backups[7:]:
        try:
            old.unlink()
        except Exception:
            pass


class ApplicationWheelGuard(QObject):
    """
    Global event filter that suppresses accidental mouse wheel & trackpad
    scroll increments on all spin boxes and closed combo boxes throughout
    the application, preventing erratic value changes.
    """
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            from PyQt6.QtWidgets import QAbstractSpinBox, QComboBox
            if isinstance(obj, (QAbstractSpinBox, QComboBox)):
                event.ignore()
                return True
            parent = obj.parent() if hasattr(obj, 'parent') else None
            if isinstance(parent, QAbstractSpinBox):
                event.ignore()
                return True
        return super().eventFilter(obj, event)


def main():
    # Set authorization flag for production database access strictly at real application entry point
    os.environ["FALCON_EV_ALLOW_LIVE_DB"] = "1"
    sys.excepthook = _handle_exception

    # Cross-platform application concurrency lock file
    import atexit
    db.create_app_lock()
    atexit.register(db.remove_app_lock)

    try:
        db.initialize_db()
        _auto_backup_database()

        app = QApplication(sys.argv)
        app.setStyle("Fusion")
        app.setApplicationName("Falcon EV Manager")

        wheel_guard = ApplicationWheelGuard(app)
        app.installEventFilter(wheel_guard)
        tbl_guard = ApplicationDynamicTableGuard(app)
        app.installEventFilter(tbl_guard)
        app.setProperty("_dyn_table_guard", tbl_guard)
        app_icon = _load_app_icon()
        if not app_icon.isNull():
            app.setWindowIcon(app_icon)
        app.setStyleSheet(APP_STYLE)

        if sys.platform == "win32":
            font = QFont("Segoe UI", 10)
            if not font.exactMatch():
                font = QFont("Arial", 10)
        else:
            font = QFont("Helvetica Neue", 12)
            if not font.exactMatch():
                font = QFont("Arial", 12)
        app.setFont(font)

        win = MainWindow()
        win.show()
        sys.exit(app.exec())
    finally:
        db.remove_app_lock()


if __name__ == "__main__":
    main()
