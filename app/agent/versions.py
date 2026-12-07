"""Agent versions: AGENT_VERSION picks the prompt file and the tool set (nothing else).

v1 is the baseline (and the `previous` model for rollback), v2 is the candidate. A plain dict
is enough: version -> (prompt name, tool schemas, executor). Every executor has the same
signature, execute(name, args, db_path, today, messages) -> dict; v1 ignores `messages`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.agent import tools, tools_v2


@dataclass(frozen=True)
class AgentVersion:
    prompt: str                # file app/prompts/<prompt>.md
    tools: list[dict]          # OpenAI-style tool schemas shown to the model
    execute: Callable[[str, dict, str, str, list[dict]], dict]


VERSIONS = {
    "v1": AgentVersion("v1", tools.TOOLS, lambda name, args, db, today, messages: tools.execute_tool(name, args, db, today)),
    "v2": AgentVersion("v2", tools_v2.TOOLS_V2, tools_v2.execute_tool),
}


def get_version(name: str) -> AgentVersion:
    if name not in VERSIONS:
        raise ValueError(f"AGENT_VERSION должен быть одним из {sorted(VERSIONS)}, а не {name!r}")
    return VERSIONS[name]
