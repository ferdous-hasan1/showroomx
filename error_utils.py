"""
error_utils.py — User-Friendly Error Formatting & Presentation for Falcon EV ERP.

Translates technical exceptions (SQLite constraints, database locks, validation limits)
into clear, professional, understandable messages for showroom personnel, while keeping
full technical diagnostic details neatly available under an expandable 'Show Details' area.
"""
import re
from typing import Union, Optional, Tuple
from PyQt6.QtWidgets import QMessageBox, QWidget


def humanize_error_message(err: Union[Exception, str], context: str = "") -> Tuple[str, str, str]:
    """
    Translates raw technical exceptions into clean, understandable human explanations.
    Returns: (headline_title, user_explanation, technical_details)
    """
    raw_msg = str(err).strip()
    raw_lower = raw_msg.lower()
    technical_details = f"Technical Details:\n{raw_msg}"

    # 1. Transaction Type / CHECK constraint on customer_transactions or supplier_transactions
    if "check constraint failed: tx_type in" in raw_lower:
        headline = "Transaction Type Not Supported"
        explanation = (
            "The database version currently installed on this computer restricts this payment or transaction category.\n\n"
            "An automatic database upgrade (v15) has been applied to support customer advance credits, refunds, and cancellations. "
            "Please try the operation again."
        )

    # 2. General CHECK constraints
    elif "check constraint failed" in raw_lower:
        headline = "Validation Limit Error"
        match = re.search(r"check constraint failed:\s*(.+)", raw_msg, re.IGNORECASE)
        rule = match.group(1).strip() if match else ""
        if "allocated_amount_paise > 0" in rule or "total_amount_paise > 0" in rule:
            explanation = "The payment or allocation amount must be a positive number greater than ₹ 0.00."
        elif "qty > 0" in rule:
            explanation = "The quantity must be a positive number greater than 0."
        else:
            explanation = "One or more values entered do not meet system validation requirements. Please verify your entries."

    # 3. UNIQUE Constraint Violations (Duplicates)
    elif "unique constraint failed" in raw_lower:
        headline = "Duplicate Record Detected"
        if "invoices.invoice_no" in raw_lower:
            explanation = "An invoice with this invoice number already exists in the system. Please enter or generate a unique invoice number."
        elif "payment_receipts.receipt_no" in raw_lower:
            explanation = "A payment receipt with this reference number already exists. Please use a distinct receipt number."
        elif "credit_notes.credit_note_no" in raw_lower:
            explanation = "A credit note with this number has already been issued."
        elif "customers.phone" in raw_lower:
            explanation = "A customer with this phone number is already registered in the system."
        elif "products.barcode" in raw_lower:
            explanation = "Another product already uses this barcode. Please scan or enter a unique barcode."
        elif "users.username" in raw_lower:
            explanation = "A user account with this username already exists. Please choose a different username."
        else:
            explanation = "A record with this unique identifier or reference code already exists. Please verify that the data is not a duplicate."

    # 4. FOREIGN KEY Constraint Violations (Deletion / Linked Record Protection)
    elif "foreign key constraint failed" in raw_lower:
        headline = "Protected Financial Record"
        explanation = (
            "This record is linked to other active documents (such as invoices, payment receipts, or ledger entries) "
            "and cannot be deleted or modified directly.\n\n"
            "To maintain commercial accounting integrity, please use an explicit cancellation, credit note, or reversal transaction instead."
        )

    # 5. Missing Mandatory Fields (NOT NULL)
    elif "not null constraint failed" in raw_lower:
        headline = "Missing Required Information"
        col = raw_msg.split(".")[-1] if "." in raw_msg else "field"
        col_name = col.replace("_", " ").title()
        explanation = f"The required field '{col_name}' cannot be empty. Please ensure all mandatory fields with an asterisk (*) are filled in."

    # 6. Database Busy / Locked
    elif "database is locked" in raw_lower or "database table is locked" in raw_lower:
        headline = "Database Temporarily Busy"
        explanation = "Another window or background operation is currently accessing the database. Please wait a couple of seconds and try again."

    # 7. Payment Allocation Limit Exceeded
    elif "exceeds total payment" in raw_lower or "allocation limit" in raw_lower:
        headline = "Allocation Amount Mismatch"
        explanation = "The total amount allocated across invoices cannot exceed the actual payment received. Please adjust the allocation amounts."

    # 8. Customer Refund Limit Exceeded
    elif "exceeds customer eligible credit balance" in raw_lower:
        headline = "Refund Balance Exceeded"
        explanation = "The requested refund amount exceeds the customer's available advance credit balance. Please check the customer ledger."

    # 9. Inventory Shortage
    elif "insufficient stock" in raw_lower or "exceeds available stock" in raw_lower:
        headline = "Insufficient Showroom Inventory"
        explanation = "The requested quantity exceeds the stock available in the showroom. Please review your inventory balance before continuing."

    # 10. Supervisor Authentication & Lockout
    elif "supervisor" in raw_lower and ("locked" in raw_lower or "failed" in raw_lower or "pin" in raw_lower):
        headline = "Supervisor Authorization Error"
        explanation = raw_msg

    # 11. Workstation Licensing
    elif "license" in raw_lower or "fingerprint" in raw_lower:
        headline = "Workstation License Notice"
        explanation = raw_msg

    # 12. Generic Fallback
    else:
        headline = "Unable to Complete Action"
        if context:
            explanation = f"Could not {context}.\n\n{raw_msg}"
        else:
            explanation = raw_msg

    return headline, explanation, technical_details


def show_friendly_error(parent: Optional[QWidget], title: str,
                        error: Union[Exception, str], context: str = ""):
    """
    Displays a clear, beautifully styled error dialog with understandable explanation
    and an expandable 'Show Details' section for IT diagnostics.
    """
    headline, explanation, details = humanize_error_message(error, context)

    msg_box = QMessageBox(parent)
    msg_box.setIcon(QMessageBox.Icon.Critical)
    msg_box.setWindowTitle(title or headline)
    msg_box.setText(f"<b style='font-size: 13.5px; color: #DC2626;'>{headline}</b>")
    msg_box.setInformativeText(explanation)
    msg_box.setDetailedText(details)
    msg_box.setStandardButtons(QMessageBox.StandardButton.Ok)

    msg_box.setStyleSheet("""
        QMessageBox {
            background-color: #FFFFFF;
        }
        QLabel {
            font-family: "Helvetica Neue", Arial, sans-serif;
            font-size: 12.5px;
            color: #1E293B;
            line-height: 1.4;
        }
        QTextEdit {
            background-color: #F8FAFC;
            font-family: "Courier New", Courier, monospace;
            font-size: 11px;
            color: #475569;
            border: 1px solid #E2E8F0;
            border-radius: 4px;
        }
        QPushButton {
            background-color: #059669;
            color: #FFFFFF;
            font-size: 12px;
            font-weight: 700;
            border: none;
            border-radius: 6px;
            padding: 6px 20px;
            min-width: 75px;
            min-height: 28px;
        }
        QPushButton:hover {
            background-color: #047857;
        }
    """)
    msg_box.exec()

