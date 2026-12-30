"""
ui_utils.py — Shared PyQt6 widgets and helpers for Falcon EV Showroom.
"""
import os

from PyQt6.QtCore import Qt, QEvent, QPointF, QObject, QTimer, QRect
from PyQt6.QtGui import QMouseEvent, QFontMetrics
from PyQt6.QtWidgets import (
    QDateEdit, QCalendarWidget, QLineEdit, QApplication, QTableWidget, QHeaderView,
    QLabel, QPushButton, QCheckBox, QAbstractSpinBox, QComboBox
)

import icons


class DropdownCalendarEdit(QDateEdit):
    """Date picker with a generous, dark-header dropdown calendar popup."""

    def __init__(self, date_val=None, parent=None, width: int = 150, height: int = 30,
                 display_format: str = "dd MMM yyyy"):
        if date_val is not None and not isinstance(date_val, type(self)):
            super().__init__(date_val, parent)
        else:
            super().__init__(parent)
        self.setCalendarPopup(True)
        self.setDisplayFormat(display_format)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if height:
            self.setFixedHeight(height)
        if width:
            self.setFixedWidth(width)

        cal = self.calendarWidget()
        if cal:
            cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
            cal.setMinimumSize(320, 260)
            cal.setStyleSheet("""
                QCalendarWidget {
                    background-color: #FFFFFF;
                    border: 1px solid #CBD5E1;
                    border-radius: 8px;
                }
                QCalendarWidget QWidget#qt_calendar_navigationbar {
                    background-color: #0B1329;
                    border-top-left-radius: 8px;
                    border-top-right-radius: 8px;
                    min-height: 40px;
                }
                QCalendarWidget QToolButton {
                    color: #F8FAFC;
                    background-color: transparent;
                    font-size: 13px;
                    font-weight: 700;
                    border: none;
                    border-radius: 4px;
                    padding: 4px 10px;
                    min-height: 26px;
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
                    font-size: 12px;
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
            """)

        le = self.findChild(QLineEdit)
        if le:
            le.setCursor(Qt.CursorShape.PointingHandCursor)
            act = le.addAction(
                icons.get_icon("calendar", "#059669", "#059669", 14),
                QLineEdit.ActionPosition.LeadingPosition,
            )
            act.triggered.connect(self.showCalendarPopup)
            le.installEventFilter(self)

        arrow_svg = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "assets",
            "chevron_down.svg",
        ).replace("\\", "/")

        self.setStyleSheet(f"""
            QDateEdit {{
                background-color: #FFFFFF;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding-left: 2px;
                padding-right: 22px;
                font-size: 12px;
                font-weight: 600;
                color: #0F172A;
            }}
            QDateEdit:hover {{
                border-color: #059669;
            }}
            QDateEdit:focus {{
                border: 1.5px solid #059669;
            }}
            QDateEdit::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 22px;
                border-left: 1px solid #E2E8F0;
                border-top-right-radius: 5px;
                border-bottom-right-radius: 5px;
                background-color: #F8FAFC;
            }}
            QDateEdit::drop-down:hover {{
                background-color: #F1F5F9;
            }}
            QDateEdit::down-arrow {{
                image: url("{arrow_svg}");
                width: 10px;
                height: 10px;
            }}
        """)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            self.showCalendarPopup()
            return True
        return super().eventFilter(obj, event)

    def showCalendarPopup(self):
        cal = self.calendarWidget()
        if cal and not cal.isVisible():
            arrow_pos = QPointF(self.width() - 8, self.height() / 2)
            evt_press = QMouseEvent(
                QEvent.Type.MouseButtonPress, arrow_pos,
                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            evt_release = QMouseEvent(
                QEvent.Type.MouseButtonRelease, arrow_pos,
                Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(self, evt_press)
            QApplication.sendEvent(self, evt_release)


def ensure_header_widths(tbl: QTableWidget, widths: list[tuple[int, int]] | None = None,
                         pad: int = 10, fixed: bool = True):
    """Set each column width to at least header sectionSizeHint(col) + pad so labels never clip."""
    hdr = tbl.horizontalHeader()
    mode = QHeaderView.ResizeMode.Fixed if fixed else QHeaderView.ResizeMode.Interactive
    if widths is None:
        for c in range(tbl.columnCount()):
            w = max(tbl.columnWidth(c), hdr.sectionSizeHint(c) + pad)
            hdr.setSectionResizeMode(c, mode)
            tbl.setColumnWidth(c, w)
    else:
        for c, base_w in widths:
            w = max(base_w, hdr.sectionSizeHint(c) + pad)
            hdr.setSectionResizeMode(c, mode)
            tbl.setColumnWidth(c, w)


_UTILITY_HEADER_NAMES = {"", "#", "del", "select", "action", "actions"}
_WRAP_FRIENDLY_HINTS = (
    "supplier", "customer", "product", "item", "description", "notes",
    "address", "model", "name", "reason", "vehicle", "particulars", "remarks",
)


def fit_table_dynamically(tbl: QTableWidget):
    """Fit columns proportionally across the table viewport and expand row heights for wrapped text & row widgets."""
    if not isinstance(tbl, QTableWidget) or tbl.property("_dyn_custom") or tbl.property("_dyn_skip"):
        return
    if tbl.property("_dyn_fitting"):
        return
    cols = tbl.columnCount()
    if cols <= 0 or not tbl.isVisible():
        return
    vw = tbl.viewport().width()
    if vw < 120:
        return

    tbl.setProperty("_dyn_fitting", True)
    try:
        hdr = tbl.horizontalHeader()
        vh = tbl.verticalHeader()
        hdr_texts = [
            (tbl.horizontalHeaderItem(c).text().strip() if tbl.horizontalHeaderItem(c) else "")
            for c in range(cols)
        ]
        sig = (cols, tuple(hdr_texts))

        if tbl.property("_dyn_orig_sig") != sig:
            orig_modes = [hdr.sectionResizeMode(c) for c in range(cols)]
            orig_widths = [tbl.columnWidth(c) for c in range(cols)]
            min_row_h = max(36, vh.defaultSectionSize() or 38)
            tbl.setProperty("_dyn_orig_sig", sig)
            tbl.setProperty("_dyn_orig_modes", orig_modes)
            tbl.setProperty("_dyn_orig_widths", orig_widths)
            tbl.setProperty("_dyn_min_row_h", min_row_h)
        else:
            orig_modes = tbl.property("_dyn_orig_modes")
            orig_widths = tbl.property("_dyn_orig_widths")
            min_row_h = tbl.property("_dyn_min_row_h") or 36

        hdr.setStretchLastSection(False)

        row_count = tbl.rowCount()
        rows_to_scan = min(row_count, 80)
        natural = [0] * cols
        hdr_mins = [0] * cols
        widget_mins = [0] * cols
        is_utility = [False] * cols
        is_wrap_col = [False] * cols
        row_widget_floor = [0] * row_count

        has_stretch = any(
            not tbl.isColumnHidden(c) and orig_modes[c] == QHeaderView.ResizeMode.Stretch
            for c in range(cols)
        )

        # Measure true unwrapped item text width cleanly (without wordWrap narrowing interference)
        was_wrapping = tbl.wordWrap()
        if was_wrapping:
            tbl.setWordWrap(False)
        base_fm = tbl.fontMetrics()

        try:
            for c in range(cols):
                if tbl.isColumnHidden(c):
                    continue

                h_txt_l = hdr_texts[c].lower()
                hdr_w = hdr.sectionSizeHint(c) + 10
                is_wrap_col[c] = any(tok in h_txt_l for tok in _WRAP_FRIENDLY_HINTS)

                w_min = 0
                item_w = 0
                has_controls = False

                for r in range(rows_to_scan):
                    it = tbl.item(r, c)
                    if it is not None:
                        txt = it.text() or ""
                        if txt:
                            it_font = it.font()
                            fm = QFontMetrics(it_font) if it_font.pointSize() > 0 else base_fm
                            max_line = max((fm.horizontalAdvance(ln) for ln in txt.splitlines()), default=0)
                            item_w = max(item_w, max_line + 20)

                    cw = tbl.cellWidget(r, c)
                    if cw is not None:
                        sh = cw.sizeHint()
                        msh = cw.minimumSizeHint()
                        w_min = max(w_min, sh.width() + 20, msh.width() + 20)
                        cw_has_ctrl = isinstance(
                            cw, (QPushButton, QCheckBox, QLineEdit, QAbstractSpinBox, QComboBox)
                        ) or bool(
                            cw.findChildren((QPushButton, QCheckBox, QLineEdit, QAbstractSpinBox, QComboBox))
                        )
                        if cw_has_ctrl:
                            has_controls = True
                            row_widget_floor[r] = max(row_widget_floor[r], max(sh.height(), msh.height(), 32) + 16, 48)
                        else:
                            row_widget_floor[r] = max(row_widget_floor[r], max(sh.height(), msh.height()) + 14)

                        lbls = [cw] if isinstance(cw, QLabel) else cw.findChildren(QLabel)
                        for lb in lbls:
                            ltxt = lb.text() or ""
                            if ltxt and "<" not in ltxt and "\n" not in ltxt and len(ltxt) <= 36:
                                fm_w = lb.fontMetrics().horizontalAdvance(ltxt) + 30
                                w_min = max(w_min, fm_w)

                if row_count > 0:
                    item_w = max(item_w, tbl.sizeHintForColumn(c) + 8)

                # Cap super-long prose so extreme notes wrap instead of forcing massive scroll
                if is_wrap_col[c]:
                    item_w = min(item_w, 300)
                else:
                    item_w = min(item_w, 270)

                orig_m = orig_modes[c]
                orig_w = orig_widths[c]
                util_fixed = (
                    h_txt_l in _UTILITY_HEADER_NAMES
                    or (orig_m == QHeaderView.ResizeMode.Fixed and (orig_w <= 64 or has_controls or has_stretch))
                )
                is_utility[c] = util_fixed

                if util_fixed:
                    floor_w = max(32 if h_txt_l in {"", "#"} else hdr_w, w_min or orig_w)
                else:
                    floor_w = max(hdr_w, 54)
                hdr_mins[c] = max(hdr_w, 54 if not util_fixed else 32)
                widget_mins[c] = w_min
                nat_w = max(
                    floor_w,
                    widget_mins[c],
                    item_w,
                    orig_w if (orig_m == QHeaderView.ResizeMode.Fixed and not has_controls) else 0,
                )
                natural[c] = nat_w
        finally:
            tbl.setWordWrap(True)

        active_cols = [c for c in range(cols) if not tbl.isColumnHidden(c)]
        if not active_cols:
            return

        final_w = list(natural)
        tot = sum(final_w[c] for c in active_cols)

        if tot < vw:
            extra = vw - tot
            if has_stretch:
                exp_cols = [
                    c for c in active_cols
                    if orig_modes[c] == QHeaderView.ResizeMode.Stretch and not is_utility[c]
                ]
            else:
                exp_cols = [c for c in active_cols if not is_utility[c]]
            if not exp_cols:
                exp_cols = [c for c in active_cols if not is_utility[c]] or active_cols

            weights = [
                max(1, final_w[c] * (2 if (orig_modes[c] == QHeaderView.ResizeMode.Stretch or is_wrap_col[c]) else 1))
                for c in exp_cols
            ]
            tot_w = sum(weights)
            adds = [int(extra * w / tot_w) for w in weights]
            rem = extra - sum(adds)
            if rem > 0:
                widest_idx = max(range(len(exp_cols)), key=lambda idx: weights[idx])
                adds[widest_idx] += rem
            for c, add in zip(exp_cols, adds):
                final_w[c] += add
        elif tot > vw:
            # Trim ONLY wrap-eligible text columns down toward a readable >=150px floor so codes/amounts never crop
            shrinkable = [
                c for c in active_cols
                if not is_utility[c] and is_wrap_col[c] and final_w[c] > max(hdr_mins[c], widget_mins[c], 150)
            ]
            if shrinkable:
                excess = tot - vw
                caps = [final_w[c] - max(hdr_mins[c], widget_mins[c], 150) for c in shrinkable]
                tot_cap = sum(caps)
                if tot_cap > 0:
                    take_total = min(excess, tot_cap)
                    takes = [int(take_total * cap / tot_cap) for cap in caps]
                    rem_take = take_total - sum(takes)
                    if rem_take > 0:
                        for idx in sorted(range(len(shrinkable)), key=lambda i: caps[i] - takes[i], reverse=True):
                            if rem_take <= 0:
                                break
                            avail = caps[idx] - takes[idx]
                            if avail > 0:
                                step = min(avail, rem_take)
                                takes[idx] += step
                                rem_take -= step
                    for c, tk in zip(shrinkable, takes):
                        final_w[c] -= tk

        for c in active_cols:
            if is_utility[c]:
                hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            else:
                hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
            if tbl.columnWidth(c) != final_w[c]:
                tbl.setColumnWidth(c, final_w[c])

        tbl.setWordWrap(True)
        vh.setMinimumSectionSize(min_row_h)
        tbl.updateGeometries()
        tbl.resizeRowsToContents()

        # Ensure wrapped multi-line items and action/input cellWidgets get exact unclipped vertical height
        text_wrap_flag = int(Qt.TextFlag.TextWordWrap)
        for r in range(row_count):
            floor_h = row_widget_floor[r]
            for c in active_cols:
                it = tbl.item(r, c)
                if it is not None and r < rows_to_scan:
                    txt = it.text() or ""
                    if txt:
                        it_font = it.font()
                        fm = QFontMetrics(it_font) if it_font.pointSize() > 0 else base_fm
                        avail_w = max(40, final_w[c] - 18)
                        br = fm.boundingRect(QRect(0, 0, avail_w, 2000), text_wrap_flag, txt)
                        floor_h = max(floor_h, br.height() + 14)
                if floor_h == 0 and r >= rows_to_scan:
                    cw = tbl.cellWidget(r, c)
                    if cw is not None:
                        sh = cw.sizeHint()
                        msh = cw.minimumSizeHint()
                        floor_h = max(floor_h, max(sh.height(), msh.height(), 32) + 16)
            if floor_h > tbl.rowHeight(r):
                vh.resizeSection(r, floor_h)
    finally:
        tbl.setProperty("_dyn_fitting", False)


class _TableDynamicAdapter(QObject):
    """Maintains debounced fit_table_dynamically updates on resize and model edits."""

    def __init__(self, tbl: QTableWidget):
        super().__init__(tbl)
        self._tbl = tbl
        self._alive = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._run_fit)

        tbl.destroyed.connect(self._on_destroyed)
        tbl.viewport().installEventFilter(self)
        mdl = tbl.model()
        if mdl is not None:
            for sig_name in ("rowsInserted", "rowsRemoved", "modelReset", "layoutChanged", "dataChanged"):
                sig = getattr(mdl, sig_name, None)
                if sig is not None:
                    sig.connect(self._schedule)

    def _on_destroyed(self, *_args):
        self._alive = False
        self._timer.stop()

    def _schedule(self, *_args):
        if not self._alive:
            return
        try:
            if not self._tbl.property("_dyn_fitting"):
                self._timer.start()
        except RuntimeError:
            self._alive = False

    def _run_fit(self):
        if not self._alive:
            return
        try:
            fit_table_dynamically(self._tbl)
        except RuntimeError:
            self._alive = False

    def eventFilter(self, obj, event):
        if not self._alive:
            return False
        try:
            if event.type() == QEvent.Type.Resize and obj is self._tbl.viewport():
                self._schedule()
        except RuntimeError:
            self._alive = False
            return False
        return super().eventFilter(obj, event)


class ApplicationDynamicTableGuard(QObject):
    """Application-wide event filter making every QTableWidget dynamically size columns and rows."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QTableWidget):
            if (
                not obj.objectName().startswith("qt_")
                and not obj.property("_dyn_custom")
                and not obj.property("_dyn_skip")
            ):
                if not obj.property("_dyn_adapter"):
                    adapter = _TableDynamicAdapter(obj)
                    obj.setProperty("_dyn_adapter", adapter)
                obj.property("_dyn_adapter")._schedule()
        return super().eventFilter(obj, event)
