"""Validation, storage and lifecycle of G-WORK Desktop installers."""

import asyncio
import hashlib
import re
from typing import BinaryIO
from uuid import uuid4

from loguru import logger

from bisheng.common.errcode.dsh import (
    DshClientPackageConflictError,
    DshClientPackageDuplicateError,
    DshClientPackageInvalidError,
    DshClientPackageNotFoundError,
)
from bisheng.dsh.domain.models.client_package import DshClientPackage
from bisheng.dsh.domain.repositories.client_package import DshClientPackageRepository

# Platform -> accepted file extensions. The public page only lists these platforms.
PLATFORM_EXTENSIONS = {
    "windows": (".exe", ".msi", ".zip"),
    "macos": (".dmg", ".pkg", ".zip"),
}
# Platform -> processor builds that actually exist. macOS ships Intel and Apple
# Silicon separately; Windows only x64.
PLATFORM_ARCHES = {
    "windows": ("x64",),
    "macos": ("x64", "arm64"),
}
DEFAULT_ARCH = "x64"
PUBLIC_PLATFORMS = tuple(PLATFORM_EXTENSIONS)
# nginx (edge and frontend container) accepts at most 1024m per request body.
MAX_UPLOAD_BYTES = 1024 * 1024 * 1024
HASH_CHUNK_BYTES = 1024 * 1024
_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def _sha256_and_rewind(file: BinaryIO) -> str:
    """Hash the upload in chunks without loading the installer into memory."""
    digest = hashlib.sha256()
    file.seek(0)
    try:
        for chunk in iter(lambda: file.read(HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    finally:
        file.seek(0)
    return digest.hexdigest()


def normalize_platform(value: str) -> str:
    platform = (value or "").strip().lower()
    if platform not in PLATFORM_EXTENSIONS:
        raise DshClientPackageInvalidError()
    return platform


def normalize_arch(platform: str, value: str) -> str:
    arch = (value or "").strip().lower() or DEFAULT_ARCH
    if arch not in PLATFORM_ARCHES[platform]:
        raise DshClientPackageInvalidError()
    return arch


def normalize_version(value: str) -> str:
    version = (value or "").strip()
    if not _VERSION_PATTERN.fullmatch(version):
        raise DshClientPackageInvalidError()
    return version


def normalize_sha256(value: str | None) -> str | None:
    if value is None:
        return None
    digest = value.strip().lower()
    if not digest:
        return None
    if not _SHA256_PATTERN.fullmatch(digest):
        raise DshClientPackageInvalidError()
    return digest


def normalize_file_name(value: str) -> str:
    name = (value or "").strip()
    if (
        not name
        or len(name) > 255
        or "/" in name
        or "\\" in name
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise DshClientPackageInvalidError()
    return name


def validate_upload(platform: str, arch: str, version: str, file_name: str, size: int) -> tuple[str, str, str, str]:
    platform = normalize_platform(platform)
    arch = normalize_arch(platform, arch)
    version = normalize_version(version)
    file_name = normalize_file_name(file_name)
    if size <= 0 or size > MAX_UPLOAD_BYTES:
        raise DshClientPackageInvalidError()
    if not file_name.lower().endswith(PLATFORM_EXTENSIONS[platform]):
        raise DshClientPackageInvalidError()
    return platform, arch, version, file_name


class DshClientPackageStorage:
    """Thin adapter over the shared MinIO client; keeps the service testable."""

    def put(self, object_key: str, file: BinaryIO, size: int) -> None:
        from bisheng.core.storage.minio.minio_manager import get_minio_storage_sync

        client = get_minio_storage_sync()
        client.put_object_sync(
            bucket_name=client.bucket,
            object_name=object_key,
            file=file,
            content_type="application/octet-stream",
            length=size,
        )

    def open_stream(self, object_key: str):
        from bisheng.core.storage.minio.minio_manager import get_minio_storage_sync

        client = get_minio_storage_sync()
        return client.download_object_sync(bucket_name=client.bucket, object_name=object_key)

    def remove(self, object_key: str) -> None:
        from bisheng.core.storage.minio.minio_manager import get_minio_storage_sync

        client = get_minio_storage_sync()
        client.remove_object_sync(bucket_name=client.bucket, object_name=object_key)


class DshClientPackageService:
    def __init__(self, repository=None, storage=None):
        self.repository = repository if repository is not None else DshClientPackageRepository()
        self.storage = storage if storage is not None else DshClientPackageStorage()

    async def list_public(self) -> list[DshClientPackage]:
        rows = await self.repository.list(published_only=True)
        return [row for row in rows if row.platform in PUBLIC_PLATFORMS]

    async def list_admin(self) -> list[DshClientPackage]:
        return await self.repository.list(published_only=False)

    async def check_update(
        self, *, platform: str, arch: str, current_sha256: str | None = None
    ) -> tuple[DshClientPackage | None, bool]:
        platform = normalize_platform(platform)
        arch = normalize_arch(platform, arch)
        current = normalize_sha256(current_sha256)
        row = await self.repository.latest_published(platform=platform, arch=arch)
        if row is None:
            return None, False
        # The stored digest is the update identity; the version label is metadata only.
        return row, current is None or row.sha256 != current

    async def upload(
        self, *, platform: str, arch: str, version: str, file_name: str, size: int, file: BinaryIO
    ) -> DshClientPackage:
        platform, arch, version, file_name = validate_upload(platform, arch, version, file_name, size)
        sha256 = await asyncio.to_thread(_sha256_and_rewind, file)
        if await self.repository.get_by_sha256(sha256) is not None:
            raise DshClientPackageDuplicateError()
        package_id = uuid4().hex
        object_key = f"client-packages/{package_id}/{file_name}"
        await asyncio.to_thread(self.storage.put, object_key, file, size)
        try:
            return await self.repository.create(
                id=package_id,
                platform=platform,
                arch=arch,
                version=version,
                file_name=file_name,
                object_key=object_key,
                size=size,
                sha256=sha256,
            )
        except Exception:
            # A row that never landed must not leave a downloadable orphan behind.
            await self._remove_quietly(object_key)
            raise

    async def has_published_conflict(self, row: DshClientPackage) -> bool:
        return await self.repository.has_published_version_conflict(
            platform=row.platform,
            arch=row.arch,
            version=row.version,
            exclude_id=row.id,
        )

    async def set_published(self, package_id: str, published: bool) -> DshClientPackage:
        row = await self.repository.get(package_id)
        if row is None:
            raise DshClientPackageNotFoundError()
        if published and await self.has_published_conflict(row):
            raise DshClientPackageConflictError()
        updated = await self.repository.set_published(package_id, published)
        if updated is None:
            raise DshClientPackageNotFoundError()
        return updated

    async def delete(self, package_id: str) -> DshClientPackage:
        row = await self.repository.delete(package_id)
        if row is None:
            raise DshClientPackageNotFoundError()
        await self._remove_quietly(row.object_key)
        return row

    async def open_download(self, package_id: str):
        row = await self.repository.get(package_id)
        if row is None or not row.published:
            raise DshClientPackageNotFoundError()
        stream = await asyncio.to_thread(self.storage.open_stream, row.object_key)
        return row, stream

    async def _remove_quietly(self, object_key: str) -> None:
        try:
            await asyncio.to_thread(self.storage.remove, object_key)
        except Exception:
            # Best effort: the database row is the access boundary, so an orphan
            # object is unreachable and only costs storage.
            logger.opt(exception=True).warning("failed to remove client package object {}", object_key)
