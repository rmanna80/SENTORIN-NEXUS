# What comparable products ship, and what NEXUS takes from them

Written 2026-12-20 from vendors' own pages, release notes and trade press (links at the end). These are vendors'
descriptions of their products; none was tested here, and nothing below is a claim that NEXUS matches them. An earlier
review is in `PRODUCT_REVIEW_2026-12.md`; the unit-by-unit gap list is in `INVESTIGATOR_REVIEW.md`.

## Where the market is heading

| Product | What the vendor leads with | Already in NEXUS | Taken into NEXUS | Not taken, and why |
|---|---|---|---|---|
| Cellebrite Guardian Investigate (general availability March 2026) and Pathfinder | One workspace for a whole investigation across phones, call records, media and documents, with AI agents and team collaboration; Pathfinder graphs that can be grouped, labelled and saved | One case workspace over mixed evidence; briefing; graph; call records and messages | Unit Workspace (0.9.5) so each kind of investigator gets the system laid out for them | Cloud hosting and agents acting on their own: NEXUS is local and every finding waits for a person. Saved, labelled graph layouts: worth building |
| Axon Evidence with Draft One, Brief One, auto-tagging | Draft report narratives from recordings; transcript summaries with timed "moments of interest"; a report redaction tool; a case shared across units | Transcripts searchable; redacted copy; audit of every export | Nothing new this round | Narrative drafting: NEXUS reports list cited findings and do not write the officer's account. Civil-liberties groups have criticised Draft One for a thin record of what the AI wrote; NEXUS keeps that record by design |
| Magnet Review, Axiom and Copilot | Reviewers tag and comment on items in a browser and it syncs back to examiners; question-and-answer over chats with citations, able to run offline; a "where to start" summary | Cited question-and-answer; local processing; notes on evidence; briefing | Nothing new this round | **Tags on any item, and reports built from tagged items, is the most widely shared feature NEXUS lacks.** Next to build |
| Flock Nova, Peregrine | One search across an agency's dispatch, records, plate-reader and camera systems, shared between agencies, with open-source lookups | Search within a case | Nothing | Cross-case and cross-agency lookup of people conflicts with NEXUS's rule that a case is sealed from every other case, and with its ban on person-targeted tracking. This is a deliberate difference, not a gap |
| i2 Analyst's Notebook, Nuix Neo link analysis | Link charts analysts draw, arrange and share; relationship mapping across very large data sets | Evidence graph built from shared identifiers | Nothing new this round | Hand-arranged charts and export to chart formats: worth building. Scale beyond one case: not a goal |

## What this means

1. **Everyone is converging on one workspace per investigation.** NEXUS already is one. What it lacked was a way in
   for someone who is not an analyst: the Unit Workspace screen is that way in.
2. **Tags and comments are table stakes.** Every reviewed product lets a reviewer mark items and build a report from
   the marked set. NEXUS has notes but no tags. This is the next thing to build.
3. **Redaction and message review were the two largest functional gaps** and were closed in 0.8.0, with the limits
   listed in `INVESTIGATOR_REVIEW.md`.
4. **NEXUS's differences are choices:** local processing, sealed cases, no scoring of people, a full audit trail of
   what software produced. The market is moving towards cloud agents and cross-agency data; NEXUS should be sold on
   being the opposite, not on catching up.

## Build order from here

1. Tags on evidence items, messages and findings; a tagged-items list; reports and packages from a tag.
2. A statement checked against records.
3. Saved and labelled graph layouts; export of the graph.
4. One person's accounts across dates; list against list; the false conflicts on real e-mail.

## Sources

* Cellebrite, Guardian Investigate launch, 18 March 2026: https://www.prnewswire.com/il/news-releases/cellebrite-launches-guardian-investigate-the-ai-powered-nerve-center-that-revolutionizes-how-investigative-teams-close-cases-302715283.html
* Cellebrite Autumn 2025 release: https://cellebrite.com/en/autumn-2025-release-entering-the-next-frontier-in-digital-investigations/
* Forensic Focus, Cellebrite Spring 2026 release webinar: https://www.forensicfocus.com/webinars/inside-the-cellebrite-spring-2026-release/
* Axon AI Era Plan newsletter Q4 2025 (Brief One): https://cdn.mediavalet.com/usva/axon/G2D9pqFXqk-NwSEjSgoGqA/mhF7mhQQlkaD_KJUYLsTYw/Original/Axon%20AI%20Era%20Plan%20Newsletter%20Q4%202025%20EN_US.pdf
* Axon Records release notes, January 2026: https://cdn.mediavalet.com/usva/axon/4Eojg4AeNkSM8VH3O43ZmQ/ieJaRZ6I10qVta8xijedcg/Original/Axon%20Records%20and%20Standards%202026-01%20Release%20Notes%20-%20EN_US.pdf
* EFF on Draft One's audit trail: https://www.eff.org/deeplinks/2025/07/axons-draft-one-designed-defy-transparency
* Magnet Review: https://magnetforensics.com/products/magnet-review/
* Magnet Copilot: https://magnetforensics.com/blog/accelerating-investigations-with-ai-using-magnet-copilot-in-magnet-axiom
* Magnet Copilot offline: https://www.magnetforensics.com/blog/making-magnet-copilots-ai-capabilities-available-offline/
* Flock Nova: https://www.police1.com/police-products/police-technology/publicsafetysoftware/flock-safety-launches-new-ai-powered-tools-to-accelerate-police-investigations
* Peregrine: https://peregrine.io/ai-for-investigations
* i2 Analyst's Notebook: https://i2group.com/solutions/i2-analysts-notebook
* Nuix Neo Investigations: https://www.nuix.com/solutions/fraud-investigations
