"""Render docs/media/persona-traits.svg from data/distributions/archetypes.yaml.

Each archetype draws its traits from Beta(alpha, beta). The chart shows, per trait, the mean (dot)
and the 10th–90th percentile range (bar) of that distribution, so you can see how differently two
patients with the same disease will behave.

Usage: python scripts/docs/persona_traits_chart.py
"""

from __future__ import annotations

import random
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "distributions" / "archetypes.yaml"
OUT = ROOT / "docs" / "media" / "persona-traits.svg"
TRAITS = [
    ("openness", "Openness", "volunteers information"),
    ("verbosity", "Verbosity", "how much they talk"),
    ("anxiety", "Anxiety", "how worried they are"),
]
SAMPLES = 200_000

W, H = 960, 370
LEFT, TOP, PANEL_W, GAP, ROW_H = 130, 92, 250, 25, 38


def percentile(sorted_values: list[float], q: float) -> float:
    return sorted_values[min(len(sorted_values) - 1, int(q * len(sorted_values)))]


def summarize(alpha: float, beta: float, rng: random.Random) -> tuple[float, float, float]:
    draws = sorted(rng.betavariate(alpha, beta) for _ in range(SAMPLES))
    return alpha / (alpha + beta), percentile(draws, 0.10), percentile(draws, 0.90)


def main() -> None:
    archetypes = yaml.safe_load(SOURCE.read_text(encoding="utf-8"))["archetypes"]
    rng = random.Random(7)
    names = list(archetypes)
    parts: list[str] = []
    add = parts.append

    add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" '
        'role="img" aria-labelledby="t d">')
    add('<title id="t">Persona traits by archetype</title>')
    add('<desc id="d">For each of seven patient archetypes, the mean and 10th to 90th percentile range of '
        'the Beta distribution each trait is sampled from.</desc>')
    add("""<style>
  .ink { fill: #1f2328; } .muted { fill: #59636e; } .grid { stroke: #d1d9e0; }
  .range { stroke: #1a8a6c; stroke-opacity: .28; } .dot { fill: #1a8a6c; stroke: #ffffff; }
  @media (prefers-color-scheme: dark) {
    .ink { fill: #f0f6fc; } .muted { fill: #9198a1; } .grid { stroke: #3d444d; }
    .range { stroke: #3aa98a; stroke-opacity: .35; } .dot { fill: #3aa98a; stroke: #0d1117; }
  }
</style>""")
    add('<text class="ink" x="0" y="24" font-size="18" font-weight="600">'
        'Same disease, different person: how each archetype is sampled</text>')
    add('<text class="muted" x="0" y="46" font-size="13">Dot = mean · bar = 10th–90th percentile of the '
        'Beta(α, β) each trait is drawn from (data/distributions/archetypes.yaml)</text>')

    for p, (key, label, hint) in enumerate(TRAITS):
        x0 = LEFT + p * (PANEL_W + GAP)
        add(f'<text class="ink" x="{x0}" y="{TOP - 18}" font-size="14" font-weight="600">{label}'
            f'<tspan class="muted" font-weight="400" font-size="12"> · {hint}</tspan></text>')
        bottom = TOP + len(names) * ROW_H - 8
        for tick in (0, 0.5, 1):
            x = x0 + tick * PANEL_W
            add(f'<line class="grid" x1="{x:.1f}" y1="{TOP - 6}" x2="{x:.1f}" y2="{bottom}" stroke-width="1"/>')
            add(f'<text class="muted" x="{x:.1f}" y="{bottom + 16}" font-size="11" '
                f'text-anchor="middle">{tick:g}</text>')
        for r, name in enumerate(names):
            alpha, beta = archetypes[name]["traits"][key]
            mean, lo, hi = summarize(alpha, beta, rng)
            y = TOP + r * ROW_H + ROW_H / 2 - 4
            add(f'<line class="range" x1="{x0 + lo * PANEL_W:.1f}" y1="{y:.1f}" x2="{x0 + hi * PANEL_W:.1f}" '
                f'y2="{y:.1f}" stroke-width="8" stroke-linecap="round"><title>{name} · {label.lower()}: '
                f'10–90% {lo:.2f}–{hi:.2f}</title></line>')
            add(f'<circle class="dot" cx="{x0 + mean * PANEL_W:.1f}" cy="{y:.1f}" r="5.5" stroke-width="2">'
                f'<title>{name} · {label.lower()}: mean {mean:.2f}</title></circle>')
            if p == 0:
                add(f'<text class="ink" x="{LEFT - 16}" y="{y + 4.5:.1f}" font-size="13" '
                    f'text-anchor="end">{name}</text>')

    add("</svg>")
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
