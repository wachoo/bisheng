from bisheng.common.services.commercial_features import runtime, supported


def is_commercial() -> bool:
    """Determine if the current version is a commercial version"""
    return supported()["dashboard"] and runtime()["dashboard_pro"]
