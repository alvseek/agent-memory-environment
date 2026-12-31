"""How joro-voice's bar breaks and draws a reply with bold words. Its window is made and never shown."""

import itertools
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "joro_voice"))
import bar_picture  # noqa: E402
import bar  # noqa: E402
import agents  # noqa: E402
import cache  # noqa: E402
import panel  # noqa: E402
import progress  # noqa: E402
import talks  # noqa: E402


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

    def look(self, view, window, at, scale=1.75):
        """The open bar's height, where the reply stands, and the status, which stands right above it."""
        _, height, shapes = window._layout(scale, False, at)
        texts = [shape for shape in shapes if isinstance(shape, panel.Text)]
        reply = next(number for number, shape in enumerate(texts) if shape.text == "Done")
        return height, texts[reply].top, texts[reply - 1] if texts[reply - 1].text != view.said else None

    def bar(self):
        view = bar.View(read_key="Ctrl + Caps Lock")
        window = bar.Window(view, lambda: 0.0)
        self.addCleanup(window.close)
        view.change(0, control={"state": "running"}, said="Publish it.", reply="**Done**. It is published.\n\nMore.")
        return view, window

    def test_the_reply_does_not_move_when_the_status_comes_changes_fades_and_has_gone(self):
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            with self.subTest(scale=scale):
                view, window = self.bar()
                height, top, status = self.look(view, window, 0, scale)          # the spot is there before the first status
                self.assertIsNone(status)
                places, colours = {(height, top)}, []
                view.change(0, waiting=1)
                places.add(self.look(view, window, 0, scale)[:2])
                view.change(0, waiting=0)
                for state in ("began", "his", "asked", "thinks", "again", "writes"):
                    view.worked(1, {"now": state, "count": 3})
                    places |= {self.look(view, window, at, scale)[:2] for at in (1, 30)}
                view.worked(3, {"now": "answer"})
                for step in range(0, 1000, 5):
                    height, top, status = self.look(view, window, 3 + step / 100, scale)
                    places.add((height, top))
                    colours += [status.colour] if status else []
                self.assertEqual(len(places), 1, places)
                self.assertEqual(colours[:100], [bar.COLOURS["green"]] * 100)     # five seconds
                self.assertEqual((len(colours), len(set(colours))), (120, 20))    # and then another shade each time
                view.worked(20, {"now": "began"})                                # the next message uses the same spot
                self.assertEqual({self.look(view, window, 20, scale)[:2]}, places)

    def test_every_status_fits_one_line(self):
        view, window = self.bar()
        # The widest names among the tools of Claude Code and of the servers in use.
        names = "ReadMcpResourceDirTool", "AskUserQuestion", "mcp__claude_ai_Gmail__apply_sensitive_message_label"
        for scale in (1.0, 1.25, 1.5, 1.75, 2.0):
            one = self.look(view, window, 0, scale)[:2]
            for state in ("asked", "thinks", "writes", "tool", "wants", "again", "answer", "aborted", "error", "refusal"):
                for is_his, long in itertools.product((False, True), names):
                    view.worked(0, {"now": "began"})
                    if is_his:
                        view.worked(0, {"now": "his"})
                    view.worked(36_000 - 700, {"now": state, "name": long, "count": 12})
                    for at in (36_000 - 700, 36_000):                            # ten hours, and eleven minutes without a sign
                        self.assertEqual(self.look(view, window, at, scale)[:2], one, (scale, state, view.work.line(at)))
            for count in (1, 2, 12):
                view.change(0, waiting=count)
                self.assertEqual(self.look(view, window, 0, scale)[:2], one, (scale, view.waiting_line()))
            view.change(0, waiting=0)

    def test_every_status_of_another_agent_fits_one_line_too(self):
        view, window = self.bar()
        names = "ReadMcpResourceDirTool", "AskUserQuestion"
        view.change(0, agent="Software Architect Two", is_away=True)
        for who, scale in itertools.product(("Unreal", "Software Architect Two"), (1.0, 1.25, 1.5, 1.75, 2.0)):
            view.work = progress.Progress(progress.short(who, progress.WHO_MOST), is_home=False)
            view.change(0, who=view.work.who)
            one = self.look(view, window, 0, scale)[:2]
            for state, tool, is_his in itertools.product(("asked", "thinks", "writes", "tool", "wants", "again", "answer", "aborted", "error", "refusal"), names, (False, True)):
                view.worked(0, {"now": "began"})
                if is_his:
                    view.worked(0, {"now": "his"})
                view.worked(36_000 - 700, {"now": state, "name": tool, "count": 12})
                for at in (36_000 - 700, 36_000):
                    self.assertEqual(self.look(view, window, at, scale)[:2], one, (scale, state, view.work.line(at)))
            for state, task in (("asking", ""), ("working", ""), ("working", "build the whole arena anew")):
                view.change(0, held=talks.held_line(view.work.who, state, task))
                self.assertEqual(self.look(view, window, 0, scale)[:2], one, (scale, view.held))
            view.change(0, held="")
            for count in (1, 12):
                view.change(0, waiting=count)
                self.assertEqual(self.look(view, window, 0, scale)[:2], one, (scale, view.waiting_line()))
            view.change(0, waiting=0)

    def test_whom_he_is_with_and_who_has_the_pc_stand_apart(self):
        for scale, agent, is_away in itertools.product((1.0, 1.5, 2.0), ("Admiral", "Software Architect Two"), (False, True)):
            view, window = self.bar()
            view.change(0, agent=agent, is_away=is_away)
            texts = {}
            for control in ({"state": "running"}, {"state": "running", "owner": "Unreal test"}, {"state": "running", "owner": "Unreal test", "input_begun": False}, {"state": "checking_with_user"}, {"state": "stopped"}, None):
                view.change(0, control=control)
                width, _, shapes = window._layout(scale, False, 0)
                name, pc = [shape for shape in shapes if isinstance(shape, panel.Text)][:2]
                self.assertEqual((name.text, name.colour), (agent, bar._AWAY if is_away else bar._TEXT))
                self.assertEqual(name.left + name.width, width - round(12 * scale))        # always at the same place
                self.assertLess(pc.left + pc.width, name.left)
                texts[pc.colour] = pc.text
            self.assertNotIn(bar._AWAY, texts)                                             # its colour means nothing about the PC

    def test_every_state_of_the_pc_fits_beside_the_longest_name(self):
        """Nothing is cut off: not the longest title, and not a title that is one long word."""
        running = {"state": "running"}
        controls = (running, {**running, "owner": "x", "input_begun": False}, *({**running, "owner": owner, "input_begun": True} for owner in (
            "Unreal test", "Software Architect Two: check the new inventory window in the Unreal editor, all of it", "W" * 300, "W " * 300,
            "Joro: C:/Work/IM/_worktrees/agent-memory-environment/worktree-2/BP_CombatBody_Party")),
            {"state": "stopped"}, {"state": "user_took_over"}, {"state": "checking_with_user"}, None)
        for scale, (agent, is_private), control in itertools.product((1.0, 1.25, 1.5, 1.75, 2.0), (("", False), ("Admiral", False), ("Software Architect Two", True), ("W" * 60, True)), controls):
            view, window = self.bar()
            view.change(0, control=control, agent=agent, is_private=is_private)
            width, _, shapes = window._layout(scale, False, 0)
            texts = [shape for shape in shapes if isinstance(shape, panel.Text)]
            said = next(number for number, shape in enumerate(texts) if shape.text == view.said)
            lines = texts[1 if agent else 0:said]
            edge = texts[0].left if agent else width
            self.assertEqual(texts[0].text.endswith("… · private"), len(agent) == 60)
            colour, words = bar.bridge.describe(control)
            if "WW" not in words and "W W" not in words:
                self.assertLessEqual(len({shape.top for shape in lines}), 9, (scale, agent, words))
            self.assertEqual("".join("".join(shape.text for shape in lines).split()), "".join(words.split()))
            for shape in lines:
                self.assertEqual(shape.colour, bar.COLOURS[colour])
                self.assertLess(shape.left + window._window.wide(shape.text, shape.size, True), edge, (scale, agent, words))
                self.assertLess(shape.top, texts[said].top)

    def test_a_free_or_reserved_pc_takes_one_line_beside_the_usual_name_and_the_widest_age(self):
        for scale, control in itertools.product((1.0, 1.25, 1.5, 1.75, 2.0), ({"state": "running"}, {"state": "running", "owner": "x", "input_begun": False})):
            view, window = self.bar()
            window._wall = lambda: (9 * 60 + 59) * 60.0
            view.change(0, control=control, agent="Admiral", cache=cache.Cache(0, 3600))
            texts = [shape.text for shape in window._layout(scale, False, 0)[2] if isinstance(shape, panel.Text)]
            self.assertEqual(texts[:3], ["Admiral", bar.bridge.describe(control)[1], "9h 59m"], scale)

    def ages(self, view, window, scale=1.0):
        """The age as it is drawn, if it is, with its colour, and everything else that is drawn."""
        height, shapes = window._layout(scale, False, 0)[1:]
        found = [shape for shape in shapes if isinstance(shape, panel.Text) and shape.text == view.age(window._wall())[0]]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None, (height, [shape for shape in shapes if shape not in found])

    def test_the_age_stands_beside_the_name_moves_nothing_and_turns_orange(self):
        wall = [0.0]
        states = {"state": "running"}, {"state": "running", "owner": "Unreal test"}, {"state": "running", "owner": "Unreal test", "input_begun": False}, {"state": "checking_with_user"}, {"state": "stopped"}, None
        for scale, agent, control in itertools.product((1.0, 1.25, 1.5, 1.75, 2.0), ("", "Admiral", "Software Architect", "Software Architect Two"), states):
            view, window = self.bar()
            window._wall = lambda: wall[0]
            view.change(0, agent=agent, control=control)
            view.change(0, cache=cache.Cache(0, 3600))
            wall[0] = 0.0
            without = self.ages(view, window, scale)
            seen = []
            for minutes in (0, 1, 9, 59, 60, 61, 125, 599, 600, 1439, 2000, 60 * 24 * 99):
                wall[0] = minutes * 60.0
                age, rest = self.ages(view, window, scale)
                self.assertEqual(rest, without[1], (scale, agent, control, minutes))
                if age:
                    texts = [shape for shape in rest[1] if isinstance(shape, panel.Text)]
                    name, pc = texts[:2] if agent else (None, texts[0])
                    self.assertEqual(age.colour, bar._COLD if minutes >= 60 else bar._FAINT)
                    self.assertLessEqual(age.left + age.width, name.left if name else round(408 * scale))
                    self.assertLess(pc.left + window._window.wide(pc.text, pc.size, True), age.left)
                    seen.append(minutes)
            self.assertEqual(seen, [1, 9, 59, 60, 61, 125, 599, 600, 1439, 2000, 60 * 24 * 99], (scale, agent, control))

    def test_the_age_is_drawn_anew_and_opens_nothing(self):
        now, drawn = [0.0], []
        view = bar.View(idle_seconds=12)
        window = bar.Window(view, lambda: now[0], wall=lambda: now[0])
        self.addCleanup(window.close)
        window._window.show = lambda *values: drawn.append([shape.text for shape in values[-1] if isinstance(shape, panel.Text)])
        view.change(0, agent="Admiral", said="Hello.", is_writing=True, cache=cache.Cache(0, 3600))
        for now[0] in (0, 30, 59, 60, 61, 119, 120):
            window.draw()
        self.assertEqual([[text for text in texts if text in ("1m", "2m")] for texts in drawn], [[], ["1m"], ["2m"]])
        view.change(120, is_writing=False)
        view.change(200, cache=cache.Cache(200, 3600))
        self.assertTrue(view.is_small(200))

    def test_a_long_question_is_shown_whole_or_not_at_all(self):
        view, window = self.bar()
        view.change(0, agent="Unreal", is_away=True, said="Push it.", reply="A reply. " * 60, instead="Unreal asks something that is too long for the bar.")

        def shown(room, scale=1.0):
            width, height, shapes = window._layout(scale, False, 0, room)
            texts = [shape for shape in shapes if isinstance(shape, panel.Text)]
            for shape in texts:                        # no sign may stand outside, where the window cuts it off
                self.assertLessEqual(shape.left + window._window.wide(shape.text, shape.size, shape.is_bold) * (shape.colour == bar.COLOURS["pink"]), width)
            return height, "".join(shape.text for shape in texts if shape.colour == bar.COLOURS["pink"]), {shape.colour for shape in texts}
        path = "C:/" + "a_folder_without_any_blank/" * 30
        for text, scale in itertools.product(("Bash: git push", path, "one\n\ntwo\n" + "word " * 200, "W" * 900), (1.0, 1.5, 2.0)):
            view.change(0, question=text)
            height, pink, _ = shown(3000, scale)
            self.assertEqual("".join(pink.split()), "".join(text.split()))
            self.assertTrue(view.has_seen())
            self.assertLessEqual(height, 3000)
        view.change(0, question="word " * 900)
        tall = shown(None)[0]
        self.assertEqual(shown(tall)[0], tall)
        height, pink, colours = shown(tall - 1)       # rather without the reply than without a part of the question
        self.assertTrue(view.has_seen() and height < tall and bar._FAINT not in colours)
        height, pink, _ = shown(400)
        self.assertEqual((pink.replace("bar.", "bar. ").split(), view.has_seen()), (view.instead.split(), False))
        self.assertLessEqual(height, 400)
        shown(3000)
        self.assertTrue(view.has_seen())
        view.change(0, question="x" * (bar.WHOLE_MOST + 1))
        began = time.perf_counter()
        shown(10 ** 6)
        self.assertEqual((view.has_seen(), time.perf_counter() - began < 0.5), (False, True))
        view.change(0, question="W " * (bar.WHOLE_MOST // 2 - 1))
        began = time.perf_counter()
        shown(1000)
        self.assertLess(time.perf_counter() - began, 3)
        began = time.perf_counter()
        shown(1000)                                   # kept, because the status draws the bar every second
        self.assertLess(time.perf_counter() - began, 0.2)

    def test_no_blank_of_a_question_can_be_missed(self):
        """Two texts that differ only in blanks make two pictures, also where the bar breaks a line."""
        _, window = self.bar()

        def look(text):
            shapes, tall = window._window.whole(0, 0, 400, agents.visible(text), "#ffffff", 24, True)
            return tall, bar_picture.pixels(window._window, 400, tall, shapes)
        many = "word " * 5
        for one, other in (("a\nx = 1  \ny", "a\nx = 1\ny"), ("x = 1 ", "x = 1"), (" x", "x"), ("a\n x", "a\nx"), ("a\n", "a"), ("a\n \nb", "a\n\nb"), ("a\t", "a"), ("a\t", "a    "),
                           ("rm a b", "rm\u00a0a b"), (f"{many}  word word", f"{many}word word"), ("a  b", "a b")):
            with self.subTest(one=one, other=other):
                self.assertNotEqual(look(one), look(other))

    def test_the_text_box_never_covers_the_question(self):
        view, window = self.bar()
        view.change(0, question="word " * 300, instead="too long")
        height = window._layout(1.0, False, 0, 3000)[1]
        window._layout(1.0, False, 0, height + 50)
        self.assertTrue(view.has_seen())
        view.change(0, is_writing=True)
        window._layout(1.0, False, 0, height + 50)
        self.assertFalse(view.has_seen())
        window._layout(1.0, False, 0, height + bar.BOX_ROOM)
        self.assertTrue(view.has_seen())

    def test_private_stands_with_the_name(self):
        view, window = self.bar()
        view.change(0, agent="Unreal", is_away=True, is_private=True)
        shapes = [shape for shape in window._layout(1.0, False, 0)[2] if isinstance(shape, panel.Text)]
        self.assertEqual((shapes[0].text, shapes[0].colour), ("Unreal · private", bar._AWAY))

    def test_news_from_home_stand_last_and_move_nothing(self):
        view, window = self.bar()
        height, top, _ = self.look(view, window, 0)
        view.change(0, news="Admiral has a new reply")
        after = self.look(view, window, 0)
        self.assertEqual(after[1], top)
        self.assertGreater(after[0], height)

    def test_a_bar_that_opens_again_has_the_empty_spot(self):
        view, window = self.bar()
        before = self.look(view, window, 0)[:2]
        view.worked(0, {"now": "began"})
        view.worked(1, {"now": "error"})
        view.work.forget_end()                                                   # it was the dot meanwhile
        height, top, status = self.look(view, window, 2)
        self.assertEqual(((height, top), status), (before, None))

    def test_an_end_that_the_bar_closed_over_does_not_come_back(self):
        now = [0.0]
        view = bar.View(idle_seconds=12)
        window = bar.Window(view, lambda: now[0])
        self.addCleanup(window.close)
        window._window.show = lambda *_: None                          # stays unseen
        for state in ("began", "his", "error"):
            view.worked(0, {"now": state})
        window.draw()
        self.assertIn("error", view.work.line(5))
        now[0] = 13.0
        window.draw()
        view.change(14, note="Something else.")
        self.assertEqual(view.work.line(14), "")


if __name__ == "__main__":
    unittest.main()
