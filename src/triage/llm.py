"""The only file that talks to an AI provider. `ask` is for language models, which both providers
accept in the same form. `judge` is for decision models, where each has its own form. `embed` is for
embedding models, which turn a text into numbers for the vector search."""

import time
from collections.abc import Callable
from typing import Any, Protocol

import openai

from triage.models import Shape
from triage.settings import load_key

OLLAMA = "https://ollama.com/v1", "OLLAMA_API_KEY"
GOOGLE = "https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"
GOOGLE_DECISIONS = "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY"
MAX_TOKENS = 8000  # for one reply, including the model's thinking
DIMENSIONS = 768  # numbers in one vector; Google recommends it as almost as good as the full 3072


class Unavailable(Exception):
    """The provider gave no reply: a missing key, an error or a timeout."""


class Reply(Shape):
    model: str
    message: dict[str, Any]  # exactly as it came, because it must be sent back in a follow-up
    tokens_in: int
    tokens_out: int
    ms: float
    saved: bool = False      # replayed from an earlier run


class Ask(Protocol):
    def __call__(self, model: str, messages: list[dict], tools: list[dict],
                 timeout_s: float) -> Reply: ...


class Judge(Protocol):
    def __call__(self, model: str, facts: str, questions: dict[str, dict],
                 timeout_s: float) -> Reply: ...


class Embed(Protocol):
    def __call__(self, model: str, texts: list[str], timeout_s: float) -> Reply: ...


def ask(model: str, messages: list[dict], tools: list[dict], timeout_s: float) -> Reply:
    def send(client: openai.OpenAI, _: str) -> tuple[dict, Any, Any]:
        answer = client.chat.completions.create(
            model=model, messages=messages, tools=tools, max_completion_tokens=MAX_TOKENS)
        return (answer.choices[0].message.model_dump(exclude_none=True),
                getattr(answer.usage, "prompt_tokens", 0),
                getattr(answer.usage, "completion_tokens", 0))
    return _call(model, GOOGLE if model.startswith("gemini") else OLLAMA, timeout_s, send)


def judge(model: str, facts: str, questions: dict[str, dict], timeout_s: float) -> Reply:
    """Chooses among given options and says how probable each one is. It writes no text."""
    google = model.startswith("gemini")

    def send(client: openai.OpenAI, key: str) -> tuple[dict, Any, Any]:
        # Google refuses the usual Authorization header here.
        headers = {"x-goog-api-key": key, "Authorization": openai.Omit()} if google else {}
        answer = client.post(
            "/decisions" if google else "/systemone", cast_to=object, options={"headers": headers},
            body={"model": model, "input" if google else "state": facts, "questions": questions})
        usage = answer.get("usage")
        tokens = usage.get("total_input_tokens" if google else "input_tokens") \
            if isinstance(usage, dict) else 0
        return {"answers": answer["answers"]}, tokens, 0
    return _call(model, GOOGLE_DECISIONS if google else OLLAMA, timeout_s, send)


def embed(model: str, texts: list[str], timeout_s: float) -> Reply:
    """One vector for each text, in the same order. Rounded, so that saved ones stay small."""
    def send(client: openai.OpenAI, _: str) -> tuple[dict, Any, Any]:
        answer = client.embeddings.create(
            model=model, input=texts, dimensions=DIMENSIONS, encoding_format="float")
        vectors = [[round(n, 4) for n in item.embedding] for item in answer.data]
        if len(vectors) != len(texts) or len({len(v) for v in vectors} - {0}) != 1 or [] in vectors:
            raise ValueError("not one vector for each text")
        # Google sends no token count here. About four characters are one token.
        counted = getattr(answer.usage, "prompt_tokens", None)
        return {"vectors": vectors}, counted or sum(map(len, texts)) // 4, 0
    return _call(model, GOOGLE, timeout_s, send)


def _call(model: str, provider: tuple[str, str], timeout_s: float,
          send: Callable[[openai.OpenAI, str], tuple[dict, Any, Any]]) -> Reply:
    """`send` returns the message and the tokens in and out. Every failure becomes Unavailable."""
    address, key_name = provider
    key = load_key(key_name)
    if not key:
        raise Unavailable(f"{key_name} is not set in .env")
    start = time.perf_counter()
    try:
        message, tokens_in, tokens_out = send(_client(address, key, timeout_s), key)
    except openai.OpenAIError as error:
        text = str(error).replace(key, "***")
        raise Unavailable(f"{type(error).__name__}: {text}") from None
    except (AttributeError, TypeError, LookupError, ValueError):  # openai does not check the reply
        raise Unavailable("the provider sent an empty or unreadable reply") from None
    return Reply(model=model, message=message,
                 tokens_in=tokens_in if isinstance(tokens_in, int) else 0,
                 tokens_out=tokens_out if isinstance(tokens_out, int) else 0,
                 ms=round((time.perf_counter() - start) * 1000, 1))


def _client(address: str, key: str, timeout_s: float) -> openai.OpenAI:
    return openai.OpenAI(base_url=address, api_key=key, timeout=timeout_s, max_retries=1)
