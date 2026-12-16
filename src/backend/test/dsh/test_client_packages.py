"""F029: installer validation, publication and download gate."""

import hashlib
import io
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.errcode.dsh import (
    DshClientPackageConflictError,
    DshClientPackageDuplicateError,
    DshClientPackageInvalidError,
    DshClientPackageNotFoundError,
)
from bisheng.dsh.domain.models.client_package import DshClientPackage
from bisheng.dsh.domain.repositories.client_package import DshClientPackageRepository
from bisheng.dsh.domain.services.client_package import (
    MAX_CHANGELOG_LENGTH,
    MAX_UPLOAD_BYTES,
    DshClientPackageService,
    validate_upload,
)


class FakeStorage:
    def __init__(self):
        self.objects = {}

    def put(self, object_key, file, size):
        data = file.read()
        assert size == len(data)
        self.objects[object_key] = data

    def open_stream(self, object_key):
        return io.BytesIO(self.objects[object_key])

    def remove(self, object_key):
        self.objects.pop(object_key, None)


@pytest.fixture
async def packages(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'packages.sqlite'}")
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all, tables=[DshClientPackage.__table__])

    @asynccontextmanager
    async def session_scope():
        async with AsyncSession(engine) as session:
            yield session

    monkeypatch.setattr(
        "bisheng.dsh.domain.repositories.client_package.get_async_db_session",
        session_scope,
    )
    storage = FakeStorage()
    yield DshClientPackageService(DshClientPackageRepository(), storage)
    await engine.dispose()


def upload_kwargs(content: bytes = b"x" * 1024, **overrides):
    values = {
        "platform": "windows",
        "arch": "x64",
        "version": "3.1.0",
        "file_name": "G-WORK-Desktop-3.1.0.exe",
        "size": len(content),
        "file": io.BytesIO(content),
    }
    values.update(overrides)
    return values


@pytest.mark.parametrize(
    "overrides",
    [
        {"platform": "linux"},
        {"platform": "windows", "arch": "arm64"},
        {"platform": "macos", "arch": "riscv64"},
        {"version": "bad version"},
        {"file_name": "installer.txt"},
        {"size": MAX_UPLOAD_BYTES + 1},
        {"size": 0},
        {"file_name": "../escape.exe"},
    ],
)
async def test_upload_rejects_invalid_input(packages, overrides):
    with pytest.raises(DshClientPackageInvalidError):
        await packages.upload(**upload_kwargs(**overrides))


async def test_upload_starts_unpublished_and_duplicate_hash_conflicts(packages):
    row = await packages.upload(**upload_kwargs())
    assert row.published is False
    assert row.sha256 == hashlib.sha256(b"x" * 1024).hexdigest()
    assert packages.storage.objects[row.object_key] == b"x" * 1024

    with pytest.raises(DshClientPackageDuplicateError):
        await packages.upload(**upload_kwargs())
    assert len(packages.storage.objects) == 1


async def test_macos_intel_and_apple_silicon_are_distinct_builds(packages):
    intel = await packages.upload(
        **upload_kwargs(content=b"intel", platform="macos", file_name="G-WORK-Desktop-3.1.0-x64.dmg")
    )
    silicon = await packages.upload(
        **upload_kwargs(content=b"silicon", platform="macos", arch="arm64", file_name="G-WORK-Desktop-3.1.0-arm64.dmg")
    )
    assert (intel.arch, silicon.arch) == ("x64", "arm64")

    rebuilt = await packages.upload(
        **upload_kwargs(content=b"rebuilt-silicon", platform="macos", arch="arm64", file_name="again.dmg")
    )
    assert (rebuilt.arch, rebuilt.version, rebuilt.published) == ("arm64", "3.1.0", False)
    assert rebuilt.sha256 != silicon.sha256


async def test_same_version_different_hash_upload_allowed_but_publish_blocked(packages):
    old = await packages.upload(**upload_kwargs())
    await packages.set_published(old.id, True)

    new = await packages.upload(**upload_kwargs(content=b"y" * 1024, file_name="rebuilt.exe"))
    assert new.published is False
    assert new.sha256 != old.sha256
    assert await packages.has_published_conflict(new) is True
    with pytest.raises(DshClientPackageConflictError):
        await packages.set_published(new.id, True)

    await packages.set_published(old.id, False)
    assert await packages.has_published_conflict(new) is False
    published = await packages.set_published(new.id, True)
    assert published.published is True


async def test_deleting_old_version_resolves_conflict(packages):
    old = await packages.upload(**upload_kwargs())
    await packages.set_published(old.id, True)
    new = await packages.upload(**upload_kwargs(content=b"y" * 1024, file_name="rebuilt.exe"))

    await packages.delete(old.id)
    assert await packages.has_published_conflict(new) is False
    assert (await packages.set_published(new.id, True)).published is True


async def test_upload_rejects_duplicate_content_hash(packages):
    await packages.upload(**upload_kwargs())
    with pytest.raises(DshClientPackageDuplicateError):
        await packages.upload(**upload_kwargs(version="3.1.1", file_name="renamed.exe"))
    assert len(packages.storage.objects) == 1


async def test_update_check_uses_stored_sha256(packages):
    older = await packages.upload(**upload_kwargs())
    newer = await packages.upload(**upload_kwargs(content=b"y" * 1024, version="3.1.1", file_name="newer.exe"))

    assert await packages.check_update(platform="windows", arch="x64", current_sha256=older.sha256) == (None, False)

    await packages.set_published(older.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_sha256=older.sha256)
    assert (row.id, has_update) == (older.id, False)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_sha256=newer.sha256)
    assert (row.id, has_update) == (older.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64")
    assert (row.id, has_update) == (older.id, True)

    await packages.set_published(newer.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_sha256=older.sha256)
    assert (row.id, has_update) == (newer.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_sha256=newer.sha256)
    assert (row.id, has_update) == (newer.id, False)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_sha256=newer.sha256.upper())
    assert (row.id, has_update) == (newer.id, False)


async def test_update_check_rejects_invalid_sha256(packages):
    with pytest.raises(DshClientPackageInvalidError):
        await packages.check_update(platform="windows", arch="x64", current_sha256="not-a-digest")


async def test_update_check_uses_version_and_hash(packages):
    old = await packages.upload(
        **upload_kwargs(content=b"3.9.0", version="3.9.0", file_name="G-WORK-Desktop-3.9.0.exe")
    )
    new = await packages.upload(
        **upload_kwargs(content=b"3.10.0", version="3.10.0", file_name="G-WORK-Desktop-3.10.0.exe")
    )
    await packages.set_published(old.id, True)

    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.8.0")
    assert (row.id, has_update) == (old.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.9.0")
    assert (row.id, has_update) == (old.id, False)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.10.0")
    assert (row.id, has_update) == (old.id, False)
    row, has_update = await packages.check_update(
        platform="windows", arch="x64", current_version="3.9.0", current_sha256=old.sha256
    )
    assert (row.id, has_update) == (old.id, False)
    row, has_update = await packages.check_update(
        platform="windows", arch="x64", current_version="3.9.0", current_sha256=new.sha256
    )
    assert (row.id, has_update) == (old.id, True)

    await packages.set_published(new.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.9.0")
    assert (row.id, has_update) == (new.id, True)
    row, has_update = await packages.check_update(
        platform="windows", arch="x64", current_version="3.10.0", current_sha256=new.sha256
    )
    assert (row.id, has_update) == (new.id, False)
    row, has_update = await packages.check_update(
        platform="windows", arch="x64", current_version="3.10.0", current_sha256=old.sha256
    )
    assert (row.id, has_update) == (new.id, True)
    row, has_update = await packages.check_update(
        platform="windows", arch="x64", current_version="3.11.0", current_sha256=old.sha256
    )
    assert (row.id, has_update) == (new.id, False)


async def test_update_check_compares_prerelease_versions(packages):
    release_candidate = await packages.upload(
        **upload_kwargs(content=b"rc", version="3.10.0-rc.1", file_name="G-WORK-Desktop-3.10.0-rc.1.exe")
    )
    await packages.set_published(release_candidate.id, True)

    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.9.0")
    assert (row.id, has_update) == (release_candidate.id, True)
    row, has_update = await packages.check_update(platform="windows", arch="x64", current_version="3.10.0")
    assert (row.id, has_update) == (release_candidate.id, False)


async def test_update_check_rejects_invalid_version(packages):
    with pytest.raises(DshClientPackageInvalidError):
        await packages.check_update(platform="windows", arch="x64", current_version="bad version")


async def test_public_list_only_published_supported_platforms_and_delete(packages):
    windows = await packages.upload(**upload_kwargs())
    macos = await packages.upload(
        **upload_kwargs(content=b"m" * 1024, platform="macos", file_name="G-WORK-Desktop-3.1.0.dmg")
    )
    assert await packages.list_public() == []

    await packages.set_published(windows.id, True)
    await packages.set_published(macos.id, True)
    assert {row.id for row in await packages.list_public()} == {macos.id, windows.id}

    await packages.set_published(macos.id, False)
    assert [row.id for row in await packages.list_public()] == [windows.id]

    windows_key = windows.object_key
    await packages.delete(windows.id)
    assert await packages.list_public() == []
    assert windows_key not in packages.storage.objects

    with pytest.raises(DshClientPackageNotFoundError):
        await packages.delete(windows.id)


async def test_download_requires_publication(packages):
    row = await packages.upload(**upload_kwargs())
    with pytest.raises(DshClientPackageNotFoundError):
        await packages.open_download(row.id)

    await packages.set_published(row.id, True)
    downloaded, stream = await packages.open_download(row.id)
    assert downloaded.id == row.id
    assert stream.read() == b"x" * 1024


async def test_update_metadata_edits_fields_and_validates_platform_extension(packages):
    mac = await packages.upload(
        **upload_kwargs(content=b"mac", platform="macos", version="1.0.0", file_name="G-WORK-1.0.0.dmg")
    )

    updated = await packages.update_metadata(mac.id, platform="macos", arch="arm64", version="1.0.1")

    assert (updated.platform, updated.arch, updated.version) == ("macos", "arm64", "1.0.1")
    assert updated.sha256 == mac.sha256
    assert updated.object_key == mac.object_key
    with pytest.raises(DshClientPackageInvalidError):
        await packages.update_metadata(mac.id, platform="windows")


async def test_update_metadata_stores_multiline_changelog_and_can_clear_it(packages):
    row = await packages.upload(**upload_kwargs())

    updated = await packages.update_metadata(
        row.id,
        changelog="新增功能\r\n\r\n修复若干问题\r- 优化启动速度\r\n",
        changelog_provided=True,
    )
    assert updated.changelog == "新增功能\n\n修复若干问题\n- 优化启动速度"
    assert updated.sha256 == row.sha256

    # Updating other metadata without supplying changelog preserves it.
    renamed = await packages.update_metadata(row.id, version="3.1.1")
    assert renamed.changelog == updated.changelog

    cleared = await packages.update_metadata(row.id, changelog="  \n ", changelog_provided=True)
    assert cleared.changelog is None


async def test_update_metadata_rejects_oversized_changelog(packages):
    row = await packages.upload(**upload_kwargs())
    with pytest.raises(DshClientPackageInvalidError):
        await packages.update_metadata(
            row.id,
            changelog="x" * (MAX_CHANGELOG_LENGTH + 1),
            changelog_provided=True,
        )


async def test_update_metadata_blocks_new_published_conflict(packages):
    first = await packages.upload(**upload_kwargs(content=b"a" * 1024, version="3.1.0"))
    second = await packages.upload(**upload_kwargs(content=b"b" * 1024, version="3.2.0", file_name="newer.exe"))
    await packages.set_published(first.id, True)
    await packages.set_published(second.id, True)

    with pytest.raises(DshClientPackageConflictError):
        await packages.update_metadata(first.id, version="3.2.0")

    updated = await packages.update_metadata(first.id, version="3.3.0")
    assert updated.version == "3.3.0"


async def test_latest_update_check_returns_package_changelog(packages):
    from starlette.responses import Response

    from bisheng.dsh.api.endpoints.client_packages import public_client_package_latest

    row = await packages.upload(**upload_kwargs(version="3.2.0", file_name="G-WORK-Desktop-3.2.0.exe"))
    await packages.update_metadata(
        row.id,
        changelog="新增功能\n\n修复若干问题",
        changelog_provided=True,
    )
    await packages.set_published(row.id, True)

    payload = await public_client_package_latest(
        response=Response(),
        platform="windows",
        arch="x64",
        current_sha256=None,
        current_version="3.1.0",
        service=packages,
    )

    assert payload.data["has_update"] is True
    assert payload.data["package"]["version"] == "3.2.0"
    assert payload.data["package"]["changelog"] == "新增功能\n\n修复若干问题"


def test_validate_upload_normalizes_values():
    platform, arch, version, name = validate_upload(" Windows ", "", " 3.1.0 ", " G-WORK-Desktop-3.1.0.EXE ", 1)
    assert (platform, arch, version, name) == ("windows", "x64", "3.1.0", "G-WORK-Desktop-3.1.0.EXE")

    assert validate_upload(" macOS ", " ARM64 ", "3.1.0", "a.dmg", 1)[1] == "arm64"


def test_client_package_view_exposes_sha256_to_public_and_admin():
    from bisheng.dsh.api.endpoints.client_packages import _view

    row = DshClientPackage(
        id="pkg-1",
        platform="windows",
        arch="x64",
        version="3.1.0",
        file_name="G-WORK-Desktop-3.1.0.exe",
        object_key="client-packages/pkg-1/G-WORK-Desktop-3.1.0.exe",
        size=1024,
        sha256="a" * 64,
        changelog="第一段\n\n第二段",
    )

    public = _view(row, admin=False)
    assert public["sha256"] == "a" * 64
    assert public["changelog"] == "第一段\n\n第二段"
    assert "created_at" not in public
    admin = _view(row, admin=True, has_published_conflict=True)
    assert admin["sha256"] == "a" * 64
    assert admin["changelog"] == "第一段\n\n第二段"
    assert admin["has_published_conflict"] is True
