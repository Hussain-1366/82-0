"""Tests for incremental feature state update and rest days (Task 1)."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from nba_live.jobs.pregame_predict import _compute_rest_days
from nba_live.jobs.update_state import update_feature_state
from scripts.export_feature_state import export_feature_state


def test_update_state_incremental_and_rest_days(tmp_path):
    test_state_path = str(tmp_path / "feature_state.json")
    test_archive_dir = "archive"  # Use existing archive with opening night games

    # 1. Export fresh base snapshot ending before opening night
    export_feature_state(output_path=test_state_path)

    with open(test_state_path, "r", encoding="utf-8") as f:
        initial_state = json.load(f)

    # Opening night teams
    opening_teams = ["BOS", "DET", "NYK", "PHI", "OKC", "SAS"]
    initial_ratings = {t: initial_state["teams"][t]["glicko_rating"] for t in opening_teams}

    # 2. Apply opening night finals from archive
    updated_state = update_feature_state(
        state_path=test_state_path,
        archive_dir=test_archive_dir,
    )

    # Verify ratings changed
    for t in opening_teams:
        new_rating = updated_state["teams"][t]["glicko_rating"]
        assert new_rating != initial_ratings[t], f"Rating for {t} did not change: {new_rating} == {initial_ratings[t]}"

    # Verify last_game_date is 2026-10-20 for those 6 teams
    for t in opening_teams:
        assert updated_state["teams"][t]["last_game_date"] == "2026-10-20"

    # Verify rest_days for 2026-10-21 is 0.0 (played yesterday, back-to-back)
    for t in opening_teams:
        rest = _compute_rest_days("2026-10-21", updated_state["teams"][t]["last_game_date"])
        assert rest == 0.0, f"Expected 0 rest days for {t}, got {rest}"

    # Verify team playing after 2 days gets 1 rest day
    rest_two_days = _compute_rest_days("2026-10-22", "2026-10-20")
    assert rest_two_days == 1.0

    # 3. Verify running update_state again is a complete no-op
    re_updated = update_feature_state(
        state_path=test_state_path,
        archive_dir=test_archive_dir,
    )
    assert re_updated["as_of_game_id"] == updated_state["as_of_game_id"]
    assert re_updated["applied_game_ids"] == updated_state["applied_game_ids"]
    assert re_updated["n_games_applied_this_season"] == 3
