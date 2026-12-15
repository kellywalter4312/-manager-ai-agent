# GM mechanisms — branch `gm-mechanisms-wip`

> **Merged into `main` on 2026-12-15** (merge commits `07216a0` and `ba6570c`). This file is
> kept as the branch's record; `CURRENT_STATE.md` says what is true on `main`.
> **Phase 11 was formally closed on `main` on 2026-12-15** (ledger P11Y, "Formal closure").

**(As written before the merge:)** **This branch is not merged into `main`, and nothing on it is production
verified.** `main` stays at the verified Phase 11 state (`f8892f5` + the
current-state documentation). Whether and when this branch merges is the
owner's decision.

## 2026-12-15 - Phase 11 final closure (read this first)

The owner's instruction of 2026-12-14 was to finish every outstanding Phase 11
item, connect and verify, then commit, push and merge. A usage limit stopped
the work part way; it resumed on 2026-12-15 from the recorded checkpoint.
Backups: `../alfred-os-backups/20261214T201728Z_gm-mechanisms-wip_at-4f2cc51_before-phase11-closure/`
(at `4f2cc51`) and `../alfred-os-backups/20261215T084435Z_gm-mechanisms-wip_at-4f2cc51_uncommitted-phase11-closure-wip/`
(the uncommitted work), both verified. Ledger **P11Y**, `ARCHITECTURE.md` 58.

- **Owner-state writes are audited by default** (the open half of P11X-05).
  The stores report their own writes; a door's own row covers what its action
  wrote; anything not covered is recorded as `owner_state.<store>` under the
  door's actor or `direct`. A save that changes nothing is not written.
- **`ecosystem <component> retire yes`** ends a ledger record whose component
  is gone, keeping its history. Rehearsed on a copy of the production ledger
  for `alfred` and `connection.reservablething`. **Production not changed:**
  that needs the owner's yes.
- **P11-G-08:** a passage naming the word a request ends on is found, and
  function words are never evidence. With the local model, "teach me about X" is answered from the
  person's document; in Half Brain it still only says it cannot reason.
- **`capabilities list`** shows live availability, from the same facts as
  "what can you do?"; running an artifact needs an installed browser.
- **`data/.gitkeep`** restored to its committed empty content. The
  2026-10-29 change had no function; its cause is not provable.
- **Owner decisions and the production ledger** (later on 2026-12-15). The
  owner approved the P11Y dispositions. In production, the two stale records
  were retired and the Manager's outdated record reconciled through the
  governed commands, after a rehearsal and a backup; ten newly installed
  components were recorded in the ledger with the owner's approval.
- **A refusal at the served door can no longer be lost** (P11Y-08). The
  full suite on the merged `main` caught a race: a refused request's unread
  body made Windows reset the connection, sometimes before the 401/403/415
  arrived. The body is now drained (bounded, never parsed) before closing.

Full suite (copy without the owner's local files): **9034 passed, 41 skipped,
0 failed**. Served page: 45/45 in Half Brain (real Edge, a restart), 9/10 with
the real local model (the tenth was the check's own wrong expectation about
the first turn). After the P11Y-08 repair: full suite **9035 passed, 41 skipped, 0 failed**; served
page 45/45 in Half Brain (real Edge, a restart). Production `data/` unchanged apart from `.gitkeep`. Formal
Phase 11 closure waits for the owner's approval of the dispositions in P11Y.

## 2026-12-14 (second pass) - N1-N4 and P11X-05

A verified backup of the whole working tree was taken before any change
(`../alfred-os-backups/20261214T184220Z_gm-mechanisms-wip_before-N1-N4-P11X05/`,
restore and verify steps inside). Then, each with regression tests and a
runtime check (ledger **P11W**):

- **N1** - the local model's copied schema placeholder is now recognised as an
  echo, and a later step unrelated to the objective can no longer replace a
  correct first answer. Real local model: 4/4 pursuits kept the answer.
- **N2** - "what can you do?" leads with all 70 capabilities: ready now, ready
  but deeper with a model, not available (and exactly what is missing, with
  the command that supplies it), switched off by the owner, and who may hold
  each (every agent / grantable / only Alfred) - read from the live system.
- **N3** - exact arithmetic with no model (`17 x 23 = 391`, percentages,
  powers, roots, brackets; division by zero and runaway sizes refused).
- **N4** - "tell me when the kiln goes above 900" with no kiln, "are you
  monitoring X?", "what are you monitoring?" answered from what really exists.
- **P11X-05** - the ten remaining owner-state locations are Settings fields
  (`MANAGER_*`), defaults unchanged, bound at every entry point including a
  script running as `__main__`. The "audited by default" half is still open.

Full suite (copy without the owner's local files): **8998 passed, 41 skipped,
0 failed**. Served page with owner state moved by `MANAGER_*`: 20/20, real
Edge, persisted across a restart. Production `data/` untouched.

## 2026-12-14 - audit, repair, integration and verification

A whole-ecosystem audit of this tree (2026-12-14) found eight defects (D1-D8)
and several records that claimed more than their evidence. The owner
authorised repair the same day. Everything below is uncommitted, like the GM
work it repairs; `REQUIREMENT_LEDGER.md` section **P11V** has the row-level
record and `ARCHITECTURE.md` section 56 the design.

**Repaired** (each with regression tests): D1 the streamed-input door defined
after the `__main__` guard (NameError when the server runs as a script); D2
clip boundaries read out of the digits in a file path, and a backwards range
surfacing as a raw `ClippingError`; D3 read-only asks through a GM capability
logged as consequential actions; D4 a Half Brain refusal calling an unrelated
remembered fact "a relevant passage in your own material", and "nothing
matches" logged as an ERROR with a traceback; D5 a verified local model
reported HALF BRAIN on the turn it answered and gated out of the capability
matrix; D6 capture days reckoned by the host clock, not `MANAGER_TIMEZONE`;
**D7 the served page had no authentication** - it now has an access gate
(owner access code -> HttpOnly SameSite=Strict session, CSRF token, Origin
and Host checks, JSON-only bodies, scoped device tokens); D8 tests that wrote
into the owner's tree, a write guard that covered only `data/` and five
methods, an incomplete key scrub, 32 tests failing (not skipping) without the
owner's gitignored files, and one clock-resolution flake.

**Connected:** the GM mechanisms' Control Center verbs (observe, conditions,
spatial, projects, deploy, supervise, anchors, input, capture, sensitivity,
groups, views, analyze, listen, perceive, events, observations, access) were
refused by the served page's console - now reachable there, writes behind the
same confirmation token; project artifacts now open from the page at
`/project/<id>/`.

**Verified on 2026-12-14** (isolated copies; production `data/` untouched):
- Full suite on a copy *without* the owner's local files: **8943 passed,
  41 skipped, 0 failed** (8984 collected; 8 chunks, the 3 chunks with a
  failure re-run after the fix). The asset-dependent files *with* the
  owner's voice, hearing and profile files present: 292 passed, 2 skipped
  (the local LLM was not copied). The git-state tests against the real
  repository: 20 passed, the repository status and `.git/index` unchanged.
- Runtime, real `scripts/serve_ui.py` process + real local HTTP device + real
  headless Edge: 64 of 65 checks passed; the one failure was the check's own
  wrong assumption (the page has no `<html>` tag by design; status 200 and
  `X-Frame-Options: DENY` were correct). Sign-in, CSRF, Origin/Host/Content-
  Type refusals, device-token scopes, the confirmation gate refusing every
  foreign "yes" and accepting the owner's, GM verbs from the page console,
  upload, honest 409s for speech and translation with no engine.
- Runtime, CLI: Half Brain (remember/recall across processes, delegation,
  clock, GM views, project create, deploy-and-verify); LOCAL MODEL (real
  qwen2.5-1.5b): the trail reports LOCAL MODEL on the turn the model answers,
  and the model-dependent capability rows read READY afterwards.

**Corrections to the 2026-10-03 record below (kept as written):**
- "All fifteen ... runtime verified": for GM-02, GM-03, GM-09, GM-13 and
  GM-15 the only evidence cited is their test files - integration tests
  through the production composition, not a run at a door. Those are
  INTEGRATED (integration-tested). The door-level runs recorded for GM-05/06/
  07/10/12/14 on 2026-10-03 left no artifacts in the repository; they are
  RECORDED and were not re-run. Re-verified at a door today: GM-07 (create),
  GM-08 (deploy + read-back verify), GM-10 (read-only ask; `POST /input` with a
  device token), and every GM verb's listing from the page console.
- "8929 passed, 3 skipped, 1 failed" held only on the owner's machine: on a
  clean copy the same tree gave 49 failures (32 missing gitignored files, 7
  needing the real `.git`, 10 from D2's path-digit defect).
- "Full Brain was exercised with the local 1.5B model": the code reports a
  local model as **LOCAL MODEL**, a distinct mode. **No FULL BRAIN (vendor
  model) has ever been verified** - no funded key.
- "Production data/ byte-identical (75 files)": 90 files today, with
  `data/.gitkeep` and `data/credentials.json` changed 2026-10-29 17:14 and a
  pytest run in the real tree on 2026-12-11 (14:49-15:11) - neither recorded
  anywhere. That run is also when the room-polish tests rewrote
  `ui/index.html` in place (they mutate a copy now).

**Found, not repaired (recorded for the owner):** N1 - with the local model,
the objective loop's second step can replace a correct first answer with the
roster report ("explain why the sky is blue" -> the self-description), seen in
4 of 4 runs on the repaired tree and 2 of 3 on the reconstructed pre-repair
tree (its third run answered correctly) - so not caused by this repair;
sampling is temperature 0.3, unseeded. N2 - "what can you do?" lists `IDENTITY.md` vocabulary, not the 69
capabilities. N3 - Half Brain has no deterministic arithmetic. N4 - a condition
naming nothing observed gets a generic refusal, not "nothing called X is
watched". N5 - communication (messaging/calls) has only a `null` backend.

## Where it comes from

Phase 11 closure (REQUIREMENT_LEDGER.md section P11R, ARCHITECTURE.md §54.5–54.6)
recorded fifteen general mechanisms (GM-01..GM-15) and two contract
deficiencies (D-1, D-2). The owner approved their build order on 2026-09-30:

1. D-1 + GM-01 → 2. D-2 + GM-02 → 3. GM-04 → 4. GM-13 → 5. GM-03/15 →
6. GM-06/09 → 7. GM-05/12 → 8. GM-07/14 → 9. GM-08 → 10. GM-10/11

Steps 1–6 were built on 2026-09-30 and preserved here at `84eaa0f` on
2026-10-02 (steps 1–6 wired, GM-05/GM-12 code only, six guard failures).
The rest of the sequence was built on 2026-10-02/03, on top of that commit.

## Recorded state (2026-10-03) - as written then; see the 2026-12-14 corrections above

All fifteen are implemented, integrated and runtime verified; none is
production verified. The authoritative table, with each mechanism's owning
boundary, doors, persistence, governance, Half Brain status and runtime
evidence, is REQUIREMENT_LEDGER.md section P11R, "GM build state".

| Step | Mechanism | Code (owning boundary) | Tests |
|---|---|---|---|
| 1 | D-1 + GM-01 observation history | `src/services/observations/`, `src/agents/tools/observation.py`, `src/providers/connection.py` | `test_gm01_observation_history.py` |
| 2 | D-2 + GM-02 conditions → events | `src/services/automation/`, `src/manager/proactive_conditions.py` | `test_gm02_conditions.py` |
| 3 | GM-04 streaming/binary transport | `src/providers/stream_readers.py`, `declared_connection.py` | `test_gm04_streams.py` |
| 4 | GM-13 sensitivity class | `src/core/sensitivity.py`, `src/services/memory/sensitivity.py` | `test_gm13_sensitivity.py` |
| 5 | GM-03 structured perception | `src/providers/perception/`, `src/services/perception/` | `test_gm03_perception.py` |
| 5 | GM-15 cross-connection groups | `src/services/connections/groups.py` | `test_gm15_groups.py` |
| 6 | GM-06 live data-bound views | `src/services/views/`, `ui/live_view.js`, `ui/live.html` | `test_gm06_live_views.py` |
| 6 | GM-09 series techniques | `src/services/observations/techniques.py` | `test_gm09_series_techniques.py` |
| 7 | GM-05 spatial model + reconstruction | `src/services/spatial/`, `src/agents/tools/spatial.py`, `model3d.surface_glb` | `test_gm05_spatial.py` |
| 7 | GM-12 consented capture pipeline | `src/services/capture/`, `src/agents/tools/capture.py` | `test_gm12_capture.py` |
| 8 | GM-07 multi-file project artifacts | `src/services/artifacts/projects.py`, `src/agents/tools/project.py`, `ArtifactRuntimeProvider.run_project` | `test_gm07_projects.py` |
| 8 | GM-14 speaker separation | `src/providers/speakers/`, `src/agents/tools/speakers.py`, `src/services/speaker_names.py` | `test_gm14_speakers.py` |
| 9 | GM-08 authorised deployment | `src/services/deployment/`, `src/agents/tools/deployment.py` | `test_gm08_deployment.py` |
| 10 | GM-10 spatial interaction | `src/services/interaction/`, `src/agents/tools/spatial_interaction.py`, `POST /input` | `test_gm10_spatial_interaction.py` |
| 10 | GM-11 supervised device tasks | `src/services/supervision/`, `src/agents/tools/supervision.py` | `test_gm11_supervision.py` |

Shared seams added or extended (general, never per example): one observation
door (`EcosystemState.observe`); the open tick-step and frame-consumer
registries; a fourth shape on the one confirmation gate
(`PendingConfirmation.mechanism` + `payload`, runners registered by each
mechanism); `ConditionEngine.publish` for events other mechanisms raise;
`BrainDecision.text` (a model's composed text kept verbatim).

## Verification (2026-10-03)

- Full suite on this tree, all 280 files in 8 foreground chunks:
  **8929 passed, 3 skipped, 1 failed**. The failure is
  `test_repository_recovery.py::...::test_the_real_repository_is_on_main`,
  which asserts the checked-out branch is `main`; on this branch it fails by
  construction. The six guard failures recorded on 2026-10-02 are repaired.
- Runtime, isolated (every owner-state path redirected; production `data/`
  byte-identical before and after, 75 files): the served HTTP door with real
  Edge (live view page, project modules, anchors, `POST /input` through the
  gate); the real CLI process door from a sandbox copy (zone, capture
  consent, project built and tested, deployed and verified); GM-12 + GM-14 with
  the real local Whisper model and the voiceprint backend on real synthesized
  speech; Full Brain with the real local model (spatial asks routed and
  answered; a multi-file project written, run, corrected from its real error).

## Not claimed

No GM is production verified: no physical device, camera, microphone, AR
headset, robot or public host has been driven. GM-08 published to a local
folder and a local HTTP host. GM-14 was proven on synthesized voices, not
recorded human speech. Full Brain was exercised with the local 1.5B model
only (no vendor model is funded).
