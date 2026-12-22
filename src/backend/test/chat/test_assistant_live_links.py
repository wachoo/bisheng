"""Live assistant answers use browser object paths, like history reloads."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from bisheng.common.chat.client import ChatClient
from bisheng.common.services.config_service import settings


async def test_live_answer_rewrites_bucket_paths_for_browser(monkeypatch):
    monkeypatch.setattr(
        type(settings),
        "get_minio_conf",
        lambda _: SimpleNamespace(public_bucket="bisheng", tmp_bucket="tmp-dir"),
    )
    frames = []
    client = ChatClient.__new__(ChatClient)
    client.client_key, client.client_id, client.chat_id, client.user_id = "key", "assistant", "chat", 7
    client.websocket = SimpleNamespace(send_json=AsyncMock(side_effect=frames.append))
    link = "/tmp-dir/" + "a" * 32 + ".docx?X-Amz-Signature=fixture"
    answer = f"Generated report: [download]({link})"

    await client.send_response("answer", "end_cover", answer)

    sent = frames[0]["message"]
    assert f"/object{link}" in sent
    assert f"]({link})" not in sent
