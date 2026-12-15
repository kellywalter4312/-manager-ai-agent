# Alfred: Manager AI Agent (Orchestrator)

Alfred is a **provider-independent agent-orchestration system**: one
evolving ecosystem of agents, capabilities, connections and memory. It is not
a single chatbot. One idea runs through it:

> **An agent should be useful without a language model, and better with one.**

Alfred (the Manager) receives a request and decides who should handle it. He
delegates to a specialist or handles it himself, assesses the result before
reporting, and stays accountable for the outcome. Every decision has a
deterministic floor. A model, when one is genuinely available, is an
*additional* faculty layered on top of a system that already works.

**This is branch `gm-mechanisms-wip`.** It holds `main` plus the general
mechanisms GM-01..GM-15 and the 2026-12-14 repair campaign, none of it merged
into `main`. What is true on this branch, and how each claim was verified, is
in [`GM_WORK_IN_PROGRESS.md`](GM_WORK_IN_PROGRESS.md) and in
`REQUIREMENT_LEDGER.md` sections P11R and P11V. (`main` carries its own
`CURRENT_STATE.md`.) This README describes the shape.

*(Rewritten 2026-12-14 from `main`'s 2026-10-02 README. The August text it
replaces described one specialist, no Control Center and 2,556 tests.)*

---

## Architecture in one picture

```
Agent = Brain + Harness + Memory + Environment + Evolution

 person / heartbeat / Control Center (terminal or served page)
            |
            v
   ALFRED (Manager) -- diagnose -> assemble -> act -> assess
            |                         |
            |  handles it himself     |  or delegates
            v                         v
   capabilities & tools        specialists (Arthur, and any the owner
   (governed, granted)         creates as data with `agent create`)
            |
            v
   connections & providers  (brain, speech, translation, knowledge, media,
                             mail, declared HTTP entities, browser, ...)
```

The axes stay separate on purpose: brain, memory, identity, voice,
capabilities and connections are each replaceable without touching the
others.

- **Brain / provider boundary.** `null` (no model), `local` (llama.cpp on
  this machine), and `anthropic`, `openai` and `xai` behind one provider
  contract. Alfred is not tied to any vendor or model. Switching provider
  never replaces identity, memory, agents, capabilities, connections,
  artifacts or ecosystem state.
- **Three reported modes.** **HALF BRAIN** - no model, the default, a
  reduction in depth and never in function: routing, delegation, assessment,
  memory, tools, documents, artifacts and the GM mechanisms keep working, and
  what needs a model is refused honestly. **LOCAL MODEL** - a small model on
  this machine, verified by a real call; real reasoning, slower and knowing
  less. **FULL BRAIN** - a vendor model, claimed only after a real call
  succeeds. No vendor model has ever answered here (no funded key).
- **Memory.** Persistent, per owner, written atomically and day-aware:
  records become history because the clock moved, with no rollover job.
  Remember, recall, correct and forget are all supported.
- **Agents.** Alfred, the Arthur email specialist, and owner-defined
  specialists created as data. Delegation, multi-agent discussions, shared
  context and persisted sessions.
- **Capabilities and governance.** 70 Manager capabilities; each declares who
  may hold it (every agent / grantable / manager-only) and what it needs to
  run, so "what can you do?" and `capabilities list` report what is
  available here and now. The owner grants. Admin writes are audited, and so
  is every write to the owner's own state (configuration, credentials,
  connections, access, declarations) whichever door it came through.
  Changes to the ecosystem go through governed evolution (propose -> apply
  -> rollback -> retire a record, with a ledger).
- **Connections.** One generalized connection mechanism: an entity (a device,
  a service, a site) is declared or discovered from its own OpenAPI
  document, not hardcoded.
- **General mechanisms (this branch).** Observation history, conditions and
  events, streams, perception, spatial model, capture, projects, speakers,
  deployment, live views, series analysis, spatial input, supervised device
  tasks, sensitivity and groups - GM-01..GM-15, each a general mechanism with
  its own Control Center verb and conversation shape.
- **Control Center.** A terminal (`scripts/control_center.py`) and a served
  web page (`scripts/serve_ui.py`) over the same one system.

## The architectural rule

**A specific example is a validation instance. A general mechanism is the
architecture.** Games, VR, homes, appliances, 3D, commerce, websites, new
devices and new models are not boundaries and are never hardcoded. Each
joins by extending a general mechanism and is proven by an instance.

---

## Safety boundaries

- **Gmail is read-only, structurally.** The OAuth scope is `gmail.readonly`
  and is verified at startup. The client calls only `messages.list` and
  `messages.get`. `Outbox` has no implementation anywhere. Any task that
  implies sending is refused before mailbox access.
- **State changes need confirmation.** An action on a connected entity is
  held behind a whole-word confirmation gate.
- **The served page is signed in.** Every request passes one access gate
  (`src/services/access/door.py`): the owner signs in with an access code the
  server prints once (kept only as a salted hash); a device uses a bearer
  token scoped to what it may do (`input` = `POST /input` only); the Host must
  be one the server answers to; a write must be JSON, come from the page's own
  origin and carry the session's request token. No other site and no
  unauthenticated client can reach a write - or the confirmation gate.
- **Trust in stages.** Higher-risk capabilities are withheld until each one is
  explicitly granted.
- **No silent spending, no touching the owner's files.** The test suite
  scrubs every key-shaped environment variable, blocks the network, and
  refuses any write into `data/` or the owner's working tree.

The principle throughout: *wrong things should be structurally difficult or
impossible, not merely prohibited by instructions.*

---

## Running it

Requires **Python 3.12+**. The default configuration (`MANAGER_PROVIDER=null`,
Half Brain) runs on the standard library plus `numpy`. Everything else is
optional and imported lazily (see `requirements.txt`).

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows
# source .venv/bin/activate   # macOS / Linux
pip install -r requirements.txt

python scripts/control_center.py                  # interactive Control Center
python scripts/control_center.py status           # one overview, then exit
python scripts/control_center.py talk "what can you do?"
python scripts/control_center.py provider         # every provider axis and its choice
python scripts/serve_ui.py                        # the served page; prints the access code once
python scripts/serve_ui.py --new-access-code      # issue a new code (the old one stops working)

python -m pytest -q
```

Configuration is through environment variables (see `.env.example`) and the
governed Control Center. The defaults are conservative: no model, a
deterministic router, the built-in sample inbox, the heartbeat off, and the
machine's local timezone.

Local models (optional) live under the gitignored `data/models/`. Credentials,
tokens, the personal profile (`USER.md`), memory, the served page's access
record and all runtime state live under gitignored paths and are never
committed. Tests that exercise those local files are skipped, with the reason,
on a checkout that does not have them.

---

## Repository layout

```
scripts/      Control Center (CLI + served page), heartbeat, Gmail consent, tools
src/
  manager/        Alfred: routing, assessment, cognition, capabilities, skills
  agents/         specialists, brains, governed tools
  providers/      brain/speech/translation/media/knowledge/browser/connection providers
  services/       memory, sessions, connections, credentials, evolution, audit,
                  access, and the GM mechanisms' stores
  control_center/ observer, views, commands
  conversation/   sessions and turn handling
  composition.py  the production composition root
ui/           the served page, the live-view page, the sign-in page
tests/        the suite (pytest; no network, no keys, no writes to the owner's files)
ARCHITECTURE.md       design record, chronological (long)
REQUIREMENT_LEDGER.md every requirement and its verified state
GM_WORK_IN_PROGRESS.md this branch's state: start here
IDENTITY.md / SOUL.md who Alfred is and how he behaves, read at runtime
```
