"""所有规划页面统一使用此登录入口。会话只保存在 Streamlit 服务端。"""

import sqlite3

import streamlit as st

import accounts
from hero_images import local_cover


def logout():
    st.session_state.clear()


def require_login():
    try:
        previous = st.session_state.get("_login")
        user = accounts.validate(previous)
        if user is not None:
            st.session_state["_login"] = user
            return user
        if previous is not None:
            logout()
            st.warning("会话已过期或账号状态已变化，请重新登录。")
        with st.container(key="entry"):
            left, right = st.columns([1.12, 1], gap="large")
            with left:
                cover = local_cover("杭州")
                image = (
                    f"background-image:linear-gradient(0deg,#072f29ed,transparent 85%),url('{cover.data_uri}')"
                    if cover
                    else ""
                )
                st.markdown(
                    f"""<section class="tm-welcome" style="{image}">
                        <div class="tm-brand"><span class="tm-brand-mark">↗</span> TravelMind</div>
                        <div><h1>从这里出发</h1>
                        <p>把想去的地方，变成一天一天的行程。</p></div></section>""",
                    unsafe_allow_html=True,
                )
            with right, st.container(key="signin"):
                st.subheader("登录旅行助手")
                st.caption("使用管理员为你创建的账号。")
                with st.form("signin", clear_on_submit=True, border=False):
                    name = st.text_input("账号", max_chars=32, autocomplete="username")
                    password = st.text_input(
                        "密码", type="password", max_chars=128, autocomplete="current-password"
                    )
                    submitted = st.form_submit_button("登录", type="primary", use_container_width=True)
                if submitted:
                    try:
                        user = accounts.authenticate(name, password)
                    except accounts.TemporarilyBusy:
                        st.warning("尝试次数较多或系统繁忙，请稍后再试。")
                    else:
                        if user:
                            logout()
                            st.session_state["_login"] = user
                            st.rerun()
                        st.error("账号或密码不正确，或账号已停用。")
                st.caption("30 分钟无操作后需重新登录。共用电脑请及时退出。")
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        logout()
        st.error("登录服务暂不可用，请联系管理员检查账号库。")
    st.stop()


def check_result(user):
    try:
        if accounts.validate(user):
            return
    except (OSError, sqlite3.Error):
        pass
    logout()
    st.rerun()
