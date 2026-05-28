"""Single shared-password gate for the Streamlit app.

In deployment the real security boundary is the network (e.g. a private tunnel or
local-only binding); this password is defence-in-depth. We compare in constant time
and never log the value.
"""
from __future__ import annotations

import hmac

import streamlit as st


def _password_matches(entered: str, expected: str) -> bool:
    """Constant-time comparison (avoids timing leaks). Empty input never matches."""
    if not entered:
        return False
    return hmac.compare_digest(entered.encode("utf-8"), expected.encode("utf-8"))


def require_password(app_password: str) -> bool:
    """Gate the page. Returns True once unlocked (remembered for the browser session);
    otherwise renders a password prompt and returns False."""
    if st.session_state.get("authed") is True:
        return True

    st.title("prebuy")
    st.caption("Enter the app password to continue.")
    entered = st.text_input("Password", type="password", key="pw_input")
    if st.button("Unlock", key="pw_unlock"):
        if _password_matches(entered, app_password):
            st.session_state["authed"] = True
            st.rerun()
        else:
            st.error("Wrong password.")
    return False
