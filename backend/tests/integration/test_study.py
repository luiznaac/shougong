from __future__ import annotations

import json

import httpx
from opentelemetry.metrics import NoOpMeter
from sqlalchemy import text

from shougong.application.container import Container
from shougong.gateway.dictionary.cedict_source import parse_cedict
from shougong.persistence.dictionary.repository import DictionaryRepository
from shougong.usecase.dictionary.service import DictionaryService
from shougong.usecase.dictionary.telemetry import DictionaryTelemetry
from shougong.usecase.study.model import MAX_SYNONYMS
from tests.fixtures import FakeCedictSource


async def _seed_entry(
    container: Container, *, simplified: str = "学", pinyin: str = "xue2", definitions: list[str] | None = None
) -> int:
    async with container.engine.begin() as conn:
        result = await conn.execute(
            text("INSERT INTO dictionary_entry (simplified, pinyin, definitions) VALUES (:s, :p, :d)"),
            {"s": simplified, "p": pinyin, "d": json.dumps(definitions or ["to learn"])},
        )
        return int(result.lastrowid)


async def test_add_lists_and_fetches_a_study_item(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container)

    created = await client.post("/study-items", json={"dictionary_entry_id": entry_id})
    assert created.status_code == 201
    assert created.headers["location"] == f"/study-items/{created.json()['id']}"
    body = created.json()
    assert body["entry"]["id"] == entry_id
    assert body["card"]["state"] == "learning"
    assert body["card"]["due"].endswith("T00:00:00Z")  # snapped to the day boundary

    listed = await client.get("/study-items")
    assert [row["id"] for row in listed.json()["items"]] == [body["id"]]

    fetched = await client.get(f"/study-items/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["entry"]["simplified"] == "学"


async def test_new_item_shows_up_as_due(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container, simplified="水", pinyin="shui3")
    await client.post("/study-items", json={"dictionary_entry_id": entry_id})

    due = await client.get("/study-items", params={"due": "true"})

    assert due.status_code == 200
    assert len(due.json()["items"]) == 1


async def test_adding_the_same_entry_twice_conflicts(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container, simplified="火", pinyin="huo3")
    await client.post("/study-items", json={"dictionary_entry_id": entry_id})

    again = await client.post("/study-items", json={"dictionary_entry_id": entry_id})

    assert again.status_code == 409


async def test_add_unknown_entry_is_404(container: Container, client: httpx.AsyncClient) -> None:
    response = await client.post("/study-items", json={"dictionary_entry_id": 999999})

    assert response.status_code == 404


async def test_batch_import_reports_each_row(container: Container, client: httpx.AsyncClient) -> None:
    await _seed_entry(container, simplified="学习", pinyin="xue2 xi2")
    await _seed_entry(container, simplified="你好", pinyin="ni3 hao3")
    # same hanzi, two readings -> an exact-pinyin row for it is ambiguous
    await _seed_entry(container, simplified="行", pinyin="xing2")
    await _seed_entry(container, simplified="行", pinyin="hang2")

    response = await client.post(
        "/study-items/batch",
        json={
            "rows": [
                {"hanzi": "学习", "pinyin": "xue2 xi2"},  # created
                {"hanzi": "你好", "pinyin": "ni3 hao3"},  # created
                {"hanzi": "学习", "pinyin": "xue2 xi2"},  # skipped (dup in file)
                {"hanzi": "谢谢", "pinyin": "xie4 xie5"},  # error: unknown hanzi
                {"hanzi": "学习", "pinyin": "xuexi"},  # error: bad pinyin format
            ]
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["created"], body["skipped"], body["errors"]) == (2, 1, 2)
    assert [o["status"] for o in body["outcomes"]] == ["created", "created", "skipped", "error", "error"]
    assert body["outcomes"][0]["study_item_id"] is not None

    listed = await client.get("/study-items")
    assert {row["entry"]["simplified"] for row in listed.json()["items"]} == {"学习", "你好"}

    # re-uploading the same rows now skips everything that resolves
    again = (await client.post("/study-items/batch", json={"rows": [{"hanzi": "学习", "pinyin": "xue2 xi2"}]})).json()
    assert again["skipped"] == 1


async def test_batch_import_reports_candidates_for_an_ambiguous_row(
    container: Container, client: httpx.AsyncClient
) -> None:
    id_a = await _seed_entry(container, simplified="行", pinyin="xing2", definitions=["to walk"])
    id_b = await _seed_entry(container, simplified="行", pinyin="xing2", definitions=["OK"])

    response = await client.post("/study-items/batch", json={"rows": [{"hanzi": "行", "pinyin": "xing2"}]})

    body = response.json()
    outcome = body["outcomes"][0]
    assert outcome["status"] == "error"
    assert outcome["reason"] == "ambiguous"
    assert {c["id"] for c in outcome["candidates"]} == {id_a, id_b}

    # resolve the ambiguity by adding one of the offered candidates directly
    picked = await client.post("/study-items", json={"dictionary_entry_id": id_b})
    assert picked.status_code == 201
    assert picked.json()["entry"]["id"] == id_b


async def test_batch_import_offers_other_readings_when_pinyin_does_not_match(
    container: Container, client: httpx.AsyncClient
) -> None:
    entry_id = await _seed_entry(container, simplified="葡萄", pinyin="pu2 tao5", definitions=["grape"])

    response = await client.post("/study-items/batch", json={"rows": [{"hanzi": "葡萄", "pinyin": "pu2 tao2"}]})

    outcome = response.json()["outcomes"][0]
    assert outcome["status"] == "error"
    assert outcome["reason"] == "other_reading"
    assert [c["id"] for c in outcome["candidates"]] == [entry_id]

    # confirmed manually anyway, despite the pinyin mismatch
    picked = await client.post("/study-items", json={"dictionary_entry_id": entry_id})
    assert picked.status_code == 201


async def test_batch_import_rejects_an_empty_row_list(container: Container, client: httpx.AsyncClient) -> None:
    response = await client.post("/study-items/batch", json={"rows": []})

    assert response.status_code == 422


async def test_reviewing_an_item_reschedules_it(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container, simplified="木", pinyin="mu4")
    item_id = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()["id"]
    assert len((await client.get("/study-items", params={"due": "true"})).json()["items"]) == 1

    reviewed = await client.post(f"/study-items/{item_id}/reviews", json={"rating": "good"})

    assert reviewed.status_code == 201
    assert reviewed.headers["location"] == f"/study-items/{item_id}/reviews"
    body = reviewed.json()
    assert body["review"]["rating"] == "good"
    assert body["item"]["card"]["state"] == "review"
    assert body["item"]["card"]["last_review"] is not None

    # no longer due, and the card moved into the future
    assert (await client.get("/study-items", params={"due": "true"})).json()["items"] == []
    fetched = await client.get(f"/study-items/{item_id}")
    assert fetched.json()["card"]["due"] > body["item"]["created_at"]

    history = await client.get(f"/study-items/{item_id}/reviews")
    assert [row["rating"] for row in history.json()] == ["good"]


async def test_reviewing_an_unknown_item_is_404(container: Container, client: httpx.AsyncClient) -> None:
    response = await client.post("/study-items/999999/reviews", json={"rating": "good"})

    assert response.status_code == 404


async def test_reviewing_an_item_that_is_not_due_is_409(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container, simplified="日", pinyin="ri4")
    item_id = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()["id"]
    # first review pushes the card days into the future
    assert (await client.post(f"/study-items/{item_id}/reviews", json={"rating": "good"})).status_code == 201

    again = await client.post(f"/study-items/{item_id}/reviews", json={"rating": "good"})

    assert again.status_code == 409
    assert len((await client.get(f"/study-items/{item_id}/reviews")).json()) == 1  # no second log


async def test_review_rejects_an_unknown_rating(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container, simplified="土", pinyin="tu3")
    item_id = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()["id"]

    response = await client.post(f"/study-items/{item_id}/reviews", json={"rating": "meh"})

    assert response.status_code == 422


_COLLIDING_CEDICT = "\n".join(
    [
        "了 了 [le5] /(completed action marker)/",
        "了 了 [liao3] /to finish/variant of 瞭|了[liao3]/",
        "瞭 了 [liao3] /(bound form) clear in one's mind/",
        "和 和 [he2] /(joining two nouns) and/together with/",
        "咊 和 [he2] /old variant of 和[he2]/",
        "龢 和 [he2] /(literary) harmonious (variant of 和[he2])/",
        "和 和 [He2] /surname He/",
        "吃 吃 [chi1] /to eat/",
        "喫 吃 [chi1] /variant of 吃[chi1]/",
        "你 你 [ni3] /you (informal)/",
        "妳 你 [ni3] /you (Note: In Taiwan, 妳 is used to address females.)/",
        "下面 下面 [xia4 mian4] /below/under/",
        "下麵 下面 [xia4 mian4] /to boil noodles/",
    ]
)


async def _populate(container: Container, cedict: str) -> int:
    service = DictionaryService(
        DictionaryRepository(container.transaction_template),
        DictionaryTelemetry(NoOpMeter("test")),
        enrichment_version=1,
    )
    return await service.populate_if_empty(FakeCedictSource(parse_cedict(cedict)))


async def test_batch_import_creates_words_whose_only_collisions_were_aliases(
    container: Container, client: httpx.AsyncClient
) -> None:
    await _populate(container, _COLLIDING_CEDICT)

    response = await client.post(
        "/study-items/batch",
        json={
            "rows": [
                {"hanzi": "了", "pinyin": "le5"},
                {"hanzi": "吃", "pinyin": "chi1"},
            ]
        },
    )

    body = response.json()
    assert [outcome["status"] for outcome in body["outcomes"]] == ["created", "created"]
    assert (body["created"], body["skipped"], body["errors"]) == (2, 0, 0)
    listed = await client.get("/study-items")
    assert {row["entry"]["simplified"] for row in listed.json()["items"]} == {"了", "吃"}


async def test_batch_import_drops_a_surname_row_and_keeps_every_genuine_homograph(
    container: Container, client: httpx.AsyncClient
) -> None:
    await _populate(container, _COLLIDING_CEDICT)

    response = await client.post(
        "/study-items/batch",
        json={
            "rows": [
                {"hanzi": "和", "pinyin": "he2"},  # conjunction vs the surname He
                {"hanzi": "你", "pinyin": "ni3"},  # 你 vs the female form 妳
                {"hanzi": "下面", "pinyin": "xia4 mian4"},  # below vs to boil noodles
            ]
        },
    )

    outcomes = response.json()["outcomes"]
    assert [outcome["status"] for outcome in outcomes] == ["created", "error", "error"]
    created = (await client.get("/study-items")).json()["items"]
    assert [item["entry"]["definitions"][0] for item in created] == ["(joining two nouns) and"]

    assert all("you" in candidate["definitions"][0] for candidate in outcomes[1]["candidates"])
    assert len(outcomes[1]["candidates"]) == 2  # both aliases already dropped

    assert {candidate["definitions"][0] for candidate in outcomes[2]["candidates"]} == {
        "below",
        "to boil noodles",
    }


async def test_the_import_policy_keeps_a_variant_only_character_searchable(
    container: Container, client: httpx.AsyncClient
) -> None:
    await _populate(container, "㑳 㑳 [zhou4] /old variant of 媰[zhou4]/\n")

    response = await client.get("/dictionary-entries", params={"q": "㑳"})

    assert response.json()["total"] == 1


async def test_set_synonyms_normalises_and_returns_the_updated_item(
    container: Container, client: httpx.AsyncClient
) -> None:
    entry_id = await _seed_entry(container)
    created = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()
    assert created["synonyms"] == []

    response = await client.put(
        f"/study-items/{created['id']}/synonyms",
        json={"synonyms": ["  to study ", "", "TO STUDY", "aprender"]},
    )

    assert response.status_code == 200
    assert response.json()["synonyms"] == ["to study", "aprender"]

    detail = await client.get(f"/study-items/{created['id']}")
    assert detail.json()["synonyms"] == ["to study", "aprender"]

    page = await client.get("/study-items")
    assert page.json()["items"][0]["synonyms"] == ["to study", "aprender"]

    session = await client.get("/study/session", params={"kind": "lesson"})
    assert session.json()["items"][0]["synonyms"] == ["to study", "aprender"]


async def test_set_synonyms_replaces_the_whole_list(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container)
    item = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()
    await client.put(f"/study-items/{item['id']}/synonyms", json={"synonyms": ["a", "b"]})

    replaced = await client.put(f"/study-items/{item['id']}/synonyms", json={"synonyms": ["c"]})

    assert replaced.json()["synonyms"] == ["c"]


async def test_set_synonyms_over_the_cap_is_422(container: Container, client: httpx.AsyncClient) -> None:
    entry_id = await _seed_entry(container)
    item = (await client.post("/study-items", json={"dictionary_entry_id": entry_id})).json()

    response = await client.put(
        f"/study-items/{item['id']}/synonyms",
        json={"synonyms": [f"sin{i}" for i in range(MAX_SYNONYMS + 1)]},
    )

    assert response.status_code == 422


async def test_set_synonyms_unknown_item_is_404(container: Container, client: httpx.AsyncClient) -> None:
    response = await client.put("/study-items/999999/synonyms", json={"synonyms": ["a"]})

    assert response.status_code == 404
