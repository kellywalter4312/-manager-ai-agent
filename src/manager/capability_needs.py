"""What each registered capability needs to work, and whether it has it now.

P11W-N2 (2026-12-14): "what can you do?" answered with the words in
``IDENTITY.md`` - vocabulary, not capabilities - while 69 capabilities were
registered and most of them were never mentioned. A person could not learn
from Alfred what Alfred can do, what he could do with something more
installed, or what only he may do.

This module is the one declared answer to "what does this capability need?":
the tools its handler invokes, whether it needs model reasoning (or is only
deeper with it), and whether it needs an engine other than the model (an
offline translator, a vision model, a hearing engine, a messaging backend, a
declared connection, ...). ``availability`` reads those needs against the live
system - the tools actually granted, the brain mode actually verified, the
engines actually configured, the capabilities the owner actually enabled - so
the answer is a fact about this installation now, never a list of hopes.

Declared, not inferred: ``tests/test_phase_11_closure_findings.py`` checks
every registered capability has an entry, and that every tool a handler names
in its own code is declared here - so a new capability cannot join silently and
an entry cannot drift from its handler.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

# Model reasoning, for a capability:
#   ""          never used
#   "deepens"   works without one; a verified model makes it deeper
#   "required"  without verified model reasoning it can only say so
#   "or_engine" its engine (below) or verified model reasoning, either will do
MODEL_DEEPENS = "deepens"
MODEL_REQUIRED = "required"
MODEL_OR_ENGINE = "or_engine"

# The engines beyond the model a capability can need - each named for what it
# is, never for a vendor. What makes each one present is decided where the live
# system is known (src/composition.py's capability_engines).
ENGINE_WORDING = {
    "translation": "an offline translation engine (provider translation_provider use argos)",
    "vision": "a vision-capable model or the local vision model",
    "live_information": "a live-information source (provider live_info_provider use wikipedia)",
    "media": "a media backend for narration and images (provider media use local)",
    "transcription": "a hearing engine (provider video_understanding_provider use local_whisper)",
    "communication": "a messaging backend - none is implemented yet",
    "speakers": "a speaker-separation backend (provider speaker_separation_provider use voiceprint)",
    "connection": "a declared connection (services <name> declare ...)",
    "artifact_runtime": ("an engine that runs what is made - the browser runtime with an installed "
                         "Chromium-based browser (provider artifact_runtime use browser)"),
}


@dataclass(frozen=True)
class Needs:
    tools: "tuple[str, ...]" = ()
    model: str = ""
    engine: str = ""
    # What a model adds, or the part that works without one - said plainly.
    note: str = ""


# One entry per registered capability (70). Tools are the ones each handler
# invokes; the cross-check test reads them out of the handlers themselves.
CAPABILITY_NEEDS: "dict[str, Needs]" = {
    "about_self": Needs(),
    "arithmetic": Needs(),
    "calendar": Needs(),
    "cancel_recording": Needs(),
    "capture_policy": Needs(tools=("capture",)),
    "clip_video": Needs(tools=("media_production",), model=MODEL_DEEPENS,
                        note="explicit timestamps need nothing more; finding moments needs a model"),
    "coach": Needs(),
    "communication": Needs(tools=("communication_send",), engine="communication"),
    "complete_task": Needs(),
    "condition_watch": Needs(tools=("automation", "observation")),
    "connected_action": Needs(engine="connection"),
    "correct_memory": Needs(),
    "create_3d_model": Needs(tools=("model3d",)),
    "create_artifact": Needs(tools=("artifact_production",), model=MODEL_DEEPENS,
                             note="from your own structure without a model; composed with one"),
    "create_diagram": Needs(tools=("artifact_production",), model=MODEL_DEEPENS),
    "create_task": Needs(),
    "current_datetime": Needs(),
    "deployment": Needs(tools=("deployment",)),
    "discussion": Needs(model=MODEL_DEEPENS, note="specialists' own turns need their own model"),
    "ecosystem_events": Needs(tools=("automation",)),
    "entity_groups": Needs(tools=("groups",)),
    "forget": Needs(),
    "general_assistance": Needs(model=MODEL_REQUIRED,
                                note="research also needs a live-information source; code is saved, then run"),
    "generate_document": Needs(tools=("document_generation",), model=MODEL_REQUIRED),
    "image_analysis": Needs(engine="vision"),
    "image_authenticity": Needs(),
    "image_comparison": Needs(tools=("image_intelligence",)),
    "image_transform": Needs(tools=("image_intelligence",)),
    "knowledge": Needs(tools=("knowledge_lookup",), model=MODEL_DEEPENS,
                       note="quotes your own documents without a model; reasoning needs one"),
    "list_recordings": Needs(),
    "list_tasks": Needs(),
    "live_information": Needs(tools=("live_information",), model=MODEL_REQUIRED, engine="live_information"),
    "live_view": Needs(tools=("live_view",)),
    "media_production": Needs(tools=("media_production",), engine="media"),
    "milestone_recognition": Needs(),
    "observation_history": Needs(tools=("observation",)),
    "observation_watch": Needs(tools=("observation",)),
    "open_conversation": Needs(model=MODEL_REQUIRED, note="open-ended questions and explanations"),
    "participant_dismissal": Needs(),
    "participant_invitation": Needs(),
    "perceive_media": Needs(tools=("perception",)),
    "personal_context": Needs(model=MODEL_DEEPENS),
    "personal_guidance": Needs(model=MODEL_DEEPENS),
    "personal_recurring_events": Needs(),
    "project_artifact": Needs(tools=("project",), model=MODEL_DEEPENS,
                              note="from your files without a model; written by one"),
    "read_back": Needs(),
    "read_content": Needs(tools=("artifact_production",)),
    "recall_memory": Needs(),
    "record_this": Needs(),
    "reopen_task": Needs(),
    "revise_artifact": Needs(tools=("artifact_production",), model=MODEL_DEEPENS),
    "revise_diagram": Needs(tools=("artifact_production",), model=MODEL_DEEPENS),
    "roster_report": Needs(),
    "run_artifact": Needs(tools=("artifact_runtime",), engine="artifact_runtime"),
    "select_voice": Needs(model=MODEL_DEEPENS),
    "sensitivity_rules": Needs(tools=("sensitivity",)),
    "series_analysis": Needs(tools=("observation",)),
    "small_talk": Needs(),
    "spatial_interaction": Needs(tools=("spatial_interaction",)),
    "spatial_model": Needs(tools=("spatial",)),
    "speaker_separation": Needs(tools=("media_production", "speakers"), engine="speakers"),
    "start_recording": Needs(),
    "stop_recording": Needs(),
    "supervised_task": Needs(tools=("supervision",), engine="connection"),
    "temporal_derivation": Needs(),
    "transcribe_media": Needs(tools=("artifact_production", "media_production"), engine="transcription"),
    "translate": Needs(model=MODEL_OR_ENGINE, engine="translation"),
    "translate_media": Needs(tools=("translation_output",), model=MODEL_OR_ENGINE, engine="translation"),
    "update_task": Needs(),
    "workspace_navigation": Needs(tools=("workspace",)),
}


@dataclass(frozen=True)
class SystemFacts:
    """What the live system has, read at the moment of asking."""

    permits: Callable[[str], bool]
    mode: str = "HALF BRAIN"
    # Why the mode is what it is - the cognition assessment's own words
    # (src/manager/cognition.py), "" when no assessment was possible.
    mode_reason: str = ""
    has_model: bool = False
    enabled: "frozenset[str]" = frozenset()
    # None: engines unknown here (a Manager built by hand) - said, never guessed.
    engines: "Mapping[str, bool] | None" = None
    translation: bool = False
    local_vision: bool = False
    vision_model: bool = False


READY = "ready"
DEEPER = "deeper"
UNAVAILABLE = "unavailable"
UNKNOWN = "unknown"


def _engine_present(engine: str, facts: SystemFacts) -> "bool | None":
    if engine == "translation":
        return facts.translation
    if engine == "vision":
        return facts.local_vision or (facts.has_model and facts.vision_model)
    if facts.engines is None:
        return None
    return bool(facts.engines.get(engine, False))


def availability(name: str, facts: SystemFacts) -> "tuple[str, str]":
    """(state, why) for one capability, now. ``why`` is empty when ready."""
    needs = CAPABILITY_NEEDS.get(name, Needs())
    missing_tools = [tool for tool in needs.tools if not facts.permits(tool)]
    if missing_tools:
        return UNAVAILABLE, f"the {', '.join(missing_tools)} tool is not installed for me"
    if needs.model == MODEL_OR_ENGINE:
        if facts.has_model or _engine_present(needs.engine, facts):
            return READY, ""
        return UNAVAILABLE, f"needs {ENGINE_WORDING[needs.engine]} or model reasoning (currently {facts.mode})"
    if needs.engine:
        present = _engine_present(needs.engine, facts)
        if present is None:
            return UNKNOWN, f"needs {ENGINE_WORDING[needs.engine]} - not known from here"
        if not present:
            return UNAVAILABLE, f"needs {ENGINE_WORDING[needs.engine]}"
    if needs.model == MODEL_REQUIRED and not facts.has_model:
        return UNAVAILABLE, f"needs model reasoning (currently {facts.mode})"
    if needs.model == MODEL_DEEPENS and not facts.has_model:
        return DEEPER, needs.note or "deeper with model reasoning"
    return READY, ""


def _label(name: str) -> str:
    return name.replace("_", " ")


AUTHORITY_WORDING = {
    "every_agent": "every agent has",
    "grantable": "can be granted to a specialist",
    "manager": "only I hold",
}


def describe_what_i_can_do(registry: "Mapping[str, Any]", facts: SystemFacts) -> "list[str]":
    """The lines of an honest answer to "what can you do?": every registered
    capability, by whether it works now, with the condition it is missing and
    who may hold it."""
    enabled = [name for name in sorted(registry) if not facts.enabled or name in facts.enabled]
    disabled = [name for name in sorted(registry) if facts.enabled and name not in facts.enabled]
    by_state: "dict[str, list[tuple[str, str]]]" = {READY: [], DEEPER: [], UNAVAILABLE: [], UNKNOWN: []}
    for name in enabled:
        state, why = availability(name, facts)
        by_state[state].append((name, why))

    lines = [f"What I can do - {len(registry)} capabilities registered, {len(enabled)} enabled; brain: {facts.mode}"]
    if by_state[READY]:
        lines.append(f"  ready now ({len(by_state[READY])}): " + ", ".join(_label(n) for n, _ in by_state[READY]))
    if by_state[DEEPER]:
        lines.append(f"  ready, deeper with a model ({len(by_state[DEEPER])}):")
        lines += [f"    - {_label(n)}: {why}" for n, why in by_state[DEEPER]]
    if by_state[UNAVAILABLE]:
        lines.append(f"  not available right now ({len(by_state[UNAVAILABLE])}):")
        lines += [f"    - {_label(n)}: {why}" for n, why in by_state[UNAVAILABLE]]
    if by_state[UNKNOWN]:
        lines.append(f"  cannot tell from here ({len(by_state[UNKNOWN])}):")
        lines += [f"    - {_label(n)}: {why}" for n, why in by_state[UNKNOWN]]
    if disabled:
        lines.append(f"  switched off by you ({len(disabled)}): " + ", ".join(_label(n) for n in disabled)
                     + " - 'capabilities enable <name>' turns one back on")
    groups: "dict[str, list[str]]" = {}
    for name in sorted(registry):
        groups.setdefault(str(getattr(registry[name], "authority", "grantable")), []).append(name)
    lines.append("  who may hold them: " + "; ".join(
        f"{len(groups[key])} {AUTHORITY_WORDING.get(key, key)}" for key in ("every_agent", "grantable", "manager")
        if groups.get(key)))
    if groups.get("manager"):
        lines.append("    only I hold: " + ", ".join(_label(n) for n in groups["manager"]))
    lines.append("  The Control Center's 'capabilities' view shows readiness by area, and "
                 "'capabilities access <agent>' what a specialist holds.")
    return lines
