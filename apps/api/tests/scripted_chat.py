"""Scripted chat model: drives OllamaReviewerModel through its real structured-output path without a live LLM."""

import asyncio
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, Field, ValidationError


class ScriptedChatModel(GenericFakeChatModel):
    """Replays `script` in order through the `with_structured_output(include_raw=True)` contract.

    Each entry is either raw model text, parsed against the requested schema the way a provider would
    (a failure lands in `parsing_error`), or an exception to raise. Every call is recorded in `calls`.
    """

    script: list[str | BaseException] = Field(default_factory=list)
    calls: list[list[BaseMessage]] = Field(default_factory=list)
    delay: float = 0.0
    active: int = 0
    max_active: int = 0

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable[Any, Any]:
        async def respond(messages: Any) -> dict[str, Any]:
            self.calls.append(list(messages))
            item = self.script[len(self.calls) - 1]
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                if self.delay:
                    await asyncio.sleep(self.delay)
            finally:
                self.active -= 1

            if isinstance(item, BaseException):
                raise item

            parsed: BaseModel | None = None
            error: Exception | None = None
            try:
                parsed = schema.model_validate_json(item)
            except ValidationError as exc:
                error = exc
            return {"raw": AIMessage(content=item), "parsed": parsed, "parsing_error": error}

        return RunnableLambda(respond)
