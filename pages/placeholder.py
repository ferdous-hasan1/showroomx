"""
pages/placeholder.py — Modern Placeholder for upcoming showroom modules
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame
)
from PyQt6.QtCore import Qt, QSize
import icons


class PlaceholderPage(QWidget):
    """
    Clear, professional 'Coming in next phase' placeholder page.
    Prevents dead buttons and communicates planned capabilities.
    """
    def __init__(self, module_title: str, category_key: str = "purchases",
                 description: str = "", parent_win=None):
        super().__init__()
        self._title_str = module_title
        self._category = category_key
        self._desc = description
        self._parent_win = parent_win
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 40, 40, 40)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setFixedWidth(560)
        card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 16px;
                padding: 36px 32px;
            }
        """)
        cl = QVBoxLayout(card)
        cl.setSpacing(16)
        cl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Icon in circular soft-tinted container
        icon_box = QFrame()
        icon_box.setFixedSize(64, 64)
        icon_box.setStyleSheet("""
            QFrame {
                background-color: #ECFDF5;
                border: 1.5px solid #A7F3D0;
                border-radius: 32px;
            }
        """)
        il = QHBoxLayout(icon_box)
        il.setContentsMargins(0, 0, 0, 0)
        il.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico = QLabel()
        ico.setPixmap(icons.get_pixmap("layers", "#059669", 32))
        ico.setFixedSize(32, 32)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico.setStyleSheet("border: none; background: transparent;")
        il.addWidget(ico)
        cl.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignCenter)

        # Status badge
        badge = QLabel("COMING IN NEXT PHASE")
        badge.setStyleSheet("""
            background-color: #F1F5F9;
            color: #475569;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 1px;
            border-radius: 6px;
            padding: 4px 10px;
            border: 1px solid #E2E8F0;
        """)
        cl.addWidget(badge, 0, Qt.AlignmentFlag.AlignCenter)

        # Title
        title_lbl = QLabel(self._title_str)
        title_lbl.setStyleSheet("font-size: 22px; font-weight: 800; color: #0F172A; border: none; background: transparent;")
        cl.addWidget(title_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        # Description
        desc_text = self._desc or f"The {self._title_str} module is being rolled out in the next development sprint."
        desc_lbl = QLabel(desc_text)
        desc_lbl.setWordWrap(True)
        desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc_lbl.setStyleSheet("font-size: 13px; color: #64748B; font-weight: 500; border: none; background: transparent;")
        cl.addWidget(desc_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        cl.addSpacing(10)

        # Action button to navigate back
        btn_box = QHBoxLayout()
        btn_box.setSpacing(12)
        btn_box.setAlignment(Qt.AlignmentFlag.AlignCenter)

        if "purchases" in self._category.lower():
            back_btn = QPushButton("  Go to Purchase Overview")
            back_btn.setIcon(icons.get_icon("shopping_bag", "#059669", "#FFFFFF"))
            back_btn.clicked.connect(lambda: self._go("purchases.overview"))
        elif "suppliers" in self._category.lower():
            back_btn = QPushButton("  Go to Supplier Directory")
            back_btn.setIcon(icons.get_icon("suppliers", "#059669", "#FFFFFF"))
            back_btn.clicked.connect(lambda: self._go("suppliers.directory"))
        else:
            back_btn = QPushButton("  Go to Dashboard")
            back_btn.setIcon(icons.get_icon("dashboard", "#059669", "#FFFFFF"))
            back_btn.clicked.connect(lambda: self._go("dashboard"))

        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.setStyleSheet("""
            QPushButton {
                background-color: #046A47;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 700;
                border-radius: 8px;
                padding: 10px 20px;
                border: none;
            }
            QPushButton:hover {
                background-color: #058459;
            }
        """)
        btn_box.addWidget(back_btn)
        cl.addLayout(btn_box)

        root.addWidget(card)

    def _go(self, key: str):
        if self._parent_win and hasattr(self._parent_win, "go_to_page"):
            self._parent_win.go_to_page(key)

    def on_navigated(self, target: str = ""):
        pass

    def _refresh(self):
        pass
