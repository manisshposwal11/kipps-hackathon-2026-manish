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

## Next
- Prompt v2 to fix the problems from the first test.
- Contacts custom fields and tags through the API, so collected details are saved.
- Functions (tag contact, human handoff) and a follow-up step.
- A small test set of chats, then README, architecture image and demo video.
