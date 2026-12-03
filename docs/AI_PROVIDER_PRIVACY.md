# AI provider privacy policy

## Default remote-inference policy

Neha currently uses Gemini as the primary conversational provider and Groq as
the fallback. These are external services.

The default policy is:

- The current user message is sent to whichever external provider handles the
  request.
- Saved local memories and cloud memories are not retrieved for remote prompts
  and are never included in provider requests.
- Previous conversation turns are not forwarded to remote providers.
- Automatic AI memory suggestions are temporarily disabled because their former implementation sent the full conversation transcript to Groq. Existing saved memories remain stored and available to local features.
- The Gemini and Groq provider adapters discard any history argument supplied
  directly by a caller. The gateway and ActionBrain also enforce the same
  boundary before calling a provider.
- Action planning receives only the current request and the capability
  catalogue. If the request depends on an earlier turn that is not present in
  the current message, the planner should ask for clarification rather than
  infer from private history.

## Important limitation

This is **not local-only or complete data privacy**. The current user message,
and the ActionBrain capability catalogue needed for planning, are sent to an
external AI provider. Provider-side retention and processing are governed by
the provider's terms and settings. Do not send highly sensitive information
unless you accept that external processing.

Neha does not currently have an integrated local text-generation provider in
this codebase. A true local-only mode requires integrating and testing a local
text model before external requests can be disabled without making chat
unavailable.

## Future opt-in

Any future option to share saved memories or conversation history must be an
explicit owner-controlled setting enforced by the backend. A client-provided
request flag must never be sufficient to enable context sharing.
