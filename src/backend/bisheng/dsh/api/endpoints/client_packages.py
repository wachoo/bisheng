"""Admin management and public download of G-WORK Desktop installers."""

import re
from collections import Counter
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.dsh import DshClientPackageInvalidError
from bisheng.common.schemas.api import resp_200
from bisheng.dsh.domain.models.client_package import DshClientPackage
from bisheng.dsh.domain.services.client_package import DEFAULT_ARCH, DshClientPackageService

router = APIRouter()


def client_package_service() -> DshClientPackageService:
    return DshClientPackageService()


class ClientPackageUpdate(BaseModel):
    published: bool | None = None
    platform: str | None = None
    arch: str | None = None
    version: str | None = None
    changelog: str | None = None


def _view(row: DshClientPackage, *, admin: bool, has_published_conflict: bool = False) -> dict:
    data = {
        "id": row.id,
        "platform": row.platform,
        "arch": row.arch,
        "version": row.version,
        "file_name": row.file_name,
        "size": row.size,
        "sha256": row.sha256,
        "changelog": row.changelog,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "download_url": f"/api/v1/client-packages/{row.id}/download" if row.published else None,
    }
    if admin:
        data["published"] = row.published
        data["created_at"] = row.created_at.isoformat()
        data["has_published_conflict"] = has_published_conflict
    return data


def _attachment_header(file_name: str) -> str:
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", file_name.encode("ascii", "ignore").decode()).strip()
    return f"attachment; filename=\"{ascii_name or 'download'}\"; filename*=UTF-8''{quote(file_name, safe='')}"


async def _uploaded_size(upload: UploadFile) -> int:
    if upload.size is not None:
        return upload.size
    await upload.seek(0)
    upload.file.seek(0, 2)
    size = upload.file.tell()
    await upload.seek(0)
    return size


@router.get("/client-packages")
async def public_client_packages(
    response: Response,
    service: DshClientPackageService = Depends(client_package_service),
):
    response.headers["Cache-Control"] = "no-store"
    rows = await service.list_public()
    return resp_200([_view(row, admin=False) for row in rows])


@router.get("/client-packages/latest")
async def public_client_package_latest(
    response: Response,
    platform: str = Query(...),
    arch: str = Query(DEFAULT_ARCH),
    current_sha256: str | None = Query(default=None),
    current_version: str | None = Query(default=None),
    service: DshClientPackageService = Depends(client_package_service),
):
    response.headers["Cache-Control"] = "no-store"
    row, has_update = await service.check_update(
        platform=platform,
        arch=arch,
        current_sha256=current_sha256,
        current_version=current_version,
    )
    return resp_200(
        {
            "has_update": has_update,
            "package": _view(row, admin=False) if row is not None else None,
        }
    )


@router.get("/client-packages/{package_id}/download")
async def public_client_package_download(
    package_id: str,
    service: DshClientPackageService = Depends(client_package_service),
):
    row, stream = await service.open_download(package_id)

    def chunks():
        try:
            yield from stream.stream(1024 * 1024)
        finally:
            stream.close()
            stream.release_conn()

    headers = {
        "Content-Disposition": _attachment_header(row.file_name),
        "Content-Length": str(row.size),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if row.sha256:
        headers["X-Checksum-Sha256"] = row.sha256
    return StreamingResponse(
        chunks(),
        media_type="application/octet-stream",
        headers=headers,
    )


@router.get("/dsh/admin/client-packages")
async def admin_client_packages(
    response: Response,
    user=Depends(UserPayload.get_admin_user),
    service: DshClientPackageService = Depends(client_package_service),
):
    response.headers["Cache-Control"] = "no-store"
    rows = await service.list_admin()
    published_versions = Counter((row.platform, row.arch, row.version) for row in rows if row.published)
    return resp_200(
        [
            _view(
                row,
                admin=True,
                has_published_conflict=(
                    published_versions[(row.platform, row.arch, row.version)] - (1 if row.published else 0)
                )
                > 0,
            )
            for row in rows
        ]
    )


@router.post("/dsh/admin/client-packages")
async def admin_upload_client_package(
    platform: str = Form(...),
    version: str = Form(...),
    arch: str = Form(DEFAULT_ARCH),
    file: UploadFile = File(...),
    user=Depends(UserPayload.get_admin_user),
    service: DshClientPackageService = Depends(client_package_service),
):
    try:
        size = await _uploaded_size(file)
        row = await service.upload(
            platform=platform,
            arch=arch,
            version=version,
            file_name=file.filename or "",
            size=size,
            file=file.file,
        )
        return resp_200(_view(row, admin=True, has_published_conflict=await service.has_published_conflict(row)))
    finally:
        await file.close()


@router.patch("/dsh/admin/client-packages/{package_id}")
async def admin_update_client_package(
    package_id: str,
    body: ClientPackageUpdate,
    user=Depends(UserPayload.get_admin_user),
    service: DshClientPackageService = Depends(client_package_service),
):
    has_changelog = "changelog" in body.model_fields_set
    has_meta = body.platform is not None or body.arch is not None or body.version is not None or has_changelog
    if not has_meta and body.published is None:
        raise DshClientPackageInvalidError()
    row = None
    if has_meta:
        row = await service.update_metadata(
            package_id,
            platform=body.platform,
            arch=body.arch,
            version=body.version,
            changelog=body.changelog,
            changelog_provided=has_changelog,
        )
    if body.published is not None:
        row = await service.set_published(package_id, body.published)
    return resp_200(_view(row, admin=True, has_published_conflict=await service.has_published_conflict(row)))


@router.delete("/dsh/admin/client-packages/{package_id}")
async def admin_delete_client_package(
    package_id: str,
    user=Depends(UserPayload.get_admin_user),
    service: DshClientPackageService = Depends(client_package_service),
):
    await service.delete(package_id)
    return resp_200(None)
