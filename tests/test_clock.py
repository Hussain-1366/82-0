"""Unit tests for nba_live.clock — ISO-8601 duration parser."""

from __future__ import annotations

import pytest

from nba_live.clock import parse_clock


class TestParseClock:
    """Tests for parse_clock()."""

    # --- Happy path ---

    def test_normal_mid_game(self):
        assert parse_clock("PT05M23.00S") == 323

    def test_full_quarter(self):
        assert parse_clock("PT12M00.00S") == 720

    def test_zero_clock(self):
        assert parse_clock("PT00M00.00S") == 0

    def test_one_second(self):
        assert parse_clock("PT00M01.00S") == 1

    def test_one_minute(self):
        assert parse_clock("PT01M00.00S") == 60

    def test_fractional_seconds_truncated(self):
        # Fractional part is dropped (int truncation)
        assert parse_clock("PT02M30.50S") == 150  # 150.5 → 150

    def test_fractional_seconds_zero(self):
        assert parse_clock("PT03M45.00S") == 225

    def test_overtime_period(self):
        # OT quarters can be 5 min = 300 s
        assert parse_clock("PT05M00.00S") == 300

    def test_case_insensitive(self):
        assert parse_clock("pt05m23.00s") == 323

    def test_leading_whitespace(self):
        assert parse_clock("  PT05M23.00S  ") == 323

    # --- None / empty inputs ---

    def test_none_input(self):
        assert parse_clock(None) is None

    def test_empty_string(self):
        assert parse_clock("") is None

    def test_whitespace_only(self):
        assert parse_clock("   ") is None

    # --- Malformed inputs ---

    def test_missing_pt_prefix(self):
        assert parse_clock("05M23.00S") is None

    def test_missing_seconds(self):
        assert parse_clock("PT05M") is None

    def test_plain_number(self):
        assert parse_clock("323") is None

    def test_iso_date(self):
        assert parse_clock("2026-10-22T00:00:00Z") is None

    # --- Edge cases from the plan (§8.6) ---

    def test_edge_all_zeros(self):
        assert parse_clock("PT00M00.00S") == 0

    def test_edge_large_minutes_overtime(self):
        # Hypothetical: 10 min OT remaining
        assert parse_clock("PT10M00.00S") == 600
