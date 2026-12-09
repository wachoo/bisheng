from bisheng.database.models.app import App
from bisheng.database.models.flow import FlowDao
from bisheng.core.context.tenant import set_visible_tenant_ids

from .conftest import ROOT_TENANT_ID, SUB_TENANT_ID


def test_remote_app_projection_uses_its_own_type():
    query = FlowDao._build_apps_subquery()
    assert "app.app_kind" in str(query)


async def test_square_projection_hides_stopped_and_other_tenant_remote_apps(build_list_env, tenant_scope):
    tenant_scope(SUB_TENANT_ID)
    set_visible_tenant_ids({ROOT_TENANT_ID, SUB_TENANT_ID})
    owned = build_list_env.seed_app(name="active", tenant_id=SUB_TENANT_ID, app_kind="remote_dify")
    build_list_env.seed_app(
        name="stopped", state="stopped", tenant_id=SUB_TENANT_ID, app_kind="remote_dify"
    )
    build_list_env.seed_app(name="root", tenant_id=ROOT_TENANT_ID, app_kind="remote_dify")
    hosted = build_list_env.seed_app(name="normal-hosted", state="stopped", tenant_id=ROOT_TENANT_ID)

    rows, _ = await FlowDao.aget_all_apps(
        app_state_in={"online", "stopped"},
        remote_app_tenant_id=SUB_TENANT_ID,
        enabled_flow_types={35, 40},
    )
    by_id = {row["id"]: row for row in rows}
    assert set(by_id) == {owned.id, hosted.id}
    assert by_id[owned.id]["flow_type"] == 40
    assert by_id[owned.id]["app_kind"] == "remote_dify"
    assert by_id[hosted.id]["flow_type"] == 35
    assert "webapp_url" not in by_id[owned.id]
    assert "app_kind" in App.model_fields
