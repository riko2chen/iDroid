# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from hl_visual import COVER, COVER_ROWS, _Screen, _status, inspect_image


class VisualTests(unittest.TestCase):
    def inspect(self, screenshot):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "screenshot.png"
            screenshot.save(path)
            return inspect_image(path)

    def fixture(self, *, calendar=True, status=True, page_two=False, empty_slot=None, obstructed_dock=False):
        image = Image.new("RGB", (400, 940), (130, 161, 190))
        draw = ImageDraw.Draw(image)

        def rectangle(box, color):
            draw.rectangle((box[0] * 400, box[1] * 940, box[2] * 400, box[3] * 940),
                           fill=color)

        if status:
            for x in (.17, .19, .81, .84):
                rectangle((x - .006, .020, x + .006, .031), "white")

        if not page_two:
            rectangle((.063, .112, .472, .284), (36, 96, 157))
            rectangle((.524, .112, .935, .284), "white")
            if calendar:
                for x in (.57, .59, .61, .63, .65):
                    rectangle((x, .122, x + .005, .165), (110, 22, 23))

        def icon(x, y, *, settings=False):
            rectangle((x - .079, y - .035, x + .079, y + .035),
                      (133, 137, 146) if settings else (116, 10, 35))
            if settings:
                for offset in (-.04, -.025, -.01, .005, .02, .035):
                    rectangle((x + offset, y - .018, x + offset + .004, y + .018), "white")

        for row in range(5) if page_two else range(2, 6):
            for column, x in enumerate(COVER):
                if (row, column) == empty_slot or (row == 5 and column == 3):
                    continue
                icon(x, COVER_ROWS[row], settings=row == 5 and column == 2)
        dock_colors = ((28, 200, 72), (46, 125, 230), (28, 200, 72), (255, 255, 255))
        for x, color in zip(COVER, dock_colors):
            if not obstructed_dock or x < .5:
                rectangle((x - .079, .90, x + .079, .969), color)
        return image

    def test_blank_and_unsupported_geometry_are_unknown(self):
        blank = self.inspect(Image.new("RGB", (400, 940), "black"))
        self.assertEqual(blank["kind"], "unknown")
        self.assertIn("blank frame or black border", blank["issues"])
        self.assertIsNone(blank["settings_xy"])

        rotated = self.inspect(self.fixture().resize((500, 1175)).transpose(Image.Transpose.ROTATE_90))
        self.assertEqual(rotated["kind"], "unknown")
        self.assertIn("unexpected screenshot aspect ratio or crop", rotated["issues"])

    def test_unknown_screen_has_no_tap_target(self):
        result = self.inspect(Image.new("RGB", (400, 940), "white"))
        self.assertEqual(result["kind"], "unknown")
        self.assertIsNone(result["settings_xy"])

    def test_ready_cover_has_pixel_target(self):
        result = self.inspect(self.fixture())
        self.assertEqual(result, {"kind": "cover-home", "issues": [], "settings_xy": [246, 642]})

    def test_cover_settings_needs_both_dark_groups_at_cover_positions(self):
        def status(*locations):
            image = Image.new("RGB", (400, 940), (243, 243, 248))
            draw = ImageDraw.Draw(image)
            for x in locations:
                draw.rectangle((x - 4, 20, x + 4, 29), fill="black")
            return _status(_Screen(image), cover=True, settings=True)

        self.assertTrue(status(72, 332))
        self.assertFalse(status(160, 248))
        self.assertFalse(status(72))
        self.assertFalse(status(332))
        self.assertFalse(status())

    def test_blank_widget_missing_icon_and_weak_status_block_tap(self):
        result = self.inspect(self.fixture(calendar=False, status=False, empty_slot=(3, 0)))
        self.assertEqual(result["kind"], "cover-home")
        self.assertIn("missing or blank Calendar widget", result["issues"])
        self.assertIn("incomplete Home grid (1 expected icon slots)", result["issues"])
        self.assertIn("weak or missing status bar", result["issues"])
        self.assertIsNone(result["settings_xy"])

    def test_obstructed_dock_blocks_tap(self):
        result = self.inspect(self.fixture(obstructed_dock=True))
        self.assertEqual(result["kind"], "cover-home")
        self.assertIn("missing or obstructed dock icons", result["issues"])
        self.assertIsNone(result["settings_xy"])

    def test_second_page_has_no_tap_target(self):
        result = self.inspect(self.fixture(page_two=True))
        self.assertEqual(result, {"kind": "cover-page2", "issues": [], "settings_xy": None})

    def test_unreadable_image(self):
        result = inspect_image(Path("/missing/screenshot.png"))
        self.assertEqual(result, {
            "kind": "unknown", "issues": ["unreadable screenshot"], "settings_xy": None,
        })


if __name__ == "__main__":
    unittest.main()
