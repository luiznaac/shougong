---
status: accepted
date: 2026-12-02
---

# Practice may write non-SRS data, but never a grade

Practice was defined by a narrow structural rule: its quiz runs with `record: false`, so `submitRevealedGrade` never calls the review mutation and the run issues no grade request at all. That kept "SRS intacto" true by construction. The in-session synonym editor breaks the literal form of that rule — a learner can add or remove a synonym from the revealed phase in every mode, including practice, and that is a write request. We narrow the invariant rather than widen the exception: a practice session may write non-SRS data, but it never writes a grade.

## Considered options

- **Keep practice write-free and hide the synonym editor there.** Rejected: it makes practice the one mode where a meaning that comes to mind cannot be captured, and synonyms are reference annotations, not scheduling signal.
- **Gate the synonym write behind `record`, like the grade.** Rejected: it conflates two unrelated kinds of data. The grade is the only thing that moves the schedule; synonyms never do, so the guard belongs on the grade call alone.

## Consequences

- `record` keeps its one meaning: whether the revealed advance submits a grade. `submitRevealedGrade` is still the only place that decision is made, so "no grade" remains the missing call, not a backend flag.
- The synonym write is available in lesson, review and practice alike; "SRS intacto" in practice stays true because the set-synonyms call touches no FSRS field.
- A running session is never invalidated by a synonym write: the quiz holds the item's synonyms in session-local state so the band updates immediately without refetching the frozen queue.
