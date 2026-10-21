"""Unit tests for the Glicko-2 rating implementation."""

import pytest

from src.ratings.glicko2 import (
    DEFAULT_RD,
    DEFAULT_RATING,
    DEFAULT_VOL,
    GlickoRating,
    update_rating,
)


def test_default_rating_values():
    """Default rating should match Glicko-2 standard starting values."""
    r = GlickoRating()
    assert r.rating == DEFAULT_RATING
    assert r.rd == DEFAULT_RD
    assert r.vol == DEFAULT_VOL


def test_winner_rating_increases():
    """After a win, the winner's rating should increase."""
    player = GlickoRating()
    opponent = GlickoRating()
    result = update_rating(player, [opponent], [1.0])
    assert result.rating > DEFAULT_RATING


def test_loser_rating_decreases():
    """After a loss, the loser's rating should decrease."""
    player = GlickoRating()
    opponent = GlickoRating()
    result = update_rating(player, [opponent], [0.0])
    assert result.rating < DEFAULT_RATING


def test_rd_decreases_after_game():
    """RD should decrease after a game (more confidence)."""
    player = GlickoRating()
    opponent = GlickoRating()
    result = update_rating(player, [opponent], [1.0])
    assert result.rd < DEFAULT_RD


def test_rd_increases_without_games():
    """RD should increase when no games are played (confidence decays)."""
    player = GlickoRating()
    result = update_rating(player, [], [])
    assert result.rd > DEFAULT_RD
    assert result.rating == DEFAULT_RATING  # rating unchanged


def test_ratings_are_symmetric():
    """Winner gains and loser loses by consistent amounts from equal start."""
    a = GlickoRating()
    b = GlickoRating()
    winner = update_rating(a, [b], [1.0])
    loser = update_rating(b, [a], [0.0])

    # From equal starting positions, the magnitude of change should be equal
    gain = winner.rating - DEFAULT_RATING
    loss = DEFAULT_RATING - loser.rating
    assert abs(gain - loss) < 0.01


def test_upset_moves_ratings_more():
    """A weaker team beating a stronger team should cause larger rating changes."""
    strong = GlickoRating(rating=1800.0, rd=50.0)
    weak = GlickoRating(rating=1200.0, rd=50.0)

    # Normal result: strong beats weak
    normal_winner = update_rating(strong, [weak], [1.0])
    normal_gain = normal_winner.rating - strong.rating

    # Upset: weak beats strong
    upset_winner = update_rating(weak, [strong], [1.0])
    upset_gain = upset_winner.rating - weak.rating

    assert upset_gain > normal_gain


def test_glickman_worked_example():
    """Verify rating calculation against Glickman's worked example paper."""
    player = GlickoRating(rating=1500.0, rd=200.0, vol=0.06)
    opponents = [
        GlickoRating(rating=1400.0, rd=30.0),
        GlickoRating(rating=1550.0, rd=100.0),
        GlickoRating(rating=1700.0, rd=300.0),
    ]
    scores = [1.0, 0.0, 0.0]

    result = update_rating(player, opponents, scores)

    assert result.rating == pytest.approx(1464.06, abs=0.01)
    assert result.rd == pytest.approx(151.52, abs=0.01)
    assert result.vol == pytest.approx(0.05999, abs=0.0001)
