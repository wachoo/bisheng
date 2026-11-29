import base64
import io
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from PIL import Image
from starlette.datastructures import UploadFile

from bisheng.assistant.domain.services import chat_attachments as files


def image_bytes():
    data = io.BytesIO()
    Image.new("RGB", (20, 20)).save(data, format="PNG")
    return data.getvalue()


class AssistantAttachmentTest(IsolatedAsyncioTestCase):
    def prepare(self, name, content, ocr=False):
        upload = UploadFile(io.BytesIO(content), filename=name)
        model = SimpleNamespace(model_id=2, agent_executor_type="function_call")
        return files.prepare_file(upload, 4, model, None, ocr, False)

    async def test_document_and_paste_remain_text_for_both_executors(self):
        item = await self.prepare("note.md", "编号 HX73".encode())
        content = files.model_input("取编号", [item, {"name": "code", "kind": "paste", "content": "a = 1"}])
        self.assertIsInstance(content, str)
        self.assertIn("编号 HX73", content)
        self.assertIn("a = 1", content)

    async def test_vision_image_part_is_local_data(self):
        with patch.object(files, "vision_allowed", AsyncMock(return_value=True)):
            item = await self.prepare("clip.png", image_bytes())
        parts = files.model_input("看图", [item])
        self.assertEqual(parts[1]["image_url"]["url"], item["content"])
        with self.assertRaises(ValueError):
            files.model_input("看图", [{**item, "content": "https://invalid.example/image"}])

    async def test_replay_on_original_model_after_probe_cache_expires(self):
        raw = image_bytes()
        saved = {"input": "see", "attachment_model_id": 2, "assistant_attachments": [
            {"kind": "image", "name": "a.png", "content": "data:image/png;base64," + base64.b64encode(raw).decode()}
        ]}
        with patch.object(files, "vision_allowed", AsyncMock(return_value=False)) as allowed:
            same = await files.history_input(saved, SimpleNamespace(model_id=2, llm_agent_executor="function_call"), 4)
            self.assertEqual(same[1]["type"], "image_url")
            allowed.assert_not_awaited()
            switched = await files.history_input(saved, SimpleNamespace(model_id=3, llm_agent_executor="function_call"), 4)
            self.assertIn("不可读", switched)

    async def test_corrupt_and_oversize_material_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.prepare("clip.png", b"not an image")
        with self.assertRaises(ValueError):
            await self.prepare("run.exe", b"file")
        with self.assertRaises(ValueError):
            files.model_input("read", [{"kind": "paste", "name": "test", "content": "a" * 60000}])
        with self.assertRaises(ValueError):
            files.model_input("read", [{"kind": "image", "name": "x", "content": "data:image/png;base64," +
                                       base64.b64encode(b"wrong content").decode()}])

    async def test_consent_before_ocr_and_configured_parser(self):
        parser = AsyncMock(return_value="OCR marker")
        with (patch.object(files, "vision_allowed", AsyncMock(return_value=False)),
              patch("bisheng.common.services.config_service.ConfigService.async_get_knowledge",
                    AsyncMock(return_value=SimpleNamespace(image_parser_enabled=True))),
              patch("bisheng.workstation.domain.services.chat_service._extract_doc_text", parser)):
            choice = await self.prepare("clip.png", image_bytes())
            self.assertTrue(choice["can_ocr"])
            parser.assert_not_called()
            result = await self.prepare("clip.png", image_bytes(), ocr=True)
            self.assertEqual((result["kind"], result["content"]), ("ocr", "OCR marker"))
            parser.assert_awaited_once()

    async def test_text_executor_without_ocr_keeps_actionable_error(self):
        upload = UploadFile(io.BytesIO(image_bytes()), filename="clip.png")
        with patch("bisheng.common.services.config_service.ConfigService.async_get_knowledge",
                   AsyncMock(return_value=SimpleNamespace(image_parser_enabled=False))):
            with self.assertRaisesRegex(ValueError, "粘贴图片中的文字"):
                await files.prepare_file(upload, 4, SimpleNamespace(model_id=2, agent_executor_type="ReAct"),
                                         None, False, False)
