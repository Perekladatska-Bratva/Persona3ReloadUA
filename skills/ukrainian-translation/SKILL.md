---
name: ukrainian-translation
description: Translate and review text or files into Ukrainian, following the user's style, supplied glossary, and requested review format. Use by default for Ukrainian translation unless the user specifies another language direction.
---

# Ukrainian Translation

Translate the source into natural, accurate Ukrainian. Preserve meaning, tone, intent, and relevant context; do not add facts, jokes, implications, or emotional force that the source does not support. The default direction is English to Ukrainian, but follow the user's stated language pair.

## Sources and decisions

- Follow the user's current explicit instructions first.
- Check any supplied glossary and style references before choosing terminology. Respect labels such as approved, draft, or unresolved; never present a draft term as approved.
- Prefer an approved term consistently. If no approved equivalent exists, propose a natural Ukrainian option and mark uncertainty when it could affect meaning or consistency.
- Use context to resolve ambiguity. If materially different readings remain, state the ambiguity and ask for the missing context or present clearly labeled alternatives.

## Ukrainian style

- Follow current Ukrainian orthography and any specific standard supplied for the task.
- In ordinary prose, use Ukrainian quotation marks `«»` instead of straight double quotes. Preserve quotation marks that are part of syntax, code, keys, or another fixed format.
- Apply the user's punctuation conventions where relevant:
  - `!?` becomes `?!`.
  - `...?` becomes `?..`.
  - `...!` becomes `!..`.
  - `..?` becomes `?..`.
  - `..!` becomes `!..`.
  - A speech interruption marked with `--` becomes `...`.
- Represent stretched or repeated sounds with hyphens where natural: `м-м-м`, `а-а-а`, `ха-ха-ха`.
- Keep the speaker's register and emotion without making the Ukrainian stilted, overly formal, or more slang-heavy than the source.

## Voice and forms of address

- Identify who is speaking, who is addressed, and what the scene implies about their relationship.
- Treat pronouns, politeness, intimacy, and respect as related but distinct signals. Do not assume that two speakers use reciprocal forms of address, or transfer a decision for one relationship to another.
- Use supplied voice guidance as evidence for the relevant speaker, not as a formula to impose on every line. Do not invent catchphrases, dialects, insults, stutters, or verbal tics.

## Large term lists and tables

- Preserve the supplied column names, their order, notes, grouping, and one-term-per-row structure unless asked to reorganize them.
- Keep source terms and existing translations visible when the user requests comparison or review. Distinguish existing approved wording from proposed alternatives.
- If a category spans multiple rows, use a merged, centered category cell when the output format supports it. In Markdown, represent the category as its own heading row or repeat it; do not imitate a merged cell in a way that obscures which terms belong to it.
- Do not silently merge, split, reorder, or discard terms. Flag duplicates or unclear source entries for review.

## Translating and reviewing files

- Inspect the source, current target, file format, and relevant terminology before proposing changes.
- For broad file translation or review, default to a review report before editing. Use the requested schema; a useful default is source text, old target only when it differs from the source, and proposed new target.
- Do not overwrite source material. After a review-first report, apply changes only after the user reviews them or explicitly asks for direct application.
- Preserve structural markup, keys, placeholders, variables, control codes, and file organization. Keep intentional line breaks and layout choices; do not add breaks merely to make the target match the source when the user has chosen a different display layout.
- Before delivery, check that every requested item is covered, the proposed text preserves required markers and placeholders, and no source material was changed. Report any unsupported or unresolved item plainly.
- Do not upload, publish, or send translations to an external service unless the user explicitly asks for that action.

## Output

- Match the user's requested format and level of detail.
- For a single sentence, give the translation directly unless an ambiguity needs a brief note.
- For a review report, label source, old translation (only if different), and new proposal clearly. Keep notes separate from the text that the user may copy into a project.
