"""
licensing.py — Asymmetric Digital Signature Offline Licensing for Falcon EV ERP.
Uses Ed25519 asymmetric signatures. Private key is kept off-client by franchise authority;
only the public verification key is bundled into this application.
"""
import base64
import hashlib
import json
import os
import platform
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Tuple, Optional, Any

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization
from cryptography.exceptions import InvalidSignature

import database as db

# Bundled public key fallback in case ed25519_public.pem is missing
EMBEDDED_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAjp0/bZJVBYmWHlUoT1KxXhDhUgoQ2VupabYFuRzgw1Q=
-----END PUBLIC KEY-----"""


def _get_raw_hardware_id() -> str:
    """
    Get deterministic hardware identifier across Darwin (macOS), Linux, and Windows.
    """
    sys_name = platform.system()
    if sys_name == "Darwin":
        try:
            import subprocess
            out = subprocess.check_output(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"]).decode("utf-8")
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split("=")[-1].strip().replace('"', "")
        except Exception:
            pass
    elif sys_name == "Linux":
        for p in ["/etc/machine-id", "/var/lib/dbus/machine-id"]:
            if os.path.exists(p):
                try:
                    return Path(p).read_text().strip()
                except Exception:
                    pass
    elif sys_name == "Windows":
        import shutil
        import subprocess
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if shutil.which("wmic"):
            try:
                out = subprocess.check_output(
                    ["wmic", "csproduct", "get", "uuid"],
                    creationflags=no_win, timeout=4,
                ).decode("utf-8", errors="ignore")
                lines = [l.strip() for l in out.splitlines() if l.strip()]
                if len(lines) > 1 and lines[1].upper() != "UUID":
                    return lines[1]
            except Exception:
                pass
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_ComputerSystemProduct).UUID"],
                creationflags=no_win, timeout=6,
            ).decode("utf-8", errors="ignore").strip()
            if out:
                return out
        except Exception:
            pass
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                if val:
                    return str(val).strip()
        except Exception:
            pass

    # Persistent local node identity fallback
    node_file = Path.home() / ".falcon_ev_hardware_node"
    if node_file.exists():
        try:
            return node_file.read_text().strip()
        except Exception:
            pass

    stable_val = f"{platform.node()}-{platform.machine()}"
    try:
        node_file.write_text(stable_val)
    except Exception:
        pass
    return stable_val


def get_machine_fingerprint() -> str:
    """
    Generate a deterministic, stable hardware fingerprint for this local workstation.
    Combines raw hardware UUID, hostname, OS system name, and CPU architecture.
    Returns format: FEV-XXXX-XXXX-XXXX-XXXX
    """
    raw_hw = _get_raw_hardware_id()
    host = platform.node()
    sys_name = platform.system()
    arch = platform.machine()
    raw = f"{raw_hw}:{host}:{sys_name}:{arch}".encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest().upper()
    return f"FEV-{digest[0:4]}-{digest[4:8]}-{digest[8:12]}-{digest[12:16]}"


def get_public_verification_key() -> ed25519.Ed25519PublicKey:
    """
    Load public verification key from local file if present, or fallback to embedded key.
    """
    search_roots = [Path(__file__).parent]
    if hasattr(sys, "_MEIPASS"):
        search_roots.insert(0, Path(sys._MEIPASS))
    for base in search_roots:
        pem_path = base / "ed25519_public.pem"
        if pem_path.exists():
            try:
                data = pem_path.read_bytes()
                return serialization.load_pem_public_key(data)
            except Exception:
                pass
    return serialization.load_pem_public_key(EMBEDDED_PUBLIC_KEY_PEM.encode("utf-8"))


def sign_license_token(private_key_pem: bytes,
                       machine_fingerprint: str,
                       dealership_name: str,
                       dealership_code: str,
                       license_tier: str = "ENTERPRISE",
                       issued_date: Optional[str] = None,
                       expiry_date: Optional[str] = None) -> str:
    """
    Sign an offline license payload using the vendor's Ed25519 private key PEM.
    Returns a compact Base64-encoded JSON token accepted by activate_license().
    """
    priv_key = serialization.load_pem_private_key(private_key_pem, password=None)
    iss = (issued_date or datetime.now().strftime("%Y-%m-%d"))[:10]
    exp = (expiry_date or f"{datetime.now().year + 1}-{datetime.now().strftime('%m-%d')}")[:10]
    fp = machine_fingerprint.strip()
    dname = dealership_name.strip()
    dcode = dealership_code.strip()
    tier = license_tier.strip().upper()

    canonical = canonical_license_payload(fp, dname, dcode, tier, iss, exp)
    sig_b64 = base64.b64encode(priv_key.sign(canonical)).decode("ascii")
    payload = {
        "machine_fingerprint": fp,
        "dealership_name": dname,
        "dealership_code": dcode,
        "license_tier": tier,
        "issued_date": iss,
        "expiry_date": exp,
        "signature_base64": sig_b64,
    }
    raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw_json).decode("ascii")


def canonical_license_payload(fingerprint: str,
                              dealership_name: str,
                              dealership_code: str,
                              tier: str,
                              issued_date: str,
                              expiry_date: str) -> bytes:
    """
    Construct the canonical byte payload used for cryptographic signing and verification.
    """
    payload_str = f"{fingerprint.strip()}|{dealership_name.strip()}|{dealership_code.strip()}|{tier.strip()}|{issued_date.strip()}|{expiry_date.strip()}"
    return payload_str.encode("utf-8")


def decode_license_token(token_str: str) -> Dict[str, Any]:
    """
    Decode a base64-encoded or raw JSON license token string.
    """
    clean_str = token_str.strip()
    # Try decoding base64 first
    try:
        raw_json = base64.b64decode(clean_str).decode("utf-8")
        return json.loads(raw_json)
    except Exception:
        # Fallback to direct JSON
        return json.loads(clean_str)


def verify_license_token(token_str: str,
                         pub_key: Optional[ed25519.Ed25519PublicKey] = None) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Verify the cryptographic signature and validity of a license token.
    Returns: (is_valid, payload_dict, reason_or_status_message)
    """
    try:
        data = decode_license_token(token_str)
    except Exception as e:
        return False, None, f"Invalid license format: {e}"

    required_fields = ["machine_fingerprint", "dealership_name", "dealership_code", "license_tier", "issued_date", "expiry_date", "signature_base64"]
    for f in required_fields:
        if f not in data:
            return False, data, f"Missing required license field: {f}"

    # Verify signature
    try:
        sig_bytes = base64.b64decode(data["signature_base64"])
    except Exception:
        return False, data, "Invalid base64 signature encoding."

    canonical_bytes = canonical_license_payload(
        data["machine_fingerprint"],
        data["dealership_name"],
        data["dealership_code"],
        data["license_tier"],
        data["issued_date"],
        data["expiry_date"]
    )

    if pub_key is None:
        pub_key = get_public_verification_key()

    try:
        pub_key.verify(sig_bytes, canonical_bytes)
    except InvalidSignature:
        return False, data, "Cryptographic signature verification failed (unauthorized or tampered token)."
    except Exception as e:
        return False, data, f"Signature verification error: {e}"

    # Verify machine fingerprint match (or site wildcard "*")
    local_fp = get_machine_fingerprint()
    token_fp = data["machine_fingerprint"].strip()
    if token_fp != "*" and token_fp != local_fp:
        return False, data, f"Machine fingerprint mismatch (Licensed for {token_fp}, current machine is {local_fp})."

    # Verify date expiry
    try:
        exp_date = datetime.strptime(data["expiry_date"][:10], "%Y-%m-%d").date()
        today = datetime.now().date()
        if today > exp_date:
            return False, data, f"License expired on {data['expiry_date']}."
    except Exception as e:
        return False, data, f"Invalid expiry date format: {e}"

    return True, data, "License is valid and verified."


def activate_license(token_str: str) -> Dict[str, Any]:
    """
    Verify and install a new offline license token into the local database.
    """
    is_valid, data, msg = verify_license_token(token_str)
    if not is_valid:
        raise ValueError(msg)

    # Deactivate prior active licenses
    db.execute("UPDATE license_records SET is_active = 0 WHERE is_active = 1")

    # Insert new verified record
    rec_id = db.execute("""
        INSERT INTO license_records (
            machine_fingerprint, dealership_name, dealership_code,
            license_tier, issued_date, expiry_date,
            signature_base64, is_active, activated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, datetime('now', 'localtime'))
    """, (
        data["machine_fingerprint"],
        data["dealership_name"],
        data["dealership_code"],
        data["license_tier"],
        data["issued_date"][:10],
        data["expiry_date"][:10],
        data["signature_base64"]
    ))

    return {
        "id": rec_id,
        "dealership_name": data["dealership_name"],
        "license_tier": data["license_tier"],
        "expiry_date": data["expiry_date"],
        "message": "License successfully activated."
    }


def deactivate_license() -> None:
    """Deactivate any currently active workstation license record."""
    db.execute("UPDATE license_records SET is_active = 0 WHERE is_active = 1")


def get_current_license_status() -> Dict[str, Any]:
    """
    Retrieve current workstation license status and days remaining.
    """
    local_fp = get_machine_fingerprint()
    rec = db.fetchone("SELECT * FROM license_records WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
    if not rec:
        return {
            "status": "UNLICENSED",
            "is_valid": False,
            "machine_fingerprint": local_fp,
            "dealership_name": "Unregistered Showroom",
            "dealership_code": "—",
            "license_tier": "COMMUNITY_EVALUATION",
            "expiry_date": "—",
            "days_remaining": 0,
            "message": "No active commercial license found. Operating in Community Evaluation mode."
        }

    # Re-verify cryptographic signature and hardware binding
    canonical_bytes = canonical_license_payload(
        rec["machine_fingerprint"],
        rec["dealership_name"],
        rec["dealership_code"],
        rec["license_tier"],
        rec["issued_date"],
        rec["expiry_date"]
    )

    try:
        sig_bytes = base64.b64decode(rec["signature_base64"])
        pub_key = get_public_verification_key()
        pub_key.verify(sig_bytes, canonical_bytes)
    except Exception as e:
        return {
            "status": "TAMPERED",
            "is_valid": False,
            "machine_fingerprint": local_fp,
            "dealership_name": rec["dealership_name"],
            "dealership_code": rec["dealership_code"],
            "license_tier": rec["license_tier"],
            "expiry_date": rec["expiry_date"],
            "days_remaining": 0,
            "message": f"License signature validation failed: {e}"
        }

    if rec["machine_fingerprint"] != "*" and rec["machine_fingerprint"] != local_fp:
        return {
            "status": "MACHINE_MISMATCH",
            "is_valid": False,
            "machine_fingerprint": local_fp,
            "licensed_fingerprint": rec["machine_fingerprint"],
            "dealership_name": rec["dealership_name"],
            "dealership_code": rec["dealership_code"],
            "license_tier": rec["license_tier"],
            "expiry_date": rec["expiry_date"],
            "days_remaining": 0,
            "message": f"Hardware mismatch: License bound to {rec['machine_fingerprint']}, current workstation is {local_fp}."
        }

    try:
        exp_date = datetime.strptime(rec["expiry_date"][:10], "%Y-%m-%d").date()
        today = datetime.now().date()
        days_left = (exp_date - today).days
        if days_left < 0:
            return {
                "status": "EXPIRED",
                "is_valid": False,
                "machine_fingerprint": local_fp,
                "dealership_name": rec["dealership_name"],
                "dealership_code": rec["dealership_code"],
                "license_tier": rec["license_tier"],
                "expiry_date": rec["expiry_date"],
                "days_remaining": days_left,
                "message": f"License expired {abs(days_left)} days ago on {rec['expiry_date']}."
            }
    except Exception:
        days_left = 0

    return {
        "status": "ACTIVE",
        "is_valid": True,
        "machine_fingerprint": local_fp,
        "dealership_name": rec["dealership_name"],
        "dealership_code": rec["dealership_code"],
        "license_tier": rec["license_tier"],
        "issued_date": rec["issued_date"],
        "expiry_date": rec["expiry_date"],
        "days_remaining": days_left,
        "message": f"Valid commercial license active ({days_left} days remaining)."
    }
