from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from opentelemetry.metrics import NoOpMeter

from shougong.usecase.commons.exceptions import (
    ConflictError,
    InvalidRangeError,
    ResourceNotFoundError,
    ValidationError,
)
from shougong.usecase.commons.time import FixedClock
from shougong.usecase.dictionary.model import DictionaryEntry
from shougong.usecase.srs.model import SrsRating, SrsReviewLog, SrsState
from shougong.usecase.strokes.service import StrokeService
from shougong.usecase.study.model import (
    MAX_SYNONYM_LENGTH,
    MAX_SYNONYMS,
    BatchImportRow,
    BatchRowStatus,
    ImportSkipReason,
    PriorityEdge,
    SessionKind,
    StudyItemFilters,
    StudyItemSort,
)
from shougong.usecase.study.service import StudyService
from shougong.usecase.study.telemetry import StudyTelemetry
from tests.fixtures import (
    DeterministicShuffler,
    FakeDictionaryRepository,
    FakeHanziStrokeSource,
    FakeStrokeRepository,
    FakeStudyItemRepository,
    FakeTransactionTemplate,
    StubSrsEngine,
    build_strokes_telemetry,
    make_character_strokes,
    make_dictionary_entry,
    make_srs_card,
    make_study_item,
)

_NOW = make_srs_card().due  # 2026-01-01T00:00:00Z


def _service(
    *,
    dictionary: FakeDictionaryRepository | None = None,
    study: FakeStudyItemRepository | None = None,
    strokes: StrokeService | None = None,
    shuffler: DeterministicShuffler | None = None,
) -> StudyService:
    return StudyService(
        study or FakeStudyItemRepository(),
        dictionary or FakeDictionaryRepository([make_dictionary_entry(entry_id=1)]),
        StubSrsEngine(),
        FixedClock(_NOW),
        FakeTransactionTemplate(),
        strokes or StrokeService(FakeStrokeRepository(), FakeHanziStrokeSource(), build_strokes_telemetry()),
        shuffler or DeterministicShuffler(),
        StudyTelemetry(NoOpMeter("test")),
    )


async def test_add_item_creates_a_card_due_now() -> None:
    study = FakeStudyItemRepository()
    service = _service(study=study)

    item = await service.add_item(1)

    assert item.entry.id == 1
    assert item.card.due == _NOW
    assert len(study.items) == 1


async def test_add_item_unknown_entry_raises_not_found() -> None:
    service = _service(dictionary=FakeDictionaryRepository())

    with pytest.raises(ResourceNotFoundError):
        await service.add_item(999)


async def test_add_item_rejects_a_duplicate() -> None:
    study = FakeStudyItemRepository([make_study_item(entry=make_dictionary_entry(entry_id=1))])
    service = _service(study=study)

    with pytest.raises(ConflictError):
        await service.add_item(1)


async def test_add_item_warms_the_stroke_cache_for_each_character() -> None:
    stroke_repository = FakeStrokeRepository()
    stroke_source = FakeHanziStrokeSource({"学": make_character_strokes(character="学")})
    entry = make_dictionary_entry(entry_id=1, simplified="学")
    service = _service(
        dictionary=FakeDictionaryRepository([entry]),
        strokes=StrokeService(stroke_repository, stroke_source, build_strokes_telemetry()),
    )

    await service.add_item(1)
    await asyncio.sleep(0)  # let the fire-and-forget warm-up task run

    assert "学" in stroke_repository.rows
    assert stroke_source.fetch_calls == 1


async def test_list_items_pages_the_filtered_set_with_its_exact_total() -> None:
    items = [make_study_item(item_id=i) for i in (1, 2, 3)]
    service = _service(study=FakeStudyItemRepository(items))

    first = await service.list_items(StudyItemFilters(), limit=2, offset=0)
    second = await service.list_items(StudyItemFilters(), limit=2, offset=2)

    assert [i.id for i in first.items] == [1, 2]
    assert first.total == 3
    assert (first.limit, first.offset) == (2, 0)
    assert [i.id for i in second.items] == [3]
    assert second.total == 3


async def test_list_items_due_shorthand_uses_the_clock_as_its_upper_bound() -> None:
    soon = make_study_item(item_id=1, card=make_srs_card(due=_NOW - timedelta(days=1)))
    later = make_study_item(item_id=2, card=make_srs_card(due=_NOW.replace(year=2027)))
    service = _service(study=FakeStudyItemRepository([soon, later]))

    due = await service.list_items(StudyItemFilters(due=True))
    everything = await service.list_items(StudyItemFilters())

    assert [i.id for i in due.items] == [1]
    assert [i.id for i in everything.items] == [1, 2]


async def test_list_items_due_keeps_the_earlier_of_clock_and_explicit_due_to() -> None:
    explicit_upper = _NOW.replace(year=2025, month=12, day=1)
    items = [
        make_study_item(item_id=1, card=make_srs_card(due=explicit_upper - timedelta(days=1))),
        make_study_item(item_id=2, card=make_srs_card(due=explicit_upper + timedelta(days=1))),
        make_study_item(item_id=3, card=make_srs_card(due=_NOW)),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    page = await service.list_items(StudyItemFilters(due=True, due_to=explicit_upper))

    assert [i.id for i in page.items] == [1]


async def test_list_items_due_range_is_half_open() -> None:
    start = _NOW.replace(month=3)
    end = _NOW.replace(month=6)
    items = [
        make_study_item(item_id=1, card=make_srs_card(due=start)),
        make_study_item(item_id=2, card=make_srs_card(due=end)),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    page = await service.list_items(StudyItemFilters(due_from=start, due_to=end))

    assert [i.id for i in page.items] == [1]


async def test_list_items_rejects_an_inverted_due_range() -> None:
    service = _service()

    with pytest.raises(InvalidRangeError):
        await service.list_items(StudyItemFilters(due_from=_NOW, due_to=_NOW))


async def test_list_items_state_filter_is_any_of() -> None:
    review = make_srs_card(state=SrsState.REVIEW)
    relearning = make_srs_card(state=SrsState.RELEARNING)
    items = [
        make_study_item(item_id=1, card=review),
        make_study_item(item_id=2, card=relearning),
        make_study_item(item_id=3),  # learning
    ]
    service = _service(study=FakeStudyItemRepository(items))

    page = await service.list_items(StudyItemFilters(states=(SrsState.REVIEW, SrsState.RELEARNING)))

    assert [i.id for i in page.items] == [1, 2]


async def test_list_items_handwriting_filter_accepts_levels_and_none() -> None:
    items = [
        make_study_item(item_id=1, entry=make_dictionary_entry(entry_id=1, handwriting_level=1)),
        make_study_item(item_id=2, entry=make_dictionary_entry(entry_id=2, handwriting_level=3)),
        make_study_item(item_id=3, entry=make_dictionary_entry(entry_id=3, handwriting_level=None)),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    level_three = await service.list_items(StudyItemFilters(handwriting_levels=(3,)))
    unknown = await service.list_items(StudyItemFilters(handwriting_levels=(None,)))

    assert [i.id for i in level_three.items] == [2]
    assert [i.id for i in unknown.items] == [3]


async def test_list_items_pos_tag_filter_intersects_the_entry_tags() -> None:
    items = [
        make_study_item(item_id=1, entry=make_dictionary_entry(entry_id=1, pos_tags=("v", "n"))),
        make_study_item(item_id=2, entry=make_dictionary_entry(entry_id=2, pos_tags=("a",))),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    page = await service.list_items(StudyItemFilters(pos_tags=("v",)))

    assert [i.id for i in page.items] == [1]


async def test_list_items_search_matches_simplified_or_pinyin_case_insensitively() -> None:
    items = [
        make_study_item(
            item_id=1,
            entry=make_dictionary_entry(entry_id=1, simplified="学习", pinyin="xue2 xi2"),
        ),
        make_study_item(
            item_id=2,
            entry=make_dictionary_entry(entry_id=2, simplified="水", pinyin="shui3"),
        ),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    by_hanzi = await service.list_items(StudyItemFilters(search="学"))
    by_pinyin = await service.list_items(StudyItemFilters(search="XUE2"))

    assert [i.id for i in by_hanzi.items] == [1]
    assert [i.id for i in by_pinyin.items] == [1]


async def test_list_items_filters_combine_with_and() -> None:
    items = [
        make_study_item(
            item_id=1,
            entry=make_dictionary_entry(entry_id=1, simplified="学习", handwriting_level=1),
        ),
        make_study_item(
            item_id=2,
            entry=make_dictionary_entry(entry_id=2, simplified="学", handwriting_level=2),
        ),
    ]
    service = _service(study=FakeStudyItemRepository(items))

    page = await service.list_items(StudyItemFilters(search="学", handwriting_levels=(1,)))

    assert [i.id for i in page.items] == [1]


async def test_list_items_sorts_by_created_desc_and_stability_asc_nulls_last() -> None:
    items = [
        make_study_item(item_id=1, created_at=_NOW, card=make_srs_card()),
        make_study_item(item_id=2, created_at=_NOW.replace(year=2027), card=make_srs_card()),
    ]
    items[0] = replace(items[0], card=replace(items[0].card, stability=2.0))
    items[1] = replace(items[1], card=replace(items[1].card, stability=None))
    service = _service(study=FakeStudyItemRepository(items))

    newest = await service.list_items(StudyItemFilters(sort=StudyItemSort.CREATED_DESC))
    weakest = await service.list_items(StudyItemFilters(sort=StudyItemSort.STABILITY_ASC))

    assert [i.id for i in newest.items] == [2, 1]
    assert [i.id for i in weakest.items] == [1, 2]


async def test_list_items_leech_filter_orders_worst_first() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=i) for i in (1, 2, 3)])
    study.review_logs = {
        1: [SrsReviewLog(rating=SrsRating.AGAIN, review_datetime=_NOW)] * 3,
        2: [SrsReviewLog(rating=SrsRating.AGAIN, review_datetime=_NOW)] * 5,
        3: [SrsReviewLog(rating=SrsRating.GOOD, review_datetime=_NOW)],
    }
    service = _service(study=study)

    page = await service.list_items(StudyItemFilters(leech=True))

    assert [i.id for i in page.items] == [2, 1]
    assert page.total == 2


async def test_list_items_explicit_sort_overrides_the_leech_order_but_not_the_filter() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=i) for i in (1, 2, 3)])
    study.review_logs = {
        1: [SrsReviewLog(rating=SrsRating.AGAIN, review_datetime=_NOW)] * 3,
        2: [SrsReviewLog(rating=SrsRating.AGAIN, review_datetime=_NOW)] * 5,
        3: [SrsReviewLog(rating=SrsRating.GOOD, review_datetime=_NOW)],
    }
    service = _service(study=study)

    page = await service.list_items(StudyItemFilters(leech=True, sort=StudyItemSort.DUE_ASC))

    assert [i.id for i in page.items] == [1, 2]


async def test_get_item_missing_raises_not_found() -> None:
    service = _service()

    with pytest.raises(ResourceNotFoundError):
        await service.get_item(123)


async def test_review_item_reschedules_the_card_and_logs_the_grade() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1, card=make_srs_card(due=_NOW))])
    service = _service(study=study)

    result = await service.review_item(1, SrsRating.GOOD)

    assert result.item.card.due > _NOW  # StubSrsEngine pushes it out a day
    assert study.items[0].card.due == result.item.card.due  # persisted
    assert [log.rating for log in study.review_logs[1]] == [SrsRating.GOOD]
    assert result.log.rating is SrsRating.GOOD


async def test_review_item_unknown_raises_not_found() -> None:
    service = _service(study=FakeStudyItemRepository())

    with pytest.raises(ResourceNotFoundError):
        await service.review_item(999, SrsRating.AGAIN)


async def test_review_item_not_yet_due_is_rejected() -> None:
    not_due = make_study_item(item_id=1, card=make_srs_card(due=_NOW.replace(year=2027)))
    study = FakeStudyItemRepository([not_due])
    service = _service(study=study)

    with pytest.raises(ConflictError):
        await service.review_item(1, SrsRating.GOOD)

    assert study.review_logs == {}  # nothing was written
    assert study.history.rows == []  # no history row either
    assert study.items[0].card.due == _NOW.replace(year=2027)  # card untouched


async def test_item_reviews_lists_history_newest_first() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    await study.add_review_log(1, SrsReviewLog(rating=SrsRating.GOOD, review_datetime=_NOW))
    await study.add_review_log(1, SrsReviewLog(rating=SrsRating.AGAIN, review_datetime=_NOW.replace(year=2027)))
    service = _service(study=study)

    history = await service.item_reviews(1)

    assert [log.rating for log in history] == [SrsRating.AGAIN, SrsRating.GOOD]


async def test_item_reviews_unknown_raises_not_found() -> None:
    service = _service(study=FakeStudyItemRepository())

    with pytest.raises(ResourceNotFoundError):
        await service.item_reviews(999)


# --- priority -------------------------------------------------------------


async def test_prioritise_front_pins_to_the_empty_queue_at_zero() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    pinned = await service.prioritise(1, PriorityEdge.FRONT)
    moved_to_back = await service.prioritise(1, PriorityEdge.BACK)

    assert pinned.priority_position == 0
    assert moved_to_back.priority_position == 1
    assert study.priorities == {1: 1}


async def test_prioritise_unknown_item_raises_not_found() -> None:
    service = _service(study=FakeStudyItemRepository())

    with pytest.raises(ResourceNotFoundError):
        await service.prioritise(999, PriorityEdge.FRONT)


async def test_prioritise_a_non_learning_item_conflicts() -> None:
    review_card = make_srs_card(state=SrsState.REVIEW)
    study = FakeStudyItemRepository([make_study_item(item_id=1, card=review_card)])
    service = _service(study=study)

    with pytest.raises(ConflictError):
        await service.prioritise(1, PriorityEdge.BACK)

    assert study.priorities == {}


async def test_deprioritise_is_idempotent_and_unknown_item_is_not_found() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    await service.deprioritise(1)
    await service.deprioritise(1)

    assert study.priorities == {}

    with pytest.raises(ResourceNotFoundError):
        await service.deprioritise(999)


async def test_reviewing_learning_into_review_drops_the_priority() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)
    await service.prioritise(1, PriorityEdge.FRONT)

    result = await service.review_item(1, SrsRating.GOOD)

    assert result.item.priority_position is None
    assert study.priorities == {}


# --- session --------------------------------------------------------------

# The fake repository returns lessons pinned-first (position then id), then the
# unpinned remainder by id; the deterministic shuffler reverses only what it is
# handed, so an expected order shows exactly which block was shuffled.


async def test_lesson_session_keeps_the_pinned_block_and_shuffles_only_the_remainder() -> None:
    items = [make_study_item(item_id=i) for i in (1, 2, 3)]
    study = FakeStudyItemRepository(items)
    study.priorities = {3: 5}
    shuffler = DeterministicShuffler()
    service = _service(study=study, shuffler=shuffler)

    session = await service.session(SessionKind.LESSON)

    assert [item.id for item in session.items] == [3, 2, 1]
    assert shuffler.calls == [[1, 2]]


async def test_review_session_shuffles_the_whole_due_block() -> None:
    review_card = make_srs_card(state=SrsState.REVIEW, due=_NOW)
    relearning_card = make_srs_card(state=SrsState.RELEARNING, due=_NOW)
    not_due_card = make_srs_card(state=SrsState.REVIEW, due=_NOW.replace(year=2027))
    study = FakeStudyItemRepository(
        [
            make_study_item(item_id=1, card=review_card),
            make_study_item(item_id=2, card=relearning_card),
            make_study_item(item_id=3, card=not_due_card),
            make_study_item(item_id=4),  # still learning — excluded from reviews
        ]
    )
    shuffler = DeterministicShuffler()
    service = _service(study=study, shuffler=shuffler)

    session = await service.session(SessionKind.REVIEW)

    assert {item.id for item in session.items} == {1, 2}
    assert sorted(shuffler.calls[0]) == [1, 2]


async def test_session_exposes_each_character_writing_level_with_unknown_as_null() -> None:
    entry = make_dictionary_entry(entry_id=1, simplified="好啊", handwriting_level=2)
    study = FakeStudyItemRepository([make_study_item(item_id=1, entry=entry)])
    dictionary = FakeDictionaryRepository([entry], character_levels={"好": 2})
    service = _service(study=study, dictionary=dictionary)

    session = await service.session(SessionKind.LESSON)

    assert session.items[0].character_writing_levels == {"好": 2, "啊": None}


async def test_empty_session_is_a_fresh_id_and_no_items() -> None:
    service = _service(study=FakeStudyItemRepository())

    first = await service.session(SessionKind.LESSON)
    second = await service.session(SessionKind.LESSON)

    assert first.kind is SessionKind.LESSON
    assert first.items == ()
    assert first.session_id
    assert first.session_id != second.session_id


# --- import_batch ---------------------------------------------------------

_XUE_XI = DictionaryEntry(id=1, simplified="学习", pinyin="xue2 xi2", definitions=("to study",))
_NI_HAO = DictionaryEntry(id=2, simplified="你好", pinyin="ni3 hao3", definitions=("hello",))


def _batch_service(
    entries: list[DictionaryEntry], study: FakeStudyItemRepository | None = None
) -> tuple[StudyService, FakeStudyItemRepository]:
    study = study or FakeStudyItemRepository()
    service = _service(study=study, dictionary=FakeDictionaryRepository(entries))
    return service, study


async def test_import_batch_creates_items_for_matching_rows() -> None:
    service, study = _batch_service([_XUE_XI, _NI_HAO])

    report = await service.import_batch(
        [BatchImportRow(hanzi="学习", pinyin="xue2 xi2"), BatchImportRow(hanzi=" 你好 ", pinyin=" ni3 hao3 ")]
    )

    assert [o.status for o in report.outcomes] == [BatchRowStatus.CREATED, BatchRowStatus.CREATED]
    assert {i.entry.id for i in study.items} == {1, 2}
    assert report.outcomes[0].study_item_id == study.items[0].id


async def test_import_batch_reports_empty_hanzi_and_bad_pinyin_format() -> None:
    service, study = _batch_service([_XUE_XI])

    report = await service.import_batch(
        [BatchImportRow(hanzi="", pinyin="xue2 xi2"), BatchImportRow(hanzi="学习", pinyin="xué xí")]
    )

    assert [o.status for o in report.outcomes] == [BatchRowStatus.ERROR, BatchRowStatus.ERROR]
    assert report.outcomes[0].detail == "hanzi vazio"
    assert "formato" in (report.outcomes[1].detail or "")
    assert study.items == []


async def test_import_batch_matches_regardless_of_case_and_u_spelling() -> None:
    # stored pinyin is sanitised on import (lower-cased, u: -> v); the row is
    # sanitised the same way before the exact match, so e.g. proper-noun
    # capitalisation and the u:/ü digraphs still resolve.
    beijing = DictionaryEntry(id=3, simplified="北京", pinyin="bei3 jing1", definitions=("Beijing",))
    lu = DictionaryEntry(id=4, simplified="绿", pinyin="lv4", definitions=("green",))
    service, study = _batch_service([beijing, lu])

    report = await service.import_batch(
        [BatchImportRow(hanzi="北京", pinyin="Bei3 jing1"), BatchImportRow(hanzi="绿", pinyin="lu:4")]
    )

    assert [o.status for o in report.outcomes] == [BatchRowStatus.CREATED, BatchRowStatus.CREATED]
    assert {i.entry.id for i in study.items} == {3, 4}


async def test_import_batch_reports_unknown_hanzi_and_wrong_reading() -> None:
    service, _ = _batch_service([_XUE_XI])

    report = await service.import_batch(
        [BatchImportRow(hanzi="没有", pinyin="mei2 you3"), BatchImportRow(hanzi="学习", pinyin="xue2 xi5")]
    )

    assert report.outcomes[0].detail == "hanzi não encontrado no dicionário"
    assert report.outcomes[0].candidates == ()
    assert "to study" in (report.outcomes[1].detail or "")
    assert [c.id for c in report.outcomes[1].candidates] == [1]  # offered so it can be added manually anyway


async def test_import_batch_warms_the_stroke_cache_for_created_rows_only() -> None:
    stroke_repository = FakeStrokeRepository()
    stroke_source = FakeHanziStrokeSource({c: make_character_strokes(character=c) for c in "学习你好"})
    service = _service(
        dictionary=FakeDictionaryRepository([_XUE_XI, _NI_HAO]),
        strokes=StrokeService(stroke_repository, stroke_source, build_strokes_telemetry()),
    )

    report = await service.import_batch(
        [
            BatchImportRow(hanzi="学习", pinyin="xue2 xi2"),
            BatchImportRow(hanzi="没有", pinyin="mei2 you3"),  # unresolved — must not warm
        ]
    )

    await asyncio.sleep(0)  # let the fire-and-forget warm-up tasks run

    assert report.outcomes[0].status is BatchRowStatus.CREATED
    assert report.outcomes[1].status is BatchRowStatus.ERROR
    assert set(stroke_repository.rows) == {"学", "习"}


async def test_import_batch_reports_ambiguous_match_with_candidates() -> None:
    reading_a = DictionaryEntry(id=10, simplified="行", pinyin="xing2", definitions=("to walk",))
    reading_b = DictionaryEntry(id=11, simplified="行", pinyin="xing2", definitions=("OK",))
    service, study = _batch_service([reading_a, reading_b])

    report = await service.import_batch([BatchImportRow(hanzi="行", pinyin="xing2")])

    assert report.outcomes[0].status is BatchRowStatus.ERROR
    assert "#10" in (report.outcomes[0].detail or "") and "#11" in (report.outcomes[0].detail or "")
    assert [c.id for c in report.outcomes[0].candidates] == [10, 11]
    assert study.items == []


async def test_import_batch_drops_a_surname_match_in_favour_of_the_common_reading() -> None:
    common = DictionaryEntry(id=20, simplified="明", pinyin="ming2", definitions=("bright",))
    surname = DictionaryEntry(
        id=21,
        simplified="明",
        pinyin="ming2",
        definitions=("Ming Dynasty (1368–1644)", "surname Ming"),
    )
    service, study = _batch_service([common, surname])

    report = await service.import_batch([BatchImportRow(hanzi="明", pinyin="ming2")])

    assert report.outcomes[0].status is BatchRowStatus.CREATED
    assert [item.entry.id for item in study.items] == [20]


async def test_import_batch_hides_surname_candidates_from_the_other_readings_list() -> None:
    common = DictionaryEntry(id=30, simplified="行", pinyin="xing2", definitions=("to walk",))
    surname = DictionaryEntry(id=31, simplified="行", pinyin="hang2", definitions=("surname Hang",))
    service, study = _batch_service([common, surname])

    report = await service.import_batch([BatchImportRow(hanzi="行", pinyin="hang4")])

    outcome = report.outcomes[0]
    assert outcome.status is BatchRowStatus.ERROR
    assert [candidate.id for candidate in outcome.candidates] == [30]
    assert "#31" not in (outcome.detail or "")
    assert study.items == []


async def test_import_batch_keeps_a_surname_candidate_when_no_common_entry_exists() -> None:
    surname = DictionaryEntry(id=40, simplified="区", pinyin="ou1", definitions=("surname Ou",))
    service, study = _batch_service([surname])

    report = await service.import_batch([BatchImportRow(hanzi="区", pinyin="ou1")])

    assert report.outcomes[0].status is BatchRowStatus.CREATED
    assert [item.entry.id for item in study.items] == [40]


async def test_import_batch_keeps_a_genuine_ambiguity_after_dropping_the_surname() -> None:
    walk = DictionaryEntry(id=50, simplified="行", pinyin="xing2", definitions=("to walk",))
    ok = DictionaryEntry(id=51, simplified="行", pinyin="xing2", definitions=("OK",))
    surname = DictionaryEntry(id=52, simplified="行", pinyin="xing2", definitions=("surname Xing",))
    service, study = _batch_service([walk, ok, surname])

    report = await service.import_batch([BatchImportRow(hanzi="行", pinyin="xing2")])

    outcome = report.outcomes[0]
    assert outcome.status is BatchRowStatus.ERROR
    assert [candidate.id for candidate in outcome.candidates] == [50, 51]
    assert study.items == []


async def test_import_batch_treats_an_already_queued_exact_match_as_duplicate() -> None:
    walk = DictionaryEntry(id=10, simplified="行", pinyin="xing2", definitions=("to walk",))
    ok = DictionaryEntry(id=11, simplified="行", pinyin="xing2", definitions=("OK",))
    study = FakeStudyItemRepository([make_study_item(entry=walk)])
    service, _ = _batch_service([walk, ok], study=study)

    report = await service.import_batch([BatchImportRow(hanzi="行", pinyin="xing2")])

    assert report.outcomes[0].status is BatchRowStatus.SKIPPED
    assert report.outcomes[0].detail == "já está na fila"


async def test_import_batch_treats_an_already_queued_other_reading_as_duplicate() -> None:
    grape = DictionaryEntry(id=20, simplified="葡萄", pinyin="pu2 tao5", definitions=("grape",))
    study = FakeStudyItemRepository([make_study_item(entry=grape)])
    service, _ = _batch_service([grape], study=study)

    report = await service.import_batch([BatchImportRow(hanzi="葡萄", pinyin="pu2 tao2")])

    assert report.outcomes[0].status is BatchRowStatus.SKIPPED
    assert report.outcomes[0].detail == "já está na fila"


async def test_import_batch_reports_a_single_other_reading_with_its_own_reason() -> None:
    adult = DictionaryEntry(id=30, simplified="大人", pinyin="da4 ren5", definitions=("adult",))
    service, study = _batch_service([adult])

    report = await service.import_batch([BatchImportRow(hanzi="大人", pinyin="da4 ren2")])

    outcome = report.outcomes[0]
    assert outcome.status is BatchRowStatus.ERROR
    assert outcome.reason is ImportSkipReason.OTHER_READING
    assert [c.id for c in outcome.candidates] == [30]
    assert study.items == []


async def test_import_batch_keeps_a_multi_other_reading_as_ambiguous() -> None:
    walk = DictionaryEntry(id=40, simplified="行", pinyin="xing2", definitions=("to walk",))
    line = DictionaryEntry(id=41, simplified="行", pinyin="hang2", definitions=("line",))
    service, _ = _batch_service([walk, line])

    report = await service.import_batch([BatchImportRow(hanzi="行", pinyin="hang4")])

    outcome = report.outcomes[0]
    assert outcome.status is BatchRowStatus.ERROR
    assert outcome.reason is ImportSkipReason.AMBIGUOUS
    assert [c.id for c in outcome.candidates] == [40, 41]


async def test_import_batch_skips_rows_already_queued_or_duplicated_in_file() -> None:
    study = FakeStudyItemRepository([make_study_item(entry=_NI_HAO)])
    service, study = _batch_service([_XUE_XI, _NI_HAO], study=study)

    report = await service.import_batch(
        [
            BatchImportRow(hanzi="你好", pinyin="ni3 hao3"),  # already in the queue
            BatchImportRow(hanzi="学习", pinyin="xue2 xi2"),  # new
            BatchImportRow(hanzi="学习", pinyin="xue2 xi2"),  # duplicate within the file
        ]
    )

    assert [o.status for o in report.outcomes] == [
        BatchRowStatus.SKIPPED,
        BatchRowStatus.CREATED,
        BatchRowStatus.SKIPPED,
    ]
    assert sum(1 for i in study.items if i.entry.id == 1) == 1


# --- synonyms -------------------------------------------------------------


async def test_set_synonyms_trims_drops_blanks_and_dedupes_case_insensitively() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    item = await service.set_synonyms(1, ["  to study ", "", "TO STUDY", "aprender", "   "])

    assert item.synonyms == ("to study", "aprender")
    assert study.items[0].synonyms == ("to study", "aprender")


async def test_set_synonyms_replaces_the_whole_list() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)
    await service.set_synonyms(1, ["a", "b"])

    item = await service.set_synonyms(1, ["c"])

    assert item.synonyms == ("c",)


async def test_set_synonyms_checks_the_cap_after_deduping() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    # more raw entries than the cap, but duplicates collapse below it
    item = await service.set_synonyms(1, [f"sin{i}" for i in range(MAX_SYNONYMS)] + ["SIN0"])

    assert len(item.synonyms) == MAX_SYNONYMS


async def test_set_synonyms_rejects_more_than_the_cap() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    with pytest.raises(ValidationError):
        await service.set_synonyms(1, [f"sin{i}" for i in range(MAX_SYNONYMS + 1)])

    assert study.items[0].synonyms == ()


async def test_set_synonyms_rejects_an_entry_over_the_length_cap() -> None:
    study = FakeStudyItemRepository([make_study_item(item_id=1)])
    service = _service(study=study)

    with pytest.raises(ValidationError):
        await service.set_synonyms(1, ["x" * (MAX_SYNONYM_LENGTH + 1)])


async def test_set_synonyms_unknown_item_raises_not_found() -> None:
    service = _service(study=FakeStudyItemRepository())

    with pytest.raises(ResourceNotFoundError):
        await service.set_synonyms(999, ["a"])
