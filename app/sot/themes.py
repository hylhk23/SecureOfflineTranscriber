"""Themes (2.4.2): the window's colours, and the colours that carry meaning in each theme.

Follow Windows, Light and Dark use the system's own style and colours; the program only adds its meaning colours
(warnings, cautions, the links and tints of transcript lines, speaker markers, the outline of a clicked field), in a
light or a dark version picked by how light the background is, as before.

The three low-glare themes (Warm paper, Soft green, Soft dark) also set the window's colours: softer backgrounds and
softer text than plain white and black, for comfort in long proofreading sessions. Each defines its own meaning
colours where the shared ones would fall below the program's contrast rules on its background. Every text colour
reaches 4.5:1 on its background, and outlines of controls reach 3:1, also under deutan and protan simulation; the
tests check this for every theme.

This module is pure (no Qt): the window turns these values into a palette (sot.ui.theming)."""

# The shared meaning colours. Light: for light backgrounds; dark: for dark backgrounds.
LIGHT = {"warn": "#b00020", "caution": "#8a5000", "link": "#0b4f9c", "armed": "#0b57d0",
         "amber": (255, 196, 61, 70), "gap": (70, 130, 230, 56),
         "markers": ["#0068a3", "#a54900", "#007555", "#a53f78", "#8a6000", "#146b9c", "#746c09", "#666666"]}
DARK = {"warn": "#ff9890", "caution": "#ffb44a", "link": "#8cc4ff", "armed": "#547efc",
        "amber": (255, 196, 61, 70), "gap": (70, 130, 230, 56),
        "markers": ["#21afff", "#ff933f", "#00bd89", "#d591b7", "#e69f00", "#56b4e9", "#f0e442", "#9f9f9f"]}

# Window colours of the low-glare themes (Qt palette roles) and what they change in the meaning colours.
LOW_GLARE = {
    "paper": {
        "name": "Warm paper (low glare)", "dark": False,
        "palette": {"Window": "#e6e0d2", "WindowText": "#2a2620", "Base": "#f4efe4", "AlternateBase": "#ebe5d8",
                    "Text": "#2a2620", "Button": "#ddd6c6", "ButtonText": "#2a2620", "ToolTipBase": "#f4efe4",
                    "ToolTipText": "#2a2620", "Highlight": "#2d5b88", "HighlightedText": "#ffffff",
                    "Link": "#0b4f9c", "LinkVisited": "#5a3d8a", "Light": "#f7f3ea", "Midlight": "#ece6d9",
                    "Mid": "#b8b0a0", "Dark": "#9e9686", "Shadow": "#6e675b", "BrightText": "#ffffff",
                    "PlaceholderText": "#665f53", "Disabled": "#6f685c"},
        "outline": "#7d7464",
        "meaning": {"amber": (255, 196, 61, 76), "gap": (70, 130, 230, 60)},
    },
    "green": {
        "name": "Soft green (low glare)", "dark": False,
        "palette": {"Window": "#d3e5d5", "WindowText": "#1e2b21", "Base": "#c7edcc", "AlternateBase": "#bfe4c4",
                    "Text": "#1e2b21", "Button": "#c3d8c6", "ButtonText": "#1e2b21", "ToolTipBase": "#e4f2e6",
                    "ToolTipText": "#1e2b21", "Highlight": "#2d5b88", "HighlightedText": "#ffffff",
                    "Link": "#094a93", "LinkVisited": "#56347f", "Light": "#e4f2e6", "Midlight": "#d8eadb",
                    "Mid": "#9fb5a3", "Dark": "#869c8a", "Shadow": "#56665a", "BrightText": "#ffffff",
                    "PlaceholderText": "#4a5a4d", "Disabled": "#566a5b"},
        "outline": "#5f7563",
        "meaning": {"link": "#094a93", "amber": (255, 196, 61, 90), "gap": (70, 130, 230, 70),
                    "armed": "#0a4fb8",
                    "markers": ["#00639b", "#984300", "#006e50", "#983a6e", "#7f5800", "#136593", "#6b6308",
                                "#636363"]},
    },
    "softdark": {
        "name": "Soft dark (low glare)", "dark": True,
        "palette": {"Window": "#2c2d30", "WindowText": "#d9d5cc", "Base": "#242528", "AlternateBase": "#2a2b2e",
                    "Text": "#d9d5cc", "Button": "#37383c", "ButtonText": "#d9d5cc", "ToolTipBase": "#37383c",
                    "ToolTipText": "#d9d5cc", "Highlight": "#3d6a96", "HighlightedText": "#ffffff",
                    "Link": "#8cc4ff", "LinkVisited": "#c9a8f0", "Light": "#4a4b50", "Midlight": "#3f4045",
                    "Mid": "#2f3033", "Dark": "#1c1d1f", "Shadow": "#121213", "BrightText": "#ffffff",
                    "PlaceholderText": "#a29e95", "Disabled": "#9a968e"},
        "outline": "#8c8981",
        "meaning": {},
    },
}

CHOICES = [("system", "Follow Windows"), ("light", "Light"), ("dark", "Dark"),
           ("paper", LOW_GLARE["paper"]["name"]), ("green", LOW_GLARE["green"]["name"]),
           ("softdark", LOW_GLARE["softdark"]["name"])]

_current = "system"


def normal(theme_id):
    """A stored theme value the program knows; anything else counts as Follow Windows."""
    return theme_id if theme_id in dict(CHOICES) else "system"


def set_current(theme_id):
    global _current
    _current = normal(theme_id)


def current():
    return _current


def low_glare(theme_id=None):
    """The low-glare theme's definition, or None for Follow Windows, Light and Dark."""
    return LOW_GLARE.get(normal(theme_id if theme_id is not None else _current))


def colours(dark, theme_id=None):
    """The meaning colours for the current theme. `dark` (the background is dark) picks the shared set; a low-glare
    theme overrides what it must."""
    t = low_glare(theme_id)
    if t is not None:
        dark = t["dark"]
    out = dict(DARK if dark else LIGHT)
    if t is not None:
        out.update(t["meaning"])
    return out


def colour(name, dark, theme_id=None):
    return colours(dark, theme_id)[name]


def markers(dark, theme_id=None):
    return list(colours(dark, theme_id)["markers"])
