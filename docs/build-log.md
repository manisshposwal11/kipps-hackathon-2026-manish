# Build log

A plain, dated record of what I actually did. Commits in this repo are dated when I made them. This log covers the work done before the first commit.

## 13 Dec 2026
- Replied to the Kipps team to confirm my selection for the hackathon (Sales track, solo entry).
- Decided to build from scratch in a new repo, with a WhatsApp agent for student housing (hostels and PGs) in Hinglish.
- Created "WhatsApp Agent 1" in the Kipps dashboard and wrote the first prompt for "Ghar Sathi" (saved here as `docs/prompts/agent-prompt-v1.md`).
- Tried a voice agent as a bonus. Two short web test calls used about 13 credits and the speech part failed with a payment error, so I parked voice. It is a bonus only.

## 14 Dec 2026
- Learned how the Kipps API login works: the key goes in the `Authorization` header as `Api-Key <key>`, and a custom User-Agent is needed or Cloudflare blocks the request. Wrote two small read-only probe scripts for this (`scripts/`).
- Found that the API has no endpoint to connect a WhatsApp number or attach the agent, so that part is done in the dashboard. The API can read conversations and contacts, and it can send approved WhatsApp templates.
- Had trouble connecting my first WhatsApp number and wrote to the Kipps team about it. Meanwhile connected a business-app number using coexistence, so the same number works on the WhatsApp Business app and the Cloud API.
- Sent a first test message. It reached Kipps and a contact was created, but the agent never replied and no credits were used. The cause was in the dashboard: the number's automatic response was switched off, so the conversation sat in manual mode. Turning it off for one chat was refused until the number-level switch was on.
- Disconnected that number, connected another business number, attached the agent and switched automatic response on.
- Ran the first real test. The agent replied within seconds. The whole test cost 6 credits, about 0.5 per reply. Details and problems found are in `docs/first-whatsapp-test-notes.md`.
- Checked the agent settings and the API schema: no Gemini key was selected and the agent still replied, so Kipps runs the model itself and I do not need my own LLM key for this.

## 15 Dec 2026
- Settled the architecture before building more: a WhatsApp-only version (voice parked), one agent, the Kipps contact as the only record, and my own small Python worker for follow-ups instead of n8n.
- Wrote seven Hinglish WhatsApp templates (visit confirmation, 24 h and 1 h reminders, two nudges, no-show rescue, team alert) and submitted them to Meta through the Kipps dashboard. All were still Pending on 16 Dec.

## 16 Dec 2026
- Moved to one `stage` field plus a `needs_human` flag instead of contact tags, and added a contact field for the student's name.
- Added the Google Calendar availability check so the agent can offer free visit slots; the agent never books, a person confirms.
- Built the follow-up worker (pure rules, dry run by default) and a set of offline test chats for the prompt, so I can find prompt mistakes without spending credits.
- Second and third WhatsApp tests showed the agent going silent after a save, splitting replies, answering English in Hinglish, asking things twice and not remembering the student. Fixes: a fixed question order (name, then area with budget, then room type with food, then move-in date), strict allowed values for everything it saves, a `find_contact_by_field` function so it remembers the student, stronger language and one-message rules, and a shorter prompt. Temperature lowered from 0.7 to 0.3.
- Tested that updating a contact merges custom fields instead of replacing them. Added fake seed leads for the demo.
- Wrote a first draft of the README and the architecture write-up. Both will be rewritten once the prompt and the tests are final.

## 17 Dec 2026
- Found out with a live probe that the agent is never given the student's phone number, so the `find_contact_by_field` memory function from 16 Dec cannot work. Memory now comes from the Kipps `manage_contact` function itself: it is tied to the current contact and can view as well as update, so the agent views the saved card first on every message.
- Cut the prompt from about 11.9k to about 4.7k characters and added a small knowledge base of fictional demo PGs (rent, deposit, timings, visit slots). Training the knowledge base cost no credits. Also shortened the `manage_contact` description.
- Live test of 12 WhatsApp messages cost 8 credits. Worked: knowledge base answers, one-line replies, the student's name in replies, free slots from the calendar, the visit confirmation question in the exact format, saying it is an AI assistant, redirecting off-topic chat, and `needs_human` set on a complaint.
- Did not work: after "haan confirm karo" the agent said the visit was updated but made no save, so the visit was lost; English and Devanagari questions got Hinglish answers; the card view was skipped on some turns; it said a visit was scheduled from old chat; it used phrases like "request team ko bhej di".
- Fixed the prompt for exactly these loops (view first on every message, the visit save is the only action after a yes and comes before any text, language from the last message only, banned phrases, a fixed reply for complaints) and put it on the dashboard at about 5.8k characters. This version is not live-tested yet.
- Built a reconciler in the worker: after the fact it reads the chat and repairs a visit or a stage when the agent heard a yes but saved nothing. 41 unit tests pass. The first real try fixed nothing because the Kipps conversation API returns only the last ~10 messages and the confirmation had already scrolled out, so it has to run soon after a confirmation.
- The offline eval grew to 62 chats; it has not been run against the model yet because of Gemini quota limits.
- Kipps moved the submission deadline from 20 to 23 December because of the Meta outage.

## Next
- A fresh WhatsApp test of the whole flow on a reset contact, running the reconciler right after the visit confirmation.
- Run the offline eval and fix the prompt from the result.
- Live follow-up sends once Meta approves the templates.
- Team alert function, Contacts filter and Inbox handoff demo.
- Final README, architecture image, demo video and submission by 23 December.

## 23 Dec 2026
- Built the voice channel after all: "Ghar Sathi Voice" on the same Contact and knowledge base as the WhatsApp agent. Placed real outbound test calls from the dashboard and checked the result in Call History and on the Contact (stage went from `qualifying` to `visit_requested`).
- Recorded the demo video (WhatsApp flow, architecture, voice call) and drew the final architecture picture (`docs/architecture-v1.png`).
- Wrote `docs/voice-agent.md` and updated the README and architecture notes so they match the demo: the WhatsApp agent confirms the booking.
- Note on the 17 Dec entry above ("the agent never books, a person confirms"): that was true that day. Later the WhatsApp agent was set up to create the calendar booking itself, so that line is no longer how it works. The voice agent still only saves `visit_requested` and the team sends the slots on WhatsApp.
