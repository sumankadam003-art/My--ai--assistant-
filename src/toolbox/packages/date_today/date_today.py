"""Trusted local implementation for the date_today Toolbox package.

This module is not imported by the profile loader. It becomes callable only
after a later explicit integration with Neha's trusted execution adapter.
"""
from datetime import datetime


def run(_arguments=None):
    now = datetime.now().astimezone()
    return {
        "iso_date": now.date().isoformat(),
        "timezone": now.tzname() or "local",
    }
