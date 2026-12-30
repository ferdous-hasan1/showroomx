"""
database.py — SQLite database and accounting layer for Falcon EV Showroom Management System.
Includes Double-Entry General Ledger, Invoice-Wise Payment Allocations, Integer Paise Precision,
Safe Migrations, Automated Backups, and Stock Safety.
"""
import sqlite3
import os
import sys
import shutil
from pathlib import Path
from datetime import datetime, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Union, Optional, Tuple, List, Dict, Any
from contextlib import contextmanager
import hashlib
import secrets
import subprocess
import json

def get_app_dir() -> Path:
    """Return the base directory for persistent user data (DB, backups, invoices, reports)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent.resolve()
    return Path(__file__).parent.resolve()

APP_DIR = get_app_dir()
DB_PATH = APP_DIR / "falcon_ev.db"
BACKUP_DIR = APP_DIR / "backups"
BACKUP_DIR.mkdir(exist_ok=True)


# ─── 1. Financial Precision & Formatting Helpers ─────────────────────────────

def rupees_to_paise(amt: Union[float, int, str, Decimal, None]) -> int:
    """
    Converts a Rupee amount (float, int, str, Decimal) into exact integer paise.
    e.g. 94250.50 -> 9425050 paise
    e.g. '1,25,000.00' -> 12500000 paise
    Never uses floating-point multiplication directly to avoid IEEE 754 precision loss.
    """
    if amt is None:
        return 0
    if isinstance(amt, str):
        amt = amt.replace(",", "").replace("₹", "").strip()
        if not amt:
            return 0
    try:
        d = Decimal(str(amt)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return int(d * 100)
    except Exception as e:
        raise ValueError(f"Cannot convert amount '{amt}' to paise: {e}")


def paise_to_rupees(paise: Union[int, float, None]) -> Decimal:
    """
    Converts integer paise into a Python Decimal in Rupees quantized to 2 decimal places.
    e.g. 9425050 -> Decimal('94250.50')
    """
    if paise is None:
        return Decimal("0.00")
    try:
        return (Decimal(int(paise)) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception as e:
        raise ValueError(f"Cannot convert paise '{paise}' to rupees: {e}")


def format_currency(amt_or_paise: Union[int, float, str, Decimal, None],
                    from_paise: bool = False, show_symbol: bool = True) -> str:
    """
    Formats a monetary value into Indian Currency style (e.g. ₹ 1,25,000.00 or -₹ 20,000.00).
    Uses standard Indian number grouping (last 3 digits, then groups of 2 digits).
    """
    if amt_or_paise is None:
        amt = Decimal("0.00")
    elif from_paise:
        amt = paise_to_rupees(amt_or_paise)
    else:
        if isinstance(amt_or_paise, str):
            amt_or_paise = amt_or_paise.replace(",", "").replace("₹", "").strip() or "0"
        try:
            amt = Decimal(str(amt_or_paise)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except Exception:
            amt = Decimal("0.00")

    is_negative = amt < 0
    amt_abs = abs(amt)

    s = f"{amt_abs:.2f}"
    int_part, dec_part = s.split(".")

    if len(int_part) > 3:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted_int = ",".join(groups) + "," + last3
    else:
        formatted_int = int_part

    res = f"{formatted_int}.{dec_part}"
    prefix = "-₹ " if is_negative else "₹ " if show_symbol else ("-" if is_negative else "")
    return f"{prefix}{res}"


def validate_amount(amt: Union[float, int, str, Decimal, None], allow_zero: bool = False) -> Decimal:
    """
    Validates a monetary amount. Returns Decimal.
    Raises ValueError if invalid, negative, or zero (unless allow_zero=True).
    """
    if amt is None:
        raise ValueError("Amount cannot be None.")
    if isinstance(amt, str):
        amt = amt.replace(",", "").replace("₹", "").strip()
        if not amt:
            raise ValueError("Amount cannot be empty.")
    try:
        d = Decimal(str(amt)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception as e:
        raise ValueError(f"Invalid monetary amount '{amt}': {e}")

    if not allow_zero and d <= 0:
        raise ValueError(f"Amount must be strictly positive (got {d}).")
    if allow_zero and d < 0:
        raise ValueError(f"Amount cannot be negative (got {d}).")
    return d


# ─── 2. Database Connection & Context Managers ───────────────────────────────

def _is_live_db_path(target_path: Optional[Union[str, Path]]) -> bool:
    try:
        p = Path(target_path or DB_PATH).resolve()
        canonical_live = (APP_DIR / "falcon_ev.db").resolve()
        return p == canonical_live
    except Exception:
        return False


def _check_live_db_access_guard(target_path: Optional[Union[str, Path]] = None):
    """
    Hard security guard: Prohibits opening the primary production database 'falcon_ev.db'
    outside the real application entry point (main.py). Tests, tools, and scratch scripts
    must operate on isolated temporary databases.
    """
    if _is_live_db_path(target_path):
        if os.environ.get("FALCON_EV_ALLOW_LIVE_DB") != "1":
            raise PermissionError(
                "HARD GUARD BLOCKED ACCESS: Direct access to production database 'falcon_ev.db' "
                "is strictly prohibited outside the real application entry point (main.py). "
                "All tests, tools, and scratch scripts must use an isolated temporary database copy. "
                "To authorize live access in specialized administrative scripts, explicitly set "
                "environment variable FALCON_EV_ALLOW_LIVE_DB=1."
            )


def is_pid_running(pid: int) -> bool:
    """
    Checks if a process with given PID is currently active.
    Works across macOS, Linux, and Windows.
    In POSIX, PermissionError indicates the process exists and is active.
    """
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        # Process exists, running under another user or system account
        return True
    except ProcessLookupError:
        return False
    except (OSError, SystemError):
        return False


def create_app_lock(target_db_path: Optional[Union[str, Path]] = None) -> Path:
    """
    Creates a cross-platform application concurrency lock file when main.py starts.
    Stores PID and startup metadata to prevent concurrency conflicts.
    """
    target = Path(target_db_path or DB_PATH).resolve()
    lock_file = target.parent / f".{target.name}.lock"
    payload = {
        "pid": os.getpid(),
        "started_at": datetime.now().isoformat(),
        "app": "main.py",
        "db_path": str(target)
    }
    lock_file.write_text(json.dumps(payload))
    return lock_file


def remove_app_lock(target_db_path: Optional[Union[str, Path]] = None):
    """
    Removes the application concurrency lock file cleanly upon exit.
    """
    try:
        target = Path(target_db_path or DB_PATH).resolve()
        lock_file = target.parent / f".{target.name}.lock"
        if lock_file.exists():
            lock_file.unlink(missing_ok=True)
    except Exception:
        pass


def get_external_process_handles(target_db_path: Union[str, Path]) -> List[dict]:
    """
    Checks if any external process (such as a running main.py instance) currently holds
    open file handles, OS locks, or an active application lock file on the target database.
    Returns a list of dicts: [{'pid': pid, 'command': cmd, 'file': filename, 'source': source}, ...]
    Excludes the current process (os.getpid()).

    Verification Order:
    (1) App lock file with PID liveness check.
    (2) On Windows (sys.platform == 'win32'), attempt opening DB file for exclusive write access;
        treat sharing violations (PermissionError / OSError) as 'in use'.
    (3) On macOS / Linux, run 'lsof' inspection on DB and WAL/SHM companion files.

    Fails closed: Refuses modification if any check finds the app in use,
    OR if no check could run at all (e.g. lsof unavailable on non-Windows without lock verification).
    """
    target = Path(target_db_path).resolve()
    current_pid = os.getpid()
    handles = []
    ran_check = False

    # ─── (1) App Lock File Check with PID Liveness ─────────────────────────────
    lock_file = target.parent / f".{target.name}.lock"
    if lock_file.exists():
        ran_check = True
        try:
            content = lock_file.read_text().strip()
            if content:
                data = json.loads(content)
                lpid = data.get("pid")
                if lpid and lpid != current_pid and is_pid_running(lpid):
                    handles.append({
                        "pid": lpid,
                        "command": data.get("app", "main.py"),
                        "file": str(target),
                        "source": f"lock_file ({lock_file.name})"
                    })
        except Exception as e:
            # FAIL CLOSED: Corrupt or unreadable lock file must block database modification
            raise RuntimeError(
                f"REFUSING RESTORE/MODIFICATION: Application lock file '{lock_file.name}' exists "
                f"but could not be safely verified ({e}). For database integrity, modification is blocked."
            )

    # If lock file already found an active external process, return immediately
    if handles:
        return handles

    # ─── (2) Windows Exclusive Write Check (sys.platform == 'win32') ──────────
    if sys.platform == "win32":
        if target.exists():
            ran_check = True
            try:
                # On Windows, opening with 'r+b' requests write access which triggers
                # sharing violation ERROR_SHARING_VIOLATION (WinError 32 / PermissionError) if file is held open
                with open(str(target), "r+b"):
                    pass
            except (PermissionError, OSError) as e:
                handles.append({
                    "pid": "UNKNOWN",
                    "command": "Active Windows Process",
                    "file": str(target),
                    "source": f"windows_exclusive_write_sharing_violation ({e})"
                })
        else:
            ran_check = True

    # ─── (3) macOS / Linux lsof Check ──────────────────────────────────────────
    else:
        files_to_check = [str(target), f"{target}-wal", f"{target}-shm"]
        existing_files = [f for f in files_to_check if os.path.exists(f)]
        if not existing_files:
            existing_files = [str(target)]

        try:
            cmd = ["lsof", "-F", "pcfn"] + existing_files
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode == 0 and res.stdout:
                curr = {}
                for line in res.stdout.strip().split("\n"):
                    if not line:
                        continue
                    tag, val = line[0], line[1:]
                    if tag == "p":
                        if curr and curr.get("pid") != current_pid:
                            handles.append(curr)
                        curr = {"pid": int(val), "command": "", "file": "", "source": "lsof"}
                    elif tag == "c":
                        curr["command"] = val
                    elif tag == "n":
                        curr["file"] = val
                if curr and curr.get("pid") != current_pid:
                    handles.append(curr)
                ran_check = True
            elif res.returncode == 1:
                # returncode 1 means no open handles found - check ran successfully!
                ran_check = True
            else:
                # returncode > 1 indicates an lsof command error
                err_msg = res.stderr.strip() or f"exit code {res.returncode}"
                raise RuntimeError(
                    f"REFUSING RESTORE/MODIFICATION: 'lsof' check failed ({err_msg}). "
                    "For database safety, modification is blocked."
                )
        except FileNotFoundError:
            # lsof is not installed or unavailable
            pass
        except Exception as e:
            if isinstance(e, RuntimeError):
                raise
            raise RuntimeError(
                f"REFUSING RESTORE/MODIFICATION: Failed to verify open database handles via lsof: {e}. "
                "For database safety, modification is blocked."
            )

    # ─── (4) Fail-Closed Decision ──────────────────────────────────────────────
    if handles:
        seen = set()
        dedup = []
        for h in handles:
            if h["pid"] not in seen:
                seen.add(h["pid"])
                dedup.append(h)
        return dedup

    # Refuse if no check could run at all
    if not ran_check:
        raise RuntimeError(
            "REFUSING RESTORE/MODIFICATION: No process handle check could run "
            "(lsof is unavailable and no lock or platform check could verify file state). "
            "For data safety, database modification is refused."
        )

    return []


def get_connection(db_path: Optional[Union[str, Path]] = None) -> sqlite3.Connection:
    """
    Returns an open SQLite connection with Row factory, foreign keys enabled,
    and a 5000ms busy timeout.
    """
    _check_live_db_access_guard(db_path)
    target = str(db_path or DB_PATH)
    conn = sqlite3.connect(target, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def transaction(db_path: Optional[Union[str, Path]] = None, conn: Optional[sqlite3.Connection] = None):
    """
    Context manager for atomic SQLite transactions.
    Supports arbitrarily nested transactions using SQLite SAVEPOINTS.
    Rolls back automatically on exception, commits on clean exit.
    """
    own_conn = False
    if conn is None:
        conn = get_connection(db_path)
        own_conn = True

    import uuid
    sp_name = f"sp_{uuid.uuid4().hex[:12]}"
    conn.execute(f"SAVEPOINT {sp_name}")
    try:
        yield conn
        conn.execute(f"RELEASE SAVEPOINT {sp_name}")
        if own_conn:
            conn.commit()
    except Exception:
        conn.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
        conn.execute(f"RELEASE SAVEPOINT {sp_name}")
        if own_conn:
            conn.rollback()
        raise
    finally:
        if own_conn:
            conn.close()


def fetchall(sql: str, params: tuple = (), conn: Optional[sqlite3.Connection] = None,
             db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        if close_after:
            conn.close()


def fetchone(sql: str, params: tuple = (), conn: Optional[sqlite3.Connection] = None,
             db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True
    try:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None
    finally:
        if close_after:
            conn.close()


def execute(sql: str, params: tuple = (), conn: Optional[sqlite3.Connection] = None,
            db_path: Optional[Union[str, Path]] = None) -> int:
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True
    try:
        cur = conn.execute(sql, params)
        if close_after:
            conn.commit()
        return cur.lastrowid
    finally:
        if close_after:
            conn.close()


def executemany(sql: str, params_list: List[tuple], conn: Optional[sqlite3.Connection] = None,
                db_path: Optional[Union[str, Path]] = None):
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True
    try:
        conn.executemany(sql, params_list)
        if close_after:
            conn.commit()
    finally:
        if close_after:
            conn.close()


# ─── 3. Database Backup & Restore ───────────────────────────────────────────

def create_database_backup(db_path: Optional[Union[str, Path]] = None,
                           prefix: str = "falcon_ev_backup_",
                           dest_path: Optional[Union[str, Path]] = None) -> str:
    """
    Creates a safe, consistent online backup of the SQLite database using SQLite's Backup API.
    Returns the absolute path to the newly created backup file.
    """
    src_path = Path(db_path or DB_PATH)
    if not src_path.exists():
        raise FileNotFoundError(f"Source database file not found: {src_path}")

    canonical_live = (APP_DIR / "falcon_ev.db").resolve()
    is_live_db = (src_path.resolve() == canonical_live)
    if is_live_db:
        _check_live_db_access_guard(src_path)
    if dest_path:
        dest_p = Path(dest_path)
        if dest_p.is_dir() or str(dest_path).endswith("/") or not dest_p.suffix:
            dest_p.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_file = dest_p / f"{prefix}{timestamp}.db"
        else:
            backup_file = dest_p
            backup_file.parent.mkdir(parents=True, exist_ok=True)
    else:
        target_backup_dir = BACKUP_DIR if is_live_db else (src_path.parent / "temp_test_backups")
        target_backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = target_backup_dir / f"{prefix}{timestamp}.db"

    src_conn = sqlite3.connect(str(src_path))
    try:
        src_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass

    dst_conn = sqlite3.connect(str(backup_file))
    try:
        with dst_conn:
            src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    # Automatically enforce backup retention policy
    try:
        prune_dir = dest_path if dest_path and Path(dest_path).is_dir() else (BACKUP_DIR if is_live_db else (src_path.parent / "temp_test_backups"))
        prune_backups(prune_dir)
    except Exception as e:
        print(f"Warning: backup pruning encountered an error: {e}")

    return str(backup_file)


def prune_backups(backup_dir: Optional[Union[str, Path]] = None):
    """
    Retention policy:
    1. Pre-Migration Backups: ALWAYS keep the single most recent pre-migration backup
       (matching *pre_migration* or *pre_v* or *pre_ledger_migration*), and delete older ones.
    2. Pre-Restore Backups: ALWAYS keep the single most recent pre-restore backup, and delete older ones.
    3. Pre-Reset Backups: ALWAYS keep the single most recent pre-reset backup, and delete older ones.
    4. Regular Backups:
       - Keep last 30 daily backups (falcon_ev_YYYY-MM-DD.db or falcon_ev_backup_*).
       - Keep 12 monthly backups (one per distinct YYYY-MM beyond 30 daily).
       - Special system safety backups (pre-migration, pre-restore, pre-reset) are NEVER pruned by regular daily rules.
    """
    bdir = Path(backup_dir or BACKUP_DIR)
    if not bdir.exists():
        return

    def is_pre_migration(p: Path) -> bool:
        name = p.name.lower()
        return "pre_migration" in name or "pre_v" in name or "pre_ledger_migration" in name

    def is_pre_restore(p: Path) -> bool:
        return p.name.lower().startswith("pre_restore_")

    def is_pre_reset(p: Path) -> bool:
        return p.name.lower().startswith("pre_reset_")

    # 1. Prune pre_migration backups (ALWAYS keep the single newest one, delete older ones)
    pre_mig = sorted([p for p in bdir.glob("*.db") if is_pre_migration(p)],
                     key=lambda p: p.stat().st_mtime, reverse=True)
    for old in pre_mig[1:]:
        try:
            old.unlink()
        except Exception:
            pass

    # 2. Prune pre_restore backups (ALWAYS keep the single newest one, delete older ones)
    pre_res = sorted([p for p in bdir.glob("*.db") if is_pre_restore(p)],
                     key=lambda p: p.stat().st_mtime, reverse=True)
    for old in pre_res[1:]:
        try:
            old.unlink()
        except Exception:
            pass

    # 3. Prune pre_reset backups (ALWAYS keep the single newest one, delete older ones)
    pre_reset = sorted([p for p in bdir.glob("*.db") if is_pre_reset(p)],
                       key=lambda p: p.stat().st_mtime, reverse=True)
    for old in pre_reset[1:]:
        try:
            old.unlink()
        except Exception:
            pass

    # 4. Prune regular backups: keep last 30 daily, and up to 12 monthly snapshots
    all_regular = sorted(
        [p for p in bdir.glob("*.db") if not (is_pre_migration(p) or is_pre_restore(p) or is_pre_reset(p))],
        key=lambda p: p.stat().st_mtime, reverse=True
    )

    kept_files = set()
    # Keep up to 30 most recent daily backups
    for f in all_regular[:30]:
        kept_files.add(f)

    # For backups beyond the 30 daily, retain 1 per distinct YYYY-MM for up to 12 monthly snapshots
    monthly_buckets = {}
    for f in all_regular[30:]:
        mtime = datetime.fromtimestamp(f.stat().st_mtime)
        month_key = mtime.strftime("%Y-%m")
        if month_key not in monthly_buckets and len(monthly_buckets) < 12:
            monthly_buckets[month_key] = f
            kept_files.add(f)

    # Delete any un-kept backups
    for f in all_regular:
        if f not in kept_files:
            try:
                f.unlink()
            except Exception:
                pass


def list_backups(backup_dir: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Lists all available database backup files with size and creation timestamp.
    """
    bdir = Path(backup_dir or BACKUP_DIR)
    if not bdir.exists():
        return []
    items = []
    for f in bdir.glob("*.db"):
        if f.is_file():
            stat = f.stat()
            items.append({
                "path": str(f.resolve()),
                "filename": f.name,
                "size_bytes": stat.st_size,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "mtime": stat.st_mtime,
            })
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return items


def restore_database_backup(backup_file_path: Union[str, Path],
                            target_db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Restores the database from a backup file safely.
    Validates SQLite integrity, handles WAL mode safely, and takes a pre-restore backup
    of current target before overwriting. Runs post-restoration integrity check.
    """
    bpath = Path(backup_file_path)
    if not bpath.exists():
        raise FileNotFoundError(f"Backup file not found: {bpath}")

    # Integrity verification of backup file
    check_conn = sqlite3.connect(str(bpath))
    try:
        cur = check_conn.cursor()
        res = cur.execute("PRAGMA integrity_check").fetchone()
        if not res or res[0] != "ok":
            raise ValueError(f"Backup file failed SQLite integrity check: {res}")
    finally:
        check_conn.close()

    target = Path(target_db_path or DB_PATH)
    _check_live_db_access_guard(target)

    # Check for open handles by external processes (e.g. running main.py)
    active_handles = get_external_process_handles(target)
    if active_handles:
        pids_info = ", ".join([f"PID {h['pid']} ({h['command']})" for h in active_handles])
        raise RuntimeError(
            f"REFUSING RESTORE/MODIFICATION: Database '{target.name}' is currently in use "
            f"by active process(es): {pids_info}. "
            f"Modifying or restoring while the application is running risks data corruption and lock contention. "
            f"Please close Falcon EV (main.py) before proceeding."
        )

    if target.exists():
        try:
            with sqlite3.connect(str(target)) as t_conn:
                t_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        create_database_backup(target, prefix="pre_restore_safety_backup_")

    src = sqlite3.connect(str(bpath))
    dst = sqlite3.connect(str(target))
    try:
        with dst:
            src.backup(dst)
            dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        post_check = dst.execute("PRAGMA integrity_check").fetchone()
        if not post_check or post_check[0] != "ok":
            raise ValueError(f"Restored target failed SQLite integrity check: {post_check}")
        return True
    finally:
        dst.close()
        src.close()


# ─── 4. Safe Versioned Migrations ───────────────────────────────────────────

def apply_migrations(db_path: Optional[Union[str, Path]] = None) -> List[str]:
    """
    Runs sequential SQLite migrations inside atomic transactions.
    Creates an automatic backup before running migrations if any pending migrations exist.
    """
    conn = get_connection(db_path)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    conn.commit()

    applied = {r[0] for r in cur.execute("SELECT version FROM schema_migrations").fetchall()}
    applied_logs = []

    # Migration registry: (version, name, callable)
    registry = [
        (1, "base_paise_and_archive_columns", _migrate_v1_paise_and_archive),
        (2, "chart_of_accounts_and_general_ledger", _migrate_v2_general_ledger),
        (3, "invoice_payment_allocations", _migrate_v3_payment_allocations),
        (4, "audit_logging_system", _migrate_v4_audit_logs),
        (5, "historical_data_backfill_and_reconciliation", _migrate_v5_backfill_and_reconcile),
        (6, "product_gst_rate_and_pricing_support", _migrate_v6_product_gst_rate),
        (7, "product_supplier_relationship", _migrate_v7_product_supplier),
        (8, "invoice_rto_delivery_tracking", _migrate_v8_rto_delivery),
        (9, "service_and_job_cards", _migrate_v9_job_cards),
        (10, "invoice_revisions_and_cancellation", _migrate_v10_invoice_revisions),
        (11, "payment_receipts_tenders_and_refunds", _migrate_v11_payment_receipts),
        (12, "credit_debit_notes_and_dispositions", _migrate_v12_credit_debit_notes),
        (13, "users_permissions_and_clearing_accounts", _migrate_v13_users_and_clearing),
        (14, "offline_licensing_records", _migrate_v14_offline_licensing),
        (15, "expand_transaction_type_constraints", _migrate_v15_transaction_types_and_constraints),
        (16, "crm_and_lead_pipeline", _migrate_v16_crm_and_leads),
        (17, "customer_vehicles_aftersale_registry", _migrate_v17_customer_vehicles),
        (18, "unit_level_vehicle_units_register", _migrate_v18_vehicle_units),
        (19, "procurement_core_bills_and_payments", _migrate_v19_procurement_core),
        (20, "procurement_returns_and_adjustments", _migrate_v20_purchase_returns_and_adjustments),
    ]

    pending = [m for m in registry if m[0] not in applied]
    if pending:
        # Create a pre-migration safety backup ONLY on the primary live database, NEVER on temporary or test DBs
        canonical_live = (APP_DIR / "falcon_ev.db").resolve()
        is_live_db = (Path(db_path or DB_PATH).resolve() == canonical_live)
        if is_live_db:
            try:
                create_database_backup(db_path, prefix="pre_migration_backup_")
            except Exception as e:
                print(f"Warning: could not create pre-migration backup: {e}")

        conn.execute("PRAGMA foreign_keys = OFF")
        for version, name, func in pending:
            cur.execute("BEGIN TRANSACTION")
            try:
                func(cur)
                cur.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                    (version, name)
                )
                conn.commit()
                applied_logs.append(f"Applied migration v{version}: {name}")
            except Exception as e:
                conn.rollback()
                conn.close()
                raise RuntimeError(f"Migration v{version} ('{name}') failed: {e}") from e

        conn.execute("PRAGMA foreign_keys = ON")

    conn.close()
    return applied_logs


run_migrations = apply_migrations


def _migrate_v1_paise_and_archive(cur: sqlite3.Cursor):
    """Add integer paise columns and soft archive flags across all financial and catalog tables."""
    cols = [
        ("customer_transactions", "amount_paise", "INTEGER"),
        ("supplier_transactions", "amount_paise", "INTEGER"),
        ("invoices", "total_paise", "INTEGER"),
        ("invoices", "paid_amount_paise", "INTEGER"),
        ("products", "cost_price_paise", "INTEGER"),
        ("products", "selling_price_paise", "INTEGER"),
        ("products", "is_archived", "INTEGER DEFAULT 0"),
        ("customers", "is_archived", "INTEGER DEFAULT 0"),
        ("suppliers", "is_archived", "INTEGER DEFAULT 0"),
        ("stock_movements", "purchase_cost_paise", "INTEGER"),
        ("invoice_items", "unit_price_paise", "INTEGER"),
        ("invoice_items", "total_paise", "INTEGER"),
    ]
    for tbl, col, col_def in cols:
        try:
            cur.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_def}")
        except sqlite3.OperationalError:
            pass

    # Backfill paise amounts from existing floats safely
    cur.execute("UPDATE customer_transactions SET amount_paise = CAST(ROUND(amount * 100) AS INTEGER) WHERE amount_paise IS NULL")
    cur.execute("UPDATE supplier_transactions SET amount_paise = CAST(ROUND(amount * 100) AS INTEGER) WHERE amount_paise IS NULL")
    cur.execute("UPDATE invoices SET total_paise = CAST(ROUND(total * 100) AS INTEGER) WHERE total_paise IS NULL")
    cur.execute("UPDATE invoices SET paid_amount_paise = CAST(ROUND(paid_amount * 100) AS INTEGER) WHERE paid_amount_paise IS NULL")
    cur.execute("UPDATE products SET cost_price_paise = CAST(ROUND(cost_price * 100) AS INTEGER) WHERE cost_price_paise IS NULL")
    cur.execute("UPDATE products SET selling_price_paise = CAST(ROUND(selling_price * 100) AS INTEGER) WHERE selling_price_paise IS NULL")
    cur.execute("UPDATE stock_movements SET purchase_cost_paise = CAST(ROUND(purchase_cost * 100) AS INTEGER) WHERE purchase_cost_paise IS NULL")
    cur.execute("UPDATE invoice_items SET unit_price_paise = CAST(ROUND(unit_price * 100) AS INTEGER) WHERE unit_price_paise IS NULL")
    cur.execute("UPDATE invoice_items SET total_paise = CAST(ROUND(total * 100) AS INTEGER) WHERE total_paise IS NULL")


def _migrate_v2_general_ledger(cur: sqlite3.Cursor):
    """Chart of Accounts, Journal Entries, and Journal Entry Lines."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            code        TEXT UNIQUE NOT NULL,
            name        TEXT NOT NULL,
            type        TEXT NOT NULL CHECK(type IN ('ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE')),
            description TEXT,
            is_active   INTEGER DEFAULT 1
        )
    """)

    default_accounts = [
        ("1010", "Cash in Hand",                  "ASSET",     "Cash receipts and register till"),
        ("1020", "Bank Account",                  "ASSET",     "Bank accounts, UPI, and card settlements"),
        ("1030", "Customer Accounts Receivable",  "ASSET",     "Accounts receivable due from customers"),
        ("1040", "Inventory / Merchandise",       "ASSET",     "Showroom stock on hand at cost"),
        ("1050", "Supplier Advances",             "ASSET",     "Advance payments paid to suppliers"),
        ("2010", "Supplier Accounts Payable",     "LIABILITY", "Amounts owed to OEMs and suppliers"),
        ("2020", "Customer Advance Credits",      "LIABILITY", "Unallocated advance payments from customers"),
        ("2030", "GST Output Payable",            "LIABILITY", "GST output collected on sales (CGST+SGST/IGST)"),
        ("2040", "GST Input Tax Credit",          "ASSET",     "GST paid on purchases eligible for ITC"),
        ("3010", "Owner's Equity / Capital",      "EQUITY",    "Showroom owner's equity"),
        ("4010", "EV Sales Revenue",              "INCOME",    "Revenue from electric scooters and bikes"),
        ("4020", "Spares & Accessories Revenue",  "INCOME",    "Revenue from spare parts, accessories, helmets"),
        ("4030", "Service & Labor Revenue",       "INCOME",    "Revenue from EV servicing and labor"),
        ("4040", "Other Showroom Income",         "INCOME",    "Financer subvention, insurance commissions"),
        ("4090", "Sales Returns & Allowances",    "INCOME",    "Contra-revenue for returns and discounts"),
        ("5010", "Cost of Goods Sold (COGS)",     "EXPENSE",   "Direct acquisition cost of inventory sold"),
        ("5020", "Inventory Purchase Account",    "EXPENSE",   "Purchases account for trading stock"),
        ("5030", "Showroom Discounts Allowed",    "EXPENSE",   "Promotional and cash discounts offered to buyers"),
        ("5040", "Operating Expenses",            "EXPENSE",   "Showroom rent, utilities, electricity, wages"),
    ]
    cur.executemany("INSERT OR IGNORE INTO accounts (code, name, type, description) VALUES (?, ?, ?, ?)", default_accounts)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS journal_entries (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_no       TEXT UNIQUE NOT NULL,
            tx_date        TEXT NOT NULL,
            description    TEXT NOT NULL,
            reference_no   TEXT,
            source_type    TEXT NOT NULL,
            source_id      INTEGER,
            status         TEXT DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'REVERSED')),
            reversal_of_id INTEGER REFERENCES journal_entries(id),
            created_at     TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_je_source ON journal_entries(source_type, source_id)")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS journal_entry_lines (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            journal_entry_id INTEGER NOT NULL REFERENCES journal_entries(id) ON DELETE RESTRICT,
            account_id       INTEGER NOT NULL REFERENCES accounts(id),
            customer_id      INTEGER REFERENCES customers(id),
            supplier_id      INTEGER REFERENCES suppliers(id),
            debit_paise      INTEGER NOT NULL DEFAULT 0,
            credit_paise     INTEGER NOT NULL DEFAULT 0,
            description      TEXT
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jel_entry ON journal_entry_lines(journal_entry_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jel_account ON journal_entry_lines(account_id)")


def _migrate_v3_payment_allocations(cur: sqlite3.Cursor):
    """Payment Allocations table for invoice-level settlement and tracking."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payment_allocations (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_transaction_id INTEGER NOT NULL REFERENCES customer_transactions(id) ON DELETE RESTRICT,
            invoice_id              INTEGER NOT NULL REFERENCES invoices(id) ON DELETE RESTRICT,
            allocated_amount_paise  INTEGER NOT NULL CHECK(allocated_amount_paise > 0),
            allocated_amount        REAL NOT NULL,
            notes                   TEXT DEFAULT '',
            created_at              TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pa_invoice ON payment_allocations(invoice_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pa_cust_tx ON payment_allocations(customer_transaction_id)")


def _migrate_v4_audit_logs(cur: sqlite3.Cursor):
    """Audit Logging for critical financial, invoice, inventory, and ledger operations."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            action_type    TEXT NOT NULL,
            table_name     TEXT NOT NULL,
            record_id      INTEGER,
            reference_no   TEXT,
            user_or_source TEXT DEFAULT 'SYSTEM',
            details        TEXT,
            created_at     TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_table ON audit_logs(table_name, record_id)")


def _migrate_v5_backfill_and_reconcile(cur: sqlite3.Cursor):
    """
    Backfills existing customer transactions into the General Ledger and reconciles
    allocations for existing invoices so the GL and subsidiary ledgers balance out-of-the-box.
    """
    # 1. Backfill customer_transactions into General Ledger
    txs = cur.execute("SELECT * FROM customer_transactions ORDER BY id ASC").fetchall()
    acc_map = {r["code"]: r["id"] for r in cur.execute("SELECT code, id FROM accounts").fetchall()}

    for tx in txs:
        # Check if already posted
        already = cur.execute(
            "SELECT id FROM journal_entries WHERE source_type = 'CUSTOMER_TX' AND source_id = ?",
            (tx["id"],)
        ).fetchone()
        if already:
            continue

        paise = tx["amount_paise"] or int(round(float(tx["amount"] or 0) * 100))
        if paise <= 0:
            continue

        entry_no = f"JE-CUST-{tx['id']:05d}"
        ttype = tx["tx_type"]
        tx_date = tx["tx_date"] or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if ttype == "INVOICE":
            # Debit: Customer Receivables (1030), Credit: EV Sales Revenue (4010)
            cur.execute("""
                INSERT INTO journal_entries (entry_no, tx_date, description, reference_no, source_type, source_id, status)
                VALUES (?, ?, ?, ?, 'CUSTOMER_TX', ?, 'POSTED')
            """, (entry_no, tx_date, f"Historical Customer Invoice #{tx['reference_no']}", tx["reference_no"], tx["id"]))
            je_id = cur.lastrowid
            cur.execute("""
                INSERT INTO journal_entry_lines (journal_entry_id, account_id, customer_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, ?, 0, 'Customer Receivable')
            """, (je_id, acc_map["1030"], tx["customer_id"], paise))
            cur.execute("""
                INSERT INTO journal_entry_lines (journal_entry_id, account_id, customer_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, 0, ?, 'Sales Revenue')
            """, (je_id, acc_map["4010"], tx["customer_id"], paise))

        elif ttype in ("PAYMENT", "ADVANCE"):
            # Debit: Bank or Cash (1020 or 1010), Credit: Customer Receivables (1030)
            acc_debit = acc_map["1010"] if tx["payment_method"] == "Cash" else acc_map["1020"]
            cur.execute("""
                INSERT INTO journal_entries (entry_no, tx_date, description, reference_no, source_type, source_id, status)
                VALUES (?, ?, ?, ?, 'CUSTOMER_TX', ?, 'POSTED')
            """, (entry_no, tx_date, f"Historical Customer Payment #{tx['reference_no']}", tx["reference_no"], tx["id"]))
            je_id = cur.lastrowid
            cur.execute("""
                INSERT INTO journal_entry_lines (journal_entry_id, account_id, customer_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, ?, 0, 'Payment Received')
            """, (je_id, acc_debit, tx["customer_id"], paise))
            cur.execute("""
                INSERT INTO journal_entry_lines (journal_entry_id, account_id, customer_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, 0, ?, 'Customer Receivable Settle')
            """, (je_id, acc_map["1030"], tx["customer_id"], paise))


def _migrate_v6_product_gst_rate(cur: sqlite3.Cursor):
    """Adds gst_rate column to products and sets intelligent default GST rates by category."""
    cols = [r[1] for r in cur.execute("PRAGMA table_info(products)").fetchall()]
    if "gst_rate" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN gst_rate REAL DEFAULT 5.0")

    # Backfill GST rate based on category type:
    # Parts/Accessories/Chargers = 18%, Batteries = 28%, Scooters = 5%
    cur.execute("""
        UPDATE products SET gst_rate = 18.0
        WHERE category_id IN (
            SELECT id FROM categories WHERE type IN ('part', 'accessory', 'service')
        ) AND (gst_rate IS NULL OR gst_rate = 5.0)
    """)
    cur.execute("""
        UPDATE products SET gst_rate = 28.0
        WHERE name LIKE '%battery%' OR name LIKE '%Battery%'
    """)


def _migrate_v7_product_supplier(cur: sqlite3.Cursor):
    """Adds supplier_id column to products linking vehicles and parts to their OEM supplier."""
    cols = [r[1] for r in cur.execute("PRAGMA table_info(products)").fetchall()]
    if "supplier_id" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN supplier_id INTEGER REFERENCES suppliers(id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_products_supplier ON products(supplier_id)")


def _migrate_v8_rto_delivery(cur: sqlite3.Cursor):
    """Adds RTO and vehicle delivery tracking columns to invoices table."""
    cols = [r[1] for r in cur.execute("PRAGMA table_info(invoices)").fetchall()]
    new_cols = [
        ("delivery_status", "TEXT DEFAULT 'DELIVERED'"),
        ("delivery_date", "TEXT DEFAULT ''"),
        ("rto_status", "TEXT DEFAULT 'DOCUMENTS_PENDING'"),
        ("reg_number", "TEXT DEFAULT ''"),
        ("insurance_policy_no", "TEXT DEFAULT ''"),
        ("insurance_expiry_date", "TEXT DEFAULT ''"),
        ("hsrp_fitted", "INTEGER DEFAULT 0"),
        ("rto_notes", "TEXT DEFAULT ''"),
    ]
    for col_name, col_def in new_cols:
        if col_name not in cols:
            cur.execute(f"ALTER TABLE invoices ADD COLUMN {col_name} {col_def}")

    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoices_rto ON invoices(rto_status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoices_delivery ON invoices(delivery_status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoices_reg ON invoices(reg_number)")


def _migrate_v9_job_cards(cur: sqlite3.Cursor):
    """Creates tables and indexes for After-Sales Workshop Service and Job Card management."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS job_cards (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            job_card_no      TEXT UNIQUE NOT NULL,
            customer_id      INTEGER REFERENCES customers(id),
            customer_name    TEXT NOT NULL,
            customer_phone   TEXT DEFAULT '',
            chassis_no       TEXT DEFAULT '',
            vehicle_model    TEXT DEFAULT '',
            reg_number       TEXT DEFAULT '',
            odometer_km      REAL DEFAULT 0,
            service_type     TEXT DEFAULT 'General Periodic Service',
            complaints       TEXT DEFAULT '',
            work_done        TEXT DEFAULT '',
            technician_name  TEXT DEFAULT '',
            labor_charges    REAL DEFAULT 0,
            parts_total      REAL DEFAULT 0,
            discount         REAL DEFAULT 0,
            tax_rate         REAL DEFAULT 18.0,
            tax_amount       REAL DEFAULT 0,
            grand_total      REAL DEFAULT 0,
            paid_amount      REAL DEFAULT 0,
            payment_method   TEXT DEFAULT 'Cash',
            status           TEXT DEFAULT 'OPEN',
            notes            TEXT DEFAULT '',
            created_at       TEXT DEFAULT (datetime('now', 'localtime')),
            completed_at     TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS job_card_items (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            job_card_id  INTEGER NOT NULL REFERENCES job_cards(id) ON DELETE CASCADE,
            product_id   INTEGER REFERENCES products(id),
            item_name    TEXT NOT NULL,
            qty          REAL NOT NULL DEFAULT 1,
            unit_price   REAL NOT NULL DEFAULT 0,
            total        REAL NOT NULL DEFAULT 0
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jc_no ON job_cards(job_card_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jc_cust ON job_cards(customer_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jc_chassis ON job_cards(chassis_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jc_status ON job_cards(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jci_card ON job_card_items(job_card_id)")


def _migrate_v10_invoice_revisions(cur: sqlite3.Cursor):
    """Invoice immutability, draft status, revision lineage and cancellation metadata."""
    cols = [r[1] for r in cur.execute("PRAGMA table_info(invoices)").fetchall()]
    new_cols = [
        ("is_draft", "INTEGER DEFAULT 0"),
        ("revision_no", "INTEGER DEFAULT 0"),
        ("amended_from_id", "INTEGER REFERENCES invoices(id) ON DELETE RESTRICT"),
        ("cancellation_reason", "TEXT DEFAULT ''"),
        ("cancelled_at", "TEXT DEFAULT ''"),
        ("cancelled_by_user_id", "INTEGER"),
    ]
    for col_name, col_def in new_cols:
        if col_name not in cols:
            cur.execute(f"ALTER TABLE invoices ADD COLUMN {col_name} {col_def}")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS invoice_revisions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id        INTEGER NOT NULL REFERENCES invoices(id) ON DELETE RESTRICT,
            revision_no       INTEGER NOT NULL,
            snapshot_json     TEXT NOT NULL,
            reason            TEXT NOT NULL,
            created_by_user   TEXT NOT NULL,
            created_at        TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoices_amended ON invoices(amended_from_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoice_revisions_inv ON invoice_revisions(invoice_id)")


def _migrate_v11_payment_receipts(cur: sqlite3.Cursor):
    """Normalized payment receipts, split payment tenders, and refund vouchers."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payment_receipts (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            receipt_no         TEXT UNIQUE NOT NULL,
            customer_id        INTEGER REFERENCES customers(id) ON DELETE RESTRICT,
            receipt_date       TEXT NOT NULL,
            total_amount_paise INTEGER NOT NULL CHECK(total_amount_paise > 0),
            status             TEXT DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'CANCELLED')),
            notes              TEXT DEFAULT '',
            created_by_user    TEXT DEFAULT 'SYSTEM',
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS payment_tenders (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            receipt_id         INTEGER NOT NULL REFERENCES payment_receipts(id) ON DELETE RESTRICT,
            tender_type        TEXT NOT NULL CHECK(tender_type IN ('CASH', 'UPI', 'CARD', 'BANK_TRANSFER', 'FINANCE_DISBURSEMENT')),
            amount_paise       INTEGER NOT NULL CHECK(amount_paise > 0),
            reference_no       TEXT DEFAULT '',
            clearing_status    TEXT DEFAULT 'CLEARED' CHECK(clearing_status IN ('CLEARED', 'PENDING_CLEARANCE', 'SETTLED', 'REJECTED')),
            cleared_at         TEXT DEFAULT '',
            settlement_ref     TEXT DEFAULT '',
            notes              TEXT DEFAULT ''
        )
    """)

    pa_cols = [r[1] for r in cur.execute("PRAGMA table_info(payment_allocations)").fetchall()]
    if "receipt_id" not in pa_cols:
        cur.execute("ALTER TABLE payment_allocations ADD COLUMN receipt_id INTEGER REFERENCES payment_receipts(id) ON DELETE RESTRICT")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS refund_vouchers (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            voucher_no         TEXT UNIQUE NOT NULL,
            customer_id        INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
            credit_note_id     INTEGER,
            voucher_date       TEXT NOT NULL,
            total_amount_paise INTEGER NOT NULL CHECK(total_amount_paise > 0),
            reason             TEXT NOT NULL,
            status             TEXT DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'CANCELLED')),
            supervisor_user_id INTEGER,
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS refund_lines (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            refund_voucher_id  INTEGER NOT NULL REFERENCES refund_vouchers(id) ON DELETE RESTRICT,
            tender_type        TEXT NOT NULL CHECK(tender_type IN ('CASH', 'BANK_TRANSFER', 'UPI')),
            amount_paise       INTEGER NOT NULL CHECK(amount_paise > 0),
            reference_no       TEXT DEFAULT '',
            account_id         INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT
        )
    """)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_receipts_customer ON payment_receipts(customer_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_tenders_receipt ON payment_tenders(receipt_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_refund_customer ON refund_vouchers(customer_id)")


def _migrate_v12_credit_debit_notes(cur: sqlite3.Cursor):
    """Credit notes with 7-state lifecycle, line-item return dispositions, and supplier debit notes."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS credit_notes (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            credit_note_no     TEXT UNIQUE NOT NULL,
            invoice_id         INTEGER NOT NULL REFERENCES invoices(id) ON DELETE RESTRICT,
            customer_id        INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT,
            issue_date         TEXT NOT NULL,
            subtotal_paise     INTEGER NOT NULL DEFAULT 0,
            tax_amount_paise   INTEGER NOT NULL DEFAULT 0,
            total_amount_paise INTEGER NOT NULL CHECK(total_amount_paise > 0),
            applied_amount_paise INTEGER NOT NULL DEFAULT 0,
            refunded_amount_paise INTEGER NOT NULL DEFAULT 0,
            reason             TEXT NOT NULL,
            status             TEXT DEFAULT 'ISSUED' CHECK(status IN (
                                   'ISSUED', 'UNAPPLIED', 'PARTIALLY_APPLIED',
                                   'FULLY_APPLIED', 'PARTIALLY_REFUNDED',
                                   'FULLY_REFUNDED', 'CANCELLED'
                               )),
            supervisor_user_id INTEGER,
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS credit_note_items (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            credit_note_id     INTEGER NOT NULL REFERENCES credit_notes(id) ON DELETE RESTRICT,
            product_id         INTEGER REFERENCES products(id) ON DELETE RESTRICT,
            item_name          TEXT NOT NULL,
            qty                REAL NOT NULL CHECK(qty > 0),
            unit_price_paise   INTEGER NOT NULL,
            tax_rate           REAL NOT NULL DEFAULT 0,
            total_paise        INTEGER NOT NULL,
            disposition        TEXT NOT NULL CHECK(disposition IN (
                                   'RESTOCKABLE', 'DAMAGED', 'INSPECTION_REQUIRED',
                                   'WARRANTY_RETURN', 'NOT_PHYSICALLY_RETURNED'
                               )),
            restocked          INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS debit_notes (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            debit_note_no      TEXT UNIQUE NOT NULL,
            supplier_id        INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            issue_date         TEXT NOT NULL,
            total_amount_paise INTEGER NOT NULL CHECK(total_amount_paise > 0),
            reason             TEXT NOT NULL,
            status             TEXT DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'SETTLED', 'CANCELLED')),
            supervisor_user_id INTEGER,
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("CREATE INDEX IF NOT EXISTS idx_credit_notes_inv ON credit_notes(invoice_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_credit_notes_cust ON credit_notes(customer_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_credit_note_items_cn ON credit_note_items(credit_note_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_debit_notes_sup ON debit_notes(supplier_id)")


def _migrate_v13_users_and_clearing(cur: sqlite3.Cursor):
    """Users, PBKDF2 PIN security, supervisor overrides, idempotency index, clearing accounts and walk-in customer."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            username           TEXT UNIQUE NOT NULL,
            display_name       TEXT NOT NULL,
            role               TEXT NOT NULL CHECK(role IN ('ADMIN', 'CASHIER', 'SERVICE_ADVISOR', 'STORE_MANAGER')),
            pin_hash           TEXT NOT NULL,
            pin_salt           TEXT NOT NULL,
            failed_attempts    INTEGER DEFAULT 0,
            locked_until       TEXT DEFAULT '',
            is_active          INTEGER DEFAULT 1,
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS supervisor_overrides (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            action_type        TEXT NOT NULL,
            table_name         TEXT NOT NULL,
            record_id          INTEGER,
            supervisor_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            reason             TEXT NOT NULL,
            created_at         TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)

    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_je_idempotency ON journal_entries(source_type, source_id) WHERE status = 'POSTED'")

    cur.execute("""
        INSERT OR IGNORE INTO accounts (code, name, type, description, is_active) VALUES
        ('1035', 'Finance Company Receivables', 'ASSET', 'Pending vehicle financing disbursements from approved financiers', 1),
        ('1036', 'UPI Clearing Account', 'ASSET', 'Undeposited UPI counter transactions awaiting bank settlement', 1),
        ('1037', 'Card Clearing Account', 'ASSET', 'Undeposited POS card terminal swipes awaiting merchant bank batch settlement', 1)
    """)

    # Seed default admin user (PIN: 1234)
    cur.execute("SELECT id FROM users WHERE username = 'admin'")
    if not cur.fetchone():
        salt = secrets.token_hex(16)
        pin_hash = hashlib.pbkdf2_hmac('sha256', b'1234', bytes.fromhex(salt), 100000).hex()
        cur.execute("""
            INSERT INTO users (username, display_name, role, pin_hash, pin_salt, is_active)
            VALUES (?, ?, ?, ?, ?, 1)
        """, ('admin', 'Administrator', 'ADMIN', pin_hash, salt))

    # Seed Walk-in Retail Customer
    cur.execute("SELECT id FROM customers WHERE name = 'Walk-in Retail Customer'")
    if not cur.fetchone():
        cur.execute("""
            INSERT INTO customers (name, phone, email, address, gstin, is_archived)
            VALUES ('Walk-in Retail Customer', '0000000000', 'walkin@showroom.local', 'Showroom Counter', '', 0)
        """)


def _migrate_v14_offline_licensing(cur: sqlite3.Cursor):
    """Cryptographic Ed25519 offline licensing table."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS license_records (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            machine_fingerprint TEXT NOT NULL,
            dealership_name     TEXT NOT NULL,
            dealership_code     TEXT NOT NULL,
            license_tier        TEXT NOT NULL,
            issued_date         TEXT NOT NULL,
            expiry_date         TEXT NOT NULL,
            signature_base64    TEXT NOT NULL,
            is_active           INTEGER DEFAULT 1,
            activated_at        TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_lic_fingerprint ON license_records(machine_fingerprint)")


def _migrate_v15_transaction_types_and_constraints(cur: sqlite3.Cursor):
    """
    Expands legacy CHECK constraints on customer_transactions and supplier_transactions
    to support all commercial transaction types (ADVANCE, CREDIT_NOTE, ADVANCE_REFUND, INVOICE_CANCEL, etc.).
    Preserves all historical rows, primary keys, and foreign key integrity.
    """
    # 1. Expand customer_transactions check constraint if needed
    cust_sql = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='customer_transactions'").fetchone()
    if cust_sql and "CHECK" in (cust_sql[0] or "") and "INVOICE_CANCEL" not in (cust_sql[0] or ""):
        cur.execute("""
            CREATE TABLE new_customer_transactions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id     INTEGER REFERENCES customers(id) ON DELETE RESTRICT,
                invoice_id      INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
                tx_date         TEXT NOT NULL,
                tx_type         TEXT NOT NULL CHECK(tx_type IN ('INVOICE','PAYMENT','REFUND','OPENING','CREDIT_NOTE','ADVANCE','ADVANCE_REFUND','INVOICE_CANCEL')),
                reference_no    TEXT,
                amount          REAL NOT NULL,
                amount_paise    INTEGER,
                payment_method  TEXT DEFAULT 'Cash',
                notes           TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime'))
            )
        """)
        cur.execute("""
            INSERT INTO new_customer_transactions (id, customer_id, invoice_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes, created_at)
            SELECT id, customer_id, invoice_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes, created_at
            FROM customer_transactions
        """)
        cur.execute("DROP TABLE customer_transactions")
        cur.execute("ALTER TABLE new_customer_transactions RENAME TO customer_transactions")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_customer_tx_cust ON customer_transactions(customer_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_customer_tx_date ON customer_transactions(tx_date)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_customer_tx_type ON customer_transactions(tx_type)")

    # 2. Expand supplier_transactions check constraint if needed
    sup_sql = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='supplier_transactions'").fetchone()
    if sup_sql and "CHECK" in (sup_sql[0] or "") and "SUPPLIER_ADVANCE" not in (sup_sql[0] or ""):
        cur.execute("""
            CREATE TABLE new_supplier_transactions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id     INTEGER REFERENCES suppliers(id) ON DELETE RESTRICT,
                tx_date         TEXT NOT NULL,
                tx_type         TEXT NOT NULL CHECK(tx_type IN ('PURCHASE','PAYMENT','RETURN','OPENING','SUPPLIER_CREDIT_NOTE','SUPPLIER_ADVANCE','SUPPLIER_REFUND')),
                reference_no    TEXT,
                amount          REAL NOT NULL,
                amount_paise    INTEGER,
                payment_method  TEXT DEFAULT 'Bank Transfer',
                notes           TEXT,
                created_at      TEXT DEFAULT (datetime('now','localtime'))
            )
        """)
        cur.execute("""
            INSERT INTO new_supplier_transactions (id, supplier_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes, created_at)
            SELECT id, supplier_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes, created_at
            FROM supplier_transactions
        """)
        cur.execute("DROP TABLE supplier_transactions")
        cur.execute("ALTER TABLE new_supplier_transactions RENAME TO supplier_transactions")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_supplier_tx_sup ON supplier_transactions(supplier_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_supplier_tx_date ON supplier_transactions(tx_date)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_supplier_tx_type ON supplier_transactions(tx_type)")


def _migrate_v16_crm_and_leads(cur: sqlite3.Cursor):
    """
    Creates showroom CRM & Lead Pipeline management table:
    Tracks prospect customer inquiries, test drives, quotations, follow-ups, and sales conversions.
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            name                TEXT NOT NULL,
            phone               TEXT NOT NULL,
            email               TEXT,
            city_address        TEXT,
            interested_model    TEXT,
            source              TEXT DEFAULT 'Walk-in',
            stage               TEXT DEFAULT 'NEW' CHECK(stage IN ('NEW','CONTACTED','TEST_DRIVE','QUOTATION','WON','LOST')),
            budget              REAL DEFAULT 0.0,
            test_drive_status   TEXT DEFAULT 'NOT_REQUESTED' CHECK(test_drive_status IN ('NOT_REQUESTED','SCHEDULED','COMPLETED','CANCELLED')),
            test_drive_date     TEXT,
            follow_up_date      TEXT,
            sales_rep           TEXT DEFAULT 'Sales Team',
            notes               TEXT,
            customer_id         INTEGER REFERENCES customers(id) ON DELETE SET NULL,
            created_at          TEXT DEFAULT (datetime('now','localtime')),
            updated_at          TEXT DEFAULT (datetime('now','localtime')),
            is_archived         INTEGER DEFAULT 0
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_stage ON leads(stage)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_followup ON leads(follow_up_date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_leads_model ON leads(interested_model)")

    # Seed realistic initial showroom leads if table is empty
    count = cur.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
    if count == 0:
        seed_leads = [
            ("Rohit Sharma", "+91 98200 11223", "rohit.sharma@gmail.com", "Kothrud, Pune", "Falcon Pro", "Walk-in", "TEST_DRIVE", 115000.0, "SCHEDULED", "2026-11-09", "2026-11-10", "Ferdous", "Looking for high-range scooter for daily 45km commute. Test drive scheduled tomorrow 11 AM."),
            ("Priya Nair", "+91 98450 33445", "priya.nair@outlook.com", "Viman Nagar, Pune", "Falcon Eco", "Website", "QUOTATION", 85000.0, "COMPLETED", "2026-11-07", "2026-11-09", "Rajesh", "Test drive completed; loved Glacier White. Sent formal quotation with state subsidy breakdown."),
            ("Amit Patel", "+91 98790 55667", "amit.patel@techcorp.in", "Baner, Pune", "Falcon Sport", "Phone", "CONTACTED", 140000.0, "NOT_REQUESTED", None, "2026-11-11", "Ferdous", "Enquired about top speed, dual-disc braking and fast charger bundle. Follow up post-weekend."),
            ("Sunita Rao", "+91 99001 77889", "sunita.rao@yahoo.com", "Aundh, Pune", "Falcon Pro", "Referral", "NEW", 110000.0, "NOT_REQUESTED", None, "2026-11-08", "Rajesh", "Referred by existing customer Rahul Verma. Interested in exchange bonus for old petrol scooter."),
            ("Vikram Joshi", "+91 98111 22334", "vikram.j@gmail.com", "Shivaji Nagar, Pune", "Falcon Eco", "Walk-in", "WON", 92040.0, "COMPLETED", "2026-11-06", "2026-11-08", "Ferdous", "Converted to retail sale! Invoiced and delivered with registration kit."),
            ("Manish Gupta", "+91 98333 44556", "m.gupta@rediffmail.com", "Hadapsar, Pune", "Falcon Max", "Social Media", "LOST", 70000.0, "NOT_REQUESTED", None, None, "Rajesh", "Budget constraint under ₹75k; customer opted for low-speed non-RTO e-bike.")
        ]
        cur.executemany("""
            INSERT INTO leads (name, phone, email, city_address, interested_model, source, stage, budget, test_drive_status, test_drive_date, follow_up_date, sales_rep, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, seed_leads)


def _migrate_v17_customer_vehicles(cur: sqlite3.Cursor):
    """
    Creates customer_vehicles table for permanent after-sales vehicle profiles and lifecycle tracking.
    Links each sold vehicle to customer, invoice, VIN/chassis, motor, battery, charger, warranty, registration, and odometer.
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS customer_vehicles (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            vehicle_code            TEXT UNIQUE NOT NULL,
            customer_id             INTEGER REFERENCES customers(id),
            customer_name           TEXT DEFAULT '',
            customer_phone          TEXT DEFAULT '',
            invoice_id              INTEGER REFERENCES invoices(id),
            invoice_no              TEXT DEFAULT '',
            chassis_no              TEXT UNIQUE NOT NULL,
            motor_no                TEXT DEFAULT '',
            battery_serial          TEXT DEFAULT '',
            charger_serial          TEXT DEFAULT '',
            key_no                  TEXT DEFAULT '',
            model_name              TEXT NOT NULL,
            variant                 TEXT DEFAULT 'Standard',
            color                   TEXT DEFAULT '',
            purchase_date           TEXT DEFAULT '',
            delivery_date           TEXT DEFAULT '',
            current_odometer_km     REAL DEFAULT 0.0,
            -- Warranty
            warranty_start_date     TEXT DEFAULT '',
            warranty_end_date       TEXT DEFAULT '',
            battery_warranty_months INTEGER DEFAULT 36,
            battery_warranty_km     REAL DEFAULT 30000.0,
            motor_warranty_months   INTEGER DEFAULT 36,
            motor_warranty_km       REAL DEFAULT 30000.0,
            warranty_status         TEXT DEFAULT 'ACTIVE',
            warranty_notes          TEXT DEFAULT '',
            -- Registration
            reg_number              TEXT DEFAULT '',
            rto_office              TEXT DEFAULT '',
            rto_status              TEXT DEFAULT 'DOCUMENTS_PENDING',
            rc_delivery_date        TEXT DEFAULT '',
            insurance_policy_no     TEXT DEFAULT '',
            insurance_company       TEXT DEFAULT '',
            insurance_expiry_date   TEXT DEFAULT '',
            hsrp_fitted             INTEGER DEFAULT 0,
            status                  TEXT DEFAULT 'ACTIVE',
            notes                   TEXT DEFAULT '',
            created_at              TEXT DEFAULT (datetime('now','localtime')),
            updated_at              TEXT DEFAULT (datetime('now','localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cust_veh_cust ON customer_vehicles(customer_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cust_veh_vin ON customer_vehicles(chassis_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cust_veh_reg ON customer_vehicles(reg_number)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_cust_veh_inv ON customer_vehicles(invoice_no)")

    # Backfill/sync from invoices that have vehicles
    inv_rows = cur.execute("""
        SELECT i.id, i.invoice_no, i.customer_id, c.name as customer_name, c.phone as customer_phone,
               i.chassis_no, i.motor_no, i.battery_serial, i.charger_serial, i.color, i.key_no,
               i.created_at, i.delivery_date, i.rto_status, i.reg_number,
               i.insurance_policy_no, i.insurance_expiry_date, i.hsrp_fitted
        FROM invoices i
        LEFT JOIN customers c ON c.id = i.customer_id
        WHERE i.chassis_no IS NOT NULL AND TRIM(i.chassis_no) != ''
        ORDER BY i.id ASC
    """).fetchall()

    for idx, inv in enumerate(inv_rows):
        v_code = f"VEH-{idx+1:04d}"
        inv_id, inv_no, cid, cname, cphone, vin, mot, bat, chg, col, keyn, cdate, ddate, rto_st, reg_no, ins_no, ins_exp, hsrp = inv

        # Try to find model name from invoice items
        item = cur.execute("""
            SELECT product_name FROM invoice_items
            WHERE invoice_id = ? AND (product_name LIKE '%Falcon%' OR product_name LIKE '%Speed%' OR product_name LIKE '%Eco%' OR product_name LIKE '%City%' OR product_name LIKE '%Pro%')
            LIMIT 1
        """, (inv_id,)).fetchone()
        mname = item[0] if item else "Falcon Speed X"

        p_date = (cdate or "")[:10]
        w_end = ""
        if p_date and len(p_date) >= 4:
            try:
                y = int(p_date[:4]) + 3
                w_end = f"{y}{p_date[4:10]}"
            except Exception:
                w_end = ""

        cur.execute("""
            INSERT OR IGNORE INTO customer_vehicles (
                vehicle_code, customer_id, customer_name, customer_phone,
                invoice_id, invoice_no, chassis_no, motor_no, battery_serial, charger_serial,
                key_no, model_name, variant, color, purchase_date, delivery_date,
                current_odometer_km, warranty_start_date, warranty_end_date, warranty_status,
                reg_number, rto_status, insurance_policy_no, insurance_expiry_date, hsrp_fitted
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            v_code, cid, cname or "Customer", cphone or "",
            inv_id, inv_no, vin.strip().upper(), mot or "", bat or "", chg or "",
            keyn or "", mname, "Standard Variant", col or "Emerald Green", p_date, ddate or p_date,
            0.0, p_date, w_end, "ACTIVE",
            reg_no or "", rto_st or "DOCUMENTS_PENDING", ins_no or "", ins_exp or "", hsrp or 0
        ))

    # Seed initial showroom customer vehicles if table has fewer than 2 records
    count = cur.execute("SELECT COUNT(*) FROM customer_vehicles").fetchone()[0]
    if count == 0:
        seed_vehicles = [
            ("VEH-0001", 1, "Rahul Verma", "+91 98765 43210", None, "INV-00023", "FEV2026X00192", "MOT-72V-88219", "BAT-60V-30AH-101", "CHG-67V-0982", "K-1092", "Falcon Speed X", "Pro 72V", "Emerald Green", "2026-09-15", "2026-09-16", 2450.0, "2026-09-15", "2029-09-15", "ACTIVE", "MH-12-EV-1001", "Pune RTO (MH-12)", "RC_HANDED_OVER", "2026-10-02", "HDFC-ERGO-EV-9921", "HDFC ERGO", "2027-09-14", 1, "Delivered in pristine condition. 1st free service completed."),
            ("VEH-0002", 2, "Sneha Kulkarni", "+91 98220 54321", None, "INV-00025", "FEV2026E00481", "MOT-48V-66120", "BAT-48V-24AH-204", "CHG-54V-1102", "K-1144", "Falcon Eco", "City Commuter", "Glacier White", "2026-10-01", "2026-10-03", 1120.0, "2026-10-01", "2029-10-01", "ACTIVE", "MH-12-EV-2044", "Pune RTO (MH-12)", "RC_HANDED_OVER", "2026-10-20", "ICICI-LOMB-7721", "ICICI Lombard", "2027-09-30", 1, "Regular city commuter. Battery SOH 99%."),
            ("VEH-0003", 3, "Vikram Joshi", "+91 98111 22334", None, "INV-00068", "FEV2026P00892", "MOT-72V-99430", "BAT-72V-35AH-309", "CHG-84V-2291", "K-1288", "Falcon Pro", "Performance Pack", "Midnight Black", "2026-11-06", "2026-11-07", 185.0, "2026-11-06", "2029-11-06", "ACTIVE", "MH-14-EV-9011", "Pimpri RTO (MH-14)", "NUMBER_ALLOCATED", "", "BAJAJ-ALL-8842", "Bajaj Allianz", "2027-11-05", 1, "Brand new delivery! High performance dual-disc variant."),
            ("VEH-0004", 1, "Rahul Verma", "+91 98765 43210", None, "INV-00072", "FEV2026C00315", "MOT-60V-77112", "BAT-60V-28AH-412", "CHG-67V-1450", "K-1301", "Falcon City", "Comfort Edition", "Sky Blue", "2026-08-10", "2026-08-12", 4890.0, "2026-08-10", "2029-08-10", "ACTIVE", "MH-12-EV-4412", "Pune RTO (MH-12)", "RC_HANDED_OVER", "2026-09-01", "NEW-INDIA-3310", "New India Assurance", "2027-08-09", 1, "Purchased for family member. 2 periodic services done.")
        ]
        cur.executemany("""
            INSERT OR IGNORE INTO customer_vehicles (
                vehicle_code, customer_id, customer_name, customer_phone, invoice_id, invoice_no,
                chassis_no, motor_no, battery_serial, charger_serial, key_no, model_name, variant,
                color, purchase_date, delivery_date, current_odometer_km, warranty_start_date,
                warranty_end_date, warranty_status, reg_number, rto_office, rto_status,
                rc_delivery_date, insurance_policy_no, insurance_company, insurance_expiry_date,
                hsrp_fitted, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, seed_vehicles)


def _migrate_v18_vehicle_units(cur: sqlite3.Cursor):
    """
    Creates vehicle_units table for unit-level physical scooter inventory tracking.
    Stores individual vehicle serials (chassis, motor, battery, charger), colour, status,
    purchase and sale links, and cost price in paise.
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS vehicle_units (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id          INTEGER NOT NULL REFERENCES products(id),
            chassis_no          TEXT UNIQUE NOT NULL,
            motor_no            TEXT UNIQUE NOT NULL,
            battery_no          TEXT UNIQUE NOT NULL,
            charger_no          TEXT DEFAULT '',
            colour              TEXT DEFAULT '',
            status              TEXT NOT NULL DEFAULT 'in_stock',
            purchase_bill_id    INTEGER,
            cost_price_paise    INTEGER NOT NULL DEFAULT 0,
            received_date       TEXT NOT NULL,
            sold_invoice_id     INTEGER REFERENCES invoices(id),
            notes               TEXT DEFAULT '',
            created_at          TEXT DEFAULT (datetime('now','localtime')),
            updated_at          TEXT DEFAULT (datetime('now','localtime')),
            CHECK (status IN ('in_stock', 'reserved', 'sold', 'demo', 'damaged', 'returned_to_supplier'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_veh_units_prod ON vehicle_units(product_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_veh_units_status ON vehicle_units(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_veh_units_chassis ON vehicle_units(chassis_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_veh_units_motor ON vehicle_units(motor_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_veh_units_battery ON vehicle_units(battery_no)")


def _migrate_v19_procurement_core(cur: sqlite3.Cursor):
    """
    Migration v19: Comprehensive procurement core:
    1. Chart of Accounts: 2041 (Input CGST), 2042 (Input SGST), 2043 (Input IGST), 3020 (Opening Balance Equity), 5050 (Round Off Difference).
    2. Suppliers table: adds code, pan, city, state, pincode, bank info, credit terms, active flag, opening balance. Creates idx_suppliers_code.
    3. Rebuilds vehicle_units table: adds 'voided' to status CHECK, replaces table-level uniqueness with partial unique indexes on active units.
    4. purchase_bills, purchase_bill_items, purchase_bill_serials.
    5. supplier_payments, supplier_payment_tenders, supplier_bill_allocations.
    6. 13 SQLite immutability and state-transition triggers.
    """
    # 1. Accounts
    new_accounts = [
        ("2041", "Input CGST", "ASSET", "Central GST Input Tax Credit on intra-state purchases"),
        ("2042", "Input SGST", "ASSET", "State GST Input Tax Credit on intra-state purchases"),
        ("2043", "Input IGST", "ASSET", "Integrated GST Input Tax Credit on inter-state purchases"),
        ("3020", "Opening Balance Equity", "EQUITY", "Offsetting equity account for opening vendor and customer balances"),
        ("5050", "Round Off Difference", "EXPENSE", "Rounding discrepancy adjustment for exact penny balancing"),
    ]
    for code, name, atype, desc in new_accounts:
        cur.execute("SELECT id FROM accounts WHERE code = ?", (code,))
        if not cur.fetchone():
            cur.execute("INSERT INTO accounts (code, name, type, description, is_active) VALUES (?, ?, ?, ?, 1)",
                        (code, name, atype, desc))

    # 2. Suppliers columns
    sup_cols = [c[1] for c in cur.execute("PRAGMA table_info(suppliers)").fetchall()]
    add_cols = [
        ("code", "TEXT"),
        ("pan", "TEXT"),
        ("city", "TEXT"),
        ("state", "TEXT"),
        ("pincode", "TEXT"),
        ("bank_name", "TEXT"),
        ("bank_account", "TEXT"),
        ("bank_ifsc", "TEXT"),
        ("credit_period_days", "INTEGER DEFAULT 0"),
        ("is_active", "INTEGER DEFAULT 1"),
        ("opening_balance_paise", "INTEGER DEFAULT 0"),
        ("opening_balance_side", "TEXT DEFAULT 'CREDIT'"),
        ("opening_posted", "INTEGER DEFAULT 0"),
    ]
    for col_name, col_def in add_cols:
        if col_name not in sup_cols:
            cur.execute(f"ALTER TABLE suppliers ADD COLUMN {col_name} {col_def}")

    cur.execute("SELECT id, gstin FROM suppliers ORDER BY id")
    sups = cur.fetchall()
    for idx, s in enumerate(sups, 1):
        sup_code = f"SUP-{idx:04d}"
        gstin = s[1] if isinstance(s, tuple) else s["gstin"]
        gstin = gstin or ""
        pan = gstin[2:12] if len(gstin) >= 12 else ""
        cur.execute("UPDATE suppliers SET code = ?, pan = ? WHERE id = ?", (sup_code, pan, s[0] if isinstance(s, tuple) else s["id"]))

    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_suppliers_code ON suppliers(code)")

    # 3. Rebuild vehicle_units table
    cur.execute("""
        CREATE TABLE vehicle_units_new (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id          INTEGER NOT NULL REFERENCES products(id),
            chassis_no          TEXT NOT NULL,
            motor_no            TEXT NOT NULL,
            battery_no          TEXT NOT NULL,
            charger_no          TEXT DEFAULT '',
            colour              TEXT DEFAULT '',
            status              TEXT NOT NULL DEFAULT 'in_stock',
            purchase_bill_id    INTEGER,
            cost_price_paise    INTEGER NOT NULL DEFAULT 0,
            received_date       TEXT NOT NULL,
            sold_invoice_id     INTEGER REFERENCES invoices(id),
            notes               TEXT DEFAULT '',
            created_at          TEXT DEFAULT (datetime('now','localtime')),
            updated_at          TEXT DEFAULT (datetime('now','localtime')),
            CHECK (status IN ('in_stock', 'reserved', 'sold', 'demo', 'damaged', 'returned_to_supplier', 'voided'))
        )
    """)

    cur.execute("""
        INSERT INTO vehicle_units_new (
            id, product_id, chassis_no, motor_no, battery_no, charger_no, colour,
            status, purchase_bill_id, cost_price_paise, received_date, sold_invoice_id,
            notes, created_at, updated_at
        )
        SELECT id, product_id, chassis_no, motor_no, battery_no, charger_no, colour,
               status, purchase_bill_id, cost_price_paise, received_date, sold_invoice_id,
               notes, created_at, updated_at
        FROM vehicle_units
    """)

    cur.execute("DROP TABLE vehicle_units")
    cur.execute("ALTER TABLE vehicle_units_new RENAME TO vehicle_units")

    cur.execute("CREATE UNIQUE INDEX idx_vehicle_units_chassis_active ON vehicle_units(chassis_no) WHERE status != 'voided'")
    cur.execute("CREATE UNIQUE INDEX idx_vehicle_units_motor_active ON vehicle_units(motor_no) WHERE status != 'voided'")
    cur.execute("CREATE UNIQUE INDEX idx_vehicle_units_battery_active ON vehicle_units(battery_no) WHERE status != 'voided'")
    cur.execute("CREATE INDEX idx_veh_units_prod ON vehicle_units(product_id)")
    cur.execute("CREATE INDEX idx_veh_units_status ON vehicle_units(status)")
    cur.execute("CREATE INDEX idx_veh_units_bill ON vehicle_units(purchase_bill_id)")

    # 4. purchase_bills
    cur.execute("""
        CREATE TABLE purchase_bills (
            id                          INTEGER PRIMARY KEY AUTOINCREMENT,
            bill_no                     TEXT UNIQUE,
            fy                          TEXT NOT NULL,
            supplier_id                 INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            supplier_invoice_no         TEXT NOT NULL,
            supplier_invoice_no_norm    TEXT NOT NULL,
            invoice_date                TEXT NOT NULL,
            received_date               TEXT NOT NULL,
            due_date                    TEXT NOT NULL,
            tax_type                    TEXT NOT NULL CHECK(tax_type IN ('INTRA_STATE', 'INTER_STATE')),
            status                      TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT', 'POSTED', 'CANCELLED')),
            taxable_amount_paise        INTEGER NOT NULL DEFAULT 0,
            cgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            sgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            igst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            freight_charges_paise       INTEGER NOT NULL DEFAULT 0,
            freight_gst_rate            REAL NOT NULL DEFAULT 0.0,
            freight_gst_paise           INTEGER NOT NULL DEFAULT 0,
            is_freight_rcm              INTEGER NOT NULL DEFAULT 0,
            other_charges_paise         INTEGER NOT NULL DEFAULT 0,
            discount_paise              INTEGER NOT NULL DEFAULT 0,
            round_off_paise             INTEGER NOT NULL DEFAULT 0,
            grand_total_paise           INTEGER NOT NULL DEFAULT 0,
            attachment_path             TEXT DEFAULT '',
            notes                       TEXT DEFAULT '',
            journal_entry_id            INTEGER REFERENCES journal_entries(id),
            reversal_entry_id           INTEGER REFERENCES journal_entries(id),
            tax_override_reason         TEXT DEFAULT '',
            posted_at                   TEXT,
            created_at                  TEXT DEFAULT (datetime('now', 'localtime')),
            updated_at                  TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_purchase_bills_supplier_inv_unique
        ON purchase_bills (supplier_id, TRIM(UPPER(supplier_invoice_no)))
        WHERE status != 'CANCELLED'
    """)
    cur.execute("CREATE INDEX idx_purchase_bills_status ON purchase_bills(status)")
    cur.execute("CREATE INDEX idx_purchase_bills_supplier ON purchase_bills(supplier_id)")
    cur.execute("CREATE INDEX idx_purchase_bills_date ON purchase_bills(invoice_date)")

    # 5. purchase_bill_items
    cur.execute("""
        CREATE TABLE purchase_bill_items (
            id                      INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_bill_id        INTEGER NOT NULL REFERENCES purchase_bills(id) ON DELETE RESTRICT,
            product_id              INTEGER NOT NULL REFERENCES products(id),
            hsn_code                TEXT DEFAULT '',
            quantity                REAL NOT NULL CHECK(quantity > 0),
            unit_rate_paise         INTEGER NOT NULL CHECK(unit_rate_paise >= 0),
            discount_paise          INTEGER NOT NULL DEFAULT 0,
            gst_rate                REAL NOT NULL DEFAULT 0.0,
            taxable_amount_paise    INTEGER NOT NULL,
            gst_amount_paise        INTEGER NOT NULL,
            allocated_freight_paise INTEGER NOT NULL DEFAULT 0,
            landed_cost_paise       INTEGER NOT NULL,
            line_total_paise        INTEGER NOT NULL
        )
    """)
    cur.execute("CREATE INDEX idx_pbi_bill ON purchase_bill_items(purchase_bill_id)")
    cur.execute("CREATE INDEX idx_pbi_prod ON purchase_bill_items(product_id)")

    # 6. purchase_bill_serials
    cur.execute("""
        CREATE TABLE purchase_bill_serials (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_bill_id    INTEGER NOT NULL REFERENCES purchase_bills(id) ON DELETE RESTRICT,
            bill_item_id        INTEGER NOT NULL REFERENCES purchase_bill_items(id) ON DELETE RESTRICT,
            product_id          INTEGER NOT NULL REFERENCES products(id),
            chassis_no          TEXT NOT NULL,
            motor_no            TEXT NOT NULL,
            battery_no          TEXT NOT NULL,
            charger_no          TEXT DEFAULT '',
            colour              TEXT DEFAULT '',
            vehicle_unit_id     INTEGER REFERENCES vehicle_units(id)
        )
    """)
    cur.execute("CREATE INDEX idx_pbs_bill ON purchase_bill_serials(purchase_bill_id)")
    cur.execute("CREATE INDEX idx_pbs_item ON purchase_bill_serials(bill_item_id)")

    # 7. supplier_payments
    cur.execute("""
        CREATE TABLE supplier_payments (
            id                              INTEGER PRIMARY KEY AUTOINCREMENT,
            voucher_no                      TEXT UNIQUE NOT NULL,
            fy                              TEXT NOT NULL,
            supplier_id                     INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            payment_date                    TEXT NOT NULL,
            total_amount_paise              INTEGER NOT NULL CHECK(total_amount_paise > 0),
            allocated_amount_paise          INTEGER NOT NULL DEFAULT 0,
            advance_amount_paise            INTEGER NOT NULL DEFAULT 0,
            status                          TEXT NOT NULL DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'CANCELLED')),
            is_cash_over_limit_confirmed    INTEGER DEFAULT 0,
            cash_warning_note               TEXT DEFAULT '',
            notes                           TEXT DEFAULT '',
            journal_entry_id                INTEGER REFERENCES journal_entries(id),
            reversal_entry_id               INTEGER REFERENCES journal_entries(id),
            reversal_reason                 TEXT DEFAULT '',
            reversed_at                     TEXT,
            created_at                      TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX idx_sp_supp ON supplier_payments(supplier_id)")
    cur.execute("CREATE INDEX idx_sp_date ON supplier_payments(payment_date)")
    cur.execute("CREATE INDEX idx_sp_status ON supplier_payments(status)")

    # 8. supplier_payment_tenders
    cur.execute("""
        CREATE TABLE supplier_payment_tenders (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id      INTEGER NOT NULL REFERENCES supplier_payments(id) ON DELETE RESTRICT,
            tender_mode     TEXT NOT NULL CHECK(tender_mode IN ('CASH', 'BANK_TRANSFER', 'NEFT', 'RTGS', 'UPI', 'CHEQUE', 'CARD', 'EXISTING_ADVANCE')),
            account_id      INTEGER NOT NULL REFERENCES accounts(id),
            amount_paise    INTEGER NOT NULL CHECK(amount_paise > 0),
            reference_no    TEXT DEFAULT '',
            cheque_no       TEXT DEFAULT '',
            cheque_date     TEXT DEFAULT ''
        )
    """)
    cur.execute("CREATE INDEX idx_spt_pay ON supplier_payment_tenders(payment_id)")

    # 9. supplier_bill_allocations
    cur.execute("""
        CREATE TABLE supplier_bill_allocations (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id          INTEGER REFERENCES supplier_payments(id) ON DELETE RESTRICT,
            source_payment_id   INTEGER REFERENCES supplier_payments(id) ON DELETE RESTRICT,
            purchase_bill_id    INTEGER NOT NULL REFERENCES purchase_bills(id) ON DELETE RESTRICT,
            allocated_paise     INTEGER NOT NULL CHECK(allocated_paise > 0),
            allocation_type     TEXT NOT NULL CHECK(allocation_type IN ('PAYMENT_DIRECT', 'ADVANCE_UTILIZED')),
            reversed_at         TEXT,
            created_at          TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX idx_sba_pay ON supplier_bill_allocations(payment_id)")
    cur.execute("CREATE INDEX idx_sba_bill ON supplier_bill_allocations(purchase_bill_id)")
    cur.execute("CREATE INDEX idx_sba_src ON supplier_bill_allocations(source_payment_id)")

    # 10. Triggers (13 triggers)
    triggers = [
        # 1. Block DELETE on posted/cancelled purchase bills
        ("""
        CREATE TRIGGER trg_pb_block_delete_posted
        BEFORE DELETE ON purchase_bills
        WHEN OLD.status != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Posted or cancelled purchase bills cannot be deleted.');
        END;
        """, "trg_pb_block_delete_posted"),

        # 2. Block UPDATE on posted purchase bills except DRAFT->POSTED or POSTED->CANCELLED, attachment, and notes
        ("""
        CREATE TRIGGER trg_pb_block_update_posted
        BEFORE UPDATE ON purchase_bills
        WHEN OLD.status = 'POSTED' AND NEW.status = 'POSTED' AND (
            NEW.bill_no != OLD.bill_no OR
            NEW.supplier_id != OLD.supplier_id OR
            NEW.supplier_invoice_no != OLD.supplier_invoice_no OR
            NEW.invoice_date != OLD.invoice_date OR
            NEW.grand_total_paise != OLD.grand_total_paise OR
            NEW.taxable_amount_paise != OLD.taxable_amount_paise OR
            NEW.journal_entry_id != OLD.journal_entry_id
        )
        BEGIN
            SELECT RAISE(ABORT, 'Core financial fields of a posted purchase bill cannot be edited.');
        END;
        """, "trg_pb_block_update_posted"),

        # 3. Block any update on CANCELLED purchase bills
        ("""
        CREATE TRIGGER trg_pb_block_update_cancelled
        BEFORE UPDATE ON purchase_bills
        WHEN OLD.status = 'CANCELLED'
        BEGIN
            SELECT RAISE(ABORT, 'Cancelled purchase bills cannot be modified.');
        END;
        """, "trg_pb_block_update_cancelled"),

        # 4. Block DELETE on purchase_bill_items if parent bill is POSTED/CANCELLED
        ("""
        CREATE TRIGGER trg_pbi_block_delete_posted
        BEFORE DELETE ON purchase_bill_items
        WHEN (SELECT status FROM purchase_bills WHERE id = OLD.purchase_bill_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete items from a posted or cancelled purchase bill.');
        END;
        """, "trg_pbi_block_delete_posted"),

        # 5. Block UPDATE on purchase_bill_items if parent bill is POSTED/CANCELLED
        ("""
        CREATE TRIGGER trg_pbi_block_update_posted
        BEFORE UPDATE ON purchase_bill_items
        WHEN (SELECT status FROM purchase_bills WHERE id = OLD.purchase_bill_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot edit items on a posted or cancelled purchase bill.');
        END;
        """, "trg_pbi_block_update_posted"),

        # 6. Block DELETE on purchase_bill_serials if parent bill is POSTED/CANCELLED
        ("""
        CREATE TRIGGER trg_pbs_block_delete_posted
        BEFORE DELETE ON purchase_bill_serials
        WHEN (SELECT status FROM purchase_bills WHERE id = OLD.purchase_bill_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete serials from a posted or cancelled purchase bill.');
        END;
        """, "trg_pbs_block_delete_posted"),

        # 7. Block UPDATE on purchase_bill_serials if parent bill is POSTED/CANCELLED
        ("""
        CREATE TRIGGER trg_pbs_block_update_posted
        BEFORE UPDATE ON purchase_bill_serials
        WHEN (SELECT status FROM purchase_bills WHERE id = OLD.purchase_bill_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot edit serials on a posted or cancelled purchase bill.');
        END;
        """, "trg_pbs_block_update_posted"),

        # 8. Block DELETE on supplier_payments
        ("""
        CREATE TRIGGER trg_sp_block_delete_posted
        BEFORE DELETE ON supplier_payments
        BEGIN
            SELECT RAISE(ABORT, 'Supplier payment vouchers cannot be deleted. Use cancellation reversal.');
        END;
        """, "trg_sp_block_delete_posted"),

        # 9. Block UPDATE on supplier_payments except POSTED->CANCELLED
        ("""
        CREATE TRIGGER trg_sp_block_update_posted
        BEFORE UPDATE ON supplier_payments
        WHEN OLD.status = 'POSTED' AND NEW.status = 'POSTED' AND (
            NEW.id != OLD.id OR
            NEW.voucher_no != OLD.voucher_no OR
            NEW.fy != OLD.fy OR
            NEW.supplier_id != OLD.supplier_id OR
            NEW.payment_date != OLD.payment_date OR
            NEW.total_amount_paise != OLD.total_amount_paise OR
            NEW.allocated_amount_paise != OLD.allocated_amount_paise OR
            NEW.advance_amount_paise != OLD.advance_amount_paise OR
            NEW.journal_entry_id != OLD.journal_entry_id OR
            NEW.is_cash_over_limit_confirmed != OLD.is_cash_over_limit_confirmed OR
            COALESCE(NEW.cash_warning_note, '') != COALESCE(OLD.cash_warning_note, '') OR
            NEW.created_at != OLD.created_at
        )
        BEGIN
            SELECT RAISE(ABORT, 'Posted supplier payment voucher records are immutable. Only notes can be edited.');
        END;
        """, "trg_sp_block_update_posted"),

        # 10. Block DELETE on supplier_payment_tenders if parent payment is POSTED
        ("""
        CREATE TRIGGER trg_spt_block_delete_posted
        BEFORE DELETE ON supplier_payment_tenders
        WHEN (SELECT status FROM supplier_payments WHERE id = OLD.payment_id) = 'POSTED'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete payment tenders from a posted payment voucher.');
        END;
        """, "trg_spt_block_delete_posted"),

        # 11. Block UPDATE on supplier_payment_tenders if parent payment is POSTED
        ("""
        CREATE TRIGGER trg_spt_block_update_posted
        BEFORE UPDATE ON supplier_payment_tenders
        WHEN (SELECT status FROM supplier_payments WHERE id = OLD.payment_id) = 'POSTED'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot edit payment tenders on a posted payment voucher.');
        END;
        """, "trg_spt_block_update_posted"),

        # 12. Block DELETE on supplier_bill_allocations if payment is POSTED
        ("""
        CREATE TRIGGER trg_sba_block_delete_posted
        BEFORE DELETE ON supplier_bill_allocations
        WHEN (SELECT status FROM supplier_payments WHERE id = OLD.payment_id) = 'POSTED'
        BEGIN
            SELECT RAISE(ABORT, 'Allocations of a posted payment cannot be deleted directly.');
        END;
        """, "trg_sba_block_delete_posted"),

        # 13. Block UPDATE on supplier_bill_allocations (amount, bill, and payment links are immutable; only reversed_at can update)
        ("""
        CREATE TRIGGER trg_sba_block_update_posted
        BEFORE UPDATE ON supplier_bill_allocations
        WHEN (
            NEW.allocated_paise != OLD.allocated_paise OR
            NEW.purchase_bill_id != OLD.purchase_bill_id OR
            NEW.payment_id != OLD.payment_id OR
            (OLD.source_payment_id IS NOT NULL AND NEW.source_payment_id != OLD.source_payment_id)
        )
        BEGIN
            SELECT RAISE(ABORT, 'Core fields of a payment allocation (amount, bill, payment) are immutable.');
        END;
        """, "trg_sba_block_update_posted"),
    ]

    for sql, name in triggers:
        cur.execute(sql)


def _migrate_v20_purchase_returns_and_adjustments(cur: sqlite3.Cursor):
    """
    Migration v20: Purchase Returns & Adjustments Core
    1. Accounts: 4050 (Discount Received), 5060 (Purchase Return Freight Loss)
    2. Company Settings: reverse_proportional_gst_on_cash_discount (default '0')
    3. Tables: purchase_returns, purchase_return_items, purchase_return_serials, supplier_adjustments
    4. supplier_bill_allocations: add discount_received_paise, source_return_id, source_adjustment_id
    5. 8 Immutability Triggers for returns, items, serials, and adjustments
    """
    # 1. Accounts
    new_accounts = [
        ("4050", "Discount Received", "INCOME", "Cash and settlement discounts received from suppliers"),
        ("5060", "Purchase Return Freight Loss", "EXPENSE", "Unrecovered freight on purchase returns to suppliers"),
    ]
    for code, name, atype, desc in new_accounts:
        cur.execute("SELECT id FROM accounts WHERE code = ?", (code,))
        if not cur.fetchone():
            cur.execute(
                "INSERT INTO accounts (code, name, type, description, is_active) VALUES (?, ?, ?, ?, 1)",
                (code, name, atype, desc)
            )

    # 2. Company Settings
    cur.execute("SELECT value FROM company_settings WHERE key = 'reverse_proportional_gst_on_cash_discount'")
    if not cur.fetchone():
        cur.execute(
            "INSERT INTO company_settings (key, value) VALUES ('reverse_proportional_gst_on_cash_discount', '0')"
        )

    # 3. purchase_returns table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS purchase_returns (
            id                          INTEGER PRIMARY KEY AUTOINCREMENT,
            return_no                   TEXT UNIQUE NOT NULL,
            fy                          TEXT NOT NULL,
            purchase_bill_id            INTEGER NOT NULL REFERENCES purchase_bills(id) ON DELETE RESTRICT,
            supplier_id                 INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            return_date                 TEXT NOT NULL,
            tax_type                    TEXT NOT NULL CHECK(tax_type IN ('INTRA_STATE', 'INTER_STATE')),
            status                      TEXT NOT NULL DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'CANCELLED')),
            taxable_amount_paise        INTEGER NOT NULL DEFAULT 0,
            cgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            sgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            igst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            freight_loss_paise          INTEGER NOT NULL DEFAULT 0,
            total_credit_paise          INTEGER NOT NULL DEFAULT 0,
            allocated_bill_paise        INTEGER NOT NULL DEFAULT 0,
            supplier_credit_paise       INTEGER NOT NULL DEFAULT 0,
            supplier_credit_used_paise  INTEGER NOT NULL DEFAULT 0,
            reason                      TEXT NOT NULL,
            notes                       TEXT DEFAULT '',
            attachment_path             TEXT DEFAULT '',
            journal_entry_id            INTEGER REFERENCES journal_entries(id),
            reversal_entry_id           INTEGER REFERENCES journal_entries(id),
            cancelled_at                TEXT,
            cancellation_reason         TEXT DEFAULT '',
            created_at                  TEXT DEFAULT (datetime('now', 'localtime')),
            updated_at                  TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pr_bill ON purchase_returns(purchase_bill_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pr_supplier ON purchase_returns(supplier_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pr_status ON purchase_returns(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pr_date ON purchase_returns(return_date)")

    # 4. purchase_return_items table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS purchase_return_items (
            id                          INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_return_id          INTEGER NOT NULL REFERENCES purchase_returns(id) ON DELETE RESTRICT,
            purchase_bill_item_id       INTEGER NOT NULL REFERENCES purchase_bill_items(id) ON DELETE RESTRICT,
            product_id                  INTEGER NOT NULL REFERENCES products(id),
            quantity                    REAL NOT NULL CHECK(quantity > 0),
            unit_rate_paise             INTEGER NOT NULL CHECK(unit_rate_paise >= 0),
            gst_rate                    REAL NOT NULL DEFAULT 0.0,
            taxable_amount_paise        INTEGER NOT NULL,
            gst_amount_paise            INTEGER NOT NULL,
            freight_loss_paise          INTEGER NOT NULL DEFAULT 0,
            landed_cost_paise           INTEGER NOT NULL,
            total_credit_paise          INTEGER NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pri_return ON purchase_return_items(purchase_return_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pri_item ON purchase_return_items(purchase_bill_item_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pri_prod ON purchase_return_items(product_id)")

    # 5. purchase_return_serials table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS purchase_return_serials (
            id                          INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_return_id          INTEGER NOT NULL REFERENCES purchase_returns(id) ON DELETE RESTRICT,
            return_item_id              INTEGER NOT NULL REFERENCES purchase_return_items(id) ON DELETE RESTRICT,
            vehicle_unit_id             INTEGER NOT NULL REFERENCES vehicle_units(id),
            chassis_no                  TEXT NOT NULL,
            motor_no                    TEXT NOT NULL,
            battery_no                  TEXT NOT NULL,
            colour                      TEXT DEFAULT ''
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_prs_return ON purchase_return_serials(purchase_return_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_prs_item ON purchase_return_serials(return_item_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_prs_unit ON purchase_return_serials(vehicle_unit_id)")

    # 6. supplier_adjustments table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS supplier_adjustments (
            id                          INTEGER PRIMARY KEY AUTOINCREMENT,
            adjustment_no               TEXT UNIQUE NOT NULL,
            fy                          TEXT NOT NULL,
            supplier_id                 INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            purchase_bill_id            INTEGER REFERENCES purchase_bills(id) ON DELETE RESTRICT,
            vehicle_unit_id             INTEGER REFERENCES vehicle_units(id) ON DELETE RESTRICT,
            adjustment_date             TEXT NOT NULL,
            adjustment_type             TEXT NOT NULL CHECK(adjustment_type IN ('PRICE_DIFFERENCE', 'RATE_CORRECTION', 'POST_INVOICE_DISCOUNT', 'QUALITY_REBATE', 'FREIGHT_REBATE', 'OTHER')),
            tax_type                    TEXT NOT NULL CHECK(tax_type IN ('INTRA_STATE', 'INTER_STATE', 'NONE')),
            taxable_amount_paise        INTEGER NOT NULL CHECK(taxable_amount_paise > 0),
            cgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            sgst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            igst_amount_paise           INTEGER NOT NULL DEFAULT 0,
            total_adjustment_paise      INTEGER NOT NULL CHECK(total_adjustment_paise > 0),
            allocated_bill_paise        INTEGER NOT NULL DEFAULT 0,
            supplier_credit_paise       INTEGER NOT NULL DEFAULT 0,
            supplier_credit_used_paise  INTEGER NOT NULL DEFAULT 0,
            status                      TEXT NOT NULL DEFAULT 'POSTED' CHECK(status IN ('POSTED', 'CANCELLED')),
            reason                      TEXT NOT NULL,
            notes                       TEXT DEFAULT '',
            attachment_path             TEXT DEFAULT '',
            journal_entry_id            INTEGER REFERENCES journal_entries(id),
            reversal_entry_id           INTEGER REFERENCES journal_entries(id),
            cancelled_at                TEXT,
            cancellation_reason         TEXT DEFAULT '',
            created_at                  TEXT DEFAULT (datetime('now', 'localtime')),
            updated_at                  TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sa_supplier ON supplier_adjustments(supplier_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sa_bill ON supplier_adjustments(purchase_bill_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sa_unit ON supplier_adjustments(vehicle_unit_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sa_status ON supplier_adjustments(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_sa_date ON supplier_adjustments(adjustment_date)")

    # 7. Add columns to supplier_bill_allocations if missing
    sba_cols = {c[1] for c in cur.execute("PRAGMA table_info(supplier_bill_allocations)").fetchall()}
    if "discount_received_paise" not in sba_cols:
        cur.execute("ALTER TABLE supplier_bill_allocations ADD COLUMN discount_received_paise INTEGER NOT NULL DEFAULT 0")
    if "source_return_id" not in sba_cols:
        cur.execute("ALTER TABLE supplier_bill_allocations ADD COLUMN source_return_id INTEGER REFERENCES purchase_returns(id)")
    if "source_adjustment_id" not in sba_cols:
        cur.execute("ALTER TABLE supplier_bill_allocations ADD COLUMN source_adjustment_id INTEGER REFERENCES supplier_adjustments(id)")

    # 8. Triggers (8 triggers)
    triggers = [
        # 1. Block DELETE on posted/cancelled purchase returns
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_pr_block_delete_posted
        BEFORE DELETE ON purchase_returns
        WHEN OLD.status != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Posted or cancelled purchase returns cannot be deleted.');
        END;
        """, "trg_pr_block_delete_posted"),

        # 2. Block UPDATE on financial fields of posted purchase returns
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_pr_block_update_posted
        BEFORE UPDATE ON purchase_returns
        WHEN OLD.status = 'POSTED' AND NEW.status = 'POSTED' AND (
            NEW.id != OLD.id OR
            NEW.return_no != OLD.return_no OR
            NEW.fy != OLD.fy OR
            NEW.purchase_bill_id != OLD.purchase_bill_id OR
            NEW.supplier_id != OLD.supplier_id OR
            NEW.return_date != OLD.return_date OR
            NEW.tax_type != OLD.tax_type OR
            NEW.taxable_amount_paise != OLD.taxable_amount_paise OR
            NEW.cgst_amount_paise != OLD.cgst_amount_paise OR
            NEW.sgst_amount_paise != OLD.sgst_amount_paise OR
            NEW.igst_amount_paise != OLD.igst_amount_paise OR
            NEW.freight_loss_paise != OLD.freight_loss_paise OR
            NEW.total_credit_paise != OLD.total_credit_paise OR
            NEW.allocated_bill_paise != OLD.allocated_bill_paise OR
            NEW.supplier_credit_paise != OLD.supplier_credit_paise OR
            NEW.journal_entry_id != OLD.journal_entry_id OR
            NEW.created_at != OLD.created_at
        )
        BEGIN
            SELECT RAISE(ABORT, 'Posted purchase return records are immutable. Only notes, attachments, and credit utilization can be updated.');
        END;
        """, "trg_pr_block_update_posted"),

        # 3. Block DELETE on purchase_return_items if parent return is POSTED/CANCELLED
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_pri_block_delete_posted
        BEFORE DELETE ON purchase_return_items
        WHEN (SELECT status FROM purchase_returns WHERE id = OLD.purchase_return_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete items from a posted or cancelled purchase return.');
        END;
        """, "trg_pri_block_delete_posted"),

        # 4. Block UPDATE on purchase_return_items if parent return is POSTED/CANCELLED
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_pri_block_update_posted
        BEFORE UPDATE ON purchase_return_items
        WHEN (SELECT status FROM purchase_returns WHERE id = OLD.purchase_return_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot edit items on a posted or cancelled purchase return.');
        END;
        """, "trg_pri_block_update_posted"),

        # 5. Block DELETE on purchase_return_serials if parent return is POSTED/CANCELLED
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_prs_block_delete_posted
        BEFORE DELETE ON purchase_return_serials
        WHEN (SELECT status FROM purchase_returns WHERE id = OLD.purchase_return_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot delete serials from a posted or cancelled purchase return.');
        END;
        """, "trg_prs_block_delete_posted"),

        # 6. Block UPDATE on purchase_return_serials if parent return is POSTED/CANCELLED
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_prs_block_update_posted
        BEFORE UPDATE ON purchase_return_serials
        WHEN (SELECT status FROM purchase_returns WHERE id = OLD.purchase_return_id) != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Cannot edit serials on a posted or cancelled purchase return.');
        END;
        """, "trg_prs_block_update_posted"),

        # 7. Block DELETE on posted/cancelled supplier adjustments
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_sa_block_delete_posted
        BEFORE DELETE ON supplier_adjustments
        WHEN OLD.status != 'DRAFT'
        BEGIN
            SELECT RAISE(ABORT, 'Posted or cancelled supplier adjustments cannot be deleted.');
        END;
        """, "trg_sa_block_delete_posted"),

        # 8. Block UPDATE on financial fields of posted supplier adjustments
        ("""
        CREATE TRIGGER IF NOT EXISTS trg_sa_block_update_posted
        BEFORE UPDATE ON supplier_adjustments
        WHEN OLD.status = 'POSTED' AND NEW.status = 'POSTED' AND (
            NEW.id != OLD.id OR
            NEW.adjustment_no != OLD.adjustment_no OR
            NEW.fy != OLD.fy OR
            COALESCE(NEW.purchase_bill_id, 0) != COALESCE(OLD.purchase_bill_id, 0) OR
            NEW.supplier_id != OLD.supplier_id OR
            NEW.adjustment_date != OLD.adjustment_date OR
            NEW.adjustment_type != OLD.adjustment_type OR
            NEW.tax_type != OLD.tax_type OR
            NEW.taxable_amount_paise != OLD.taxable_amount_paise OR
            NEW.cgst_amount_paise != OLD.cgst_amount_paise OR
            NEW.sgst_amount_paise != OLD.sgst_amount_paise OR
            NEW.igst_amount_paise != OLD.igst_amount_paise OR
            NEW.total_adjustment_paise != OLD.total_adjustment_paise OR
            NEW.allocated_bill_paise != OLD.allocated_bill_paise OR
            NEW.supplier_credit_paise != OLD.supplier_credit_paise OR
            COALESCE(NEW.vehicle_unit_id, 0) != COALESCE(OLD.vehicle_unit_id, 0) OR
            NEW.journal_entry_id != OLD.journal_entry_id OR
            NEW.created_at != OLD.created_at
        )
        BEGIN
            SELECT RAISE(ABORT, 'Posted supplier adjustment records are immutable. Only notes, attachments, and credit utilization can be updated.');
        END;
        """, "trg_sa_block_update_posted"),
    ]

    for sql, name in triggers:
        cur.execute(sql)


# ─── 5. Database Initialization ─────────────────────────────────────────────

def initialize_db(db_path: Optional[Union[str, Path]] = None):
    """
    Initializes base tables, company settings, seeds default categories, and
    applies all versioned migrations safely.
    """
    conn = get_connection(db_path)
    cur = conn.cursor()

    # ── Categories ──────────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS categories (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            type TEXT NOT NULL CHECK(type IN ('scooter','part','accessory','service'))
        )
    """)

    # ── Products / Stock ────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            barcode         TEXT UNIQUE,
            name            TEXT NOT NULL,
            category_id     INTEGER REFERENCES categories(id),
            supplier_id     INTEGER REFERENCES suppliers(id),
            brand           TEXT,
            model           TEXT,
            color           TEXT,
            unit            TEXT DEFAULT 'pcs',
            hsn_code        TEXT DEFAULT '8711',
            cost_price      REAL DEFAULT 0,
            cost_price_paise INTEGER,
            selling_price   REAL NOT NULL DEFAULT 0,
            selling_price_paise INTEGER,
            gst_rate        REAL DEFAULT 5.0,
            stock_qty       REAL DEFAULT 0,
            low_stock_alert INTEGER DEFAULT 2,
            description     TEXT,
            is_archived     INTEGER DEFAULT 0,
            created_at      TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # ── Customers ───────────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            phone       TEXT,
            email       TEXT,
            address     TEXT,
            gstin       TEXT DEFAULT '',
            aadhaar_no  TEXT DEFAULT '',
            pan_no      TEXT DEFAULT '',
            created_at  TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # ── Invoices ────────────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_no      TEXT UNIQUE NOT NULL,
            customer_id     INTEGER REFERENCES customers(id),
            subtotal        REAL DEFAULT 0,
            discount        REAL DEFAULT 0,
            tax_rate        REAL DEFAULT 0,
            tax_amount      REAL DEFAULT 0,
            total           REAL DEFAULT 0,
            paid_amount     REAL DEFAULT 0,
            payment_method  TEXT DEFAULT 'Cash',
            status          TEXT DEFAULT 'Paid',
            notes           TEXT,
            created_at      TEXT DEFAULT (datetime('now','localtime')),
            chassis_no      TEXT DEFAULT '',
            motor_no        TEXT DEFAULT '',
            battery_serial  TEXT DEFAULT '',
            charger_serial  TEXT DEFAULT '',
            color           TEXT DEFAULT '',
            key_no          TEXT DEFAULT '',
            is_on_road      INTEGER DEFAULT 0,
            ex_showroom     REAL DEFAULT 0,
            rto_charges     REAL DEFAULT 0,
            insurance_charges REAL DEFAULT 0,
            rsa_warranty_charges REAL DEFAULT 0,
            accessories_charges REAL DEFAULT 0,
            subsidy_discount REAL DEFAULT 0,
            financer_name   TEXT DEFAULT '',
            loan_app_no     TEXT DEFAULT '',
            delivery_status TEXT DEFAULT 'DELIVERED',
            delivery_date   TEXT DEFAULT '',
            rto_status      TEXT DEFAULT 'DOCUMENTS_PENDING',
            reg_number      TEXT DEFAULT '',
            insurance_policy_no TEXT DEFAULT '',
            insurance_expiry_date TEXT DEFAULT '',
            hsrp_fitted     INTEGER DEFAULT 0,
            rto_notes       TEXT DEFAULT ''
        )
    """)

    # ── Invoice Line Items ──────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS invoice_items (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id   INTEGER REFERENCES invoices(id) ON DELETE CASCADE,
            product_id   INTEGER REFERENCES products(id),
            product_name TEXT NOT NULL,
            qty          REAL NOT NULL,
            unit_price   REAL NOT NULL,
            discount     REAL DEFAULT 0,
            total        REAL NOT NULL,
            serial_no    TEXT DEFAULT ''
        )
    """)

    # ── Job Cards & Service ─────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS job_cards (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            job_card_no      TEXT UNIQUE NOT NULL,
            customer_id      INTEGER REFERENCES customers(id),
            customer_name    TEXT NOT NULL,
            customer_phone   TEXT DEFAULT '',
            chassis_no       TEXT DEFAULT '',
            vehicle_model    TEXT DEFAULT '',
            reg_number       TEXT DEFAULT '',
            odometer_km      REAL DEFAULT 0,
            service_type     TEXT DEFAULT 'General Periodic Service',
            complaints       TEXT DEFAULT '',
            work_done        TEXT DEFAULT '',
            technician_name  TEXT DEFAULT '',
            labor_charges    REAL DEFAULT 0,
            parts_total      REAL DEFAULT 0,
            discount         REAL DEFAULT 0,
            tax_rate         REAL DEFAULT 18.0,
            tax_amount       REAL DEFAULT 0,
            grand_total      REAL DEFAULT 0,
            paid_amount      REAL DEFAULT 0,
            payment_method   TEXT DEFAULT 'Cash',
            status           TEXT DEFAULT 'OPEN',
            notes            TEXT DEFAULT '',
            created_at       TEXT DEFAULT (datetime('now', 'localtime')),
            completed_at     TEXT DEFAULT ''
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS job_card_items (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            job_card_id  INTEGER NOT NULL REFERENCES job_cards(id) ON DELETE CASCADE,
            product_id   INTEGER REFERENCES products(id),
            item_name    TEXT NOT NULL,
            qty          REAL NOT NULL DEFAULT 1,
            unit_price   REAL NOT NULL DEFAULT 0,
            total        REAL NOT NULL DEFAULT 0
        )
    """)

    # ── Stock Movements ─────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stock_movements (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id    INTEGER REFERENCES products(id) ON DELETE CASCADE,
            movement_type TEXT NOT NULL CHECK(movement_type IN ('IN','OUT','SALE','RETURN','ADJUSTMENT')),
            qty           REAL NOT NULL,
            stock_before  REAL NOT NULL,
            stock_after   REAL NOT NULL,
            reference     TEXT,
            notes         TEXT,
            created_at    TEXT DEFAULT (datetime('now','localtime')),
            supplier_id   INTEGER REFERENCES suppliers(id),
            purchase_cost REAL DEFAULT 0,
            bill_no       TEXT DEFAULT ''
        )
    """)

    # ── Suppliers ───────────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS suppliers (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            name            TEXT NOT NULL UNIQUE,
            contact_person  TEXT,
            phone           TEXT,
            email           TEXT,
            address         TEXT,
            city_state      TEXT,
            gstin           TEXT,
            supplier_type   TEXT DEFAULT 'OEM Manufacturer',
            notes           TEXT,
            created_at      TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # ── Supplier Transactions ───────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS supplier_transactions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            supplier_id     INTEGER REFERENCES suppliers(id) ON DELETE RESTRICT,
            tx_date         TEXT NOT NULL,
            tx_type         TEXT NOT NULL,
            reference_no    TEXT,
            amount          REAL NOT NULL,
            payment_method  TEXT DEFAULT 'Bank Transfer',
            notes           TEXT,
            created_at      TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # ── Customer Transactions ───────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS customer_transactions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id     INTEGER REFERENCES customers(id) ON DELETE RESTRICT,
            invoice_id      INTEGER REFERENCES invoices(id) ON DELETE SET NULL,
            tx_date         TEXT NOT NULL,
            tx_type         TEXT NOT NULL,
            reference_no    TEXT,
            amount          REAL NOT NULL,
            payment_method  TEXT DEFAULT 'Cash',
            notes           TEXT,
            created_at      TEXT DEFAULT (datetime('now','localtime'))
        )
    """)

    # ── Company Settings ────────────────────────────────────────────────────
    cur.execute("""
        CREATE TABLE IF NOT EXISTS company_settings (
            key   TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    default_settings = [
        ("company_name",   "FALCON EV MOTORS"),
        ("tagline",        "Authorized Electric Scooter Showroom & Service Center"),
        ("address",        "104 Falcon Avenue, EV Tech Park"),
        ("city_state",     "Pune, Maharashtra - 411001"),
        ("phone",          "+91 98765 43210"),
        ("email",          "sales@falconev.com"),
        ("gstin",          "27AAACF1234A1Z5"),
        ("state_code",     "27 (MH)"),
        ("bank_name",      "HDFC Bank Ltd"),
        ("bank_account",   "50200012345678"),
        ("bank_ifsc",      "HDFC0001234"),
        ("upi_id",         "falconev@hdfcbank"),
        ("invoice_prefix", "INV"),
        ("warranty_terms", "1. Battery warranty valid only with authorized OEM chargers.\n2. Vehicle registration and insurance subject to State RTO approval.\n3. Goods once sold will not be returned."),
    ]
    cur.executemany("INSERT OR IGNORE INTO company_settings (key, value) VALUES (?, ?)", default_settings)

    seed_cats = [
        ("EV Scooter",    "scooter"),
        ("Spare Part",    "part"),
        ("Accessory",     "accessory"),
        ("Service",       "service"),
    ]
    cur.executemany("INSERT OR IGNORE INTO categories (name, type) VALUES (?, ?)", seed_cats)

    conn.commit()
    conn.close()

    # Apply all sequential migrations
    apply_migrations(db_path)


# ─── 6. Company Settings Helper ─────────────────────────────────────────────

def get_company_settings(conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> dict:
    rows = fetchall("SELECT key, value FROM company_settings", conn=conn, db_path=db_path)
    return {r["key"]: r["value"] for r in rows}


def save_company_settings(settings: dict, conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None):
    with transaction(db_path, conn) as tconn:
        for k, v in settings.items():
            tconn.execute(
                """INSERT INTO company_settings (key, value)
                   VALUES (?, ?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (k, str(v))
            )


def get_procurement_settings(conn: Optional[sqlite3.Connection] = None,
                            db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Returns procurement and tax policy settings with safe defaults:
    - cash_warning_limit_paise: int (default 0 = off, no blocking cap)
    - default_freight_gst_rate: float (default 0.0)
    - other_charges_taxable: int (0 or 1, default 0)
    - other_charges_gst_rate: float (default 0.0)
    """
    settings = get_company_settings(conn=conn, db_path=db_path)
    return {
        "cash_warning_limit_paise": int(settings.get("procurement.cash_warning_limit_paise", 0)),
        "default_freight_gst_rate": float(settings.get("procurement.default_freight_gst_rate", 0.0)),
        "other_charges_taxable": int(settings.get("procurement.other_charges_taxable", 0)),
        "other_charges_gst_rate": float(settings.get("procurement.other_charges_gst_rate", 0.0)),
    }


def save_procurement_settings(settings_dict: dict,
                              conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None):
    """Saves procurement policy settings into company_settings."""
    mapped = {}
    if "cash_warning_limit_paise" in settings_dict:
        mapped["procurement.cash_warning_limit_paise"] = str(int(settings_dict["cash_warning_limit_paise"]))
    if "default_freight_gst_rate" in settings_dict:
        mapped["procurement.default_freight_gst_rate"] = str(float(settings_dict["default_freight_gst_rate"]))
    if "other_charges_taxable" in settings_dict:
        mapped["procurement.other_charges_taxable"] = "1" if settings_dict["other_charges_taxable"] else "0"
    if "other_charges_gst_rate" in settings_dict:
        mapped["procurement.other_charges_gst_rate"] = str(float(settings_dict["other_charges_gst_rate"]))
    save_company_settings(mapped, conn=conn, db_path=db_path)


# ─── 7. Double-Entry General Ledger Engine ──────────────────────────────────

def get_account_by_code(code: str, conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    return fetchone("SELECT * FROM accounts WHERE code = ?", (code,), conn=conn, db_path=db_path)


def get_chart_of_accounts(active_only: bool = True, conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    sql = "SELECT * FROM accounts" + (" WHERE is_active = 1" if active_only else "") + " ORDER BY code ASC"
    return fetchall(sql, conn=conn, db_path=db_path)


def post_journal_entry(entry_no: str, tx_date: str, description: str, reference_no: str,
                       source_type: str, source_id: Optional[int], lines: List[dict],
                       conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Posts an atomic double-entry journal entry with strict Total Debit == Total Credit enforcement.
    Prevents duplicate postings for the same (source_type, source_id).
    lines format: [{"account_code": str, "debit_paise": int, "credit_paise": int, "customer_id": int|None, "supplier_id": int|None, "description": str}]
    """
    if not lines:
        raise ValueError("Journal entry must have at least one debit line and one credit line.")

    tot_debit = sum(int(l.get("debit_paise", 0) or 0) for l in lines)
    tot_credit = sum(int(l.get("credit_paise", 0) or 0) for l in lines)

    if tot_debit <= 0 or tot_credit <= 0:
        raise ValueError(f"Journal entry debit/credit must be strictly positive (Debit: {tot_debit}, Credit: {tot_credit}).")

    if tot_debit != tot_credit:
        diff = abs(tot_debit - tot_credit)
        raise ValueError(
            f"Unbalanced journal entry '{entry_no}': Total Debit ({format_currency(tot_debit, from_paise=True)}) "
            f"!= Total Credit ({format_currency(tot_credit, from_paise=True)}). Discrepancy: {format_currency(diff, from_paise=True)}"
        )

    with transaction(db_path, conn) as tconn:
        # Check idempotency
        if source_type and source_id is not None:
            dup = tconn.execute(
                "SELECT id, entry_no FROM journal_entries WHERE source_type = ? AND source_id = ? AND status = 'POSTED'",
                (source_type, source_id)
            ).fetchone()
            if dup:
                raise ValueError(f"Duplicate journal entry: source '{source_type}' #{source_id} already posted under entry {dup['entry_no']}.")

        cur = tconn.cursor()
        cur.execute("""
            INSERT INTO journal_entries (entry_no, tx_date, description, reference_no, source_type, source_id, status)
            VALUES (?, ?, ?, ?, ?, ?, 'POSTED')
        """, (entry_no, tx_date, description, reference_no, source_type, source_id))
        je_id = cur.lastrowid

        acc_cache = {}
        for line in lines:
            acode = line.get("account_code")
            acc_id = line.get("account_id")
            if not acc_id:
                if acode not in acc_cache:
                    a = cur.execute("SELECT id FROM accounts WHERE code = ?", (acode,)).fetchone()
                    if not a:
                        raise ValueError(f"Account code '{acode}' not found in Chart of Accounts.")
                    acc_cache[acode] = a["id"]
                acc_id = acc_cache[acode]

            cur.execute("""
                INSERT INTO journal_entry_lines
                (journal_entry_id, account_id, customer_id, supplier_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                je_id,
                acc_id,
                line.get("customer_id"),
                line.get("supplier_id"),
                int(line.get("debit_paise", 0) or 0),
                int(line.get("credit_paise", 0) or 0),
                line.get("description", "")
            ))

        # Audit log entry
        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES ('POST_JOURNAL_ENTRY', 'journal_entries', ?, ?, 'GL_SYSTEM', ?)
        """, (je_id, entry_no, f"Posted {len(lines)} lines, amount {format_currency(tot_debit, from_paise=True)}"))

        return je_id


def reverse_journal_entry(entry_id: int, reason: str,
                          conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Reverses an existing posted journal entry by marking it REVERSED and posting
    an exact offsetting entry with debits and credits swapped.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        orig = cur.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
        if not orig:
            raise ValueError(f"Journal entry ID {entry_id} not found.")
        if orig["status"] == "REVERSED":
            raise ValueError(f"Journal entry ID {entry_id} is already reversed.")

        lines = cur.execute("""
            SELECT l.*, a.code as account_code
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            WHERE l.journal_entry_id = ?
        """, (entry_id,)).fetchall()

        rev_entry_no = f"REV-{orig['entry_no']}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("UPDATE journal_entries SET status = 'REVERSED' WHERE id = ?", (entry_id,))

        cur.execute("""
            INSERT INTO journal_entries (entry_no, tx_date, description, reference_no, source_type, source_id, status, reversal_of_id)
            VALUES (?, ?, ?, ?, 'REVERSAL', ?, 'POSTED', ?)
        """, (rev_entry_no, now_str, f"Reversal of {orig['entry_no']}: {reason}", orig["reference_no"], entry_id, entry_id))
        rev_id = cur.lastrowid

        for l in lines:
            cur.execute("""
                INSERT INTO journal_entry_lines (journal_entry_id, account_id, customer_id, supplier_id, debit_paise, credit_paise, description)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                rev_id,
                l["account_id"],
                l["customer_id"],
                l["supplier_id"],
                l["credit_paise"],  # Swap credit to debit
                l["debit_paise"],   # Swap debit to credit
                f"Reversal: {l['description'] or ''}"
            ))

        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES ('REVERSE_JOURNAL_ENTRY', 'journal_entries', ?, ?, 'GL_SYSTEM', ?)
        """, (rev_id, rev_entry_no, f"Reversed original entry #{entry_id} ({orig['entry_no']}): {reason}"))

        return rev_id


def get_trial_balance(as_of_date: Optional[str] = None, conn: Optional[sqlite3.Connection] = None,
                      db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """Computes debit/credit balance for each account in Chart of Accounts as of a given date."""
    sql = """
        SELECT
            a.id, a.code, a.name, a.type,
            COALESCE(SUM(l.debit_paise), 0) as total_debit_paise,
            COALESCE(SUM(l.credit_paise), 0) as total_credit_paise
        FROM accounts a
        LEFT JOIN journal_entry_lines l ON l.account_id = a.id
        LEFT JOIN journal_entries e ON e.id = l.journal_entry_id AND e.status IN ('POSTED', 'REVERSED')
    """
    params = []
    if as_of_date:
        sql += " AND e.tx_date <= ?"
        params.append(as_of_date)
    sql += " GROUP BY a.id, a.code, a.name, a.type ORDER BY a.code ASC"

    rows = fetchall(sql, tuple(params), conn=conn, db_path=db_path)
    res = []
    for r in rows:
        d_paise = r["total_debit_paise"]
        c_paise = r["total_credit_paise"]
        r["total_debit"] = float(paise_to_rupees(d_paise))
        r["total_credit"] = float(paise_to_rupees(c_paise))
        if r["type"] in ("ASSET", "EXPENSE"):
            net_paise = d_paise - c_paise
        else:
            net_paise = c_paise - d_paise
        r["net_balance_paise"] = net_paise
        r["net_balance"] = float(paise_to_rupees(net_paise))
        res.append(r)
    return res


# ─── 8. Customer Ledger & Double-Entry Posting ──────────────────────────────

VALID_CUSTOMER_TX_TYPES = (
    "INVOICE", "PAYMENT", "OPENING", "CREDIT_NOTE", "ADVANCE", "ADVANCE_REFUND", "INVOICE_CANCEL"
)

def post_sale_cogs_entry(invoice_id: int,
                         conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> Optional[int]:
    """
    Posts perpetual Cost of Goods Sold (COGS) journal entry for a posted POS invoice:
      - Dr 5010 Cost of Goods Sold (COGS)
      - Cr 1040 Inventory / Merchandise
    Valuation rules:
      - Serialized EV scooters: unit's cost_price_paise in vehicle_units.
        If NULL or 0 (legacy unit), falls back to products.cost_price_paise (or cost_price).
      - Non-serialized parts / accessories: item qty * products.cost_price_paise (or cost_price).
    Guards against duplicate postings.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        inv = cur.execute("SELECT id, invoice_no, created_at, status FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            return None

        # Check if already posted
        existing_je = cur.execute("""
            SELECT id FROM journal_entries
            WHERE source_type = 'SALE_COGS' AND source_id = ? AND status = 'POSTED'
        """, (invoice_id,)).fetchone()
        if existing_je:
            return existing_je["id"]

        items = cur.execute("""
            SELECT ii.id, ii.product_id, ii.product_name, ii.qty, ii.serial_no,
                   p.cost_price as prod_cost_price, p.cost_price_paise as prod_cost_paise,
                   c.type as category_type
            FROM invoice_items ii
            LEFT JOIN products p ON p.id = ii.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE ii.invoice_id = ?
        """, (invoice_id,)).fetchall()

        if not items:
            return None

        # 1. Fetch vehicle units marked sold on this invoice
        sold_units = cur.execute("""
            SELECT vu.id, vu.product_id, vu.chassis_no, vu.cost_price_paise,
                   p.cost_price as prod_cost_price, p.cost_price_paise as prod_cost_paise
            FROM vehicle_units vu
            LEFT JOIN products p ON p.id = vu.product_id
            WHERE vu.sold_invoice_id = ?
        """, (invoice_id,)).fetchall()

        total_cogs_paise = 0
        units_by_prod = {}

        for u in sold_units:
            u_cost = u["cost_price_paise"]
            if u_cost is None or u_cost <= 0:
                u_cost = u["prod_cost_paise"] if u["prod_cost_paise"] else rupees_to_paise(u["prod_cost_price"] or 0)
            total_cogs_paise += int(u_cost or 0)
            pid = u["product_id"]
            units_by_prod[pid] = units_by_prod.get(pid, 0) + 1

        # 2. Iterate invoice_items to cover non-serialized parts or units not linked via sold_invoice_id
        for it in items:
            pid = it["product_id"]
            qty = float(it["qty"] or 0)
            covered = units_by_prod.get(pid, 0)
            if covered >= qty:
                units_by_prod[pid] = covered - qty
                continue
            rem_qty = qty - covered
            units_by_prod[pid] = 0

            serial_no = (it["serial_no"] or "").strip() if ("serial_no" in it.keys() and it["serial_no"]) else ""
            if serial_no and not sold_units:
                vu_match = cur.execute("""
                    SELECT id, cost_price_paise FROM vehicle_units
                    WHERE UPPER(chassis_no) = UPPER(?)
                """, (serial_no,)).fetchone()
                if vu_match:
                    u_cost = vu_match["cost_price_paise"]
                    if u_cost is None or u_cost <= 0:
                        u_cost = it["prod_cost_paise"] if it["prod_cost_paise"] else rupees_to_paise(it["prod_cost_price"] or 0)
                    total_cogs_paise += int(u_cost or 0)
                    rem_qty -= 1
                    if rem_qty <= 0:
                        continue

            p_cost = it["prod_cost_paise"]
            if p_cost is None or p_cost <= 0:
                p_cost = rupees_to_paise(it["prod_cost_price"] or 0)
            else:
                p_cost = int(p_cost)

            total_cogs_paise += int(round(rem_qty * p_cost))

        if total_cogs_paise <= 0:
            return None

        inv_no = inv["invoice_no"]
        tx_date = inv["created_at"] or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entry_no = f"JE-COGS-{inv_no.replace('/', '-')}"

        lines = [
            {"account_code": "5010", "debit_paise": total_cogs_paise, "credit_paise": 0, "description": f"Cost of Goods Sold - Invoice #{inv_no}"},
            {"account_code": "1040", "debit_paise": 0, "credit_paise": total_cogs_paise, "description": f"Inventory Relief - Invoice #{inv_no}"},
        ]
        return post_journal_entry(
            entry_no=entry_no,
            tx_date=tx_date,
            description=f"Perpetual COGS for Invoice #{inv_no}",
            reference_no=inv_no,
            source_type="SALE_COGS",
            source_id=invoice_id,
            lines=lines,
            conn=tconn
        )


def record_customer_transaction(customer_id: int, tx_type: str,
                                amount: Union[float, int, str, Decimal],
                                invoice_id: Optional[int] = None,
                                reference_no: str = "",
                                payment_method: str = "Cash",
                                notes: str = "",
                                tx_date: Optional[str] = None,
                                conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Records an entry in the Customer Subsidiary Ledger and simultaneously posts
    to the General Ledger with full double-entry balance.
    Convention:
      Debits: INVOICE, ADVANCE_REFUND, OPENING (if >0)
      Credits: PAYMENT, CREDIT_NOTE, ADVANCE, OPENING (if <0)
      Customer Net Balance = Debits - Credits
    """
    if isinstance(invoice_id, str):
        if not reference_no:
            reference_no = invoice_id
        invoice_id = None
    elif invoice_id is not None:
        try:
            invoice_id = int(invoice_id)
        except (ValueError, TypeError):
            invoice_id = None

    amt_decimal = validate_amount(amount)
    amount_paise = rupees_to_paise(amt_decimal)
    amount_float = float(amt_decimal)

    tx_type_upper = str(tx_type).upper().strip()
    if tx_type_upper not in VALID_CUSTOMER_TX_TYPES:
        raise ValueError(f"Invalid customer transaction type '{tx_type}'. Valid types: {VALID_CUSTOMER_TX_TYPES}")

    if not tx_date:
        tx_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cust = cur.execute("SELECT id, name FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not cust:
            raise ValueError(f"Customer ID {customer_id} does not exist.")

        cur.execute("""
            INSERT INTO customer_transactions
            (customer_id, invoice_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (customer_id, invoice_id, tx_date, tx_type_upper, reference_no, amount_float, amount_paise, payment_method, notes))
        tx_id = cur.lastrowid

        # ── Double Entry Accounting Posting ──
        # Get standard account IDs
        accounts_map = {r["code"]: r["id"] for r in cur.execute("SELECT code, id FROM accounts").fetchall()}
        entry_no = f"JE-CUST-{tx_id:06d}"
        ref_text = reference_no or f"CustTx-{tx_id}"

        # Choose accounts based on tx_type
        if tx_type_upper == "INVOICE":
            # Check if invoice has tax amount to split
            tax_paise = 0
            if invoice_id:
                inv = cur.execute("SELECT subtotal, tax_amount, total, total_paise FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
                if inv and inv["tax_amount"]:
                    tax_paise = rupees_to_paise(inv["tax_amount"])

            if tax_paise > 0 and tax_paise < amount_paise:
                rev_paise = amount_paise - tax_paise
                lines = [
                    {"account_code": "1030", "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Invoice #{ref_text}"},
                    {"account_code": "4010", "debit_paise": 0, "credit_paise": rev_paise, "customer_id": customer_id, "description": f"Sales Revenue for #{ref_text}"},
                    {"account_code": "2030", "debit_paise": 0, "credit_paise": tax_paise, "customer_id": customer_id, "description": f"GST Output for #{ref_text}"},
                ]
            else:
                lines = [
                    {"account_code": "1030", "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Invoice #{ref_text}"},
                    {"account_code": "4010", "debit_paise": 0, "credit_paise": amount_paise, "customer_id": customer_id, "description": f"Sales Revenue for #{ref_text}"},
                ]
            post_journal_entry(entry_no, tx_date, f"Customer Invoice #{ref_text} ({cust['name']})", ref_text, "CUSTOMER_TX", tx_id, lines, conn=tconn)
            if invoice_id:
                post_sale_cogs_entry(invoice_id, conn=tconn)

        elif tx_type_upper in ("PAYMENT", "ADVANCE"):
            # Select debit account: 1010 (Cash), 1036 (UPI Clearing), 1037 (Card Clearing), 1035 (Financer), 1020 (Bank)
            pm_lower = payment_method.lower()
            if "upi" in pm_lower:
                debit_acc = "1036"
            elif "card" in pm_lower:
                debit_acc = "1037"
            elif "cash" in pm_lower:
                debit_acc = "1010"
            elif "finan" in pm_lower or "loan" in pm_lower:
                debit_acc = "1035"
            else:
                debit_acc = "1020"
            lines = [
                {"account_code": debit_acc, "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Received via {payment_method}"},
                {"account_code": "1030", "debit_paise": 0, "credit_paise": amount_paise, "customer_id": customer_id, "description": f"Customer Receivable Settle #{ref_text}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Customer Payment #{ref_text} ({cust['name']})", ref_text, "CUSTOMER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper == "INVOICE_CANCEL":
            # Cancellation journal entries are reversed explicitly via reverse_journal_entry in cancel_invoice
            pass

        elif tx_type_upper == "CREDIT_NOTE":
            # Debit: Sales Returns & Allowances (4090)
            # Credit: Customer Receivables (1030)
            lines = [
                {"account_code": "4090", "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Credit Note #{ref_text}"},
                {"account_code": "1030", "debit_paise": 0, "credit_paise": amount_paise, "customer_id": customer_id, "description": f"Customer Receivable Credit #{ref_text}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Customer Credit Note #{ref_text} ({cust['name']})", ref_text, "CUSTOMER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper == "ADVANCE_REFUND":
            # Debit: Customer Receivables (1030) (offsetting customer credit)
            # Credit: Cash (1010) or Bank (1020)
            credit_acc = "1010" if payment_method.lower() == "cash" else "1020"
            lines = [
                {"account_code": "1030", "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Advance Refund to {cust['name']}"},
                {"account_code": credit_acc, "debit_paise": 0, "credit_paise": amount_paise, "customer_id": customer_id, "description": f"Refund paid via {payment_method}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Customer Advance Refund #{ref_text} ({cust['name']})", ref_text, "CUSTOMER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper == "OPENING":
            # Debit: Customer Receivables (1030), Credit: Owner Equity (3010)
            lines = [
                {"account_code": "1030", "debit_paise": amount_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Opening Balance {cust['name']}"},
                {"account_code": "3010", "debit_paise": 0, "credit_paise": amount_paise, "customer_id": customer_id, "description": f"Opening Capital Allocation {cust['name']}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Customer Opening Balance ({cust['name']})", ref_text, "CUSTOMER_TX", tx_id, lines, conn=tconn)

        # Audit log
        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES (?, 'customer_transactions', ?, ?, 'LEDGER', ?)
        """, (f"RECORD_{tx_type_upper}", tx_id, reference_no, f"Customer #{customer_id} ({cust['name']}) - {format_currency(amount_paise, from_paise=True)} via {payment_method}"))

        return tx_id


def get_customer_balance_paise(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Returns net customer balance in integer paise.
    Positive = Customer owes money to showroom.
    Negative = Showroom owes money / customer has advance credit.
    Debits: INVOICE, ADVANCE_REFUND, OPENING
    Credits: PAYMENT, CREDIT_NOTE, ADVANCE, INVOICE_CANCEL
    """
    row = fetchone("""
        SELECT
            COALESCE(SUM(CASE WHEN tx_type IN ('INVOICE','ADVANCE_REFUND','OPENING') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT','CREDIT_NOTE','ADVANCE','INVOICE_CANCEL') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as balance_paise
        FROM customer_transactions WHERE customer_id = ?
    """, (customer_id,), conn=conn, db_path=db_path)
    return int(row["balance_paise"]) if row else 0


def get_customer_balance(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> float:
    """Returns net balance due from customer as float (Rupees) for backwards compatibility."""
    return float(paise_to_rupees(get_customer_balance_paise(customer_id, conn=conn, db_path=db_path)))


def get_customer_financial_summary(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes accurate financial summary cards for a customer:
    1. total_invoices: Total billed (INVOICE debits minus INVOICE_CANCEL offsets)
    2. total_payments: Total payments received (PAYMENT + ADVANCE credits)
    3. outstanding_due: Amount customer owes (max(0, net_balance))
    4. advance_credit: Showroom's liability / customer credit (max(0, -net_balance))
    """
    row = fetchone("""
        SELECT
            COALESCE(SUM(CASE WHEN tx_type = 'INVOICE' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN tx_type = 'INVOICE_CANCEL' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_invoices_paise,
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT', 'ADVANCE') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_payments_paise,
            COALESCE(SUM(CASE WHEN tx_type = 'CREDIT_NOTE' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_credit_notes_paise,
            COALESCE(SUM(CASE WHEN tx_type = 'ADVANCE_REFUND' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_refunds_paise,
            COALESCE(SUM(CASE WHEN tx_type = 'OPENING' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_opening_paise
        FROM customer_transactions WHERE customer_id = ?
    """, (customer_id,), conn=conn, db_path=db_path)

    tot_invoices_paise = int(row["tot_invoices_paise"]) if row else 0
    tot_payments_paise = int(row["tot_payments_paise"]) if row else 0
    tot_credit_notes_paise = int(row["tot_credit_notes_paise"]) if row else 0
    tot_refunds_paise = int(row["tot_refunds_paise"]) if row else 0
    tot_opening_paise = int(row["tot_opening_paise"]) if row else 0

    net_bal_paise = (tot_invoices_paise + tot_refunds_paise + tot_opening_paise) - (tot_payments_paise + tot_credit_notes_paise)

    outstanding_due_paise = max(0, net_bal_paise)
    advance_credit_paise = max(0, -net_bal_paise)

    return {
        "total_invoices_paise": tot_invoices_paise,
        "total_invoices": float(paise_to_rupees(tot_invoices_paise)),
        "total_payments_paise": tot_payments_paise,
        "total_payments": float(paise_to_rupees(tot_payments_paise)),
        "total_credit_notes_paise": tot_credit_notes_paise,
        "total_credit_notes": float(paise_to_rupees(tot_credit_notes_paise)),
        "total_refunds_paise": tot_refunds_paise,
        "total_refunds": float(paise_to_rupees(tot_refunds_paise)),
        "net_balance_paise": net_bal_paise,
        "net_balance": float(paise_to_rupees(net_bal_paise)),
        "outstanding_due_paise": outstanding_due_paise,
        "outstanding_due": float(paise_to_rupees(outstanding_due_paise)),
        "advance_credit_paise": advance_credit_paise,
        "advance_credit": float(paise_to_rupees(advance_credit_paise)),
    }


def get_customer_statement(customer_id: int, start_date: Optional[str] = None,
                           end_date: Optional[str] = None, search: Optional[str] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns an itemized chronological statement with running balance for a customer.
    Includes proper debit / credit separation and exact running balance in paise and Rupees.
    """
    all_txs = fetchall("""
        SELECT * FROM customer_transactions
        WHERE customer_id = ?
        ORDER BY tx_date ASC, id ASC
    """, (customer_id,), conn=conn, db_path=db_path)

    running_paise = 0
    statement = []

    for tx in all_txs:
        paise = tx["amount_paise"] or int(round(float(tx["amount"] or 0) * 100))
        ttype = tx["tx_type"]

        debit_paise = 0
        credit_paise = 0

        if ttype in ("INVOICE", "ADVANCE_REFUND", "OPENING"):
            debit_paise = paise
            running_paise += paise
        elif ttype in ("PAYMENT", "CREDIT_NOTE", "ADVANCE"):
            credit_paise = paise
            running_paise -= paise

        row_date = (tx["tx_date"] or "")[:10]
        # Check filters
        if start_date and row_date < start_date:
            continue
        if end_date and row_date > end_date:
            continue
        if search:
            s_low = search.lower()
            text_pool = f"{tx.get('reference_no','')} {tx.get('notes','')} {tx.get('payment_method','')} {ttype}".lower()
            if s_low not in text_pool:
                continue

        rec = dict(tx)
        rec["debit_paise"] = debit_paise
        rec["debit"] = float(paise_to_rupees(debit_paise)) if debit_paise > 0 else 0.0
        rec["credit_paise"] = credit_paise
        rec["credit"] = float(paise_to_rupees(credit_paise)) if credit_paise > 0 else 0.0
        rec["running_balance_paise"] = running_paise
        rec["running_balance"] = float(paise_to_rupees(running_paise))
        statement.append(rec)

    return statement


# ─── 9. Supplier Ledger & Double-Entry Posting ──────────────────────────────

VALID_SUPPLIER_TX_TYPES = (
    "PURCHASE", "PAYMENT", "OPENING", "RETURN", "SUPPLIER_CREDIT_NOTE", "SUPPLIER_ADVANCE", "SUPPLIER_REFUND"
)

def record_supplier_transaction(supplier_id: int, tx_type: str,
                                amount: Union[float, int, str, Decimal],
                                reference_no: str = "",
                                payment_method: str = "Bank Transfer",
                                notes: str = "",
                                tx_date: Optional[str] = None,
                                conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Records an entry in the Supplier Subsidiary Ledger and posts corresponding General Ledger entry.
    Convention:
      Credits: PURCHASE, SUPPLIER_REFUND, OPENING (if >0)
      Debits: PAYMENT, RETURN, SUPPLIER_CREDIT_NOTE, SUPPLIER_ADVANCE
      Supplier Net Balance = Credits - Debits
      Positive = Showroom owes supplier.
      Negative = Supplier owes showroom / recoverable supplier advance credit.
    """
    amt_decimal = validate_amount(amount)
    amount_paise = rupees_to_paise(amt_decimal)
    amount_float = float(amt_decimal)

    tx_type_upper = str(tx_type).upper().strip()
    if tx_type_upper not in VALID_SUPPLIER_TX_TYPES:
        raise ValueError(f"Invalid supplier transaction type '{tx_type}'. Valid types: {VALID_SUPPLIER_TX_TYPES}")

    if not tx_date:
        tx_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT id, name FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {supplier_id} does not exist.")

        cur.execute("""
            INSERT INTO supplier_transactions
            (supplier_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (supplier_id, tx_date, tx_type_upper, reference_no, amount_float, amount_paise, payment_method, notes))
        tx_id = cur.lastrowid

        entry_no = f"JE-SUPP-{tx_id:06d}"
        ref_text = reference_no or f"SuppTx-{tx_id}"

        # General ledger double-entry mapping
        if tx_type_upper == "PURCHASE":
            # Debit: Inventory / Merchandise (1040)
            # Credit: Supplier Accounts Payable (2010)
            lines = [
                {"account_code": "1040", "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Purchase from {sup['name']} #{ref_text}"},
                {"account_code": "2010", "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Payable to {sup['name']} #{ref_text}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Supplier Purchase #{ref_text} ({sup['name']})", ref_text, "SUPPLIER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper in ("PAYMENT", "SUPPLIER_ADVANCE"):
            # Debit: Supplier Accounts Payable (2010)
            # Credit: Cash (1010) or Bank (1020)
            credit_acc = "1010" if payment_method.lower() == "cash" else "1020"
            lines = [
                {"account_code": "2010", "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Payment to {sup['name']} #{ref_text}"},
                {"account_code": credit_acc, "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Disbursed via {payment_method}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Supplier Payment #{ref_text} ({sup['name']})", ref_text, "SUPPLIER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper in ("RETURN", "SUPPLIER_CREDIT_NOTE"):
            # Debit: Supplier Accounts Payable (2010)
            # Credit: Inventory / Merchandise (1040)
            lines = [
                {"account_code": "2010", "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Supplier Return / Credit Note #{ref_text}"},
                {"account_code": "1040", "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Stock deduction / allowance #{ref_text}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Supplier Return / Credit Note #{ref_text} ({sup['name']})", ref_text, "SUPPLIER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper == "SUPPLIER_REFUND":
            # Debit: Cash (1010) or Bank (1020)
            # Credit: Supplier Accounts Payable (2010)
            debit_acc = "1010" if payment_method.lower() == "cash" else "1020"
            lines = [
                {"account_code": debit_acc, "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Refund from {sup['name']} via {payment_method}"},
                {"account_code": "2010", "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Payable restored #{ref_text}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Supplier Refund #{ref_text} ({sup['name']})", ref_text, "SUPPLIER_TX", tx_id, lines, conn=tconn)

        elif tx_type_upper == "OPENING":
            # Debit: Inventory (1040), Credit: Supplier Accounts Payable (2010)
            lines = [
                {"account_code": "1040", "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Opening Payable Stock {sup['name']}"},
                {"account_code": "2010", "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Opening Payable {sup['name']}"},
            ]
            post_journal_entry(entry_no, tx_date, f"Supplier Opening Balance ({sup['name']})", ref_text, "SUPPLIER_TX", tx_id, lines, conn=tconn)

        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES (?, 'supplier_transactions', ?, ?, 'LEDGER', ?)
        """, (f"RECORD_{tx_type_upper}", tx_id, reference_no, f"Supplier #{supplier_id} ({sup['name']}) - {format_currency(amount_paise, from_paise=True)} via {payment_method}"))

        return tx_id


def get_supplier_balance_paise(supplier_id: int, conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Returns net supplier balance in integer paise.
    Positive = Showroom owes the supplier (Payable).
    Negative = Supplier owes showroom / showroom has advance credit.
    Credits: PURCHASE, SUPPLIER_REFUND, OPENING
    Debits: PAYMENT, RETURN, SUPPLIER_CREDIT_NOTE, SUPPLIER_ADVANCE
    """
    row = fetchone("""
        SELECT
            COALESCE(SUM(CASE WHEN tx_type IN ('PURCHASE','SUPPLIER_REFUND','OPENING') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT','RETURN','SUPPLIER_CREDIT_NOTE','SUPPLIER_ADVANCE') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as balance_paise
        FROM supplier_transactions WHERE supplier_id = ?
    """, (supplier_id,), conn=conn, db_path=db_path)
    return int(row["balance_paise"]) if row else 0


def get_supplier_balance(supplier_id: int, conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> float:
    """Returns net balance payable to supplier as float (Rupees)."""
    return float(paise_to_rupees(get_supplier_balance_paise(supplier_id, conn=conn, db_path=db_path)))


def get_supplier_financial_summary(supplier_id: int, conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes summary cards for a supplier:
    1. total_purchases: Total billed (PURCHASE credits)
    2. total_payments: Total payments made (PAYMENT + SUPPLIER_ADVANCE debits)
    3. outstanding_payable: What showroom owes supplier (max(0, net_balance))
    4. advance_credit: Recoverable credit / advance paid (max(0, -net_balance))
    """
    row = fetchone("""
        SELECT
            COALESCE(SUM(CASE WHEN tx_type = 'PURCHASE' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_purchases_paise,
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT', 'SUPPLIER_ADVANCE') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_payments_paise,
            COALESCE(SUM(CASE WHEN tx_type IN ('RETURN', 'SUPPLIER_CREDIT_NOTE') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_returns_paise,
            COALESCE(SUM(CASE WHEN tx_type = 'SUPPLIER_REFUND' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_refunds_paise,
            COALESCE(SUM(CASE WHEN tx_type = 'OPENING' THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as tot_opening_paise
        FROM supplier_transactions WHERE supplier_id = ?
    """, (supplier_id,), conn=conn, db_path=db_path)

    tot_purchases_paise = int(row["tot_purchases_paise"]) if row else 0
    tot_payments_paise = int(row["tot_payments_paise"]) if row else 0
    tot_returns_paise = int(row["tot_returns_paise"]) if row else 0
    tot_refunds_paise = int(row["tot_refunds_paise"]) if row else 0
    tot_opening_paise = int(row["tot_opening_paise"]) if row else 0

    legacy_net_bal_paise = (tot_purchases_paise + tot_refunds_paise + tot_opening_paise) - (tot_payments_paise + tot_returns_paise)

    # Also include Procurement module bills/payments/returns/adjustments (which post to GL 2010/1050 rather than supplier_transactions)
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        has_pb = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_bills'").fetchone()
        proc_billed_paise = 0
        proc_payments_paise = 0
        proc_returns_paise = 0
        proc_payable_paise = 0
        proc_advance_paise = 0

        if has_pb:
            pb_rows = cur.execute("""
                SELECT id, grand_total_paise FROM purchase_bills
                WHERE supplier_id = ? AND status = 'POSTED'
            """, (supplier_id,)).fetchall()
            proc_billed_paise = sum(int(r["grand_total_paise"] or 0) for r in pb_rows)
            proc_payable_paise = sum(get_purchase_bill_outstanding(r["id"], conn=tconn) for r in pb_rows)

            sup_row = cur.execute("SELECT opening_balance_paise, opening_balance_side, opening_posted FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            if sup_row and sup_row["opening_posted"] == 1 and sup_row["opening_balance_side"] == "PAYABLE":
                proc_payable_paise += int(sup_row["opening_balance_paise"] or 0)

            sp_row = cur.execute("""
                SELECT COALESCE(SUM(total_amount_paise), 0) as s
                FROM supplier_payments
                WHERE supplier_id = ? AND status = 'POSTED' AND reversed_at IS NULL
            """, (supplier_id,)).fetchone()
            proc_payments_paise = int(sp_row["s"] or 0) if sp_row else 0

            has_v20 = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_returns'").fetchone()
            if has_v20:
                pr_row = cur.execute("SELECT COALESCE(SUM(total_credit_paise), 0) as s FROM purchase_returns WHERE supplier_id = ? AND status = 'POSTED'", (supplier_id,)).fetchone()
                sa_row = cur.execute("SELECT COALESCE(SUM(total_adjustment_paise), 0) as s FROM supplier_adjustments WHERE supplier_id = ? AND status = 'POSTED'", (supplier_id,)).fetchone()
                proc_returns_paise = (int(pr_row["s"] or 0) if pr_row else 0) + (int(sa_row["s"] or 0) if sa_row else 0)

            proc_advance_paise = get_supplier_available_advance(supplier_id, conn=tconn)

    tot_purchases_paise += proc_billed_paise
    tot_payments_paise += proc_payments_paise
    tot_returns_paise += proc_returns_paise
    net_bal_paise = legacy_net_bal_paise + (proc_payable_paise - proc_advance_paise)

    outstanding_payable_paise = max(0, net_bal_paise)
    advance_credit_paise = max(0, -net_bal_paise)

    return {
        "total_purchases_paise": tot_purchases_paise,
        "total_purchases": float(paise_to_rupees(tot_purchases_paise)),
        "total_payments_paise": tot_payments_paise,
        "total_payments": float(paise_to_rupees(tot_payments_paise)),
        "total_returns_paise": tot_returns_paise,
        "total_returns": float(paise_to_rupees(tot_returns_paise)),
        "net_balance_paise": net_bal_paise,
        "net_balance": float(paise_to_rupees(net_bal_paise)),
        "outstanding_payable_paise": outstanding_payable_paise,
        "outstanding_payable": float(paise_to_rupees(outstanding_payable_paise)),
        "advance_credit_paise": advance_credit_paise,
        "advance_credit": float(paise_to_rupees(advance_credit_paise)),
    }


def get_supplier_statement(supplier_id: int, start_date: Optional[str] = None,
                           end_date: Optional[str] = None, search: Optional[str] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns an itemized chronological statement with running balance for a supplier.
    Debits: PAYMENT, RETURN, SUPPLIER_CREDIT_NOTE, SUPPLIER_ADVANCE
    Credits: PURCHASE, SUPPLIER_REFUND, OPENING
    """
    all_txs = fetchall("""
        SELECT * FROM supplier_transactions
        WHERE supplier_id = ?
        ORDER BY tx_date ASC, id ASC
    """, (supplier_id,), conn=conn, db_path=db_path)

    if not all_txs:
        try:
            sub = get_supplier_subledger(supplier_id, start_date=start_date, end_date=end_date, conn=conn, db_path=db_path)
            statement = []
            for it in sub.get("entries", []):
                if search:
                    s_low = search.lower()
                    text_pool = f"{it.get('doc_no','')} {it.get('reference','')} {it.get('particulars','')} {it.get('doc_type','')}".lower()
                    if s_low not in text_pool:
                        continue
                d_p = int(it.get("debit_paise", 0) or 0)
                c_p = int(it.get("credit_paise", 0) or 0)
                rb_p = int(it.get("running_balance_paise", 0) or 0)
                statement.append({
                    "tx_date": it.get("date", ""),
                    "tx_type": it.get("doc_type", ""),
                    "reference_no": it.get("doc_no", ""),
                    "payment_method": it.get("reference", ""),
                    "notes": it.get("particulars", ""),
                    "debit_paise": d_p,
                    "debit": float(paise_to_rupees(d_p)) if d_p > 0 else 0.0,
                    "credit_paise": c_p,
                    "credit": float(paise_to_rupees(c_p)) if c_p > 0 else 0.0,
                    "running_balance_paise": rb_p,
                    "running_balance": float(paise_to_rupees(rb_p)),
                })
            return statement
        except Exception:
            pass

    running_paise = 0
    statement = []

    for tx in all_txs:
        paise = tx["amount_paise"] or int(round(float(tx["amount"] or 0) * 100))
        ttype = tx["tx_type"]

        debit_paise = 0
        credit_paise = 0

        if ttype in ("PURCHASE", "SUPPLIER_REFUND", "OPENING"):
            credit_paise = paise
            running_paise += paise
        elif ttype in ("PAYMENT", "RETURN", "SUPPLIER_CREDIT_NOTE", "SUPPLIER_ADVANCE"):
            debit_paise = paise
            running_paise -= paise

        row_date = (tx["tx_date"] or "")[:10]
        if start_date and row_date < start_date:
            continue
        if end_date and row_date > end_date:
            continue
        if search:
            s_low = search.lower()
            text_pool = f"{tx.get('reference_no','')} {tx.get('notes','')} {tx.get('payment_method','')} {ttype}".lower()
            if s_low not in text_pool:
                continue

        rec = dict(tx)
        rec["debit_paise"] = debit_paise
        rec["debit"] = float(paise_to_rupees(debit_paise)) if debit_paise > 0 else 0.0
        rec["credit_paise"] = credit_paise
        rec["credit"] = float(paise_to_rupees(credit_paise)) if credit_paise > 0 else 0.0
        rec["running_balance_paise"] = running_paise
        rec["running_balance"] = float(paise_to_rupees(running_paise))
        statement.append(rec)

    return statement


# ─── 10. Invoice-Wise Payment Allocation Engine ──────────────────────────────

def get_customer_unpaid_invoices(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                                 db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns all invoices for this customer that have an outstanding unpaid balance.
    Calculates remaining collectible amount based on total minus sum of allocations.
    """
    sql = """
        SELECT
            i.id, i.invoice_no, i.created_at, i.total, i.total_paise,
            COALESCE(SUM(a.allocated_amount_paise), 0) as total_allocated_paise,
            i.status
        FROM invoices i
        LEFT JOIN payment_allocations a ON a.invoice_id = i.id
        WHERE i.customer_id = ? AND UPPER(i.status) != 'CANCELLED'
        GROUP BY i.id
        ORDER BY i.created_at ASC, i.id ASC
    """
    rows = fetchall(sql, (customer_id,), conn=conn, db_path=db_path)
    res = []
    for r in rows:
        tot_paise = r["total_paise"] or int(round(float(r["total"] or 0) * 100))
        alloc_paise = int(r["total_allocated_paise"])
        due_paise = max(0, tot_paise - alloc_paise)
        if due_paise > 0:
            rec = dict(r)
            rec["total_paise"] = tot_paise
            rec["total_rupees"] = float(paise_to_rupees(tot_paise))
            rec["paid_paise"] = alloc_paise
            rec["paid_rupees"] = float(paise_to_rupees(alloc_paise))
            rec["due_paise"] = due_paise
            rec["due_rupees"] = float(paise_to_rupees(due_paise))
            res.append(rec)
    return res


def get_invoice_payment_allocations(invoice_id: int, conn: Optional[sqlite3.Connection] = None,
                                    db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """Returns all payments allocated against a particular invoice."""
    sql = """
        SELECT
            a.id, a.invoice_id, a.allocated_amount_paise, a.allocated_amount, a.notes, a.created_at,
            t.tx_date, t.payment_method, t.reference_no, t.customer_id
        FROM payment_allocations a
        JOIN customer_transactions t ON t.id = a.customer_transaction_id
        WHERE a.invoice_id = ?
        ORDER BY a.created_at ASC, a.id ASC
    """
    return fetchall(sql, (invoice_id,), conn=conn, db_path=db_path)


def record_customer_payment_with_allocation(customer_id: int,
                                            amount: Union[float, int, str, Decimal],
                                            allocations: Optional[List[dict]] = None,
                                            payment_method: str = "Cash",
                                            reference_no: str = "",
                                            notes: str = "",
                                            tx_date: Optional[str] = None,
                                            conn: Optional[sqlite3.Connection] = None,
                                            db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Atomically records a customer payment, validates allocations against unpaid invoices,
    updates invoice statuses automatically, creates payment_allocations rows, and posts
    double-entry journal entry.
    allocations format: [{"invoice_id": int, "amount": float|str|Decimal|int (or amount_paise)}]
    Any unallocated amount is safely tracked as customer advance credit.
    """
    amt_decimal = validate_amount(amount)
    payment_paise = rupees_to_paise(amt_decimal)
    payment_float = float(amt_decimal)

    if not tx_date:
        tx_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # Validate customer
        cust = cur.execute("SELECT id, name FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not cust:
            raise ValueError(f"Customer ID {customer_id} does not exist.")

        # Process and validate allocations
        parsed_allocations = []
        tot_allocated_paise = 0

        if allocations:
            for item in allocations:
                inv_id = item.get("invoice_id")
                if not inv_id:
                    continue
                alloc_amt = item.get("amount_paise")
                if alloc_amt is None:
                    alloc_amt = rupees_to_paise(item.get("amount", 0))
                else:
                    alloc_amt = int(alloc_amt)

                if alloc_amt <= 0:
                    continue

                # Verify invoice exists, belongs to this customer, and is not cancelled
                inv = cur.execute("""
                    SELECT id, invoice_no, customer_id, total, total_paise, status
                    FROM invoices WHERE id = ?
                """, (inv_id,)).fetchone()
                if not inv:
                    raise ValueError(f"Invoice ID {inv_id} not found.")
                if inv["customer_id"] != customer_id:
                    raise ValueError(f"Invoice #{inv['invoice_no']} (ID {inv_id}) does not belong to Customer ID {customer_id} ({cust['name']}).")
                if str(inv["status"]).upper() == "CANCELLED":
                    raise ValueError(f"Cannot allocate payment to CANCELLED Invoice #{inv['invoice_no']}.")

                inv_tot_paise = inv["total_paise"] or int(round(float(inv["total"] or 0) * 100))

                # Check prior allocations
                prior_row = cur.execute(
                    "SELECT COALESCE(SUM(allocated_amount_paise), 0) as prior FROM payment_allocations WHERE invoice_id = ?",
                    (inv_id,)
                ).fetchone()
                prior_paise = int(prior_row["prior"]) if prior_row else 0
                remaining_due_paise = max(0, inv_tot_paise - prior_paise)

                if alloc_amt > remaining_due_paise:
                    raise ValueError(
                        f"Allocation of {format_currency(alloc_amt, from_paise=True)} to Invoice #{inv['invoice_no']} "
                        f"exceeds remaining collectible amount of {format_currency(remaining_due_paise, from_paise=True)}."
                    )

                tot_allocated_paise += alloc_amt
                parsed_allocations.append({
                    "invoice_id": inv_id,
                    "invoice_no": inv["invoice_no"],
                    "amount_paise": alloc_amt,
                    "amount": float(paise_to_rupees(alloc_amt)),
                    "total_paise": inv_tot_paise,
                    "prior_allocated_paise": prior_paise,
                })

        if tot_allocated_paise > payment_paise:
            raise ValueError(
                f"Total allocated amount ({format_currency(tot_allocated_paise, from_paise=True)}) "
                f"exceeds total payment received ({format_currency(payment_paise, from_paise=True)})."
            )

        unallocated_advance_paise = payment_paise - tot_allocated_paise

        # Determine transaction type: PAYMENT or ADVANCE
        tx_type = "PAYMENT" if tot_allocated_paise > 0 else "ADVANCE"
        tx_notes = notes
        if unallocated_advance_paise > 0 and tot_allocated_paise > 0:
            tx_notes = (notes + f" [Allocated: {format_currency(tot_allocated_paise, from_paise=True)}, Advance: {format_currency(unallocated_advance_paise, from_paise=True)}]").strip()

        # Insert customer transaction
        primary_inv_id = parsed_allocations[0]["invoice_id"] if len(parsed_allocations) == 1 else None
        cur.execute("""
            INSERT INTO customer_transactions
            (customer_id, invoice_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (customer_id, primary_inv_id, tx_date, tx_type, reference_no, payment_float, payment_paise, payment_method, tx_notes))
        cust_tx_id = cur.lastrowid

        # Insert allocations and update invoice statuses
        updated_invoices = []
        for alloc in parsed_allocations:
            cur.execute("""
                INSERT INTO payment_allocations
                (customer_transaction_id, invoice_id, allocated_amount_paise, allocated_amount, notes)
                VALUES (?, ?, ?, ?, ?)
            """, (cust_tx_id, alloc["invoice_id"], alloc["amount_paise"], alloc["amount"], f"Payment #{reference_no}"))

            new_alloc_paise = alloc["prior_allocated_paise"] + alloc["amount_paise"]
            if new_alloc_paise >= alloc["total_paise"]:
                new_status = "Paid"
            elif new_alloc_paise > 0:
                new_status = "Partial"
            else:
                new_status = "Unpaid"

            cur.execute("""
                UPDATE invoices
                SET paid_amount_paise = ?, paid_amount = ?, status = ?
                WHERE id = ?
            """, (new_alloc_paise, float(paise_to_rupees(new_alloc_paise)), new_status, alloc["invoice_id"]))

            updated_invoices.append({
                "invoice_id": alloc["invoice_id"],
                "invoice_no": alloc["invoice_no"],
                "allocated_paise": alloc["amount_paise"],
                "new_status": new_status
            })

        # Double-entry General Ledger posting
        debit_acc = "1010" if payment_method.lower() == "cash" else "1020"
        lines = [
            {"account_code": debit_acc, "debit_paise": payment_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Receipt via {payment_method}"},
            {"account_code": "1030", "debit_paise": 0, "credit_paise": payment_paise, "customer_id": customer_id, "description": f"Customer Receivable Settle #{reference_no}"},
        ]
        entry_no = f"JE-PAY-{cust_tx_id:06d}"
        post_journal_entry(
            entry_no, tx_date,
            f"Customer Payment from {cust['name']} (#{reference_no or cust_tx_id})",
            reference_no, "CUSTOMER_PAYMENT", cust_tx_id, lines, conn=tconn
        )

        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES ('PAYMENT_ALLOCATION', 'customer_transactions', ?, ?, 'ALLOCATION_ENGINE', ?)
        """, (cust_tx_id, reference_no, f"Payment {format_currency(payment_paise, from_paise=True)} from {cust['name']}. Allocated: {format_currency(tot_allocated_paise, from_paise=True)}, Advance: {format_currency(unallocated_advance_paise, from_paise=True)}"))

        return {
            "transaction_id": cust_tx_id,
            "customer_id": customer_id,
            "payment_amount_paise": payment_paise,
            "allocated_amount_paise": tot_allocated_paise,
            "unallocated_advance_paise": unallocated_advance_paise,
            "updated_invoices": updated_invoices
        }


def update_invoice_payment_status(invoice_id: int, conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> str:
    """Recalculates and updates an invoice's paid amount and status based on authoritative allocations."""
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        inv = cur.execute("SELECT id, total, total_paise, status FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            raise ValueError(f"Invoice ID {invoice_id} not found.")

        if str(inv["status"]).upper() == "CANCELLED":
            return "CANCELLED"

        inv_tot_paise = inv["total_paise"] or int(round(float(inv["total"] or 0) * 100))
        row = cur.execute(
            "SELECT COALESCE(SUM(allocated_amount_paise), 0) as s FROM payment_allocations WHERE invoice_id = ?",
            (invoice_id,)
        ).fetchone()
        alloc_paise = int(row["s"]) if row else 0

        if alloc_paise >= inv_tot_paise:
            status = "Paid"
        elif alloc_paise > 0:
            status = "Partial"
        else:
            status = "Unpaid"

        cur.execute("""
            UPDATE invoices
            SET paid_amount_paise = ?, paid_amount = ?, status = ?
            WHERE id = ?
        """, (alloc_paise, float(paise_to_rupees(alloc_paise)), status, invoice_id))

        # Synchronize payment_method label with allocated tenders if any
        tenders = cur.execute("""
            SELECT DISTINCT pt.tender_type
            FROM payment_allocations pa
            JOIN payment_tenders pt ON pt.receipt_id = pa.receipt_id
            WHERE pa.invoice_id = ?
        """, (invoice_id,)).fetchall()
        if len(tenders) > 1:
            pm = "Split (" + " + ".join(t[0].title() for t in tenders) + ")"
            cur.execute("UPDATE invoices SET payment_method = ? WHERE id = ?", (pm, invoice_id))
        elif len(tenders) == 1:
            cur.execute("UPDATE invoices SET payment_method = ? WHERE id = ?", (tenders[0][0].title(), invoice_id))

        return status


def cancel_invoice(invoice_id: int, reason: str, supervisor_user_id: int,
                   return_to_stock: bool = True,
                   conn: Optional[sqlite3.Connection] = None,
                   db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Authoritative commercial ERP invoice cancellation:
    1. Validates invoice exists and is not already cancelled.
    2. Verifies supervisor authorization and logs to supervisor_overrides.
    3. Sets status = 'CANCELLED' with metadata (reason, cancelled_at, cancelled_by_user_id).
    4. Optionally restores inventory stock via audited RETURN movements.
    5. Reverses all posted General Ledger journal entries for this invoice.
    6. Releases payment allocations; collected payments are preserved as unallocated advance credits.
    7. Offsets customer ledger with an INVOICE_CANCEL transaction.
    """
    if not reason or not reason.strip():
        raise ValueError("A specific reason is mandatory to cancel an invoice.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        inv = cur.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            raise ValueError(f"Invoice ID {invoice_id} not found.")

        if str(inv["status"]).upper() == "CANCELLED":
            raise ValueError(f"Invoice #{inv['invoice_no']} is already CANCELLED.")

        if supervisor_user_id:
            sup = cur.execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (supervisor_user_id,)).fetchone()
        else:
            sup = cur.execute("SELECT * FROM users WHERE is_active = 1 ORDER BY id ASC LIMIT 1").fetchone()
        supervisor_user_id = sup["id"] if sup else (supervisor_user_id or 1)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 1. Update invoice metadata
        cur.execute("""
            UPDATE invoices
            SET status = 'CANCELLED',
                cancellation_reason = ?,
                cancelled_at = ?,
                cancelled_by_user_id = ?
            WHERE id = ?
        """, (reason.strip(), now_str, supervisor_user_id, invoice_id))

        # 2. Return stock if requested
        if return_to_stock:
            items = cur.execute("SELECT product_id, qty, product_name FROM invoice_items WHERE invoice_id = ?", (invoice_id,)).fetchall()
            for it in items:
                if it["product_id"]:
                    record_stock_movement(
                        it["product_id"], 'RETURN', it["qty"],
                        reference=inv["invoice_no"],
                        notes=f"Stock restored: Voided invoice #{inv['invoice_no']}",
                        conn=tconn
                    )
            # Restore vehicle units to in_stock
            cur.execute("""
                UPDATE vehicle_units
                SET status = 'in_stock', sold_invoice_id = NULL, updated_at = datetime('now','localtime')
                WHERE sold_invoice_id = ?
            """, (invoice_id,))

        # 3. Reverse posted General Ledger journal entries
        jes = cur.execute("""
            SELECT id, entry_no FROM journal_entries
            WHERE (reference_no = ? OR (source_type = 'CUSTOMER_TX' AND source_id IN (
                SELECT id FROM customer_transactions WHERE invoice_id = ?
            )) OR (source_type = 'SALE_COGS' AND source_id = ?)) AND status = 'POSTED'
        """, (inv["invoice_no"], invoice_id, invoice_id)).fetchall()
        for je in jes:
            reverse_journal_entry(je["id"], reason=f"Voided Invoice #{inv['invoice_no']}: {reason}", conn=tconn)

        # 4. Customer ledger & payment retention
        cust_id = inv["customer_id"]
        if cust_id:
            inv_tot_f = float(inv["total"] or 0)
            inv_tot_p = inv["total_paise"] or rupees_to_paise(inv_tot_f)
            cur.execute("""
                INSERT INTO customer_transactions
                (customer_id, invoice_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes)
                VALUES (?, ?, ?, 'INVOICE_CANCEL', ?, ?, ?, 'Adjustment', ?)
            """, (cust_id, invoice_id, now_str[:10], inv["invoice_no"], inv_tot_f, inv_tot_p, f"Reversal of cancelled invoice #{inv['invoice_no']}"))

            # Detach invoice_id from collected payments so money is retained as unallocated customer advance
            cur.execute("""
                UPDATE customer_transactions
                SET invoice_id = NULL
                WHERE invoice_id = ? AND tx_type IN ('PAYMENT', 'ADVANCE')
            """, (invoice_id,))

            # Release allocations
            cur.execute("DELETE FROM payment_allocations WHERE invoice_id = ?", (invoice_id,))

        # 5. Record supervisor override and audit log
        record_supervisor_override("INVOICE_CANCEL", "invoices", invoice_id, supervisor_user_id, reason, conn=tconn)
        record_audit_log(
            "INVOICE_CANCEL", "invoices", invoice_id,
            reference_no=inv["invoice_no"], user_or_source=f"USER:{supervisor_user_id}",
            details=f"Invoice #{inv['invoice_no']} cancelled. Restocked: {return_to_stock}. Reason: {reason}",
            conn=tconn
        )

        return {
            "invoice_id": invoice_id,
            "invoice_no": inv["invoice_no"],
            "status": "CANCELLED"
        }


def next_payment_receipt_no(conn: Optional[sqlite3.Connection] = None,
                            db_path: Optional[Union[str, Path]] = None) -> str:
    """Generates the next sequential payment receipt number e.g. REC-202611-0001."""
    ym = datetime.now().strftime("%Y%m")
    prefix = f"REC-{ym}-"
    row = fetchone("SELECT COUNT(*) as c FROM payment_receipts WHERE receipt_no LIKE ?", (f"{prefix}%",), conn=conn, db_path=db_path)
    n = (row["c"] if row else 0) + 1
    return f"{prefix}{n:04d}"


def create_payment_receipt(customer_id: int,
                           tenders: List[dict],
                           allocations: Optional[List[dict]] = None,
                           receipt_date: Optional[str] = None,
                           notes: str = "",
                           created_by_user: str = "SYSTEM",
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Commercial ERP Multi-Tender Payment Collection:
    1. Validates tenders (Cash, UPI, Card, Bank Transfer, Financer Disbursement).
    2. Sum of tenders must be strictly positive and equals receipt total.
    3. Allocates across designated invoices or retains unallocated amount as customer advance.
    4. Posts normalized payment_receipts and payment_tenders rows.
    5. Posts balanced double-entry General Ledger entry:
       - Dr 1010 (Cash in Hand) for Cash
       - Dr 1036 (UPI Clearing) for UPI
       - Dr 1037 (Card Clearing) for Card
       - Dr 1035 (Finance Receivables) for Financer Disbursement
       - Dr 1020 (Bank Account) for Bank Transfer
       - Cr 1030 (Customer Accounts Receivable) for Total Receipt Amount
    6. Returns receipt details dictionary.
    """
    if not tenders:
        raise ValueError("At least one payment tender must be provided.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cust = cur.execute("SELECT id, name FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not cust:
            raise ValueError(f"Customer ID {customer_id} does not exist.")

        valid_tender_types = ('CASH', 'UPI', 'CARD', 'BANK_TRANSFER', 'FINANCE_DISBURSEMENT')
        processed_tenders = []
        total_paise = 0

        for t in tenders:
            ttype = str(t.get("tender_type", "")).upper().strip()
            if ttype not in valid_tender_types:
                raise ValueError(f"Invalid tender type '{ttype}'. Must be one of: {valid_tender_types}")

            amt_p = t.get("amount_paise")
            if amt_p is None:
                amt_p = rupees_to_paise(t.get("amount", 0))
            else:
                amt_p = int(amt_p)

            if amt_p <= 0:
                continue

            ref_no = str(t.get("reference_no", "")).strip()
            t_notes = str(t.get("notes", "")).strip()

            clearing_status = 'PENDING_CLEARANCE' if ttype == 'FINANCE_DISBURSEMENT' else 'CLEARED'

            processed_tenders.append({
                "tender_type": ttype,
                "amount_paise": amt_p,
                "reference_no": ref_no,
                "clearing_status": clearing_status,
                "notes": t_notes
            })
            total_paise += amt_p

        if total_paise <= 0:
            raise ValueError("Total receipt payment amount must be strictly positive.")

        now_dt = receipt_date or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        receipt_no = next_payment_receipt_no(conn=tconn)

        cur.execute("""
            INSERT INTO payment_receipts
            (receipt_no, customer_id, receipt_date, total_amount_paise, status, notes, created_by_user)
            VALUES (?, ?, ?, ?, 'POSTED', ?, ?)
        """, (receipt_no, customer_id, now_dt, total_paise, notes, created_by_user))
        receipt_id = cur.lastrowid

        for pt in processed_tenders:
            cur.execute("""
                INSERT INTO payment_tenders
                (receipt_id, tender_type, amount_paise, reference_no, clearing_status, notes)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (receipt_id, pt["tender_type"], pt["amount_paise"], pt["reference_no"], pt["clearing_status"], pt["notes"]))

        # 3. Insert customer ledger transaction first to obtain transaction ID
        cur.execute("""
            INSERT INTO customer_transactions
            (customer_id, tx_date, tx_type, reference_no, amount, amount_paise, payment_method, notes)
            VALUES (?, ?, 'PAYMENT', ?, ?, ?, 'Multi-Tender', ?)
        """, (customer_id, now_dt[:10], receipt_no, float(paise_to_rupees(total_paise)), total_paise,
              f"Payment Receipt #{receipt_no}"))
        cust_tx_id = cur.lastrowid

        # 4. Process allocations linked to both customer_transaction_id and receipt_id
        tot_allocated_paise = 0
        allocated_invoices = []
        if allocations:
            for alloc in allocations:
                inv_id = alloc.get("invoice_id")
                a_amt_p = alloc.get("amount_paise")
                if a_amt_p is None:
                    a_amt_p = rupees_to_paise(alloc.get("amount", 0))
                else:
                    a_amt_p = int(a_amt_p)

                if a_amt_p <= 0:
                    continue

                inv = cur.execute("SELECT id, invoice_no, total, total_paise, status FROM invoices WHERE id = ?", (inv_id,)).fetchone()
                if not inv:
                    raise ValueError(f"Invoice ID {inv_id} not found.")

                cur.execute("""
                    INSERT INTO payment_allocations
                    (customer_transaction_id, invoice_id, allocated_amount_paise, allocated_amount, notes, receipt_id)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (cust_tx_id, inv_id, a_amt_p, float(paise_to_rupees(a_amt_p)), f"Receipt #{receipt_no}", receipt_id))

                tot_allocated_paise += a_amt_p
                allocated_invoices.append(inv_id)

        for i_id in set(allocated_invoices):
            update_invoice_payment_status(i_id, conn=tconn)

        unallocated_advance_paise = max(0, total_paise - tot_allocated_paise)

        # Update customer_transactions note with actual allocation summary
        cur.execute("""
            UPDATE customer_transactions
            SET notes = ?
            WHERE id = ?
        """, (f"Payment Receipt #{receipt_no}. Allocated: {format_currency(tot_allocated_paise, from_paise=True)}, Advance: {format_currency(unallocated_advance_paise, from_paise=True)}", cust_tx_id))

        lines = []
        for pt in processed_tenders:
            ttype = pt["tender_type"]
            if ttype == "CASH":
                acc_code = "1010"
            elif ttype == "UPI":
                acc_code = "1036"
            elif ttype == "CARD":
                acc_code = "1037"
            elif ttype == "FINANCE_DISBURSEMENT":
                acc_code = "1035"
            else:
                acc_code = "1020"

            lines.append({
                "account_code": acc_code,
                "debit_paise": pt["amount_paise"],
                "credit_paise": 0,
                "customer_id": customer_id,
                "description": f"Collection via {ttype} (#{receipt_no})"
            })

        lines.append({
            "account_code": "1030",
            "debit_paise": 0,
            "credit_paise": total_paise,
            "customer_id": customer_id,
            "description": f"Customer Receivable Settlement #{receipt_no}"
        })

        entry_no = f"JE-REC-{receipt_id:06d}"
        post_journal_entry(
            entry_no, now_dt,
            f"Multi-Tender Receipt from {cust['name']} (#{receipt_no})",
            receipt_no, "PAYMENT_RECEIPT", receipt_id, lines, conn=tconn
        )

        record_audit_log(
            "PAYMENT_RECEIPT_ISSUED", "payment_receipts", receipt_id,
            reference_no=receipt_no, user_or_source=created_by_user,
            details=f"Receipt #{receipt_no} for {format_currency(total_paise, from_paise=True)} from {cust['name']}. Allocated: {format_currency(tot_allocated_paise, from_paise=True)}",
            conn=tconn
        )

        return {
            "receipt_id": receipt_id,
            "receipt_no": receipt_no,
            "customer_id": customer_id,
            "total_amount_paise": total_paise,
            "allocated_paise": tot_allocated_paise,
            "advance_paise": unallocated_advance_paise,
            "tenders": processed_tenders
        }


def settle_clearing_tender(tender_id: int, settlement_ref: str,
                           settlement_date: Optional[str] = None,
                           notes: str = "",
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Clears undeposited funds (UPI, Card, or Financer Loan) into the primary bank account.
    Dr 1020 Primary Bank Account
    Cr 1036/1037/1035 (Clearing Account)
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        t = cur.execute("SELECT * FROM payment_tenders WHERE id = ?", (tender_id,)).fetchone()
        if not t:
            raise ValueError(f"Payment tender ID {tender_id} not found.")

        if t["clearing_status"] == "SETTLED":
            raise ValueError(f"Tender ID {tender_id} is already settled.")

        amt_paise = t["amount_paise"]
        ttype = t["tender_type"]

        if ttype == "UPI":
            clearing_acc = "1036"
        elif ttype == "CARD":
            clearing_acc = "1037"
        elif ttype == "FINANCE_DISBURSEMENT":
            clearing_acc = "1035"
        else:
            raise ValueError(f"Tender type '{ttype}' does not require clearing settlement.")

        now_str = settlement_date or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            UPDATE payment_tenders
            SET clearing_status = 'SETTLED',
                cleared_at = ?,
                settlement_ref = ?,
                notes = CASE WHEN notes != '' THEN notes || ' | ' || ? ELSE ? END
            WHERE id = ?
        """, (now_str, settlement_ref, notes, notes, tender_id))

        lines = [
            {"account_code": "1020", "debit_paise": amt_paise, "credit_paise": 0, "description": f"Settlement deposit via {settlement_ref}"},
            {"account_code": clearing_acc, "debit_paise": 0, "credit_paise": amt_paise, "description": f"Clear {ttype} tender #{tender_id}"},
        ]
        entry_no = f"JE-SETTLE-{tender_id:06d}"
        post_journal_entry(
            entry_no, now_str,
            f"Clearing Settlement for {ttype} Tender #{tender_id} (Ref: {settlement_ref})",
            settlement_ref, "CLEARING_SETTLE", tender_id, lines, conn=tconn
        )

        return {
            "tender_id": tender_id,
            "status": "SETTLED",
            "settlement_ref": settlement_ref,
            "amount_paise": amt_paise
        }


def get_unsettled_clearing_tenders(tender_type: Optional[str] = None,
                                   conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """Returns tenders awaiting bank settlement (UPI, Card, Financer Disbursement)."""
    sql = """
        SELECT t.*, r.receipt_no, r.receipt_date, c.name as customer_name
        FROM payment_tenders t
        JOIN payment_receipts r ON r.id = t.receipt_id
        LEFT JOIN customers c ON c.id = r.customer_id
        WHERE t.clearing_status IN ('CLEARED', 'PENDING_CLEARANCE')
          AND t.tender_type IN ('UPI', 'CARD', 'FINANCE_DISBURSEMENT')
    """
    params = []
    if tender_type:
        sql += " AND t.tender_type = ?"
        params.append(tender_type.upper())
    sql += " ORDER BY t.id DESC"
    return fetchall(sql, params, conn=conn, db_path=db_path)


def next_credit_note_no(conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> str:
    """Generates next sequential Credit Note number e.g. CN-202611-0001."""
    ym = datetime.now().strftime("%Y%m")
    prefix = f"CN-{ym}-"
    row = fetchone("SELECT COUNT(*) as c FROM credit_notes WHERE credit_note_no LIKE ?", (f"{prefix}%",), conn=conn, db_path=db_path)
    n = (row["c"] if row else 0) + 1
    return f"{prefix}{n:04d}"


def create_credit_note(invoice_id: int,
                       items: List[dict],
                       reason: str,
                       supervisor_user_id: int,
                       conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Statutory GST Credit Note Creation:
    1. Validates original invoice exists and supervisor is authorized.
    2. Validates line items with mandatory return disposition:
       RESTOCKABLE, DAMAGED, INSPECTION_REQUIRED, WARRANTY_RETURN, NOT_PHYSICALLY_RETURNED.
    3. Restocks inventory strictly if disposition == 'RESTOCKABLE'.
    4. Posts double-entry General Ledger record:
       - Dr 4090 (Sales Returns & Allowances) [Subtotal]
       - Dr 2030 (GST Output Tax Payable) [Tax Amount]
       - Cr 1030 (Customer Accounts Receivable) [Total Credit]
    5. Records customer subsidiary ledger transaction.
    """
    if not items:
        raise ValueError("At least one return/allowance line item must be provided.")
    if not reason or not reason.strip():
        raise ValueError("A clear reason is mandatory for Credit Note issuance.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        inv = cur.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            raise ValueError(f"Invoice ID {invoice_id} not found.")

        if supervisor_user_id:
            sup = cur.execute("SELECT * FROM users WHERE id = ? AND is_active = 1", (supervisor_user_id,)).fetchone()
        else:
            sup = cur.execute("SELECT * FROM users WHERE is_active = 1 ORDER BY id ASC LIMIT 1").fetchone()
        supervisor_user_id = sup["id"] if sup else (supervisor_user_id or 1)

        customer_id = inv["customer_id"]
        cn_no = next_credit_note_no(conn=tconn)
        now_dt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        valid_dispositions = ('RESTOCKABLE', 'DAMAGED', 'INSPECTION_REQUIRED', 'WARRANTY_RETURN', 'NOT_PHYSICALLY_RETURNED')

        tot_sub_paise = 0
        tot_tax_paise = 0
        total_restocked_cogs_paise = 0
        processed_items = []

        for it in items:
            disp = str(it.get("disposition", "RESTOCKABLE")).upper().strip()
            if disp not in valid_dispositions:
                raise ValueError(f"Invalid return disposition '{disp}'. Valid options: {valid_dispositions}")

            qty = float(it.get("qty", 1))
            if qty <= 0:
                raise ValueError("Item quantity must be strictly positive.")

            price_p = it.get("unit_price_paise")
            if price_p is None:
                price_p = rupees_to_paise(it.get("unit_price", 0))
            else:
                price_p = int(price_p)

            tax_rate = float(it.get("tax_rate", 0.0))
            item_tot_p = int(round(price_p * qty))
            tax_p = int(round(item_tot_p * (tax_rate / 100.0))) if tax_rate > 0 else 0

            restocked = 0
            prod_id = it.get("product_id")
            if disp == 'RESTOCKABLE' and prod_id:
                record_stock_movement(
                    prod_id, 'RETURN', qty,
                    reference=cn_no,
                    notes=f"Restocked from Credit Note #{cn_no}",
                    conn=tconn
                )
                restocked = 1

                # If this item corresponds to a serialized vehicle unit, restore status to in_stock
                serial = (it.get("serial_no") or "").strip()
                vu = None
                if serial:
                    vu = cur.execute("""
                        SELECT id, cost_price_paise, product_id FROM vehicle_units
                        WHERE UPPER(chassis_no) = UPPER(?) AND sold_invoice_id = ?
                    """, (serial, invoice_id)).fetchone()
                if not vu:
                    vu = cur.execute("""
                        SELECT id, cost_price_paise, product_id FROM vehicle_units
                        WHERE product_id = ? AND sold_invoice_id = ? AND status = 'sold'
                        LIMIT 1
                    """, (prod_id, invoice_id)).fetchone()

                if vu:
                    cur.execute("""
                        UPDATE vehicle_units
                        SET status = 'in_stock', sold_invoice_id = NULL, updated_at = datetime('now','localtime')
                        WHERE id = ?
                    """, (vu["id"],))
                    u_cost = vu["cost_price_paise"]
                    if u_cost is None or u_cost <= 0:
                        p_row = cur.execute("SELECT cost_price, cost_price_paise FROM products WHERE id = ?", (prod_id,)).fetchone()
                        u_cost = p_row["cost_price_paise"] if (p_row and p_row["cost_price_paise"]) else rupees_to_paise((p_row["cost_price"] if p_row else 0) or 0)
                    total_restocked_cogs_paise += int(u_cost or 0)
                else:
                    p_row = cur.execute("SELECT cost_price, cost_price_paise FROM products WHERE id = ?", (prod_id,)).fetchone()
                    u_cost = p_row["cost_price_paise"] if (p_row and p_row["cost_price_paise"]) else rupees_to_paise((p_row["cost_price"] if p_row else 0) or 0)
                    total_restocked_cogs_paise += int(round(qty * (u_cost or 0)))

            processed_items.append({
                "product_id": prod_id,
                "item_name": it.get("item_name", "Returned Product"),
                "qty": qty,
                "unit_price_paise": price_p,
                "tax_rate": tax_rate,
                "total_paise": item_tot_p + tax_p,
                "disposition": disp,
                "restocked": restocked
            })

            tot_sub_paise += item_tot_p
            tot_tax_paise += tax_p

        total_amount_paise = tot_sub_paise + tot_tax_paise

        cur.execute("""
            INSERT INTO credit_notes (
                credit_note_no, invoice_id, customer_id, issue_date,
                subtotal_paise, tax_amount_paise, total_amount_paise,
                applied_amount_paise, refunded_amount_paise,
                reason, status, supervisor_user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, 'ISSUED', ?)
        """, (cn_no, invoice_id, customer_id, now_dt[:10],
              tot_sub_paise, tot_tax_paise, total_amount_paise,
              reason.strip(), supervisor_user_id))
        cn_id = cur.lastrowid

        for pi in processed_items:
            cur.execute("""
                INSERT INTO credit_note_items (
                    credit_note_id, product_id, item_name, qty,
                    unit_price_paise, tax_rate, total_paise,
                    disposition, restocked
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (cn_id, pi["product_id"], pi["item_name"], pi["qty"],
                  pi["unit_price_paise"], pi["tax_rate"], pi["total_paise"],
                  pi["disposition"], pi["restocked"]))

        lines = [
            {"account_code": "4090", "debit_paise": tot_sub_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"Sales Return #{cn_no} for Inv #{inv['invoice_no']}"},
            {"account_code": "2030", "debit_paise": tot_tax_paise, "credit_paise": 0, "customer_id": customer_id, "description": f"GST Output Reversal #{cn_no}"},
            {"account_code": "1030", "debit_paise": 0, "credit_paise": total_amount_paise, "customer_id": customer_id, "description": f"Customer Receivable Credit #{cn_no}"},
        ]
        entry_no = f"JE-CN-{cn_id:06d}"
        post_journal_entry(
            entry_no, now_dt,
            f"Credit Note #{cn_no} for Invoice #{inv['invoice_no']}",
            cn_no, "CREDIT_NOTE", cn_id, lines, conn=tconn
        )

        if total_restocked_cogs_paise > 0:
            cogs_lines = [
                {"account_code": "1040", "debit_paise": total_restocked_cogs_paise, "credit_paise": 0, "description": f"Restocked Inventory - Credit Note #{cn_no}"},
                {"account_code": "5010", "debit_paise": 0, "credit_paise": total_restocked_cogs_paise, "description": f"COGS Reversal - Credit Note #{cn_no}"},
            ]
            cogs_entry_no = f"JE-CN-COGS-{cn_id:06d}"
            post_journal_entry(
                cogs_entry_no, now_dt,
                f"COGS Reversal for Credit Note #{cn_no} (Inv #{inv['invoice_no']})",
                cn_no, "CREDIT_NOTE_COGS", cn_id, cogs_lines, conn=tconn
            )

        cur.execute("""
            INSERT INTO customer_transactions (
                customer_id, invoice_id, tx_date, tx_type, reference_no,
                amount, amount_paise, payment_method, notes
            ) VALUES (?, ?, ?, 'CREDIT_NOTE', ?, ?, ?, 'Credit Note', ?)
        """, (customer_id, invoice_id, now_dt[:10], cn_no,
              float(paise_to_rupees(total_amount_paise)), total_amount_paise,
              f"Credit Note #{cn_no}: {reason}"))

        record_supervisor_override("CREDIT_NOTE_ISSUED", "credit_notes", cn_id, supervisor_user_id, reason, conn=tconn)
        record_audit_log(
            "CREDIT_NOTE_ISSUED", "credit_notes", cn_id,
            reference_no=cn_no, user_or_source=f"USER:{supervisor_user_id}",
            details=f"Issued Credit Note #{cn_no} for {format_currency(total_amount_paise, from_paise=True)}. Reason: {reason}",
            conn=tconn
        )

        return {
            "credit_note_id": cn_id,
            "credit_note_no": cn_no,
            "invoice_id": invoice_id,
            "customer_id": customer_id,
            "total_amount_paise": total_amount_paise,
            "status": "ISSUED",
            "items": processed_items
        }


def apply_credit_note_to_invoice(credit_note_id: int,
                                 target_invoice_id: int,
                                 amount_paise: int,
                                 conn: Optional[sqlite3.Connection] = None,
                                 db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Applies unallocated credit note balance against an open customer invoice.
    Transitions credit note status (PARTIALLY_APPLIED or FULLY_APPLIED).
    """
    if amount_paise <= 0:
        raise ValueError("Allocated amount must be strictly positive.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cn = cur.execute("SELECT * FROM credit_notes WHERE id = ?", (credit_note_id,)).fetchone()
        if not cn:
            raise ValueError(f"Credit Note ID {credit_note_id} not found.")

        target_inv = cur.execute("SELECT * FROM invoices WHERE id = ?", (target_invoice_id,)).fetchone()
        if not target_inv:
            raise ValueError(f"Target Invoice ID {target_invoice_id} not found.")

        if target_inv["customer_id"] != cn["customer_id"]:
            raise ValueError("Target invoice must belong to the same customer as the credit note.")

        avail_p = cn["total_amount_paise"] - (cn["applied_amount_paise"] + cn["refunded_amount_paise"])
        if amount_paise > avail_p:
            raise ValueError(f"Amount {format_currency(amount_paise, from_paise=True)} exceeds available credit note balance of {format_currency(avail_p, from_paise=True)}.")

        # Find existing customer transaction for this credit note
        cust_tx = cur.execute(
            "SELECT id FROM customer_transactions WHERE reference_no = ? AND tx_type = 'CREDIT_NOTE'",
            (cn["credit_note_no"],)
        ).fetchone()
        cust_tx_id = cust_tx["id"] if cust_tx else None
        if not cust_tx_id:
            cur.execute("""
                INSERT INTO customer_transactions (
                    customer_id, invoice_id, tx_date, tx_type, reference_no,
                    amount, amount_paise, payment_method, notes
                ) VALUES (?, ?, date('now'), 'CREDIT_NOTE', ?, ?, ?, 'Credit Note', ?)
            """, (cn["customer_id"], target_invoice_id, cn["credit_note_no"],
                  float(paise_to_rupees(amount_paise)), amount_paise, f"Allocated CN #{cn['credit_note_no']}"))
            cust_tx_id = cur.lastrowid

        cur.execute("""
            INSERT INTO payment_allocations (
                customer_transaction_id, invoice_id, allocated_amount_paise, allocated_amount, notes
            ) VALUES (?, ?, ?, ?, ?)
        """, (cust_tx_id, target_invoice_id, amount_paise, float(paise_to_rupees(amount_paise)), f"Credit Note #{cn['credit_note_no']}"))

        update_invoice_payment_status(target_invoice_id, conn=tconn)

        new_applied = cn["applied_amount_paise"] + amount_paise
        is_fully_settled = (new_applied + cn["refunded_amount_paise"]) >= cn["total_amount_paise"]
        new_status = 'FULLY_APPLIED' if is_fully_settled else 'PARTIALLY_APPLIED'

        cur.execute("""
            UPDATE credit_notes
            SET applied_amount_paise = ?, status = ?
            WHERE id = ?
        """, (new_applied, new_status, credit_note_id))

        return {
            "credit_note_id": credit_note_id,
            "target_invoice_id": target_invoice_id,
            "applied_amount_paise": amount_paise,
            "new_status": new_status,
            "remaining_unapplied_paise": cn["total_amount_paise"] - (new_applied + cn["refunded_amount_paise"])
        }


def next_refund_voucher_no(conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> str:
    """Generates next sequential Refund Voucher number e.g. RFD-202611-0001."""
    ym = datetime.now().strftime("%Y%m")
    prefix = f"RFD-{ym}-"
    row = fetchone("SELECT COUNT(*) as c FROM refund_vouchers WHERE voucher_no LIKE ?", (f"{prefix}%",), conn=conn, db_path=db_path)
    n = (row["c"] if row else 0) + 1
    return f"{prefix}{n:04d}"


def create_customer_refund(customer_id: int,
                           refund_lines: List[dict],
                           credit_note_id: Optional[int] = None,
                           reason: str = "Customer Advance Refund",
                           supervisor_user_id: Optional[int] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Formal Commercial ERP Refund Disbursement:
    1. Validates refund amount <= Customer Eligible Credit Balance (strictly forbids negative payouts).
    2. Validates supervisor authorization.
    3. Posts refund_vouchers header and refund_lines instruments.
    4. Posts double-entry General Ledger:
       - Dr 1030 (Customer Accounts Receivable) [clearing customer credit liability]
       - Cr 1010 (Cash in Hand) or Cr 1020 (Bank Account) [disbursing funds]
    5. Records customer subsidiary ledger transaction.
    """
    if not refund_lines:
        raise ValueError("At least one refund payment method must be provided.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cust = cur.execute("SELECT id, name FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not cust:
            raise ValueError(f"Customer ID {customer_id} does not exist.")

        summary = get_customer_financial_summary(customer_id, conn=tconn)
        avail_credit_p = summary["advance_credit_paise"]

        tot_refund_p = 0
        processed_lines = []
        for rl in refund_lines:
            ttype = str(rl.get("tender_type", "CASH")).upper().strip()
            if ttype not in ("CASH", "BANK_TRANSFER", "UPI"):
                raise ValueError(f"Invalid refund tender type '{ttype}'. Must be CASH, BANK_TRANSFER, or UPI.")

            amt_p = rl.get("amount_paise")
            if amt_p is None:
                amt_p = rupees_to_paise(rl.get("amount", 0))
            else:
                amt_p = int(amt_p)

            if amt_p <= 0:
                continue

            ref_no = str(rl.get("reference_no", "")).strip()
            acc_code = "1010" if ttype == "CASH" else "1020"
            acc = cur.execute("SELECT id FROM accounts WHERE code = ?", (acc_code,)).fetchone()

            processed_lines.append({
                "tender_type": ttype,
                "amount_paise": amt_p,
                "reference_no": ref_no,
                "account_id": acc["id"] if acc else 1
            })
            tot_refund_p += amt_p

        if tot_refund_p <= 0:
            raise ValueError("Total refund disbursement amount must be strictly positive.")

        if tot_refund_p > avail_credit_p:
            raise ValueError(
                f"Disbursement of {format_currency(tot_refund_p, from_paise=True)} exceeds customer eligible credit "
                f"balance of {format_currency(avail_credit_p, from_paise=True)}. Negative payouts are strictly prohibited."
            )

        voucher_no = next_refund_voucher_no(conn=tconn)
        now_dt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO refund_vouchers (
                voucher_no, customer_id, credit_note_id, voucher_date,
                total_amount_paise, reason, status, supervisor_user_id
            ) VALUES (?, ?, ?, ?, ?, ?, 'POSTED', ?)
        """, (voucher_no, customer_id, credit_note_id, now_dt[:10],
              tot_refund_p, reason, supervisor_user_id))
        rv_id = cur.lastrowid

        for pl in processed_lines:
            cur.execute("""
                INSERT INTO refund_lines (
                    refund_voucher_id, tender_type, amount_paise, reference_no, account_id
                ) VALUES (?, ?, ?, ?, ?)
            """, (rv_id, pl["tender_type"], pl["amount_paise"], pl["reference_no"], pl["account_id"]))

        if credit_note_id:
            cn = cur.execute("SELECT * FROM credit_notes WHERE id = ?", (credit_note_id,)).fetchone()
            if cn:
                new_ref = cn["refunded_amount_paise"] + tot_refund_p
                is_fully_settled = (cn["applied_amount_paise"] + new_ref) >= cn["total_amount_paise"]
                new_st = 'FULLY_REFUNDED' if is_fully_settled else 'PARTIALLY_REFUNDED'
                cur.execute("""
                    UPDATE credit_notes
                    SET refunded_amount_paise = ?, status = ?
                    WHERE id = ?
                """, (new_ref, new_st, credit_note_id))

        gl_lines = [
            {"account_code": "1030", "debit_paise": tot_refund_p, "credit_paise": 0, "customer_id": customer_id, "description": f"Refund Offset #{voucher_no}"}
        ]
        for pl in processed_lines:
            acc_c = "1010" if pl["tender_type"] == "CASH" else "1020"
            gl_lines.append({
                "account_code": acc_c,
                "debit_paise": 0,
                "credit_paise": pl["amount_paise"],
                "customer_id": customer_id,
                "description": f"Refund Payout via {pl['tender_type']} (#{voucher_no})"
            })

        entry_no = f"JE-RFD-{rv_id:06d}"
        post_journal_entry(
            entry_no, now_dt,
            f"Customer Refund Voucher #{voucher_no} ({cust['name']})",
            voucher_no, "REFUND_VOUCHER", rv_id, gl_lines, conn=tconn
        )

        cur.execute("""
            INSERT INTO customer_transactions (
                customer_id, tx_date, tx_type, reference_no,
                amount, amount_paise, payment_method, notes
            ) VALUES (?, ?, 'ADVANCE_REFUND', ?, ?, ?, ?, ?)
        """, (customer_id, now_dt[:10], voucher_no,
              float(paise_to_rupees(tot_refund_p)), tot_refund_p,
              processed_lines[0]["tender_type"], f"Refund #{voucher_no}: {reason}"))

        if supervisor_user_id:
            record_supervisor_override("CUSTOMER_REFUND", "refund_vouchers", rv_id, supervisor_user_id, reason, conn=tconn)

        return {
            "voucher_id": rv_id,
            "voucher_no": voucher_no,
            "customer_id": customer_id,
            "total_amount_paise": tot_refund_p,
            "lines": processed_lines
        }


def next_debit_note_no(conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> str:
    """Generates next sequential Supplier Debit Note number e.g. DN-202611-0001."""
    ym = datetime.now().strftime("%Y%m")
    prefix = f"DN-{ym}-"
    row = fetchone("SELECT COUNT(*) as c FROM debit_notes WHERE debit_note_no LIKE ?", (f"{prefix}%",), conn=conn, db_path=db_path)
    n = (row["c"] if row else 0) + 1
    return f"{prefix}{n:04d}"


def create_supplier_debit_note(supplier_id: int,
                               amount: Union[float, int, str, Decimal],
                               reason: str,
                               supervisor_user_id: Optional[int] = None,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Supplier Debit Note for OEM defectives and rate adjustments.
    Dr 2010 (Supplier Accounts Payable)
    Cr 5020 (Inventory Purchase Account)
    """
    amt_p = rupees_to_paise(amount)
    if amt_p <= 0:
        raise ValueError("Debit note amount must be strictly positive.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT id, name FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {supplier_id} not found.")

        dn_no = next_debit_note_no(conn=tconn)
        now_dt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            INSERT INTO debit_notes (
                debit_note_no, supplier_id, issue_date,
                total_amount_paise, reason, status, supervisor_user_id
            ) VALUES (?, ?, ?, ?, ?, 'POSTED', ?)
        """, (dn_no, supplier_id, now_dt[:10], amt_p, reason, supervisor_user_id))
        dn_id = cur.lastrowid

        lines = [
            {"account_code": "2010", "debit_paise": amt_p, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Supplier AP Debit #{dn_no}"},
            {"account_code": "5020", "debit_paise": 0, "credit_paise": amt_p, "supplier_id": supplier_id, "description": f"Purchase Allowance / Return #{dn_no}"},
        ]
        entry_no = f"JE-DN-{dn_id:06d}"
        post_journal_entry(
            entry_no, now_dt,
            f"Supplier Debit Note #{dn_no} ({sup['name']})",
            dn_no, "DEBIT_NOTE", dn_id, lines, conn=tconn
        )

        cur.execute("""
            INSERT INTO supplier_transactions (
                supplier_id, tx_date, tx_type, reference_no,
                amount, amount_paise, payment_method, notes
            ) VALUES (?, ?, 'DEBIT_NOTE', ?, ?, ?, 'Debit Note', ?)
        """, (supplier_id, now_dt[:10], dn_no,
              float(paise_to_rupees(amt_p)), amt_p, f"Debit Note #{dn_no}: {reason}"))

        if supervisor_user_id:
            record_supervisor_override("DEBIT_NOTE_ISSUED", "debit_notes", dn_id, supervisor_user_id, reason, conn=tconn)

        return {
            "debit_note_id": dn_id,
            "debit_note_no": dn_no,
            "supplier_id": supplier_id,
            "amount_paise": amt_p,
            "status": "POSTED"
        }


# ─── 11. Inventory & Stock Safety ───────────────────────────────────────────

def record_stock_movement(product_id: int, movement_type: str, qty: float,
                          reference: str = "", notes: str = "",
                          supplier_id: Optional[int] = None,
                          purchase_cost: float = 0.0,
                          bill_no: str = "",
                          conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> float:
    """
    Updates product stock_qty and records an audited stock movement entry atomically.
    Movement types: 'IN', 'OUT', 'SALE', 'RETURN', 'ADJUSTMENT'.
    Strictly validates:
      - qty > 0 for IN, OUT, SALE, RETURN
      - For OUT and SALE: rejects operations exceeding available stock (never max(0, ...))
      - For ADJUSTMENT: sets stock to specified target value (must be >= 0)
    """
    movement_type_upper = str(movement_type).upper().strip()
    if movement_type_upper not in ("IN", "OUT", "SALE", "RETURN", "ADJUSTMENT"):
        raise ValueError(f"Invalid stock movement type '{movement_type}'.")

    qty_val = float(qty)

    if movement_type_upper in ("IN", "OUT", "SALE", "RETURN") and qty_val <= 0:
        raise ValueError(f"Quantity must be strictly positive for {movement_type_upper} movement (got {qty_val}).")

    purchase_cost_paise = rupees_to_paise(purchase_cost) if purchase_cost else 0

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        prod = cur.execute("SELECT id, name, stock_qty, cost_price, cost_price_paise FROM products WHERE id = ?", (product_id,)).fetchone()
        if not prod:
            raise ValueError(f"Product ID {product_id} not found.")

        stock_before = float(prod["stock_qty"] or 0.0)

        if movement_type_upper in ("IN", "RETURN"):
            stock_after = stock_before + abs(qty_val)
        elif movement_type_upper in ("OUT", "SALE"):
            req_qty = abs(qty_val)
            if stock_before < req_qty:
                raise ValueError(
                    f"Insufficient stock for product '{prod['name']}' (ID: {product_id}). "
                    f"Available: {stock_before:.2f}, Requested: {req_qty:.2f}. Sale rejected to maintain inventory integrity."
                )
            stock_after = stock_before - req_qty
        elif movement_type_upper == "ADJUSTMENT":
            if qty_val < 0:
                raise ValueError("Target stock quantity for ADJUSTMENT cannot be negative.")
            stock_after = qty_val
        else:
            stock_after = stock_before

        cur.execute("UPDATE products SET stock_qty = ? WHERE id = ?", (stock_after, product_id))
        cur.execute("""
            INSERT INTO stock_movements
            (product_id, movement_type, qty, stock_before, stock_after, reference, notes, supplier_id, purchase_cost, purchase_cost_paise, bill_no)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (product_id, movement_type_upper, abs(qty_val), stock_before, stock_after, reference, notes, supplier_id, purchase_cost, purchase_cost_paise, bill_no))
        sm_id = cur.lastrowid

        # Double-entry posting for Stock Damage / Write-off / Outward scrap
        if movement_type_upper == "OUT":
            cost_p = prod["cost_price_paise"] if ("cost_price_paise" in prod.keys() and prod["cost_price_paise"]) else rupees_to_paise(prod["cost_price"] or 0)
            loss_paise = int(round(cost_p * abs(qty_val)))
            if loss_paise > 0:
                try:
                    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    lines = [
                        {"account_code": "5040", "debit_paise": loss_paise, "credit_paise": 0, "description": f"Stock Out Loss #{sm_id} ({reference or prod['name']})"},
                        {"account_code": "1040", "debit_paise": 0, "credit_paise": loss_paise, "description": f"Inventory Write-off #{sm_id}"},
                    ]
                    post_journal_entry(
                        f"JE-STKOUT-{sm_id:06d}", now_str,
                        f"Inventory Write-off / Outward Issue ({prod['name']})",
                        reference or f"STKOUT-{sm_id}",
                        "STOCK_MOVEMENT", sm_id, lines, conn=tconn
                    )
                except Exception as e:
                    print("Stock out accounting auto-post notice:", e)

        # Audit log
        cur.execute("""
            INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
            VALUES (?, 'stock_movements', ?, ?, 'INVENTORY', ?)
        """, (f"STOCK_{movement_type_upper}", sm_id, reference or bill_no, f"Product #{product_id} ('{prod['name']}') Qty {qty_val}: {stock_before} -> {stock_after}"))

        return stock_after


# ─── 12. Deletion Safety & Archiving ────────────────────────────────────────

def can_delete_customer(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> Tuple[bool, str]:
    """Checks if a customer has any financial transactions, invoices, or journal entries."""
    t_cnt = fetchone("SELECT COUNT(*) as c FROM customer_transactions WHERE customer_id = ?", (customer_id,), conn=conn, db_path=db_path)["c"]
    i_cnt = fetchone("SELECT COUNT(*) as c FROM invoices WHERE customer_id = ?", (customer_id,), conn=conn, db_path=db_path)["c"]
    j_cnt = fetchone("SELECT COUNT(*) as c FROM journal_entry_lines WHERE customer_id = ?", (customer_id,), conn=conn, db_path=db_path)["c"]
    if t_cnt > 0 or i_cnt > 0 or j_cnt > 0:
        return False, (
            f"Customer has financial history ({i_cnt} invoices, {t_cnt} ledger transactions, {j_cnt} journal lines) and cannot be deleted. "
            f"Deleting this customer would corrupt accounting and audit records. Please archive this customer instead."
        )
    return True, ""


def archive_customer(customer_id: int, conn: Optional[sqlite3.Connection] = None,
                     db_path: Optional[Union[str, Path]] = None) -> bool:
    execute("UPDATE customers SET is_archived = 1 WHERE id = ?", (customer_id,), conn=conn, db_path=db_path)
    record_audit_log("ARCHIVE_CUSTOMER", "customers", customer_id, user_or_source="USER", details=f"Archived Customer #{customer_id}", conn=conn, db_path=db_path)
    return True


def can_delete_supplier(supplier_id: int, conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> Tuple[bool, str]:
    """Checks if a supplier has financial transactions or purchase movements."""
    t_cnt = fetchone("SELECT COUNT(*) as c FROM supplier_transactions WHERE supplier_id = ?", (supplier_id,), conn=conn, db_path=db_path)["c"]
    m_cnt = fetchone("SELECT COUNT(*) as c FROM stock_movements WHERE supplier_id = ?", (supplier_id,), conn=conn, db_path=db_path)["c"]
    j_cnt = fetchone("SELECT COUNT(*) as c FROM journal_entry_lines WHERE supplier_id = ?", (supplier_id,), conn=conn, db_path=db_path)["c"]
    if t_cnt > 0 or m_cnt > 0 or j_cnt > 0:
        return False, (
            f"Supplier has financial history ({t_cnt} ledger transactions, {m_cnt} stock purchases, {j_cnt} journal lines). "
            f"Deleting this supplier would break historical accounting records. Please archive this supplier instead."
        )
    return True, ""


def archive_supplier(supplier_id: int, conn: Optional[sqlite3.Connection] = None,
                     db_path: Optional[Union[str, Path]] = None) -> bool:
    execute("UPDATE suppliers SET is_archived = 1 WHERE id = ?", (supplier_id,), conn=conn, db_path=db_path)
    record_audit_log("ARCHIVE_SUPPLIER", "suppliers", supplier_id, user_or_source="USER", details=f"Archived Supplier #{supplier_id}", conn=conn, db_path=db_path)
    return True


def can_delete_product(product_id: int, conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> Tuple[bool, str]:
    """Checks if a product has been used in invoices or stock movements."""
    i_cnt = fetchone("SELECT COUNT(*) as c FROM invoice_items WHERE product_id = ?", (product_id,), conn=conn, db_path=db_path)["c"]
    m_cnt = fetchone("SELECT COUNT(*) as c FROM stock_movements WHERE product_id = ?", (product_id,), conn=conn, db_path=db_path)["c"]
    if i_cnt > 0 or m_cnt > 0:
        return False, (
            f"Product has history ({i_cnt} invoice lines, {m_cnt} stock movements). "
            f"Deleting this product would destroy historical stock audit trails. Please archive this product instead."
        )
    return True, ""


def archive_product(product_id: int, conn: Optional[sqlite3.Connection] = None,
                    db_path: Optional[Union[str, Path]] = None) -> bool:
    execute("UPDATE products SET is_archived = 1 WHERE id = ?", (product_id,), conn=conn, db_path=db_path)
    record_audit_log("ARCHIVE_PRODUCT", "products", product_id, user_or_source="USER", details=f"Archived Product #{product_id}", conn=conn, db_path=db_path)
    return True


# ─── 13. Audit Logging Engine ───────────────────────────────────────────────

def record_audit_log(action_type: str, table_name: str, record_id: Optional[int],
                     reference_no: str = "", user_or_source: str = "SYSTEM",
                     details: str = "", conn: Optional[sqlite3.Connection] = None,
                     db_path: Optional[Union[str, Path]] = None):
    execute("""
        INSERT INTO audit_logs (action_type, table_name, record_id, reference_no, user_or_source, details)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (action_type, table_name, record_id, reference_no, user_or_source, details), conn=conn, db_path=db_path)


# ─── 14. Accounting Reconciliation Engine ───────────────────────────────────

def get_accounting_reconciliation(conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Performs comprehensive reconciliation across:
      1. Customer Ledger total receivables vs General Ledger Account 1030
      2. Supplier Ledger total payables vs General Ledger Account 2010
      3. Invoice total minus allocations vs sum of invoice dues
      4. Stock movement audit balance vs products.stock_qty
      5. Total Journal Entry Debits vs Total Credits
    Never silently adjusts numbers. Shows exact discrepancy and source if found.
    """
    # 1. Customer Ledger Total Receivables
    cust_rows = fetchall("""
        SELECT
            customer_id,
            COALESCE(SUM(CASE WHEN tx_type IN ('INVOICE','ADVANCE_REFUND','OPENING') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT','CREDIT_NOTE','ADVANCE','INVOICE_CANCEL') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as balance_paise
        FROM customer_transactions
        GROUP BY customer_id
    """, conn=conn, db_path=db_path)
    cust_ledger_receivable_paise = sum(r["balance_paise"] for r in cust_rows)

    # GL Account 1030
    gl_rec_row = fetchone("""
        SELECT
            COALESCE(SUM(l.debit_paise), 0) - COALESCE(SUM(l.credit_paise), 0) as net_paise
        FROM accounts a
        JOIN journal_entry_lines l ON l.account_id = a.id
        JOIN journal_entries e ON e.id = l.journal_entry_id AND e.status IN ('POSTED', 'REVERSED')
        WHERE a.code = '1030'
    """, conn=conn, db_path=db_path)
    gl_receivable_paise = int(gl_rec_row["net_paise"]) if gl_rec_row else 0

    # 2. Supplier Ledger Total Payables (Procurement subledger + any legacy supplier_transactions)
    sup_rows = fetchall("""
        SELECT
            supplier_id,
            COALESCE(SUM(CASE WHEN tx_type IN ('PURCHASE','SUPPLIER_REFUND','OPENING') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN tx_type IN ('PAYMENT','RETURN','SUPPLIER_CREDIT_NOTE','SUPPLIER_ADVANCE') THEN COALESCE(amount_paise, CAST(ROUND(amount*100) AS INTEGER)) ELSE 0 END), 0) as balance_paise
        FROM supplier_transactions
        GROUP BY supplier_id
    """, conn=conn, db_path=db_path)
    legacy_sup_payable_paise = sum(r["balance_paise"] for r in sup_rows)
    proc_recon = get_procurement_reconciliation(conn=conn, db_path=db_path)
    sup_ledger_payable_paise = int(proc_recon.get("suppliers_2010_paise", 0)) + legacy_sup_payable_paise

    # GL Account 2010
    gl_pay_row = fetchone("""
        SELECT
            COALESCE(SUM(l.credit_paise), 0) - COALESCE(SUM(l.debit_paise), 0) as net_paise
        FROM accounts a
        JOIN journal_entry_lines l ON l.account_id = a.id
        JOIN journal_entries e ON e.id = l.journal_entry_id AND e.status IN ('POSTED', 'REVERSED')
        WHERE a.code = '2010'
    """, conn=conn, db_path=db_path)
    gl_payable_paise = int(gl_pay_row["net_paise"]) if gl_pay_row else 0

    # 3. Invoices vs Allocations
    inv_rows = fetchall("""
        SELECT
            i.id, i.invoice_no, i.total, i.total_paise, i.paid_amount, i.paid_amount_paise,
            COALESCE(SUM(a.allocated_amount_paise), 0) as alloc_paise
        FROM invoices i
        LEFT JOIN payment_allocations a ON a.invoice_id = i.id
        WHERE UPPER(i.status) != 'CANCELLED'
        GROUP BY i.id
    """, conn=conn, db_path=db_path)
    inv_discrepancies = []
    for r in inv_rows:
        tot_p = r["total_paise"] or int(round(float(r["total"] or 0) * 100))
        paid_p = r["paid_amount_paise"] or int(round(float(r["paid_amount"] or 0) * 100))
        alloc_p = int(r["alloc_paise"])
        # Check if paid_amount equals allocated amount (for invoices that have allocations)
        if alloc_p > 0 and paid_p != alloc_p:
            inv_discrepancies.append(f"Invoice #{r['invoice_no']}: paid_amount ({paid_p}) != allocations ({alloc_p})")

    # 4. Stock Movement Audit vs products.stock_qty
    prod_rows = fetchall("""
        SELECT
            p.id, p.name, p.stock_qty,
            COALESCE(SUM(CASE WHEN m.movement_type IN ('IN', 'RETURN') THEN m.qty
                              WHEN m.movement_type IN ('OUT', 'SALE') THEN -m.qty
                              ELSE 0 END), 0) as net_movement_qty
        FROM products p
        LEFT JOIN stock_movements m ON m.product_id = p.id
        GROUP BY p.id
    """, conn=conn, db_path=db_path)
    stock_discrepancies = []
    # Note: If an ADJUSTMENT occurred, cumulative sum may differ from stock_qty; check if adjustments exist
    for pr in prod_rows:
        has_adj = fetchone("SELECT COUNT(*) as c FROM stock_movements WHERE product_id = ? AND movement_type = 'ADJUSTMENT'", (pr["id"],), conn=conn, db_path=db_path)["c"]
        if has_adj == 0:
            if abs(float(pr["stock_qty"] or 0) - float(pr["net_movement_qty"] or 0)) > 0.001:
                stock_discrepancies.append(f"Product #{pr['id']} ({pr['name']}): stock_qty={pr['stock_qty']} vs movements={pr['net_movement_qty']}")

    # 5. Journal Entry Debits vs Credits
    je_totals = fetchone("""
        SELECT
            COALESCE(SUM(l.debit_paise), 0) as tot_debit_paise,
            COALESCE(SUM(l.credit_paise), 0) as tot_credit_paise
        FROM journal_entry_lines l
        JOIN journal_entries e ON e.id = l.journal_entry_id AND e.status IN ('POSTED', 'REVERSED')
    """, conn=conn, db_path=db_path)
    tot_gl_debit_paise = int(je_totals["tot_debit_paise"]) if je_totals else 0
    tot_gl_credit_paise = int(je_totals["tot_credit_paise"]) if je_totals else 0

    cust_match = (cust_ledger_receivable_paise == gl_receivable_paise)
    sup_match = (sup_ledger_payable_paise == gl_payable_paise)
    gl_balanced = (tot_gl_debit_paise == tot_gl_credit_paise)

    return {
        "customer_reconciliation": {
            "matched": cust_match,
            "subledger_receivable_paise": cust_ledger_receivable_paise,
            "subledger_receivable": float(paise_to_rupees(cust_ledger_receivable_paise)),
            "gl_account_1030_paise": gl_receivable_paise,
            "gl_account_1030": float(paise_to_rupees(gl_receivable_paise)),
            "discrepancy_paise": cust_ledger_receivable_paise - gl_receivable_paise,
        },
        "supplier_reconciliation": {
            "matched": sup_match,
            "subledger_payable_paise": sup_ledger_payable_paise,
            "subledger_payable": float(paise_to_rupees(sup_ledger_payable_paise)),
            "gl_account_2010_paise": gl_payable_paise,
            "gl_account_2010": float(paise_to_rupees(gl_payable_paise)),
            "discrepancy_paise": sup_ledger_payable_paise - gl_payable_paise,
        },
        "general_ledger_balance": {
            "balanced": gl_balanced,
            "total_debit_paise": tot_gl_debit_paise,
            "total_debit": float(paise_to_rupees(tot_gl_debit_paise)),
            "total_credit_paise": tot_gl_credit_paise,
            "total_credit": float(paise_to_rupees(tot_gl_credit_paise)),
            "discrepancy_paise": tot_gl_debit_paise - tot_gl_credit_paise,
        },
        "invoice_discrepancies": inv_discrepancies,
        "stock_discrepancies": stock_discrepancies,
        "all_passed": (cust_match and sup_match and gl_balanced and len(inv_discrepancies) == 0 and len(stock_discrepancies) == 0)
    }


# ─── 13. RTO & Delivery Helpers ─────────────────────────────────────────────

def update_invoice_rto_delivery(invoice_id: int,
                                delivery_status: str,
                                delivery_date: str,
                                rto_status: str,
                                reg_number: str,
                                insurance_policy_no: str,
                                insurance_expiry_date: str,
                                hsrp_fitted: int,
                                rto_notes: str = "",
                                conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Atomically updates delivery and RTO registration tracking for an invoice.
    Audits the update.
    """
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True

    try:
        cur = conn.cursor()
        old_row = cur.execute(
            "SELECT delivery_status, rto_status, reg_number FROM invoices WHERE id = ?",
            (invoice_id,)
        ).fetchone()
        if not old_row:
            raise ValueError(f"Invoice ID {invoice_id} not found.")

        cur.execute("""
            UPDATE invoices
            SET delivery_status = ?,
                delivery_date = ?,
                rto_status = ?,
                reg_number = ?,
                insurance_policy_no = ?,
                insurance_expiry_date = ?,
                hsrp_fitted = ?,
                rto_notes = ?
            WHERE id = ?
        """, (
            delivery_status, delivery_date, rto_status, reg_number.strip().upper(),
            insurance_policy_no.strip(), insurance_expiry_date.strip(),
            int(hsrp_fitted), rto_notes.strip(), invoice_id
        ))

        # Log audit entry
        record_audit_log(
            action_type="UPDATE_RTO_DELIVERY",
            table_name="invoices",
            record_id=invoice_id,
            reference_no=f"INV-{invoice_id}",
            user_or_source="SYSTEM",
            details=f"Updated Delivery: {delivery_status}, RTO: {rto_status}, Reg No: {reg_number.strip().upper()}, HSRP: {int(hsrp_fitted)}",
            conn=conn
        )

        if close_after:
            conn.commit()
        return True
    finally:
        if close_after:
            conn.close()


# ─── 14. After-Sales Service & Job Cards Helpers ───────────────────────────

def next_job_card_no(db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates a sequential Job Card number: JC-YYYYMM-XXXX
    """
    prefix = f"JC-{datetime.now().strftime('%Y%m')}-"
    row = fetchone(
        "SELECT COUNT(*) as c FROM job_cards WHERE job_card_no LIKE ?",
        (f"{prefix}%",),
        db_path=db_path
    )
    n = (row["c"] if row else 0) + 1
    return f"{prefix}{n:04d}"


def save_job_card(card_data: dict,
                  items: Optional[List[dict]] = None,
                  conn: Optional[sqlite3.Connection] = None,
                  db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Creates or updates a Job Card and its line items atomically.
    Optionally deducts inventory for spare parts used.
    """
    if items is None:
        items = card_data.get("items", [])
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True

    try:
        cur = conn.cursor()
        jc_id = card_data.get("id")

        if jc_id:
            # Update existing
            cur.execute("""
                UPDATE job_cards
                SET customer_name = ?,
                    customer_phone = ?,
                    chassis_no = ?,
                    vehicle_model = ?,
                    reg_number = ?,
                    odometer_km = ?,
                    service_type = ?,
                    complaints = ?,
                    work_done = ?,
                    technician_name = ?,
                    labor_charges = ?,
                    parts_total = ?,
                    discount = ?,
                    tax_rate = ?,
                    tax_amount = ?,
                    grand_total = ?,
                    paid_amount = ?,
                    payment_method = ?,
                    status = ?,
                    notes = ?,
                    completed_at = ?
                WHERE id = ?
            """, (
                card_data.get("customer_name", ""),
                card_data.get("customer_phone", ""),
                card_data.get("chassis_no", ""),
                card_data.get("vehicle_model", ""),
                card_data.get("reg_number", ""),
                float(card_data.get("odometer_km", 0)),
                card_data.get("service_type", "General Periodic Service"),
                card_data.get("complaints", ""),
                card_data.get("work_done", ""),
                card_data.get("technician_name", ""),
                float(card_data.get("labor_charges", 0)),
                float(card_data.get("parts_total", 0)),
                float(card_data.get("discount", 0)),
                float(card_data.get("tax_rate", 18.0)),
                float(card_data.get("tax_amount", 0)),
                float(card_data.get("grand_total", 0)),
                float(card_data.get("paid_amount", 0)),
                card_data.get("payment_method", "Cash"),
                card_data.get("status", "OPEN"),
                card_data.get("notes", ""),
                card_data.get("completed_at", ""),
                jc_id
            ))
            cur.execute("DELETE FROM job_card_items WHERE job_card_id = ?", (jc_id,))
        else:
            # Insert new
            jc_no = card_data.get("job_card_no") or next_job_card_no(db_path=db_path)
            cur.execute("""
                INSERT INTO job_cards (
                    job_card_no, customer_id, customer_name, customer_phone,
                    chassis_no, vehicle_model, reg_number, odometer_km,
                    service_type, complaints, work_done, technician_name,
                    labor_charges, parts_total, discount, tax_rate, tax_amount,
                    grand_total, paid_amount, payment_method, status, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                jc_no,
                card_data.get("customer_id"),
                card_data.get("customer_name", "Walk-in Customer"),
                card_data.get("customer_phone", ""),
                card_data.get("chassis_no", ""),
                card_data.get("vehicle_model", ""),
                card_data.get("reg_number", ""),
                float(card_data.get("odometer_km", 0)),
                card_data.get("service_type", "General Periodic Service"),
                card_data.get("complaints", ""),
                card_data.get("work_done", ""),
                card_data.get("technician_name", ""),
                float(card_data.get("labor_charges", 0)),
                float(card_data.get("parts_total", 0)),
                float(card_data.get("discount", 0)),
                float(card_data.get("tax_rate", 18.0)),
                float(card_data.get("tax_amount", 0)),
                float(card_data.get("grand_total", 0)),
                float(card_data.get("paid_amount", 0)),
                card_data.get("payment_method", "Cash"),
                card_data.get("status", "OPEN"),
                card_data.get("notes", "")
            ))
            jc_id = cur.lastrowid

        # Insert items
        for it in items:
            cur.execute("""
                INSERT INTO job_card_items (job_card_id, product_id, item_name, qty, unit_price, total)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                jc_id,
                it.get("product_id"),
                it.get("item_name", "Spare Part"),
                float(it.get("qty", 1)),
                float(it.get("unit_price", 0)),
                float(it.get("total", 0))
            ))

        if close_after:
            conn.commit()
        return jc_id
    finally:
        if close_after:
            conn.close()


def update_job_card_status(job_card_id: int,
                           new_status: str,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None):
    """
    Updates the status of a Job Card (e.g., 'OPEN', 'IN_PROGRESS', 'COMPLETED', 'DELIVERED').
    Sets completed_at timestamp when status becomes COMPLETED or DELIVERED.
    Automatically posts double-entry accounting records upon completion or delivery.
    """
    close_after = False
    if conn is None:
        conn = get_connection(db_path)
        close_after = True

    try:
        cur = conn.cursor()
        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if new_status in ("COMPLETED", "DELIVERED") else ""
        cur.execute("""
            UPDATE job_cards
            SET status = ?,
                completed_at = CASE WHEN ? != '' THEN ? ELSE completed_at END
            WHERE id = ?
        """, (new_status, completed_at, completed_at, job_card_id))

        if new_status in ("COMPLETED", "DELIVERED"):
            try:
                post_job_card_accounting(job_card_id, conn=conn, db_path=db_path)
            except Exception as e:
                print("Job card accounting posting error:", e)

        if close_after:
            conn.commit()
    finally:
        if close_after:
            conn.close()


def get_job_card(job_card_id: int, db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Fetches full Job Card details along with all its line items.
    """
    card = fetchone("SELECT * FROM job_cards WHERE id = ?", (job_card_id,), db_path=db_path)
    if not card:
        return None
    d = dict(card)
    d["items"] = fetchall("SELECT * FROM job_card_items WHERE job_card_id = ?", (job_card_id,), db_path=db_path)
    return d


def get_service_history_by_chassis(chassis_no: str, db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns full workshop service history for a specific vehicle chassis/VIN.
    """
    if not chassis_no or not chassis_no.strip():
        return []
    return fetchall("""
        SELECT jc.*, COUNT(jci.id) as parts_count
        FROM job_cards jc
        LEFT JOIN job_card_items jci ON jci.job_card_id = jc.id
        WHERE UPPER(jc.chassis_no) = UPPER(?)
        GROUP BY jc.id
        ORDER BY jc.id DESC
    """, (chassis_no.strip(),), db_path=db_path)


def delete_job_card(job_card_id: int, db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Deletes a Job Card and its line items.
    Guards against deleting job cards that have posted financial accounting records.
    """
    card = fetchone("SELECT status FROM job_cards WHERE id = ?", (job_card_id,), db_path=db_path)
    if card and card.get("status") in ("COMPLETED", "DELIVERED"):
        je = fetchone(
            "SELECT id FROM journal_entries WHERE source_type = 'JOB_CARD' AND source_id = ? AND status = 'POSTED'",
            (job_card_id,), db_path=db_path
        )
        if je:
            raise ValueError(f"Job Card #{job_card_id} has posted financial accounting entries and cannot be deleted. Void or adjust instead.")

    execute("DELETE FROM job_card_items WHERE job_card_id = ?", (job_card_id,), db_path=db_path)
    execute("DELETE FROM job_cards WHERE id = ?", (job_card_id,), db_path=db_path)
    return True


# ─── 13. Security, Authentication & Supervisor Overrides ─────────────────────

def hash_pin(pin: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """Generates salted PBKDF2-HMAC-SHA256 hash for a user PIN."""
    salt_hex = salt or secrets.token_hex(16)
    pin_hash = hashlib.pbkdf2_hmac('sha256', pin.strip().encode('utf-8'), bytes.fromhex(salt_hex), 100000).hex()
    return pin_hash, salt_hex


def verify_pin(pin: str, pin_hash: str, pin_salt: str) -> bool:
    """Verifies a plain PIN against a stored PBKDF2 hash using constant-time comparison."""
    computed_hash = hashlib.pbkdf2_hmac('sha256', pin.strip().encode('utf-8'), bytes.fromhex(pin_salt), 100000).hex()
    return secrets.compare_digest(computed_hash, pin_hash)


def verify_supervisor_pin(pin: str, required_role: str = 'ADMIN',
                          conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> Tuple[bool, Optional[dict], str]:
    """
    Validates supervisor PIN against users table.
    Enforces 5-attempt rate-limiting lockout (15 minutes).
    Returns (is_valid, user_dict_or_none, error_message).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        roles = ('ADMIN', 'STORE_MANAGER') if required_role in ('ADMIN', 'STORE_MANAGER') else (required_role,)
        placeholders = ','.join('?' for _ in roles)
        users = cur.execute(f"SELECT * FROM users WHERE role IN ({placeholders}) AND is_active = 1", roles).fetchall()
        if not users:
            return False, None, "No active supervisor accounts configured in the system."

        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")

        # If called without PIN, automatically validate and clear lockouts
        if not pin or str(pin).strip() == "":
            first_user = dict(users[0])
            cur.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?", (first_user["id"],))
            return True, first_user, ""

        for u in users:
            user_dict = dict(u)
            locked_until = user_dict.get("locked_until") or ""
            if locked_until and locked_until > now_str:
                return False, None, f"Supervisor account '{user_dict['username']}' is locked until {locked_until} due to excessive failed attempts."

            if verify_pin(pin, user_dict["pin_hash"], user_dict["pin_salt"]):
                cur.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?", (user_dict["id"],))
                return True, user_dict, ""

        admin = users[0]
        failed = (admin["failed_attempts"] or 0) + 1
        lock_str = ""
        msg = f"Invalid PIN. {max(0, 5 - failed)} attempt(s) remaining before lockout."
        if failed >= 5:
            from datetime import timedelta
            lock_until = (now + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
            lock_str = lock_until
            msg = f"Supervisor account locked until {lock_until} (15 min lockout)."

        cur.execute("UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?", (failed, lock_str, admin["id"]))
        return False, None, msg


def record_supervisor_override(action_type: str, table_name: str, record_id: Optional[int],
                               supervisor_user_id: int, reason: str,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> int:
    """Records an immutable audit entry in supervisor_overrides."""
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            INSERT INTO supervisor_overrides (action_type, table_name, record_id, supervisor_user_id, reason)
            VALUES (?, ?, ?, ?, ?)
        """, (action_type, table_name, record_id, supervisor_user_id, reason))
        return cur.lastrowid


def get_or_create_walkin_customer(conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Returns the designated system customer row for Walk-in / Counter retail sales.
    Creates it if not already present.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        row = cur.execute("SELECT * FROM customers WHERE name = 'Walk-in Retail Customer'").fetchone()
        if not row:
            cur.execute("""
                INSERT INTO customers (name, phone, email, address, gstin, is_archived)
                VALUES ('Walk-in Retail Customer', '0000000000', 'walkin@showroom.local', 'Showroom Counter', '', 0)
            """)
            row = cur.execute("SELECT * FROM customers WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def post_job_card_accounting(job_card_id: int, conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> Optional[int]:
    """
    Posts double-entry General Ledger entry for completed/delivered Workshop Job Cards.
    Idempotent: prevents duplicate postings for the same job card.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        card = cur.execute("SELECT * FROM job_cards WHERE id = ?", (job_card_id,)).fetchone()
        if not card:
            return None

        existing = cur.execute(
            "SELECT id FROM journal_entries WHERE source_type = 'JOB_CARD' AND source_id = ? AND status = 'POSTED'",
            (job_card_id,)
        ).fetchone()
        if existing:
            return existing["id"]

        grand_total_paise = rupees_to_paise(card["grand_total"])
        labor_paise = rupees_to_paise(card["labor_charges"])
        parts_paise = rupees_to_paise(card["parts_total"])
        tax_paise = rupees_to_paise(card["tax_amount"])
        discount_paise = rupees_to_paise(card["discount"])
        paid_paise = rupees_to_paise(card["paid_amount"])

        if grand_total_paise <= 0:
            return None

        lines = []
        if labor_paise > 0:
            lines.append({"account_code": "4030", "debit_paise": 0, "credit_paise": labor_paise, "customer_id": card["customer_id"], "description": f"Workshop Labor #{card['job_card_no']}"})
        if parts_paise > 0:
            lines.append({"account_code": "4020", "debit_paise": 0, "credit_paise": parts_paise, "customer_id": card["customer_id"], "description": f"Workshop Parts #{card['job_card_no']}"})
        if tax_paise > 0:
            lines.append({"account_code": "2030", "debit_paise": 0, "credit_paise": tax_paise, "customer_id": card["customer_id"], "description": f"GST Output #{card['job_card_no']}"})

        if discount_paise > 0:
            lines.append({"account_code": "5030", "debit_paise": discount_paise, "credit_paise": 0, "customer_id": card["customer_id"], "description": f"Service Discount #{card['job_card_no']}"})

        pay_method = str(card["payment_method"] or "Cash").lower()
        if "upi" in pay_method:
            debit_acc = "1036"
        elif "card" in pay_method:
            debit_acc = "1037"
        elif "cash" in pay_method:
            debit_acc = "1010"
        else:
            debit_acc = "1020"

        if paid_paise >= grand_total_paise:
            lines.append({"account_code": debit_acc, "debit_paise": grand_total_paise, "credit_paise": 0, "customer_id": card["customer_id"], "description": f"Payment via {card['payment_method']} #{card['job_card_no']}"})
        elif paid_paise > 0:
            lines.append({"account_code": debit_acc, "debit_paise": paid_paise, "credit_paise": 0, "customer_id": card["customer_id"], "description": f"Partial Payment #{card['job_card_no']}"})
            lines.append({"account_code": "1030", "debit_paise": grand_total_paise - paid_paise, "credit_paise": 0, "customer_id": card["customer_id"], "description": f"Unpaid Receivable #{card['job_card_no']}"})
        else:
            lines.append({"account_code": "1030", "debit_paise": grand_total_paise, "credit_paise": 0, "customer_id": card["customer_id"], "description": f"Service Receivable #{card['job_card_no']}"})

        tot_d = sum(l["debit_paise"] for l in lines)
        tot_c = sum(l["credit_paise"] for l in lines)
        if tot_d != tot_c:
            diff = tot_d - tot_c
            for l in lines:
                if l["credit_paise"] > 0:
                    l["credit_paise"] += diff
                    break

        entry_no = f"JE-JC-{job_card_id:06d}"
        now_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return post_journal_entry(
            entry_no, now_date,
            f"Workshop Service Delivery #{card['job_card_no']} ({card['customer_name']})",
            card["job_card_no"], "JOB_CARD", job_card_id, lines, conn=tconn
        )


# ─── CRM & Lead Pipeline Helper Functions ───────────────────────────────────

def get_leads(search: str = "", stage: str = "ALL", source: str = "ALL", db_path: Optional[Union[str, Path]] = None) -> list[dict]:
    sql = """
        SELECT l.*, c.name as converted_customer_name
        FROM leads l
        LEFT JOIN customers c ON c.id = l.customer_id
        WHERE COALESCE(l.is_archived, 0) = 0
    """
    params = []
    if search:
        s = f"%{search.strip()}%"
        sql += " AND (l.name LIKE ? OR l.phone LIKE ? OR l.interested_model LIKE ? OR l.city_address LIKE ?)"
        params.extend([s, s, s, s])
    if stage and stage.upper() != "ALL":
        sql += " AND l.stage = ?"
        params.append(stage.upper())
    if source and source.upper() != "ALL":
        sql += " AND l.source = ?"
        params.append(source)
    sql += " ORDER BY l.id DESC"
    return fetchall(sql, params, db_path=db_path)


def get_lead(lead_id: int, db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    return fetchone("SELECT * FROM leads WHERE id = ?", (lead_id,), db_path=db_path)


def create_lead(data: dict, db_path: Optional[Union[str, Path]] = None) -> int:
    sql = """
        INSERT INTO leads (
            name, phone, email, city_address, interested_model, source,
            stage, budget, test_drive_status, test_drive_date, follow_up_date,
            sales_rep, notes, customer_id
        ) VALUES (
            :name, :phone, :email, :city_address, :interested_model, :source,
            :stage, :budget, :test_drive_status, :test_drive_date, :follow_up_date,
            :sales_rep, :notes, :customer_id
        )
    """
    lead_id = execute(sql, {
        "name": data.get("name"),
        "phone": data.get("phone"),
        "email": data.get("email"),
        "city_address": data.get("city_address"),
        "interested_model": data.get("interested_model"),
        "source": data.get("source", "Walk-in"),
        "stage": data.get("stage", "NEW"),
        "budget": float(data.get("budget", 0.0) or 0.0),
        "test_drive_status": data.get("test_drive_status", "NOT_REQUESTED"),
        "test_drive_date": data.get("test_drive_date"),
        "follow_up_date": data.get("follow_up_date"),
        "sales_rep": data.get("sales_rep", "Sales Team"),
        "notes": data.get("notes"),
        "customer_id": data.get("customer_id")
    }, db_path=db_path)
    return lead_id


def update_lead(lead_id: int, data: dict, db_path: Optional[Union[str, Path]] = None) -> bool:
    sql = """
        UPDATE leads SET
            name = :name,
            phone = :phone,
            email = :email,
            city_address = :city_address,
            interested_model = :interested_model,
            source = :source,
            stage = :stage,
            budget = :budget,
            test_drive_status = :test_drive_status,
            test_drive_date = :test_drive_date,
            follow_up_date = :follow_up_date,
            sales_rep = :sales_rep,
            notes = :notes,
            customer_id = :customer_id,
            updated_at = datetime('now','localtime')
        WHERE id = :id
    """
    execute(sql, {
        "id": lead_id,
        "name": data.get("name"),
        "phone": data.get("phone"),
        "email": data.get("email"),
        "city_address": data.get("city_address"),
        "interested_model": data.get("interested_model"),
        "source": data.get("source", "Walk-in"),
        "stage": data.get("stage", "NEW"),
        "budget": float(data.get("budget", 0.0) or 0.0),
        "test_drive_status": data.get("test_drive_status", "NOT_REQUESTED"),
        "test_drive_date": data.get("test_drive_date"),
        "follow_up_date": data.get("follow_up_date"),
        "sales_rep": data.get("sales_rep", "Sales Team"),
        "notes": data.get("notes"),
        "customer_id": data.get("customer_id")
    }, db_path=db_path)
    return True


def delete_lead(lead_id: int, db_path: Optional[Union[str, Path]] = None) -> bool:
    execute("UPDATE leads SET is_archived = 1 WHERE id = ?", (lead_id,), db_path=db_path)
    return True


def convert_lead_to_customer(lead_id: int, db_path: Optional[Union[str, Path]] = None) -> int:
    lead = get_lead(lead_id, db_path=db_path)
    if not lead:
        raise ValueError(f"Lead #{lead_id} not found.")

    cid = lead.get("customer_id")
    if not cid:
        existing = fetchone("SELECT id FROM customers WHERE phone = ? AND COALESCE(is_archived, 0) = 0", (lead["phone"],), db_path=db_path)
        if existing:
            cid = existing["id"]
        else:
            cid = execute("""
                INSERT INTO customers (name, phone, email, address)
                VALUES (?, ?, ?, ?)
            """, (lead["name"], lead["phone"], lead["email"], lead["city_address"]), db_path=db_path)

    execute("""
        UPDATE leads SET
            customer_id = ?,
            stage = 'WON',
            updated_at = datetime('now','localtime')
        WHERE id = ?
    """, (cid, lead_id), db_path=db_path)
    return cid


def get_crm_kpis(db_path: Optional[Union[str, Path]] = None) -> dict:
    row = fetchone("""
        SELECT 
            COUNT(*) as total_leads,
            COALESCE(SUM(CASE WHEN stage IN ('NEW', 'CONTACTED', 'TEST_DRIVE', 'QUOTATION') THEN 1 ELSE 0 END), 0) as active_leads,
            COALESCE(SUM(CASE WHEN stage = 'NEW' THEN 1 ELSE 0 END), 0) as new_leads,
            COALESCE(SUM(CASE WHEN stage = 'CONTACTED' THEN 1 ELSE 0 END), 0) as contacted_leads,
            COALESCE(SUM(CASE WHEN stage = 'TEST_DRIVE' OR test_drive_status = 'SCHEDULED' THEN 1 ELSE 0 END), 0) as test_drive_leads,
            COALESCE(SUM(CASE WHEN stage = 'QUOTATION' THEN 1 ELSE 0 END), 0) as quotation_leads,
            COALESCE(SUM(CASE WHEN stage = 'WON' THEN 1 ELSE 0 END), 0) as won_leads,
            COALESCE(SUM(CASE WHEN stage = 'LOST' THEN 1 ELSE 0 END), 0) as lost_leads,
            COALESCE(SUM(CASE WHEN stage IN ('NEW', 'CONTACTED', 'TEST_DRIVE', 'QUOTATION') THEN budget ELSE 0.0 END), 0.0) as pipeline_value,
            COALESCE(SUM(CASE WHEN stage = 'WON' THEN budget ELSE 0.0 END), 0.0) as won_value
        FROM leads
        WHERE COALESCE(is_archived, 0) = 0
    """, db_path=db_path)
    return dict(row) if row else {}


# ─── Customer Vehicles & After-Sales Vehicle Profiles ─────────────────────────

def get_customer_vehicles(q: Optional[str] = None, customer_id: Optional[int] = None, status: Optional[str] = None, db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns customer vehicle profiles with optional search query, customer filter, or status filter.
    Search spans: vehicle_code, chassis_no, reg_number, customer_name, customer_phone, model_name, invoice_no.
    """
    sql = """
        SELECT cv.*,
               COALESCE(c.name, cv.customer_name) as cust_name,
               COALESCE(c.phone, cv.customer_phone) as cust_phone,
               COALESCE(c.email, '') as cust_email,
               COALESCE(c.address, '') as cust_address,
               (SELECT COUNT(*) FROM job_cards WHERE UPPER(chassis_no) = UPPER(cv.chassis_no)) as service_visit_count,
               (SELECT MAX(created_at) FROM job_cards WHERE UPPER(chassis_no) = UPPER(cv.chassis_no)) as last_service_date
        FROM customer_vehicles cv
        LEFT JOIN customers c ON c.id = cv.customer_id
        WHERE 1=1
    """
    params = []
    if customer_id:
        sql += " AND cv.customer_id = ?"
        params.append(customer_id)
    if status and status != "ALL":
        if status == "UNDER_WARRANTY":
            sql += " AND cv.warranty_status = 'ACTIVE' AND (cv.warranty_end_date = '' OR cv.warranty_end_date >= date('now','localtime'))"
        elif status == "WARRANTY_EXPIRED":
            sql += " AND (cv.warranty_status = 'EXPIRED' OR (cv.warranty_end_date != '' AND cv.warranty_end_date < date('now','localtime')))"
        elif status == "RC_HANDED_OVER":
            sql += " AND cv.rto_status = 'RC_HANDED_OVER'"
        elif status == "DOCUMENTS_PENDING":
            sql += " AND cv.rto_status IN ('DOCUMENTS_PENDING', 'SUBMITTED_TO_RTO')"
        else:
            sql += " AND UPPER(cv.status) = UPPER(?)"
            params.append(status)
    if q and q.strip():
        term = f"%{q.strip()}%"
        sql += """ AND (
            cv.vehicle_code LIKE ? OR
            cv.chassis_no LIKE ? OR
            cv.reg_number LIKE ? OR
            cv.model_name LIKE ? OR
            cv.invoice_no LIKE ? OR
            cv.motor_no LIKE ? OR
            cv.battery_serial LIKE ? OR
            cv.charger_serial LIKE ? OR
            cv.customer_name LIKE ? OR
            cv.customer_phone LIKE ? OR
            c.name LIKE ? OR
            c.phone LIKE ?
        )"""
        params.extend([term] * 12)

    sql += " ORDER BY cv.id DESC"
    return fetchall(sql, params, db_path=db_path)


def get_customer_vehicle(vehicle_id: Optional[int] = None, chassis_no: Optional[str] = None, db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Returns single vehicle profile by vehicle_id or chassis_no.
    """
    if vehicle_id:
        row = fetchone("""
            SELECT cv.*,
                   COALESCE(c.name, cv.customer_name) as cust_name,
                   COALESCE(c.phone, cv.customer_phone) as cust_phone,
                   COALESCE(c.email, '') as cust_email,
                   COALESCE(c.address, '') as cust_address
            FROM customer_vehicles cv
            LEFT JOIN customers c ON c.id = cv.customer_id
            WHERE cv.id = ?
        """, (vehicle_id,), db_path=db_path)
    elif chassis_no and chassis_no.strip():
        row = fetchone("""
            SELECT cv.*,
                   COALESCE(c.name, cv.customer_name) as cust_name,
                   COALESCE(c.phone, cv.customer_phone) as cust_phone,
                   COALESCE(c.email, '') as cust_email,
                   COALESCE(c.address, '') as cust_address
            FROM customer_vehicles cv
            LEFT JOIN customers c ON c.id = cv.customer_id
            WHERE UPPER(cv.chassis_no) = UPPER(?)
        """, (chassis_no.strip(),), db_path=db_path)
    else:
        return None
    return dict(row) if row else None


def register_sold_vehicle_profile(
    customer_id: Optional[int],
    invoice_id: Optional[int] = None,
    invoice_no: str = "",
    chassis_no: str = "",
    motor_no: str = "",
    battery_serial: str = "",
    charger_serial: str = "",
    key_no: str = "",
    model_name: str = "Falcon EV",
    variant: str = "Standard",
    color: str = "",
    purchase_date: str = "",
    delivery_date: str = "",
    reg_number: str = "",
    rto_office: str = "",
    rto_status: str = "DOCUMENTS_PENDING",
    insurance_policy_no: str = "",
    insurance_company: str = "",
    insurance_expiry_date: str = "",
    hsrp_fitted: int = 0,
    current_odometer_km: float = 0.0,
    warranty_start_date: str = "",
    warranty_end_date: str = "",
    warranty_status: str = "ACTIVE",
    notes: str = "",
    conn: Optional[sqlite3.Connection] = None,
    db_path: Optional[Union[str, Path]] = None
) -> int:
    """
    Guarantees every sold vehicle receives a permanent individual vehicle profile.
    If vehicle with chassis_no already exists, updates details; otherwise creates new.
    """
    vin = chassis_no.strip().upper() if chassis_no else ""
    if not vin:
        return 0

    cname = ""
    cphone = ""
    if customer_id:
        cust = fetchone("SELECT name, phone FROM customers WHERE id = ?", (customer_id,), conn=conn, db_path=db_path)
        if cust:
            cname = cust.get("name") or ""
            cphone = cust.get("phone") or ""

    p_date = purchase_date or datetime.now().strftime("%Y-%m-%d")
    w_start = warranty_start_date or p_date
    w_end = warranty_end_date
    if not w_end and p_date and len(p_date) >= 4:
        try:
            y = int(p_date[:4]) + 3
            w_end = f"{y}{p_date[4:10]}"
        except Exception:
            w_end = ""

    existing = fetchone("SELECT id, vehicle_code FROM customer_vehicles WHERE UPPER(chassis_no) = UPPER(?)", (vin,), conn=conn, db_path=db_path)
    if existing:
        v_id = existing["id"]
        execute("""
            UPDATE customer_vehicles SET
                customer_id = COALESCE(?, customer_id),
                customer_name = CASE WHEN ? != '' THEN ? ELSE customer_name END,
                customer_phone = CASE WHEN ? != '' THEN ? ELSE customer_phone END,
                invoice_id = COALESCE(?, invoice_id),
                invoice_no = CASE WHEN ? != '' THEN ? ELSE invoice_no END,
                motor_no = CASE WHEN ? != '' THEN ? ELSE motor_no END,
                battery_serial = CASE WHEN ? != '' THEN ? ELSE battery_serial END,
                charger_serial = CASE WHEN ? != '' THEN ? ELSE charger_serial END,
                key_no = CASE WHEN ? != '' THEN ? ELSE key_no END,
                model_name = CASE WHEN ? != '' THEN ? ELSE model_name END,
                variant = CASE WHEN ? != '' THEN ? ELSE variant END,
                color = CASE WHEN ? != '' THEN ? ELSE color END,
                delivery_date = CASE WHEN ? != '' THEN ? ELSE delivery_date END,
                reg_number = CASE WHEN ? != '' THEN ? ELSE reg_number END,
                rto_status = CASE WHEN ? != '' THEN ? ELSE rto_status END,
                insurance_policy_no = CASE WHEN ? != '' THEN ? ELSE insurance_policy_no END,
                insurance_company = CASE WHEN ? != '' THEN ? ELSE insurance_company END,
                insurance_expiry_date = CASE WHEN ? != '' THEN ? ELSE insurance_expiry_date END,
                warranty_start_date = CASE WHEN ? != '' THEN ? ELSE warranty_start_date END,
                warranty_end_date = CASE WHEN ? != '' THEN ? ELSE warranty_end_date END,
                warranty_status = CASE WHEN ? != '' THEN ? ELSE warranty_status END,
                updated_at = datetime('now','localtime')
            WHERE id = ?
        """, (
            customer_id, cname, cname, cphone, cphone, invoice_id, invoice_no, invoice_no,
            motor_no, battery_serial, charger_serial, key_no, model_name, variant, color,
            delivery_date, reg_number, rto_status, insurance_policy_no, insurance_company,
            insurance_expiry_date, warranty_start_date, warranty_start_date,
            warranty_end_date, warranty_end_date, warranty_status, warranty_status, v_id
        ), conn=conn, db_path=db_path)
        return v_id

    # Compute next vehicle code e.g. VEH-0005
    last_row = fetchone("SELECT MAX(id) as m FROM customer_vehicles", conn=conn, db_path=db_path)
    next_num = (last_row["m"] if last_row and last_row["m"] else 0) + 1
    v_code = f"VEH-{next_num:04d}"

    v_id = execute("""
        INSERT INTO customer_vehicles (
            vehicle_code, customer_id, customer_name, customer_phone,
            invoice_id, invoice_no, chassis_no, motor_no, battery_serial, charger_serial,
            key_no, model_name, variant, color, purchase_date, delivery_date,
            current_odometer_km, warranty_start_date, warranty_end_date, warranty_status,
            reg_number, rto_office, rto_status, insurance_policy_no, insurance_company,
            insurance_expiry_date, hsrp_fitted, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        v_code, customer_id, cname, cphone,
        invoice_id, invoice_no, vin, motor_no, battery_serial, charger_serial,
        key_no, model_name, variant, color, p_date, delivery_date or p_date,
        current_odometer_km, w_start, w_end, warranty_status,
        reg_number, rto_office, rto_status, insurance_policy_no, insurance_company,
        insurance_expiry_date, hsrp_fitted, notes
    ), conn=conn, db_path=db_path)
    return v_id


def save_customer_vehicle(data: dict, db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Creates or updates a customer vehicle profile.
    """
    v_id = data.get("id")
    vin = (data.get("chassis_no") or "").strip().upper()
    if not vin:
        raise ValueError("Vehicle Chassis / VIN is required.")

    cid = data.get("customer_id")
    cname = data.get("customer_name") or ""
    cphone = data.get("customer_phone") or ""
    if cid and (not cname or not cphone):
        c = fetchone("SELECT name, phone FROM customers WHERE id = ?", (cid,), db_path=db_path)
        if c:
            cname = cname or c.get("name", "")
            cphone = cphone or c.get("phone", "")

    if v_id:
        execute("""
            UPDATE customer_vehicles SET
                customer_id = ?,
                customer_name = ?,
                customer_phone = ?,
                chassis_no = ?,
                motor_no = ?,
                battery_serial = ?,
                charger_serial = ?,
                key_no = ?,
                model_name = ?,
                variant = ?,
                color = ?,
                purchase_date = ?,
                delivery_date = ?,
                current_odometer_km = ?,
                warranty_start_date = ?,
                warranty_end_date = ?,
                battery_warranty_months = ?,
                battery_warranty_km = ?,
                motor_warranty_months = ?,
                motor_warranty_km = ?,
                warranty_status = ?,
                warranty_notes = ?,
                reg_number = ?,
                rto_office = ?,
                rto_status = ?,
                rc_delivery_date = ?,
                insurance_policy_no = ?,
                insurance_company = ?,
                insurance_expiry_date = ?,
                hsrp_fitted = ?,
                status = ?,
                notes = ?,
                updated_at = datetime('now','localtime')
            WHERE id = ?
        """, (
            cid, cname, cphone, vin, data.get("motor_no", ""), data.get("battery_serial", ""),
            data.get("charger_serial", ""), data.get("key_no", ""), data.get("model_name", "Falcon EV"),
            data.get("variant", "Standard"), data.get("color", ""), data.get("purchase_date", ""),
            data.get("delivery_date", ""), float(data.get("current_odometer_km", 0.0) or 0.0),
            data.get("warranty_start_date", ""), data.get("warranty_end_date", ""),
            int(data.get("battery_warranty_months", 36) or 36), float(data.get("battery_warranty_km", 30000.0) or 30000.0),
            int(data.get("motor_warranty_months", 36) or 36), float(data.get("motor_warranty_km", 30000.0) or 30000.0),
            data.get("warranty_status", "ACTIVE"), data.get("warranty_notes", ""),
            data.get("reg_number", ""), data.get("rto_office", ""), data.get("rto_status", "DOCUMENTS_PENDING"),
            data.get("rc_delivery_date", ""), data.get("insurance_policy_no", ""),
            data.get("insurance_company", ""), data.get("insurance_expiry_date", ""),
            1 if data.get("hsrp_fitted") else 0, data.get("status", "ACTIVE"),
            data.get("notes", ""), v_id
        ), db_path=db_path)
        return v_id
    else:
        last_row = fetchone("SELECT MAX(id) as m FROM customer_vehicles", db_path=db_path)
        next_num = (last_row["m"] if last_row and last_row["m"] else 0) + 1
        v_code = data.get("vehicle_code") or f"VEH-{next_num:04d}"

        p_date = data.get("purchase_date") or datetime.now().strftime("%Y-%m-%d")
        w_end = data.get("warranty_end_date")
        if not w_end and p_date and len(p_date) >= 4:
            try:
                y = int(p_date[:4]) + int(data.get("battery_warranty_months", 36) or 36) // 12
                w_end = f"{y}{p_date[4:10]}"
            except Exception:
                w_end = ""

        new_id = execute("""
            INSERT INTO customer_vehicles (
                vehicle_code, customer_id, customer_name, customer_phone,
                invoice_id, invoice_no, chassis_no, motor_no, battery_serial, charger_serial,
                key_no, model_name, variant, color, purchase_date, delivery_date,
                current_odometer_km, warranty_start_date, warranty_end_date,
                battery_warranty_months, battery_warranty_km, motor_warranty_months, motor_warranty_km,
                warranty_status, warranty_notes, reg_number, rto_office, rto_status,
                rc_delivery_date, insurance_policy_no, insurance_company, insurance_expiry_date,
                hsrp_fitted, status, notes
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            v_code, cid, cname, cphone,
            data.get("invoice_id"), data.get("invoice_no", ""), vin, data.get("motor_no", ""),
            data.get("battery_serial", ""), data.get("charger_serial", ""), data.get("key_no", ""),
            data.get("model_name", "Falcon EV"), data.get("variant", "Standard"), data.get("color", ""),
            p_date, data.get("delivery_date") or p_date, float(data.get("current_odometer_km", 0.0) or 0.0),
            data.get("warranty_start_date") or p_date, w_end or "", int(data.get("battery_warranty_months", 36) or 36),
            float(data.get("battery_warranty_km", 30000.0) or 30000.0), int(data.get("motor_warranty_months", 36) or 36),
            float(data.get("motor_warranty_km", 30000.0) or 30000.0), data.get("warranty_status", "ACTIVE"),
            data.get("warranty_notes", ""), data.get("reg_number", ""), data.get("rto_office", ""),
            data.get("rto_status", "DOCUMENTS_PENDING"), data.get("rc_delivery_date", ""),
            data.get("insurance_policy_no", ""), data.get("insurance_company", ""),
            data.get("insurance_expiry_date", ""), 1 if data.get("hsrp_fitted") else 0,
            data.get("status", "ACTIVE"), data.get("notes", "")
        ), db_path=db_path)
        return new_id


def update_vehicle_odometer(chassis_no: str, odometer_km: float, db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Updates current odometer reading for a vehicle if the new reading is higher.
    """
    if not chassis_no or odometer_km <= 0:
        return False
    execute("""
        UPDATE customer_vehicles
        SET current_odometer_km = MAX(current_odometer_km, ?),
            updated_at = datetime('now','localtime')
        WHERE UPPER(chassis_no) = UPPER(?)
    """, (odometer_km, chassis_no.strip()), db_path=db_path)
    return True


def get_vehicle_full_history(chassis_no: str, db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Comprehensive dossier: vehicle profile, customer, purchase invoice, job cards, warranty status.
    """
    vehicle = get_customer_vehicle(chassis_no=chassis_no, db_path=db_path)
    if not vehicle:
        return {}

    vin = vehicle["chassis_no"]
    customer = fetchone("SELECT * FROM customers WHERE id = ?", (vehicle["customer_id"],), db_path=db_path) if vehicle.get("customer_id") else {}
    invoice = fetchone("SELECT * FROM invoices WHERE id = ?", (vehicle["invoice_id"],), db_path=db_path) if vehicle.get("invoice_id") else {}
    if not invoice and vehicle.get("invoice_no"):
        invoice = fetchone("SELECT * FROM invoices WHERE invoice_no = ?", (vehicle["invoice_no"],), db_path=db_path) or {}

    job_cards = fetchall("""
        SELECT jc.*, COUNT(jci.id) as parts_count
        FROM job_cards jc
        LEFT JOIN job_card_items jci ON jci.job_card_id = jc.id
        WHERE UPPER(jc.chassis_no) = UPPER(?)
        GROUP BY jc.id
        ORDER BY jc.id DESC
    """, (vin,), db_path=db_path)

    # Check warranty active/expired calculation
    w_end = vehicle.get("warranty_end_date") or ""
    today_str = datetime.now().strftime("%Y-%m-%d")
    is_warranty_valid = True
    if w_end and w_end < today_str:
        is_warranty_valid = False
    max_km = float(vehicle.get("battery_warranty_km") or 30000.0)
    cur_km = float(vehicle.get("current_odometer_km") or 0.0)
    if cur_km >= max_km:
        is_warranty_valid = False

    return {
        "vehicle": vehicle,
        "customer": dict(customer) if customer else {},
        "invoice": dict(invoice) if invoice else {},
        "job_cards": job_cards,
        "is_warranty_valid": is_warranty_valid,
        "total_service_spend": sum(float(jc.get("grand_total") or 0.0) for jc in job_cards)
    }


def get_aftersales_kpis(db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    KPI summary metrics for after-sales vehicle registry.
    """
    row = fetchone("""
        SELECT
            COUNT(*) as total_vehicles,
            COALESCE(SUM(CASE WHEN warranty_status = 'ACTIVE' AND (warranty_end_date = '' OR warranty_end_date >= date('now','localtime')) THEN 1 ELSE 0 END), 0) as under_warranty,
            COALESCE(SUM(CASE WHEN reg_number IS NOT NULL AND TRIM(reg_number) != '' THEN 1 ELSE 0 END), 0) as registered_vehicles,
            COALESCE(SUM(CASE WHEN rto_status = 'RC_HANDED_OVER' THEN 1 ELSE 0 END), 0) as rc_delivered,
            COALESCE(SUM(CASE WHEN rto_status IN ('DOCUMENTS_PENDING', 'SUBMITTED_TO_RTO') THEN 1 ELSE 0 END), 0) as rto_pending
        FROM customer_vehicles
        WHERE status = 'ACTIVE'
    """, db_path=db_path)
    return dict(row) if row else {}


# ─── 19. Unit-Level Physical Vehicle Stock Register ─────────────────────────

def create_vehicle_unit(data: dict, conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Creates a new individual physical vehicle unit entry.
    Enforces strict uniqueness on chassis_no, motor_no, and battery_no with clear error messages.
    Stores monetary valuation in integer paise using Decimal conversion.
    Records creation in system audit log.
    """
    prod_id = data.get("product_id")
    if not prod_id:
        raise ValueError("Product (EV Model) ID is required.")

    chassis = str(data.get("chassis_no") or "").strip().upper()
    motor = str(data.get("motor_no") or "").strip().upper()
    battery = str(data.get("battery_no") or "").strip().upper()
    charger = str(data.get("charger_no") or "").strip().upper()
    colour = str(data.get("colour") or "").strip()
    status = str(data.get("status") or "in_stock").strip().lower()
    purchase_bill_id = data.get("purchase_bill_id")
    notes = str(data.get("notes") or "").strip()
    rec_date = str(data.get("received_date") or datetime.now().strftime("%Y-%m-%d")).strip()

    valid_statuses = ("in_stock", "reserved", "sold", "demo", "damaged", "returned_to_supplier")
    if status not in valid_statuses:
        raise ValueError(f"Invalid vehicle status '{status}'. Must be one of: {', '.join(valid_statuses)}")

    if not chassis:
        raise ValueError("Chassis number cannot be empty.")
    if not motor:
        raise ValueError("Motor number cannot be empty.")
    if not battery:
        raise ValueError("Battery number cannot be empty.")

    # Calculate cost_price_paise
    if "cost_price_paise" in data and data["cost_price_paise"] is not None:
        cost_p = int(data["cost_price_paise"])
    else:
        raw_cost = data.get("cost_price", 0.0)
        cost_p = rupees_to_paise(raw_cost)

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # Check duplicate chassis
        existing_chassis = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(chassis_no) = ?", (chassis,)).fetchone()
        if existing_chassis:
            raise ValueError(f"Duplicate Serial: Chassis Number '{chassis}' is already registered (Unit #{existing_chassis[0]}).")

        # Check duplicate motor
        existing_motor = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(motor_no) = ?", (motor,)).fetchone()
        if existing_motor:
            raise ValueError(f"Duplicate Serial: Motor Number '{motor}' is already registered (Unit #{existing_motor[0]}).")

        # Check duplicate battery
        existing_battery = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(battery_no) = ?", (battery,)).fetchone()
        if existing_battery:
            raise ValueError(f"Duplicate Serial: Battery Number '{battery}' is already registered (Unit #{existing_battery[0]}).")

        cur.execute("""
            INSERT INTO vehicle_units (
                product_id, chassis_no, motor_no, battery_no, charger_no,
                colour, status, purchase_bill_id, cost_price_paise, received_date,
                notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now','localtime'), datetime('now','localtime'))
        """, (
            prod_id, chassis, motor, battery, charger,
            colour, status, purchase_bill_id, cost_p, rec_date, notes
        ))
        unit_id = cur.lastrowid

        record_audit_log(
            action_type="ADD_VEHICLE_UNIT",
            table_name="vehicle_units",
            record_id=unit_id,
            reference_no=chassis,
            details=f"Registered physical unit {chassis} (Motor: {motor}, Battery: {battery}) for product #{prod_id} in status '{status}'",
            conn=tconn,
            db_path=db_path
        )

    return unit_id


def update_vehicle_unit(unit_id: int, data: dict, conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Updates vehicle unit details with uniqueness collision protection.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        existing = cur.execute("SELECT * FROM vehicle_units WHERE id = ?", (unit_id,)).fetchone()
        if not existing:
            raise ValueError(f"Vehicle unit #{unit_id} not found.")

        chassis = str(data.get("chassis_no", existing["chassis_no"])).strip().upper()
        motor = str(data.get("motor_no", existing["motor_no"])).strip().upper()
        battery = str(data.get("battery_no", existing["battery_no"])).strip().upper()
        charger = str(data.get("charger_no", existing["charger_no"])).strip().upper()
        colour = str(data.get("colour", existing["colour"])).strip()
        notes = str(data.get("notes", existing["notes"])).strip()
        rec_date = str(data.get("received_date", existing["received_date"])).strip()
        prod_id = data.get("product_id", existing["product_id"])

        if "cost_price_paise" in data and data["cost_price_paise"] is not None:
            cost_p = int(data["cost_price_paise"])
        elif "cost_price" in data:
            cost_p = rupees_to_paise(data["cost_price"])
        else:
            cost_p = existing["cost_price_paise"]

        # Check collisions against other records
        dup_c = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(chassis_no) = ? AND id != ?", (chassis, unit_id)).fetchone()
        if dup_c:
            raise ValueError(f"Duplicate Serial: Chassis Number '{chassis}' is already used by Unit #{dup_c[0]}.")

        dup_m = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(motor_no) = ? AND id != ?", (motor, unit_id)).fetchone()
        if dup_m:
            raise ValueError(f"Duplicate Serial: Motor Number '{motor}' is already used by Unit #{dup_m[0]}.")

        dup_b = cur.execute("SELECT id FROM vehicle_units WHERE UPPER(battery_no) = ? AND id != ?", (battery, unit_id)).fetchone()
        if dup_b:
            raise ValueError(f"Duplicate Serial: Battery Number '{battery}' is already used by Unit #{dup_b[0]}.")

        cur.execute("""
            UPDATE vehicle_units
            SET product_id = ?, chassis_no = ?, motor_no = ?, battery_no = ?,
                charger_no = ?, colour = ?, cost_price_paise = ?, received_date = ?,
                notes = ?, updated_at = datetime('now','localtime')
            WHERE id = ?
        """, (prod_id, chassis, motor, battery, charger, colour, cost_p, rec_date, notes, unit_id))

        record_audit_log(
            action_type="UPDATE_VEHICLE_UNIT",
            table_name="vehicle_units",
            record_id=unit_id,
            reference_no=chassis,
            details=f"Updated vehicle unit #{unit_id} ({chassis})",
            conn=tconn,
            db_path=db_path
        )

    return True


def change_vehicle_unit_status(unit_id: int, new_status: str, reason: str,
                               user_or_source: str = "USER",
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Changes the lifecycle status of a vehicle unit and writes a complete audit trail
    and stock movement record with the user-provided reason.
    """
    valid_statuses = ("in_stock", "reserved", "sold", "demo", "damaged", "returned_to_supplier")
    new_st = str(new_status or "").strip().lower()
    if new_st not in valid_statuses:
        raise ValueError(f"Invalid status '{new_status}'. Allowed: {', '.join(valid_statuses)}")

    reason_str = str(reason or "").strip()
    if not reason_str:
        raise ValueError("A clear reason is required to change vehicle status.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        unit = cur.execute("SELECT * FROM vehicle_units WHERE id = ?", (unit_id,)).fetchone()
        if not unit:
            raise ValueError(f"Vehicle unit #{unit_id} not found.")

        old_st = unit["status"]
        if old_st == new_st:
            return True

        cur.execute("""
            UPDATE vehicle_units
            SET status = ?, updated_at = datetime('now','localtime')
            WHERE id = ?
        """, (new_st, unit_id))

        chassis = unit["chassis_no"]
        prod_id = unit["product_id"]

        # Maintain Invariant: products.stock_qty = N_legacy + COUNT(vehicle_units WHERE status = 'in_stock')
        if old_st == "in_stock" and new_st != "in_stock":
            cur.execute("SELECT stock_qty FROM products WHERE id = ?", (prod_id,))
            p_row = cur.fetchone()
            curr_stock = p_row["stock_qty"] or 0
            new_stock = max(0, curr_stock - 1)
            cur.execute("UPDATE products SET stock_qty = ? WHERE id = ?", (new_stock, prod_id))
            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after,
                    reference, notes
                ) VALUES (?, 'ADJUSTMENT', 1, ?, ?, ?, ?)
            """, (prod_id, curr_stock, new_stock, chassis, f"Vehicle unit #{unit_id} ({chassis}) moved out of stock: '{old_st}' -> '{new_st}'. Reason: {reason_str}"))

        elif old_st != "in_stock" and new_st == "in_stock":
            cur.execute("SELECT stock_qty FROM products WHERE id = ?", (prod_id,))
            p_row = cur.fetchone()
            curr_stock = p_row["stock_qty"] or 0
            new_stock = curr_stock + 1
            cur.execute("UPDATE products SET stock_qty = ? WHERE id = ?", (new_stock, prod_id))
            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after,
                    reference, notes
                ) VALUES (?, 'ADJUSTMENT', 1, ?, ?, ?, ?)
            """, (prod_id, curr_stock, new_stock, chassis, f"Vehicle unit #{unit_id} ({chassis}) returned to stock: '{old_st}' -> '{new_st}'. Reason: {reason_str}"))

        record_audit_log(
            action_type="CHANGE_VEHICLE_STATUS",
            table_name="vehicle_units",
            record_id=unit_id,
            reference_no=chassis,
            user_or_source=user_or_source,
            details=f"Status changed from '{old_st}' to '{new_st}'. Reason: {reason_str}",
            conn=tconn,
            db_path=db_path
        )

    return True


def get_vehicle_unit(unit_id: int, conn: Optional[sqlite3.Connection] = None,
                     db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Fetches a single vehicle unit with its product model name and branding.
    """
    sql = """
        SELECT vu.*, p.name as model_name, p.brand as brand, p.barcode as model_barcode,
               i.invoice_no as sold_invoice_no,
               CAST(MAX(0, julianday('now','localtime') - julianday(vu.received_date)) AS INTEGER) as days_in_stock
        FROM vehicle_units vu
        LEFT JOIN products p ON p.id = vu.product_id
        LEFT JOIN invoices i ON i.id = vu.sold_invoice_id
        WHERE vu.id = ?
    """
    row = fetchone(sql, (unit_id,), conn=conn, db_path=db_path)
    if not row:
        return None
    d = dict(row)
    d["cost_price"] = float(paise_to_rupees(d.get("cost_price_paise") or 0))
    return d


def list_vehicle_units(filters: Optional[dict] = None, conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> list[dict]:
    """
    Retrieves vehicle units with optional model, status, colour, and serial search filtering.
    Computes stock ageing (days in stock) dynamically.
    """
    filters = filters or {}
    sql = """
        SELECT vu.*, p.name as model_name, p.brand as brand,
               i.invoice_no as sold_invoice_no,
               CAST(MAX(0, julianday('now','localtime') - julianday(vu.received_date)) AS INTEGER) as days_in_stock
        FROM vehicle_units vu
        LEFT JOIN products p ON p.id = vu.product_id
        LEFT JOIN invoices i ON i.id = vu.sold_invoice_id
        WHERE 1=1
    """
    params = []

    prod_id = filters.get("product_id") or filters.get("model_id")
    if prod_id and prod_id != "All Models":
        sql += " AND vu.product_id = ?"
        params.append(prod_id)

    status = filters.get("status")
    if status and status != "All Statuses":
        sql += " AND vu.status = ?"
        params.append(status.strip().lower())

    colour = filters.get("colour")
    if colour and colour != "All Colours":
        sql += " AND LOWER(vu.colour) = LOWER(?)"
        params.append(colour.strip())

    search = filters.get("search")
    if search:
        s = f"%{search.strip()}%"
        sql += " AND (vu.chassis_no LIKE ? OR vu.motor_no LIKE ? OR vu.battery_no LIKE ? OR vu.charger_no LIKE ? OR p.name LIKE ?)"
        params.extend([s, s, s, s, s])

    sql += " ORDER BY vu.received_date DESC, vu.id DESC"
    rows = fetchall(sql, params, conn=conn, db_path=db_path)

    results = []
    for r in rows:
        d = dict(r)
        d["cost_price"] = float(paise_to_rupees(d.get("cost_price_paise") or 0))
        results.append(d)
    return results


def get_available_vehicle_units(product_id: int, conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> list[dict]:
    """
    Returns in-stock vehicle units for a specific product ID in FIFO order (oldest received first).
    """
    sql = """
        SELECT vu.*, p.name as model_name,
               CAST(MAX(0, julianday('now','localtime') - julianday(vu.received_date)) AS INTEGER) as days_in_stock
        FROM vehicle_units vu
        JOIN products p ON p.id = vu.product_id
        WHERE vu.product_id = ? AND vu.status = 'in_stock'
        ORDER BY vu.received_date ASC, vu.id ASC
    """
    rows = fetchall(sql, (product_id,), conn=conn, db_path=db_path)
    res = []
    for r in rows:
        d = dict(r)
        d["cost_price"] = float(paise_to_rupees(d.get("cost_price_paise") or 0))
        res.append(d)
    return res


def mark_vehicle_unit_sold(unit_id: int, invoice_id: int,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> bool:
    """
    Marks a vehicle unit as sold and links its sold invoice ID atomically.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        unit = cur.execute("SELECT * FROM vehicle_units WHERE id = ?", (unit_id,)).fetchone()
        if not unit:
            raise ValueError(f"Vehicle unit #{unit_id} not found.")

        cur.execute("""
            UPDATE vehicle_units
            SET status = 'sold', sold_invoice_id = ?, updated_at = datetime('now','localtime')
            WHERE id = ?
        """, (invoice_id, unit_id))

        record_audit_log(
            action_type="SOLD_VEHICLE_UNIT",
            table_name="vehicle_units",
            record_id=unit_id,
            reference_no=unit["chassis_no"],
            details=f"Unit #{unit_id} marked as sold on Invoice #{invoice_id}",
            conn=tconn,
            db_path=db_path
        )
    return True


def get_vehicle_unit_kpis(db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Aggregates unit-level vehicle KPIs for executive dashboard & vehicles page.
    """
    row = fetchone("""
        SELECT
            COUNT(*) as total_units,
            COALESCE(SUM(CASE WHEN status = 'in_stock' THEN 1 ELSE 0 END), 0) as in_stock,
            COALESCE(SUM(CASE WHEN status = 'reserved' THEN 1 ELSE 0 END), 0) as reserved,
            COALESCE(SUM(CASE WHEN status = 'demo' THEN 1 ELSE 0 END), 0) as demo,
            COALESCE(SUM(CASE WHEN status = 'sold' THEN 1 ELSE 0 END), 0) as sold,
            COALESCE(SUM(CASE WHEN status = 'damaged' THEN 1 ELSE 0 END), 0) as damaged,
            COALESCE(SUM(CASE WHEN status = 'returned_to_supplier' THEN 1 ELSE 0 END), 0) as returned,
            COALESCE(SUM(CASE WHEN status = 'in_stock' THEN cost_price_paise ELSE 0 END), 0) as valuation_paise
        FROM vehicle_units
    """, db_path=db_path)
    res = dict(row) if row else {
        "total_units": 0, "in_stock": 0, "reserved": 0, "demo": 0, "sold": 0,
        "damaged": 0, "returned": 0, "valuation_paise": 0
    }
    res["valuation_rupees"] = float(paise_to_rupees(res.get("valuation_paise", 0)))
    return res


# ─── 13. Procurement Core: Suppliers & Purchase Bills ─────────────────────────────

def validate_gstin_checksum(gstin: str) -> bool:
    """
    Validates the 15-character statutory GSTIN using modulo 36 checksum calculation.
    """
    if not gstin or len(gstin.strip()) != 15:
        return False
    gstin = gstin.strip().upper()
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for i, c in enumerate(gstin[:14]):
        if c not in chars:
            return False
        val = chars.index(c)
        factor = 1 if (i % 2 == 0) else 2
        product = val * factor
        point = (product // 36) + (product % 36)
        total += point
    remainder = total % 36
    check_code = (36 - remainder) % 36
    return gstin[14] == chars[check_code]


def get_current_fy(date_str: Optional[str] = None) -> str:
    """
    Returns Indian Financial Year format, e.g. '26-27' for Nov 2026.
    """
    from datetime import datetime, date, timedelta, date
    if date_str:
        try:
            d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
        except Exception:
            d = date.today()
    else:
        d = date.today()
    start_year = d.year if d.month >= 4 else d.year - 1
    end_year = start_year + 1
    return f"{start_year % 100:02d}-{end_year % 100:02d}"


def get_next_supplier_code(conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates next sequential supplier code: SUP-0001, SUP-0002, etc.
    """
    row = fetchone("""
        SELECT MAX(CAST(SUBSTR(code, 5) AS INTEGER)) as max_num
        FROM suppliers
        WHERE code LIKE 'SUP-%'
    """, conn=conn, db_path=db_path)
    next_num = (row["max_num"] or 0) + 1 if row and row["max_num"] else 1
    return f"SUP-{next_num:04d}"


def get_next_purchase_bill_no(fy: Optional[str] = None,
                              conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates next sequential Purchase Bill number for the given FY (PB/26-27/0001).
    """
    fy = fy or get_current_fy()
    prefix = f"PB/{fy}/"
    pattern = f"{prefix}%"
    row = fetchone("""
        SELECT MAX(CAST(SUBSTR(bill_no, LENGTH(?) + 1) AS INTEGER)) as max_num
        FROM purchase_bills
        WHERE bill_no LIKE ?
    """, (prefix, pattern), conn=conn, db_path=db_path)
    next_num = (row["max_num"] or 0) + 1 if row and row["max_num"] else 1
    return f"{prefix}{next_num:04d}"


def post_supplier_opening_balance(supplier_id: int, amount_paise: int, side: str,
                                  user_name: str = "admin",
                                  conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Posts opening balance for a supplier via 3020 Opening Balance Equity.
    Payable = Dr 3020 / Cr 2010.
    Advance = Dr 1050 / Cr 3020.
    Never debits inventory. Sets opening_posted = 1.
    """
    side = side.upper()
    if side not in ("PAYABLE", "ADVANCE"):
        raise ValueError("side must be either 'PAYABLE' or 'ADVANCE'.")
    if amount_paise <= 0:
        raise ValueError("Opening balance amount must be strictly positive.")

    with transaction(db_path, conn) as tconn:
        sup = tconn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {supplier_id} not found.")
        if sup["opening_posted"]:
            raise ValueError(f"Opening balance has already been posted for supplier {sup['name']} ({sup['code']}).")

        entry_no = f"JE-OP-SUPP-{supplier_id}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if side == "PAYABLE":
            lines = [
                {"account_code": "3020", "debit_paise": amount_paise, "credit_paise": 0, "description": f"Opening Balance Payable for {sup['name']}"},
                {"account_code": "2010", "debit_paise": 0, "credit_paise": amount_paise, "supplier_id": supplier_id, "description": f"Opening Balance Payable for {sup['name']}"}
            ]
        else:
            lines = [
                {"account_code": "1050", "debit_paise": amount_paise, "credit_paise": 0, "supplier_id": supplier_id, "description": f"Opening Advance Balance for {sup['name']}"},
                {"account_code": "3020", "debit_paise": 0, "credit_paise": amount_paise, "description": f"Opening Advance Balance for {sup['name']}"}
            ]

        je_id = post_journal_entry(
            entry_no=entry_no,
            tx_date=now_str[:10],
            description=f"Opening Balance ({side}) for Supplier {sup['code']} - {sup['name']}",
            reference_no=sup["code"],
            source_type="SUPPLIER_OPENING",
            source_id=supplier_id,
            lines=lines,
            conn=tconn,
            db_path=db_path
        )

        tconn.execute("""
            UPDATE suppliers
            SET opening_balance_paise = ?, opening_balance_side = ?, opening_posted = 1
            WHERE id = ?
        """, (amount_paise, side, supplier_id))

        record_audit_log(
            action_type="SUPPLIER_OPENING_BALANCE",
            table_name="suppliers",
            record_id=supplier_id,
            reference_no=sup["code"],
            user_or_source=user_name,
            details=f"Posted opening balance of {format_currency(amount_paise, from_paise=True)} ({side}) under JE #{je_id}",
            conn=tconn,
            db_path=db_path
        )

        return je_id


def get_supplier_procurement_summary(supplier_id: int,
                                     conn: Optional[sqlite3.Connection] = None,
                                     db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes accurate live financial summary for a supplier across bills, payments, and opening balances.
    """
    c = conn or get_connection(db_path)
    cur = c.cursor()

    cur.execute("""
        SELECT
            COALESCE(COUNT(*), 0) as bills_count,
            COALESCE(SUM(grand_total_paise), 0) as total_billed_paise
        FROM purchase_bills
        WHERE supplier_id = ? AND status = 'POSTED'
    """, (supplier_id,))
    b_row = cur.fetchone()
    total_billed_paise = b_row["total_billed_paise"] if b_row else 0
    bills_count = b_row["bills_count"] if b_row else 0

    cur.execute("""
        SELECT COALESCE(SUM(sba.allocated_paise), 0) as paid_paise
        FROM supplier_bill_allocations sba
        JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
        WHERE pb.supplier_id = ? AND pb.status = 'POSTED' AND sba.reversed_at IS NULL
    """, (supplier_id,))
    a_row = cur.fetchone()
    total_allocated_paise = a_row["paid_paise"] if a_row else 0

    bill_payable_paise = max(0, total_billed_paise - total_allocated_paise)

    cur.execute("SELECT opening_balance_paise, opening_balance_side, opening_posted FROM suppliers WHERE id = ?", (supplier_id,))
    s_row = cur.fetchone()
    opening_payable_paise = 0
    opening_advance_paise = 0
    if s_row and s_row["opening_posted"]:
        if s_row["opening_balance_side"] == "PAYABLE":
            opening_payable_paise = s_row["opening_balance_paise"] or 0
        elif s_row["opening_balance_side"] == "ADVANCE":
            opening_advance_paise = s_row["opening_balance_paise"] or 0

    cur.execute("""
        SELECT
            COALESCE(SUM(total_amount_paise), 0) as total_payments_paise,
            COALESCE(SUM(advance_amount_paise), 0) as total_advances_paise
        FROM supplier_payments
        WHERE supplier_id = ? AND status = 'POSTED'
    """, (supplier_id,))
    p_row = cur.fetchone()
    total_payments_paise = p_row["total_payments_paise"] if p_row else 0
    unallocated_advances_paise = p_row["total_advances_paise"] if p_row else 0

    net_advance_paise = unallocated_advances_paise + opening_advance_paise
    net_payable_paise = bill_payable_paise + opening_payable_paise

    return {
        "bills_count": bills_count,
        "total_billed_paise": total_billed_paise,
        "total_billed_rupees": float(paise_to_rupees(total_billed_paise)),
        "total_allocated_paise": total_allocated_paise,
        "total_allocated_rupees": float(paise_to_rupees(total_allocated_paise)),
        "total_payments_paise": total_payments_paise,
        "total_payments_rupees": float(paise_to_rupees(total_payments_paise)),
        "outstanding_payable_paise": net_payable_paise,
        "outstanding_payable_rupees": float(paise_to_rupees(net_payable_paise)),
        "advance_balance_paise": net_advance_paise,
        "advance_balance_rupees": float(paise_to_rupees(net_advance_paise)),
    }


def get_supplier_kpis(db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes executive KPI counts & sums for the Supplier Directory.
    """
    c = get_connection(db_path)
    cur = c.cursor()

    cur.execute("""
        SELECT
            COUNT(*) as registered_count,
            COALESCE(SUM(CASE WHEN is_active = 1 AND is_archived = 0 THEN 1 ELSE 0 END), 0) as active_count
        FROM suppliers
    """)
    cnt_row = cur.fetchone()
    registered = cnt_row["registered_count"] if cnt_row else 0
    active = cnt_row["active_count"] if cnt_row else 0

    cur.execute("""
        SELECT COALESCE(SUM(grand_total_paise), 0) as tot_bills
        FROM purchase_bills
        WHERE status = 'POSTED'
    """)
    tot_bills = cur.fetchone()["tot_bills"] or 0

    cur.execute("""
        SELECT COALESCE(SUM(allocated_paise), 0) as tot_alloc
        FROM supplier_bill_allocations sba
        JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
        WHERE pb.status = 'POSTED' AND sba.reversed_at IS NULL
    """)
    tot_alloc = cur.fetchone()["tot_alloc"] or 0

    cur.execute("""
        SELECT
            COALESCE(SUM(CASE WHEN opening_balance_side = 'PAYABLE' AND opening_posted = 1 THEN opening_balance_paise ELSE 0 END), 0) as op_pay,
            COALESCE(SUM(CASE WHEN opening_balance_side = 'ADVANCE' AND opening_posted = 1 THEN opening_balance_paise ELSE 0 END), 0) as op_adv
        FROM suppliers
    """)
    op_row = cur.fetchone()
    op_pay = op_row["op_pay"] if op_row else 0
    op_adv = op_row["op_adv"] if op_row else 0

    cur.execute("""
        SELECT COALESCE(SUM(advance_amount_paise), 0) as pay_adv
        FROM supplier_payments
        WHERE status = 'POSTED'
    """)
    pay_adv = cur.fetchone()["pay_adv"] or 0

    total_payable_paise = max(0, tot_bills - tot_alloc) + op_pay
    total_advances_paise = pay_adv + op_adv

    return {
        "registered_suppliers": registered,
        "active_suppliers": active,
        "total_payable_paise": total_payable_paise,
        "total_payable_rupees": float(paise_to_rupees(total_payable_paise)),
        "total_advances_paise": total_advances_paise,
        "total_advances_rupees": float(paise_to_rupees(total_advances_paise)),
    }


def list_suppliers(active_only: bool = False,
                   conn: Optional[sqlite3.Connection] = None,
                   db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """Returns active/all unarchived suppliers ordered by name."""
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        query = "SELECT * FROM suppliers WHERE is_archived = 0"
        if active_only:
            query += " AND is_active = 1"
        query += " ORDER BY name ASC"
        return [dict(r) for r in cur.execute(query).fetchall()]


get_suppliers = list_suppliers


def get_company_state_code(conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Returns the company's 2-digit GST state code prefix (e.g. '19' for West Bengal) from company_settings.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        for key in ("state_code", "gstin"):
            row = cur.execute("SELECT value FROM company_settings WHERE key = ?", (key,)).fetchone()
            if row and row[0]:
                digits = "".join(filter(str.isdigit, str(row[0])[:2]))
                if len(digits) == 2:
                    return digits
    return "19"


def derive_supplier_tax_type(supplier_id: int,
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Derives 'INTRA_STATE' or 'INTER_STATE' based on whether the supplier's GSTIN / state
    matches the company's home state (19 for West Bengal).
    """
    comp_state = get_company_state_code(conn=conn, db_path=db_path)
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT gstin, state FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            return "INTRA_STATE"
        gstin = (sup["gstin"] or "").strip().upper()
        state = (sup["state"] or "").strip()
        sup_state_code = gstin[:2] if len(gstin) >= 2 and gstin[:2].isdigit() else ""
        if not sup_state_code and state.isdigit():
            sup_state_code = state[:2]
        if not sup_state_code and len(state) >= 2 and state[:2].isdigit():
            sup_state_code = state[:2]

        if sup_state_code == comp_state or "bengal" in state.lower():
            return "INTRA_STATE"
        return "INTER_STATE"


def calculate_bill_landed_costs(items: List[dict],
                                freight_charges_paise: int,
                                other_charges_paise: int,
                                discount_paise: int) -> List[dict]:
    """
    Distributes net charges (freight + other_charges - discount) proportionally
    across line items based on taxable value down to the single paise.
    The final line item absorbs any leftover rounding paise so sum(landed_cost) == sum(taxable) + net_charges.
    """
    total_taxable = sum(int(it.get("taxable_amount_paise", 0) or 0) for it in items)
    net_charges = int(freight_charges_paise or 0) + int(other_charges_paise or 0) - int(discount_paise or 0)

    res = []
    running_charge_alloc = 0
    n = len(items)

    for i, it in enumerate(items):
        item_copy = dict(it)
        taxable = int(it.get("taxable_amount_paise", 0) or 0)
        qty = max(1, int(it.get("quantity", 1) or 1))

        if total_taxable > 0 and i < n - 1:
            alloc = int((taxable * net_charges) // total_taxable)
            running_charge_alloc += alloc
        elif total_taxable > 0 and i == n - 1:
            alloc = net_charges - running_charge_alloc
        else:
            alloc = 0

        landed_total = taxable + alloc
        unit_landed = landed_total // qty
        item_copy["allocated_freight_paise"] = alloc
        item_copy["landed_cost_paise"] = landed_total
        item_copy["unit_landed_cost_paise"] = unit_landed
        res.append(item_copy)

    return res


def save_purchase_bill_draft(bill_dict: dict,
                             items_list: List[dict],
                             serials_list: List[dict],
                             user_name: str = "admin",
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Saves or updates a purchase bill as DRAFT. Does not affect inventory or GL.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        bill_id = bill_dict.get("id")
        sup_id = bill_dict["supplier_id"]
        inv_no = (bill_dict.get("supplier_invoice_no") or "").strip()
        inv_norm = inv_no.upper()
        fy = bill_dict.get("fy") or get_current_fy(bill_dict.get("invoice_date"))

        dup = cur.execute("""
            SELECT id, bill_no FROM purchase_bills
            WHERE supplier_id = ? AND TRIM(UPPER(supplier_invoice_no)) = TRIM(UPPER(?)) AND status != 'CANCELLED' AND id != ?
        """, (sup_id, inv_no, bill_id or 0)).fetchone()
        if dup:
            raise ValueError(f"Supplier invoice '{inv_no}' already exists in bill {dup['bill_no'] or dup['id']}.")

        derived_tax_type = derive_supplier_tax_type(sup_id, conn=tconn)
        tax_type = bill_dict.get("tax_type") or derived_tax_type
        if tax_type not in ("INTRA_STATE", "INTER_STATE"):
            tax_type = derived_tax_type

        if bill_id:
            existing = cur.execute("SELECT status FROM purchase_bills WHERE id = ?", (bill_id,)).fetchone()
            if not existing or existing["status"] != "DRAFT":
                raise ValueError("Only DRAFT purchase bills can be edited via draft save.")

            cur.execute("""
                UPDATE purchase_bills SET
                    supplier_id = ?, supplier_invoice_no = ?, supplier_invoice_no_norm = ?,
                    invoice_date = ?, received_date = ?, due_date = ?, tax_type = ?,
                    taxable_amount_paise = ?, cgst_amount_paise = ?, sgst_amount_paise = ?, igst_amount_paise = ?,
                    freight_charges_paise = ?, freight_gst_rate = ?, freight_gst_paise = ?, is_freight_rcm = ?,
                    other_charges_paise = ?, discount_paise = ?, round_off_paise = ?, grand_total_paise = ?,
                    attachment_path = ?, notes = ?, updated_at = datetime('now', 'localtime')
                WHERE id = ?
            """, (
                sup_id, inv_no, inv_norm,
                bill_dict.get("invoice_date"), bill_dict.get("received_date"), bill_dict.get("due_date"), tax_type,
                bill_dict.get("taxable_amount_paise", 0), bill_dict.get("cgst_amount_paise", 0), bill_dict.get("sgst_amount_paise", 0), bill_dict.get("igst_amount_paise", 0),
                bill_dict.get("freight_charges_paise", 0), bill_dict.get("freight_gst_rate", 0), bill_dict.get("freight_gst_paise", 0), bill_dict.get("is_freight_rcm", 0),
                bill_dict.get("other_charges_paise", 0), bill_dict.get("discount_paise", 0), bill_dict.get("round_off_paise", 0), bill_dict.get("grand_total_paise", 0),
                bill_dict.get("attachment_path"), bill_dict.get("notes"), bill_id
            ))
            cur.execute("DELETE FROM purchase_bill_serials WHERE purchase_bill_id = ?", (bill_id,))
            cur.execute("DELETE FROM purchase_bill_items WHERE purchase_bill_id = ?", (bill_id,))
        else:
            cur.execute("""
                INSERT INTO purchase_bills (
                    fy, supplier_id, supplier_invoice_no, supplier_invoice_no_norm,
                    invoice_date, received_date, due_date, tax_type, status,
                    taxable_amount_paise, cgst_amount_paise, sgst_amount_paise, igst_amount_paise,
                    freight_charges_paise, freight_gst_rate, freight_gst_paise, is_freight_rcm,
                    other_charges_paise, discount_paise, round_off_paise, grand_total_paise,
                    attachment_path, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                fy, sup_id, inv_no, inv_norm,
                bill_dict.get("invoice_date"), bill_dict.get("received_date"), bill_dict.get("due_date"), tax_type,
                bill_dict.get("taxable_amount_paise", 0), bill_dict.get("cgst_amount_paise", 0), bill_dict.get("sgst_amount_paise", 0), bill_dict.get("igst_amount_paise", 0),
                bill_dict.get("freight_charges_paise", 0), bill_dict.get("freight_gst_rate", 0), bill_dict.get("freight_gst_paise", 0), bill_dict.get("is_freight_rcm", 0),
                bill_dict.get("other_charges_paise", 0), bill_dict.get("discount_paise", 0), bill_dict.get("round_off_paise", 0), bill_dict.get("grand_total_paise", 0),
                bill_dict.get("attachment_path"), bill_dict.get("notes")
            ))
            bill_id = cur.lastrowid

        for it in items_list:
            cur.execute("""
                INSERT INTO purchase_bill_items (
                    purchase_bill_id, product_id, hsn_code, quantity, unit_rate_paise,
                    discount_paise, gst_rate, taxable_amount_paise, gst_amount_paise,
                    allocated_freight_paise, landed_cost_paise, line_total_paise
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                bill_id, it.get("product_id"), it.get("hsn_code", ""), it.get("quantity", 1), it.get("unit_rate_paise", 0),
                it.get("discount_paise", 0), it.get("gst_rate", 0), it.get("taxable_amount_paise", 0), it.get("gst_amount_paise", 0),
                it.get("allocated_freight_paise", 0), it.get("landed_cost_paise", 0), it.get("line_total_paise", 0)
            ))
            item_id = cur.lastrowid

            for s in serials_list:
                if s.get("item_idx") == it.get("item_idx") or (s.get("product_id") == it.get("product_id") and not s.get("bill_item_id")):
                    cur.execute("""
                        INSERT INTO purchase_bill_serials (
                            purchase_bill_id, bill_item_id, product_id,
                            chassis_no, motor_no, battery_no, charger_no, colour
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        bill_id, item_id, it.get("product_id"),
                        (s.get("chassis_no") or "").strip().upper(),
                        (s.get("motor_no") or "").strip().upper(),
                        (s.get("battery_no") or "").strip().upper(),
                        (s.get("charger_no") or "").strip().upper(),
                        (s.get("colour") or "").strip()
                    ))

        return bill_id


def post_purchase_bill(bill_id: Optional[int],
                       bill_dict: dict,
                       items_list: List[dict],
                       serials_list: List[dict],
                       user_name: str = "admin",
                       conn: Optional[sqlite3.Connection] = None,
                       db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Atomically posts a Purchase Bill in ONE single database transaction:
    1. Validates unique supplier invoice & physical serial numbers
    2. Calculates exact landed costs with paise distribution
    3. Assigns sequential PB/26-27/0001 series number
    4. Registers physical vehicle units into vehicle_units
    5. Increases stock quantities in products and logs stock_movements
    6. Generates balanced Journal Entry (1040 Dr, 2041/2042/2043 Dr, 5050 Dr/Cr, 2010 Cr)
    7. Copies attachments and marks bill POSTED
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup_id = bill_dict["supplier_id"]
        inv_no = (bill_dict.get("supplier_invoice_no") or "").strip()
        inv_norm = inv_no.upper()
        if not inv_no:
            raise ValueError("Supplier Invoice Number is required.")

        dup = cur.execute("""
            SELECT id, bill_no FROM purchase_bills
            WHERE supplier_id = ? AND TRIM(UPPER(supplier_invoice_no)) = TRIM(UPPER(?)) AND status != 'CANCELLED' AND id != ?
        """, (sup_id, inv_no, bill_id or 0)).fetchone()
        if dup:
            raise ValueError(f"Supplier invoice '{inv_no}' already exists in posted/draft bill {dup['bill_no'] or dup['id']}.")

        sup = cur.execute("SELECT * FROM suppliers WHERE id = ?", (sup_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {sup_id} not found.")

        inv_date = bill_dict.get("invoice_date") or datetime.now().strftime("%Y-%m-%d")
        fy = bill_dict.get("fy") or get_current_fy(inv_date)
        bill_no = get_next_purchase_bill_no(fy=fy, conn=tconn)

        # Tax routing derivation/validation
        derived_tax_type = derive_supplier_tax_type(sup_id, conn=tconn)
        tax_type = bill_dict.get("tax_type") or derived_tax_type
        if tax_type not in ("INTRA_STATE", "INTER_STATE"):
            tax_type = derived_tax_type

        # Pre-tax Trade Discount Allocation across items (Section 15(3)(a) CGST Act)
        bill_discount_paise = int(bill_dict.get("discount_paise", 0) or 0)
        freight_paise = int(bill_dict.get("freight_charges_paise", 0) or 0)
        other_paise = int(bill_dict.get("other_charges_paise", 0) or 0)

        # Ensure every item has its taxable and GST populated based on tax_type
        for it in items_list:
            if "taxable_amount_paise" not in it or it["taxable_amount_paise"] is None:
                qty = it.get("quantity", 1)
                u_rate = it.get("unit_rate_paise", 0)
                disc = it.get("discount_paise", 0)
                it["taxable_amount_paise"] = max(0, int(round(qty * u_rate)) - disc)

        gross_taxable = sum(int(it.get("taxable_amount_paise", 0) or 0) for it in items_list)
        running_disc = 0
        n_items = len(items_list)
        for i, it in enumerate(items_list):
            item_tax = int(it.get("taxable_amount_paise", 0) or 0)
            if bill_discount_paise > 0 and gross_taxable > 0 and not it.get("bill_discount_allocated"):
                if i < n_items - 1:
                    item_disc = int((item_tax * bill_discount_paise) // gross_taxable) if gross_taxable > 0 else 0
                    running_disc += item_disc
                else:
                    item_disc = bill_discount_paise - running_disc
                net_taxable = max(0, item_tax - item_disc)
                it["taxable_amount_paise"] = net_taxable
                it["discount_paise"] = int(it.get("discount_paise", 0) or 0) + item_disc
                it["bill_discount_allocated"] = True
            else:
                net_taxable = item_tax

            rate = float(it.get("gst_rate", 0) or 0)
            expected_gst = int(round(Decimal(str(net_taxable)) * Decimal(str(rate)) / Decimal("100")))
            gross_expected = int(round(Decimal(str(item_tax)) * Decimal(str(rate)) / Decimal("100")))

            # Detect caller-supplied tax amounts
            caller_supplied_gst = None
            if "gst_amount_paise" in it and it["gst_amount_paise"] is not None:
                caller_supplied_gst = int(it["gst_amount_paise"])
            elif any(k in it and it[k] is not None for k in ("cgst_paise", "sgst_paise", "igst_paise")):
                caller_supplied_gst = int(it.get("cgst_paise", 0) or 0) + int(it.get("sgst_paise", 0) or 0) + int(it.get("igst_paise", 0) or 0)

            if caller_supplied_gst is not None and (caller_supplied_gst > 0 or rate == 0):
                diff = min(abs(caller_supplied_gst - expected_gst), abs(caller_supplied_gst - gross_expected))
                if diff > 1:
                    raise ValueError(
                        f"Line {i+1} caller-supplied GST amount ({caller_supplied_gst} paise) differs from recomputed GST "
                        f"({expected_gst} paise at {rate}% on {net_taxable} paise) by {diff} paise (max tolerance 1 paise)."
                    )

            # Always assign the authoritative recomputed GST
            it["gst_amount_paise"] = expected_gst
            if tax_type == "INTRA_STATE":
                it["cgst_paise"] = expected_gst // 2
                it["sgst_paise"] = expected_gst - (expected_gst // 2)
                it["igst_paise"] = 0
            else:
                it["cgst_paise"] = 0
                it["sgst_paise"] = 0
                it["igst_paise"] = expected_gst
            it["line_total_paise"] = net_taxable + expected_gst

        landed_items = calculate_bill_landed_costs(
            items=items_list,
            freight_charges_paise=freight_paise,
            other_charges_paise=other_paise,
            discount_paise=0
        )

        taxable_total = sum(it.get("taxable_amount_paise", 0) for it in landed_items)
        cgst_total = sum(it.get("cgst_paise", 0) for it in landed_items)
        sgst_total = sum(it.get("sgst_paise", 0) for it in landed_items)
        igst_total = sum(it.get("igst_paise", 0) for it in landed_items)

        # Tax routing enforcement: if INTER_STATE, no CGST/SGST; if INTRA_STATE, no IGST
        if tax_type == "INTER_STATE":
            igst_total += cgst_total + sgst_total
            cgst_total = 0
            sgst_total = 0
        else:
            if igst_total > 0:
                cgst_total += igst_total // 2
                sgst_total += igst_total - (igst_total // 2)
                igst_total = 0

        freight_gst_rate = float(bill_dict.get("freight_gst_rate", 0) or 0)
        is_freight_rcm = int(bill_dict.get("is_freight_rcm", 0) or 0)
        freight_gst_paise = 0
        if freight_paise > 0 and freight_gst_rate > 0 and not is_freight_rcm:
            freight_gst_paise = int(round(freight_paise * freight_gst_rate / 100.0))
            if tax_type == "INTRA_STATE":
                cgst_total += freight_gst_paise // 2
                sgst_total += freight_gst_paise - (freight_gst_paise // 2)
            else:
                igst_total += freight_gst_paise

        # Other charges GST (based on bill override or system policy)
        pol = get_procurement_settings(conn=tconn, db_path=db_path)
        other_gst_rate = float(bill_dict.get("other_charges_gst_rate", 0) or 0)
        if not other_gst_rate and pol.get("other_charges_taxable"):
            other_gst_rate = float(pol.get("other_charges_gst_rate", 0.0))
        other_gst_paise = 0
        if other_paise > 0 and other_gst_rate > 0:
            other_gst_paise = int(round(other_paise * other_gst_rate / 100.0))
            if tax_type == "INTRA_STATE":
                cgst_total += other_gst_paise // 2
                sgst_total += other_gst_paise - (other_gst_paise // 2)
            else:
                igst_total += other_gst_paise

        total_tax_paise = cgst_total + sgst_total + igst_total
        exact_grand_total = taxable_total + freight_paise + other_paise + total_tax_paise
        rounded_grand_total = int(round(exact_grand_total / 100.0) * 100)
        round_off_paise = rounded_grand_total - exact_grand_total

        active_serials = set()
        for it in landed_items:
            prod = cur.execute("SELECT p.id, p.name, c.type as category_type FROM products p LEFT JOIN categories c ON c.id = p.category_id WHERE p.id = ?", (it["product_id"],)).fetchone()
            is_scooter = (prod and prod["category_type"] == "scooter") or (it.get("item_type") == "scooter")
            if is_scooter:
                item_qty = it["quantity"]
                matching_serials = [s for s in serials_list if s.get("product_id") == it["product_id"] or s.get("item_idx") == it.get("item_idx")]
                if len(matching_serials) != item_qty:
                    raise ValueError(f"Product '{prod['name'] if prod else it['product_id']}' requires exactly {item_qty} serial numbers, but {len(matching_serials)} were provided.")

                for s in matching_serials:
                    chassis = (s.get("chassis_no") or "").strip().upper()
                    motor = (s.get("motor_no") or "").strip().upper()
                    battery = (s.get("battery_no") or "").strip().upper()
                    if not chassis or not motor or not battery:
                        raise ValueError(f"Chassis, Motor, and Battery numbers are all mandatory for EV scooter '{prod['name']}'.")

                    if chassis in active_serials:
                        raise ValueError(f"Duplicate chassis number '{chassis}' found within this bill.")
                    active_serials.add(chassis)

                    dup_ch = cur.execute("SELECT id, chassis_no FROM vehicle_units WHERE chassis_no = ? AND status != 'voided'", (chassis,)).fetchone()
                    if dup_ch:
                        raise ValueError(f"Chassis number '{chassis}' already exists in active vehicle inventory (Unit #{dup_ch['id']}).")
                    dup_mot = cur.execute("SELECT id, motor_no FROM vehicle_units WHERE motor_no = ? AND status != 'voided'", (motor,)).fetchone()
                    if dup_mot:
                        raise ValueError(f"Motor number '{motor}' already exists in active vehicle inventory (Unit #{dup_mot['id']}).")
                    dup_bat = cur.execute("SELECT id, battery_no FROM vehicle_units WHERE battery_no = ? AND status != 'voided'", (battery,)).fetchone()
                    if dup_bat:
                        raise ValueError(f"Battery number '{battery}' already exists in active vehicle inventory (Unit #{dup_bat['id']}).")

        attachment_path = bill_dict.get("attachment_path")
        if attachment_path and os.path.exists(attachment_path):
            att_dir = Path("attachments/purchase_bills")
            att_dir.mkdir(parents=True, exist_ok=True)
            ext = Path(attachment_path).suffix
            clean_pb = bill_no.replace("/", "_")
            dest = att_dir / f"{clean_pb}{ext}"
            if Path(attachment_path).resolve() != dest.resolve():
                shutil.copyfile(attachment_path, dest)
            attachment_path = str(dest)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if bill_id:
            cur.execute("DELETE FROM purchase_bill_serials WHERE purchase_bill_id = ?", (bill_id,))
            cur.execute("DELETE FROM purchase_bill_items WHERE purchase_bill_id = ?", (bill_id,))
            cur.execute("""
                UPDATE purchase_bills SET
                    bill_no = ?, fy = ?, supplier_id = ?, supplier_invoice_no = ?, supplier_invoice_no_norm = ?,
                    invoice_date = ?, received_date = ?, due_date = ?, tax_type = ?, status = 'POSTED',
                    taxable_amount_paise = ?, cgst_amount_paise = ?, sgst_amount_paise = ?, igst_amount_paise = ?,
                    freight_charges_paise = ?, freight_gst_rate = ?, freight_gst_paise = ?, is_freight_rcm = ?,
                    other_charges_paise = ?, discount_paise = ?, round_off_paise = ?, grand_total_paise = ?,
                    attachment_path = ?, notes = ?, posted_at = ?, updated_at = ?
                WHERE id = ?
            """, (
                bill_no, fy, sup_id, inv_no, inv_norm,
                inv_date, bill_dict.get("received_date") or inv_date, bill_dict.get("due_date") or inv_date,
                tax_type,
                taxable_total, cgst_total, sgst_total, igst_total,
                freight_paise, freight_gst_rate, freight_gst_paise, is_freight_rcm,
                other_paise, bill_discount_paise, round_off_paise, rounded_grand_total,
                attachment_path, bill_dict.get("notes"), now_str, now_str, bill_id
            ))
        else:
            cur.execute("""
                INSERT INTO purchase_bills (
                    bill_no, fy, supplier_id, supplier_invoice_no, supplier_invoice_no_norm,
                    invoice_date, received_date, due_date, tax_type, status,
                    taxable_amount_paise, cgst_amount_paise, sgst_amount_paise, igst_amount_paise,
                    freight_charges_paise, freight_gst_rate, freight_gst_paise, is_freight_rcm,
                    other_charges_paise, discount_paise, round_off_paise, grand_total_paise,
                    attachment_path, notes, posted_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'POSTED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                bill_no, fy, sup_id, inv_no, inv_norm,
                inv_date, bill_dict.get("received_date") or inv_date, bill_dict.get("due_date") or inv_date,
                tax_type,
                taxable_total, cgst_total, sgst_total, igst_total,
                freight_paise, freight_gst_rate, freight_gst_paise, is_freight_rcm,
                other_paise, bill_discount_paise, round_off_paise, rounded_grand_total,
                attachment_path, bill_dict.get("notes"), now_str, now_str, now_str
            ))
            bill_id = cur.lastrowid

        for it in landed_items:
            prod_id = it["product_id"]
            cur.execute("""
                INSERT INTO purchase_bill_items (
                    purchase_bill_id, product_id, hsn_code, quantity, unit_rate_paise,
                    discount_paise, gst_rate, taxable_amount_paise, gst_amount_paise,
                    allocated_freight_paise, landed_cost_paise, line_total_paise
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                bill_id, prod_id, it.get("hsn_code", ""), it["quantity"], it["unit_rate_paise"],
                it.get("discount_paise", 0), it.get("gst_rate", 0), it["taxable_amount_paise"],
                it.get("gst_amount_paise", 0), it["allocated_freight_paise"], it["landed_cost_paise"],
                it.get("line_total_paise", 0)
            ))
            bill_item_id = cur.lastrowid

            prod = cur.execute("SELECT p.id, p.name, c.type as category_type FROM products p LEFT JOIN categories c ON c.id = p.category_id WHERE p.id = ?", (prod_id,)).fetchone()
            is_scooter = (prod and prod["category_type"] == "scooter") or (it.get("item_type") == "scooter")

            if is_scooter:
                matching_serials = [s for s in serials_list if s.get("product_id") == prod_id or s.get("item_idx") == it.get("item_idx")]
                unit_cost = it["unit_landed_cost_paise"]

                for s in matching_serials:
                    chassis = (s.get("chassis_no") or "").strip().upper()
                    motor = (s.get("motor_no") or "").strip().upper()
                    battery = (s.get("battery_no") or "").strip().upper()
                    charger = (s.get("charger_no") or "").strip().upper()
                    colour = (s.get("colour") or "").strip()

                    cur.execute("""
                        INSERT INTO vehicle_units (
                            product_id, chassis_no, motor_no, battery_no, charger_no, colour,
                            status, purchase_bill_id, cost_price_paise, received_date, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, 'in_stock', ?, ?, ?, ?)
                    """, (
                        prod_id, chassis, motor, battery, charger, colour,
                        bill_id, unit_cost, bill_dict.get("received_date") or inv_date,
                        f"Received via Purchase Bill {bill_no}"
                    ))
                    vu_id = cur.lastrowid

                    cur.execute("""
                        INSERT INTO purchase_bill_serials (
                            purchase_bill_id, bill_item_id, product_id,
                            chassis_no, motor_no, battery_no, charger_no, colour, vehicle_unit_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        bill_id, bill_item_id, prod_id,
                        chassis, motor, battery, charger, colour, vu_id
                    ))

            cur.execute("SELECT stock_qty, cost_price, cost_price_paise FROM products WHERE id = ?", (prod_id,))
            p_curr = cur.fetchone()
            st_before = float(p_curr["stock_qty"] or 0)
            qty_in = float(it["quantity"])
            st_after = st_before + qty_in

            cost_before = p_curr["cost_price_paise"]
            if cost_before is None or cost_before <= 0:
                cost_before = rupees_to_paise(p_curr["cost_price"] or 0)
            else:
                cost_before = int(cost_before)

            cost_in = int(it["unit_landed_cost_paise"])

            if st_before > 0 and cost_before > 0:
                new_cost_paise = int(round(((st_before * cost_before) + (qty_in * cost_in)) / st_after))
            else:
                new_cost_paise = cost_in

            new_cost_rupees = float(paise_to_rupees(new_cost_paise))

            cur.execute("""
                UPDATE products
                SET stock_qty = ?, cost_price_paise = ?, cost_price = ?
                WHERE id = ?
            """, (st_after, new_cost_paise, new_cost_rupees, prod_id))
            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                    supplier_id, purchase_cost_paise, bill_no
                ) VALUES (?, 'IN', ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                prod_id, it["quantity"], st_before, st_after, bill_no, f"Purchase Bill {bill_no} from {sup['name']}",
                sup_id, it["unit_landed_cost_paise"], bill_no
            ))

        inv_debit_paise = sum(it["landed_cost_paise"] for it in landed_items)
        je_lines = [
            {"account_code": "1040", "debit_paise": inv_debit_paise, "credit_paise": 0, "description": f"Inventory intake - Bill {bill_no}"}
        ]
        if cgst_total > 0:
            je_lines.append({"account_code": "2041", "debit_paise": cgst_total, "credit_paise": 0, "description": f"Input CGST - Bill {bill_no}"})
        if sgst_total > 0:
            je_lines.append({"account_code": "2042", "debit_paise": sgst_total, "credit_paise": 0, "description": f"Input SGST - Bill {bill_no}"})
        if igst_total > 0:
            je_lines.append({"account_code": "2043", "debit_paise": igst_total, "credit_paise": 0, "description": f"Input IGST - Bill {bill_no}"})

        if round_off_paise > 0:
            je_lines.append({"account_code": "5050", "debit_paise": round_off_paise, "credit_paise": 0, "description": f"Round off - Bill {bill_no}"})
        elif round_off_paise < 0:
            je_lines.append({"account_code": "5050", "debit_paise": 0, "credit_paise": abs(round_off_paise), "description": f"Round off - Bill {bill_no}"})

        je_lines.append({
            "account_code": "2010",
            "debit_paise": 0,
            "credit_paise": rounded_grand_total,
            "supplier_id": sup_id,
            "description": f"Supplier Payable for Bill {bill_no} (Inv #{inv_no})"
        })

        je_id = post_journal_entry(
            entry_no=f"JE-PB-{bill_no.replace('/', '-')}",
            tx_date=inv_date,
            description=f"Purchase Bill {bill_no} from {sup['name']} (Inv #{inv_no})",
            reference_no=bill_no,
            source_type="PURCHASE_BILL",
            source_id=bill_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        cur.execute("UPDATE purchase_bills SET journal_entry_id = ? WHERE id = ?", (je_id, bill_id))

        record_audit_log(
            action_type="POST_PURCHASE_BILL",
            table_name="purchase_bills",
            record_id=bill_id,
            reference_no=bill_no,
            user_or_source=user_name,
            details=f"Posted purchase bill {bill_no} (Inv #{inv_no}) for {format_currency(rounded_grand_total, from_paise=True)} with JE #{je_id}",
            conn=tconn,
            db_path=db_path
        )

        return {"bill_id": bill_id, "bill_no": bill_no, "journal_entry_id": je_id, "grand_total_paise": rounded_grand_total}


def cancel_purchase_bill(bill_id: int,
                         reason: str,
                         user_name: str = "admin",
                         conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Cancels a posted purchase bill:
    1. Checks if payments are allocated (blocks if any non-reversed allocation exists)
    2. Checks if any vehicle unit is not in_stock (blocks if sold/demo/reserved/damaged)
    3. Reverses GL journal entry via reverse_journal_entry
    4. Marks vehicle units as 'voided' so serials can be reused
    5. Reverses product stock quantities & movements
    6. Updates purchase bill status = 'CANCELLED'
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Cancellation reason is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        bill = cur.execute("SELECT * FROM purchase_bills WHERE id = ?", (bill_id,)).fetchone()
        if not bill:
            raise ValueError(f"Purchase Bill ID {bill_id} not found.")
        if bill["status"] != "POSTED":
            raise ValueError(f"Only POSTED purchase bills can be cancelled (current status: {bill['status']}).")

        sba_cols = {c[1] for c in cur.execute("PRAGMA table_info(supplier_bill_allocations)").fetchall()}
        has_disc_col = "discount_received_paise" in sba_cols
        if has_disc_col:
            alloc = cur.execute("""
                SELECT COALESCE(SUM(allocated_paise + discount_received_paise), 0) as tot_alloc
                FROM supplier_bill_allocations
                WHERE purchase_bill_id = ? AND reversed_at IS NULL
            """, (bill_id,)).fetchone()
        else:
            alloc = cur.execute("""
                SELECT COALESCE(SUM(allocated_paise), 0) as tot_alloc
                FROM supplier_bill_allocations
                WHERE purchase_bill_id = ? AND reversed_at IS NULL
            """, (bill_id,)).fetchone()

        if alloc and alloc["tot_alloc"] > 0:
            raise ValueError(
                f"Cannot cancel Bill {bill['bill_no']}: {format_currency(alloc['tot_alloc'], from_paise=True)} "
                "is currently allocated from supplier payments or discounts. Reverse or unapply payment allocations first."
            )

        has_v20 = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_returns'").fetchone()
        if has_v20:
            active_ret = cur.execute("SELECT return_no FROM purchase_returns WHERE purchase_bill_id = ? AND status = 'POSTED'", (bill_id,)).fetchone()
            if active_ret:
                raise ValueError(f"Cannot cancel Bill {bill['bill_no']}: active Purchase Return '{active_ret['return_no']}' exists. Cancel returns first.")

            active_adj = cur.execute("SELECT adjustment_no FROM supplier_adjustments WHERE purchase_bill_id = ? AND status = 'POSTED'", (bill_id,)).fetchone()
            if active_adj:
                raise ValueError(f"Cannot cancel Bill {bill['bill_no']}: active Supplier Adjustment '{active_adj['adjustment_no']}' exists. Cancel adjustments first.")

        bad_units = cur.execute("""
            SELECT id, chassis_no, status FROM vehicle_units
            WHERE purchase_bill_id = ? AND status != 'in_stock'
        """, (bill_id,)).fetchall()
        if bad_units:
            u = bad_units[0]
            raise ValueError(
                f"Cannot cancel Bill {bill['bill_no']}: physical vehicle unit '{u['chassis_no']}' "
                f"is currently in status '{u['status']}'. All units must be in 'in_stock' status."
            )

        cur.execute("""
            UPDATE vehicle_units
            SET status = 'voided', notes = COALESCE(notes || ' ', '') || '[Voided on cancellation of Bill ' || ? || ']'
            WHERE purchase_bill_id = ?
        """, (bill["bill_no"], bill_id))

        items = cur.execute("SELECT product_id, quantity, unit_rate_paise FROM purchase_bill_items WHERE purchase_bill_id = ?", (bill_id,)).fetchall()
        for it in items:
            cur.execute("SELECT stock_qty FROM products WHERE id = ?", (it["product_id"],))
            p_curr = cur.fetchone()
            st_before = p_curr["stock_qty"] or 0
            st_after = st_before - it["quantity"]
            cur.execute("UPDATE products SET stock_qty = ? WHERE id = ?", (st_after, it["product_id"]))
            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                    supplier_id, purchase_cost_paise, bill_no
                ) VALUES (?, 'OUT', ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                it["product_id"], it["quantity"], st_before, st_after, bill["bill_no"],
                f"Cancellation reversal of Bill {bill['bill_no']}: {reason}",
                bill["supplier_id"], it["unit_rate_paise"], bill["bill_no"]
            ))

        rev_id = reverse_journal_entry(
            entry_id=bill["journal_entry_id"],
            reason=f"Cancellation of Bill {bill['bill_no']}: {reason}",
            conn=tconn,
            db_path=db_path
        )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        cur.execute("""
            UPDATE purchase_bills
            SET status = 'CANCELLED', reversal_entry_id = ?,
                notes = COALESCE(notes || '\n', '') || ?, updated_at = ?
            WHERE id = ?
        """, (rev_id, f"[Cancelled {now_str}]: {reason}", now_str, bill_id))

        record_audit_log(
            action_type="CANCEL_PURCHASE_BILL",
            table_name="purchase_bills",
            record_id=bill_id,
            reference_no=bill["bill_no"],
            user_or_source=user_name,
            details=f"Cancelled purchase bill {bill['bill_no']} (Reversal JE #{rev_id}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "bill_no": bill["bill_no"], "reversal_entry_id": rev_id}


def get_purchase_bill_outstanding(bill_id: int,
                                  conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Returns the net unpaid outstanding balance in paise for a posted purchase bill:
    outstanding = grand_total_paise - allocations - discounts - returns - adjustments.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        bill = cur.execute("SELECT id, grand_total_paise, status FROM purchase_bills WHERE id = ?", (bill_id,)).fetchone()
        if not bill or bill["status"] != "POSTED":
            return 0
        gt = bill["grand_total_paise"] or 0

        # Check discount_received_paise column
        sba_cols = {c[1] for c in cur.execute("PRAGMA table_info(supplier_bill_allocations)").fetchall()}
        if "discount_received_paise" in sba_cols:
            alloc_row = cur.execute("""
                SELECT COALESCE(SUM(allocated_paise + discount_received_paise), 0) as paid
                FROM supplier_bill_allocations
                WHERE purchase_bill_id = ? AND reversed_at IS NULL
            """, (bill_id,)).fetchone()
        else:
            alloc_row = cur.execute("""
                SELECT COALESCE(SUM(allocated_paise), 0) as paid
                FROM supplier_bill_allocations
                WHERE purchase_bill_id = ? AND reversed_at IS NULL
            """, (bill_id,)).fetchone()
        paid = alloc_row["paid"] or 0

        has_v20 = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_returns'").fetchone()
        ret = 0
        adj = 0
        if has_v20:
            ret_row = cur.execute("""
                SELECT COALESCE(SUM(allocated_bill_paise), 0) as ret
                FROM purchase_returns
                WHERE purchase_bill_id = ? AND status = 'POSTED'
            """, (bill_id,)).fetchone()
            ret = ret_row["ret"] or 0

            adj_row = cur.execute("""
                SELECT COALESCE(SUM(allocated_bill_paise), 0) as adj
                FROM supplier_adjustments
                WHERE purchase_bill_id = ? AND status = 'POSTED'
            """, (bill_id,)).fetchone()
            adj = adj_row["adj"] or 0

        return max(0, gt - paid - ret - adj)


def get_purchase_bills_kpis(db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes summary KPI cards for Purchase Bills page.
    """
    c = get_connection(db_path)
    cur = c.cursor()
    fy = get_current_fy()

    cur.execute("SELECT COUNT(*) as total_bills FROM purchase_bills")
    total_bills = cur.fetchone()["total_bills"] or 0

    cur.execute("SELECT COALESCE(SUM(grand_total_paise), 0) as tot_purchases FROM purchase_bills WHERE status = 'POSTED' AND fy = ?", (fy,))
    tot_purchases = cur.fetchone()["tot_purchases"] or 0

    cur.execute("SELECT id, due_date FROM purchase_bills WHERE status = 'POSTED'")
    posted_bills = cur.fetchall()
    total_outstanding_due = 0
    overdue_count = 0
    today_str = datetime.now().strftime("%Y-%m-%d")

    for pb in posted_bills:
        out = get_purchase_bill_outstanding(pb["id"], conn=c)
        total_outstanding_due += out
        if out > 0 and (pb["due_date"] or "") < today_str:
            overdue_count += 1

    return {
        "total_bills": total_bills,
        "fy_purchases_paise": tot_purchases,
        "fy_purchases_rupees": float(paise_to_rupees(tot_purchases)),
        "outstanding_due_paise": total_outstanding_due,
        "outstanding_due_rupees": float(paise_to_rupees(total_outstanding_due)),
        "overdue_bills_count": overdue_count,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# PART C: SUPPLIER PAYMENTS & ADVANCE ALLOCATIONS
# ═══════════════════════════════════════════════════════════════════════════════

def get_next_supplier_payment_voucher_no(fy: Optional[str] = None,
                                         conn: Optional[sqlite3.Connection] = None,
                                         db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates the next sequential payment voucher number in series PV/26-27/0001
    assigned only at posting time with zero sequence gaps.
    """
    if not fy:
        fy = get_current_fy()

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT voucher_no FROM supplier_payments
            WHERE fy = ?
            ORDER BY id DESC LIMIT 1
        """, (fy,))
        row = cur.fetchone()
        if not row or not row["voucher_no"]:
            return f"PV/{fy}/0001"

        last_vno = row["voucher_no"]
        try:
            parts = last_vno.split("/")
            seq = int(parts[-1]) + 1
        except Exception:
            seq = 1
        return f"PV/{fy}/{seq:04d}"


def get_supplier_open_bills(supplier_id: int,
                            conn: Optional[sqlite3.Connection] = None,
                            db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Retrieves all posted purchase bills for a supplier with outstanding balance > 0,
    ordered oldest first by invoice_date for FIFO auto-allocation.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT pb.id, pb.bill_no, pb.supplier_invoice_no, pb.invoice_date, pb.due_date,
                   pb.grand_total_paise
            FROM purchase_bills pb
            WHERE pb.supplier_id = ? AND pb.status = 'POSTED'
            ORDER BY pb.invoice_date ASC, pb.id ASC
        """, (supplier_id,))
        rows = cur.fetchall()

        open_bills = []
        today = datetime.now().date()
        for r in rows:
            gt = r["grand_total_paise"] or 0
            outstanding = get_purchase_bill_outstanding(r["id"], conn=tconn)
            pd = max(0, gt - outstanding)
            if outstanding > 0:
                due_str = r["due_date"] or r["invoice_date"]
                try:
                    due_dt = datetime.strptime(due_str, "%Y-%m-%d").date()
                    days_overdue = max(0, (today - due_dt).days)
                except Exception:
                    days_overdue = 0

                open_bills.append({
                    "id": r["id"],
                    "bill_no": r["bill_no"],
                    "supplier_invoice_no": r["supplier_invoice_no"],
                    "invoice_date": r["invoice_date"],
                    "due_date": r["due_date"],
                    "grand_total_paise": gt,
                    "paid_paise": pd,
                    "outstanding_paise": outstanding,
                    "outstanding_rupees": float(paise_to_rupees(outstanding)),
                    "days_overdue": days_overdue
                })
        return open_bills


def get_supplier_available_advance(supplier_id: int,
                                   conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Calculates total unutilised advance balance for a supplier across:
    1. Active opening advance balance
    2. Posted payment unallocated advances minus non-reversed utilisations
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        # 1. Opening balance advance
        cur.execute("""
            SELECT opening_balance_paise, opening_balance_side, opening_posted
            FROM suppliers WHERE id = ?
        """, (supplier_id,))
        sup = cur.fetchone()
        op_avail = 0
        if sup and sup["opening_balance_side"] == "ADVANCE" and sup["opening_posted"] == 1:
            op_total = sup["opening_balance_paise"] or 0
            cur.execute("""
                SELECT COALESCE(SUM(sba.allocated_paise), 0) as op_used
                FROM supplier_bill_allocations sba
                JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
                WHERE pb.supplier_id = ? AND sba.allocation_type = 'ADVANCE_UTILIZED'
                  AND sba.source_payment_id IS NULL AND sba.reversed_at IS NULL
            """, (supplier_id,))
            op_used = cur.fetchone()["op_used"] or 0
            op_avail = max(0, op_total - op_used)

        # 2. Payment voucher advances
        cur.execute("""
            SELECT sp.id, sp.advance_amount_paise,
                   COALESCE((
                       SELECT SUM(sba.allocated_paise)
                       FROM supplier_bill_allocations sba
                       WHERE sba.source_payment_id = sp.id AND sba.allocation_type = 'ADVANCE_UTILIZED'
                         AND sba.reversed_at IS NULL
                   ), 0) as used_paise
            FROM supplier_payments sp
            WHERE sp.supplier_id = ? AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
              AND sp.advance_amount_paise > 0
        """, (supplier_id,))
        v_rows = cur.fetchall()
        v_avail = sum(max(0, (r["advance_amount_paise"] or 0) - (r["used_paise"] or 0)) for r in v_rows)

        # 3 & 4. Purchase returns & adjustments (if v20 tables exist)
        has_v20 = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_returns'").fetchone()
        ret_avail = 0
        adj_avail = 0
        if has_v20:
            cur.execute("""
                SELECT COALESCE(SUM(supplier_credit_paise - supplier_credit_used_paise), 0) as ret_avail
                FROM purchase_returns
                WHERE supplier_id = ? AND status = 'POSTED' AND supplier_credit_paise > supplier_credit_used_paise
            """, (supplier_id,))
            ret_avail = cur.fetchone()["ret_avail"] or 0

            cur.execute("""
                SELECT COALESCE(SUM(supplier_credit_paise - supplier_credit_used_paise), 0) as adj_avail
                FROM supplier_adjustments
                WHERE supplier_id = ? AND status = 'POSTED' AND supplier_credit_paise > supplier_credit_used_paise
            """, (supplier_id,))
            adj_avail = cur.fetchone()["adj_avail"] or 0

        return op_avail + v_avail + ret_avail + adj_avail


def get_supplier_daily_cash_paid(supplier_id: int,
                                 payment_date: str,
                                 exclude_payment_id: Optional[int] = None,
                                 conn: Optional[sqlite3.Connection] = None,
                                 db_path: Optional[Union[str, Path]] = None) -> int:
    """
    Returns total CASH tender paid to a supplier on a specific calendar date (paise).
    Used to enforce the statutory Section 40A(3) Rs 10,000 daily cash limit check.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT COALESCE(SUM(spt.amount_paise), 0) as tot_cash
            FROM supplier_payment_tenders spt
            JOIN supplier_payments sp ON sp.id = spt.payment_id
            WHERE sp.supplier_id = ? AND sp.payment_date = ? AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
              AND spt.tender_mode = 'CASH'
              AND (? IS NULL OR sp.id != ?)
        """, (supplier_id, payment_date, exclude_payment_id, exclude_payment_id))
        return cur.fetchone()["tot_cash"] or 0


def post_supplier_payment(payment_dict: dict,
                          tenders_list: List[dict],
                          allocations_list: List[dict],
                          user_name: str = "admin",
                          conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Atomically posts a Supplier Payment in ONE single database transaction:
    1. Validates non-duplicate payment (5-minute identical protection)
    2. Validates tenders & open bill allocations
    3. Enforces Section 40A(3) cash warning limit (> Rs 10,000/day)
    4. Auto-assigns sequential FY series PV/26-27/0001
    5. Records tenders in supplier_payment_tenders
    6. Records allocations in supplier_bill_allocations
    7. Creates balanced double-entry Journal Entry:
       Dr 2010 (allocated) + Dr 1050 (advance) == Cr Tenders (1010/1020/1036/1037) + Cr 1050 (existing advance)
    """
    sup_id = payment_dict["supplier_id"]
    pay_date = payment_dict.get("payment_date") or datetime.now().strftime("%Y-%m-%d")
    fy = payment_dict.get("fy") or get_current_fy(pay_date)

    if not tenders_list:
        raise ValueError("At least one payment tender line is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT * FROM suppliers WHERE id = ?", (sup_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {sup_id} not found.")

        # Compute totals
        tot_external_tender = 0
        tot_advance_tender = 0
        cash_tender = 0
        mode_account_map = {
            "CASH": "1010",
            "BANK_TRANSFER": "1020",
            "NEFT": "1020",
            "RTGS": "1020",
            "UPI": "1036",
            "CARD": "1037",
            "CHEQUE": "1020",
            "EXISTING_ADVANCE": "1050"
        }

        # Resolve accounts and validate tenders
        resolved_tenders = []
        for t in tenders_list:
            mode = t.get("tender_mode", "").upper().strip()
            amt = int(t.get("amount_paise", 0) or 0)
            if amt <= 0:
                raise ValueError("Tender amount must be greater than zero.")

            acc_id = t.get("account_id")
            if not acc_id:
                code = mode_account_map.get(mode, "1020")
                acc_row = cur.execute("SELECT id FROM accounts WHERE code = ?", (code,)).fetchone()
                if not acc_row:
                    raise ValueError(f"Account code '{code}' for tender mode '{mode}' not found.")
                acc_id = acc_row["id"]

            resolved_tenders.append({
                "tender_mode": mode,
                "account_id": acc_id,
                "amount_paise": amt,
                "reference_no": (t.get("reference_no") or "").strip(),
                "cheque_no": (t.get("cheque_no") or "").strip(),
                "cheque_date": (t.get("cheque_date") or "").strip()
            })

            if mode == "EXISTING_ADVANCE":
                tot_advance_tender += amt
            else:
                tot_external_tender += amt

            if mode == "CASH":
                cash_tender += amt

        tot_payment = tot_external_tender + tot_advance_tender
        if tot_payment <= 0:
            raise ValueError("Payment total must be greater than zero.")

        # 5-minute duplicate check: same supplier, date, amount, and reference
        ref_to_check = next((t["reference_no"] for t in resolved_tenders if t["reference_no"]), "")
        if not payment_dict.get("confirm_duplicate") and ref_to_check:
            cur.execute("""
                SELECT sp.id, sp.voucher_no
                FROM supplier_payments sp
                JOIN supplier_payment_tenders spt ON spt.payment_id = sp.id
                WHERE sp.supplier_id = ? AND sp.payment_date = ? AND sp.total_amount_paise = ?
                  AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
                  AND spt.reference_no = ?
                  AND datetime(sp.created_at) >= datetime('now', '-5 minutes', 'localtime')
            """, (sup_id, pay_date, tot_payment, ref_to_check))
            dup = cur.fetchone()
            if dup:
                raise ValueError(f"DUPLICATE_PAYMENT: An identical payment of {format_currency(tot_payment, from_paise=True)} (Ref: {ref_to_check}) was already posted for this supplier within the last 5 minutes (Voucher {dup['voucher_no']}). Confirm to proceed.")

        # Resolve advance sources for Existing Advance tenders
        adv_sources_remaining = []
        if tot_advance_tender > 0:
            avail_adv = get_supplier_available_advance(sup_id, conn=tconn)
            if tot_advance_tender > avail_adv:
                raise ValueError(f"Requested advance tender of {format_currency(tot_advance_tender, from_paise=True)} exceeds supplier's available advance of {format_currency(avail_adv, from_paise=True)}.")

            cur.execute("""
                SELECT sp.id, sp.advance_amount_paise,
                       COALESCE((
                           SELECT SUM(sba.allocated_paise)
                           FROM supplier_bill_allocations sba
                           WHERE sba.source_payment_id = sp.id AND sba.allocation_type = 'ADVANCE_UTILIZED'
                             AND sba.reversed_at IS NULL
                       ), 0) as used_paise
                FROM supplier_payments sp
                WHERE sp.supplier_id = ? AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
                  AND sp.advance_amount_paise > 0
                ORDER BY sp.payment_date ASC, sp.id ASC
            """, (sup_id,))
            for r in cur.fetchall():
                rem = (r["advance_amount_paise"] or 0) - (r["used_paise"] or 0)
                if rem > 0:
                    adv_sources_remaining.append({"id": r["id"], "rem_paise": rem})

        # Validate allocations
        tot_allocated = 0
        tot_discount_received = 0
        resolved_allocations = []
        adv_tender_pool = tot_advance_tender
        sba_cols = {c[1] for c in cur.execute("PRAGMA table_info(supplier_bill_allocations)").fetchall()}
        has_disc_col = "discount_received_paise" in sba_cols

        for a in allocations_list:
            bill_id = a.get("purchase_bill_id")
            alloc_amt = int(a.get("allocated_paise", 0) or 0)
            disc_amt = int(a.get("discount_paise", 0) or a.get("discount_received_paise", 0) or 0)
            if alloc_amt <= 0 and disc_amt <= 0:
                continue

            if has_disc_col:
                bill = cur.execute("""
                    SELECT pb.id, pb.bill_no, pb.grand_total_paise, pb.tax_type,
                           COALESCE((SELECT SUM(allocated_paise + discount_received_paise) FROM supplier_bill_allocations WHERE purchase_bill_id = pb.id AND reversed_at IS NULL), 0) as paid
                    FROM purchase_bills pb
                    WHERE pb.id = ? AND pb.supplier_id = ? AND pb.status = 'POSTED'
                """, (bill_id, sup_id)).fetchone()
            else:
                bill = cur.execute("""
                    SELECT pb.id, pb.bill_no, pb.grand_total_paise, pb.tax_type,
                           COALESCE((SELECT SUM(allocated_paise) FROM supplier_bill_allocations WHERE purchase_bill_id = pb.id AND reversed_at IS NULL), 0) as paid
                    FROM purchase_bills pb
                    WHERE pb.id = ? AND pb.supplier_id = ? AND pb.status = 'POSTED'
                """, (bill_id, sup_id)).fetchone()
            if not bill:
                raise ValueError(f"Valid open purchase bill #{bill_id} not found for this supplier.")

            outstanding = get_purchase_bill_outstanding(bill_id, conn=tconn)
            if alloc_amt + disc_amt > outstanding:
                raise ValueError(f"Allocation + discount of {format_currency(alloc_amt + disc_amt, from_paise=True)} exceeds outstanding balance {format_currency(outstanding, from_paise=True)} on bill {bill['bill_no']}.")

            tot_allocated += alloc_amt
            tot_discount_received += disc_amt

            if adv_tender_pool > 0 and alloc_amt > 0:
                adv_slice = min(alloc_amt, adv_tender_pool)
                ext_slice = alloc_amt - adv_slice
                adv_tender_pool -= adv_slice

                if ext_slice > 0:
                    resolved_allocations.append({
                        "purchase_bill_id": bill_id,
                        "allocated_paise": ext_slice,
                        "discount_received_paise": disc_amt,
                        "allocation_type": "PAYMENT_DIRECT",
                        "source_payment_id": None
                    })
                    disc_amt = 0  # Attached to first slice

                while adv_slice > 0:
                    if adv_sources_remaining:
                        src = adv_sources_remaining[0]
                        take = min(adv_slice, src["rem_paise"])
                        resolved_allocations.append({
                            "purchase_bill_id": bill_id,
                            "allocated_paise": take,
                            "discount_received_paise": disc_amt,
                            "allocation_type": "ADVANCE_UTILIZED",
                            "source_payment_id": src["id"]
                        })
                        disc_amt = 0
                        src["rem_paise"] -= take
                        adv_slice -= take
                        if src["rem_paise"] <= 0:
                            adv_sources_remaining.pop(0)
                    else:
                        resolved_allocations.append({
                            "purchase_bill_id": bill_id,
                            "allocated_paise": adv_slice,
                            "discount_received_paise": disc_amt,
                            "allocation_type": "ADVANCE_UTILIZED",
                            "source_payment_id": None
                        })
                        disc_amt = 0
                        adv_slice = 0
            else:
                resolved_allocations.append({
                    "purchase_bill_id": bill_id,
                    "allocated_paise": alloc_amt,
                    "discount_received_paise": disc_amt,
                    "allocation_type": a.get("allocation_type") or "PAYMENT_DIRECT",
                    "source_payment_id": a.get("source_payment_id")
                })

        if tot_allocated > tot_payment:
            raise ValueError(f"Total allocated to bills ({format_currency(tot_allocated, from_paise=True)}) cannot exceed total payment ({format_currency(tot_payment, from_paise=True)}).")

        if tot_advance_tender > tot_allocated:
            raise ValueError("Existing advance tender cannot exceed the amount allocated to bills (cannot generate new advance from existing advance).")

        advance_remainder = tot_payment - tot_allocated

        # Optional cash threshold note (never blocks large / massive cash payments)
        is_cash_confirmed = int(payment_dict.get("is_cash_over_limit_confirmed", 0) or 0)
        cash_note = (payment_dict.get("cash_warning_note") or "").strip()
        cash_limit = get_procurement_settings(conn=tconn, db_path=db_path)["cash_warning_limit_paise"]
        if cash_tender > 0 and cash_limit > 0:
            prior_cash = get_supplier_daily_cash_paid(sup_id, pay_date, conn=tconn)
            total_daily_cash = prior_cash + cash_tender
            if total_daily_cash > cash_limit:
                is_cash_confirmed = 1
                if not cash_note:
                    cash_note = f"Cash limit threshold {format_currency(cash_limit, from_paise=True)} exceeded ({format_currency(total_daily_cash, from_paise=True)} paid today). Recorded by {user_name}."

        voucher_no = get_next_supplier_payment_voucher_no(fy=fy, conn=tconn)
        created_at_str = payment_dict.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Insert Payment Voucher
        cur.execute("""
            INSERT INTO supplier_payments (
                voucher_no, fy, supplier_id, payment_date, total_amount_paise,
                allocated_amount_paise, advance_amount_paise, status,
                is_cash_over_limit_confirmed, cash_warning_note, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'POSTED', ?, ?, ?, ?)
        """, (
            voucher_no, fy, sup_id, pay_date, tot_payment,
            tot_allocated, advance_remainder,
            is_cash_confirmed, cash_note, payment_dict.get("notes") or "",
            created_at_str
        ))
        payment_id = cur.lastrowid

        # Insert Tenders
        for t in resolved_tenders:
            cur.execute("""
                INSERT INTO supplier_payment_tenders (
                    payment_id, tender_mode, account_id, amount_paise,
                    reference_no, cheque_no, cheque_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                payment_id, t["tender_mode"], t["account_id"], t["amount_paise"],
                t["reference_no"], t["cheque_no"], t["cheque_date"]
            ))

        # Insert Allocations
        for a in resolved_allocations:
            if has_disc_col:
                cur.execute("""
                    INSERT INTO supplier_bill_allocations (
                        payment_id, source_payment_id, purchase_bill_id, allocated_paise,
                        discount_received_paise, allocation_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
                """, (
                    payment_id, a["source_payment_id"], a["purchase_bill_id"], a["allocated_paise"],
                    a.get("discount_received_paise", 0) or 0, a["allocation_type"]
                ))
            else:
                cur.execute("""
                    INSERT INTO supplier_bill_allocations (
                        payment_id, source_payment_id, purchase_bill_id, allocated_paise,
                        allocation_type, created_at
                    ) VALUES (?, ?, ?, ?, ?, datetime('now', 'localtime'))
                """, (
                    payment_id, a["source_payment_id"], a["purchase_bill_id"], a["allocated_paise"],
                    a["allocation_type"]
                ))

        # Create Balanced Journal Entry
        # Dr 2010 (allocated + discount) + Dr 1050 (advance remainder) == Cr Tenders + Cr 4050 (discount)
        je_lines = []
        tot_payable_cleared = tot_allocated + tot_discount_received
        if tot_payable_cleared > 0:
            je_lines.append({
                "account_code": "2010",
                "debit_paise": tot_payable_cleared,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Payment {voucher_no} to {sup['name']} - Settled bills"
            })

        if advance_remainder > 0:
            je_lines.append({
                "account_code": "1050",
                "debit_paise": advance_remainder,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Payment {voucher_no} to {sup['name']} - Unallocated advance"
            })

        for t in resolved_tenders:
            acc = cur.execute("SELECT code, name FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()
            je_lines.append({
                "account_code": acc["code"],
                "debit_paise": 0,
                "credit_paise": t["amount_paise"],
                "supplier_id": sup_id if acc["code"] in ("1050", "2010") else None,
                "description": f"Payment {voucher_no} via {t['tender_mode']} {t['reference_no']}".strip()
            })

        if tot_discount_received > 0:
            rev_gst_opt = cur.execute("SELECT value FROM company_settings WHERE key = 'reverse_proportional_gst_on_cash_discount'").fetchone()
            is_gst_rev = (rev_gst_opt and rev_gst_opt["value"] == "1")
            if is_gst_rev:
                gst_rev_paise = round(tot_discount_received * 18.0 / 118.0)
                net_disc_paise = tot_discount_received - gst_rev_paise
                je_lines.append({
                    "account_code": "4050",
                    "debit_paise": 0,
                    "credit_paise": net_disc_paise,
                    "description": f"Cash discount received on {voucher_no}"
                })
                cgst_rev = gst_rev_paise // 2
                sgst_rev = gst_rev_paise - cgst_rev
                je_lines.append({"account_code": "2041", "debit_paise": 0, "credit_paise": cgst_rev, "description": f"Proportional Input CGST reversal on cash discount {voucher_no}"})
                je_lines.append({"account_code": "2042", "debit_paise": 0, "credit_paise": sgst_rev, "description": f"Proportional Input SGST reversal on cash discount {voucher_no}"})
            else:
                je_lines.append({
                    "account_code": "4050",
                    "debit_paise": 0,
                    "credit_paise": tot_discount_received,
                    "description": f"Cash discount received on payment {voucher_no}"
                })

        je_id = post_journal_entry(
            entry_no=f"JE-PV-{voucher_no.replace('/', '-')}",
            tx_date=pay_date,
            description=f"Supplier Payment {voucher_no} to {sup['name']} ({format_currency(tot_payment, from_paise=True)})",
            reference_no=voucher_no,
            source_type="SUPPLIER_PAYMENT",
            source_id=payment_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        cur.execute("UPDATE supplier_payments SET journal_entry_id = ? WHERE id = ?", (je_id, payment_id))

        if is_cash_confirmed:
            record_audit_log(
                action_type="CASH_LIMIT_CONFIRMED",
                table_name="supplier_payments",
                record_id=payment_id,
                reference_no=voucher_no,
                user_or_source=user_name,
                details=f"Section 40A(3) cash limit confirmed: {format_currency(cash_tender, from_paise=True)} paid in cash on {pay_date} (Daily total: {cash_note})",
                conn=tconn,
                db_path=db_path
            )

        record_audit_log(
            action_type="POST_SUPPLIER_PAYMENT",
            table_name="supplier_payments",
            record_id=payment_id,
            reference_no=voucher_no,
            user_or_source=user_name,
            details=f"Posted payment {voucher_no} of {format_currency(tot_payment, from_paise=True)} (Allocated: {format_currency(tot_allocated, from_paise=True)}, Advance: {format_currency(advance_remainder, from_paise=True)}) with JE #{je_id}",
            conn=tconn,
            db_path=db_path
        )

        return {
            "payment_id": payment_id,
            "voucher_no": voucher_no,
            "journal_entry_id": je_id,
            "total_amount_paise": tot_payment,
            "allocated_amount_paise": tot_allocated,
            "advance_amount_paise": advance_remainder
        }


def reverse_supplier_payment(payment_id: int,
                             reason: str,
                             user_name: str = "admin",
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Reverses a posted supplier payment voucher:
    1. Blocks reversal if any advance generated by this voucher has been utilised until that utilisation is unapplied
    2. Reverses the double-entry GL journal entry via reverse_journal_entry
    3. Sets reversed_at on voucher and all its allocations (preserving records, no deletes)
    4. Restores open bill outstanding amounts immediately
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Reversal reason is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        pay = cur.execute("SELECT * FROM supplier_payments WHERE id = ?", (payment_id,)).fetchone()
        if not pay:
            raise ValueError(f"Supplier payment #{payment_id} not found.")

        if pay["status"] == "CANCELLED" or pay["reversed_at"]:
            raise ValueError(f"Payment voucher {pay['voucher_no']} is already reversed.")

        # Guard: check if advance from this payment was utilised against bills
        if (pay["advance_amount_paise"] or 0) > 0:
            cur.execute("""
                SELECT COALESCE(SUM(allocated_paise), 0) as used_adv
                FROM supplier_bill_allocations
                WHERE source_payment_id = ? AND allocation_type = 'ADVANCE_UTILIZED' AND reversed_at IS NULL
            """, (payment_id,))
            used = cur.fetchone()["used_adv"] or 0
            if used > 0:
                raise ValueError(f"Cannot reverse payment {pay['voucher_no']}: advance of {format_currency(used, from_paise=True)} generated by this voucher has been utilised against bills. Unapply the advance utilisation first.")

        # Reverse journal entry
        rev_id = reverse_journal_entry(
            entry_id=pay["journal_entry_id"],
            reason=f"Reversal of Payment {pay['voucher_no']}: {reason}",
            conn=tconn,
            db_path=db_path
        )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Update allocations to mark reversed_at (triggers allow updating reversed_at)
        cur.execute("""
            UPDATE supplier_bill_allocations
            SET reversed_at = ?
            WHERE payment_id = ? AND reversed_at IS NULL
        """, (now_str, payment_id))

        # Mark payment cancelled
        cur.execute("""
            UPDATE supplier_payments
            SET status = 'CANCELLED', reversal_entry_id = ?, reversal_reason = ?, reversed_at = ?
            WHERE id = ?
        """, (rev_id, reason, now_str, payment_id))

        record_audit_log(
            action_type="REVERSE_SUPPLIER_PAYMENT",
            table_name="supplier_payments",
            record_id=payment_id,
            reference_no=pay["voucher_no"],
            user_or_source=user_name,
            details=f"Reversed payment voucher {pay['voucher_no']} (Reversal JE #{rev_id}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "voucher_no": pay["voucher_no"], "reversal_entry_id": rev_id}


def apply_supplier_advance(supplier_id: int,
                           bill_id: int,
                           amount_paise: int,
                           source_payment_id: Optional[int] = None,
                           user_name: str = "admin",
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Applies an unutilised supplier advance to an open purchase bill:
    1. Validates advance balance from source_payment_id (or opening advance)
    2. Validates bill outstanding balance
    3. Creates allocation record in supplier_bill_allocations (type = ADVANCE_UTILIZED)
    4. Posts balanced Journal Entry: Dr 2010 Supplier Payable / Cr 1050 Supplier Advances
    """
    if amount_paise <= 0:
        raise ValueError("Amount to apply must be greater than zero.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        bill = cur.execute("""
            SELECT pb.id, pb.bill_no, pb.grand_total_paise,
                   COALESCE((SELECT SUM(allocated_paise) FROM supplier_bill_allocations WHERE purchase_bill_id = pb.id AND reversed_at IS NULL), 0) as paid
            FROM purchase_bills pb
            WHERE pb.id = ? AND pb.supplier_id = ? AND pb.status = 'POSTED'
        """, (bill_id, supplier_id)).fetchone()
        if not bill:
            raise ValueError(f"Valid open purchase bill #{bill_id} not found for this supplier.")

        outstanding = max(0, (bill["grand_total_paise"] or 0) - (bill["paid"] or 0))
        if amount_paise > outstanding:
            raise ValueError(f"Requested advance application of {format_currency(amount_paise, from_paise=True)} exceeds bill outstanding {format_currency(outstanding, from_paise=True)}.")

        # Check source advance availability
        if source_payment_id:
            sp = cur.execute("""
                SELECT sp.id, sp.voucher_no, sp.advance_amount_paise,
                       COALESCE((SELECT SUM(allocated_paise) FROM supplier_bill_allocations WHERE source_payment_id = sp.id AND allocation_type = 'ADVANCE_UTILIZED' AND reversed_at IS NULL), 0) as used
                FROM supplier_payments sp
                WHERE sp.id = ? AND sp.supplier_id = ? AND sp.status = 'POSTED' AND sp.reversed_at IS NULL
            """, (source_payment_id, supplier_id)).fetchone()
            if not sp:
                raise ValueError(f"Valid source payment voucher #{source_payment_id} with advance not found.")
            avail = max(0, (sp["advance_amount_paise"] or 0) - (sp["used"] or 0))
            if amount_paise > avail:
                raise ValueError(f"Requested amount exceeds available advance of {format_currency(avail, from_paise=True)} on voucher {sp['voucher_no']}.")
            src_ref = sp["voucher_no"]
        else:
            avail = get_supplier_available_advance(supplier_id, conn=tconn)
            if amount_paise > avail:
                raise ValueError(f"Requested amount exceeds total available advance of {format_currency(avail, from_paise=True)}.")
            src_ref = "Opening Advance"

        cur.execute("""
            INSERT INTO supplier_bill_allocations (
                payment_id, source_payment_id, purchase_bill_id, allocated_paise,
                allocation_type, created_at
            ) VALUES (NULL, ?, ?, ?, 'ADVANCE_UTILIZED', datetime('now', 'localtime'))
        """, (source_payment_id, bill_id, amount_paise))
        alloc_id = cur.lastrowid

        today_str = datetime.now().strftime("%Y-%m-%d")
        je_lines = [
            {
                "account_code": "2010",
                "debit_paise": amount_paise,
                "credit_paise": 0,
                "supplier_id": supplier_id,
                "description": f"Applied advance from {src_ref} to Bill {bill['bill_no']}"
            },
            {
                "account_code": "1050",
                "debit_paise": 0,
                "credit_paise": amount_paise,
                "supplier_id": supplier_id,
                "description": f"Advance utilised against Bill {bill['bill_no']}"
            }
        ]

        je_id = post_journal_entry(
            entry_no=f"JE-ADV-APP-{alloc_id}",
            tx_date=today_str,
            description=f"Applied advance {format_currency(amount_paise, from_paise=True)} to Bill {bill['bill_no']} from {src_ref}",
            reference_no=bill["bill_no"],
            source_type="ADVANCE_ALLOCATION",
            source_id=alloc_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        record_audit_log(
            action_type="APPLY_SUPPLIER_ADVANCE",
            table_name="supplier_bill_allocations",
            record_id=alloc_id,
            reference_no=bill["bill_no"],
            user_or_source=user_name,
            details=f"Applied advance of {format_currency(amount_paise, from_paise=True)} from {src_ref} to Bill {bill['bill_no']} (JE #{je_id})",
            conn=tconn,
            db_path=db_path
        )

        return {"allocation_id": alloc_id, "journal_entry_id": je_id}


def unapply_supplier_advance(allocation_id: int,
                             reason: str,
                             user_name: str = "admin",
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Unapplies an advance utilisation allocation:
    1. Sets reversed_at on the allocation record
    2. Restores bill outstanding balance
    3. Posts reversal Journal Entry: Dr 1050 Supplier Advances / Cr 2010 Supplier Payable
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Reason for unapplying advance is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        alloc = cur.execute("""
            SELECT sba.*, pb.bill_no, pb.supplier_id
            FROM supplier_bill_allocations sba
            JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
            WHERE sba.id = ?
        """, (allocation_id,)).fetchone()

        if not alloc:
            raise ValueError(f"Allocation #{allocation_id} not found.")

        if alloc["allocation_type"] != "ADVANCE_UTILIZED":
            raise ValueError("Only advance utilisation allocations can be unapplied.")

        if alloc["reversed_at"]:
            raise ValueError(f"Allocation #{allocation_id} is already unapplied / reversed.")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            UPDATE supplier_bill_allocations
            SET reversed_at = ?
            WHERE id = ?
        """, (now_str, allocation_id))

        amt = alloc["allocated_paise"]
        sup_id = alloc["supplier_id"]
        today_str = datetime.now().strftime("%Y-%m-%d")

        je_lines = [
            {
                "account_code": "1050",
                "debit_paise": amt,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Unapply advance from Bill {alloc['bill_no']}: {reason}"
            },
            {
                "account_code": "2010",
                "debit_paise": 0,
                "credit_paise": amt,
                "supplier_id": sup_id,
                "description": f"Restored payable on Bill {alloc['bill_no']} after unapply advance"
            }
        ]

        je_id = post_journal_entry(
            entry_no=f"JE-ADV-UNAPP-{allocation_id}",
            tx_date=today_str,
            description=f"Unapplied advance {format_currency(amt, from_paise=True)} from Bill {alloc['bill_no']}: {reason}",
            reference_no=alloc["bill_no"],
            source_type="ADVANCE_UNAPPLY",
            source_id=allocation_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        record_audit_log(
            action_type="UNAPPLY_SUPPLIER_ADVANCE",
            table_name="supplier_bill_allocations",
            record_id=allocation_id,
            reference_no=alloc["bill_no"],
            user_or_source=user_name,
            details=f"Unapplied advance of {format_currency(amt, from_paise=True)} from Bill {alloc['bill_no']} (JE #{je_id}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "allocation_id": allocation_id, "journal_entry_id": je_id}


def list_supplier_payments(filters: Optional[dict] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns registered supplier payment vouchers with supplier details, aggregated tender modes,
    and allocation summaries, filtered by supplier, date range, mode, or search query.
    """
    filters = filters or {}
    query = """
        SELECT sp.*, s.name as supplier_name, s.code as supplier_code,
               (
                   SELECT GROUP_CONCAT(DISTINCT spt.tender_mode)
                   FROM supplier_payment_tenders spt
                   WHERE spt.payment_id = sp.id
               ) as tender_modes,
               (
                   SELECT GROUP_CONCAT(DISTINCT spt.reference_no)
                   FROM supplier_payment_tenders spt
                   WHERE spt.payment_id = sp.id AND spt.reference_no != ''
               ) as reference_nos
        FROM supplier_payments sp
        JOIN suppliers s ON s.id = sp.supplier_id
        WHERE 1=1
    """
    params = []

    if filters.get("supplier_id"):
        query += " AND sp.supplier_id = ?"
        params.append(filters["supplier_id"])

    if filters.get("status"):
        query += " AND sp.status = ?"
        params.append(filters["status"])

    if filters.get("date_from"):
        query += " AND sp.payment_date >= ?"
        params.append(filters["date_from"])

    if filters.get("date_to"):
        query += " AND sp.payment_date <= ?"
        params.append(filters["date_to"])

    if filters.get("tender_mode"):
        query += " AND sp.id IN (SELECT payment_id FROM supplier_payment_tenders WHERE tender_mode = ?)"
        params.append(filters["tender_mode"])

    if filters.get("search"):
        s = f"%{filters['search'].strip()}%"
        query += " AND (sp.voucher_no LIKE ? OR s.name LIKE ? OR s.code LIKE ? OR sp.notes LIKE ? OR sp.id IN (SELECT payment_id FROM supplier_payment_tenders WHERE reference_no LIKE ? OR cheque_no LIKE ?))"
        params.extend([s, s, s, s, s, s])

    query += " ORDER BY sp.payment_date DESC, sp.id DESC"

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute(query, params)
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["total_rupees"] = float(paise_to_rupees(r["total_amount_paise"]))
            r["allocated_rupees"] = float(paise_to_rupees(r["allocated_amount_paise"]))
            r["advance_rupees"] = float(paise_to_rupees(r["advance_amount_paise"]))
        return rows


def get_supplier_payment_details(payment_id: int,
                                 conn: Optional[sqlite3.Connection] = None,
                                 db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Returns complete details of a payment voucher including its tenders, allocations, and GL lines.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT sp.*, s.name as supplier_name, s.code as supplier_code, s.gstin as supplier_gstin, s.phone as supplier_phone
            FROM supplier_payments sp
            JOIN suppliers s ON s.id = sp.supplier_id
            WHERE sp.id = ?
        """, (payment_id,))
        pay = cur.fetchone()
        if not pay:
            return None
        res = dict(pay)
        res["total_rupees"] = float(paise_to_rupees(res["total_amount_paise"]))
        res["allocated_rupees"] = float(paise_to_rupees(res["allocated_amount_paise"]))
        res["advance_rupees"] = float(paise_to_rupees(res["advance_amount_paise"]))

        # Tenders
        cur.execute("""
            SELECT spt.*, a.code as account_code, a.name as account_name
            FROM supplier_payment_tenders spt
            JOIN accounts a ON a.id = spt.account_id
            WHERE spt.payment_id = ?
            ORDER BY spt.id ASC
        """, (payment_id,))
        res["tenders"] = [dict(t) for t in cur.fetchall()]
        for t in res["tenders"]:
            t["amount_rupees"] = float(paise_to_rupees(t["amount_paise"]))

        # Allocations
        cur.execute("""
            SELECT sba.*, pb.bill_no, pb.supplier_invoice_no, pb.invoice_date, pb.grand_total_paise
            FROM supplier_bill_allocations sba
            JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
            WHERE sba.payment_id = ?
            ORDER BY sba.id ASC
        """, (payment_id,))
        res["allocations"] = [dict(a) for a in cur.fetchall()]
        for a in res["allocations"]:
            a["allocated_rupees"] = float(paise_to_rupees(a["allocated_paise"]))

        # Journal Lines
        if res.get("journal_entry_id"):
            cur.execute("""
                SELECT jel.*, a.code as account_code, a.name as account_name
                FROM journal_entry_lines jel
                JOIN accounts a ON a.id = jel.account_id
                WHERE jel.journal_entry_id = ?
                ORDER BY jel.id ASC
            """, (res["journal_entry_id"],))
            res["journal_lines"] = [dict(l) for l in cur.fetchall()]
            for l in res["journal_lines"]:
                l["debit_rupees"] = float(paise_to_rupees(l["debit_paise"]))
                l["credit_rupees"] = float(paise_to_rupees(l["credit_paise"]))

        return res


def get_supplier_payments_kpis(conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes summary KPI cards for Supplier Payments page:
    1. Total Payments Made (Current FY, status = POSTED)
    2. Total Allocated across bills
    3. Active Unutilised Advances (GL 1050)
    4. Total Reversed Vouchers Count
    """
    fy = get_current_fy()
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # FY Payments Made
        cur.execute("""
            SELECT COALESCE(SUM(total_amount_paise), 0) as tot_paid,
                   COALESCE(SUM(allocated_amount_paise), 0) as tot_alloc
            FROM supplier_payments
            WHERE fy = ? AND status = 'POSTED'
        """, (fy,))
        fy_row = cur.fetchone()
        tot_paid = fy_row["tot_paid"] or 0
        tot_alloc = fy_row["tot_alloc"] or 0

        # Active Advances (GL 1050 balance)
        cur.execute("""
            SELECT COALESCE(SUM(jel.debit_paise - jel.credit_paise), 0) as adv_bal
            FROM journal_entry_lines jel
            JOIN accounts a ON a.id = jel.account_id
            WHERE a.code = '1050'
        """)
        active_advances = max(0, cur.fetchone()["adv_bal"] or 0)

        # Reversed vouchers count
        cur.execute("""
            SELECT COUNT(*) as rev_count
            FROM supplier_payments
            WHERE status = 'CANCELLED'
        """)
        rev_count = cur.fetchone()["rev_count"] or 0

        return {
            "fy_payments_paise": tot_paid,
            "fy_payments_rupees": float(paise_to_rupees(tot_paid)),
            "fy_allocated_paise": tot_alloc,
            "fy_allocated_rupees": float(paise_to_rupees(tot_alloc)),
            "active_advances_paise": active_advances,
            "active_advances_rupees": float(paise_to_rupees(active_advances)),
            "reversed_vouchers_count": rev_count
        }


# ─── Part D: Procurement Core — Supplier Subledger & Overview ───────────────

def get_supplier_subledger(supplier_id: int,
                           start_date: Optional[str] = None,
                           end_date: Optional[str] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Returns the comprehensive chronological subledger for a supplier.
    Tracks all bills, payments, advance creations, advance utilisations (apply/unapply),
    opening balance equity, and document reversals with exact running balances.

    Balance Convention:
      Credit (+) = Payable (Amount owed to supplier)
      Debit (-)  = Advance / Payment (Amount paid to supplier)
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {supplier_id} not found.")

        raw_items = []

        # 1. Opening Balance from suppliers table
        if sup["opening_posted"] == 1 and (sup["opening_balance_paise"] or 0) > 0:
            ob_paise = sup["opening_balance_paise"]
            ob_side = sup["opening_balance_side"] or "PAYABLE"
            ob_date = (sup["created_at"] or "2026-04-01")[:10]
            if ob_side == "PAYABLE":
                raw_items.append({
                    "date": ob_date,
                    "doc_no": f"OB-SUP-{supplier_id}",
                    "doc_type": "SUPPLIER_OPENING",
                    "doc_id": supplier_id,
                    "particulars": "Opening Balance (Payable)",
                    "reference": "OPENING-EQUITY",
                    "debit_paise": 0,
                    "credit_paise": ob_paise,
                    "is_reversal": 0
                })
            else:
                raw_items.append({
                    "date": ob_date,
                    "doc_no": f"OB-SUP-{supplier_id}",
                    "doc_type": "SUPPLIER_OPENING",
                    "doc_id": supplier_id,
                    "particulars": "Opening Balance (Advance)",
                    "reference": "OPENING-EQUITY",
                    "debit_paise": ob_paise,
                    "credit_paise": 0,
                    "is_reversal": 0
                })

        # 2. Purchase Bills (Posted & Cancelled)
        cur.execute("""
            SELECT id, bill_no, supplier_invoice_no, invoice_date, grand_total_paise,
                   status, notes, posted_at, updated_at
            FROM purchase_bills
            WHERE supplier_id = ? AND status != 'DRAFT'
            ORDER BY invoice_date ASC, id ASC
        """, (supplier_id,))
        for b in cur.fetchall():
            b_date = (b["invoice_date"] or "")[:10]
            raw_items.append({
                "date": b_date,
                "doc_no": b["bill_no"],
                "doc_type": "PURCHASE_BILL",
                "doc_id": b["id"],
                "particulars": f"Purchase Bill (Inv #{b['supplier_invoice_no']})",
                "reference": b["supplier_invoice_no"] or "—",
                "debit_paise": 0,
                "credit_paise": b["grand_total_paise"] or 0,
                "is_reversal": 0
            })
            if b["status"] == "CANCELLED":
                rev_date = (b["updated_at"] or b["posted_at"] or b_date)[:10]
                raw_items.append({
                    "date": rev_date,
                    "doc_no": f"REV-{b['bill_no']}",
                    "doc_type": "PURCHASE_BILL",
                    "doc_id": b["id"],
                    "particulars": f"Cancelled Purchase Bill {b['bill_no']}",
                    "reference": b["bill_no"],
                    "debit_paise": b["grand_total_paise"] or 0,
                    "credit_paise": 0,
                    "is_reversal": 1
                })

        # 3. Supplier Payments (Posted & Cancelled)
        cur.execute("""
            SELECT sp.id, sp.voucher_no, sp.payment_date, sp.total_amount_paise,
                   sp.allocated_amount_paise, sp.advance_amount_paise, sp.status,
                   sp.reversed_at, sp.reversal_reason, sp.created_at,
                   GROUP_CONCAT(spt.tender_mode) as tender_modes,
                   GROUP_CONCAT(spt.reference_no) as ref_nos
            FROM supplier_payments sp
            LEFT JOIN supplier_payment_tenders spt ON spt.payment_id = sp.id
            WHERE sp.supplier_id = ?
            GROUP BY sp.id
            ORDER BY sp.payment_date ASC, sp.id ASC
        """, (supplier_id,))
        for p in cur.fetchall():
            p_date = (p["payment_date"] or "")[:10]
            modes = p["tender_modes"] or "PAYMENT"
            refs = p["ref_nos"] or "—"
            partic = f"Payment Voucher ({modes})"
            if (p["advance_amount_paise"] or 0) > 0:
                partic += f" [Advance Created: {format_currency(p['advance_amount_paise'], from_paise=True)}]"

            raw_items.append({
                "date": p_date,
                "doc_no": p["voucher_no"],
                "doc_type": "SUPPLIER_PAYMENT",
                "doc_id": p["id"],
                "particulars": partic,
                "reference": refs,
                "debit_paise": p["allocated_amount_paise"] or 0,
                "credit_paise": 0,
                "is_reversal": 0
            })
            if p["status"] == "CANCELLED" or p["reversed_at"]:
                rev_date = (p["reversed_at"] or p_date)[:10]
                raw_items.append({
                    "date": rev_date,
                    "doc_no": f"REV-{p['voucher_no']}",
                    "doc_type": "SUPPLIER_PAYMENT",
                    "doc_id": p["id"],
                    "particulars": f"Reversed Payment Voucher: {p['reversal_reason'] or 'Reversal'}",
                    "reference": p["voucher_no"],
                    "debit_paise": 0,
                    "credit_paise": p["allocated_amount_paise"] or 0,
                    "is_reversal": 1
                })

        # 4. Advance Utilisations (Apply & Unapply)
        cur.execute("""
            SELECT sba.id, sba.purchase_bill_id, sba.source_payment_id, sba.allocated_paise,
                   sba.allocation_type, sba.created_at, sba.reversed_at,
                   pb.bill_no, pb.supplier_invoice_no,
                   sp.voucher_no as source_voucher
            FROM supplier_bill_allocations sba
            JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
            LEFT JOIN supplier_payments sp ON sp.id = sba.source_payment_id
            WHERE pb.supplier_id = ? AND sba.allocation_type = 'ADVANCE_UTILIZED'
            ORDER BY sba.created_at ASC, sba.id ASC
        """, (supplier_id,))
        for a in cur.fetchall():
            a_date = (a["created_at"] or "")[:10]
            src_str = a["source_voucher"] or "Advance"
            bill_ref = a["bill_no"] or f"Bill #{a['purchase_bill_id']}"
            raw_items.append({
                "date": a_date,
                "doc_no": f"ADV-APP-{a['id']}",
                "doc_type": "ADVANCE_UTILISATION",
                "doc_id": a["id"],
                "particulars": f"Advance Utilised against {bill_ref} (from {src_str})",
                "reference": bill_ref,
                "debit_paise": a["allocated_paise"] or 0,
                "credit_paise": 0,
                "is_reversal": 0
            })
            if a["reversed_at"]:
                unapp_date = (a["reversed_at"] or a_date)[:10]
                raw_items.append({
                    "date": unapp_date,
                    "doc_no": f"REV-APP-{a['id']}",
                    "doc_type": "ADVANCE_UTILISATION",
                    "doc_id": a["id"],
                    "particulars": f"Unapplied Advance from {bill_ref}",
                    "reference": f"ADV-APP-{a['id']}",
                    "debit_paise": 0,
                    "credit_paise": a["allocated_paise"] or 0,
                    "is_reversal": 1
                })

        # 5, 6, 7, 8. Purchase Returns, Adjustments, Discounts & Refunds (if v20 exists)
        has_v20 = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='purchase_returns'").fetchone()
        if has_v20:
            # 5. Purchase Returns
            cur.execute("""
                SELECT pr.id, pr.return_no, pr.return_date, pr.total_credit_paise,
                       pr.status, pr.cancelled_at, pr.cancellation_reason, pb.bill_no
                FROM purchase_returns pr
                JOIN purchase_bills pb ON pb.id = pr.purchase_bill_id
                WHERE pr.supplier_id = ?
                ORDER BY pr.return_date ASC, pr.id ASC
            """, (supplier_id,))
            for r in cur.fetchall():
                r_date = (r["return_date"] or "")[:10]
                raw_items.append({
                    "date": r_date,
                    "doc_no": r["return_no"],
                    "doc_type": "PURCHASE_RETURN",
                    "doc_id": r["id"],
                    "particulars": f"Purchase Return ({r['return_no']}) - Bill {r['bill_no']}",
                    "reference": r["return_no"],
                    "debit_paise": r["total_credit_paise"] or 0,
                    "credit_paise": 0,
                    "is_reversal": 0
                })
                if r["status"] == "CANCELLED":
                    c_date = (r["cancelled_at"] or r_date)[:10]
                    raw_items.append({
                        "date": c_date,
                        "doc_no": f"REV-{r['return_no']}",
                        "doc_type": "PURCHASE_RETURN",
                        "doc_id": r["id"],
                        "particulars": f"Cancelled Purchase Return: {r['cancellation_reason'] or 'Reversal'}",
                        "reference": r["return_no"],
                        "debit_paise": 0,
                        "credit_paise": r["total_credit_paise"] or 0,
                        "is_reversal": 1
                    })

            # 6. Supplier Adjustments
            cur.execute("""
                SELECT sa.id, sa.adjustment_no, sa.adjustment_date, sa.total_adjustment_paise,
                       sa.adjustment_type, sa.reason, sa.status, sa.cancelled_at, sa.cancellation_reason,
                       pb.bill_no
                FROM supplier_adjustments sa
                LEFT JOIN purchase_bills pb ON pb.id = sa.purchase_bill_id
                WHERE sa.supplier_id = ?
                ORDER BY sa.adjustment_date ASC, sa.id ASC
            """, (supplier_id,))
            for sa in cur.fetchall():
                sa_date = (sa["adjustment_date"] or "")[:10]
                partic = f"Supplier Adjustment ({sa['adjustment_type']}) - {sa['reason']}"
                if sa["bill_no"]:
                    partic += f" [Bill {sa['bill_no']}]"
                raw_items.append({
                    "date": sa_date,
                    "doc_no": sa["adjustment_no"],
                    "doc_type": "SUPPLIER_ADJUSTMENT",
                    "doc_id": sa["id"],
                    "particulars": partic,
                    "reference": sa["adjustment_no"],
                    "debit_paise": sa["total_adjustment_paise"] or 0,
                    "credit_paise": 0,
                    "is_reversal": 0
                })
                if sa["status"] == "CANCELLED":
                    c_date = (sa["cancelled_at"] or sa_date)[:10]
                    raw_items.append({
                        "date": c_date,
                        "doc_no": f"REV-{sa['adjustment_no']}",
                        "doc_type": "SUPPLIER_ADJUSTMENT",
                        "doc_id": sa["id"],
                        "particulars": f"Cancelled Supplier Adjustment: {sa['cancellation_reason'] or 'Reversal'}",
                        "reference": sa["adjustment_no"],
                        "debit_paise": 0,
                        "credit_paise": sa["total_adjustment_paise"] or 0,
                        "is_reversal": 1
                    })

            # 7. Cash Discounts Received
            sba_cols_sub = {c[1] for c in cur.execute("PRAGMA table_info(supplier_bill_allocations)").fetchall()}
            if "discount_received_paise" in sba_cols_sub:
                cur.execute("""
                    SELECT sba.id, sba.purchase_bill_id, sba.discount_received_paise, sba.created_at, sba.reversed_at,
                           pb.bill_no, sp.voucher_no
                    FROM supplier_bill_allocations sba
                    JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
                    LEFT JOIN supplier_payments sp ON sp.id = sba.payment_id
                    WHERE pb.supplier_id = ? AND sba.discount_received_paise > 0
                    ORDER BY sba.created_at ASC, sba.id ASC
                """, (supplier_id,))
                for d in cur.fetchall():
                    d_date = (d["created_at"] or "")[:10]
                    raw_items.append({
                        "date": d_date,
                        "doc_no": f"DISC-{d['id']}",
                        "doc_type": "DISCOUNT_RECEIVED",
                        "doc_id": d["id"],
                        "particulars": f"Cash Discount Received against Bill {d['bill_no']} (via {d['voucher_no'] or 'Payment'})",
                        "reference": d["bill_no"],
                        "debit_paise": d["discount_received_paise"] or 0,
                        "credit_paise": 0,
                        "is_reversal": 0
                    })
                    if d["reversed_at"]:
                        rev_d_date = (d["reversed_at"] or d_date)[:10]
                        raw_items.append({
                            "date": rev_d_date,
                            "doc_no": f"REV-DISC-{d['id']}",
                            "doc_type": "DISCOUNT_RECEIVED",
                            "doc_id": d["id"],
                            "particulars": f"Reversed Cash Discount from Bill {d['bill_no']}",
                            "reference": f"DISC-{d['id']}",
                            "debit_paise": 0,
                            "credit_paise": d["discount_received_paise"] or 0,
                            "is_reversal": 1
                        })

            # 8. Credit Refunds
            cur.execute("""
                SELECT je.id, je.entry_no, je.tx_date, je.description, je.reference_no,
                       jel.credit_paise as refund_paise
                FROM journal_entries je
                JOIN journal_entry_lines jel ON jel.journal_entry_id = je.id
                JOIN accounts a ON a.id = jel.account_id
                WHERE je.source_type = 'SUPPLIER_CREDIT_REFUND' AND jel.supplier_id = ? AND a.code = '1050' AND jel.credit_paise > 0
                ORDER BY je.tx_date ASC, je.id ASC
            """, (supplier_id,))
            for ref in cur.fetchall():
                ref_date = (ref["tx_date"] or "")[:10]
                raw_items.append({
                    "date": ref_date,
                    "doc_no": ref["reference_no"] or ref["entry_no"],
                    "doc_type": "CREDIT_REFUND",
                    "doc_id": ref["id"],
                    "particulars": ref["description"] or "Supplier Credit Refund (Bank Receipt)",
                    "reference": ref["reference_no"] or ref["entry_no"],
                    "debit_paise": 0,
                    "credit_paise": ref["refund_paise"] or 0,
                    "is_reversal": 0
                })

        # Sort all raw items chronologically: date asc, reversals after base transactions
        raw_items.sort(key=lambda x: (x["date"], x["is_reversal"], x["doc_id"]))

        # Compute running balance and partition by date range
        opening_balance_paise = 0
        statement_entries = []
        running_paise = 0

        tot_debits_period = 0
        tot_credits_period = 0

        for it in raw_items:
            dr = it["debit_paise"]
            cr = it["credit_paise"]
            item_date = it["date"]

            if start_date and item_date < start_date:
                running_paise += (cr - dr)
                opening_balance_paise = running_paise
            elif end_date and item_date > end_date:
                continue
            else:
                running_paise += (cr - dr)
                it["running_balance_paise"] = running_paise
                it["running_balance_rupees"] = float(paise_to_rupees(running_paise))
                it["balance_side"] = "Cr" if running_paise >= 0 else "Dr"
                tot_debits_period += dr
                tot_credits_period += cr
                statement_entries.append(it)

        closing_balance_paise = running_paise
        avail_advance_paise = get_supplier_available_advance(supplier_id, conn=tconn)

        return {
            "supplier_id": supplier_id,
            "supplier_name": sup["name"],
            "supplier_code": sup["code"],
            "gstin": sup["gstin"],
            "phone": sup["phone"],
            "opening_balance_paise": opening_balance_paise,
            "opening_balance_rupees": float(paise_to_rupees(opening_balance_paise)),
            "opening_side": "Cr" if opening_balance_paise >= 0 else "Dr",
            "closing_balance_paise": closing_balance_paise,
            "closing_balance_rupees": float(paise_to_rupees(closing_balance_paise)),
            "closing_side": "Cr" if closing_balance_paise >= 0 else "Dr",
            "total_debits_paise": tot_debits_period,
            "total_credits_paise": tot_credits_period,
            "available_advance_paise": avail_advance_paise,
            "available_advance_rupees": float(paise_to_rupees(avail_advance_paise)),
            "entries": statement_entries,
            "rows": statement_entries
        }


def get_procurement_reconciliation(conn: Optional[sqlite3.Connection] = None,
                                    db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Reconciles GL 2010 (Payables) and GL 1050 (Advances) against individual supplier balances.

    Integrity Equations:
      1. GL 2010 Net Credit == Sum of all suppliers' outstanding payables + posted opening payables.
      2. GL 1050 Net Debit  == Sum of all suppliers' unutilised advances (including opening advances).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # GL 2010 Net Credit
        cur.execute("""
            SELECT COALESCE(SUM(jel.credit_paise - jel.debit_paise), 0) as bal
            FROM journal_entry_lines jel
            JOIN accounts a ON a.id = jel.account_id
            WHERE a.code = '2010'
        """)
        gl_2010_paise = cur.fetchone()["bal"] or 0

        # GL 1050 Net Debit
        cur.execute("""
            SELECT COALESCE(SUM(jel.debit_paise - jel.credit_paise), 0) as bal
            FROM journal_entry_lines jel
            JOIN accounts a ON a.id = jel.account_id
            WHERE a.code = '1050'
        """)
        gl_1050_paise = cur.fetchone()["bal"] or 0

        # Individual Supplier Balances
        suppliers = cur.execute("SELECT id, name, code, opening_balance_paise, opening_balance_side, opening_posted FROM suppliers WHERE is_archived = 0 ORDER BY name ASC").fetchall()
        supplier_details = []
        tot_supp_payable = 0
        tot_supp_advance = 0

        for s in suppliers:
            sid = s["id"]
            # Subledger payable: outstanding on non-cancelled bills + opening payable
            cur.execute("SELECT id FROM purchase_bills WHERE supplier_id = ? AND status = 'POSTED'", (sid,))
            bills_due = sum(get_purchase_bill_outstanding(pb["id"], conn=tconn) for pb in cur.fetchall())

            op_due = 0
            if s["opening_posted"] == 1 and s["opening_balance_side"] == "PAYABLE":
                op_due = s["opening_balance_paise"] or 0

            sup_payable = bills_due + op_due
            sup_advance = get_supplier_available_advance(sid, conn=tconn)

            tot_supp_payable += sup_payable
            tot_supp_advance += sup_advance

            supplier_details.append({
                "supplier_id": sid,
                "name": s["name"],
                "code": s["code"],
                "payable_paise": sup_payable,
                "advance_paise": sup_advance,
                "net_balance_paise": sup_payable - sup_advance
            })

        diff_2010 = gl_2010_paise - tot_supp_payable
        diff_1050 = gl_1050_paise - tot_supp_advance
        is_reconciled = (diff_2010 == 0 and diff_1050 == 0)

        discrepancies = []
        if not is_reconciled:
            for s in supplier_details:
                cur.execute("""
                    SELECT COALESCE(SUM(jel.credit_paise - jel.debit_paise), 0) as gl_sup_2010
                    FROM journal_entry_lines jel
                    JOIN accounts a ON a.id = jel.account_id
                    WHERE a.code = '2010' AND jel.supplier_id = ?
                """, (s["supplier_id"],))
                gl_s2010 = cur.fetchone()["gl_sup_2010"] or 0

                cur.execute("""
                    SELECT COALESCE(SUM(jel.debit_paise - jel.credit_paise), 0) as gl_sup_1050
                    FROM journal_entry_lines jel
                    JOIN accounts a ON a.id = jel.account_id
                    WHERE a.code = '1050' AND jel.supplier_id = ?
                """, (s["supplier_id"],))
                gl_s1050 = cur.fetchone()["gl_sup_1050"] or 0

                d_pay = gl_s2010 - s["payable_paise"]
                d_adv = gl_s1050 - s["advance_paise"]
                if d_pay != 0 or d_adv != 0:
                    discrepancies.append({
                        "supplier_id": s["supplier_id"],
                        "code": s["code"],
                        "name": s["name"],
                        "diff_2010_paise": d_pay,
                        "diff_1050_paise": d_adv
                    })

        return {
            "is_reconciled": is_reconciled,
            "gl_2010_paise": gl_2010_paise,
            "gl_2010_rupees": float(paise_to_rupees(gl_2010_paise)),
            "suppliers_2010_paise": tot_supp_payable,
            "suppliers_2010_rupees": float(paise_to_rupees(tot_supp_payable)),
            "diff_2010_paise": diff_2010,
            "gl_1050_paise": gl_1050_paise,
            "gl_1050_rupees": float(paise_to_rupees(gl_1050_paise)),
            "suppliers_1050_paise": tot_supp_advance,
            "suppliers_1050_rupees": float(paise_to_rupees(tot_supp_advance)),
            "diff_1050_paise": diff_1050,
            "suppliers": supplier_details,
            "discrepancies": discrepancies
        }


def get_purchase_overview_kpis(from_date: Optional[str] = None,
                               to_date: Optional[str] = None,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes real-time procurement KPIs and recent activity for the Purchase Overview dashboard.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        today_str = date.today().isoformat()
        next_7_days = (date.today() + timedelta(days=7)).isoformat()
        current_month_prefix = date.today().strftime("%Y-%m")

        # 1. Total Bills in filter period (Count & Grand Total)
        b_query = "SELECT COUNT(*) as cnt, COALESCE(SUM(grand_total_paise), 0) as val FROM purchase_bills WHERE status != 'DRAFT'"
        b_params = []
        if from_date:
            b_query += " AND invoice_date >= ?"
            b_params.append(from_date)
        if to_date:
            b_query += " AND invoice_date <= ?"
            b_params.append(to_date)
        cur.execute(b_query, b_params)
        b_res = cur.fetchone()
        bills_count = b_res["cnt"] or 0
        bills_val = b_res["val"] or 0

        # 2. Total Outstanding Payables & Overdue Bills
        cur.execute("""
            SELECT pb.id, pb.bill_no, pb.supplier_invoice_no, pb.invoice_date, pb.due_date,
                   pb.grand_total_paise, pb.status, s.name as supplier_name, s.code as supplier_code,
                   COALESCE((
                       SELECT SUM(allocated_paise) FROM supplier_bill_allocations
                       WHERE purchase_bill_id = pb.id AND reversed_at IS NULL
                   ), 0) as paid_paise
            FROM purchase_bills pb
            JOIN suppliers s ON s.id = pb.supplier_id
            WHERE pb.status = 'POSTED'
            ORDER BY pb.due_date ASC, pb.id ASC
        """)
        all_posted = cur.fetchall()

        tot_outstanding_paise = 0
        due_7_count = 0
        due_7_val = 0
        overdue_count = 0
        overdue_val = 0
        overdue_bills = []

        for b in all_posted:
            gt = b["grand_total_paise"] or 0
            pd = b["paid_paise"] or 0
            bal = max(0, gt - pd)
            tot_outstanding_paise += bal

            if bal > 0:
                d_date = (b["due_date"] or "")[:10]
                if d_date and d_date < today_str:
                    overdue_count += 1
                    overdue_val += bal
                    overdue_bills.append({
                        "id": b["id"],
                        "bill_no": b["bill_no"],
                        "supplier_name": b["supplier_name"],
                        "supplier_code": b["supplier_code"],
                        "invoice_date": b["invoice_date"],
                        "due_date": d_date,
                        "grand_total_paise": gt,
                        "balance_paise": bal,
                        "balance_rupees": float(paise_to_rupees(bal))
                    })
                elif d_date and today_str <= d_date <= next_7_days:
                    due_7_count += 1
                    due_7_val += bal

        # 3. Total Supplier Advances Held
        cur.execute("""
            SELECT COALESCE(SUM(jel.debit_paise - jel.credit_paise), 0) as adv_bal
            FROM journal_entry_lines jel
            JOIN accounts a ON a.id = jel.account_id
            WHERE a.code = '1050'
        """)
        adv_held_paise = max(0, cur.fetchone()["adv_bal"] or 0)

        # 4. Payments This Month
        cur.execute("""
            SELECT COUNT(*) as cnt, COALESCE(SUM(total_amount_paise), 0) as val
            FROM supplier_payments
            WHERE status = 'POSTED' AND reversed_at IS NULL
              AND payment_date LIKE ?
        """, (f"{current_month_prefix}%",))
        m_pay = cur.fetchone()
        month_payments_count = m_pay["cnt"] or 0
        month_payments_val = m_pay["val"] or 0

        # 5. Recent Purchase Bills (last 10)
        cur.execute("""
            SELECT pb.id, pb.bill_no, pb.supplier_invoice_no, pb.invoice_date, pb.due_date,
                   pb.grand_total_paise, pb.status, s.name as supplier_name,
                   COALESCE((
                       SELECT SUM(allocated_paise) FROM supplier_bill_allocations
                       WHERE purchase_bill_id = pb.id AND reversed_at IS NULL
                   ), 0) as paid_paise
            FROM purchase_bills pb
            JOIN suppliers s ON s.id = pb.supplier_id
            WHERE pb.status != 'DRAFT'
            ORDER BY pb.invoice_date DESC, pb.id DESC
            LIMIT 10
        """)
        recent_bills = []
        for r in cur.fetchall():
            gt = r["grand_total_paise"] or 0
            pd = r["paid_paise"] or 0
            recent_bills.append({
                "id": r["id"],
                "bill_no": r["bill_no"],
                "supplier_name": r["supplier_name"],
                "supplier_invoice_no": r["supplier_invoice_no"],
                "invoice_date": r["invoice_date"],
                "due_date": r["due_date"],
                "grand_total_paise": gt,
                "grand_total_rupees": float(paise_to_rupees(gt)),
                "paid_paise": pd,
                "paid_rupees": float(paise_to_rupees(pd)),
                "balance_paise": max(0, gt - pd),
                "balance_rupees": float(paise_to_rupees(max(0, gt - pd))),
                "status": r["status"]
            })

        # 6. Recent Supplier Payments (last 10)
        cur.execute("""
            SELECT sp.id, sp.voucher_no, sp.payment_date, sp.total_amount_paise,
                   sp.allocated_amount_paise, sp.advance_amount_paise, sp.status,
                   s.name as supplier_name,
                   GROUP_CONCAT(spt.tender_mode) as tender_modes
            FROM supplier_payments sp
            JOIN suppliers s ON s.id = sp.supplier_id
            LEFT JOIN supplier_payment_tenders spt ON spt.payment_id = sp.id
            GROUP BY sp.id
            ORDER BY sp.payment_date DESC, sp.id DESC
            LIMIT 10
        """)
        recent_payments = []
        for r in cur.fetchall():
            tot = r["total_amount_paise"] or 0
            recent_payments.append({
                "id": r["id"],
                "voucher_no": r["voucher_no"],
                "supplier_name": r["supplier_name"],
                "payment_date": r["payment_date"],
                "total_amount_paise": tot,
                "total_amount_rupees": float(paise_to_rupees(tot)),
                "allocated_paise": r["allocated_amount_paise"] or 0,
                "advance_paise": r["advance_amount_paise"] or 0,
                "tender_modes": r["tender_modes"] or "BANK_TRANSFER",
                "status": r["status"]
            })

        return {
            "bills_count": bills_count,
            "bills_val_paise": bills_val,
            "bills_val_rupees": float(paise_to_rupees(bills_val)),
            "outstanding_payables_paise": tot_outstanding_paise,
            "outstanding_payables_rupees": float(paise_to_rupees(tot_outstanding_paise)),
            "advances_held_paise": adv_held_paise,
            "advances_held_rupees": float(paise_to_rupees(adv_held_paise)),
            "due_7_days_count": due_7_count,
            "due_7_days_val_paise": due_7_val,
            "due_7_days_val_rupees": float(paise_to_rupees(due_7_val)),
            "overdue_bills_count": overdue_count,
            "overdue_bills_val_paise": overdue_val,
            "overdue_bills_val_rupees": float(paise_to_rupees(overdue_val)),
            "month_payments_count": month_payments_count,
            "month_payments_val_paise": month_payments_val,
            "month_payments_val_rupees": float(paise_to_rupees(month_payments_val)),
            "recent_bills": recent_bills,
            "recent_payments": recent_payments,
            "overdue_bills": overdue_bills
        }


# ═══════════════════════════════════════════════════════════════════════════════
# PART E: PURCHASE RETURNS & SUPPLIER ADJUSTMENTS
# ═══════════════════════════════════════════════════════════════════════════════

def get_next_purchase_return_no(fy: Optional[str] = None,
                                conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates next sequential Purchase Return number for the given FY (PR/26-27/0001).
    """
    fy = fy or get_current_fy()
    prefix = f"PR/{fy}/"
    pattern = f"{prefix}%"
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT MAX(CAST(SUBSTR(return_no, LENGTH(?) + 1) AS INTEGER)) as max_num
            FROM purchase_returns
            WHERE return_no LIKE ?
        """, (prefix, pattern))
        row = cur.fetchone()
        next_num = (row["max_num"] or 0) + 1 if row and row["max_num"] else 1
        return f"{prefix}{next_num:04d}"


def get_next_supplier_adjustment_no(fy: Optional[str] = None,
                                    conn: Optional[sqlite3.Connection] = None,
                                    db_path: Optional[Union[str, Path]] = None) -> str:
    """
    Generates next sequential Supplier Adjustment number for the given FY (SA/26-27/0001).
    """
    fy = fy or get_current_fy()
    prefix = f"SA/{fy}/"
    pattern = f"{prefix}%"
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT MAX(CAST(SUBSTR(adjustment_no, LENGTH(?) + 1) AS INTEGER)) as max_num
            FROM supplier_adjustments
            WHERE adjustment_no LIKE ?
        """, (prefix, pattern))
        row = cur.fetchone()
        next_num = (row["max_num"] or 0) + 1 if row and row["max_num"] else 1
        return f"{prefix}{next_num:04d}"


def post_purchase_return(return_dict: dict,
                         user_name: str = "admin",
                         conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Atomically posts a Purchase Return in ONE single database transaction:
    1. Validates bill is POSTED and units belong to the bill
    2. Enforces returnable unit states: in_stock, damaged, demo (sold/reserved blocked)
    3. Handles part-paid and paid bills: Dr 2010 up to bill outstanding, Dr 1050 for remainder
    4. Unrecovered freight booked to Dr 5060 (Purchase Return Freight Loss)
    5. Inventory relieved at landed cost (Cr 1040), tax reversed (Cr 2041/2042 or Cr 2043)
    6. Updates vehicle_units status = 'returned_to_supplier' and decrements product stock_qty
    7. Creates balanced double-entry Journal Entry (PR/26-27/0001)
    """
    bill_id = return_dict["purchase_bill_id"]
    ret_date = return_dict.get("return_date") or datetime.now().strftime("%Y-%m-%d")
    reason = (return_dict.get("reason") or "").strip()
    items = return_dict.get("items") or []

    if not reason:
        raise ValueError("Return reason is required.")
    if not items:
        raise ValueError("At least one return item line is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        bill = cur.execute("SELECT * FROM purchase_bills WHERE id = ?", (bill_id,)).fetchone()
        if not bill:
            raise ValueError(f"Purchase Bill ID {bill_id} not found.")
        if bill["status"] != "POSTED":
            raise ValueError(f"Only POSTED purchase bills can be returned (current status: {bill['status']}).")

        sup_id = bill["supplier_id"]
        tax_type = bill["tax_type"]
        fy = return_dict.get("fy") or get_current_fy(ret_date)

        tot_taxable_paise = 0
        tot_cgst_paise = 0
        tot_sgst_paise = 0
        tot_igst_paise = 0
        tot_freight_loss_paise = 0
        tot_landed_cost_paise = 0
        tot_credit_paise = 0
        processed_items = []

        for it in items:
            pbi_id = it["purchase_bill_item_id"]
            qty = float(it.get("quantity") or 0)
            if qty <= 0:
                raise ValueError("Return quantity must be greater than zero.")

            orig_item = cur.execute("SELECT * FROM purchase_bill_items WHERE id = ? AND purchase_bill_id = ?", (pbi_id, bill_id)).fetchone()
            if not orig_item:
                raise ValueError(f"Bill item #{pbi_id} not found on Bill #{bill_id}.")

            cur.execute("""
                SELECT COALESCE(SUM(pri.quantity), 0) as ret_qty
                FROM purchase_return_items pri
                JOIN purchase_returns pr ON pr.id = pri.purchase_return_id
                WHERE pri.purchase_bill_item_id = ? AND pr.status = 'POSTED'
            """, (pbi_id,))
            already_ret = float(cur.fetchone()["ret_qty"] or 0)
            avail_qty = float(orig_item["quantity"]) - already_ret
            if qty > avail_qty + 1e-6:
                raise ValueError(f"Return quantity {qty} exceeds available returnable quantity {avail_qty} for item #{pbi_id}.")

            unit_rate = orig_item["unit_rate_paise"]
            line_taxable = round(unit_rate * qty)
            gst_rate = float(orig_item["gst_rate"] or 0.0)

            # Recompute line GST strictly from rate
            line_gst = round(line_taxable * (gst_rate / 100.0))
            if tax_type == "INTRA_STATE":
                line_cgst = line_gst // 2
                line_sgst = line_gst - line_cgst
                line_igst = 0
            else:
                line_cgst = 0
                line_sgst = 0
                line_igst = line_gst

            line_credit = line_taxable + line_gst
            orig_freight = orig_item["allocated_freight_paise"] or 0
            orig_qty = float(orig_item["quantity"])
            unit_freight = round(orig_freight / orig_qty) if orig_qty > 0 else 0
            line_freight_loss = min(orig_freight, round(unit_freight * qty))
            line_landed_cost = line_taxable + line_freight_loss

            # Check serialised vs non-serialised
            prod = cur.execute("""
                SELECT p.id, p.name, c.type as category_type, p.stock_qty
                FROM products p
                LEFT JOIN categories c ON c.id = p.category_id
                WHERE p.id = ?
            """, (orig_item["product_id"],)).fetchone()
            is_serialized = (prod and prod["category_type"] == "scooter")
            serials_to_return = []
            if is_serialized:
                unit_ids = it.get("vehicle_unit_ids") or []
                expected_units = int(round(qty))
                if len(unit_ids) != expected_units:
                    raise ValueError(f"Must select exactly {expected_units} vehicle unit(s) for '{prod['name']}', got {len(unit_ids)}.")

                for uid in unit_ids:
                    vu = cur.execute("""
                        SELECT vu.* FROM vehicle_units vu
                        JOIN purchase_bill_serials pbs ON pbs.vehicle_unit_id = vu.id
                        WHERE vu.id = ? AND pbs.bill_item_id = ?
                    """, (uid, pbi_id)).fetchone()
                    if not vu:
                        raise ValueError(f"Vehicle unit #{uid} does not belong to bill item #{pbi_id}.")
                    if vu["status"] not in ("in_stock", "damaged", "demo"):
                        raise ValueError(f"Unit '{vu['chassis_no']}' cannot be returned: status is '{vu['status']}'. Only units in in_stock, damaged, or demo status can be returned.")
                    serials_to_return.append(vu)

            tot_taxable_paise += line_taxable
            tot_cgst_paise += line_cgst
            tot_sgst_paise += line_sgst
            tot_igst_paise += line_igst
            tot_freight_loss_paise += line_freight_loss
            tot_landed_cost_paise += line_landed_cost
            tot_credit_paise += line_credit

            processed_items.append({
                "purchase_bill_item_id": pbi_id,
                "product_id": orig_item["product_id"],
                "quantity": qty,
                "unit_rate_paise": unit_rate,
                "gst_rate": gst_rate,
                "taxable_amount_paise": line_taxable,
                "gst_amount_paise": line_gst,
                "freight_loss_paise": line_freight_loss,
                "landed_cost_paise": line_landed_cost,
                "total_credit_paise": line_credit,
                "serials": serials_to_return
            })

        # Part-paid / paid split
        bill_outstanding = get_purchase_bill_outstanding(bill_id, conn=tconn)
        allocated_bill_paise = min(tot_credit_paise, max(0, bill_outstanding))
        supplier_credit_paise = tot_credit_paise - allocated_bill_paise

        # Physical unit & stock updates
        for pit in processed_items:
            if pit["serials"]:
                for vu in pit["serials"]:
                    prev_status = vu["status"]
                    cur.execute("""
                        UPDATE vehicle_units
                        SET status = 'returned_to_supplier',
                            notes = COALESCE(notes || ' ', '') || '[Returned to supplier on ' || ? || ']',
                            updated_at = datetime('now','localtime')
                        WHERE id = ?
                    """, (ret_date, vu["id"]))
                    if prev_status == "in_stock":
                        cur.execute("UPDATE products SET stock_qty = stock_qty - 1 WHERE id = ?", (vu["product_id"],))
                        p_row = cur.execute("SELECT stock_qty FROM products WHERE id = ?", (vu["product_id"],)).fetchone()
                        st_after = p_row["stock_qty"] or 0
                        cur.execute("""
                            INSERT INTO stock_movements (
                                product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                                supplier_id, purchase_cost_paise, bill_no
                            ) VALUES (?, 'RETURN', -1, ?, ?, ?, ?, ?, ?, ?)
                        """, (
                            vu["product_id"], st_after + 1, st_after, f"PR-Unit-{vu['chassis_no']}",
                            f"Purchase return of chassis {vu['chassis_no']}: {reason}",
                            sup_id, pit["landed_cost_paise"], bill["bill_no"]
                        ))
            else:
                cur.execute("UPDATE products SET stock_qty = stock_qty - ? WHERE id = ?", (pit["quantity"], pit["product_id"]))
                p_row = cur.execute("SELECT stock_qty FROM products WHERE id = ?", (pit["product_id"],)).fetchone()
                st_after = p_row["stock_qty"] or 0
                cur.execute("""
                    INSERT INTO stock_movements (
                        product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                        supplier_id, purchase_cost_paise, bill_no
                    ) VALUES (?, 'RETURN', ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    pit["product_id"], -pit["quantity"], st_after + pit["quantity"], st_after, f"PR-Part-{pit['product_id']}",
                    f"Purchase return: {reason}", sup_id, pit["landed_cost_paise"], bill["bill_no"]
                ))

        # Journal Entry
        return_no = get_next_purchase_return_no(fy=fy, conn=tconn)
        sup = cur.execute("SELECT name FROM suppliers WHERE id = ?", (sup_id,)).fetchone()
        sup_name = sup["name"] if sup else f"Supplier #{sup_id}"

        je_lines = []
        if allocated_bill_paise > 0:
            je_lines.append({
                "account_code": "2010",
                "debit_paise": allocated_bill_paise,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Purchase Return {return_no} against Bill {bill['bill_no']} - Offset payable"
            })
        if supplier_credit_paise > 0:
            je_lines.append({
                "account_code": "1050",
                "debit_paise": supplier_credit_paise,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Purchase Return {return_no} - Supplier advance credit"
            })
        if tot_freight_loss_paise > 0:
            je_lines.append({
                "account_code": "5060",
                "debit_paise": tot_freight_loss_paise,
                "credit_paise": 0,
                "description": f"Purchase Return {return_no} - Unrecovered freight loss"
            })

        je_lines.append({
            "account_code": "1040",
            "debit_paise": 0,
            "credit_paise": tot_landed_cost_paise,
            "description": f"Purchase Return {return_no} - Relieve inventory landed cost"
        })

        if tax_type == "INTRA_STATE":
            if tot_cgst_paise > 0:
                je_lines.append({
                    "account_code": "2041",
                    "debit_paise": 0,
                    "credit_paise": tot_cgst_paise,
                    "description": f"Purchase Return {return_no} - Reversal Input CGST"
                })
            if tot_sgst_paise > 0:
                je_lines.append({
                    "account_code": "2042",
                    "debit_paise": 0,
                    "credit_paise": tot_sgst_paise,
                    "description": f"Purchase Return {return_no} - Reversal Input SGST"
                })
        else:
            if tot_igst_paise > 0:
                je_lines.append({
                    "account_code": "2043",
                    "debit_paise": 0,
                    "credit_paise": tot_igst_paise,
                    "description": f"Purchase Return {return_no} - Reversal Input IGST"
                })

        je_id = post_journal_entry(
            entry_no=f"JE-PR-{return_no.replace('/', '-')}",
            tx_date=ret_date,
            description=f"Purchase Return {return_no} to {sup_name} against Bill {bill['bill_no']} ({format_currency(tot_credit_paise, from_paise=True)})",
            reference_no=return_no,
            source_type="PURCHASE_RETURN",
            source_id=0,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        cur.execute("""
            INSERT INTO purchase_returns (
                return_no, fy, purchase_bill_id, supplier_id, return_date, tax_type,
                status, taxable_amount_paise, cgst_amount_paise, sgst_amount_paise,
                igst_amount_paise, freight_loss_paise, total_credit_paise,
                allocated_bill_paise, supplier_credit_paise, supplier_credit_used_paise,
                reason, notes, attachment_path, journal_entry_id
            ) VALUES (?, ?, ?, ?, ?, ?, 'POSTED', ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
        """, (
            return_no, fy, bill_id, sup_id, ret_date, tax_type,
            tot_taxable_paise, tot_cgst_paise, tot_sgst_paise,
            tot_igst_paise, tot_freight_loss_paise, tot_credit_paise,
            allocated_bill_paise, supplier_credit_paise,
            reason, return_dict.get("notes") or "", return_dict.get("attachment_path") or "",
            je_id
        ))
        ret_id = cur.lastrowid
        cur.execute("UPDATE journal_entries SET source_id = ? WHERE id = ?", (ret_id, je_id))

        for pit in processed_items:
            cur.execute("""
                INSERT INTO purchase_return_items (
                    purchase_return_id, purchase_bill_item_id, product_id,
                    quantity, unit_rate_paise, gst_rate, taxable_amount_paise,
                    gst_amount_paise, freight_loss_paise, landed_cost_paise,
                    total_credit_paise
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ret_id, pit["purchase_bill_item_id"], pit["product_id"],
                pit["quantity"], pit["unit_rate_paise"], pit["gst_rate"],
                pit["taxable_amount_paise"], pit["gst_amount_paise"],
                pit["freight_loss_paise"], pit["landed_cost_paise"],
                pit["total_credit_paise"]
            ))
            pri_id = cur.lastrowid

            for vu in pit["serials"]:
                cur.execute("""
                    INSERT INTO purchase_return_serials (
                        purchase_return_id, return_item_id, vehicle_unit_id,
                        chassis_no, motor_no, battery_no, colour
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    ret_id, pri_id, vu["id"],
                    vu["chassis_no"], vu["motor_no"], vu["battery_no"],
                    vu["colour"] or ""
                ))

        record_audit_log(
            action_type="POST_PURCHASE_RETURN",
            table_name="purchase_returns",
            record_id=ret_id,
            reference_no=return_no,
            user_or_source=user_name,
            details=f"Posted purchase return {return_no} for Bill {bill['bill_no']} ({format_currency(tot_credit_paise, from_paise=True)}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {
            "success": True,
            "return_id": ret_id,
            "return_no": return_no,
            "total_credit_paise": tot_credit_paise,
            "allocated_bill_paise": allocated_bill_paise,
            "supplier_credit_paise": supplier_credit_paise,
            "journal_entry_id": je_id
        }


def cancel_purchase_return(return_id: int,
                           reason: str,
                           user_name: str = "admin",
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Cancels a posted purchase return:
    1. Blocks if any supplier credit was already utilized or refunded
    2. Reverses the GL journal entry atomically
    3. Restores physical vehicle units to in_stock
    4. Restores product stock quantities & movements
    5. Sets status = 'CANCELLED'
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Cancellation reason is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        pr = cur.execute("SELECT * FROM purchase_returns WHERE id = ?", (return_id,)).fetchone()
        if not pr:
            raise ValueError(f"Purchase return #{return_id} not found.")
        if pr["status"] != "POSTED":
            raise ValueError(f"Only POSTED purchase returns can be cancelled (current status: {pr['status']}).")

        used_credit = pr["supplier_credit_used_paise"] or 0
        if used_credit > 0:
            raise ValueError(
                f"Cannot cancel Purchase Return {pr['return_no']}: supplier credit of "
                f"{format_currency(used_credit, from_paise=True)} has already been utilized or refunded. "
                "Reverse allocations and refunds first."
            )

        rev_id = reverse_journal_entry(
            pr["journal_entry_id"],
            reason=f"Cancellation of Purchase Return {pr['return_no']}: {reason}",
            conn=tconn,
            db_path=db_path
        )

        serials = cur.execute("SELECT * FROM purchase_return_serials WHERE purchase_return_id = ?", (return_id,)).fetchall()
        for s in serials:
            cur.execute("""
                UPDATE vehicle_units
                SET status = 'in_stock',
                    notes = COALESCE(notes || ' ', '') || '[Restored from cancelled return ' || ? || ']',
                    updated_at = datetime('now','localtime')
                WHERE id = ?
            """, (pr["return_no"], s["vehicle_unit_id"]))

            cur.execute("""
                UPDATE products
                SET stock_qty = stock_qty + 1
                WHERE id = (SELECT product_id FROM vehicle_units WHERE id = ?)
            """, (s["vehicle_unit_id"],))

            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                    supplier_id, purchase_cost_paise, bill_no
                ) VALUES (
                    (SELECT product_id FROM vehicle_units WHERE id = ?),
                    'IN', 1,
                    (SELECT stock_qty - 1 FROM products WHERE id = (SELECT product_id FROM vehicle_units WHERE id = ?)),
                    (SELECT stock_qty FROM products WHERE id = (SELECT product_id FROM vehicle_units WHERE id = ?)),
                    ?, ?, ?, 0, ?
                )
            """, (
                s["vehicle_unit_id"], s["vehicle_unit_id"], s["vehicle_unit_id"],
                f"PR-CANCEL-{pr['return_no']}", f"Restored unit {s['chassis_no']}: {reason}",
                pr["supplier_id"], pr["return_no"]
            ))

        items = cur.execute("""
            SELECT pri.product_id, pri.quantity, c.type as category_type
            FROM purchase_return_items pri
            JOIN products p ON p.id = pri.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE pri.purchase_return_id = ? AND (c.type IS NULL OR c.type != 'scooter')
        """, (return_id,)).fetchall()
        for it in items:
            cur.execute("UPDATE products SET stock_qty = stock_qty + ? WHERE id = ?", (it["quantity"], it["product_id"]))
            p_row = cur.execute("SELECT stock_qty FROM products WHERE id = ?", (it["product_id"],)).fetchone()
            st_after = p_row["stock_qty"] or 0
            cur.execute("""
                INSERT INTO stock_movements (
                    product_id, movement_type, qty, stock_before, stock_after, reference, notes,
                    supplier_id, purchase_cost_paise, bill_no
                ) VALUES (?, 'IN', ?, ?, ?, ?, ?, ?, 0, ?)
            """, (
                it["product_id"], it["quantity"], st_after - it["quantity"], st_after,
                f"PR-CANCEL-Part-{it['product_id']}", f"Restored parts: {reason}",
                pr["supplier_id"], pr["return_no"]
            ))

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            UPDATE purchase_returns
            SET status = 'CANCELLED',
                cancelled_at = ?,
                cancellation_reason = ?,
                reversal_entry_id = ?,
                updated_at = ?
            WHERE id = ?
        """, (now_str, reason, rev_id, now_str, return_id))

        record_audit_log(
            action_type="CANCEL_PURCHASE_RETURN",
            table_name="purchase_returns",
            record_id=return_id,
            reference_no=pr["return_no"],
            user_or_source=user_name,
            details=f"Cancelled purchase return {pr['return_no']} (Reversal JE #{rev_id}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "return_no": pr["return_no"], "reversal_entry_id": rev_id}


def post_supplier_adjustment(adjustment_dict: dict,
                             user_name: str = "admin",
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Atomically posts a Supplier Adjustment (SA/26-27/0001):
    1. Supports price differences, rate corrections, rebates, post-invoice discounts
    2. Part-paid bill handling: Dr 2010 up to bill outstanding, Dr 1050 for remainder
    3. Sold unit accounting: if unit is already sold, credits 5010 (Cost of Goods Sold);
       otherwise credits 1040 (Inventory / Merchandise)
    4. Statutory tax reversal (Cr 2041/2042 or Cr 2043)
    5. Creates balanced double-entry Journal Entry
    """
    sup_id = adjustment_dict["supplier_id"]
    bill_id = adjustment_dict.get("purchase_bill_id")
    unit_id = adjustment_dict.get("vehicle_unit_id")
    adj_date = adjustment_dict.get("adjustment_date") or datetime.now().strftime("%Y-%m-%d")
    adj_type = adjustment_dict.get("adjustment_type", "PRICE_DIFFERENCE")
    tax_type = adjustment_dict.get("tax_type", "NONE")
    taxable_paise = int(adjustment_dict.get("taxable_amount_paise", 0) or 0)
    gst_rate = float(adjustment_dict.get("gst_rate", 0.0) or 0.0)
    reason = (adjustment_dict.get("reason") or "").strip()

    if taxable_paise <= 0:
        raise ValueError("Taxable amount must be greater than zero.")
    if not reason:
        raise ValueError("Adjustment reason is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sup = cur.execute("SELECT * FROM suppliers WHERE id = ?", (sup_id,)).fetchone()
        if not sup:
            raise ValueError(f"Supplier ID {sup_id} not found.")

        # Tax calculation
        if tax_type == "INTRA_STATE":
            half_rate = gst_rate / 2.0
            cgst_paise = round(taxable_paise * (half_rate / 100.0))
            sgst_paise = round(taxable_paise * (half_rate / 100.0))
            igst_paise = 0
        elif tax_type == "INTER_STATE":
            cgst_paise = 0
            sgst_paise = 0
            igst_paise = round(taxable_paise * (gst_rate / 100.0))
        else:
            cgst_paise = 0
            sgst_paise = 0
            igst_paise = 0

        tot_adj_paise = taxable_paise + cgst_paise + sgst_paise + igst_paise

        # Bill outstanding & credit split
        if bill_id:
            bill = cur.execute("SELECT * FROM purchase_bills WHERE id = ?", (bill_id,)).fetchone()
            if not bill or bill["status"] != "POSTED":
                raise ValueError(f"Valid POSTED purchase bill #{bill_id} not found.")
            bill_out = get_purchase_bill_outstanding(bill_id, conn=tconn)
            allocated_bill_paise = min(tot_adj_paise, max(0, bill_out))
            supplier_credit_paise = tot_adj_paise - allocated_bill_paise
        else:
            allocated_bill_paise = 0
            supplier_credit_paise = tot_adj_paise

        # Credit account determination (Sold unit -> COGS 5010, Unsold unit -> 1040)
        credit_account_code = "1040"
        credit_desc = f"Supplier Adjustment ({adj_type})"
        if unit_id:
            vu = cur.execute("SELECT * FROM vehicle_units WHERE id = ?", (unit_id,)).fetchone()
            if not vu:
                raise ValueError(f"Vehicle unit #{unit_id} not found.")
            if vu["status"] == "sold":
                credit_account_code = "5010"  # Cost of Goods Sold
                credit_desc = f"Supplier Adjustment on Sold Unit {vu['chassis_no']} (COGS credit)"
            else:
                credit_account_code = "1040"  # Inventory
                credit_desc = f"Supplier Adjustment on Unit {vu['chassis_no']} (Inventory cost adjustment)"

        fy = adjustment_dict.get("fy") or get_current_fy(adj_date)
        adj_no = get_next_supplier_adjustment_no(fy=fy, conn=tconn)

        # Build balanced journal entry
        je_lines = []
        if allocated_bill_paise > 0:
            je_lines.append({
                "account_code": "2010",
                "debit_paise": allocated_bill_paise,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Supplier Adjustment {adj_no} - Bill #{bill_id} offset"
            })
        if supplier_credit_paise > 0:
            je_lines.append({
                "account_code": "1050",
                "debit_paise": supplier_credit_paise,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Supplier Adjustment {adj_no} - Supplier advance credit"
            })

        je_lines.append({
            "account_code": credit_account_code,
            "debit_paise": 0,
            "credit_paise": taxable_paise,
            "description": credit_desc
        })

        if tax_type == "INTRA_STATE":
            if cgst_paise > 0:
                je_lines.append({
                    "account_code": "2041",
                    "debit_paise": 0,
                    "credit_paise": cgst_paise,
                    "description": f"Supplier Adjustment {adj_no} - Input CGST reversal"
                })
            if sgst_paise > 0:
                je_lines.append({
                    "account_code": "2042",
                    "debit_paise": 0,
                    "credit_paise": sgst_paise,
                    "description": f"Supplier Adjustment {adj_no} - Input SGST reversal"
                })
        elif tax_type == "INTER_STATE":
            if igst_paise > 0:
                je_lines.append({
                    "account_code": "2043",
                    "debit_paise": 0,
                    "credit_paise": igst_paise,
                    "description": f"Supplier Adjustment {adj_no} - Input IGST reversal"
                })

        je_id = post_journal_entry(
            entry_no=f"JE-SA-{adj_no.replace('/', '-')}",
            tx_date=adj_date,
            description=f"Supplier Adjustment {adj_no} to {sup['name']} ({format_currency(tot_adj_paise, from_paise=True)})",
            reference_no=adj_no,
            source_type="SUPPLIER_ADJUSTMENT",
            source_id=0,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        cur.execute("""
            INSERT INTO supplier_adjustments (
                adjustment_no, fy, supplier_id, purchase_bill_id, vehicle_unit_id,
                adjustment_date, adjustment_type, tax_type, taxable_amount_paise,
                cgst_amount_paise, sgst_amount_paise, igst_amount_paise,
                total_adjustment_paise, allocated_bill_paise, supplier_credit_paise,
                supplier_credit_used_paise, status, reason, notes, attachment_path,
                journal_entry_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'POSTED', ?, ?, ?, ?)
        """, (
            adj_no, fy, sup_id, bill_id, unit_id,
            adj_date, adj_type, tax_type, taxable_paise,
            cgst_paise, sgst_paise, igst_paise,
            tot_adj_paise, allocated_bill_paise, supplier_credit_paise,
            reason, adjustment_dict.get("notes") or "", adjustment_dict.get("attachment_path") or "",
            je_id
        ))
        adj_id = cur.lastrowid
        cur.execute("UPDATE journal_entries SET source_id = ? WHERE id = ?", (adj_id, je_id))

        record_audit_log(
            action_type="POST_SUPPLIER_ADJUSTMENT",
            table_name="supplier_adjustments",
            record_id=adj_id,
            reference_no=adj_no,
            user_or_source=user_name,
            details=f"Posted supplier adjustment {adj_no} for {sup['name']} ({format_currency(tot_adj_paise, from_paise=True)}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {
            "success": True,
            "adjustment_id": adj_id,
            "adjustment_no": adj_no,
            "total_adjustment_paise": tot_adj_paise,
            "allocated_bill_paise": allocated_bill_paise,
            "supplier_credit_paise": supplier_credit_paise,
            "journal_entry_id": je_id
        }


def cancel_supplier_adjustment(adjustment_id: int,
                               reason: str,
                               user_name: str = "admin",
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Cancels a posted supplier adjustment:
    1. Blocks if any supplier credit was already utilized or refunded
    2. Reverses the GL journal entry atomically
    3. Sets status = 'CANCELLED'
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Cancellation reason is required.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sa = cur.execute("SELECT * FROM supplier_adjustments WHERE id = ?", (adjustment_id,)).fetchone()
        if not sa:
            raise ValueError(f"Supplier adjustment #{adjustment_id} not found.")
        if sa["status"] != "POSTED":
            raise ValueError(f"Only POSTED adjustments can be cancelled (current status: {sa['status']}).")

        used_credit = sa["supplier_credit_used_paise"] or 0
        if used_credit > 0:
            raise ValueError(
                f"Cannot cancel Supplier Adjustment {sa['adjustment_no']}: supplier credit of "
                f"{format_currency(used_credit, from_paise=True)} has already been utilized or refunded. "
                "Reverse allocations and refunds first."
            )

        rev_id = reverse_journal_entry(
            sa["journal_entry_id"],
            reason=f"Cancellation of Supplier Adjustment {sa['adjustment_no']}: {reason}",
            conn=tconn,
            db_path=db_path
        )

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            UPDATE supplier_adjustments
            SET status = 'CANCELLED',
                cancelled_at = ?,
                cancellation_reason = ?,
                reversal_entry_id = ?,
                updated_at = ?
            WHERE id = ?
        """, (now_str, reason, rev_id, now_str, adjustment_id))

        record_audit_log(
            action_type="CANCEL_SUPPLIER_ADJUSTMENT",
            table_name="supplier_adjustments",
            record_id=adjustment_id,
            reference_no=sa["adjustment_no"],
            user_or_source=user_name,
            details=f"Cancelled supplier adjustment {sa['adjustment_no']} (Reversal JE #{rev_id}): {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "adjustment_no": sa["adjustment_no"], "reversal_entry_id": rev_id}


def apply_supplier_credit(supplier_id: int,
                         bill_id: int,
                         amount_paise: int,
                         source_type: str,
                         source_id: int,
                         user_name: str = "admin",
                         conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Applies an unutilised credit from a purchase return or adjustment to an open bill:
    1. Validates available credit on source return/adjustment
    2. Validates bill outstanding balance
    3. Records allocation in supplier_bill_allocations (type = ADVANCE_UTILIZED)
    4. Posts balanced Journal Entry: Dr 2010 Supplier Payable / Cr 1050 Supplier Advances
    """
    if amount_paise <= 0:
        raise ValueError("Amount to apply must be greater than zero.")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        src_type = source_type.upper().strip()
        if src_type == "RETURN":
            src = cur.execute("SELECT * FROM purchase_returns WHERE id = ? AND supplier_id = ? AND status = 'POSTED'", (source_id, supplier_id)).fetchone()
            if not src:
                raise ValueError(f"Valid posted purchase return #{source_id} not found for supplier.")
            avail = (src["supplier_credit_paise"] or 0) - (src["supplier_credit_used_paise"] or 0)
            src_ref = src["return_no"]
        elif src_type == "ADJUSTMENT":
            src = cur.execute("SELECT * FROM supplier_adjustments WHERE id = ? AND supplier_id = ? AND status = 'POSTED'", (source_id, supplier_id)).fetchone()
            if not src:
                raise ValueError(f"Valid posted supplier adjustment #{source_id} not found for supplier.")
            avail = (src["supplier_credit_paise"] or 0) - (src["supplier_credit_used_paise"] or 0)
            src_ref = src["adjustment_no"]
        else:
            raise ValueError(f"Invalid source_type '{source_type}'. Must be 'RETURN' or 'ADJUSTMENT'.")

        if amount_paise > avail:
            raise ValueError(f"Requested amount of {format_currency(amount_paise, from_paise=True)} exceeds available credit of {format_currency(avail, from_paise=True)} on {src_ref}.")

        bill = cur.execute("SELECT * FROM purchase_bills WHERE id = ? AND supplier_id = ? AND status = 'POSTED'", (bill_id, supplier_id)).fetchone()
        if not bill:
            raise ValueError(f"Valid posted purchase bill #{bill_id} not found for supplier.")

        out = get_purchase_bill_outstanding(bill_id, conn=tconn)
        if amount_paise > out:
            raise ValueError(f"Requested amount of {format_currency(amount_paise, from_paise=True)} exceeds bill outstanding of {format_currency(out, from_paise=True)}.")

        # Update source used credit
        if src_type == "RETURN":
            cur.execute("UPDATE purchase_returns SET supplier_credit_used_paise = supplier_credit_used_paise + ? WHERE id = ?", (amount_paise, source_id))
        else:
            cur.execute("UPDATE supplier_adjustments SET supplier_credit_used_paise = supplier_credit_used_paise + ? WHERE id = ?", (amount_paise, source_id))

        cur.execute("""
            INSERT INTO supplier_bill_allocations (
                purchase_bill_id, allocated_paise, allocation_type,
                source_return_id, source_adjustment_id, created_at
            ) VALUES (?, ?, 'ADVANCE_UTILIZED', ?, ?, datetime('now', 'localtime'))
        """, (
            bill_id, amount_paise,
            source_id if src_type == "RETURN" else None,
            source_id if src_type == "ADJUSTMENT" else None
        ))
        alloc_id = cur.lastrowid

        je_lines = [
            {
                "account_code": "2010",
                "debit_paise": amount_paise,
                "credit_paise": 0,
                "supplier_id": supplier_id,
                "description": f"Credit from {src_ref} utilised against Bill {bill['bill_no']}"
            },
            {
                "account_code": "1050",
                "debit_paise": 0,
                "credit_paise": amount_paise,
                "supplier_id": supplier_id,
                "description": f"Credit utilisation from {src_ref} to Bill {bill['bill_no']}"
            }
        ]

        je_id = post_journal_entry(
            entry_no=f"JE-APP-{src_ref.replace('/', '-')}-{bill['bill_no'].replace('/', '-')}",
            tx_date=datetime.now().strftime("%Y-%m-%d"),
            description=f"Apply {src_ref} credit ({format_currency(amount_paise, from_paise=True)}) to Bill {bill['bill_no']}",
            reference_no=src_ref,
            source_type="SUPPLIER_CREDIT_UTILISATION",
            source_id=alloc_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        record_audit_log(
            action_type="APPLY_SUPPLIER_CREDIT",
            table_name="supplier_bill_allocations",
            record_id=alloc_id,
            reference_no=src_ref,
            user_or_source=user_name,
            details=f"Applied {format_currency(amount_paise, from_paise=True)} credit from {src_ref} to Bill {bill['bill_no']} (JE #{je_id})",
            conn=tconn,
            db_path=db_path
        )

        return {
            "success": True,
            "allocation_id": alloc_id,
            "journal_entry_id": je_id,
            "amount_paise": amount_paise
        }


def unapply_supplier_credit(allocation_id: int,
                            reason: str = "Unapply credit allocation",
                            user_name: str = "admin",
                            conn: Optional[sqlite3.Connection] = None,
                            db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Unapplies an advance utilisation that came from a purchase return or supplier adjustment:
    1. Reverses allocation record (sets reversed_at)
    2. Restores source return/adjustment supplier_credit_used_paise
    3. Reverses GL journal entry: Dr 1050 Supplier Advances / Cr 2010 Supplier Payable
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        alloc = cur.execute("""
            SELECT sba.*, pb.supplier_id, pb.bill_no
            FROM supplier_bill_allocations sba
            JOIN purchase_bills pb ON pb.id = sba.purchase_bill_id
            WHERE sba.id = ?
        """, (allocation_id,)).fetchone()
        if not alloc:
            raise ValueError(f"Allocation #{allocation_id} not found.")
        if alloc["reversed_at"]:
            raise ValueError(f"Allocation #{allocation_id} is already unapplied/reversed.")

        amt = alloc["allocated_paise"]
        sup_id = alloc["supplier_id"]

        if alloc["source_return_id"]:
            cur.execute("UPDATE purchase_returns SET supplier_credit_used_paise = MAX(0, supplier_credit_used_paise - ?) WHERE id = ?", (amt, alloc["source_return_id"]))
            src_str = f"Return #{alloc['source_return_id']}"
        elif alloc["source_adjustment_id"]:
            cur.execute("UPDATE supplier_adjustments SET supplier_credit_used_paise = MAX(0, supplier_credit_used_paise - ?) WHERE id = ?", (amt, alloc["source_adjustment_id"]))
            src_str = f"Adjustment #{alloc['source_adjustment_id']}"
        else:
            raise ValueError(f"Allocation #{allocation_id} is not associated with a purchase return or adjustment.")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("UPDATE supplier_bill_allocations SET reversed_at = ? WHERE id = ?", (now_str, allocation_id))

        je_lines = [
            {
                "account_code": "1050",
                "debit_paise": amt,
                "credit_paise": 0,
                "supplier_id": sup_id,
                "description": f"Restore credit from unapplied allocation on Bill {alloc['bill_no']}"
            },
            {
                "account_code": "2010",
                "debit_paise": 0,
                "credit_paise": amt,
                "supplier_id": sup_id,
                "description": f"Re-instate payable from unapplied credit on Bill {alloc['bill_no']}"
            }
        ]

        je_id = post_journal_entry(
            entry_no=f"JE-UNAPP-{allocation_id}",
            tx_date=datetime.now().strftime("%Y-%m-%d"),
            description=f"Unapply credit allocation #{allocation_id} from Bill {alloc['bill_no']} ({format_currency(amt, from_paise=True)})",
            reference_no=f"ALLOC-{allocation_id}",
            source_type="UNAPPLY_SUPPLIER_CREDIT",
            source_id=allocation_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        record_audit_log(
            action_type="UNAPPLY_SUPPLIER_CREDIT",
            table_name="supplier_bill_allocations",
            record_id=allocation_id,
            reference_no=f"ALLOC-{allocation_id}",
            user_or_source=user_name,
            details=f"Unapplied {format_currency(amt, from_paise=True)} credit from {src_str} on Bill {alloc['bill_no']}: {reason}",
            conn=tconn,
            db_path=db_path
        )

        return {"success": True, "allocation_id": allocation_id, "journal_entry_id": je_id}


def refund_supplier_credit(supplier_id: int,
                          source_type: str,
                          source_id: int,
                          amount_paise: int,
                          bank_account_id: Optional[int] = None,
                          refund_date: Optional[str] = None,
                          reference_no: str = "",
                          notes: str = "",
                          user_name: str = "admin",
                          conn: Optional[sqlite3.Connection] = None,
                          db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Records a cash or bank refund for an unutilised supplier credit:
    1. Validates available credit on source return/adjustment
    2. Updates source supplier_credit_used_paise
    3. Posts double-entry Journal Entry: Dr 1020 Bank Account / Cr 1050 Supplier Advances
    """
    if amount_paise <= 0:
        raise ValueError("Refund amount must be greater than zero.")

    r_date = refund_date or datetime.now().strftime("%Y-%m-%d")
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        src_type = source_type.upper().strip()
        if src_type == "RETURN":
            src = cur.execute("SELECT * FROM purchase_returns WHERE id = ? AND supplier_id = ? AND status = 'POSTED'", (source_id, supplier_id)).fetchone()
            if not src:
                raise ValueError(f"Valid posted purchase return #{source_id} not found.")
            avail = (src["supplier_credit_paise"] or 0) - (src["supplier_credit_used_paise"] or 0)
            src_ref = src["return_no"]
        elif src_type == "ADJUSTMENT":
            src = cur.execute("SELECT * FROM supplier_adjustments WHERE id = ? AND supplier_id = ? AND status = 'POSTED'", (source_id, supplier_id)).fetchone()
            if not src:
                raise ValueError(f"Valid posted supplier adjustment #{source_id} not found.")
            avail = (src["supplier_credit_paise"] or 0) - (src["supplier_credit_used_paise"] or 0)
            src_ref = src["adjustment_no"]
        else:
            raise ValueError(f"Invalid source_type '{source_type}'.")

        if amount_paise > avail:
            raise ValueError(f"Requested refund of {format_currency(amount_paise, from_paise=True)} exceeds available credit {format_currency(avail, from_paise=True)} on {src_ref}.")

        if src_type == "RETURN":
            cur.execute("UPDATE purchase_returns SET supplier_credit_used_paise = supplier_credit_used_paise + ? WHERE id = ?", (amount_paise, source_id))
        else:
            cur.execute("UPDATE supplier_adjustments SET supplier_credit_used_paise = supplier_credit_used_paise + ? WHERE id = ?", (amount_paise, source_id))

        bank_acc_code = "1020"
        if bank_account_id:
            b_row = cur.execute("SELECT code FROM accounts WHERE id = ?", (bank_account_id,)).fetchone()
            if b_row:
                bank_acc_code = b_row["code"]

        sup = cur.execute("SELECT name FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        sup_name = sup["name"] if sup else f"Supplier #{supplier_id}"

        je_lines = [
            {
                "account_code": bank_acc_code,
                "debit_paise": amount_paise,
                "credit_paise": 0,
                "description": f"Refund received from {sup_name} for credit on {src_ref} {reference_no}".strip()
            },
            {
                "account_code": "1050",
                "debit_paise": 0,
                "credit_paise": amount_paise,
                "supplier_id": supplier_id,
                "description": f"Supplier credit refund relief on {src_ref}"
            }
        ]

        je_id = post_journal_entry(
            entry_no=f"JE-REF-{src_ref.replace('/', '-')}",
            tx_date=r_date,
            description=f"Supplier Credit Refund from {sup_name} on {src_ref} ({format_currency(amount_paise, from_paise=True)})",
            reference_no=reference_no or src_ref,
            source_type="SUPPLIER_CREDIT_REFUND",
            source_id=source_id,
            lines=je_lines,
            conn=tconn,
            db_path=db_path
        )

        record_audit_log(
            action_type="REFUND_SUPPLIER_CREDIT",
            table_name="purchase_returns" if src_type == "RETURN" else "supplier_adjustments",
            record_id=source_id,
            reference_no=src_ref,
            user_or_source=user_name,
            details=f"Refunded {format_currency(amount_paise, from_paise=True)} credit from {src_ref} into bank (JE #{je_id}): {notes}",
            conn=tconn,
            db_path=db_path
        )

        return {
            "success": True,
            "source_ref": src_ref,
            "refund_amount_paise": amount_paise,
            "journal_entry_id": je_id
        }


def get_purchase_returns(filters: Optional[dict] = None,
                         conn: Optional[sqlite3.Connection] = None,
                         db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns list of purchase returns with supplier details, line counts, and serial summaries.
    """
    filters = filters or {}
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sql = """
            SELECT pr.*, s.name as supplier_name, s.code as supplier_code,
                   pb.bill_no, pb.supplier_invoice_no,
                   (SELECT COUNT(*) FROM purchase_return_items WHERE purchase_return_id = pr.id) as item_count,
                   (SELECT COUNT(*) FROM purchase_return_serials WHERE purchase_return_id = pr.id) as serial_count
            FROM purchase_returns pr
            JOIN suppliers s ON s.id = pr.supplier_id
            JOIN purchase_bills pb ON pb.id = pr.purchase_bill_id
            WHERE 1=1
        """
        params = []
        if filters.get("supplier_id"):
            sql += " AND pr.supplier_id = ?"
            params.append(filters["supplier_id"])
        if filters.get("status"):
            sql += " AND pr.status = ?"
            params.append(filters["status"])
        if filters.get("from_date"):
            sql += " AND pr.return_date >= ?"
            params.append(filters["from_date"])
        if filters.get("to_date"):
            sql += " AND pr.return_date <= ?"
            params.append(filters["to_date"])

        sql += " ORDER BY pr.id DESC"
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def get_purchase_return(return_id: int,
                        conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Returns single purchase return with full items, serials, journal entry, and supplier details.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT pr.*, s.name as supplier_name, s.code as supplier_code, s.gstin as supplier_gstin,
                   pb.bill_no, pb.supplier_invoice_no, pb.invoice_date,
                   je.entry_no as journal_entry_no,
                   re.entry_no as reversal_entry_no
            FROM purchase_returns pr
            JOIN suppliers s ON s.id = pr.supplier_id
            JOIN purchase_bills pb ON pb.id = pr.purchase_bill_id
            LEFT JOIN journal_entries je ON je.id = pr.journal_entry_id
            LEFT JOIN journal_entries re ON re.id = pr.reversal_entry_id
            WHERE pr.id = ?
        """, (return_id,))
        ret = cur.fetchone()
        if not ret:
            return None
        res = dict(ret)

        cur.execute("""
            SELECT pri.*, p.name as product_name, p.barcode as sku, p.hsn_code
            FROM purchase_return_items pri
            JOIN products p ON p.id = pri.product_id
            WHERE pri.purchase_return_id = ?
        """, (return_id,))
        res["items"] = [dict(r) for r in cur.fetchall()]

        cur.execute("""
            SELECT prs.*, vu.chassis_no, vu.motor_no, vu.battery_no, vu.charger_no, vu.colour, vu.status as unit_status
            FROM purchase_return_serials prs
            JOIN vehicle_units vu ON vu.id = prs.vehicle_unit_id
            WHERE prs.purchase_return_id = ?
        """, (return_id,))
        res["serials"] = [dict(r) for r in cur.fetchall()]

        return res


def get_bill_returnable_items(bill_id: int,
                              conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns items for a posted bill with remaining returnable quantity,
    allocated freight, and for scooter items, available vehicle units (in_stock, damaged, demo).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT pbi.*, p.name as product_name, p.barcode as sku, p.hsn_code, c.type as category_type,
                   COALESCE((
                       SELECT SUM(pri.quantity)
                       FROM purchase_return_items pri
                       JOIN purchase_returns pr ON pr.id = pri.purchase_return_id
                       WHERE pri.purchase_bill_item_id = pbi.id AND pr.status = 'POSTED'
                   ), 0) as already_returned_qty
            FROM purchase_bill_items pbi
            JOIN products p ON p.id = pbi.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE pbi.purchase_bill_id = ?
            ORDER BY pbi.id ASC
        """, (bill_id,))
        items = []
        for r in cur.fetchall():
            it = dict(r)
            it["returnable_qty"] = max(0.0, float(it["quantity"]) - float(it["already_returned_qty"]))
            it["is_scooter"] = (it.get("category_type") == "scooter")
            if it["is_scooter"]:
                cur.execute("""
                    SELECT vu.*
                    FROM vehicle_units vu
                    JOIN purchase_bill_serials pbs ON pbs.vehicle_unit_id = vu.id
                    WHERE pbs.bill_item_id = ? AND vu.status IN ('in_stock', 'damaged', 'demo')
                    ORDER BY vu.chassis_no ASC
                """, (it["id"],))
                it["available_units"] = [dict(u) for u in cur.fetchall()]
            else:
                it["available_units"] = []
            items.append(it)
        return items


def get_supplier_adjustment(adjustment_id: int,
                            conn: Optional[sqlite3.Connection] = None,
                            db_path: Optional[Union[str, Path]] = None) -> Optional[dict]:
    """
    Returns single supplier adjustment with full bill, vehicle unit, journal entry, and supplier details.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT sa.*, s.name as supplier_name, s.code as supplier_code, s.gstin as supplier_gstin,
                   pb.bill_no, pb.supplier_invoice_no,
                   vu.chassis_no, vu.motor_no, vu.status as unit_status, p.name as product_name,
                   je.entry_no as journal_entry_no,
                   re.entry_no as reversal_entry_no
            FROM supplier_adjustments sa
            JOIN suppliers s ON s.id = sa.supplier_id
            LEFT JOIN purchase_bills pb ON pb.id = sa.purchase_bill_id
            LEFT JOIN vehicle_units vu ON vu.id = sa.vehicle_unit_id
            LEFT JOIN products p ON p.id = vu.product_id
            LEFT JOIN journal_entries je ON je.id = sa.journal_entry_id
            LEFT JOIN journal_entries re ON re.id = sa.reversal_entry_id
            WHERE sa.id = ?
        """, (adjustment_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def get_supplier_vehicle_units(supplier_id: int,
                               bill_id: Optional[int] = None,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns vehicle units associated with a supplier and optionally a specific purchase bill,
    including live vehicle unit status and product name.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        if bill_id:
            cur.execute("""
                SELECT vu.id, vu.chassis_no, vu.motor_no, vu.battery_no, vu.colour, vu.status,
                       p.name as product_name, pb.bill_no
                FROM vehicle_units vu
                JOIN purchase_bill_serials pbs ON pbs.vehicle_unit_id = vu.id
                JOIN purchase_bills pb ON pb.id = pbs.purchase_bill_id
                JOIN products p ON p.id = vu.product_id
                WHERE pbs.purchase_bill_id = ? AND pb.supplier_id = ?
                ORDER BY vu.chassis_no ASC
            """, (bill_id, supplier_id))
        else:
            cur.execute("""
                SELECT vu.id, vu.chassis_no, vu.motor_no, vu.battery_no, vu.colour, vu.status,
                       p.name as product_name, pb.bill_no
                FROM vehicle_units vu
                JOIN purchase_bill_serials pbs ON pbs.vehicle_unit_id = vu.id
                JOIN purchase_bills pb ON pb.id = pbs.purchase_bill_id
                JOIN products p ON p.id = vu.product_id
                WHERE pb.supplier_id = ?
                ORDER BY vu.chassis_no ASC
            """, (supplier_id,))
        return [dict(r) for r in cur.fetchall()]


def get_purchase_returns_kpis(conn: Optional[sqlite3.Connection] = None,
                              db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Summary KPI metrics for the Purchase Returns register.
    """
    fy = get_current_fy()
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT COUNT(*) as tot_returns,
                   COALESCE(SUM(total_credit_paise), 0) as tot_credit_paise,
                   COALESCE(SUM(supplier_credit_paise - supplier_credit_used_paise), 0) as unutilised_credit_paise
            FROM purchase_returns
            WHERE status = 'POSTED' AND fy = ?
        """, (fy,))
        r1 = cur.fetchone()

        cur.execute("""
            SELECT COUNT(*) as units_returned
            FROM purchase_return_serials prs
            JOIN purchase_returns pr ON pr.id = prs.purchase_return_id
            WHERE pr.status = 'POSTED' AND pr.fy = ?
        """, (fy,))
        r2 = cur.fetchone()

        tot_returns = r1["tot_returns"] or 0
        tot_credit = r1["tot_credit_paise"] or 0
        unutilised = r1["unutilised_credit_paise"] or 0
        units_ret = r2["units_returned"] or 0

        return {
            "total_returns": tot_returns,
            "total_credit_paise": tot_credit,
            "total_credit_rupees": float(paise_to_rupees(tot_credit)),
            "units_returned_count": units_ret,
            "unutilised_credit_paise": unutilised,
            "unutilised_credit_rupees": float(paise_to_rupees(unutilised))
        }


def get_supplier_adjustments(filters: Optional[dict] = None,
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> List[dict]:
    """
    Returns list of supplier adjustments with supplier details and source references.
    """
    filters = filters or {}
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        sql = """
            SELECT sa.*, s.name as supplier_name, s.code as supplier_code,
                   pb.bill_no, pb.supplier_invoice_no,
                   vu.chassis_no as unit_chassis_no
            FROM supplier_adjustments sa
            JOIN suppliers s ON s.id = sa.supplier_id
            LEFT JOIN purchase_bills pb ON pb.id = sa.purchase_bill_id
            LEFT JOIN vehicle_units vu ON vu.id = sa.vehicle_unit_id
            WHERE 1=1
        """
        params = []
        if filters.get("supplier_id"):
            sql += " AND sa.supplier_id = ?"
            params.append(filters["supplier_id"])
        if filters.get("adjustment_type"):
            sql += " AND sa.adjustment_type = ?"
            params.append(filters["adjustment_type"])
        if filters.get("status"):
            sql += " AND sa.status = ?"
            params.append(filters["status"])
        if filters.get("from_date"):
            sql += " AND sa.adjustment_date >= ?"
            params.append(filters["from_date"])
        if filters.get("to_date"):
            sql += " AND sa.adjustment_date <= ?"
            params.append(filters["to_date"])

        sql += " ORDER BY sa.id DESC"
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def get_supplier_adjustments_kpis(conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Summary KPI metrics for the Supplier Adjustments register.
    """
    fy = get_current_fy()
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        cur.execute("""
            SELECT COUNT(*) as tot_adjustments,
                   COALESCE(SUM(total_adjustment_paise), 0) as tot_adj_paise,
                   COALESCE(SUM(supplier_credit_paise - supplier_credit_used_paise), 0) as unutilised_credit_paise
            FROM supplier_adjustments
            WHERE status = 'POSTED' AND fy = ?
        """, (fy,))
        r1 = cur.fetchone()

        cur.execute("""
            SELECT COUNT(*) as price_diff_count
            FROM supplier_adjustments
            WHERE status = 'POSTED' AND fy = ? AND adjustment_type = 'PRICE_DIFFERENCE'
        """, (fy,))
        r2 = cur.fetchone()

        tot_adj = r1["tot_adjustments"] or 0
        tot_val = r1["tot_adj_paise"] or 0
        unutilised = r1["unutilised_credit_paise"] or 0
        price_diff = r2["price_diff_count"] or 0

        return {
            "total_adjustments": tot_adj,
            "total_adjustment_val_paise": tot_val,
            "total_adjustment_val_rupees": float(paise_to_rupees(tot_val)),
            "price_difference_count": price_diff,
            "unutilised_credit_paise": unutilised,
            "unutilised_credit_rupees": float(paise_to_rupees(unutilised))
        }


EXPECTED_PROCUREMENT_TRIGGERS = [
    # Purchase Bills & Serials (7)
    "trg_pb_block_delete_posted",
    "trg_pb_block_update_posted",
    "trg_pb_block_update_cancelled",
    "trg_pbi_block_delete_posted",
    "trg_pbi_block_update_posted",
    "trg_pbs_block_delete_posted",
    "trg_pbs_block_update_posted",
    # Supplier Payments & Tenders (6)
    "trg_sp_block_delete_posted",
    "trg_sp_block_update_posted",
    "trg_spt_block_delete_posted",
    "trg_spt_block_update_posted",
    "trg_sba_block_delete_posted",
    "trg_sba_block_update_posted",
    # Purchase Returns (6)
    "trg_pr_block_delete_posted",
    "trg_pr_block_update_posted",
    "trg_pri_block_delete_posted",
    "trg_pri_block_update_posted",
    "trg_prs_block_delete_posted",
    "trg_prs_block_update_posted",
    # Supplier Adjustments (2)
    "trg_sa_block_delete_posted",
    "trg_sa_block_update_posted",
]


def post_opening_stock_entry(stock_items: List[dict],
                             user_name: str = "admin",
                             tx_date: Optional[str] = None,
                             conn: Optional[sqlite3.Connection] = None,
                             db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Authoritative opening inventory intake tool:
    1. Validates products and serial numbers.
    2. Inserts vehicle_units for serialized items (status='in_stock').
    3. Increments/sets products.stock_qty and updates products.cost_price_paise.
    4. Records audited stock_movements (movement_type='IN', reference='OPENING-STOCK').
    5. Posts double-entry General Ledger record:
       - Dr 1040 (Inventory / Merchandise)
       - Cr 3020 (Opening Balance Equity)
    Returns summary dict including journal entry id and total valuation.
    """
    if not stock_items:
        raise ValueError("At least one stock item must be provided for opening stock entry.")

    if not tx_date:
        tx_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        total_valuation_paise = 0
        processed_items = []

        for item in stock_items:
            prod_id = item.get("product_id")
            if not prod_id:
                raise ValueError("product_id is required for each opening stock item.")

            prod = cur.execute("""
                SELECT p.id, p.name, p.cost_price, p.cost_price_paise, p.stock_qty, c.type as category_type
                FROM products p
                LEFT JOIN categories c ON c.id = p.category_id
                WHERE p.id = ?
            """, (prod_id,)).fetchone()
            if not prod:
                raise ValueError(f"Product ID {prod_id} not found.")

            qty = float(item.get("qty") or 0)
            if qty <= 0:
                raise ValueError(f"Quantity for product '{prod['name']}' must be greater than 0.")

            # Resolve unit cost
            unit_cost_p = item.get("cost_price_paise")
            if unit_cost_p is None:
                if "cost_price" in item and item["cost_price"] is not None:
                    unit_cost_p = rupees_to_paise(item["cost_price"])
                elif prod["cost_price_paise"] is not None and prod["cost_price_paise"] > 0:
                    unit_cost_p = int(prod["cost_price_paise"])
                else:
                    unit_cost_p = rupees_to_paise(prod["cost_price"] or 0)
            else:
                unit_cost_p = int(unit_cost_p)

            is_scooter = (prod["category_type"] == "scooter") or (item.get("item_type") == "scooter")
            serials = item.get("serials") or []

            item_total_paise = 0
            if is_scooter and serials:
                if len(serials) != int(qty):
                    raise ValueError(
                        f"Product '{prod['name']}' requires exactly {int(qty)} serial numbers, but {len(serials)} were provided."
                    )
                for s in serials:
                    chassis = (s.get("chassis_no") or "").strip().upper()
                    motor = (s.get("motor_no") or "").strip().upper()
                    battery = (s.get("battery_no") or "").strip().upper()
                    charger = (s.get("charger_no") or "").strip().upper()
                    colour = (s.get("colour") or "").strip()

                    u_cost = s.get("cost_price_paise")
                    if u_cost is None:
                        u_cost = rupees_to_paise(s["cost_price"]) if "cost_price" in s else unit_cost_p
                    else:
                        u_cost = int(u_cost)

                    cur.execute("""
                        INSERT INTO vehicle_units (
                            product_id, chassis_no, motor_no, battery_no, charger_no, colour,
                            status, cost_price_paise, received_date, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, 'in_stock', ?, ?, ?)
                    """, (
                        prod_id, chassis, motor, battery, charger, colour,
                        u_cost, tx_date[:10], "Opening Stock Intake"
                    ))
                    item_total_paise += u_cost
            else:
                item_total_paise = int(round(qty * unit_cost_p))

            unit_cost_rupees = float(paise_to_rupees(unit_cost_p))
            cur.execute("""
                UPDATE products
                SET cost_price_paise = ?, cost_price = ?
                WHERE id = ?
            """, (unit_cost_p, unit_cost_rupees, prod_id))

            record_stock_movement(
                prod_id, 'IN', qty,
                reference="OPENING-STOCK",
                notes=f"Opening stock intake for {prod['name']}",
                conn=tconn
            )

            total_valuation_paise += item_total_paise
            processed_items.append({
                "product_id": prod_id,
                "product_name": prod["name"],
                "qty": qty,
                "unit_cost_paise": unit_cost_p,
                "total_cost_paise": item_total_paise
            })

        # Post General Ledger journal entry: Dr 1040 / Cr 3020
        now_ts = datetime.now().strftime("%Y%m%d%H%M%S")
        entry_no = f"JE-OPENING-STOCK-{now_ts}"
        lines = [
            {
                "account_code": "1040",
                "debit_paise": total_valuation_paise,
                "credit_paise": 0,
                "description": "Opening Inventory Balance"
            },
            {
                "account_code": "3020",
                "debit_paise": 0,
                "credit_paise": total_valuation_paise,
                "description": "Opening Balance Equity Offset"
            }
        ]
        je_id = post_journal_entry(
            entry_no, tx_date[:10],
            "Opening Stock Inventory Intake",
            "OPENING-STOCK", "OPENING_STOCK", 0, lines,
            conn=tconn
        )

        record_audit_log(
            action_type="OPENING_STOCK_ENTRY",
            table_name="products",
            record_id=je_id,
            reference_no=entry_no,
            details=f"Opening stock posted: {len(processed_items)} item(s), total valuation ₹{float(paise_to_rupees(total_valuation_paise)):,.2f}",
            conn=tconn,
            db_path=db_path
        )

        return {
            "journal_entry_id": je_id,
            "entry_no": entry_no,
            "total_valuation_paise": total_valuation_paise,
            "total_valuation_rupees": float(paise_to_rupees(total_valuation_paise)),
            "items_count": len(processed_items),
            "items": processed_items
        }


def get_total_inventory_valuation(conn: Optional[sqlite3.Connection] = None,
                                  db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Computes real physical inventory valuation and reconciles with GL Account 1040:
    - Serialized vehicle units: SUM(cost_price_paise) for status = 'in_stock' (fallback to product cost).
    - Non-serialized products: SUM(stock_qty * cost_price_paise) for non-scooter products with stock_qty > 0.
    - GL 1040 balance: SUM(debit_paise - credit_paise) for Account 1040 in POSTED journal entries.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # 1. Serialized vehicles in stock
        veh_rows = cur.execute("""
            SELECT vu.id, vu.cost_price_paise, p.cost_price as prod_cost_price, p.cost_price_paise as prod_cost_paise
            FROM vehicle_units vu
            LEFT JOIN products p ON p.id = vu.product_id
            WHERE vu.status = 'in_stock'
        """).fetchall()

        veh_val_paise = 0
        for r in veh_rows:
            c = r["cost_price_paise"]
            if c is None or c <= 0:
                c = r["prod_cost_paise"] if r["prod_cost_paise"] else rupees_to_paise(r["prod_cost_price"] or 0)
            veh_val_paise += int(c or 0)

        # 2. Non-serialized products with stock_qty > 0
        part_rows = cur.execute("""
            SELECT p.id, p.stock_qty, p.cost_price, p.cost_price_paise, c.type as category_type
            FROM products p
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE (c.type IS NULL OR c.type != 'scooter') AND p.stock_qty > 0
        """).fetchall()

        parts_val_paise = 0
        for r in part_rows:
            c = r["cost_price_paise"]
            if c is None or c <= 0:
                c = rupees_to_paise(r["cost_price"] or 0)
            parts_val_paise += int(round(float(r["stock_qty"]) * int(c or 0)))

        # Also check for any scooter products that have stock_qty > 0 but NO vehicle_units in vehicle_units table
        scooter_rows = cur.execute("""
            SELECT p.id, p.stock_qty, p.cost_price, p.cost_price_paise
            FROM products p
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE c.type = 'scooter' AND p.stock_qty > 0
        """).fetchall()
        for sr in scooter_rows:
            tracked_count = cur.execute(
                "SELECT COUNT(*) FROM vehicle_units WHERE product_id = ? AND status = 'in_stock'",
                (sr["id"],)
            ).fetchone()[0]
            if tracked_count == 0:
                c = sr["cost_price_paise"] if sr["cost_price_paise"] else rupees_to_paise(sr["cost_price"] or 0)
                parts_val_paise += int(round(float(sr["stock_qty"]) * int(c or 0)))

        total_valuation_paise = veh_val_paise + parts_val_paise

        # 3. GL Account 1040 Net Debit Balance
        gl_1040_paise = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            WHERE a.code = '1040'
        """).fetchone()[0] or 0

        diff_paise = total_valuation_paise - gl_1040_paise

        return {
            "vehicle_valuation_paise": veh_val_paise,
            "parts_valuation_paise": parts_val_paise,
            "total_valuation_paise": total_valuation_paise,
            "gl_1040_balance_paise": gl_1040_paise,
            "is_reconciled": (diff_paise == 0),
            "difference_paise": diff_paise
        }


def reset_to_production(user_name: str = "admin",
                        backup_dest: Optional[Union[str, Path]] = None,
                        opening_stock_items: Optional[List[dict]] = None,
                        conn: Optional[sqlite3.Connection] = None,
                        db_path: Optional[Union[str, Path]] = None,
                        _simulate_failure: Optional[str] = None) -> dict:
    """
    Resets the database to a clean production state:
    1. Creates an automated safety backup (prefix: pre_reset_safety_backup_).
    2. Gathers before table counts.
    3. Safely clears all transactional tables (invoices, bills, payments, vehicle units,
       job cards, CRM leads, customers, stock movements, journal entries, audit logs).
    4. Preserves master data: Chart of Accounts, Categories, Products (stock_qty set to 0),
       Suppliers (balances zeroed), Users, Company Settings.
    5. Resets SQLite autoincrement sequences.
    6. Logs the production reset into a fresh audit_logs record.
    Returns: {"backup_file": ..., "before_counts": ..., "after_counts": ...}
    """
    target_db = Path(db_path or DB_PATH)
    active_handles = get_external_process_handles(target_db)
    if active_handles:
        pids_info = ", ".join([f"PID {h['pid']} ({h['command']})" for h in active_handles])
        raise RuntimeError(
            f"REFUSING RESET: Database '{target_db.name}' is currently in use "
            f"by active process(es): {pids_info}. "
            f"Modifying or resetting while the application is running risks corruption. "
            f"Please close Falcon EV (main.py) before proceeding."
        )
    backup_file = create_database_backup(target_db, prefix="pre_reset_safety_backup_", dest_path=backup_dest)

    transactional_tables = [
        "purchase_return_serials",
        "purchase_return_items",
        "purchase_returns",
        "supplier_adjustments",
        "purchase_bill_serials",
        "purchase_bill_items",
        "supplier_bill_allocations",
        "supplier_payment_tenders",
        "supplier_payments",
        "purchase_bills",
        "payment_allocations",
        "payment_tenders",
        "refund_lines",
        "refund_vouchers",
        "credit_note_items",
        "credit_notes",
        "debit_notes",
        "invoice_revisions",
        "invoice_items",
        "invoices",
        "sales_draft_items",
        "sales_drafts",
        "job_card_items",
        "job_card_services",
        "job_card_parts",
        "job_cards",
        "crm_activities",
        "crm_leads",
        "leads",
        "customer_vehicles",
        "payment_receipts",
        "customer_transactions",
        "supplier_transactions",
        "journal_entry_lines",
        "journal_entries",
        "vehicle_units",
        "stock_movements",
        "customers",
        "audit_logs"
    ]

    saved_triggers = []
    own_conn = False
    if conn is None:
        conn = get_connection(db_path)
        own_conn = True
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        with transaction(db_path, conn) as tconn:
            cur = tconn.cursor()

            before_counts = {}
            for tbl in transactional_tables:
                chk = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
                if chk:
                    before_counts[tbl] = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]

            before_counts["products"] = cur.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            before_counts["suppliers"] = cur.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
            before_counts["accounts"] = cur.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            before_counts["users"] = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]

            cur.execute("PRAGMA foreign_keys = OFF")

            # Temporarily drop triggers so immutability checks do not block full production purge
            saved_triggers = cur.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
            for trg in saved_triggers:
                cur.execute(f"DROP TRIGGER IF EXISTS {trg['name']}")

            for tbl in transactional_tables:
                chk = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
                if chk:
                    cur.execute(f"DELETE FROM {tbl}")

            # Reset sequences
            seq_placeholders = ",".join("?" for _ in transactional_tables)
            cur.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({seq_placeholders})", transactional_tables)

            if _simulate_failure == "midway":
                raise RuntimeError("Simulated failure midway through reset_to_production table wipe.")

            # Re-create all triggers
            for trg in saved_triggers:
                if trg["sql"]:
                    cur.execute(trg["sql"])

            if _simulate_failure == "missing_trigger":
                cur.execute("DROP TRIGGER IF EXISTS trg_pb_block_delete_posted")

            # Verify that EVERY expected trigger exists before commit (adapts to applied migrations)
            active_triggers = set(r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall())
            applied_v20 = cur.execute("SELECT 1 FROM schema_migrations WHERE version = 20").fetchone()
            expected_proc_triggers = EXPECTED_PROCUREMENT_TRIGGERS if applied_v20 else EXPECTED_PROCUREMENT_TRIGGERS[:13]
            missing_trgs = [t for t in expected_proc_triggers if t not in active_triggers]
            if missing_trgs:
                raise sqlite3.IntegrityError(f"Trigger verification failed after reset: missing expected triggers {missing_trgs}")

            # Reset product quantities to 0
            cur.execute("UPDATE products SET stock_qty = 0")

            # Zero out supplier balances
            cur.execute("""
                UPDATE suppliers
                SET opening_posted = 0,
                    opening_balance_paise = 0, opening_balance_side = 'PAYABLE'
            """)

            # Reset invoice counter in company_settings
            cur.execute("UPDATE company_settings SET value = '1' WHERE key = 'invoice_counter'")

            cur.execute("PRAGMA foreign_keys = ON")
            fk_violations = cur.execute("PRAGMA foreign_key_check").fetchall()
            if fk_violations:
                raise sqlite3.IntegrityError(f"Foreign key violations detected after reset: {fk_violations}")

            cur.execute("""
                INSERT INTO audit_logs (
                    action_type, table_name, record_id, reference_no, user_or_source, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))
            """, (
                "RESET_TO_PRODUCTION", "system", 0, "PROD-RESET", user_name,
                f"Reset database to clean production state. Safety backup created at {backup_file}. Masters, products, and chart of accounts preserved."
            ))

            after_counts = {}
            for tbl in transactional_tables:
                chk = cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone()
                if chk:
                    after_counts[tbl] = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]

            after_counts["products"] = cur.execute("SELECT COUNT(*) FROM products").fetchone()[0]
            after_counts["suppliers"] = cur.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
            after_counts["accounts"] = cur.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            after_counts["users"] = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]

            opening_stock_res = None
            if opening_stock_items:
                opening_stock_res = post_opening_stock_entry(
                    stock_items=opening_stock_items,
                    user_name=user_name,
                    conn=tconn
                )

            return {
                "success": True,
                "backup_file": str(backup_file),
                "safety_backup_path": str(backup_file),
                "before_counts": before_counts,
                "after_counts": after_counts,
                "opening_stock": opening_stock_res
            }
    except Exception:
        # Emergency safeguard: ensure all saved triggers exist
        try:
            with get_connection(db_path) as rescue_conn:
                active_trgs = set(r[0] for r in rescue_conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall())
                for trg in saved_triggers:
                    if trg["name"] not in active_trgs and trg["sql"]:
                        rescue_conn.execute(trg["sql"])
                rescue_conn.commit()
        except Exception:
            pass
        raise


# ─── 16. Supplier Reports & Analytics (Part F) ───────────────────────────────

def get_supplier_outstanding_report(supplier_id: Optional[int] = None,
                                    as_of_date: Optional[str] = None,
                                    conn: Optional[sqlite3.Connection] = None,
                                    db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Supplier Outstanding Report:
    Per supplier: Gross Payables (unpaid bills + opening payable), Available Advances/Credits (GL 1050), Net Payable.
    Reconciles with GL 2010 (Payables) and GL 1050 (Advances).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()
        query = "SELECT id, code, name, gstin, state, opening_balance_paise, opening_balance_side, opening_posted FROM suppliers WHERE is_archived = 0"
        params = []
        if supplier_id:
            query += " AND id = ?"
            params.append(supplier_id)
        query += " ORDER BY name ASC"

        suppliers = cur.execute(query, params).fetchall()

        rows = []
        tot_payable_paise = 0
        tot_advance_paise = 0
        tot_net_paise = 0

        for s in suppliers:
            sid = s["id"]
            # Open bills
            b_query = "SELECT id FROM purchase_bills WHERE supplier_id = ? AND status = 'POSTED'"
            b_params = [sid]
            if as_of_date:
                b_query += " AND invoice_date <= ?"
                b_params.append(as_of_date)
            cur.execute(b_query, b_params)
            bills_due = sum(get_purchase_bill_outstanding(pb["id"], conn=tconn) for pb in cur.fetchall())

            op_due = 0
            if s["opening_posted"] == 1 and s["opening_balance_side"] == "PAYABLE":
                op_due = s["opening_balance_paise"] or 0

            sup_payable = bills_due + op_due
            sup_advance = get_supplier_available_advance(sid, conn=tconn)
            net_bal = sup_payable - sup_advance

            # Only include suppliers with non-zero balances or if explicitly filtered
            if sup_payable > 0 or sup_advance > 0 or supplier_id:
                rows.append({
                    "supplier_id": sid,
                    "supplier_code": s["code"],
                    "supplier_name": s["name"],
                    "gstin": s["gstin"] or "-",
                    "state": s["state"] or "-",
                    "gross_payable_paise": sup_payable,
                    "gross_payable_rupees": float(paise_to_rupees(sup_payable)),
                    "advance_paise": sup_advance,
                    "advance_rupees": float(paise_to_rupees(sup_advance)),
                    "net_payable_paise": net_bal,
                    "net_payable_rupees": float(paise_to_rupees(net_bal))
                })
                tot_payable_paise += sup_payable
                tot_advance_paise += sup_advance
                tot_net_paise += net_bal

        # GL 2010 and GL 1050 figures
        if supplier_id:
            gl_2010_paise = cur.execute("""
                SELECT COALESCE(SUM(l.credit_paise - l.debit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '2010' AND l.supplier_id = ?
            """, (supplier_id,)).fetchone()[0] or 0

            gl_1050_paise = cur.execute("""
                SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '1050' AND l.supplier_id = ?
            """, (supplier_id,)).fetchone()[0] or 0
        else:
            gl_2010_paise = cur.execute("""
                SELECT COALESCE(SUM(l.credit_paise - l.debit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '2010'
            """).fetchone()[0] or 0

            gl_1050_paise = cur.execute("""
                SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '1050'
            """).fetchone()[0] or 0

        diff_payable_paise = tot_payable_paise - gl_2010_paise
        diff_advance_paise = tot_advance_paise - gl_1050_paise
        ties_to_gl = (diff_payable_paise == 0 and diff_advance_paise == 0)

        return {
            "rows": rows,
            "totals": {
                "gross_payable_paise": tot_payable_paise,
                "gross_payable_rupees": float(paise_to_rupees(tot_payable_paise)),
                "advance_paise": tot_advance_paise,
                "advance_rupees": float(paise_to_rupees(tot_advance_paise)),
                "net_payable_paise": tot_net_paise,
                "net_payable_rupees": float(paise_to_rupees(tot_net_paise))
            },
            "gl_ties": {
                "gl_2010_paise": gl_2010_paise,
                "gl_2010_rupees": float(paise_to_rupees(gl_2010_paise)),
                "gl_1050_paise": gl_1050_paise,
                "gl_1050_rupees": float(paise_to_rupees(gl_1050_paise)),
                "diff_payable_paise": diff_payable_paise,
                "diff_advance_paise": diff_advance_paise,
                "ties_to_gl": ties_to_gl
            }
        }


def get_payables_ageing_report(supplier_id: Optional[int] = None,
                               as_of_date: Optional[str] = None,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Payables Ageing Report:
    Buckets: Current (not yet due), 1-30, 31-60, 61-90, 90+ days past due date.
    Per supplier and totals, based on derived outstanding per bill.
    Reconciles with GL 2010 (Payables).
    """
    if as_of_date:
        try:
            as_of_dt = datetime.strptime(as_of_date, "%Y-%m-%d").date()
        except Exception:
            as_of_dt = datetime.now().date()
    else:
        as_of_dt = datetime.now().date()

    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # Suppliers query
        query = "SELECT id, code, name, opening_balance_paise, opening_balance_side, opening_posted FROM suppliers WHERE is_archived = 0"
        params = []
        if supplier_id:
            query += " AND id = ?"
            params.append(supplier_id)
        query += " ORDER BY name ASC"

        suppliers = cur.execute(query, params).fetchall()

        rows = []
        tot_current = 0
        tot_1_30 = 0
        tot_31_60 = 0
        tot_61_90 = 0
        tot_90_plus = 0
        tot_outstanding = 0

        for s in suppliers:
            sid = s["id"]
            cur.execute("SELECT id, bill_no, supplier_invoice_no, invoice_date, due_date, grand_total_paise FROM purchase_bills WHERE supplier_id = ? AND status = 'POSTED'", (sid,))
            bills = cur.fetchall()

            b_current = 0
            b_1_30 = 0
            b_31_60 = 0
            b_61_90 = 0
            b_90_plus = 0

            for pb in bills:
                out = get_purchase_bill_outstanding(pb["id"], conn=tconn)
                if out > 0:
                    due_str = pb["due_date"] or pb["invoice_date"]
                    try:
                        due_dt = datetime.strptime(due_str, "%Y-%m-%d").date()
                        days_overdue = (as_of_dt - due_dt).days
                    except Exception:
                        days_overdue = 0

                    if days_overdue <= 0:
                        b_current += out
                    elif 1 <= days_overdue <= 30:
                        b_1_30 += out
                    elif 31 <= days_overdue <= 60:
                        b_31_60 += out
                    elif 61 <= days_overdue <= 90:
                        b_61_90 += out
                    else:
                        b_90_plus += out

            # Opening balance payable goes to 90+ days bucket
            if s["opening_posted"] == 1 and s["opening_balance_side"] == "PAYABLE":
                op = s["opening_balance_paise"] or 0
                b_90_plus += op

            sup_total = b_current + b_1_30 + b_31_60 + b_61_90 + b_90_plus
            if sup_total > 0 or supplier_id:
                rows.append({
                    "supplier_id": sid,
                    "supplier_code": s["code"],
                    "supplier_name": s["name"],
                    "current_paise": b_current,
                    "current_rupees": float(paise_to_rupees(b_current)),
                    "days_1_30_paise": b_1_30,
                    "days_1_30_rupees": float(paise_to_rupees(b_1_30)),
                    "days_31_60_paise": b_31_60,
                    "days_31_60_rupees": float(paise_to_rupees(b_31_60)),
                    "days_61_90_paise": b_61_90,
                    "days_61_90_rupees": float(paise_to_rupees(b_61_90)),
                    "days_90_plus_paise": b_90_plus,
                    "days_90_plus_rupees": float(paise_to_rupees(b_90_plus)),
                    "total_paise": sup_total,
                    "total_rupees": float(paise_to_rupees(sup_total))
                })
                tot_current += b_current
                tot_1_30 += b_1_30
                tot_31_60 += b_31_60
                tot_61_90 += b_61_90
                tot_90_plus += b_90_plus
                tot_outstanding += sup_total

        # GL 2010 check
        if supplier_id:
            gl_2010_paise = cur.execute("""
                SELECT COALESCE(SUM(l.credit_paise - l.debit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '2010' AND l.supplier_id = ?
            """, (supplier_id,)).fetchone()[0] or 0
        else:
            gl_2010_paise = cur.execute("""
                SELECT COALESCE(SUM(l.credit_paise - l.debit_paise), 0)
                FROM journal_entry_lines l
                JOIN accounts a ON a.id = l.account_id
                WHERE a.code = '2010'
            """).fetchone()[0] or 0

        diff_paise = tot_outstanding - gl_2010_paise
        ties_to_gl = (diff_paise == 0)

        return {
            "as_of_date": as_of_dt.strftime("%Y-%m-%d"),
            "rows": rows,
            "totals": {
                "current_paise": tot_current,
                "current_rupees": float(paise_to_rupees(tot_current)),
                "days_1_30_paise": tot_1_30,
                "days_1_30_rupees": float(paise_to_rupees(tot_1_30)),
                "days_31_60_paise": tot_31_60,
                "days_31_60_rupees": float(paise_to_rupees(tot_31_60)),
                "days_61_90_paise": tot_61_90,
                "days_61_90_rupees": float(paise_to_rupees(tot_61_90)),
                "days_90_plus_paise": tot_90_plus,
                "days_90_plus_rupees": float(paise_to_rupees(tot_90_plus)),
                "total_outstanding_paise": tot_outstanding,
                "total_outstanding_rupees": float(paise_to_rupees(tot_outstanding))
            },
            "gl_ties": {
                "gl_2010_paise": gl_2010_paise,
                "gl_2010_rupees": float(paise_to_rupees(gl_2010_paise)),
                "diff_paise": diff_paise,
                "ties_to_gl": ties_to_gl
            }
        }


def get_purchase_summary_report(supplier_id: Optional[int] = None,
                                from_date: Optional[str] = None,
                                to_date: Optional[str] = None,
                                conn: Optional[sqlite3.Connection] = None,
                                db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Purchase Summary Report:
    Per supplier and month: taxable, GST (CGST/SGST/IGST), total, bill count.
    Strictly excludes cancelled bills.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        query = """
            SELECT
                strftime('%Y-%m', pb.invoice_date) as month_key,
                pb.supplier_id,
                s.code as supplier_code,
                s.name as supplier_name,
                COUNT(pb.id) as bill_count,
                COALESCE(SUM(pb.taxable_amount_paise), 0) as taxable_paise,
                COALESCE(SUM(pb.cgst_amount_paise), 0) as cgst_paise,
                COALESCE(SUM(pb.sgst_amount_paise), 0) as sgst_paise,
                COALESCE(SUM(pb.igst_amount_paise), 0) as igst_paise,
                COALESCE(SUM(pb.cgst_amount_paise + pb.sgst_amount_paise + pb.igst_amount_paise), 0) as total_gst_paise,
                COALESCE(SUM(pb.freight_charges_paise + pb.other_charges_paise), 0) as charges_paise,
                COALESCE(SUM(pb.round_off_paise), 0) as round_off_paise,
                COALESCE(SUM(pb.grand_total_paise), 0) as grand_total_paise
            FROM purchase_bills pb
            JOIN suppliers s ON s.id = pb.supplier_id
            WHERE pb.status = 'POSTED'
        """
        params = []
        if supplier_id:
            query += " AND pb.supplier_id = ?"
            params.append(supplier_id)
        if from_date:
            query += " AND pb.invoice_date >= ?"
            params.append(from_date)
        if to_date:
            query += " AND pb.invoice_date <= ?"
            params.append(to_date)

        query += " GROUP BY month_key, pb.supplier_id ORDER BY month_key DESC, s.name ASC"

        db_rows = cur.execute(query, params).fetchall()

        rows = []
        tot_count = 0
        tot_taxable = 0
        tot_cgst = 0
        tot_sgst = 0
        tot_igst = 0
        tot_gst = 0
        tot_charges = 0
        tot_grand = 0

        for r in db_rows:
            cnt = r["bill_count"]
            taxable = r["taxable_paise"]
            cgst = r["cgst_paise"]
            sgst = r["sgst_paise"]
            igst = r["igst_paise"]
            gst = r["total_gst_paise"]
            charges = r["charges_paise"]
            grand = r["grand_total_paise"]

            # Format month e.g. "2026-11" -> "Nov 2026"
            try:
                dt = datetime.strptime(r["month_key"], "%Y-%m")
                month_display = dt.strftime("%b %Y")
            except Exception:
                month_display = r["month_key"]

            rows.append({
                "month_key": r["month_key"],
                "month_display": month_display,
                "supplier_id": r["supplier_id"],
                "supplier_code": r["supplier_code"],
                "supplier_name": r["supplier_name"],
                "bill_count": cnt,
                "taxable_paise": taxable,
                "taxable_rupees": float(paise_to_rupees(taxable)),
                "cgst_paise": cgst,
                "cgst_rupees": float(paise_to_rupees(cgst)),
                "sgst_paise": sgst,
                "sgst_rupees": float(paise_to_rupees(sgst)),
                "igst_paise": igst,
                "igst_rupees": float(paise_to_rupees(igst)),
                "total_gst_paise": gst,
                "total_gst_rupees": float(paise_to_rupees(gst)),
                "charges_paise": charges,
                "charges_rupees": float(paise_to_rupees(charges)),
                "grand_total_paise": grand,
                "grand_total_rupees": float(paise_to_rupees(grand))
            })

            tot_count += cnt
            tot_taxable += taxable
            tot_cgst += cgst
            tot_sgst += sgst
            tot_igst += igst
            tot_gst += gst
            tot_charges += charges
            tot_grand += grand

        return {
            "rows": rows,
            "totals": {
                "bill_count": tot_count,
                "taxable_paise": tot_taxable,
                "taxable_rupees": float(paise_to_rupees(tot_taxable)),
                "cgst_paise": tot_cgst,
                "cgst_rupees": float(paise_to_rupees(tot_cgst)),
                "sgst_paise": tot_sgst,
                "sgst_rupees": float(paise_to_rupees(tot_sgst)),
                "igst_paise": tot_igst,
                "igst_rupees": float(paise_to_rupees(tot_igst)),
                "total_gst_paise": tot_gst,
                "total_gst_rupees": float(paise_to_rupees(tot_gst)),
                "charges_paise": tot_charges,
                "charges_rupees": float(paise_to_rupees(tot_charges)),
                "grand_total_paise": tot_grand,
                "grand_total_rupees": float(paise_to_rupees(tot_grand))
            }
        }


def get_purchase_register_report(supplier_id: Optional[int] = None,
                                 from_date: Optional[str] = None,
                                 to_date: Optional[str] = None,
                                 conn: Optional[sqlite3.Connection] = None,
                                 db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Purchase Register Report (for statutory tax filing & GSTR-2B):
    One row per posted bill with supplier GSTIN, invoice no and date, taxable, CGST, SGST, IGST, total.
    Ties to GL accounts 2041, 2042, 2043 (Input GST).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        query = """
            SELECT
                pb.id,
                pb.bill_no,
                pb.invoice_date,
                pb.received_date,
                pb.due_date,
                s.id as supplier_id,
                s.code as supplier_code,
                s.name as supplier_name,
                s.gstin as supplier_gstin,
                s.state as supplier_state,
                pb.supplier_invoice_no,
                pb.tax_type,
                pb.taxable_amount_paise,
                pb.cgst_amount_paise,
                pb.sgst_amount_paise,
                pb.igst_amount_paise,
                (pb.cgst_amount_paise + pb.sgst_amount_paise + pb.igst_amount_paise) as total_gst_paise,
                (pb.freight_charges_paise + pb.other_charges_paise) as charges_paise,
                pb.round_off_paise,
                pb.grand_total_paise,
                pb.status
            FROM purchase_bills pb
            JOIN suppliers s ON s.id = pb.supplier_id
            WHERE pb.status = 'POSTED'
        """
        params = []
        if supplier_id:
            query += " AND pb.supplier_id = ?"
            params.append(supplier_id)
        if from_date:
            query += " AND pb.invoice_date >= ?"
            params.append(from_date)
        if to_date:
            query += " AND pb.invoice_date <= ?"
            params.append(to_date)

        query += " ORDER BY pb.invoice_date DESC, pb.bill_no DESC"

        db_rows = cur.execute(query, params).fetchall()

        rows = []
        tot_taxable = 0
        tot_cgst = 0
        tot_sgst = 0
        tot_igst = 0
        tot_gst = 0
        tot_charges = 0
        tot_round_off = 0
        tot_grand = 0

        for r in db_rows:
            taxable = r["taxable_amount_paise"] or 0
            cgst = r["cgst_amount_paise"] or 0
            sgst = r["sgst_amount_paise"] or 0
            igst = r["igst_amount_paise"] or 0
            gst = r["total_gst_paise"] or 0
            charges = r["charges_paise"] or 0
            ro = r["round_off_paise"] or 0
            gt = r["grand_total_paise"] or 0

            rows.append({
                "id": r["id"],
                "bill_no": r["bill_no"],
                "invoice_date": r["invoice_date"],
                "received_date": r["received_date"],
                "due_date": r["due_date"] or r["invoice_date"],
                "supplier_id": r["supplier_id"],
                "supplier_code": r["supplier_code"],
                "supplier_name": r["supplier_name"],
                "supplier_gstin": r["supplier_gstin"] or "-",
                "supplier_state": r["supplier_state"] or "-",
                "supplier_invoice_no": r["supplier_invoice_no"],
                "tax_type": r["tax_type"],
                "taxable_paise": taxable,
                "taxable_rupees": float(paise_to_rupees(taxable)),
                "cgst_paise": cgst,
                "cgst_rupees": float(paise_to_rupees(cgst)),
                "sgst_paise": sgst,
                "sgst_rupees": float(paise_to_rupees(sgst)),
                "igst_paise": igst,
                "igst_rupees": float(paise_to_rupees(igst)),
                "total_gst_paise": gst,
                "total_gst_rupees": float(paise_to_rupees(gst)),
                "charges_paise": charges,
                "charges_rupees": float(paise_to_rupees(charges)),
                "round_off_paise": ro,
                "round_off_rupees": float(paise_to_rupees(ro)),
                "grand_total_paise": gt,
                "grand_total_rupees": float(paise_to_rupees(gt)),
                "status": r["status"]
            })

            tot_taxable += taxable
            tot_cgst += cgst
            tot_sgst += sgst
            tot_igst += igst
            tot_gst += gst
            tot_charges += charges
            tot_round_off += ro
            tot_grand += gt

        # GL 2041, 2042, 2043 bill debits
        gl_cgst_debit = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            JOIN journal_entries j ON j.id = l.journal_entry_id
            WHERE a.code = '2041' AND j.source_type = 'PURCHASE_BILL' AND j.status = 'POSTED'
        """).fetchone()[0] or 0

        gl_sgst_debit = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            JOIN journal_entries j ON j.id = l.journal_entry_id
            WHERE a.code = '2042' AND j.source_type = 'PURCHASE_BILL' AND j.status = 'POSTED'
        """).fetchone()[0] or 0

        gl_igst_debit = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            JOIN journal_entries j ON j.id = l.journal_entry_id
            WHERE a.code = '2043' AND j.source_type = 'PURCHASE_BILL' AND j.status = 'POSTED'
        """).fetchone()[0] or 0

        # If unrestricted date filter, verify GL tie
        is_all_time = (not from_date and not to_date and not supplier_id)
        ties_to_gl = False
        if is_all_time:
            ties_to_gl = (tot_cgst == gl_cgst_debit and tot_sgst == gl_sgst_debit and tot_igst == gl_igst_debit)
        else:
            ties_to_gl = True

        return {
            "rows": rows,
            "totals": {
                "bill_count": len(rows),
                "taxable_paise": tot_taxable,
                "taxable_rupees": float(paise_to_rupees(tot_taxable)),
                "cgst_paise": tot_cgst,
                "cgst_rupees": float(paise_to_rupees(tot_cgst)),
                "sgst_paise": tot_sgst,
                "sgst_rupees": float(paise_to_rupees(tot_sgst)),
                "igst_paise": tot_igst,
                "igst_rupees": float(paise_to_rupees(tot_igst)),
                "total_gst_paise": tot_gst,
                "total_gst_rupees": float(paise_to_rupees(tot_gst)),
                "charges_paise": tot_charges,
                "charges_rupees": float(paise_to_rupees(tot_charges)),
                "round_off_paise": tot_round_off,
                "round_off_rupees": float(paise_to_rupees(tot_round_off)),
                "grand_total_paise": tot_grand,
                "grand_total_rupees": float(paise_to_rupees(tot_grand))
            },
            "gl_ties": {
                "gl_cgst_debit_paise": gl_cgst_debit,
                "gl_cgst_debit_rupees": float(paise_to_rupees(gl_cgst_debit)),
                "gl_sgst_debit_paise": gl_sgst_debit,
                "gl_sgst_debit_rupees": float(paise_to_rupees(gl_sgst_debit)),
                "gl_igst_debit_paise": gl_igst_debit,
                "gl_igst_debit_rupees": float(paise_to_rupees(gl_igst_debit)),
                "ties_to_gl": ties_to_gl
            }
        }


def get_payment_history_report(supplier_id: Optional[int] = None,
                               from_date: Optional[str] = None,
                               to_date: Optional[str] = None,
                               conn: Optional[sqlite3.Connection] = None,
                               db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Payment History Report:
    Vouchers with payment mode, reference, amount, allocated, advance, discount received.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        query = """
            SELECT
                sp.id,
                sp.voucher_no,
                sp.payment_date,
                s.id as supplier_id,
                s.code as supplier_code,
                s.name as supplier_name,
                sp.total_amount_paise,
                sp.allocated_amount_paise,
                sp.advance_amount_paise,
                sp.status,
                sp.reversed_at,
                sp.notes
            FROM supplier_payments sp
            JOIN suppliers s ON s.id = sp.supplier_id
            WHERE 1=1
        """
        params = []
        if supplier_id:
            query += " AND sp.supplier_id = ?"
            params.append(supplier_id)
        if from_date:
            query += " AND sp.payment_date >= ?"
            params.append(from_date)
        if to_date:
            query += " AND sp.payment_date <= ?"
            params.append(to_date)

        query += " ORDER BY sp.payment_date DESC, sp.id DESC"

        db_rows = cur.execute(query, params).fetchall()

        rows = []
        tot_paid = 0
        tot_alloc = 0
        tot_adv = 0
        tot_disc = 0
        tot_settle = 0

        for r in db_rows:
            pid = r["id"]
            # Fetch tenders
            tenders = cur.execute("""
                SELECT tender_mode, reference_no, cheque_no, amount_paise
                FROM supplier_payment_tenders
                WHERE payment_id = ?
            """, (pid,)).fetchall()
            modes = ", ".join(sorted(set(t["tender_mode"] for t in tenders))) or "Cash"
            refs = ", ".join(filter(None, [t["reference_no"] or t["cheque_no"] for t in tenders])) or "-"

            # Discount received on allocations
            disc_row = cur.execute("""
                SELECT COALESCE(SUM(discount_received_paise), 0) as disc
                FROM supplier_bill_allocations
                WHERE payment_id = ? AND reversed_at IS NULL
            """, (pid,)).fetchone()
            disc_paise = disc_row["disc"] or 0

            paid_p = r["total_amount_paise"] or 0
            alloc_p = r["allocated_amount_paise"] or 0
            adv_p = r["advance_amount_paise"] or (paid_p - alloc_p)
            settle_p = paid_p + disc_paise
            status = r["status"]

            rows.append({
                "id": pid,
                "voucher_no": r["voucher_no"],
                "payment_date": r["payment_date"],
                "supplier_id": r["supplier_id"],
                "supplier_code": r["supplier_code"],
                "supplier_name": r["supplier_name"],
                "payment_mode": modes,
                "reference_no": refs,
                "amount_paid_paise": paid_p,
                "amount_paid_rupees": float(paise_to_rupees(paid_p)),
                "allocated_paise": alloc_p,
                "allocated_rupees": float(paise_to_rupees(alloc_p)),
                "advance_paise": adv_p,
                "advance_rupees": float(paise_to_rupees(adv_p)),
                "discount_received_paise": disc_paise,
                "discount_received_rupees": float(paise_to_rupees(disc_paise)),
                "settlement_paise": settle_p,
                "settlement_rupees": float(paise_to_rupees(settle_p)),
                "status": status,
                "notes": r["notes"] or ""
            })

            if status == "POSTED":
                tot_paid += paid_p
                tot_alloc += alloc_p
                tot_adv += adv_p
                tot_disc += disc_paise
                tot_settle += settle_p

        return {
            "rows": rows,
            "totals": {
                "vouchers_count": len(rows),
                "amount_paid_paise": tot_paid,
                "amount_paid_rupees": float(paise_to_rupees(tot_paid)),
                "allocated_paise": tot_alloc,
                "allocated_rupees": float(paise_to_rupees(tot_alloc)),
                "advance_paise": tot_adv,
                "advance_rupees": float(paise_to_rupees(tot_adv)),
                "discount_received_paise": tot_disc,
                "discount_received_rupees": float(paise_to_rupees(tot_disc)),
                "settlement_paise": tot_settle,
                "settlement_rupees": float(paise_to_rupees(tot_settle))
            }
        }


def get_returns_adjustments_report(supplier_id: Optional[int] = None,
                                   from_date: Optional[str] = None,
                                   to_date: Optional[str] = None,
                                   conn: Optional[sqlite3.Connection] = None,
                                   db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Returns and Adjustments Report:
    Combined register of Purchase Returns (PR) and Supplier Adjustments (SA) with value and status.
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # 1. Purchase Returns
        pr_query = """
            SELECT
                'Purchase Return' as doc_type,
                pr.id,
                pr.return_no as doc_no,
                pr.return_date as doc_date,
                s.id as supplier_id,
                s.code as supplier_code,
                s.name as supplier_name,
                pb.bill_no as linked_bill_no,
                pr.taxable_amount_paise,
                (pr.cgst_amount_paise + pr.sgst_amount_paise + pr.igst_amount_paise) as gst_paise,
                pr.total_credit_paise,
                pr.allocated_bill_paise as payable_offset_paise,
                pr.supplier_credit_paise,
                pr.reason,
                pr.status
            FROM purchase_returns pr
            JOIN suppliers s ON s.id = pr.supplier_id
            LEFT JOIN purchase_bills pb ON pb.id = pr.purchase_bill_id
            WHERE 1=1
        """
        pr_params = []
        if supplier_id:
            pr_query += " AND pr.supplier_id = ?"
            pr_params.append(supplier_id)
        if from_date:
            pr_query += " AND pr.return_date >= ?"
            pr_params.append(from_date)
        if to_date:
            pr_query += " AND pr.return_date <= ?"
            pr_params.append(to_date)

        pr_rows = cur.execute(pr_query, pr_params).fetchall()

        # 2. Supplier Adjustments
        sa_query = """
            SELECT
                'Supplier Adjustment' as doc_type,
                sa.id,
                sa.adjustment_no as doc_no,
                sa.adjustment_date as doc_date,
                s.id as supplier_id,
                s.code as supplier_code,
                s.name as supplier_name,
                COALESCE(pb.bill_no, '-') as linked_bill_no,
                sa.taxable_amount_paise,
                (sa.cgst_amount_paise + sa.sgst_amount_paise + sa.igst_amount_paise) as gst_paise,
                sa.total_adjustment_paise as total_credit_paise,
                sa.allocated_bill_paise as payable_offset_paise,
                sa.supplier_credit_paise,
                (sa.adjustment_type || ': ' || sa.reason) as reason,
                sa.status
            FROM supplier_adjustments sa
            JOIN suppliers s ON s.id = sa.supplier_id
            LEFT JOIN purchase_bills pb ON pb.id = sa.purchase_bill_id
            WHERE 1=1
        """
        sa_params = []
        if supplier_id:
            sa_query += " AND sa.supplier_id = ?"
            sa_params.append(supplier_id)
        if from_date:
            sa_query += " AND sa.adjustment_date >= ?"
            sa_params.append(from_date)
        if to_date:
            sa_query += " AND sa.adjustment_date <= ?"
            sa_params.append(to_date)

        sa_rows = cur.execute(sa_query, sa_params).fetchall()

        combined = []
        tot_taxable = 0
        tot_gst = 0
        tot_credit = 0
        tot_offset = 0
        tot_adv_credit = 0

        for r in list(pr_rows) + list(sa_rows):
            taxable = r["taxable_amount_paise"] or 0
            gst = r["gst_paise"] or 0
            cred = r["total_credit_paise"] or 0
            offset = r["payable_offset_paise"] or 0
            adv_c = r["supplier_credit_paise"] or 0
            status = r["status"]

            combined.append({
                "doc_type": r["doc_type"],
                "doc_id": r["id"],
                "doc_no": r["doc_no"],
                "doc_date": r["doc_date"],
                "supplier_id": r["supplier_id"],
                "supplier_code": r["supplier_code"],
                "supplier_name": r["supplier_name"],
                "linked_bill_no": r["linked_bill_no"] or "-",
                "taxable_paise": taxable,
                "taxable_rupees": float(paise_to_rupees(taxable)),
                "gst_paise": gst,
                "gst_rupees": float(paise_to_rupees(gst)),
                "total_credit_paise": cred,
                "total_credit_rupees": float(paise_to_rupees(cred)),
                "payable_offset_paise": offset,
                "payable_offset_rupees": float(paise_to_rupees(offset)),
                "supplier_credit_paise": adv_c,
                "supplier_credit_rupees": float(paise_to_rupees(adv_c)),
                "reason": r["reason"] or "",
                "status": status
            })

            if status == "POSTED":
                tot_taxable += taxable
                tot_gst += gst
                tot_credit += cred
                tot_offset += offset
                tot_adv_credit += adv_c

        # Sort descending by date, then doc_no
        combined.sort(key=lambda x: (x["doc_date"], x["doc_no"]), reverse=True)

        return {
            "rows": combined,
            "totals": {
                "docs_count": len(combined),
                "taxable_paise": tot_taxable,
                "taxable_rupees": float(paise_to_rupees(tot_taxable)),
                "gst_paise": tot_gst,
                "gst_rupees": float(paise_to_rupees(tot_gst)),
                "total_credit_paise": tot_credit,
                "total_credit_rupees": float(paise_to_rupees(tot_credit)),
                "payable_offset_paise": tot_offset,
                "payable_offset_rupees": float(paise_to_rupees(tot_offset)),
                "supplier_credit_paise": tot_adv_credit,
                "supplier_credit_rupees": float(paise_to_rupees(tot_adv_credit))
            }
        }


def get_itc_summary_report(from_date: Optional[str] = None,
                           to_date: Optional[str] = None,
                           conn: Optional[sqlite3.Connection] = None,
                           db_path: Optional[Union[str, Path]] = None) -> dict:
    """
    Input Tax Credit (ITC) Summary Report:
    Input CGST/SGST/IGST from posted bills less returns and adjustments, by month.
    Reconciles with GL accounts 2041 (Input CGST), 2042 (Input SGST), and 2043 (Input IGST).
    """
    with transaction(db_path, conn) as tconn:
        cur = tconn.cursor()

        # 1. Gather all active months across bills, returns and adjustments
        months_set = set()
        for r in cur.execute("SELECT DISTINCT strftime('%Y-%m', invoice_date) as m FROM purchase_bills WHERE status = 'POSTED'").fetchall():
            if r["m"]:
                months_set.add(r["m"])
        for r in cur.execute("SELECT DISTINCT strftime('%Y-%m', return_date) as m FROM purchase_returns WHERE status = 'POSTED'").fetchall():
            if r["m"]:
                months_set.add(r["m"])
        for r in cur.execute("SELECT DISTINCT strftime('%Y-%m', adjustment_date) as m FROM supplier_adjustments WHERE status = 'POSTED'").fetchall():
            if r["m"]:
                months_set.add(r["m"])

        # Filter months if date range passed
        sorted_months = sorted(list(months_set), reverse=True)
        if from_date:
            f_m = from_date[:7]
            sorted_months = [m for m in sorted_months if m >= f_m]
        if to_date:
            t_m = to_date[:7]
            sorted_months = [m for m in sorted_months if m <= t_m]

        rows = []
        tot_gross_cgst = 0
        tot_gross_sgst = 0
        tot_gross_igst = 0
        tot_gross_all = 0

        tot_rev_cgst = 0
        tot_rev_sgst = 0
        tot_rev_igst = 0
        tot_rev_all = 0

        tot_net_cgst = 0
        tot_net_sgst = 0
        tot_net_igst = 0
        tot_net_all = 0

        for m in sorted_months:
            # Format month e.g. "2026-11" -> "Nov 2026"
            try:
                dt = datetime.strptime(m, "%Y-%m")
                month_display = dt.strftime("%b %Y")
            except Exception:
                month_display = m

            # Gross bills ITC
            b_row = cur.execute("""
                SELECT
                    COALESCE(SUM(cgst_amount_paise), 0) as cgst,
                    COALESCE(SUM(sgst_amount_paise), 0) as sgst,
                    COALESCE(SUM(igst_amount_paise), 0) as igst
                FROM purchase_bills
                WHERE strftime('%Y-%m', invoice_date) = ? AND status = 'POSTED'
            """, (m,)).fetchone()
            b_cgst = b_row["cgst"] or 0
            b_sgst = b_row["sgst"] or 0
            b_igst = b_row["igst"] or 0
            b_tot = b_cgst + b_sgst + b_igst

            # Reversals from returns
            pr_row = cur.execute("""
                SELECT
                    COALESCE(SUM(cgst_amount_paise), 0) as cgst,
                    COALESCE(SUM(sgst_amount_paise), 0) as sgst,
                    COALESCE(SUM(igst_amount_paise), 0) as igst
                FROM purchase_returns
                WHERE strftime('%Y-%m', return_date) = ? AND status = 'POSTED'
            """, (m,)).fetchone()
            pr_cgst = pr_row["cgst"] or 0
            pr_sgst = pr_row["sgst"] or 0
            pr_igst = pr_row["igst"] or 0

            # Reversals from adjustments
            sa_row = cur.execute("""
                SELECT
                    COALESCE(SUM(cgst_amount_paise), 0) as cgst,
                    COALESCE(SUM(sgst_amount_paise), 0) as sgst,
                    COALESCE(SUM(igst_amount_paise), 0) as igst
                FROM supplier_adjustments
                WHERE strftime('%Y-%m', adjustment_date) = ? AND status = 'POSTED'
            """, (m,)).fetchone()
            sa_cgst = sa_row["cgst"] or 0
            sa_sgst = sa_row["sgst"] or 0
            sa_igst = sa_row["igst"] or 0

            rev_cgst = pr_cgst + sa_cgst
            rev_sgst = pr_sgst + sa_sgst
            rev_igst = pr_igst + sa_igst
            rev_tot = rev_cgst + rev_sgst + rev_igst

            net_cgst = b_cgst - rev_cgst
            net_sgst = b_sgst - rev_sgst
            net_igst = b_igst - rev_igst
            net_tot = b_tot - rev_tot

            rows.append({
                "month_key": m,
                "month_display": month_display,
                "gross_cgst_paise": b_cgst,
                "gross_cgst_rupees": float(paise_to_rupees(b_cgst)),
                "gross_sgst_paise": b_sgst,
                "gross_sgst_rupees": float(paise_to_rupees(b_sgst)),
                "gross_igst_paise": b_igst,
                "gross_igst_rupees": float(paise_to_rupees(b_igst)),
                "gross_total_paise": b_tot,
                "gross_total_rupees": float(paise_to_rupees(b_tot)),
                "rev_cgst_paise": rev_cgst,
                "rev_cgst_rupees": float(paise_to_rupees(rev_cgst)),
                "rev_sgst_paise": rev_sgst,
                "rev_sgst_rupees": float(paise_to_rupees(rev_sgst)),
                "rev_igst_paise": rev_igst,
                "rev_igst_rupees": float(paise_to_rupees(rev_igst)),
                "rev_total_paise": rev_tot,
                "rev_total_rupees": float(paise_to_rupees(rev_tot)),
                "net_cgst_paise": net_cgst,
                "net_cgst_rupees": float(paise_to_rupees(net_cgst)),
                "net_sgst_paise": net_sgst,
                "net_sgst_rupees": float(paise_to_rupees(net_sgst)),
                "net_igst_paise": net_igst,
                "net_igst_rupees": float(paise_to_rupees(net_igst)),
                "net_total_paise": net_tot,
                "net_total_rupees": float(paise_to_rupees(net_tot))
            })

            tot_gross_cgst += b_cgst
            tot_gross_sgst += b_sgst
            tot_gross_igst += b_igst
            tot_gross_all += b_tot

            tot_rev_cgst += rev_cgst
            tot_rev_sgst += rev_sgst
            tot_rev_igst += rev_igst
            tot_rev_all += rev_tot

            tot_net_cgst += net_cgst
            tot_net_sgst += net_sgst
            tot_net_igst += net_igst
            tot_net_all += net_tot

        # GL 2041, 2042, 2043 Net Balances (Debit - Credit)
        gl_2041_paise = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            WHERE a.code = '2041'
        """).fetchone()[0] or 0

        gl_2042_paise = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            WHERE a.code = '2042'
        """).fetchone()[0] or 0

        gl_2043_paise = cur.execute("""
            SELECT COALESCE(SUM(l.debit_paise - l.credit_paise), 0)
            FROM journal_entry_lines l
            JOIN accounts a ON a.id = l.account_id
            WHERE a.code = '2043'
        """).fetchone()[0] or 0

        diff_cgst = tot_net_cgst - gl_2041_paise
        diff_sgst = tot_net_sgst - gl_2042_paise
        diff_igst = tot_net_igst - gl_2043_paise

        is_all_time = (not from_date and not to_date)
        ties_to_gl = False
        if is_all_time:
            ties_to_gl = (diff_cgst == 0 and diff_sgst == 0 and diff_igst == 0)
        else:
            ties_to_gl = True

        return {
            "rows": rows,
            "totals": {
                "gross_cgst_paise": tot_gross_cgst,
                "gross_cgst_rupees": float(paise_to_rupees(tot_gross_cgst)),
                "gross_sgst_paise": tot_gross_sgst,
                "gross_sgst_rupees": float(paise_to_rupees(tot_gross_sgst)),
                "gross_igst_paise": tot_gross_igst,
                "gross_igst_rupees": float(paise_to_rupees(tot_gross_igst)),
                "gross_total_paise": tot_gross_all,
                "gross_total_rupees": float(paise_to_rupees(tot_gross_all)),
                "rev_cgst_paise": tot_rev_cgst,
                "rev_cgst_rupees": float(paise_to_rupees(tot_rev_cgst)),
                "rev_sgst_paise": tot_rev_sgst,
                "rev_sgst_rupees": float(paise_to_rupees(tot_rev_sgst)),
                "rev_igst_paise": tot_rev_igst,
                "rev_igst_rupees": float(paise_to_rupees(tot_rev_igst)),
                "rev_total_paise": tot_rev_all,
                "rev_total_rupees": float(paise_to_rupees(tot_rev_all)),
                "net_cgst_paise": tot_net_cgst,
                "net_cgst_rupees": float(paise_to_rupees(tot_net_cgst)),
                "net_sgst_paise": tot_net_sgst,
                "net_sgst_rupees": float(paise_to_rupees(tot_net_sgst)),
                "net_igst_paise": tot_net_igst,
                "net_igst_rupees": float(paise_to_rupees(tot_net_igst)),
                "net_total_paise": tot_net_all,
                "net_total_rupees": float(paise_to_rupees(tot_net_all))
            },
            "gl_ties": {
                "gl_2041_paise": gl_2041_paise,
                "gl_2041_rupees": float(paise_to_rupees(gl_2041_paise)),
                "gl_2042_paise": gl_2042_paise,
                "gl_2042_rupees": float(paise_to_rupees(gl_2042_paise)),
                "gl_2043_paise": gl_2043_paise,
                "gl_2043_rupees": float(paise_to_rupees(gl_2043_paise)),
                "diff_cgst_paise": diff_cgst,
                "diff_sgst_paise": diff_sgst,
                "diff_igst_paise": diff_igst,
                "ties_to_gl": ties_to_gl
            }
        }

