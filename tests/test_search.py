"""The three ways to find a document: by shared words, by meaning, and from a contents list."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from examples import WORLD
from triage.llm import Reply, Unavailable
from triage.search import vector, vectorless
from triage.search.keyword import search

DOCUMENTS = {
    "A": "Payments fail after a release",
    "B": "Chat messages are late",
    "C": "Payment refund late for one member",
    "D": "Payments payments payments and a very long text about many other things such as "
         "chat, photos, login codes, search filters, matches, colours and buttons",
}


def test_the_best_document_comes_first():
    assert search("payment failed after release", DOCUMENTS)[0] == "A"
    assert search("late chat message", DOCUMENTS)[0] == "B"


def test_a_rare_word_counts_more_than_a_common_one():
    assert search("payment refund", DOCUMENTS)[0] == "C"


def test_documents_without_a_shared_word_are_left_out():
    assert search("chat", DOCUMENTS) == ["B", "D"]
    assert search("giraffe", DOCUMENTS) == search("the of and", DOCUMENTS) == search("", DOCUMENTS) == []


def test_it_gives_no_more_than_asked_for():
    assert len(search("payment", DOCUMENTS, top=2)) == 2
    assert len(search("payment late chat release", DOCUMENTS)) == 3


def test_nothing_to_search_in():
    assert search("payment", {}) == [] and search("payment", {"A": ""}) == []


def test_the_same_question_gives_the_same_order():
    same = {"B": "chat is late", "A": "chat is late"}
    assert search("late chat", same) == search("late chat", dict(reversed(same.items()))) == ["A", "B"]


def test_it_finds_real_runbooks():
    texts = {r.id: r.text for r in WORLD.runbooks.values()}
    assert "RB-04" in search("errors after a release, roll back", texts)
    assert "RB-02" in search("photos permanently deleted, restore the lost data", texts)


# Vector search, with a pretend embedding model that counts four topics

TOPICS = "payment", "chat", "release", "late"


def pretend_embed(asked):
    def embed(model, texts, timeout_s):
        asked.append(texts)
        return Reply(model=model, tokens_in=1, tokens_out=0, ms=1, message={
            "vectors": [[text.lower().count(t) for t in TOPICS] for text in texts]})
    return embed


def by_meaning(query, documents, embed=None, **more):
    return vector.search(query, documents, embed or pretend_embed([]), "m", 5, **more)[0]


def test_the_closest_meaning_comes_first():
    assert by_meaning("payment release", DOCUMENTS)[0] == "A"
    assert by_meaning("chat is late", DOCUMENTS)[0] == "B"


def test_vector_search_gives_no_more_than_asked_for_and_always_in_the_same_order():
    assert len(by_meaning("payment", DOCUMENTS)) == 3 and len(by_meaning("payment", DOCUMENTS, top=1)) == 1
    same = {"B": "chat", "A": "chat"}
    assert by_meaning("chat", same) == by_meaning("chat", dict(reversed(same.items()))) == ["A", "B"]


def test_with_nothing_to_search_in_nobody_is_asked():
    asked = []
    assert by_meaning("payment", {}, pretend_embed(asked)) == [] and asked == []


def test_documents_are_turned_into_vectors_once_and_again_after_a_change():
    asked = []
    embed = pretend_embed(asked)
    for query in "payment", "chat":
        by_meaning(query, DOCUMENTS, embed)
    assert [len(texts) for texts in asked] == [len(DOCUMENTS), 1, 1]
    by_meaning("chat", DOCUMENTS | {"A": "New text"}, embed)
    assert len(asked) == 5


def test_the_embedding_model_is_told_what_is_a_question_and_what_is_a_document():
    asked = []
    by_meaning("payment", {"A": "Payments fail"}, pretend_embed(asked))
    documents, query = asked
    assert documents == ["title: none | text: Payments fail"]
    assert query == ["task: search result | query: payment"]


def test_a_failed_embedding_of_the_documents_is_tried_again_next_time():
    answers = [Unavailable("timeout")]

    def embed(*question):
        if answers:
            raise answers.pop()
        return pretend_embed([])(*question)
    with pytest.raises(Unavailable):
        by_meaning("payment", DOCUMENTS, embed)
    assert by_meaning("payment release", DOCUMENTS, embed)[0] == "A"


def test_a_slow_embedding_model_does_not_make_searches_wait_for_each_other():
    def slow(*_):
        time.sleep(0.3)
        raise Unavailable("timeout")

    def try_one(_):
        with pytest.raises(Unavailable):
            by_meaning("payment", DOCUMENTS, slow)
    start = time.perf_counter()
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(try_one, range(4)))
    assert time.perf_counter() - start < 0.9  # one after the other would take 1.2


# Vectorless search: the agent chooses from a contents list

def test_the_contents_name_every_document_and_what_it_is_for():
    books, past = WORLD.runbooks.values(), WORLD.past_incidents.values()
    lines = vectorless.runbook_contents(books).splitlines()
    assert [line.split(" ", 1)[0] for line in lines] == list(WORLD.runbooks)
    assert "RB-04 Errors after a release: A service got worse shortly after its own release" in lines[3]
    assert "## " not in "".join(lines)
    listed = vectorless.incident_contents(past)
    assert all(f"{i.id} {i.title}" in listed for i in past)
    assert [line.split(":")[0] for line in listed.splitlines()] == sorted({i.service for i in past})


def test_a_runbook_without_that_section_is_listed_by_its_title():
    book = WORLD.runbooks["RB-04"].model_copy(update={"text": "# RB-04 Errors after a release\nText"})
    assert vectorless.runbook_contents([book]) == "RB-04 Errors after a release"
