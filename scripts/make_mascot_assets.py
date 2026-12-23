"""Generate the original Tomato mascot illustration set as deterministic SVG art.

Every illustration is code-authored (no third-party art, no image generation service),
shares identical anatomy — round red body, green crown, large eyes, blush, tiny limbs,
oversized sneakers — and is committed to the repository as a versioned asset.

Run:  python scripts/make_mascot_assets.py
Out:  apps/admin/src/assets/mascots/<name>.svg
"""
from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "apps" / "admin" / "src" / "assets" / "mascots"

TOMATO = "#FF4438"
TOMATO_DARK = "#E93228"
TOMATO_LIGHT = "#FF7A6E"
LEAF = "#74C947"
LEAF_DARK = "#328A42"
INK = "#171717"
WHITE = "#FFFFFF"


def _defs(prefix: str) -> str:
    return f"""
  <defs>
    <radialGradient id="{prefix}-body" cx="36%" cy="28%" r="78%">
      <stop offset="0%" stop-color="{TOMATO_LIGHT}"/>
      <stop offset="55%" stop-color="{TOMATO}"/>
      <stop offset="100%" stop-color="{TOMATO_DARK}"/>
    </radialGradient>
    <linearGradient id="{prefix}-leaf" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#9BE06A"/>
      <stop offset="100%" stop-color="{LEAF_DARK}"/>
    </linearGradient>
    <radialGradient id="{prefix}-shine" cx="30%" cy="24%" r="42%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.65"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="{prefix}-shadow" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#0B2D42" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#0B2D42" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="{prefix}-cube" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#DFF3FF"/>
      <stop offset="100%" stop-color="#7FD3FF"/>
    </linearGradient>
  </defs>"""


def _crown(prefix: str) -> str:
    return f"""
  <g fill="url(#{prefix}-leaf)" stroke="{LEAF_DARK}" stroke-width="2" stroke-linejoin="round">
    <path d="M150 96 C132 58 150 36 176 52 C186 60 190 76 186 92 Z"/>
    <path d="M196 84 C200 44 226 34 236 56 C244 74 232 90 216 98 Z"/>
    <path d="M112 84 C104 52 126 34 146 50 C158 60 160 78 154 94 Z"/>
  </g>
  <path d="M186 96 C170 104 148 104 132 96" fill="none" stroke="{LEAF_DARK}" stroke-width="3" stroke-linecap="round" opacity="0.7"/>"""


def _face(prefix: str, expression: str = "happy") -> str:
    eyes = f"""
    <g>
      <ellipse cx="160" cy="150" rx="17" ry="19" fill="{WHITE}"/>
      <ellipse cx="232" cy="150" rx="17" ry="19" fill="{WHITE}"/>
      <circle cx="164" cy="153" r="8.5" fill="#101418"/>
      <circle cx="236" cy="153" r="8.5" fill="#101418"/>
      <circle cx="167" cy="149" r="3" fill="{WHITE}"/>
      <circle cx="239" cy="149" r="3" fill="{WHITE}"/>
    </g>"""
    if expression == "happy":
        mouth = f'<path d="M176 186 Q196 204 216 186" fill="none" stroke="{INK}" stroke-width="5.5" stroke-linecap="round"/>'
        brows = f'<path d="M146 124 Q160 116 176 122" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M216 122 Q232 116 246 124" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/>'
    elif expression == "concerned":
        mouth = f'<path d="M178 194 Q196 184 214 194" fill="none" stroke="{INK}" stroke-width="5.5" stroke-linecap="round"/>'
        brows = f'<path d="M146 120 Q164 112 178 126" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M214 126 Q228 112 246 120" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/>'
    elif expression == "celebrate":
        mouth = f'<path d="M170 184 Q196 212 222 184 Z" fill="#7A1B14"/><path d="M184 196 Q196 190 208 196" fill="#FF8A80"/>'
        brows = f'<path d="M146 118 Q160 108 178 118" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/><path d="M214 118 Q232 108 246 118" stroke="{INK}" stroke-width="4" fill="none" stroke-linecap="round"/>'
    else:
        mouth = f'<path d="M180 190 Q196 198 212 190" fill="none" stroke="{INK}" stroke-width="5" stroke-linecap="round"/>'
        brows = ""
    blush = f'<ellipse cx="136" cy="176" rx="13" ry="8" fill="{TOMATO_DARK}" opacity="0.32"/><ellipse cx="256" cy="176" rx="13" ry="8" fill="{TOMATO_DARK}" opacity="0.32"/>'
    return f"<g>{eyes}{brows}{blush}{mouth}</g>"


def _body(prefix: str) -> str:
    return f"""
  <ellipse cx="196" cy="392" rx="118" ry="20" fill="url(#{prefix}-shadow)"/>
  <path d="M196 92 C264 92 312 140 312 208 C312 284 264 336 196 336 C128 336 80 284 80 208 C80 140 128 92 196 92 Z"
        fill="url(#{prefix}-body)" stroke="{TOMATO_DARK}" stroke-width="2.5"/>
  <ellipse cx="150" cy="152" rx="52" ry="40" fill="url(#{prefix}-shine)"/>"""


def _legs() -> str:
    return f"""
  <g>
    <rect x="150" y="320" width="26" height="34" rx="13" fill="{TOMATO_DARK}"/>
    <rect x="216" y="320" width="26" height="34" rx="13" fill="{TOMATO_DARK}"/>
    <g>
      <path d="M138 348 h52 a10 10 0 0 1 10 10 v8 a8 8 0 0 1 -8 8 h-56 a8 8 0 0 1 -8 -8 v-6 a12 12 0 0 1 10 -12 z" fill="{WHITE}" stroke="#C9CED6" stroke-width="2"/>
      <path d="M148 356 h30" stroke="{TOMATO}" stroke-width="4" stroke-linecap="round"/>
    </g>
    <g>
      <path d="M204 348 h52 a10 10 0 0 1 10 10 v8 a8 8 0 0 1 -8 8 h-56 a8 8 0 0 1 -8 -8 v-6 a12 12 0 0 1 10 -12 z" fill="{WHITE}" stroke="#C9CED6" stroke-width="2"/>
      <path d="M214 356 h30" stroke="{TOMATO}" stroke-width="4" stroke-linecap="round"/>
    </g>
  </g>"""


def _arms(spec: str) -> str:
    """spec: idle | cube | up | hold-left | hold-right"""
    base_left = '<path d="M96 226 C64 236 54 262 66 278" stroke="{c}" stroke-width="20" stroke-linecap="round" fill="none"/>'
    base_right = '<path d="M296 226 C328 236 338 262 326 278" stroke="{c}" stroke-width="20" stroke-linecap="round" fill="none"/>'
    hands_left = '<circle cx="66" cy="282" r="15" fill="{c}"/>'
    hands_right = '<circle cx="326" cy="282" r="15" fill="{c}"/>'
    if spec == "up":
        base_left = '<path d="M96 220 C58 200 48 168 64 142" stroke="{c}" stroke-width="20" stroke-linecap="round" fill="none"/>'
        base_right = '<path d="M296 220 C334 200 344 168 328 142" stroke="{c}" stroke-width="20" stroke-linecap="round" fill="none"/>'
        hands_left = '<circle cx="64" cy="136" r="16" fill="{c}"/>'
        hands_right = '<circle cx="328" cy="136" r="16" fill="{c}"/>'
    out = f"<g>{base_left}{base_right}{hands_left}{hands_right}</g>"
    return out.replace("{c}", TOMATO_DARK)


def _cube(prefix: str, x: int = 196, y: int = 250, scale: float = 1.0) -> str:
    return f"""
  <g transform="translate({x} {y}) scale({scale})" class="cube">
    <rect x="-30" y="-26" width="60" height="56" rx="12" fill="url(#{prefix}-cube)" stroke="#FFFFFF" stroke-width="2" opacity="0.96"/>
    <circle cx="-10" cy="-6" r="5" fill="#2B7FB8"/>
    <circle cx="12" cy="-12" r="4" fill="#2B7FB8"/>
    <circle cx="8" cy="10" r="5" fill="#2B7FB8"/>
    <path d="M-6 -5 L9 -10 M-8 0 L5 9 M11 -8 L9 6" stroke="#2B7FB8" stroke-width="2" stroke-linecap="round" opacity="0.75"/>
  </g>"""


def _stars() -> str:
    return """
  <g fill="#FFD953">
    <path d="M84 76 l4 10 10 4 -10 4 -4 10 -4 -10 -10 -4 10 -4 z"/>
    <path d="M330 128 l3 8 8 3 -8 3 -3 8 -3 -8 -8 -3 8 -3 z"/>
    <path d="M300 66 l2.5 6 6 2.5 -6 2.5 -2.5 6 -2.5 -6 -6 -2.5 6 -2.5 z" opacity="0.9"/>
  </g>
  <g fill="#FFFFFF" opacity="0.55">
    <circle cx="60" cy="180" r="3.5"/><circle cx="340" cy="210" r="3"/><circle cx="250" cy="52" r="3"/>
  </g>"""


def svg(name: str, body_parts: str, *, backdrop: str = "", width: int = 392, height: int = 404) -> str:
    prefix = name.replace("_", "-")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">
{_defs(prefix)}
{backdrop}
{body_parts}
</svg>
"""


def mascot(name: str, *, expression: str = "happy", arms: str = "idle", cube: bool = True, backdrop: str = "", scale_cube: float = 1.0) -> str:
    prefix = name.replace("_", "-")
    parts = _body(prefix) + _legs() + _arms(arms) + _crown(prefix) + _face(prefix, expression) + _stars()
    if cube:
        parts += _cube(prefix, scale=scale_cube)
    return svg(name, parts, backdrop=backdrop)


def build() -> dict[str, str]:
    assets: dict[str, str] = {}
    assets["tomato-hero"] = mascot("tomato-hero", arms="up", cube=True, scale_cube=1.05)
    assets["tomato-gateway"] = mascot("tomato-gateway", arms="up")
    assets["tomato-routing"] = mascot("tomato-routing", arms="hold-right", cube=False)
    assets["tomato-budget"] = mascot("tomato-budget", arms="hold-left", cube=False)
    assets["tomato-cache"] = mascot("tomato-cache", arms="idle", cube=True, scale_cube=0.8)
    assets["tomato-security"] = mascot("tomato-security", arms="idle", cube=False)
    assets["tomato-eval"] = mascot("tomato-eval", arms="hold-right", cube=False)
    assets["tomato-prompt"] = mascot("tomato-prompt", arms="hold-left", cube=False)
    assets["tomato-refund"] = mascot("tomato-refund", arms="idle", cube=False)
    assets["tomato-success"] = mascot("tomato-success", expression="celebrate", arms="up", cube=False)
    assets["tomato-error"] = mascot("tomato-error", expression="concerned", arms="idle", cube=False)
    assets["tomato-empty"] = mascot("tomato-empty", expression="concerned", arms="idle", cube=False)
    assets["tomato-loading"] = mascot("tomato-loading", arms="idle", cube=True, scale_cube=0.9)
    return assets


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    assets = build()
    for name, content in assets.items():
        (OUT / f"{name}.svg").write_text(content, encoding="utf-8")
    manifest = "\n".join(sorted(assets))
    (OUT / "MANIFEST.txt").write_text(
        "Original code-authored Tomato mascot set.\nIdentity: round red body, green crown, "
        "large eyes, blush, tiny limbs, oversized sneakers.\nFiles:\n" + manifest + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(assets)} mascot SVGs to {OUT}")


if __name__ == "__main__":
    main()
