import csv
import io
import os
import shutil
import sqlite3
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "lexflow-legal-cse326-secret-key")

# Path to the local SQLite database file
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
LOCAL_DB_PATH = os.path.join(BASE_DIR, "database.db")

# Use PostgreSQL when DATABASE_URL or POSTGRES_URL is configured (e.g., Neon on Vercel)
POSTGRES_DSN = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
USE_POSTGRES = bool(POSTGRES_DSN and psycopg2 is not None)

if os.environ.get("VERCEL") and not USE_POSTGRES:
    DATABASE_PATH = "/tmp/database.db"
    if not os.path.exists(DATABASE_PATH) and os.path.exists(LOCAL_DB_PATH):
        shutil.copyfile(LOCAL_DB_PATH, DATABASE_PATH)
else:
    DATABASE_PATH = LOCAL_DB_PATH

# Allowed domain values for validation
VALID_STATUSES = ["Pending", "In Review", "Approved", "Changes Required"]
VALID_PRIORITIES = ["Low", "Medium", "High"]
VALID_CATEGORIES = [
    "Contract",
    "NDA",
    "Compliance",
    "Corporate Policy",
    "Employment",
    "IP & Licensing",
    "Litigation",
]


def get_db_connection():
    """Create and return a database connection (PostgreSQL in cloud, SQLite locally)."""
    if USE_POSTGRES:
        return psycopg2.connect(POSTGRES_DSN, cursor_factory=RealDictCursor)
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def db_execute(conn, sql, params=()):
    """Execute a SQL statement, adapting placeholders for Postgres (%s) vs SQLite (?)."""
    if USE_POSTGRES:
        sql = sql.replace("?", "%s")
        cur = conn.cursor()
        cur.execute(sql, params)
        return cur
    return conn.execute(sql, params)


def db_insert_returning_id(conn, sql, params=()):
    """Execute an INSERT statement and return the newly created row ID."""
    if USE_POSTGRES:
        sql = sql.replace("?", "%s").rstrip().rstrip(";") + " RETURNING id"
        cur = conn.cursor()
        cur.execute(sql, params)
        row = cur.fetchone()
        return row["id"]
    cur = conn.execute(sql, params)
    return cur.lastrowid


def db_insert_tag(conn, document_id, tag_name):
    """Insert a tag while ignoring duplicates across both SQLite and Postgres."""
    if USE_POSTGRES:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO document_tags (document_id, tag_name)
            VALUES (%s, %s)
            ON CONFLICT (document_id, tag_name) DO NOTHING
            """,
            (document_id, tag_name),
        )
    else:
        conn.execute(
            "INSERT OR IGNORE INTO document_tags (document_id, tag_name) VALUES (?, ?)",
            (document_id, tag_name),
        )


def scalar_count(conn, sql, params=()):
    """Return integer count from a SELECT COUNT(*) query."""
    row = db_execute(conn, sql, params).fetchone()
    if USE_POSTGRES:
        return list(row.values())[0]
    return row[0]


def current_timestamp():
    """Return a formatted timestamp string."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def current_actor():
    """Return the display name of the currently logged-in user."""
    return session.get("user_name") or "Legal Admin"


def log_activity(conn, document_id, document_title, action, details, performed_by=None):
    """Insert an entry into the activity_history table."""
    actor = performed_by or current_actor()
    db_execute(
        conn,
        """
        INSERT INTO activity_history (document_id, document_title, action, details, performed_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (document_id, document_title, action, details, actor, current_timestamp()),
    )


def ensure_schema_upgrades(conn):
    """Safely add new columns (e.g., due_date) to existing databases without data loss."""
    if USE_POSTGRES:
        db_execute(conn, "ALTER TABLE documents ADD COLUMN IF NOT EXISTS due_date TEXT")
    else:
        cols = [r["name"] for r in db_execute(conn, "PRAGMA table_info(documents)").fetchall()]
        if "due_date" not in cols:
            db_execute(conn, "ALTER TABLE documents ADD COLUMN due_date TEXT")


def seed_default_users(conn):
    """Ensure demo login accounts exist (independent of document seeding)."""
    user_count = scalar_count(conn, "SELECT COUNT(*) FROM users")
    if user_count > 0:
        return

    first_rev = db_execute(conn, "SELECT id FROM reviewers ORDER BY id ASC LIMIT 1").fetchone()
    rev_id = first_rev["id"] if first_rev else None
    now = current_timestamp()

    demo_users = [
        (
            "Legal Admin",
            "admin@lexflow.legal",
            generate_password_hash("admin123"),
            "Admin",
            None,
            now,
        ),
        (
            "Adv. Meera Krishnan",
            "meera@lexflow.legal",
            generate_password_hash("review123"),
            "Reviewer",
            rev_id,
            now,
        ),
    ]
    for u in demo_users:
        db_execute(
            conn,
            """
            INSERT INTO users (name, email, password_hash, role, reviewer_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            u,
        )


def init_db():
    """Initialize database tables, apply upgrades, and seed sample data if empty."""
    conn = get_db_connection()
    pk_def = "SERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"

    try:
        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS reviewers (
                id {pk_def},
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                role TEXT NOT NULL,
                department TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        )

        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk_def},
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'Reviewer',
                reviewer_id INTEGER REFERENCES reviewers (id) ON DELETE SET NULL,
                created_at TEXT NOT NULL
            )
            """,
        )

        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS documents (
                id {pk_def},
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                priority TEXT NOT NULL DEFAULT 'Medium',
                due_date TEXT,
                reviewer_id INTEGER REFERENCES reviewers (id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        )

        ensure_schema_upgrades(conn)

        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS document_tags (
                id {pk_def},
                document_id INTEGER NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
                tag_name TEXT NOT NULL,
                UNIQUE(document_id, tag_name)
            )
            """,
        )

        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS comments (
                id {pk_def},
                document_id INTEGER NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
                reviewer_id INTEGER REFERENCES reviewers (id) ON DELETE SET NULL,
                author_name TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        )

        db_execute(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS activity_history (
                id {pk_def},
                document_id INTEGER REFERENCES documents (id) ON DELETE SET NULL,
                document_title TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL,
                performed_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        )

        reviewer_count = scalar_count(conn, "SELECT COUNT(*) FROM reviewers")
        doc_count = scalar_count(conn, "SELECT COUNT(*) FROM documents")

        if reviewer_count == 0 and doc_count == 0:
            seed_sample_data(conn)

        seed_default_users(conn)
        conn.commit()
    finally:
        conn.close()


def seed_sample_data(conn):
    """Populate the database with realistic legal-tech demonstration data."""
    now = current_timestamp()
    today = datetime.now().date()
    overdue_date = (today - timedelta(days=2)).strftime("%Y-%m-%d")
    soon_date = (today + timedelta(days=3)).strftime("%Y-%m-%d")
    next_week = (today + timedelta(days=7)).strftime("%Y-%m-%d")
    two_weeks = (today + timedelta(days=14)).strftime("%Y-%m-%d")

    reviewers_data = [
        ("Adv. Meera Krishnan", "meera.krishnan@lexflow.legal", "Senior Legal Counsel", "Corporate & M&A", "2026-10-01 09:00:00"),
        ("Rohan Deshmukh", "rohan.deshmukh@lexflow.legal", "Compliance Officer", "Regulatory & Privacy", "2026-10-02 10:15:00"),
        ("Ananya Sharma", "ananya.sharma@lexflow.legal", "IP & Licensing Attorney", "Intellectual Property", "2026-10-04 11:30:00"),
        ("Vikramaditya Nair", "vikram.nair@lexflow.legal", "Employment Counsel", "HR & Labor Law", "2026-10-06 14:20:00"),
        ("Priya Menon", "priya.menon@lexflow.legal", "Contract Specialist", "Commercial Contracts", "2026-10-08 16:45:00"),
    ]
    reviewer_ids = []
    for row in reviewers_data:
        rid = db_insert_returning_id(
            conn,
            "INSERT INTO reviewers (name, email, role, department, created_at) VALUES (?, ?, ?, ?, ?)",
            row,
        )
        reviewer_ids.append(rid)

    documents_data = [
        (
            "Master Services Agreement - Apex Cloud Corp",
            "Enterprise SaaS MSA governing cloud hosting, SLA uptime guarantees (99.95%), limitation of liability, and annual renewal terms.",
            "Contract",
            "In Review",
            "High",
            soon_date,
            reviewer_ids[0],
            "2026-11-18 09:30:00",
            "2026-11-24 14:15:00",
        ),
        (
            "Mutual Non-Disclosure Agreement - Zenith AI Labs",
            "Bilateral confidentiality agreement covering proprietary machine learning datasets, model weights, and pre-partnership technical evaluations.",
            "NDA",
            "Approved",
            "Medium",
            next_week,
            reviewer_ids[4],
            "2026-11-12 11:00:00",
            "2026-11-20 17:40:00",
        ),
        (
            "DPDP Act Data Processing Addendum (2026)",
            "Updated Data Processing Addendum aligning vendor obligations with India's Digital Personal Data Protection Act and cross-border transfer rules.",
            "Compliance",
            "Changes Required",
            "High",
            overdue_date,
            reviewer_ids[1],
            "2026-11-15 10:20:00",
            "2026-11-25 11:05:00",
        ),
        (
            "Executive Employment Contract - VP Engineering",
            "Standard executive offer and employment agreement including ESOP vesting schedule, IP assignment, and 12-month non-solicitation clause.",
            "Employment",
            "Pending",
            "High",
            soon_date,
            reviewer_ids[3],
            "2026-11-22 15:10:00",
            "2026-11-22 15:10:00",
        ),
        (
            "Patent Cross-License Agreement - Nova Semiconductors",
            "Non-exclusive worldwide patent cross-licensing framework for low-power edge inference chip architectures.",
            "IP & Licensing",
            "In Review",
            "Medium",
            next_week,
            reviewer_ids[2],
            "2026-11-19 13:45:00",
            "2026-11-23 16:00:00",
        ),
        (
            "Vendor Code of Conduct & Anti-Bribery Policy",
            "Annual corporate governance policy update addressing FCPA, Prevention of Corruption Act compliance, and third-party audit rights.",
            "Corporate Policy",
            "Approved",
            "Low",
            two_weeks,
            reviewer_ids[1],
            "2026-11-05 08:50:00",
            "2026-11-14 12:30:00",
        ),
        (
            "Commercial Lease Dispute Settlement Draft",
            "Draft settlement and release agreement for early termination of the Bengaluru regional office lease without penalty.",
            "Litigation",
            "Changes Required",
            "High",
            overdue_date,
            reviewer_ids[0],
            "2026-11-20 17:00:00",
            "2026-11-25 09:45:00",
        ),
        (
            "Open Source Software Attribution Policy",
            "Internal engineering guideline defining permissible OSS licenses (MIT, Apache 2.0, BSD) and approval workflow for GPL dependencies.",
            "Corporate Policy",
            "Pending",
            "Low",
            two_weeks,
            reviewer_ids[2],
            "2026-11-25 12:00:00",
            now,
        ),
    ]
    doc_ids = []
    for row in documents_data:
        did = db_insert_returning_id(
            conn,
            """
            INSERT INTO documents (title, description, category, status, priority, due_date, reviewer_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )
        doc_ids.append(did)

    tags_data = [
        (doc_ids[0], "SaaS"),
        (doc_ids[0], "SLA"),
        (doc_ids[0], "Enterprise"),
        (doc_ids[1], "Confidentiality"),
        (doc_ids[1], "Partnership"),
        (doc_ids[2], "DPDP"),
        (doc_ids[2], "Privacy"),
        (doc_ids[2], "Urgent"),
        (doc_ids[3], "Executive"),
        (doc_ids[3], "ESOP"),
        (doc_ids[4], "Patent"),
        (doc_ids[4], "Hardware"),
        (doc_ids[5], "Governance"),
        (doc_ids[6], "Settlement"),
        (doc_ids[6], "Real Estate"),
        (doc_ids[7], "OSS"),
    ]
    for did, tag_name in tags_data:
        db_insert_tag(conn, did, tag_name)

    comments_data = [
        (
            doc_ids[0],
            reviewer_ids[0],
            "Adv. Meera Krishnan",
            "Section 8.2 liability cap is currently 6 months of fees. Please negotiate up to 12 months before final sign-off.",
            "2026-11-24 14:15:00",
        ),
        (
            doc_ids[1],
            reviewer_ids[4],
            "Priya Menon",
            "All standard confidentiality carve-outs verified. Ready for execution.",
            "2026-11-20 17:40:00",
        ),
        (
            doc_ids[2],
            reviewer_ids[1],
            "Rohan Deshmukh",
            "Breach notification window must be tightened from 72 hours to 48 hours to meet internal incident response SLA.",
            "2026-11-25 11:05:00",
        ),
        (
            doc_ids[6],
            reviewer_ids[0],
            "Adv. Meera Krishnan",
            "Add an explicit mutual non-disparagement clause and confirm security deposit refund timeline of 15 business days.",
            "2026-11-25 09:45:00",
        ),
        (
            doc_ids[4],
            reviewer_ids[2],
            "Ananya Sharma",
            "Cross-checking patent family schedule B with outside IP counsel.",
            "2026-11-23 16:00:00",
        ),
    ]
    for row in comments_data:
        db_execute(
            conn,
            """
            INSERT INTO comments (document_id, reviewer_id, author_name, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            row,
        )

    history_data = [
        (doc_ids[0], "Master Services Agreement - Apex Cloud Corp", "Created", "Document uploaded and assigned to Adv. Meera Krishnan.", "Legal Admin", "2026-11-18 09:30:00"),
        (doc_ids[0], "Master Services Agreement - Apex Cloud Corp", "Status Changed", "Status updated from Pending to In Review.", "Adv. Meera Krishnan", "2026-11-21 10:00:00"),
        (doc_ids[0], "Master Services Agreement - Apex Cloud Corp", "Comment Added", "Added review note regarding Section 8.2 liability cap.", "Adv. Meera Krishnan", "2026-11-24 14:15:00"),
        (doc_ids[1], "Mutual Non-Disclosure Agreement - Zenith AI Labs", "Approved", "Document marked as Approved by Priya Menon.", "Priya Menon", "2026-11-20 17:40:00"),
        (doc_ids[2], "DPDP Act Data Processing Addendum (2026)", "Status Changed", "Status updated to Changes Required due to breach SLA.", "Rohan Deshmukh", "2026-11-25 11:05:00"),
        (doc_ids[3], "Executive Employment Contract - VP Engineering", "Created", "High-priority contract created and assigned to Vikramaditya Nair.", "Legal Admin", "2026-11-22 15:10:00"),
        (doc_ids[5], "Vendor Code of Conduct & Anti-Bribery Policy", "Approved", "Annual policy review completed and approved.", "Rohan Deshmukh", "2026-11-14 12:30:00"),
        (doc_ids[6], "Commercial Lease Dispute Settlement Draft", "Status Changed", "Status updated to Changes Required; deposit refund clause requested.", "Adv. Meera Krishnan", "2026-11-25 09:45:00"),
    ]
    for row in history_data:
        db_execute(
            conn,
            """
            INSERT INTO activity_history (document_id, document_title, action, details, performed_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            row,
        )


def enrich_document_row(conn, doc_row):
    """Convert a document row into a JSON-serializable dict with tags, comment count, and overdue flag."""
    doc = dict(doc_row)
    tags = db_execute(
        conn,
        "SELECT tag_name FROM document_tags WHERE document_id = ? ORDER BY id ASC",
        (doc["id"],),
    ).fetchall()
    doc["tags"] = [t["tag_name"] for t in tags]

    doc["comment_count"] = scalar_count(
        conn,
        "SELECT COUNT(*) FROM comments WHERE document_id = ?",
        (doc["id"],),
    )

    due_date = doc.get("due_date")
    is_overdue = False
    if due_date and doc.get("status") != "Approved":
        try:
            is_overdue = datetime.strptime(due_date, "%Y-%m-%d").date() < datetime.now().date()
        except ValueError:
            is_overdue = False
    doc["is_overdue"] = is_overdue
    return doc


# ==============================================================================
# AUTHENTICATION & ACCESS CONTROL
# ==============================================================================


def login_required(view_func):
    """Protect pages and API endpoints; redirect pages to /login or return 401 for API."""
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("login_page"))
        return view_func(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_current_user():
    """Make logged-in user details available to all Jinja templates."""
    return {
        "current_user": {
            "id": session.get("user_id"),
            "name": session.get("user_name", "Legal Admin"),
            "email": session.get("user_email", ""),
            "role": session.get("user_role", "Admin"),
            "reviewer_id": session.get("reviewer_id"),
        }
    }


@app.route("/login", methods=["GET"])
def login_page():
    if "user_id" in session:
        return redirect(url_for("dashboard_page"))
    return render_template("login.html")


@app.route("/logout", methods=["GET"])
def logout_page():
    session.clear()
    return redirect(url_for("login_page"))


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    conn = get_db_connection()
    try:
        user = db_execute(
            conn,
            "SELECT * FROM users WHERE LOWER(email) = ?",
            (email,),
        ).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid email or password."}), 401

        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        session["user_email"] = user["email"]
        session["user_role"] = user["role"]
        session["reviewer_id"] = user["reviewer_id"]

        return jsonify(
            {
                "user": {
                    "id": user["id"],
                    "name": user["name"],
                    "email": user["email"],
                    "role": user["role"],
                }
            }
        )
    finally:
        conn.close()


@app.route("/api/auth/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    role = (data.get("role") or "Reviewer").strip()

    if not name or not email or len(password) < 6:
        return jsonify({"error": "Name, valid email, and password (min 6 chars) are required."}), 400
    if role not in ("Admin", "Reviewer"):
        role = "Reviewer"

    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT id FROM users WHERE LOWER(email) = ?", (email,)).fetchone()
        if existing:
            return jsonify({"error": "An account with this email already exists."}), 400

        user_id = db_insert_returning_id(
            conn,
            """
            INSERT INTO users (name, email, password_hash, role, reviewer_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, email, generate_password_hash(password), role, None, current_timestamp()),
        )
        conn.commit()

        session["user_id"] = user_id
        session["user_name"] = name
        session["user_email"] = email
        session["user_role"] = role
        session["reviewer_id"] = None

        return jsonify({"user": {"id": user_id, "name": name, "email": email, "role": role}}), 201
    finally:
        conn.close()


# ==============================================================================
# HTML PAGE ROUTES
# ==============================================================================


@app.route("/")
@login_required
def dashboard_page():
    return render_template("index.html", active_page="dashboard")


@app.route("/documents")
@login_required
def documents_page():
    return render_template("documents.html", active_page="documents")


@app.route("/review")
@login_required
def review_page():
    return render_template("review.html", active_page="review")


@app.route("/reviewers")
@login_required
def reviewers_page():
    return render_template("reviewers.html", active_page="reviewers")


@app.route("/comments")
@login_required
def comments_page():
    return render_template("comments.html", active_page="comments")


@app.route("/history")
@login_required
def history_page():
    return render_template("history.html", active_page="history")


# ==============================================================================
# DASHBOARD API
# ==============================================================================


@app.route("/api/dashboard", methods=["GET"])
@login_required
def get_dashboard_data():
    conn = get_db_connection()
    try:
        total_documents = scalar_count(conn, "SELECT COUNT(*) FROM documents")
        pending_reviews = scalar_count(conn, "SELECT COUNT(*) FROM documents WHERE status = 'Pending'")
        in_review = scalar_count(conn, "SELECT COUNT(*) FROM documents WHERE status = 'In Review'")
        approved_documents = scalar_count(conn, "SELECT COUNT(*) FROM documents WHERE status = 'Approved'")
        changes_required = scalar_count(conn, "SELECT COUNT(*) FROM documents WHERE status = 'Changes Required'")
        high_priority = scalar_count(conn, "SELECT COUNT(*) FROM documents WHERE priority = 'High' AND status != 'Approved'")

        today_str = datetime.now().strftime("%Y-%m-%d")
        overdue_count = scalar_count(
            conn,
            "SELECT COUNT(*) FROM documents WHERE due_date IS NOT NULL AND due_date != '' AND due_date < ? AND status != 'Approved'",
            (today_str,),
        )

        urgent_rows = db_execute(
            conn,
            """
            SELECT d.*, r.name AS reviewer_name, r.role AS reviewer_role
            FROM documents d
            LEFT JOIN reviewers r ON d.reviewer_id = r.id
            WHERE d.status != 'Approved' AND (d.priority = 'High' OR d.status = 'Changes Required' OR (d.due_date IS NOT NULL AND d.due_date != '' AND d.due_date < ?))
            ORDER BY
                CASE WHEN d.priority = 'High' THEN 1 ELSE 2 END,
                d.updated_at DESC
            LIMIT 6
            """,
            (today_str,),
        ).fetchall()
        urgent_documents = [enrich_document_row(conn, row) for row in urgent_rows]

        recent_activity_rows = db_execute(
            conn,
            "SELECT * FROM activity_history ORDER BY id DESC LIMIT 8",
        ).fetchall()
        recent_activity = [dict(row) for row in recent_activity_rows]

        category_rows = db_execute(
            conn,
            """
            SELECT category, COUNT(*) AS count
            FROM documents
            GROUP BY category
            ORDER BY count DESC
            """,
        ).fetchall()
        category_breakdown = [dict(row) for row in category_rows]

        return jsonify(
            {
                "stats": {
                    "total_documents": total_documents,
                    "pending_reviews": pending_reviews,
                    "in_review": in_review,
                    "approved_documents": approved_documents,
                    "changes_required": changes_required,
                    "high_priority": high_priority,
                    "overdue_count": overdue_count,
                },
                "urgent_documents": urgent_documents,
                "recent_activity": recent_activity,
                "category_breakdown": category_breakdown,
            }
        )
    finally:
        conn.close()


# ==============================================================================
# DOCUMENTS CRUD & TAGS API
# ==============================================================================


@app.route("/api/documents", methods=["GET"])
@login_required
def get_documents():
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "").strip()
    category = request.args.get("category", "").strip()
    priority = request.args.get("priority", "").strip()
    reviewer_id = request.args.get("reviewer_id", "").strip()

    like_op = "ILIKE" if USE_POSTGRES else "LIKE"
    query = """
        SELECT d.*, r.name AS reviewer_name, r.role AS reviewer_role
        FROM documents d
        LEFT JOIN reviewers r ON d.reviewer_id = r.id
        WHERE 1=1
    """
    params = []

    if search:
        query += f" AND (d.title {like_op} ? OR d.description {like_op} ?)"
        like_term = f"%{search}%"
        params.extend([like_term, like_term])
    if status:
        query += " AND d.status = ?"
        params.append(status)
    if category:
        query += " AND d.category = ?"
        params.append(category)
    if priority:
        query += " AND d.priority = ?"
        params.append(priority)
    if reviewer_id:
        query += " AND d.reviewer_id = ?"
        params.append(int(reviewer_id))

    query += " ORDER BY d.updated_at DESC, d.id DESC"

    conn = get_db_connection()
    try:
        rows = db_execute(conn, query, tuple(params)).fetchall()
        documents = [enrich_document_row(conn, row) for row in rows]
        return jsonify({"documents": documents})
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>", methods=["GET"])
@login_required
def get_document_detail(doc_id):
    conn = get_db_connection()
    try:
        row = db_execute(
            conn,
            """
            SELECT d.*, r.name AS reviewer_name, r.email AS reviewer_email, r.role AS reviewer_role
            FROM documents d
            LEFT JOIN reviewers r ON d.reviewer_id = r.id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        if not row:
            return jsonify({"error": "Document not found."}), 404

        document = enrich_document_row(conn, row)

        comments = db_execute(
            conn,
            """
            SELECT c.*, r.role AS reviewer_role
            FROM comments c
            LEFT JOIN reviewers r ON c.reviewer_id = r.id
            WHERE c.document_id = ?
            ORDER BY c.id DESC
            """,
            (doc_id,),
        ).fetchall()
        document["comments"] = [dict(c) for c in comments]

        history = db_execute(
            conn,
            "SELECT * FROM activity_history WHERE document_id = ? ORDER BY id DESC",
            (doc_id,),
        ).fetchall()
        document["history"] = [dict(h) for h in history]

        return jsonify({"document": document})
    finally:
        conn.close()


@app.route("/api/documents", methods=["POST"])
@login_required
def create_document():
    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    description = (data.get("description") or "").strip()
    category = (data.get("category") or "").strip()
    status = (data.get("status") or "Pending").strip()
    priority = (data.get("priority") or "Medium").strip()
    due_date = (data.get("due_date") or "").strip() or None
    reviewer_id = data.get("reviewer_id")
    tags = data.get("tags") or []

    if not title or len(title) < 3:
        return jsonify({"error": "Document title must be at least 3 characters."}), 400
    if not description:
        return jsonify({"error": "Document description is required."}), 400
    if category not in VALID_CATEGORIES:
        return jsonify({"error": "Invalid document category."}), 400
    if status not in VALID_STATUSES:
        return jsonify({"error": "Invalid review status."}), 400
    if priority not in VALID_PRIORITIES:
        return jsonify({"error": "Invalid priority level."}), 400

    reviewer_id_val = int(reviewer_id) if reviewer_id not in (None, "", "null") else None

    conn = get_db_connection()
    try:
        reviewer_name = "Unassigned"
        if reviewer_id_val is not None:
            rev = db_execute(conn, "SELECT name FROM reviewers WHERE id = ?", (reviewer_id_val,)).fetchone()
            if not rev:
                return jsonify({"error": "Selected reviewer does not exist."}), 400
            reviewer_name = rev["name"]

        now = current_timestamp()
        doc_id = db_insert_returning_id(
            conn,
            """
            INSERT INTO documents (title, description, category, status, priority, due_date, reviewer_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, description, category, status, priority, due_date, reviewer_id_val, now, now),
        )

        clean_tags = []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        for tag in tags:
            t_clean = str(tag).strip()
            if t_clean and t_clean not in clean_tags:
                clean_tags.append(t_clean)
                db_insert_tag(conn, doc_id, t_clean)

        log_activity(
            conn,
            doc_id,
            title,
            "Created",
            f"Document created in '{category}' with {priority} priority. Assigned to {reviewer_name}.",
        )
        conn.commit()

        created_row = db_execute(
            conn,
            """
            SELECT d.*, r.name AS reviewer_name, r.role AS reviewer_role
            FROM documents d
            LEFT JOIN reviewers r ON d.reviewer_id = r.id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        return jsonify({"document": enrich_document_row(conn, created_row)}), 201
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>", methods=["PUT"])
@login_required
def update_document(doc_id):
    data = request.get_json(silent=True) or {}

    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Document not found."}), 404

        title = (data.get("title") if "title" in data else existing["title"]).strip()
        description = (data.get("description") if "description" in data else existing["description"]).strip()
        category = (data.get("category") if "category" in data else existing["category"]).strip()
        status = (data.get("status") if "status" in data else existing["status"]).strip()
        priority = (data.get("priority") if "priority" in data else existing["priority"]).strip()

        if "due_date" in data:
            due_date = (data.get("due_date") or "").strip() or None
        else:
            due_date = existing["due_date"]

        if "reviewer_id" in data:
            raw_rev = data.get("reviewer_id")
            reviewer_id = int(raw_rev) if raw_rev not in (None, "", "null") else None
        else:
            reviewer_id = existing["reviewer_id"]

        if not title or len(title) < 3:
            return jsonify({"error": "Document title must be at least 3 characters."}), 400
        if not description:
            return jsonify({"error": "Document description is required."}), 400
        if category not in VALID_CATEGORIES:
            return jsonify({"error": "Invalid document category."}), 400
        if status not in VALID_STATUSES:
            return jsonify({"error": "Invalid review status."}), 400
        if priority not in VALID_PRIORITIES:
            return jsonify({"error": "Invalid priority level."}), 400

        new_rev_name = "Unassigned"
        if reviewer_id is not None:
            rev = db_execute(conn, "SELECT name FROM reviewers WHERE id = ?", (reviewer_id,)).fetchone()
            if not rev:
                return jsonify({"error": "Selected reviewer does not exist."}), 400
            new_rev_name = rev["name"]

        now = current_timestamp()
        db_execute(
            conn,
            """
            UPDATE documents
            SET title = ?, description = ?, category = ?, status = ?, priority = ?, due_date = ?, reviewer_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (title, description, category, status, priority, due_date, reviewer_id, now, doc_id),
        )

        if "tags" in data and data["tags"] is not None:
            tags = data["tags"]
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",") if t.strip()]
            db_execute(conn, "DELETE FROM document_tags WHERE document_id = ?", (doc_id,))
            for tag in tags:
                t_clean = str(tag).strip()
                if t_clean:
                    db_insert_tag(conn, doc_id, t_clean)

        changes = []
        if existing["status"] != status:
            action = "Approved" if status == "Approved" else "Status Changed"
            log_activity(
                conn,
                doc_id,
                title,
                action,
                f"Status changed from '{existing['status']}' to '{status}'.",
            )
        if existing["reviewer_id"] != reviewer_id:
            log_activity(
                conn,
                doc_id,
                title,
                "Reviewer Assigned",
                f"Document assigned to {new_rev_name}.",
            )
        if existing["priority"] != priority:
            changes.append(f"priority -> {priority}")
        if existing["due_date"] != due_date:
            changes.append(f"due date -> {due_date or 'none'}")
        if existing["title"] != title:
            changes.append("title updated")
        if existing["category"] != category:
            changes.append(f"category -> {category}")
        if existing["description"] != description:
            changes.append("description updated")

        if changes:
            log_activity(
                conn,
                doc_id,
                title,
                "Edited",
                "Updated: " + ", ".join(changes) + ".",
            )

        conn.commit()
        updated_row = db_execute(
            conn,
            """
            SELECT d.*, r.name AS reviewer_name, r.role AS reviewer_role
            FROM documents d
            LEFT JOIN reviewers r ON d.reviewer_id = r.id
            WHERE d.id = ?
            """,
            (doc_id,),
        ).fetchone()
        return jsonify({"document": enrich_document_row(conn, updated_row)})
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>", methods=["DELETE"])
@login_required
def delete_document(doc_id):
    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT title FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Document not found."}), 404

        doc_title = existing["title"]
        db_execute(conn, "DELETE FROM documents WHERE id = ?", (doc_id,))
        log_activity(
            conn,
            None,
            doc_title,
            "Deleted",
            f"Document '{doc_title}' was permanently deleted.",
        )
        conn.commit()
        return jsonify({"message": "Document deleted successfully."})
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>/tags", methods=["POST"])
@login_required
def add_document_tag(doc_id):
    data = request.get_json(silent=True) or {}
    tag_name = (data.get("tag_name") or "").strip()

    if not tag_name:
        return jsonify({"error": "Tag name cannot be empty."}), 400
    if len(tag_name) > 30:
        return jsonify({"error": "Tag name must be 30 characters or fewer."}), 400

    conn = get_db_connection()
    try:
        doc = db_execute(conn, "SELECT title FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            return jsonify({"error": "Document not found."}), 404

        existing_tag = db_execute(
            conn,
            "SELECT id FROM document_tags WHERE document_id = ? AND LOWER(tag_name) = LOWER(?)",
            (doc_id, tag_name),
        ).fetchone()
        if existing_tag:
            return jsonify({"error": "This tag is already attached to the document."}), 400

        db_execute(
            conn,
            "INSERT INTO document_tags (document_id, tag_name) VALUES (?, ?)",
            (doc_id, tag_name),
        )
        db_execute(conn, "UPDATE documents SET updated_at = ? WHERE id = ?", (current_timestamp(), doc_id))
        log_activity(conn, doc_id, doc["title"], "Tag Added", f"Added tag '{tag_name}'.")
        conn.commit()

        tags = db_execute(
            conn,
            "SELECT tag_name FROM document_tags WHERE document_id = ? ORDER BY id ASC",
            (doc_id,),
        ).fetchall()
        return jsonify({"tags": [t["tag_name"] for t in tags]}), 201
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>/tags/<path:tag_name>", methods=["DELETE"])
@login_required
def remove_document_tag(doc_id, tag_name):
    conn = get_db_connection()
    try:
        doc = db_execute(conn, "SELECT title FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            return jsonify({"error": "Document not found."}), 404

        cur = db_execute(
            conn,
            "DELETE FROM document_tags WHERE document_id = ? AND tag_name = ?",
            (doc_id, tag_name),
        )
        if cur.rowcount == 0:
            return jsonify({"error": "Tag not found on this document."}), 404

        db_execute(conn, "UPDATE documents SET updated_at = ? WHERE id = ?", (current_timestamp(), doc_id))
        log_activity(conn, doc_id, doc["title"], "Tag Removed", f"Removed tag '{tag_name}'.")
        conn.commit()

        tags = db_execute(
            conn,
            "SELECT tag_name FROM document_tags WHERE document_id = ? ORDER BY id ASC",
            (doc_id,),
        ).fetchall()
        return jsonify({"tags": [t["tag_name"] for t in tags]})
    finally:
        conn.close()


# ==============================================================================
# COMMENTS API
# ==============================================================================


@app.route("/api/comments", methods=["GET"])
@login_required
def get_all_comments():
    document_id = request.args.get("document_id", "").strip()
    reviewer_id = request.args.get("reviewer_id", "").strip()
    search = request.args.get("search", "").strip()

    like_op = "ILIKE" if USE_POSTGRES else "LIKE"
    query = """
        SELECT c.*, d.title AS document_title, d.status AS document_status, r.role AS reviewer_role
        FROM comments c
        JOIN documents d ON c.document_id = d.id
        LEFT JOIN reviewers r ON c.reviewer_id = r.id
        WHERE 1=1
    """
    params = []

    if document_id:
        query += " AND c.document_id = ?"
        params.append(int(document_id))
    if reviewer_id:
        query += " AND c.reviewer_id = ?"
        params.append(int(reviewer_id))
    if search:
        query += f" AND (c.content {like_op} ? OR c.author_name {like_op} ? OR d.title {like_op} ?)"
        like_term = f"%{search}%"
        params.extend([like_term, like_term, like_term])

    query += " ORDER BY c.id DESC"

    conn = get_db_connection()
    try:
        rows = db_execute(conn, query, tuple(params)).fetchall()
        return jsonify({"comments": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/documents/<int:doc_id>/comments", methods=["POST"])
@login_required
def add_comment(doc_id):
    data = request.get_json(silent=True) or {}
    content = (data.get("content") or "").strip()
    reviewer_id = data.get("reviewer_id")
    author_name = (data.get("author_name") or "").strip()

    if not content:
        return jsonify({"error": "Comment text cannot be empty."}), 400

    reviewer_id_val = int(reviewer_id) if reviewer_id not in (None, "", "null") else None

    conn = get_db_connection()
    try:
        doc = db_execute(conn, "SELECT title FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not doc:
            return jsonify({"error": "Document not found."}), 404

        if reviewer_id_val is not None:
            rev = db_execute(conn, "SELECT name FROM reviewers WHERE id = ?", (reviewer_id_val,)).fetchone()
            if not rev:
                return jsonify({"error": "Selected reviewer does not exist."}), 400
            author_name = rev["name"]
        elif not author_name:
            author_name = current_actor()

        now = current_timestamp()
        comment_id = db_insert_returning_id(
            conn,
            """
            INSERT INTO comments (document_id, reviewer_id, author_name, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (doc_id, reviewer_id_val, author_name, content, now),
        )
        db_execute(conn, "UPDATE documents SET updated_at = ? WHERE id = ?", (now, doc_id))

        preview = content[:70] + ("..." if len(content) > 70 else "")
        log_activity(
            conn,
            doc_id,
            doc["title"],
            "Comment Added",
            f"{author_name} commented: \"{preview}\"",
            author_name,
        )
        conn.commit()

        created = db_execute(
            conn,
            """
            SELECT c.*, d.title AS document_title, d.status AS document_status, r.role AS reviewer_role
            FROM comments c
            JOIN documents d ON c.document_id = d.id
            LEFT JOIN reviewers r ON c.reviewer_id = r.id
            WHERE c.id = ?
            """,
            (comment_id,),
        ).fetchone()
        return jsonify({"comment": dict(created)}), 201
    finally:
        conn.close()


@app.route("/api/comments/<int:comment_id>", methods=["DELETE"])
@login_required
def delete_comment(comment_id):
    conn = get_db_connection()
    try:
        row = db_execute(
            conn,
            """
            SELECT c.*, d.title AS document_title
            FROM comments c
            JOIN documents d ON c.document_id = d.id
            WHERE c.id = ?
            """,
            (comment_id,),
        ).fetchone()
        if not row:
            return jsonify({"error": "Comment not found."}), 404

        db_execute(conn, "DELETE FROM comments WHERE id = ?", (comment_id,))
        log_activity(
            conn,
            row["document_id"],
            row["document_title"],
            "Comment Deleted",
            f"Removed comment by {row['author_name']}.",
        )
        conn.commit()
        return jsonify({"message": "Comment deleted successfully."})
    finally:
        conn.close()


# ==============================================================================
# REVIEWERS API
# ==============================================================================


@app.route("/api/reviewers", methods=["GET"])
@login_required
def get_reviewers():
    conn = get_db_connection()
    try:
        rows = db_execute(
            conn,
            """
            SELECT r.*,
                COUNT(d.id) AS total_assigned,
                SUM(CASE WHEN d.status = 'Pending' THEN 1 ELSE 0 END) AS pending_count,
                SUM(CASE WHEN d.status = 'In Review' THEN 1 ELSE 0 END) AS in_review_count,
                SUM(CASE WHEN d.status = 'Approved' THEN 1 ELSE 0 END) AS approved_count,
                SUM(CASE WHEN d.status = 'Changes Required' THEN 1 ELSE 0 END) AS changes_count
            FROM reviewers r
            LEFT JOIN documents d ON r.id = d.reviewer_id
            GROUP BY r.id
            ORDER BY r.name ASC
            """,
        ).fetchall()
        reviewers = []
        for r in rows:
            item = dict(r)
            for key in ("total_assigned", "pending_count", "in_review_count", "approved_count", "changes_count"):
                item[key] = item[key] or 0
            reviewers.append(item)
        return jsonify({"reviewers": reviewers})
    finally:
        conn.close()


@app.route("/api/reviewers", methods=["POST"])
@login_required
def create_reviewer():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    role = (data.get("role") or "").strip()
    department = (data.get("department") or "").strip()

    if not name or not email or not role or not department:
        return jsonify({"error": "Name, email, role, and department are all required."}), 400
    if "@" not in email or "." not in email:
        return jsonify({"error": "Please enter a valid email address."}), 400

    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT id FROM reviewers WHERE LOWER(email) = ?", (email,)).fetchone()
        if existing:
            return jsonify({"error": "A reviewer with this email already exists."}), 400

        rev_id = db_insert_returning_id(
            conn,
            """
            INSERT INTO reviewers (name, email, role, department, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, email, role, department, current_timestamp()),
        )
        log_activity(
            conn,
            None,
            "Reviewer Directory",
            "Reviewer Added",
            f"Added {name} ({role}, {department}) to legal review team.",
        )
        conn.commit()
        created = db_execute(conn, "SELECT * FROM reviewers WHERE id = ?", (rev_id,)).fetchone()
        return jsonify({"reviewer": dict(created)}), 201
    finally:
        conn.close()


@app.route("/api/reviewers/<int:reviewer_id>", methods=["PUT"])
@login_required
def update_reviewer(reviewer_id):
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    role = (data.get("role") or "").strip()
    department = (data.get("department") or "").strip()

    if not name or not email or not role or not department:
        return jsonify({"error": "Name, email, role, and department are all required."}), 400

    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT * FROM reviewers WHERE id = ?", (reviewer_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Reviewer not found."}), 404

        dup = db_execute(
            conn,
            "SELECT id FROM reviewers WHERE LOWER(email) = ? AND id != ?",
            (email, reviewer_id),
        ).fetchone()
        if dup:
            return jsonify({"error": "Another reviewer already uses this email."}), 400

        db_execute(
            conn,
            """
            UPDATE reviewers
            SET name = ?, email = ?, role = ?, department = ?
            WHERE id = ?
            """,
            (name, email, role, department, reviewer_id),
        )
        log_activity(
            conn,
            None,
            "Reviewer Directory",
            "Reviewer Updated",
            f"Updated profile for {name} ({role}).",
        )
        conn.commit()
        updated = db_execute(conn, "SELECT * FROM reviewers WHERE id = ?", (reviewer_id,)).fetchone()
        return jsonify({"reviewer": dict(updated)})
    finally:
        conn.close()


@app.route("/api/reviewers/<int:reviewer_id>", methods=["DELETE"])
@login_required
def delete_reviewer(reviewer_id):
    conn = get_db_connection()
    try:
        existing = db_execute(conn, "SELECT name FROM reviewers WHERE id = ?", (reviewer_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Reviewer not found."}), 404

        db_execute(conn, "DELETE FROM reviewers WHERE id = ?", (reviewer_id,))
        log_activity(
            conn,
            None,
            "Reviewer Directory",
            "Reviewer Removed",
            f"Removed {existing['name']} from reviewers; assigned documents were unassigned.",
        )
        conn.commit()
        return jsonify({"message": "Reviewer removed successfully."})
    finally:
        conn.close()


# ==============================================================================
# ACTIVITY HISTORY & CSV EXPORTS
# ==============================================================================


@app.route("/api/history", methods=["GET"])
@login_required
def get_activity_history():
    action = request.args.get("action", "").strip()
    document_id = request.args.get("document_id", "").strip()
    search = request.args.get("search", "").strip()

    like_op = "ILIKE" if USE_POSTGRES else "LIKE"
    query = "SELECT * FROM activity_history WHERE 1=1"
    params = []

    if action:
        query += " AND action = ?"
        params.append(action)
    if document_id:
        query += " AND document_id = ?"
        params.append(int(document_id))
    if search:
        query += f" AND (document_title {like_op} ? OR details {like_op} ? OR performed_by {like_op} ?)"
        like_term = f"%{search}%"
        params.extend([like_term, like_term, like_term])

    query += " ORDER BY id DESC"

    conn = get_db_connection()
    try:
        rows = db_execute(conn, query, tuple(params)).fetchall()
        return jsonify({"history": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.route("/api/export/documents", methods=["GET"])
@login_required
def export_documents_csv():
    conn = get_db_connection()
    try:
        rows = db_execute(
            conn,
            """
            SELECT d.id, d.title, d.category, d.status, d.priority, d.due_date,
                   COALESCE(r.name, 'Unassigned') AS reviewer_name, d.created_at, d.updated_at
            FROM documents d
            LEFT JOIN reviewers r ON d.reviewer_id = r.id
            ORDER BY d.id DESC
            """,
        ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["ID", "Title", "Category", "Status", "Priority", "Due Date", "Reviewer", "Created At", "Updated At"])
        for row in rows:
            r = dict(row)
            writer.writerow([r["id"], r["title"], r["category"], r["status"], r["priority"], r["due_date"] or "", r["reviewer_name"], r["created_at"], r["updated_at"]])

        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=lexflow_documents.csv"},
        )
    finally:
        conn.close()


@app.route("/api/export/history", methods=["GET"])
@login_required
def export_history_csv():
    conn = get_db_connection()
    try:
        rows = db_execute(
            conn,
            "SELECT id, created_at, action, document_title, details, performed_by FROM activity_history ORDER BY id DESC",
        ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["ID", "Timestamp", "Action", "Document / Target", "Details", "Performed By"])
        for row in rows:
            r = dict(row)
            writer.writerow([r["id"], r["created_at"], r["action"], r["document_title"], r["details"], r["performed_by"]])

        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=lexflow_audit_history.csv"},
        )
    finally:
        conn.close()


# Ensure database is initialized when module is loaded
init_db()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
