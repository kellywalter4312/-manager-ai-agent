"""Regression tests for the Phase 13 readiness repairs (2026-12-15, ledger P13R).

Each defect was found by driving the real served page in Half Brain:
a pending confirmation trapped every other request in open conversation; an
apostrophe's "s" counted as a shared word, so an unrelated stored fact was
quoted as the answer; the agent could not say which cognition it runs on;
"who are your agents?" and "what did we talk about earlier?" were refused;
a memory request naming a specialist's domain was treated as domain work;
"what do you remember?" with no subject found nothing in a store that held
notes."""

from __future__ import annotations

import pytest

from tests.gm_support import System


# =============================================================================
# A pending confirmation or clarification claims only the remark that answers it
# =============================================================================

class TestPendingStateDoesNotTrapOtherRequests:
    def test_unrelated_requests_reach_their_own_capability_while_a_send_waits(self, tmp_path):
        system = System(tmp_path)
        asked = system.say("send an email to bob@example.com saying hi")
        assert asked.capability == "communication" and "(yes/no)" in asked.outcome
        sum_ = system.say("what is 2 plus 2?")
        assert sum_.capability == "arithmetic" and sum_.outcome == "2 + 2 = 4"
        translated = system.say("translate good morning into Spanish")
        assert translated.capability == "translate"
        sessions = system.manager.own_skills._activity_sessions
        assert sessions.pending_confirmation("Alfred") is not None        # still waiting, never lost

    def test_a_clear_answer_still_resolves_it_after_a_detour(self, tmp_path):
        system = System(tmp_path)
        system.say("send an email to bob@example.com saying hi")
        system.say("what is 2 plus 2?")
        declined = system.say("no")
        assert declined.capability == "communication" and "won't send" in declined.outcome
        assert system.manager.own_skills._activity_sessions.pending_confirmation("Alfred") is None

    @pytest.mark.parametrize("text, answers", [
        ("yes", True), ("yes go ahead", True), ("no, cancel that", True), ("please do", True),
        ("are you sure?", False), ("what is 2 plus 2?", False), ("translate good morning into Spanish", False),
        ("yesterday was long", False), ("", False),
    ])
    def test_what_counts_as_an_answer_is_the_resolver_own_test(self, text, answers):
        from src.manager.guided_interaction import answers_confirmation

        assert answers_confirmation(text) is answers

    def test_a_clarification_takes_only_a_candidate(self, tmp_path):
        from src.core.contracts import Task
        from src.manager.activity_session import PendingClarification

        system = System(tmp_path)
        skills = system.manager.own_skills
        skills._activity_sessions.raise_clarification(
            "Alfred", PendingClarification(question="Tuesday or Wednesday?", candidates=("Tuesday", "Wednesday")))
        assert skills._answers_what_is_in_progress(Task(description="Tuesday")) is True
        assert skills._answers_what_is_in_progress(Task(description="what is 2 plus 2?")) is False


# =============================================================================
# What an apostrophe leaves behind is never a shared word
# =============================================================================

class TestContractionFragmentsAreNotEvidence:
    def test_the_fragments_are_stopwords(self):
        from src.core.contracts import STOPWORDS

        assert {"s", "t", "d", "ll", "m", "re", "ve", "don", "isn"} <= STOPWORDS

    def test_an_unrelated_stored_fact_is_not_quoted_as_the_answer(self, tmp_path):
        system = System(tmp_path)
        system.say("remember that my sister's name is Ada and she lives in Lisbon")
        weather = system.say("what's the weather in London?")
        assert "Lisbon" not in weather.outcome and "word for word" not in weather.outcome
        where = system.say("where does my sister live?")
        assert "Lisbon" in where.outcome                                   # a real match still is


# =============================================================================
# The agent says which cognition it is running on
# =============================================================================

class TestOperatingMode:
    @pytest.mark.parametrize("asked", [
        "what mode are you running in?", "what mode are you in?", "are you using a language model right now?",
        "which model are you using?", "are you in half brain?", "do you have a language model?",
    ])
    def test_answered_from_the_live_assessment(self, tmp_path, asked):
        turn = System(tmp_path).say(asked)
        assert turn.capability == "about_self" and turn.succeeded
        assert turn.outcome.startswith("I'm running in HALF BRAIN - no model is configured")

    @pytest.mark.parametrize("asked", [
        "are you using the model I uploaded?", "what mode should I put my camera in?", "who are you?",
    ])
    def test_other_questions_are_not_this_one(self, asked):
        from src.manager.capabilities import operating_mode_question

        assert not operating_mode_question(asked)


# =============================================================================
# Conversation: the team, and what was said
# =============================================================================

class TestTeamAndConversation:
    def test_who_are_your_agents(self, tmp_path):
        turn = System(tmp_path).say("who are your agents?")
        assert turn.capability == "roster_report" and "Arthur" in turn.outcome

    def test_what_did_we_talk_about_is_quoted_back_in_half_brain(self, tmp_path):
        system = System(tmp_path)
        system.say("what is 17 times 23?")
        recap = system.say("what did we talk about earlier?")
        assert recap.capability == "open_conversation" and recap.succeeded
        assert "word for word" in recap.outcome and "17 times 23" in recap.outcome
        assert "what did we talk about earlier?" not in recap.outcome      # not the question itself

    def test_with_nothing_said_before_it_stays_honest(self, tmp_path):
        recap = System(tmp_path).say("what did we talk about earlier?")
        assert not recap.succeeded and "word for word" not in recap.outcome


# =============================================================================
# Memory: a specialist's memory gate, and recall with no subject
# =============================================================================

class TestMemoryRequests:
    def test_a_memory_request_naming_the_domain_is_remembered_not_fetched(self, tmp_path):
        system = System(tmp_path)
        noted = system.say("Arthur, remember that I prefer short emails")
        assert noted.handled_by == "Arthur" and "remembered" in noted.outcome
        assert "message(s) in the inbox" not in noted.outcome
        inbox = system.say("Arthur, check my email")
        assert "message(s) in the inbox" in inbox.outcome                  # domain work is unchanged

    @pytest.mark.parametrize("text, memory", [
        ("remember that I prefer short emails", True), ("forget that I prefer short emails", True),
        ("what do you remember about me?", True), ("check my email", False),
        ("why do phishing emails use urgent language?", False),
    ])
    def test_the_shared_grammar(self, text, memory):
        from src.services.conversation_floor import asks_about_memory

        assert asks_about_memory(text) is memory

    def test_what_do_you_remember_with_no_subject_lists_what_is_remembered(self, tmp_path):
        system = System(tmp_path)
        assert "anything remembered" in system.say("what do you remember?").outcome   # empty: honest
        system.say("remember that I prefer short emails")
        listed = system.say("what do you remember?")
        assert listed.capability == "recall_memory" and "short emails" in listed.outcome
        assert "anything remembered" in system.say("what do you remember about the boiler?").outcome
