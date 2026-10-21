"""Glicko-2 rating system — hand-rolled implementation.

Based on Mark Glickman's paper: http://www.glicko.net/glicko/glicko2.pdf

Hand-rolled instead of using the unmaintained PyPI `glicko2` package,
so we control the code and can later add margin-of-victory weighting.

Constants use Glickman's recommended defaults. The algorithm operates
on the Glicko-2 scale internally (mu/phi) and converts to/from the
Glicko-1 scale (rating/rd) at the boundaries.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# --- Constants (Glickman's recommended defaults) ---
# Scale factor to convert between Glicko-1 and Glicko-2 scales
GLICKO2_SCALE = 173.7178

# System volatility constraint (tau). Controls how much volatility can
# change between rating periods. Glickman recommends 0.3–1.2; 0.5 is
# a reasonable starting point for team-level ratings.
TAU = 0.5

# Convergence tolerance for the volatility iteration
EPSILON = 1e-6

# Default starting values (Glicko-1 scale)
DEFAULT_RATING = 1500.0
DEFAULT_RD = 350.0
DEFAULT_VOL = 0.06


@dataclass
class GlickoRating:
    """A team's current Glicko-2 rating state."""

    rating: float = DEFAULT_RATING
    rd: float = DEFAULT_RD
    vol: float = DEFAULT_VOL

    @property
    def mu(self) -> float:
        """Rating on the Glicko-2 internal scale."""
        return (self.rating - 1500.0) / GLICKO2_SCALE

    @property
    def phi(self) -> float:
        """RD on the Glicko-2 internal scale."""
        return self.rd / GLICKO2_SCALE


def _g(phi: float) -> float:
    """Reduce impact of games against opponents with high RD."""
    return 1.0 / math.sqrt(1.0 + 3.0 * phi**2 / math.pi**2)


def _E(mu: float, mu_j: float, phi_j: float) -> float:
    """Expected outcome (probability of winning) against opponent j."""
    return 1.0 / (1.0 + math.exp(-_g(phi_j) * (mu - mu_j)))


def _compute_variance(mu: float, opponents: list[tuple[float, float]]) -> float:
    """Estimated variance of the team's rating based on game outcomes.

    Args:
        mu: Team's current mu (Glicko-2 scale).
        opponents: List of (mu_j, phi_j) for each opponent.

    Returns:
        The inverse of the sum of the variance contributions.
    """
    total = 0.0
    for mu_j, phi_j in opponents:
        g_j = _g(phi_j)
        e_j = _E(mu, mu_j, phi_j)
        total += g_j**2 * e_j * (1.0 - e_j)
    return 1.0 / total if total > 0 else float("inf")


def _compute_delta(
    mu: float,
    opponents: list[tuple[float, float]],
    scores: list[float],
    v: float,
) -> float:
    """Compute the quantity delta — the estimated improvement in rating.

    Args:
        mu: Team's current mu.
        opponents: List of (mu_j, phi_j).
        scores: Actual game outcomes (1.0 = win, 0.0 = loss).
        v: Estimated variance from ``_compute_variance``.

    Returns:
        Delta value.
    """
    total = 0.0
    for (mu_j, phi_j), s_j in zip(opponents, scores, strict=True):
        total += _g(phi_j) * (s_j - _E(mu, mu_j, phi_j))
    return v * total


def _new_volatility(
    phi: float, v: float, delta: float, sigma: float
) -> float:
    """Compute new volatility using the Illinois algorithm (Glickman §5.4).

    This is an iterative root-finding procedure on the volatility function f.
    """
    a = math.log(sigma**2)
    phi2 = phi**2
    tau2 = TAU**2

    def f(x: float) -> float:
        ex = math.exp(x)
        d2 = delta**2
        denom = 2.0 * (phi2 + v + ex) ** 2
        return (ex * (d2 - phi2 - v - ex)) / denom - (x - a) / tau2

    # Set initial bounds for the iteration
    A = a
    if delta**2 > phi2 + v:
        B = math.log(delta**2 - phi2 - v)
    else:
        k = 1
        while f(a - k * TAU) < 0:
            k += 1
        B = a - k * TAU

    # Illinois algorithm iteration
    f_A = f(A)
    f_B = f(B)

    while abs(B - A) > EPSILON:
        C = A + (A - B) * f_A / (f_B - f_A)
        f_C = f(C)

        if f_C * f_B <= 0:
            A = B
            f_A = f_B
        else:
            f_A /= 2.0

        B = C
        f_B = f_C

    return math.exp(A / 2.0)


# Each game is treated as its own Glicko-2 rating period (not batched multi-game periods) as an intentional simplification.
def update_rating(
    player: GlickoRating,
    opponents: list[GlickoRating],
    scores: list[float],
) -> GlickoRating:
    """Update a team's rating after one or more games in a rating period.

    Args:
        player: The team's current rating state.
        opponents: Rating states of each opponent faced.
        scores: Outcome of each game (1.0 = win, 0.0 = loss, 0.5 = draw).

    Returns:
        A new ``GlickoRating`` with updated rating, RD, and volatility.
    """
    if not opponents:
        # No games played: RD increases (confidence decays)
        new_phi = math.sqrt(player.phi**2 + player.vol**2)
        return GlickoRating(
            rating=player.rating,
            rd=new_phi * GLICKO2_SCALE,
            vol=player.vol,
        )

    mu = player.mu
    phi = player.phi
    opp_pairs = [(o.mu, o.phi) for o in opponents]

    # Step 3: Compute variance
    v = _compute_variance(mu, opp_pairs)

    # Step 4: Compute delta
    delta = _compute_delta(mu, opp_pairs, scores, v)

    # Step 5: New volatility
    new_sigma = _new_volatility(phi, v, delta, player.vol)

    # Step 6: Update phi to pre-rating-update value
    phi_star = math.sqrt(phi**2 + new_sigma**2)

    # Step 7: Update rating and RD
    new_phi = 1.0 / math.sqrt(1.0 / phi_star**2 + 1.0 / v)
    new_mu = mu + new_phi**2 * sum(
        _g(phi_j) * (s_j - _E(mu, mu_j, phi_j))
        for (mu_j, phi_j), s_j in zip(opp_pairs, scores, strict=True)
    )

    return GlickoRating(
        rating=new_mu * GLICKO2_SCALE + 1500.0,
        rd=new_phi * GLICKO2_SCALE,
        vol=new_sigma,
    )
