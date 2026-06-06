import os
import json
import urllib.parse
from datetime import date, datetime, timedelta
from collections import defaultdict

from blacksheep import Application, Request, Response, redirect, json as json_response, Cookie
from blacksheep.server.responses import html, file
from blacksheep.server.files import FilesHandler
from jinja2 import Environment, FileSystemLoader, select_autoescape
from config import SESSION_COOKIE_NAME

from auth import create_session, get_current_user, require_auth
from tables import User, Dock, DryingArea, DryingRack, LifeJacket
from tables import DistributionRecord, RecoveryRecord, DryingRecord, DamageReport
from tables import WarningThreshold, StockCheck, StockCheckItem, StockCheckDiscrepancy
from tables import RepairWorkOrder, MaintenancePlan


DEFAULT_THRESHOLD_VALUES = {
    "overdue_not_recovered_days": 3,
    "drying_timeout_days": 2,
    "long_not_cleaned_days": 30,
    "damage_pending_days": 1,
    "maintenance_clean_interval_days": 30,
    "maintenance_check_interval_days": 90,
    "maintenance_usage_threshold": 20,
}


def get_threshold(key):
    try:
        row = WarningThreshold.select().where(WarningThreshold.key == key).first().run_sync()
        if row:
            return int(row["value"])
    except Exception:
        pass
    return DEFAULT_THRESHOLD_VALUES.get(key, 1)


app = Application(show_error_details=True)

current_dir = os.path.dirname(os.path.abspath(__file__))
templates_dir = os.path.join(current_dir, "templates")
static_dir = os.path.join(current_dir, "static")

jinja_env = Environment(
    loader=FileSystemLoader(templates_dir),
    autoescape=select_autoescape(["html", "xml"]),
)

if not os.path.exists(static_dir):
    os.makedirs(static_dir, exist_ok=True)

try:
    app.files_handler.serve_files("static", static_dir)
except Exception:
    pass


def render(request: Request, template_name: str, **context) -> Response:
    user = get_current_user(request)
    context["current_user"] = user
    view = jinja_env.get_template(template_name)
    return html(view.render(**context))


async def get_form_data(request: Request) -> dict:
    form = await request.form()
    if form is None:
        return {}
    result = {}
    for key in form:
        value = form.get(key)
        if isinstance(value, list) and len(value) == 1:
            result[key] = value[0]
        else:
            result[key] = value
    return result


@app.router.get("/login")
async def login_page(request: Request):
    return render(request, "login.html")


@app.router.post("/login")
async def login_submit(request: Request):
    data = await get_form_data(request)
    username = data.get("username", "").strip()
    password = data.get("password", "")

    user = User.select().where(User.username == username).first().run_sync()
    if not user:
        return render(request, "login.html", error="用户名或密码错误")

    user_obj = User(**user)
    if not user_obj.check_password(password):
        return render(request, "login.html", error="用户名或密码错误")

    if not user.get("is_active", True):
        return render(request, "login.html", error="账户已被禁用")

    session = create_session(user["id"], user["username"])
    response = redirect("/")
    cookie = Cookie(SESSION_COOKIE_NAME, session)
    cookie.path = "/"
    cookie.http_only = True
    cookie.max_age = 86400
    response.set_cookie(cookie)
    return response


@app.router.get("/logout")
async def logout(request: Request):
    response = redirect("/login")
    cookie = Cookie(SESSION_COOKIE_NAME, "")
    cookie.path = "/"
    cookie.max_age = 0
    response.set_cookie(cookie)
    return response


def get_overdue_not_recovered(today):
    threshold_days = get_threshold("overdue_not_recovered_days")
    threshold_date = today - timedelta(days=threshold_days)
    records = (
        DistributionRecord.select(
            DistributionRecord.all_columns(),
            DistributionRecord.life_jacket.jacket_code.as_alias("jacket_code"),
            DistributionRecord.distribute_dock.name.as_alias("dock_name"),
        )
        .where(
            (DistributionRecord.is_recycled == "否") &
            (DistributionRecord.distribute_date <= threshold_date)
        )
        .order_by(DistributionRecord.distribute_date, ascending=True)
        .run_sync()
    ) or []
    for r in records:
        r["overdue_days"] = (today - r["distribute_date"]).days
        r["threshold_days"] = threshold_days
    return records


def get_drying_timeout(today):
    threshold_days = get_threshold("drying_timeout_days")
    threshold_date = today - timedelta(days=threshold_days)
    records = (
        DryingRecord.select(
            DryingRecord.all_columns(),
            DryingRecord.life_jacket.jacket_code.as_alias("jacket_code"),
            DryingRecord.drying_rack.rack_code.as_alias("rack_code"),
            DryingRecord.drying_rack.drying_area.name.as_alias("area_name"),
        )
        .where(
            (DryingRecord.status == "晾挂中") &
            (DryingRecord.hang_date <= threshold_date)
        )
        .order_by(DryingRecord.hang_date, ascending=True)
        .run_sync()
    ) or []
    for r in records:
        r["overdue_days"] = (today - r["hang_date"]).days
        r["threshold_days"] = threshold_days
    return records


def get_long_not_cleaned(today):
    threshold_days = get_threshold("long_not_cleaned_days")
    threshold_date = today - timedelta(days=threshold_days)
    jackets = (
        LifeJacket.select(
            LifeJacket.all_columns(),
            LifeJacket.dock.name.as_alias("dock_name"),
        )
        .where(
            ((LifeJacket.last_clean_date.is_null()) |
             (LifeJacket.last_clean_date <= threshold_date))
        )
        .order_by(LifeJacket.last_clean_date, ascending=True)
        .run_sync()
    ) or []
    for j in jackets:
        if j["last_clean_date"]:
            j["unclean_days"] = (today - j["last_clean_date"]).days
        else:
            j["unclean_days"] = None
        j["threshold_days"] = threshold_days
    return jackets


def get_damage_pending(today):
    threshold_days = get_threshold("damage_pending_days")
    threshold_date = today - timedelta(days=threshold_days)
    reports = (
        DamageReport.select(
            DamageReport.all_columns(),
            DamageReport.life_jacket.jacket_code.as_alias("jacket_code"),
        )
        .where(
            (DamageReport.status == "待处理") &
            (DamageReport.report_date <= threshold_date)
        )
        .order_by(DamageReport.report_date, ascending=True)
        .run_sync()
    ) or []
    for r in reports:
        r["pending_days"] = (today - r["report_date"]).days
        r["threshold_days"] = threshold_days
    return reports


def build_jacket_timeline(jacket_id):
    events = []
    dist_records = (
        DistributionRecord.select(
            DistributionRecord.all_columns(),
            DistributionRecord.distribute_dock.name.as_alias("dock_name"),
        )
        .where(DistributionRecord.life_jacket == jacket_id)
        .order_by(DistributionRecord.distribute_date, ascending=True)
        .run_sync()
    ) or []
    for r in dist_records:
        rec_status = "已回收" if r["is_recycled"] == "是" else "未回收"
        dist_remark = "，备注：" + r["remark"] if r["remark"] else ""
        events.append({
            "type": "发放",
            "date": r["distribute_date"],
            "time": r["created_at"],
            "icon": "ri-send-plane-line",
            "color": "blue",
            "title": "发放至 " + (r["dock_name"] or "未知码头"),
            "description": "领取人：" + r["recipient_name"] + "，电话：" + (r["recipient_phone"] or "未填写") + "，操作员：" + (r["operator"] or "未知"),
            "extra": "状态：" + rec_status + dist_remark,
            "raw": r,
        })
    recv_records = (
        RecoveryRecord.select(
            RecoveryRecord.all_columns(),
            RecoveryRecord.recovery_dock.name.as_alias("dock_name"),
        )
        .where(RecoveryRecord.life_jacket == jacket_id)
        .order_by(RecoveryRecord.recovery_date, ascending=True)
        .run_sync()
    ) or []
    for r in recv_records:
        events.append({
            "type": "回收",
            "date": r["recovery_date"],
            "time": r["created_at"],
            "icon": "ri-download-cloud-line",
            "color": "green",
            "title": "在 " + (r["dock_name"] or "未知码头") + " 回收",
            "description": "回收人：" + (r["recycler"] or "未知") + "，回收时状况：" + r["condition"],
            "extra": "备注：" + (r["remark"] or "无"),
            "raw": r,
        })
    dry_records = (
        DryingRecord.select(
            DryingRecord.all_columns(),
            DryingRecord.drying_rack.rack_code.as_alias("rack_code"),
            DryingRecord.drying_rack.drying_area.name.as_alias("area_name"),
        )
        .where(DryingRecord.life_jacket == jacket_id)
        .order_by(DryingRecord.hang_date, ascending=True)
        .run_sync()
    ) or []
    for r in dry_records:
        extra_parts = ["状态：" + r["status"]]
        if r["take_down_date"]:
            extra_parts.append("下架日期：" + str(r["take_down_date"]))
        if r["remark"]:
            extra_parts.append("备注：" + r["remark"])
        events.append({
            "type": "晾挂",
            "date": r["hang_date"],
            "time": r["created_at"],
            "icon": "ri-sun-line",
            "color": "amber",
            "title": "在 " + (r["area_name"] or "未知晾挂区") + " " + (r["rack_code"] or "未知挂位") + " 晾挂",
            "description": "操作员：" + (r["operator"] or "未知"),
            "extra": "，".join(extra_parts),
            "raw": r,
        })
    damage_reports = (
        DamageReport.select(
            DamageReport.all_columns(),
        )
        .where(DamageReport.life_jacket == jacket_id)
        .order_by(DamageReport.report_date, ascending=True)
        .run_sync()
    ) or []
    for r in damage_reports:
        extra_parts = ["状态：" + r["status"]]
        if r["handler"]:
            extra_parts.append("处理人：" + r["handler"])
        if r["handle_remark"]:
            extra_parts.append("处理备注：" + r["handle_remark"])
        events.append({
            "type": "损坏",
            "date": r["report_date"],
            "time": r["created_at"],
            "icon": "ri-alert-line",
            "color": "red",
            "title": "损坏上报（" + r["damage_level"] + "）",
            "description": "上报人：" + (r["reporter"] or "未知") + "，描述：" + r["description"],
            "extra": "，".join(extra_parts),
            "raw": r,
        })
    events.sort(key=lambda e: (e["date"], e["time"] or datetime.min))
    return events


@app.router.get("/")
@require_auth
async def dashboard(request: Request):
    total_racks = DryingRack.count().run_sync() or 0
    rack_data = DryingRack.select().run_sync() or []
    total_cap = sum(r["capacity"] for r in rack_data)
    total_current = sum(r["current_count"] for r in rack_data)
    rack_usage_rate = round((total_current / total_cap * 100), 1) if total_cap > 0 else 0

    total_jackets = LifeJacket.count().run_sync() or 0
    distributed_count = LifeJacket.count().where(LifeJacket.status == "已发放").run_sync() or 0
    today = date.today()
    thirty_days_ago = today - timedelta(days=30)
    dist_30 = DistributionRecord.count().where(
        DistributionRecord.distribute_date >= thirty_days_ago
    ).run_sync() or 0
    turnover_rate = round((dist_30 / total_jackets * 100), 1) if total_jackets > 0 else 0

    dock_stats = []
    docks = Dock.select().run_sync() or []
    for dock in docks:
        dist_count = DistributionRecord.count().where(
            DistributionRecord.distribute_dock == dock["id"]
        ).run_sync() or 0
        dock_stats.append({"name": dock["name"], "count": dist_count})
    dock_stats.sort(key=lambda x: x["count"], reverse=True)

    status_stats = {
        "在库": LifeJacket.count().where(LifeJacket.status == "在库").run_sync() or 0,
        "已发放": LifeJacket.count().where(LifeJacket.status == "已发放").run_sync() or 0,
        "晾挂中": LifeJacket.count().where(LifeJacket.status == "晾挂中").run_sync() or 0,
        "已损坏": LifeJacket.count().where(LifeJacket.status == "已损坏").run_sync() or 0,
    }

    recent_distributions = (
        DistributionRecord.select(
            DistributionRecord.all_columns(),
            DistributionRecord.life_jacket.jacket_code.as_alias("jacket_code"),
            DistributionRecord.distribute_dock.name.as_alias("dock_name"),
        )
        .order_by(DistributionRecord.id, ascending=False)
        .limit(5)
        .run_sync()
    ) or []

    overdue_not_recovered = get_overdue_not_recovered(today)
    drying_timeout = get_drying_timeout(today)
    long_not_cleaned = get_long_not_cleaned(today)
    damage_pending = get_damage_pending(today)
    stock_pending = get_pending_stock_discrepancies()
    pending_repair = get_pending_repair_count()
    pending_maintenance = get_pending_maintenance_count()
    pending_recheck = get_pending_recheck_count()

    thresholds = {
        "overdue_not_recovered_days": get_threshold("overdue_not_recovered_days"),
        "drying_timeout_days": get_threshold("drying_timeout_days"),
        "long_not_cleaned_days": get_threshold("long_not_cleaned_days"),
        "damage_pending_days": get_threshold("damage_pending_days"),
    }
    alerts = {
        "overdue_not_recovered_count": len(overdue_not_recovered),
        "drying_timeout_count": len(drying_timeout),
        "long_not_cleaned_count": len(long_not_cleaned),
        "damage_pending_count": len(damage_pending),
        "stock_pending_count": len(stock_pending),
        "pending_repair_count": pending_repair,
        "pending_maintenance_count": pending_maintenance,
        "pending_recheck_count": pending_recheck,
        "overdue_not_recovered": overdue_not_recovered[:5],
        "drying_timeout": drying_timeout[:5],
        "long_not_cleaned": long_not_cleaned[:5],
        "damage_pending": damage_pending[:5],
        "stock_pending": stock_pending[:5],
    }

    return render(
        request,
        "dashboard.html",
        total_racks=total_racks,
        total_cap=total_cap,
        total_current=total_current,
        rack_usage_rate=rack_usage_rate,
        total_jackets=total_jackets,
        distributed_count=distributed_count,
        turnover_rate=turnover_rate,
        dock_stats=dock_stats,
        status_stats=status_stats,
        recent_distributions=recent_distributions,
        alerts=alerts,
        thresholds=thresholds,
    )


@app.router.get("/tracking")
@require_auth
async def tracking_search(request: Request):
    query = request.query.get("q", [""])[0]
    error = request.query.get("error", [""])[0]
    jacket = None
    timeline = []
    matched_jackets = []
    if query:
        matched_jackets = (
            LifeJacket.select(
                LifeJacket.all_columns(),
                LifeJacket.dock.name.as_alias("dock_name"),
            )
            .where(LifeJacket.jacket_code.ilike(f"%{query}%"))
            .order_by(LifeJacket.jacket_code)
            .run_sync()
        ) or []
        if len(matched_jackets) == 1:
            jacket = matched_jackets[0]
            timeline = build_jacket_timeline(jacket["id"])
        elif len(matched_jackets) == 0:
            error = f"未找到编号包含 '{query}' 的救生衣"
    return render(
        request,
        "tracking/history.html",
        query=query,
        jacket=jacket,
        timeline=timeline,
        matched_jackets=matched_jackets,
        error=error,
    )


@app.router.get("/life-jackets/{jacket_id}/history")
@require_auth
async def life_jacket_history(request: Request, jacket_id: int):
    jacket = LifeJacket.select(
        LifeJacket.all_columns(),
        LifeJacket.dock.name.as_alias("dock_name"),
    ).where(LifeJacket.id == jacket_id).first().run_sync()
    if not jacket:
        return redirect("/tracking?error=救生衣不存在")
    timeline = build_jacket_timeline(jacket_id)
    return render(
        request,
        "tracking/history.html",
        query=jacket["jacket_code"],
        jacket=jacket,
        timeline=timeline,
        matched_jackets=[],
        error="",
    )


@app.router.get("/docks")
@require_auth
async def docks_list(request: Request):
    query = request.query.get("q", [""])[0]
    error = request.query.get("error", [""])[0]
    q = Dock.select()
    if query:
        q = q.where(Dock.name.ilike(f"%{query}%"))
    docks = q.order_by(Dock.id, ascending=False).run_sync() or []
    return render(request, "docks/list.html", docks=docks, query=query, error=error)


@app.router.get("/docks/create")
@require_auth
async def dock_create_form(request: Request):
    return render(request, "docks/form.html", dock=None)


@app.router.post("/docks/create")
@require_auth
async def dock_create(request: Request):
    data = await get_form_data(request)
    name = data.get("name", "").strip()
    if not name:
        return render(request, "docks/form.html", dock=None, error="码头名称不能为空")
    existing = Dock.select().where(Dock.name == name).first().run_sync()
    if existing:
        return render(request, "docks/form.html", dock=None, error="码头名称已存在")
    dock = Dock(
        name=name,
        location=data.get("location", "").strip() or None,
        description=data.get("description", "").strip() or None,
        manager=data.get("manager", "").strip() or None,
        phone=data.get("phone", "").strip() or None,
    )
    dock.save().run_sync()
    return redirect("/docks")


@app.router.get("/docks/{dock_id}/edit")
@require_auth
async def dock_edit_form(request: Request, dock_id: int):
    dock = Dock.select().where(Dock.id == dock_id).first().run_sync()
    if not dock:
        return redirect("/docks")
    return render(request, "docks/form.html", dock=dock)


@app.router.post("/docks/{dock_id}/edit")
@require_auth
async def dock_edit(request: Request, dock_id: int):
    data = await get_form_data(request)
    dock = Dock.select().where(Dock.id == dock_id).first().run_sync()
    if not dock:
        return redirect("/docks")
    name = data.get("name", "").strip()
    if not name:
        return render(request, "docks/form.html", dock=dock, error="码头名称不能为空")
    existing = Dock.select().where((Dock.name == name) & (Dock.id != dock_id)).first().run_sync()
    if existing:
        return render(request, "docks/form.html", dock=dock, error="码头名称已存在")
    Dock.update(
        {
            Dock.name: name,
            Dock.location: data.get("location", "").strip() or None,
            Dock.description: data.get("description", "").strip() or None,
            Dock.manager: data.get("manager", "").strip() or None,
            Dock.phone: data.get("phone", "").strip() or None,
        }
    ).where(Dock.id == dock_id).run_sync()
    return redirect("/docks")


@app.router.post("/docks/{dock_id}/delete")
@require_auth
async def dock_delete(request: Request, dock_id: int):
    has_areas = DryingArea.select().where(DryingArea.dock == dock_id).first().run_sync()
    if has_areas:
        return redirect("/docks?error=该码头下存在晾挂区，无法删除")
    has_jackets = LifeJacket.select().where(LifeJacket.dock == dock_id).first().run_sync()
    if has_jackets:
        return redirect("/docks?error=该码头下存在救生衣档案，无法删除")
    has_dist = DistributionRecord.select().where(DistributionRecord.distribute_dock == dock_id).first().run_sync()
    if has_dist:
        return redirect("/docks?error=该码头存在发放记录，无法删除")
    has_recv = RecoveryRecord.select().where(RecoveryRecord.recovery_dock == dock_id).first().run_sync()
    if has_recv:
        return redirect("/docks?error=该码头存在回收记录，无法删除")
    Dock.delete().where(Dock.id == dock_id).run_sync()
    return redirect("/docks")


@app.router.get("/drying-areas")
@require_auth
async def drying_areas_list(request: Request):
    error = request.query.get("error", [""])[0]
    areas = (
        DryingArea.select(
            DryingArea.all_columns(),
            DryingArea.dock.name.as_alias("dock_name"),
        )
        .order_by(DryingArea.id, ascending=False)
        .run_sync()
    ) or []
    return render(request, "drying_areas/list.html", areas=areas, error=error)


@app.router.get("/drying-areas/create")
@require_auth
async def drying_area_create_form(request: Request):
    docks = Dock.select().run_sync() or []
    return render(request, "drying_areas/form.html", area=None, docks=docks)


@app.router.post("/drying-areas/create")
@require_auth
async def drying_area_create(request: Request):
    data = await get_form_data(request)
    name = data.get("name", "").strip()
    if not name:
        docks = Dock.select().run_sync() or []
        return render(request, "drying_areas/form.html", area=None, docks=docks, error="晾挂区名称不能为空")
    existing = DryingArea.select().where(DryingArea.name == name).first().run_sync()
    if existing:
        docks = Dock.select().run_sync() or []
        return render(request, "drying_areas/form.html", area=None, docks=docks, error="晾挂区名称已存在")
    dock_id = data.get("dock_id", "").strip()
    area = DryingArea(
        name=name,
        location=data.get("location", "").strip() or None,
        description=data.get("description", "").strip() or None,
        dock=int(dock_id) if dock_id else None,
    )
    area.save().run_sync()
    return redirect("/drying-areas")


@app.router.get("/drying-areas/{area_id}/edit")
@require_auth
async def drying_area_edit_form(request: Request, area_id: int):
    area = DryingArea.select().where(DryingArea.id == area_id).first().run_sync()
    if not area:
        return redirect("/drying-areas")
    docks = Dock.select().run_sync() or []
    return render(request, "drying_areas/form.html", area=area, docks=docks)


@app.router.post("/drying-areas/{area_id}/edit")
@require_auth
async def drying_area_edit(request: Request, area_id: int):
    data = await get_form_data(request)
    area = DryingArea.select().where(DryingArea.id == area_id).first().run_sync()
    if not area:
        return redirect("/drying-areas")
    name = data.get("name", "").strip()
    if not name:
        docks = Dock.select().run_sync() or []
        return render(request, "drying_areas/form.html", area=area, docks=docks, error="晾挂区名称不能为空")
    existing = DryingArea.select().where((DryingArea.name == name) & (DryingArea.id != area_id)).first().run_sync()
    if existing:
        docks = Dock.select().run_sync() or []
        return render(request, "drying_areas/form.html", area=area, docks=docks, error="晾挂区名称已存在")
    dock_id = data.get("dock_id", "").strip()
    DryingArea.update(
        {
            DryingArea.name: name,
            DryingArea.location: data.get("location", "").strip() or None,
            DryingArea.description: data.get("description", "").strip() or None,
            DryingArea.dock: int(dock_id) if dock_id else None,
        }
    ).where(DryingArea.id == area_id).run_sync()
    return redirect("/drying-areas")


@app.router.post("/drying-areas/{area_id}/delete")
@require_auth
async def drying_area_delete(request: Request, area_id: int):
    has_racks = DryingRack.select().where(DryingRack.drying_area == area_id).first().run_sync()
    if has_racks:
        return redirect("/drying-areas?error=该晾挂区下存在晾挂位，无法删除")
    DryingArea.delete().where(DryingArea.id == area_id).run_sync()
    return redirect("/drying-areas")


@app.router.get("/drying-racks")
@require_auth
async def drying_racks_list(request: Request):
    area_id = request.query.get("area_id", [""])[0]
    error = request.query.get("error", [""])[0]
    q = DryingRack.select(
        DryingRack.all_columns(),
        DryingRack.drying_area.name.as_alias("area_name"),
    )
    if area_id:
        q = q.where(DryingRack.drying_area == int(area_id))
    racks = q.order_by(DryingRack.id, ascending=False).run_sync() or []
    areas = DryingArea.select().run_sync() or []
    return render(request, "drying_racks/list.html", racks=racks, areas=areas, area_id=area_id, error=error)


@app.router.get("/drying-racks/create")
@require_auth
async def drying_rack_create_form(request: Request):
    areas = DryingArea.select().run_sync() or []
    return render(request, "drying_racks/form.html", rack=None, areas=areas)


@app.router.post("/drying-racks/create")
@require_auth
async def drying_rack_create(request: Request):
    data = await get_form_data(request)
    rack_code = data.get("rack_code", "").strip()
    if not rack_code:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=None, areas=areas, error="挂位编号不能为空")
    existing = DryingRack.select().where(DryingRack.rack_code == rack_code).first().run_sync()
    if existing:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=None, areas=areas, error="挂位编号已存在")
    capacity = int(data.get("capacity", "10") or "10")
    current_count = int(data.get("current_count", "0") or "0")
    if current_count > capacity:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=None, areas=areas, error="当前数量不能超过容量")
    area_id = data.get("drying_area", "").strip()
    rack = DryingRack(
        rack_code=rack_code,
        drying_area=int(area_id) if area_id else None,
        capacity=capacity,
        current_count=current_count,
        status=data.get("status", "正常").strip() or "正常",
    )
    rack.save().run_sync()
    return redirect("/drying-racks")


@app.router.get("/drying-racks/{rack_id}/edit")
@require_auth
async def drying_rack_edit_form(request: Request, rack_id: int):
    rack = DryingRack.select().where(DryingRack.id == rack_id).first().run_sync()
    if not rack:
        return redirect("/drying-racks")
    areas = DryingArea.select().run_sync() or []
    return render(request, "drying_racks/form.html", rack=rack, areas=areas)


@app.router.post("/drying-racks/{rack_id}/edit")
@require_auth
async def drying_rack_edit(request: Request, rack_id: int):
    data = await get_form_data(request)
    rack = DryingRack.select().where(DryingRack.id == rack_id).first().run_sync()
    if not rack:
        return redirect("/drying-racks")
    rack_code = data.get("rack_code", "").strip()
    if not rack_code:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=rack, areas=areas, error="挂位编号不能为空")
    existing = DryingRack.select().where((DryingRack.rack_code == rack_code) & (DryingRack.id != rack_id)).first().run_sync()
    if existing:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=rack, areas=areas, error="挂位编号已存在")
    capacity = int(data.get("capacity", "10") or "10")
    current_count = int(data.get("current_count", "0") or "0")
    if current_count > capacity:
        areas = DryingArea.select().run_sync() or []
        return render(request, "drying_racks/form.html", rack=rack, areas=areas, error="当前数量不能超过容量")
    area_id = data.get("drying_area", "").strip()
    DryingRack.update(
        {
            DryingRack.rack_code: rack_code,
            DryingRack.drying_area: int(area_id) if area_id else None,
            DryingRack.capacity: capacity,
            DryingRack.current_count: current_count,
            DryingRack.status: data.get("status", "正常").strip() or "正常",
        }
    ).where(DryingRack.id == rack_id).run_sync()
    return redirect("/drying-racks")


@app.router.post("/drying-racks/{rack_id}/delete")
@require_auth
async def drying_rack_delete(request: Request, rack_id: int):
    has_records = DryingRecord.select().where(DryingRecord.drying_rack == rack_id).first().run_sync()
    if has_records:
        return redirect("/drying-racks?error=该晾挂位存在晾挂记录，无法删除")
    DryingRack.delete().where(DryingRack.id == rack_id).run_sync()
    return redirect("/drying-racks")


@app.router.get("/life-jackets")
@require_auth
async def life_jackets_list(request: Request):
    query = request.query.get("q", [""])[0]
    status = request.query.get("status", [""])[0]
    dock_id = request.query.get("dock_id", [""])[0]
    error = request.query.get("error", [""])[0]
    q = LifeJacket.select(
        LifeJacket.all_columns(),
        LifeJacket.dock.name.as_alias("dock_name"),
    )
    if query:
        q = q.where(LifeJacket.jacket_code.ilike(f"%{query}%"))
    if status:
        q = q.where(LifeJacket.status == status)
    if dock_id:
        q = q.where(LifeJacket.dock == int(dock_id))
    jackets = q.order_by(LifeJacket.id, ascending=False).run_sync() or []
    docks = Dock.select().run_sync() or []
    return render(
        request,
        "life_jackets/list.html",
        jackets=jackets,
        docks=docks,
        query=query,
        status=status,
        dock_id=dock_id,
        error=error,
    )


@app.router.get("/life-jackets/create")
@require_auth
async def life_jacket_create_form(request: Request):
    docks = Dock.select().run_sync() or []
    return render(request, "life_jackets/form.html", jacket=None, docks=docks)


@app.router.post("/life-jackets/create")
@require_auth
async def life_jacket_create(request: Request):
    data = await get_form_data(request)
    jacket_code = data.get("jacket_code", "").strip()
    if not jacket_code:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=None, docks=docks, error="救生衣编号不能为空")
    existing = LifeJacket.select().where(LifeJacket.jacket_code == jacket_code).first().run_sync()
    if existing:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=None, docks=docks, error="救生衣编号已存在")
    size = data.get("size", "").strip()
    if not size:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=None, docks=docks, error="尺码不能为空")
    dock_id = data.get("dock_id", "").strip()
    clean_date = data.get("last_clean_date", "").strip()
    jacket = LifeJacket(
        jacket_code=jacket_code,
        size=size,
        dock=int(dock_id) if dock_id else None,
        status=data.get("status", "在库").strip() or "在库",
        last_clean_date=date.fromisoformat(clean_date) if clean_date else None,
        responsible_person=data.get("responsible_person", "").strip() or None,
    )
    jacket.save().run_sync()
    return redirect("/life-jackets")


@app.router.get("/life-jackets/{jacket_id}/edit")
@require_auth
async def life_jacket_edit_form(request: Request, jacket_id: int):
    jacket = LifeJacket.select().where(LifeJacket.id == jacket_id).first().run_sync()
    if not jacket:
        return redirect("/life-jackets")
    docks = Dock.select().run_sync() or []
    return render(request, "life_jackets/form.html", jacket=jacket, docks=docks)


@app.router.post("/life-jackets/{jacket_id}/edit")
@require_auth
async def life_jacket_edit(request: Request, jacket_id: int):
    data = await get_form_data(request)
    jacket = LifeJacket.select().where(LifeJacket.id == jacket_id).first().run_sync()
    if not jacket:
        return redirect("/life-jackets")
    jacket_code = data.get("jacket_code", "").strip()
    if not jacket_code:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=jacket, docks=docks, error="救生衣编号不能为空")
    existing = LifeJacket.select().where((LifeJacket.jacket_code == jacket_code) & (LifeJacket.id != jacket_id)).first().run_sync()
    if existing:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=jacket, docks=docks, error="救生衣编号已存在")
    size = data.get("size", "").strip()
    if not size:
        docks = Dock.select().run_sync() or []
        return render(request, "life_jackets/form.html", jacket=jacket, docks=docks, error="尺码不能为空")
    dock_id = data.get("dock_id", "").strip()
    clean_date = data.get("last_clean_date", "").strip()
    LifeJacket.update(
        {
            LifeJacket.jacket_code: jacket_code,
            LifeJacket.size: size,
            LifeJacket.dock: int(dock_id) if dock_id else None,
            LifeJacket.status: data.get("status", "在库").strip() or "在库",
            LifeJacket.last_clean_date: date.fromisoformat(clean_date) if clean_date else None,
            LifeJacket.responsible_person: data.get("responsible_person", "").strip() or None,
        }
    ).where(LifeJacket.id == jacket_id).run_sync()
    return redirect("/life-jackets")


@app.router.post("/life-jackets/{jacket_id}/delete")
@require_auth
async def life_jacket_delete(request: Request, jacket_id: int):
    has_dist = DistributionRecord.select().where(DistributionRecord.life_jacket == jacket_id).first().run_sync()
    if has_dist:
        return redirect("/life-jackets?error=该救生衣存在发放记录，无法删除")
    has_recv = RecoveryRecord.select().where(RecoveryRecord.life_jacket == jacket_id).first().run_sync()
    if has_recv:
        return redirect("/life-jackets?error=该救生衣存在回收记录，无法删除")
    has_drying = DryingRecord.select().where(DryingRecord.life_jacket == jacket_id).first().run_sync()
    if has_drying:
        return redirect("/life-jackets?error=该救生衣存在晾挂记录，无法删除")
    has_damage = DamageReport.select().where(DamageReport.life_jacket == jacket_id).first().run_sync()
    if has_damage:
        return redirect("/life-jackets?error=该救生衣存在损坏上报记录，无法删除")
    LifeJacket.delete().where(LifeJacket.id == jacket_id).run_sync()
    return redirect("/life-jackets")


@app.router.get("/distributions")
@require_auth
async def distributions_list(request: Request):
    query = request.query.get("q", [""])[0]
    date_from = request.query.get("date_from", [""])[0]
    date_to = request.query.get("date_to", [""])[0]
    q = DistributionRecord.select(
        DistributionRecord.all_columns(),
        DistributionRecord.life_jacket.jacket_code.as_alias("jacket_code"),
        DistributionRecord.distribute_dock.name.as_alias("dock_name"),
    )
    if query:
        q = q.where(
            (DistributionRecord.life_jacket.jacket_code.ilike(f"%{query}%")) |
            (DistributionRecord.recipient_name.ilike(f"%{query}%"))
        )
    if date_from:
        q = q.where(DistributionRecord.distribute_date >= date.fromisoformat(date_from))
    if date_to:
        q = q.where(DistributionRecord.distribute_date <= date.fromisoformat(date_to))
    records = q.order_by(DistributionRecord.id, ascending=False).run_sync() or []
    return render(
        request,
        "distributions/list.html",
        records=records,
        query=query,
        date_from=date_from,
        date_to=date_to,
    )


@app.router.get("/distributions/create")
@require_auth
async def distribution_create_form(request: Request):
    jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
    docks = Dock.select().run_sync() or []
    return render(request, "distributions/form.html", record=None, jackets=jackets, docks=docks, today=date.today().isoformat())


@app.router.post("/distributions/create")
@require_auth
async def distribution_create(request: Request):
    data = await get_form_data(request)
    jacket_id = data.get("life_jacket", "").strip()
    if not jacket_id:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        docks = Dock.select().run_sync() or []
        return render(request, "distributions/form.html", record=None, jackets=jackets, docks=docks, error="请选择救生衣", today=date.today().isoformat())
    jacket = LifeJacket.select().where(LifeJacket.id == int(jacket_id)).first().run_sync()
    if not jacket:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        docks = Dock.select().run_sync() or []
        return render(request, "distributions/form.html", record=None, jackets=jackets, docks=docks, error="救生衣不存在", today=date.today().isoformat())
    if jacket["status"] == "已发放":
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        docks = Dock.select().run_sync() or []
        return render(request, "distributions/form.html", record=None, jackets=jackets, docks=docks, error="该救生衣已发放，不能重复发放", today=date.today().isoformat())
    recipient_name = data.get("recipient_name", "").strip()
    if not recipient_name:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        docks = Dock.select().run_sync() or []
        return render(request, "distributions/form.html", record=None, jackets=jackets, docks=docks, error="领取人姓名不能为空", today=date.today().isoformat())
    dock_id = data.get("distribute_dock", "").strip()
    dist_date = data.get("distribute_date", "").strip()
    operator = data.get("operator", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    record = DistributionRecord(
        life_jacket=int(jacket_id),
        recipient_name=recipient_name,
        recipient_phone=data.get("recipient_phone", "").strip() or None,
        distribute_date=date.fromisoformat(dist_date) if dist_date else date.today(),
        distribute_dock=int(dock_id) if dock_id else None,
        operator=operator,
        remark=data.get("remark", "").strip() or None,
        is_recycled="否",
    )
    record.save().run_sync()
    LifeJacket.update({LifeJacket.status: "已发放"}).where(LifeJacket.id == int(jacket_id)).run_sync()
    return redirect("/distributions")


@app.router.get("/recoveries")
@require_auth
async def recoveries_list(request: Request):
    query = request.query.get("q", [""])[0]
    date_from = request.query.get("date_from", [""])[0]
    date_to = request.query.get("date_to", [""])[0]
    q = RecoveryRecord.select(
        RecoveryRecord.all_columns(),
        RecoveryRecord.life_jacket.jacket_code.as_alias("jacket_code"),
        RecoveryRecord.recovery_dock.name.as_alias("dock_name"),
        RecoveryRecord.distribution_record.distribute_date.as_alias("dist_date"),
    )
    if query:
        q = q.where(
            (RecoveryRecord.life_jacket.jacket_code.ilike(f"%{query}%")) |
            (RecoveryRecord.recycler.ilike(f"%{query}%"))
        )
    if date_from:
        q = q.where(RecoveryRecord.recovery_date >= date.fromisoformat(date_from))
    if date_to:
        q = q.where(RecoveryRecord.recovery_date <= date.fromisoformat(date_to))
    records = q.order_by(RecoveryRecord.id, ascending=False).run_sync() or []
    return render(
        request,
        "recoveries/list.html",
        records=records,
        query=query,
        date_from=date_from,
        date_to=date_to,
    )


def get_available_racks():
    return (
        DryingRack.select(
            DryingRack.all_columns(),
            DryingRack.drying_area.name.as_alias("area_name"),
        )
        .where(DryingRack.current_count < DryingRack.capacity)
        .order_by(DryingRack.id)
        .run_sync()
    ) or []


def render_recovery_form(request, error=None):
    distributed = (
        DistributionRecord.select(
            DistributionRecord.all_columns(),
            DistributionRecord.life_jacket.jacket_code.as_alias("jacket_code"),
        )
        .where(DistributionRecord.is_recycled == "否")
        .run_sync()
    ) or []
    docks = Dock.select().run_sync() or []
    racks = get_available_racks()
    return render(
        request,
        "recoveries/form.html",
        record=None,
        distributed=distributed,
        docks=docks,
        racks=racks,
        error=error,
        today=date.today().isoformat(),
    )


@app.router.get("/recoveries/create")
@require_auth
async def recovery_create_form(request: Request):
    return render_recovery_form(request)


@app.router.post("/recoveries/create")
@require_auth
async def recovery_create(request: Request):
    data = await get_form_data(request)
    dist_id = data.get("distribution_record", "").strip()
    if not dist_id:
        return render_recovery_form(request, error="请选择发放记录")
    dist = DistributionRecord.select().where(DistributionRecord.id == int(dist_id)).first().run_sync()
    if not dist:
        return render_recovery_form(request, error="发放记录不存在")
    rec_date_str = data.get("recovery_date", "").strip()
    rec_date = date.fromisoformat(rec_date_str) if rec_date_str else date.today()
    if rec_date < dist["distribute_date"]:
        return render_recovery_form(request, error="回收日期不能早于发放日期")
    dock_id = data.get("recovery_dock", "").strip()
    recycler = data.get("recycler", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    condition = data.get("condition", "完好").strip() or "完好"

    rack_id = None
    rack = None
    if condition == "需晾挂":
        rack_id = data.get("drying_rack", "").strip()
        if not rack_id:
            return render_recovery_form(request, error="需晾挂时请选择晾挂位")
        rack = DryingRack.select().where(DryingRack.id == int(rack_id)).first().run_sync()
        if not rack:
            return render_recovery_form(request, error="晾挂位不存在")
        if rack["current_count"] >= rack["capacity"]:
            return render_recovery_form(request, error="所选晾挂位已满，无法继续晾挂")

    new_status = "在库"
    if condition == "需晾挂":
        new_status = "晾挂中"
    elif condition == "损坏":
        new_status = "已损坏"

    record = RecoveryRecord(
        life_jacket=dist["life_jacket"],
        distribution_record=int(dist_id),
        recovery_date=rec_date,
        recovery_dock=int(dock_id) if dock_id else None,
        recycler=recycler,
        condition=condition,
        remark=data.get("remark", "").strip() or None,
    )
    record.save().run_sync()
    DistributionRecord.update({DistributionRecord.is_recycled: "是"}).where(DistributionRecord.id == int(dist_id)).run_sync()
    LifeJacket.update({LifeJacket.status: new_status}).where(LifeJacket.id == dist["life_jacket"]).run_sync()

    if condition == "需晾挂" and rack:
        drying_record = DryingRecord(
            life_jacket=dist["life_jacket"],
            drying_rack=int(rack_id),
            hang_date=rec_date,
            operator=recycler,
            status="晾挂中",
            remark="回收后自动转入晾挂流程",
        )
        drying_record.save().run_sync()
        DryingRack.update({DryingRack.current_count: rack["current_count"] + 1}).where(DryingRack.id == int(rack_id)).run_sync()

    return redirect("/recoveries")


@app.router.get("/drying-records")
@require_auth
async def drying_records_list(request: Request):
    query = request.query.get("q", [""])[0]
    status = request.query.get("status", [""])[0]
    q = DryingRecord.select(
        DryingRecord.all_columns(),
        DryingRecord.life_jacket.jacket_code.as_alias("jacket_code"),
        DryingRecord.drying_rack.rack_code.as_alias("rack_code"),
    )
    if query:
        q = q.where(DryingRecord.life_jacket.jacket_code.ilike(f"%{query}%"))
    if status:
        q = q.where(DryingRecord.status == status)
    records = q.order_by(DryingRecord.id, ascending=False).run_sync() or []
    return render(request, "drying_records/list.html", records=records, query=query, status=status)


@app.router.get("/drying-records/create")
@require_auth
async def drying_record_create_form(request: Request):
    jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
    racks = DryingRack.select().where(DryingRack.current_count < DryingRack.capacity).run_sync() or []
    return render(request, "drying_records/form.html", record=None, jackets=jackets, racks=racks, today=date.today().isoformat())


@app.router.post("/drying-records/create")
@require_auth
async def drying_record_create(request: Request):
    data = await get_form_data(request)
    jacket_id = data.get("life_jacket", "").strip()
    rack_id = data.get("drying_rack", "").strip()
    if not jacket_id or not rack_id:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        racks = DryingRack.select().where(DryingRack.current_count < DryingRack.capacity).run_sync() or []
        return render(request, "drying_records/form.html", record=None, jackets=jackets, racks=racks, error="请选择救生衣和晾挂位", today=date.today().isoformat())
    rack = DryingRack.select().where(DryingRack.id == int(rack_id)).first().run_sync()
    if not rack:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        racks = DryingRack.select().where(DryingRack.current_count < DryingRack.capacity).run_sync() or []
        return render(request, "drying_records/form.html", record=None, jackets=jackets, racks=racks, error="晾挂位不存在", today=date.today().isoformat())
    if rack["current_count"] >= rack["capacity"]:
        jackets = LifeJacket.select().where(LifeJacket.status == "在库").run_sync() or []
        racks = DryingRack.select().where(DryingRack.current_count < DryingRack.capacity).run_sync() or []
        return render(request, "drying_records/form.html", record=None, jackets=jackets, racks=racks, error="晾挂位已满，无法继续晾挂", today=date.today().isoformat())
    hang_date_str = data.get("hang_date", "").strip()
    operator = data.get("operator", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    record = DryingRecord(
        life_jacket=int(jacket_id),
        drying_rack=int(rack_id),
        hang_date=date.fromisoformat(hang_date_str) if hang_date_str else date.today(),
        operator=operator,
        status="晾挂中",
        remark=data.get("remark", "").strip() or None,
    )
    record.save().run_sync()
    DryingRack.update({DryingRack.current_count: rack["current_count"] + 1}).where(DryingRack.id == int(rack_id)).run_sync()
    LifeJacket.update({LifeJacket.status: "晾挂中"}).where(LifeJacket.id == int(jacket_id)).run_sync()
    return redirect("/drying-records")


@app.router.post("/drying-records/{record_id}/take-down")
@require_auth
async def drying_record_take_down(request: Request, record_id: int):
    record = DryingRecord.select().where(DryingRecord.id == record_id).first().run_sync()
    if not record:
        return redirect("/drying-records")
    if record["status"] == "已下架":
        return redirect("/drying-records")
    rack = DryingRack.select().where(DryingRack.id == record["drying_rack"]).first().run_sync()
    DryingRecord.update(
        {
            DryingRecord.take_down_date: date.today(),
            DryingRecord.status: "已下架",
        }
    ).where(DryingRecord.id == record_id).run_sync()
    if rack:
        new_count = max(0, rack["current_count"] - 1)
        DryingRack.update({DryingRack.current_count: new_count}).where(DryingRack.id == rack["id"]).run_sync()
    jacket = LifeJacket.select().where(LifeJacket.id == record["life_jacket"]).first().run_sync()
    if jacket and jacket["status"] == "晾挂中":
        LifeJacket.update({LifeJacket.status: "在库"}).where(LifeJacket.id == record["life_jacket"]).run_sync()
    return redirect("/drying-records")


@app.router.get("/damage-reports")
@require_auth
async def damage_reports_list(request: Request):
    query = request.query.get("q", [""])[0]
    status = request.query.get("status", [""])[0]
    q = DamageReport.select(
        DamageReport.all_columns(),
        DamageReport.life_jacket.jacket_code.as_alias("jacket_code"),
    )
    if query:
        q = q.where(
            (DamageReport.life_jacket.jacket_code.ilike(f"%{query}%")) |
            (DamageReport.description.ilike(f"%{query}%"))
        )
    if status:
        q = q.where(DamageReport.status == status)
    reports = q.order_by(DamageReport.id, ascending=False).run_sync() or []
    return render(request, "damage_reports/list.html", reports=reports, query=query, status=status)


@app.router.get("/damage-reports/create")
@require_auth
async def damage_report_create_form(request: Request):
    jackets = LifeJacket.select().where(LifeJacket.status != "已损坏").run_sync() or []
    return render(request, "damage_reports/form.html", report=None, jackets=jackets, today=date.today().isoformat())


@app.router.post("/damage-reports/create")
@require_auth
async def damage_report_create(request: Request):
    data = await get_form_data(request)
    jacket_id = data.get("life_jacket", "").strip()
    description = data.get("description", "").strip()
    if not jacket_id:
        jackets = LifeJacket.select().where(LifeJacket.status != "已损坏").run_sync() or []
        return render(request, "damage_reports/form.html", report=None, jackets=jackets, error="请选择救生衣", today=date.today().isoformat())
    if not description:
        jackets = LifeJacket.select().where(LifeJacket.status != "已损坏").run_sync() or []
        return render(request, "damage_reports/form.html", report=None, jackets=jackets, error="必须填写异常说明", today=date.today().isoformat())
    report_date_str = data.get("report_date", "").strip()
    reporter = data.get("reporter", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    report = DamageReport(
        life_jacket=int(jacket_id),
        report_date=date.fromisoformat(report_date_str) if report_date_str else date.today(),
        reporter=reporter,
        damage_level=data.get("damage_level", "一般").strip() or "一般",
        description=description,
        status="待处理",
    )
    report.save().run_sync()
    LifeJacket.update({LifeJacket.status: "已损坏"}).where(LifeJacket.id == int(jacket_id)).run_sync()
    return redirect("/damage-reports")


@app.router.get("/damage-reports/{report_id}/handle")
@require_auth
async def damage_report_handle_form(request: Request, report_id: int):
    report = (
        DamageReport.select(
            DamageReport.all_columns(),
            DamageReport.life_jacket.jacket_code.as_alias("jacket_code"),
        )
        .where(DamageReport.id == report_id)
        .first()
        .run_sync()
    )
    if not report:
        return redirect("/damage-reports")
    return render(request, "damage_reports/handle.html", report=report)


@app.router.post("/damage-reports/{report_id}/handle")
@require_auth
async def damage_report_handle(request: Request, report_id: int):
    data = await get_form_data(request)
    report = DamageReport.select().where(DamageReport.id == report_id).first().run_sync()
    if not report:
        return redirect("/damage-reports")
    handler = data.get("handler", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    handle_remark = data.get("handle_remark", "").strip() or None
    new_status = data.get("status", "已处理").strip() or "已处理"
    jacket_status = data.get("jacket_status", "").strip()
    DamageReport.update(
        {
            DamageReport.status: new_status,
            DamageReport.handler: handler,
            DamageReport.handle_remark: handle_remark,
        }
    ).where(DamageReport.id == report_id).run_sync()
    if jacket_status:
        LifeJacket.update({LifeJacket.status: jacket_status}).where(LifeJacket.id == report["life_jacket"]).run_sync()
    return redirect("/damage-reports")


@app.router.get("/settings/thresholds")
@require_auth
async def thresholds_list(request: Request):
    error = request.query.get("error", [""])[0]
    success = request.query.get("success", [""])[0]
    thresholds = WarningThreshold.select().order_by(WarningThreshold.id).run_sync() or []
    existing_keys = [t["key"] for t in thresholds]
    all_thresholds_config = [
        {"key": "overdue_not_recovered_days", "value": 3, "name": "超期未回收预警阈值", "description": "救生衣发放后超过该天数未回收即触发预警", "unit": "天"},
        {"key": "drying_timeout_days", "value": 2, "name": "晾挂超时预警阈值", "description": "救生衣晾挂超过该天数未下架即触发预警", "unit": "天"},
        {"key": "long_not_cleaned_days", "value": 30, "name": "长期未清洗预警阈值", "description": "救生衣超过该天数未清洗即触发预警", "unit": "天"},
        {"key": "damage_pending_days", "value": 1, "name": "损坏未处理预警阈值", "description": "损坏上报后超过该天数未处理即触发预警", "unit": "天"},
        {"key": "maintenance_clean_interval_days", "value": 30, "name": "定期清洗间隔天数", "description": "救生衣清洗间隔天数，超过后自动生成清洗计划", "unit": "天"},
        {"key": "maintenance_check_interval_days", "value": 90, "name": "定期复检间隔天数", "description": "救生衣复检间隔天数，超过后自动生成复检计划", "unit": "天"},
        {"key": "maintenance_usage_threshold", "value": 20, "name": "使用频次触发保养次数", "description": "救生衣使用达到此次数后自动生成保养计划", "unit": "次"},
    ]
    for th in all_thresholds_config:
        if th["key"] not in existing_keys:
            WarningThreshold(**th).save().run_sync()
    thresholds = WarningThreshold.select().order_by(WarningThreshold.id).run_sync() or []
    return render(
        request,
        "thresholds/list.html",
        thresholds=thresholds,
        error=error,
        success=success,
    )


@app.router.post("/settings/thresholds")
@require_auth
async def thresholds_save(request: Request):
    data = await get_form_data(request)
    thresholds = WarningThreshold.select().order_by(WarningThreshold.id).run_sync() or []
    for th in thresholds:
        key = th["key"]
        value_str = data.get("value_" + str(th["id"]), "").strip()
        if value_str:
            try:
                value = int(value_str)
                if value < 0:
                    return redirect("/settings/thresholds?error=阈值不能为负数")
                if value > 3650:
                    return redirect("/settings/thresholds?error=阈值过大，请设置合理值（0-3650）")
                WarningThreshold.update(
                    {
                        WarningThreshold.value: value,
                        WarningThreshold.updated_at: datetime.now(),
                    }
                ).where(WarningThreshold.id == th["id"]).run_sync()
            except ValueError:
                return redirect("/settings/thresholds?error=请输入有效的数字")
    return redirect("/settings/thresholds?success=预警阈值已更新")


def get_pending_stock_discrepancies():
    return (
        StockCheckDiscrepancy.select(
            StockCheckDiscrepancy.all_columns(),
            StockCheckDiscrepancy.life_jacket.jacket_code.as_alias("jacket_code"),
            StockCheckDiscrepancy.stock_check.check_date.as_alias("check_date"),
        )
        .where(StockCheckDiscrepancy.status == "待处理")
        .order_by(StockCheckDiscrepancy.id, ascending=False)
        .run_sync()
    ) or []


def build_jacket_expected_location(jacket_id):
    jacket = LifeJacket.select(
        LifeJacket.all_columns(),
        LifeJacket.dock.name.as_alias("dock_name"),
    ).where(LifeJacket.id == jacket_id).first().run_sync()
    if not jacket:
        return None
    if jacket["status"] == "晾挂中":
        drying = (
            DryingRecord.select(
                DryingRecord.all_columns(),
                DryingRecord.drying_rack.rack_code.as_alias("rack_code"),
                DryingRecord.drying_rack.drying_area.name.as_alias("area_name"),
            )
            .where((DryingRecord.life_jacket == jacket_id) & (DryingRecord.status == "晾挂中"))
            .first()
            .run_sync()
        )
        if drying:
            return f"{drying['area_name'] or '未知晾挂区'} / {drying['rack_code'] or '未知挂位'}"
    if jacket["dock_name"]:
        return f"码头：{jacket['dock_name']}"
    return f"状态：{jacket['status']}"


def get_jackets_for_check(check_type, dock_id=None, area_id=None, rack_id=None):
    jackets_query = LifeJacket.select(
        LifeJacket.all_columns(),
        LifeJacket.dock.name.as_alias("dock_name"),
    )
    if check_type == "码头":
        if dock_id:
            jackets_query = jackets_query.where(LifeJacket.dock == int(dock_id))
    elif check_type == "晾挂区":
        if area_id:
            rack_ids = [r["id"] for r in DryingRack.select(DryingRack.id).where(DryingRack.drying_area == int(area_id)).run_sync() or []]
            if rack_ids:
                drying_jacket_ids = [
                    r["life_jacket"] for r in
                    (DryingRecord.select(DryingRecord.life_jacket)
                        .where((DryingRecord.drying_rack.is_in(rack_ids)) & (DryingRecord.status == "晾挂中"))
                        .run_sync() or [])
                ]
                if drying_jacket_ids:
                    jackets_query = jackets_query.where(LifeJacket.id.is_in(drying_jacket_ids))
                else:
                    return []
    elif check_type == "晾挂位":
        if rack_id:
            drying_jacket_ids = [
                r["life_jacket"] for r in
                (DryingRecord.select(DryingRecord.life_jacket)
                    .where((DryingRecord.drying_rack == int(rack_id)) & (DryingRecord.status == "晾挂中"))
                    .run_sync() or [])
            ]
            if drying_jacket_ids:
                jackets_query = jackets_query.where(LifeJacket.id.is_in(drying_jacket_ids))
            else:
                return []
    return jackets_query.order_by(LifeJacket.jacket_code).run_sync() or []


@app.router.get("/stock-checks")
@require_auth
async def stock_checks_list(request: Request):
    status = request.query.get("status", [""])[0]
    check_type = request.query.get("check_type", [""])[0]
    error = request.query.get("error", [""])[0]
    q = StockCheck.select(
        StockCheck.all_columns(),
        StockCheck.dock.name.as_alias("dock_name"),
        StockCheck.drying_area.name.as_alias("area_name"),
        StockCheck.drying_rack.rack_code.as_alias("rack_code"),
    )
    if status:
        q = q.where(StockCheck.status == status)
    if check_type:
        q = q.where(StockCheck.check_type == check_type)
    checks = q.order_by(StockCheck.id, ascending=False).run_sync() or []
    pending_count = StockCheckDiscrepancy.count().where(StockCheckDiscrepancy.status == "待处理").run_sync() or 0
    return render(
        request,
        "stock_checks/list.html",
        checks=checks,
        status=status,
        check_type=check_type,
        error=error,
        pending_discrepancy_count=pending_count,
    )


@app.router.get("/stock-checks/create")
@require_auth
async def stock_check_create_form(request: Request):
    docks = Dock.select().order_by(Dock.name).run_sync() or []
    areas = DryingArea.select(
        DryingArea.all_columns(),
        DryingArea.dock.name.as_alias("dock_name"),
    ).order_by(DryingArea.id).run_sync() or []
    racks = DryingRack.select(
        DryingRack.all_columns(),
        DryingRack.drying_area.name.as_alias("area_name"),
    ).order_by(DryingRack.id).run_sync() or []
    return render(
        request,
        "stock_checks/form.html",
        check=None,
        docks=docks,
        areas=areas,
        racks=racks,
        today=date.today().isoformat(),
    )


@app.router.post("/stock-checks/create")
@require_auth
async def stock_check_create(request: Request):
    data = await get_form_data(request)
    check_type = data.get("check_type", "").strip()
    if check_type not in ["码头", "晾挂区", "晾挂位"]:
        docks = Dock.select().order_by(Dock.name).run_sync() or []
        areas = DryingArea.select().order_by(DryingArea.id).run_sync() or []
        racks = DryingRack.select().order_by(DryingRack.id).run_sync() or []
        return render(
            request, "stock_checks/form.html",
            check=None, docks=docks, areas=areas, racks=racks,
            error="请选择盘点类型", today=date.today().isoformat(),
        )
    dock_id = data.get("dock_id", "").strip() or None
    area_id = data.get("area_id", "").strip() or None
    rack_id = data.get("rack_id", "").strip() or None
    if check_type == "码头" and not dock_id:
        docks = Dock.select().order_by(Dock.name).run_sync() or []
        areas = DryingArea.select().order_by(DryingArea.id).run_sync() or []
        racks = DryingRack.select().order_by(DryingRack.id).run_sync() or []
        return render(
            request, "stock_checks/form.html",
            check=None, docks=docks, areas=areas, racks=racks,
            error="请选择码头", today=date.today().isoformat(),
        )
    if check_type == "晾挂区" and not area_id:
        docks = Dock.select().order_by(Dock.name).run_sync() or []
        areas = DryingArea.select().order_by(DryingArea.id).run_sync() or []
        racks = DryingRack.select().order_by(DryingRack.id).run_sync() or []
        return render(
            request, "stock_checks/form.html",
            check=None, docks=docks, areas=areas, racks=racks,
            error="请选择晾挂区", today=date.today().isoformat(),
        )
    if check_type == "晾挂位" and not rack_id:
        docks = Dock.select().order_by(Dock.name).run_sync() or []
        areas = DryingArea.select().order_by(DryingArea.id).run_sync() or []
        racks = DryingRack.select().order_by(DryingRack.id).run_sync() or []
        return render(
            request, "stock_checks/form.html",
            check=None, docks=docks, areas=areas, racks=racks,
            error="请选择晾挂位", today=date.today().isoformat(),
        )
    check_date_str = data.get("check_date", "").strip()
    operator = data.get("operator", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    jackets = get_jackets_for_check(check_type, dock_id, area_id, rack_id)
    stock_check = StockCheck(
        check_type=check_type,
        dock=int(dock_id) if dock_id else None,
        drying_area=int(area_id) if area_id else None,
        drying_rack=int(rack_id) if rack_id else None,
        check_date=date.fromisoformat(check_date_str) if check_date_str else date.today(),
        operator=operator,
        status="待盘点",
        expected_count=len(jackets),
        remark=data.get("remark", "").strip() or None,
    )
    stock_check.save().run_sync()
    for jacket in jackets:
        expected_loc = build_jacket_expected_location(jacket["id"])
        item = StockCheckItem(
            stock_check=stock_check.id,
            life_jacket=jacket["id"],
            expected_status=jacket["status"],
            expected_location=expected_loc,
            actual_found=None,
            is_extra=False,
        )
        item.save().run_sync()
    return redirect(f"/stock-checks/{stock_check.id}")


@app.router.get("/stock-checks/{check_id}")
@require_auth
async def stock_check_detail(request: Request, check_id: int):
    check = StockCheck.select(
        StockCheck.all_columns(),
        StockCheck.dock.name.as_alias("dock_name"),
        StockCheck.drying_area.name.as_alias("area_name"),
        StockCheck.drying_rack.rack_code.as_alias("rack_code"),
    ).where(StockCheck.id == check_id).first().run_sync()
    if not check:
        return redirect("/stock-checks?error=盘点记录不存在")
    error = request.query.get("error", [""])[0]
    normal_items = StockCheckItem.select(
        StockCheckItem.all_columns(),
        StockCheckItem.life_jacket.jacket_code.as_alias("jacket_code"),
        StockCheckItem.life_jacket.size.as_alias("size"),
    ).where((StockCheckItem.stock_check == check_id) & (StockCheckItem.is_extra == False)).order_by(StockCheckItem.life_jacket.jacket_code).run_sync() or []
    extra_items = StockCheckItem.select(
        StockCheckItem.all_columns(),
    ).where((StockCheckItem.stock_check == check_id) & (StockCheckItem.is_extra == True)).order_by(StockCheckItem.id).run_sync() or []
    for item in extra_items:
        item["jacket_code"] = item["extra_jacket_code"]
        item["size"] = None
    items = normal_items + extra_items
    discrepancies = StockCheckDiscrepancy.select(
        StockCheckDiscrepancy.all_columns(),
        StockCheckDiscrepancy.life_jacket.jacket_code.as_alias("jacket_code"),
    ).where(StockCheckDiscrepancy.stock_check == check_id).order_by(StockCheckDiscrepancy.id).run_sync() or []
    return render(
        request,
        "stock_checks/detail.html",
        check=check,
        items=items,
        discrepancies=discrepancies,
        error=error,
    )


@app.router.post("/stock-checks/{check_id}/submit")
@require_auth
async def stock_check_submit(request: Request, check_id: int):
    data = await get_form_data(request)
    check = StockCheck.select().where(StockCheck.id == check_id).first().run_sync()
    if not check:
        return redirect("/stock-checks?error=盘点记录不存在")
    normal_items = StockCheckItem.select(
        StockCheckItem.all_columns(),
        StockCheckItem.life_jacket.jacket_code.as_alias("jacket_code"),
        StockCheckItem.life_jacket.status.as_alias("jacket_status"),
    ).where((StockCheckItem.stock_check == check_id) & (StockCheckItem.is_extra == False)).run_sync() or []

    unconfirmed = []
    for item in normal_items:
        iid = str(item["id"])
        actual_found = data.get(f"actual_found_{iid}", "").strip()
        if actual_found not in ("是", "否"):
            unconfirmed.append(item["jacket_code"])
    if unconfirmed:
        msg = f"还有 {len(unconfirmed)} 件救生衣的'是否找到'未确认：{', '.join(unconfirmed[:10])}"
        if len(unconfirmed) > 10:
            msg += " 等"
        return redirect(f"/stock-checks/{check_id}?error={urllib.parse.quote(msg)}")

    for item in normal_items:
        iid = str(item["id"])
        actual_found = data.get(f"actual_found_{iid}", "").strip()
        actual_status = data.get(f"actual_status_{iid}", "").strip() or None
        actual_location = data.get(f"actual_location_{iid}", "").strip() or None
        physical_condition = data.get(f"physical_condition_{iid}", "").strip() or None
        remark = data.get(f"remark_{iid}", "").strip() or None
        StockCheckItem.update({
            StockCheckItem.actual_found: actual_found,
            StockCheckItem.actual_status: actual_status,
            StockCheckItem.actual_location: actual_location,
            StockCheckItem.physical_condition: physical_condition,
            StockCheckItem.remark: remark,
        }).where(StockCheckItem.id == item["id"]).run_sync()

    StockCheckItem.delete().where((StockCheckItem.stock_check == check_id) & (StockCheckItem.is_extra == True)).run_sync()
    extra_codes = data.get("extra_code") or []
    extra_statuses = data.get("extra_status") or []
    extra_locations = data.get("extra_location") or []
    extra_conditions = data.get("extra_condition") or []
    extra_remarks = data.get("extra_remark") or []
    extra_len = max(len(extra_codes), len(extra_statuses), len(extra_locations), len(extra_conditions), len(extra_remarks))
    extra_items_saved = []
    for i in range(extra_len):
        code = (extra_codes[i] if i < len(extra_codes) else "").strip()
        if not code:
            continue
        status = (extra_statuses[i] if i < len(extra_statuses) else "").strip() or None
        location = (extra_locations[i] if i < len(extra_locations) else "").strip() or None
        condition = (extra_conditions[i] if i < len(extra_conditions) else "").strip() or None
        remark = (extra_remarks[i] if i < len(extra_remarks) else "").strip() or None
        new_extra = StockCheckItem(
            stock_check=check_id,
            life_jacket=None,
            expected_status=None,
            expected_location=None,
            actual_found="是",
            actual_status=status,
            actual_location=location,
            physical_condition=condition,
            remark=remark,
            is_extra=True,
            extra_jacket_code=code,
        )
        new_extra.save().run_sync()
        extra_items_saved.append({"id": new_extra.id, "extra_jacket_code": code, "actual_status": status, "actual_location": location, "physical_condition": condition, "remark": remark})

    StockCheckDiscrepancy.delete().where(StockCheckDiscrepancy.stock_check == check_id).run_sync()

    all_normal = StockCheckItem.select(
        StockCheckItem.all_columns(),
        StockCheckItem.life_jacket.jacket_code.as_alias("jacket_code"),
    ).where((StockCheckItem.stock_check == check_id) & (StockCheckItem.is_extra == False)).run_sync() or []

    missing_items = [it for it in all_normal if it["actual_found"] == "否"]
    for it in missing_items:
        d = StockCheckDiscrepancy(
            stock_check=check_id,
            life_jacket=it["life_jacket"],
            discrepancy_type="缺失",
            description=f"救生衣 {it['jacket_code']} 系统有记录但实际盘点未找到",
            expected_value="应在库",
            actual_value="未找到",
            status="待处理",
        )
        d.save().run_sync()

    for it in all_normal:
        if it["actual_found"] != "是":
            continue
        if it["actual_status"] and it["actual_status"] != it["expected_status"]:
            d = StockCheckDiscrepancy(
                stock_check=check_id,
                life_jacket=it["life_jacket"],
                discrepancy_type="状态不一致",
                description=f"救生衣 {it['jacket_code']} 状态不一致",
                expected_value=it["expected_status"],
                actual_value=it["actual_status"],
                status="待处理",
            )
            d.save().run_sync()
        if it["actual_location"] and it["expected_location"] and it["actual_location"].strip() != it["expected_location"].strip():
            d = StockCheckDiscrepancy(
                stock_check=check_id,
                life_jacket=it["life_jacket"],
                discrepancy_type="错放",
                description=f"救生衣 {it['jacket_code']} 存放位置不一致",
                expected_value=it["expected_location"],
                actual_value=it["actual_location"],
                status="待处理",
            )
            d.save().run_sync()

    for extra in extra_items_saved:
        extra_jacket = LifeJacket.select().where(LifeJacket.jacket_code == extra["extra_jacket_code"]).first().run_sync()
        actual_val = extra["actual_status"] or "盘点发现"
        if extra["actual_location"]:
            actual_val += f"，位置：{extra['actual_location']}"
        if extra_jacket:
            d = StockCheckDiscrepancy(
                stock_check=check_id,
                life_jacket=extra_jacket["id"],
                discrepancy_type="多出",
                description=f"救生衣 {extra['extra_jacket_code']} 在盘点范围外被发现",
                expected_value="不在此盘点范围",
                actual_value=actual_val,
                status="待处理",
            )
        else:
            d = StockCheckDiscrepancy(
                stock_check=check_id,
                life_jacket=None,
                discrepancy_type="多出",
                description=f"发现系统中未登记的救生衣 {extra['extra_jacket_code']}",
                expected_value="系统中无此救生衣",
                actual_value=actual_val,
                status="待处理",
            )
        d.save().run_sync()

    actual_stock_count_str = data.get("actual_stock_count", "").strip() if isinstance(data.get("actual_stock_count"), str) else (data.get("actual_stock_count")[0] if isinstance(data.get("actual_stock_count"), list) else "")
    actual_rack_count_str = data.get("actual_rack_count", "").strip() if isinstance(data.get("actual_rack_count"), str) else (data.get("actual_rack_count")[0] if isinstance(data.get("actual_rack_count"), list) else "")
    actual_stock_count = int(actual_stock_count_str) if actual_stock_count_str else None
    actual_rack_count = int(actual_rack_count_str) if actual_rack_count_str else None
    if actual_stock_count is not None and actual_stock_count != check["expected_count"]:
        d = StockCheckDiscrepancy(
            stock_check=check_id,
            life_jacket=None,
            discrepancy_type="数量不符",
            description=f"盘点总数量与系统预期不符",
            expected_value=f"预期 {check['expected_count']} 件",
            actual_value=f"实际 {actual_stock_count} 件",
            status="待处理",
        )
        d.save().run_sync()

    StockCheck.update({
        StockCheck.status: "已盘点",
        StockCheck.actual_stock_count: actual_stock_count,
        StockCheck.actual_rack_count: actual_rack_count,
    }).where(StockCheck.id == check_id).run_sync()
    return redirect(f"/stock-checks/{check_id}")


@app.router.get("/stock-discrepancies")
@require_auth
async def stock_discrepancies_list(request: Request):
    status = request.query.get("status", [""])[0]
    discrepancy_type = request.query.get("discrepancy_type", [""])[0]
    error = request.query.get("error", [""])[0]
    success = request.query.get("success", [""])[0]
    q = StockCheckDiscrepancy.select(
        StockCheckDiscrepancy.all_columns(),
        StockCheckDiscrepancy.life_jacket.jacket_code.as_alias("jacket_code"),
        StockCheckDiscrepancy.stock_check.check_type.as_alias("check_type"),
        StockCheckDiscrepancy.stock_check.check_date.as_alias("check_date"),
    )
    if status:
        q = q.where(StockCheckDiscrepancy.status == status)
    if discrepancy_type:
        q = q.where(StockCheckDiscrepancy.discrepancy_type == discrepancy_type)
    discrepancies = q.order_by(StockCheckDiscrepancy.id, ascending=False).run_sync() or []
    return render(
        request,
        "stock_checks/discrepancies.html",
        discrepancies=discrepancies,
        status=status,
        discrepancy_type=discrepancy_type,
        error=error,
        success=success,
    )


@app.router.get("/stock-discrepancies/{discrepancy_id}/handle")
@require_auth
async def stock_discrepancy_handle_form(request: Request, discrepancy_id: int):
    discrepancy = StockCheckDiscrepancy.select(
        StockCheckDiscrepancy.all_columns(),
        StockCheckDiscrepancy.life_jacket.jacket_code.as_alias("jacket_code"),
        StockCheckDiscrepancy.stock_check.check_type.as_alias("check_type"),
        StockCheckDiscrepancy.stock_check.check_date.as_alias("check_date"),
    ).where(StockCheckDiscrepancy.id == discrepancy_id).first().run_sync()
    if not discrepancy:
        return redirect("/stock-discrepancies?error=差异记录不存在")
    docks = Dock.select().order_by(Dock.name).run_sync() or []
    racks = DryingRack.select(
        DryingRack.all_columns(),
        DryingRack.drying_area.name.as_alias("area_name"),
    ).order_by(DryingRack.id).run_sync() or []
    jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
    return render(
        request,
        "stock_checks/handle_discrepancy.html",
        discrepancy=discrepancy,
        jackets=jackets,
        docks=docks,
        racks=racks,
    )


@app.router.post("/stock-discrepancies/{discrepancy_id}/handle")
@require_auth
async def stock_discrepancy_handle(request: Request, discrepancy_id: int):
    data = await get_form_data(request)
    discrepancy = StockCheckDiscrepancy.select().where(StockCheckDiscrepancy.id == discrepancy_id).first().run_sync()
    if not discrepancy:
        return redirect("/stock-discrepancies?error=差异记录不存在")
    new_status = data.get("status", "已处理").strip() or "已处理"
    handler = data.get("handler", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    handle_remark = data.get("handle_remark", "").strip() or None
    fix_operator = data.get("fix_operator", "").strip() or handler
    update_jacket_status = data.get("update_jacket_status", "").strip() or None
    update_dock_id = data.get("update_dock", "").strip() or None
    update_drying_rack_id = data.get("update_drying_rack", "").strip() or None

    target_jacket_id = discrepancy["life_jacket"]
    if discrepancy["discrepancy_type"] == "多出" and not target_jacket_id:
        stock_check = StockCheck.select().where(StockCheck.id == discrepancy["stock_check"]).first().run_sync()
        extra_item = StockCheckItem.select(StockCheckItem.extra_jacket_code).where(
            (StockCheckItem.stock_check == discrepancy["stock_check"]) & (StockCheckItem.is_extra == True)
        ).first().run_sync()
        if extra_item and extra_item["extra_jacket_code"]:
            existing = LifeJacket.select(LifeJacket.id).where(LifeJacket.jacket_code == extra_item["extra_jacket_code"]).first().run_sync()
            if existing:
                target_jacket_id = existing["id"]

    StockCheckDiscrepancy.update({
        StockCheckDiscrepancy.status: new_status,
        StockCheckDiscrepancy.handler: handler,
        StockCheckDiscrepancy.handle_remark: handle_remark,
        StockCheckDiscrepancy.handle_date: date.today(),
    }).where(StockCheckDiscrepancy.id == discrepancy_id).run_sync()

    if target_jacket_id:
        if update_jacket_status:
            LifeJacket.update({LifeJacket.status: update_jacket_status}).where(LifeJacket.id == target_jacket_id).run_sync()
        if update_dock_id:
            LifeJacket.update({LifeJacket.dock: int(update_dock_id)}).where(LifeJacket.id == target_jacket_id).run_sync()
        if update_jacket_status == "晾挂中" and update_drying_rack_id:
            DryingRecord.update({
                DryingRecord.status: "已完成",
                DryingRecord.end_time: datetime.now(),
                DryingRecord.operator: fix_operator,
            }).where((DryingRecord.life_jacket == target_jacket_id) & (DryingRecord.status == "晾挂中")).run_sync()
            new_drying = DryingRecord(
                life_jacket=target_jacket_id,
                drying_rack=int(update_drying_rack_id),
                start_time=datetime.now(),
                operator=fix_operator,
                status="晾挂中",
            )
            new_drying.save().run_sync()
            LifeJacket.update({LifeJacket.status: "晾挂中"}).where(LifeJacket.id == target_jacket_id).run_sync()
        elif update_jacket_status and update_jacket_status != "晾挂中":
            DryingRecord.update({
                DryingRecord.status: "已完成",
                DryingRecord.end_time: datetime.now(),
                DryingRecord.operator: fix_operator,
            }).where((DryingRecord.life_jacket == target_jacket_id) & (DryingRecord.status == "晾挂中")).run_sync()

    return redirect("/stock-discrepancies?success=差异已处理")


def generate_work_order_no():
    today = date.today()
    prefix = "WO" + today.strftime("%Y%m%d")
    last = RepairWorkOrder.select(RepairWorkOrder.work_order_no).where(
        RepairWorkOrder.work_order_no.like(prefix + "%")
    ).order_by(RepairWorkOrder.id, ascending=False).first().run_sync()
    seq = 1
    if last and last["work_order_no"]:
        try:
            seq = int(last["work_order_no"][-4:]) + 1
        except (ValueError, IndexError):
            seq = 1
    return f"{prefix}{seq:04d}"


def generate_plan_no():
    today = date.today()
    prefix = "MP" + today.strftime("%Y%m%d")
    last = MaintenancePlan.select(MaintenancePlan.plan_no).where(
        MaintenancePlan.plan_no.like(prefix + "%")
    ).order_by(MaintenancePlan.id, ascending=False).first().run_sync()
    seq = 1
    if last and last["plan_no"]:
        try:
            seq = int(last["plan_no"][-4:]) + 1
        except (ValueError, IndexError):
            seq = 1
    return f"{prefix}{seq:04d}"


def get_jacket_usage_count(jacket_id):
    return DistributionRecord.count().where(
        DistributionRecord.life_jacket == jacket_id
    ).run_sync() or 0


def get_last_check_date(jacket_id):
    last_stock = StockCheckItem.select(StockCheck.stock_check.check_date).where(
        (StockCheckItem.life_jacket == jacket_id) & (StockCheckItem.actual_found == "是")
    ).order_by(StockCheckItem.id, ascending=False).first().run_sync()
    if last_stock:
        check_date = last_stock.get("check_date") or last_stock.get("stock_check.check_date")
        return check_date
    return None


def auto_generate_repair_work_orders(operator=None):
    created_count = 0
    pending_reports = DamageReport.select().where(
        (DamageReport.status == "待处理") & (DamageReport.id.not_in(
            RepairWorkOrder.select(RepairWorkOrder.damage_report).where(
                RepairWorkOrder.damage_report.is_not_null()
            )
        ))
    ).run_sync() or []
    for r in pending_reports:
        problem_type = "损坏"
        if "污损" in (r["description"] or ""):
            problem_type = "污损"
        elif "缺失" in (r["description"] or "") or "配件" in (r["description"] or ""):
            problem_type = "配件缺失"
        wo = RepairWorkOrder(
            work_order_no=generate_work_order_no(),
            life_jacket=r["life_jacket"],
            problem_type=problem_type,
            description=r["description"],
            source="损坏上报",
            damage_report=r["id"],
            priority="紧急" if r["damage_level"] == "严重" else "普通",
            status="待维修",
            created_by=operator,
        )
        wo.save().run_sync()
        created_count += 1

    pending_discrepancies = StockCheckDiscrepancy.select().where(
        (StockCheckDiscrepancy.status == "待处理") &
        (StockCheckDiscrepancy.discrepancy_type.is_in(["缺失", "状态不一致", "多出"])) &
        (StockCheckDiscrepancy.life_jacket.is_not_null()) &
        (StockCheckDiscrepancy.id.not_in(
            RepairWorkOrder.select(RepairWorkOrder.stock_discrepancy).where(
                RepairWorkOrder.stock_discrepancy.is_not_null()
            )
        ))
    ).run_sync() or []
    for d in pending_discrepancies:
        problem_type = "损坏"
        if d["discrepancy_type"] == "缺失":
            problem_type = "状态异常"
        elif d["discrepancy_type"] == "状态不一致":
            problem_type = "状态异常"
        wo = RepairWorkOrder(
            work_order_no=generate_work_order_no(),
            life_jacket=d["life_jacket"],
            problem_type=problem_type,
            description=d["description"] or "盘点异常",
            source="盘点异常",
            stock_discrepancy=d["id"],
            priority="普通",
            status="待维修",
            created_by=operator,
        )
        wo.save().run_sync()
        created_count += 1

    return created_count


def auto_generate_maintenance_plans(operator=None):
    created_count = 0
    today = date.today()
    clean_interval = get_threshold("maintenance_clean_interval_days")
    check_interval = get_threshold("maintenance_check_interval_days")
    usage_threshold = get_threshold("maintenance_usage_threshold")
    clean_threshold_date = today - timedelta(days=clean_interval)
    check_threshold_date = today - timedelta(days=check_interval)

    jackets = LifeJacket.select().run_sync() or []
    for j in jackets:
        usage_count = get_jacket_usage_count(j["id"])
        last_clean = j["last_clean_date"]
        last_check = get_last_check_date(j["id"])

        need_clean = False
        need_check = False
        need_maintenance_by_usage = False

        if last_clean is None or last_clean <= clean_threshold_date:
            existing_clean = MaintenancePlan.select().where(
                (MaintenancePlan.life_jacket == j["id"]) &
                (MaintenancePlan.plan_type == "清洗") &
                (MaintenancePlan.status.is_in(["待执行", "执行中"]))
            ).first().run_sync()
            if not existing_clean:
                need_clean = True

        if last_check is None or last_check <= check_threshold_date:
            existing_check = MaintenancePlan.select().where(
                (MaintenancePlan.life_jacket == j["id"]) &
                (MaintenancePlan.plan_type == "复检") &
                (MaintenancePlan.status.is_in(["待执行", "执行中"]))
            ).first().run_sync()
            if not existing_check:
                need_check = True

        if usage_count >= usage_threshold and usage_count > 0:
            existing_maint = MaintenancePlan.select().where(
                (MaintenancePlan.life_jacket == j["id"]) &
                (MaintenancePlan.plan_type == "保养") &
                (MaintenancePlan.status.is_in(["待执行", "执行中"]))
            ).first().run_sync()
            if not existing_maint:
                need_maintenance_by_usage = True

        if need_clean:
            mp = MaintenancePlan(
                plan_no=generate_plan_no(),
                life_jacket=j["id"],
                plan_type="清洗",
                plan_date=today,
                description="定期清洗计划",
                frequency_basis=f"超过{clean_interval}天未清洗",
                last_clean_date=last_clean,
                responsible_person=j.get("responsible_person"),
                status="待执行",
            )
            mp.save().run_sync()
            created_count += 1

        if need_check:
            mp = MaintenancePlan(
                plan_no=generate_plan_no(),
                life_jacket=j["id"],
                plan_type="复检",
                plan_date=today,
                description="定期复检计划",
                frequency_basis=f"超过{check_interval}天未复检",
                last_check_date=last_check,
                responsible_person=j.get("responsible_person"),
                status="待执行",
            )
            mp.save().run_sync()
            created_count += 1

        if need_maintenance_by_usage:
            mp = MaintenancePlan(
                plan_no=generate_plan_no(),
                life_jacket=j["id"],
                plan_type="保养",
                plan_date=today,
                description="使用频次触发保养",
                frequency_basis=f"使用累计{usage_count}次",
                usage_count=usage_count,
                responsible_person=j.get("responsible_person"),
                status="待执行",
            )
            mp.save().run_sync()
            created_count += 1

    return created_count


def get_pending_repair_count():
    return RepairWorkOrder.count().where(
        RepairWorkOrder.status.is_in(["待维修", "维修中"])
    ).run_sync() or 0


def get_pending_maintenance_count():
    return MaintenancePlan.count().where(
        (MaintenancePlan.plan_type.is_in(["清洗", "保养"])) &
        (MaintenancePlan.status == "待执行")
    ).run_sync() or 0


def get_pending_recheck_count():
    return MaintenancePlan.count().where(
        (MaintenancePlan.plan_type == "复检") &
        (MaintenancePlan.status == "待执行")
    ).run_sync() or 0


@app.router.get("/repair-work-orders")
@require_auth
async def repair_work_orders_list(request: Request):
    status = request.query.get("status", [""])[0]
    query = request.query.get("q", [""])[0]
    problem_type = request.query.get("problem_type", [""])[0]
    error = request.query.get("error", [""])[0]
    q = RepairWorkOrder.select(
        RepairWorkOrder.all_columns(),
        RepairWorkOrder.life_jacket.jacket_code.as_alias("jacket_code"),
    )
    if status:
        q = q.where(RepairWorkOrder.status == status)
    if problem_type:
        q = q.where(RepairWorkOrder.problem_type == problem_type)
    if query:
        q = q.where(
            (RepairWorkOrder.life_jacket.jacket_code.ilike(f"%{query}%")) |
            (RepairWorkOrder.work_order_no.ilike(f"%{query}%")) |
            (RepairWorkOrder.description.ilike(f"%{query}%"))
        )
    orders = q.order_by(RepairWorkOrder.id, ascending=False).run_sync() or []
    return render(
        request,
        "repair_work_orders/list.html",
        orders=orders,
        status=status,
        problem_type=problem_type,
        query=query,
        error=error,
    )


@app.router.get("/repair-work-orders/create")
@require_auth
async def repair_work_order_create_form(request: Request):
    jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
    return render(
        request,
        "repair_work_orders/form.html",
        order=None,
        jackets=jackets,
        today=date.today().isoformat(),
    )


@app.router.post("/repair-work-orders/create")
@require_auth
async def repair_work_order_create(request: Request):
    data = await get_form_data(request)
    jacket_id = data.get("life_jacket", "").strip()
    problem_type = data.get("problem_type", "").strip()
    description = data.get("description", "").strip()
    if not jacket_id:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "repair_work_orders/form.html", order=None, jackets=jackets, error="请选择救生衣", today=date.today().isoformat())
    if not problem_type:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "repair_work_orders/form.html", order=None, jackets=jackets, error="请选择问题类型", today=date.today().isoformat())
    if not description:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "repair_work_orders/form.html", order=None, jackets=jackets, error="请填写问题描述", today=date.today().isoformat())
    created_by = data.get("created_by", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    order = RepairWorkOrder(
        work_order_no=generate_work_order_no(),
        life_jacket=int(jacket_id),
        problem_type=problem_type,
        description=description,
        source="手动创建",
        responsible_person=data.get("responsible_person", "").strip() or None,
        priority=data.get("priority", "普通").strip() or "普通",
        status="待维修",
        created_by=created_by,
        remark=data.get("remark", "").strip() or None,
    )
    order.save().run_sync()
    return redirect("/repair-work-orders")


@app.router.get("/repair-work-orders/{order_id}")
@require_auth
async def repair_work_order_detail(request: Request, order_id: int):
    order = RepairWorkOrder.select(
        RepairWorkOrder.all_columns(),
        RepairWorkOrder.life_jacket.jacket_code.as_alias("jacket_code"),
        RepairWorkOrder.life_jacket.size.as_alias("size"),
    ).where(RepairWorkOrder.id == order_id).first().run_sync()
    if not order:
        return redirect("/repair-work-orders?error=工单不存在")
    return render(request, "repair_work_orders/detail.html", order=order)


@app.router.get("/repair-work-orders/{order_id}/handle")
@require_auth
async def repair_work_order_handle_form(request: Request, order_id: int):
    order = RepairWorkOrder.select(
        RepairWorkOrder.all_columns(),
        RepairWorkOrder.life_jacket.jacket_code.as_alias("jacket_code"),
    ).where(RepairWorkOrder.id == order_id).first().run_sync()
    if not order:
        return redirect("/repair-work-orders?error=工单不存在")
    jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
    return render(request, "repair_work_orders/handle.html", order=order, jackets=jackets, today=date.today().isoformat())


@app.router.post("/repair-work-orders/{order_id}/handle")
@require_auth
async def repair_work_order_handle(request: Request, order_id: int):
    data = await get_form_data(request)
    order = RepairWorkOrder.select().where(RepairWorkOrder.id == order_id).first().run_sync()
    if not order:
        return redirect("/repair-work-orders?error=工单不存在")
    new_status = data.get("status", "").strip() or order["status"]
    handler = data.get("responsible_person", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    repair_result = data.get("repair_result", "").strip() or None
    completed_date_str = data.get("completed_date", "").strip()
    completed_date = date.fromisoformat(completed_date_str) if completed_date_str else None
    jacket_status = data.get("jacket_status", "").strip()
    RepairWorkOrder.update(
        {
            RepairWorkOrder.status: new_status,
            RepairWorkOrder.responsible_person: handler,
            RepairWorkOrder.repair_result: repair_result,
            RepairWorkOrder.completed_date: completed_date,
            RepairWorkOrder.remark: data.get("remark", "").strip() or None,
            RepairWorkOrder.updated_at: datetime.now(),
        }
    ).where(RepairWorkOrder.id == order_id).run_sync()
    if jacket_status:
        LifeJacket.update({LifeJacket.status: jacket_status}).where(LifeJacket.id == order["life_jacket"]).run_sync()
    return redirect("/repair-work-orders")


@app.router.post("/repair-work-orders/auto-generate")
@require_auth
async def repair_work_order_auto_generate(request: Request):
    operator = request.user.get("username", "") if hasattr(request, "user") else ""
    count = auto_generate_repair_work_orders(operator)
    return redirect(f"/repair-work-orders?error=已自动生成 {count} 条维修工单")


@app.router.get("/maintenance-plans")
@require_auth
async def maintenance_plans_list(request: Request):
    status = request.query.get("status", [""])[0]
    plan_type = request.query.get("plan_type", [""])[0]
    query = request.query.get("q", [""])[0]
    error = request.query.get("error", [""])[0]
    success = request.query.get("success", [""])[0]
    q = MaintenancePlan.select(
        MaintenancePlan.all_columns(),
        MaintenancePlan.life_jacket.jacket_code.as_alias("jacket_code"),
    )
    if status:
        q = q.where(MaintenancePlan.status == status)
    if plan_type:
        q = q.where(MaintenancePlan.plan_type == plan_type)
    if query:
        q = q.where(
            (MaintenancePlan.life_jacket.jacket_code.ilike(f"%{query}%")) |
            (MaintenancePlan.plan_no.ilike(f"%{query}%"))
        )
    plans = q.order_by(MaintenancePlan.id, ascending=False).run_sync() or []
    return render(
        request,
        "maintenance_plans/list.html",
        plans=plans,
        status=status,
        plan_type=plan_type,
        query=query,
        error=error,
        success=success,
    )


@app.router.get("/maintenance-plans/create")
@require_auth
async def maintenance_plan_create_form(request: Request):
    jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
    return render(
        request,
        "maintenance_plans/form.html",
        plan=None,
        jackets=jackets,
        today=date.today().isoformat(),
    )


@app.router.post("/maintenance-plans/create")
@require_auth
async def maintenance_plan_create(request: Request):
    data = await get_form_data(request)
    jacket_id = data.get("life_jacket", "").strip()
    plan_type = data.get("plan_type", "").strip()
    plan_date_str = data.get("plan_date", "").strip()
    if not jacket_id:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "maintenance_plans/form.html", plan=None, jackets=jackets, error="请选择救生衣", today=date.today().isoformat())
    if not plan_type:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "maintenance_plans/form.html", plan=None, jackets=jackets, error="请选择计划类型", today=date.today().isoformat())
    if not plan_date_str:
        jackets = LifeJacket.select().order_by(LifeJacket.jacket_code).run_sync() or []
        return render(request, "maintenance_plans/form.html", plan=None, jackets=jackets, error="请选择计划日期", today=date.today().isoformat())
    plan = MaintenancePlan(
        plan_no=generate_plan_no(),
        life_jacket=int(jacket_id),
        plan_type=plan_type,
        plan_date=date.fromisoformat(plan_date_str),
        description=data.get("description", "").strip() or None,
        frequency_basis=data.get("frequency_basis", "").strip() or None,
        responsible_person=data.get("responsible_person", "").strip() or None,
        status="待执行",
        remark=data.get("remark", "").strip() or None,
    )
    plan.save().run_sync()
    return redirect("/maintenance-plans")


@app.router.get("/maintenance-plans/{plan_id}/execute")
@require_auth
async def maintenance_plan_execute_form(request: Request, plan_id: int):
    plan = MaintenancePlan.select(
        MaintenancePlan.all_columns(),
        MaintenancePlan.life_jacket.jacket_code.as_alias("jacket_code"),
    ).where(MaintenancePlan.id == plan_id).first().run_sync()
    if not plan:
        return redirect("/maintenance-plans?error=计划不存在")
    return render(request, "maintenance_plans/execute.html", plan=plan, today=date.today().isoformat())


@app.router.post("/maintenance-plans/{plan_id}/execute")
@require_auth
async def maintenance_plan_execute(request: Request, plan_id: int):
    data = await get_form_data(request)
    plan = MaintenancePlan.select().where(MaintenancePlan.id == plan_id).first().run_sync()
    if not plan:
        return redirect("/maintenance-plans?error=计划不存在")
    new_status = data.get("status", "").strip() or "已完成"
    operator = data.get("operator", "").strip() or (request.user.get("username", "") if hasattr(request, "user") else "")
    actual_date_str = data.get("actual_date", "").strip()
    actual_date = date.fromisoformat(actual_date_str) if actual_date_str else date.today()
    result = data.get("result", "").strip() or None
    remark = data.get("remark", "").strip() or None
    update_clean_date = data.get("update_clean_date", "").strip()
    MaintenancePlan.update(
        {
            MaintenancePlan.status: new_status,
            MaintenancePlan.actual_date: actual_date,
            MaintenancePlan.result: result,
            MaintenancePlan.operator: operator,
            MaintenancePlan.remark: remark,
            MaintenancePlan.updated_at: datetime.now(),
        }
    ).where(MaintenancePlan.id == plan_id).run_sync()
    if update_clean_date == "on" and plan["plan_type"] == "清洗":
        LifeJacket.update({LifeJacket.last_clean_date: actual_date}).where(LifeJacket.id == plan["life_jacket"]).run_sync()
    return redirect("/maintenance-plans?success=保养计划已记录")


@app.router.post("/maintenance-plans/auto-generate")
@require_auth
async def maintenance_plan_auto_generate(request: Request):
    operator = request.user.get("username", "") if hasattr(request, "user") else ""
    count = auto_generate_maintenance_plans(operator)
    return redirect(f"/maintenance-plans?success=已自动生成 {count} 条保养计划")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
