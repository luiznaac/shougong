# HTTP API Reference

All routes live under the FastAPI app; in the Docker deployment nginx exposes them at `/api/...`.

`backend/postman/shougong.postman_collection.json` is a Postman collection covering every endpoint; import it and set the `baseUrl` variable.

## Endpoint map

### Health

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Aggregated health checks (MySQL + self HTTP) |
| `GET` | `/health/internal` | Cheap liveness probe used by the self-check |

### Dictionary

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/dictionary-entries?q=&limit=&offset=` | One page of `(simplified, pinyin)` groups (envelope), shortest-first |
| `GET` | `/dictionary-entries/{entry_id}` | Fetch one entry |
| `GET` | `/dictionary-entries/{entry_id}/related?limit=&offset=` | Shared-character family, most-shared first, then handwriting level |

### Strokes

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/characters/{character}/strokes` | Stroke paths + medians for one character |

### Study

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/study-items` | Enqueue one dictionary entry (`201` + `Location`) |
| `POST` | `/study-items/batch` | Import up to 1000 rows, per-row report |
| `GET` | `/study-items?due=&leech=&state=&handwriting_level=&pos_tag=&search=&due_from=&due_to=&sort=&limit=&offset=` | One page of the filtered queue (envelope); a leech list stays worst-first unless `sort` is given |
| `GET` | `/study-items/{item_id}` | Fetch one study item |
| `POST` | `/study-items/{item_id}/reviews` | Grade a due card (`201`) |
| `GET` | `/study-items/{item_id}/reviews` | Grade history, newest first |
| `POST` | `/study-items/{item_id}/priority` | Pin a learning item front/back, or move it to the other edge (upsert) |
| `DELETE` | `/study-items/{item_id}/priority` | Unpin an item (`204`, idempotent) |
| `PUT` | `/study-items/{item_id}/synonyms` | Replace the item's synonym list (normalised; `422` over the cap) |
| `GET` | `/study/session?kind=lesson\|review` | One request's lesson or review selection, in presentation order |
| `GET` | `/study-items/{item_id}/history` | Card-state snapshot trail, newest first |
| `GET` | `/study-items/history/learning-to-review` | Every learning -> review graduation row, newest first |
| `GET` | `/study/insights/extra-study?from=&to=` | Recent failures and graduations in an instant range |
| `GET` | `/study/overview?tz_offset_minutes=` | Dashboard aggregate: counts, SRS distribution, 7-day forecast, learned curve |

### HanziHero

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/hanzihero/connection` | Log in to HanziHero server-side (`email_username`, `password`) and store only the session cookie; returns the status. Wrong credentials are `400`, an unreachable HanziHero `502`. |
| `GET` | `/hanzihero/connection` | Connection status: `connected`, `connected_at`, `last_synced_at` (`null` until the first sync) |
| `POST` | `/hanzihero/sync` | Fetch the three known-vocabulary exports and enqueue them as study items; retry-safe. An expired session is `409 hanzihero_reconnect_required` and imports nothing. |

### Reading

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/reading-texts` | Generate + persist a vocabulary-restricted reading (`201`) |
| `GET` | `/reading-texts?entry_id=&limit=&offset=` | Reading summary page, newest first; optional entry filter with a match snippet |
| `GET` | `/reading-texts/{reading_id}` | Fetch one full reading (`SavedReadingTextResponse`) |
| `GET` | `/reading-texts/models` | Model ids exposed by the LiteLLM proxy |
| `GET` | `/reading-vocabulary` | Known-word profiles + summary (HSK/POS/proficiency) |
| `GET` | `/reading-topics` | All scenario topics with active flags |
| `POST` | `/reading-topics` | Add a scenario (`201`) |
| `PATCH` | `/reading-topics/{topic_id}` | Set `active` true/false |
| `DELETE` | `/reading-topics/{topic_id}` | Remove a scenario (`204`) |

## Core DTOs

### List envelope

The redesign's list routes wrap their rows in one page shape — live today on
`GET /study-items` and `GET /dictionary-entries`, and specified for the
related-entries and reading lists when they land:

```json
{ "items": [], "total": 137, "limit": 20, "offset": 0 }
```

`total` is the exact count of the filtered set; zero results is `200` with
`items: []`. `limit` is `1..100` (default `20`) and `offset >= 0` (default `0`).
The page's order is authoritative and the server has no "load more" mode — that is
client presentation. `GET /study-items/{id}/reviews` and
`GET /study-items/{id}/history` stay bare arrays.

### `DictionaryWordResponse`

`GET /dictionary-entries?q=` returns one row per `(simplified, pinyin)` group,
not per CC-CEDICT record. The envelope's `total` counts groups and grouping
happens before pagination, so a group never splits across pages. A different
reading of the same hanzi is a separate row.

```json
{
  "simplified": "和",
  "pinyin": "he2",
  "hsk_level": 1,
  "pos_tags": ["c", "n"],
  "handwriting_level": 1,
  "meanings": [
    { "entry_id": 123, "definitions": ["and", "with"] },
    { "entry_id": 124, "definitions": ["surname He"] }
  ]
}
```

The word-level fields (HSK level, POS tags, handwriting level) are shared by
every meaning in the group, since the enrichment pass stamps them by simplified
form. Each meaning carries its own `entry_id` — the id `POST /study-items`
takes to queue that meaning.

### `DictionaryEntryResponse`

The single-entry shape returned by `GET /dictionary-entries/{entry_id}`, the
related-entries rows and the batch-import candidates:

```json
{
  "id": 123,
  "simplified": "学习",
  "pinyin": "xue2 xi2",
  "definitions": ["to study", "to learn"],
  "hsk_level": 1,
  "pos_tags": ["v", "n"],
  "handwriting_level": 2
}
```

`hsk_level` is the official HSK 3.0 **vocabulary level** — levels 1-6, or 7 for the single 7-9 band — and `null` when the word is outside the official list (there is no HSK 2.0 fallback). `pos_tags` are the community dataset's POS tags. `handwriting_level` is the word's **handwriting** level, derived as the max writing level among its characters that have one, `null` when none does. Clients show "not in HSK" for a null vocabulary level and an unknown marker for a null handwriting level.

### `RelatedEntryResponse`

`DictionaryEntryResponse` plus the id of the study item queuing the word (`null` when it
is not queued):

```json
{
  "id": 124,
  "simplified": "知识",
  "pinyin": "zhi1 shi5",
  "definitions": ["knowledge"],
  "hsk_level": 1,
  "pos_tags": ["n"],
  "handwriting_level": 2,
  "study_item_id": null
}
```

### `RelatedEntriesResponse`

The pagination envelope shared by the redesign's list routes (`{ items, total, limit, offset }`);
`total` is the whole filtered set, not the page length.

The page order is: distinct shared hanzi descending, then `handwriting_level` ascending
NULLS LAST, then `char_length(simplified)` ascending, then `id` ascending. The vocabulary
level plays no part in the ordering.

```json
{ "items": [], "total": 5, "limit": 20, "offset": 0 }
```

### `StudyItemResponse`

```json
{
  "id": 42,
  "entry": { "id": 123, "simplified": "学习", "pinyin": "xue2 xi2", "definitions": [], "hsk_level": 1, "pos_tags": [], "handwriting_level": 2 },
  "card": {
    "state": "learning",
    "due": "2026-09-11T00:00:00Z",
    "stability": 1.0,
    "difficulty": 5.2,
    "last_review": null
  },
  "created_at": "2026-09-11T12:00:00Z",
  "synonyms": ["estudar", "aprender"],
  "priority_position": null,
  "is_leech": false
}
```

`card.state` is one of `learning | review | relearning`.

`synonyms` is the learner-authored alternate-gloss list, in entry order; empty by default. It is carried on every read (list, page, detail and session).

`priority_position` is a nullable signed integer — an **opaque** display-ordering key, never rendered raw. It is `null` when the item is not pinned.

### Priority

Request: `{ "position": "front" | "back" }`. The endpoint is an upsert: it creates the pin or moves an already-pinned item to the requested edge, and answers `200` with the updated `StudyItemResponse`. `404` for an unknown item, `409` for an item whose card is not `learning`. `DELETE` answers `204` whether or not the item was pinned, and `404` only for an unknown item.

Priority is learning-only. Graduating an item from `learning` into `review` deletes its pin in the same transaction as the card update.

### Synonyms

Request: `{ "synonyms": ["to study", "aprender"] }`. The endpoint replaces the item's whole list in one call, so add and remove are both "set the list". The server trims each entry, drops blanks, dedupes case-insensitively preserving first-seen order, and enforces a cap (50 entries, 60 characters each). It answers `200` with the updated `StudyItemResponse`; an over-cap list is `422` and an unknown item is `404`. Synonyms are stored per study item, so homograph readings keep their own.

### Study session

`GET /study/session?kind=lesson|review` (kind required; an unknown value is `422`) returns:

```json
{
  "session_id": "0f6c2b9a4e5d4c8a9b1e2f3a4d5c6b7a",
  "kind": "lesson",
  "items": []
}
```

- **lesson** — every item whose card state is `learning`, with no due predicate. The pinned block leads, ascending by priority position then item id, and keeps that order unshuffled; only the unpinned remainder is shuffled.
- **review** — every due item that is not `learning` (`relearning` included). The whole block is shuffled, with no priority weighting.
- Each item carries `character_writing_levels`: one entry per character in the item's word, mapping the character to its stored HSK 3.0 writing level, or `null` when the character has none. It is resolved for the whole session in one read, so the practice card can show which character is holding the word back without a per-character request. Other study-item responses carry an empty map.
- An empty selection is `200` with `items: []`. There is no pagination, limit or cursor.
- Nothing is persisted: no session row, seed or expiry. The response order is authoritative and the client must not re-sort. `session_id` is opaque and informational only — never an ordering input or a resume key; every request produces a fresh shuffle.

`is_leech` is derived on every read, never stored: an item is a leech when three
or more of its ten most recent review-log entries carry `again`. It is annotated
on the study-item list, the single study item, the study session, the Extra Study
buckets and the `leech=true` list. Review and history responses always carry
`false`.

### Study item list

`GET /study-items` returns one page of the filtered queue inside the list envelope.
Every parameter is optional; values within one parameter OR, different parameters
AND.

| Param | Encoding | Semantics |
| --- | --- | --- |
| `due` | bool, default `false` | Shorthand for `due_to = now`; with an explicit `due_to`, the earlier bound wins. |
| `leech` | bool, default `false` | 3+ `again` in the last ten review logs; keeps worst-first order unless `sort` is given. |
| `state` | repeatable `learning\|review\|relearning` | Any-of. |
| `handwriting_level` | repeatable `1..6`, `7` (the 7-9 band) or `none` | Any-of; filters on the derived handwriting level, `none` = `handwriting_level IS NULL`. `8` and `9` are rejected (`422`) — they are not separate handwriting levels. |
| `pos_tag` | repeatable raw HSK/ICTCLAS tag (`v`, `n`) | Any-of; matches when the entry's `pos_tags` intersects the set. |
| `search` | trimmed string, min 1 | Case-insensitive substring over `simplified` or `pinyin`. |
| `due_from` | ISO instant | Inclusive; `card.due >= due_from`. |
| `due_to` | ISO instant | Exclusive; `card.due < due_to`. |
| `sort` | `due_asc` (default) \| `created_desc` \| `stability_asc` | See below. |

Sorts: `due_asc` = `card_due ASC, id ASC`; `created_desc` = `created_at DESC, id
DESC`; `stability_asc` = `card_stability ASC NULLS LAST, id ASC`. `leech=true`
without `sort` orders by `again` count descending, then most recent failure
descending, then item id ascending; an explicit `sort` overrides the leech ordering
but not the leech filter. `priority_position` is never an ordering input.

`GET /dictionary-entries?q=` applies the same envelope and window over
`(simplified, pinyin)` groups, keeping its `char_length(simplified) ASC` order
(ties by the group's first entry id); `total` counts every matching group, and
pagination never splits one.

### Extra Study

`GET /study/insights/extra-study?from=&to=` takes two required instants: `from` is
inclusive, `to` exclusive. The browser sends the learner's local-day boundaries;
the backend validates only the range shape (missing, inverted or longer than 32
days is a `422`). Both buckets are always present, each with a true total and at
most 200 items.

```json
{
  "from": "2026-09-01T03:00:00Z",
  "to": "2026-09-04T03:00:00Z",
  "recent_mistakes": {
    "total": 2,
    "items": [ { "id": 42, "entry": {}, "card": {}, "created_at": "…", "is_leech": true } ]
  },
  "recently_learned": {
    "total": 1,
    "items": [ { "id": 7, "entry": {}, "card": {}, "created_at": "…", "is_leech": false } ]
  }
}
```

- **Recent Mistakes**: items whose current state is `review` or `relearning` and
  that have at least one in-range `again`, deduped per item, most recent failure
  first. Card state is evaluated now, so an item that graduated out of the
  excluded states drops out.
- **Recently Learned**: items whose learning-to-review transition row landed in
  range, newest transition first.

### Study overview

`GET /study/overview?tz_offset_minutes=<int>` is the dashboard's one-read
aggregate: queue counts, the SRS display distribution, a seven-day forecast and
the learned curve. `tz_offset_minutes` defaults to `0`, accepts `-840..840`, and
is minutes **east** of UTC (the client sends `-new Date().getTimezoneOffset()`).
It affects only day bucketing; due counts compare against the server's now. No
pagination and no mutation.

```json
{
  "new_count": 3,
  "due_count": 24,
  "due_review_count": 21,
  "due_learning_count": 3,
  "item_count": 57,
  "leech_count": 4,
  "srs_distribution": { "novice": 6, "apprentice": 15, "journeyman": 2, "expert": 0, "master": 0 },
  "next_seven_days": [{ "date": "2026-11-12", "due": 8 }],
  "learned": { "total": 45, "points": [{ "date": "2026-09-18", "count": 1 }] }
}
```

- **new_count** — every `learning` item (the lesson queue; no due predicate).
- **due_count** — every item with `card.due <= now`.
- **due_review_count** — due items whose state is not `learning` (`review` +
  `relearning`); **due_learning_count** — due `learning` items, a subset of
  `new_count`.
- **item_count** / **leech_count** — all items / all leeches.
- **srs_distribution** — every item grouped by `stability` days: `≤4` novice,
  `≤14` apprentice, `≤60` journeyman, `≤365` expert, else master; a missing
  stability counts as zero.
- **next_seven_days** — exactly seven rows starting **tomorrow** in the learner's
  local calendar; each counts **non-learning** items whose `card.due` falls in
  `[local midnight, next midnight)`. Overdue items are not in the forecast — they
  live in `due_review_count`.
- **learned** — learning→review transitions from the first transition's local day
  through today, one cumulative point per day (flat on empty days); `total` is
  the graduation count. No transitions → `total: 0`, `points: []`.

`tz_offset_minutes` outside the range is a `422`.

### Review request

```json
{ "rating": "again" }
```

Ratings: `again | hard | good | easy`. Response is `ReviewResponse` with the rescheduled item and the log entry.

### Batch import

Request: `{ "rows": [ { "hanzi": "学习", "pinyin": "xue2 xi2" } ] }` (1-1000 rows). Response:

```json
{
  "created": 1,
  "skipped": 0,
  "errors": 0,
  "outcomes": [
    {
      "row": 1,
      "hanzi": "学习",
      "pinyin": "xue2 xi2",
      "status": "created",
      "study_item_id": 42,
      "detail": null,
      "reason": null,
      "candidates": []
    }
  ]
}
```

`status` is `created | skipped | error`. An `error` row carries a bounded `reason` — `format`, `not_found`, `ambiguous`, or `other_reading` — and `candidates` populated from the dictionary. `ambiguous` offers several entries to choose between; `other_reading` offers exactly one entry the dictionary stores under a different reading than the row supplied (a single confirm, not a choice). Either way the client resolves the row via `POST /study-items`.

A candidate that is already a study item resolves the row to it, so a re-upload reports that row as `skipped` ("já está na fila") instead of re-offering a reading the learner already picked — including a pinyin-mismatched single candidate that could never match exactly.

The dictionary is imported under one set-level policy (see [data model](./03-data-model.md#dictionary_entry)): alias rows that only point at another form of the same word are dropped when a real entry exists, and byte-identical duplicates are removed. So a common HSK word whose only collision was such an alias or duplicate — `了`, `吃` — now resolves to a single entry and its row is `created`.

A **surname row** — a CC-CEDICT proper-noun entry with a `surname X` gloss — is dropped as a candidate whenever the same hanzi also has a common entry. Stored pinyin is lower-cased, so `明 Ming2 /…, surname Ming/` collides with `明 ming2 /bright/`; the row resolves to the common entry and the surname is never offered. A **genuine homograph** — same hanzi and pinyin but a genuinely different word — still returns an `error` row with its candidates for the learner to choose: `下面` "below" vs "to boil noodles", `你` vs the female form `妳`.

### Reading tokens

`SavedReadingTextResponse` contains `tokens`, each either a word or punctuation:

```json
{
  "text": "学习",
  "is_word": true,
  "pinyin": "xue2 xi2",
  "definitions": ["to study"],
  "part_of_speech": "verb",
  "is_extra": false,
  "dictionary_entry_id": 123,
  "speaker": null
}
```

For dialogue readings, words carry a `speaker`; `speakers` at the reading level gives the cast and pinyin for first-use names.

### Reading summary list

`GET /reading-texts` returns a page of summary rows — never the token/attempt payload — inside the shared envelope:

```json
{
  "items": [
    {
      "id": 204,
      "format": "dialogue",
      "topic": "No restaurante",
      "topic_generated": false,
      "model": "openai/gpt-4.1-mini",
      "extra_word_count": 1,
      "token_count": 96,
      "attempt_count": 2,
      "created_at": "2026-11-02T19:12:00Z",
      "preview": "服务员：这个菜很辣。我：知道了，谢谢！…",
      "match": null
    }
  ],
  "total": 38,
  "limit": 8,
  "offset": 0
}
```

- `limit` is `1..100` (default `20`), `offset` is `>= 0`; `total` is the exact count of the filtered set.
- `extra_word_count` is the chosen draft's own count (`attempt_count` is `1` on rows written before the correction loop); `token_count` counts words and punctuation; `preview` is the first 48 characters of the concatenated token text.
- **`entry_id` filter** (optional int): only readings containing a word token that resolves to that dictionary entry under the same hydration rule used on read (the studied reading wins, else the dictionary's first candidate by id); extra words included. An unknown id is `200` with an empty page, not `404`.
- With `entry_id`, each row also carries `match: { "before", "hit", "after" }` — the first occurrence's token slice, punctuation included, up to 12 tokens each side and clamped to the article edges. Without it, `match` is `null`.
- `GET /reading-texts/{reading_id}` returns the full `SavedReadingTextResponse` (hydration included) and `404`s for an unknown id.
- `POST /reading-texts` and `GET /reading-texts/models` return `502` with a bounded gateway code when the AI proxy fails — see the error model below.

### Reading vocabulary

`GET /reading-vocabulary` returns the learner's known words and a summary, derived on read:

```json
{
  "profiles": [
    { "simplified": "学习", "hsk_level": 1, "pos_tags": ["v", "n"], "pos_categories": ["noun", "verb"], "pinyin": "xue2 xi2", "gloss": "to study; to learn" }
  ],
  "summary": {
    "total": 120,
    "categorised": 118,
    "by_category": { "noun": 70, "verb": 55, "qualifier": 12 },
    "by_hsk_level": { "1": 60, "2": 40, "3": 18, "none": 2 },
    "qualifier_shortage": false,
    "proficiency": { "coverage_by_level": { "1": 0.12, "2": 0.034 }, "estimated_level": 0 }
  }
}
```

- `hsk_level` is the official HSK 3.0 vocabulary level (levels 1-6, or 7 for 7-9); a word outside the official list is `null` and is counted under the `"none"` bucket.
- `pos_categories` are derived from the community POS tags; `categorised` counts known words that carry an official level (`by_hsk_level`'s level buckets sum to it, the `"none"` bucket is the rest).
- `by_category` is a membership count: a word in N categories counts N times, so the values need not sum to `total`.
- `proficiency.coverage_by_level` is known words / the official list's per-level total (recorded by the enrichment pass), not the dictionary subset; `estimated_level` is the highest level mastered contiguously from 1 (at least half of its words known).

### HanziHero connection

`HanziHeroConnectRequest` is `{ email_username, password }` — used once for the server-side login and never stored or echoed. `HanziHeroStatusResponse` is `{ connected, connected_at, last_synced_at }`; both instants are `null` while disconnected, and `last_synced_at` stays `null` until the first sync.

### HanziHero sync

`POST /hanzihero/sync` takes no body. It fetches the learner's three simplified-course exports (`characters.csv`, `words.csv`, `my-dictionary.csv`) **before importing anything**, drops `skipped=true` rows, turns HanziHero's unspaced numbered pinyin into spaced syllables (`shou3gong1` → `shou3 gong1`), dedupes across the files by hanzi + reading, and submits the rows through the batch import under the `hanzihero` source. The import never deletes or updates an item, so a second sync only skips what is already queued.

```json
{
  "created": 3,
  "already_in_queue": 0,
  "unmatched": 1,
  "last_synced_at": "2026-11-26T12:00:00Z",
  "outcomes": [
    {
      "row": 1,
      "hanzi": "一",
      "pinyin": "yi1",
      "status": "created",
      "study_item_id": 42,
      "detail": null,
      "reason": null,
      "candidates": []
    }
  ]
}
```

- `created` counts new study items; `already_in_queue` counts rows the import skipped as duplicates (an idempotent re-sync); `unmatched` counts rows no dictionary entry resolved.
- `outcomes` is one row per submitted row, renumbered across the import chunks, in the same shape as `BatchImportOutcomeResponse`; an unmatched row's `reason` and `candidates` say why and carry the dictionary readings the learner can inspect. A candidate the learner already added resolves the row to `skipped`, so a re-sync never re-offers a reading already picked — even one whose pinyin differs from HanziHero's.
- A successful run stamps `last_synced_at`. If any fetch fails — or the stored session is stale and HanziHero answers with its login redirect — nothing is imported, `last_synced_at` does not advance, and the run makes no further export requests.
- `409 hanzihero_reconnect_required` means the stored session expired; reconnect via `POST /hanzihero/connection`. `409 hanzihero_not_connected` means no session is stored yet.

## Error model

The app maps domain exceptions to a consistent problem shape:

```json
{ "code": "conflict", "detail": "study item 42 is not due until ..." }
```

| Status | Code | When |
| --- | --- | --- |
| `400` | `invalid_argument` | Invalid input caught by the service |
| `400` | `hanzihero_authentication_failed` | HanziHero rejected the email/username or password; nothing is stored |
| `404` | `resource_not_found` | Unknown entry/item/character/topic |
| `409` | `conflict` | Duplicate queue entry, not-yet-due review, duplicate scenario |
| `409` | `hanzihero_not_connected` | A sync was requested with no stored HanziHero session |
| `409` | `hanzihero_reconnect_required` | The stored HanziHero session expired; reconnect and retry |
| `422` | `domain_error` | Other domain failures |
| `502` | `hanzihero_unavailable` | HanziHero is unreachable or its login page/response shape changed |
| `422` | FastAPI validation | Pydantic/query validation failures, unknown rating |
| `502` | `timeout` / `gateway_unreachable` / `gateway_rate_limited` / `gateway_http_error` / `no_tool_call` / `malformed_tool_call` / `empty_text` / `_OTHER` | Reading generation or model-list failure — the bounded AI-gateway code is also the boundary record's `error.type` |

## Conventions

- **Pagination**: list routes return `{ items, total, limit, offset }` (`/reading-texts`, `/study-items`, `/dictionary-entries`); `limit` is `1..100` (default `20`), `offset` is `>= 0`, `total` is the exact filtered count. Item reviews and item history keep their bare arrays (`limit` 1..200 default 50). Clients page explicitly and never re-sort a page.
- **Ordering**: study items by due date then id unless a filter/sort overrides it (`leech=true` orders worst-first, `sort` selects `created_desc` or `stability_asc`); dictionary search shortest word first, one row per `(simplified, pinyin)`; review/history newest first; readings newest first; a session response is authoritative to the client (pinned then shuffled for lessons, fully shuffled for reviews).
- **`Location` headers** are set on created resources.
- **Idempotency**: dictionary autoload and HSK enrichment are idempotent (enrichment is versioned — it re-runs in place when the code's enrichment version advances, applying the import policy to clean alias and duplicate rows while keeping rows a study item references); adding the same entry twice is a conflict, not a duplicate insert.
- **Freshness**: reading history stores token text only and hydrates pinyin, definitions, and `dictionary_entry_id` on read against the current dictionary and study queue, so listed readings reflect the live vocabulary.

## Suggested additions

Endpoints that would unlock the interface proposals in [06-ui-ux-proposal.md](06-ui-ux-proposal.md) are catalogued separately in [07-api-gaps.md](07-api-gaps.md).
