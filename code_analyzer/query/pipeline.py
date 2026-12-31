"""Parse a source snapshot, dispatch one role and validate its answer."""

from copy import deepcopy
from functools import cached_property
from hashlib import sha256
from typing import Any

from ..agents import (BaseCodeAgent, CodeExplainerAgent, CodeRefactorAgent,
                      CodeReviewerAgent, TestGeneratorAgent)
from ..core.chat import ChatPolicy, live_client
from ..core.config import Config
from ..core.memory import ConversationMemory
from ..core.notes import ReviewNotes
from ..core.recall import ContextUsage
from ..core.runtime import StepCallback
from .request import Source, build_prompt
from .rule_engine import RuleEngine
from .verifier import Verifier

ROLES = {
    "review": CodeReviewerAgent,
    "explain": CodeExplainerAgent,
    "refactor": CodeRefactorAgent,
    "test": TestGeneratorAgent,
}


def _items(issues):
    return [item.model_dump(mode="json") for item in issues]


class CodePipeline:
    """One conversation per active role within a CLI or Web session."""

    def __init__(self, config: Config | None = None, *, llm: ChatPolicy | None = None,
                 notes: ReviewNotes | None = None):
        if config is not None:
            self.config = config
        if llm is not None:
            self.llm = llm
        self.rule_engine = RuleEngine()
        self.verifier = Verifier()
        self.notes = notes if notes is not None else ReviewNotes()
        self.last_context = ContextUsage()
        self.last_memory: ConversationMemory | None = None
        self.recall_enabled = True
        self._agents: dict[str, BaseCodeAgent] = {}
        self._document: tuple[str | None, bytes] | None = None

    @cached_property
    def config(self) -> Config:
        return Config.from_env()

    @cached_property
    def llm(self) -> ChatPolicy:
        return live_client(self.config)

    def _agent(self, task: str) -> BaseCodeAgent:
        if task not in self._agents:
            self._agents[task] = ROLES[task](config=self.config, llm=self.llm)
            self._agents[task].memory.notes = self.notes
        return self._agents[task]

    @property
    def active_roles(self) -> tuple[str, ...]:
        return tuple(self._agents)

    @property
    def reviewer_agent(self):
        return self._agent("review")

    @property
    def tester_agent(self):
        return self._agent("test")

    @property
    def refactor_agent(self):
        return self._agent("refactor")

    @property
    def explainer_agent(self):
        return self._agent("explain")

    def reset(self) -> None:
        for agent in self._agents.values():
            agent.reset()
        self._agents.clear()
        self.last_memory = None
        self.notes.clear()
        self.last_context = ContextUsage()
        self._document = None

    def new_session(self) -> "CodePipeline":
        """Share the stateless transport without reusing any prior transcript."""
        return CodePipeline(self.config, llm=self.llm)

    def run_pipeline(
        self, target: str, task_type: str = "review",
        on_step: StepCallback | None = None, source_kind: str = "auto",
        *, instructions: str = "",
    ) -> dict[str, Any]:
        def notify(event: str, **data) -> None:
            if on_step is not None:
                try:
                    on_step(event, deepcopy(data))
                except Exception:
                    # Optional observers may close while a review is running.
                    return

        def fail(message: str, error_type: str = "input_error", **extra):
            notify("pipeline_error", error=message, error_type=error_type)
            return {"success": False, "error": message, "error_type": error_type, **extra}

        if task_type not in ROLES:
            return fail("不支持的任务类型")
        if not isinstance(instructions, str):
            return fail("任务说明必须是文本")
        try:
            source = Source.load(target, source_kind, self.config.workspace_dir)
        except (ValueError, OSError, RuntimeError) as error:
            return fail(str(error))

        document = (source.filename, sha256(source.code.encode("utf-8")).digest())
        if self._document is not None and self._document != document:
            self.reset()
        self._document = document
        notify("pipeline_start", task_type=task_type, target=source.filename or "内存代码片段",
               lines=len(source.code.splitlines()))
        try:
            scan = self.rule_engine.analyze_source(source.code)
        except RecursionError:
            return fail("源码嵌套过深，无法完成静态检查")
        notify("phase1_complete", syntax_valid=scan["syntax_valid"], functions=scan["functions"],
               classes=scan["classes"], initial_issues_count=len(scan["issues"]))
        if not scan["syntax_valid"]:
            return fail(scan["error"], "syntax_error", issues=_items(scan["issues"]))

        agent = self._agent(task_type)
        prompt = build_prompt(source, task_type, instructions, scan["issues"], self.config.allow_execution)
        notify("phase2_dispatch", agent=agent.name)
        agent.memory.recall_enabled = self.recall_enabled
        answer = agent.run(prompt, on_step=on_step, focus=instructions)
        self.last_context = agent.memory.last_context
        self.last_memory = agent.memory
        if agent.last_run_status != "success":
            return fail(answer, agent.last_run_status, issues=_items(scan["issues"]))

        result = self._report(source, task_type, scan, agent.name, answer)
        notify("pipeline_finish", task_type=task_type, status="success")
        return result

    def _report(self, source: Source, task: str, scan: dict, role: str, answer: str) -> dict:
        summary, findings, warnings = answer, [], []
        if task == "review":
            parsed, warnings = self.verifier.parse_review(answer, source.code)
            summary, findings = parsed.summary, parsed.issues
        merged = self.verifier.dedup_and_sort(scan["issues"] + findings)
        return {
            "success": True,
            "task_type": task,
            "target": source.filename or "inline_code",
            "issues": _items(merged),
            "warnings": warnings,
            "phase1": {
                "syntax_valid": scan["syntax_valid"], "functions": scan["functions"],
                "classes": scan["classes"], "rule_issues": _items(scan["issues"]),
            },
            "phase2": {
                "agent_name": role, "report": summary, "raw_report": answer,
                "llm_issues": _items(findings),
            },
        }
