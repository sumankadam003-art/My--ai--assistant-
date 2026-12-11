# Universal Research Engine — Pending Work Register

Last updated: 2026-12-11
Working branch: `work/universal-research-engine-foundation`
Final Phase 3 implementation commit: `91b883b1bec6d6b8191b86b02ad57c37bf9429d3`

## Phase status

- **Phase 1 — Existing System Audit:** documented as completed. Recheck the branch and baseline at the beginning of each implementation session.
- **Phase 2 — Architecture Design:** documented as completed against the current master blueprint.
- **Phase 3 — Source Discovery Engine:** complete and CI-verified. GitHub Actions run #758 passed 378 backend tests, 86 Toolbox tests, mobile checks, and repository hygiene.
- **Phase 4 — Web Browser and Page Reader:** complete and CI-verified. GitHub Actions run #770 passed 395 backend regression tests, 86 Toolbox tests, mobile TypeScript/Expo checks, and repository secret-file guard. Bounded HTML retrieval, controlled same-origin link navigation, bounded public PDF text extraction, and JavaScript-rendering detection are implemented in `src/webpage_reader.py`. PDF extraction uses the pure-Python `pypdf` dependency. OCR, JavaScript execution, and authenticated/paywalled content remain unsupported.
- **Phase 5 — Research Intelligence:** complete and CI-verified. GitHub Actions run #790 passed on implementation commit `47aa42bb8af95ace28849261bdd6830be0224b29`; backend syntax/regression tests, Toolbox pytest, mobile TypeScript/Expo checks, and repository secret-file guard passed. Provider-independent evidence preparation, claim provenance, quotation/claim anchoring, relevance/freshness indicators, conservative conflict detection, and research-only privacy payload are implemented.
- **Phase 6 — Research Memory and Reporting:** implementation committed and CI-verified. GitHub Actions run #797 passed 445 backend tests, 86 Toolbox tests, mobile checks, and repository hygiene. Applying the SQL migration to the live Supabase project remains pending.
- **Phase 7 — Integration with Neha:** complete and CI-verified on commit `925f8ee1c660be9bfc6b4e20180397738ae60267`; GitHub Actions run #881 passed 513 backend tests, 86 Toolbox tests, mobile checks, and repository secret-file guard.
- **Phase 8 — Security, Testing and Reliability:** implementation and CI verification complete on commit `f19ec745c551aabeb331497cb870304cfee81d08`; GitHub Actions run #886 passed 519 backend tests, 86 Toolbox tests, mobile TypeScript/Expo/Android checks, and repository secret-file guard. Remaining deployment and live-device checks are explicitly listed as limitations, not claimed as CI coverage.

## Phase 3 verification checklist

- [x] `tests.test_source_discovery` ran under Python 3.13 as part of the backend suite.
- [x] Full backend regression suite: 378 tests passed.
- [x] Toolbox pytest coverage: 86 tests passed.
- [x] Mobile TypeScript/Expo checks passed.
- [x] Repository secret-file guard passed.
- [x] Hindi tokenization failure found in the first run and corrected; final run passed.
- [x] Discovery adapters and parsers were tested without bypassing robots rules or access restrictions.

Verification: GitHub Actions run #758, final implementation commit `91b883b1bec6d6b8191b86b02ad57c37bf9429d3`.

## Phase 4 — Web Browser and Page Reader

- [x] Bounded HTTP/HTTPS HTML retrieval.
- [x] URL validation and public-DNS pinning.
- [x] Redirect, response-size, timeout, and content-type limits.
- [x] Readable HTML text, headings, metadata, and links.
- [x] Add controlled navigation that revalidates every selected link; only links extracted from the source page can be selected, same-origin by default, with bounded page count.
- [x] Add public PDF text extraction using pypdf with 5 MiB, 40-page, and 200,000-character limits; encrypted and image-only PDFs are reported without password handling or invented OCR.
- [x] Detect likely JavaScript-dependent pages from static source indicators and clearly report unsupported rendering; no JavaScript is executed.
- [x] Add Phase 4 tests for PDF extraction/error handling, JavaScript detection, and controlled-navigation boundaries.

## Phase 5 — Research Intelligence

- [x] Add bounded, validated subquestion planning interface.
- [x] Normalize source metadata and bounded HTML/PDF evidence passages with stable provenance IDs.
- [x] Preserve PDF page locators in the page reader.
- [x] Extract sentence candidates and label qualified/opinion-like wording without asserting semantic fact detection.
- [x] Validate model-proposed claims against exact retrieved quotations and reject fabricated, unrelated, or unlinked claims using a conservative lexical anchor check.
- [x] Link claims to source passages and validate citation IDs.
- [x] Compare same-domain and multi-domain appearances without claiming editorial independence.
- [x] Flag possible numeric/negation conflicts while preserving uncertainty.
- [x] Add transparent lexical source-relevance indicators, not credibility scores.
- [x] Evaluate publication/update dates and freshness, including unknown dates.
- [x] Add a research-only reasoning payload that excludes history, personal memories, credentials, and device actions.
- [x] Correct the provider privacy document to reflect actual ordinary-chat runtime forwarding and record the remaining privacy-hardening follow-up.
- [x] Add deterministic Phase 5 tests and register them in backend CI.
- [x] Full backend syntax/regression, Toolbox pytest, mobile TypeScript/Expo, and repository secret-file CI passed in GitHub Actions run #790 on `47aa42bb8af95ace28849261bdd6830be0224b29`.


### Phase 5 — post-implementation hardening audit

- [x] Reject booleans masquerading as integer configuration/limit values.
- [x] Bound aggregate PDF page text per source, not only each individual page; reject invalid page numbers and use a safe sequential locator.
- [x] Detect common negative contractions in the conservative contradiction heuristic (for example, “doesn't” and “isn't”).
- [x] Reject scalar/non-iterable citation inputs and cap citation-ID iteration to prevent unbounded generators.
- [x] Validate research URLs including malformed ports and whitespace; validate relevance questions and freshness reference dates.
- [x] Measure reasoning evidence blocks using serialized JSON character length and continue past an oversized block rather than prematurely stopping the evidence scan.
- [x] Add regression coverage for the above edge cases.
- [x] GitHub Actions run #836 passed on commit `bd2465d22942f50ad86c6eb0804d3c74625ccc09`: backend syntax/regression tests, Toolbox pytest, mobile TypeScript/Expo/Android validation, and repository secret-file guard all passed.

The owner’s existing permission for Neha to share personal information with configured external AI providers is unchanged by this follow-up. No ordinary-chat provider routing, memory-sharing behavior, or permission settings were modified.

## Phase 6 — Research Memory and Reporting

- [x] Add dedicated Supabase research storage separate from personal memory.
- [x] Store bounded questions, timestamps, sources, evidence passages, claims, assessments, limitations, and optional reports.
- [x] Add owner-scoped create, paginated list, get, delete-one, and delete-all storage operations.
- [x] Add a Supabase SQL migration with RLS enabled and direct anon/authenticated table access revoked.
- [x] Generate structured JSON and Markdown reports with citations resolved against stored evidence IDs.
- [x] Include unresolved questions, source metadata, support labels, and research limitations in reports.
- [x] Add mocked storage/report tests and register them in backend CI.
- [ ] Apply the SQL migration to the owner's Supabase project and verify the table/policies in the live project.
- [x] Pass full GitHub Actions backend (445 tests), Toolbox (86 tests), mobile, and repository-hygiene CI in run #797 on commit 85ab6182c1782c62bb82d5c65485a29c4e117242.


## Phase 7 — Integration with Neha

- [x] Register research as a separate route, not as a device-action capability.
- [x] Integrate central reasoning and ensure research bypasses ActionBrain planning.
- [x] Integrate the request orchestrator and authenticated `/chat` API.
- [x] Add research-intent and freshness detection with ordinary-chat regression coverage.
- [x] Add quick, deep, current-information, official-source, and user-URL modes.
- [x] Return structured source metadata while preserving the existing chat response contract.
- [x] Add clickable, HTTP(S)-validated research source links in the mobile application.
- [x] Pass GitHub Actions run #881 on commit `925f8ee1c660be9bfc6b4e20180397738ae60267`.

## Phase 8 — Security, Testing and Reliability

- [x] Add adversarial prompt-injection boundary tests proving hostile source text remains labelled as untrusted evidence and research reasoning payloads exclude chat history, memories, and credentials.
- [x] Verify HTTPS connections use the validated/pinned public IP while retaining the original hostname for TLS SNI; existing tests cover private DNS answers, URL validation, redirects, and redirect loops.
- [x] Retain bounded response-size, timeout, redirect, feed, sitemap, PDF, and webpage-reader regression coverage.
- [x] Add a cooperative total research retrieval budget, clamp per-page timeouts to remaining budget, stop further fetches when exhausted, and report the limitation. This is not a hard real-time guarantee while the platform resolver is blocked in `getaddrinfo()`.
- [x] Retain evidence attribution, failed-source exclusion, fabricated-citation rejection, and report revalidation tests.
- [x] Retain owner-scoped research storage CRUD, input validation, sanitization, and pagination tests. Live Supabase persistence remains disabled until the owner applies and verifies the migration.
- [x] Add authenticated research API response coverage and retain ActionBrain isolation/routing regression tests.
- [x] Run the full Toolbox suite and mobile TypeScript/Expo/Android prebuild checks. Research remains deliberately outside device-action/Toolbox execution.
- [x] Pass full GitHub Actions run #886 on commit `f19ec745c551aabeb331497cb870304cfee81d08`: 519 backend tests, 86 Toolbox tests, mobile checks, and repository secret-file guard.

**Verification boundaries:** CI uses deterministic fixtures; no claim is made that live websites, live Supabase storage, or actual Android runtime interactions were tested. Mobile CI validates TypeScript and Android project/autolinking generation. Actual phone testing remains scheduled for the later Termux integration stage.

## Release blockers

- Reconcile runtime behavior with `docs/AI_PROVIDER_PRIVACY.md`. Permission to share relevant memories with configured reasoning providers is not permission to forward entire chat transcripts or unrelated private data.
- Keep discovery read-only and separate from device-action execution.
- Do not claim full internet coverage or bypass paywalls, logins, CAPTCHAs, robots restrictions, or other access controls.
- Do not mark a phase complete until its acceptance criteria and tests are verified.


## Known Phase 3 scope boundary
- The discovery engine returns candidate URLs; it does not yet maintain a persistent, web-scale local index or recursively crawl the entire internet.
- CI used deterministic fixtures; live public-source availability was not tested. Public HTML adapters may be blocked or change format.
- \`src/web_search.py\` remains a legacy Tavily adapter, isolated from the new engine. The new discovery engine does not call it. Deprecation/removal requires a separate compatibility audit.


### Phase 4 implementation notes
- Added `read_linked_pages()`: accepts only URLs already extracted from the supplied page, defaults to same-origin navigation, caps navigation at five pages, and delegates each fetch to the existing URL/DNS/redirect safety checks.
- Added `read_pdf()`: accepts public application/pdf responses only, verifies the PDF signature, follows only bounded validated redirects, and extracts text with pypdf. Limits are 5 MiB per file, 40 pages, and 200,000 output characters. Password-protected PDFs and image-only PDFs are not processed; OCR is not claimed.
- HTML results now include `rendering_status` and `javascript_signals`. Empty JavaScript application shells return the stable `javascript_required` error code. Detection is heuristic and does not execute scripts.
- Install the runtime PDF dependency in Termux with `python -m pip install pypdf`. CI installs pypdf and runs `tests.test_webpage_reader_phase4` in addition to the existing webpage-reader and source-discovery tests.
- Final Phase 4 verification: GitHub Actions run #770 passed on commit `664a84277e1b255cc4e6b1d9c53bf2e8c41c1a4d`: 395 backend tests, 86 Toolbox tests, mobile checks, and repository hygiene all passed.

### Phase 6 final verification
- GitHub Actions run #797 passed on commit 85ab6182c1782c62bb82d5c65485a29c4e117242.
- Backend syntax/regression: 445 tests passed; Toolbox pytest: 86 passed.
- Mobile TypeScript/Expo/Android validation and repository secret-file guard passed.
- Supabase migration application remains an owner-side deployment step and is not claimed complete.


## Basic Web Access hardening follow-up

- [x] Guard optional socket access in the HTTP reader for adapters/test doubles that do not expose `connection.sock`.
- [x] Validate timeout values as finite numeric values and reject booleans; validate integer limits without accepting booleans.
- [x] Apply one monotonic deadline across HTTP redirects and linked-page retrieval, passing only the remaining budget to each linked page.
- [x] Add regression tests for socket-less connection adapters and linked-page deadline sharing. Existing Phase 4 tests cover strict limits and redirect deadline reuse.
- [x] Obtain a complete passing GitHub Actions run for the final hardening commits. GitHub Actions run #811 passed backend syntax/regression tests, Toolbox pytest, mobile TypeScript/Expo/Android checks, and repository secret-file guard on commit `c45245673a7331437a05406f913a4424ec635fa7`.
- [ ] If a strict DNS-resolution deadline is required, select a resolver implementation with a documented cancellable timeout. Python's standard `socket.getaddrinfo()` cannot be portably interrupted; the current implementation checks the deadline immediately before and after resolution.

The source-discovery transport remains separate for bounded RSS/Atom/sitemap and robots-aware feed retrieval; HTML page retrieval continues to use the shared webpage reader. No broad transport rewrite was made.



## Section 04 — Source Discovery hardening follow-up

- [x] Reject booleans, non-finite values, invalid integer types, and invalid robots-policy types in discovery configuration.
- [x] Bound individual source URL length to 8,192 characters.
- [x] Bound user-supplied discovery inputs to 8 feed URLs and 8 sitemap URLs per run.
- [x] Bound sitemap-index traversal to a configurable maximum of 25 sitemap files; report a stable limit error and preserve any candidates collected before the limit.
- [x] Apply one monotonic request deadline across each feed/sitemap resource's redirects, connection attempts, response headers, body reads, and domain-spacing wait. DNS resolution is checked before and after but remains non-interruptible with the standard resolver.
- [x] Isolate custom search-adapter exceptions and reject malformed adapter result sets without aborting later adapters.
- [x] Continue parsing feed/sitemap entries after unsafe links instead of allowing early invalid entries to consume the requested valid-result limit.
- [x] Add regression tests for configuration validation, input limits, sitemap traversal bounds, adapter failure isolation, URL length, and invalid feed/sitemap entries.
- [x] Bound and age out per-domain spacing and robots-policy cache entries; deduplicate queued sitemap-index URLs to avoid repeated retrievals.
- [x] GitHub Actions run #822 passed on commit `a200f524b3c6641593c4c1f6b2ac5a26e8a884b6`; backend syntax/regression tests, Toolbox pytest, mobile TypeScript/Expo/Android validation, and repository secret-file guard all passed.

Known limitations remain: public HTML search interfaces are best-effort and not live-verified; no web-scale index, semantic search ranking, or guaranteed search-provider availability is claimed.


## Section 06 — Evidence Collection

### 6.1 Structured source records — complete
- [x] Preserve requested, final, and canonical URLs independently while keeping the legacy `url` field mapped to the final/read URL.
- [x] Retain discovery metadata (source type, method, discovery timestamp, snippet and relevance indicator) and webpage/PDF retrieval metadata (HTTP status, content type, byte count, redirect count, rendering status and safe error code).
- [x] Keep identifiable failed or unreadable sources in the evidence source ledger without inventing text, passages, or citations.
- [x] Prefer successful, text-bearing canonical duplicates and merge non-conflicting discovery metadata from duplicate records.
- [x] Bound and type-check optional metadata; reject boolean masquerading as integers and unsafe/raw error strings.
- [x] Preserve the original requested URL in HTML and PDF reader results.
- [x] Add regression coverage for redirects, metadata retention, failed retrievals, duplicate selection, metadata bounds, and legacy constructor compatibility.
- [x] GitHub Actions run #843 passed on commit `eddf10ceba6b2402bd9e3b52313726d233939f3d`: backend syntax/regression tests, Toolbox pytest, mobile TypeScript/Expo/Android validation, and repository secret-file guard all passed.

### 6.2 Claim extraction and supporting passages — complete
- [x] Extract bounded deterministic sentence candidates from retrieved evidence passages, with stable claim IDs and explicit extraction-method/statement-type labels.
- [x] Deduplicate repeated candidate statements while retaining every supporting passage ID.
- [x] Verify optional provider-proposed claims only when the quoted text occurs in a real passage and claim terms, numbers, and negation are anchored to that quotation.
- [x] Bound candidate scans and reject malformed or unanchored proposals with explicit rejection reasons.
- [x] Document that this is deterministic candidate extraction and conservative lexical verification, not semantic entailment or a guarantee that a statement is true.

### 6.3 Claim-to-source attribution — complete
- [x] Require each accepted claim to link to one or more valid evidence passage IDs.
- [x] Resolve every passage to an identifiable source-ledger record with valid HTTP(S) URLs and matching canonical domain.
- [x] Reject ambiguous passage IDs, malformed locators/offsets, unknown source IDs, failed/blocked/unsupported sources, and claims unsupported by their linked passage.
- [x] Derive supporting source IDs and domains from validated passages rather than trusting provider-supplied source metadata.
- [x] Preserve single-source, multi-domain, possible-conflict, and unsupported labels without claiming that multi-domain appearance proves independent corroboration.

### 6.4 Citation validation — complete
- [x] Extend citation validation with strict source-and-claim provenance mode while retaining legacy passage-ID-only compatibility.
- [x] Validate that every cited passage belongs to a valid source record and supports the linked claim.
- [x] Revalidate citations during JSON/Markdown report generation, including source URL/domain consistency, passage offsets, duplicate/ambiguous IDs, and claim-to-passage support.
- [x] Omit fabricated, unsupported, unsafe, ambiguous, and failed-source citations; label partial citation lists explicitly.
- [x] Keep failed retrievals visible in the report source ledger without allowing them to support findings.
- [x] Persist all bounded source provenance fields through the dedicated research store, with strict field/type/URL/count validation.
- [x] Add regression tests for unsupported claims, orphaned/ambiguous evidence, malformed offsets/URLs, failed sources, partial citations, report metadata retention, and storage metadata validation.
- [x] GitHub Actions run #871 passed on commit `88108af41ca82b5a12d4eee771b41b648d704c31`: backend syntax/regression suite, Toolbox pytest, mobile TypeScript/Expo/Android validation, and repository secret-file guard all passed.

**Section 06 — Evidence Collection: complete and CI-verified.** Remaining limits: deterministic candidate extraction and lexical anchoring do not establish semantic entailment or factual truth; live public-source retrieval was not tested by this CI run.



## Section 7 — Integration with Neha
Status: **Complete and CI-verified.** GitHub Actions run #880 passed on final implementation commit `f6f34d5f2f33c7c3416071452472df8798ac1219`.
- [x] Register research as a separate read-only route, not a device-action capability.
- [x] Route research intent through central reasoning and RequestOrchestrator before ActionBrain planning.
- [x] Return structured research metadata from the authenticated chat API without removing existing fields.
- [x] Detect explicit research requests, current-information refresh intent, official-source requests, deep research, and supplied URLs.
- [x] Implement bounded Quick, Deep, Current, Official Sources, and User URL modes.
- [x] Render validated HTTP(S) source links and source metadata in the mobile SEARCH/chat interface.
- [x] Add mocked tests for intent, mode selection, source filtering, failed retrieval, research/action isolation, and ordinary-chat regression.
- [x] Run and pass the complete GitHub Actions workflow on the final Section 7 implementation commit (run #880).

Deployment follow-up outside Section 7 code acceptance: [ ] Apply the Supabase research migration before enabling cloud research history. It remains unapplied; cloud persistence is not active.


## Section 10 — Mobile Experience and Final Testing (current follow-up)

- [x] 10.1 Research progress indicator: The mobile chat shows an in-progress indicator for explicit research requests while the synchronous authenticated request is running. It reports only the request-level state; per-stage live progress is not available because the backend does not stream progress events.
- [x] 10.2 Clickable source links: Existing source list is retained. Source and citation links are validated as HTTP(S), with hostname and no embedded credentials, before opening externally.
- [x] 10.3 Structured report display: The mobile chat renders report summary, mode/time, evidence-linked candidate findings, assessment labels, citation links and excerpts, unresolved questions, and limitations.
- [x] 10.4 Automated acceptance: GitHub Actions run #894 passed on commit c2453dfa6c1256968cb2b25a8eabd89deacae288: 520 backend regression tests, 86 Toolbox tests, TypeScript, Expo Android prebuild/autolinking, and repository secret-file guard. [ ] Physical Android runtime acceptance, live public-website retrieval, and live Supabase migration/persistence verification remain external checks and are not claimed complete.

### Section 10 verification boundary
A successful TypeScript/Expo/Android prebuild check verifies compilation and project generation, not actual app behavior on the user's phone. Do not mark physical-device acceptance complete until the app is run and exercised on Android. The research engine remains synchronous; progress is a request-level indicator, not streamed internal stages.

### Deployment and external acceptance still pending
- Apply and verify supabase/migrations/20261211000100_create_neha_research_records.sql in the owner's Supabase project before enabling research-history persistence. No live migration or data operation has been performed.
- Run explicit research on the Android app against accessible public websites and inspect report/citation rendering on-device.
- Verify source links open correctly on Android and the request timeout/partial-result behavior is understandable.
- Confirm existing ordinary chat, authentication, and device-action approval flows remain unaffected in the running app.


## Section 05 — Autonomous Research Planning (implementation follow-up)

Working branch: `work/autonomous-research-planner-2026-12-11`

- [x] Add a dedicated `src/research_planner.py` module; keep planning separate from ActionBrain and device-action execution.
- [x] Produce bounded, deduplicated subquestions and search queries.
- [x] Add an optional local-model proposal provider using an OpenAI-compatible loopback endpoint only. Default endpoint: `http://127.0.0.1:8080/v1/chat/completions`; override with `NEHA_RESEARCH_PLANNER_URL`, or disable by setting that variable to an empty string.
- [x] Keep planner input limited to the research question, mode, and output bound. No chat history, saved memories, credentials, owner identity, or retrieved page text is sent to the planner. No cloud-provider fallback is used.
- [x] Validate and bound local-model output; fall back to deterministic topic facets when the local model is unavailable or returns unusable output.
- [x] Execute each planned search query sequentially inside the existing cooperative total retrieval budget and deduplicate canonical source URLs across queries.
- [x] Add planner tests for bounds, deduplication, invalid modes/limits, loopback-only endpoint validation, deterministic fallback, and mode isolation.
- [x] Add controller regression coverage proving deep mode executes multiple planned queries and deduplicates overlapping sources.
- [x] Register the planner test module in GitHub Actions.
- [ ] Verify the configured local llama-server on the Android/Termux runtime and assess actual plan quality with representative research questions.
- [ ] Run physical Android acceptance after the planner changes are integrated into the installed app.

**Verification boundary:** Automated CI uses deterministic fixtures. It does not prove that a local llama-server is running, that the configured model generates useful plans, or that live public search and Android runtime behavior work. The default local endpoint is loopback-only; no remote AI provider receives the research question.

## Public-access discovery follow-up

- [x] Add anonymous public Crossref works discovery (no account or API key).
- [x] Add public arXiv Atom query discovery with conservative request spacing.
- [x] Keep DuckDuckGo HTML out of the default adapter set after a live CAPTCHA challenge; do not bypass challenges or robots restrictions.
- [x] Preserve abstracts as explicitly partial metadata evidence when a scholarly landing page cannot be read.
- [x] Distinguish metadata-only abstracts from full HTML/PDF retrieval in source records.
- [x] Strip repeated "Do deep research on" prefixes from the research question.
- [ ] Run the updated backend CI suite and inspect all failures before treating this branch as verified.
- [ ] Test live Crossref/arXiv discovery and full research from Termux; network/provider access may vary by device and region.
- [ ] Add more public primary-source catalogs and feeds for government statistics, policy, energy, and other non-academic domains. The current no-key profile is not a general web search engine.
