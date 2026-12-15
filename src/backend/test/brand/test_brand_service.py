import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from bisheng.brand.api.endpoints.brand import get_brand_favicon
from bisheng.brand.domain.services import brand_service
from bisheng.brand.domain.services.brand_service import BRAND_CONFIG_KEY, BrandService


def build_service(raw_value: str | None) -> tuple[BrandService, AsyncMock]:
    get_value = AsyncMock(return_value=raw_value)
    repository = SimpleNamespace(get_value=get_value)
    return BrandService(repository=repository), get_value


async def test_runtime_config_returns_builtin_brand_when_not_configured() -> None:
    service, get_value = build_service(None)

    config = await service.get_runtime_config()

    assert config["brandName"] == {"zh": "BISHENG", "en": "BISHENG"}
    assert config["assets"]["favicon"]["url"] == "/assets/bisheng/favicon.ico"
    assert "linsightAgentName" not in config
    get_value.assert_awaited_once_with(BRAND_CONFIG_KEY)


async def test_runtime_config_falls_back_to_builtin_brand_for_invalid_saved_config() -> None:
    service, _ = build_service("{invalid json")

    config = await service.get_runtime_config()

    assert config["brandName"] == {"zh": "BISHENG", "en": "BISHENG"}
    assert config["assets"]["headerLogoLight"]["url"] == "/assets/bisheng/login-logo-small.png"


async def test_runtime_config_preserves_saved_brand_and_fills_default_assets() -> None:
    saved_config = json.dumps({"brandName": {"zh": "定制品牌", "en": "Custom Brand"}})
    service, _ = build_service(saved_config)

    config = await service.get_runtime_config()

    assert config["brandName"] == {"zh": "定制品牌", "en": "Custom Brand"}
    assert config["assets"]["favicon"]["url"] == "/assets/bisheng/favicon.ico"


async def test_favicon_returns_uploaded_asset(monkeypatch) -> None:
    saved_config = json.dumps(
        {
            "assets": {
                "favicon": {
                    "relative_path": "brand-assets/favicon/abc_logo.ico",
                    "file_name": "logo.ico",
                }
            }
        }
    )
    service, _ = build_service(saved_config)
    get_object = AsyncMock(return_value=b"ico-bytes")
    monkeypatch.setattr(
        brand_service,
        "get_minio_storage",
        AsyncMock(return_value=SimpleNamespace(get_object=get_object)),
    )

    payload, media_type = await service.get_favicon()

    assert payload == b"ico-bytes"
    assert media_type == "image/x-icon"
    get_object.assert_awaited_once_with(
        bucket_name=brand_service.bisheng_settings.object_storage.minio.public_bucket,
        object_name="brand-assets/favicon/abc_logo.ico",
    )


async def test_favicon_falls_back_to_default_when_not_uploaded() -> None:
    service, _ = build_service(None)

    assert await service.get_favicon() == (None, "")


async def test_brand_favicon_endpoint_serves_uploaded_bytes() -> None:
    service = SimpleNamespace(get_favicon=AsyncMock(return_value=(b"ico-bytes", "image/x-icon")))

    response = await get_brand_favicon(service=service)

    assert response.status_code == 200
    assert response.body == b"ico-bytes"
    assert response.media_type == "image/x-icon"
    assert response.headers["cache-control"] == "no-store"


async def test_brand_favicon_endpoint_redirects_to_builtin_default() -> None:
    service = SimpleNamespace(get_favicon=AsyncMock(return_value=(None, "")))

    response = await get_brand_favicon(service=service)

    assert response.status_code == 302
    assert response.headers["location"] == "/assets/bisheng/favicon.ico"
    assert response.headers["cache-control"] == "no-store"
