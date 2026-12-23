# Architecture

Everything about one lead lives in one place: the Kipps contact. The agent writes to it, the worker reads it, the team sees it.

The whole system in one picture: ![architecture](architecture-v1.png)

## Parts

```mermaid
flowchart LR
    S[Student on WhatsApp] <--> WA[Kipps WhatsApp Agent]
    WA -->|manage_contact| C[(Kipps Contacts: custom fields)]
    WA -->|find_contact_by_field| C
    WA -->|check availability| GC[Google Calendar]
    C --> W[Follow-up worker, Python]
    W -->|send approved template| S
    W -->|update stage, log| C
    W -->|team alert template| T[Team]
    C --> F[Contacts filter: needs_human]
    WA --> I[Inbox: manual reply]
    T --> F
    T --> I
```

- **WhatsApp Agent:** answers the student. The prompt is the only logic, kept in `docs/prompts/agent-prompt-v4.md`.
- **Voice Agent:** asks the student on a phone call whether they can come for a viewing (Deepgram speech-to-text, Gemini, ElevenLabs voice) and saves `visit_requested` on the same Contact. The team then shares the slots on WhatsApp. See `docs/voice-agent.md`.
- **Contacts:** the single source of truth. No separate database.
- **Worker:** a small Python program. It is polled (run every few minutes), reads contacts and the last messages, decides with pure rules and sends templates through the Kipps API.
- **Team:** gets a template alert and works from the Contacts filter and the Inbox.

## Inbound flow

```mermaid
sequenceDiagram
    participant S as Student
    participant A as Agent
    participant C as Contact
    S->>A: first message (anything)
    A->>C: find_contact_by_field (phone)
    A->>S: intro + name?
    S->>A: Raj
    A->>C: manage_contact (name, stage qualifying)
    A->>S: area + budget?
    S->>A: Mansarovar, 8000
    A->>C: manage_contact
    A->>S: room type + food?
    S->>A: double, veg
    A->>C: manage_contact
    A->>S: move-in date?
    S->>A: 1 January
    A->>C: manage_contact (stage qualified)
    A->>S: which day for a visit?
    S->>A: kal
    A->>A: check calendar, find free slots
    A->>S: free slots?
    S->>A: 3 pm
    A->>S: confirm the visit request?
    S->>A: yes
    A->>C: manage_contact (visit date, time, visit_requested, needs_human)
    A->>S: booking confirmed, the team is alerted
```

## Data model (Contact custom fields)

| Field | Type | Written by |
|---|---|---|
| student_name, area | text | agent |
| budget_inr | number | agent |
| room_type, food_pref | select | agent |
| move_in_date | date | agent |
| visit_date, visit_time | date, select | agent |
| stage | select | agent, worker, team |
| needs_human | boolean | agent |
| lost_reason | select | agent, worker |
| follow_up_count, last_follow_up_at | number, text | worker (sent log) |

The agent may only set the values listed in its `strict_values` section. Everything else belongs to the team or the worker.

## Stage lifecycle

```mermaid
stateDiagram-v2
    [*] --> new
    new --> qualifying: first fact
    qualifying --> qualified: all six facts
    qualified --> visit_requested: student confirms a slot
    visit_requested --> visit_scheduled: booking confirmed
    visit_scheduled --> visit_done
    visit_done --> booked
    qualifying --> lost: no_response or declined
    qualified --> lost
    new --> opted_out: Stop
    qualifying --> opted_out
    qualified --> opted_out
```

`lost` and `opted_out` can be reached from any open stage. The worker never touches `opted_out`, `lost`, `booked` or `visit_done`.

## Follow-up rules (worker)

- Quiet hours 9 PM to 9 AM IST: no nudges, no no-show rescue.
- Nudges only for leads that are new, qualifying or qualified, and not marked `needs_human`. First nudge after about 4 hours of silence, second after about 22 hours, at most two. A reply resets the count.
- About 48 hours of silence: stage `lost`, reason `no_response`, no message sent.
- Visit reminders (24 h and 1 h before) and a confirmation are only for `visit_scheduled`.
- Visit requests nobody handled after about 30 minutes: alert the team. After a visit that is not marked done, alert the team once more. A student who missed the visit gets one rescue message.
- Nothing is sent twice: every send is written to `last_follow_up_at`.
- Demo mode (`--scale 60`) shrinks every timer so the whole day can be shown in minutes.

## Limits I designed around

- WhatsApp allows free text only inside 24 hours of the student's last message. Outside it only approved templates can be sent, so the worker only sends templates.
- The Kipps API has no free-text send, no outgoing webhook, and no way to pause the AI for one chat. Handoff therefore relies on `needs_human`, a Contacts filter and the Inbox.
- The agent checks the calendar and confirms the booking itself, but two students can still ask for the same slot in the same minute, so the worker flags clashes for the team.
- Templates cannot be edited while Meta is reviewing them.

## Security

Keys live in `.env` (ignored by git). No keys, tokens, phone numbers or emails are committed. The API key is never shown in demos.
