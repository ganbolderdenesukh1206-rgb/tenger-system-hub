"""Tenger Travel — энгийн самбар.

Ажиллуулах:  py app.py   ->   http://127.0.0.1:5000
"""
import json
import os
import re
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import requests
import uuid

from flask import (
    Flask,
    abort,
    flash,
    get_flashed_messages,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)

BASE_DIR = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Нууц тохиргоо унших
#   Компьютер дээр: .env файлаас.
#   Сервер платформ дээр (.env байхгүй): платформд оруулсан орчны хувьсагчаас.
# ---------------------------------------------------------------------------
def load_env(path: Path) -> dict:
    values = dict(os.environ)  # эхлээд орчны хувьсагч
    if path.exists():          # .env байвал түүний утга давамгайлна
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def get_config():
    """.env-ийг удаа бүр шинээр уншина: засвар хийхэд самбарыг дахин асаах шаардлагагүй."""
    env = load_env(BASE_DIR / ".env")
    url = env.get("SUPABASE_URL", "").rstrip("/")
    key = env.get("SUPABASE_SECRET_KEY", "")
    ok = url.startswith("https://") and bool(key) and not key.startswith("[")
    return url, key, ok


def supabase_get(table: str, params: dict) -> list:
    url, key, _ = get_config()
    headers = {"apikey": key}
    if key.startswith("eyJ"):  # хуучин төрлийн service_role түлхүүр
        headers["Authorization"] = f"Bearer {key}"
    r = requests.get(
        f"{url}/rest/v1/{table}", headers=headers, params=params, timeout=10
    )
    r.raise_for_status()
    return r.json()


def supabase_write(method: str, table: str, filters: dict, values=None, select="id") -> list:
    """Мөр нэмэх (POST), засах (PATCH), устгах (DELETE). Өөрчлөгдсөн мөрүүдийг буцаана."""
    url, key, _ = get_config()
    headers = {"apikey": key, "Prefer": "return=representation"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    r = requests.request(
        method,
        f"{url}/rest/v1/{table}",
        headers=headers,
        params={**filters, "select": select},
        json=values,
        timeout=10,
    )
    r.raise_for_status()
    return r.json()


def supabase_patch(table: str, filters: dict, values: dict) -> list:
    """Постын төлөв солих (Батлах / Татгалзах)."""
    return supabase_write("PATCH", table, filters, values, select="id,title,status")


# ---------------------------------------------------------------------------
# Вэб апп
# ---------------------------------------------------------------------------
def setup_flask(flask_app: Flask, max_upload: int, cookie_name: str = "session"):
    """Самбар, сайт хоёрт ижил тохиргоо. Күүкины нэр өөр байх ёстой (нэг хаяг дээр ажиллана)."""
    env = load_env(BASE_DIR / ".env")
    # FLASK_SECRET_KEY өгөгдвөл сервер дахин асахад нэвтрэлт хадгалагдана.
    # Өгөөгүй бол санамсаргүй түлхүүр (дахин асахад бүгд дахин нэвтэрнэ).
    flask_app.secret_key = env.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
    on_server = bool(os.environ.get("PORT"))  # платформ PORT өгдөг = https сервер
    flask_app.config.update(
        SESSION_COOKIE_NAME=cookie_name,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_server,      # сервер дээр күүкиг зөвхөн https-ээр
        MAX_CONTENT_LENGTH=max_upload,
    )
    if on_server:
        # Платформын прокси дамжуулсан хэрэглэгчийн жинхэнэ IP-г таних.
        # Үүнгүй бол бүх хүн нэг IP мэт харагдаж, нэвтрэх хязгаар бүгдийг хаана.
        from werkzeug.middleware.proxy_fix import ProxyFix
        flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1)


def run_server(flask_app: Flask, default_port: int):
    """`py app.py` / `py website.py`-ээр шууд асаахад: бүх хаягаас, платформын PORT дээр."""
    port = int(os.environ.get("PORT", default_port))
    flask_app.run(host="0.0.0.0", port=port, debug=False)  # nosec B104 - сервер дээр заавал хэрэгтэй


app = Flask(__name__)
setup_flask(app, max_upload=5 * 1024 * 1024, cookie_name="tt_admin")  # оруулах файл 5 МБ-аас ихгүй

# Хүн олдохгүй үед ч хугацаа ижил байлгах хуурамч хэш
DUMMY_HASH = bcrypt.hashpw(b"dummy", bcrypt.gensalt())


def check_login(email: str, password: str) -> bool:
    rows = supabase_get(
        "users", {"select": "email,password_hash", "email": f"eq.{email}", "limit": 1}
    )
    stored = rows[0]["password_hash"].encode() if rows else DUMMY_HASH
    # bcrypt зөвхөн эхний 72 байтыг ашигладаг (Supabase-ийн crypt() ч мөн адил).
    # Урт нууц үг алдаа үүсгэхгүйн тулд 72 байтаар таслана.
    ok = bcrypt.checkpw(password.encode("utf-8")[:72], stored)
    return ok and bool(rows)


# Постын төлөвийг монголоор харуулах
STATUS = {
    "draft": ("Хүлээгдэж буй", "st-ready"),
    "ready": ("Хүлээгдэж буй", "st-ready"),
    "pending": ("Хүлээгдэж буй", "st-ready"),
    "approved": ("Батлагдсан", "st-published"),
    "rejected": ("Татгалзсан", "st-cancelled"),
    "published": ("Нийтлэгдсэн", "st-live"),
}

# Шийдвэр гараагүй (батлах/татгалзах боломжтой) төлөвүүд
PENDING = ("draft", "ready", "pending")

# Товч -> Supabase-д бичих шинэ төлөв, хэрэглэгчид харагдах мэдэгдэл
ACTIONS = {
    "approve": ("approved", "батлагдлаа"),
    "reject": ("rejected", "татгалзагдлаа"),
}


BOOKING_STATUS = {
    "pending": ("Хүлээгдэж буй", "st-ready"),
    "confirmed": ("Баталгаажсан", "st-published"),
    "cancelled": ("Цуцалсан", "st-cancelled"),
}

UB_TZ = timezone(timedelta(hours=8))  # Улаанбаатарын цаг


def nice_date(value: str) -> str:
    return value[:10].replace("-", ".") if value else ""


def nice_time(value: str) -> str:
    """'2026-12-10T02:00:00+00:00' -> '2026.12.10 10:00' (Улаанбаатарын цагаар)."""
    try:
        return datetime.fromisoformat(value).astimezone(UB_TZ).strftime("%Y.%m.%d %H:%M")
    except (TypeError, ValueError):
        return value or ""


# Зүүн талын цэс: (хаяг, нэр)
MENU = [
    ("content", "Контент"),
    ("facebook", "Facebook"),
    ("chat", "Чат"),
    ("bookings", "Захиалга"),
    ("tours", "Аялал"),
    ("staff", "Ажилтан"),
]


# ---------------------------------------------------------------------------
# Аялал, Ажилтан: нэмэх / засах / устгах / хайх
#   type: text, textarea, int, date, email, tel
#   show: жагсаалтад харуулах хэлбэр (money, days, date) эсвэл None
# ---------------------------------------------------------------------------
CRUD = {
    "tours": {
        "one": "аялал",            # "аялал нэмэх", "аяллыг устгах" гэх мэт
        "one_acc": "аяллыг",
        "label_field": "name",
        "order": "start_date.asc.nullslast,name.asc",
        "search": ["name", "destination", "description"],
        "search_hint": "Нэр, чиглэл, тайлбараар хайх",
        "fields": [
            {"name": "name", "label": "Аяллын нэр", "type": "text", "required": True, "list": True},
            {"name": "destination", "label": "Чиглэл", "type": "text", "required": True, "list": True},
            {"name": "days", "label": "Хугацаа (хоног)", "type": "int", "required": True, "min": 1, "max": 365, "list": True, "show": "days"},
            {"name": "price", "label": "Үнэ (₮)", "type": "int", "required": True, "min": 0, "max": 1_000_000_000, "list": True, "show": "money"},
            {"name": "start_date", "label": "Эхлэх огноо", "type": "date", "list": True, "show": "date"},
            {"name": "seats", "label": "Суудлын тоо", "type": "int", "min": 0, "max": 100_000, "list": True},
            {"name": "description", "label": "Тайлбар", "type": "textarea"},
        ],
    },
    "staff": {
        "one": "ажилтан",
        "one_acc": "ажилтныг",
        "label_field": "full_name",
        "order": "full_name.asc",
        "search": ["full_name", "position", "phone", "email"],
        "search_hint": "Нэр, албан тушаал, утас, и-мэйлээр хайх",
        "fields": [
            {"name": "full_name", "label": "Овог нэр", "type": "text", "required": True, "list": True},
            {"name": "position", "label": "Албан тушаал", "type": "text", "required": True, "list": True},
            {"name": "phone", "label": "Утас", "type": "tel", "required": True, "list": True},
            {"name": "email", "label": "И-мэйл", "type": "email", "list": True},
        ],
    },
}


def show_value(field: dict, value):
    """Жагсаалтад утгыг ойлгомжтой хэлбэрээр харуулна."""
    if value is None or value == "":
        return None
    kind = field.get("show")
    if kind == "money":
        return f"{int(value):,}₮"
    if kind == "days":
        return f"{value} хоног"
    if kind == "date":
        return str(value)[:10].replace("-", ".")
    return value


def read_form(cfg: dict):
    """Маягтын утгыг шалгаад (values, errors) буцаана."""
    values, errors = {}, {}
    for f in cfg["fields"]:
        raw = request.form.get(f["name"], "").strip()
        if not raw:
            if f.get("required"):
                errors[f["name"]] = "Энэ талбарыг бөглөнө үү."
            values[f["name"]] = None
            continue
        if f["type"] == "int":
            try:
                num = int(raw.replace(" ", "").replace(",", ""))
            except ValueError:
                errors[f["name"]] = "Зөвхөн тоо оруулна уу."
                values[f["name"]] = raw
                continue
            if "min" in f and num < f["min"]:
                errors[f["name"]] = f"{f['min']}-ээс багагүй тоо оруулна уу."
            elif "max" in f and num > f["max"]:
                errors[f["name"]] = f"{f['max']:,}-аас ихгүй тоо оруулна уу."
            values[f["name"]] = num
        elif f["type"] == "date":
            try:
                datetime.strptime(raw, "%Y-%m-%d")
                values[f["name"]] = raw
            except ValueError:
                errors[f["name"]] = "Огноог зөв оруулна уу."
                values[f["name"]] = raw
        elif f["type"] == "email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", raw):
            errors[f["name"]] = "И-мэйл хаяг буруу байна."
            values[f["name"]] = raw
        else:
            values[f["name"]] = raw[:2000]
    return values, errors


def search_filter(cfg: dict, q: str):
    """Хайлтын үгийг Supabase-ийн шүүлтүүр болгоно (тусгай тэмдэгтүүдийг цэвэрлэнэ)."""
    q = re.sub(r'[,()"\\*%:]', " ", q).strip()[:100]
    if not q:
        return None
    return "(" + ",".join(f'{col}.ilike."*{q}*"' for col in cfg["search"]) + ")"


# ---------------------------------------------------------------------------
# Дизайн — Tenger Travel брэнд бүк v1
#   Өнгө: Neutral #F5FAFF (60%) · Primary #0840AE (30%)
#         Secondary #3AB4EE (7%) · Accent #F99B31 (3%)
#   Фонт: Montserrat (гарчиг) · Inter (үндсэн бичвэр)
#   Лого: зөвхөн өгөгдсөн SVG, цайвар дэвсгэр дээр, өөрчлөхгүй
# ---------------------------------------------------------------------------
PAGE = """<!doctype html>
<html lang="mn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ 'Нэвтрэх' if page == 'login' else title }} · Самбар</title>
<link rel="icon" href="{{ url_for('static', filename='tenger-travel-icon-color.svg') }}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@600;700&family=Inter:wght@400;500&display=swap&subset=cyrillic,cyrillic-ext" rel="stylesheet">
<style>
  :root{
    --neutral:#F5FAFF; --primary:#0840AE; --secondary:#3AB4EE; --accent:#F99B31;
    --white:#FFFFFF; --line:#D3E2F5; --muted:#4A5D82;
    --heading:'Montserrat',system-ui,sans-serif; --body:'Inter',system-ui,sans-serif;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--neutral);color:var(--primary);font-family:var(--body);font-size:15px;line-height:1.55}
  h1,h2,.btn,.brand-line{font-family:var(--heading)}
  a{color:var(--primary)}
  :focus-visible{outline:3px solid var(--secondary);outline-offset:2px}

  /* ---------- Нэвтрэх ---------- */
  .login{min-height:100vh;display:grid;grid-template-columns:1fr 1fr}
  .promo{background:var(--primary);color:var(--white);padding:64px;display:flex;flex-direction:column;justify-content:space-between}
  .promo .eyebrow{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--secondary);margin:0 0 16px}
  .promo h2{font-size:clamp(30px,3.4vw,46px);line-height:1.15;margin:0;font-weight:700;max-width:12ch}
  .traits{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}
  .traits div{border-top:8px solid var(--white);padding-top:12px;font-family:var(--heading);font-weight:700;font-size:18px}
  .traits div:nth-child(1){border-color:var(--secondary)}
  .traits div:nth-child(2){border-color:var(--accent)}
  .side{display:flex;align-items:center;justify-content:center;padding:48px 24px}
  .card{width:100%;max-width:400px;background:var(--white);border:1px solid var(--line);border-radius:16px;padding:40px}
  .card .logo{display:block;height:64px;width:auto;margin:0 0 32px}
  .card h1{font-size:26px;font-weight:700;margin:0 0 6px}
  .card .lead{color:var(--muted);margin:0 0 24px}
  label{display:block;font-weight:500;font-size:14px;margin:16px 0 6px}
  input{width:100%;padding:12px 14px;border:1.5px solid var(--line);border-radius:10px;font:inherit;color:var(--primary);background:var(--white)}
  input:focus{border-color:var(--secondary);outline:none;box-shadow:0 0 0 3px rgba(58,180,238,.25)}
  .btn{display:block;width:100%;margin-top:28px;padding:13px;border:0;border-radius:10px;background:var(--primary);color:var(--white);font-size:16px;font-weight:600;cursor:pointer}
  .btn:hover{background:#06358F}
  .err{background:#FFF4E6;border-left:4px solid var(--accent);color:#7A3E00;padding:10px 14px;border-radius:8px;font-size:14px;margin-bottom:8px}

  /* ---------- Самбар: зүүн цэс ---------- */
  .app{display:grid;grid-template-columns:248px 1fr;min-height:100vh}
  .sidebar{background:var(--white);border-right:1px solid var(--line);padding:24px 16px;display:flex;flex-direction:column;position:sticky;top:0;height:100vh}
  .sidebar .logo{height:48px;width:auto;display:block;margin:0 8px 36px}
  .nav{display:flex;flex-direction:column;gap:4px}
  .nav a{display:flex;align-items:center;gap:12px;padding:11px 14px;border-radius:10px;text-decoration:none;font-family:var(--heading);font-weight:600;font-size:15px;color:var(--muted)}
  .nav a svg{width:20px;height:20px;flex:none}
  .nav a:hover{background:var(--neutral);color:var(--primary)}
  .nav a.active{background:var(--primary);color:var(--white)}
  .nav a .soon-dot{margin-left:auto;font-family:var(--body);font-weight:500;font-size:11px;padding:1px 8px;border-radius:999px;background:#E4F4FD;color:var(--primary)}
  .nav a.active .soon-dot{background:var(--secondary);color:var(--white)}
  .me{margin-top:auto;padding:16px 8px 0;border-top:1px solid var(--line);font-size:13px;color:var(--muted)}
  .me span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .me form{margin:0}
  .out{display:inline-block;margin-top:10px;background:var(--white);color:var(--primary);cursor:pointer;font-family:var(--heading);font-weight:600;text-decoration:none;border:1.5px solid var(--primary);border-radius:999px;padding:6px 16px;font-size:14px}
  .out:hover{background:var(--primary);color:var(--white)}
  main{width:100%;max-width:1040px;padding:40px 40px 64px}

  /* ---------- Захиалгын хүснэгт ---------- */
  .table-wrap{background:var(--white);border:1px solid var(--line);border-radius:14px;overflow-x:auto}
  table{width:100%;border-collapse:collapse;font-size:14px}
  th{font-family:var(--heading);font-weight:600;font-size:13px;text-align:left;background:var(--neutral);color:var(--primary);padding:12px 16px;border-bottom:1px solid var(--line);white-space:nowrap}
  td{padding:14px 16px;border-bottom:1px solid var(--line);color:#1A2B4F;vertical-align:top}
  tr:last-child td{border-bottom:0}
  td.nowrap{white-space:nowrap}
  td .sub{display:block;color:var(--muted);font-size:13px}
  .dash{color:#9AAACB}
  .st-cancelled{background:#EEF2F8;color:var(--muted)}
  .st-sent{background:var(--secondary);color:#062A5E}

  /* ---------- Батлах / Татгалзах ---------- */
  .post-head{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:8px 16px}
  .actions{display:flex;gap:8px;flex:none}
  .actions form{margin:0}
  .act{font-family:var(--heading);font-weight:600;font-size:14px;padding:8px 16px;border-radius:999px;cursor:pointer;border:1.5px solid var(--primary)}
  .act-ok{background:var(--primary);color:var(--white)}
  .act-ok:hover{background:#06358F}
  .act-no{background:var(--white);color:var(--primary)}
  .act-no:hover{background:#EEF2F8}
  .note{background:#E9F6FD;border-left:4px solid var(--secondary);color:var(--primary);padding:10px 14px;border-radius:8px;font-size:14px;margin-bottom:16px}
  .post.decided{border-left-color:var(--line)}

  /* ---------- Төлөвлөгөө оруулах ---------- */
  .title-right{display:flex;align-items:center;gap:16px}
  .upload{margin:0}
  .upload input[type=file]{position:absolute;width:1px;height:1px;opacity:0;overflow:hidden}
  .upload label{cursor:pointer;display:inline-block}
  .upload input[type=file]:focus-visible + label{outline:3px solid var(--secondary);outline-offset:2px}
  .cid{margin-left:auto;font-size:12px;color:#7D8DB0;font-variant-numeric:tabular-nums}
  .visual{margin-top:12px;padding:8px 14px;background:var(--neutral);border-radius:10px;font-size:14px;color:#1A2B4F}
  .visual summary{cursor:pointer;font-family:var(--heading);font-weight:600;font-size:13px;color:var(--primary)}
  .visual div{white-space:pre-wrap;margin-top:6px}
  .import-sum{background:var(--white);border:1px solid var(--line);border-radius:14px;padding:20px 24px;margin-bottom:16px}
  .import-sum .file{margin:0 0 10px}
  .import-sum ul{margin:0;padding-left:20px}
  .import-sum li{margin:4px 0}
  .import-sum li.ok{color:var(--primary)}
  .import-sum li.skip{color:var(--muted)}
  .import-sum li.bad{color:#B42318}
  .import-sum details{margin-top:10px;font-size:14px}
  .import-sum summary{cursor:pointer;color:var(--primary);font-weight:500}
  .probs{color:#B42318}
  .ids{color:var(--muted);margin:6px 0 0}
  .confirm.ask{border-top-color:var(--primary);max-width:none;margin-bottom:16px}
  .confirm.ask h2{font-size:22px;margin:0 0 8px}
  .empty p{margin:16px 0 0}

  /* ---------- Аялал, Ажилтан ---------- */
  .btn-sm{font-family:var(--heading);font-weight:600;font-size:14px;text-decoration:none;background:var(--primary);color:var(--white);padding:10px 18px;border-radius:999px;white-space:nowrap}
  .btn-sm:hover{background:#06358F}
  .search{display:flex;gap:8px;align-items:center;margin-bottom:16px}
  .search input{flex:1;max-width:440px}
  .clear{font-size:14px}
  .found{margin:0 0 10px;font-size:14px}
  th.right,td.right{text-align:right}
  .link{font-family:var(--heading);font-weight:600;font-size:13px;text-decoration:none;padding:4px 8px;border-radius:6px}
  .link:hover{background:var(--neutral)}
  .link-del{color:#B42318}
  .link-del:hover{background:#FDECEA}
  a.act{display:inline-block;text-decoration:none}
  .act-danger{background:#B42318;border-color:#B42318;color:var(--white)}
  .act-danger:hover{background:#8F1C13}
  .crumb{margin:0 0 8px;font-size:14px}
  .crumb a{text-decoration:none}
  .form-card{background:var(--white);border:1px solid var(--line);border-radius:14px;padding:8px 28px 28px;display:grid;grid-template-columns:1fr 1fr;gap:0 20px;max-width:760px}
  .field.wide{grid-column:1/-1}
  .field-err{display:block;color:#B42318;font-size:13px;margin-top:4px}
  input[aria-invalid="true"]{border-color:#B42318}
  textarea{width:100%;padding:12px 14px;border:1.5px solid var(--line);border-radius:10px;font:inherit;color:var(--primary);resize:vertical}
  textarea:focus{border-color:var(--secondary);outline:none;box-shadow:0 0 0 3px rgba(58,180,238,.25)}
  .req{color:#B42318}
  .form-actions{grid-column:1/-1;display:flex;gap:10px;align-items:center;margin-top:24px}
  .form-actions form{margin:0}
  .confirm{background:var(--white);border:1px solid var(--line);border-top:6px solid #B42318;border-radius:14px;padding:28px;max-width:560px}
  .confirm h1{font-size:24px;margin:0 0 10px}
  .confirm p{margin:0;color:#1A2B4F}
  @media (max-width:820px){ .form-card{grid-template-columns:1fr;padding:8px 18px 20px} .search{flex-wrap:wrap} }

  /* ---------- Удахгүй ---------- */
  .soon{background:var(--white);border:1px solid var(--line);border-radius:16px;padding:64px 32px;text-align:center}
  .soon .badge{display:inline-block;font-family:var(--heading);font-weight:700;font-size:13px;letter-spacing:.08em;text-transform:uppercase;background:var(--accent);color:#3A1F00;padding:6px 14px;border-radius:999px;margin-bottom:18px}
  .soon h2{font-size:28px;margin:0 0 10px}
  .soon p{color:var(--muted);margin:0 auto;max-width:42ch}
  .title{display:flex;align-items:baseline;justify-content:space-between;gap:12px;margin-bottom:24px}
  .title h1{font-size:30px;font-weight:700;margin:0}
  .count{color:var(--muted)}
  .post{background:var(--white);border:1px solid var(--line);border-left:6px solid var(--primary);border-radius:14px;padding:20px 24px;margin-bottom:14px}
  .post h2{font-size:18px;font-weight:700;margin:0 0 8px}
  .meta{display:flex;flex-wrap:wrap;align-items:center;gap:10px;font-size:13px;color:var(--muted);margin-bottom:10px}
  .tag{font-weight:500;padding:2px 10px;border-radius:999px;font-size:12px}
  .st-draft{background:#E4F4FD;color:var(--primary)}
  .st-ready{background:var(--accent);color:#3A1F00}
  .st-published{background:var(--primary);color:var(--white)}
  .st-live{background:#14532D;color:#FFFFFF}  /* «Нийтлэгдсэн»: хар ногоон */
  .post p{margin:0;color:#1A2B4F;white-space:pre-wrap}
  .slides{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px;margin-top:12px}
  .slide{background:var(--neutral);border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:13px;color:#1A2B4F}
  .slide b{display:block;font-family:var(--heading);font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);margin-bottom:4px}
  .slide img{display:block;width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;margin-bottom:6px;background:var(--white)}
  .slide a{font-weight:500}
  .fb-link{font-weight:600}
  .kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:16px}
  .kpi{background:var(--white);border:1px solid var(--line);border-radius:14px;padding:16px 20px;display:flex;flex-direction:column;gap:4px}
  .kpi-label{font-size:13px;color:var(--muted)}
  .kpi-value{font-family:var(--heading);font-weight:700;font-size:28px;line-height:1.15;color:var(--primary)}
  .kpi-value.up{color:#15803D}
  .kpi-value.down{color:#B91C1C}
  .kpi-note{font-size:12px;color:#7D8DB0}
  .card-box{background:var(--white);border:1px solid var(--line);border-radius:14px;padding:18px 22px;margin-bottom:16px}
  .card-box h2{font-size:16px;margin:0 0 12px}
  .card-box .table-wrap{border:0;border-radius:0;margin:0 -22px -18px}
  .sub-h{font-family:var(--body);font-weight:400;font-size:13px;color:var(--muted);margin-left:6px}
  .fchart{position:relative}
  .fchart svg{display:block;width:100%;height:auto;overflow:visible}
  .fchart .grid{stroke:#E3EBF6;stroke-width:1}
  .fchart .ax{font-size:11px;fill:#7D8DB0;font-variant-numeric:tabular-nums}
  .fchart .area{fill:var(--primary);fill-opacity:.1;stroke:none}
  .fchart .line{fill:none;stroke:var(--primary);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
  .fchart .end,.fchart .hover-dot{fill:var(--primary);stroke:var(--white);stroke-width:2}
  .fchart .cross{stroke:#9AAACB;stroke-width:1}
  .fchart .hit{fill:transparent;cursor:crosshair;outline:none}
  .fchart .hit:focus-visible{stroke:var(--secondary);stroke-width:2}
  .ftip{position:absolute;pointer-events:none;background:var(--white);border:1px solid var(--line);border-radius:8px;padding:6px 10px;box-shadow:0 4px 14px rgba(8,64,174,.12);white-space:nowrap}
  .ftip strong{display:block;font-size:14px;color:#0B1F4A}
  .ftip span{font-size:12px;color:var(--muted)}
  .tview{margin-top:10px;font-size:13px}
  .tview summary{cursor:pointer;color:var(--primary);font-weight:500}
  .tview table{margin-top:8px;max-width:320px}
  th.r,td.r{text-align:right;font-variant-numeric:tabular-nums}
  td.msg-cell{min-width:220px}
  @media (max-width:900px){.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .st-alert{background:#B91C1C;color:#FFFFFF}  /* «Ажилтан хэрэгтэй»: улаан */
  .chat-wrap{display:grid;grid-template-columns:300px 1fr;gap:16px;align-items:start}
  .conv-list{background:var(--white);border:1px solid var(--line);border-radius:14px;overflow:auto;max-height:72vh}
  .conv{display:block;padding:12px 16px;border-bottom:1px solid var(--line);color:#1A2B4F;text-decoration:none}
  .conv:last-child{border-bottom:0}
  .conv:hover{background:var(--neutral)}
  .conv.on{background:#E4F4FD;box-shadow:inset 4px 0 0 var(--primary)}
  .conv-top{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .conv-top strong{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .conv-top .tag{font-size:11px;padding:1px 8px;flex:none}
  .conv-last{display:block;font-size:13px;color:var(--muted);margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .conv-time{display:block;font-size:11px;color:#7D8DB0;margin-top:2px}
  .thread{background:var(--white);border:1px solid var(--line);border-radius:14px;display:flex;flex-direction:column;max-height:72vh}
  .thread-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 20px;border-bottom:1px solid var(--line)}
  .thread-head h2{font-size:16px;margin:0 0 4px}
  .thread-head .why{font-size:13px;color:var(--muted);margin-left:8px}
  .thread-head form{margin:0}
  .msgs{flex:1;overflow:auto;padding:16px 20px;display:flex;flex-direction:column;gap:10px;min-height:240px}
  .msg{max-width:75%;display:flex;flex-direction:column}
  .msg .who{font-size:11px;color:var(--muted);margin-bottom:2px}
  .msg .bubble{padding:9px 13px;border-radius:12px;white-space:pre-wrap;font-size:14px;line-height:1.45}
  .msg.role-user{align-self:flex-start}
  .msg.role-user .bubble{background:var(--neutral);border:1px solid var(--line);color:#1A2B4F}
  .msg.role-bot,.msg.role-staff{align-self:flex-end;align-items:flex-end}
  .msg.role-bot .bubble{background:#E4F4FD;color:#0B2E6B}
  .msg.role-staff .bubble{background:var(--primary);color:var(--white)}
  .reply{display:flex;gap:10px;align-items:flex-end;padding:12px 16px;border-top:1px solid var(--line)}
  .reply textarea{flex:1;resize:vertical;font:inherit;padding:10px 12px;border:1px solid var(--line);border-radius:10px;min-height:48px}
  .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
  @media (max-width:900px){.chat-wrap{grid-template-columns:1fr}.conv-list{max-height:none}}
  .empty{background:var(--white);border:1px dashed var(--line);border-radius:14px;padding:32px;text-align:center;color:var(--muted)}

  @media (max-width:820px){
    .login{grid-template-columns:1fr}
    .promo{padding:36px 24px;gap:28px}
    .traits div{font-size:15px}
    .app{grid-template-columns:1fr}
    .sidebar{position:static;height:auto;border-right:0;border-bottom:1px solid var(--line);padding:16px}
    .sidebar .logo{height:40px;margin:0 0 16px}
    .nav{flex-direction:row;overflow-x:auto}
    .nav a{white-space:nowrap}
    .me{margin-top:12px;padding-top:12px;display:flex;align-items:center;justify-content:space-between;gap:12px}
    .out{margin-top:0}
    main{padding:28px 16px 48px}
  }
</style></head><body>
{% if page == 'login' %}
  <div class="login">
    <section class="promo">
      <div>
        <p class="eyebrow">Ажлын самбар</p>
        <h2>Аялал чинь эндээс эхэлнэ.</h2>
      </div>
      <div class="traits"><div>Найдвартай</div><div>Нөхөрсөг</div><div>Хялбар</div></div>
    </section>
    <section class="side">
      <div class="card">
        <img class="logo" src="{{ url_for('static', filename='tenger-travel-full-color.svg') }}" alt="Тэнгэр Травел">
        <h1>Тавтай морил!</h1>
        <p class="lead">Самбарт орохын тулд и-мэйл, нууц үгээ оруулаарай.</p>
        {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
        <form method="post">
          <label for="email">И-мэйл</label>
          <input id="email" name="email" type="email" required autofocus autocomplete="username" value="{{ email or '' }}">
          <label for="password">Нууц үг</label>
          <input id="password" name="password" type="password" required autocomplete="current-password">
          <button class="btn" type="submit">Нэвтрэх</button>
        </form>
      </div>
    </section>
  </div>
{% else %}
<div class="app">
  <aside class="sidebar">
    <img class="logo" src="{{ url_for('static', filename='tenger-travel-full-color.svg') }}" alt="Тэнгэр Травел">
    <nav class="nav" aria-label="Үндсэн цэс">
      {% for key, name in menu %}
        <a href="{{ url_for(key) }}" class="{{ 'active' if page == key }}" {% if page == key %}aria-current="page"{% endif %}>
          {{ icons[key]|safe }}<span>{{ name }}</span>
        </a>
      {% endfor %}
    </nav>
    <div class="me"><span>{{ user }}</span>
      <form method="post" action="{{ url_for('logout') }}"><input type="hidden" name="csrf" value="{{ session.get('csrf', '') }}"><button class="out" type="submit">Гарах</button></form>
    </div>
  </aside>
  <main>
  {% if page == 'content' and mode == 'import' %}
    <p class="crumb"><a href="{{ url_for('content') }}">← Контент</a></p>
    <div class="title"><h1>Төлөвлөгөө оруулах</h1></div>
    <div class="import-sum">
      <p class="file">📄 <strong>{{ plan.filename }}</strong> · нийт {{ plan.total }} мөр</p>
      <ul>
        <li class="ok"><strong>{{ plan.new|length }}</strong> шинэ пост нэмэгдэнэ</li>
        {% if plan.existing %}<li class="skip"><strong>{{ plan.existing|length }}</strong> пост аль хэдийн байгаа тул алгасна (ижил дугаартай)</li>{% endif %}
        {% if plan.problems %}<li class="bad"><strong>{{ plan.problems|length }}</strong> мөр алдаатай тул орохгүй</li>{% endif %}
      </ul>
      {% if plan.problems %}
        <details><summary>Алдаатай мөрүүдийг харах</summary>
          <ul class="probs">{% for p in plan.problems %}<li>{{ p }}</li>{% endfor %}</ul>
        </details>
      {% endif %}
      {% if plan.existing %}
        <details><summary>Алгасах дугааруудыг харах</summary>
          <p class="ids">{{ plan.existing|join(', ') }}</p>
        </details>
      {% endif %}
    </div>
    {% if plan.new %}
      <div class="confirm ask">
        <h2>{{ plan.new|length }} постыг Контент цэсэнд нэмэх үү?</h2>
        {% if 'status' in plan.columns %}<p>Бүгд <strong>«Хүлээгдэж буй»</strong> төлөвтэй орно. Дараа нь нэг бүрчлэн батлах эсвэл татгалзах боломжтой.</p>{% endif %}
        <div class="form-actions">
          <form method="post" action="{{ url_for('import_confirm') }}">
            <input type="hidden" name="csrf" value="{{ csrf }}">
            <input type="hidden" name="token" value="{{ token }}">
            <button class="act act-ok" type="submit">Тийм, {{ plan.new|length }} пост оруулах</button>
          </form>
          <a class="act act-no" href="{{ url_for('content') }}">Болих</a>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          {% set c = plan.columns %}
          <thead><tr><th>Дугаар</th>{% if 'publish_date' in c %}<th>Огноо</th>{% endif %}{% if 'platform' in c %}<th>Платформ</th>{% endif %}{% if 'format' in c %}<th>Хэлбэр</th>{% endif %}<th>Сэдэв</th>{% if 'view_link' in c %}<th>Линк</th>{% endif %}</tr></thead>
          <tbody>
          {% for r in plan.new %}
            <tr>
              <td class="nowrap">{{ r.content_id }}</td>
              {% if 'publish_date' in c %}<td class="nowrap">{{ nice_date(r.publish_date) if r.publish_date else '—' }}</td>{% endif %}
              {% if 'platform' in c %}<td>{{ r.platform or '—' }}</td>{% endif %}
              {% if 'format' in c %}<td>{{ r.format or '—' }}</td>{% endif %}
              <td><strong>{{ r.title }}</strong></td>
              {% if 'view_link' in c %}<td>{{ r.view_link or '—' }}</td>{% endif %}
            </tr>
          {% endfor %}
          </tbody>
        </table>
      </div>
    {% else %}
      <div class="empty">Шинээр нэмэх пост алга байна. Энэ файлын постууд бүгд аль хэдийн Контент цэсэнд байна.
        <p><a class="act act-no" href="{{ url_for('content') }}">Контент руу буцах</a></p></div>
    {% endif %}

  {% elif page == 'content' %}
    <div class="title">
      <h1>Ноорог постууд</h1>
      <div class="title-right">
        {% if drafts %}<span class="count">Нийт {{ drafts|length }}</span>{% endif %}
        <form method="post" action="{{ url_for('import_preview') }}" enctype="multipart/form-data" class="upload">
          <input type="hidden" name="csrf" value="{{ csrf }}">
          <input id="plan-file" type="file" name="plan" accept=".xlsx" required onchange="this.form.submit()">
          <label for="plan-file" class="btn-sm">⬆ Төлөвлөгөө оруулах</label>
          <noscript><button class="act act-ok" type="submit">Шалгах</button></noscript>
        </form>
      </div>
    </div>
    {% for kind, msg in messages %}
      <div class="{{ 'err' if kind == 'error' else 'note' }}" role="status">{{ msg }}</div>
    {% endfor %}
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    {% for d in drafts %}
      {% set st = status.get(d.status, (d.status, 'st-draft')) %}
      {% set multi = d.slides|length > 1 %}
      {% set link = safe_link(d.view_link) if not multi else None %}
      <article class="post {{ 'decided' if has_status and d.status not in pending else '' }}">
        <div class="post-head">
          <h2>{{ d.title }}</h2>
          {% if has_status and d.pending_ids %}
          <div class="actions">
            {% for action, label, cls in [('approve', 'Батлах', 'act-ok'), ('reject', 'Татгалзах', 'act-no')] %}
            <form method="post" action="{{ url_for('decide', draft_id=d.pending_ids[0], action=action) }}">
              <input type="hidden" name="csrf" value="{{ csrf }}">
              {% for sid in d.pending_ids[1:] %}<input type="hidden" name="ids" value="{{ sid }}">{% endfor %}
              <button class="act {{ cls }}" type="submit">{{ label }}</button>
            </form>
            {% endfor %}
          </div>
          {% endif %}
        </div>
        <div class="meta">
          {% if d.status %}<span class="tag {{ st[1] }}">{{ st[0] }}</span>{% endif %}
          {% if d.platform %}<span>{{ d.platform }}</span>{% endif %}
          {% if d.format %}<span>· {{ d.format }}</span>{% endif %}
          {% if d.publish_date %}<span>· Нийтлэх: <strong>{{ nice_date(d.publish_date) }}</strong></span>
          {% elif d.created_at and not d.published_at %}<span>· {{ nice_date(d.created_at) }}</span>{% endif %}
          {% if d.published_at %}<span>· Нийтэлсэн: <strong>{{ nice_time(d.published_at) }}</strong></span>{% endif %}
          {% if multi %}<span>· {{ d.slides|length }} слайд</span>{% endif %}
          {% if d.fb_link %}<span>· <a class="fb-link" href="{{ d.fb_link }}" target="_blank" rel="noopener noreferrer">Facebook-т харах ↗</a></span>{% endif %}
          {% if link %}<span>· <a href="{{ link }}" target="_blank" rel="noopener noreferrer">Үзэх ↗</a></span>{% endif %}
          {% if d.content_id %}<span class="cid">{{ d.content_id }}</span>{% endif %}
        </div>
        {% if d.body %}<p>{{ d.body }}</p>{% endif %}
        {% if d.visual_concept %}<details class="visual"><summary>Зургийн санаа</summary><div>{{ d.visual_concept }}</div></details>{% endif %}
        {% if multi %}
        <div class="slides">
          {% for sl in d.slides %}
            {% set sl_link = safe_link(sl.view_link) %}
            <div class="slide">
              <b>{{ loop.index }}-р слайд</b>
              {% if sl_link and image_re.search(sl_link) %}<img src="{{ sl_link }}" alt="{{ loop.index }}-р слайд" loading="lazy">{% endif %}
              {% if sl.title and (loop.first == false) and sl.title != d.title %}<div>{{ sl.title }}</div>{% endif %}
              {% if sl_link %}<a href="{{ sl_link }}" target="_blank" rel="noopener noreferrer">Үзэх ↗</a>{% endif %}
            </div>
          {% endfor %}
        </div>
        {% endif %}
      </article>
    {% else %}
      {% if not error %}<div class="empty">Одоогоор ноорог пост алга байна.</div>{% endif %}
    {% endfor %}

  {% elif page == 'bookings' %}
    <div class="title">
      <h1>Захиалгууд</h1>
      {% if bookings %}<span class="count">Нийт {{ bookings|length }}</span>{% endif %}
    </div>
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    {% if bookings %}
      <div class="table-wrap">
        <table>
          <thead><tr>
            <th>Захиалагч</th><th>Холбоо барих</th><th>Үйлчилгээ</th><th>Цаг</th><th>Төлөв</th><th>Тэмдэглэл</th>
          </tr></thead>
          <tbody>
          {% for b in bookings %}
            {% set st = booking_status.get(b.status, (b.status, 'st-draft')) %}
            <tr>
              <td><strong>{{ b.customer_name }}</strong></td>
              <td class="nowrap">{{ b.phone }}{% if b.email %}<span class="sub">{{ b.email }}</span>{% endif %}</td>
              <td>{{ b.service }}</td>
              <td class="nowrap">{{ nice_time(b.booking_time) }}</td>
              <td><span class="tag {{ st[1] }}">{{ st[0] }}</span></td>
              <td>{% if b.note %}{{ b.note }}{% else %}<span class="dash">—</span>{% endif %}</td>
            </tr>
          {% endfor %}
          </tbody>
        </table>
      </div>
    {% elif not error %}
      <div class="empty">Одоогоор захиалга алга байна.</div>
    {% endif %}

  {% elif mode == 'list' %}
    <div class="title">
      <h1>{{ title }}</h1>
      <a class="btn-sm" href="{{ url_for('crud_new', table=page) }}">+ Шинэ {{ cfg.one }} нэмэх</a>
    </div>
    {% for kind, msg in messages %}
      <div class="{{ 'err' if kind == 'error' else 'note' }}" role="status">{{ msg }}</div>
    {% endfor %}
    <form class="search" method="get" action="{{ url_for(page) }}" role="search">
      <input type="search" name="q" value="{{ q }}" placeholder="{{ cfg.search_hint }}" aria-label="{{ cfg.search_hint }}">
      <button class="act act-ok" type="submit">Хайх</button>
      {% if q %}<a class="clear" href="{{ url_for(page) }}">Цэвэрлэх</a>{% endif %}
    </form>
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    {% if rows %}
      <p class="count found">{% if q %}«{{ q }}» гэж хайхад {{ rows|length }} илэрц олдлоо{% else %}Нийт {{ rows|length }}{% endif %}</p>
      <div class="table-wrap">
        <table>
          <thead><tr>
            {% for f in cfg.fields if f.list %}<th>{{ f.label }}</th>{% endfor %}
            <th class="right">Үйлдэл</th>
          </tr></thead>
          <tbody>
          {% for r in rows %}
            <tr>
              {% for f in cfg.fields if f.list %}
                {% set v = show_value(f, r[f.name]) %}
                <td class="{{ 'nowrap' if f.show else '' }}">
                  {% if v is none %}<span class="dash">—</span>
                  {% elif loop.first %}<strong>{{ v }}</strong>
                  {% else %}{{ v }}{% endif %}
                </td>
              {% endfor %}
              <td class="right nowrap">
                <a class="link" href="{{ url_for('crud_edit', table=page, row_id=r.id) }}">Засах</a>
                <a class="link link-del" href="{{ url_for('crud_delete', table=page, row_id=r.id) }}">Устгах</a>
              </td>
            </tr>
          {% endfor %}
          </tbody>
        </table>
      </div>
    {% elif not error %}
      <div class="empty">
        {% if q %}«{{ q }}» гэж хайхад юу ч олдсонгүй. Өөр үгээр хайгаад үзээрэй.
        {% else %}Одоогоор {{ cfg.one }} алга байна. «Шинэ {{ cfg.one }} нэмэх» товч дээр дарж эхлээрэй.{% endif %}
      </div>
    {% endif %}

  {% elif mode == 'form' %}
    <p class="crumb"><a href="{{ url_for(page) }}">← {{ title }}</a></p>
    <div class="title"><h1>{{ 'Шинэ ' ~ cfg.one ~ ' нэмэх' if not row_id else cfg.one_acc|capitalize ~ ' засах' }}</h1></div>
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    <form class="form-card" method="post" novalidate>
      <input type="hidden" name="csrf" value="{{ csrf }}">
      {% for f in cfg.fields %}
        {% set v = values.get(f.name) %}
        <div class="field {{ 'wide' if f.type == 'textarea' else '' }}">
          <label for="f-{{ f.name }}">{{ f.label }}{% if f.required %} <span class="req" aria-hidden="true">*</span>{% endif %}</label>
          {% if f.type == 'textarea' %}
            <textarea id="f-{{ f.name }}" name="{{ f.name }}" rows="4">{{ v if v is not none else '' }}</textarea>
          {% else %}
            <input id="f-{{ f.name }}" name="{{ f.name }}"
              type="{{ {'int': 'number', 'date': 'date', 'email': 'email', 'tel': 'tel'}.get(f.type, 'text') }}"
              {% if f.min is defined %}min="{{ f.min }}"{% endif %}
              {% if f.max is defined %}max="{{ f.max }}"{% endif %}
              {% if f.required %}required{% endif %}
              value="{{ v if v is not none else '' }}"
              {% if errors.get(f.name) %}aria-invalid="true"{% endif %}>
          {% endif %}
          {% if errors.get(f.name) %}<span class="field-err">{{ errors[f.name] }}</span>{% endif %}
        </div>
      {% endfor %}
      <div class="form-actions">
        <button class="act act-ok" type="submit">Хадгалах</button>
        <a class="act act-no" href="{{ url_for(page) }}">Болих</a>
      </div>
    </form>

  {% elif mode == 'confirm' %}
    <p class="crumb"><a href="{{ url_for(page) }}">← {{ title }}</a></p>
    <div class="confirm">
      <h1>{{ cfg.one_acc|capitalize }} устгах уу?</h1>
      <p>Та <strong>«{{ label }}»</strong> {{ cfg.one_acc }} устгах гэж байна. Устгасны дараа буцааж сэргээх боломжгүй.</p>
      <div class="form-actions">
        <form method="post">
          <input type="hidden" name="csrf" value="{{ csrf }}">
          <button class="act act-danger" type="submit">Тийм, устгах</button>
        </form>
        <a class="act act-no" href="{{ url_for(page) }}" autofocus>Үгүй, болих</a>
      </div>
    </div>

  {% elif page == 'facebook' %}
    <div class="title">
      <h1>Facebook</h1>
      {% if fb and fb.updated %}<span class="count">Сүүлд шинэчилсэн: {{ fb.updated }}</span>{% endif %}
    </div>
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    {% if fb %}
    <div class="kpis">
      <div class="kpi">
        <span class="kpi-label">Дагагч</span>
        <strong class="kpi-value">{{ num(fb.followers) if fb.followers is not none else '—' }}</strong>
      </div>
      <div class="kpi">
        <span class="kpi-label">7 хоногийн өсөлт</span>
        {% if fb.growth is not none %}
          <strong class="kpi-value {{ 'up' if fb.growth > 0 else ('down' if fb.growth < 0 else '') }}">{{ '+' if fb.growth > 0 else ('−' if fb.growth < 0 else '') }}{{ num(fb.growth|abs) }}</strong>
          <span class="kpi-note">{{ fb.growth_from }}-аас хойш</span>
        {% else %}
          <strong class="kpi-value">—</strong>
          <span class="kpi-note">Дор хаяж 2 өдрийн мэдээлэл хэрэгтэй</span>
        {% endif %}
      </div>
      <div class="kpi">
        <span class="kpi-label">Нийт reaction</span>
        <strong class="kpi-value">{{ num(fb.reactions) }}</strong>
        <span class="kpi-note">{{ fb.posts|length }} пост</span>
      </div>
      <div class="kpi">
        <span class="kpi-label">Нийт comment</span>
        <strong class="kpi-value">{{ num(fb.comments) }}</strong>
        <span class="kpi-note">{{ fb.posts|length }} пост</span>
      </div>
    </div>

    <section class="card-box">
      <h2>Дагагчийн өсөлт</h2>
      {% if fb.chart %}
        {% set c = fb.chart %}
        <div class="fchart" id="fchart">
          <svg viewBox="0 0 {{ c.w }} {{ c.h }}" role="img" aria-label="Дагагчийн тоо өдрөөр: {{ fb.series[0].label }}-аас {{ fb.series[-1].label }} хүртэл {{ num(fb.series[0].v) }}-аас {{ num(fb.series[-1].v) }}">
            {% for t in c.yticks %}
              <line class="grid" x1="{{ c.left }}" x2="{{ c.right }}" y1="{{ t.y }}" y2="{{ t.y }}"/>
              <text class="ax" x="{{ c.left - 10 }}" y="{{ t.y + 4 }}" text-anchor="end">{{ t.label }}</text>
            {% endfor %}
            {% for q in c.xlabels %}<text class="ax" x="{{ q.x }}" y="{{ c.h - 6 }}" text-anchor="middle">{{ q.label[5:] }}</text>{% endfor %}
            <polygon class="area" points="{{ c.area }}"/>
            <polyline class="line" points="{{ c.line }}"/>
            {% set last = c.pts[-1] %}
            <circle class="end" cx="{{ last.x }}" cy="{{ last.y }}" r="4.5"/>
            <line class="cross" id="fcross" x1="0" x2="0" y1="{{ c.yticks[-1].y }}" y2="{{ c.base }}" visibility="hidden"/>
            <circle class="hover-dot" id="fdot" r="4.5" visibility="hidden"/>
            <rect class="hit" x="{{ c.left }}" y="0" width="{{ c.right - c.left }}" height="{{ c.base }}" tabindex="0" aria-label="Графикийн утгыг харах"/>
          </svg>
          <div class="ftip" id="ftip" hidden><strong></strong><span></span></div>
        </div>
        <script id="fdata" type="application/json">{{ c.pts|tojson }}</script>
        <details class="tview"><summary>Хүснэгтээр харах</summary>
          <table><thead><tr><th>Огноо</th><th class="r">Дагагч</th></tr></thead><tbody>
          {% for p in fb.series|reverse %}<tr><td>{{ p.label }}</td><td class="r">{{ num(p.v) }}</td></tr>{% endfor %}
          </tbody></table>
        </details>
      {% else %}
        <div class="empty">График зурахад дор хаяж 2 өдрийн мэдээлэл хэрэгтэй.{% if fb.followers is not none %} Одоогоор {{ num(fb.followers) }} дагагчтай.{% endif %}</div>
      {% endif %}
    </section>

    <section class="card-box">
      <h2>Постууд <span class="sub-h">reaction + comment + share-ээр эрэмбэлсэн</span></h2>
      {% if fb.posts %}
      <div class="table-wrap">
        <table>
          <thead><tr><th>Пост</th><th>Нийтэлсэн</th><th class="r">Reaction</th><th class="r">Comment</th><th class="r">Share</th><th class="r">Нийт</th><th></th></tr></thead>
          <tbody>
          {% for r in fb.posts %}
            <tr>
              <td class="msg-cell">{{ (r.message or '(текстгүй пост)')|truncate(90) }}</td>
              <td class="nowrap">{{ nice_time(r.created_time) if r.created_time else '—' }}</td>
              <td class="r">{{ num(r.reactions) }}</td>
              <td class="r">{{ num(r.comments) }}</td>
              <td class="r">{{ num(r.shares) }}</td>
              <td class="r"><strong>{{ num(r.total) }}</strong></td>
              <td class="nowrap">{% if r.link %}<a href="{{ r.link }}" target="_blank" rel="noopener noreferrer">Facebook-т харах ↗</a>{% endif %}</td>
            </tr>
          {% endfor %}
          </tbody>
        </table>
      </div>
      {% else %}
        <div class="empty">Одоогоор постын статистик алга байна.</div>
      {% endif %}
    </section>
    <script>
    (function () {
      var box = document.getElementById('fchart'); if (!box) return;
      var pts = JSON.parse(document.getElementById('fdata').textContent);
      var svg = box.querySelector('svg'), hit = box.querySelector('.hit');
      var cross = document.getElementById('fcross'), dot = document.getElementById('fdot'), tip = document.getElementById('ftip');
      function show(i) {
        var p = pts[i];
        cross.setAttribute('x1', p.x); cross.setAttribute('x2', p.x); cross.setAttribute('visibility', 'visible');
        dot.setAttribute('cx', p.x); dot.setAttribute('cy', p.y); dot.setAttribute('visibility', 'visible');
        tip.querySelector('strong').textContent = p.v.toLocaleString('en-US') + ' дагагч';
        tip.querySelector('span').textContent = p.label;
        var r = svg.getBoundingClientRect(), k = r.width / svg.viewBox.baseVal.width;
        tip.hidden = false;
        var left = p.x * k - tip.offsetWidth / 2;
        tip.style.left = Math.max(0, Math.min(left, r.width - tip.offsetWidth)) + 'px';
        tip.style.top = Math.max(0, p.y * k - tip.offsetHeight - 12) + 'px';
      }
      function hide() { cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); tip.hidden = true; }
      function nearest(clientX) {
        var r = svg.getBoundingClientRect(), x = (clientX - r.left) * svg.viewBox.baseVal.width / r.width, best = 0;
        for (var i = 1; i < pts.length; i++) if (Math.abs(pts[i].x - x) < Math.abs(pts[best].x - x)) best = i;
        return best;
      }
      var cur = pts.length - 1;
      hit.addEventListener('pointermove', function (e) { cur = nearest(e.clientX); show(cur); });
      hit.addEventListener('pointerleave', hide);
      hit.addEventListener('focus', function () { show(cur); });
      hit.addEventListener('blur', hide);
      hit.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowLeft') { cur = Math.max(0, cur - 1); show(cur); e.preventDefault(); }
        if (e.key === 'ArrowRight') { cur = Math.min(pts.length - 1, cur + 1); show(cur); e.preventDefault(); }
      });
    })();
    </script>
    {% endif %}

  {% elif page == 'chat' %}
    <div class="title">
      <h1>Чат</h1>
      <div class="title-right">
        {% if open_count %}<span class="tag st-alert">{{ open_count }} хүнд ажилтан хэрэгтэй</span>{% endif %}
        <a class="btn-sm" href="{{ url_for('chat', s=current.sender_id if current else None) }}">↻ Шинэчлэх</a>
      </div>
    </div>
    {% for kind, msg in messages %}
      <div class="{{ 'err' if kind == 'error' else 'note' }}" role="status">{{ msg }}</div>
    {% endfor %}
    {% if error %}<div class="err" role="alert">{{ error }}</div>{% endif %}
    {% if convs %}
    <div class="chat-wrap">
      <nav class="conv-list" aria-label="Харилцаанууд">
        {% for c in convs %}
          <a class="conv {{ 'on' if current and c.sender_id == current.sender_id else '' }}" href="{{ url_for('chat', s=c.sender_id) }}">
            <span class="conv-top">
              <strong>{{ c.sender_id }}</strong>
              {% if c.handoff %}<span class="tag st-alert">Ажилтан хэрэгтэй</span>{% endif %}
            </span>
            <span class="conv-last">{{ c.last_text or '—' }}</span>
            <span class="conv-time">{{ nice_time(c.last_at) }}</span>
          </a>
        {% endfor %}
      </nav>
      <section class="thread">
        <header class="thread-head">
          <div>
            <h2>{{ current.sender_id }}</h2>
            {% if current.handoff %}
              <span class="tag st-alert">Ажилтан хэрэгтэй</span>
              {% if current.handoff.reason %}<span class="why">{{ current.handoff.reason }}</span>{% endif %}
            {% endif %}
          </div>
          {% if current.handoff %}
          <form method="post" action="{{ url_for('chat_resolve') }}">
            <input type="hidden" name="csrf" value="{{ csrf }}">
            <input type="hidden" name="sender_id" value="{{ current.sender_id }}">
            <button class="act act-ok" type="submit">✓ Шийдсэн</button>
          </form>
          {% endif %}
        </header>
        <div class="msgs" id="msgs">
          {% for m in current.messages %}
            <div class="msg role-{{ 'user' if m.role == 'user' else ('bot' if m.role == 'bot' else 'staff') }}">
              <span class="who">{{ role_names.get(m.role, m.role) }} · {{ nice_time(m.created_at) }}</span>
              <div class="bubble">{{ m.text }}</div>
            </div>
          {% else %}
            <div class="empty">Мессеж алга байна.</div>
          {% endfor %}
        </div>
        <form class="reply" method="post" action="{{ url_for('chat_send') }}">
          <input type="hidden" name="csrf" value="{{ csrf }}">
          <input type="hidden" name="sender_id" value="{{ current.sender_id }}">
          <label class="sr" for="reply-text">Хариу</label>
          <textarea id="reply-text" name="text" rows="3" maxlength="{{ max_reply }}" required placeholder="Хариугаа бичнэ үү…">{{ draft }}</textarea>
          <button class="act act-ok" type="submit">Илгээх</button>
        </form>
      </section>
    </div>
    <script>var m = document.getElementById('msgs'); if (m) m.scrollTop = m.scrollHeight;</script>
    {% elif not error %}
      <div class="empty">Одоогоор чат алга байна.</div>
    {% endif %}

  {% else %}
    <div class="title"><h1>{{ title }}</h1></div>
    <div class="soon">
      <span class="badge">Удахгүй</span>
      <h2>{{ title }} удахгүй нэмэгдэнэ</h2>
      <p>Энэ хэсгийг одоо бэлдэж байна. Түр хүлээгээрэй, удахгүй ашиглах боломжтой болно.</p>
    </div>
  {% endif %}
  </main>
</div>
{% endif %}
</body></html>"""

CONFIG_ERROR = (
    "Самбарын тохиргоо дутуу байна: SUPABASE_URL, SUPABASE_SECRET_KEY олдсонгүй. "
    "Компьютер дээр .env файлд, сервер дээр орчны хувьсагч (Environment) хэсэгт бичээрэй."
)


EMAIL_RE = re.compile(r"[^@\s'\"(),;<>]+@[^@\s'\"(),;<>]+\.[^@\s'\"(),;<>]+")
WRONG_LOGIN = "И-мэйл эсвэл нууц үг таарсангүй. Дахин оролдоод үзээрэй."

# Нууц үг таах оролдлогоос хамгаалах: 10 минутад 5 удаа буруу бол түр хаана
MAX_FAILS, LOCK_SECONDS = 5, 600
_failed: dict = {}  # IP хаяг -> буруу оролдлогын цагууд


def too_many_fails(ip: str) -> bool:
    now = datetime.now().timestamp()
    _failed[ip] = [t for t in _failed.get(ip, []) if now - t < LOCK_SECONDS]
    return len(_failed[ip]) >= MAX_FAILS


@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("dashboard"))
    error, email = None, ""
    if request.method == "POST":
        ip = request.remote_addr or "?"
        email = request.form.get("email", "").strip().lower()[:200]
        password = request.form.get("password", "")
        if too_many_fails(ip):
            error = "Олон удаа буруу оролдлоо. 10 минут хүлээгээд дахин оролдоорой."
        elif not get_config()[2]:
            error = CONFIG_ERROR
        elif not EMAIL_RE.fullmatch(email):
            _failed[ip].append(datetime.now().timestamp())
            error = WRONG_LOGIN
        else:
            try:
                if check_login(email, password):
                    _failed.pop(ip, None)
                    session.clear()
                    session["user"] = email
                    session["csrf"] = secrets.token_hex(16)
                    return redirect(url_for("dashboard"))
                _failed[ip].append(datetime.now().timestamp())
                error = WRONG_LOGIN
            except requests.RequestException:
                error = "Мэдээллийн сантай холбогдож чадсангүй. Түр хүлээгээд дахин оролдоорой."
    return render_template_string(PAGE, page="login", error=error, email=email)


ICONS = {
    "content": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg>',
    "facebook": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 2h-3a5 5 0 0 0-5 5v3H7v4h3v8h4v-8h3l1-4h-4V7a1 1 0 0 1 1-1h3z"/></svg>',
    "chat": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg>',
    "bookings": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="17" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/></svg>',
    "tours": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
    "staff": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18.5 20a6.5 6.5 0 0 0-3-5.5"/></svg>',
}


def render_panel(page: str, **extra):
    """Нэвтэрсэн хүнд зориулсан хуудсыг зүүн цэстэй нь хамт зурна."""
    return render_template_string(
        PAGE,
        page=page,
        title=dict(MENU)[page],
        user=session["user"],
        menu=MENU,
        icons=ICONS,
        **extra,
    )


def logged_in() -> bool:
    return bool(session.get("user"))


@app.route("/dashboard")
def dashboard():
    return redirect(url_for("content"))


SLIDE_ORDER_COLUMNS = ("slide_no", "slide_number", "slide_index", "slide", "position")
FB_ID_RE = re.compile(r"^[0-9A-Za-z_.-]{1,100}$")
IMAGE_RE = re.compile(r"\.(png|jpe?g|webp|gif)(\?.*)?$", re.I)


def fb_link(value):
    """fb_post_id -> https://facebook.com/[fb_post_id] (зөвхөн тоо, үсэг, _ . - тэмдэгттэй бол)."""
    text = str(value or "").strip()
    return f"https://facebook.com/{text}" if FB_ID_RE.match(text) else None


def slide_key(d: dict):
    for col in SLIDE_ORDER_COLUMNS:
        v = d.get(col)
        if v not in (None, ""):
            try:
                return (0, float(v), "")
            except (TypeError, ValueError):
                return (0, 0.0, str(v))
    return (1, 0.0, str(d.get("content_id") or d.get("created_at") or ""))


def group_cards(rows: list) -> list:
    """Ижил content_id-тай мөрүүдийг нэг карт болгоно (мөр бүр = нэг слайд).
    content_id хоосон мөр өөрөө нэг карт болно."""
    groups, order = {}, []
    for r in rows:
        cid = str(r.get("content_id") or "").strip()
        key = ("content", cid) if cid else ("row", r.get("id"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)

    cards = []
    for key in order:
        slides = sorted(groups[key], key=slide_key)
        first = slides[0]
        statuses = [x.get("status") for x in slides if x.get("status")]
        if statuses and all(x == statuses[0] for x in statuses):
            status = statuses[0]
        elif "published" in statuses:
            status = "published"
        elif any(x in PENDING for x in statuses):
            status = "pending"
        else:
            status = statuses[0] if statuses else None
        published = sorted((x.get("published_at") for x in slides if x.get("published_at")), reverse=True)
        fb_id = next((x.get("fb_post_id") for x in slides if x.get("fb_post_id")), None)
        cards.append({
            "id": first.get("id"),
            "title": first.get("title"),
            "platform": first.get("platform"),
            "format": first.get("format"),
            "publish_date": first.get("publish_date"),
            "created_at": first.get("created_at"),
            "content_id": first.get("content_id"),
            "body": first.get("body"),
            "visual_concept": first.get("visual_concept"),
            "view_link": first.get("view_link"),
            "status": status,
            "published_at": published[0] if published else None,
            "fb_link": fb_link(fb_id),
            "slides": slides,
            "pending_ids": [x["id"] for x in slides if x.get("status") in PENDING and x.get("id")],
        })
    return cards


def draft_sort_key(d: dict):
    """Огноотой бол огноогоор, үгүй бол дугаар, дараа нь гарчгаар эрэмбэлнэ."""
    return (
        d.get("publish_date") or "9999",
        str(d.get("content_id") or "~"),
        str(d.get("title") or ""),
    )


def safe_link(value):
    """Зөвхөн http(s) холбоосыг дарагдахуйц болгоно (javascript: гэх мэтийг хаана)."""
    text = str(value or "").strip()
    return text if re.match(r"^https?://", text, re.I) else None


def table_columns(table: str) -> set:
    """Supabase-аас хүснэгтийн одоогийн баганын нэрсийг авна."""
    url, key, _ = get_config()
    headers = {"apikey": key, "Accept": "application/openapi+json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    r = requests.get(f"{url}/rest/v1/", headers=headers, timeout=20)
    r.raise_for_status()
    return set(r.json().get("definitions", {}).get(table, {}).get("properties", {}))


@app.route("/content")
def content():
    if not logged_in():
        return redirect(url_for("login"))
    drafts, error = [], None
    try:
        # Хүснэгтэд ямар багана байгаагаас үл хамааран бүгдийг авна (бүтэц өөрчлөгдөж болно)
        rows = supabase_get("content_drafts", {"select": "*"})
        for r in rows:
            if isinstance(r.get("status"), str):
                r["status"] = r["status"].strip()  # "draft\r\n" -> "draft"
        rows.sort(key=draft_sort_key)
        drafts = group_cards(rows)
    except requests.RequestException:
        error = "Постуудыг ачаалж чадсангүй. Хуудсаа шинэчлээд дахин оролдоорой."
    return render_panel(
        "content",
        drafts=drafts,
        error=error,
        has_status=any(d["status"] for d in drafts),
        safe_link=safe_link,
        nice_time=nice_time,
        image_re=IMAGE_RE,
        status=STATUS,
        pending=PENDING,
        nice_date=nice_date,
        csrf=session.get("csrf", ""),
        messages=get_flashed_messages(with_categories=True),
    )


# ---------------------------------------------------------------------------
# Төлөвлөгөө оруулах (Excel -> Контент)
# ---------------------------------------------------------------------------
PLAN_COLUMNS = {  # бидний нэр: Excel-д байж болох баганын нэрс
    "content_id": ["content_id", "дугаар", "id", "№"],
    "publish_date": ["publish_date", "огноо", "date"],
    "platform": ["platform", "платформ"],
    "format": ["format", "хэлбэр"],
    "title": ["topic", "сэдэв"],
    "body": ["objective_key_message", "key_message", "гол санаа"],
    "visual_concept": ["visual_concept", "зургийн санаа"],
    "view_link": ["view_link", "link", "линк", "холбоос", "url"],
}
PLAN_REQUIRED = ("content_id", "title")
MAX_PLAN_ROWS = 1000
# Түр хадгалах газар: сервер хэд хэдэн хуулбараар ажилласан ч бүгд нэг хавтсыг харна.
IMPORT_DIR = Path(tempfile.gettempdir()) / "tenger_imports"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()[:2000]


def cell_date(value):
    """Excel-ийн огноог 'YYYY-MM-DD' болгоно. Хоосон бол None, буруу бол ValueError."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if hasattr(value, "isoformat") and not isinstance(value, str):
        return value.isoformat()[:10]
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(text)


def parse_plan(file_storage):
    """Excel-ийг уншаад (мөрүүд, алдаанууд, нийт мөр) буцаана."""
    import openpyxl  # зөвхөн хэрэгтэй үед ачаална

    try:
        wb = openpyxl.load_workbook(file_storage, read_only=True, data_only=True)
    except Exception:
        raise ValueError("Энэ файлыг уншиж чадсангүй. Excel (.xlsx) файл эсэхийг шалгана уу.")
    ws = wb.worksheets[0]
    rows_iter = ws.iter_rows(values_only=True)

    header = None
    for row in rows_iter:  # эхний хоосон биш мөр = баганын нэрс
        if any(v not in (None, "") for v in row):
            header = [cell_text(v).lower() for v in row]
            break
    if header is None:
        raise ValueError("Файл хоосон байна.")

    col = {}
    for ours, names in PLAN_COLUMNS.items():
        for i, h in enumerate(header):
            if h in names:
                col[ours] = i
                break
    missing = [PLAN_COLUMNS[k][0] for k in PLAN_REQUIRED if k not in col]
    if missing:
        raise ValueError(
            "Excel-д дараах багана олдсонгүй: " + ", ".join(missing)
            + ". Эхний мөрөнд баганын нэрс (content_id, publish_date, platform, format, topic, "
            "objective_key_message, visual_concept) байх ёстой."
        )

    posts, problems, seen, total = [], [], set(), 0
    for n, row in enumerate(rows_iter, start=2):
        if not any(v not in (None, "") for v in row):
            continue
        total += 1
        if total > MAX_PLAN_ROWS:
            problems.append(f"{MAX_PLAN_ROWS}-аас олон мөр байна. Үлдсэнийг оруулсангүй.")
            break

        def get(key):
            i = col.get(key)
            return row[i] if i is not None and i < len(row) else None

        cid, title = cell_text(get("content_id")), cell_text(get("title"))
        if not cid:
            problems.append(f"{n}-р мөр: дугаар (content_id) хоосон байна.")
            continue
        if not title:
            problems.append(f"{n}-р мөр ({cid}): сэдэв (topic) хоосон байна.")
            continue
        if cid in seen:
            problems.append(f"{n}-р мөр ({cid}): энэ дугаар файлд давхар бичигдсэн байна.")
            continue
        try:
            pdate = cell_date(get("publish_date"))
        except ValueError as e:
            problems.append(f"{n}-р мөр ({cid}): огноо «{e}» буруу байна. 2026-12-01 хэлбэрээр бичнэ үү.")
            continue
        seen.add(cid)
        posts.append({
            "content_id": cid,
            "publish_date": pdate,
            "platform": cell_text(get("platform")) or None,
            "format": cell_text(get("format")) or None,
            "title": title,
            "body": cell_text(get("body")),
            "visual_concept": cell_text(get("visual_concept")) or None,
            "view_link": cell_text(get("view_link")) or None,
            "status": "pending",  # «Хүлээгдэж буй» (хүснэгтэд status байвал)
        })
    wb.close()
    return posts, problems, total


def existing_ids(ids: list) -> set:
    """Supabase-д аль хэдийн байгаа дугааруудыг олно."""
    found = set()
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        quoted = ",".join('"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"' for x in chunk)
        rows = supabase_get("content_drafts", {"select": "content_id", "content_id": f"in.({quoted})"})
        found.update(r["content_id"] for r in rows)
    return found


def clean_imports():
    """30 минутаас удаан хадгалагдсан түр файлуудыг устгана."""
    now = datetime.now().timestamp()
    for p in IMPORT_DIR.glob("*.json"):
        try:
            if now - p.stat().st_mtime > 1800:
                p.unlink()
        except OSError:
            pass


def save_import(token: str, item: dict) -> None:
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    (IMPORT_DIR / f"{token}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")


def pop_import(token: str):
    """Түр файлыг уншаад устгана (нэг удаа л ашиглана). Олдохгүй бол None."""
    if not TOKEN_RE.match(token or ""):
        return None
    path = IMPORT_DIR / f"{token}.json"
    try:
        item = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
    except (OSError, ValueError):
        return None
    if datetime.now().timestamp() - item.get("time", 0) > 1800:
        return None
    return item


@app.post("/content/import")
def import_preview():
    """1-р алхам: файлыг уншаад, хэдэн пост орохыг харуулж асууна. Юу ч хадгалахгүй."""
    if not logged_in():
        return redirect(url_for("login"))
    check_csrf()
    f = request.files.get("plan")
    if not f or not f.filename:
        flash("Excel файл сонгоно уу.", "error")
        return redirect(url_for("content"))
    if not f.filename.lower().endswith(".xlsx"):
        flash("Зөвхөн Excel (.xlsx) файл оруулна уу.", "error")
        return redirect(url_for("content"))
    try:
        posts, problems, total = parse_plan(f.stream)
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("content"))
    try:
        cols = table_columns("content_drafts")
        if not {"content_id", "title"} <= cols:
            flash("Supabase-ийн content_drafts хүснэгтэд content_id, title багана байх ёстой.", "error")
            return redirect(url_for("content"))
        # Хүснэгтэд байхгүй баганыг илгээхгүй (хүснэгтийн бүтэц өөрчлөгдөж болно)
        posts = [{k: v for k, v in p.items() if k in cols} for p in posts]
        have = existing_ids([p["content_id"] for p in posts])
    except requests.RequestException:
        flash("Мэдээллийн сантай холбогдож чадсангүй. Дахин оролдоорой.", "error")
        return redirect(url_for("content"))

    plan = {
        "filename": Path(f.filename).name[:120],
        "total": total,
        "new": [p for p in posts if p["content_id"] not in have],
        "existing": [p["content_id"] for p in posts if p["content_id"] in have],
        "problems": problems,
        "columns": sorted(cols),
    }
    clean_imports()
    token = secrets.token_urlsafe(16)
    try:
        save_import(token, {"user": session["user"], "time": datetime.now().timestamp(), "plan": plan})
    except OSError:
        flash("Файлыг түр хадгалж чадсангүй. Дахин оролдоорой.", "error")
        return redirect(url_for("content"))
    return render_panel(
        "content", mode="import", plan=plan, token=token,
        csrf=session.get("csrf", ""), nice_date=nice_date,
    )


@app.post("/content/import/confirm")
def import_confirm():
    """2-р алхам: «Тийм» дарсны дараа л Supabase-д нэмнэ."""
    if not logged_in():
        return redirect(url_for("login"))
    check_csrf()
    item = pop_import(request.form.get("token", ""))
    if not item or item["user"] != session["user"]:
        flash("Оруулах хугацаа дууссан байна. Файлаа дахин сонгоно уу.", "error")
        return redirect(url_for("content"))
    posts = item["plan"]["new"]
    added = 0
    try:
        for i in range(0, len(posts), 200):
            # on_conflict + ignore-duplicates: ижил дугаартай пост байвал алгасна
            url, key, _ = get_config()
            headers = {
                "apikey": key,
                "Prefer": "resolution=ignore-duplicates,return=representation",
            }
            if key.startswith("eyJ"):
                headers["Authorization"] = f"Bearer {key}"
            r = requests.post(
                f"{url}/rest/v1/content_drafts",
                headers=headers,
                params={"on_conflict": "content_id", "select": "id"},
                json=posts[i:i + 200],
                timeout=30,
            )
            if r.status_code == 400 and "42P10" in r.text:
                # content_id дээр давхардал хориглох индекс алга: энгийнээр нэмнэ
                # (давхардлыг 1-р алхамд аль хэдийн шүүсэн)
                r = requests.post(
                    f"{url}/rest/v1/content_drafts",
                    headers={**headers, "Prefer": "return=representation"},
                    params={"select": "id"},
                    json=posts[i:i + 200],
                    timeout=30,
                )
            r.raise_for_status()
            added += len(r.json())
    except requests.RequestException as e:
        flash(http_error_text(e, "постуудыг нэмэх") + (f" ({added} пост нэмэгдсэн.)" if added else ""), "error")
        return redirect(url_for("content"))
    skipped = len(posts) - added
    has_status = bool(posts) and "status" in posts[0]
    msg = f"{added} пост" + (" «Хүлээгдэж буй» төлөвтэй" if has_status else "") + " нэмэгдлээ."
    if skipped:
        msg += f" {skipped} пост аль хэдийн байсан тул алгаслаа."
    flash(msg, "ok")
    return redirect(url_for("content"))


DECIDED = ("approved", "rejected", "published")  # шийдвэр гарсан төлөвүүд


def post_webhook(env_name: str, payload: dict):
    """.env-ийн (эсвэл серверийн) env_name хаяг руу JSON илгээнэ.
    Буцаах: True = амжилттай, False = алдаа, None = хаяг тохируулаагүй."""
    url = load_env(BASE_DIR / ".env").get(env_name, "").strip()
    if not re.match(r"^https?://", url):
        return None
    try:
        r = requests.post(url, json=payload, timeout=(5, 15))
    except requests.RequestException as e:
        dashboard.logger.warning("%s холболтын алдаа: %s", env_name, type(e).__name__)  # хаягийг бичихгүй
        return False
    if not r.ok:
        dashboard.logger.warning("%s алдаа: %s", env_name, r.status_code)
    return r.ok


def send_to_n8n(content_id: str):
    """«Батлах»: N8N_WEBHOOK_URL руу {"content_id": "..."} илгээнэ."""
    return post_webhook("N8N_WEBHOOK_URL", {"content_id": content_id})


def status_update(new_status: str) -> dict:
    """updated_at багана хүснэгтэд байвал л шинэчилнэ (бүтэц өөрчлөгдөж болно)."""
    values = {"status": new_status}
    try:
        if "updated_at" in table_columns("content_drafts"):
            values["updated_at"] = datetime.now(timezone.utc).isoformat()
    except requests.RequestException:
        pass
    return values


@app.post("/content/<draft_id>/<action>")
def decide(draft_id: str, action: str):
    """«Батлах» / «Татгалзах» товч: төлөвийг Supabase дээр солиод жагсаалт руу буцна."""
    if not logged_in():
        return redirect(url_for("login"))
    if action not in ACTIONS or not secrets.compare_digest(
        request.form.get("csrf", ""), session.get("csrf", "")
    ):
        abort(400)
    try:
        # Нэг картын бүх слайд (ижил content_id) хамт өөрчлөгдөнө
        ids = [str(uuid.UUID(x)) for x in [draft_id] + request.form.getlist("ids")[:50]]
    except ValueError:
        abort(404)

    new_status, done_word = ACTIONS[action]
    try:
        found = supabase_get("content_drafts", {"select": "*", "id": f"eq.{ids[0]}", "limit": 1})
        if not found:
            flash("Энэ пост олдсонгүй. Хуудсаа шинэчлээд үзээрэй.", "error")
            return redirect(url_for("content"))
        row = found[0]
        content_id = str(row.get("content_id") or "").strip()
        # Ижил content_id-тай БҮХ мөр (слайд) хамт өөрчлөгдөнө; content_id хоосон бол картын мөрүүд
        filters = {"content_id": f"eq.{content_id}"} if content_id else {"id": f"in.({','.join(ids)})"}
        # Шийдвэр гараагүй (Хүлээгдэж буй) мөрүүдийг л өөрчилнө
        filters["status"] = f"not.in.({','.join(DECIDED)})"
        rows = supabase_patch("content_drafts", filters, status_update(new_status))
        if not rows:
            flash("Энэ постын төлөв аль хэдийн өөрчлөгдсөн байна.", "error")
            return redirect(url_for("content"))
        msg = f"«{rows[0]['title']}» пост {done_word}" + (f" ({len(rows)} слайд)" if len(rows) > 1 else "") + "."
        if action == "approve":
            sent = send_to_n8n(content_id or row["id"])
            if sent is None:
                flash(msg + " n8n хаяг (N8N_WEBHOOK_URL) тохируулаагүй тул n8n руу илгээсэнгүй.", "error")
            elif not sent:
                flash(msg + " Гэхдээ n8n руу илгээж чадсангүй. n8n ажиллаж байгаа эсэхийг шалгаарай.", "error")
            else:
                flash(msg + " n8n руу илгээлээ.", "ok")
        else:
            flash(msg, "ok")
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code in (401, 403):
            flash("Самбарт постын төлөв өөрчлөх эрх алга байна. Supabase дээр эрх нээх хэрэгтэй.", "error")
        else:
            flash("Төлөвийг өөрчилж чадсангүй. Дахин оролдоорой.", "error")
    except requests.RequestException:
        flash("Мэдээллийн сантай холбогдож чадсангүй. Дахин оролдоорой.", "error")
    return redirect(url_for("content"))


@app.route("/bookings")
def bookings():
    if not logged_in():
        return redirect(url_for("login"))
    rows, error = [], None
    try:
        rows = supabase_get(
            "bookings",
            {
                "select": "customer_name,phone,email,service,booking_time,status,note",
                "order": "booking_time.asc",
            },
        )
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code in (401, 403):
            error = "Самбарт захиалгын хүснэгтийг унших эрх алга байна. Supabase дээр эрх нээх хэрэгтэй."
        else:
            error = "Захиалгуудыг ачаалж чадсангүй. Хуудсаа шинэчлээд дахин оролдоорой."
    except requests.RequestException:
        error = "Захиалгуудыг ачаалж чадсангүй. Хуудсаа шинэчлээд дахин оролдоорой."
    return render_panel(
        "bookings",
        bookings=rows,
        error=error,
        booking_status=BOOKING_STATUS,
        nice_time=nice_time,
    )


def _parse_time(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def num(value) -> str:
    """12345 -> '12,345'"""
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def follower_chart(points: list, width=720, height=240):
    """Дагагчийн тоог SVG-д зурах координат болгоно (өдөрт сүүлийн нэг утга)."""
    pad_l, pad_r, pad_t, pad_b = 56, 24, 16, 28
    lo, hi = min(p["v"] for p in points), max(p["v"] for p in points)
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    raw = (hi - lo) / 4
    mag = 10 ** max(0, len(str(int(raw))) - 1)
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)  # 1, 2, 5, 10, 20, 50 ... гэх мэт дугуй алхам
    lo, hi = (lo // step) * step, -(-hi // step) * step  # дугуйлсан хязгаар
    ticks = list(range(int(lo), int(hi) + 1, int(step)))
    pw, ph = width - pad_l - pad_r, height - pad_t - pad_b
    n = len(points)
    def x(i): return pad_l + (pw * i / (n - 1) if n > 1 else pw / 2)
    def y(v): return pad_t + ph * (1 - (v - lo) / (hi - lo))
    pts = [{"x": round(x(i), 1), "y": round(y(p["v"]), 1), "v": p["v"], "label": p["label"]} for i, p in enumerate(points)]
    line = " ".join(f"{q['x']},{q['y']}" for q in pts)
    base = pad_t + ph
    area = f"{pts[0]['x']},{base} {line} {pts[-1]['x']},{base}"
    every = max(1, n // 6)  # X тэнхлэгт хэт олон огноо бичихгүй
    xlabels = [q for i, q in enumerate(pts) if i % every == 0 or i == n - 1]
    if len(xlabels) > 1 and xlabels[-1]["x"] - xlabels[-2]["x"] < 60:
        xlabels.pop(-2)
    return {"w": width, "h": height, "pts": pts, "line": line, "area": area, "left": pad_l, "right": width - pad_r,
            "base": base, "yticks": [{"y": round(y(t), 1), "label": num(t)} for t in ticks], "xlabels": xlabels}


def load_fb_stats():
    pages = supabase_get("fb_page_stats", {"select": "followers_count,captured_at", "order": "captured_at.asc", "limit": "5000"})
    posts = supabase_get("fb_post_stats", {"select": "*", "order": "captured_at.desc", "limit": "5000"})

    # Дагагч: өдөр бүрийн сүүлийн утга (Улаанбаатарын цагаар)
    daily = {}
    for r in pages:
        t = _parse_time(r.get("captured_at"))
        if t is None or r.get("followers_count") is None:
            continue
        daily[t.astimezone(UB_TZ).date()] = (t, int(r["followers_count"]))
    days = sorted(daily)
    series = [{"label": d.strftime("%Y.%m.%d"), "v": daily[d][1], "t": daily[d][0]} for d in days]

    followers = series[-1]["v"] if series else None
    growth = growth_from = None
    if len(series) > 1:
        since = series[-1]["t"] - timedelta(days=7)
        older = [p for p in series if p["t"] <= since]
        start = older[-1] if older else series[0]  # 7 хоногийн мэдээлэл дутуу бол эхний өдрөөс
        growth, growth_from = followers - start["v"], start["label"]

    # Пост: пост бүрийн хамгийн сүүлд авсан мөр
    latest = {}
    for r in posts:  # captured_at буурахаар эрэмбэлэгдсэн тул эхэнд таарсан нь хамгийн сүүлийнх
        pid = str(r.get("post_id") or "")
        if pid and pid not in latest:
            latest[pid] = r
    rows = []
    for r in latest.values():
        re_, co, sh = (int(r.get(k) or 0) for k in ("reactions", "comments", "shares"))
        rows.append({**r, "reactions": re_, "comments": co, "shares": sh, "total": re_ + co + sh,
                     "link": safe_link(r.get("permalink_url")) or fb_link(r.get("post_id"))})
    rows.sort(key=lambda r: (-r["total"], -_ts(r.get("created_time") or "")))

    return {
        "followers": followers, "growth": growth, "growth_from": growth_from,
        "reactions": sum(r["reactions"] for r in rows), "comments": sum(r["comments"] for r in rows),
        "series": series, "chart": follower_chart(series) if len(series) > 1 else None,
        "posts": rows, "updated": nice_time(pages[-1]["captured_at"]) if pages else "",
    }


@app.route("/facebook")
def facebook():
    if not logged_in():
        return redirect(url_for("login"))
    stats, error = None, None
    try:
        stats = load_fb_stats()
    except requests.RequestException as e:
        error = http_error_text(e, "Facebook-ийн статистикийг ачаалах")
    return render_panel("facebook", fb=stats, error=error, num=num, nice_time=nice_time)


SENDER_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,100}$")
MAX_REPLY = 2000
ROLE_NAMES = {"user": "Хэрэглэгч", "bot": "Бот", "staff": "Ажилтан", "agent": "Ажилтан", "admin": "Ажилтан"}


def load_chats():
    """chat_messages-ийг sender_id-аар бүлэглэж, open handoff-той эсэхийг тэмдэглэнэ."""
    msgs = supabase_get("chat_messages", {"select": "id,sender_id,role,text,created_at",
                                          "order": "created_at.desc", "limit": "2000"})
    open_rows = supabase_get("handoffs", {"select": "sender_id,reason,created_at", "status": "eq.open"})
    open_by = {}
    for h in open_rows:
        open_by.setdefault(str(h.get("sender_id")), h)

    convs = {}
    for m in reversed(msgs):  # хуучнаас шинэ рүү
        sid = str(m.get("sender_id") or "")
        c = convs.setdefault(sid, {"sender_id": sid, "messages": [], "handoff": open_by.get(sid)})
        c["messages"].append(m)
    for sid, h in open_by.items():  # мессежгүй ч ажилтан хүссэн хүн
        convs.setdefault(sid, {"sender_id": sid, "messages": [], "handoff": h})
    for c in convs.values():
        last = c["messages"][-1] if c["messages"] else {}
        c["last_text"] = (last.get("text") or "")[:80]
        c["last_at"] = last.get("created_at") or (c["handoff"] or {}).get("created_at") or ""
    # Ажилтан хэрэгтэй харилцаанууд эхэнд, дараа нь хамгийн сүүлд бичсэн нь
    return sorted(convs.values(), key=lambda c: (0 if c["handoff"] else 1, -_ts(c["last_at"])))


def _ts(value: str) -> float:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return 0.0


def render_chat(selected: str = "", draft: str = "", error: str = None):
    convs = []
    try:
        convs = load_chats()
    except requests.RequestException as e:
        error = http_error_text(e, "чатуудыг ачаалах")
    current = next((c for c in convs if c["sender_id"] == selected), convs[0] if convs else None)
    return render_panel(
        "chat", convs=convs, current=current, draft=draft, error=error,
        role_names=ROLE_NAMES, nice_time=nice_time, max_reply=MAX_REPLY,
        open_count=sum(1 for c in convs if c["handoff"]),
        csrf=session.get("csrf", ""), messages=get_flashed_messages(with_categories=True),
    )


@app.route("/chat")
def chat():
    if not logged_in():
        return redirect(url_for("login"))
    return render_chat(request.args.get("s", ""))


def chat_sender() -> str:
    sid = request.form.get("sender_id", "").strip()
    if not SENDER_RE.match(sid):
        abort(400)
    return sid


@app.post("/chat/send")
def chat_send():
    """Ажилтны хариуг N8N_STAFF_WEBHOOK_URL руу {sender_id, text} болгож илгээнэ."""
    if not logged_in():
        return redirect(url_for("login"))
    check_csrf()
    sid = chat_sender()
    text = request.form.get("text", "").strip()
    if not text:
        return render_chat(sid, error="Хариу хоосон байна. Илгээх үгээ бичнэ үү.")
    if len(text) > MAX_REPLY:
        return render_chat(sid, draft=text, error=f"Хариу хэт урт байна ({MAX_REPLY} тэмдэгтээс богино бичнэ үү).")
    sent = post_webhook("N8N_STAFF_WEBHOOK_URL", {"sender_id": sid, "text": text})
    if sent is None:
        return render_chat(sid, draft=text, error="N8N_STAFF_WEBHOOK_URL тохируулаагүй тул илгээж чадсангүй. "
                                                  ".env (сервер дээр Environment variables)-д нэмнэ үү.")
    if not sent:
        return render_chat(sid, draft=text, error="Хариуг илгээж чадсангүй. n8n ажиллаж байгаа эсэхийг шалгаад дахин оролдоорой.")
    flash("Хариу илгээгдлээ.", "ok")
    return redirect(url_for("chat", s=sid))


@app.post("/chat/resolve")
def chat_resolve():
    """«Шийдсэн»: тухайн хүний open handoff-уудыг resolved болгоно."""
    if not logged_in():
        return redirect(url_for("login"))
    check_csrf()
    sid = chat_sender()
    try:
        rows = supabase_write("PATCH", "handoffs", {"sender_id": f"eq.{sid}", "status": "eq.open"},
                              {"status": "resolved"}, select="id")
        flash("Шийдсэн гэж тэмдэглэлээ." if rows else "Энэ харилцаа аль хэдийн шийдэгдсэн байна.",
              "ok" if rows else "error")
    except requests.RequestException as e:
        flash(http_error_text(e, "төлөв өөрчлөх"), "error")
    return redirect(url_for("chat", s=sid))


# ---------------------------------------------------------------------------
# Аялал, Ажилтан
# ---------------------------------------------------------------------------
def http_error_text(e: requests.RequestException, doing: str) -> str:
    resp = getattr(e, "response", None)
    if resp is not None and resp.status_code in (401, 403):
        return f"Самбарт {doing} эрх алга байна. Supabase дээр хүснэгт, эрхээ үүсгэх хэрэгтэй."
    if resp is not None and resp.status_code == 404:
        return "Энэ хүснэгт Supabase дээр олдсонгүй. SQL файлаа ажиллуулсан эсэхээ шалгана уу."
    return f"{doing.capitalize()} чадсангүй. Түр хүлээгээд дахин оролдоорой."


def check_csrf():
    if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "")):
        abort(400)


def valid_id(row_id: str) -> str:
    try:
        return str(uuid.UUID(row_id))
    except ValueError:
        abort(404)


def load_row(table: str, row_id: str):
    rows = supabase_get(table, {"select": "*", "id": f"eq.{row_id}", "limit": 1})
    if not rows:
        flash("Энэ мөр олдсонгүй. Өөр хүн устгасан байж магадгүй.", "error")
    return rows[0] if rows else None


def crud_list(table: str):
    if not logged_in():
        return redirect(url_for("login"))
    cfg = CRUD[table]
    q = request.args.get("q", "").strip()[:100]
    params = {"select": "*", "order": cfg["order"]}
    flt = search_filter(cfg, q)
    if flt:
        params["or"] = flt
    rows, error = [], None
    try:
        rows = supabase_get(table, params)
    except requests.RequestException as e:
        error = http_error_text(e, "мэдээллийг унших")
    return render_panel(
        table, mode="list", cfg=cfg, rows=rows, q=q, error=error, show_value=show_value,
        messages=get_flashed_messages(with_categories=True),
    )


app.add_url_rule("/tours", "tours", crud_list, defaults={"table": "tours"})
app.add_url_rule("/staff", "staff", crud_list, defaults={"table": "staff"})


@app.route("/<any(tours,staff):table>/new", methods=["GET", "POST"])
def crud_new(table: str):
    if not logged_in():
        return redirect(url_for("login"))
    cfg = CRUD[table]
    values, errors, error = {}, {}, None
    if request.method == "POST":
        check_csrf()
        values, errors = read_form(cfg)
        if not errors:
            try:
                rows = supabase_write("POST", table, {}, values, select=f"id,{cfg['label_field']}")
                flash(f"«{rows[0][cfg['label_field']]}» амжилттай нэмэгдлээ.", "ok")
                return redirect(url_for(table))
            except requests.RequestException as e:
                error = http_error_text(e, "шинээр нэмэх")
        else:
            error = "Улаанаар тэмдэглэсэн талбаруудыг шалгаад дахин хадгална уу."
    return render_panel(
        table, mode="form", cfg=cfg, values=values, errors=errors, error=error,
        row_id=None, csrf=session.get("csrf", ""),
    )


@app.route("/<any(tours,staff):table>/<row_id>/edit", methods=["GET", "POST"])
def crud_edit(table: str, row_id: str):
    if not logged_in():
        return redirect(url_for("login"))
    cfg = CRUD[table]
    row_id = valid_id(row_id)
    errors, error = {}, None
    if request.method == "POST":
        check_csrf()
        values, errors = read_form(cfg)
        if not errors:
            try:
                values["updated_at"] = datetime.now(timezone.utc).isoformat()
                rows = supabase_write(
                    "PATCH", table, {"id": f"eq.{row_id}"}, values,
                    select=f"id,{cfg['label_field']}",
                )
                if rows:
                    flash(f"«{rows[0][cfg['label_field']]}» амжилттай хадгалагдлаа.", "ok")
                else:
                    flash("Энэ мөр олдсонгүй. Өөр хүн устгасан байж магадгүй.", "error")
                return redirect(url_for(table))
            except requests.RequestException as e:
                error = http_error_text(e, "засах")
        else:
            error = "Улаанаар тэмдэглэсэн талбаруудыг шалгаад дахин хадгална уу."
    else:
        try:
            values = load_row(table, row_id)
        except requests.RequestException as e:
            flash(http_error_text(e, "мэдээллийг унших"), "error")
            values = None
        if values is None:
            return redirect(url_for(table))
    return render_panel(
        table, mode="form", cfg=cfg, values=values, errors=errors, error=error,
        row_id=row_id, csrf=session.get("csrf", ""),
    )


@app.route("/<any(tours,staff):table>/<row_id>/delete", methods=["GET", "POST"])
def crud_delete(table: str, row_id: str):
    """GET: «Устгах уу?» гэж асууна. POST: зөвхөн «Тийм, устгах» дарсны дараа устгана."""
    if not logged_in():
        return redirect(url_for("login"))
    cfg = CRUD[table]
    row_id = valid_id(row_id)
    if request.method == "POST":
        check_csrf()
        try:
            rows = supabase_write(
                "DELETE", table, {"id": f"eq.{row_id}"}, select=f"id,{cfg['label_field']}"
            )
            if rows:
                flash(f"«{rows[0][cfg['label_field']]}» устгагдлаа.", "ok")
            else:
                flash("Энэ мөр аль хэдийн устгагдсан байна.", "error")
        except requests.RequestException as e:
            flash(http_error_text(e, "устгах"), "error")
        return redirect(url_for(table))
    try:
        row = load_row(table, row_id)
    except requests.RequestException as e:
        flash(http_error_text(e, "мэдээллийг унших"), "error")
        row = None
    if row is None:
        return redirect(url_for(table))
    return render_panel(
        table, mode="confirm", cfg=cfg, label=row[cfg["label_field"]],
        csrf=session.get("csrf", ""),
    )


@app.post("/logout")
def logout():
    if logged_in():
        check_csrf()
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Хамгаалалтын тохиргоо, алдааны хуудсууд
# ---------------------------------------------------------------------------
@app.after_request
def security_headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"                 # өөр сайтад нууцаар суулгахгүй
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        resp.headers["Cache-Control"] = "no-store"           # гарсны дараа "Буцах" дарахад харагдахгүй
    return resp


ERROR_PAGE = """<!doctype html><html lang="mn"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{{ title }} · Самбар</title>
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@700&family=Inter:wght@400&display=swap&subset=cyrillic" rel="stylesheet">
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#F5FAFF;color:#0840AE;font-family:Inter,system-ui,sans-serif;text-align:center;padding:24px}
h1{font-family:Montserrat,system-ui,sans-serif;font-size:28px;margin:0 0 8px}p{color:#4A5D82;margin:0 0 24px}
a{display:inline-block;background:#0840AE;color:#fff;text-decoration:none;font-family:Montserrat,system-ui,sans-serif;font-weight:700;padding:11px 22px;border-radius:999px}</style>
</head><body><div><h1>{{ title }}</h1><p>{{ text }}</p><a href="{{ url_for('login') }}">Самбар руу буцах</a></div></body></html>"""

ERRORS = {
    400: ("Хүсэлт буруу байна", "Хуудас хуучирсан байж магадгүй. Самбар руу буцаад дахин оролдоорой."),
    404: ("Хуудас олдсонгүй", "Таны хайсан хуудас байхгүй байна."),
    405: ("Ийм үйлдэл боломжгүй", "Энэ хуудсанд ийм үйлдэл хийх боломжгүй."),
    413: ("Файл хэт том байна", "5 МБ-аас бага хэмжээтэй Excel файл оруулна уу."),
    500: ("Алдаа гарлаа", "Самбарт түр зуурын алдаа гарлаа. Дахин оролдоорой."),
}


def error_page(e):
    code = getattr(e, "code", 500) or 500
    title, text = ERRORS.get(code, ERRORS[500])
    return render_template_string(ERROR_PAGE, title=title, text=text), code


for _code in ERRORS:
    app.register_error_handler(_code, error_page)


# ---------------------------------------------------------------------------
# Сервер дээр (gunicorn app:app): нэг хаяг дээр хоёулаа
#   /        -> хэрэглэгчийн вэб сайт (website.py)
#   /admin   -> ажилчдын самбар (энэ файл)
# ---------------------------------------------------------------------------
dashboard = app

if __name__ != "__main__":
    try:
        import website
        from werkzeug.middleware.dispatcher import DispatcherMiddleware

        app = DispatcherMiddleware(website.app, {"/admin": dashboard})
    except AttributeError:
        # website.py өөрөө энэ файлыг ачаалж байх үед (py website.py) хослуулахгүй
        pass


if __name__ == "__main__":
    if not get_config()[2]:
        print("АНХААР: " + CONFIG_ERROR)
    run_server(app, default_port=5000)
