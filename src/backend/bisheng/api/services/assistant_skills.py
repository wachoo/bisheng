"""Adapt authorized managed bundles to the assistant's native tool interface."""

import asyncio
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from langchain_core.tools import StructuredTool

from bisheng.common.board_observation import current_observation
from bisheng.linsight.domain.services.skill_store import SkillStore
from bisheng.linsight.domain.services.user_skills import UserSkillsService
from bisheng.permission.application.identity import get_current_permission_actor


async def selected_skills(skill_ids, user_id):
    if not skill_ids:
        return []
    actor = get_current_permission_actor()
    if actor is not None and actor.subject_type == "service_account":
        from bisheng.linsight.domain.models.linsight_skill import LinsightSkillDao
        from bisheng.permission.application.business_authorization import batch_check_business_actions

        # The API resource owner is a persistence identity, not the account's personal skill directory.
        requested = set(skill_ids)
        candidates = {
            row.id: row
            for row in await LinsightSkillDao.list_enabled()
            if row.id in requested
            and row.tenant_id == actor.current_tenant_id
            and not row.owner_user_id
            and row.source != "personal"
            and row.enabled
        }
        actions = await batch_check_business_actions(
            None, actor=actor, resource_type="linsight_skill", resource_ids=candidates, actions=("visible",)
        )
        return [candidates[i] for i in skill_ids if i in candidates and "visible" in actions.get(str(i), ())]
    allowed = {row.id: row for row, _ in await UserSkillsService(user_id).records()}
    return [allowed[i] for i in skill_ids if i in allowed]


async def bind_skill_tools(rows, tools):
    store = SkillStore()
    selected = {row.name: row for row in rows}
    catalog = "\n".join(f"{row.name}: {row.display_name} — {row.description}" for row in rows)

    def read_skill(name: str, path: str = "SKILL.md") -> str:
        """Read the instructions or a referenced text file from a selected skill."""
        row = selected.get(name)
        if row is None:
            return "Skill unavailable"
        try:
            instructions = store.read_text(row.tenant_id, name, row.content_hash, path, owner_user_id=row.owner_user_id)
        except (FileNotFoundError, ValueError):
            return "Skill file unavailable"
        observation = current_observation.get()
        if observation and PurePosixPath(path.replace("\\", "/")) == PurePosixPath("SKILL.md"):
            observation.record("skill", row.id, "entered", f"skill:{row.id}")
        return instructions

    workspace = None
    interpreter = next((tool for tool in tools if tool.name == "bisheng_code_interpreter"), None)
    if interpreter:
        workspace = TemporaryDirectory(prefix="assistant-skills-")

        def stage():
            for row in rows:
                source = store.materialize(row.tenant_id, row.name, row.content_hash, owner_user_id=row.owner_user_id)
                shutil.copytree(source, Path(workspace.name, "skills", row.name))

        try:
            await asyncio.to_thread(stage)
        except BaseException:
            workspace.cleanup()
            raise
        interpreter.executor.local_sync_path = workspace.name
        interpreter.executor.assistant_skill_outputs = True

    tools.append(
        StructuredTool.from_function(
            read_skill,
            name="read_assistant_skill",
            description="Read SKILL.md before using a matching skill. Read referenced files by relative path. "
            "Use the code interpreter to create the requested file in this turn. Successful file_list outputs are attached to the final answer automatically. Do not transcribe signed URL parameters. Available skills:\n"
            + catalog,
        )
    )
    return workspace
