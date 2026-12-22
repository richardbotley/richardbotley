"""Build the GitHub profile README images for github.com/richardbotley.

Every image is written twice into assets/: name-light.svg and name-dark.svg.
README.md picks one with <picture> so the profile follows the viewer's GitHub theme.

GitHub serves README images through <img>, which cannot load web fonts, so every
piece of text is converted to outlines from the fonts richardbotley.com uses
(Plus Jakarta Sans and JetBrains Mono). The images therefore look the same on
every machine.

Run from the repository root:
    pip install fonttools
    python tools/build_assets.py

Optional: set RB_FONT_DIR to a folder that holds the two font files below if they
are not installed system wide.
"""

from __future__ import annotations

import io
import os
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer
from xml.sax.saxutils import escape, quoteattr

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "assets"

W = 1200  # every image is 1200 wide, so they scale together at width="100%"

# Light palette from richardbotley.com (src tokens: canvas, surface, ink, mute,
# hairline, accent #0047ff, wash #eef3ff). Dark palette matched to GitHub dark mode.
THEMES = {
    "light": dict(
        bg="#ffffff", panel="#f8fafc", ink="#0a0a0a", soft="#334155", muted="#475569",
        rule="#e2e8f0", grid="#e6ebf2", accent="#0047ff", wash="#eef3ff", wash_border="#c9d7ff",
        card="#ffffff",
    ),
    "dark": dict(
        bg="#0d1117", panel="#0d1117", ink="#e6edf3", soft="#b1bac4", muted="#8b949e",
        rule="#30363d", grid="#1c232c", accent="#58a6ff", wash="#13203a", wash_border="#1f3a68",
        card="#161b22",
    ),
}

FONT_CANDIDATES = {
    "sans": [
        "PlusJakartaSans-VariableFont_wght.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Plus Jakarta Sans/PlusJakartaSans-VariableFont_wght.ttf",
    ],
    "mono": [
        "JetBrainsMono-VariableFont_wght.ttf",
        "/usr/share/fonts/truetype/sand-box/google/JetBrains Mono/JetBrainsMono-VariableFont_wght.ttf",
    ],
}


def find_font(kind: str) -> Path:
    roots = [Path(p) for p in [os.environ.get("RB_FONT_DIR", ""), REPO / "tools" / "fonts"] if p]
    for cand in FONT_CANDIDATES[kind]:
        p = Path(cand)
        if p.is_absolute() and p.exists():
            return p
        for r in roots:
            if (r / cand).exists():
                return r / cand
    raise SystemExit(f"Font for {kind} not found. Set RB_FONT_DIR.")


def num(v: float) -> str:
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


class Face:
    """A static instance of one variable font that turns text into SVG paths."""

    def __init__(self, file: Path, **axes: float):
        tt = TTFont(file)
        if axes and "fvar" in tt:
            tt = instancer.instantiateVariableFont(tt, axes)
            buf = io.BytesIO()
            tt.flavor = None
            tt.save(buf)
            buf.seek(0)
            tt = TTFont(buf)
        self.tt = tt
        self.gs = tt.getGlyphSet()
        self.cmap = tt.getBestCmap()
        self.upm = tt["head"].unitsPerEm
        self.hmtx = tt["hmtx"]
        self.kern = self._read_kerning()
        self.cap = getattr(tt["OS/2"], "sCapHeight", 0) or self.upm * 0.7

    def _read_kerning(self) -> dict:
        pairs: dict = {}
        if "GPOS" not in self.tt:
            return pairs
        gpos = self.tt["GPOS"].table
        lookups = set()
        for fr in gpos.FeatureList.FeatureRecord:
            if fr.FeatureTag == "kern":
                lookups.update(fr.Feature.LookupListIndex)
        for li in lookups:
            lookup = gpos.LookupList.Lookup[li]
            for st in lookup.SubTable:
                if lookup.LookupType == 9:
                    st = st.ExtSubTable
                if getattr(st, "LookupType", 2) != 2:
                    continue
                cov = st.Coverage.glyphs
                if st.Format == 1:
                    for first, pset in zip(cov, st.PairSet):
                        for rec in pset.PairValueRecord:
                            v = getattr(rec.Value1, "XAdvance", 0) if rec.Value1 else 0
                            if v:
                                pairs.setdefault((first, rec.SecondGlyph), v)
                elif st.Format == 2:
                    c1 = st.ClassDef1.classDefs
                    c2 = st.ClassDef2.classDefs
                    seconds: dict = {}
                    for g, c in c2.items():
                        seconds.setdefault(c, []).append(g)
                    for first in cov:
                        rec1 = st.Class1Record[c1.get(first, 0)]
                        for cls2, rec2 in enumerate(rec1.Class2Record):
                            v = getattr(rec2.Value1, "XAdvance", 0) if rec2.Value1 else 0
                            if not v or cls2 == 0:
                                continue
                            for second in seconds.get(cls2, []):
                                pairs.setdefault((first, second), v)
        return pairs

    def layout(self, s: str, size: float, track: float = 0.0):
        k = size / self.upm
        names = []
        for ch in s:
            g = self.cmap.get(ord(ch))
            if g is None:
                raise ValueError(f"{ch!r} is not in the font")
            names.append(g)
        xs, x = [], 0.0
        for i, g in enumerate(names):
            xs.append(x)
            x += self.hmtx[g][0] * k + track * size
            if i + 1 < len(names):
                x += self.kern.get((g, names[i + 1]), 0) * k
        return names, xs, x - (track * size if names else 0)

    def width(self, s: str, size: float, track: float = 0.0) -> float:
        return self.layout(s, size, track)[2]

    def cap_px(self, size: float) -> float:
        return self.cap * size / self.upm

    def glyph_path(self, g: str, size: float, x: float, y: float) -> str:
        k = size / self.upm
        pen = SVGPathPen(self.gs, ntos=num)
        self.gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x, y)))
        return pen.getCommands()

    def path(self, s: str, size: float, x: float, y: float, anchor: str = "start", track: float = 0.0) -> str:
        names, xs, width = self.layout(s, size, track)
        if anchor == "middle":
            x -= width / 2
        elif anchor == "end":
            x -= width
        return "".join(self.glyph_path(g, size, x + dx, y) for g, dx in zip(names, xs))


SANS_DIR = find_font("sans")
MONO_DIR = find_font("mono")

DISPLAY = Face(SANS_DIR, wght=700)     # hero name, like the site's bold headings
HEADING = Face(SANS_DIR, wght=600)     # section titles and card titles
BODY = Face(SANS_DIR, wght=450)
MONO = Face(MONO_DIR, wght=500)        # small uppercase labels, like the site's mono eyebrows
MONO_REG = Face(MONO_DIR, wght=400)
LABEL_TRACK = 0.12


def text(face: Face, s: str, size: float, x: float, y: float, fill: str, anchor: str = "start",
         track: float = 0.0) -> str:
    return f'<path d="{face.path(s, size, x, y, anchor, track)}" fill="{fill}"/>'


def label(s: str, x: float, y: float, fill: str, size: float = 15, anchor: str = "start",
          track: float = LABEL_TRACK) -> str:
    return text(MONO, s.upper(), size, x, y, fill, anchor, track)


def hline(y: float, color: str, x0: float = 0, x1: float = W, w: float = 1) -> str:
    return f'<rect x="{num(x0)}" y="{num(y)}" width="{num(x1 - x0)}" height="{num(w)}" fill="{color}"/>'


def vline(x: float, color: str, y0: float, y1: float, w: float = 1) -> str:
    return f'<rect x="{num(x)}" y="{num(y0)}" width="{num(w)}" height="{num(y1 - y0)}" fill="{color}"/>'


def arrow_right(x: float, y: float, length: float, color: str, width: float = 1.6) -> str:
    """Horizontal arrow, (x, y) at the tail, pointing right."""
    tip = x + length
    return (f'<path d="M{num(x)} {num(y)}H{num(tip)}M{num(tip - 7)} {num(y - 6)}L{num(tip)} {num(y)}'
            f'L{num(tip - 7)} {num(y + 6)}" stroke="{color}" stroke-width="{width}" fill="none" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def write(name: str, height: int, build, title: str) -> None:
    OUT.mkdir(exist_ok=True)
    for theme, t in THEMES.items():
        body = build(t)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
            f'role="img" aria-label={quoteattr(title)}><title>{escape(title)}</title>{body}</svg>\n'
        )
        path = OUT / f"{name}-{theme}.svg"
        path.write_text(svg, encoding="utf-8")
        print(f"{path.relative_to(REPO)}  {len(svg) / 1024:.0f} KB")


# --------------------------------------------------------------------------- hero

HERO_H = 392
PAD = 56


def hero(t):
    body = f'<rect width="{W}" height="{HERO_H}" fill="{t["panel"]}"/>'

    # Subtle grid panel on the right, echoing the site's clean hairline layouts.
    gx0, gx1, gy0, gy1 = 812, 1144, 48, 312
    cols, rows = 4, 4
    cw, ch = (gx1 - gx0) / cols, (gy1 - gy0) / rows
    for i in range(cols + 1):
        body += vline(gx0 + i * cw, t["grid"], gy0, gy1)
    for j in range(rows + 1):
        body += hline(gy0 + j * ch, t["grid"], gx0, gx1)

    # A rising step of blocks across the grid: coverage, search and AI answers building on each other.
    steps = [(0, 3), (1, 3), (1, 2), (2, 2), (2, 1), (3, 1), (3, 0)]
    for n, (c, r) in enumerate(steps):
        x, y = gx0 + c * cw, gy0 + r * ch
        if n == len(steps) - 1:
            body += f'<rect x="{num(x)}" y="{num(y)}" width="{num(cw)}" height="{num(ch)}" fill="{t["accent"]}"/>'
        else:
            op = 0.35 + 0.1 * n
            body += (f'<rect x="{num(x)}" y="{num(y)}" width="{num(cw)}" height="{num(ch)}" '
                     f'fill="{t["accent"]}" fill-opacity="{op:.2f}"/>')
    # Small mono caption under the grid is skipped to keep the panel quiet.

    # Top row: mono eyebrow and region.
    body += label("PR, SEO & AEO  /  Crisis Communications  /  Web Builds", PAD, 78, t["accent"], size=15)

    # Name
    body += text(DISPLAY, "Richard Botley", 108, PAD - 4, 212, t["ink"], track=-0.035)

    # Tagline, two lines
    body += text(BODY, "PR, SEO and AI visibility advisory for B2B tech,", 30, PAD, 272, t["soft"], track=-0.01)
    body += text(BODY, "cybersecurity and Web3 founders.", 30, PAD, 312, t["soft"], track=-0.01)

    # Footer row: region and site
    body += hline(HERO_H - 56, t["rule"], PAD, W - PAD)
    fy = HERO_H - 22
    body += label("EMEA & APAC", PAD, fy, t["muted"], size=15)
    body += label("richardbotley.com", W - PAD, fy, t["accent"], size=15, anchor="end")

    # Hairlines framing the banner
    body += hline(0, t["rule"])
    body += hline(HERO_H - 1, t["rule"])
    body += vline(0, t["rule"], 0, HERO_H)
    body += vline(W - 1, t["rule"], 0, HERO_H)
    return body


# --------------------------------------------------------------------------- band

BAND_H = 72


def band(t):
    items = ["PR, SEO & AEO", "Crisis Comms", "APAC Developer Community", "Web Builds"]
    size = 17
    widths = [MONO.width(s.upper(), size, LABEL_TRACK) for s in items]
    gap = 34
    slash_w = MONO.width("/", size)
    total = sum(widths) + (len(items) - 1) * (gap * 2 + slash_w)
    x = (W - total) / 2
    base = BAND_H / 2 + MONO.cap_px(size) / 2
    body = f'<rect width="{W}" height="{BAND_H}" fill="{t["bg"]}"/>'
    body += hline(BAND_H - 1, t["rule"])
    for i, s in enumerate(items):
        color = t["soft"]
        body += label(s, x, base, color, size=size)
        x += widths[i]
        if i < len(items) - 1:
            x += gap
            body += text(MONO, "/", size, x, base, t["rule"] if t["rule"] != "#e2e8f0" else "#cbd5e1")
            x += slash_w + gap
    return body


# --------------------------------------------------------------------------- section heads

HEAD_H = 104


def section_head(number: str, title: str):
    def build(t):
        body = f'<rect width="{W}" height="{HEAD_H}" fill="{t["bg"]}"/>'
        size = 50
        base = 72
        body += text(MONO, number, 22, 0, base - 2, t["accent"], track=0.04)
        nw = MONO.width(number, 22, 0.04)
        body += text(HEADING, title.upper(), size, nw + 30, base, t["ink"], track=-0.01)
        body += hline(HEAD_H - 1, t["rule"])
        return body
    return build


# --------------------------------------------------------------------------- PR / SEO / AEO flow

FLOW_H = 318


def flow(t):
    cards = [
        ("01", "Earned Media (PR)", ["Third-party coverage, original data,", "and credible authority."]),
        ("02", "Search Fundamentals (SEO)", ["Site architecture, commercial pages,", "and structured entity signals."]),
        ("03", "AI Discovery (AEO)", ["Brand citations across Google AI", "Overviews, ChatGPT, and Perplexity."]),
    ]
    gap = 64
    cw = (W - 2 * gap) / 3
    top, ch = 28, 196
    body = f'<rect width="{W}" height="{FLOW_H}" fill="{t["bg"]}"/>'
    for i, (n, title, lines) in enumerate(cards):
        x = i * (cw + gap)
        last = i == 2
        fill = t["wash"] if last else t["card"]
        stroke = t["wash_border"] if last else t["rule"]
        body += (f'<rect x="{num(x + 0.5)}" y="{top + 0.5}" width="{num(cw - 1)}" height="{ch - 1}" rx="10" '
                 f'fill="{fill}" stroke="{stroke}"/>')
        body += label(n, x + 28, top + 50, t["accent"], size=16)
        body += text(HEADING, title, 25, x + 28, top + 104, t["ink"], track=-0.02)
        for k, ln in enumerate(lines):
            body += text(BODY, ln, 18.5, x + 28, top + 142 + k * 27, t["muted"])
        if i < 2:
            arrow_x = x + cw + 16
            body += arrow_right(arrow_x, top + ch / 2, gap - 32, t["accent"], 1.8)

    # Return line: compounding visibility feeds back into stronger stories.
    y = top + ch + 52
    left = cw / 2
    right = 2 * (cw + gap) + cw / 2
    caption = "Compounding visibility drives stronger stories, authority, and inbound demand."
    cap_w = BODY.width(caption, 18)
    mid = W / 2
    dash = 'stroke-dasharray="5 6"'
    body += (f'<path d="M{num(right)} {num(top + ch)}V{num(y)}H{num(mid + cap_w / 2 + 24)}" stroke="{t["accent"]}" '
             f'stroke-width="1.6" fill="none" {dash}/>')
    body += (f'<path d="M{num(mid - cap_w / 2 - 24)} {num(y)}H{num(left)}V{num(top + ch + 10)}" stroke="{t["accent"]}" '
             f'stroke-width="1.6" fill="none" {dash}/>')
    body += (f'<path d="M{num(left - 6)} {num(top + ch + 17)}L{num(left)} {num(top + ch + 9)}'
             f'L{num(left + 6)} {num(top + ch + 17)}" stroke="{t["accent"]}" stroke-width="1.6" fill="none" '
             f'stroke-linecap="round" stroke-linejoin="round"/>')
    body += text(BODY, caption, 18, mid, y + 6.5, t["soft"], anchor="middle")
    return body


# --------------------------------------------------------------------------- main

def main() -> None:
    write("hero", HERO_H, hero, "Richard Botley. PR, SEO and AI visibility advisory for B2B tech, cybersecurity and Web3 founders. EMEA and APAC.")
    write("band", BAND_H, band, "PR, SEO and AEO / Crisis Comms / APAC Developer Community / Web Builds / richardbotley.com")
    heads = [
        ("about", "01", "About"),
        ("advisory", "02", "Advisory & Crisis Comms"),
        ("builds", "03", "Selected Builds"),
        ("connect", "04", "Elsewhere"),
    ]
    for slug, n, title in heads:
        write(f"head-{slug}", HEAD_H, section_head(n, title), f"{n} {title}")
    write("pr-seo-aeo", FLOW_H, flow,
          "How PR, SEO, and AEO work together: Earned Media (PR), Search Fundamentals (SEO), AI Discovery (AEO), with compounding visibility feeding back into stronger stories.")


if __name__ == "__main__":
    main()
