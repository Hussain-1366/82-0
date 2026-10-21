"""HTML report renderer for daily game predictions.

Pure rendering function — takes a list of game-prediction dicts and
produces a self-contained HTML string. No DB dependency.
"""

from __future__ import annotations

from typing import Any


def _prob_color(p: float) -> str:
    """Return an HSL color string for a win probability.

    50% → muted slate blue, extremes → saturated blue (home) / red (away).
    """
    # Distance from 50%: 0.0 at toss-up, 0.5 at extremes
    dist = abs(p - 0.5) * 2  # 0..1

    if p >= 0.5:
        # Home-favored: blue spectrum
        hue = 220
    else:
        # Away-favored: red spectrum
        hue = 0

    # Saturation: 15% at toss-up → 65% at extremes
    sat = 15 + dist * 50
    # Lightness: 55% at toss-up → 45% at extremes (darker = more confident)
    light = 55 - dist * 10

    return f"hsl({hue}, {sat:.0f}%, {light:.0f}%)"


def _contribution_bar(value: float, max_abs: float) -> str:
    """Render an inline SVG-like contribution bar."""
    if max_abs == 0:
        pct = 0
    else:
        pct = abs(value) / max_abs * 100

    color = "#4a7fc4" if value >= 0 else "#c45454"
    direction = "right" if value >= 0 else "left"

    if direction == "right":
        return (
            f'<div style="display:flex;align-items:center;gap:6px;">'
            f'<div style="width:50%;text-align:right;"></div>'
            f'<div style="width:50%;"><div style="height:10px;width:{pct:.1f}%;'
            f'background:{color};border-radius:2px;min-width:1px;"></div></div>'
            f'</div>'
        )
    else:
        return (
            f'<div style="display:flex;align-items:center;gap:6px;">'
            f'<div style="width:50%;display:flex;justify-content:flex-end;">'
            f'<div style="height:10px;width:{pct:.1f}%;'
            f'background:{color};border-radius:2px;min-width:1px;"></div></div>'
            f'<div style="width:50%;"></div>'
            f'</div>'
        )


def _render_card(game: dict[str, Any]) -> str:
    """Render one game card."""
    p_home = game["p_home_win"]
    p_away = 1.0 - p_home
    home = game["home_team"]
    away = game["away_team"]
    home_winner = p_home >= 0.5

    # Team name styling
    home_style = "font-weight:700;" if home_winner else "color:#666;"
    away_style = "color:#666;" if home_winner else "font-weight:700;"

    # Probability bar
    bar_color = _prob_color(p_home)
    bar_pct = p_home * 100

    # Feature contributions
    contribs = game.get("contributions", [])
    contribs_sorted = sorted(contribs, key=lambda c: abs(c["value"]), reverse=True)
    max_abs = max((abs(c["value"]) for c in contribs_sorted), default=1.0)

    contrib_rows = ""
    for c in contribs_sorted:
        sign = "+" if c["value"] >= 0 else ""
        contrib_rows += f"""
            <tr>
                <td style="font-family:'SF Mono','Cascadia Code','Consolas',monospace;
                    font-size:11px;color:#888;padding:2px 8px 2px 0;white-space:nowrap;">
                    {c['name']}
                </td>
                <td style="width:60%;">{_contribution_bar(c['value'], max_abs)}</td>
                <td style="font-family:'SF Mono','Cascadia Code','Consolas',monospace;
                    font-size:11px;color:#888;padding:2px 0 2px 8px;white-space:nowrap;">
                    {sign}{c['value']:.3f}
                </td>
            </tr>"""

    # Winner indicator dot
    home_dot = f'<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{bar_color};margin-right:6px;"></span>' if home_winner else ''
    away_dot = f'<span style="display:inline-block;width:7px;height:7px;border-radius:50%;background:{_prob_color(p_away)};margin-right:6px;"></span>' if not home_winner else ''

    return f"""
    <div style="background:#f8f9fa;border:1px solid #e2e5e9;border-radius:8px;
        padding:20px 24px;box-shadow:0 1px 3px rgba(0,0,0,0.08);">

        <!-- Team names -->
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
            <div style="font-size:15px;{away_style}">
                {away_dot}{away}
                <span style="font-family:'SF Mono','Cascadia Code','Consolas',monospace;
                    font-size:13px;margin-left:8px;color:#999;">{p_away*100:.1f}%</span>
            </div>
            <div style="font-size:12px;color:#bbb;text-transform:uppercase;letter-spacing:1px;">@</div>
            <div style="font-size:15px;text-align:right;{home_style}">
                <span style="font-family:'SF Mono','Cascadia Code','Consolas',monospace;
                    font-size:13px;margin-right:8px;color:#999;">{p_home*100:.1f}%</span>
                {home}{home_dot}
            </div>
        </div>

        <!-- Probability bar -->
        <div style="height:22px;background:#e9ecef;border-radius:4px;overflow:hidden;position:relative;">
            <div style="height:100%;width:{bar_pct:.1f}%;background:{bar_color};
                border-radius:4px;transition:width 0.3s;"></div>
        </div>

        <!-- Feature contributions (collapsed) -->
        <details style="margin-top:12px;">
            <summary style="font-size:11px;color:#aaa;cursor:pointer;user-select:none;">
                Feature contributions
            </summary>
            <table style="width:100%;border-collapse:collapse;margin-top:8px;">
                {contrib_rows}
            </table>
        </details>
    </div>"""


def render_predictions_html(
    date_str: str,
    games: list[dict[str, Any]],
) -> str:
    """Render a full prediction report as self-contained HTML.

    Args:
        date_str: The prediction date as "YYYY-MM-DD".
        games: List of dicts, each with keys:
            - home_team (str): Home team abbreviation
            - away_team (str): Away team abbreviation
            - p_home_win (float): Predicted probability of home win
            - contributions (list[dict]): Each with 'name' (str) and 'value' (float)

    Returns:
        Complete HTML string.
    """
    n_games = len(games)
    close_calls = sum(1 for g in games if 0.40 <= g["p_home_win"] <= 0.60)
    clear_faves = n_games - close_calls

    summary = f"{n_games} game{'s' if n_games != 1 else ''}"
    if n_games > 0:
        summary += f" — {close_calls} projected close, {clear_faves} clear favorite{'s' if clear_faves != 1 else ''}"

    cards = "\n".join(_render_card(g) for g in games)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>82-0 Predictions — {date_str}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
            background: #fff;
            color: #1a1a2e;
            line-height: 1.5;
            padding: 40px 20px;
        }}
        .container {{
            max-width: 720px;
            margin: 0 auto;
        }}
        .header {{
            margin-bottom: 32px;
            padding-bottom: 20px;
            border-bottom: 1px solid #e2e5e9;
        }}
        .header h1 {{
            font-size: 28px;
            font-weight: 700;
            color: #1a1a2e;
            margin-bottom: 4px;
        }}
        .header .subtitle {{
            font-size: 14px;
            color: #888;
        }}
        .cards {{
            display: flex;
            flex-direction: column;
            gap: 16px;
        }}
        details summary {{
            outline: none;
        }}
        details summary::-webkit-details-marker {{
            color: #ccc;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>{date_str}</h1>
            <div class="subtitle">{summary}</div>
        </div>
        <div class="cards">
            {cards}
        </div>
        <div style="margin-top:32px;padding-top:16px;border-top:1px solid #e2e5e9;
            font-size:11px;color:#bbb;text-align:center;">
            82-0 · Logistic Regression (Fold 5) · Features: Glicko-2 + EWMA Four Factors + Rest Days
        </div>
    </div>
</body>
</html>"""
