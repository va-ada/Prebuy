"""prebuy entry point — Streamlit script.

The dashboard module handles all rendering. This file is just the wiring + a
top-level error boundary for config / boot problems.
"""
from __future__ import annotations

import streamlit as st

from app.config import ConfigError, get_config
from app.logging_setup import get_logger, setup_logging
from app.ui import dashboard

setup_logging()
logger = get_logger(__name__)


def _boot() -> None:
    try:
        get_config()
    except ConfigError as e:
        st.set_page_config(page_title="prebuy", page_icon="🛒")
        st.error(f"Config error: {e}")
        st.stop()
    logger.info("startup", extra={"phase": 4, "config_loaded": True})
    dashboard.render()


_boot()
