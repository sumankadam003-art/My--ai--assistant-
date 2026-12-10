# Universal Research Engine — Pending Work Register

Last updated: 2026-12-10
Working branch: `work/universal-research-engine-foundation`

## Completed
- Section 1 — Foundation and preparation.
- Section 2 — Architecture and design, as recorded in the Master Blueprint.
- Section 3 — Webpage reading. Implemented and verified by GitHub Actions run #740.

## Pending sections

### Section 4 — Source discovery
- [ ] 4.1 Investigate public discovery methods.
- [ ] 4.2 Implement the first discovery adapter.
- [ ] 4.3 Add RSS and open-source discovery.
- [ ] 4.4 Normalize and deduplicate discovered sources.

### Section 5 — Research planning
- [ ] 5.1 Detect research intent.
- [ ] 5.2 Determine freshness requirements.
- [ ] 5.3 Generate research subquestions.
- [ ] 5.4 Build a bounded execution plan.

### Section 6 — Evidence collection
- [ ] 6.1 Create source records.
- [ ] 6.2 Capture claims and supporting passages.
- [ ] 6.3 Link claims to original sources.
- [ ] 6.4 Validate citations.

### Section 7 — Research intelligence
- [ ] 7.1 Compare sources.
- [ ] 7.2 Detect and preserve contradictions.
- [ ] 7.3 Evaluate dates and freshness.
- [ ] 7.4 Produce evidence-based conclusions.

### Section 8 — Reports and memory
- [ ] 8.1 Generate structured reports.
- [ ] 8.2 Include source links and citations.
- [ ] 8.3 Store research history.
- [ ] 8.4 Retrieve previous investigations.

### Section 9 — Integration
- [ ] 9.1 Connect trusted tools.
- [ ] 9.2 Integrate with central reasoning.
- [ ] 9.3 Integrate with the request orchestrator.
- [ ] 9.4 Return chat responses with citations.

### Section 10 — Mobile and testing
- [ ] 10.1 Show research progress.
- [ ] 10.2 Render clickable source links.
- [ ] 10.3 Display structured reports.
- [ ] 10.4 Complete security, regression, and end-to-end tests.

## Release blockers to keep visible
- Reconcile runtime behavior with `docs/AI_PROVIDER_PRIVACY.md`; the owner permits relevant memories to be shared with Gemini and Groq, but this is not permission to forward entire chat transcripts or unrelated private data.
- Do not route research through device-action execution.
- Keep source retrieval bounded and SSRF-safe.
- Do not claim full internet coverage or bypass paywalls, logins, CAPTCHAs, or access controls.
