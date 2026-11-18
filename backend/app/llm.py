"""Chat model factory. Agents receive a factory so tests can inject fakes."""

from typing import Literal, Protocol

from langchain_core.language_models import BaseChatModel

from app.config import get_settings

Role = Literal["reasoning", "specialist"]


class LLMFactory(Protocol):
    def __call__(self, role: Role, *, streaming: bool = False) -> BaseChatModel: ...


def openai_llm(role: Role, *, streaming: bool = False) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    s = get_settings()
    if s.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return ChatOpenAI(
        model=s.openai_reasoning_model if role == "reasoning" else s.openai_specialist_model,
        api_key=s.openai_api_key,
        temperature=0.2 if role == "reasoning" else 0.0,
        streaming=streaming,
        stream_usage=True,
        timeout=60,
        max_retries=2,
    )
