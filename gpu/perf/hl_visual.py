# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline layout checks for the iDroid foldable test desktop.

These probes assume the test wallpaper, icon arrangement, and light Settings
appearance. They check visible structure at those locations and cannot establish
pixel fidelity, identify arbitrary apps, or certify transition timing.
"""

from pathlib import Path
from typing import TypedDict

from PIL import Image


class VisualResult(TypedDict):
    kind: str
    issues: list[str]
    settings_xy: list[int] | None


# All probes use screen fractions. Stretching the cover image makes small
# glyphs easier to sample at the same analysis resolution as the inner image.
ANALYSIS_SIZE = (400, 450)
INNER_LEFT = (.075, .192, .309, .426)
INNER_RIGHT = (.575, .692, .809, .926)
COVER = (.154, .384, .616, .846)
INNER_ROWS = (.134, .245, .358, .470, .582, .695)
COVER_ROWS = (.147, .254, .361, .468, .575, .683)


def _distance(first, second):
    return max(abs(a - b) for a, b in zip(first, second))


class _Screen:
    def __init__(self, image):
        self.image = image.resize(ANALYSIS_SIZE, Image.Resampling.LANCZOS).convert("RGB")
        self.width, self.height = ANALYSIS_SIZE

    def point(self, x, y):
        return self.image.getpixel((round(x * self.width), round(y * self.height)))

    def region(self, x, y, width, height):
        return self.image.crop((
            round((x - width / 2) * self.width),
            round((y - height / 2) * self.height),
            round((x + width / 2) * self.width),
            round((y + height / 2) * self.height),
        ))

    def fraction(self, x, y, width, height, predicate):
        region = self.region(x, y, width, height)
        pixels = region.load()
        count = sum(predicate(pixels[x, y]) for x in range(region.width) for y in range(region.height))
        return count / (region.width * region.height)

    def texture(self, x, y, width, height):
        region = self.region(x, y, width, height)
        pixels = region.load()
        edges = sum(
            _distance(pixels[col, row], pixels[col + 1, row]) >= 22
            for row in range(region.height)
            for col in range(region.width - 1)
        )
        return edges / (region.height * (region.width - 1))

    def icon(self, x, y, cover):
        # The flat top edge of the rounded tile distinguishes an icon from
        # mountain/wallpaper texture and still works for the mostly white icons.
        half_width = .053 if cover else .025
        for offset in (-.035, .035):
            differences = [
                _distance(
                    self.point(x + half_width * step / 4, y + offset - .008),
                    self.point(x + half_width * step / 4, y + offset + .008),
                ) for step in range(-4, 5)
            ]
            if sum(delta > 27 for delta in differences) >= 5:
                return True
        return self.texture(x, y, .12 if cover else .067, .067) > .18


def _white(pixel):
    return min(pixel) >= 234


def _dark(pixel):
    return max(pixel) < 76


def _blue(pixel):
    red, green, blue = pixel
    return blue - red >= 67 and green - red >= 30


def _green(pixel):
    red, green, blue = pixel
    return green - red > 35 and green - blue > 35


def _dock_visible(screen, cover):
    columns = COVER if cover else (.07, .36, .64, .92)
    y = .934 if cover else .930
    width = .12 if cover else .058
    # Color probes for the fixture's Phone, Safari, Messages, and Music tiles
    # catch widgets that draw over the dock even when the resulting area is busy.
    expected = ((_green, .42), (lambda p: p[2] - p[0] > 70, .36),
                (_green, .32), (_white, .40))
    return all(screen.fraction(x, y, width, .06, color) > minimum
               for x, (color, minimum) in zip(columns, expected))


def _widget_pair(screen, columns, cover):
    y = .19 if cover else .18
    width = .125 if cover else .065
    weather = screen.fraction(sum(columns[:2]) / 2, y, width, .08, _blue) > .65
    calendar_x = sum(columns[2:]) / 2
    calendar = screen.fraction(calendar_x, y, width, .08, _white) > .68
    # Use the date header for the calendar content. A white tile alone is a
    # common incomplete frame during a size change.
    date = screen.texture(columns[2] - (.025 if cover else .018),
                          .146 if cover else .136, width, .056) > .045
    return weather, calendar, date


def _today(screen, cover):
    center = .50 if cover else .25
    left = .20 if cover else .10
    right = .66 if cover else .33
    offset = -.014 if cover else 0
    if screen.fraction(center, .17 + offset, .16, .08, _white) < .70:
        return None
    content = (
        ("Today calendar", screen.texture(left, .14 + offset, .10, .056) > .04
         and screen.texture(right, .17 + offset, .15, .11) > .037),
        ("Today Notes", screen.fraction(left, .32 + offset, .12, .034,
                                       lambda p: p[0] > 223 and p[1] > 147 and p[2] < 104) > .34),
        ("Today reminders", screen.texture(right, .337 + offset, .105, .069) > .025),
        ("Today map", screen.fraction(right, .58 + offset, .12, .10,
                                      lambda p: p[2] > 165 and p[2] - p[0] > 34) > .09),
        ("Today stocks", screen.fraction(center, .77 + offset, .13, .071, _dark) > .68
         and screen.texture(center, .79 + offset, .26, .14) > .009),
    )
    return [f"missing or blank {name} widget" for name, visible in content if not visible]


def _status(screen, cover, settings=False):
    # White text on the fixture wallpaper and dark text in light Settings.
    # Both layouts use their own display width. A cover clock at .40 and
    # indicators at .62 mean it still has the unfolded panel's metrics.
    foreground = (lambda p: max(p) < 123) if settings else _white
    positions = (.18, .83)
    width = .13 if cover else .09
    return all(screen.fraction(x, .026, width, .031, foreground) > .005 for x in positions)


def _settings(screen, inner):
    if inner:
        if not _white(screen.point(.20, .10)) or not _white(screen.point(.90, .22)):
            return False
        if _distance(screen.point(.29, .10), screen.point(.42, .10)) < 8:
            return False
        return (screen.texture(.073, .36, .10, .35) > .06
                and screen.texture(.51, .225, .20, .15) > .04)
    return (screen.fraction(.5, .27, .45, .13, _white) > .68
            and screen.texture(.10, .074, .09, .04) > .050
            and screen.texture(.141, .235, .15, .12) > .055
            and screen.texture(.20, .48, .31, .14) > .05)


def _grid_missing(screen, columns, rows, cover, first_page):
    expected = (
        [(x, y) for y in rows[2:5] for x in columns]
        + [(x, rows[5]) for x in columns[:3]]
        if first_page else [(x, y) for y in rows[:5] for x in columns]
    )
    return sum(not screen.icon(x, y, cover) for x, y in expected)


def _app_library(screen):
    # Search pill and multiple visibly populated category panels.
    return (screen.texture(.75, .114, .23, .029) > .04
            and screen.texture(.63, .26, .17, .17) > .08
            and screen.texture(.65, .50, .17, .17) > .06
            and screen.texture(.87, .72, .17, .16) > .07)


def _settings_icon(screen, x, y, cover):
    width = .122 if cover else .064
    return (screen.fraction(x, y, width, .059,
                            lambda p: max(p) - min(p) < 27 and 90 < p[0] < 210) > .40
            and screen.texture(x, y, width, .058) > .10)


def inspect_image(path: Path) -> VisualResult:
    """Return layout, visible problems, and any safe fixture Settings target."""
    def result(kind, issues, target=None):
        return {"kind": kind, "issues": issues, "settings_xy": target}

    try:
        with Image.open(path) as source:
            width, height = source.size
            if width < 400 or height < 450:
                return result("unknown", ["screenshot resolution below fixture minimum"])
            screen = _Screen(source)
    except (OSError, SyntaxError, ValueError):
        return result("unknown", ["unreadable screenshot"])

    inner = .85 <= width / height <= .93
    cover = .405 <= width / height <= .455
    if not (inner or cover):
        return result("unknown", ["unexpected screenshot aspect ratio or crop"])

    if any(
        screen.fraction(x, y, w, h, lambda p: max(p) < 20) > .98
        for x, y, w, h in (
            (.5, .49, .99, .97), (.009, .5, .014, .94), (.99, .5, .014, .94),
            (.5, .009, .94, .014), (.5, .99, .94, .014),
        )
    ):
        return result("unknown", ["blank frame or black border"])

    if _settings(screen, inner):
        issues = [] if _status(screen, cover, settings=True) else ["weak or missing status bar"]
        return result("inner-settings" if inner else "cover-settings", issues)

    sky = (137, 168, 197) if inner else (130, 161, 190)
    if any(_distance(screen.point(x, .035), sky) > 13 for x in (.035, .50, .963)):
        return result("unknown", ["unrecognized fixture wallpaper or cropped top edge"])

    dock_issues = [] if _dock_visible(screen, cover) else ["missing or obstructed dock icons"]
    if not cover and screen.fraction(
        .25, .987, .45, .015, lambda p: p[0] > 222 and p[1] - p[2] > 60
    ) > .08:
        dock_issues.append("content extends below the dock")
    issues = [] if _status(screen, cover) else ["weak or missing status bar"]
    rows = INNER_ROWS if inner else COVER_ROWS
    today_issues = _today(screen, cover)

    # A swipe through both inner pages can fold to the cover library. This
    # fixture has search, two green tiles and eight populated category panels.
    if (cover and dock_issues and screen.texture(.5, .10, .36, .04) > .09
            and screen.fraction(.5, .10, .3, .03, _white) > .025
            and all(screen.fraction(x, .43, .12, .05, _green) > .30 for x in (.17, .36))
            and all(screen.texture(x, y, .34, .14) > (.015 if y == .247 and x == .725 else .04)
                    for x in (.275, .725) for y in (.247, .457, .67, .89))):
        return result("cover-app-library", issues)
    if cover and today_issues is not None:
        return result("cover-today", issues + today_issues)

    # Page 1 starts with the Weather and Calendar tiles. The two-grid layout
    # places it on the left, while Today places it on the right.
    main_columns = COVER if cover else INNER_RIGHT if today_issues is not None else INNER_LEFT
    weather, calendar, date = _widget_pair(screen, main_columns, cover)
    if weather or calendar:
        kind = "cover-home" if cover else "inner-today" if today_issues is not None else "inner-grids"
        issues += dock_issues + (today_issues or [])
        if not weather:
            issues.append("missing Weather widget")
        if not calendar or not date:
            issues.append("missing or blank Calendar widget")
        missing = _grid_missing(screen, main_columns, rows, cover, first_page=True)
        if missing:
            issues.append(f"incomplete Home grid ({missing} expected icon slots)")
        if kind == "inner-grids":
            missing = _grid_missing(screen, INNER_RIGHT, rows, cover, first_page=False)
            if missing:
                issues.append(f"incomplete second grid ({missing} expected icon slots)")
        x, y = main_columns[2], rows[5]
        if not issues and not _settings_icon(screen, x, y, cover):
            issues.append("fixture Settings target could not be verified")
        return result(kind, issues, [round(x * width), round(y * height)] if not issues else None)

    page_two_columns = COVER if cover else INNER_LEFT
    missing = _grid_missing(screen, page_two_columns, rows, cover, first_page=False)
    if missing <= 5 and (cover or _app_library(screen)):
        if missing:
            issues.append(f"incomplete second grid ({missing} expected icon slots)")
        if not cover and dock_issues:
            issues.append("App Library content extends into the dock area")
        return result("cover-page2" if cover else "inner-app-library",
                      issues + (dock_issues if cover else []))

    return result("unknown", issues + ["incomplete, cropped, or unrecognized fixture layout"])
