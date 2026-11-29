from flask import Flask, render_template, request, jsonify, redirect, url_for, send_file
from database import get_db, init_db, DB_PATH
from auth import is_authenticated, login as auth_login, logout as auth_logout, change_password as auth_change_password
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time


app = Flask(__name__)
init_db()

# SFR_044

def require_auth():
    return is_authenticated()

def unauthorized():
    return jsonify({"success": False, "error": "Unauthorized"}), 401

DEFAULT_SETTINGS = {
    "site_name": "Tenx Plus School",
    "brand_sub": "Dashboard",
    "admin_name": "Admin",
    "admin_email": "admin@school.local",
    "admin_avatar": "",
    "primary_color": "#db2777",
    "primary_dark": "#be185d",
    "accent_color": "#16a34a",
    "theme_customized": "0",
}


CSV_TEMPLATES = {
    "students": {
        "headers": ["الاسم", "الصف", "تاريخ الميلاد", "هاتف ولي الأمر", "العنوان"],
        "rows": [
            ["أحمد علي", "الأول", "2010-05-10", "01012345678", "القاهرة"],
            ["سارة محمد", "الثاني", "2009-11-20", "01198765432", "الجيزة"],
            ["خالد حسن", "الثالث", "2008-03-15", "01234567890", "الإسكندرية"],
        ],
    },
    "teachers": {
        "headers": ["الاسم", "المادة", "الهاتف", "البريد", "تاريخ التعيين"],
        "rows": [
            ["محمد إبراهيم", "الرياضيات", "01011112222", "m@school.com", "2020-09-01"],
            ["منى سالم", "اللغة العربية", "01033334444", "muna@school.com", "2019-03-15"],
        ],
    },
    "grades": {
        "headers": ["اسم الطالب", "المادة", "الدرجة", "من", "التاريخ", "ملاحظات"],
        "rows": [
            ["أحمد علي", "الرياضيات", "85", "100", "2026-01-15", "جيد"],
            ["سارة محمد", "العلوم", "92", "100", "2026-01-16", ""],
        ],
    },
    "attendance": {
        "headers": ["اسم الطالب", "التاريخ", "الحالة", "ملاحظات"],
        "rows": [
            ["أحمد علي", "2026-01-20", "حاضر", ""],
            ["سارة محمد", "2026-01-20", "غائب", "إذن طبي"],
        ],
    },
}

HEADER_HINTS = ("name", "اسم", "student", "طالب", "teacher", "معلم", "subject",
                "مادة", "score", "درجة", "date", "تاريخ", "status", "حالة",
                "id", "عنوان", "هاتف", "بريد", "الدرجة", "الحالة", "المادة")


def _read_csv_upload(f):
    raw = f.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        return None, 0
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return rows, 0
    first = [(c or "").strip() for c in rows[0]]
    has_header = any(any(h in cell.lower() for h in HEADER_HINTS) for cell in first)
    return rows, (1 if has_header else 0)


def hex_to_rgb(value):
    v = (value or "#db2777").strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    try:
        r = int(v[0:2], 16)
        g = int(v[2:4], 16)
        b = int(v[4:6], 16)
        return f"{r}, {g}, {b}"
    except Exception:
        return "219, 39, 119"


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        conn = get_db()
        for row in conn.execute("SELECT key, value FROM settings").fetchall():
            if row["key"] in s:
                s[row["key"]] = row["value"]
        conn.close()
    except Exception:
        pass
    return s


def load_custom_sections():
    result = []
    try:
        conn = get_db()
        rows = conn.execute("SELECT * FROM custom_sections ORDER BY id").fetchall()
        conn.close()
        for r in rows:
            try:
                fields = json.loads(r["fields_json"] or "[]")
            except Exception:
                fields = []
            result.append({"id": r["id"], "name": r["name"], "icon": r["icon"], "fields": fields})
    except Exception:
        pass
    return result


def render_page(template, **kwargs):
    kwargs.setdefault('logo_light', url_for('static', filename='1.jpg'))
    kwargs.setdefault('logo_dark', url_for('static', filename='2.jpg'))
    settings = load_settings()
    kwargs.setdefault('site_name', settings.get('site_name') or DEFAULT_SETTINGS['site_name'])
    kwargs.setdefault('brand_sub', settings.get('brand_sub') or DEFAULT_SETTINGS['brand_sub'])
    kwargs.setdefault('section', None)
    if template == 'index.html':
        kwargs.setdefault('custom_sections', load_custom_sections())
        kwargs.setdefault('admin_name', settings.get('admin_name') or DEFAULT_SETTINGS['admin_name'])
        kwargs.setdefault('admin_email', settings.get('admin_email') or DEFAULT_SETTINGS['admin_email'])
        kwargs.setdefault('admin_avatar', settings.get('admin_avatar') or '')
        kwargs.setdefault('theme_custom', '1' if settings.get('theme_customized') == '1' else '')
        kwargs.setdefault('c_primary', settings.get('primary_color') or DEFAULT_SETTINGS['primary_color'])
        kwargs.setdefault('c_primary_dark', settings.get('primary_dark') or DEFAULT_SETTINGS['primary_dark'])
        kwargs.setdefault('c_primary_rgb', hex_to_rgb(settings.get('primary_color')))
        kwargs.setdefault('c_accent', settings.get('accent_color') or DEFAULT_SETTINGS['accent_color'])
    return render_template(template, **kwargs)


# ====== سجل النشاط (تسجيل تلقائي لعمليات التعديل) ======
MUTATION_LABELS = {
    ("POST", "/api/students"): "إضافة طالب",
    ("POST", "/api/teachers"): "إضافة معلم",
    ("POST", "/api/schedule"): "إضافة حصة",
    ("POST", "/api/grades"): "تسجيل درجة",
    ("POST", "/api/attendance"): "تسجيل حضور",
    ("POST", "/api/sections"): "إنشاء قسم",
    ("POST", "/api/import/students"): "استيراد طلاب",
    ("POST", "/api/settings"): "تحديث الإعدادات",
    ("POST", "/api/backup/restore"): "استعادة نسخة احتياطية",
    ("POST", "/api/profile/password"): "تغيير كلمة المرور",
    ("POST", "/api/login"): "تسجيل دخول",
    ("POST", "/api/logout"): "تسجيل خروج",
}


def _activity_label(method, path):
    if (method, path) in MUTATION_LABELS:
        return MUTATION_LABELS[(method, path)]
    if method == "PUT" and re.match(r"^/api/students/\d+$", path):
        return "تعديل طالب"
    if method == "PUT" and re.match(r"^/api/teachers/\d+$", path):
        return "تعديل معلم"
    if method == "DELETE" and re.match(r"^/api/students/\d+$", path):
        return "حذف طالب"
    if method == "DELETE" and re.match(r"^/api/teachers/\d+$", path):
        return "حذف معلم"
    if method == "DELETE" and re.match(r"^/api/schedule/\d+$", path):
        return "حذف حصة"
    if method == "DELETE" and re.match(r"^/api/grades/\d+$", path):
        return "حذف درجة"
    if method == "DELETE" and re.match(r"^/api/sections/\d+$", path):
        return "حذف قسم"
    if method == "POST" and re.match(r"^/api/sections/\d+/records$", path):
        return "إضافة سجل"
    if method == "PUT" and re.match(r"^/api/sections/\d+/records/\d+$", path):
        return "تعديل سجل"
    if method == "DELETE" and re.match(r"^/api/sections/\d+/records/\d+$", path):
        return "حذف سجل"
    return None


@app.after_request
def _log_mutation(response):
    try:
        if (response.status_code < 400
                and request.method in ("POST", "PUT", "DELETE")
                and request.path.startswith("/api/")):
            label = _activity_label(request.method, request.path)
            if label:
                conn = get_db()
                conn.execute(
                    "INSERT INTO activity_log (action, detail, created_at) VALUES (%s, %s, %s)",
                    (label, request.path, time.strftime("%Y-%m-%d %H:%M:%S")),
                )
                conn.commit()
                conn.close()
    except Exception:
        pass
    return response


@app.route("/")
@app.route("/home")
def home():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الرئيسية", page="home")

@app.route("/students")
def students_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الطلاب", page="students")

@app.route("/teachers")
def teachers_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="المعلمون", page="teachers")

@app.route("/schedule")
def schedule_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الجدول", page="schedule")

@app.route("/grades")
def grades_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الدرجات", page="grades")

@app.route("/attendance")
def attendance_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الحضور", page="attendance")

@app.route("/reports")
def reports_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="التقارير", page="reports")

@app.route("/profile")
def profile_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الملف الشخصي", page="profile")

@app.route("/settings")
def settings_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="الإعدادات", page="settings")

@app.route("/sections/<int:sid>")
def custom_section_page(sid):
    if not require_auth():
        return redirect(url_for("login_page"))
    conn = get_db()
    row = conn.execute("SELECT * FROM custom_sections WHERE id = %s", (sid,)).fetchone()
    conn.close()
    if not row:
        return redirect(url_for("home"))
    try:
        fields = json.loads(row["fields_json"] or "[]")
    except Exception:
        fields = []
    section = {"id": row["id"], "name": row["name"], "icon": row["icon"], "fields": fields}
    return render_page("index.html", title=section["name"], page="custom_section", section=section)

@app.route("/activity")
def activity_page():
    if not require_auth():
        return redirect(url_for("login_page"))
    return render_page("index.html", title="سجل النشاط", page="activity")

@app.route("/login")
def login_page():
    return render_page("login.html")

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json() or {}
    if auth_login(data.get("password", "")):
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "كلمة المرور غير صحيحة"}), 401

@app.route("/api/logout", methods=["POST"])
def api_logout():
    auth_logout()
    return jsonify({"success": True})

@app.route("/api/settings", methods=["GET"])
def api_settings_get():
    if not require_auth():
        return unauthorized()
    return jsonify({"success": True, "settings": load_settings()})

@app.route("/api/activity", methods=["GET"])
def api_activity():
    if not require_auth():
        return unauthorized()
    conn = get_db()
    rows = conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT 200").fetchall()
    conn.close()
    return jsonify({"success": True, "logs": [dict(r) for r in rows]})

@app.route("/api/settings", methods=["POST"])
def api_settings_save():
    if not require_auth():
        return unauthorized()
    data = request.get_json() or {}
    allowed = ["site_name", "brand_sub", "admin_name", "admin_email", "admin_avatar",
               "primary_color", "primary_dark", "accent_color"]
    conn = get_db()
    if data.get("reset_theme"):
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            ("theme_customized", "0"),
        )
    else:
        for k in allowed:
            if k in data and data[k] is not None:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                    (k, str(data[k]).strip()),
                )
        if any(k in data for k in ("primary_color", "primary_dark", "accent_color")):
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                ("theme_customized", "1"),
            )
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route("/api/profile/password", methods=["POST"])
def api_profile_password():
    if not require_auth():
        return unauthorized()
    data = request.get_json() or {}
    old_pass = data.get("old_password", "")
    new_pass = data.get("new_password", "")
    if not new_pass or len(new_pass) < 4:
        return jsonify({"success": False, "error": "كلمة المرور الجديدة قصيرة جدًا (4 أحرف على الأقل)"}), 400
    if not auth_change_password(old_pass, new_pass):
        return jsonify({"success": False, "error": "كلمة المرور الحالية غير صحيحة"}), 400
    return jsonify({"success": True})

@app.route("/api/sections", methods=["GET"])
def api_sections_list():
    if not require_auth():
        return unauthorized()
    return jsonify({"success": True, "sections": load_custom_sections()})

@app.route("/api/sections", methods=["POST"])
def api_sections_create():
    if not require_auth():
        return unauthorized()
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    icon = (data.get("icon") or "bi-collection").strip()
    raw_fields = data.get("fields") or []
    fields = []
    for i, f in enumerate(raw_fields):
        if not isinstance(f, dict):
            continue
        label = (f.get("label") or "").strip()
        ftype = f.get("type") or "text"
        if ftype not in ("text", "number", "date"):
            ftype = "text"
        if label:
            fields.append({"label": label, "key": "f" + str(i), "type": ftype})
    if not name or not fields:
        return jsonify({"success": False, "error": "الاسم وحقل واحد على الأقل مطلوبان"}), 400
    conn = get_db()
    row = conn.execute(
        "INSERT INTO custom_sections (name, icon, fields_json) VALUES (%s, %s, %s) RETURNING id",
        (name, icon, json.dumps(fields, ensure_ascii=False)),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()
    return jsonify({"success": True, "id": new_id})

@app.route("/api/sections/<int:sid>", methods=["DELETE"])
def api_sections_delete(sid):
    if not require_auth():
        return unauthorized()
    conn = get_db()
    conn.execute("DELETE FROM custom_records WHERE section_id = %s", (sid,))
    conn.execute("DELETE FROM custom_sections WHERE id = %s", (sid,))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route("/api/sections/<int:sid>/records", methods=["GET"])
def api_records_list(sid):
    if not require_auth():
        return unauthorized()
    conn = get_db()
    rows = conn.execute("SELECT * FROM custom_records WHERE section_id = %s ORDER BY id DESC", (sid,)).fetchall()
    conn.close()
    records = []
    for r in rows:
        try:
            d = json.loads(r["data_json"] or "{}")
        except Exception:
            d = {}
        records.append({"id": r["id"], "data": d, "created_at": r["created_at"]})
    return jsonify({"success": True, "records": records})

@app.route("/api/sections/<int:sid>/records", methods=["POST"])
def api_records_add(sid):
    if not require_auth():
        return unauthorized()
    data = request.get_json() or {}
    rec = data.get("data") or {}
    if not isinstance(rec, dict):
        rec = {}
    conn = get_db()
    row = conn.execute(
        "INSERT INTO custom_records (section_id, data_json) VALUES (%s, %s) RETURNING id",
        (sid, json.dumps(rec, ensure_ascii=False)),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()
    return jsonify({"success": True, "id": new_id})

@app.route("/api/sections/<int:sid>/records/<int:rid>", methods=["DELETE"])
def api_records_delete(sid, rid):
    if not require_auth():
        return unauthorized()
    conn = get_db()
    conn.execute("DELETE FROM custom_records WHERE id = %s AND section_id = %s", (rid, sid))
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route("/api/sections/<int:sid>/records/<int:rid>", methods=["PUT"])
def api_records_update(sid, rid):
    if not require_auth():
        return unauthorized()
    data = request.get_json() or {}
    rec = data.get("data") or {}
    if not isinstance(rec, dict):
        rec = {}
    conn = get_db()
    conn.execute(
        "UPDATE custom_records SET data_json = %s WHERE id = %s AND section_id = %s",
        (json.dumps(rec, ensure_ascii=False), rid, sid),
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True})

@app.route("/api/stats")
def api_stats():
    if not require_auth():
        return unauthorized()

    conn = get_db()
    cur = conn.cursor()

    students_count = cur.execute("SELECT COUNT(*) AS c FROM students").fetchone()["c"]
    teachers_count = cur.execute("SELECT COUNT(*) AS c FROM teachers").fetchone()["c"]
    classes_count = cur.execute("SELECT COUNT(*) AS c FROM classes").fetchone()["c"]
    grades_count = cur.execute("SELECT COUNT(*) AS c FROM grades").fetchone()["c"]

    today = time.strftime("%Y-%m-%d")
    present_today = cur.execute(
        "SELECT COUNT(*) AS c FROM attendance WHERE date = %s AND status = 'present'",
        (today,)
    ).fetchone()["c"]
    absent_today = cur.execute(
        "SELECT COUNT(*) AS c FROM attendance WHERE date = %s AND status = 'absent'",
        (today,)
    ).fetchone()["c"]

    grade_rows = cur.execute("SELECT grade, COUNT(*) AS cnt FROM students GROUP BY grade").fetchall()
    by_grade = [{"grade": r["grade"], "count": r["cnt"]} for r in grade_rows]

    attendance_days = cur.execute("SELECT COUNT(DISTINCT date) AS c FROM attendance").fetchone()["c"]
    year_now = time.strftime("%Y")

    conn.close()

    return jsonify({
        "success": True,
        "students": students_count,
        "teachers": teachers_count,
        "classes": classes_count,
        "grades": grades_count,
        "present_today": present_today,
        "absent_today": absent_today,
        "by_grade": by_grade,
        "attendance_days": attendance_days,
        "year": year_now,
    })


@app.route("/api/students", methods=["GET"])
def api_students_list():
    if not require_auth():
        return unauthorized()

    search = request.args.get("q", "").strip()
    grade_filter = request.args.get("grade", "").strip()

    conn = get_db()
    query = "SELECT * FROM students WHERE 1=1"
    params = []

    if search:
        query += " AND (name LIKE %s OR guardian_phone LIKE %s)"
        params.extend([f"%{search}%", f"%{search}%"])
    if grade_filter:
        query += " AND grade = %s"
        params.append(grade_filter)

    query += " ORDER BY grade, name"
    rows = conn.execute(query, params).fetchall()
    conn.close()

    return jsonify({"success": True, "students": [dict(r) for r in rows]})


@app.route("/api/students", methods=["POST"])
def api_students_add():
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    grade = (data.get("grade") or "").strip()

    if not name or not grade:
        return jsonify({"success": False, "error": "الاسم والصف مطلوبان"}), 400

    conn = get_db()
    row = conn.execute(
        "INSERT INTO students (name, grade, birth_date, guardian_phone, address) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (name, grade, data.get("birth_date", ""), data.get("guardian_phone", ""), data.get("address", "")),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()

    return jsonify({"success": True, "id": new_id})


@app.route("/api/students/<int:sid>", methods=["PUT"])
def api_students_update(sid):
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    grade = (data.get("grade") or "").strip()

    if not name or not grade:
        return jsonify({"success": False, "error": "الاسم والصف مطلوبان"}), 400

    conn = get_db()
    conn.execute(
        "UPDATE students SET name=%s, grade=%s, birth_date=%s, guardian_phone=%s, address=%s WHERE id=%s",
        (name, grade, data.get("birth_date", ""), data.get("guardian_phone", ""), data.get("address", ""), sid),
    )
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/students/<int:sid>", methods=["DELETE"])
def api_students_delete(sid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    conn.execute("DELETE FROM students WHERE id=%s", (sid,))
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/teachers", methods=["GET"])
def api_teachers_list():
    if not require_auth():
        return unauthorized()

    conn = get_db()
    rows = conn.execute("SELECT * FROM teachers ORDER BY name").fetchall()
    conn.close()

    return jsonify({"success": True, "teachers": [dict(r) for r in rows]})


@app.route("/api/teachers", methods=["POST"])
def api_teachers_add():
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    subject = (data.get("subject") or "").strip()

    if not name or not subject:
        return jsonify({"success": False, "error": "الاسم والمادة مطلوبان"}), 400

    conn = get_db()
    row = conn.execute(
        "INSERT INTO teachers (name, subject, phone, email, hire_date) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (name, subject, data.get("phone", ""), data.get("email", ""), data.get("hire_date", "")),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()

    return jsonify({"success": True, "id": new_id})


@app.route("/api/teachers/<int:tid>", methods=["PUT"])
def api_teachers_update(tid):
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    subject = (data.get("subject") or "").strip()

    if not name or not subject:
        return jsonify({"success": False, "error": "الاسم والمادة مطلوبان"}), 400

    conn = get_db()
    conn.execute(
        "UPDATE teachers SET name=%s, subject=%s, phone=%s, email=%s, hire_date=%s WHERE id=%s",
        (name, subject, data.get("phone", ""), data.get("email", ""), data.get("hire_date", ""), tid),
    )
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/teachers/<int:tid>", methods=["DELETE"])
def api_teachers_delete(tid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    conn.execute("DELETE FROM teachers WHERE id=%s", (tid,))
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/schedule", methods=["GET"])
def api_schedule_list():
    if not require_auth():
        return unauthorized()

    grade = request.args.get("grade", "").strip()

    conn = get_db()
    if grade:
        rows = conn.execute("""
            SELECT c.*, t.name as teacher_name
            FROM classes c
            LEFT JOIN teachers t ON c.teacher_id = t.id
            WHERE c.grade = %s
            ORDER BY c.day, c.period
        """, (grade,)).fetchall()
    else:
        rows = conn.execute("""
            SELECT c.*, t.name as teacher_name
            FROM classes c
            LEFT JOIN teachers t ON c.teacher_id = t.id
            ORDER BY c.grade, c.day, c.period
        """).fetchall()

    conn.close()
    return jsonify({"success": True, "classes": [dict(r) for r in rows]})


@app.route("/api/schedule", methods=["POST"])
def api_schedule_add():
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    grade = (data.get("grade") or "").strip()
    day = (data.get("day") or "").strip()
    subject = (data.get("subject") or "").strip()

    if not grade or not day or not subject:
        return jsonify({"success": False, "error": "الصف واليوم والمادة مطلوبة"}), 400

    try:
        period = int(data.get("period", 1))
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "رقم الحصة غير صحيح"}), 400

    teacher_id = data.get("teacher_id")
    if teacher_id in ("", None):
        teacher_id = None
    else:
        try:
            teacher_id = int(teacher_id)
        except (ValueError, TypeError):
            teacher_id = None

    conn = get_db()
    row = conn.execute(
        "INSERT INTO classes (grade, day, period, subject, teacher_id) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        (grade, day, period, subject, teacher_id),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()

    return jsonify({"success": True, "id": new_id})


@app.route("/api/schedule/<int:cid>", methods=["DELETE"])
def api_schedule_delete(cid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    conn.execute("DELETE FROM classes WHERE id=%s", (cid,))
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/grades", methods=["GET"])
def api_grades_list():
    if not require_auth():
        return unauthorized()

    student_id = request.args.get("student_id", "").strip()
    subject = request.args.get("subject", "").strip()

    conn = get_db()
    query = """
        SELECT g.*, s.name as student_name, s.grade as student_grade
        FROM grades g
        JOIN students s ON g.student_id = s.id
        WHERE 1=1
    """
    params = []

    if student_id:
        query += " AND g.student_id = %s"
        params.append(student_id)
    if subject:
        query += " AND g.subject = %s"
        params.append(subject)

    query += " ORDER BY g.exam_date DESC, g.id DESC"
    rows = conn.execute(query, params).fetchall()
    conn.close()

    return jsonify({"success": True, "grades": [dict(r) for r in rows]})


@app.route("/api/grades", methods=["POST"])
def api_grades_add():
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    try:
        student_id = int(data.get("student_id"))
        score = float(data.get("score"))
        max_score = float(data.get("max_score", 100))
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "بيانات غير صحيحة"}), 400

    subject = (data.get("subject") or "").strip()
    if not subject:
        return jsonify({"success": False, "error": "المادة مطلوبة"}), 400

    conn = get_db()
    row = conn.execute(
        "INSERT INTO grades (student_id, subject, score, max_score, exam_date, notes) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (student_id, subject, score, max_score, data.get("exam_date", ""), data.get("notes", "")),
    ).fetchone()
    conn.commit()
    new_id = row["id"]
    conn.close()

    return jsonify({"success": True, "id": new_id})


@app.route("/api/grades/<int:gid>", methods=["DELETE"])
def api_grades_delete(gid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    conn.execute("DELETE FROM grades WHERE id=%s", (gid,))
    conn.commit()
    conn.close()

    return jsonify({"success": True})


@app.route("/api/attendance", methods=["GET"])
def api_attendance_list():
    if not require_auth():
        return unauthorized()

    date = request.args.get("date", "").strip()
    grade = request.args.get("grade", "").strip()

    conn = get_db()
    query = """
        SELECT a.*, s.name as student_name, s.grade as student_grade
        FROM attendance a
        JOIN students s ON a.student_id = s.id
        WHERE 1=1
    """
    params = []

    if date:
        query += " AND a.date = %s"
        params.append(date)
    if grade:
        query += " AND s.grade = %s"
        params.append(grade)

    query += " ORDER BY a.date DESC, s.name"
    rows = conn.execute(query, params).fetchall()
    conn.close()

    return jsonify({"success": True, "attendance": [dict(r) for r in rows]})


@app.route("/api/attendance", methods=["POST"])
def api_attendance_add():
    if not require_auth():
        return unauthorized()

    data = request.get_json() or {}
    try:
        student_id = int(data.get("student_id"))
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "الطالب غير صحيح"}), 400

    date = (data.get("date") or "").strip()
    status = (data.get("status") or "").strip()

    if not date or status not in ("present", "absent", "late"):
        return jsonify({"success": False, "error": "البيانات غير صحيحة"}), 400

    conn = get_db()
    existing = conn.execute(
        "SELECT id FROM attendance WHERE student_id=%s AND date=%s",
        (student_id, date)
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE attendance SET status=%s, notes=%s WHERE id=%s",
            (status, data.get("notes", ""), existing["id"])
        )
    else:
        conn.execute(
            "INSERT INTO attendance (student_id, date, status, notes) VALUES (%s, %s, %s, %s)",
            (student_id, date, status, data.get("notes", ""))
        )

    conn.commit()
    conn.close()
    return jsonify({"success": True})


@app.route("/api/report/student/<int:sid>")
def api_report_student(sid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    student = conn.execute("SELECT * FROM students WHERE id=%s", (sid,)).fetchone()
    if not student:
        conn.close()
        return jsonify({"success": False, "error": "الطالب غير موجود"}), 404

    grades = conn.execute(
        "SELECT subject, score, max_score, exam_date FROM grades WHERE student_id=%s ORDER BY exam_date DESC",
        (sid,)
    ).fetchall()

    attendance = conn.execute(
        "SELECT status, COUNT(*) as cnt FROM attendance WHERE student_id=%s GROUP BY status",
        (sid,)
    ).fetchall()

    conn.close()

    grades_list = [dict(g) for g in grades]
    total_score = sum(g["score"] for g in grades_list)
    total_max = sum(g["max_score"] for g in grades_list)
    average = round((total_score / total_max * 100) if total_max > 0 else 0, 1)

    attendance_dict = {a["status"]: a["cnt"] for a in attendance}

    return jsonify({
        "success": True,
        "student": dict(student),
        "grades": grades_list,
        "attendance": attendance_dict,
        "average": average,
        "total_grades": len(grades_list),
    })


@app.route("/api/export/<string:kind>")
def api_export(kind):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    output = io.StringIO()
    writer = csv.writer(output)

    if kind == "students":
        writer.writerow(["ID", "الاسم", "الصف", "تاريخ الميلاد", "هاتف ولي الأمر", "العنوان"])
        rows = conn.execute("SELECT * FROM students ORDER BY grade, name").fetchall()
        for r in rows:
            writer.writerow([r["id"], r["name"], r["grade"], r["birth_date"], r["guardian_phone"], r["address"]])

    elif kind == "teachers":
        writer.writerow(["ID", "الاسم", "المادة", "الهاتف", "البريد", "تاريخ التعيين"])
        rows = conn.execute("SELECT * FROM teachers ORDER BY name").fetchall()
        for r in rows:
            writer.writerow([r["id"], r["name"], r["subject"], r["phone"], r["email"], r["hire_date"]])

    elif kind == "grades":
        writer.writerow(["ID", "الطالب", "الصف", "المادة", "الدرجة", "من", "التاريخ", "ملاحظات"])
        rows = conn.execute("""
            SELECT g.*, s.name as sname, s.grade as sgrade
            FROM grades g JOIN students s ON g.student_id = s.id
            ORDER BY s.grade, s.name
        """).fetchall()
        for r in rows:
            writer.writerow([r["id"], r["sname"], r["sgrade"], r["subject"], r["score"], r["max_score"], r["exam_date"], r["notes"]])

    elif kind == "attendance":
        writer.writerow(["ID", "الطالب", "الصف", "التاريخ", "الحالة", "ملاحظات"])
        rows = conn.execute("""
            SELECT a.*, s.name as sname, s.grade as sgrade
            FROM attendance a JOIN students s ON a.student_id = s.id
            ORDER BY a.date DESC
        """).fetchall()
        for r in rows:
            writer.writerow([r["id"], r["sname"], r["sgrade"], r["date"], r["status"], r["notes"]])
    else:
        conn.close()
        return jsonify({"success": False, "error": "نوع التصدير غير معروف"}), 400

    conn.close()

    csv_bytes = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    csv_bytes.seek(0)

    return send_file(
        csv_bytes,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"{kind}_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    )


@app.route("/api/export/section/<int:sid>")
def api_export_section(sid):
    if not require_auth():
        return unauthorized()

    conn = get_db()
    section = conn.execute("SELECT * FROM custom_sections WHERE id = %s", (sid,)).fetchone()
    if not section:
        conn.close()
        return jsonify({"success": False, "error": "القسم غير موجود"}), 404

    try:
        fields = json.loads(section["fields_json"] or "[]")
    except Exception:
        fields = []

    records = conn.execute(
        "SELECT * FROM custom_records WHERE section_id = %s ORDER BY id DESC", (sid,)
    ).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([f["label"] for f in fields])
    for r in records:
        try:
            d = json.loads(r["data_json"] or "{}")
        except Exception:
            d = {}
        writer.writerow([d.get(f["key"], "") for f in fields])

    csv_bytes = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    csv_bytes.seek(0)
    return send_file(
        csv_bytes,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"section_{sid}_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    )


@app.route("/api/backup/download")
def api_backup_download():
    if not require_auth():
        return unauthorized()
    # PostgreSQL: نستخدم pg_dump لو متاح
    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".dump")
        tmp.close()
        subprocess.run(
            ["pg_dump", os.environ.get("DATABASE_URL", ""), "-f", tmp.name],
            check=True,
        )
        return send_file(
            tmp.name,
            as_attachment=True,
            download_name=f"school_backup_{time.strftime('%Y%m%d_%H%M%S')}.dump"
        )
    except Exception as e:
        return jsonify({"success": False, "error": f"تعذر إنشاء النسخة: {e}"}), 500


@app.route("/api/backup/restore", methods=["POST"])
def api_backup_restore():
    if not require_auth():
        return unauthorized()
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "لا يوجد ملف مرفوع"}), 400
    data = f.read()
    if not data or len(data) < 100:
        return jsonify({"success": False, "error": "الملف فارغ أو غير صالح"}), 400

    # PostgreSQL: نستخدم psql لاستعادة ملف .dump
    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".dump")
        tmp.write(data)
        tmp.close()
        subprocess.run(
            ["psql", os.environ.get("DATABASE_URL", ""), "-f", tmp.name],
            check=True,
        )
        init_db()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": f"تعذر الاستعادة: {e}"}), 500


@app.route("/api/import/students", methods=["POST"])
def api_import_students():
    if not require_auth():
        return unauthorized()
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "لا يوجد ملف مرفوع"}), 400
    raw = f.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        return jsonify({"success": False, "error": "تعذر قراءة الملف"}), 400

    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return jsonify({"success": False, "error": "الملف فارغ"}), 400

    first = [(c or "").strip().lower() for c in rows[0]]
    has_header = any(h in ("name", "الاسم", "student", "id", "الطالب") for h in first)
    start = 1 if has_header else 0

    conn = get_db()
    cur = conn.cursor()
    added = 0
    for row in rows[start:]:
        if not row or not any((c or "").strip() for c in row):
            continue
        vals = [((c or "").strip()) for c in row]
        name = vals[0] if len(vals) > 0 else ""
        grade = vals[1] if len(vals) > 1 else ""
        birth = vals[2] if len(vals) > 2 else ""
        phone = vals[3] if len(vals) > 3 else ""
        address = vals[4] if len(vals) > 4 else ""
        if not name or not grade:
            continue
        cur.execute(
            "INSERT INTO students (name, grade, birth_date, guardian_phone, address) VALUES (%s, %s, %s, %s, %s)",
            (name, grade, birth, phone, address),
        )
        added += 1
    conn.commit()
    conn.close()
    return jsonify({"success": True, "added": added})


@app.route("/api/template/<kind>")
def api_template(kind):
    if not require_auth():
        return unauthorized()
    tpl = CSV_TEMPLATES.get(kind)
    if not tpl:
        return jsonify({"success": False, "error": "نموذج غير معروف"}), 404
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(tpl["headers"])
    for r in tpl["rows"]:
        writer.writerow(r)
    data = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    data.seek(0)
    return send_file(
        data,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"template_{kind}.csv"
    )


@app.route("/api/import/teachers", methods=["POST"])
def api_import_teachers():
    if not require_auth():
        return unauthorized()
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "لا يوجد ملف مرفوع"}), 400
    rows, start = _read_csv_upload(f)
    if rows is None:
        return jsonify({"success": False, "error": "تعذر قراءة الملف"}), 400

    conn = get_db()
    cur = conn.cursor()
    added = 0
    for row in rows[start:]:
        if not row or not any((c or "").strip() for c in row):
            continue
        vals = [((c or "").strip()) for c in row]
        name = vals[0] if len(vals) > 0 else ""
        subject = vals[1] if len(vals) > 1 else ""
        phone = vals[2] if len(vals) > 2 else ""
        email = vals[3] if len(vals) > 3 else ""
        hire = vals[4] if len(vals) > 4 else ""
        if not name or not subject:
            continue
        cur.execute(
            "INSERT INTO teachers (name, subject, phone, email, hire_date) VALUES (%s, %s, %s, %s, %s)",
            (name, subject, phone, email, hire),
        )
        added += 1
    conn.commit()
    conn.close()
    return jsonify({"success": True, "added": added})


@app.route("/api/import/grades", methods=["POST"])
def api_import_grades():
    if not require_auth():
        return unauthorized()
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "لا يوجد ملف مرفوع"}), 400
    rows, start = _read_csv_upload(f)
    if rows is None:
        return jsonify({"success": False, "error": "تعذر قراءة الملف"}), 400

    conn = get_db()
    cur = conn.cursor()
    added = 0
    skipped = 0
    for row in rows[start:]:
        if not row or not any((c or "").strip() for c in row):
            continue
        vals = [((c or "").strip()) for c in row]
        student_name = vals[0] if len(vals) > 0 else ""
        subject = vals[1] if len(vals) > 1 else ""
        try:
            score = float(vals[2]) if len(vals) > 2 and vals[2] else None
        except Exception:
            score = None
        try:
            max_score = float(vals[3]) if len(vals) > 3 and vals[3] else 100
        except Exception:
            max_score = 100
        exam_date = vals[4] if len(vals) > 4 else ""
        notes = vals[5] if len(vals) > 5 else ""
        if not student_name or not subject or score is None:
            skipped += 1
            continue
        st = conn.execute("SELECT id FROM students WHERE name = %s", (student_name,)).fetchone()
        if not st:
            skipped += 1
            continue
        cur.execute(
            "INSERT INTO grades (student_id, subject, score, max_score, exam_date, notes) VALUES (%s, %s, %s, %s, %s, %s)",
            (st["id"], subject, score, max_score, exam_date, notes),
        )
        added += 1
    conn.commit()
    conn.close()
    return jsonify({"success": True, "added": added, "skipped": skipped})


@app.route("/api/import/attendance", methods=["POST"])
def api_import_attendance():
    if not require_auth():
        return unauthorized()
    f = request.files.get("file")
    if not f:
        return jsonify({"success": False, "error": "لا يوجد ملف مرفوع"}), 400
    rows, start = _read_csv_upload(f)
    if rows is None:
        return jsonify({"success": False, "error": "تعذر قراءة الملف"}), 400

    status_map = {
        "حاضر": "present", "present": "present", "p": "present",
        "غائب": "absent", "absent": "absent", "a": "absent",
        "متأخر": "late", "late": "late", "l": "late",
    }
    conn = get_db()
    cur = conn.cursor()
    added = 0
    skipped = 0
    for row in rows[start:]:
        if not row or not any((c or "").strip() for c in row):
            continue
        vals = [((c or "").strip()) for c in row]
        student_name = vals[0] if len(vals) > 0 else ""
        date = vals[1] if len(vals) > 1 else ""
        raw_status = vals[2].lower() if len(vals) > 2 else ""
        notes = vals[3] if len(vals) > 3 else ""
        status = status_map.get(raw_status)
        if not student_name or not date or not status:
            skipped += 1
            continue
        st = conn.execute("SELECT id FROM students WHERE name = %s", (student_name,)).fetchone()
        if not st:
            skipped += 1
            continue
        existing = conn.execute(
            "SELECT id FROM attendance WHERE student_id = %s AND date = %s", (st["id"], date)
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE attendance SET status = %s, notes = %s WHERE id = %s",
                (status, notes, existing["id"]),
            )
        else:
            cur.execute(
                "INSERT INTO attendance (student_id, date, status, notes) VALUES (%s, %s, %s, %s)",
                (st["id"], date, status, notes),
            )
        added += 1
    conn.commit()
    conn.close()
    return jsonify({"success": True, "added": added, "skipped": skipped})


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)
    #attempts = 3
#    Hh = 1
#    while attempts > 0:
#        try:
#            user_pass = input("Enter Password: ")
#            if auth_login(user_pass):
#                print("\nConnected. Open http://127.0.0.1:5000\n")
#                app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)
# SFR_044
#                	
#                
#                break
#            else:
#                attempts -= 1
#                print(f"Wrong password. {attempts} attempts left.")
#        except KeyboardInterrupt:
#            print("\nExiting.")
#            break

#    if attempts == 0:
#        print("Exiting.")