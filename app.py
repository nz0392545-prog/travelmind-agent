"""TravelMind 的 Streamlit 界面。"""

import asyncio
import base64
from datetime import datetime
from html import escape
from http.client import HTTPException
from pathlib import Path

import streamlit as st

from coordination import CST
from export_plan import BUDGET_ITEMS, MEAL_LABELS, SOURCE_LABELS, markdown, money
from hero_images import commons_cover, destination_cover
from login_ui import check_result, logout, require_login
from request_spec import HOTELS, PACE, PREFS, TRANSPORT, InputError, TripRequest, clean_city
from service import PlanningFailed, execute
from travel_weather import periods

ASSETS = Path(__file__).with_name("assets")


def html(value):
    st.markdown(value, unsafe_allow_html=True)


def safe(value):
    return escape(str(value if value is not None else ""))


@st.cache_data(ttl=3600, max_entries=48, show_spinner=False)
def lookup_cover(city):
    try:
        return commons_cover(city)
    except (OSError, HTTPException, ValueError, AttributeError, TypeError, KeyError):
        return None


def cover_credit(cover):
    if cover is None:
        return ""
    credit = safe(cover.credit)
    if cover.source_url:
        credit = (
            f'<a href="{safe(cover.source_url)}" target="_blank" rel="noopener noreferrer">'
            f"{credit} · Wikimedia Commons</a>"
            f' · <a href="{safe(cover.license_url)}" target="_blank" rel="noopener noreferrer">'
            f"{safe(cover.license)}</a>"
        )
    return f'<div class="tm-cover-credit">{credit}</div>'


def show_header(screen, destination, remote=False):
    city = destination.strip()
    cover = destination_cover(city, lookup_cover if remote else lambda name: None)
    style = ""
    if cover:
        style = (
            f""" style="--tm-hero-image: url('{cover.data_uri}'); """
            f'--tm-cover-position-y: {cover.position_y}%"'
        )
    title = f"下一站，{safe(city)}" if city else "规划你的下一站"
    screen.markdown(
        '<div class="tm-brand"><span class="tm-brand-mark" aria-hidden="true">↗</span>TravelMind</div>'
        f'<header class="tm-hero"{style}><div class="tm-hero-copy">'
        f'<div class="tm-kicker">智能旅行规划助手</div><h1>{title}</h1>'
        "<p>选好目的地和日期，把每日行程与费用放进一份计划。</p>"
        f"</div>{cover_credit(cover)}</header>",
        unsafe_allow_html=True,
    )


def show_start(offline, city, spec):
    if not offline:
        title = f"{safe(city)}旅行计划" if city else "旅行计划"
        html(f'<div class="tm-panel-title">{title}</div>')
        if not city or not spec.start or not spec.end or spec.end < spec.start or not spec.transport:
            st.caption("请先选好城市、日期与交通方式。")
            return
        pace, hours = PACE[spec.pace]
        amount = money(spec.cap) if spec.cap else "不限"
        stay = f"{spec.count - 1} 晚 · {spec.hotel}" if spec.count > 1 else "当日往返，不计住宿"
        interests = "、".join(spec.preferences) or "城市风景与人文"
        per_person = (
            f"按预算上限平摊，每人每天约 {money(spec.cap / spec.people / spec.count)}。"
            if spec.cap
            else "暂不设预算上限，可在左侧填写全团总额。"
        )
        html(f"""
        <p class="tm-subtle">{spec.start:%Y 年 %m 月 %d 日} 至 {spec.end:%m 月 %d 日} · 北京时间</p>
        <div class="tm-budget tm-overview">
          <div class="tm-grid">
            <div><span>同行人数</span><strong>{spec.people} 人</strong></div>
            <div><span>行程天数</span><strong>{spec.count} 天</strong></div>
            <div><span>全团预算</span><strong>{amount}</strong></div>
            <div><span>旅行节奏</span><strong>{spec.pace}</strong></div>
          </div>
          <p class="tm-subtle">{per_person}</p>
        </div>
        <div class="tm-section">出发前确认</div>
        <ul class="tm-route">
          <li><strong>{safe(interests)}</strong><span>每天安排至多 {pace} 处景点，游览和转场控制在 {hours // 60} 小时内</span></li>
          <li><strong>{safe(spec.transport[0])}优先</strong><span>景点间预留 15 分钟余量，缺少路线时标明估算</span></li>
          <li><strong>{safe(stay)}</strong><span>核算门票、住宿、餐饮和市内交通，不含往返大交通</span></li>
        </ul>
        """)
        st.caption("点击「开始规划」后，将查询地点、匹配预报并校验费用。")
        return
    html("""
        <div class="tm-panel-title">旅行计划</div>
        <p class="tm-subtle">填写旅行参数后，点击「开始规划」查看行程。</p>
        <div class="tm-sample">
            <span class="tm-kicker">离线行程示例</span>
            <h3>杭州 · 西湖漫步</h3>
            <ul class="tm-route">
                <li><strong>公共交通及步行</strong><span>按日安排出行方式</span></li>
                <li><strong>断桥残雪</strong><span>游玩约 90 分钟 · 示例门票免费</span></li>
                <li><strong>预算与校验</strong><span>查看费用明细和规划过程</span></li>
            </ul>
        </div>
    """)


def show_budget(budget):
    items = "".join(
        f"<div><span>{label}</span><strong>{money(budget[key])}</strong></div>"
        for label, key in BUDGET_ITEMS
    )
    html(
        f'<div class="tm-budget"><div class="tm-budget-total">'
        f'<span class="tm-kicker">预估总预算</span><strong>{money(budget["total"])}</strong>'
        f'</div><div class="tm-grid">{items}</div></div>'
    )


def show_weather(weather):
    if not weather:
        return
    html('<div class="tm-section">天气预报</div>')
    items = []
    for entry in weather:
        daytime, nighttime = periods(entry)
        wind = safe(f"{entry.get('wind_direction', '')}{entry.get('wind_power', '')}")
        items.append(
            f"<div><span>{safe(entry.get('date', '')[-5:])}</span>"
            f"<strong>{safe(daytime)}</strong><span>{safe(nighttime)}</span>"
            f"<span>{'日间风力 · ' + wind if wind else ''}</span></div>"
        )
    html('<div class="tm-grid tm-weather">' + "".join(items) + "</div>")


def show_day(day):
    html(
        f'<div class="tm-day-info"><div class="tm-kicker">{safe(day["date"])}</div>'
        f"<h3>{safe(day.get('description') or '行程安排')}</h3>"
        f'<div class="tm-subtle">{safe(day.get("transportation", ""))} · 交通预计 {money(day["transport_cost"])}</div></div>'
    )
    hotel = day.get("hotel", {})
    if hotel.get("name"):
        with st.container(border=True):
            st.caption("住宿")
            st.text(hotel["name"])
            details = [f"{money(hotel['estimated_cost'])}/晚"]
            if hotel.get("rating"):
                details.append(f"评分 {hotel['rating']}")
            if hotel.get("address"):
                details.append(str(hotel["address"]))
            st.text(" · ".join(details))

    html('<div class="tm-kicker">景点</div>')
    for attraction in day["attractions"]:
        ticket = attraction.get("ticket_price", 0)
        if attraction.get("transfer"):
            st.caption("↓ " + attraction["transfer"])
        if attraction.get("lunch_before"):
            st.caption("此处预留午餐 60 分钟")
        details = [
            attraction.get("slot"),
            f"游玩约 {attraction['visit_duration']} 分钟" if attraction.get("visit_duration") else None,
            f"预计门票 {money(ticket)}",
        ]
        with st.container(border=True):
            html(
                f"<strong>{safe(attraction.get('name') or '景点')}</strong>"
                f'<p class="tm-stop-meta">{" · ".join(safe(item) for item in details if item)}</p>'
            )
            if attraction.get("hours"):
                st.text("开放信息 · " + attraction["hours"])
            if attraction.get("hours_unverified"):
                st.caption("开放时段待核实")
            if "locality" in attraction and not attraction["locality"]:
                st.caption("高德未返回所属城市，请核对地址")
            for key in ("address", "description"):
                if attraction.get(key):
                    st.text(str(attraction[key]))

    meals = day.get("meals", [])
    if meals:
        html('<div class="tm-kicker">餐饮推荐</div>')
        cells = "".join(
            f"<div><span>{MEAL_LABELS.get(meal.get('type'), '餐饮')}</span>"
            f"<strong>{safe(meal.get('name', '待定'))}</strong>"
            f"<span>{money(meal.get('estimated_cost', 0))}</span></div>"
            for meal in meals
        )
        html(f'<div class="tm-grid tm-weather">{cells}</div>')


def show_plan(plan):
    days = plan["days"]
    mode = "在线规划" if plan.get("meta") else "离线示例"
    city = safe(str(plan.get("city") or "目的地").removesuffix("（离线示例）"))
    html(
        f'<div class="tm-result-heading"><div class="tm-kicker">{mode} · {len(days)} 天</div>'
        f"<h2>{city}旅行计划</h2>"
        f'<div class="tm-subtle">{safe(plan["start_date"])} 至 {safe(plan["end_date"])}</div></div>'
    )
    show_budget(plan["budget"])
    meta = plan.get("meta")
    if meta:
        goal = f" · 总预算上限 {money(meta['cap'])}" if meta["cap"] else ""
        st.caption(
            f"{meta['people']} 人 · {meta['pace']}节奏{goal} · 生成于 {meta['generated'][5:16].replace('T', ' ')} 北京时间"
        )
        st.caption(meta["notice"])
        if meta["warnings"] or meta["sources"]:
            with st.expander("数据来源与待确认事项", expanded=bool(meta["warnings"])):
                for warning in meta["warnings"]:
                    st.text("• " + warning)
                for key, when in meta["sources"].items():
                    st.caption(f"{SOURCE_LABELS[key]} · {when}")
    if meta and meta.get("degraded"):
        st.info("部分地图查询未完成，已保留可用行程。稍后可在「查询与隐私」勾选「强制刷新相同计划」重新查询。")
    show_weather(plan.get("weather_info", []))
    html('<div class="tm-section">每日行程</div>')
    tabs = st.tabs([f"第 {index} 天 · {day['date'][-5:]}" for index, day in enumerate(days, 1)])
    for tab, day in zip(tabs, days, strict=True):
        with tab:
            show_day(day)
    suggestions = plan.get("overall_suggestions", "")
    if suggestions:
        html('<div class="tm-section">旅行建议</div>')
        for tip in suggestions.replace("；", ";").split(";"):
            if tip.strip():
                st.text("• " + tip.strip())
    show_trace(st.session_state.plan_trace)
    # 文件随当前登录会话返回，不生成可独立访问的服务器媒体链接。
    data = base64.b64encode(markdown(plan).encode("utf-8")).decode("ascii")
    html(
        f'<a class="tm-download" download="{city}_旅行计划.md" href="data:text/markdown;base64,{data}">下载 Markdown</a>'
    )


def show_trace(trace):
    counts = trace["counts"]
    if counts.get("plan_reused"):
        st.info("已复用 5 分钟内的相同行程。本次未重复调用地图或模型。")
    with st.expander("规划过程"):
        st.caption(
            f"请求 {trace['id']} · {trace['ms'] / 1000:.1f} 秒 · 模型 {counts.get('model_calls', 0)} 次"
            f" · 地图工具 {counts.get('map_calls', 0)} 次 · Token {counts.get('tokens', '—')}"
        )
        if counts.get("map_retries") or counts.get("map_reused") or counts.get("discovery_retries"):
            st.caption(
                f"地图工具重试 {counts.get('map_retries', 0)} 次 · 复用查询 {counts.get('map_reused', 0)} 次"
                f" · 重新连接 {counts.get('discovery_retries', 0)} 次"
            )
        for line in trace["lines"]:
            st.text(line)
        if not trace["logging_ok"]:
            st.caption("本地诊断记录不可写，请检查项目目录权限。")


def switch_to_offline():
    st.session_state.planning_mode = "离线演示"


def inputs(today):
    html('<div class="tm-panel-title">旅行参数</div>')
    mode = st.radio("规划模式", ("离线演示", "在线规划"), horizontal=True, key="planning_mode")
    offline = mode == "离线演示"
    city, extra, hotel, pace = "杭州", "", "中档型酒店", "适中"
    people, cap, transport, prefs, remote, force = 1, 0, ("公共交通",), (), False, False
    if offline:
        st.caption("杭州固定样例 · 可改日期，不调用地图和模型。")
    else:
        city = st.text_input("目的地城市", max_chars=30, placeholder="例如合肥、杭州、成都")
    left, right = st.columns(2)
    with left:
        start = st.date_input("开始日期", value=today, min_value=today)
    with right:
        end = st.date_input("结束日期", value=today, min_value=today)
    if start and end and start <= end:
        st.caption(f"共 {(end - start).days + 1} 天，含起止日期")
    if not offline:
        left, right = st.columns(2)
        with left:
            people = st.number_input("同行人数", min_value=1, max_value=10, value=1)
        with right:
            cap = st.number_input(
                "全团预算（元）", min_value=0, max_value=1000000, step=100, help="0 表示不限。"
            )
        pace = st.select_slider("旅行节奏", options=list(PACE), value="适中")
        with st.expander("交通、住宿与旅行偏好"):
            transport = tuple(
                st.multiselect(
                    "交通方式",
                    TRANSPORT,
                    default=["公共交通"],
                    placeholder="至少选择一项",
                    help="首选方式用于核算景点之间的转场。",
                )
            )
            hotel = st.selectbox("住宿类型", HOTELS, index=2, disabled=start == end)
            prefs = tuple(st.multiselect("旅行偏好", PREFS, placeholder="不限，可多选"))
            extra = st.text_area(
                "补充说明", max_chars=240, placeholder="例如希望下午安排室内活动。请勿填写敏感信息。"
            )
        with st.expander("查询与隐私"):
            force = st.checkbox("强制刷新相同计划", help="默认 5 分钟内复用本会话相同结果。")
            remote = st.checkbox(
                "允许向维基媒体查询其他城市封面", help="仅发送城市名。内置封面可离线显示。"
            )
        st.caption("在线规划会将目的地和需求发送给已配置的地图与模型服务，可能产生费用。")
    spec = TripRequest(city, start, end, transport, hotel, prefs, extra, people, cap, pace)
    problem = ""
    try:
        if not start or not end:
            raise InputError("请补全出发和结束日期。")
        spec = spec.validated(today)
    except InputError as error:
        problem = str(error)
        if city.strip():
            st.warning(problem)
        else:
            st.caption("请先填写一个目的地城市。")
    submit = st.button("开始规划", type="primary", use_container_width=True, disabled=bool(problem))
    return spec, offline, submit, remote, force


def main():
    st.set_page_config(
        page_title="TravelMind · 智能旅行规划助手",
        page_icon="🧭",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    html(f"<style>{(ASSETS / 'streamlit.css').read_text(encoding='utf-8')}</style>")
    user = require_login()
    state = st.session_state
    with st.columns([4, 1])[-1]:
        st.button("退出登录", on_click=logout, use_container_width=True)
    state["client_id"] = user.uid
    header = st.empty()
    with st.container(key="workspace"):
        form_column, results_column = st.columns([1, 1.72], gap="medium")
        with form_column, st.container(key="planning_panel"):
            spec, offline, submit, remote, force = inputs(datetime.now(CST).date())
        try:
            city = clean_city(spec.city)
        except InputError:
            city = ""
        show_header(header, city, remote)
        key = (offline, spec.fingerprint())
        with results_column, st.container(key="results_panel"):
            if submit:
                progress = st.empty()
                try:
                    with st.spinner("正在生成并校验行程…"):
                        plan, trace = asyncio.run(execute(spec, offline, state, progress.caption, force))
                    state.plan_key, state.plan_trace, state.plan_data = key, trace, plan
                    state.pop("failed", None)
                except PlanningFailed as error:
                    state.failed = (key, str(error), error.trace)
                finally:
                    progress.empty()
            check_result(user)
            failed = state.get("failed")
            if failed and failed[0] == key:
                st.warning(failed[1])
                st.caption("请求编号 " + failed[2]["id"])
                show_trace(failed[2])
                if not offline:
                    st.button("切换到离线演示（杭州示例）", on_click=switch_to_offline)
                if key == state.get("plan_key"):
                    st.info("本次未生成新结果，下面保留上次成功的同条件计划。")
            elif state.get("plan_key") != key:
                show_start(offline, city, spec)
            if state.get("plan_key") == key:
                show_plan(state.plan_data)


if __name__ == "__main__":
    main()
