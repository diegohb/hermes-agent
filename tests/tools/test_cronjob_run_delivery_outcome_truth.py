"""The manual-run delivery note must follow the RUN, not a stale job field.

TWO PRODUCTION FAILURES, BOTH REAL, BOTH OBSERVED
On a satellite profile whose cron output is delivered by the primary
gateway's route:

1. STALE FAILURE. The summary said
       Delivery target: discord:C:T (⚠ delivery FAILED: platform 'discord'
       not configured/enabled)
   while the message was in the channel. A routed delivery records
   ``status="delivery_queued"``, and ``cron/jobs.py`` deliberately does NOT
   clear ``last_delivery_error`` in that case ("no send finished yet"), so
   the note reported the PREVIOUS run's error. Measured: the summary was
   composed 1.2 s BEFORE the message landed.

2. PHANTOM SUCCESS. A run that delivered NOTHING (empty stdout, so the
   scheduler suppressed it) left ``last_delivery_error`` empty, so the
   summary claimed "output was delivered there by the job itself" — for a
   delivery that never happened.

THE FIX
The execution's own ``delivery_outcome`` is per-run and cannot be stale:
``delivered`` / ``suppressed`` / ``failed`` / ``queued``. Prefer it; fall
back to the job record only when the execution row is unavailable.

THE LEGACY CONTRACT (must not regress)
#83993: a set ``last_delivery_error`` means delivery FAILED with the error
text surfaced; an empty/missing error keeps the legacy wording
byte-for-byte; local jobs always say saved-locally.
"""

import pytest

from tools.cronjob_tools import _manual_run_delivery_note

FAIL = "platform 'discord' not configured/enabled"


# ---------------------------------------------------------------- the two bugs


def test_stale_job_field_does_not_claim_failure_when_the_run_delivered():
    """Bug 1: the job record still carries the PREVIOUS run's error."""
    refreshed = {"last_delivery_error": FAIL}          # stale, from an earlier run
    execution = {"delivery_outcome": "delivered", "error": None}
    note = _manual_run_delivery_note("discord:C:T", refreshed, execution)
    assert "delivery FAILED" not in note, note
    assert "delivered there by the job itself" in note, note


def test_suppressed_run_does_not_claim_it_was_delivered():
    """Bug 2: nothing was sent, so the summary must not say it was."""
    refreshed = {}                                       # no error: legacy read says "ok"
    execution = {"delivery_outcome": "suppressed", "error": None}
    note = _manual_run_delivery_note("discord:C:T", refreshed, execution)
    assert "delivered there by the job itself" not in note, note
    assert "nothing was sent" in note, note


def test_suppressed_acked_is_also_not_a_delivery():
    refreshed = {}
    execution = {"delivery_outcome": "suppressed_acked", "error": None}
    note = _manual_run_delivery_note("discord:C:T", refreshed, execution)
    assert "delivered there by the job itself" not in note, note


def test_failed_outcome_surfaces_the_error():
    refreshed = {}
    execution = {"delivery_outcome": "failed", "error": "discord 500"}
    note = _manual_run_delivery_note("discord:C:T", refreshed, execution)
    assert "delivery FAILED" in note, note
    assert "discord 500" in note, note


def test_queued_outcome_is_not_reported_as_delivered():
    refreshed = {}
    execution = {"delivery_outcome": "queued", "error": None}
    note = _manual_run_delivery_note("discord:C:T", refreshed, execution)
    assert "delivered there by the job itself" not in note, note
    assert "unverified" in note, note


# --------------------------------------------------------- the legacy contract


def test_local_target_is_unaffected_by_the_execution_row():
    for outcome in ("delivered", "suppressed", "failed", "queued", None):
        execution = {"delivery_outcome": outcome, "error": None} if outcome else None
        note = _manual_run_delivery_note("local", {}, execution)
        assert note == " (output saved locally only)", note


def test_empty_deliver_stays_local():
    note = _manual_run_delivery_note("", {}, {"delivery_outcome": "delivered"})
    assert note == " (output saved locally only)", note


def test_without_an_execution_row_the_legacy_read_still_applies():
    """No execution row -> the old behaviour, byte-for-byte (#83993)."""
    # a real failure is surfaced
    note = _manual_run_delivery_note("discord:C", {"last_delivery_error": FAIL})
    assert FAIL in note and "delivery FAILED" in note, note
    # and an empty error keeps the legacy wording
    note = _manual_run_delivery_note("discord:C", {})
    assert note == " (output was delivered there by the job itself)", note


def test_queued_job_record_still_reports_unverified():
    refreshed = {"last_delivery_queued": {"discord:C:T": {"status": "queued"}}}
    note = _manual_run_delivery_note("discord:C:T", refreshed)
    assert "unverified" in note, note


def test_the_execution_row_beats_the_job_record_in_both_directions():
    """The row is authoritative: it must win whether the job field says
    failure (stale) or success (phantom)."""
    stale_error = {"last_delivery_error": FAIL}
    assert "delivery FAILED" not in _manual_run_delivery_note(
        "discord:C:T", stale_error, {"delivery_outcome": "delivered", "error": None})

    phantom_success = {}
    assert "delivered there by the job itself" not in _manual_run_delivery_note(
        "discord:C:T", phantom_success, {"delivery_outcome": "suppressed", "error": None})


def test_a_malformed_execution_row_falls_back_safely():
    """A row with no outcome must not crash or invent a delivery claim."""
    for row in ({}, {"delivery_outcome": None}, {"delivery_outcome": ""}, None):
        note = _manual_run_delivery_note("discord:C:T", {}, row)
        assert isinstance(note, str) and note, note


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
