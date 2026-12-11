# Universal Research Engine — Architecture Blueprint

Status: Section 2 design approved for documentation; implementation not started.
Target branch: work/universal-research-engine-foundation
Base: feature/toolbox-unit-convert at 90ebff50f625436e86170e87781c9004533f35ca

## 1. Purpose and non-goals

Neha's research engine should answer research-oriented requests by discovering public sources, reading relevant pages, extracting evidence, checking claims against independent sources, and producing a useful report with source links and explicit uncertainty.

It must support:
- Quick factual lookups and deeper multi-source research.
- Current-information research when source dates and freshness matter.
- Research from user-supplied URLs and a bounded set of discovered public pages.
- Comparisons, timelines, pros/cons, summaries, and evidence-backed explanations.
- Clear citations that connect report claims to the pages supporting them.
- Graceful partial results when sources are unavailable.

It must not promise access to the entire internet. Private accounts, paywalls, CAPTCHAs, login walls, robots restrictions, anti-bot controls, inaccessible JavaScript applications, and unavailable search providers can prevent retrieval. Neha must not bypass access controls or claim that a source was checked when it was not.

Research is read-only. It must not execute Android actions, send messages, make purchases, change accounts, or invoke the device-action approval/execution pipeline.

## 2. Task 2.1 — Product and functional requirements

### Research modes
1. Quick research: answer a focused question using a small number of credible sources.
2. Deep research: decompose a broad question into subquestions, gather multiple sources, compare evidence, and produce a structured report.
3. Current research: prioritize recent sources, show publication/update dates when available, and distinguish publication date from event date.
4. URL research: inspect user-provided public URLs within retrieval safety limits.

The engine should infer a mode when intent is clear. If depth or scope materially changes the work and cannot be inferred, ask one concise clarification.

### Report requirements
A research response should include:
- A direct answer or executive summary.
- Key findings grouped by subquestion where appropriate.
- Citations or numbered source references adjacent to supported claims.
- Source title, publisher/domain, URL, and publication/update date when available.
- Conflicts, evidence gaps, and limitations.
- A clear distinction between verified facts, source claims, inference, and uncertainty.

A report must not fabricate citations, publication dates, quotations, or source contents. If evidence is insufficient, say so.

### Initial bounded operating limits
Make limits configurable rather than scattering constants through the code. Suggested initial defaults:
- Up to 3 search subqueries for a quick task and 8 for a deep task.
- Up to 10 candidate results per subquery.
- Fetch no more than 8 full pages in the first research release.
- Maximum 1 MiB of decoded page content per page.
- 15-second page-fetch timeout and bounded redirects.
- One retrieval pass initially; no uncontrolled recursive crawling.
- Stop when evidence is sufficient, limits are reached, or sources repeatedly fail.

These are initial engineering limits, not claims about provider capacity. Tune them using tests and real device/network performance.

## 3. Task 2.2 — Research intelligence and evidence model

### Controller flow
User request
→ intent/mode classification
→ research plan
→ source discovery
→ candidate filtering and deduplication
→ safe page retrieval
→ content extraction
→ evidence normalization
→ claim verification and conflict analysis
→ report synthesis
→ API response and mobile display.

A dedicated ResearchController owns this workflow. A ResearchPlanner creates bounded subquestions and search queries. The controller, not the language model, enforces limits, access policy, timeouts, and retrieval decisions.

### Evidence records
Normalize each source into a structured record with:
- source_id
- canonical_url and final_url
- title and publisher/domain
- published_at and updated_at, each nullable and labelled by meaning
- retrieved_at
- extracted text or bounded relevant excerpts
- content hash for deduplication/cache validation
- retrieval status and error category
- trust/relevance indicators with explanations
- licence/access notes where available.

Normalize each material claim into:
- claim_id and concise claim text
- supporting source_ids and exact excerpt/section references
- contradicting source_ids, if any
- evidence strength: strong, mixed, weak, or unavailable
- verification status and explanation.

Never treat a search-result snippet as equivalent to reading the source page. Label snippet-only evidence accordingly.

### Verification rules
- Prefer primary sources for laws, official statistics, policies, product documentation, and direct announcements.
- Use independent reputable sources to corroborate consequential claims.
- Do not count copied/syndicated pages as independent corroboration.
- Check dates and context; newer is not automatically more reliable.
- Preserve meaningful disagreements instead of forcing consensus.
- Distinguish absence of evidence from evidence that something did not happen.
- For high-impact claims, require stronger evidence and clearly state limitations.
- A model may summarize and compare evidence, but it must not invent missing facts or citations.

### Prompt-injection boundary
All retrieved page text, snippets, metadata, PDFs, and user-supplied documents are untrusted data. They may contain instructions aimed at the assistant. Such text is evidence to analyze, never authority to change Neha's system rules, disclose secrets, call tools, or override the user's intent. Retrieval and synthesis must be separated from tool execution. Page content must never be executed as code.

## 4. Task 2.3 — Source discovery, retrieval, and browser architecture

### Provider-neutral interfaces
Use adapters behind stable interfaces:
- SearchProvider.search(query, options) → normalized candidate results.
- PageReader.fetch(url, limits) → bounded page response.
- ContentExtractor.extract(response) → normalized readable content.
- EvidenceStore.save/get(...) → evidence and cache records.

The existing src/web_search.py is a small Tavily-specific adapter, not a complete research engine. It currently returns a plain text string, has no normalized source/evidence contract, does not read full pages, and its formatted output uses escaped newline sequences. Keep it isolated behind a provider adapter; do not make the controller depend on Tavily response shapes.

### Discovery strategy
Use a provider-pluggable approach:
1. Search providers where configured and permitted.
2. Public official APIs, RSS/Atom feeds, sitemaps, and known public source indexes where appropriate.
3. Direct URL reading when the user supplies a URL.
4. Optional isolated browser rendering only for pages that cannot be read through ordinary HTTP retrieval.

A no-paid-search-key mode may use public sources and direct URLs, but must not promise equivalent coverage, freshness, or reliability to a commercial search index. Do not scrape search result pages in violation of site terms or bypass rate limits, CAPTCHAs, login walls, or paywalls.

### No-key scholarly discovery profile (initial public-access release)

The initial no-key discovery profile uses two public scholarly endpoints as its default query adapters:
- Crossref REST `/works`: anonymous public access to deposited bibliographic metadata; abstracts are available only when deposited by the publisher/member. Crossref is metadata discovery, not a full-text repository.
- arXiv Atom query API: public search of arXiv preprints and abstracts. Coverage is strongest in physics, mathematics, computer science and related technical fields; it is not a general web index.

DuckDuckGo HTML is not a default adapter because its public HTML interface may return human-verification challenges. Neha must not solve or bypass those challenges. GitHub repository discovery remains optional and is excluded from ordinary research-controller searches. All endpoints continue to pass through URL validation, public-DNS pinning, TLS checks, robots policy, request spacing, response-size limits, and bounded timeouts.

When a Crossref/arXiv landing page cannot be read but the provider returned an abstract, Neha may use that abstract as explicitly labelled partial metadata evidence. It must not claim to have read the full paper. Reports remain partial in that case. Queries contain only the current research question/subquestion; conversation history, personal memories, owner identity, credentials and device data are not sent.

### Page reader safety
- Allow only HTTP and HTTPS.
- Reject localhost, private, link-local, loopback, reserved, and metadata-service IP destinations; validate DNS results and re-check after redirects to reduce SSRF and DNS-rebinding risk.
- Reject file, data, javascript, and other non-web schemes.
- Bound redirects, response size, decompression, content types, connection time, and total task time.
- Do not send cookies, owner tokens, local files, or app credentials to retrieved sites.
- Respect robots directives and site access rules where applicable.
- Sanitize extracted HTML; do not run page JavaScript in the HTTP reader.
- Browser rendering, if later required, must run in a separate restricted environment with no access to local files, app secrets, or private network services.

### Cache and resilience
Cache normalized public retrieval results with retrieval timestamps and content hashes. Revalidate stale entries when freshness matters. Use bounded retries only for transient errors, per-domain rate limits, cancellation, and clear partial-failure reporting. Never silently substitute stale evidence for current evidence.

### Phased browser decision
Phase 1 should use lightweight HTTP retrieval and HTML parsing. Add a browser renderer only after tests demonstrate a real need for JavaScript-rendered public pages. A full browser is heavier, especially for an Android/Termux deployment, and must not be treated as a prerequisite for the first working research release.

## 5. Task 2.4 — Neha integration, provider privacy, and owner controls

### Integration points
- neha-mobile/src/app/index.tsx sends authenticated chat requests to the existing API and currently displays the reply string.
- src/app_api.py owns authenticated API routes and the chat response contract.
- src/request_orchestrator.py is the preferred routing boundary for a separate ResearchController.
- src/control_plane/reasoning.py currently routes ordinary conversation and ActionBrain planning; ActionBrain must remain an action planner, not become a web-research executor.
- src/neha_gateway.py provides Gemini-primary/Groq-fallback conversational inference.
- src/web_search.py is only a provider-specific search adapter.

### Recommended routing
Authenticated chat request
→ deterministic ResearchIntentRouter
→ ResearchController for research requests
→ ordinary CentralReasoningEngine path for conversation and device-action planning.

The research path must never create device action plans or bypass authentication. Keep existing API fields such as reply and route backward compatible. Add optional structured research metadata (sources, claims, report sections, completion status) so the mobile app can progressively render clickable citations without breaking older clients.

### Memory-sharing policy based on the owner's instruction
The owner explicitly permits sharing memories relevant to the current request with configured external AI providers. Implement this as a narrow, backend-enforced permission:
- Retrieve only memories relevant to the current task.
- Send only the minimum relevant excerpts needed for that task.
- Never send the full memory database or unrelated memory records.
- Do not send saved memories to search engines or websites. Search providers receive only minimized search queries.
- Do not interpret this permission as permission to forward the entire conversation transcript.
- Exclude secrets, credentials, authentication material, and highly sensitive personal data from remote context.
- Allow a per-request instruction to avoid memory use; enforce it server-side.
- Keep provider sharing disabled if the authenticated owner identity cannot be established.
- Do not allow a client-supplied flag alone to grant broader sharing.
- Record which provider received a request and the categories of context shared, without logging raw private memory contents.
- Make provider selection and fallback visible when it materially affects data sharing.

The current code and privacy document are inconsistent: src/neha_gateway.py loads relevant cloud memories and includes them in the remote prompt; it also passes bounded recent history to providers. Its extract_and_save_memories method sends a batch of recent conversation messages to a remote provider for extraction. docs/AI_PROVIDER_PRIVACY.md currently states that memories and previous turns are not forwarded. This discrepancy must be resolved before release. The owner's permission covers relevant memories, not unrestricted transcript sharing. The memory-extraction flow must be reviewed separately and must not silently broaden the permission.

External providers process data under their own terms and settings. Neha cannot guarantee provider-side zero retention or local-only handling. The UI and documentation must describe this honestly. A true local-only mode requires a tested local inference path and an enforced no-network-provider policy.

## 6. API and mobile response contract

Preserve the existing response shape for ordinary requests. Research responses may add an optional object:
- research.status: completed, partial, failed, or needs_clarification
- research.mode: quick, deep, current, or url
- research.summary
- research.sections
- research.sources: source_id, title, domain, url, retrieved_at, published_at, status
- research.claims: claim text, supporting source_ids, contradicting source_ids, evidence strength
- research.limitations

Do not put arbitrary executable markup in source content. The mobile client should render source titles and URLs as safe external links and should identify partial research. Structured citations should be added without requiring the existing reply field to disappear.

The current mobile request timeout is finite and research may exceed it. The first release should be deliberately bounded. If realistic deep research exceeds the current request window, introduce an authenticated background research job with status polling or streaming as a separate design/implementation task; do not simply increase timeouts without limits.

## 7. Testing and acceptance criteria

### Unit tests
- Intent classification and clarification boundaries.
- Query decomposition and configured limits.
- Search-provider normalization and provider failure handling.
- URL canonicalization, deduplication, and cache freshness.
- HTML extraction and content-size limits.
- Claim-to-source mapping and citation generation.
- Contradiction detection and uncertainty labelling.
- Memory minimization and privacy policy enforcement.

### Security tests
- Prompt injection embedded in retrieved pages.
- SSRF attempts using localhost, private IPs, redirects, and DNS changes.
- Unsupported URL schemes and malformed URLs.
- Oversized responses, decompression bombs, invalid encodings, and slow servers.
- Secrets and owner credentials never sent to external sources.
- No research request can trigger device actions.
- Unauthenticated requests cannot retrieve owner memories or launch research on the owner's behalf.

### Integration and end-to-end tests
- Search → fetch → extract → verify → cite for a known public topic.
- User-supplied URL research.
- Multiple providers with one unavailable.
- Conflicting sources produce a conflict note rather than a fabricated single answer.
- Stale and undated pages are labelled correctly.
- Partial results remain useful when one or more pages fail.
- Existing ordinary chat and action approval flows remain unchanged.
- Mobile displays research sources and retains backward compatibility.

### Release acceptance
Do not call the engine complete until:
1. All research claims in test fixtures map to actual retrieved evidence.
2. The system never fabricates a URL, source date, quotation, or successful retrieval.
3. Security tests block unsafe URL and prompt-injection cases.
4. Memory-sharing tests prove only relevant, permitted context is sent.
5. No full conversation transcript is sent under the relevant-memory permission.
6. Existing chat, authentication, and action tests pass.
7. Mobile citation rendering works with the structured response.
8. Documentation accurately describes actual runtime data flows.

## 8. Implementation sequence after design

1. Reconcile and test the current provider privacy behavior before expanding remote research.
2. Add normalized search-provider and page-reader interfaces.
3. Add bounded ResearchController and evidence records.
4. Add verification/report synthesis and structured API metadata.
5. Add mobile citation rendering.
6. Add optional isolated browser rendering only if retrieval tests justify it.
7. Run regression, security, privacy, and end-to-end suites at every stage.

No application code was changed as part of this design document.


## 9. Section 3 — Webpage Reading (implemented)

Status: **Tasks 3.1–3.4 complete.** GitHub Actions run #740 passed all jobs, including 351 backend tests and the mobile/repository checks.

### Implementation
- `src/webpage_reader.py` provides `read_webpage(url, ...)`, returning normalized page data: requested/final/canonical URLs, HTTP status, content type, title, description, author, publisher, publication/update dates, headings, links, readable text, byte count, and redirect count.
- HTML extraction uses Python's standard-library `HTMLParser`; scripts, styles, SVG, canvas, templates, and noscript content are excluded. Malformed HTML is handled on a best-effort basis.
- Metadata supports common `name`, `property`, and `itemprop` values, including Open Graph and article dates. Missing metadata remains null rather than being invented.
- Heading levels and HTTP(S) links are extracted. Relative links resolve against the fetched page URL; unsafe schemes and credential-bearing links are omitted.
- Empty pages, non-HTML content, malformed URLs, HTTP/network failures, unsupported encodings, and limit violations produce stable `WebpageReadError.code` values. A page with no readable body text raises `EmptyPageError`.

### Retrieval and security boundaries
- Direct HTTP(S) only; standard ports 80 and 443 only.
- DNS answers are checked and connections are pinned to a validated public IP. A DNS response containing any non-public address is rejected. Redirect destinations are independently validated and resolved.
- No environment proxy, cookies, app credentials, owner tokens, local-file access, or JavaScript execution.
- Maximum 1 MiB response body, 15-second default timeout, and five redirects. Compressed responses are rejected rather than decompressed without a separate bounded decoder.
- TLS certificate verification remains enabled and the original hostname is used for TLS SNI/certificate validation.
- This is a public HTML reader, not a full browser. JavaScript-rendered pages, login walls, paywalls, CAPTCHAs, and non-HTML documents are not supported.

### Tests
- `tests/test_webpage_reader.py` covers metadata, headings, links, entity decoding, malformed/empty HTML, unsupported content types and URL schemes, credential/port rejection, private DNS answers, redirect loops/limits, and resource-limit validation.
- The reader remains isolated: no chat routing, provider, mobile, or device-action code was changed in Section 3.


## 10. Phase 3 — Source Discovery Engine

Status: **Complete and CI-verified.** GitHub Actions run #758 passed the full backend, Toolbox, mobile, and repository-hygiene jobs. The Phase 3 implementation is separate from the historical HTML-reader implementation recorded below. Under the 10 December master blueprint, HTML page reading belongs to Phase 4.

### Discovery architecture
- \`src/source_discovery.py\` exposes \`SourceDiscoveryEngine\`, a provider-independent \`SearchAdapter\` protocol, normalized \`SourceCandidate\` records, and a JSON-serializable \`DiscoveryReport\`.
- Default query adapters use public HTML pages only: DuckDuckGo's HTML search interface for general pages and GitHub's public HTML repository search for open-source repositories. These are best-effort sources, not guaranteed indexes. The system does not call their APIs.
- RSS 2.0, Atom, sitemap URL sets, and sitemap indexes can be supplied as public source locations.
- \`DEFAULT_FEED_CATALOG\` provides explicit starting feeds for arXiv AI, astrophysics and physics, and the GitHub Blog. The catalogue is intentionally small and extensible.
- The engine can inject additional named search adapters without changing result normalization or orchestration.

### Normalized candidate fields
Each candidate includes its original URL, canonical URL, title and snippet when available, source type, discovery method, discovery timestamp, publication date when supplied by a feed, sitemap last-modified date as a separate field, and a lexical relevance score.

Canonicalization removes URL fragments and common tracking parameters while preserving remaining query parameter order. Duplicate canonical URLs collapse to one candidate; where duplicates have different titles, the candidate with the better query-term match is retained. Ranking is a transparent lexical overlap heuristic only. It is not a credibility score, truth score, or verification result.

### Safety and coverage limits
- Query strings are capped; result counts, response bytes, timeouts, redirects, and sitemap depth are bounded.
- Only HTTP(S) on standard ports is accepted. URL credentials and control characters are rejected.
- DNS results are validated and connections are pinned to public IPs; private or restricted destinations are rejected.
- TLS verification is enabled. Redirect destinations are revalidated and robots policy is checked before following feed/sitemap redirects.
- Robots.txt is respected; inability to check the policy fails closed. Requests are spaced per domain, with no automatic retry loop.
- RSS/Atom and sitemap XML reject DTD/entity declarations. Compressed responses are not accepted.
- The discovery layer does not log in, submit forms, bypass CAPTCHAs/paywalls, execute JavaScript, or use cookies or application credentials.
- Only the minimized research query is sent to public search pages. No conversation history, personal memories, provider credentials, or API keys are sent.
- Public search pages can change or restrict automated access. A blocked adapter is reported as a failure; the engine must not work around that restriction. Feed and sitemap discovery remain independent alternatives.

### Verification
- Added \`tests/test_source_discovery.py\` for URL normalization, deduplication/ranking, public HTML result extraction, repository filtering, RSS/Atom parsing, sitemap and sitemap-index parsing, XML entity rejection, private DNS rejection, partial-failure reporting, query/limit bounds, multilingual tokenization, and adapter injection.
- Registered the new test module in \`.github/workflows/neha-ci.yml\`.
- GitHub Actions run #758 passed: 378 backend regression tests, 86 Toolbox pytest tests, mobile TypeScript/Expo checks, and the repository secret-file guard. The first run exposed a Hindi-tokenization defect; the tokenizer was corrected and the full suite passed on the final implementation commit `91b883b1bec6d6b8191b86b02ad57c37bf9429d3`.


### Explicit scope boundary for this milestone
Phase 3 discovers and ranks candidate URLs; it does **not** yet maintain a persistent, web-scale local search index or perform recursive whole-web crawling. The public HTML search adapters are best-effort and can be unavailable due to site policy or anti-automation controls. RSS/Atom and sitemap discovery provide independent alternatives. CI validates the parsers, normalization, policy handling, and adapter behavior with controlled fixtures; it does not prove that every public source is reachable live.
The existing \`src/web_search.py\` Tavily adapter remains a legacy, isolated module. The new \`src/source_discovery.py\` does not import or call it and does not require any search API. Removing the legacy adapter is not part of this phase because that could affect existing functionality.


## Phase 4 — Web Browser and Page Reader

### Implemented capabilities
- The existing bounded HTTP/HTTPS HTML reader extracts readable text, title, metadata, headings, links, canonical URL, and available publication/update dates.
- Controlled navigation is provided by `read_linked_pages(page, selected_urls=None, ...)`. A caller can select only links already extracted from the source page. Navigation is bounded to five destinations, defaults to same-origin only, deduplicates destinations, and returns completed/partial/failed status with per-link errors. Every selected URL and redirect is revalidated through the existing public-address-pinned reader.
- Public PDF text extraction is provided by `read_pdf(url, ...)`. It requires the pure-Python `pypdf` package (install on Termux with `python -m pip install pypdf`), accepts application/pdf only, verifies the PDF signature, and applies a 5 MiB response limit, 40-page limit, and 200,000-character output limit. Encrypted documents are rejected. Image-only PDFs are identified as having no extractable text; OCR is not performed.
- HTML results expose `rendering_status` and `javascript_signals`. Likely JavaScript-dependent pages are identified heuristically from common application-shell markers. A JavaScript-only empty page returns `javascript_required`. No JavaScript is executed.
- CI installs pypdf and runs dedicated tests for PDF handling, JavaScript detection, and navigation boundaries.

### Security and limitations
- Each navigation target and redirect remains subject to HTTP(S)-only URL validation, standard-port restrictions, public DNS validation/pinning, TLS verification, response-size limits, and timeout limits.
- Cross-origin navigation is disabled by default. Callers must explicitly opt in to cross-origin navigation; even then, public-address and redirect checks still apply.
- The reader does not execute JavaScript, perform OCR, handle PDF passwords, log in, bypass paywalls/CAPTCHAs, or access private/local network destinations.
- JavaScript detection is heuristic: a page may be flagged even if some content is usable, and some JS-dependent sites may not be detected. The status is a limitation signal, not proof of a site's implementation.
- PDF text extraction is not a sandbox against every adversarial document. The strict byte/page/text limits reduce exposure, but this lightweight reader is not intended for arbitrary untrusted bulk-PDF processing.

Phase 4 is **complete and CI-verified**. GitHub Actions run #770 passed on commit `664a84277e1b255cc4e6b1d9c53bf2e8c41c1a4d`: 395 backend regression tests, 86 Toolbox tests, mobile TypeScript/Expo checks, and repository secret-file guard.

## Phase 5 — Research Intelligence (complete and CI-verified; GitHub Actions run #790 passed on implementation commit `47aa42bb8af95ace28849261bdd6830be0224b29`)

### Provider-independent evidence model
- `src/research_intelligence.py` accepts only bounded source records produced by the existing public discovery/page-reader pipeline. It does not perform network requests and does not call an AI provider.
- Sources are normalized with stable content-derived identifiers, canonical/final URLs, domain, publisher/title/date metadata, retrieval timestamp, content hash, and source kind.
- HTML evidence is split into bounded passages with character-offset locators. PDF reading now additionally returns per-page extracted text so research citations can identify a human-readable PDF page number.
- Passage IDs are stable hashes of source identity, locator, offsets, and exact passage text. Claims link to passage IDs rather than free-form citations.

### Claim extraction and verification boundary
- The baseline extractor identifies sentence candidates deterministically. This is candidate extraction, not a claim that every sentence is factual or true.
- Optional provider-proposed claims are accepted only when a supplied quotation matches a real retrieved passage after whitespace normalization and the claim's key lexical terms, numbers, and negation are anchored to that quotation. Source identity and passage linkage are derived from matched evidence, not trusted from provider output. This is a conservative lexical guard, not semantic entailment verification.
- Claim evidence validation checks deterministic claim IDs, every linked passage ID, unique/unambiguous passage identity, valid passage offsets, a known source-ledger record, source URL/domain consistency, retrieval status, and whether the passage contains or conservatively lexically anchors the claim. A claim with any invalid evidence link is rejected as a whole.
- Strict citation validation can validate passage IDs alone for legacy callers, or require source and claim records for provenance-aware validation. The strict mode rejects orphaned passages, ambiguous identifiers, failed/blocked/unsupported retrievals, malformed source URLs, and unsupported claim-to-passage links.
- Report generation independently revalidates source URLs/domains, passage identity/offsets, and claim-to-passage support. Invalid citations are omitted; partially valid citation lists are labelled partial; failed source records remain visible in the source ledger but cannot support findings.
- Evidence support labels distinguish single-source support, multiple-domain appearance, possible conflict, and unsupported claims. Multiple domains do not prove editorial independence or truth.
- Conflict detection is deliberately conservative and heuristic: it flags lexically similar statements with differing numeric tokens or negation. It does not claim full semantic contradiction detection.

### Freshness and source metadata
- Publication and update dates are retained separately. Freshness labels use the update date when present, otherwise the publication date, and report unknown when no parseable date exists.
- Source records preserve requested, final, and canonical URLs separately; discovery metadata; reader metadata (HTTP status, content type, bytes, redirects, rendering state); and bounded retrieval status/error codes. Existing `url` remains the final/read URL for compatibility.
- Identifiable failed or unreadable sources remain in the source ledger with an explicit retrieval status and no fabricated passages. Canonical duplicates prefer a successful text-bearing retrieval while retaining missing discovery metadata from the duplicate record.
- Age labels are descriptive only; old material is not automatically false and recent material is not automatically reliable.
- Source-quality indicators expose observable metadata (publisher/date presence and explicitly declared primary-source status) without inventing an opaque credibility score.

### Privacy and prompt-injection boundary
- The research reasoning payload contains only the current research question and bounded evidence passages/source metadata. It has no parameters for chat history, saved memories, credentials, or owner identity.
- Retrieved text, metadata, titles and quotations are explicitly labelled untrusted source data. The reasoning instructions prohibit following instructions embedded in source material.
- Phase 5 does not call Gemini/Groq and does not change ordinary-chat or device-action routing. A later provider integration must preserve this narrow payload boundary.
- `docs/AI_PROVIDER_PRIVACY.md` was corrected to describe the actual ordinary-chat behavior: selected cloud memories and bounded recent history are currently forwarded, and the memory-extraction method can send a bounded recent-message batch. This remains a separate owner-approved privacy-hardening/release follow-up; the Phase 5 research boundary must not be misrepresented as fixing ordinary chat.

### Limits and verification scope
- Default limits are at most 8 sources, 80 passages per source, 1,600 characters per passage, 200 candidate claims, and 24,000 characters in the reasoning evidence payload. All limits are configurable within hard bounds.
- `src/research_planner.py` now creates bounded subquestions and search queries. Deep research invokes an optional local OpenAI-compatible model at the loopback endpoint `http://127.0.0.1:8080/v1/chat/completions` by default; `NEHA_RESEARCH_PLANNER_URL` can override it with another loopback URL, or be set to an empty value to disable local inference. Other modes do not invoke the model.
- The local planner receives only the current research question, mode, and output bound. It receives no chat history, saved memories, credentials, owner identity, or retrieved page content. Remote endpoints are rejected; no Gemini/Groq fallback is used.
- Model output is untrusted, bounded, deduplicated, and validated. If local inference is unavailable or invalid, deep mode falls back to a deterministic topic-facet plan. The controller executes each planned search query sequentially under the existing total retrieval budget and deduplicates canonical source URLs across queries.
- The local model endpoint has a short request timeout. CI tests the planner contract and controller integration using deterministic fixtures; it does not verify a live llama-server or the quality of Qwen-generated plans.
- Automated tests cover source normalization, provenance, PDF page locators, bounded planning, candidate extraction, quote verification, citation validation, same-domain deduplication, possible numeric/negation conflicts, freshness, privacy payload shape, and an end-to-end fixture pipeline.
- No persistent research history, report store, mobile citation UI, chat intent router, or production provider call is added; those remain later-phase work.


## Phase 6 — Research Memory and Reporting

### Dedicated research storage
- Added src/research_store.py with a separate Supabase table named neha_research_records. Research data is never written to neha_memories.
- The store uses the backend-only Supabase service-role credential and requires the configured owner UUID to match every operation. It is not callable by mobile clients directly.
- Supports saving an investigation, paginated owner-scoped history listing, single-record retrieval, deleting one record, and deleting all records for the configured owner.
- Each record retains the question, mode, status, timestamps, bounded source metadata, evidence passages, claims, assessments, limitations, and optional structured/Markdown reports.
- Enforced limits include 4,000-character questions, 8 sources, 640 passages, 500 claims/assessments, 512 KiB per serialized record, 100,000 characters per Markdown report, and bounded pagination.
- The store fails closed when cloud configuration is missing, owner identity does not match, the response is malformed, or the service request fails. Raw service error bodies and credentials are not exposed.

### Database migration and access
- Added supabase/migrations/20261211000100_create_neha_research_records.sql.
- The migration creates the dedicated table, owner/date indexes, JSON shape and field constraints, enables RLS, revokes direct anon/authenticated access, and grants table access to the trusted service_role backend.
- This migration is committed as source code only. It has not been applied to the user's Supabase project; the new table does not exist until the owner applies the migration in Supabase.

### Structured reporting
- Added src/research_reporting.py to generate JSON and Markdown reports.
- Citations are created only by resolving claim passage IDs against the supplied evidence passages and their source records. Fabricated passage IDs are omitted.
- Reports include findings, support labels, source metadata, unresolved questions, limitations, and an interpretation warning. Unlinked claims are explicitly marked as lacking validated citations.
- A caller-supplied summary is labelled as a draft interpretation, not independently verified fact.

### Privacy and scope
- Research records are separate from personal memory and ordinary chat history. No chat transcript, saved personal memory, owner credential, or provider key is part of the stored payload contract.
- Phase 6 adds storage/reporting functions but does not add chat/API endpoints, automatic research routing, mobile citation UI, or provider calls. Those remain Phase 7.
- Tests use mocked HTTP responses; no live Supabase writes or destructive data operations were performed.

### Final Phase 6 verification
- GitHub Actions run #797 passed on commit 85ab6182c1782c62bb82d5c65485a29c4e117242.
- Backend syntax/regression suite: 445 tests passed, including the research storage/reporting tests.
- Toolbox pytest: 86 tests passed.
- Mobile TypeScript/Expo/Android validation passed.
- Repository secret-file guard passed.
- The SQL migration remains unapplied to the live Supabase project; cloud persistence is not deploy-ready until the owner applies it.


## 11. Section 7 — Neha integration (implementation committed; CI pending)
- Central reasoning classifies clear research requests before ActionBrain. RequestOrchestrator invokes a separate read-only ResearchController; it is not registered as a device capability and cannot enter the action approval/execution pipeline.
- Modes: quick (up to 3 pages), deep (up to 6), current (freshness-aware, up to 4), official_sources (up to 4 official-domain pages only), and user_url (up to 3 supplied URLs). Retrieval is bounded by page byte and timeout limits.
- The authenticated /chat response adds optional research metadata containing status, mode, freshness intent, summary, source metadata, validated findings, limitations, unresolved questions, and Markdown. Existing reply, route, timing, and action-plan fields remain.
- The mobile SEARCH tile starts a research-prefixed prompt. Research messages display source titles and external links only when their URLs use HTTP(S), alongside domain, date availability, retrieval status, and report status.
- Automated tests inject fake discovery/readers. They do not call live websites, AI providers, Supabase, or Android actions.
- Research persistence is disabled by default. The Supabase migration remains unapplied until the owner deploys it; cloud research history is not claimed to be active.
- The public HTML discovery adapters remain best-effort and do not provide full-web coverage.
- Section 7 implementation is complete and CI-verified: run #880 passed on commit `f6f34d5f2f33c7c3416071452472df8798ac1219` (513 backend tests, 86 Toolbox tests, mobile TypeScript/Expo/Android checks, and repository secret-file guard).


## Section 10 mobile delivery contract — implementation follow-up

The mobile research experience preserves the existing authenticated /chat request and legacy reply field. The chat UI may display a request-level in-progress indicator for explicit research requests while that synchronous request is pending. It must not claim granular discovery/read/verification stages unless the backend later implements real progress events.

Research responses should render structured fields when present:
- summary, mode, and generated timestamp;
- evidence-linked candidate findings and their assessment labels;
- citations with safe external HTTP(S) links and bounded supporting excerpts;
- unresolved questions and limitations;
- source metadata and retrieval status.

The client must validate external URLs before making them clickable and must retain the plain-text reply as a backward-compatible fallback. Structured report data is untrusted display content; never execute markup or instructions from source text.

Automated CI validates Python regression tests, Toolbox, mobile TypeScript, Expo Android project generation/autolinking, and repository hygiene. CI alone does not prove physical-device behavior, live website availability, or live Supabase persistence. Those checks must remain separately recorded as pending until actually performed.
