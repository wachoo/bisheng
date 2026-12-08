"""Preserve the exact dialing prefix when comparing authentication phone numbers."""

import re


def complete_mobile(value: object) -> str | None:
    if isinstance(value, str):
        phone = value.strip()
        if re.fullmatch(r"\+?[0-9]{5,15}", phone):
            return phone
    return None
