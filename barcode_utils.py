"""
barcode_utils.py — Barcode generation helpers
"""
from pathlib import Path
import os

BARCODES_DIR = Path(__file__).parent / "barcodes"
BARCODES_DIR.mkdir(exist_ok=True)


def generate_barcode(value: str, filename: str = None) -> str:
    """Generate a Code128 barcode PNG and return the file path."""
    try:
        import barcode
        from barcode.writer import ImageWriter

        if not filename:
            filename = value.replace("/", "_")

        bc = barcode.get("code128", value, writer=ImageWriter())
        filepath = str(BARCODES_DIR / filename)
        saved = bc.save(filepath, options={"write_text": True, "module_height": 10})
        return saved  # returns path with extension
    except Exception as e:
        print(f"Barcode generation error: {e}")
        return ""


def next_barcode(prefix="FEV") -> str:
    """Auto-generate next barcode based on existing count."""
    from database import fetchone
    row = fetchone("SELECT COUNT(*) as cnt FROM products")
    n = (row["cnt"] if row else 0) + 1
    return f"{prefix}{n:06d}"

