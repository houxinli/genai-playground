# Inline reading aids implementation plan
**Goal:** Replace blocking Chinese popup with inline disclosure and add local hiragana ruby.
**Execution:** Native inline; prior user opt-out of confirmations persists. One final independent review.
**Spec:** ../specs/11-inline-readings.md
**Base:** source677b054; hostaa19063. Existing isolated worktrees reused.

### Task 1: Reading API and inline UI
- Add studio/readings.py: bounded, lazy, locked Sudachi service returning exact-text spans; pinned dependencies.
- Library.get_revision(document_id,revision_id), protected /readings API.
- Reader replaces modal withinlinecurrent/context disclosure; safe ruby renderer; preference, stale-response guard and3pagecache; removeobsoletepopupCSS.
- Tests first: unknown/Unicode/gaps/mismatch/caps/concurrency; immutableRevision/auth; readingresponse validation andcache; UI browser normalflow.
- Verify make studio-test and legacy554; commit.

### Task 2: Review, publish and accept
- Refresh pinned vendor, hostproject update; independentreview on newdelta, materialfixes byregression.
- Fullhostcheck profile RUN_XIANGQI_CORE=false; stricttranslation-onlypromote.
- Localbrowser390/1280; liveownerreading endpoint cold/warm/RSS; corpus576/12/554unchanged, mainAPI ID unchanged; no provider spend.
- Taskstate and final deployment evidence.

Review focus: asynchronous page/setting races; touch dblclick duplication; text/whitespaceUnicode preservation; bounds/cache onlarge paragraphs; dictionary failure/resourcecost; no content writes.
