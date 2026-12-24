"""Turn files supplied by the assistant user into ordinary agent input."""

import asyncio
import base64
import binascii
import io
import secrets
import tempfile
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, ConfigDict, Field

MAX_FILES = 50
MAX_TEXT = 120000
MAX_IMAGE = 2 * 1024 * 1024
DEFAULT_ATTACHMENT_MAX_SIZE_MB = 10
IMAGE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "webp": "image/webp"}
TEXT_TYPES = {"txt", "md", "csv", "json", "py", "js", "ts", "sql", "yaml", "yml", "log"}
DOC_TYPES = {"pdf", "docx", "pptx", "xlsx"}


class Attachment(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    kind: Literal["document", "paste", "image", "ocr"]
    name: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4 * ((MAX_IMAGE + 2) // 3) + 40)


def check_image(raw: bytes, mime: str):
    if len(raw) > MAX_IMAGE:
        raise ValueError("单张图片上限为 2 MB，请裁剪或压缩后重试。")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if Image.MIME.get(image.format) != mime or image.width * image.height > 16000000:
                raise ValueError()
            image.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("图片无法读取，请使用有效的 PNG、JPEG 或 WebP 图片。") from exc


def model_input(question: str, raw: list):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_FILES:
        raise ValueError(f"每条消息可附带 1 至 {MAX_FILES} 项内容。")
    text = [question]
    images = []
    for value in raw:
        item = Attachment.model_validate(value)
        if item.kind == "image":
            prefix, _, encoded = item.content.partition(",")
            allowed = {f"data:{mime};base64": mime for mime in IMAGE_TYPES.values()}
            if prefix not in allowed:
                raise ValueError("图片必须来自本次上传。")
            try:
                image = base64.b64decode(encoded, validate=True)
            except binascii.Error as exc:
                raise ValueError("图片数据不完整，请重新上传。") from exc
            check_image(image, allowed[prefix])
            images.append({"type": "image_url", "image_url": {"url": item.content}})
        else:
            text.append(f"【附件：{item.name}】\n{item.content}")
    prompt = "\n\n".join(text)
    if len(prompt) > MAX_TEXT:
        raise ValueError(f"本轮文字超过 {MAX_TEXT} 字符，请分段发送。")
    return [{"type": "text", "text": prompt}, *images] if images else prompt


def vision_cache_key(user_id, model_id):
    return f"assistant:vision-check:{user_id}:{model_id}"


async def verify_vision(model, assistant, user_id):
    """Use a generated sample so the user's unsent screenshot never reaches the provider."""
    from langchain_core.messages import HumanMessage

    from bisheng.api.services.assistant_agent import AssistantAgent
    from bisheng.core.cache.redis_manager import get_redis_client

    token = "".join(secrets.choice("2346789ACDEFHKMRTXY") for _ in range(6))
    image = Image.new("RGB", (320, 96), "white")
    font = ImageFont.truetype("DejaVuSans.ttf", 46)
    ImageDraw.Draw(image).text((24, 16), token, fill="black", font=font)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    probe = AssistantAgent(assistant, "", invoke_user_id=user_id)
    await probe.init_llm()
    prompt = HumanMessage(
        content=[
            {"type": "text", "text": "Read the six characters. Reply with just the code."},
            {"type": "image_url", "image_url": {"url": url}},
        ]
    )
    try:
        result = await asyncio.wait_for(probe.llm.ainvoke([prompt]), timeout=30)
    except Exception:
        return False
    success = token in str(result.content).upper()
    if success:
        cache = await get_redis_client()
        await cache.aset(vision_cache_key(user_id, model.model_id), "verified", expiration=3600)
    return success


async def vision_allowed(model_id, executor, user_id):
    from bisheng.llm.domain.services.llm import LLMService

    if executor == "ReAct":
        return False  # This executor formats its current input into a text template.
    config = await LLMService.get_workbench_llm()
    declared = any(str(model.id) == str(model_id) and model.visual for model in config.models or []) or bool(
        config.image_read_model and str(config.image_read_model.id) == str(model_id)
    )

    if declared:
        return True
    from bisheng.core.cache.redis_manager import get_redis_client

    cache = await get_redis_client()
    return await cache.aget(vision_cache_key(user_id, model_id)) == "verified"


async def history_input(saved, agent, user_id):
    content = model_input(saved["input"], saved["assistant_attachments"])
    if not isinstance(content, list):
        return content
    if agent.llm_agent_executor != "ReAct":
        if saved.get("attachment_model_id") == agent.model_id:
            return content
        if await vision_allowed(agent.model_id, agent.llm_agent_executor, user_id):
            return content
    return content[0]["text"] + "\n[先前上传的图片在当前模型中不可读]"


async def prepare_file(upload, user_id, model, assistant, use_ocr, check_vision):
    from bisheng.common.services.config_service import settings

    name = Path((upload.filename or "").replace("\\", "/")).name[:200]
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in IMAGE_TYPES.keys() | TEXT_TYPES | DOC_TYPES:
        raise ValueError("暂不支持此格式。可上传 PDF、Office 文档、文本、代码或 PNG/JPEG/WebP 图片。")
    if ext in IMAGE_TYPES:
        limit = MAX_IMAGE
    else:
        env_conf = settings.get_from_db("env") or {}
        limit_mb = int(env_conf.get("assistant_attachment_max_size_mb") or DEFAULT_ATTACHMENT_MAX_SIZE_MB)
        limit = limit_mb * 1024 * 1024
    raw = await upload.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError(f"文件为空或超过 {limit // 1024 // 1024} MB，请重新选择。")
    kind = "document"
    if ext in IMAGE_TYPES:
        mime = IMAGE_TYPES[ext]
        check_image(raw, mime)
        direct = await vision_allowed(model.model_id, model.agent_executor_type, user_id)
        can_probe = model.agent_executor_type != "ReAct"
        if check_vision and can_probe and not direct:
            direct = await verify_vision(model, assistant, user_id)
        if direct and not use_ocr:
            return {"kind": "image", "name": name, "content": f"data:{mime};base64," + base64.b64encode(raw).decode()}
        ocr_enabled = (await settings.async_get_knowledge()).image_parser_enabled
        if not use_ocr:
            if (can_probe and not check_vision) or ocr_enabled:
                return {
                    "requires_choice": True,
                    "can_probe": can_probe and not check_vision,
                    "can_ocr": ocr_enabled,
                    "message": "当前助手尚未确认支持识图。"
                    if not check_vision
                    else "识图验证未通过，可仅提取图片文字。",
                }
            raise ValueError("当前助手无法直接识图，系统也未配置 OCR。请粘贴图片中的文字，或联系管理员检查模型配置。")
        if not ocr_enabled:
            raise ValueError("系统未配置 OCR，请粘贴图片中的文字。")
        kind = "ocr"
    if ext in TEXT_TYPES:
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ValueError("请将文本文件另存为 UTF-8 后重试。") from exc
    else:
        from bisheng.knowledge.rag.temp_file_pipeline import TempFilePipeline

        with tempfile.TemporaryDirectory() as directory:
            # The OCR loader accepts PNG but not WebP. Keep the original name on the chat card.
            parser_name = Path(name).with_suffix(".png").name if ext == "webp" else name
            path = Path(directory) / f"upload{Path(parser_name).suffix}"
            if ext == "webp":
                with Image.open(io.BytesIO(raw)) as image:
                    await asyncio.to_thread(image.save, path, format="PNG")
            else:
                path.write_bytes(raw)
            pipeline = TempFilePipeline(
                invoke_user_id=user_id, local_file_path=str(path), file_name=parser_name, split_for_retrieval=False
            )
            result = await pipeline.arun()
            content = "\n".join(doc.page_content for doc in result.documents)
    if not content.strip():
        raise ValueError("未提取到可读文字，请检查文件或改用清晰截图。")
    if len(content) > MAX_TEXT - 1024:
        raise ValueError("提取的文字过长，请拆分文档后上传。")
    return {"kind": kind, "name": name, "content": content}
