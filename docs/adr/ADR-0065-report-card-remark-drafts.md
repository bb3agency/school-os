# ADR-0065: Report-card remark drafts: phrase bank first, AI rewrite from minimum facts, draft-only

| Field | Value |
|---|---|
| Status | Accepted (lead, 2026-11-15; docs/14 D90, PO to confirm). **Release gate:** the privacy review of the AI rewrite (docs/08 §4, §18) signs off before any school sets `remark_drafts: ai` in production; the phrase bank alone may ship without it |
| Date | 2026-11-15 |
| Deciders | Lead engineer |
| Amends / supersedes | Reverses the "not worth building" call on AI-written report-card remarks in `docs/research/2026-11-features/ai-platform.md` §4, `teaching-academics.md` §4 and `README.md` §5; amends FR-RC-008 (remarks "typed") and FR-MRK-054 (results never sent to AI) of FT-03/FT-04 (D89); no change to [ADR-0005](ADR-0005-llm-gateway-and-provider.md) or [ADR-0033](ADR-0033-gemini-on-vertex-ai-for-all-llm-roles.md) (the gateway and the provider), no new permission |

## Context

FT-04 (D89) prints term report cards with a short remark per child, typed by the class teacher
(at most 300 characters). A class teacher of forty children writes forty remarks a term, mostly
the same few sentences reworded. The selling-points research (`docs/research/2026-11-selling`,
"SchoolOS selling point features" rank 8) found that competitors sell AI remark writing, that
teachers already paste children's marks into consumer AI tools (the "sanctioned staff AI" point
of rank 6), and that the risk is a wrong or invented remark on a child's card.

The earlier feature research (2026-11-features) had listed "AI-written report-card remarks" as
not worth building: generic content is not sellable, teachers have free AI, a wrong remark is a
trust risk, and it would mean AI write capability on children's records. Two things changed:
report cards now exist (FT-04, with a service API for exactly this, FR-RC-025), and the 2026-11
selling research shows the governance story ("the school's own, checked tool instead of pasting
marks into a chatbot") is the sellable part, not the generation.

## Decision

1. **Phrase bank first.** A versioned file (`app/academics/remark_phrases.yaml`) of
   teacher-style, gender-neutral English phrases keyed by the child's overall band, the subjects
   that stand out, the trend against the previous term and the attendance band. A deterministic
   draft is built from it for every child with results. It needs no AI, so it works with the
   school's AI off and is the fallback whenever the AI cannot be used.
2. **Per-school setting, off by default.** `remark_drafts`: `off` | `phrase_bank` | `ai`
   (`PATCH /tenant`, `tenant.settings.manage`, audited with its value).
3. **Minimum facts only (invariant 14).** A draft is made from the child's OWN card for the
   period built from LOCKED exams (FR-RC-025): subject grades and bands, overall band and grade,
   trend, attendance band. The facts builder has no input for behaviour notes, early-warning
   flags or indicators, wellbeing records, guardians, other children, Aadhaar, caste or religion.
   The academics module still never imports AI (import-linter `insights-without-ai`): the
   knowledge module reads the facts through `academics.service.remark_draft_input`.
4. **The AI rewrite** (setting `ai`): the gateway role `remark_draft` (feature `report_cards`,
   prompt `report_card_remark`, `knowledge/config/remarks.yaml`; invariant 13) rewrites the
   phrase-bank draft of each child. Each child is a block under an opaque label (`S1`...); the
   first name is a placeholder `[CHILD]` that the server fills in afterwards, so no name, id or
   roll number is sent. Every value is redacted again (invariant 4).
5. **Server-side checks per child.** A rewrite is used only when every number it writes is
   written in that child's block, every grade and subject it names is the child's own, it names
   no request label and no other child of the section, it writes none of the configured
   forbidden terms (behaviour, wellbeing, family, identity, risk, money: the facts hold none of
   these, so such words are invented) and it fits the limit. Otherwise the phrase-bank draft is
   shown with the reason. A gateway refusal (AI off, budget used up, outage) gives the
   phrase-bank drafts with `fallback_reason`.
6. **Draft-only (invariant 9).** Drafts are returned, never stored. The teacher presses "Use this
   draft", edits and saves through the existing remarks route; `from_draft` on an entry records,
   in that save's audit event and transaction, which remarks started from a draft and of which
   kind. Each draft request is audited `report_card.remarks_drafted` with counts and codes.
7. **Who.** The existing `report_card.remark` permission in scope: a class teacher, for their
   sections. No new permission or system-role change.
8. **Cost.** Each model call is metered in `kb.llm_calls` and charged to the school's AI budget
   through the gateway; drafts are not billable answers of the AI answer bundle, exactly as
   notice drafts (FR-KB-113). The route has the per-person `ai_drafts` budget and the AI
   admission of Ask.
9. **Eval gate.** `sos_evals.remarks` hard-gates forbidden field leaks, unsupported numbers,
   other-student leaks and the phrase-bank fallback (`evals/gates.toml`) for the stub and
   app-fake adapters; a prompt or limit change needs a passing `make eval`.

## Consequences

- Teachers get a first draft in seconds; every remark stays the teacher's, edited and saved by a
  person. The audit shows how many printed remarks started from a draft.
- The AI rewrite adds no new data class: the facts are already on the printed card, and the
  provider receives less than the card shows (no name, bands instead of exact attendance).
- A rewrite is often replaced by the phrase-bank draft when the model wanders; this is by design.
- Migration `0119_report_card_remark_drafts` widens the `kb.llm_calls` role and feature checks
  (expand only).
- English only (ADR-0036); a Telugu rewrite is refused while Telugu is hidden.

## Open questions (PO to confirm)

1. The phrase bank's wording, bands (85/70/50) and attendance bands (90/75): the lead's defaults;
   a school may want its own phrases (a per-school phrase bank is not built).
2. Whether the principal sees which printed remarks started from a draft (today: audit only).
3. HPC descriptors (agent C, ADR-0066) may reuse the phrase-bank pattern; not in scope here.
4. The privacy review (release gate) and the live evaluation of `remark_draft` on Vertex AI
   (`make eval-live`) before the setting `ai` is offered in production.
