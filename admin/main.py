"""BOYAN 电池二维码管理平台 — FastAPI 主应用。

启动：python -m uvicorn admin.main:app --port 8765
或双击 启动管理平台.bat
"""
from __future__ import annotations

import io
import json
import mimetypes
import shutil
import sqlite3
import threading
from pathlib import Path
from urllib.parse import quote

import qrcode
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile, File
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth
from .db import db, init_db
from . import content
from . import gen

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))

# 启动时记录代码指纹；运行中发现磁盘代码变了，说明进程还在跑旧逻辑。
STARTUP_CODE_FINGERPRINT = gen.code_fingerprint()
TEMPLATES.env.globals["code_stale"] = lambda: gen.code_fingerprint() != STARTUP_CODE_FINGERPRINT
TEMPLATES.env.globals["generator_version"] = gen.GENERATOR_VERSION


def render(name: str, context: dict, **kwargs):
    """兼容新老 Starlette：旧调用把 request 放在 context 里，这里取出并按新签名调用。"""
    request = context.pop("request", None)
    return TEMPLATES.TemplateResponse(request, name, context, **kwargs)


app = FastAPI(title="BOYAN 电池二维码管理平台")
PUBLISH_LOCK = threading.Lock()

# ---------- 版号管理（独立模块，仅新增路由与数据表） ----------
from label_app import api as label_api  # noqa: E402
from label_app import admin_views as label_admin  # noqa: E402
from label_app import images as label_images  # noqa: E402
from label_app import schema as label_schema  # noqa: E402

app.include_router(label_api.router)
app.include_router(label_images.router)
app.include_router(label_admin.router)

# ---------- 启动初始化 ----------

@app.on_event("startup")
def _startup():
    init_db()
    content.migrate_content()
    auth.ensure_admin("admin123")
    label_schema.init_tables()
    gen.ensure_dirs()
    # 默认设置
    with db() as conn:
        defaults = {
            "base_url": "https://weiming8077.github.io",
            "github_repo": "weiming8077/weiming8077.github.io",
            "github_branch": "main",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO setting (key, value) VALUES (?, ?)", (k, v)
            )


# ---------- 工具 ----------

def get_setting(key: str, default: str = "") -> str:
    with db() as conn:
        row = conn.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO setting (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def row_to_dict(row) -> dict:
    return {k: row[k] for k in row.keys()}


def current_user(request: Request) -> str:
    token = request.cookies.get(auth.COOKIE_NAME, "")
    user = auth.verify_session(token) if token else None
    if not user:
        raise HTTPException(status_code=303, headers={"Location": "/login"})
    return user


def flash(request: Request, message: str, level: str = "info") -> None:
    request.session = getattr(request, "session", {})  # not used; simple via query


# ---------- 静态 ----------

@app.get("/health")
def health():
    return {"ok": True}


# ===================== 登录 =====================

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    return render(
        "login.html", {"request": request, "error": error}
    )


@app.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    with db() as conn:
        row = conn.execute(
            "SELECT password_hash FROM user WHERE username = ?", (username,)
        ).fetchone()
    if not row or not auth.verify_password(password, row["password_hash"]):
        return RedirectResponse("/login?error=用户名或密码错误", status_code=303)
    token = auth.create_session(username)
    resp = RedirectResponse("/dashboard", status_code=303)
    resp.set_cookie(
        auth.COOKIE_NAME, token, max_age=auth.SESSION_MAX_AGE,
        httponly=True, samesite="lax",
    )
    return resp


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


@app.get("/")
def root(user: str = Depends(current_user)):
    return RedirectResponse("/dashboard", status_code=303)


# ===================== 仪表盘 =====================

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, user: str = Depends(current_user)):
    with db() as conn:
        model_count = conn.execute("SELECT COUNT(*) n FROM model").fetchone()["n"]
        batch_count = conn.execute("SELECT COUNT(*) n FROM batch").fetchone()["n"]
        recent = conn.execute(
            "SELECT * FROM gen_record ORDER BY id DESC LIMIT 8"
        ).fetchall()
        recent = [row_to_dict(r) for r in recent]
    return render(
        "dashboard.html",
        {"request": request, "user": user,
         "model_count": model_count, "batch_count": batch_count,
         "recent": recent},
    )


# ===================== 型号管理 =====================

MODEL_EDITABLE = (
    "model_code", "sales_model", "chemistry", "category", "rechargeable",
    "mass_g", "nominal_voltage_v", "rated_capacity_mah", "dimensions_mm",
    "critical_raw_materials", "hazardous_substances", "extinguishing_agent",
    "instructions_safety", "waste_prevention", "separate_collection",
    "collection_return_points", "waste_treatment_safety", "symbols_meaning",
    "environment_health_impacts", "doc_reference", "doc_url", "ce_status",
    "due_diligence_applicable", "due_diligence_report", "article_number", "data_note",
)
# 编辑时不允许修改型号编码：短码解析依赖它，改编码会导致扫码断链（与铁律同级）
MODEL_UPDATE_FIELDS = tuple(k for k in MODEL_EDITABLE if k != "model_code")


def _model_from_form(form: dict) -> dict:
    return {k: (form.get(k) or "").strip() for k in MODEL_EDITABLE}


@app.get("/models", response_class=HTMLResponse)
def model_list(request: Request, user: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute(
            """SELECT m.*, (SELECT COUNT(*) FROM batch b WHERE b.model_id=m.id) AS bc
               FROM model m ORDER BY m.model_code"""
        ).fetchall()
        models = [row_to_dict(r) for r in rows]
    return render(
        "models.html", {"request": request, "user": user, "models": models}
    )


@app.get("/models/new", response_class=HTMLResponse)
def model_new(request: Request, user: str = Depends(current_user)):
    return render(
        "model_form.html",
        {"request": request, "user": user, "model": {}, "is_new": True, "error": ""},
    )


@app.post("/models/new")
async def model_create(request: Request, user: str = Depends(current_user)):
    form = await request.form()
    data = _model_from_form(form)
    if not data["model_code"]:
        return render(
            "model_form.html",
            {"request": request, "user": user, "model": data, "is_new": True,
             "error": "型号编码必填"},
            status_code=400,
        )
    try:
        with db() as conn:
            conn.execute(
                f"INSERT INTO model ({','.join(MODEL_EDITABLE)}) "
                f"VALUES ({','.join('?' * len(MODEL_EDITABLE))})",
                [data[k] for k in MODEL_EDITABLE],
            )
    except sqlite3.IntegrityError:
        return render(
            "model_form.html",
            {"request": request, "user": user, "model": data, "is_new": True,
             "error": "型号编码已存在"},
            status_code=400,
        )
    return RedirectResponse("/models", status_code=303)


@app.get("/models/{mid}/edit", response_class=HTMLResponse)
def model_edit(mid: int, request: Request, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM model WHERE id = ?", (mid,)).fetchone()
    if not row:
        return RedirectResponse("/models", status_code=303)
    return render(
        "model_form.html",
        {"request": request, "user": user, "model": row_to_dict(row),
         "is_new": False, "error": ""},
    )


@app.post("/models/{mid}/edit")
async def model_update(mid: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    # 型号编码不参与更新（锁定，改编码会断链）
    data = {k: (form.get(k) or "").strip() for k in MODEL_UPDATE_FIELDS}
    try:
        with db() as conn:
            sets = ",".join(f"{k} = ?" for k in MODEL_UPDATE_FIELDS)
            conn.execute(
                f"UPDATE model SET {sets}, updated_at = datetime('now','localtime') WHERE id = ?",
                [data[k] for k in MODEL_UPDATE_FIELDS] + [mid],
            )
    except sqlite3.IntegrityError:
        with db() as conn:
            row = conn.execute("SELECT * FROM model WHERE id = ?", (mid,)).fetchone()
        return render(
            "model_form.html",
            {"request": request, "user": user, "model": row_to_dict(row),
             "is_new": False, "error": "保存失败：数据冲突"},
            status_code=400,
        )
    # 自动重写该型号页面 JSON，改完立即生效（短码不变）
    _regenerate_model(mid)
    return RedirectResponse("/models", status_code=303)


@app.post("/models/{mid}/delete")
def model_delete(mid: int, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute(
            "SELECT (SELECT COUNT(*) FROM batch WHERE model_id = ?) AS bc", (mid,)
        ).fetchone()
        if row["bc"] > 0:
            return RedirectResponse("/models?err=该型号下还有批次，请先删除批次", status_code=303)
        conn.execute("DELETE FROM model WHERE id = ?", (mid,))
    return RedirectResponse("/models", status_code=303)


# ===================== 批次管理（核心：短码锁定） =====================

@app.get("/batches", response_class=HTMLResponse)
def batch_list(request: Request, user: str = Depends(current_user), err: str = "",
               q: str = "", status: str = ""):
    q = (q or "").strip()
    status = (status or "").strip()
    where, params = [], []
    if q:
        like = f"%{q}%"
        where.append("(m.model_code LIKE ? OR m.sales_model LIKE ? "
                     "OR b.batch_no LIKE ? OR b.short_code LIKE ?)")
        params += [like, like, like, like]
    if status in ("release", "demo"):
        where.append("b.status = ?")
        params.append(status)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    with db() as conn:
        rows = conn.execute(
            f"""SELECT b.*, m.model_code, m.sales_model, m.chemistry
               FROM batch b JOIN model m ON m.id = b.model_id
               {where_sql}
               ORDER BY b.id DESC""",
            params,
        ).fetchall()
        batches = [row_to_dict(r) for r in rows]
        models = conn.execute(
            "SELECT id, model_code, sales_model FROM model ORDER BY model_code"
        ).fetchall()
        models = [row_to_dict(r) for r in models]
    return render(
        "batches.html",
        {"request": request, "user": user, "batches": batches,
         "models": models, "error": err, "q": q, "status": status},
    )


def _preview_short(model_code: str, manufacture_date: str) -> dict:
    """创建批次前预览短码与 URL（不落库）。"""
    from generator.generate import build_url as _build_url, short_code as _short
    base = get_setting("base_url")
    try:
        sc = _short(model_code, manufacture_date)
        url = _build_url(base, model_code, manufacture_date, "")
        return {"ok": True, "short_code": sc, "url": url}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/preview-short")
def api_preview_short(model_code: str, manufacture_date: str, user: str = Depends(current_user)):
    return _preview_short(model_code, manufacture_date)


@app.post("/batches/new")
async def batch_create(request: Request, user: str = Depends(current_user)):
    form = await request.form()
    model_id = int(form.get("model_id", 0))
    batch_no = (form.get("batch_no") or "").strip()
    manufacture_date = (form.get("manufacture_date") or "").strip()
    status = form.get("status") or "release"
    if not model_id or not batch_no or not manufacture_date:
        return RedirectResponse("/batches?err=型号、批次号、生产日期必填", status_code=303)
    with db() as conn:
        m = conn.execute("SELECT * FROM model WHERE id = ?", (model_id,)).fetchone()
        if not m:
            return RedirectResponse("/batches?err=型号不存在", status_code=303)
        model_row = row_to_dict(m)
    prev = _preview_short(model_row["model_code"], manufacture_date)
    if not prev["ok"]:
        return RedirectResponse(f"/batches?err={prev['error']}", status_code=303)
    # 生成一次，永久锁定
    short = prev["short_code"]
    url = prev["url"]
    try:
        with db() as conn:
            cur = conn.execute(
                """INSERT INTO batch (model_id, batch_no, manufacture_date, short_code, url, status)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (model_id, batch_no, manufacture_date, short, url, status),
            )
            batch_id = cur.lastrowid
            conn.execute(
                """INSERT INTO gen_record (batch_id, action, status, message, output_path)
                   VALUES (?, 'create', 'success', ?, '')""",
                (batch_id, f"短码 {short} 已生成并锁定"),
            )
    except sqlite3.IntegrityError as e:
        return RedirectResponse(f"/batches?err=短码冲突或批次重复：{e}", status_code=303)
    # 生成二维码 PDF + 页面 JSON
    try:
        batch_row = {"id": batch_id, "batch_no": batch_no, "manufacture_date": manufacture_date,
                     "short_code": short, "url": url, "status": status}
        pdf = gen.generate_qr_pdf(batch_row, model_row, mode=status)
        _regenerate_model(model_id)
        with db() as conn:
            conn.execute(
                """INSERT INTO gen_record (batch_id, action, status, message, output_path)
                   VALUES (?, 'qr_pdf', 'success', ?, ?)""",
                (batch_id, "二维码已生成", str(pdf)),
            )
    except Exception as e:
        with db() as conn:
            conn.execute(
                """INSERT INTO gen_record (batch_id, action, status, message, output_path)
                   VALUES (?, 'qr_pdf', 'failed', ?, '')""",
                (batch_id, str(e)),
            )
        return RedirectResponse(f"/batches?err=批次已创建但生成失败：{e}", status_code=303)
    return RedirectResponse("/batches", status_code=303)


# 🔒 批次编辑：只允许改内容字段，绝不触碰 short_code / url（触发器也会兜底拦截）
BATCH_EDITABLE = ("batch_no", "manufacture_date", "status")


@app.get("/batches/{bid}/edit", response_class=HTMLResponse)
def batch_edit(bid: int, request: Request, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute(
            """SELECT b.*, m.model_code, m.sales_model, m.chemistry
               FROM batch b JOIN model m ON m.id = b.model_id WHERE b.id = ?""",
            (bid,),
        ).fetchone()
    if not row:
        return RedirectResponse("/batches", status_code=303)
    return render(
        "batch_form.html",
        {"request": request, "user": user, "batch": row_to_dict(row), "error": ""},
    )


@app.post("/batches/{bid}/edit")
async def batch_update(bid: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    data = {k: (form.get(k) or "").strip() for k in BATCH_EDITABLE}
    # 白名单更新：SQL 中不含 short_code / url，铁律在应用层保证
    sets = ",".join(f"{k} = ?" for k in BATCH_EDITABLE)
    try:
        with db() as conn:
            conn.execute(
                f"UPDATE batch SET {sets}, updated_at = datetime('now','localtime') WHERE id = ?",
                [data[k] for k in BATCH_EDITABLE] + [bid],
            )
    except sqlite3.IntegrityError as e:
        return RedirectResponse(f"/batches?err=保存失败：{e}", status_code=303)
    # 编辑后重新生成该型号的页面 JSON（短码不变 → 二维码不变）
    try:
        with db() as conn:
            row = conn.execute("SELECT model_id FROM batch WHERE id = ?", (bid,)).fetchone()
        _regenerate_model(row["model_id"])
        with db() as conn:
            conn.execute(
                """INSERT INTO gen_record (batch_id, action, status, message, output_path)
                   VALUES (?, 'edit', 'success', '内容已更新，二维码不变', '')""",
                (bid,),
            )
    except Exception as e:
        return RedirectResponse(f"/batches?err=内容已保存但页面重生成失败：{e}", status_code=303)
    return RedirectResponse("/batches", status_code=303)


@app.post("/batches/{bid}/delete")
def batch_delete(bid: int, confirm: str = Form(""), user: str = Depends(current_user)):
    if confirm != "DELETE":
        return RedirectResponse("/batches?err=删除需输入 DELETE 确认", status_code=303)
    with db() as conn:
        row = conn.execute(
            "SELECT model_id, short_code FROM batch WHERE id = ?", (bid,)
        ).fetchone()
        if not row:
            return RedirectResponse("/batches", status_code=303)
        model_id = row["model_id"]
        conn.execute("DELETE FROM batch WHERE id = ?", (bid,))
    _regenerate_model(model_id)
    return RedirectResponse("/batches", status_code=303)


@app.get("/batches/{bid}/qr.pdf")
def batch_qr_download(bid: int, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute(
            """SELECT b.*, m.model_code, m.sales_model, m.chemistry
               FROM batch b JOIN model m ON m.id = b.model_id WHERE b.id = ?""",
            (bid,),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    # 按需重新生成（URL 锁定，二维码内容恒定）
    model_row = {"model_code": row["model_code"], "sales_model": row["sales_model"],
                 "chemistry": row["chemistry"]}
    batch_row = {"batch_no": row["batch_no"], "url": row["url"]}
    pdf = gen.generate_qr_pdf(row_to_dict(row), model_row, mode=row["status"])
    return FileResponse(str(pdf), media_type="application/pdf",
                        filename=pdf.name)


@app.get("/batches/{bid}/qr.png")
def batch_qr_png(bid: int, user: str = Depends(current_user)):
    """二维码 PNG 缩略图（内容取自锁定的 url，与 PDF 一致）。"""
    with db() as conn:
        row = conn.execute("SELECT url FROM batch WHERE id = ?", (bid,)).fetchone()
    if not row:
        raise HTTPException(404)
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(row["url"])
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "no-cache"})


@app.post("/batches/{bid}/regenerate")
def batch_regenerate(bid: int, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute("SELECT model_id FROM batch WHERE id = ?", (bid,)).fetchone()
    if not row:
        return RedirectResponse("/batches", status_code=303)
    try:
        _regenerate_model(row["model_id"])
        with db() as conn:
            conn.execute(
                """INSERT INTO gen_record (batch_id, action, status, message, output_path)
                   VALUES (?, 'regenerate', 'success', '页面 JSON 已重新生成（二维码不变）', '')""",
                (bid,),
            )
    except Exception as e:
        return RedirectResponse(f"/batches?err=重生成失败：{e}", status_code=303)
    return RedirectResponse("/batches", status_code=303)


# ===================== 发布到 GitHub =====================

def _regenerate_model(model_id: int) -> None:
    """重新生成指定型号的页面 JSON + 全局 index.json。短码不变。"""
    with db() as conn:
        m = conn.execute("SELECT * FROM model WHERE id = ?", (model_id,)).fetchone()
        batches = conn.execute(
            "SELECT * FROM batch WHERE model_id = ? ORDER BY id", (model_id,)
        ).fetchall()
    if not m:
        return
    model_row = row_to_dict(m)
    batch_list = [row_to_dict(b) for b in batches]
    payload = gen.build_payload(model_row, batch_list)
    gen.write_qr_assets(payload)
    problems = gen.validate_qr_payload(payload)
    if problems:
        raise RuntimeError("；".join(problems))
    gen.write_model_json(payload)
    summaries = gen.build_index_summaries()
    gen.write_index_json(summaries)


def _sync_upload_files() -> None:
    """把上传的板块图片与文件库同步到预览目录，本地预览立即可见。"""
    for source, relative in (
        (content.MEDIA_DIR, "assets/media"),
        (content.DOC_LIBRARY_DIR, "docs/files/library"),
    ):
        if not source.is_dir():
            continue
        target = gen.OUTPUT_SITE / relative
        target.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.is_file():
                shutil.copy2(item, target / item.name)


def _regenerate_all_models() -> None:
    """板块或文件配置变更后重生成所有型号页面，保证本地预览立即生效。"""
    with db() as conn:
        ids = [
            row[0]
            for row in conn.execute("SELECT DISTINCT model_id FROM batch ORDER BY model_id")
        ]
    for model_id in ids:
        _regenerate_model(model_id)
    gen.write_documents_json()
    _sync_upload_files()


# ===================== 化学体系 / 重金属报告 配置 =====================

def _parse_lines(text: str):
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def _parse_hazardous_lines(text: str):
    out = []
    for ln in _parse_lines(text):
        parts = [p.strip() for p in ln.split(",", 1)]
        if parts[0]:
            out.append({"key": parts[0], "cas": parts[1] if len(parts) > 1 else ""})
    return out


def _parse_hm_rows(text: str):
    out = []
    for ln in _parse_lines(text):
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) >= 5 and parts[0]:
            out.append({
                "item_key": parts[0], "limit": parts[1], "unit": parts[2],
                "mdl": parts[3], "result": parts[4],
            })
    return out


@app.get("/chemistry", response_class=HTMLResponse)
def chemistry_form(request: Request, user: str = Depends(current_user),
                   c: str = "nimh", err: str = "", msg: str = ""):
    chemistry = "li" if c == "li" else "nimh"
    profile = content.get_chemistry_profile(chemistry)
    materials_text = "\n".join(profile.get("materials", []))
    hazardous_text = "\n".join(f"{h['key']},{h.get('cas', '')}" for h in profile.get("hazardous", []))
    return render("chemistry_form.html", {
        "request": request, "user": user, "chemistry": chemistry,
        "profile": profile, "materials_text": materials_text,
        "hazardous_text": hazardous_text, "error": err, "message": msg,
    })


@app.post("/chemistry")
def chemistry_save(user: str = Depends(current_user), c: str = "nimh",
                   label_zh: str = Form(""), label_en: str = Form(""),
                   materials: str = Form(""), hazardous: str = Form("")):
    chemistry = "li" if c == "li" else "nimh"
    try:
        content.save_chemistry_profile(
            chemistry, label_zh, label_en,
            _parse_lines(materials), _parse_hazardous_lines(hazardous),
        )
        _regenerate_all_models()
    except Exception as e:
        return RedirectResponse(f"/chemistry?c={chemistry}&err={quote('保存失败：' + str(e))}", status_code=303)
    return RedirectResponse(f"/chemistry?c={chemistry}&msg={quote('化学体系配置已保存')}", status_code=303)


@app.get("/heavy-metals", response_class=HTMLResponse)
def heavy_metals_form(request: Request, user: str = Depends(current_user),
                      c: str = "nimh", err: str = "", msg: str = ""):
    chemistry = "li" if c == "li" else "nimh"
    report = content.get_heavy_metals_report(chemistry)
    rows_text = "\n".join(
        f"{r['item_key']},{r['limit']},{r['unit']},{r['mdl']},{r['result']}"
        for r in report.get("rows", [])
    )
    return render("heavy_metals_form.html", {
        "request": request, "user": user, "chemistry": chemistry,
        "report": report, "rows_text": rows_text, "error": err, "message": msg,
    })


@app.post("/heavy-metals")
def heavy_metals_save(user: str = Depends(current_user), c: str = "nimh",
                      report_no: str = Form(""), lab: str = Form(""),
                      report_date: str = Form(""), method: str = Form(""),
                      conclusion_zh: str = Form(""), conclusion_en: str = Form(""),
                      rows: str = Form("")):
    chemistry = "li" if c == "li" else "nimh"
    try:
        content.save_heavy_metals_report(
            chemistry, report_no, lab, report_date, method,
            conclusion_zh, conclusion_en, _parse_hm_rows(rows),
        )
        _regenerate_all_models()
    except Exception as e:
        return RedirectResponse(f"/heavy-metals?c={chemistry}&err={quote('保存失败：' + str(e))}", status_code=303)
    return RedirectResponse(f"/heavy-metals?c={chemistry}&msg={quote('重金属报告已保存')}", status_code=303)


# ===================== 页面板块管理 =====================

def _sections_redirect(chemistry: str, message: str = "", is_error: bool = False) -> RedirectResponse:
    query = f"?c={chemistry}"
    if message:
        key = "err" if is_error else "msg"
        query += f"&{key}={quote(message)}"
    return RedirectResponse(f"/sections{query}", status_code=303)


@app.get("/sections", response_class=HTMLResponse)
def section_list(request: Request, user: str = Depends(current_user),
                 c: str = "nimh", err: str = "", msg: str = ""):
    chemistry = "li" if c == "li" else "nimh"
    sections = content.list_sections(chemistry)
    media = {}
    for item in sections:
        media[item["id"]] = content.section_media(item["id"])
    return render(
        "sections.html",
        {
            "request": request,
            "user": user,
            "chemistry": chemistry,
            "sections": sections,
            "media": media,
            "error": err,
            "message": msg,
        },
    )


@app.post("/sections/new")
async def section_create(request: Request, user: str = Depends(current_user)):
    form = await request.form()
    chemistry = "li" if (form.get("chemistry") or "") == "li" else "nimh"
    try:
        content.create_section(
            chemistry,
            (form.get("section_type") or "rich_text").strip(),
            form.get("title_zh") or "",
            form.get("title_en") or "",
            form.get("content_zh") or "",
            form.get("content_en") or "",
        )
    except ValueError as exc:
        return _sections_redirect(chemistry, str(exc), True)
    _regenerate_all_models()
    return _sections_redirect(chemistry, "板块已新增")


@app.post("/sections/{section_id}/rename")
async def section_rename(section_id: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    section = content.get_section(section_id)
    if not section:
        return _sections_redirect("nimh", "板块不存在", True)
    content.rename_section(section_id, form.get("title_zh") or "", form.get("title_en") or "")
    _regenerate_all_models()
    return _sections_redirect(section["chemistry_key"], "标题已保存")


@app.post("/sections/{section_id}/toggle")
def section_toggle(section_id: int, user: str = Depends(current_user)):
    section = content.get_section(section_id)
    if not section:
        return _sections_redirect("nimh", "板块不存在", True)
    content.toggle_section(section_id)
    _regenerate_all_models()
    return _sections_redirect(section["chemistry_key"], "显示状态已更新")


@app.post("/sections/{section_id}/move")
async def section_move(section_id: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    section = content.get_section(section_id)
    if not section:
        return _sections_redirect("nimh", "板块不存在", True)
    direction = "up" if (form.get("direction") or "") == "up" else "down"
    content.move_section(section_id, direction)
    _regenerate_all_models()
    return _sections_redirect(section["chemistry_key"], "排序已更新")


@app.post("/sections/{section_id}/delete")
def section_delete(section_id: int, user: str = Depends(current_user)):
    section = content.get_section(section_id)
    if not section:
        return _sections_redirect("nimh", "板块不存在", True)
    try:
        content.delete_section(section_id)
    except ValueError as exc:
        return _sections_redirect(section["chemistry_key"], str(exc), True)
    _regenerate_all_models()
    return _sections_redirect(section["chemistry_key"], "板块已删除")


@app.post("/sections/{section_id}/media")
async def section_media_upload(section_id: int, request: Request, user: str = Depends(current_user),
                               file: UploadFile = File(None)):
    form = await request.form()
    section = content.get_section(section_id)
    if not section:
        return _sections_redirect("nimh", "板块不存在", True)
    chemistry = section["chemistry_key"]
    if file is None:
        return _sections_redirect(chemistry, "请选择图片文件", True)
    data = await file.read()
    try:
        content.save_media(
            section_id,
            file.filename or "",
            data,
            form.get("alt_zh") or "",
            form.get("alt_en") or "",
            form.get("caption_zh") or "",
            form.get("caption_en") or "",
        )
    except ValueError as exc:
        return _sections_redirect(chemistry, str(exc), True)
    _regenerate_all_models()
    return _sections_redirect(chemistry, "图片已上传")


@app.post("/sections/media/{media_id}/delete")
def section_media_delete(media_id: int, user: str = Depends(current_user)):
    content.delete_media(media_id)
    _regenerate_all_models()
    return _sections_redirect("nimh", "图片已删除")


# ===================== 文件管理 =====================

def _documents_redirect(message: str = "", is_error: bool = False) -> RedirectResponse:
    query = ""
    if message:
        query = f"?{'err' if is_error else 'msg'}={quote(message)}"
    return RedirectResponse(f"/documents{query}", status_code=303)


def _scope_options() -> dict:
    with db() as conn:
        models = [
            row_to_dict(row)
            for row in conn.execute("SELECT model_code, sales_model, chemistry FROM model ORDER BY model_code")
        ]
        batches = [
            row_to_dict(row)
            for row in conn.execute(
                "SELECT m.model_code, b.batch_no FROM batch b JOIN model m ON m.id = b.model_id "
                "ORDER BY m.model_code, b.batch_no"
            )
        ]
    return {"models": models, "batches": batches}


def _parse_document_scopes(form) -> list[tuple[str, str]]:
    scopes: list[tuple[str, str]] = []
    if form.get("scope_all"):
        scopes.append(("all", ""))
    chemistry = (form.get("scope_chemistry") or "").strip()
    if chemistry in ("nimh", "li"):
        scopes.append(("chemistry", chemistry))
    for code in form.getlist("scope_models"):
        if (code or "").strip():
            scopes.append(("model", code.strip()))
    for key in form.getlist("scope_batches"):
        if (key or "").strip():
            scopes.append(("batch", key.strip()))
    return scopes


@app.get("/documents", response_class=HTMLResponse)
def document_list(request: Request, user: str = Depends(current_user),
                  q: str = "", category: str = "", err: str = "", msg: str = ""):
    documents = content.list_documents(q=q, category=category)
    options = _scope_options()
    return render(
        "documents.html",
        {
            "request": request,
            "user": user,
            "documents": documents,
            "categories": content.DOCUMENT_CATEGORIES,
            "q": q,
            "category": category,
            "error": err,
            "message": msg,
            "models": options["models"],
            "batches": options["batches"],
        },
    )


@app.post("/documents/new")
async def document_upload(request: Request, user: str = Depends(current_user),
                          file: UploadFile = File(None)):
    form = await request.form()
    if file is None:
        return _documents_redirect("请选择 PDF 文件", True)
    data = await file.read()
    try:
        document_id = content.save_document(
            file.filename or "",
            data,
            form.get("title_zh") or "",
            form.get("title_en") or "",
            (form.get("category") or "test_report").strip(),
        )
    except ValueError as exc:
        return _documents_redirect(str(exc), True)
    content.set_document_scopes(document_id, _parse_document_scopes(form))
    _regenerate_all_models()
    return _documents_redirect("文件已上传")


@app.post("/documents/{document_id}/update")
async def document_update(document_id: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    if not content.get_document(document_id):
        return _documents_redirect("文件不存在", True)
    try:
        sort_order = int(form.get("sort_order") or 0)
    except ValueError:
        sort_order = 0
    content.update_document(
        document_id,
        form.get("title_zh") or "",
        form.get("title_en") or "",
        (form.get("category") or "other").strip(),
        sort_order,
    )
    _regenerate_all_models()
    return _documents_redirect("文件信息已保存")


@app.post("/documents/{document_id}/scopes")
async def document_scopes(document_id: int, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    if not content.get_document(document_id):
        return _documents_redirect("文件不存在", True)
    content.set_document_scopes(document_id, _parse_document_scopes(form))
    _regenerate_all_models()
    return _documents_redirect("适用范围已更新")


@app.post("/documents/{document_id}/toggle")
def document_toggle(document_id: int, user: str = Depends(current_user)):
    if not content.get_document(document_id):
        return _documents_redirect("文件不存在", True)
    content.toggle_document(document_id)
    _regenerate_all_models()
    return _documents_redirect("显示状态已更新")


@app.get("/documents/{document_id}/confirm", response_class=HTMLResponse)
def document_delete_confirm(document_id: int, request: Request, user: str = Depends(current_user)):
    document = content.get_document(document_id)
    if not document:
        return _documents_redirect("文件不存在", True)
    return render(
        "document_confirm.html",
        {
            "request": request,
            "user": user,
            "document": document,
            "impact": content.document_impact(document_id),
        },
    )


@app.post("/documents/{document_id}/delete")
def document_delete(document_id: int, user: str = Depends(current_user)):
    if not content.get_document(document_id):
        return _documents_redirect("文件不存在", True)
    content.delete_document(document_id)
    _regenerate_all_models()
    return _documents_redirect("文件已删除")


@app.get("/documents/{document_id}/file")
def document_file(document_id: int, user: str = Depends(current_user)):
    document = content.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404)
    target = (gen.SOURCE_SITE / document["url"]).resolve()
    if target.is_file():
        return FileResponse(target)
    return RedirectResponse(document["url"])


@app.get("/media/{filename}")
def media_preview(filename: str, user: str = Depends(current_user)):
    """后台预览已上传的板块图片。"""
    target = content.MEDIA_DIR / Path(filename).name
    if not target.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(target)


def _upload_file(local_path: Path, remote_path: str, message: str) -> tuple[bool, str]:
    from generator.upload import put_file, remote_sha
    repo = get_setting("github_repo")
    branch = get_setting("github_branch")
    token = _load_token()
    if not token:
        return False, "缺少 GitHub Token"
    try:
        sha = remote_sha(repo, remote_path, branch, token)
        put_file(repo, remote_path, local_path.read_bytes(),
                 f"{message}: {remote_path}", branch, token, sha)
        return True, ("更新" if sha else "新建") + " " + remote_path
    except Exception as e:
        return False, f"{remote_path} -> {e}"


def _load_token() -> str:
    import os
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        f = PROJECT_ROOT_TOKEN
        if f.is_file():
            token = f.read_text(encoding="utf-8").strip()
    return token


PROJECT_ROOT_TOKEN = Path(__file__).resolve().parents[1] / ".github_token"


@app.post("/batches/{bid}/publish")
def batch_publish(bid: int, user: str = Depends(current_user)):
    """重新生成 + 仅上传该型号的 JSON 与 index.json。"""
    with db() as conn:
        row = conn.execute(
            """SELECT b.*, m.model_code FROM batch b JOIN model m ON m.id=b.model_id
               WHERE b.id = ?""", (bid,)).fetchone()
    if not row:
        return RedirectResponse("/batches", status_code=303)
    try:
        _regenerate_model(row["model_id"])
    except Exception as e:
        return RedirectResponse(f"/batches?err=重生成失败：{e}", status_code=303)
    data_path = gen.OUTPUT_SITE / "data" / f"{row['model_code']}.json"
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    problems = gen.validate_qr_payload(payload)
    if problems:
        return RedirectResponse(f"/batches?err=发布已中止：{'；'.join(problems)}", status_code=303)
    targets = [
        (f"data/{row['model_code']}.json", data_path),
        ("data/index.json", gen.OUTPUT_SITE / "data" / "index.json"),
    ]
    # 批次二维码 PDF 必须随数据一起上传，否则线上按钮会指向不存在的文件。
    for batch in payload.get("batches", []):
        name = batch.get("qr_file")
        if name:
            targets.append((f"qr/{name}", gen.OUTPUT_SITE / "qr" / name))
    results = []
    for remote, local in targets:
        ok, msg = _upload_file(local, remote, "admin update")
        results.append(msg)
    with db() as conn:
        conn.execute(
            """INSERT INTO gen_record (batch_id, action, status, message, output_path)
               VALUES (?, 'upload', ?, ?, '')""",
            (bid, "success" if all(r.startswith(("更新", "新建")) for r in results) else "failed",
             " | ".join(results)),
        )
    return RedirectResponse(f"/batches?err={'已发布：' + ' | '.join(results)}", status_code=303)


@app.post("/publish-all")
def publish_all(user: str = Depends(current_user)):
    """整站同步 + 全部上传；同一进程内禁止重复执行。"""
    if not PUBLISH_LOCK.acquire(blocking=False):
        return RedirectResponse("/settings?err=已有整站发布正在进行，请等待完成后再操作", status_code=303)
    try:
        try:
            gen.sync_site_assets()
            with db() as conn:
                mids = [r["id"] for r in conn.execute("SELECT id FROM model").fetchall()]
            for mid in mids:
                _regenerate_model(mid)
        except Exception as e:
            return RedirectResponse(f"/settings?err=生成失败：{e}", status_code=303)
        problems = []
        for path in sorted((gen.OUTPUT_SITE / "data").glob("*.json")):
            if path.name == "index.json":
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not payload.get("batches"):
                continue  # 没有批次的型号不产生二维码，属于正常状态
            problems.extend(gen.validate_qr_payload(payload))
        if problems:
            return RedirectResponse(f"/settings?err=发布已中止：{'；'.join(problems[:6])}", status_code=303)
        from generator.upload import upload as _upload
        repo = get_setting("github_repo")
        branch = get_setting("github_branch")
        token = _load_token()
        if not token:
            return RedirectResponse("/settings?err=缺少 GitHub Token", status_code=303)
        code = _upload(gen.OUTPUT_SITE, repo, branch, token, "admin full publish", False, recursive=True)
        if code != 0:
            return RedirectResponse(f"/records?err=整站发布失败：部分文件上传失败（exit={code}），请重试", status_code=303)
        return RedirectResponse("/records?msg=整站发布成功，GitHub Pages 通常需要 1-2 分钟生效", status_code=303)
    finally:
        PUBLISH_LOCK.release()


# ===================== 公司管理 =====================

COMPANY_FIELDS = (
    "manufacturer", "brand", "wordmark_main", "wordmark_sub", "chemistry_label",
    "footer_legal", "legal_address", "manufacturing_place", "email", "phone", "website",
    "manufacturer_zh", "legal_address_zh", "manufacturing_place_zh",
)


@app.get("/companies", response_class=HTMLResponse)
def company_list(request: Request, user: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute("SELECT * FROM company ORDER BY key").fetchall()
        companies = [row_to_dict(r) for r in rows]
    return render(
        "companies.html", {"request": request, "user": user, "companies": companies}
    )


@app.get("/companies/{key}/edit", response_class=HTMLResponse)
def company_edit(key: str, request: Request, user: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute("SELECT * FROM company WHERE key = ?", (key,)).fetchone()
    if not row:
        return RedirectResponse("/companies", status_code=303)
    return render(
        "company_form.html",
        {"request": request, "user": user, "company": row_to_dict(row), "error": ""},
    )


@app.post("/companies/{key}/edit")
async def company_update(key: str, request: Request, user: str = Depends(current_user)):
    form = await request.form()
    data = {k: (form.get(k) or "").strip() for k in COMPANY_FIELDS}
    sets = ",".join(f"{k} = ?" for k in COMPANY_FIELDS)
    with db() as conn:
        conn.execute(
            f"UPDATE company SET {sets}, updated_at = datetime('now','localtime') WHERE key = ?",
            [data[k] for k in COMPANY_FIELDS] + [key],
        )
    # 公司/品牌信息会写入每个型号页面，保存后必须重生成 JSON 才能生效
    with db() as conn:
        mids = [r["id"] for r in conn.execute("SELECT id FROM model").fetchall()]
    for mid in mids:
        _regenerate_model(mid)
    return RedirectResponse("/companies", status_code=303)


# ===================== 生成记录 =====================

@app.get("/records", response_class=HTMLResponse)
def record_list(request: Request, user: str = Depends(current_user), err: str = ""):
    with db() as conn:
        rows = conn.execute(
            """SELECT g.*, b.short_code, m.model_code
               FROM gen_record g
               LEFT JOIN batch b ON b.id = g.batch_id
               LEFT JOIN model m ON m.id = b.model_id
               ORDER BY g.id DESC LIMIT 100"""
        ).fetchall()
        records = [row_to_dict(r) for r in rows]
    return render(
        "records.html",
        {"request": request, "user": user, "records": records, "msg": err},
    )


# ===================== 设置 =====================

@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, user: str = Depends(current_user), err: str = ""):
    cfg = {
        "base_url": get_setting("base_url"),
        "github_repo": get_setting("github_repo"),
        "github_branch": get_setting("github_branch"),
    }
    token_exists = _load_token() != ""
    return render(
        "settings.html",
        {"request": request, "user": user, "cfg": cfg,
         "token_exists": token_exists, "msg": err},
    )


@app.post("/settings")
async def settings_update(request: Request, user: str = Depends(current_user)):
    form = await request.form()
    set_setting("base_url", (form.get("base_url") or "").strip())
    set_setting("github_repo", (form.get("github_repo") or "").strip())
    set_setting("github_branch", (form.get("github_branch") or "").strip())
    return RedirectResponse("/settings?err=设置已保存", status_code=303)


@app.post("/change-password")
async def change_password(request: Request, user: str = Depends(current_user)):
    form = await request.form()
    new_pw = (form.get("new_password") or "").strip()
    if len(new_pw) < 6:
        return RedirectResponse("/settings?err=密码至少 6 位", status_code=303)
    auth.change_password(user, new_pw)
    return RedirectResponse("/settings?err=密码已修改", status_code=303)


# ===================== 备份 =====================

@app.get("/backup.db")
def backup_download(user: str = Depends(current_user)):
    from .db import DB_PATH
    return FileResponse(str(DB_PATH), media_type="application/x-sqlite3",
                        filename="boyan_admin_backup.db")


# ===================== 数据迁移入口 =====================

@app.post("/migrate")
def run_migration(user: str = Depends(current_user)):
    from .migrate import import_from_excel
    result = import_from_excel()
    return RedirectResponse(f"/records?err={result}", status_code=303)


# ===================== 本地内容预览（模拟扫码页） =====================

def _find_site_file(rel: str) -> Path | None:
    """在平台生成的站点目录优先查找文件，找不到再回退到源站目录。防路径穿越。"""
    rel = (rel or "").lstrip("/")
    if not rel:
        return None
    for base in (gen.OUTPUT_SITE, gen.SOURCE_SITE):
        root = base.resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            continue
        if target.is_file():
            return target
    return None


SITE_ROOT_FILES = {
    "index.html", "404.html", "styles.css", "logic.js",
    "translations.js", "content.js", "content_extra.js", "app.js",
    "labels.js", "labels.css",
}


def _site_file_response(rel: str):
    """给本地预览提供与线上一致的根路径静态资源。"""
    if rel.replace("\\", "/").endswith("docs/documents.json"):
        gen.write_documents_json()
        target = _find_site_file(rel)
        if target:
            documents = json.loads(target.read_text(encoding="utf-8"))
            base_url = (get_setting("base_url") or "https://weiming8077.github.io").rstrip("/")
            for item in documents:
                url = item.get("url", "")
                if base_url and url.startswith(f"{base_url}/"):
                    item["url"] = url[len(base_url):]
            return JSONResponse(documents, headers={"Cache-Control": "no-cache"})
    target = _find_site_file(rel)
    if target:
        media = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        return FileResponse(str(target), media_type=media)
    return HTMLResponse("<h1>404 Not Found</h1>", status_code=404)


@app.get("/preview/{path:path}")
def preview_site(path: str):
    """本地预览：/preview/{短码} 走真实 404.html 扫码逻辑，静态资源照常返回。
    预览的是平台刚生成的最新内容，不依赖是否发布到 GitHub。
    与线上扫码页一样公开只读，故不要求登录（仅暴露站点静态资源，不含数据库）。"""
    code = path.strip("/")
    if code and "." not in code:
        with db() as conn:
            b = conn.execute(
                """SELECT b.model_id, m.model_code FROM batch b
                   JOIN model m ON m.id = b.model_id
                   WHERE b.short_code = ?""",
                (code.upper(),),
            ).fetchone()
        if b:
            data_file = gen.OUTPUT_SITE / "data" / f"{b['model_code']}.json"
            if not data_file.exists():
                _regenerate_model(b["model_id"])
            page = _find_site_file("404.html")
            if page:
                return FileResponse(str(page), media_type="text/html",
                                    headers={"Cache-Control": "no-cache"})
    if path.replace("\\", "/").endswith("docs/documents.json"):
        gen.write_documents_json()
    return _site_file_response(path)


@app.get("/data/{path:path}")
def preview_data_asset(path: str):
    return _site_file_response(f"data/{path}")


@app.get("/docs/{path:path}")
def preview_docs_asset(path: str):
    return _site_file_response(f"docs/{path}")


@app.get("/health/code")
def health_code():
    """供启动脚本判断：当前运行的是否为最新代码。"""
    return {
        "app": "boyan-admin",
        "generator_version": gen.GENERATOR_VERSION,
        "code_fingerprint": STARTUP_CODE_FINGERPRINT,
        "code_stale": gen.code_fingerprint() != STARTUP_CODE_FINGERPRINT,
    }


@app.get("/assets/{path:path}")
def preview_image_asset(path: str):
    return _site_file_response(f"assets/{path}")


@app.get("/qr/{path:path}")
def preview_qr_asset(path: str):
    """本地预览下载二维码 PDF：与线上 /qr/ 路径保持一致。"""
    return _site_file_response(f"qr/{path}")


@app.get("/{filename}")
def preview_root_asset(filename: str):
    if filename not in SITE_ROOT_FILES:
        raise HTTPException(status_code=404)
    return _site_file_response(filename)


# 挂载静态（预留）
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
