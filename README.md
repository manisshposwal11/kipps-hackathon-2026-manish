# Ghar Sathi: a WhatsApp and voice lead-to-visit agent on Kipps.AI

Built solo for the Kipps.AI Agentic AI Hackathon, Season 2 (Sales track).

Ghar Sathi talks to students and young professionals on WhatsApp (and on a phone call), in Hinglish, Hindi or English. It collects what a hostel or PG operator needs to know, offers free visit slots, books the visit, and hands the lead to a person on the team when needed. If the student goes quiet, a small follow-up worker nudges them with approved WhatsApp templates.

**Demo video (under 5 minutes):** https://youtu.be/xKkYkUgXZ7g

![Ghar Sathi architecture](docs/architecture-v1.png)

One Kipps Contact is the single record. Two channels write to it: the WhatsApp agent and the voice agent.

## The problem

A PG or hostel operator gets many WhatsApp enquiries ("pg chahiye"). Most are answered late, the same questions get asked again and again, details end up in chat history instead of a list, and visits are forgotten. Ghar Sathi answers at once, asks the right questions in a fixed order, saves every answer, books a visit request, and follows up.

## How Kipps is used

| Kipps part | What I use it for |
|---|---|
| **WhatsApp Agent** | The agent that talks to the student (active prompt in `docs/prompts/agent-prompt-v4.md`). |
| **Voice Agent** | "Ghar Sathi Voice": calls the student, asks if they can come for a viewing, answers from the Knowledge Base and saves `visit_requested`. Outbound calls from the dashboard (see `docs/voice-agent.md`). Call History shows duration, credits, recording and transcript. |
| **Knowledge Base** | Fictional PG facts (rent, deposit, timings, visit slots), used by both agents through RAG. |
| **Contacts / CMS** | The lead record. Custom fields hold name, area, budget, room type, food, move-in date, visit date and time, stage, `needs_human`, lost reason. |
| **Agent functions** | `manage_contact` (save), `find_contact_by_field` (remember the student), Google Calendar (free slots and the booking), handoff and team alert. |
| **WhatsApp Templates** | Reminders, nudges, no-show rescue and the team alert (submitted to Meta). |
| **Inbox** | The team sees the chat and can reply by hand after a handoff. |
| **Developer API** | The follow-up worker reads contacts and conversations, updates contacts and sends templates. |

## The flow (always the same order)

1. **Name.**
2. **Area and budget**, asked together.
3. **Room type and food preference**, asked together.
4. **Move-in date.**
5. **Visit:** the agent checks the Google Calendar, offers the free slots (11:00, 15:00, 17:00, never Sunday), asks the student to confirm, and then the agent confirms the booking and saves the visit on the contact. The team is still alerted (`needs_human`).

If the student goes off track, the agent answers in one line and asks the pending question again. If the student already gave something, it is not asked again.

## Three automated steps

- **SAVE:** every answer is written to the Kipps contact with `manage_contact`.
- **ACTION:** the calendar check, the booking and the visit request; `needs_human` is set so the team knows.
- **FOLLOW-UP:** the worker in `worker/` nudges silent leads (about 4 h and 22 h), marks them lost after about 48 h of silence, sends visit reminders and a no-show rescue, and alerts the team about visit requests nobody has handled.

## Voice channel

The voice agent "Ghar Sathi Voice" runs on the same Contact. From the Kipps dashboard I place an outbound call (Test Agent, "Get a call from agent"). It asks whether the student can come for a viewing, answers questions only from the same knowledge base, and saves `visit_requested` with `manage_contact`, so the Contact stage moves (for example `qualifying` to `visit_requested`). The team then shares the slot options on WhatsApp; the calendar booking itself is done by the WhatsApp agent. The prompt is in [`docs/prompts/voice-agent-prompt.md`](docs/prompts/voice-agent-prompt.md) and the details and speech stack are in [`docs/voice-agent.md`](docs/voice-agent.md).

## Escalation and handoff

`needs_human` is set for visit requests, complaints, requests for a person, unknown prices, abuse and distress. The team filters Contacts by `needs_human` and replies from the Inbox.

## Indian languages

The WhatsApp agent mirrors the language of the student's last message: Hinglish gets Hinglish, English gets English, Devanagari gets Devanagari. The templates are in Hinglish. The voice agent starts in English and switches to the language the caller asks for, Hindi included.

## Architecture

The full picture is in [`docs/architecture-v1.png`](docs/architecture-v1.png). See [`docs/architecture.md`](docs/architecture.md) for the diagrams, the data model, the stage lifecycle and the follow-up rules.

## Repo layout

```
docs/prompts/    the agent prompts (WhatsApp: v1 first draft, v3 earlier, v4 active; voice agent prompt)
docs/eval/       62 offline test chats, plus 25 human-style review chats
docs/            architecture (md and architecture-v1.png), voice agent, build log, test notes
scripts/         read-only Kipps API probes and the eval runner
worker/          the follow-up worker (pure rules + Kipps client)
tests/           91 unit tests for the worker rules and the eval checks
```

## Run it

Copy `.env.example` to `.env` and fill it in. The `.env` file is never committed.

```
python3 -m unittest discover -s tests     # unit tests
python3 scripts/run_eval.py --validate     # check the eval cases file
python3 scripts/run_eval.py                # run the eval (needs your own Gemini key in .env)
python3 -m worker.run                      # follow-up worker, dry run (sends nothing)
python3 -m worker.run --send --only <phone>   # really send, one number only (full number or last 4 digits)
python3 -m worker.run --scale 60           # demo mode: an hour passes in a minute
```

## Honest status

- The agent, the contact saving and the calendar check run on a real WhatsApp number.
- All seven WhatsApp templates are approved by Meta and working. The worker is tested as a dry run, with unit tests, and with real template sends.
- The Google Calendar function works: the agent checks the free slots and creates the booking.
- The agent runs on a small Gemini model inside Kipps. The offline eval is how I find and fix its mistakes before testing on WhatsApp, because every real message costs credits.
- The voice agent was tested with real outbound calls from the dashboard (recordings and transcripts are in Kipps Call History, shown in the demo video). Its speech part runs inside Kipps.
- No keys, tokens, phone numbers or personal details are in this repo.
