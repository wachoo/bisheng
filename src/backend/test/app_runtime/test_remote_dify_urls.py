import pytest


@pytest.fixture
def validate(monkeypatch):
    from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf

    monkeypatch.setitem(
        settings.__dict__,
        "remote_dify",
        RemoteDifyConf(
            sources=[
                {
                    "origin": "https://dify.example.test:8443",
                    "webapp_path_prefixes": ["/chat/", "/workflow"],
                    "allowed_query_keys": ["locale"],
                }
            ]
        ),
    )
    return validate_remote_dify_url


def test_remote_dify_url_validator_exists():
    from bisheng.app_runtime.application import remote_dify

    assert callable(remote_dify.validate_remote_dify_url)


def test_accepts_exact_origin_and_registered_path(validate):
    url = "https://dify.example.test:8443/chat/Ab_Cd12?locale=zh-CN"
    assert validate(url) == url


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("http://114.252.44.146:12345", "redirect"),
        ("http://114.252.44.146", "redirect"),
        ("https://114.252.44.146:12345", "embed"),
        ("http://10.201.190.78", "embed"),
        ("http://10.201.190.78:12345", "embed"),
        ("http://172.16.0.1", "embed"),
        ("http://172.31.255.254", "embed"),
        ("http://172.32.0.1", "redirect"),
        ("http://192.168.0.1", "embed"),
        ("http://[fd00::1]", "embed"),
        ("http://dify.local", "embed"),
        ("http://dify.example.org", "embed"),
        ("http://[2606:4700:4700::1111]", "redirect"),
    ],
)
def test_registered_dify_open_mode_on_secure_workbench(validate, monkeypatch, origin, expected):
    from bisheng.app_runtime.application.remote_dify import classify_remote_link
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf

    monkeypatch.setitem(
        settings.__dict__,
        "remote_dify",
        RemoteDifyConf(sources=[{"origin": origin, "webapp_path_prefixes": ["/chat"]}]),
    )
    url = f"{origin}/chat/Ab_Cd12"
    assert validate(url) == url
    assert classify_remote_link(url) == expected


def test_accepts_registered_private_http_origin(validate, monkeypatch):
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf

    monkeypatch.setitem(
        settings.__dict__,
        "remote_dify",
        RemoteDifyConf(sources=[{"origin": "http://10.0.0.2:80", "webapp_path_prefixes": ["/chat"]}]),
    )
    for url in ("http://10.0.0.2/chat/Ab_Cd12", "http://10.0.0.2:80/chat/Ab_Cd12"):
        assert validate(url) == url
    for url in (
        "http://employee@10.0.0.2/chat/Ab_Cd12",
        "ftp://10.0.0.2/chat/Ab_Cd12",
    ):
        with pytest.raises(RemoteDifyInvalidUrlError):
            validate(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://dify.example.test:8443.evil.test/chat/Ab_Cd12",
        "javascript:alert(1)",
        "https://portal.example/index#access_token=private",
        "https://portal.example/index#/login?pwd=private",
        "https://portal.example/index?continue=javascript%3Aalert(1)",
        "https://portal.example/index#/router?api_key=private",
        "https://portal.example/index?%74oken=private",
        "https://portal.example/index?next=https%3A%2F%2Fother.test%2F%3Ftoken%3Dprivate",
        "https://portal.example/index#<iframe>",
        "https://portal.example/a%0ab",
        "https://portal.example/%xx",
        "https://portal.example/%2E%2E/a",
        "https://0x7f000001/",
        "https://someone:pass@portal.example/",
        "https://user@dify.example.test:8443/chat/Ab_Cd12",
        "https://dify.example.test:8443/chat/../admin",
        "https://dify.example.test:8443/chat/%252e%252e/admin",
        "https://dify.example.test:8443/chat/Ab%2fCd12",
        "https://dify.example.test:8443/chat\\admin/Ab_Cd12",
        "https://dify.example.test:8443/chat/Ab_Cd12?token=private",
        "https://dify.example.test:8443/chat/Ab_Cd12?locale=en&locale=zh",
        "https://dify.example.test:8443/chat/Ab_Cd12?locale=en%0a",
    ],
)
def test_rejects_unapproved_and_ambiguous_urls(validate, url):
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError

    with pytest.raises(RemoteDifyInvalidUrlError) as error:
        validate(url)
    assert url not in str(error.value)


@pytest.mark.parametrize(
    ("url", "mode"),
    [
        ("https://dify.example.test:8443/chat/Ab_Cd12?locale=zh", "embed"),
        ("https://dify.example.test:8443/workflow/Ab_Cd12", "embed"),
        ("https://dify.example.test:8443/chat/Ab_Cd12?lang=zh", "redirect"),
        ("https://dify.example.test:8443/chat/Ab_Cd12#section", "redirect"),
        ("https://dify.example.test:8443/chat/", "redirect"),
        ("https://dify.example.test:8443/chat/Ab_Cd12/admin", "redirect"),
        ("https://dify.example.test:8443/chatbot/Ab_Cd12", "redirect"),
        ("https://dify.example.test:8443/app/123/configuration", "redirect"),
        ("https://dify.example.test/chat/Ab_Cd12", "redirect"),
        ("http://dify.example.test:8443/chat/Ab_Cd12", "redirect"),
        ("http://10.0.0.2:443/chat/Ab_Cd12", "redirect"),
        ("https://portal.example/入口?lang=zh#/docs/1?name=登记", "redirect"),
        ("https://portal.example/docs#code", "redirect"),
        ("https://other.example", "redirect"),
    ],
)
def test_classifies_valid_links_without_rewriting(validate, url, mode):
    from bisheng.app_runtime.application.remote_dify import classify_remote_link

    assert validate(url) == url
    assert classify_remote_link(url) == mode


def test_empty_sources_allow_redirects_but_honor_explicit_disable(validate, monkeypatch):
    from bisheng.app_runtime.application.remote_dify import classify_remote_link
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf

    monkeypatch.setitem(settings.__dict__, "remote_dify", RemoteDifyConf(disabled_hosts=["Denied.example"]))
    assert classify_remote_link("https://dify.example.test:8443/chat/Ab_Cd12") == "redirect"
    for host in ["denied.example", "x.denied.example:8081"]:
        with pytest.raises(RemoteDifyInvalidUrlError):
            validate(f"https://{host}/docs")


def test_ingress_sources_are_applied_to_default_settings(monkeypatch):
    from bisheng.core.config.settings import Settings

    monkeypatch.setenv(
        "BS_REMOTE_DIFY_ORIGINS",
        "http://one.example.test:80 https://one.example.test:443 https://two.example.test:8443",
    )
    settings = Settings()

    assert [source.origin for source in settings.remote_dify.sources] == [
        "http://one.example.test",
        "https://one.example.test",
        "https://two.example.test:8443",
    ]
    assert "/chat" in settings.remote_dify.sources[0].webapp_path_prefixes


def test_yaml_sources_must_match_ingress_sources(monkeypatch):
    from pydantic import ValidationError

    from bisheng.core.config.settings import Settings

    monkeypatch.setenv("BS_REMOTE_DIFY_ORIGINS", "https://one.example.test")
    with pytest.raises(ValidationError, match=r"remote_dify\.sources must match"):
        Settings(
            remote_dify={
                "sources": [
                    {
                        "origin": "https://two.example.test",
                        "webapp_path_prefixes": ["/chat"],
                    }
                ]
            }
        )


_SHARE = {"origin": "http://10.201.190.78:38080", "path": "/next-chats/share", "allowed_auth_params": ["auth"]}
_ROUTE = _SHARE["origin"] + _SHARE["path"]


@pytest.fixture
def trusted_share(monkeypatch):
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteLinksConf

    monkeypatch.setattr(settings, "remote_links", RemoteLinksConf(trusted_share_sources=[_SHARE]))


@pytest.mark.parametrize(
    "overrides",
    [
        {"origin": "http://*.example"},
        {"path": "/next-chats/*"},
        {"open_mode": "embed"},
        {"allowed_auth_params": []},
        {"allowed_auth_params": ["password"]},
        {"allowed_auth_params": ["api_key"]},
    ],
)
def test_invalid_share_policy_is_rejected(overrides):
    from pydantic import ValidationError

    from bisheng.core.config.remote_dify import RemoteLinksConf

    with pytest.raises(ValidationError):
        RemoteLinksConf(trusted_share_sources=[{**_SHARE, **overrides}])
    with pytest.raises(ValidationError):
        RemoteLinksConf(trusted_share_sources=[_SHARE, _SHARE])


@pytest.mark.parametrize(
    "url",
    [
        _ROUTE.replace(":38080", ""),
        _ROUTE.replace("http:", "https:"),
        _ROUTE.replace(".78:", ".79:"),
        _ROUTE + "/",
        _ROUTE + "/other",
        _ROUTE + "?auth=second&",
        _ROUTE + "?password=test&",
        _ROUTE + "?redirect=https%3A%2F%2Fother.test&",
        _ROUTE + "?%61uth=other&",
        _ROUTE + "?AUTH=test&",
    ],
)
def test_share_auth_restricted_to_exact_route_and_parameters(trusted_share, url):
    from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError

    with pytest.raises(RemoteDifyInvalidUrlError):
        validate_remote_dify_url(url + ("?" if "?" not in url else "") + "auth=example")


@pytest.mark.parametrize(
    "query",
    [
        "auth=",
        "auth=***",
        "auth=abc#fragment",
        "auth=abc%26pwd",
        "auth=abc;pwd=x",
        "auth=abc&token=t",
        "%61uth=value",
        "auth=" + "v" * 2100,
    ],
)
def test_malformed_or_oversized_share_rejected(trusted_share, query):
    from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError

    with pytest.raises(RemoteDifyInvalidUrlError):
        validate_remote_dify_url(_ROUTE + "?" + query)


def test_plain_share_survives_without_keyring_and_is_masked_even_after_revocation(trusted_share, monkeypatch):
    from bisheng.app_runtime.application.remote_dify import (
        classify_remote_link,
        display_remote_link,
        heartbeat_remote_link,
        validate_remote_dify_url,
    )
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteLinksConf

    monkeypatch.delenv("BS_SECRET_KEYS_FILE", raising=False)
    url = _ROUTE + "?shared_id=demo&from=chat&auth=sample_Test-a&theme=light"
    masked = url.replace("sample_Test-a", "***")
    assert validate_remote_dify_url(url) == url
    assert classify_remote_link(url) == "redirect"
    assert display_remote_link(url) == masked
    assert heartbeat_remote_link(url) == _ROUTE
    monkeypatch.setattr(settings, "remote_links", RemoteLinksConf())
    assert display_remote_link(url) == masked
    with pytest.raises(RemoteDifyInvalidUrlError):
        heartbeat_remote_link(url)


def test_ordinary_links_keep_query_and_dify_embed(validate):
    from bisheng.app_runtime.application.remote_dify import (
        classify_remote_link,
        display_remote_link,
        heartbeat_remote_link,
    )

    url = "https://dify.example.test:8443/chat/example?locale=en"
    assert classify_remote_link(url) == "embed"
    assert display_remote_link(url) == url
    assert heartbeat_remote_link(url + "#details") == url
