# Translation Studio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. User authorized automatic decisions and no further design confirmations.

**Goal:** Deliver a standalone personal translation application with module specs, read-only legacy migration, background jobs, real provider adapters, and a usable Chinese Web UI.

**Architecture:** Canonical immutable JSON source/version data with atomic refs; SQLite durable job queue. API and worker are separate processes sharing a local volume. Standalone app under apps/translation-studio, no imports from old core; no changes to old data.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, httpx, PyYAML, SQLite, vanilla JS/CSS, pytest + Node built-in test runner. New venv; no GPU dependencies.

**Spec:** apps/translation-studio/docs/specs/00-architecture.md and linked 01–08 module specs (binding).

## Global Constraints

- Old source files, TSV, JSONL and refs remain read-only and byte-identical.
- New code lives in apps/translation-studio; no legacy core imports; API/worker service share one STUDIO_DATA_DIR.
- All /api/v1 routes require STUDIO_ACCESS_TOKEN Bearer. Credentials only in server environment; never return or log credentials or source text.
- JSON is canonical business storage; SQLite contains runtime jobs, leases and events.
- Publishing requires complete nonempty translations, matching revision and expected current version; errors preserve current.
- No real external network or live data in tests; synthetic fixtures and httpx MockTransport only.
- UI language Chinese; no fake success, no automatically seeded production data.
- Implement actual functionality, not placeholder endpoints, fake adapters or shell wrappers around old scripts.
- User explicitly waived repeated confirmation. Resolve reversible details autonomously, record rulings.

## Review Focus

1. Source changes while a translation is queued/running must not publish translations against the wrong revision.
2. Process death/expired lease and upload timeout must not permit stale publication or duplicate remote files.
3. Legacy identity is metadata/ref based; series filenames, duplicate workspaces and malformed shards must not silently lose data.
4. Traversal, symlinked import entries, unexpected remote Location and browser HTML content must not escape boundaries.
5. Long documents and polling must not overwrite unsubmitted edits or make the UI unusable.

## File structure

`studio/config.py` settings; `errors.py`, `storage.py` canonical/atomic storage; `library.py` documents/versions; `migration.py` legacy import; `qa.py` deterministic QA.
`jobs.py` queue; `downloads.py`, `translation.py`, `packaging.py`, `drive.py` service modules; `worker.py` orchestrator. Split a module into focused helpers within studio when a file would exceed ~400 lines and explain responsibility; avoid new generic frameworks.
`api.py` routes split into api_*.py if needed; `__main__.py` CLI; `web/index.html, app.js, api.js, views/*.js, styles.css`; tests/test_*.py plus web/*.test.mjs.
Project pyproject.toml, requirements.txt, requirements-dev.txt, README.md, .env.example, Dockerfile, compose.yaml, deploy/paperbridge.conf.example. Makefile root studio-* targets and docs links only integration changes.

### Task 1: Canonical library, QA and read-only migration

**Files:** Create studio/{__init__,config,errors,storage,library,migration,qa}.py, pyproject.toml, requirements*.txt, tests/test_library.py, tests/test_migration.py, tests/test_qa.py, tests/conftest.py. Add project .gitignore. Specs 00,01,08; QA rules from 04. Source code uses Python 3.11+, type hints.

**Interfaces:**
- Settings dataclass accepts data_dir:Path, import_roots:list[Path], access_token:str, llm_base_url:str, llm_model:str, llm_api_key:str, pixiv_refresh_token:str, fanbox_session_id:str, drive_folder_id:str, google_client_id:str, google_client_secret:str, google_refresh_token:str, google_access_token:str. Settings.from_env() reads spec env names. Defaults external secrets empty, API endpoint OpenRouter https://openrouter.ai/api/v1; model requires explicit env. Validate disjoint paths. Lower tasks instantiate Settings(data_dir=tmp,access_token='test') with remaining defaults.
- Library API exactly spec 01. `get_document` returns summary + segments + versions and original source metadata; library.data_dir exposed. IDs 64 hex. Version IDs 64 hex. `get_version(document_id,version_id)` optional helper. Version list metadata includes id,created_at,producer,revision_id.
- `qa.check_translation(source:str,text:str)->list[dict]`; validation (empty/coverage) remains library hard gate.
- LegacyImporter API exactly spec 08. roots are Paths; root_id is decimal string index; relative_path defaults ''. Results JSON serializable; paths are relative only. Pure preview.
- All domain exceptions derive StudioError with safe text; ValidationError,NotFoundError,ConflictError.

- [x] Write library tests: same input dedups; metadata/source revision change; complete publish; missing/empty translations rejected; stale source/base rejects; 2 competing CAS commits one; editing/restore preserve versions; malicious IDs rejected; glossary scoping.
- [x] Run focused pytest and observe missing behavior; record RED in report.
- [x] Implement canonical storage, Library, QA and settings with atomic/ref locking.
- [x] Write migration tests using actual old-style synthetic revision/candidate/version/ref JSONL structures (inspect old schemas and fixtures, never real data). Test reimport idempotence, noncurrent history retention, selected current, missing reference, duplicate conflicting refs, series filename identity, TXT safe YAML, symlink/traversal rejection, no source byte changes. Preview creates no artifacts.
- [x] Run migration RED, implement importer/report and verify all focused tests.
- [x] Create isolated .venv (Python from /Users/houxinli/Documents/dev/github/houxinli/paperbridge/services/api/.venv/bin/python is available) and install new explicit requirements. Do not change paperbridge venv. Expose console command in pyproject later task owns CLI implementation.
- [x] Run full new suite and old baseline `conda run -n llm python -m pytest tasks/translation/src -q -p no:cacheprovider`. Commit coherent Task 1 only. Report test evidence and APIs to controller.

### Task 2: Jobs, downloads, translation, packaging and Drive

**Files:** Create studio/{jobs,downloads,translation,packaging,drive,worker}.py and test files by module; add focused helper files when needed. Specs 02–06.

**Interfaces:**
- Consumes Settings, Library, LegacyImporter, StudioError and QA from Task 1; do not duplicate these.
- JobQueue public methods exactly spec 03, store at data_dir/runtime.sqlite3. JSON payload/result decoded. queue constructor ensures schema. Worker instance exposes queue, library; run_once executes one claim. Use heartbeat plus an ownership fence: SQLite BEGIN IMMEDIATE verifies ownership/cancel and guards short final JSON/ref commits. Add optional commit_guard context manager factory to service constructors as needed; do not hold DB transactions across network waits. A simple pre-write callback alone is not sufficient fencing.
- HTTP clients use httpx.Client (injected client optional) with bounded timeout and no redirects for authenticated requests. DownloadClient.fetch spec 02.
- TranslationService API spec 04; `progress(completed:int,total:int,message:str)`; `cancelled()->bool`; worker supplies ownership-aware callback. checkpoint includes frozen source/base/glossary/model/endpoint. Final check+CAs publication protects stale writes. expose `export_bundle(library,document_id)->dict`, `import_result(library,result)->dict` helpers for API.
- PackageService API spec 05 plus `list_packages()->list[dict]`, `get_package(package_id)->dict`, `package_path(package_id)->Path` validated internal helper for API/Drive. Task replay hash/manifest idempotent.
- DriveClient API spec 06. `list_uploads(data_dir)->list[dict]` helper optional.
- Worker maps jobs to library/service calls; missing settings clear failure. `import` payload same as LegacyImporter roots. `translate` payload frozen at enqueue boundary in API (document_id,revision_id,base_version_id,model); worker rechecks. If queue direct tests omit frozen fields Worker snapshots at start only; API always freezes at creation.

- [x] Write queue tests: atomic claim, expired lease, late worker write rejection, cancel/retry, idempotency mismatch, process restart. Run RED, implement and GREEN.
- [x] Write provider fixtures + MockTransport tests: both download sites pagination/limit/auth errors, translation API partial failure and checkpoint resume, stale revision/base at publication, empty/multiline output, glossary freeze, no credential leak; targeted retranslation only calls selected indices and preserves untouched text exactly. Run RED, implement and GREEN.
- [x] Write packaging tests: selected order, stale/unpublished blocks, EPUB XML escaping/TOC/spine/mimetype and checksum, replay.
- [x] Write Drive tests: refresh token, resumable flow, parent/appProperties, checksum verify, lookup after ambiguous timeout, forged session Location rejected. No real calls. Run RED, implement and GREEN.
- [x] Write Worker integration tests: import→translation(fake API)→package→upload(fake Drive); failed job leaves current; cancellation/lease loss checked before effects. Run full new suite and old baseline, commit. Report exact interfaces.

### Task 3: Authenticated Web app, CLI and deployable delivery

**Files:** Create studio/api*.py, __main__.py, web assets, API tests and JS tests, README.md/.env.example/Dockerfile/compose.yaml/deploy example. Modify root Makefile, docs/PROJECT_STATUS.md, tasks/translation/docs/system-design.md navigation and new root docs journal entry only as needed. Specs 07–08.

**Interfaces:**
- `create_app(settings:Settings|None=None)->FastAPI` exposes API in spec 07, serves web at / with relative asset/API URLs supporting prefix proxy.
- `python -m studio serve --host 127.0.0.1 --port 8765`; `worker [--once]`; `demo` explicitly creates synthetic safe short text+translations only in new root. studio console entrypoint points to main.
- API does no long model/download operation; enqueue returns 202 job. validate kinds/payload via Pydantic discriminated models (or clear manual mapping) and capture translation revision/current at enqueue. Bulk UI creates one task per selected document.
- package downloads use Bearer fetch blob; API limits uploads to 20 MiB (JSON text/file ingestion using browser file reader acceptable). Body size and model length validation. Config only flags/model; no absolute paths.
- imports POST queues, preview synchronous bounded read-only. GET reports. unknown document/job/package 404.

- [x] Write TestClient auth, validation, CAS, queue freeze, root traversal and full synthetic happy-path tests. Run RED and implement actual API routes.
- [x] Implement all UI pages spec 07 with consistent, polished visual system. No UI framework needed; use ES modules and safe DOM helpers. Provide visible connection states, per-view empty/loading/errors, mobile layout, keyboard focus. Document detail pagination and conflict preserves typed edits. Include author/provider/status filters, batch action selection, jobs polling only while view active.
- [x] Write Node tests for filter/search/format/error and edit-state behavior that are independent of DOM. Do not add tests that merely assert HTML strings.
- [x] Add CLI, meaningful synthetic demo, package metadata, root Make targets, env docs and Docker/compose. Nonroot container permissions for data volume; credentials optional connectors but mandatory studio access token. Provide curl health/authorized smoke instructions and backup migration steps.
- [x] Run new suite, JS tests, old suite, build/install smoke and CLI health. Start API+worker locally on isolated temp demo data; controller performs real browser checks and records results. Commit task after automated tests; browser fixes can follow same task.

### Final verification

- [x] Independent whole-branch review against specs, implement material fixes and rerun affected tests.
- [x] Real browser desktop and narrow viewport: login, library/search/details/edit/version, import preview/result, jobs, package/download; inspect screenshot and console. Do not use live secrets/data.
- [x] Check Docker compose when available; otherwise Python/shell/YAML syntax and explicit untested Docker limitation.
- [x] Update plan/task checkpoint/status/journal with actual verification and limitations. Commit only scoped files. Do not merge/deploy/push main. User requested implementation, not publication.

## Completion evidence

Completed on 2026-12-11; review findings resolved, final product e192eed. Controller verification:161 Studio Python+14 Node+554 legacy passed; browser/HTTP smoke passed. See [verification](../../../apps/translation-studio/docs/verification.md). External accounts and Docker/Nginx runtime remain outside performed checks. Isolated branch/worktree retained; no merge, push or deployment.
