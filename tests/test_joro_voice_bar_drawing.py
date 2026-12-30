"""How joro-voice's bar breaks and draws a reply with bold words. Its window is made and never shown."""

import itertools
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "joro_voice"))
import bar_picture  # noqa: E402
import bar  # noqa: E402
import panel  # noqa: E402


def wide(text, is_bold):
    return len(text) * (12 if is_bold else 10)


class BreakingTests(unittest.TestCase):
    def test_bold_and_plain_share_a_line_and_a_bold_part_goes_on_in_the_next(self):
        parts = (("Done", True), (". The bar ", False), ("shows bold", True), (" now", False))
        self.assertEqual(panel.broken(parts, 200, wide), [[("Done", True), (". The bar", False)], [("shows bold", True), (" now", False)]])
        self.assertEqual(panel.broken(parts, 220, wide), [[("Done", True), (". The bar ", False), ("shows", True)], [("bold", True), (" now", False)]])

    def test_a_word_whose_weight_changes_inside_is_not_torn(self):
        self.assertEqual(panel.broken((("it is ", False), ("Done", True), (".", False)), 100, wide), [[("it is", False)], [("Done", True), (".", False)]])

    def test_a_word_wider_than_a_line_goes_on_and_loses_nothing(self):
        lines = panel.broken((("See", True), (" C:/one/very/long/path here", False)), 80, wide)
        self.assertEqual("".join(text for line in lines for text, _ in line), "SeeC:/one/very/long/pathhere")
        self.assertTrue(all(sum(itertools.starmap(wide, line)) <= 80 for line in lines))

    def test_every_width_keeps_all_words_and_fits(self):
        parts = (("Half right", True), (": the ", False), ("first", True), (" and the second one, ", False), ("not", True), (" the third", False))
        words = "".join(text for text, _ in parts).split()
        for width in range(100, 700):
            lines = panel.broken(parts, width, wide)
            self.assertEqual(" ".join("".join(text for text, _ in line) for line in lines).split(), words)
            self.assertTrue(all(sum(itertools.starmap(wide, line)) <= width for line in lines))


class DrawingTests(unittest.TestCase):
    PLAIN = "The bar shows this reply (all of it) in one weight, over more than one line: AVATAR, To, Wave, 100% and a.b/c-d, so that Windows and we can be compared."

    def setUp(self):
        self.view = bar.View()
        self.window = bar.Window(self.view, lambda: 0)
        self.addCleanup(self.window.close)
        self.panel = self.window._window

    def test_our_lines_look_exactly_as_windows_own(self):
        """The same words in one weight, once broken by Windows and once by us."""
        for size, width, is_bold in itertools.product((14, 21, 24, 28), (250, 333, 654, 700), (False, True)):
            with self.subTest(size=size, width=width, is_bold=is_bold):
                own, own_height = self.panel.flow(5, 3, width, ((self.PLAIN[:50], is_bold), (self.PLAIN[50:], is_bold)), "#ffffff", size)
                theirs, height = self.panel.flow(5, 3, width, ((self.PLAIN, is_bold),), "#ffffff", size)
                self.assertGreater(len(own), 1)
                self.assertEqual((len(theirs), own_height), (1, height))
                drawn = [bar_picture.pixels(self.panel, width + 10, height + 10, shapes) for shapes in (own, theirs)]
                self.assertEqual(*drawn)

    def test_a_reply_without_bold_is_drawn_as_before(self):
        self.view.change(0, reply=self.PLAIN)
        shapes = [shape for shape in self.window._layout(1.75, False)[2] if isinstance(shape, panel.Text)]
        self.assertEqual([(shape.text, shape.is_bold) for shape in shapes[1:]], [(self.PLAIN, False)])

    def test_the_bar_draws_bold_inside_its_lines_and_is_tall_enough(self):
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            with self.subTest(scale=scale):
                self.view.change(0, reply="**Done**. " + "The bar draws **these words** in bold, in the middle of a line. " * 4)
                width, height, shapes = self.window._layout(scale, False)
                reply = [shape for shape in shapes if isinstance(shape, panel.Text)][1:]
                lines = [list(line) for _, line in itertools.groupby(reply, key=lambda shape: shape.top)]
                self.assertGreater(len(lines), 2)
                self.assertEqual((reply[0].text, reply[0].is_bold, reply[1].is_bold, reply[1].top), ("Done", True, False, reply[0].top))
                self.assertEqual(" ".join("".join(shape.text for shape in line) for line in lines), bar.words_of(self.view.reply_parts()))
                tall, right = lines[1][0].top - lines[0][0].top, width - round(12 * scale)
                self.assertEqual(height, lines[-1][0].top + tall + 2 * round(4 * scale))
                drawn = bar_picture.pixels(self.panel, width, height, shapes)
                ground = drawn[(height - 1) * width * 4:][-4:]
                margin = {drawn[(row * width + column) * 4:][:4] for row in range(height) for column in range(right, width)}
                self.assertEqual(margin, {ground})
                self.assertNotEqual(set(drawn[lines[-1][0].top * width * 4:(lines[-1][0].top + tall) * width * 4]), set(ground))


if __name__ == "__main__":
    unittest.main()
