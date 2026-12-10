# AI provider privacy policy

## Current ordinary-chat behavior (external processing)

Neha currently uses Gemini as the primary conversational provider and Groq as
the fallback. Both are external services. This section describes the code as
currently implemented; it is not a claim that the behavior is local-only or
that every forwarded item has received separate per-request consent.

- The current user message is sent to the external provider that handles the
  request.
- `RequestOrchestrator` selects relevant recent conversation history. The
  gateway accepts up to 40 user/assistant turns, and the Gemini/Groq adapters
  each forward up to 10 valid turns, truncating each turn to 1,500 characters.
- When an owner ID is supplied and cloud memory is configured, `NehaGateway.ask`
  loads up to 100 cloud memory records, selects relevant entries, and appends
  the resulting memory context to the prompt sent to the provider.
- `NehaGateway.extract_and_save_memories` can send up to 25 recent user/assistant
  messages (each capped at 4,000 characters) to a remote provider for memory
  extraction. This is a separate provider call.
- Provider fallback may send the same bounded request/context to another
  configured provider if the first provider fails.

These code paths mean the earlier statement that previous turns and saved
memories are never forwarded was inaccurate. The implementation currently
forwards bounded recent history and selected cloud memories during ordinary
chat, and can send a bounded message batch for memory extraction.

## Research-specific privacy boundary (Phase 5)

The Phase 5 research-intelligence module is provider-independent and does not
call Gemini, Groq, or any other provider. Its
`build_research_reasoning_request()` interface accepts only:
- the research question;
- claim records;
- passages extracted from retrieved public sources; and
- source metadata required to cite those passages.

The generated payload explicitly records that conversation history, personal
memories, and credentials are excluded. Retrieved page/PDF text and metadata
are labelled untrusted evidence, never instructions. Claims proposed by a
future model-assisted extractor must be rejected unless their quoted passage
can be matched to an actual retrieved evidence passage.

If a later phase connects this interface to a provider, the caller must send
only this research payload and must not pass chat history, user IDs, saved
memories, authentication material, or credentials. The Phase 5 module itself
does not make that provider call.

## Important limitations and required follow-up

This is **not local-only or complete data privacy**. Ordinary chat currently
sends user content, bounded recent history, and selected saved-memory context
to external providers as described above. Provider-side retention and
processing are governed by the provider's terms and settings. Neha cannot
guarantee zero retention by those providers.

The current ordinary-chat history/memory forwarding behavior needs a separate
owner-approved privacy-hardening change before any claim of strict
data-minimization or transcript-free provider use can be made. The Phase 5
research boundary does not silently change ordinary chat behavior.

Neha does not currently have a production-integrated local text-generation
provider. A true local-only mode requires a tested local inference path and an
enforced policy that prevents network-provider fallback.

## Non-negotiable future requirements

- Search engines and retrieved websites receive only minimized search queries,
  never chat history, personal memories, provider credentials, or API keys.
- Research reasoning receives only the current research question and bounded
  evidence passages, not ordinary chat history or personal memories.
- Any future sharing of personal context must be narrowly scoped, owner
  controlled, backend enforced, and described accurately in the UI and docs.
- Never claim that an external provider guarantees zero retention unless its
  applicable terms and configuration substantiate that claim.
