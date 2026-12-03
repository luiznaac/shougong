"""Shared test builders and in-memory fakes.

Import from here instead of hand-rolling doubles in each test.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count, pairwise
from typing import Any, TypeVar

from opentelemetry import metrics as otel_metrics
from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from shougong.application.settings import Settings
from shougong.application.telemetry import Telemetry
from shougong.usecase.commons.page import Page
from shougong.usecase.configuration.transaction import ITransactionTemplate
from shougong.usecase.dictionary.gateway import (
    ICedictSource,
    IDictionaryRepository,
    IHskCharacterSource,
    IHskDatasetSource,
    IOfficialHskSource,
)
from shougong.usecase.dictionary.model import (
    CedictRecord,
    DictionaryEntry,
    DictionaryWordGroup,
    HskCharacter,
    HskDatasetWord,
    RelatedEntry,
    RelatedEntryPage,
    group_entries,
)
from shougong.usecase.hanzihero.gateway import (
    IBatchImporter,
    IHanziHeroConnectionRepository,
    IHanziHeroExportGateway,
    IHanziHeroLoginGateway,
)
from shougong.usecase.hanzihero.model import HanziHeroConnection, HanziHeroExports
from shougong.usecase.health.checker import HealthCheckResult, IHealthChecker
from shougong.usecase.insights.gateway import IInsightRepository
from shougong.usecase.insights.model import (
    GradeWindow,
    InsightBucket,
    ReviewGrade,
    StudyCounts,
    StudyDistribution,
)
from shougong.usecase.insights.policy import DIFFICULTY_BANDS, WINDOW_SIZE, is_leech, order_leeches
from shougong.usecase.reading.gateway import (
    DialogueLine,
    IReadingHistoryRepository,
    IReadingTextGateway,
    IReadingTopicRepository,
    IReadingWordUsageRepository,
    ISegmenter,
    ReadingDraft,
    RejectedDraft,
    SegmentedToken,
)
from shougong.usecase.reading.model import (
    OTHER_MODEL_LABEL,
    GeneratedReading,
    PartOfSpeech,
    ReadingFormat,
    ReadingGenerationError,
    ReadingRequest,
    ReadingSummary,
    ReadingTopic,
    SavedReadingText,
)
from shougong.usecase.reading.proficiency import BudgetAudience
from shougong.usecase.reading.summary import extra_word_count, match_snippet, preview
from shougong.usecase.reading.working_set import WordUsage, WorkingSet
from shougong.usecase.srs.engine import ISrsEngine
from shougong.usecase.srs.model import SrsCard, SrsRating, SrsReviewLog, SrsState
from shougong.usecase.strokes.gateway import IHanziStrokeSource, IStrokeRepository
from shougong.usecase.strokes.model import CharacterStrokes, StrokeLookupResult
from shougong.usecase.strokes.telemetry import StrokesTelemetry
from shougong.usecase.study.gateway import IStudyItemRepository
from shougong.usecase.study.model import (
    BatchImportOutcome,
    BatchImportReport,
    BatchImportRow,
    BatchRowStatus,
    ItemSource,
    PriorityEdge,
    SessionKind,
    StudyItem,
    StudyItemFilters,
    StudyItemSort,
)
from shougong.usecase.study.shuffler import IShuffler
from shougong.usecase.study_item_history.gateway import IStudyItemHistoryRepository
from shougong.usecase.study_item_history.model import StudyItemHistory

_T = TypeVar("_T")

_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


def make_dictionary_entry(
    *,
    entry_id: int = 1,
    simplified: str = "学",
    pinyin: str = "xue2",
    definitions: tuple[str, ...] = ("to learn", "to study"),
    hsk_level: int | None = None,
    pos_tags: tuple[str, ...] = (),
    handwriting_level: int | None = None,
) -> DictionaryEntry:
    return DictionaryEntry(
        id=entry_id,
        simplified=simplified,
        pinyin=pinyin,
        definitions=definitions,
        hsk_level=hsk_level,
        pos_tags=pos_tags,
        handwriting_level=handwriting_level,
    )


def make_srs_card(
    *,
    state: SrsState = SrsState.LEARNING,
    due: datetime = _EPOCH,
    last_review: datetime | None = None,
) -> SrsCard:
    return SrsCard(state=state, stability=None, difficulty=None, due=due, last_review=last_review)


def make_study_item(
    *,
    item_id: int = 1,
    entry: DictionaryEntry | None = None,
    card: SrsCard | None = None,
    created_at: datetime = _EPOCH,
    priority_position: int | None = None,
) -> StudyItem:
    return StudyItem(
        id=item_id,
        entry=entry or make_dictionary_entry(),
        card=card or make_srs_card(),
        created_at=created_at,
        priority_position=priority_position,
    )


class FakeTransactionTemplate(ITransactionTemplate):
    """Runs the block straight through — no real transaction."""

    async def execute(self, block: Callable[[], Awaitable[_T]]) -> _T:
        return await block()


class FakeDictionaryRepository(IDictionaryRepository):
    def __init__(
        self,
        entries: list[DictionaryEntry] | None = None,
        *,
        study_items: Mapping[int, int] | None = None,
        enrichment_version: int | None = None,
        protected: set[int] | None = None,
        official_level_totals: Mapping[int, int] | None = None,
        character_levels: Mapping[str, int] | None = None,
    ) -> None:
        self.entries: list[DictionaryEntry] = list(entries or [])
        # entry id -> the id of the study item queuing it
        self.study_items: dict[int, int] = dict(study_items or {})
        # entry ids a study item or its history references; never cleaned up
        self.protected: set[int] = set(protected or ()) | set(self.study_items)
        self.stored_enrichment_version = enrichment_version
        self.stored_official_level_totals: dict[int, int] | None = (
            dict(official_level_totals) if official_level_totals is not None else None
        )
        self.character_levels: dict[str, int] = dict(character_levels or {})
        self.hsk_words_calls = 0
        self._ids = count(1)

    async def search(self, query: str, *, limit: int, offset: int) -> Page[DictionaryWordGroup]:
        matches = [e for e in self.entries if query in e.simplified or query in e.pinyin]
        groups = group_entries(matches)
        return Page(
            items=tuple(groups[offset : offset + limit]),
            total=len(groups),
            limit=limit,
            offset=offset,
        )

    async def find_by_simplified(self, simplified: str) -> list[DictionaryEntry]:
        return sorted((e for e in self.entries if e.simplified == simplified), key=lambda e: e.id)

    async def find_by_simplified_many(self, simplified_words: Sequence[str]) -> list[DictionaryEntry]:
        wanted = set(simplified_words)
        return sorted((e for e in self.entries if e.simplified in wanted), key=lambda e: e.id)

    async def get(self, entry_id: int) -> DictionaryEntry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    async def find_related(self, target: DictionaryEntry, *, limit: int, offset: int) -> RelatedEntryPage:
        target_chars = set(target.simplified)
        related = [
            entry
            for entry in self.entries
            if entry.id != target.id and entry.simplified != target.simplified and target_chars & set(entry.simplified)
        ]
        related.sort(
            key=lambda entry: (
                -len(target_chars & set(entry.simplified)),
                entry.handwriting_level is None,
                entry.handwriting_level or 0,
                len(entry.simplified),
                entry.id,
            )
        )
        page = related[offset : offset + limit]
        return (
            [RelatedEntry(entry=entry, study_item_id=self.study_items.get(entry.id)) for entry in page],
            len(related),
        )

    async def count(self) -> int:
        return len(self.entries)

    async def list_all(self) -> list[DictionaryEntry]:
        return sorted(self.entries, key=lambda e: e.id)

    async def protected_entry_ids(self) -> frozenset[int]:
        return frozenset(self.protected)

    async def delete_entries(self, entry_ids: Sequence[int]) -> int:
        wanted = set(entry_ids)
        before = len(self.entries)
        self.entries = [e for e in self.entries if e.id not in wanted]
        return before - len(self.entries)

    async def bulk_add(self, records: Sequence[CedictRecord]) -> int:
        for record in records:
            self.entries.append(
                DictionaryEntry(
                    id=next(self._ids),
                    simplified=record.simplified,
                    pinyin=record.pinyin,
                    definitions=record.definitions,
                )
            )
        return len(records)

    async def apply_enrichment(self, dataset: Mapping[str, HskDatasetWord]) -> int:
        for i, entry in enumerate(self.entries):
            word = dataset.get(entry.simplified)
            if word is None:
                self.entries[i] = replace(entry, hsk_level=None, pos_tags=())
            else:
                self.entries[i] = replace(entry, hsk_level=word.hsk_level, pos_tags=word.pos_tags)
        return len(dataset)

    async def enrichment_version(self) -> int | None:
        return self.stored_enrichment_version

    async def official_level_totals(self) -> dict[int, int] | None:
        return None if self.stored_official_level_totals is None else dict(self.stored_official_level_totals)

    async def set_enrichment_version(self, version: int, level_totals: Mapping[int, int]) -> None:
        self.stored_enrichment_version = version
        self.stored_official_level_totals = dict(level_totals)

    async def hsk_words(self) -> list[HskDatasetWord]:
        self.hsk_words_calls += 1
        seen: dict[str, HskDatasetWord] = {}
        for e in self.entries:
            if e.hsk_level is not None and e.simplified not in seen:
                seen[e.simplified] = HskDatasetWord(simplified=e.simplified, hsk_level=e.hsk_level, pos_tags=e.pos_tags)
        return list(seen.values())

    async def apply_character_levels(self, levels: Mapping[str, int]) -> int:
        self.character_levels.update(levels)
        return len(levels)

    async def simplified_forms(self) -> list[tuple[int, str]]:
        return [(entry.id, entry.simplified) for entry in self.entries]

    async def character_writing_levels(self, characters: Sequence[str]) -> Mapping[str, int]:
        return {
            character: self.character_levels[character]
            for character in characters
            if character in self.character_levels
        }

    async def set_handwriting_levels(self, levels: Mapping[int, int | None]) -> int:
        for index, entry in enumerate(self.entries):
            if entry.id in levels:
                self.entries[index] = replace(entry, handwriting_level=levels[entry.id])
        return len(levels)


class FakeCedictSource(ICedictSource):
    def __init__(self, records: list[CedictRecord] | None = None) -> None:
        self.records: list[CedictRecord] = list(records or [])
        self.fetch_calls = 0

    async def fetch(self) -> list[CedictRecord]:
        self.fetch_calls += 1
        return list(self.records)


def make_character_strokes(
    *,
    character: str = "学",
    strokes: tuple[str, ...] = ("M 1 1 L 2 2",),
    medians: tuple[tuple[tuple[float, float], ...], ...] = (((1.0, 1.0), (2.0, 2.0)),),
) -> CharacterStrokes:
    return CharacterStrokes(character=character, strokes=strokes, medians=medians)


class FakeStrokeRepository(IStrokeRepository):
    def __init__(self) -> None:
        self.rows: dict[str, StrokeLookupResult] = {}

    async def find(self, character: str) -> StrokeLookupResult | None:
        return self.rows.get(character)

    async def save(self, character: str, strokes: CharacterStrokes | None) -> None:
        self.rows[character] = StrokeLookupResult(character=character, strokes=strokes)


class FakeHanziStrokeSource(IHanziStrokeSource):
    def __init__(self, data: dict[str, CharacterStrokes | None] | None = None) -> None:
        self.data: dict[str, CharacterStrokes | None] = dict(data or {})
        self.fetch_calls = 0

    async def fetch(self, character: str) -> CharacterStrokes | None:
        self.fetch_calls += 1
        return self.data.get(character)


class FakeHanziHeroConnectionRepository(IHanziHeroConnectionRepository):
    def __init__(self, connection: HanziHeroConnection | None = None) -> None:
        self.connection = connection

    async def get(self) -> HanziHeroConnection | None:
        return self.connection

    async def save(self, connection: HanziHeroConnection) -> None:
        self.connection = connection


class StubHanziHeroLoginGateway(IHanziHeroLoginGateway):
    """Returns a fixed session cookie, or raises the configured error, recording every attempt."""

    def __init__(
        self,
        *,
        session_cookie: str = "_hanzi_hero_key=session",
        error: BaseException | None = None,
    ) -> None:
        self.session_cookie = session_cookie
        self.error = error
        self.calls: list[tuple[str, str]] = []

    async def log_in(self, identifier: str, password: str) -> str:
        self.calls.append((identifier, password))
        if self.error is not None:
            raise self.error
        return self.session_cookie


class StubHanziHeroExportGateway(IHanziHeroExportGateway):
    """Returns fixed raw exports, or raises the configured error, recording the cookie it saw."""

    def __init__(
        self,
        exports: HanziHeroExports | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self.exports = exports or HanziHeroExports(characters="", words="", dictionary="")
        self.error = error
        self.calls: list[str] = []

    async def fetch_exports(self, session_cookie: str) -> HanziHeroExports:
        self.calls.append(session_cookie)
        if self.error is not None:
            raise self.error
        return self.exports


class RecordingBatchImporter(IBatchImporter):
    """Records each chunk the sync submits and reports a status per row."""

    def __init__(
        self,
        *,
        statuses: Sequence[BatchRowStatus] | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.statuses = list(statuses) if statuses is not None else None
        self.error = error
        self.calls: list[tuple[tuple[BatchImportRow, ...], ItemSource]] = []

    async def import_batch(
        self, rows: Sequence[BatchImportRow], *, source: ItemSource = ItemSource.IMPORT
    ) -> BatchImportReport:
        self.calls.append((tuple(rows), source))
        if self.error is not None:
            raise self.error
        outcomes = tuple(
            BatchImportOutcome(
                row=index,
                hanzi=row.hanzi,
                pinyin=row.pinyin,
                status=status,
                study_item_id=index if status is BatchRowStatus.CREATED else None,
            )
            for index, (row, status) in enumerate(zip(rows, self._statuses(len(rows)), strict=True), start=1)
        )
        return BatchImportReport(outcomes=outcomes)

    def _statuses(self, count: int) -> list[BatchRowStatus]:
        return self.statuses if self.statuses is not None else [BatchRowStatus.CREATED] * count


def build_strokes_telemetry() -> StrokesTelemetry:
    """The strokes collaborator over the API's no-op meter — behaviour tests never read signals."""
    return StrokesTelemetry(otel_metrics.NoOpMeter("tests.strokes"))


class StubSrsEngine(ISrsEngine):
    """Deterministic engine: new cards are due `now`, a review pushes due out a day."""

    def new_card(self, now: datetime) -> SrsCard:
        return make_srs_card(due=now)

    def review(self, card: SrsCard, rating: SrsRating, now: datetime) -> tuple[SrsCard, SrsReviewLog]:
        next_card = SrsCard(
            state=SrsState.REVIEW,
            stability=1.0,
            difficulty=5.0,
            due=now + timedelta(days=1),
            last_review=now,
        )
        return next_card, SrsReviewLog(rating=rating, review_datetime=now)


class FakeStudyItemHistoryRepository(IStudyItemHistoryRepository):
    def __init__(self) -> None:
        self.rows: list[StudyItemHistory] = []  # every recorded snapshot, in write order

    async def record(self, item: StudyItem, recorded_at: datetime) -> None:
        self.rows.append(
            StudyItemHistory(
                study_item_id=item.id,
                entry=item.entry,
                card=item.card,
                created_at=recorded_at,
            )
        )

    def _newest_first(self, rows: list[StudyItemHistory]) -> list[StudyItemHistory]:
        # ties broken by later write first, mirroring the repo's created_at/id DESC
        write_order = {id(row): i for i, row in enumerate(self.rows)}
        return sorted(rows, key=lambda r: (r.created_at, write_order[id(r)]), reverse=True)

    async def list_for_item(self, item_id: int, *, limit: int, offset: int) -> list[StudyItemHistory]:
        rows = self._newest_first([r for r in self.rows if r.study_item_id == item_id])
        return rows[offset : offset + limit]

    async def list_learning_to_review_transitions(self, *, limit: int, offset: int) -> list[StudyItemHistory]:
        by_item: dict[int, list[StudyItemHistory]] = {}
        for row in self.rows:
            by_item.setdefault(row.study_item_id, []).append(row)
        transitions: list[StudyItemHistory] = []
        for trail in by_item.values():
            for previous, current in pairwise(trail):  # rows are in write == trail order
                if previous.card.state is SrsState.LEARNING and current.card.state is SrsState.REVIEW:
                    transitions.append(current)
        return self._newest_first(transitions)[offset : offset + limit]


class DeterministicShuffler(IShuffler):
    """Reverses its input, so an ordering test can see the shuffler ran and on what."""

    def __init__(self) -> None:
        self.calls: list[list[int]] = []

    def shuffle(self, items: Sequence[StudyItem]) -> list[StudyItem]:
        self.calls.append([item.id for item in items])
        return list(reversed(items))


class FakeStudyItemRepository(IStudyItemRepository):
    def __init__(
        self,
        items: list[StudyItem] | None = None,
        *,
        history: FakeStudyItemHistoryRepository | None = None,
    ) -> None:
        self.items: list[StudyItem] = list(items or [])
        self.review_logs: dict[int, list[SrsReviewLog]] = {}
        self.priorities: dict[int, int] = {}
        self.history = history or FakeStudyItemHistoryRepository()
        self.list_known_entries_calls = 0
        self._ids = count(1)

    def _with_priority(self, item: StudyItem) -> StudyItem:
        return replace(item, priority_position=self.priorities.get(item.id))

    async def create(self, entry: DictionaryEntry, card: SrsCard, created_at: datetime) -> StudyItem:
        item = StudyItem(id=next(self._ids), entry=entry, card=card, created_at=created_at)
        self.items.append(item)
        await self.history.record(item, created_at)
        return item

    async def get(self, item_id: int) -> StudyItem | None:
        found = next((i for i in self.items if i.id == item_id), None)
        return self._with_priority(found) if found is not None else None

    async def exists_for_entry(self, entry_id: int) -> bool:
        return any(i.entry.id == entry_id for i in self.items)

    async def get_many(self, item_ids: Sequence[int]) -> list[StudyItem]:
        wanted = set(item_ids)
        return [item for item in self.items if item.id in wanted]

    async def list_known_entries(self) -> list[DictionaryEntry]:
        self.list_known_entries_calls += 1
        return [item.entry for item in self.items]

    async def prioritise(self, item_id: int, edge: PriorityEdge) -> StudyItem:
        item = await self.get(item_id)
        if item is None:
            raise KeyError(item_id)
        if self.priorities:
            extreme = min(self.priorities.values()) if edge is PriorityEdge.FRONT else max(self.priorities.values())
            position = extreme - 1 if edge is PriorityEdge.FRONT else extreme + 1
        else:
            position = 0
        self.priorities[item_id] = position
        return replace(item, priority_position=position)

    async def deprioritise(self, item_id: int) -> None:
        self.priorities.pop(item_id, None)

    async def set_synonyms(self, item_id: int, synonyms: Sequence[str]) -> StudyItem:
        for index, item in enumerate(self.items):
            if item.id == item_id:
                updated = replace(item, synonyms=tuple(synonyms))
                self.items[index] = updated
                return self._with_priority(updated)
        raise KeyError(item_id)

    async def list_for_session(self, kind: SessionKind, *, now: datetime) -> list[StudyItem]:
        if kind is SessionKind.LESSON:
            matching = [i for i in self.items if i.card.state is SrsState.LEARNING]
        else:
            matching = [i for i in self.items if i.card.state is not SrsState.LEARNING and i.card.due <= now]
        rows = [self._with_priority(i) for i in matching]
        return sorted(rows, key=lambda i: (i.priority_position is None, i.priority_position or 0, i.id))

    def _grade_windows(self) -> list[GradeWindow]:
        windows: list[GradeWindow] = []
        for item_id, logs in self.review_logs.items():
            indexed = list(enumerate(logs))
            newest = [
                log
                for _, log in sorted(indexed, key=lambda pair: (pair[1].review_datetime, pair[0]), reverse=True)[
                    :WINDOW_SIZE
                ]
            ]
            windows.append(
                GradeWindow(
                    study_item_id=item_id,
                    grades=tuple(ReviewGrade(rating=log.rating, review_datetime=log.review_datetime) for log in newest),
                )
            )
        return windows

    async def list(self, filters: StudyItemFilters, *, limit: int, offset: int) -> Page[StudyItem]:
        rows = [self._with_priority(i) for i in self.items]
        if filters.due_from is not None:
            rows = [i for i in rows if i.card.due >= filters.due_from]
        if filters.due_to is not None:
            rows = [i for i in rows if i.card.due < filters.due_to]
        if filters.states:
            rows = [i for i in rows if i.card.state in filters.states]
        if filters.handwriting_levels:
            rows = [i for i in rows if i.entry.handwriting_level in filters.handwriting_levels]
        if filters.pos_tags:
            wanted = set(filters.pos_tags)
            rows = [i for i in rows if wanted & set(i.entry.pos_tags)]
        if filters.search is not None:
            needle = filters.search.lower()
            rows = [i for i in rows if needle in i.entry.simplified.lower() or needle in i.entry.pinyin.lower()]
        windows = self._grade_windows() if filters.leech else []
        if filters.leech:
            leeches = [window.study_item_id for window in windows if is_leech(window)]
            rows = [i for i in rows if i.id in leeches]
        if filters.leech and filters.sort is None:
            order = {rank.study_item_id: index for index, rank in enumerate(order_leeches(windows))}
            rows.sort(key=lambda i: order[i.id])
        else:
            sort = filters.sort or StudyItemSort.DUE_ASC
            if sort is StudyItemSort.CREATED_DESC:
                rows.sort(key=lambda i: (i.created_at, i.id), reverse=True)
            elif sort is StudyItemSort.STABILITY_ASC:
                rows.sort(key=lambda i: (i.card.stability is None, i.card.stability or 0.0, i.id))
            else:
                rows.sort(key=lambda i: (i.card.due, i.id))
        return Page(items=tuple(rows[offset : offset + limit]), total=len(rows), limit=limit, offset=offset)

    async def update_card(self, item_id: int, card: SrsCard, changed_at: datetime) -> StudyItem:
        for index, item in enumerate(self.items):
            if item.id == item_id:
                if item.card.state is SrsState.LEARNING and card.state is not SrsState.LEARNING:
                    self.priorities.pop(item_id, None)
                updated = replace(item, card=card, priority_position=self.priorities.get(item_id))
                self.items[index] = updated
                await self.history.record(updated, changed_at)
                return updated
        raise KeyError(item_id)

    async def add_review_log(self, item_id: int, log: SrsReviewLog) -> None:
        self.review_logs.setdefault(item_id, []).append(log)

    async def list_reviews(self, item_id: int, *, limit: int, offset: int) -> list[SrsReviewLog]:
        logs = self.review_logs.get(item_id, [])
        # newest first; ties broken by later insertion first, mirroring the repo's id DESC
        order = sorted(range(len(logs)), key=lambda i: (logs[i].review_datetime, i), reverse=True)
        return [logs[i] for i in order][offset : offset + limit]


class FakeInsightRepository(IInsightRepository):
    """Read-only (it exposes no write method at all), so a test using it proves
    the insight service can never record a practice grade."""

    def __init__(
        self,
        windows: list[GradeWindow] | None = None,
        *,
        mistakes: InsightBucket | None = None,
        learned: InsightBucket | None = None,
        counts: StudyCounts | None = None,
        stability: Sequence[int] | None = None,
        difficulty: Mapping[str, int] | None = None,
        due_windows: Sequence[int] | None = None,
        transitions: Sequence[datetime] | None = None,
        leeches: int = 0,
    ) -> None:
        self.windows: list[GradeWindow] = list(windows or [])
        self.mistakes = mistakes or InsightBucket(total=0, items=())
        self.learned = learned or InsightBucket(total=0, items=())
        self.counts = counts or StudyCounts(total=0, learning=0, due=0, due_learning=0)
        self.stability = list(stability or [0, 0, 0, 0, 0])
        self.difficulty = dict(difficulty or dict.fromkeys(DIFFICULTY_BANDS, 0))
        self.due_windows = list(due_windows or [])
        self.transitions = list(transitions or [])
        self.leeches = leeches
        self.window_calls: list[tuple[tuple[int, ...] | None, int]] = []
        self.mistake_calls: list[tuple[datetime, datetime, int]] = []
        self.learned_calls: list[tuple[datetime, datetime, int]] = []
        self.counts_calls: list[datetime] = []
        self.distribution_calls: list[tuple[float, ...]] = []
        self.due_window_calls: list[list[tuple[datetime, datetime]]] = []
        self.leech_count_calls: list[tuple[int, int]] = []
        self.transition_calls = 0

    async def list_grade_windows(self, item_ids: Sequence[int] | None, *, window_size: int) -> list[GradeWindow]:
        self.window_calls.append((None if item_ids is None else tuple(item_ids), window_size))
        if item_ids is None:
            return list(self.windows)
        wanted = set(item_ids)
        return [window for window in self.windows if window.study_item_id in wanted]

    async def recent_mistakes(self, *, start: datetime, end: datetime, limit: int) -> InsightBucket:
        self.mistake_calls.append((start, end, limit))
        return self.mistakes

    async def recently_learned(self, *, start: datetime, end: datetime, limit: int) -> InsightBucket:
        self.learned_calls.append((start, end, limit))
        return self.learned

    async def study_counts(self, *, now: datetime) -> StudyCounts:
        self.counts_calls.append(now)
        return self.counts

    async def study_distribution(self, *, boundaries: Sequence[float]) -> StudyDistribution:
        self.distribution_calls.append(tuple(boundaries))
        return StudyDistribution(
            stability=tuple(self.stability),
            difficulty=dict(self.difficulty),
        )

    async def leech_count(self, *, window_size: int, threshold: int) -> int:
        self.leech_count_calls.append((window_size, threshold))
        return self.leeches

    async def due_counts_in_windows(self, windows: Sequence[tuple[datetime, datetime]]) -> list[int]:
        self.due_window_calls.append(list(windows))
        return list(self.due_windows)

    async def learning_to_review_instants(self) -> list[datetime]:
        self.transition_calls += 1
        return list(self.transitions)


# A canned gateway response: a plain string is the text; a dict is
# {"text": ..., "lines": [{"speaker", "text"}, ...]} for dialogue; an error is
# raised on the call that reaches it.
FakeReadingResponse = str | dict[str, object] | ReadingGenerationError


class FakeReadingTextGateway(IReadingTextGateway):
    """Returns a canned text; records what it was called with (a single shot,
    never retried)."""

    def __init__(
        self, response: FakeReadingResponse | Sequence[FakeReadingResponse], *, tokens_per_call: int = 100
    ) -> None:
        # One item → returned every call; a sequence → one per call, last repeats.
        single = isinstance(response, (str, dict, ReadingGenerationError))
        self._responses = [response] if single else list(response)
        self._tokens_per_call = tokens_per_call
        self.calls: list[dict[str, object]] = []
        self.models: tuple[str, ...] = ("fake-model",)

    async def list_models(self) -> tuple[str, ...]:
        return self.models

    def model_label(self, requested: str) -> str:
        return requested if requested in self.models else OTHER_MODEL_LABEL

    async def generate(
        self,
        *,
        working_set: WorkingSet,
        text_format: ReadingFormat,
        max_extra_words: int,
        model: str,
        topic: str | None,
        budget_audience: BudgetAudience,
        avoid_openings: Sequence[str] = (),
        speakers: Sequence[str] = (),
        prior_attempts: Sequence[RejectedDraft] = (),
    ) -> ReadingDraft:
        self.calls.append(
            {
                "working_set": working_set,
                "text_format": text_format,
                "max_extra_words": max_extra_words,
                "model": model,
                "topic": topic,
                "budget_audience": budget_audience,
                "avoid_openings": tuple(avoid_openings),
                "speakers": tuple(speakers),
                "prior_attempts": tuple(prior_attempts),
            }
        )
        response = self._responses[min(len(self.calls) - 1, len(self._responses) - 1)]
        if isinstance(response, ReadingGenerationError):
            raise response
        if isinstance(response, str):
            text, lines = response, ()
        else:
            text = str(response["text"])
            lines = tuple(
                DialogueLine(speaker=str(entry["speaker"]), text=str(entry["text"]))
                for entry in response.get("lines", [])  # type: ignore[union-attr]
            )
        return ReadingDraft(
            text=text,
            prompt_tokens=self._tokens_per_call,
            completion_tokens=self._tokens_per_call,
            lines=lines,
        )


def make_segmented_token(text: str, *, part_of_speech: PartOfSpeech | None = PartOfSpeech.NOUN) -> SegmentedToken:
    return SegmentedToken(text=text, part_of_speech=part_of_speech)


class FakeSegmenter(ISegmenter):
    """Maps exact input text to a canned token tuple set up by the test —
    decoupled from real jieba behaviour."""

    def __init__(self, mapping: dict[str, tuple[SegmentedToken, ...]]) -> None:
        self.mapping: dict[str, tuple[SegmentedToken, ...]] = dict(mapping)

    def segment(self, text: str) -> tuple[SegmentedToken, ...]:
        return self.mapping[text]


class FakeReadingHistoryRepository(IReadingHistoryRepository):
    def __init__(self) -> None:
        self.saved: list[SavedReadingText] = []
        self._ids = count(1)

    async def save(self, request: ReadingRequest, reading: GeneratedReading, created_at: datetime) -> SavedReadingText:
        saved = SavedReadingText(id=next(self._ids), request=request, reading=reading, created_at=created_at)
        self.saved.append(saved)
        return saved

    async def list(self, *, limit: int, offset: int) -> list[SavedReadingText]:
        newest_first = sorted(self.saved, key=lambda s: s.id, reverse=True)
        return newest_first[offset : offset + limit]

    async def get(self, reading_id: int) -> SavedReadingText | None:
        return next((s for s in self.saved if s.id == reading_id), None)

    async def list_summaries(
        self, *, limit: int, offset: int, match_text: str | None = None
    ) -> tuple[list[ReadingSummary], int]:
        newest_first = sorted(self.saved, key=lambda s: (s.created_at, s.id), reverse=True)
        matched = [
            saved
            for saved in newest_first
            if match_text is None or match_snippet(saved.reading.tokens, match_text) is not None
        ]
        page = [
            ReadingSummary(
                id=saved.id,
                format=saved.reading.format,
                topic=saved.request.topic,
                topic_generated=saved.request.topic_generated,
                model=saved.request.model,
                extra_word_count=extra_word_count(saved.reading.tokens, saved.reading.attempts),
                token_count=len(saved.reading.tokens),
                attempt_count=saved.reading.attempt_count,
                created_at=saved.created_at,
                preview=preview(saved.reading.tokens),
                match=None if match_text is None else match_snippet(saved.reading.tokens, match_text),
            )
            for saved in matched[offset : offset + limit]
        ]
        return page, len(matched)


class FakeOfficialHskSource(IOfficialHskSource):
    def __init__(self, levels: dict[str, int] | None = None) -> None:
        self.levels: dict[str, int] = dict(levels or {})
        self.fetch_calls = 0

    async def fetch(self) -> dict[str, int]:
        self.fetch_calls += 1
        return dict(self.levels)


class FakeHskDatasetSource(IHskDatasetSource):
    def __init__(self, pos_tags: dict[str, tuple[str, ...]] | None = None) -> None:
        self.pos_tags: dict[str, tuple[str, ...]] = dict(pos_tags or {})
        self.fetch_calls = 0

    async def fetch(self) -> dict[str, tuple[str, ...]]:
        self.fetch_calls += 1
        return dict(self.pos_tags)


class FakeHskCharacterSource(IHskCharacterSource):
    def __init__(self, characters: dict[str, HskCharacter] | None = None) -> None:
        self.characters: dict[str, HskCharacter] = dict(characters or {})
        self.fetch_calls = 0

    async def fetch(self) -> dict[str, HskCharacter]:
        self.fetch_calls += 1
        return dict(self.characters)


class FakeReadingTopicRepository(IReadingTopicRepository):
    def __init__(self, scenarios: list[str] | None = None) -> None:
        self._ids = count(1)
        self.topics: list[ReadingTopic] = [
            ReadingTopic(id=next(self._ids), scenario=s, active=True) for s in (scenarios or [])
        ]

    async def list_active(self) -> list[str]:
        return [t.scenario for t in self.topics if t.active]

    async def list_all(self) -> list[ReadingTopic]:
        return list(self.topics)

    async def add(self, scenario: str, created_at: datetime) -> ReadingTopic:
        topic = ReadingTopic(id=next(self._ids), scenario=scenario, active=True)
        self.topics.append(topic)
        return topic

    async def set_active(self, topic_id: int, active: bool) -> ReadingTopic | None:
        for i, topic in enumerate(self.topics):
            if topic.id == topic_id:
                self.topics[i] = ReadingTopic(id=topic.id, scenario=topic.scenario, active=active)
                return self.topics[i]
        return None

    async def delete(self, topic_id: int) -> None:
        self.topics = [t for t in self.topics if t.id != topic_id]


class FakeReadingWordUsageRepository(IReadingWordUsageRepository):
    def __init__(self, usage: dict[str, WordUsage] | None = None) -> None:
        self.usage: dict[str, WordUsage] = dict(usage or {})
        self.recorded: list[tuple[tuple[str, ...], datetime]] = []

    async def load(self, words: Sequence[str]) -> dict[str, WordUsage]:
        return {w: self.usage[w] for w in words if w in self.usage}

    async def record(self, words: Sequence[str], at: datetime) -> None:
        self.recorded.append((tuple(words), at))
        for word in words:
            current = self.usage.get(word)
            self.usage[word] = WordUsage(uses=(current.uses if current else 0) + 1, last_used_at=at)


class StubHealthChecker(IHealthChecker):
    """A health checker that reports a fixed result, with no I/O."""

    def __init__(self, service_name: str = "app-health", *, is_healthy: bool = True) -> None:
        self._service_name = service_name
        self._is_healthy = is_healthy

    async def get_health_status(self) -> HealthCheckResult:
        return HealthCheckResult(
            service_name=self._service_name,
            is_healthy=self._is_healthy,
            timestamp=_EPOCH,
        )


def build_test_settings(**overrides: object) -> Settings:
    """Settings shaped for the test profile: in-memory telemetry, no autoload."""
    values: dict[str, object] = {
        "app_env": "test",
        "dictionary_autoload": False,
        "hsk_enrich_autoload": False,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def log_records(telemetry: Telemetry) -> list[ReadableLogRecord]:
    exporter = telemetry.log_exporter
    assert isinstance(exporter, InMemoryLogRecordExporter)
    return list(exporter.get_finished_logs())


def new_log_records(telemetry: Telemetry, start: int) -> list[ReadableLogRecord]:
    return log_records(telemetry)[start:]


def metrics_by_name(telemetry: Telemetry) -> dict[str, Any]:
    reader = telemetry.metric_reader
    assert isinstance(reader, InMemoryMetricReader)
    metrics: dict[str, Any] = {}
    for resource_metric in reader.get_metrics_data().resource_metrics:
        for scope_metric in resource_metric.scope_metrics:
            for metric in scope_metric.metrics:
                metrics[metric.name] = metric
    return metrics


def metric_names(telemetry: Telemetry) -> set[str]:
    return set(metrics_by_name(telemetry))


def metric(telemetry: Telemetry, name: str) -> Any:
    metrics = metrics_by_name(telemetry)
    assert name in metrics, f"metric {name} not exported"
    return metrics[name]
