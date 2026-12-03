// Mirrors shougong's httpapi/schema.py response DTOs.

export type SrsRating = "again" | "hard" | "good" | "easy";
export type SrsState = "learning" | "review" | "relearning";

/** One page of a filtered, ordered list — the redesign's shared envelope. */
export interface Page<T> {
  items: T[];
  total: number; // exact count of the filtered set
  limit: number;
  offset: number;
}

export type StudyItemSort = "due_asc" | "created_desc" | "stability_asc";

/**
 * Filters for `GET /study-items`. Values within one field OR, different fields
 * AND. `due` is the shorthand for `due_to = now`; `handwriting_level: "none"`
 * selects words with no derivable handwriting level.
 */
export interface StudyItemListQuery {
  due?: boolean;
  leech?: boolean;
  state?: SrsState[];
  handwriting_level?: (number | "none")[];
  pos_tag?: string[];
  search?: string;
  due_from?: string; // ISO instant, inclusive
  due_to?: string; // ISO instant, exclusive
  sort?: StudyItemSort;
}

export interface DictionaryEntry {
  id: number;
  simplified: string;
  pinyin: string; // numbered, space-separated, e.g. "zhi1 dao4"
  definitions: string[];
  hsk_level: number | null; // official HSK 3.0 vocabulary level; null outside the official list
  pos_tags: string[]; // community ICTCLAS POS tags
  handwriting_level: number | null; // max character writing level; null when none has one
}

/** One sense of a dictionary word, enqueueable through its own entry id. */
export interface DictionaryMeaning {
  entry_id: number;
  definitions: string[];
}

/**
 * One dictionary search row: a word and one reading, with every meaning that
 * shares them. Different readings of the same hanzi are separate rows.
 */
export interface DictionaryWord {
  simplified: string;
  pinyin: string; // numbered, space-separated
  hsk_level: number | null;
  pos_tags: string[];
  handwriting_level: number | null;
  meanings: DictionaryMeaning[];
}

/** An entry sharing at least one hanzi with the item's word. */
export interface RelatedEntry extends DictionaryEntry {
  // The study item queuing this word, or null when it is not queued.
  study_item_id: number | null;
}

export interface RelatedEntriesPage {
  items: RelatedEntry[];
  total: number; // the whole shared-character family, not the page length
  limit: number;
  offset: number;
}

export interface CharacterStrokes {
  character: string;
  strokes: string[]; // SVG path 'd' strings, in drawing order
  medians: number[][][]; // per stroke: [x, y] points, raw hanzi-writer-data
  // coordinate space (1024x1024 box, Y-axis flipped — see StrokeOrder.tsx)
}

export interface SrsCard {
  state: SrsState;
  due: string; // ISO
  stability: number | null;
  difficulty: number | null;
  last_review: string | null;
}

export interface StudyItem {
  id: number;
  entry: DictionaryEntry;
  card: SrsCard;
  created_at: string;
  // Learner-authored alternate glosses, in entry order; empty by default.
  synonyms: string[];
  // Opaque display-ordering key for the lesson queue; null when not pinned.
  // Never render raw — only compare/sort by it.
  priority_position: number | null;
  // Derived on read: the item has 3+ `again` grades in its last 10 review-log
  // entries. False wherever the backend does not annotate it (e.g. reviews).
  is_leech: boolean;
  // Per-character writing level for the word's characters; null for a character
  // with no level. Populated on the study session, empty elsewhere.
  character_writing_levels: Record<string, number | null>;
}

export type PriorityEdge = "front" | "back";

export interface PriorityRequest {
  position: PriorityEdge;
}

export type SessionKind = "lesson" | "review";

/**
 * One request's lesson or review selection, in the order the client must present
 * it. `session_id` is opaque and informational only — never an ordering input or a
 * resume key; every request produces a fresh shuffle.
 */
export interface StudySession {
  session_id: string;
  kind: SessionKind;
  items: StudyItem[];
}

export interface ReviewLog {
  rating: SrsRating;
  review_datetime: string;
}

export interface BatchImportRowRequest {
  hanzi: string;
  pinyin: string; // numbered tones, e.g. "xue2 xi2"
}

export type BatchRowStatus = "created" | "skipped" | "error";

// Why an "error" row produced no item: a malformed row, a hanzi the dictionary
// lacks, a genuine choice among several entries, or one entry stored under a
// different reading (a single manual confirm, not a choice).
export type BatchRowReason = "format" | "not_found" | "ambiguous" | "other_reading" | "duplicate";

export interface BatchImportOutcome {
  row: number; // 1-based position in the submitted list
  hanzi: string;
  pinyin: string;
  status: BatchRowStatus;
  study_item_id: number | null;
  detail: string | null;
  reason: BatchRowReason | null;
  // populated when `status` is "error" and the dictionary offers entries: pick
  // one and POST it to /study-items to resolve the row.
  candidates: DictionaryEntry[];
}

export interface BatchImportResponse {
  created: number;
  skipped: number;
  errors: number;
  outcomes: BatchImportOutcome[];
}

export interface ReviewResult {
  item: StudyItem;
  review: ReviewLog;
}

/**
 * A snapshot of a study item's state at one moment — written when the item is
 * created and after every change. `created_at` is when the row was written, not
 * the study item's own creation time. Returned newest first.
 */
export interface StudyItemHistory {
  study_item_id: number;
  entry: DictionaryEntry;
  card: SrsCard;
  created_at: string;
  is_leech: boolean; // always false on history responses
}

// One Extra Study tab: a true total plus at most 200 items in server order.
export interface InsightBucket {
  total: number;
  items: StudyItem[];
}

// Recent failures and graduations for one instant range (`from` inclusive,
// `to` exclusive). Both buckets are always present.
export interface ExtraStudy {
  from: string; // ISO instant
  to: string; // ISO instant
  recent_mistakes: InsightBucket;
  recently_learned: InsightBucket;
}

export interface DailyDue {
  date: string; // local calendar day, YYYY-MM-DD
  due: number;
}

export interface LearnedPoint {
  date: string; // local calendar day, YYYY-MM-DD
  count: number;
}

export interface LearnedProgress {
  total: number;
  points: LearnedPoint[];
}

// The dashboard's server-side aggregate (GET /study/overview). Dates are the
// learner's local calendar days; the client sends its UTC offset in minutes east.
export interface StudyOverview {
  new_count: number;
  due_count: number;
  due_review_count: number;
  due_learning_count: number;
  item_count: number;
  leech_count: number;
  srs_distribution: Record<"novice" | "apprentice" | "journeyman" | "expert" | "master", number>;
  next_seven_days: DailyDue[];
  learned: LearnedProgress;
}

export type ReadingFormat = "paragraph" | "sentences" | "dialogue";

// Grammatical class of a word, from the backend's own vocabulary (English) —
// translate for display via ../i18n/partOfSpeech.ts, never show this raw.
export type PartOfSpeech =
  | "noun"
  | "verb"
  | "adjective"
  | "adverb"
  | "pronoun"
  | "numeral"
  | "quantifier"
  | "preposition"
  | "conjunction"
  | "particle"
  | "other";

export interface GenerateReadingRequest {
  format: ReadingFormat;
  max_extra_words: number;
  max_attempts: number; // correction-loop rounds allowed (1–6)
  // LiteLLM model id, chosen on the reading screen from GET /reading-texts/models.
  // Always sent — there is no server-side default model.
  model: string;
  topic?: string | null;
}

// One segmented token of a generated reading — a word (pinyin/definitions/part
// of speech from the app's own dictionary, never from the LLM) or a punctuation
// token passed through as-is (`is_word: false`, the other fields unused).
export interface ReadingToken {
  text: string;
  is_word: boolean;
  pinyin: string | null;
  definitions: string[];
  part_of_speech: PartOfSpeech | null;
  is_extra: boolean;
  // Populated whenever a dictionary entry was resolved (including for extra
  // words) — lets an extra word be added straight to the study queue.
  dictionary_entry_id: number | null;
  speaker: string | null; // set only for dialogue tokens
}

// A speaker in a dialogue reading. `pinyin` is shown on first use for whitelist
// names; null for role words the learner already knows.
export interface ReadingSpeaker {
  name: string;
  pinyin: string | null;
}

// One draft the model produced on the way to the final text — kept even when
// discarded, so the correction loop leaves an auditable trail.
export interface ReadingAttempt {
  attempt: number; // 1-based position in the trail
  text: string;
  segmentation: string[]; // the segmenter's raw tokens for this draft
  extra_words: string[]; // words the validator flagged as outside known_words
  prompt_tokens: number;
  completion_tokens: number;
  chosen: boolean; // exactly one attempt became the reading
  dialogue_problems: string[]; // turn-structure issues found in this draft
}

// Broad grammatical class of a known word, from the backend's own taxonomy.
export type VocabularyCategory =
  | "verb"
  | "noun"
  | "person"
  | "place"
  | "qualifier"
  | "adverb"
  | "time"
  | "quantity"
  | "connective"
  | "pronoun"
  | "functional"
  | "other";

export interface VocabularyProfile {
  simplified: string;
  hsk_level: number | null;
  pos_tags: string[];
  pos_categories: VocabularyCategory[]; // every class the word's tags imply
  pinyin: string | null;
  gloss: string | null;
}

export interface Proficiency {
  coverage_by_level: Record<string, number>; // known / official per-level total, 0..1
  estimated_level: number; // highest HSK level mastered contiguously (0 = pure beginner)
}

export interface VocabularySummary {
  total: number;
  categorised: number;
  by_category: Record<string, number>;
  by_hsk_level: Record<string, number>; // keyed by str(level) or "none"
  qualifier_shortage: boolean;
  proficiency: Proficiency;
}

export interface VocabularyOverview {
  profiles: VocabularyProfile[];
  summary: VocabularySummary;
}

export interface ReadingTopic {
  id: number;
  scenario: string;
  active: boolean; // inactive scenarios stay in the list but are not drawn
}

export interface SavedReadingText {
  id: number;
  format: ReadingFormat;
  max_extra_words: number;
  max_attempts: number; // correction-loop budget the caller allowed (3 on old rows)
  // LiteLLM model that generated this text ("" for rows saved before model choice existed).
  model: string;
  topic: string | null;
  topic_generated: boolean; // true → the code drew the topic from the scenario list
  tokens: ReadingToken[];
  // Size of the known-vocabulary set (the study queue) sent to the model.
  known_word_count: number;
  // Full generation trail, plus figures derived from it. `attempts` is empty and
  // `attempt_count` is 1 for rows saved before the correction loop existed.
  attempts: ReadingAttempt[];
  attempt_count: number;
  extra_words: string[]; // of the chosen draft
  prompt_tokens: number; // summed across attempts
  completion_tokens: number;
  // The vocabulary offered to the model for this generation (group label -> words)
  // and its anchor words. Empty for rows saved before working sets existed.
  working_set: Record<string, string[]>;
  must_use: string[];
  speakers: ReadingSpeaker[]; // non-empty only for dialogue readings
  created_at: string;
}

// Context around the first occurrence of the entry_id-filtered word — the
// token slice (punctuation included), up to 12 tokens each side.
export interface ReadingMatch {
  before: string;
  hit: string;
  after: string;
}

// One row of the reading-history list. Deliberately token-free — open a row to
// fetch the full SavedReadingText by id.
export interface ReadingSummary {
  id: number;
  format: ReadingFormat;
  topic: string | null;
  topic_generated: boolean;
  model: string;
  extra_word_count: number; // of the chosen draft
  token_count: number; // words + punctuation
  attempt_count: number; // 1 for rows saved before the correction loop existed
  created_at: string;
  preview: string; // first 48 characters of the concatenated text
  match: ReadingMatch | null; // set only when the list is filtered by entry_id
}

export interface ReadingSummaryPage {
  items: ReadingSummary[];
  total: number; // exact count of the matching set
  limit: number;
  offset: number;
}

/** The HanziHero credentials submitted once; they are never stored or echoed back. */
export interface HanziHeroConnectRequest {
  email_username: string;
  password: string;
}

/** Whether a session is stored, when the account was connected, and when it last synced. */
export interface HanziHeroStatus {
  connected: boolean;
  connected_at: string | null; // ISO instant, null while disconnected
  last_synced_at: string | null; // ISO instant, null until the first sync
}

/**
 * A sync run's tallies plus the per-row batch outcomes. `already_in_queue` counts
 * rows skipped as duplicates (an idempotent re-sync); `unmatched` counts rows no
 * dictionary entry resolved, each carrying candidate readings to inspect.
 */
export interface HanziHeroSyncResponse {
  created: number;
  already_in_queue: number;
  unmatched: number;
  last_synced_at: string; // ISO instant the run stamped
  outcomes: BatchImportOutcome[];
}
