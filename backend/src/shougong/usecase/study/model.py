"""Study-item domain model.

A `StudyItem` is a dictionary entry the learner has chosen to practise, together
with its FSRS scheduling state. It holds the joined `DictionaryEntry` rather than
copying its fields.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from shougong.usecase.dictionary.model import DictionaryEntry
from shougong.usecase.srs.model import SrsCard, SrsReviewLog, SrsState

# The largest row count one batch import accepts; the HanziHero sync chunks its
# rows to this ceiling so it never exceeds the manual import's limit.
BATCH_IMPORT_LIMIT = 1000

# A study item's learner-authored synonyms: at most this many, each this long,
# after trimming and case-insensitive dedupe.
MAX_SYNONYMS = 50
MAX_SYNONYM_LENGTH = 60


def normalise_synonyms(synonyms: Sequence[str]) -> tuple[str, ...]:
    """Trim each entry, drop blanks and dedupe case-insensitively, keeping order.

    The surviving entry is the first-seen spelling; a later duplicate that differs
    only by case or surrounding whitespace is dropped.
    """
    seen: set[str] = set()
    normalised: list[str] = []
    for raw in synonyms:
        value = raw.strip()
        if not value:
            continue
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalised.append(value)
    return tuple(normalised)


@dataclass(frozen=True, slots=True)
class StudyItem:
    id: int
    entry: DictionaryEntry
    card: SrsCard
    created_at: datetime
    # Learner-authored alternate glosses, in entry order; empty by default.
    synonyms: tuple[str, ...] = ()
    # Opaque display-ordering key; `None` when the item is not pinned. Never render raw.
    priority_position: int | None = None
    # Per-character writing level for the word's characters (None for a character
    # with no level). Filled by the session read; None when a read didn't annotate it.
    character_writing_levels: Mapping[str, int | None] | None = None


class ItemSource(StrEnum):
    """Where a study item came from: a single add, a CSV batch row or a HanziHero sync."""

    API = "api"
    IMPORT = "import"
    HANZIHERO = "hanzihero"


class PriorityEdge(StrEnum):
    FRONT = "front"
    BACK = "back"


class StudyItemSort(StrEnum):
    """The orderings a filtered study-item list accepts.

    A leech list with no explicit sort keeps its own worst-first order; `None`
    therefore means "not given", distinct from the default `due_asc`.
    """

    DUE_ASC = "due_asc"
    CREATED_DESC = "created_desc"
    STABILITY_ASC = "stability_asc"


@dataclass(frozen=True, slots=True)
class StudyItemFilters:
    """The optional filters on a study-item list read; values within a field OR,
    different fields AND.

    `due` is the shorthand for `due_to = now`; the service resolves it against the
    clock before the adapter sees the filters, so an adapter only honours the
    instant bounds. `handwriting_levels` holds `None` for the unknown (no levelled
    character) bucket.
    """

    due: bool = False
    leech: bool = False
    states: tuple[SrsState, ...] = ()
    handwriting_levels: tuple[int | None, ...] = ()
    pos_tags: tuple[str, ...] = ()
    search: str | None = None
    due_from: datetime | None = None
    due_to: datetime | None = None
    sort: StudyItemSort | None = None


class SessionKind(StrEnum):
    LESSON = "lesson"
    REVIEW = "review"


@dataclass(frozen=True, slots=True)
class StudySession:
    """One request's card selection, in the order the client must present it.

    `session_id` is opaque and informational only — never an ordering input or a
    resume key; every request produces a fresh shuffle.
    """

    session_id: str
    kind: SessionKind
    items: tuple[StudyItem, ...]


@dataclass(frozen=True, slots=True)
class ReviewResult:
    """The outcome of grading a study item: the rescheduled item and its log entry."""

    item: StudyItem
    log: SrsReviewLog


class BatchRowStatus(StrEnum):
    CREATED = "created"
    SKIPPED = "skipped"
    ERROR = "error"


class ImportSkipReason(StrEnum):
    """The bounded reason a batch-import row produced no item.

    `AMBIGUOUS` is a genuine choice between several entries; `OTHER_READING` is a
    single entry the dictionary stores under a different reading than the row
    supplied (the learner can still confirm it by hand, but there is nothing to
    choose between).
    """

    FORMAT = "format"
    NOT_FOUND = "not_found"
    AMBIGUOUS = "ambiguous"
    OTHER_READING = "other_reading"
    DUPLICATE = "duplicate"


@dataclass(frozen=True, slots=True)
class BatchImportRow:
    """One CSV line: a hanzi + numbered-tone pinyin pair to enqueue."""

    hanzi: str
    pinyin: str


@dataclass(frozen=True, slots=True)
class BatchImportOutcome:
    """What happened to one row of a batch import."""

    row: int  # 1-based position in the submitted list
    hanzi: str
    pinyin: str
    status: BatchRowStatus
    study_item_id: int | None = None
    detail: str | None = None  # reason a row was skipped or errored
    # the bounded reason an error row produced no item; None for created/skipped
    reason: ImportSkipReason | None = None
    # populated when `detail` is an unresolved error: the entries the caller can
    # choose between to resolve the row (e.g. via `POST /study-items`)
    candidates: tuple[DictionaryEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class BatchImportReport:
    outcomes: tuple[BatchImportOutcome, ...]
