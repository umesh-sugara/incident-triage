"""The one door to the AI providers, tried against a pretend provider."""

import ast
import json
from pathlib import Path

import httpx2
import openai
import pytest

from triage import llm, settings
from triage.llm import Unavailable, _client, ask, embed, judge

SRC = Path(llm.__file__).parent
KEY = "test-key-123456"
TALK = [{"role": "user", "content": "hello"}]
TOOL = [{"type": "function", "function": {"name": "submit_result", "parameters": {"type": "object"}}}]


def completion(**message) -> dict:
    return {"id": "1", "object": "chat.completion", "created": 1, "model": "m",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": None} | message}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}}


@pytest.fixture
def provider(monkeypatch):
    """Answers every request with `provider.answer` and remembers what was asked."""
    class Pretend:
        answer = (200, completion(content="hi"))
        requests: list[httpx2.Request] = []

        def handle(self, request: httpx2.Request) -> httpx2.Response:
            self.requests.append(request)
            if isinstance(self.answer, Exception):
                raise self.answer
            status, body = self.answer
            if isinstance(body, str):
                return httpx2.Response(status, text=body, headers={"content-type": "text/html"})
            if isinstance(body, bytes):
                return httpx2.Response(status, content=body, headers={"content-type": "application/json"})
            return httpx2.Response(status, json=body)

    pretend = Pretend()
    pretend.requests = []
    settings.KEYS.write_text(f"OLLAMA_API_KEY={KEY}\nGEMINI_API_KEY={KEY}\n", encoding="utf-8")

    def client(address, key, timeout):
        pretend.timeout = timeout
        return openai.OpenAI(
            base_url=address, api_key=key, max_retries=0,
            http_client=httpx2.Client(transport=httpx2.MockTransport(pretend.handle)))
    monkeypatch.setattr(llm, "_client", client)
    return pretend


def test_the_time_limit_is_used_and_a_broken_connection_is_tried_once_more(provider):
    ask("glm-5.3-flash", TALK, TOOL, 7)
    assert provider.timeout == 7
    client = _client("https://example.test/v1", KEY, 7)
    assert (client.timeout, client.max_retries) == (7, 1)


@pytest.mark.parametrize("model, host", [
    ("deepseek-v4.1-flash:1214", "ollama.com"), ("glm-5.3-flash", "ollama.com"),
    ("gemini-3.5-flash-lite", "generativelanguage.googleapis.com"),
])
def test_each_model_goes_to_its_own_provider(provider, model, host):
    ask(model, TALK, TOOL, 5)
    [request] = provider.requests
    body = json.loads(request.content)
    assert request.url.host == host and request.url.path.endswith("/chat/completions")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert (body["model"], body["messages"], body["tools"]) == (model, TALK, TOOL)
    assert body["max_completion_tokens"] == llm.MAX_TOKENS


def test_the_reply_keeps_the_whole_message_and_counts_tokens(provider):
    call = {"id": "c1", "type": "function", "extra_content": {"google": {"thought_signature": "x"}},
            "function": {"name": "submit_result", "arguments": "{}"}}
    provider.answer = 200, completion(tool_calls=[call], reasoning="thinking")
    reply = ask("glm-5.3-flash", TALK, TOOL, 5)
    assert reply.message["tool_calls"] == [call] and reply.message["reasoning"] == "thinking"
    assert (reply.tokens_in, reply.tokens_out, reply.saved) == (120, 30, False) and reply.ms > 0


@pytest.mark.parametrize("usage", [
    None, {}, {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None}])
def test_a_reply_without_a_token_count_is_still_used(provider, usage):
    provider.answer = 200, completion(content="hi") | {"usage": usage}
    reply = ask("glm-5.3-flash", TALK, TOOL, 5)
    assert reply.message["content"] == "hi" and (reply.tokens_in, reply.tokens_out) == (0, 0)


@pytest.mark.parametrize("answer", [
    (200, "<html>Service is being updated</html>"), (200, ""), (200, []), (200, {}),
    (200, completion() | {"choices": [{"index": 0, "finish_reason": "stop", "message": None}]}),
    (200, completion() | {"choices": [None]}),
    (401, {"error": {"message": f"wrong key {KEY}"}}), (402, {"error": "no credits"}),
    (404, {"error": "no such model"}), (429, {"error": "too many"}), (500, {"error": "broken"}),
    (200, completion() | {"choices": []}), (200, {"error": "the model failed"}),
    httpx2.ReadTimeout("slow"), httpx2.ConnectError("no network"),
])
def test_every_provider_failure_becomes_one_kind_of_error_without_the_key(provider, answer):
    provider.answer = answer
    with pytest.raises(Unavailable) as error:
        ask("glm-5.3-flash", TALK, TOOL, 5)
    assert str(error.value) and KEY not in str(error.value)


@pytest.mark.parametrize("text", ["", "OLLAMA_API_KEY=\n", "OLLAMA_API_KEY=''\n", "# OLLAMA_API_KEY=a\n"])
def test_a_missing_key_is_named_and_nothing_is_sent(provider, text):
    settings.KEYS.write_text(text, encoding="utf-8")
    with pytest.raises(Unavailable, match="OLLAMA_API_KEY"):
        ask("glm-5.3-flash", TALK, TOOL, 5)
    assert not provider.requests


@pytest.mark.parametrize("line", [f"OLLAMA_API_KEY={KEY}", f'OLLAMA_API_KEY = "{KEY}" ',
                                  f"\ufeffOLLAMA_API_KEY='{KEY}'"])
def test_a_key_is_read_however_notepad_wrote_it(line):
    settings.KEYS.write_text(line + "\r\nOTHER=1\r\n", encoding="utf-8")
    assert settings.load_key("OLLAMA_API_KEY") == KEY


def test_only_llm_talks_to_the_outside():
    outside = {"openai", "httpx", "httpx2", "requests", "urllib", "http", "socket", "subprocess"}
    for file in SRC.rglob("*.py"):
        if file.name == "llm.py":
            continue
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not outside & {n.split(".")[0] for n in names}, file.name


# Decision models

ANSWERS = {"type": {"type": "choice", "choice": "a", "probabilities": {"a": 0.9, "b": 0.1}}}
QUESTIONS = {"type": {"type": "choice", "instructions": "Which?", "criteria": {"a": "A", "b": "B"}}}


def test_a_google_decision_model_gets_its_own_address_and_kind_of_key(provider):
    provider.answer = 200, {"answers": ANSWERS, "usage": {"total_input_tokens": 1175}}
    reply = judge("gemini-decision-2", "the facts", QUESTIONS, 5)
    [request] = provider.requests
    assert str(request.url) == "https://generativelanguage.googleapis.com/v1beta/decisions"
    assert request.headers["x-goog-api-key"] == KEY and "authorization" not in request.headers
    assert json.loads(request.content) \
        == {"model": "gemini-decision-2", "input": "the facts", "questions": QUESTIONS}
    assert reply.message == {"answers": ANSWERS} and reply.model == "gemini-decision-2"
    assert (reply.tokens_in, reply.tokens_out, reply.saved) == (1175, 0, False) and reply.ms > 0
    assert provider.timeout == 5


def test_an_ollama_decision_model_gets_its_own_address_and_kind_of_key(provider):
    provider.answer = 200, {"answers": ANSWERS, "usage": {"input_tokens": 1430}}
    reply = judge("clef-2", "the facts", QUESTIONS, 5)
    [request] = provider.requests
    assert str(request.url) == "https://ollama.com/v1/systemone"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert "x-goog-api-key" not in request.headers
    assert json.loads(request.content) \
        == {"model": "clef-2", "state": "the facts", "questions": QUESTIONS}
    assert (reply.message, reply.tokens_in) == ({"answers": ANSWERS}, 1430)


@pytest.mark.parametrize("usage", [None, {}, [], {"input_tokens": None}, {"input_tokens": "many"}])
def test_a_decision_without_a_token_count_is_still_used(provider, usage):
    provider.answer = 200, {"answers": ANSWERS, "usage": usage}
    assert judge("clef-2", "the facts", QUESTIONS, 5).tokens_in == 0


@pytest.mark.parametrize("model", ["gemini-decision-2", "clef-2"])
@pytest.mark.parametrize("answer", [
    (200, "<html>Service is being updated</html>"), (200, ""), (200, []), (200, {}), (200, None),
    (200, b'{"answers": {'), (200, b""),
    (401, {"error": {"message": f"wrong key {KEY}"}}), (404, {"error": "no such model"}),
    (429, {"error": "too many"}), (500, {"error": "broken"}),
    httpx2.ReadTimeout("slow"), httpx2.ConnectError("no network"),
])
def test_every_failure_of_a_decision_model_becomes_one_kind_of_error(provider, model, answer):
    provider.answer = answer
    with pytest.raises(Unavailable) as error:
        judge(model, "the facts", QUESTIONS, 5)
    assert str(error.value) and KEY not in str(error.value)


@pytest.mark.parametrize("model, name", [("gemini-decision-2", "GEMINI_API_KEY"),
                                         ("clef-2", "OLLAMA_API_KEY")])
def test_a_decision_model_without_a_key_is_not_asked(provider, model, name):
    settings.KEYS.write_text("", encoding="utf-8")
    with pytest.raises(Unavailable, match=name):
        judge(model, "the facts", QUESTIONS, 5)
    assert not provider.requests


# Embedding models

def embeddings(*vectors, usage=None) -> dict:
    return {"object": "list", "model": "m", "usage": usage, "data": [
        {"object": "embedding", "index": n, "embedding": v} for n, v in enumerate(vectors)]}


def test_every_text_gets_its_own_vector(provider):
    provider.answer = 200, embeddings([0.123456, 1], [0, -0.5])
    reply = embed("gemini-embedding-2", ["first text here", "second"], 5)
    [request] = provider.requests
    assert request.url.host == "generativelanguage.googleapis.com"
    assert request.url.path.endswith("/openai/embeddings")
    body = json.loads(request.content)
    assert (body["model"], body["input"]) == ("gemini-embedding-2", ["first text here", "second"])
    assert (body["dimensions"], body["encoding_format"]) == (llm.DIMENSIONS, "float")
    assert reply.message == {"vectors": [[0.1235, 1], [0, -0.5]]}  # rounded, to keep saved ones small
    assert reply.tokens_in == 5  # Google sends no count: about four characters are one token


def test_the_token_count_of_the_provider_goes_before_the_estimate(provider):
    provider.answer = 200, embeddings([1.0], usage={"prompt_tokens": 77, "total_tokens": 77})
    assert embed("gemini-embedding-2", ["text"], 5).tokens_in == 77


@pytest.mark.parametrize("answer", [
    (200, embeddings([1.0])),  # two texts, one vector
    (200, embeddings([1.0], [])), (200, embeddings([1.0], ["x"])), (200, {}), (200, "<html>"),
    (429, {"error": "too many"}), (401, {"error": {"message": f"wrong key {KEY}"}}),
    httpx2.ReadTimeout("slow"),
])
def test_every_failure_of_an_embedding_model_becomes_one_kind_of_error(provider, answer):
    provider.answer = answer
    with pytest.raises(Unavailable) as error:
        embed("gemini-embedding-2", ["one", "two"], 5)
    assert str(error.value) and KEY not in str(error.value)
