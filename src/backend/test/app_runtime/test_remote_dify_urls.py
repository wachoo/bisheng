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
        "https://10.0.0.2/chat/Ab_Cd12",
        "http://10.0.0.2:443/chat/Ab_Cd12",
        "http://employee@10.0.0.2/chat/Ab_Cd12",
        "ftp://10.0.0.2/chat/Ab_Cd12",
    ):
        with pytest.raises(RemoteDifyInvalidUrlError):
            validate(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://dify.example.test/chat/Ab_Cd12",
        "https://dify.example.test:8443.evil.test/chat/Ab_Cd12",
        "http://dify.example.test:8443/chat/Ab_Cd12",
        "https://user@dify.example.test:8443/chat/Ab_Cd12",
        "https://dify.example.test:8443/chatbot/Ab_Cd12",
        "https://dify.example.test:8443/chat/",
        "https://dify.example.test:8443/chat/../admin",
        "https://dify.example.test:8443/chat/%252e%252e/admin",
        "https://dify.example.test:8443/chat/Ab%2fCd12",
        "https://dify.example.test:8443/chat\\admin/Ab_Cd12",
        "https://dify.example.test:8443/chat/Ab_Cd12#section",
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


def test_empty_sources_refuses_resolution(validate, monkeypatch):
    from bisheng.common.errcode.app_factory import RemoteDifySourcesUnavailableError
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf

    monkeypatch.setitem(settings.__dict__, "remote_dify", RemoteDifyConf())
    with pytest.raises(RemoteDifySourcesUnavailableError):
        validate("https://dify.example.test:8443/chat/Ab_Cd12")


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
