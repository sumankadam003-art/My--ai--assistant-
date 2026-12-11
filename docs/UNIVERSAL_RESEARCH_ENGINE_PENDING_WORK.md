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
- **Phase 7 — Integration with Neha:** pending.
- **Phase 8 — Security, Testing and Reliability:** ongoing cross-phase requirements; full release verification pending.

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

- [ ] Register trusted research capabilities without routing through device-action execution.
- [ ] Integrate with central reasoning and ActionBrain boundaries.
- [ ] Integrate with the request orchestrator and authenticated API.
- [ ] Add automatic research-intent and freshness detection.
- [ ] Add quick, deep, and official-source modes.
- [ ] Return structured source metadata while preserving existing response fields.
- [ ] Add clickable source links in the mobile application.

## Phase 8 — Security, Testing and Reliability

- [ ] Prompt-injection isolation tests.
- [ ] SSRF, DNS-rebinding, redirect, timeout, and oversized-response tests.
- [ ] Feed/sitemap and webpage retrieval integration tests.
- [ ] Evidence attribution and citation validation tests.
- [ ] Research history tests.
- [ ] API, ActionBrain, Toolbox, and mobile integration tests.
- [ ] Full regression and end-to-end verification.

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
