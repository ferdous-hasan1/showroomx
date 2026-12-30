"""
pdf_invoice.py — Professional Tax Invoice generation for Falcon EV Showroom.
Supports 3 Distinct Premium A4 Print Designs:
1. Classic Emerald (Falcon Signature EV Deep Emerald Green)
2. Modern Sapphire (Tech Cobalt & Clean Minimalist Slate)
3. Prestige Luxury (Executive Dealership Onyx Charcoal & Warm Amber Gold)
"""
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Any
import os
import sys

from reportlab.lib.pagesizes import A4, letter, legal, landscape
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph,
    Spacer, HRFlowable, Image as RLImage, KeepTogether
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT, TA_LEFT

import database as db

INVOICES_DIR = db.APP_DIR / "invoices"
INVOICES_DIR.mkdir(exist_ok=True)

def _get_assets_dir() -> Path:
    if hasattr(sys, '_MEIPASS'):
        p = Path(sys._MEIPASS) / "assets"
        if p.exists():
            return p
    if getattr(sys, 'frozen', False):
        p = Path(sys.executable).parent / "assets"
        if p.exists():
            return p
    return Path(__file__).parent / "assets"

# ── Template Design Identifiers ───────────────────────────────────────────────
TEMPLATE_CLASSIC_EMERALD = "classic_emerald"
TEMPLATE_MODERN_SAPPHIRE = "modern_sapphire"
TEMPLATE_PRESTIGE_GOLD   = "prestige_gold"

AVAILABLE_TEMPLATES = [
    {
        "id": TEMPLATE_CLASSIC_EMERALD,
        "name": "Classic Emerald",
        "description": "Falcon Signature EV Green — Official Showroom Standard",
        "accent_color": "#065F46"
    },
    {
        "id": TEMPLATE_MODERN_SAPPHIRE,
        "name": "Modern Sapphire",
        "description": "Tech Cobalt & Clean Slate — Minimalist Borderless Layout",
        "accent_color": "#1D4ED8"
    },
    {
        "id": TEMPLATE_PRESTIGE_GOLD,
        "name": "Prestige Luxury",
        "description": "Onyx Charcoal & Amber Gold — Executive Dealership Certificate",
        "accent_color": "#B45309"
    },
]


def normalize_template_id(val: Optional[str]) -> str:
    """Normalizes any template identifier, name or alias to canonical ID."""
    if not val:
        return TEMPLATE_CLASSIC_EMERALD
    v = str(val).strip().lower().replace("-", "_").replace(" ", "_")
    if "sapphire" in v or "blue" in v or "modern" in v:
        return TEMPLATE_MODERN_SAPPHIRE
    if "gold" in v or "prestige" in v or "luxury" in v or "charcoal" in v:
        return TEMPLATE_PRESTIGE_GOLD
    return TEMPLATE_CLASSIC_EMERALD


# ── Color Palettes ────────────────────────────────────────────────────────────

# 1. Classic Emerald (Signature)
BRAND_COLOR = colors.HexColor("#065F46")   # Deep Emerald EV Green
ACCENT      = colors.HexColor("#F0FDF4")   # Soft mint background
BORDER_COL  = colors.HexColor("#E2E8F0")
TEXT_DARK   = colors.HexColor("#0F172A")
GRAY        = colors.HexColor("#64748B")

# 2. Modern Sapphire (High-Tech)
SAPPHIRE_PRIMARY = colors.HexColor("#1D4ED8")   # Royal Cobalt Blue
SAPPHIRE_ACCENT  = colors.HexColor("#0284C7")   # Sky Cyan Accent
SAPPHIRE_BG      = colors.HexColor("#F0F9FF")   # Pale Ice Blue
SAPPHIRE_CARD    = colors.HexColor("#F8FAFC")   # Crisp Card Fill
SAPPHIRE_BORDER  = colors.HexColor("#E2E8F0")
SAPPHIRE_LINE    = colors.HexColor("#93C5FD")

# 3. Prestige Gold (Luxury Executive)
GOLD_PRIMARY     = colors.HexColor("#0F172A")   # Onyx Charcoal
GOLD_ACCENT      = colors.HexColor("#B45309")   # Warm Amber Gold
GOLD_AMBER       = colors.HexColor("#D97706")   # Vibrant Gold
GOLD_LIGHT       = colors.HexColor("#FFFBEB")   # Warm Cream Tint
GOLD_MEDALLION   = colors.HexColor("#FEF3C7")   # Gold Seal Background
GOLD_BORDER      = colors.HexColor("#D97706")
GOLD_TEXT_MUTED  = colors.HexColor("#78350F")


# ── Context Extraction Helper ────────────────────────────────────────────────

def _prepare_invoice_context(invoice: dict, customer: dict, items: list) -> Dict[str, Any]:
    """Extracts and normalizes all showroom, invoice, customer, and tax details."""
    cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
    c_name       = cfg.get("company_name", "FALCON EV MOTORS")
    c_tagline    = cfg.get("tagline", "Authorized Electric Scooter Showroom & Service Center")
    c_addr       = cfg.get("address", "104 Falcon Avenue, EV Tech Park")
    c_city       = cfg.get("city_state", "Pune, Maharashtra - 411001")
    c_phone      = cfg.get("phone", "+91 98765 43210")
    c_email      = cfg.get("email", "sales@falconev.com")
    c_gstin      = cfg.get("gstin", "27AAACF1234A1Z5")
    c_state_code = cfg.get("state_code", "27 (MH)")
    b_name       = cfg.get("bank_name", "HDFC Bank Ltd")
    b_acc        = cfg.get("bank_account", "50200012345678")
    b_ifsc       = cfg.get("bank_ifsc", "HDFC0001234")
    upi_id       = cfg.get("upi_id", "falconev@hdfcbank")
    terms_raw    = cfg.get("warranty_terms", "1. Battery warranty valid only with authorized OEM chargers.\n2. Vehicle registration and insurance subject to State RTO approval.\n3. Goods once sold will not be returned.")
    terms_html   = terms_raw.replace("\n", "<br/>")

    full_addr = f"{c_addr}, {c_city}" if c_city else c_addr

    # Logo search
    assets_dir = _get_assets_dir()
    logo_file = None
    for cand in ["logo_transparent.png", "logo.png", "falcon_logo.png"]:
        p = assets_dir / cand
        if p.exists():
            logo_file = str(p)
            break

    # Customer info
    cust_name  = customer.get("name") or "Walk-in Customer"
    cust_phone = customer.get("phone") or "—"
    cust_email = customer.get("email") or "—"
    cust_addr  = customer.get("address") or "—"
    cust_gstin = customer.get("gstin") or "Unregistered / Consumer"

    # Invoice metadata
    inv_no     = invoice.get("invoice_no", "DRAFT")
    inv_date   = invoice.get("created_at", datetime.now().strftime("%Y-%m-%d %H:%M"))[:16]
    pay_method = invoice.get("payment_method", "Cash")
    status     = invoice.get("status", "Paid")

    # EV specs
    has_ev_specs = any(
        invoice.get(k) for k in ["chassis_no", "motor_no", "battery_serial", "charger_serial", "color", "financer_name"]
    )
    chassis_str   = invoice.get("chassis_no") or "—"
    motor_str     = invoice.get("motor_no") or "—"
    battery_str   = invoice.get("battery_serial") or "—"
    charger_str   = invoice.get("charger_serial") or "—"
    color_str     = invoice.get("color") or "—"
    key_str       = invoice.get("key_no") or "—"
    fin_str       = invoice.get("financer_name") or ""
    loan_ref      = invoice.get("loan_app_no") or ""
    hypothecation = f"{fin_str} (Ref: {loan_ref})" if fin_str else "Direct Purchase / None"

    # Calculations
    subtotal = float(invoice.get("subtotal", 0) or 0)
    discount = float(invoice.get("discount", 0) or 0)
    tax_rate = float(invoice.get("tax_rate", 0) or 0)
    tax_amt  = float(invoice.get("tax_amount", 0) or 0)
    total    = float(invoice.get("total", 0) or 0)
    paid     = float(invoice.get("paid_amount", 0) or 0)
    bal_due  = max(0.0, total - paid)

    half_rate = tax_rate / 2.0
    half_amt  = tax_amt / 2.0

    # Multi-tender payment rows
    inv_id = invoice.get("id")
    tender_rows = []
    if inv_id:
        try:
            tender_rows = db.fetchall("""
                SELECT pt.tender_type, pt.amount_paise
                FROM payment_allocations pa
                JOIN payment_tenders pt ON pt.receipt_id = pa.receipt_id
                WHERE pa.invoice_id = ?
                ORDER BY pt.id ASC
            """, (inv_id,))
        except Exception:
            tender_rows = []

    tender_name_map = {
        "CASH": "Cash",
        "UPI": "UPI",
        "BANK_TRANSFER": "Bank Transfer",
        "CARD": "Card (POS)",
        "FINANCE_DISBURSEMENT": "Finance (Loan)"
    }

    return {
        "c_name": c_name, "c_tagline": c_tagline, "c_addr": c_addr, "c_city": c_city,
        "c_phone": c_phone, "c_email": c_email, "c_gstin": c_gstin, "c_state_code": c_state_code,
        "full_addr": full_addr, "b_name": b_name, "b_acc": b_acc, "b_ifsc": b_ifsc,
        "upi_id": upi_id, "terms_raw": terms_raw, "terms_html": terms_html,
        "logo_file": logo_file,
        "cust_name": cust_name, "cust_phone": cust_phone, "cust_email": cust_email,
        "cust_addr": cust_addr, "cust_gstin": cust_gstin,
        "inv_no": inv_no, "inv_date": inv_date, "pay_method": pay_method, "status": status,
        "has_ev_specs": has_ev_specs, "chassis_str": chassis_str, "motor_str": motor_str,
        "battery_str": battery_str, "charger_str": charger_str, "color_str": color_str,
        "key_str": key_str, "hypothecation": hypothecation,
        "subtotal": subtotal, "discount": discount, "tax_rate": tax_rate, "tax_amt": tax_amt,
        "total": total, "paid": paid, "bal_due": bal_due, "half_rate": half_rate, "half_amt": half_amt,
        "is_on_road": bool(invoice.get("is_on_road")),
        "ex_show": float(invoice.get("ex_showroom", 0) or subtotal),
        "rto": float(invoice.get("rto_charges", 0) or 0),
        "ins": float(invoice.get("insurance_charges", 0) or 0),
        "rsa": float(invoice.get("rsa_warranty_charges", 0) or 0),
        "acc": float(invoice.get("accessories_charges", 0) or 0),
        "subsidy": float(invoice.get("subsidy_discount", 0) or 0),
        "tender_rows": tender_rows, "tender_name_map": tender_name_map,
        "items": items, "raw_invoice": invoice, "raw_customer": customer
    }


def _build_totals_table_data(ctx: Dict[str, Any]) -> List[List[str]]:
    """Generates financial summary rows (subtotal, taxes, grand total, payments)."""
    subtotal = ctx["subtotal"]
    discount = ctx["discount"]
    tax_rate = ctx["tax_rate"]
    total    = ctx["total"]
    paid     = ctx["paid"]
    bal_due  = ctx["bal_due"]
    half_rate = ctx["half_rate"]
    half_amt  = ctx["half_amt"]

    if ctx["is_on_road"]:
        totals = [["Ex-Showroom Price", f"Rs. {ctx['ex_show']:,.2f}"]]
        if ctx["rto"] > 0: totals.append(["RTO & Road Tax", f"+ Rs. {ctx['rto']:,.2f}"])
        if ctx["ins"] > 0: totals.append(["5-Yr Insurance", f"+ Rs. {ctx['ins']:,.2f}"])
        if ctx["rsa"] > 0: totals.append(["RSA & Warranty", f"+ Rs. {ctx['rsa']:,.2f}"])
        if ctx["acc"] > 0: totals.append(["Accessories Kit", f"+ Rs. {ctx['acc']:,.2f}"])
        if ctx["subsidy"] > 0: totals.append(["Govt EV Subsidy", f"- Rs. {ctx['subsidy']:,.2f}"])
        if discount > 0: totals.append(["Special Discount", f"- Rs. {discount:,.2f}"])
    else:
        totals = [["Taxable Subtotal", f"Rs. {subtotal:,.2f}"]]
        if discount > 0: totals.append(["Special Discount", f"- Rs. {discount:,.2f}"])

    if tax_rate > 0:
        totals.append([f"CGST ({half_rate:.1f}%)", f"+ Rs. {half_amt:,.2f}"])
        totals.append([f"SGST ({half_rate:.1f}%)", f"+ Rs. {half_amt:,.2f}"])
    else:
        totals.append(["Tax / GST (0%)", "Rs. 0.00"])

    grand_total_idx = len(totals)
    totals.append(["GRAND TOTAL", f"Rs. {total:,.2f}"])

    tenders = ctx["tender_rows"]
    t_map = ctx["tender_name_map"]
    if tenders and len(tenders) > 1:
        for tr in tenders:
            raw_tt = tr["tender_type"]
            t_label = t_map.get(raw_tt, raw_tt.title())
            t_amt = float(tr["amount_paise"]) / 100.0 if tr.get("amount_paise") is not None else float(tr.get("amount") or 0)
            totals.append([f"Paid ({t_label})", f"Rs. {t_amt:,.2f}"])
        totals.append(["Total Amount Paid", f"Rs. {paid:,.2f}"])
    elif tenders and len(tenders) == 1:
        raw_tt = tenders[0]["tender_type"]
        t_label = t_map.get(raw_tt, raw_tt.title())
        totals.append([f"Amount Paid ({t_label})", f"Rs. {paid:,.2f}"])
    else:
        pm = str(ctx["pay_method"] or "Cash").strip()
        totals.append([f"Amount Paid ({pm})", f"Rs. {paid:,.2f}"])

    totals.append(["Balance Due", f"Rs. {bal_due:,.2f}"])
    return totals, grand_total_idx


# ══════════════════════════════════════════════════════════════════════════════
# TEMPLATE 1: CLASSIC EMERALD (Signature Falcon EV Green)
# ══════════════════════════════════════════════════════════════════════════════

def _build_emerald_story(ctx: Dict[str, Any]) -> List[Any]:
    story = []

    brand_style = ParagraphStyle("e_brand", fontSize=18, leading=20, textColor=BRAND_COLOR, fontName="Helvetica-Bold")
    brand_sub   = ParagraphStyle("e_brand_sub", fontSize=8, leading=10.5, textColor=GRAY, fontName="Helvetica")
    sec_hdr     = ParagraphStyle("e_sec_hdr", fontSize=9, leading=11, textColor=BRAND_COLOR, fontName="Helvetica-Bold", spaceAfter=2)
    info_body   = ParagraphStyle("e_info_body", fontSize=8.5, leading=12, textColor=TEXT_DARK, fontName="Helvetica")
    item_title  = ParagraphStyle("e_item_title", fontSize=8.5, leading=11, textColor=TEXT_DARK, fontName="Helvetica-Bold")
    terms_style = ParagraphStyle("e_terms", fontSize=7, leading=9.5, textColor=GRAY, fontName="Helvetica")

    logo_file = ctx["logo_file"]
    meta_p = Paragraph(
        f"<font size=14 color='#0F172A'><b>TAX INVOICE</b></font><br/>"
        f"Invoice #: <b>{ctx['inv_no']}</b><br/>"
        f"Date: <b>{ctx['inv_date']}</b><br/>"
        f"Payment Mode: <b>{ctx['pay_method']}</b><br/>"
        f"Status: <b>{ctx['status']}</b>",
        ParagraphStyle("e_meta", fontSize=8.5, leading=12, alignment=TA_RIGHT, textColor=TEXT_DARK)
    )

    if logo_file and os.path.exists(logo_file):
        logo_img = RLImage(logo_file, width=22 * mm, height=22 * mm)
        hdr_data = [[
            logo_img,
            Paragraph(
                f"<font size=14 color='#065F46'><b>{ctx['c_name'].upper()}</b></font><br/>"
                f"<font size=7.5 color='#64748B'>{ctx['c_tagline']}</font><br/>"
                f"<font size=8 color='#334155'>Showroom: {ctx['full_addr']}<br/>"
                f"GSTIN: <b>{ctx['c_gstin']}</b> &nbsp;|&nbsp; State Code: {ctx['c_state_code']}<br/>"
                f"Phone: {ctx['c_phone']} &nbsp;|&nbsp; Email: {ctx['c_email']}</font>",
                brand_sub
            ),
            meta_p
        ]]
        hdr_tbl = Table(hdr_data, colWidths=[24 * mm, 98 * mm, 60 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))
    else:
        hdr_data = [
            [Paragraph(f"{ctx['c_name'].upper()}", brand_style), Paragraph("TAX INVOICE", ParagraphStyle("t", fontSize=15, leading=17, textColor=TEXT_DARK, fontName="Helvetica-Bold", alignment=TA_RIGHT))],
            [
                Paragraph(f"{ctx['c_tagline']}<br/>Showroom: {ctx['full_addr']}<br/>GSTIN: <b>{ctx['c_gstin']}</b> &nbsp;|&nbsp; State Code: {ctx['c_state_code']}<br/>Phone: {ctx['c_phone']} &nbsp;|&nbsp; Email: {ctx['c_email']}", brand_sub),
                Paragraph(f"Invoice #: <b>{ctx['inv_no']}</b><br/>Date: <b>{ctx['inv_date']}</b><br/>Payment Mode: <b>{ctx['pay_method']}</b><br/>Status: <b>{ctx['status']}</b>", ParagraphStyle("e_m_sub", fontSize=8.5, leading=12, alignment=TA_RIGHT, textColor=TEXT_DARK))
            ]
        ]
        hdr_tbl = Table(hdr_data, colWidths=[105 * mm, 77 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))

    story.append(hdr_tbl)
    story.append(Spacer(1, 3 * mm))
    story.append(HRFlowable(width="100%", thickness=1.5, color=BRAND_COLOR, spaceAfter=8))

    # Customer & Vehicle Details
    bill_data = [
        [Paragraph("<b>CUSTOMER / BILL TO:</b>", sec_hdr), Paragraph("<b>DELIVERY & VEHICLE DETAILS:</b>", sec_hdr)],
        [
            Paragraph(f"Name: <b>{ctx['cust_name']}</b><br/>Phone: {ctx['cust_phone']}<br/>Email: {ctx['cust_email']}<br/>Address: {ctx['cust_addr']}<br/>Customer GSTIN: {ctx['cust_gstin']}", info_body),
            Paragraph("Place of Supply: Showroom Counter / Direct Delivery<br/>Vehicle Category: Zero-Emission Electric Vehicle (EV)<br/>Battery & Motor Warranty: 3 Years Comprehensive<br/>Road Tax: As per State EV Policy Exemption", info_body)
        ]
    ]
    bill_tbl = Table(bill_data, colWidths=[91 * mm, 91 * mm])
    bill_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(bill_tbl)
    story.append(Spacer(1, 3 * mm))

    # EV Specs Box
    if ctx["has_ev_specs"]:
        ev_spec_rows = [
            [Paragraph("<b>VEHICLE TECHNICAL IDENTIFICATION & WARRANTY SPECIFICATIONS (RTO COMPLIANT)</b>", sec_hdr), ""],
            [
                Paragraph(f"Chassis / VIN No: <b>{ctx['chassis_str']}</b><br/>Motor Number: <b>{ctx['motor_str']}</b><br/>Vehicle Color: <b>{ctx['color_str']}</b> &nbsp;|&nbsp; Key No: <b>{ctx['key_str']}</b>", info_body),
                Paragraph(f"Battery Serial No: <b>{ctx['battery_str']}</b><br/>Charger Serial No: <b>{ctx['charger_str']}</b><br/>Hypothecated To (Financer): <b>{ctx['hypothecation']}</b>", info_body)
            ]
        ]
        ev_tbl = Table(ev_spec_rows, colWidths=[91 * mm, 91 * mm])
        ev_tbl.setStyle(TableStyle([
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ECFDF5")),
            ("BACKGROUND", (0, 1), (-1, -1), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#A7F3D0")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(ev_tbl)
        story.append(Spacer(1, 3 * mm))

    # Items Table
    col_headers = [
        Paragraph("<b>#</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_CENTER)),
        Paragraph("<b>ITEM DESCRIPTION & SPECIFICATION</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white)),
        Paragraph("<b>HSN</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_CENTER)),
        Paragraph("<b>QTY</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_CENTER)),
        Paragraph("<b>RATE (Rs.)</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_RIGHT)),
        Paragraph("<b>DISC (Rs.)</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_RIGHT)),
        Paragraph("<b>AMOUNT (Rs.)</b>", ParagraphStyle("h", fontSize=8, textColor=colors.white, alignment=TA_RIGHT)),
    ]
    item_rows = [col_headers]
    for i, it in enumerate(ctx["items"], 1):
        name = it.get("product_name", "Item")
        serial = (it.get("serial_no") or "").strip()
        serial_str = f"<br/><font color='#64748B'>Chassis/VIN / Battery: <b>{serial}</b></font>" if serial else ""
        desc_p = Paragraph(f"<b>{name}</b>{serial_str}", item_title)
        item_rows.append([
            Paragraph(str(i), ParagraphStyle("c", fontSize=8, alignment=TA_CENTER)),
            desc_p,
            Paragraph(str(it.get("hsn_code", "8711")), ParagraphStyle("c", fontSize=8, alignment=TA_CENTER)),
            Paragraph(str(int(it.get("qty", 1))), ParagraphStyle("c", fontSize=8, alignment=TA_CENTER)),
            Paragraph(f"{float(it.get('unit_price', 0)):,.2f}", ParagraphStyle("r", fontSize=8, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('discount', 0)):,.2f}", ParagraphStyle("r", fontSize=8, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('total', 0)):,.2f}", ParagraphStyle("r", fontSize=8, fontName="Helvetica-Bold", alignment=TA_RIGHT)),
        ])

    items_table = Table(item_rows, colWidths=[8 * mm, 78 * mm, 16 * mm, 14 * mm, 22 * mm, 18 * mm, 26 * mm], repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0),  BRAND_COLOR),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("GRID",          (0, 0), (-1, -1), 0.4, BORDER_COL),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [colors.white, ACCENT]),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
    ]))
    story.append(items_table)
    story.append(Spacer(1, 3 * mm))

    # Totals & Terms
    totals_data, grand_idx = _build_totals_table_data(ctx)
    tot_tbl = Table(totals_data, colWidths=[42 * mm, 38 * mm], hAlign="RIGHT")
    tot_tbl.setStyle(TableStyle([
        ("ALIGN",         (0, 0), (-1, -1), "RIGHT"),
        ("FONTSIZE",      (0, 0), (-1, -1), 8.5),
        ("GRID",          (0, 0), (-1, -1), 0.3, BORDER_COL),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("BACKGROUND",    (0, grand_idx), (-1, grand_idx), BRAND_COLOR),
        ("TEXTCOLOR",     (0, grand_idx), (-1, grand_idx), colors.white),
        ("FONTNAME",      (0, grand_idx), (-1, grand_idx), "Helvetica-Bold"),
        ("FONTSIZE",      (0, grand_idx), (-1, grand_idx), 10.5),
        ("FONTNAME",      (0, -1), (-1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR",     (0, -1), (-1, -1), colors.HexColor("#DC2626") if ctx["bal_due"] > 0 else colors.HexColor("#16A34A")),
    ]))

    bank_text = Paragraph(
        f"<b>Bank & Wire Transfer Details:</b><br/>"
        f"Bank Name: <b>{ctx['b_name']}</b><br/>"
        f"Account No: <b>{ctx['b_acc']}</b> &nbsp;|&nbsp; IFSC: <b>{ctx['b_ifsc']}</b><br/>"
        f"UPI ID: <b>{ctx['upi_id']}</b><br/><br/>"
        f"<b>Warranty & Terms of Sale:</b><br/>"
        f"{ctx['terms_html']}",
        terms_style
    )

    bottom_container = Table([[bank_text, tot_tbl]], colWidths=[102 * mm, 80 * mm])
    bottom_container.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(bottom_container)

    # Signatures
    story.append(Spacer(1, 6 * mm))
    sign_data = [[
        Paragraph("Customer Signature", ParagraphStyle("sig", fontSize=8, alignment=TA_CENTER, textColor=GRAY)),
        Paragraph(f"For <b>{ctx['c_name'].upper()}</b><br/><br/><br/>Authorized Signatory", ParagraphStyle("sig2", fontSize=8, alignment=TA_CENTER, textColor=TEXT_DARK))
    ]]
    sign_tbl = Table(sign_data, colWidths=[90 * mm, 92 * mm])
    sign_tbl.setStyle(TableStyle([
        ("LINEABOVE", (0, 0), (0, 0), 0.5, colors.lightgrey),
        ("LINEABOVE", (1, 0), (1, 0), 0.5, colors.lightgrey),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(sign_tbl)

    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        f"Thank you for choosing {ctx['c_name']}! 100% Electric, Zero Emission.",
        ParagraphStyle("footer", fontSize=8, textColor=GRAY, alignment=TA_CENTER, fontName="Helvetica-Oblique")
    ))

    return story


# ══════════════════════════════════════════════════════════════════════════════
# TEMPLATE 2: MODERN SAPPHIRE (High-Tech Cobalt & Minimalist Slate)
# ══════════════════════════════════════════════════════════════════════════════

def _build_modern_sapphire_story(ctx: Dict[str, Any]) -> List[Any]:
    story = []

    # 1. Top Modern Cobalt Accent Bar
    story.append(HRFlowable(width="100%", thickness=3.5, color=SAPPHIRE_PRIMARY, spaceAfter=5, spaceBefore=0))

    brand_style = ParagraphStyle("ms_brand", fontSize=15, leading=17, textColor=TEXT_DARK, fontName="Helvetica-Bold")
    brand_sub   = ParagraphStyle("ms_sub", fontSize=7.5, leading=10, textColor=GRAY, fontName="Helvetica")
    sec_hdr     = ParagraphStyle("ms_sec", fontSize=8.5, leading=11, textColor=SAPPHIRE_PRIMARY, fontName="Helvetica-Bold")
    sec_hdr2    = ParagraphStyle("ms_sec2", fontSize=8.5, leading=11, textColor=SAPPHIRE_ACCENT, fontName="Helvetica-Bold")
    info_body   = ParagraphStyle("ms_info", fontSize=8, leading=11.5, textColor=TEXT_DARK, fontName="Helvetica")
    terms_style = ParagraphStyle("ms_terms", fontSize=7, leading=9.5, textColor=GRAY, fontName="Helvetica")

    logo_file = ctx["logo_file"]
    badge_color = "#059669" if "paid" in ctx["status"].lower() else "#1D4ED8"

    meta_p = Paragraph(
        f"<font size=11 color='#1D4ED8'><b>TAX INVOICE</b></font><br/>"
        f"<font size=9 color='#0F172A'>Invoice #: <b>{ctx['inv_no']}</b></font><br/>"
        f"<font size=7.5 color='#64748B'>Date: <b>{ctx['inv_date']}</b><br/>"
        f"Payment: <b>{ctx['pay_method']}</b><br/>"
        f"Status: <font color='{badge_color}'><b>{ctx['status'].upper()}</b></font></font>",
        ParagraphStyle("ms_meta", fontSize=8, leading=12, alignment=TA_RIGHT, textColor=TEXT_DARK)
    )

    company_cell = Paragraph(
        f"<font size=14 color='#0F172A'><b>{ctx['c_name'].upper()}</b></font><br/>"
        f"<font size=7.5 color='#0284C7'><b>{ctx['c_tagline'].upper()}</b></font><br/>"
        f"<font size=7.5 color='#475569'>Facility: {ctx['full_addr']}<br/>"
        f"GSTIN: <b>{ctx['c_gstin']}</b> &nbsp;|&nbsp; State Code: <b>{ctx['c_state_code']}</b><br/>"
        f"Phone: {ctx['c_phone']} &nbsp;|&nbsp; Email: {ctx['c_email']}</font>",
        brand_sub
    )

    if logo_file and os.path.exists(logo_file):
        logo_img = RLImage(logo_file, width=22 * mm, height=22 * mm)
        hdr_tbl = Table([[logo_img, company_cell, meta_p]], colWidths=[24 * mm, 96 * mm, 62 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))
    else:
        hdr_tbl = Table([[company_cell, meta_p]], colWidths=[114 * mm, 68 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))

    story.append(hdr_tbl)
    story.append(Spacer(1, 2 * mm))
    story.append(HRFlowable(width="100%", thickness=0.75, color=SAPPHIRE_BORDER, spaceAfter=6, spaceBefore=2))

    # Customer & Dispatch Cards
    bill_data = [
        [
            Paragraph("<b>BILLED TO (CLIENT)</b>", sec_hdr),
            Paragraph("<b>DISPATCH & SUPPLY SUMMARY</b>", sec_hdr2)
        ],
        [
            Paragraph(
                f"Client Name: <b>{ctx['cust_name']}</b><br/>"
                f"Phone: {ctx['cust_phone']} &nbsp;|&nbsp; Email: {ctx['cust_email']}<br/>"
                f"Billing Address: {ctx['cust_addr']}<br/>"
                f"GSTIN / Tax ID: <b>{ctx['cust_gstin']}</b>",
                info_body
            ),
            Paragraph(
                f"Place of Supply: <b>Showroom Counter / Direct Delivery</b><br/>"
                f"State / UT: <b>{ctx['c_state_code']}</b><br/>"
                f"Vehicle Category: <b>Battery Electric Vehicle (BEV)</b><br/>"
                f"Warranty Coverage: <b>3 Years OEM Comprehensive</b>",
                info_body
            )
        ]
    ]
    bill_tbl = Table(bill_data, colWidths=[91 * mm, 91 * mm])
    bill_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (0, -1), SAPPHIRE_CARD),
        ("BACKGROUND", (1, 0), (1, -1), SAPPHIRE_CARD),
        ("BOX", (0, 0), (0, -1), 0.5, SAPPHIRE_BORDER),
        ("BOX", (1, 0), (1, -1), 0.5, SAPPHIRE_BORDER),
        ("LINELEFT", (0, 0), (0, -1), 3.0, SAPPHIRE_PRIMARY),
        ("LINELEFT", (1, 0), (1, -1), 3.0, SAPPHIRE_ACCENT),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(bill_tbl)
    story.append(Spacer(1, 3 * mm))

    # EV Technical Passport (if specs present)
    if ctx["has_ev_specs"]:
        ev_title_p = Paragraph("<b>⚡ EV TECHNICAL PASSPORT & RTO COMPLIANCE TELEMETRY</b>", sec_hdr)
        ev_rows = [
            [ev_title_p, ""],
            [
                Paragraph(
                    f"Chassis / VIN: <b>{ctx['chassis_str']}</b><br/>"
                    f"Traction Motor: <b>{ctx['motor_str']}</b><br/>"
                    f"Color: <b>{ctx['color_str']}</b> &nbsp;|&nbsp; Key Code: <b>{ctx['key_str']}</b>",
                    info_body
                ),
                Paragraph(
                    f"Battery Pack Serial: <b>{ctx['battery_str']}</b><br/>"
                    f"Smart Charger Serial: <b>{ctx['charger_str']}</b><br/>"
                    f"Hypothecated To: <b>{ctx['hypothecation']}</b>",
                    info_body
                )
            ]
        ]
        ev_tbl = Table(ev_rows, colWidths=[91 * mm, 91 * mm])
        ev_tbl.setStyle(TableStyle([
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), SAPPHIRE_BG),
            ("BACKGROUND", (0, 1), (-1, -1), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.5, SAPPHIRE_LINE),
            ("INNERGRID", (0, 1), (-1, -1), 0.4, colors.HexColor("#DBEAFE")),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ]))
        story.append(ev_tbl)
        story.append(Spacer(1, 3 * mm))

    # Minimalist Items Table
    th_style = ParagraphStyle("ms_th", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_LEFT)
    th_center = ParagraphStyle("ms_thc", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_CENTER)
    th_right = ParagraphStyle("ms_thr", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_RIGHT)

    col_headers = [
        Paragraph("<b>#</b>", th_center),
        Paragraph("<b>ITEM PARTICULARS & SPECIFICATION</b>", th_style),
        Paragraph("<b>HSN</b>", th_center),
        Paragraph("<b>QTY</b>", th_center),
        Paragraph("<b>RATE (Rs.)</b>", th_right),
        Paragraph("<b>DISC (Rs.)</b>", th_right),
        Paragraph("<b>AMOUNT (Rs.)</b>", th_right),
    ]
    item_rows = [col_headers]

    for i, it in enumerate(ctx["items"], 1):
        name = it.get("product_name", "Item")
        serial = (it.get("serial_no") or "").strip()
        serial_str = f"<br/><font color='#64748B'>Identifier: <b>{serial}</b></font>" if serial else ""
        desc_p = Paragraph(f"<b>{name}</b>{serial_str}", ParagraphStyle("ms_it", fontSize=8, leading=10.5, textColor=TEXT_DARK))

        item_rows.append([
            Paragraph(str(i), ParagraphStyle("ms_c", fontSize=7.5, alignment=TA_CENTER)),
            desc_p,
            Paragraph(str(it.get("hsn_code", "8711")), ParagraphStyle("ms_c", fontSize=7.5, alignment=TA_CENTER)),
            Paragraph(str(int(it.get("qty", 1))), ParagraphStyle("ms_c", fontSize=7.5, alignment=TA_CENTER)),
            Paragraph(f"{float(it.get('unit_price', 0)):,.2f}", ParagraphStyle("ms_r", fontSize=7.5, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('discount', 0)):,.2f}", ParagraphStyle("ms_r", fontSize=7.5, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('total', 0)):,.2f}", ParagraphStyle("ms_rb", fontSize=8, fontName="Helvetica-Bold", alignment=TA_RIGHT)),
        ])

    items_table = Table(item_rows, colWidths=[8 * mm, 78 * mm, 16 * mm, 14 * mm, 22 * mm, 18 * mm, 26 * mm], repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), TEXT_DARK),
        ("LINEBELOW",     (0, 0), (-1, 0), 1.5, SAPPHIRE_PRIMARY),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [colors.white, SAPPHIRE_CARD]),
        ("LINEBELOW",     (0, 1), (-1, -1), 0.4, SAPPHIRE_BORDER),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
    ]))
    story.append(items_table)
    story.append(Spacer(1, 3 * mm))

    # Bottom Container: Digital Bank Details & Modern Totals
    totals_data, grand_idx = _build_totals_table_data(ctx)
    tot_tbl = Table(totals_data, colWidths=[42 * mm, 38 * mm], hAlign="RIGHT")
    tot_tbl.setStyle(TableStyle([
        ("ALIGN",         (0, 0), (-1, -1), "RIGHT"),
        ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ("GRID",          (0, 0), (-1, -1), 0.3, SAPPHIRE_BORDER),
        ("TOPPADDING",    (0, 0), (-1, -1), 2.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
        ("BACKGROUND",    (0, grand_idx), (-1, grand_idx), SAPPHIRE_PRIMARY),
        ("TEXTCOLOR",     (0, grand_idx), (-1, grand_idx), colors.white),
        ("FONTNAME",      (0, grand_idx), (-1, grand_idx), "Helvetica-Bold"),
        ("FONTSIZE",      (0, grand_idx), (-1, grand_idx), 10.5),
        ("FONTNAME",      (0, -1), (-1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR",     (0, -1), (-1, -1), colors.HexColor("#DC2626") if ctx["bal_due"] > 0 else colors.HexColor("#16A34A")),
    ]))

    bank_card = [
        Paragraph("<b>Digital Payment & Wire Transfer Coordinates:</b>", ParagraphStyle("bk_t", fontSize=8, fontName="Helvetica-Bold", textColor=SAPPHIRE_PRIMARY)),
        Spacer(1, 1 * mm),
        Paragraph(
            f"Bank Name: <b>{ctx['b_name']}</b> &nbsp;|&nbsp; A/C: <b>{ctx['b_acc']}</b><br/>"
            f"IFSC Code: <b>{ctx['b_ifsc']}</b> &nbsp;|&nbsp; UPI VPA: <b><font color='#1D4ED8'>{ctx['upi_id']}</font></b>",
            info_body
        ),
        Spacer(1, 2 * mm),
        Paragraph("<b>Terms & Operational Policy:</b>", ParagraphStyle("tt_t", fontSize=7.5, fontName="Helvetica-Bold", textColor=TEXT_DARK)),
        Paragraph(ctx["terms_html"], terms_style)
    ]
    bank_container = Table([[bank_card]], colWidths=[100 * mm])
    bank_container.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SAPPHIRE_CARD),
        ("BOX", (0, 0), (-1, -1), 0.5, SAPPHIRE_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
    ]))

    bottom_container = Table([[bank_container, tot_tbl]], colWidths=[102 * mm, 80 * mm])
    bottom_container.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(bottom_container)

    # Signatures
    story.append(Spacer(1, 5 * mm))
    sign_data = [[
        Paragraph("____________________________<br/>Customer Acknowledgment & Sign", ParagraphStyle("sig_m1", fontSize=7.5, alignment=TA_CENTER, textColor=GRAY)),
        Paragraph(
            f"<font size=7 color='#1D4ED8'><b>[ DIGITALLY GENERATED & VERIFIED ]</b></font><br/>"
            f"For <b>{ctx['c_name'].upper()}</b><br/>"
            f"<font size=7.5 color='#64748B'>Authorized Showroom Signatory</font>",
            ParagraphStyle("sig_m2", fontSize=8, alignment=TA_CENTER, textColor=TEXT_DARK)
        )
    ]]
    sign_tbl = Table(sign_data, colWidths=[90 * mm, 92 * mm])
    sign_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(sign_tbl)

    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        f"Falcon EV Mobility Systems • 100% Electric, Zero Emission • Support: {ctx['c_phone']}",
        ParagraphStyle("ms_foot", fontSize=7.5, textColor=GRAY, alignment=TA_CENTER, fontName="Helvetica-Oblique")
    ))

    return story


# ══════════════════════════════════════════════════════════════════════════════
# TEMPLATE 3: PRESTIGE LUXURY (Onyx Charcoal & Warm Amber Gold)
# ══════════════════════════════════════════════════════════════════════════════

def _build_prestige_gold_story(ctx: Dict[str, Any]) -> List[Any]:
    story = []

    # 1. Double Hairline Header Rules
    story.append(HRFlowable(width="100%", thickness=1.8, color=GOLD_PRIMARY, spaceAfter=1.5, spaceBefore=0))
    story.append(HRFlowable(width="100%", thickness=0.8, color=GOLD_AMBER, spaceAfter=6, spaceBefore=0))

    brand_sub   = ParagraphStyle("pg_sub", fontSize=7.5, leading=10, textColor=GRAY, fontName="Helvetica")
    sec_hdr     = ParagraphStyle("pg_sec", fontSize=8, leading=10, textColor=colors.HexColor("#92400E"), fontName="Helvetica-Bold")
    info_body   = ParagraphStyle("pg_info", fontSize=8, leading=11.5, textColor=TEXT_DARK, fontName="Helvetica")
    terms_style = ParagraphStyle("pg_terms", fontSize=7, leading=9.5, textColor=GRAY, fontName="Helvetica")

    logo_file = ctx["logo_file"]
    company_cell = Paragraph(
        f"<font size=14 color='#0F172A'><b>{ctx['c_name'].upper()}</b></font><br/>"
        f"<font size=7.5 color='#B45309'><b>AUTHORIZED AUTOMOBILE DEALERSHIP & WORKSHOP</b></font><br/>"
        f"<font size=7.5 color='#334155'>Corporate Facility: {ctx['full_addr']}<br/>"
        f"GSTIN: <b>{ctx['c_gstin']}</b> &nbsp;|&nbsp; State Code: <b>{ctx['c_state_code']}</b><br/>"
        f"Phone: {ctx['c_phone']} &nbsp;|&nbsp; Email: {ctx['c_email']}</font>",
        brand_sub
    )

    medallion_cell = [
        Paragraph("<font size=6.5 color='#78350F'>ORIGINAL FOR RECIPIENT</font>", ParagraphStyle("m0", fontSize=6.5, alignment=TA_CENTER, fontName="Helvetica-Bold")),
        Paragraph("<font size=11 color='#92400E'><b>TAX INVOICE</b></font>", ParagraphStyle("m1", fontSize=11, alignment=TA_CENTER, fontName="Helvetica-Bold")),
        Paragraph(f"Invoice #: <b>{ctx['inv_no']}</b>", ParagraphStyle("m2", fontSize=8, alignment=TA_CENTER, fontName="Helvetica-Bold", textColor=TEXT_DARK)),
        Paragraph(f"Date: <b>{ctx['inv_date']}</b>", ParagraphStyle("m3", fontSize=7.5, alignment=TA_CENTER, textColor=TEXT_DARK)),
        Paragraph(f"Mode: <b>{ctx['pay_method']}</b> | Status: <b>{ctx['status']}</b>", ParagraphStyle("m4", fontSize=7, alignment=TA_CENTER, textColor=colors.HexColor("#78350F"))),
    ]
    medallion_t = Table([[medallion_cell]], colWidths=[60 * mm])
    medallion_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GOLD_MEDALLION),
        ("BOX", (0, 0), (-1, -1), 0.75, GOLD_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2 * mm),
    ]))

    if logo_file and os.path.exists(logo_file):
        logo_img = RLImage(logo_file, width=22 * mm, height=22 * mm)
        hdr_tbl = Table([[logo_img, company_cell, medallion_t]], colWidths=[24 * mm, 96 * mm, 62 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))
    else:
        hdr_tbl = Table([[company_cell, medallion_t]], colWidths=[118 * mm, 64 * mm])
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
        ]))

    story.append(hdr_tbl)
    story.append(Spacer(1, 3 * mm))

    # Customer & Registration Framed Boxes
    bill_data = [
        [
            Paragraph("<b>CONSIGNEE / BILLED TO</b>", sec_hdr),
            Paragraph("<b>DISPATCH & REGISTRATION DETAILS</b>", sec_hdr)
        ],
        [
            Paragraph(
                f"Consignee Name: <b>{ctx['cust_name']}</b><br/>"
                f"Contact: {ctx['cust_phone']} &nbsp;|&nbsp; {ctx['cust_email']}<br/>"
                f"Address: {ctx['cust_addr']}<br/>"
                f"Customer GSTIN: <b>{ctx['cust_gstin']}</b>",
                info_body
            ),
            Paragraph(
                f"Place of Supply: <b>Showroom Delivery / Direct Handover</b><br/>"
                f"State Jurisdiction: <b>{ctx['c_state_code']}</b><br/>"
                f"Vehicle Class: <b>Zero Emission Two-Wheeler (EV)</b><br/>"
                f"Warranty Coverage: <b>3 Years Comprehensive OEM</b>",
                info_body
            )
        ]
    ]
    bill_tbl = Table(bill_data, colWidths=[91 * mm, 91 * mm])
    bill_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, 0), GOLD_MEDALLION),
        ("BACKGROUND", (0, 1), (-1, -1), GOLD_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.6, GOLD_BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#FDE68A")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(bill_tbl)
    story.append(Spacer(1, 3 * mm))

    # EV Specifications Certificate (if specs present)
    if ctx["has_ev_specs"]:
        ev_title_p = Paragraph("<b>VEHICLE SPECIFICATION & STATUTORY COMPLIANCE CERTIFICATE</b>", sec_hdr)
        ev_rows = [
            [ev_title_p, ""],
            [
                Paragraph(
                    f"Chassis / VIN: <b>{ctx['chassis_str']}</b><br/>"
                    f"Traction Motor: <b>{ctx['motor_str']}</b><br/>"
                    f"Body Finish / Color: <b>{ctx['color_str']}</b> &nbsp;|&nbsp; Key Code: <b>{ctx['key_str']}</b>",
                    info_body
                ),
                Paragraph(
                    f"Battery Pack Serial: <b>{ctx['battery_str']}</b><br/>"
                    f"Smart Charger Serial: <b>{ctx['charger_str']}</b><br/>"
                    f"Lienholder / Financer: <b>{ctx['hypothecation']}</b>",
                    info_body
                )
            ]
        ]
        ev_tbl = Table(ev_rows, colWidths=[91 * mm, 91 * mm])
        ev_tbl.setStyle(TableStyle([
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (-1, 0), GOLD_MEDALLION),
            ("BACKGROUND", (0, 1), (-1, -1), GOLD_LIGHT),
            ("BOX", (0, 0), (-1, -1), 0.6, GOLD_BORDER),
            ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#FDE68A")),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]))
        story.append(ev_tbl)
        story.append(Spacer(1, 3 * mm))

    # Formal Items Table
    th_style = ParagraphStyle("pg_th", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_LEFT)
    th_center = ParagraphStyle("pg_thc", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_CENTER)
    th_right = ParagraphStyle("pg_thr", fontSize=7.5, textColor=colors.white, fontName="Helvetica-Bold", alignment=TA_RIGHT)

    col_headers = [
        Paragraph("<b>#</b>", th_center),
        Paragraph("<b>PARTICULARS & SPECIFICATION</b>", th_style),
        Paragraph("<b>HSN</b>", th_center),
        Paragraph("<b>QTY</b>", th_center),
        Paragraph("<b>UNIT RATE (Rs.)</b>", th_right),
        Paragraph("<b>DISCOUNT (Rs.)</b>", th_right),
        Paragraph("<b>TAXABLE VAL (Rs.)</b>", th_right),
    ]
    item_rows = [col_headers]

    for i, it in enumerate(ctx["items"], 1):
        name = it.get("product_name", "Item")
        serial = (it.get("serial_no") or "").strip()
        serial_str = f"<br/><font color='#64748B'>Chassis/Motor Serial: <b>{serial}</b></font>" if serial else ""
        desc_p = Paragraph(f"<b>{name}</b>{serial_str}", ParagraphStyle("pg_it", fontSize=8, leading=10.5, textColor=TEXT_DARK))

        item_rows.append([
            Paragraph(str(i), ParagraphStyle("pg_c", fontSize=7.5, alignment=TA_CENTER)),
            desc_p,
            Paragraph(str(it.get("hsn_code", "8711")), ParagraphStyle("pg_c", fontSize=7.5, alignment=TA_CENTER)),
            Paragraph(str(int(it.get("qty", 1))), ParagraphStyle("pg_c", fontSize=7.5, alignment=TA_CENTER)),
            Paragraph(f"{float(it.get('unit_price', 0)):,.2f}", ParagraphStyle("pg_r", fontSize=7.5, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('discount', 0)):,.2f}", ParagraphStyle("pg_r", fontSize=7.5, alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('total', 0)):,.2f}", ParagraphStyle("pg_rb", fontSize=8, fontName="Helvetica-Bold", alignment=TA_RIGHT)),
        ])

    items_table = Table(item_rows, colWidths=[8 * mm, 78 * mm, 16 * mm, 14 * mm, 22 * mm, 18 * mm, 26 * mm], repeatRows=1)
    items_table.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), GOLD_PRIMARY),
        ("LINEBELOW",     (0, 0), (-1, 0), 1.5, GOLD_AMBER),
        ("ALIGN",         (0, 0), (-1, -1), "LEFT"),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("GRID",          (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [colors.white, GOLD_LIGHT]),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
    ]))
    story.append(items_table)
    story.append(Spacer(1, 3 * mm))

    # Bottom Container: Statutory Declaration & Dealership Totals
    totals_data, grand_idx = _build_totals_table_data(ctx)
    tot_tbl = Table(totals_data, colWidths=[42 * mm, 38 * mm], hAlign="RIGHT")
    tot_tbl.setStyle(TableStyle([
        ("ALIGN",         (0, 0), (-1, -1), "RIGHT"),
        ("FONTSIZE",      (0, 0), (-1, -1), 8),
        ("GRID",          (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
        ("TOPPADDING",    (0, 0), (-1, -1), 2.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.8),
        ("BACKGROUND",    (0, grand_idx), (-1, grand_idx), GOLD_PRIMARY),
        ("TEXTCOLOR",     (0, grand_idx), (-1, grand_idx), colors.HexColor("#F59E0B")),
        ("FONTNAME",      (0, grand_idx), (-1, grand_idx), "Helvetica-Bold"),
        ("FONTSIZE",      (0, grand_idx), (-1, grand_idx), 10.5),
        ("FONTNAME",      (0, -1), (-1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR",     (0, -1), (-1, -1), colors.HexColor("#DC2626") if ctx["bal_due"] > 0 else colors.HexColor("#16A34A")),
    ]))

    notes_box = [
        Paragraph("<b>STATUTORY DECLARATION (CGST ACT, 2017):</b>", ParagraphStyle("st_t", fontSize=7, fontName="Helvetica-Bold", textColor=GOLD_TEXT_MUTED)),
        Paragraph("We hereby certify that the goods/services specified in this invoice have been supplied in accordance with the provisions of Section 31 of the CGST Act, 2017.", terms_style),
        Spacer(1, 1.5 * mm),
        Paragraph("<b>Dealership Remittance Particulars:</b>", ParagraphStyle("bk_g", fontSize=7.5, fontName="Helvetica-Bold", textColor=GOLD_ACCENT)),
        Paragraph(
            f"Bank Name: <b>{ctx['b_name']}</b> &nbsp;|&nbsp; A/C: <b>{ctx['b_acc']}</b><br/>"
            f"IFSC Code: <b>{ctx['b_ifsc']}</b> &nbsp;|&nbsp; UPI: <b><font color='#B45309'>{ctx['upi_id']}</font></b>",
            info_body
        ),
        Spacer(1, 1.5 * mm),
        Paragraph("<b>Dealership Policy & Warranty Terms:</b>", ParagraphStyle("tt_g", fontSize=7, fontName="Helvetica-Bold", textColor=TEXT_DARK)),
        Paragraph(ctx["terms_html"], terms_style)
    ]
    notes_container = Table([[notes_box]], colWidths=[100 * mm])
    notes_container.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GOLD_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.6, GOLD_BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
    ]))

    bottom_container = Table([[notes_container, tot_tbl]], colWidths=[102 * mm, 80 * mm])
    bottom_container.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(bottom_container)

    # Signatures
    story.append(Spacer(1, 5 * mm))
    sign_data = [[
        Paragraph("____________________________<br/>Buyer's Acceptance & Acknowledgment", ParagraphStyle("sig_g1", fontSize=7.5, alignment=TA_CENTER, textColor=GOLD_TEXT_MUTED)),
        Paragraph(
            f"For <b>{ctx['c_name'].upper()}</b><br/><br/>"
            f"____________________________<br/>"
            f"<b>Authorised Dealership Signatory</b>",
            ParagraphStyle("sig_g2", fontSize=7.5, alignment=TA_CENTER, textColor=TEXT_DARK)
        )
    ]]
    sign_tbl = Table(sign_data, colWidths=[90 * mm, 92 * mm])
    sign_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(sign_tbl)

    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(
        f"Executive Automobile Dealership Edition • Falcon EV Motors • Authorized EV Sales & Service",
        ParagraphStyle("pg_foot", fontSize=7.5, textColor=GOLD_TEXT_MUTED, alignment=TA_CENTER, fontName="Helvetica-Oblique")
    ))

    return story


# ══════════════════════════════════════════════════════════════════════════════
# MAIN EXPORT DISPATCHER: generate_invoice_pdf
# ══════════════════════════════════════════════════════════════════════════════

def generate_invoice_pdf(invoice: dict, customer: dict, items: list, template: Optional[str] = None) -> str:
    """
    Generate an authentic EV Showroom Tax Invoice PDF using dynamic company settings
    and the selected A4 template design (Classic Emerald, Modern Sapphire, Prestige Luxury).
    """
    ctx = _prepare_invoice_context(invoice, customer, items)

    # Resolve printer page size and margin settings
    pset = {}
    try:
        from printer_manager import get_printer_settings
        pset = get_printer_settings()
    except Exception:
        pass

    sz_cfg = pset.get("printer_a4_size", "A4").upper()
    orient_cfg = pset.get("printer_a4_orientation", "Portrait").upper()
    margin_val = float(pset.get("printer_a4_margin_mm") or 12.0)

    if "LETTER" in sz_cfg:
        chosen_page = letter
    elif "LEGAL" in sz_cfg:
        chosen_page = legal
    else:
        chosen_page = A4

    if "LANDSCAPE" in orient_cfg:
        chosen_page = landscape(chosen_page)

    # Determine template
    if not template:
        template = pset.get("printer_a4_template") or pset.get("invoice_a4_template")
    if not template:
        cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
        template = cfg.get("printer_a4_template") or cfg.get("invoice_a4_template")

    tpl_key = normalize_template_id(template)

    filename = INVOICES_DIR / f"Invoice_{invoice['invoice_no']}.pdf"
    doc = SimpleDocTemplate(
        str(filename),
        pagesize=chosen_page,
        rightMargin=margin_val * mm, leftMargin=margin_val * mm,
        topMargin=max(8.0, margin_val - 2) * mm, bottomMargin=max(8.0, margin_val - 2) * mm,
    )

    if tpl_key == TEMPLATE_MODERN_SAPPHIRE:
        story = _build_modern_sapphire_story(ctx)
    elif tpl_key == TEMPLATE_PRESTIGE_GOLD:
        story = _build_prestige_gold_story(ctx)
    else:
        story = _build_emerald_story(ctx)

    doc.build(story)
    return str(filename)


# ══════════════════════════════════════════════════════════════════════════════
# STATUTORY CREDIT NOTE PDF GENERATION
# ══════════════════════════════════════════════════════════════════════════════

def generate_credit_note_pdf(credit_note: dict, customer: dict, items: list, original_invoice: Optional[dict] = None) -> str:
    """
    Generates a statutory GST Credit Note PDF voucher (A4 size).
    Section 34 CGST Act, 2017 compliant.
    """
    cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
    c_name       = cfg.get("company_name", "FALCON EV MOTORS")
    c_tagline    = cfg.get("tagline", "Authorized Electric Scooter Showroom & Service Center")
    c_addr       = cfg.get("address", "104 Falcon Avenue, EV Tech Park")
    c_city       = cfg.get("city_state", "Pune, Maharashtra - 411001")
    c_phone      = cfg.get("phone", "+91 98765 43210")
    c_email      = cfg.get("email", "sales@falconev.com")
    c_gstin      = cfg.get("gstin", "27AAACF1234A1Z5")
    c_state_code = cfg.get("state_code", "27 (MH)")

    filename = INVOICES_DIR / f"CreditNote_{credit_note['credit_note_no']}.pdf"
    doc = SimpleDocTemplate(
        str(filename),
        pagesize=A4,
        rightMargin=14 * mm, leftMargin=14 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm,
    )

    CN_COLOR = colors.HexColor("#B45309")
    CN_LIGHT = colors.HexColor("#FEF3C7")

    story = []

    # 1. Header Banner
    _ad = _get_assets_dir()
    logo_file = str(_ad / "logo_transparent.png")
    if not os.path.exists(logo_file):
        logo_file = str(_ad / "logo.png")
    if not os.path.exists(logo_file):
        logo_file = str(_ad / "falcon_logo.png")

    company_para = Paragraph(f"<b>{c_name}</b><br/><font size='8' color='#64748B'>{c_tagline}<br/>{c_addr}, {c_city}<br/>Phone: {c_phone} | Email: {c_email}<br/><b>GSTIN: {c_gstin} | State: {c_state_code}</b></font>", ParagraphStyle("hd", fontSize=13, leading=15, fontName="Helvetica-Bold", textColor=BRAND_COLOR))
    meta_para = Paragraph(f"<font size='14' color='#B45309'><b>CREDIT NOTE</b></font><br/><font size='7.5' color='#64748B'><b>(Under Section 34 of CGST Act, 2017)</b><br/>CN #: <b>{credit_note.get('credit_note_no', '')}</b><br/>Date: <b>{credit_note.get('issue_date', '')}</b><br/>Status: <b>{credit_note.get('status', 'ISSUED')}</b></font>", ParagraphStyle("cn_hdr", fontSize=9, alignment=TA_RIGHT, leading=12))

    if os.path.exists(logo_file):
        logo_img = RLImage(logo_file, width=22 * mm, height=22 * mm)
        hdr_t = Table([[logo_img, company_para, meta_para]], colWidths=[24 * mm, 86 * mm, 72 * mm])
        hdr_t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -1), 1.5, CN_COLOR),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * mm),
        ]))
    else:
        hdr_t = Table([[company_para, meta_para]], colWidths=[105 * mm, 77 * mm])
        hdr_t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 1.5, CN_COLOR),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * mm),
        ]))
    story.append(hdr_t)
    story.append(Spacer(1, 4 * mm))

    # 2. Metadata: Customer Info & Original Invoice Reference
    inv_no_ref = original_invoice.get("invoice_no") if original_invoice else f"ID #{credit_note.get('invoice_id', '')}"
    inv_date_ref = original_invoice.get("created_at", "")[:10] if original_invoice else "—"

    meta_data = [
        [
            Paragraph("<b>CUSTOMER (BILLED TO):</b>", ParagraphStyle("mth", fontSize=8, fontName="Helvetica-Bold", textColor=CN_COLOR)),
            Paragraph("<b>ORIGINAL INVOICE REFERENCE:</b>", ParagraphStyle("mth2", fontSize=8, fontName="Helvetica-Bold", textColor=CN_COLOR))
        ],
        [
            Paragraph(f"<b>{customer.get('name', 'Customer')}</b><br/>Phone: {customer.get('phone', '—')}<br/>Address: {customer.get('address', '—')}<br/>GSTIN: {customer.get('gstin') or 'Unregistered / Retail B2C'}", ParagraphStyle("cd", fontSize=8, leading=11, fontName="Helvetica")),
            Paragraph(f"Original Invoice #: <b>{inv_no_ref}</b><br/>Invoice Date: <b>{inv_date_ref}</b><br/>Reason for Credit: <b>{credit_note.get('reason', 'Product Return / Allowance')}</b>", ParagraphStyle("id", fontSize=8, leading=11, fontName="Helvetica"))
        ]
    ]
    meta_t = Table(meta_data, colWidths=[91 * mm, 91 * mm])
    meta_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#F1F5F9")),
        ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
    ]))
    story.append(meta_t)
    story.append(Spacer(1, 5 * mm))

    # 3. Returned Items Table with Dispositions
    item_header = [
        Paragraph("<b>#</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=colors.white)),
        Paragraph("<b>Item Description</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", textColor=colors.white)),
        Paragraph("<b>Return Disposition</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=colors.white)),
        Paragraph("<b>Qty</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
        Paragraph("<b>Unit Rate (Rs.)</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
        Paragraph("<b>GST Rate</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
        Paragraph("<b>Total Credit (Rs.)</b>", ParagraphStyle("th", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
    ]
    item_rows = [item_header]

    for idx, it in enumerate(items, 1):
        rate = float(it.get("unit_price", 0) or (it.get("unit_price_paise", 0) / 100.0))
        tot = float(it.get("total", 0) or (it.get("total_paise", 0) / 100.0))
        disp = it.get("disposition", "RESTOCKABLE").replace("_", " ").title()
        item_rows.append([
            Paragraph(str(idx), ParagraphStyle("td_c", fontSize=8, fontName="Helvetica", alignment=TA_CENTER)),
            Paragraph(f"<b>{it.get('item_name', 'Item')}</b>", ParagraphStyle("td", fontSize=8, fontName="Helvetica")),
            Paragraph(disp, ParagraphStyle("td_disp", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=CN_COLOR)),
            Paragraph(f"{float(it.get('qty', 1)):g}", ParagraphStyle("td_r", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT)),
            Paragraph(f"Rs. {rate:,.2f}", ParagraphStyle("td_r", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT)),
            Paragraph(f"{float(it.get('tax_rate', 0)):g}%", ParagraphStyle("td_r", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT)),
            Paragraph(f"Rs. {tot:,.2f}", ParagraphStyle("td_rb", fontSize=8, fontName="Helvetica-Bold", alignment=TA_RIGHT)),
        ])

    items_t = Table(item_rows, colWidths=[8 * mm, 60 * mm, 34 * mm, 14 * mm, 22 * mm, 18 * mm, 26 * mm])
    items_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), CN_COLOR),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FFFBEB")]),
        ("TOPPADDING", (0, 0), (-1, -1), 2 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2 * mm),
    ]))
    story.append(items_t)
    story.append(Spacer(1, 5 * mm))

    # 4. Summary & Statutory Declarations
    sub_p = credit_note.get("subtotal_paise", 0)
    tax_p = credit_note.get("tax_amount_paise", 0)
    tot_p = credit_note.get("total_amount_paise", 0)

    tot_data = [
        [Paragraph("Taxable Subtotal:", ParagraphStyle("tl", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT)),
         Paragraph(f"Rs. {float(sub_p / 100.0):,.2f}", ParagraphStyle("tr", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT))],
        [Paragraph("GST Output Adjustment:", ParagraphStyle("tl", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT)),
         Paragraph(f"Rs. {float(tax_p / 100.0):,.2f}", ParagraphStyle("tr", fontSize=8, fontName="Helvetica", alignment=TA_RIGHT))],
        [Paragraph("<b>NET CREDIT AMOUNT:</b>", ParagraphStyle("tbl", fontSize=9, fontName="Helvetica-Bold", textColor=CN_COLOR, alignment=TA_RIGHT)),
         Paragraph(f"<b>Rs. {float(tot_p / 100.0):,.2f}</b>", ParagraphStyle("tbr", fontSize=10, fontName="Helvetica-Bold", textColor=CN_COLOR, alignment=TA_RIGHT))],
    ]
    tot_t = Table(tot_data, colWidths=[50 * mm, 32 * mm])
    tot_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEABOVE", (0, 2), (-1, 2), 1, CN_COLOR),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5 * mm),
    ]))

    notes_box = [
        Paragraph("<b>STATUTORY DECLARATION & NOTES:</b>", ParagraphStyle("nt", fontSize=7.5, fontName="Helvetica-Bold", textColor=CN_COLOR)),
        Paragraph("1. This document constitutes a formal Credit Note under Section 34 of the Central Goods and Services Tax Act, 2017.", ParagraphStyle("np", fontSize=7, leading=9, fontName="Helvetica")),
        Paragraph("2. Net output tax liability has been correspondingly credited in the General Ledger.", ParagraphStyle("np", fontSize=7, leading=9, fontName="Helvetica")),
        Paragraph("3. Eligible credit balance may be applied against open invoices or disbursed as a formal refund.", ParagraphStyle("np", fontSize=7, leading=9, fontName="Helvetica")),
    ]
    summary_t = Table([[notes_box, tot_t]], colWidths=[100 * mm, 82 * mm])
    summary_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(summary_t)
    story.append(Spacer(1, 8 * mm))

    # 5. Signatures
    sig_data = [
        [
            Paragraph("____________________________<br/><b>Customer Acceptance & Sign</b>", ParagraphStyle("cs", fontSize=8, alignment=TA_CENTER, fontName="Helvetica")),
            Paragraph("____________________________<br/><b>Authorized Dealership Signatory</b>", ParagraphStyle("ss", fontSize=8, alignment=TA_CENTER, fontName="Helvetica"))
        ]
    ]
    sig_t = Table(sig_data, colWidths=[91 * mm, 91 * mm])
    sig_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(sig_t)

    doc.build(story)
    return str(filename)


# ══════════════════════════════════════════════════════════════════════════════
# THERMAL POS RECEIPT SLIP GENERATION
# ══════════════════════════════════════════════════════════════════════════════

def generate_thermal_receipt(invoice: dict, customer: dict, items: list) -> str:
    """
    Generate a thermal POS receipt PDF respecting hardware width (80mm, 58mm, Custom),
    margins, font scaling, auto-cut preferences, and logo/barcode toggles.
    """
    from barcode_utils import generate_barcode

    cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
    c_name = cfg.get("company_name", "FALCON EV MOTORS")
    c_tag  = cfg.get("tagline", "Authorized EV Showroom")
    c_addr = cfg.get("address", "")
    c_city = cfg.get("city_state", "")
    c_phone = cfg.get("phone", "")
    c_gstin = cfg.get("gstin", "")

    # Retrieve persistent hardware printer preferences
    pset = {}
    try:
        from printer_manager import get_printer_settings
        pset = get_printer_settings()
    except Exception:
        pass

    width_val = float(pset.get("printer_thermal_width_mm") or 80.0)
    width_val = max(40.0, min(150.0, width_val))
    height_mode = pset.get("printer_thermal_height_mode", "auto")
    margin_l = max(1.0, float(pset.get("printer_thermal_margin_left_mm") or 3.0))
    margin_r = max(1.0, float(pset.get("printer_thermal_margin_right_mm") or 3.0))
    margin_t = max(2.0, float(pset.get("printer_thermal_margin_top_mm") or 4.0))
    margin_b = max(2.0, float(pset.get("printer_thermal_margin_bottom_mm") or 4.0))
    font_scale = max(0.7, min(1.4, float(pset.get("printer_thermal_font_scale") or 100.0) / 100.0))
    show_logo = str(pset.get("printer_thermal_show_logo", "1")).strip() in ("1", "true", "True")
    show_barcode = str(pset.get("printer_thermal_show_barcode", "1")).strip() in ("1", "true", "True")

    filename = INVOICES_DIR / f"Thermal_{invoice['invoice_no']}.pdf"

    has_ev = any(invoice.get(k) for k in ["chassis_no", "motor_no", "battery_serial"])

    if height_mode == "fixed":
        total_h = float(pset.get("printer_thermal_custom_height_mm") or 200.0)
    else:
        base_h = 135 if show_logo else 115
        item_h = len(items) * (12 if width_val <= 62 else 11)
        ev_h = 35 if has_ev else 0
        bc_h = 16 if show_barcode else 0
        total_h = max(140.0, base_h + item_h + ev_h + bc_h)

    doc = SimpleDocTemplate(
        str(filename),
        pagesize=(width_val * mm, total_h * mm),
        rightMargin=margin_r * mm, leftMargin=margin_l * mm,
        topMargin=margin_t * mm, bottomMargin=margin_b * mm,
    )

    printable_w = max(34.0, width_val - margin_l - margin_r)
    pw_mm = printable_w * mm
    half_w = pw_mm / 2.0

    fs_brand = max(8.5, round(11.0 * font_scale, 1))
    fs_sub   = max(5.5, round(6.8 * font_scale, 1))
    fs_bold  = max(6.5, round(7.5 * font_scale, 1))
    fs_reg   = max(6.0, round(7.0 * font_scale, 1))
    fs_right = max(6.0, round(7.0 * font_scale, 1))
    fs_rb    = max(6.5, round(7.5 * font_scale, 1))

    t_brand = ParagraphStyle("tb", fontSize=fs_brand, leading=fs_brand + 2.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=TEXT_DARK)
    t_sub   = ParagraphStyle("ts", fontSize=fs_sub, leading=fs_sub + 2.0, fontName="Helvetica", alignment=TA_CENTER, textColor=GRAY)
    t_bold  = ParagraphStyle("tbo", fontSize=fs_bold, leading=fs_bold + 2.0, fontName="Helvetica-Bold", textColor=TEXT_DARK)
    t_reg   = ParagraphStyle("tr", fontSize=fs_reg, leading=fs_reg + 2.0, fontName="Helvetica", textColor=TEXT_DARK)
    t_right = ParagraphStyle("trr", fontSize=fs_right, leading=fs_right + 2.0, fontName="Helvetica", alignment=TA_RIGHT, textColor=TEXT_DARK)
    t_right_b = ParagraphStyle("trrb", fontSize=fs_rb, leading=fs_rb + 2.0, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=TEXT_DARK)

    story = []

    # 1. Showroom Header
    if show_logo:
        _ad = _get_assets_dir()
        logo_file = str(_ad / "logo_transparent.png")
        if not os.path.exists(logo_file):
            logo_file = str(_ad / "logo.png")
        if os.path.exists(logo_file):
            logo_size = min(16.0, width_val * 0.22)
            t_logo = RLImage(logo_file, width=logo_size * mm, height=logo_size * mm)
            t_logo.hAlign = "CENTER"
            story.append(t_logo)
            story.append(Spacer(1, 1.5 * mm))

    story.append(Paragraph(f"{c_name.upper()}", t_brand))
    if c_tag:
        story.append(Paragraph(c_tag, t_sub))
    addr_line = f"{c_addr}, {c_city}" if c_city else c_addr
    if addr_line:
        story.append(Paragraph(addr_line, t_sub))
    story.append(Paragraph(f"Phone: {c_phone} | GST: {c_gstin}", t_sub))
    story.append(Spacer(1, 1.5 * mm))
    story.append(HRFlowable(width="100%", thickness=0.8, color=colors.black, spaceAfter=4))

    # 2. Receipt Meta
    inv_no = invoice.get("invoice_no", "")
    date_str = invoice.get("created_at", datetime.now().strftime("%Y-%m-%d %H:%M"))[:16]
    pay_m = invoice.get("payment_method", "Cash")
    cust_n = customer.get("name") or "Walk-in"
    cust_p = customer.get("phone") or "—"

    meta_table = Table([
        [Paragraph(f"Bill #: <b>{inv_no}</b>", t_reg), Paragraph(f"Date: <b>{date_str}</b>", t_right)],
        [Paragraph(f"Cust: <b>{cust_n}</b>", t_reg), Paragraph(f"Phone: <b>{cust_p}</b>", t_right)],
        [Paragraph(f"Payment: <b>{pay_m}</b>", t_reg), Paragraph(f"Status: <b>{invoice.get('status','Paid')}</b>", t_right)],
    ], colWidths=[half_w, half_w])
    meta_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(meta_table)

    # 3. EV Vehicle Details (if vehicle sold)
    if has_ev:
        story.append(Spacer(1, 1.5 * mm))
        chassis = invoice.get("chassis_no") or "—"
        motor = invoice.get("motor_no") or "—"
        bat = invoice.get("battery_serial") or "—"
        ev_box = [
            [Paragraph("<b>VEHICLE DETAILS:</b>", t_bold), ""],
            [Paragraph(f"Chassis: <b>{chassis}</b>", t_reg), Paragraph(f"Motor: <b>{motor}</b>", t_reg)],
            [Paragraph(f"Battery: <b>{bat}</b>", t_reg), Paragraph(f"Color: <b>{invoice.get('color','—')}</b>", t_reg)]
        ]
        ev_t = Table(ev_box, colWidths=[half_w, half_w])
        ev_t.setStyle(TableStyle([
            ("SPAN", (0, 0), (1, 0)),
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 1.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ]))
        story.append(ev_t)

    story.append(Spacer(1, 1.5 * mm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey, spaceAfter=3))

    # 4. Item List
    col_name = pw_mm * 0.46
    col_qty  = pw_mm * 0.12
    col_rate = pw_mm * 0.20
    col_tot  = pw_mm * 0.22

    i_headers = [
        Paragraph("<b>ITEM</b>", t_bold),
        Paragraph("<b>QTY</b>", ParagraphStyle("h2", fontSize=fs_bold, fontName="Helvetica-Bold", alignment=TA_CENTER)),
        Paragraph("<b>RATE</b>", t_right_b),
        Paragraph("<b>TOTAL</b>", t_right_b),
    ]
    i_data = [i_headers]
    char_limit = 16 if width_val <= 62 else 24
    for it in items:
        p_name = it.get("product_name", "Item")[:char_limit]
        qty = int(it.get("qty", 1))
        rate = float(it.get("unit_price", 0))
        tot = float(it.get("total", 0))
        i_data.append([
            Paragraph(p_name, t_reg),
            Paragraph(str(qty), ParagraphStyle("c", fontSize=fs_reg, fontName="Helvetica", alignment=TA_CENTER)),
            Paragraph(f"{rate:,.0f}", t_right),
            Paragraph(f"{tot:,.0f}", t_right_b),
        ])

    items_t = Table(i_data, colWidths=[col_name, col_qty, col_rate, col_tot])
    items_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(items_t)

    story.append(Spacer(1, 1.5 * mm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey, spaceAfter=3))

    # 5. Calculation Summary
    sub = float(invoice.get("subtotal", 0) or 0)
    disc = float(invoice.get("discount", 0) or 0)
    tax = float(invoice.get("tax_amount", 0) or 0)
    grand = float(invoice.get("total", 0) or 0)
    paid = float(invoice.get("paid_amount", 0) or 0)
    due = max(0.0, grand - paid)

    tot_data = [
        [Paragraph("Subtotal:", t_reg), Paragraph(f"Rs. {sub:,.2f}", t_right)],
    ]
    if disc > 0:
        tot_data.append([Paragraph("Discount:", t_reg), Paragraph(f"- Rs. {disc:,.2f}", t_right)])
    if tax > 0:
        tot_data.append([Paragraph("GST Tax:", t_reg), Paragraph(f"+ Rs. {tax:,.2f}", t_right)])

    inv_id = invoice.get("id")
    tender_rows = []
    if inv_id:
        try:
            tender_rows = db.fetchall("""
                SELECT pt.tender_type, pt.amount_paise
                FROM payment_allocations pa
                JOIN payment_tenders pt ON pt.receipt_id = pa.receipt_id
                WHERE pa.invoice_id = ?
                ORDER BY pt.id ASC
            """, (inv_id,))
        except Exception:
            tender_rows = []

    tender_name_map = {
        "CASH": "Cash",
        "UPI": "UPI",
        "BANK_TRANSFER": "Bank Transfer",
        "CARD": "Card (POS)",
        "FINANCE_DISBURSEMENT": "Finance (Loan)"
    }

    tot_data.append([
        Paragraph("<b>GRAND TOTAL:</b>", t_bold),
        Paragraph(f"<b>Rs. {grand:,.2f}</b>", ParagraphStyle("gb", fontSize=fs_bold + 1, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=BRAND_COLOR))
    ])

    if tender_rows and len(tender_rows) > 1:
        for tr in tender_rows:
            raw_tt = tr["tender_type"]
            t_label = tender_name_map.get(raw_tt, raw_tt.title())
            t_amt = float(tr["amount_paise"]) / 100.0 if tr.get("amount_paise") is not None else float(tr["amount"] or 0)
            tot_data.append([Paragraph(f"Paid ({t_label}):", t_reg), Paragraph(f"Rs. {t_amt:,.2f}", t_right)])
        tot_data.append([Paragraph("Total Paid:", t_bold), Paragraph(f"Rs. {paid:,.2f}", t_right_b)])
    elif tender_rows and len(tender_rows) == 1:
        raw_tt = tender_rows[0]["tender_type"]
        t_label = tender_name_map.get(raw_tt, raw_tt.title())
        tot_data.append([Paragraph(f"Paid ({t_label}):", t_reg), Paragraph(f"Rs. {paid:,.2f}", t_right)])
    else:
        pm = str(invoice.get("payment_method") or "Cash").strip()
        tot_data.append([Paragraph(f"Paid ({pm}):", t_reg), Paragraph(f"Rs. {paid:,.2f}", t_right)])

    tot_data.append([
        Paragraph("Balance Due:", t_bold),
        Paragraph(f"Rs. {due:,.2f}", t_right_b if due > 0 else ParagraphStyle("zero_due", fontSize=fs_bold, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.HexColor("#059669")))
    ])

    tot_t = Table(tot_data, colWidths=[half_w, half_w])
    tot_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 1),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(tot_t)

    # 6. Barcode
    if show_barcode:
        bc_path = generate_barcode(inv_no)
        if bc_path and os.path.exists(bc_path):
            story.append(Spacer(1, 1.5 * mm))
            bc_w = min(48.0, printable_w * 0.82)
            story.append(RLImage(bc_path, width=bc_w * mm, height=9.0 * mm))

    # 7. Thermal Footer
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph("Thank you for riding Electric! Zero Emission", t_sub))
    story.append(Paragraph("Batteries & Motors covered by OEM Warranty", t_sub))
    story.append(Paragraph("*** HAVE A SAFE RIDE ***", ParagraphStyle("hsafe", fontSize=max(5.5, fs_sub - 0.5), fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=GRAY)))

    doc.build(story)
    return str(filename)


# ══════════════════════════════════════════════════════════════════════════════
# WORKSHOP SERVICE JOB SHEET PDF GENERATION
# ══════════════════════════════════════════════════════════════════════════════

def generate_job_card_pdf(job_card: dict) -> str:
    """
    Generate an authentic Workshop Service Job Sheet & Estimate / Tax Bill PDF.
    """
    cfg = db.get_company_settings() if hasattr(db, "get_company_settings") else {}
    c_name       = cfg.get("company_name", "FALCON EV MOTORS")
    c_tagline    = cfg.get("tagline", "Authorized Electric Scooter Showroom & Service Center")
    c_addr       = cfg.get("address", "104 Falcon Avenue, EV Tech Park")
    c_city       = cfg.get("city_state", "Pune, Maharashtra - 411001")
    c_phone      = cfg.get("phone", "+91 98765 43210")
    c_email      = cfg.get("email", "service@falconev.com")
    c_gstin      = cfg.get("gstin", "27AAACF1234A1Z5")

    jc_no = job_card.get("job_card_no", "JC-DRAFT")
    filename = INVOICES_DIR / f"JobSheet_{jc_no}.pdf"
    doc = SimpleDocTemplate(
        str(filename),
        pagesize=A4,
        rightMargin=14 * mm, leftMargin=14 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm,
    )

    brand_style = ParagraphStyle("brand", fontSize=17, leading=19, textColor=BRAND_COLOR, fontName="Helvetica-Bold")
    brand_sub   = ParagraphStyle("brand_sub", fontSize=8, leading=11, textColor=GRAY, fontName="Helvetica")
    jc_title    = ParagraphStyle("jc_title", fontSize=15, leading=17, textColor=TEXT_DARK, fontName="Helvetica-Bold", alignment=TA_RIGHT)
    jc_sub      = ParagraphStyle("jc_sub", fontSize=8, leading=10, textColor=GRAY, fontName="Helvetica", alignment=TA_RIGHT)
    sec_hdr     = ParagraphStyle("sec_hdr", fontSize=8.5, leading=10.5, textColor=BRAND_COLOR, fontName="Helvetica-Bold")
    t_bold      = ParagraphStyle("tb", fontSize=8, leading=10, fontName="Helvetica-Bold", textColor=TEXT_DARK)
    t_reg       = ParagraphStyle("tr", fontSize=8, leading=10, fontName="Helvetica", textColor=TEXT_DARK)
    t_right     = ParagraphStyle("t_right", fontSize=8, leading=10, fontName="Helvetica", alignment=TA_RIGHT, textColor=TEXT_DARK)
    t_right_b   = ParagraphStyle("t_right_b", fontSize=8.5, leading=10.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=TEXT_DARK)
    note_txt    = ParagraphStyle("note_txt", fontSize=7.5, leading=9.5, fontName="Helvetica", textColor=GRAY)

    story = []

    # 1. Header
    assets_dir = _get_assets_dir()
    logo_candidates = [
        str(assets_dir / "logo_transparent.png"),
        str(assets_dir / "logo.png"),
        str(assets_dir / "falcon_logo.png"),
    ]
    logo_path = next((p for p in logo_candidates if os.path.exists(p)), None)
    logo_flow = None
    if logo_path and os.path.exists(logo_path):
        try:
            logo_flow = RLImage(str(logo_path), width=22 * mm, height=22 * mm)
        except Exception:
            logo_flow = None

    company_cell = [
        Paragraph(c_name, brand_style),
        Paragraph(c_tagline, brand_sub),
        Paragraph(f"{c_addr}, {c_city}", brand_sub),
        Paragraph(f"Phone: {c_phone} | Email: {c_email}", brand_sub),
        Paragraph(f"Showroom GSTIN: <b>{c_gstin}</b>", brand_sub),
    ]

    created_at = (job_card.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M"))[:16]
    st_val = job_card.get("status", "OPEN")
    meta_cell = [
        Paragraph("WORKSHOP SERVICE JOB SHEET", jc_title),
        Paragraph("AUTHENTIC SERVICE & ESTIMATE BILL", jc_sub),
        Spacer(1, 2 * mm),
        Paragraph(f"<b>Job Card #:</b> <font color='#065F46'>{jc_no}</font>", ParagraphStyle("jcn", fontSize=9.5, leading=12, alignment=TA_RIGHT, fontName="Helvetica-Bold")),
        Paragraph(f"Date & Time: <b>{created_at}</b>", ParagraphStyle("jcd", fontSize=8, leading=10, alignment=TA_RIGHT, fontName="Helvetica")),
        Paragraph(f"Status: <b>{st_val}</b> | Payment: <b>{job_card.get('payment_method', 'Cash')}</b>", ParagraphStyle("jcs", fontSize=8, leading=10, alignment=TA_RIGHT, fontName="Helvetica")),
    ]

    if logo_flow:
        hdr_data = [[logo_flow, company_cell, meta_cell]]
        hdr_cols = [26 * mm, 80 * mm, 76 * mm]
    else:
        hdr_data = [[company_cell, meta_cell]]
        hdr_cols = [104 * mm, 78 * mm]

    hdr_t = Table(hdr_data, colWidths=hdr_cols)
    hdr_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(hdr_t)
    story.append(Spacer(1, 3 * mm))
    story.append(HRFlowable(width="100%", thickness=1, color=BRAND_COLOR, spaceAfter=3))

    # 2. Customer & Vehicle Details
    c_name_val = job_card.get("customer_name") or "Walk-in Customer"
    c_phone_val = job_card.get("customer_phone") or "—"
    v_model = job_card.get("vehicle_model") or "EV Scooter"
    v_reg = job_card.get("reg_number") or "—"
    v_chassis = job_card.get("chassis_no") or "—"
    v_odo = f"{int(float(job_card.get('odometer_km') or 0)):,} km"
    v_stype = job_card.get("service_type") or "General Periodic Service"
    v_tech = job_card.get("technician_name") or "Workshop Team"

    cust_info = [
        Paragraph("<b>CUSTOMER / OWNER</b>", sec_hdr),
        Spacer(1, 1 * mm),
        Paragraph(f"Name: <b>{c_name_val}</b>", t_reg),
        Paragraph(f"Mobile: <b>{c_phone_val}</b>", t_reg),
        Paragraph(f"Customer ID: <b>{job_card.get('customer_id') or 'WALK-IN'}</b>", t_reg),
    ]

    veh_info = [
        Paragraph("<b>VEHICLE & SERVICE TELEMETRY</b>", sec_hdr),
        Spacer(1, 1 * mm),
        Paragraph(f"Model: <b>{v_model}</b> &nbsp;|&nbsp; Reg No: <b>{v_reg}</b>", t_reg),
        Paragraph(f"Chassis / VIN: <b>{v_chassis}</b>", t_reg),
        Paragraph(f"Odometer: <b>{v_odo}</b> &nbsp;|&nbsp; Technician: <b>{v_tech}</b>", t_reg),
        Paragraph(f"Service Category: <b>{v_stype}</b>", t_reg),
    ]

    grid_t = Table([[cust_info, veh_info]], colWidths=[90 * mm, 92 * mm])
    grid_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), ACCENT),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
    ]))
    story.append(grid_t)
    story.append(Spacer(1, 3 * mm))

    # 3. Customer Complaints & Diagnostics Findings Box
    complaints = job_card.get("complaints") or "Regular scheduled periodic maintenance & safety check."
    work_done = job_card.get("work_done") or "General multi-point EV checkup, brake adjustment, wiring test & road trial."

    diag_data = [
        [Paragraph("<b>CUSTOMER COMPLAINTS / REPORTED ISSUES:</b>", t_bold)],
        [Paragraph(complaints.replace('\n', '<br/>'), t_reg)],
        [Paragraph("<b>DIAGNOSTICS & WORK PERFORMED BY TECHNICIAN:</b>", t_bold)],
        [Paragraph(work_done.replace('\n', '<br/>'), t_reg)],
    ]
    diag_t = Table(diag_data, colWidths=[182 * mm])
    diag_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 1.8 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 3 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3 * mm),
    ]))
    story.append(diag_t)
    story.append(Spacer(1, 3 * mm))

    # 4. Spare Parts Used Table
    story.append(Paragraph("<b>SPARE PARTS & CONSUMABLES USED</b>", sec_hdr))
    story.append(Spacer(1, 1 * mm))

    p_headers = [
        Paragraph("<b>#</b>", ParagraphStyle("h0", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=colors.white)),
        Paragraph("<b>PART / ITEM DESCRIPTION</b>", ParagraphStyle("h1", fontSize=7.5, fontName="Helvetica-Bold", textColor=colors.white)),
        Paragraph("<b>QTY</b>", ParagraphStyle("h2", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_CENTER, textColor=colors.white)),
        Paragraph("<b>UNIT PRICE (Rs.)</b>", ParagraphStyle("h3", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
        Paragraph("<b>TOTAL (Rs.)</b>", ParagraphStyle("h4", fontSize=7.5, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=colors.white)),
    ]
    p_data = [p_headers]
    items = job_card.get("items") or []
    if items:
        for idx, it in enumerate(items, start=1):
            name = it.get("item_name") or "Spare Part"
            qty = float(it.get("qty") or 1)
            qty_str = str(int(qty)) if qty.is_integer() else f"{qty:.1f}"
            price = float(it.get("unit_price") or 0)
            tot = float(it.get("total") or (qty * price))
            p_data.append([
                Paragraph(str(idx), ParagraphStyle("c0", fontSize=8, fontName="Helvetica", alignment=TA_CENTER)),
                Paragraph(name, t_reg),
                Paragraph(qty_str, ParagraphStyle("c2", fontSize=8, fontName="Helvetica", alignment=TA_CENTER)),
                Paragraph(f"{price:,.2f}", t_right),
                Paragraph(f"{tot:,.2f}", t_right_b),
            ])
    else:
        p_data.append([
            Paragraph("—", ParagraphStyle("c0", fontSize=8, fontName="Helvetica", alignment=TA_CENTER)),
            Paragraph("No spare parts replaced (Labor-only service)", t_reg),
            Paragraph("0", ParagraphStyle("c2", fontSize=8, fontName="Helvetica", alignment=TA_CENTER)),
            Paragraph("0.00", t_right),
            Paragraph("0.00", t_right_b),
        ])

    parts_t = Table(p_data, colWidths=[10 * mm, 96 * mm, 18 * mm, 28 * mm, 30 * mm])
    parts_t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND_COLOR),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
    ]))
    story.append(parts_t)
    story.append(Spacer(1, 3 * mm))

    # 5. Financial Calculation Box
    parts_total = float(job_card.get("parts_total") or 0)
    labor_charges = float(job_card.get("labor_charges") or 0)
    discount = float(job_card.get("discount") or 0)
    tax_rate = float(job_card.get("tax_rate") or 18.0)
    tax_amount = float(job_card.get("tax_amount") or 0)
    grand_total = float(job_card.get("grand_total") or 0)
    paid_amount = float(job_card.get("paid_amount") or 0)
    balance_due = max(0.0, grand_total - paid_amount)

    tot_rows = [
        [Paragraph("Spare Parts Total:", t_reg), Paragraph(f"Rs. {parts_total:,.2f}", t_right)],
        [Paragraph("Labor & Service Charges:", t_reg), Paragraph(f"Rs. {labor_charges:,.2f}", t_right)],
    ]
    if discount > 0:
        tot_rows.append([Paragraph("Discount / Concession:", t_reg), Paragraph(f"- Rs. {discount:,.2f}", t_right)])
    if tax_amount > 0:
        tot_rows.append([Paragraph(f"GST ({tax_rate:g}%):", t_reg), Paragraph(f"+ Rs. {tax_amount:,.2f}", t_right)])

    tot_rows.extend([
        [Paragraph("<b>FINAL PAYABLE TOTAL:</b>", ParagraphStyle("gt_lbl", fontSize=9, fontName="Helvetica-Bold", textColor=BRAND_COLOR)),
         Paragraph(f"<b>Rs. {grand_total:,.2f}</b>", ParagraphStyle("gt_val", fontSize=11, fontName="Helvetica-Bold", alignment=TA_RIGHT, textColor=BRAND_COLOR))],
        [Paragraph("Amount Paid / Collected:", t_reg), Paragraph(f"Rs. {paid_amount:,.2f}", t_right)],
        [Paragraph("Balance Due:", t_bold), Paragraph(f"Rs. {balance_due:,.2f}", t_right_b)],
    ])

    tot_t = Table(tot_rows, colWidths=[55 * mm, 35 * mm])
    tot_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_COL),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BACKGROUND", (0, len(tot_rows) - 3), (-1, len(tot_rows) - 3), colors.HexColor("#ECFDF5")),
        ("TOPPADDING", (0, 0), (-1, -1), 1.2 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2 * mm),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.5 * mm),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.5 * mm),
    ]))

    # Wrap totals with Terms in 2 columns
    terms_box = [
        Paragraph("<b>WORKSHOP TERMS & CONDITIONS:</b>", ParagraphStyle("tt", fontSize=7.5, fontName="Helvetica-Bold", textColor=BRAND_COLOR)),
        Paragraph("1. Replaced spare parts carry standard OEM warranty against manufacturing defects.", note_txt),
        Paragraph("2. Vehicle delivered in sound roadworthy condition after inspection & customer trial.", note_txt),
        Paragraph("3. Any operational feedback or issue must be reported within 7 days of service.", note_txt),
        Paragraph("4. Lithium battery packs must be charged using authorized OEM smart chargers only.", note_txt),
    ]
    terms_t = Table([[terms_box, tot_t]], colWidths=[90 * mm, 92 * mm])
    terms_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(terms_t)
    story.append(Spacer(1, 6 * mm))

    # 6. Signatures
    sig_data = [
        [Paragraph("____________________________<br/><b>Customer Sign & Acceptance</b>", ParagraphStyle("cs", fontSize=8, alignment=TA_CENTER, fontName="Helvetica")),
         Paragraph("____________________________<br/><b>Service Manager / Technician</b>", ParagraphStyle("ts", fontSize=8, alignment=TA_CENTER, fontName="Helvetica"))]
    ]
    sig_t = Table(sig_data, colWidths=[91 * mm, 91 * mm])
    sig_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(sig_t)

    doc.build(story)
    return str(filename)
