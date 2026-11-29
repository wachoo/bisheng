import json
import unittest

from langchain_core.messages import HumanMessage, ToolMessage

from bisheng.assistant.domain.services.assistant_turn import AssistantTurn

KEY = "/tmp-dir/" + "a" * 32 + ".docx"
URL = KEY + "?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=fixture"
OUTPUT = {"exitcode": 0, "file_list": [URL]}


class TestAssistantDeliverables(unittest.TestCase):
    def test_missing_or_damaged_link(self):
        turn = AssistantTurn()
        turn.record_executor_result(json.dumps(OUTPUT))
        self.assertIn(URL, turn.deliver_files("报告已生成", []))
        incorrect = "[报告](" + KEY + "?X-Amz-Algorithm=wrong)"
        self.assertEqual(turn.deliver_files(incorrect, []), "[报告](" + URL + ")")
        self.assertEqual(turn.deliver_files("[报告](" + URL + ")", []), "[报告](" + URL + ")")

    def test_repair_only_referenced_artifact_from_earlier_turn(self):
        old = ToolMessage(name="bisheng_code_interpreter", content=json.dumps(OUTPUT), tool_call_id="1")
        turn = AssistantTurn()
        self.assertEqual(turn.deliver_files("你好", [old]), "你好")
        self.assertIn(URL, turn.deliver_files("[报告](" + KEY + ")", [old]))
        untrusted = HumanMessage(content=json.dumps(OUTPUT))
        self.assertNotIn(URL, turn.deliver_files("[报告](" + KEY + ")", [untrusted]))

    def test_work_log_local_link_uses_generated_object_once(self):
        turn = AssistantTurn()
        turn.record_executor_result(OUTPUT)
        local = "[工作日志.docx](output/工作日志.docx)"
        expected = "[工作日志.docx](" + URL + ")"
        self.assertEqual(turn.deliver_files(local, []), expected)
        self.assertEqual(turn.deliver_files(local + "\n\n[下载 Word 文档](" + URL + ")", []), expected)
        self.assertEqual(turn.deliver_files(expected, []), expected)

    def test_ambiguous_artifacts_keep_verified_downloads_without_guessing_filenames(self):
        other = URL.replace("a" * 32, "b" * 32)
        turn = AssistantTurn()
        turn.record_executor_result({"exitcode": 0, "file_list": [URL, other]})
        result = turn.deliver_files("[工作日志](output/工作日志.docx) 和 [附录](output/附录.docx)", [])
        self.assertTrue(result.startswith("工作日志 和 附录"))
        self.assertNotIn("](output/", result)
        self.assertEqual((result.count(URL), result.count(other)), (1, 1))

    def test_preserve_unrelated_links_and_markdown_examples(self):
        turn = AssistantTurn()
        turn.record_executor_result(OUTPUT)
        examples = "`[示例](output/example.docx)`\n\n```md\n[示例](output/example.docx)\n```"
        examples += "\n[站点](https://example.org/output/work.docx) [资源](guide/work.docx)"
        local = "[工作日志.docx](<./output/工作 日志.docx>)"
        self.assertEqual(turn.deliver_files(examples + "\n" + local, []), examples + "\n[工作日志.docx](" + URL + ")")

    def test_ignore_errors_and_non_delivery_urls(self):
        turn = AssistantTurn()
        turn.record_executor_result({"exitcode": 1, "file_list": [URL]})
        turn.record_executor_result({"exitcode": 0, "file_list": ["//external.invalid/report.docx", "/api/admin"]})
        self.assertEqual(turn.deliver_files("失败", []), "失败")

    def test_malformed_python_in_skill_does_not_fall_back_to_shell(self):
        from unittest.mock import Mock

        from bisheng_langchain.gpts.tools.code_interpreter.local_executor import LocalExecutor

        executor = Mock(spec=LocalExecutor)
        script = 'import os\nvalue = "company "QA" note"'
        executor.assistant_skill_outputs = True
        executor.extract_code.return_value = [("unknown", script)]
        executor.infer_lang = LocalExecutor.infer_lang
        result = LocalExecutor._run_blocks(executor, script)
        self.assertNotEqual(result["exitcode"], 0)
        self.assertIn("SyntaxError", result["log"])
        self.assertIn("line 2", result["log"])
        executor.run_with_dir.assert_not_called()
