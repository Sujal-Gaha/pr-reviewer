"""LLM interfaces, specialist prompts, and model implementations."""

from pr_reviewer.llm.fake import FakeReviewerModel
from pr_reviewer.llm.ollama import OllamaReviewerModel
from pr_reviewer.llm.prompts import (
    CORRECTNESS_PROMPT,
    MAINTAINABILITY_PROMPT,
    SECURITY_PROMPT,
    SYNTHESIS_PROMPT,
    build_specialist_messages,
    build_synthesis_messages,
    get_specialist_prompt,
    split_file_diff_into_chunks,
)
from pr_reviewer.llm.protocol import ReviewerModel

__all__ = [
    "CORRECTNESS_PROMPT",
    "FakeReviewerModel",
    "MAINTAINABILITY_PROMPT",
    "OllamaReviewerModel",
    "ReviewerModel",
    "SECURITY_PROMPT",
    "SYNTHESIS_PROMPT",
    "build_specialist_messages",
    "build_synthesis_messages",
    "get_specialist_prompt",
    "split_file_diff_into_chunks",
]
