"""The colour themes of Micro View.

A theme is a set of named colours. The window code never uses a colour value directly: it
uses the names in ROLES, and use() in microview/app.py copies the colours of the chosen
theme into those names. So a new theme is one more entry in THEMES, and nothing else changes.

The theme "Micro View" is the original look of the app and the default. The other themes
are light and dark sets with different accent colours, and one high-contrast set for a
bright workshop screen. FOLLOW is not a theme. It means: use Light or Dark, the same as
the operating system.

Author: David Libby
"""
import ctypes
import os

DEFAULT = "Micro View"
FOLLOW = "Follow Windows"

# Colours that are the same in every theme, because they are drawn into pictures and reports.
MARKS = ("#ffd23f", "#ff5d5d", "#4de1ff", "#7dff6b", "#ffffff")      # to choose for a mark. The first is the default.
RESULTS = {"PASS": "#167a5f", "FAIL": "#b3262f", "CHECK": "#8a6100"}   # the result of a part in a report
# A report: the page, the text, less important text, the lines, and the box of a missing picture.
REPORT_PAGE, REPORT_TEXT, REPORT_DIM, REPORT_LINE, REPORT_EMPTY = "#ffffff", "#1b2328", "#4a5a64", "#cfd8dd", "#eef2f4"

# The colour names, in the order of the values in THEMES:
#   BG          behind everything: the window and the strip of recent pictures
#   PANEL       the toolbar, the tabs and the dialogs
#   FIELD       text boxes, lists, the focus meter and the histogram
#   STAGE       the area around the picture
#   EDGE        borders
#   FG, DIM     text, and less important text
#   OFF         the text of a control that cannot be used now
#   ACC         headings, the selected tab and the status line
#   BTN, BTN_HOVER   a button, and the same button under the mouse
#   SLIDER      the handle of a slider
#   GO, GO_HOVER, GO_TEXT           the main action button, a selected row, the project badge
#   DANGER, DANGER_HOVER, DANGER_TEXT   the Record, FAIL and Delete buttons
#   WARN        the text of a warning on the status line
#   MENU        the background of a menu
ROLES = ("BG", "PANEL", "FIELD", "STAGE", "EDGE", "FG", "DIM", "OFF", "ACC", "BTN", "BTN_HOVER", "SLIDER",
         "GO", "GO_HOVER", "GO_TEXT", "DANGER", "DANGER_HOVER", "DANGER_TEXT", "WARN", "MENU")

# name -> (short description, dark?, the colours in the order of ROLES)
THEMES = {
    "Micro View": ("The original look: dark with teal accents", True, (
        "#12171b", "#1c2329", "#0d1114", "#07090b", "#2c363e", "#dfe7ec", "#8b9aa5", "#5b6770", "#35c2a1",
        "#29333b", "#35424c", "#4a5a66", "#1d7f69", "#249a80", "#ffffff", "#b3363e", "#cc434c", "#ffffff",
        "#ff8b7b", "#232c33")),
    "Light": ("Clean and bright, blue accents", False, (
        "#f3f5f8", "#ffffff", "#f7f9fb", "#e9edf2", "#c4ccd6", "#18202b", "#64707f", "#a3adba", "#2563eb",
        "#e0e6ee", "#cfd7e2", "#9aa5b4", "#2563eb", "#1d4fc4", "#ffffff", "#c5303b", "#a82832", "#ffffff",
        "#c5303b", "#ffffff")),
    "Dark": ("Easy on the eyes in a dim room", True, (
        "#13161b", "#1b1f26", "#0e1014", "#0e1014", "#2c333f", "#e7eaf0", "#97a1b1", "#5a6473", "#5b9bff",
        "#2f3642", "#3d4654", "#566173", "#2f6fd6", "#3d80ea", "#ffffff", "#c9414b", "#de525c", "#ffffff",
        "#ff6b74", "#222730")),
    "Crimson": ("Red accents on a light background", False, (
        "#f5f4f3", "#ffffff", "#faf9f8", "#eceae8", "#cbc5c0", "#221c1c", "#6f6765", "#aaa29e", "#d03a41",
        "#e6e1de", "#d6cfca", "#a39a95", "#d03a41", "#af272f", "#ffffff", "#8f1f26", "#751920", "#ffffff",
        "#af272f", "#ffffff")),
    "Crimson dark": ("Red accents on a dark background", True, (
        "#161314", "#1f1b1c", "#100e0e", "#100e0e", "#362f30", "#efe9e9", "#a99e9e", "#665c5c", "#e5565d",
        "#352e2f", "#4a4142", "#6a5f60", "#c2353d", "#d8474f", "#ffffff", "#8f2a30", "#a8363d", "#ffffff",
        "#ff7a82", "#272223")),
    "Graphite": ("Soft mid-grey with teal accents", True, (
        "#2a2d33", "#33373e", "#24272c", "#24272c", "#474d57", "#eceef1", "#aeb5c0", "#737c89", "#2dd4bf",
        "#474d56", "#5b626e", "#737c89", "#167a70", "#1f9488", "#ffffff", "#c9414b", "#de525c", "#ffffff",
        "#ff7c85", "#3a3f47")),
    "Sand": ("Warm paper tones, amber accents", False, (
        "#f4efe6", "#fffcf6", "#faf5eb", "#ede6d9", "#cdbfa7", "#2b2418", "#786b58", "#b3a58d", "#b45309",
        "#e6dcca", "#d9cdb8", "#a8997f", "#b45309", "#944407", "#ffffff", "#b3261e", "#951f18", "#ffffff",
        "#b3261e", "#fffcf6")),
    "High contrast": ("Black and white with yellow, for bright workshop screens", True, (
        "#000000", "#000000", "#0a0a0a", "#000000", "#ffffff", "#ffffff", "#e0e0e0", "#8c8c8c", "#ffd60a",
        "#262626", "#3a3a3a", "#bdbdbd", "#ffd60a", "#ffe45c", "#000000", "#ff6b6b", "#ff8f8f", "#000000",
        "#ff6b6b", "#0a0a0a")),
}


def choices():
    """The names to offer to the user, in order: the default, "follow the system", then the other themes."""
    return [DEFAULT, FOLLOW] + [name for name in THEMES if name != DEFAULT]


def system_is_dark():
    """True when Windows is set to dark apps. False on other systems, and when Windows does not tell."""
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def resolve(name):
    """Return the name of a real theme for a setting: FOLLOW gives Light or Dark, an unknown name gives DEFAULT."""
    if name == FOLLOW:
        return "Dark" if system_is_dark() else "Light"
    return name if name in THEMES else DEFAULT


def colours(name):
    """Return {role: colour} for a theme name or FOLLOW."""
    return dict(zip(ROLES, THEMES[resolve(name)][2]))


def is_dark(name):
    """True when a theme is dark. name is a theme name or FOLLOW."""
    return THEMES[resolve(name)][1]


def bgr(colour):
    """Return a colour such as "#35c2a1" as (blue, green, red), the order of a picture in memory."""
    return int(colour[5:7], 16), int(colour[3:5], 16), int(colour[1:3], 16)


def title_bar(window, name):
    """Give the title bar of a Tk window the colours of the theme. Does nothing where Windows cannot do it.

    Windows 10 knows only a light and a dark title bar. Windows 11 also takes the exact
    colours. Windows wants a colour as the number 0x00BBGGRR.
    """
    if os.name != "nt":
        return
    try:
        c = colours(name)
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute

        def put(attribute, value):
            """Set one attribute of the title bar to a whole number."""
            value = ctypes.c_int(value)
            dwm(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))

        def bgr(colour):
            """Return a colour such as "#35c2a1" as the number that Windows wants."""
            return int(colour[5:7] + colour[3:5] + colour[1:3], 16)

        put(20, 1 if is_dark(name) else 0)            # DWMWA_USE_IMMERSIVE_DARK_MODE
        put(35, bgr(c["BG"]))                         # DWMWA_CAPTION_COLOR
        put(36, bgr(c["FG"]))                         # DWMWA_TEXT_COLOR
    except (AttributeError, OSError, ValueError):
        pass                                          # an older Windows: the standard title bar stays
