"""Repository-versioned prompt templates for chat (ADR-0009 D18, Block 3.8).

A prompt is code: it is reviewed like code, contains no secrets, and its
version is recorded on every run (``chat_runs.prompt_version``). Changing the
text requires a new version.
"""

from typing import Final

CHAT_PROMPT_VERSION: Final = "chat.llm_only.v1"
CHAT_SYSTEM_PROMPT: Final = (
    "You are the assistant of an engineering knowledge workspace. Answer the "
    "user's latest message clearly and concisely, using the conversation so far "
    "as context. If you are unsure or lack information, say so instead of "
    "guessing. You cannot browse, run tools or access documents in this mode."
)
