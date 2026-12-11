# Universal Research Engine — Development Journal

Last updated: 2026-12-11
Working branch: `work/universal-research-engine-foundation`
Repository: `sumankadam003-art/My--ai--assistant-`

## Basic Web Access hardening follow-up

Status: **Completed and CI-verified.**

### Audit and fixes
- Audited the existing bounded HTTP reader before editing; retained its public-IP DNS validation/pinning, TLS verification, redirect checks, response-size caps, content-type restrictions, and no-cookie/no-proxy behavior.
- Hardened socket timeout application so compatible HTTP connection adapters without a public `sock` attribute do not crash. Applied the guard consistently to request, redirect, and response-body paths.
- Confirmed strict timeout and integer-limit validation rejects booleans, NaN, infinities, and out-of-range values for HTML, PDF, and linked-page entry points.
- Confirmed a shared monotonic deadline is propagated through redirect retrieval and linked-page navigation; linked-page reads now receive only the remaining request budget.
- Added regression coverage for connections without an exposed socket and for one shared deadline across linked-page reads. Existing Phase 4 tests cover non-finite/boolean limits and redirect deadline reuse.

### Scope and limitations
- DNS resolution uses Python's blocking `socket.getaddrinfo()`. The reader checks the deadline immediately before and after DNS resolution, but the standard resolver call itself cannot be portably interrupted by a per-call timeout. This remains an explicit platform limitation; do not describe the deadline as a hard DNS timeout.
- Source discovery retains its separate bounded transport for RSS/Atom/sitemap XML and robots-aware feed retrieval. It also delegates HTML page reading to the webpage reader. A broad transport consolidation was not justified as a safe bug fix in this task.
- No browser JavaScript execution, login/paywall bypass, OCR, or full-web crawling was added.

### Commits
- `96b78a57c8e57ca66a93f6354c1dee35c67fb6b7` — guard initial socket timeout access.
- `27f63b074bebd73acd5158d2a356a998252ee6ef` — regression test for connection adapters without a socket attribute.
- `7e2f93e6b4d3f58416b209010ca572c4e193116b` — guard redirect and body-read socket access.
- `b0d9c1c4a15c1e250fc76210356c5167954300a4` — use remaining deadline for each linked page.
- `c2f3b635ab932a1293f4e33394d431a08c0265ff` — test shared deadline across linked pages.

### CI status
- GitHub Actions run **#811** passed on commit `c45245673a7331437a05406f913a4424ec635fa7`.
- Backend syntax and regression tests passed; Toolbox pytest passed; mobile TypeScript/Expo/Android validation passed; repository secret-file guard passed.
- Earlier runs #799–#810 were superseded/cancelled during the sequential implementation commits; run #811 is the final complete verification.

## Section 3 — Webpage Reading

Status: **Completed and CI-verified**

### Task outcomes
- **3.1 Readable text:** Implemented bounded HTML retrieval and body-text extraction. Script, style, SVG, canvas, template, noscript, document-head, and title text are excluded from the readable body.
- **3.2 Titles and metadata:** Extracts page title, description, author, publisher, canonical URL, publication date, and update date when present. Missing values remain null; unsafe canonical URLs fall back to the fetched URL.
- **3.3 Headings and links:** Extracts H1–H6 headings and HTTP(S) links, resolving relative links against the fetched page. Non-web and credential-bearing links are omitted.
- **3.4 Empty and malformed pages:** Tolerates malformed HTML where possible and returns a stable `empty_page` error for pages without readable body text. Other retrieval failures use stable error codes.

### Files changed
- Added `src/webpage_reader.py`.
- Added `tests/test_webpage_reader.py`.
- Updated `.github/workflows/neha-ci.yml` to include `tests.test_webpage_reader`.
- Updated `docs/UNIVERSAL_RESEARCH_ENGINE_BLUEPRINT.md`.

### Safety and limits
- HTTP and HTTPS only; standard ports 80 and 443 only.
- DNS answers are validated and connections are pinned to public IP addresses; any non-public DNS answer is rejected.
- Redirect destinations are revalidated; maximum five redirects.
- 15-second default timeout and 1 MiB response limit.
- No environment proxy, cookies, credentials, owner tokens, local-file access, or JavaScript execution.
- TLS verification remains enabled. Compressed response bodies are rejected.
- This is not a browser renderer; JavaScript-only pages and pages requiring login/paywall access remain unsupported.

### Verification
- GitHub Actions run **#740**: success.
- Backend syntax check: passed.
- Backend regression suite: **351 tests passed**, including all **17 webpage-reader tests**.
- Toolbox pytest suite: passed.
- Mobile TypeScript and Android project validation: passed.
- Repository secret-file guard: passed.

The first test run exposed two issues: an incorrect canonical-URL expectation in a test and missing defensive content-type validation at the public reader boundary. Both were corrected before the passing run. The failed intermediate run is not the final verification result.

### Final branch state
- Branch: `work/universal-research-engine-foundation`
- Final verified commit: `1c917bfab045d8c9ce619a9d399aaa10a41d3ecb`
- No merge or pull request was created.
- No changes were made to chat routing, provider logic, mobile UI, or device-action execution.


## Phase 3 — Source Discovery Engine

Implementation and automated verification complete.

### Scope implemented
- Added \`src/source_discovery.py\` as a provider-independent discovery layer with no commercial search API dependency.
- Public HTML discovery uses DuckDuckGo's public HTML search page; open-source repository discovery uses GitHub's public HTML repository search page. Both are best-effort interfaces and may fail when the sites change or restrict automated access.
- RSS 2.0, Atom, and sitemap URL-set/index parsing are supported through bounded public HTTP retrieval.
- Added a small explicit public feed seed catalogue for arXiv AI, astrophysics and physics feeds, plus the GitHub Blog feed.
- Results normalize to structured \`SourceCandidate\` records with source URL, canonical URL, title/snippet, source type, discovery method, discovery timestamp, publication date or sitemap last-modified date where available.
- URL canonicalization removes fragments and common tracking parameters; duplicate canonical URLs are collapsed.
- Ranking uses transparent lexical overlap between query terms and title/snippet/path. It is a relevance heuristic, not a source-credibility or truth score.
- Discovery reports retain methods attempted, partial failures, and explicit completed/partial/failed status.
- Discovery sends only the user's search query to public search pages. It does not send chat history, personal memories, credentials, or provider keys.

### Safety boundaries
- HTTP(S) only; standard ports only; credentials and control characters in URLs rejected.
- DNS answers are validated and connections pinned to public IPs; private/restricted destinations are rejected.
- TLS certificate validation remains enabled; redirects, response sizes, timeouts and accepted content types are bounded.
- Robots.txt is checked and disallowed retrieval is stopped; robots policy lookup failures fail closed.
- Per-domain request spacing is applied; no automatic retries, CAPTCHA handling, login, paywall bypass, cookies, browser JavaScript, or arbitrary code execution.
- RSS/Atom and sitemap XML reject DTD/entity declarations and are parsed with the standard library.
- No existing Python files were replaced; the discovery engine is a new module and reuses the existing webpage reader for HTML pages.

### Verification plan
- Added \`tests/test_source_discovery.py\` and registered it in \`.github/workflows/neha-ci.yml\`.
- Targeted and full CI results will be recorded after the workflow completes.


### Phase 3 implementation refinements and final verification status
- Added the provider-independent \`SearchAdapter\` protocol and injectable adapters so future discovery sources can be added without changing the orchestration contract.
- Added query-length and result-limit validation, Unicode-aware lexical matching, deterministic canonical URL handling that preserves non-tracking query parameter order, and per-domain request spacing.
- Feed and sitemap redirects are checked against robots policy before the redirect destination is fetched.
- The best-matching duplicate candidate is retained rather than blindly keeping the first URL occurrence.
- Final Phase 3 code commit: \`7d5da0c4287ed43006d6172d47a5641dec8d99aa\`.
- Final Phase 3 test commit: \`81b6ef7f83f5fc6ae4f705f75c1ab8950cabea64\`.
- The first complete backend run exposed one failing Hindi-tokenization test (377 other tests passed). The tokenizer was corrected to retain Unicode combining marks. Final GitHub Actions run **#758** passed on commit `91b883b1bec6d6b8191b86b02ad57c37bf9429d3`: **378 backend regression tests passed**, **86 Toolbox pytest tests passed**, mobile TypeScript/Expo checks passed, and the repository secret-file guard passed.
- Phase 3 status: **complete and CI-verified**. No PR or merge was created.


### Known scope boundary
- Phase 3 produces normalized candidate URLs; it does not yet build a persistent web-wide crawl index or recursively crawl the internet.
- Automated tests use controlled fixtures. Live availability of DuckDuckGo/GitHub HTML pages and the curated feeds was not asserted because these sources can restrict automated access and availability changes.
- The legacy Tavily adapter in \`src/web_search.py\` remains isolated and unused by the new source discovery module. No paid/search API is required by Phase 3. Its removal is deferred to avoid breaking any existing caller before a separate compatibility audit.


## Phase 4 — Web Browser and Page Reader

Implementation and verification complete.

### Implementation
- Extended `src/webpage_reader.py` without replacing its existing HTML extraction and public-DNS-pinned HTTP client.
- Added `read_linked_pages()` for controlled navigation from a page's extracted link list. It rejects arbitrary URLs not present in the source page, blocks cross-origin navigation by default, deduplicates links, and limits one navigation operation to five destinations. Each fetch reuses the validated webpage reader, including redirect validation.
- Added `read_pdf()` for public PDF retrieval and text extraction using pure-Python `pypdf`. The PDF path enforces a 5 MiB response limit, 40-page limit, 200,000-character output limit, timeout and redirect limits; it rejects encrypted PDFs and reports image-only/no-text PDFs without claiming OCR.
- Added heuristic JavaScript-rendering detection based on common app-root/framework markers. HTML responses now include `rendering_status` and `javascript_signals`; empty JS application shells return `javascript_required`. Scripts are never executed.
- Added `tests/test_webpage_reader_phase4.py` for same-origin navigation, cross-origin rejection, unlisted and unsafe links, navigation bounds, JavaScript shell detection, static-page classification, real generated-PDF text extraction, encrypted/malformed/image-only PDFs, page limits, and invalid PDF signatures.
- Termux runtime dependency: install PDF support with `python -m pip install pypdf`.
- Updated CI to install pypdf and execute the Phase 4 test module.

### Resource and safety boundaries
- HTML: existing 1 MiB body limit, 15-second default timeout, and five-redirect limit.
- PDF: 5 MiB body limit, maximum 40 pages, maximum 200,000 extracted characters, 15-second default timeout, and five redirects.
- Navigation: maximum five pages per call; only source-page links are eligible; same-origin is the default.
- No JS runtime, OCR, credentials, login, paywall/CAPTCHA bypass, or private-network access is added.
- JavaScript detection is heuristic, not definitive. PDF text extraction does not guarantee safety against every adversarial PDF; the limits are intended for bounded public research documents, not bulk hostile-file processing.

### Verification
- Dedicated Phase 4 tests and full backend/mobile/repository CI are registered. The final GitHub Actions result will determine whether Phase 4 can be marked complete and CI-verified.


### Final Phase 4 verification
- GitHub Actions run **#770** passed on implementation commit `664a84277e1b255cc4e6b1d9c53bf2e8c41c1a4d`.
- Backend regression suite: **395 tests passed** (including all 17 existing webpage-reader tests and the new Phase 4 test module).
- Toolbox pytest suite: **86 tests passed**.
- Mobile TypeScript/Expo and Android project validation: passed.
- Repository secret-file guard: passed.
- Phase 4 status: **complete and CI-verified**.
- No pull request was created and no branch was merged.

## Phase 5 — Research Intelligence

Implementation complete; automated CI verification pending.

### Implementation
- Added `src/research_intelligence.py` as a provider-independent evidence and analysis layer. It does not perform network requests, import provider adapters, or call Gemini/Groq.
- Added bounded `ResearchLimits`, validated subquestion suggestions, stable source/passage/claim identifiers, source metadata normalization, content hashes, and evidence passages with locators.
- Added deterministic sentence-candidate extraction. These are source statements to inspect, not automatically verified facts. Evaluative or qualified wording receives an explicit heuristic label; provider-proposed claims retain a separate label.
- Added an optional model-proposal validation boundary. A proposed claim is accepted only when its quoted text matches an existing evidence passage; source and passage identifiers are derived from the matched evidence. Fabricated or unlinked quotes are rejected.
- Added claim-to-evidence assessments, same-domain versus multi-domain support labels, transparent lexical relevance indicators, heuristic opinion/qualified-statement labels, and conservative possible-conflict detection for lexically similar claims with differing numbers or negation. These are not semantic entailment, source credibility, or definitive contradiction detection.
- Added transparent lexical source-relevance indicators and observable metadata indicators. Neither is a source-trust or truth score.
- Added publication/update freshness labels with unknown-date handling. The update date is used when available; age is not treated as proof of reliability.
- Added citation-ID validation and a bounded reasoning-payload builder that has no inputs for history, memories, owner identity, credentials, or device actions.
- Extended `read_pdf()` additively with per-page extracted text so evidence passages can cite a PDF page. Existing combined `text` remains available for compatibility.

### Tests and CI registration
- Added `tests/test_research_intelligence.py` for bounded planning, evidence normalization and limits, stable IDs, PDF page provenance, candidate extraction, provider quote validation, fabricated citation rejection, same-domain/multi-domain support, numeric and negation conflicts, freshness, source indicators, privacy payload shape, lexical relevance, and end-to-end fixture analysis.
- Extended the Phase 4 generated-PDF test to verify page-level text output.
- Registered `tests.test_research_intelligence` in the backend CI workflow.
- CI result will be recorded after the full workflow completes.

### Privacy finding and boundary
- Corrected `docs/AI_PROVIDER_PRIVACY.md`: the previous statement that ordinary chat never forwards history or saved memories did not match runtime code. The document now accurately records selected cloud-memory context, bounded recent turns, and the separate bounded memory-extraction provider call.
- The Phase 5 reasoning-payload builder contains only the research question and bounded source evidence. Phase 5 does not call external providers and does not change ordinary chat or device-action behavior.
- Ordinary-chat history/memory forwarding remains a separate owner-approved privacy-hardening and release follow-up. This Phase 5 change does not claim to resolve it.

### Scope boundary
- No ResearchController, chat-intent routing, API response changes, persistent research history, report store, mobile citation UI, browser renderer, or provider invocation was added. These remain Phases 6–7 or separate follow-up work.
- No web-scale crawl, semantic fact-checking guarantee, semantic entailment engine, or opaque credibility/confidence score is claimed.


### Final Phase 5 verification
- GitHub Actions run **#790** passed on implementation commit `47aa42bb8af95ace28849261bdd6830be0224b29`.
- Python syntax compilation passed.
- Full backend regression suite passed, including `tests.test_research_intelligence` and the updated Phase 4 PDF provenance test.
- Toolbox pytest coverage passed.
- Mobile TypeScript/Expo and Android project validation passed.
- Repository secret-file guard passed.
- Phase 5 status: **complete and CI-verified**.
- No PR was created, no branch was merged, and no main-branch changes were made.


## Phase 6 — Research Memory and Reporting

Implementation added on branch work/universal-research-engine-foundation.

### Added files
- src/research_store.py: dedicated, owner-scoped Supabase persistence for research investigations.
- src/research_reporting.py: structured JSON and Markdown report generation with citations resolved against actual evidence passages.
- supabase/migrations/20261211000100_create_neha_research_records.sql: database schema, indexes, constraints, RLS enablement, and backend-only service-role grants.
- tests/test_research_store.py: storage and report tests using mocked HTTP responses.

### Storage contract
- Uses neha_research_records, not neha_memories.
- Owner ID must be a UUID equal to NEHA_CLOUD_OWNER_ID; the authenticated API layer must verify the local owner session before calling the store.
- Supports create, paginated list, get, delete one, and delete all for the configured owner.
- Persists bounded source metadata, evidence, claims, assessments, limitations and reports. It does not accept arbitrary chat history or personal-memory fields.
- Request failures, invalid responses, owner mismatches, and unconfigured storage fail closed with sanitized errors.
- Limits: 8 sources, 640 passages, 500 claims/assessments, 512 KiB serialized record, 100,000 Markdown characters, and bounded list pagination.

### Reporting contract
- Claims are cited only when their passage IDs resolve to an actual passage and source record.
- Invalid citation IDs are ignored; unsupported claims remain visibly uncited.
- Reports include source dates, support labels, unresolved questions and limitations.
- Caller-provided summaries are labelled draft interpretations.

### Verification and deployment notes
- Added tests/test_research_store.py and registered it in the backend CI workflow.
- Automated tests mock Supabase HTTP responses. No live cloud data was read, written, or deleted.
- The SQL migration has not been applied to Supabase. The database table must be created by applying the migration before cloud persistence can work.
- Phase 6 is awaiting CI verification; no PR or merge is created.
- Phase 7 remains responsible for authenticated API endpoints, research routing and mobile source/report presentation.

### Final Phase 6 CI verification
- GitHub Actions run #797: success.
- Commit: 85ab6182c1782c62bb82d5c65485a29c4e117242.
- Backend syntax and regression tests: 445 passed.
- Toolbox pytest coverage: 86 passed.
- Mobile TypeScript/Expo/Android validation: passed.
- Repository secret-file guard: passed.
- The final report-safety tests verify that unsafe URL schemes are not emitted as clickable links and untrusted Markdown text is escaped.
- Phase 6 implementation is CI-verified. The live Supabase migration has not been applied, and Phase 7 API/chat/mobile integration remains pending.



## Section 04 — Source Discovery hardening

Audited `src/source_discovery.py` and `tests/test_source_discovery.py` on `work/universal-research-engine-foundation`. The existing source-discovery engine already provided public HTML search adapters, GitHub repository search, RSS/Atom parsing, sitemap traversal, URL canonicalization, public-DNS pinning, TLS verification, robots checks, and partial-failure reporting. The following gaps were found and addressed:

- Discovery configuration now rejects boolean values masquerading as numbers/integers, non-finite time values, and non-boolean robots settings.
- Source URLs are capped at 8,192 characters. A discovery run accepts at most 8 feed URLs and 8 sitemap URLs.
- Sitemap-index traversal now has a configurable hard cap (default 25 files), and the limit is reported with any candidates collected so far preserved in the discovery report.
- Feed/sitemap retrieval now uses one monotonic deadline across redirect hops, address attempts, response headers/body, and per-domain spacing. The standard-library DNS resolver remains non-cancellable; the deadline is checked immediately before and after DNS resolution.
- Custom adapter exceptions and malformed result sets are isolated, sanitized, and reported without stopping later adapters.
- Feed and sitemap parsers skip unsafe URLs before consuming the valid-result limit.
- Bounded in-memory domain-spacing and robots-policy caches and deduplicated queued sitemap URLs to prevent long-running memory growth and duplicate fetches.
- Added deterministic regression tests for these cases.

The public HTML search adapters remain best-effort and were not tested against live websites. No paid search API, browser execution, whole-web crawl, or guaranteed source coverage was introduced. GitHub Actions run **#822** passed on commit `a200f524b3c6641593c4c1f6b2ac5a26e8a884b6`: backend syntax and regression tests, Toolbox pytest, mobile TypeScript/Expo/Android validation, and repository secret-file guard all passed. No real-world website tests were run, as planned.


## Section 06.1 — Structured Evidence Source Records

Audited and hardened `src/research_intelligence.py`, `src/webpage_reader.py`, and their regression tests.

### Changes
- Extended `ResearchSource` additively so existing constructor callers and the legacy `url` field remain compatible.
- Preserved requested URL, final URL, and canonical URL independently. HTML and PDF reader results now expose the original requested URL even after redirects.
- Retained bounded discovery metadata (source type, discovery method/time, snippet, description, author, relevance indicator) and retrieval metadata (HTTP status, content type, bytes read, redirect count, rendering status, safe retrieval error code).
- Kept identifiable failed/unreadable source records in the source ledger with no fabricated content hash or evidence passages.
- Changed canonical duplicate handling to prefer the successful text-bearing record while retaining useful metadata missing from that record.
- Added validation and bounds for optional metadata, including rejecting boolean integer values, invalid counts, out-of-range scores, and raw/untrusted error strings.
- Kept retrieval document kind (HTML/PDF) separate from discovery source type (RSS, search, etc.).

### Regression coverage
- Added tests for requested/final/canonical URL separation, redirected reader provenance, retained reader/discovery metadata, failed retrieval records, duplicate selection, metadata validation/bounds, and compatibility with the previous `ResearchSource` constructor.

### Verification
- GitHub Actions run **#843** passed on commit `eddf10ceba6b2402bd9e3b52313726d233939f3d`.
- Python syntax compilation and full backend regression suite passed.
- Toolbox pytest passed.
- Mobile TypeScript/Expo and Android project validation passed.
- Repository secret-file guard passed.
- No live website retrieval, Supabase writes, or local Termux tests were claimed.
- At the time of this 6.1-only checkpoint, sections 6.2–6.4 remained open; see the final Section 6 record below.
- No pull request was created, no branch was merged, and `main` was not changed.



## Section 06 — Evidence Collection (6.1–6.4 complete)

Completed the full Evidence Collection section in one implementation sequence on `work/universal-research-engine-foundation`. This includes the earlier structured source-record work and the subsequent claim, source-attribution, citation, report, and persistence hardening.

### 6.1 Structured source records
- Preserved requested, final, and canonical URLs independently while retaining the legacy `url` field as the final/read URL.
- Retained discovery metadata and webpage/PDF retrieval metadata, including safe status/error information.
- Kept identifiable failed/unreadable sources in the source ledger without fabricating passages or content hashes.
- Canonical duplicates now prefer successful text-bearing records while retaining useful discovery metadata.
- Added strict type/length bounds and regression tests.

### 6.2 Claim extraction and supporting passages
- Bounded deterministic sentence-candidate extraction produces stable claim IDs and retains all matching supporting passage IDs.
- Provider-proposed claims require a quote found in retrieved evidence and lexical, numeric, and negation anchoring.
- Candidate scans and proposal processing are bounded; malformed, fabricated, and unanchored claims are rejected with reasons.
- Candidate extraction is explicitly not semantic fact-checking or a truth guarantee.

### 6.3 Claim-to-source attribution
- Added `validate_claim_evidence()` to verify claim identity, every evidence link, passage structure/offsets, source-ledger membership, URL/domain consistency, and retrieval eligibility.
- Claims with missing, ambiguous, orphaned, failed-source, or unsupported passage links are rejected as a whole.
- Supporting source IDs/domains are derived from validated passages, not trusted provider-supplied metadata.
- Assessment labels remain conservative: single-source, multi-domain appearance, possible conflict, or unsupported.

### 6.4 Citation validation and reporting
- Extended `validate_citations()` with source-only and strict source-plus-claim provenance modes while preserving legacy identifier-only behavior.
- Report generation now independently checks source URLs/domains, passage offsets and uniqueness, claim-to-passage support, and retrieval status.
- Unsafe, fabricated, ambiguous, unsupported, and failed-source citations are omitted. Partially valid citation lists are explicitly labelled.
- Failed source records remain visible in the report source ledger but cannot support findings.
- JSON/Markdown reports retain source discovery and retrieval metadata.
- Updated `research_store.py` to accept and validate the complete bounded source-provenance schema, including URL, status, count, and relevance metadata.

### Regression coverage and verification
- Added regression tests for unsupported claim links, orphaned and ambiguous passages, strict citation modes, failed sources, partial citations, malformed URLs/offsets, report source metadata, and storage metadata validation.
- GitHub Actions run **#871** passed on commit `88108af41ca82b5a12d4eee771b41b648d704c31`.
- Backend Python syntax and full regression suite passed.
- Toolbox pytest passed.
- Mobile TypeScript, Expo Android prebuild/autolinking validation passed.
- Repository secret-file guard passed.
- The workflow used deterministic fixtures/mocked storage. No live website retrieval or Supabase write was performed, and no local Termux execution is claimed.
- No PR was created, no merge was performed, and `main` was not changed.
- Neha's provider-sharing permissions and ordinary-chat routing/memory-sharing behavior were not changed.

### Known limits
- Sentence extraction is deterministic candidate generation, not semantic claim discovery.
- Lexical anchoring is a conservative filter, not semantic entailment verification.
- Multi-domain appearance does not prove editorial independence.
- CI does not establish that public sources are live or available, nor that source claims are factually true.
- The separate Supabase migration remains an owner-side deployment step before live cloud persistence is available.


## Section 7 — Neha integration (complete and CI-verified)
- Added deterministic research-intent classification in central reasoning. The classifier runs before ActionBrain planning, so read-only research cannot become a device-action plan.
- Added a separate ResearchController using existing public source discovery, bounded webpage reading, evidence validation, and report generation. Quick, deep, current, official-domain, and user-supplied URL modes have explicit source/page limits and bounded retrieval timeouts.
- The authenticated existing /chat route returns an additive structured research object while retaining reply, route, and timings fields. No unauthenticated research endpoint was introduced.
- The mobile SEARCH tile now starts a research-prefixed query. Research replies render source titles, HTTP(S)-validated external links, domain, date availability, retrieval status, and report status.
- Added mocked tests for intent classification, mode selection, official-domain filtering, failed retrieval, evidence/report structure, ActionBrain bypass, orchestrator routing, and ordinary-chat regression.
- No provider routing, memory-sharing permissions, owner authentication, action authorization, or device-action execution code was changed.
- Research persistence remains disabled by default. The existing Supabase migration has not been applied; no live Supabase write was performed. Public HTML search remains best-effort, not a full-web index.
- Final GitHub Actions run #880 passed on implementation commit `f6f34d5f2f33c7c3416071452472df8798ac1219`: 513 backend regression tests passed, 86 Toolbox pytest tests passed, mobile TypeScript/Expo/Android validation passed, and repository secret-file guard passed.
- The first CI run exposed three intent-classification defects (official-source requests were not recognized, and casual 'How are you today?' was incorrectly treated as current research). These were corrected; the final full run passed.


## Section 8 — Security, Testing and Reliability (2026-12-11)

- Added a configurable, bounded 30-second cooperative research retrieval budget. The default discovery timeout is reduced to the remaining budget, each page timeout is clamped to the remaining time, additional source retrieval stops after exhaustion, and the report records the limitation.
- Added tests/test_research_security.py for hostile source-instruction isolation, research payload privacy exclusions, validated-IP HTTPS connection pinning/TLS hostname preservation, invalid budget configuration, total retrieval-budget exhaustion, and failed-page provenance.
- Added an authenticated research /chat API regression to test_app_api_security.py; unauthenticated research requests remain rejected.
- Registered the security suite in .github/workflows/neha-ci.yml.
- Existing coverage continues to exercise private-address rejection, redirect validation and loops, response limits, timeouts, feed/sitemap parsing and retrieval, citation provenance, owner-scoped research storage, ActionBrain routing isolation, and Toolbox regression.
- Full GitHub Actions run #886 passed on commit f19ec745c551aabeb331497cb870304cfee81d08: 519 backend tests, 86 Toolbox tests, mobile TypeScript/Expo/Android checks, and repository secret-file guard.
- The retrieval budget is cooperative, not a hard real-time guarantee: Python's standard blocking DNS resolver cannot be portably interrupted. CI uses deterministic fixtures; live website retrieval, live Supabase persistence, and actual Android runtime testing remain outside this verification.
- No changes were made to provider routing/sharing permissions, chat-memory behavior, owner authentication policy, action authorization, or device-action execution.


## Section 10 — Mobile Experience and Final Testing (implementation follow-up)

### Task 10.1 — Research progress
- Added a visible in-chat research-in-progress indicator for explicit research requests while the authenticated /chat request is outstanding.
- The indicator deliberately reports only that the request is running; it does not invent intermediate stages because the current research controller executes synchronously and does not stream stage events.
- The indicator clears on success, request failure, timeout, or authentication handoff.

### Task 10.3 — Structured research reports
- Extended the mobile message model to retain the structured research response.
- Added native report rendering for summary, research mode/time, candidate findings, evidence assessments, citation links, supporting excerpts, unresolved questions, and limitations.
- Citation and source links are restricted to valid HTTP(S) URLs with a hostname and no embedded credentials. Failed or unsafe URLs are not made clickable.
- Existing plain-text reply and source list remain available for backward compatibility.

### Task 10.4 — Automated regression coverage
- Added an authenticated /chat API regression test proving that structured research report metadata is returned unchanged alongside the existing reply/route contract, without creating a device-action pending plan.
- Existing research routing/security tests continue to cover ActionBrain isolation, ordinary-chat behavior, untrusted page content, citation validation, and bounded retrieval.
- GitHub Actions is the authoritative automated verification for backend regression, Toolbox, TypeScript, Expo Android project generation/autolinking, and repository secret-file hygiene.
- CI does not execute the app on a physical Android device, perform live website retrieval, or apply the Supabase migration. Those remain explicit external acceptance checks.

### Files changed
- neha-mobile/src/app/index.tsx
- test_app_api.py

### Verification status
- Implementation commits: d693bc9e772fba91156583726c4d4acc3bb0161a (mobile progress/report UI) and b01542063b8fc3951352fe062d7a0ce7fa5cb55b (authenticated API contract regression).
- Final GitHub Actions run #894 passed on commit c2453dfa6c1256968cb2b25a8eabd89deacae288: 520 backend regression tests, 86 Toolbox pytest tests, mobile TypeScript, Expo Android prebuild/autolinking, and repository secret-file guard all passed. No local Termux execution or physical-device test is claimed.
- No provider routing/privacy permissions, personal-memory behavior, authentication policy, action authorization, or device-action execution code was changed.
- No Supabase migration was applied, no live research records were written, and no merge was performed.


## Section 05 — Autonomous Research Planning

Implemented on `work/autonomous-research-planner-2026-12-11`.

### Implementation
- Added `src/research_planner.py` with bounded `ResearchPlan` output, deduplicated subquestions/search queries, strict configuration limits, and deterministic fallback planning.
- Deep research optionally calls an OpenAI-compatible local model endpoint. The default is `http://127.0.0.1:8080/v1/chat/completions`, matching the local llama-server configuration; `NEHA_RESEARCH_PLANNER_URL` can override it with a loopback-only endpoint or be set empty to disable local inference.
- The local model receives only the current research question, mode, and maximum subquestion count. No conversation history, saved memories, credentials, owner identity, or retrieved source text is sent. No Gemini/Groq fallback exists.
- Planner output is untrusted and bounded. Invalid/unavailable local inference falls back to deterministic topic facets.
- Updated `ResearchController` to execute each planned search query sequentially within the existing cooperative retrieval budget, deduplicate canonical source URLs across queries, pass planned subquestions to evidence analysis, and return the structured plan to the client.
- Added `tests/test_research_planner.py` and expanded `tests/test_research_controller.py`; registered the new test module in CI.

### Verification boundary
- The initial GitHub Actions run #903 passed the backend regression step and mobile checks but was cancelled during Toolbox tests when a newer commit superseded it.
- GitHub Actions run #911 passed on commit `e80a227d64baf61c9e9322507028503a6634ac2d`: 532 backend regression tests, 86 Toolbox tests, mobile TypeScript/Expo/Android project checks, and repository secret-file guard all passed.
- CI uses deterministic fixtures; no live llama-server call, model-quality evaluation, live website retrieval, or physical Android runtime test is claimed.
- No Supabase migration was applied, no live research records were written, and no merge was performed.

## Public-access research discovery

Status: implementation added; CI and live Termux verification pending.

### Why this change was needed
The live Termux test showed DuckDuckGo returned an HTTP 202 human-verification challenge, while Bing RSS and Google News RSS were disallowed by their robots policies. The existing research controller consequently received no source candidates. No CAPTCHA or robots restriction is bypassed.

### Implementation
- Made Crossref public works metadata and the arXiv Atom query API the default no-key scholarly discovery adapters.
- Kept DuckDuckGo HTML search available as an explicit adapter method, but removed it from the default adapter set because a human challenge makes it unreliable for unattended research.
- Kept GitHub repository discovery optional; the research controller continues to set `include_open_repositories=False`.
- Added bounded parsing of Crossref JSON records and mapped arXiv Atom entries to explicit preprint source types.
- Added conservative request spacing: at least one second between Crossref requests and three seconds between arXiv requests.
- If a scholarly landing page is unreadable but an abstract was returned by Crossref/arXiv, the abstract can support a partial report. The source is labelled `metadata` / `metadata_abstract`, and the report explicitly states that the full paper was not retrieved.
- Repeated deep-research prefixes are stripped so accidental duplicate phrasing does not pollute the plan.

### Scope and limitations
- Crossref provides scholarly metadata, not full-text article access. Abstracts are present only where deposited.
- arXiv covers preprints in its subject areas and is not a general-purpose web index.
- Government, legal, local-news, and other primary-source discovery still needs curated public catalogs/feeds or directly supplied URLs.
- Robots policy, rate limits, anti-bot controls, paywalls, inaccessible JavaScript pages, and device network conditions can still prevent retrieval.
- No search API key, paid provider, external AI provider, or conversation-memory payload is introduced by this change.

### Verification plan
- Run all backend regression tests and mobile checks in GitHub Actions.
- On Termux, run focused Crossref and arXiv adapter checks, then the end-to-end research controller test.
- Do not claim live-device or provider availability until those checks actually pass.
