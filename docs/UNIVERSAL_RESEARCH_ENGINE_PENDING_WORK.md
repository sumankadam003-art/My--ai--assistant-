# Universal Research Engine — Pending Work Register

Last updated: 2026-12-10
Working branch: `work/universal-research-engine-foundation`
Current implementation head before this register update: `81b6ef7f83f5fc6ae4f705f75c1ab8950cabea64`

## Phase status

- **Phase 1 — Existing System Audit:** documented as completed. Recheck the branch and baseline at the beginning of each implementation session.
- **Phase 2 — Architecture Design:** documented as completed against the current master blueprint.
- **Phase 3 — Source Discovery Engine:** implementation and tests are committed; automated test/CI verification is pending. Do not advance until the test suite passes.
- **Phase 4 — Web Browser and Page Reader:** partially implemented. Existing bounded HTML retrieval, metadata, headings, and links are available in `src/webpage_reader.py`. PDF extraction, explicit controlled navigation, and JavaScript-rendering detection remain outstanding.
- **Phase 5 — Research Intelligence:** pending.
- **Phase 6 — Research Memory and Reporting:** pending.
- **Phase 7 — Integration with Neha:** pending.
- **Phase 8 — Security, Testing and Reliability:** ongoing cross-phase requirements; full release verification pending.

## Phase 3 verification checklist

- [ ] Run `tests.test_source_discovery` under Python 3.13.
- [ ] Confirm the full backend regression suite passes.
- [ ] Confirm Toolbox pytest coverage passes.
- [ ] Confirm mobile TypeScript/Expo checks pass.
- [ ] Confirm repository secret-file guard passes.
- [ ] Review any failures and correct them before marking Phase 3 complete.
- [ ] Confirm the discovery adapters work against accessible public sources without bypassing robots rules or access restrictions.

## Phase 4 — Web Browser and Page Reader

- [x] Bounded HTTP/HTTPS HTML retrieval.
- [x] URL validation and public-DNS pinning.
- [x] Redirect, response-size, timeout, and content-type limits.
- [x] Readable HTML text, headings, metadata, and links.
- [ ] Add controlled navigation that revalidates every selected link.
- [ ] Add accessible PDF/document extraction with resource limits.
- [ ] Detect and clearly report JavaScript-rendered pages that the HTTP reader cannot interpret.
- [ ] Add tests for PDF parsing, malformed documents, and navigation boundaries.

## Phase 5 — Research Intelligence

- [ ] Break complicated requests into bounded subquestions.
- [ ] Select relevant sources and collect evidence.
- [ ] Extract claims with supporting passages.
- [ ] Compare independent sources and preserve contradictions.
- [ ] Evaluate publication/update dates and freshness.
- [ ] Distinguish facts, opinions, inferences, and unsupported claims.
- [ ] Generate evidence-based conclusions without invented confidence scores.

## Phase 6 — Research Memory and Reporting

- [ ] Create research history storage separate from personal memory.
- [ ] Store research questions, dates, source records, evidence, and conclusions.
- [ ] Retrieve previous investigations.
- [ ] Generate structured reports with citations adjacent to claims.
- [ ] Display unresolved questions and research limitations.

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
