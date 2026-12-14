"""Invoice designs a business can choose from.

Every design is drawn by the same renderer (app/services/invoice_pdf.py): a design only
changes colours, typefaces and how the heading, table, totals and panels are styled, so
the legal content, VAT breakdown, payment QR code and page breaks are identical in all.
"""

from __future__ import annotations

from dataclasses import dataclass, field

RGB = tuple[float, float, float]


def _hex(value: str) -> RGB:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _mix(color: RGB, amount: float) -> RGB:
    """color blended into white: amount 0 is white, 1 is the colour itself."""
    return tuple(1 - (1 - c) * amount for c in color)  # type: ignore[return-value]


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    description: str
    accent: RGB
    ink: RGB = _hex("1a2a3d")
    body_font: str = "sans"        # sans | serif
    heading_font: str = "sans"     # typeface of the business name, title, headings and total
    header: str = "classic"        # classic: name left, title right | band: coloured band | centered
    band: str = "accent"           # colour of the band header: accent | ink
    title_upper: bool = True
    table: str = "solid"           # solid: dark head | accent: coloured head | tint: light head | line: rule only
    rows: str = "rules"            # rules | zebra | plain
    total: str = "band"            # band: filled | outline: rules above and below | tint: light box
    details: str = "strip"         # strip: tinted with a bar | plain: rules | outline: a box
    panel: str = "tint"            # tint | outline
    top_bar: bool = False          # a thin bar in the accent colour along the top of every page
    side_bar: bool = False         # a bar in the accent colour down the left edge of every page
    tint: RGB = field(default=(0, 0, 0))

    def __post_init__(self) -> None:
        if self.tint == (0, 0, 0):
            object.__setattr__(self, "tint", _mix(self.accent, 0.06))


THEMES: dict[str, Theme] = {t.key: t for t in (
    Theme("classic", "Classic", "Navy accents, a dark table heading and a solid total band.",
          accent=_hex("1a5a8c")),
    Theme("modern", "Modern", "A teal band across the top, a light table heading and striped rows.",
          accent=_hex("0f766e"), ink=_hex("0f2b2a"), header="band", table="tint", rows="zebra",
          details="plain", title_upper=False),
    Theme("minimal", "Minimal", "Black and white with fine rules: no fills, lots of space.",
          accent=_hex("27272a"), ink=_hex("18181b"), table="line", total="outline", details="plain",
          panel="outline", title_upper=False),
    Theme("elegant", "Elegant", "A serif typeface, a centred heading and warm gold rules.",
          accent=_hex("8b6b3d"), ink=_hex("231f1c"), body_font="serif", heading_font="serif",
          header="centered", table="line", total="outline", details="plain", panel="outline"),
    Theme("bold", "Bold", "A black band heading with a bright orange total that stands out.",
          accent=_hex("e0570f"), ink=_hex("141414"), header="band", band="ink", table="solid"),
    Theme("corporate", "Corporate", "Deep blue bar along the top, coloured table heading, boxed details.",
          accent=_hex("0b3d80"), ink=_hex("0f1f3a"), top_bar=True, table="accent", rows="zebra",
          total="tint", details="outline", panel="outline"),
    Theme("fresh", "Fresh", "A green edge down the side, light table heading and a green total.",
          accent=_hex("16803c"), ink=_hex("123020"), side_bar=True, table="tint", title_upper=False),
    Theme("royal", "Royal", "Purple with serif headings over clean sans-serif text.",
          accent=_hex("5b21b6"), ink=_hex("1e1533"), heading_font="serif", table="accent"),
    Theme("bordeaux", "Bordeaux", "Wine red and a serif typeface, centred heading, striped rows.",
          accent=_hex("7f1d1d"), ink=_hex("2a1414"), body_font="serif", heading_font="serif",
          header="centered", table="accent", rows="zebra", details="outline", title_upper=False),
    Theme("graphite", "Graphite", "A charcoal band heading, fine rules and a quiet grey total box.",
          accent=_hex("3f4856"), ink=_hex("1c2129"), header="band", band="ink", table="line",
          rows="zebra", total="tint", details="plain", side_bar=True),
    Theme("ocean", "Ocean", "Sky blue bar on top, blue table heading and an outlined total.",
          accent=_hex("0369a1"), ink=_hex("0c2a3e"), top_bar=True, table="accent", total="outline",
          details="outline", title_upper=False),
    Theme("sunset", "Sunset", "Amber band heading, warm light rows and a solid amber total.",
          accent=_hex("b45309"), ink=_hex("2b1a0a"), header="band", table="tint", rows="zebra",
          details="plain", panel="outline"),
)}

DEFAULT_THEME = "classic"


def get_theme(key: str | None) -> Theme:
    return THEMES.get(key or DEFAULT_THEME, THEMES[DEFAULT_THEME])
