# Voice agent: Ghar Sathi Voice

The voice agent works on the same Kipps Contact as the WhatsApp agent. It is built inside Kipps.AI; nothing here is a separate service. Its prompt is in [`prompts/voice-agent-prompt.md`](prompts/voice-agent-prompt.md).

## What it does (and what it does not)

- It calls the student and asks one thing: can you come for a viewing?
- It answers property questions (pets, rent, deposit, food, timings) only from the Knowledge Base. If the Knowledge Base has no answer, it says the team will confirm on WhatsApp. It never guesses.
- If the student says yes to a viewing, it saves the stage `visit_requested` with `manage_contact`. The team then shares the slot options on WhatsApp.
- It does not book the calendar. The booking is done by the WhatsApp agent, which checks the free slots and creates the booking.
- It never asks for payment, card or ID details, and never promises availability or discounts.
- If the student is upset or asks for a person, it apologises and says a team member will call back.

## Speech stack (set in the Kipps voice agent)

| Part | Choice |
|---|---|
| Speech to text | Deepgram Nova 3 (language fixed to English) |
| Language model | Gemini 3.1 Flash Lite |
| Text to speech | ElevenLabs Flash v2.5 |
| Knowledge | The same Knowledge Base as the WhatsApp agent (RAG, tool call `enrich_with_rag`) |
| Function | `manage_contact` saves the stage to the Contact |
| Language | English by default. The prompt switches to any language the caller asks for, Hindi included |

## How a call is made (demo)

1. Kipps dashboard, open the voice agent "Ghar Sathi Voice", then Test Agent.
2. "Get a call from agent": enter the student's number and place the call (outbound).
3. The agent greets the student, asks about the viewing, answers questions from the Knowledge Base and saves the visit request.
4. Call History shows the call with duration, credits, recording and the full transcript with tool calls.
5. The Contact now shows the new stage `visit_requested`, saved by `manage_contact`.

## What the demo video shows

- Before the call: the Contact stage is `qualifying`.
- The call: recording playback with the transcript and the `enrich_with_rag` tool call (a question about pets answered from the Knowledge Base).
- After the call: the Contact stage is `visit_requested`.

## Limits

- Voice calls cost credits (a short call is a few credits), so I test them sparingly.
- Speech to text is fixed to English, so other languages work through the prompt's language switch, not through automatic detection.
- The prompt has the demo contact's name in it. For real use the name would come from the Contact.
- Phone numbers and emails are blurred in the video.
