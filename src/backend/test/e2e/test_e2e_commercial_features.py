"""Read-only release smoke test. Never flip a shared deployment preference."""

import httpx

from test.e2e.helpers.api import API_BASE, assert_resp_200


async def test_commercial_status_matches_bootstrap():
    """AC-03, AC-14, AC-20: independent effective values agree on a stable deployment."""
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        status = await client.get(f"{API_BASE}/env/commercial-features")
        state = assert_resp_200(status)
        assert "status_message" in status.json()
        assert "no-store" in status.headers["cache-control"]
        assert set(state) == {"commercial_controls", "workbench_controls", "dashboard_pro"}
        bootstrap = await client.get(f"{API_BASE}/env")
        env = assert_resp_200(bootstrap)
        assert "status_message" in bootstrap.json()
        for key, value in state.items():
            assert type(value) is bool and env[key] is value
        assert state["commercial_controls"] == (state["workbench_controls"] and env["pro"] is True)
