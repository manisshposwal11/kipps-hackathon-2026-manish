# First WhatsApp test - notes

Date: 14 Dec 2026

## Setup
- Kipps WhatsApp agent "WhatsApp Agent 1", prompt v1 (`docs/prompts/agent-prompt-v1.md`), Gemini 3.1 Flash Lite, temperature 0.7.
- A business-app WhatsApp number connected through coexistence, agent attached, automatic response switched on.
- No Functions, no Contacts fields or tags yet.

## How I tested
I messaged the agent's number from a second phone in Hinglish, one message at a time, from the name up to the food preference and a visit day.

## What I measured
- First reply came in about 3 seconds.
- One AI reply cost about 0.5 credit. This is from one reply (986.58 to 986.08), so treat it as a rough number.
- The whole test used 6.0 credits, which is about 12 replies. Short messages like "Ok" also got a reply and cost credits.

## What worked
- Replies were short, in Hinglish, with one question each.
- It started with the name and asked for the room type, move-in date and food preference in order.

## What went wrong
1. **It broke the order.** It moved to visit planning without asking for the area and budget, and its summary showed those two as "pending".
2. **It claimed an action it cannot do.** It said it was sending the details to the team and that the team would call soon. No Function or handoff exists yet, so nothing was sent.
3. **Nothing was saved.** The contact had no name, no tags and no custom fields, because no Functions or fields exist yet.
4. After "Ok" it asked for the area again, which it should have asked earlier.

## Why the very first message got no reply
The number's automatic response was off, so the chat was in manual mode. Nothing to do with the prompt, the key or credits.

## Next
Fix the prompt (v2): keep a checklist of the six facts, never offer a visit before all six are known, and never say details are being sent. Then add Contacts fields, tags and a handoff Function so the data is really saved.
