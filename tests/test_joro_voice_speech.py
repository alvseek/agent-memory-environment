"""joro-voice's speech program, with made-up keys and sound. Opens no microphone, hook or window."""

import array
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

SPEECH = Path(__file__).resolve().parents[1] / "mods/joro-voice/speech"
DRIVEN = Path(__file__).resolve().parent / "joro_voice/driven.py"
sys.path[:0] = [str(SPEECH), str(DRIVEN.parent)]
import agents  # noqa: E402
import apart  # noqa: E402
import bar  # noqa: E402
import bridge  # noqa: E402
import browser  # noqa: E402
import connectors  # noqa: E402
import chime  # noqa: E402
import contract  # noqa: E402
import gesture  # noqa: E402
import journal  # noqa: E402
import listen  # noqa: E402
import pages  # noqa: E402
import progress  # noqa: E402
import settings  # noqa: E402
import sound  # noqa: E402
import talk_key  # noqa: E402
import voice  # noqa: E402
import words  # noqa: E402
import workers  # noqa: E402

SPACE = 0x20
DOWN, UP = 0x0100, 0x0101
CAPS_LOCK = 0x14


def quiet(seconds, level=0, seed=1):
    chance = random.Random(seed)
    return array.array("h", (int(chance.gauss(0, level)) if level else 0 for _ in range(int(sound.RATE * seconds)))).tobytes()


def tone(seconds, level=6000, pitch=140):
    """A buzz with overtones, as a vowel is."""
    step = 2 * math.pi * pitch / sound.RATE
    return array.array("h", (int(level * (math.sin(step * n) + 0.5 * math.sin(2 * step * n)) / 1.5)
                             for n in range(int(sound.RATE * seconds)))).tobytes()


def hasty():
    """The vowel of a quick "stop": too short to be surely a voice, with the hiss of its consonants around it."""
    return quiet(0.08, 900, 5) + tone(0.05) + quiet(0.07, 900, 6)


def numbered(parts):
    """The same sound with a faint number every 20 ms, so that the fake engine finds where a piece belongs."""
    count = 0
    for part in parts:
        samples = array.array("h", part)
        for at in range(0, len(samples), sound.FRAME):
            samples[at], count = count, count + 1
        yield samples.tobytes()


def recorded(*parts):
    take = sound.Take()
    take.add(b"".join(parts))
    return take


class WordsTests(unittest.TestCase):
    def read(self, text):
        return words.interpret(text)

    def test_ordinary_words_are_sent_as_they_are(self):
        for text in ("Open the settings page.", "Don't stop the server.", "Stop the server.", "Do not stop.",
                     "Click on cancel.", "Can you stop everything that runs on port 80?", "The bus stop is empty.",
                     "Never stop.", "Cancel the meeting."):
            with self.subTest(text):
                self.assertEqual(self.read(text), words.Meaning(text=text))

    def test_stop_and_stop_everything(self):
        for text in ("Stop.", "STOP!", "stop", "Stop, stop, stop!", "Please stop.", "Stop it.", "Okay, stop.", "Stop now, please."):
            with self.subTest(text):
                self.assertEqual(self.read(text), words.Meaning(stop="reply"))
        for text in ("Stop everything.", "Please stop everything now!", "stop everything", "Stop. Everything.", "Stop. Stop everything."):
            with self.subTest(text):
                self.assertEqual(self.read(text), words.Meaning(stop="everything"))

    def test_what_follows_a_stop_is_sent_and_what_came_before_is_not(self):
        self.assertEqual(self.read("Stop. Use the other file instead."), words.Meaning("Use the other file instead.", stop="reply"))
        self.assertEqual(self.read("No, no. Stop."), words.Meaning(stop="reply"))

    def test_a_sentence_broken_by_the_engine_is_not_a_stop(self):
        for text in ("Please don't. Stop the server.", "Please don't. Stop.", "You must never... stop.", "Do not. Stop everything."):
            with self.subTest(text):
                self.assertEqual(self.read(text).stop, None)

    def test_cancel_drops_what_came_before(self):
        for text in ("Cancel.", "Open the settings page. Cancel.", "Open the settings page, cancel that.", "Open the... cancel!"):
            with self.subTest(text):
                self.assertEqual(self.read(text), words.Meaning(is_cancelled=True))
        self.assertEqual(self.read("Open the file. Cancel. Open the folder."), words.Meaning("Open the folder."))
        self.assertEqual(self.read("Stop. Delete it. Cancel."), words.Meaning(stop="reply", is_cancelled=True))

    def test_a_cancel_after_a_pause_needs_no_punctuation(self):
        self.assertEqual(words.interpret("Open the settings page cancel", is_last_alone=True), words.Meaning(is_cancelled=True))
        self.assertEqual(words.interpret("Open the settings page and click cancel"), words.Meaning("Open the settings page and click cancel"))

    def test_corrections_are_exact(self):
        known = words.parse("# mine\nHermod: her mod, her mode\nUnreal\nC++ : see plus plus\n\n")
        self.assertEqual(known.correct("Ask her mod. Her  Mode, too."), "Ask Hermod. Hermod, too.")
        self.assertEqual(known.correct("Her model and other mods stay."), "Her model and other mods stay.")
        self.assertEqual(known.correct("I write see plus plus."), "I write C++.")
        self.assertEqual(known.hint, "Hermod, Unreal, C++.")

    def test_the_first_list_holds_the_agreed_names(self):
        known = words.parse((SPEECH.parent / "words.txt").read_text(encoding="utf-8"))
        for name in ("Unreal", "TBPA", "LSGI", "Munnin", "Hermod", "Einherjar"):
            self.assertIn(name, known.hint)
        self.assertEqual(known.correct("her mod"), "Hermod")

    def test_the_list_is_read_again_after_an_edit_and_a_missing_one_is_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "words.txt"
            known = words.WordFile(path)
            self.assertEqual(known.read().hint, "")
            path.write_text("Hermod: her mod", encoding="utf-8-sig")
            self.assertEqual(known.read().correct("her mod"), "Hermod")

    def test_the_mishearings_of_the_first_recording(self):
        known = words.parse((SPEECH.parent / "words.txt").read_text(encoding="utf-8"))
        for heard, meant in {"Munin": "Munnin", "Monin": "Munnin", "and hire yar": "Einherjar", "and higher yar": "Einherjar",
                             "Hire yar": "Einherjar", "energy yar": "Einherjar", "and hire-yarr": "Einherjar", "nheryar": "Einherjar"}.items():
            with self.subTest(heard):
                self.assertEqual(known.correct(f"Ask {heard}, please."), f"Ask {meant}, please.")
        for ordinary in ("Her model is better than her module.", "We hire yarn makers and hire young people.", "Install the hair mod for the game.",
                         "The energy yard is higher yardage.", "Hire her, and hire him.", "Money in the bank.", "Her modern and hire yearly plans."):
            with self.subTest(ordinary):
                self.assertEqual(known.correct(ordinary), ordinary)

    def test_a_meaning_tells_how_often_he_said_stop_and_what_it_dropped(self):
        meaning = self.read("Open the map. Stop. Close it. Stop.")
        self.assertEqual((meaning.stops, meaning.dropped), (2, "Open the map. Close it."))
        self.assertEqual(self.read("Open the map. Cancel.").dropped, "")
        self.assertTrue(self.read("Cancel. Open the door.").has_cancel)

    def test_which_words_get_a_second_look(self):
        for text, expected in (("Then.", True), ("Job", True), ("Thank then", True), ("Stop.", False), ("Cancel.", False), ("Yes.", False),
                               ("Okay.", False), ("Open the map.", False), ("", False)):
            with self.subTest(text):
                self.assertEqual(words.needs_second_look(text), expected)

    def test_a_second_look_can_only_find_a_command(self):
        self.assertEqual(words.second_choice("Then.", "Stop.", 0.4), "Stop.")
        self.assertEqual(words.second_choice("Pencil.", "Cancel.", 0.4), "Cancel.")
        for second in ("Then.", "Top.", "", "Stop the server."):
            self.assertEqual(words.second_choice("Then.", second, 0.4), "Then.")

    def test_stop_everything_is_too_long_for_a_short_sound(self):
        self.assertEqual(words.second_choice("Then.", "Stop everything.", 0.3), "Then.")
        self.assertEqual(words.second_choice("Up everything.", "Stop everything.", 0.9), "Stop everything.")

    def test_yes_and_no(self):
        self.assertEqual([words.yes_or_no(text) for text in ("Yes.", "Yes, please.", "No!", "No, sorry.", "Yes, open it.", "Now.")],
                         [True, True, False, False, None, None])

    def test_seams_lose_and_double_nothing(self):
        self.assertEqual(words.join("the boss is moving too fast when the pla", "too fast when the players come"),
                         "the boss is moving too fast when the players come")
        self.assertEqual(words.join("Wait until it is loaded.", "Then start."), "Wait until it is loaded. Then start.")
        self.assertEqual(words.join("one two three", "seven eight", is_overlap=True), "one two three seven eight")
        self.assertEqual(words.join("", "Hello."), "Hello.")
        self.assertEqual(words.join("Stop.", "Stop.", is_overlap=False), "Stop. Stop.")


class KeyTests(unittest.TestCase):
    def setUp(self):
        self.seen, self.now = [], 0.0
        self.is_down = lambda code: True
        self.key = talk_key.KeyRule(CAPS_LOCK, lambda at, to_box: self.seen.append(("edit" if to_box else "down", at)),
                                    lambda at: self.seen.append(("up", at)), lambda: self.seen.append("read"),
                                    clock=lambda: self.now, is_down=lambda code: self.is_down(code))

    def press(self, message, at=None, key=CAPS_LOCK, tag=0):
        self.now = self.now if at is None else at
        return self.key.handle(key, message, tag)

    def test_the_key_is_caught_whole_and_reported_once_so_capitals_never_switch(self):
        caught = [self.press(message, at) for message, at in ((DOWN, 1), (DOWN, 1.5), (DOWN, 1.53), (UP, 2))]
        self.assertEqual((caught, self.seen), ([True] * 4, [("down", 1), ("up", 2)]))

    def test_every_other_key_passes_also_while_it_is_held(self):
        self.press(DOWN)
        self.assertFalse(any(self.press(message, key=key) for key in (0x41, 0xA3, 0x11) for message in (DOWN, UP)))
        self.assertEqual(len(self.seen), 1)

    def test_what_the_agent_or_this_program_sends_passes(self):
        self.assertFalse(self.press(DOWN, tag=talk_key.BRIDGE_TAG) or self.press(UP, tag=talk_key.BRIDGE_TAG))
        self.assertEqual(self.seen, [])

    def test_a_release_whose_press_an_app_saw_passes(self):
        self.assertFalse(self.press(UP))
        self.assertEqual(self.seen, [])

    def test_with_alt_held_it_arrives_as_another_message(self):
        self.assertTrue(self.press(0x0104) and self.press(0x0105))
        self.assertEqual(len(self.seen), 2)

    def test_after_a_lost_release_the_next_press_counts(self):
        self.press(DOWN, 1)
        self.press(DOWN, 1.5)
        self.assertTrue(self.press(DOWN, 9))
        self.assertEqual(self.seen, [("down", 1), ("down", 9)])

    def test_with_ctrl_it_reads_and_starts_no_listening(self):
        for ctrl in (0xA2, 0xA3):
            with self.subTest(ctrl):
                self.seen.clear()
                self.assertFalse(self.press(DOWN, key=ctrl))   # the modifier itself is the app's, whole
                caught = [self.press(message, at) for message, at in ((DOWN, 1), (DOWN, 1.5), (UP, 2))]
                self.assertFalse(self.press(UP, key=ctrl))
                self.assertEqual((caught, self.seen), ([True] * 3, ["read"]))
                self.press(DOWN, 5)
                self.press(UP, 6)
                self.assertEqual(self.seen[1:], [("down", 5), ("up", 6)])

    def test_with_alt_he_types_and_starts_no_listening(self):
        written = []
        key = talk_key.KeyRule(CAPS_LOCK, lambda at, to_box: self.seen.append("down"), lambda at: self.seen.append("up"), lambda: self.seen.append("read"),
                               clock=lambda: self.now, is_down=lambda code: self.is_down(code), on_write=lambda: written.append(1),
                               on_shift=lambda: self.seen.append("shift"))
        for alt in (0xA4, 0xA5):
            self.assertFalse(key.handle(alt, 0x0104, 0))            # Alt itself is the app's, whole
            caught = [key.handle(CAPS_LOCK, message, 0) for message in (0x0104, 0x0104, 0x0105)]
            self.assertFalse(key.handle(0xA0, DOWN, 0) or key.handle(0xA0, UP, 0) or key.handle(alt, UP, 0))
            self.assertEqual(caught, [True] * 3)
        self.assertEqual((written, self.seen), ([1, 1], []))
        key.handle(CAPS_LOCK, DOWN, 0)                              # alone it talks, as always
        key.handle(CAPS_LOCK, UP, 0)
        self.assertEqual((written, self.seen), ([1, 1], ["down", "up"]))
        key.handle(0xA4, 0x0104, 0)
        self.is_down = lambda code: False                           # Alt was let go while Windows showed a secure screen
        key.handle(CAPS_LOCK, DOWN, 0)
        self.assertEqual((len(written), self.seen[-1]), (2, "down"))

    def with_stop(self, code=CAPS_LOCK):
        def note(name):
            return lambda *_: self.seen.append(name)
        self.seen.clear()
        self.now += 10
        self.held = set()                                # what Windows knows: only keys that were not caught
        self.key = talk_key.KeyRule(code, note("down"), note("up"), note("read"), clock=lambda: self.now, is_down=lambda code: code in self.held,
                                    on_shift=note("shift"), on_write=note("write"), on_stop=note("stop"))

    def play(self, *events, after=0.1):
        """Presses and releases, each as a key and whether it goes down. Answers what the app gets."""
        passed = []
        for code, is_press in events:
            self.now += after
            if not self.key.handle(code, DOWN if is_press else UP, 0):
                (self.held.add if is_press else self.held.discard)(code)
                passed.append((code, is_press))
        return passed

    def test_space_while_the_key_is_held_stops_once_and_no_app_sees_it(self):
        key, space = (CAPS_LOCK, True), (SPACE, True)
        for last in (((SPACE, False), (CAPS_LOCK, False)), ((CAPS_LOCK, False), space, space, (SPACE, False))):
            with self.subTest(last):
                self.with_stop()
                self.assertEqual(self.play(key, key, *[space] * 50, *last), [])
                self.assertEqual(self.seen, ["down", "stop", "up"])
                self.assertEqual(self.play(space, space, (SPACE, False)), [space, space, (SPACE, False)])        # typing
                self.play(key, (CAPS_LOCK, False))
                self.assertEqual(self.seen[3:], ["down", "up"])

    def test_each_tap_of_space_is_a_stop_however_long_the_key_is_held(self):
        self.with_stop()
        self.play((CAPS_LOCK, True), (0xA0, True), (0xA0, False))             # from now on the held key repeats no more
        for _ in range(3):
            self.assertEqual(self.play((SPACE, True), (SPACE, False), after=30), [])
        self.assertEqual(self.seen, ["down", "shift", "stop", "stop", "stop"])

    def test_space_first_stops_too_and_the_app_gets_its_release_but_no_more_repeats(self):
        key, space = (CAPS_LOCK, True), (SPACE, True)
        for between in (((CAPS_LOCK, False), space, (SPACE, False)), ((SPACE, False), (CAPS_LOCK, False))):
            with self.subTest(between):
                self.with_stop()
                self.assertEqual(self.play(space, space, key, key, space, space, *between), [space, space, (SPACE, False)])
                self.assertEqual(self.seen[0], "stop")
                self.assertEqual(self.seen.count("stop"), 1)
                self.assertNotIn("down", self.seen)
                self.assertFalse(self.key.has_space)
        self.seen.clear()
        self.play(key, (CAPS_LOCK, False))
        self.assertEqual(self.seen, ["down", "up"])

    def test_a_space_that_is_not_down_any_more_or_is_the_agents_is_none(self):
        self.with_stop()
        self.play((SPACE, True), (SPACE, False), (CAPS_LOCK, True), (CAPS_LOCK, False), after=0.01)
        self.assertEqual(self.seen, ["down", "up"])
        self.with_stop()
        self.play((SPACE, True))
        self.held.clear()                                                    # let go while Windows showed a secure screen
        self.play((CAPS_LOCK, True), (SPACE, True), (SPACE, False), (CAPS_LOCK, False))
        self.assertEqual(self.seen, ["down", "stop", "up"])                   # by the second one, which is new
        self.with_stop()
        self.assertFalse(self.key.handle(SPACE, DOWN, talk_key.BRIDGE_TAG))
        self.held.add(SPACE)
        self.play((CAPS_LOCK, True))
        self.assertFalse(self.key.handle(SPACE, DOWN, talk_key.BRIDGE_TAG) or self.key.handle(SPACE, UP, talk_key.BRIDGE_TAG))
        self.assertEqual(self.seen, ["down"])

    def test_typing_after_a_lost_release_of_the_key_stops_nothing(self):
        self.with_stop()
        self.play((CAPS_LOCK, True))                                         # its release never came
        self.now += 3
        typed = [(code, is_press) for code in (0x41, SPACE, 0x42, SPACE) for is_press in (True, False)]
        self.assertEqual(self.play(*typed), typed)
        self.assertEqual(self.seen, ["down"])

    def test_typing_right_after_a_lost_release_ends_it_with_the_first_other_key(self):
        def tap(*codes):
            return [(code, is_press) for code in codes for is_press in (True, False)]
        for first, stops in (((0x41,), 0), ((0xA0, 0x41), 0), ((SPACE, 0x41), 1)):
            with self.subTest(first):
                self.with_stop()
                self.play((CAPS_LOCK, True))                                 # its release never came
                self.play(*tap(*first))
                typed = tap(SPACE, 0x42, SPACE)
                self.assertEqual(self.play(*typed), typed)
                self.now += 60
                self.assertEqual(self.play(*tap(SPACE)), tap(SPACE))
                self.assertEqual(self.seen.count("stop"), stops)
                self.play((CAPS_LOCK, True), (SPACE, True))                  # and the next press is a whole one again
                self.assertEqual(self.seen.count("stop"), stops + 1)

    def test_a_caught_space_stays_caught_when_another_key_ends_it(self):
        self.with_stop()
        self.assertEqual(self.play((CAPS_LOCK, True), (SPACE, True), (0x41, True), (SPACE, True), (SPACE, False), (0x41, False)), [(0x41, True), (0x41, False)])
        self.assertEqual((self.seen, self.key.has_space), (["down", "stop"], False))
        self.assertEqual(self.play((SPACE, True), (SPACE, False), (CAPS_LOCK, False)), [(SPACE, True), (SPACE, False)])
        self.assertEqual(self.seen, ["down", "stop", "up"])

    def test_with_ctrl_shift_or_alt_it_stops_too(self):
        for code, first in ((0xA2, "read"), (0xA4, "write"), (0xA0, "down")):
            with self.subTest(code):
                self.with_stop()
                self.play((code, True), (CAPS_LOCK, True), (SPACE, True))
                self.assertEqual(self.seen, [first, "stop"])
                self.with_stop()
                self.play((code, True), (SPACE, True), (CAPS_LOCK, True), (SPACE, True))
                self.assertEqual(self.seen, ["stop"])

    def test_ctrl_and_alt_together_read(self):
        """Right Alt is both on some keyboards."""
        self.press(DOWN, key=0xA2)
        self.press(0x0104, key=0xA5)
        self.press(DOWN, 1)
        self.assertEqual(self.seen, ["read"])

    def test_with_shift_the_words_go_into_the_text_box(self):
        self.press(DOWN, key=0xA0)
        self.assertTrue(self.press(DOWN, 1))
        self.press(UP, key=0xA0)     # he may let go of Shift at once
        self.assertTrue(self.press(UP, 2))
        self.assertEqual(self.seen, [("edit", 1), ("up", 2)])

    def test_a_shift_that_comes_after_the_key_is_told(self):
        shifts = []
        key = talk_key.KeyRule(CAPS_LOCK, lambda at, to_box: None, lambda at: None, lambda: None, on_shift=lambda: shifts.append(1))
        key.handle(0xA0, DOWN, 0)                            # he types a capital letter
        key.handle(0xA0, UP, 0)
        key.handle(CAPS_LOCK, DOWN, 0)
        key.handle(0xA0, DOWN, talk_key.BRIDGE_TAG)          # the agent does
        self.assertEqual(shifts, [])
        self.assertFalse(key.handle(0xA0, DOWN, 0))
        self.assertEqual(shifts, [1])
        key.handle(CAPS_LOCK, UP, 0)
        key.handle(0xA0, DOWN, 0)
        self.assertEqual(shifts, [1])

    def test_the_agents_modifiers_do_not_count(self):
        self.press(DOWN, key=0xA0, tag=talk_key.BRIDGE_TAG)  # it types a capital letter
        self.press(DOWN, 1)
        self.assertEqual(self.seen, [("down", 1)])

    def test_a_modifier_whose_release_was_missed_does_not_count(self):
        self.press(DOWN, key=0xA2)
        self.is_down = lambda code: False                    # let go while Windows showed a secure screen
        self.press(DOWN, 1)
        self.assertEqual(self.seen, [("down", 1)])

    def test_a_modifier_that_is_the_talk_key_itself_is_not_one(self):
        key = talk_key.KeyRule(0xA3, lambda at, to_box: self.seen.append(to_box), lambda at: None, lambda: self.seen.append("read"),
                               clock=lambda: 1.0, is_down=lambda code: True)
        self.assertTrue(key.handle(0xA3, DOWN, 0) and key.handle(0xA3, UP, 0))
        self.assertEqual(self.seen, [False])

    def test_the_names_are_those_of_the_bridge(self):
        self.assertEqual([talk_key.code_of(name) for name in ("capslock", "CapsLock", "ctrlright", "altright", "f13")],
                         [CAPS_LOCK, CAPS_LOCK, 0xA3, 0xA5, 0x7C])
        self.assertEqual([talk_key.spoken_name(name) for name in ("capslock", "ctrlright", "f13")], ["Caps Lock", "right Ctrl", "F13"])
        for wrong in ("space", "ctrl", ""):
            with self.assertRaises(ValueError):
                talk_key.code_of(wrong)

    def test_capitals_are_switched_off_with_the_bridges_own_mark(self):
        light, sent = [True], []

        def send(code, is_up, tag):
            sent.append((code, is_up, tag))
            if is_up:
                light[0] = False
        self.assertTrue(talk_key.switch_capitals_off(lambda: light[0], send))
        self.assertEqual(sent, [(CAPS_LOCK, False, talk_key.BRIDGE_TAG), (CAPS_LOCK, True, talk_key.BRIDGE_TAG)])
        self.assertFalse(any(self.key.handle(code, UP if is_up else DOWN, tag) for code, is_up, tag in sent))
        sent.clear()
        self.assertTrue(talk_key.switch_capitals_off(lambda: False, send))
        self.assertEqual((sent, self.seen), ([], []))
        self.assertFalse(talk_key.switch_capitals_off(lambda: True, lambda *_: None))


class FakeTake:
    def __init__(self):
        self.calls, self.quiet, self.is_command, self.why = [], 0.0, False, None

    def start(self):
        self.calls.append("start")

    def end(self, purpose, why):
        self.calls.append(purpose)
        self.why = why

    def keep(self):
        self.calls.append("keep after all")

    def silence(self):
        return self.quiet, self.is_command


class StructureTests(unittest.TestCase):
    def test_the_key_that_is_sent_has_the_layout_windows_wants(self):
        import windows
        key = windows._KeyInput
        self.assertEqual((windows.ctypes.sizeof(key), key.code.offset, key.flags.offset, key.tag.offset), (40, 8, 12, 24))


class GestureTests(unittest.TestCase):
    """Hold and tap. `keep` ends the listening without sending."""

    def setUp(self):
        self.take, self.unsent, self.sent = FakeTake(), False, []
        self.talk = gesture.Gesture(self.take, settings.Settings(), lambda: self.unsent,
                                    lambda to_box: self.sent.append("box" if to_box else "unsent"))

    def press(self, at, seconds):
        self.talk.down(at)
        self.talk.up(at + seconds)

    def test_a_hold_records_from_the_press_and_sends_at_the_release(self):
        self.talk.down(1)
        self.assertEqual((self.take.calls, self.talk.mode), (["start"], "pressed"))
        self.talk.tick(1.5)
        self.assertEqual(self.talk.mode, "hold")
        self.talk.up(2)
        self.assertEqual((self.take.calls, self.talk.mode), (["start", "send"], None))

    def test_a_tap_records_from_the_press_until_the_next_tap(self):
        self.press(1, 0.15)
        self.assertEqual((self.take.calls, self.talk.mode), (["start"], "tap"))
        self.talk.tick(8)
        self.talk.down(9)  # ends at the press, so that the click of the key is not recorded
        self.assertEqual((self.take.calls, self.talk.mode), (["start", "send"], None))
        self.talk.up(9.8)
        self.assertEqual((self.take.calls, self.talk.mode), (["start", "send"], None))
        self.press(10, 0.1)
        self.assertEqual(self.talk.mode, "tap")

    def test_shift_at_the_first_or_the_last_press_sends_to_the_text_box(self):
        self.talk.down(1, to_box=True)
        self.talk.up(2)
        self.assertEqual(self.take.calls, ["start", "edit"])
        for first, last, purpose in ((True, False, "edit"), (False, True, "edit"), (False, False, "send")):
            with self.subTest(first=first, last=last):
                self.take.calls.clear()
                self.talk.down(5, to_box=first)
                self.talk.up(5.1)
                self.assertEqual(self.talk.to_box, first)
                self.talk.down(9, to_box=last)
                self.talk.up(9.1)
                self.assertEqual(self.take.calls, ["start", purpose])

    def test_shift_during_a_hold_sends_to_the_text_box(self):
        self.talk.down(1)
        self.talk.shift()
        self.talk.up(2)
        self.assertEqual(self.take.calls, ["start", "edit"])

    def test_shift_while_he_types_after_a_tap_changes_nothing(self):
        self.press(1, 0.1)
        self.talk.shift()
        self.press(5, 0.1)
        self.assertEqual(self.take.calls, ["start", "send"])

    def test_shift_does_not_stay_for_the_next_listening(self):
        self.talk.down(1, to_box=True)
        self.talk.up(2)
        self.press(5, 1)
        self.assertEqual(self.take.calls, ["start", "edit", "start", "send"])

    def test_shift_and_a_tap_put_what_was_kept_into_the_text_box(self):
        self.unsent = True
        self.talk.down(1, to_box=True)
        self.talk.up(1.1)
        self.assertEqual((self.take.calls, self.sent), (["start", "drop"], ["box"]))

    def test_the_limit_between_the_two_is_a_setting(self):
        self.talk = gesture.Gesture(self.take, settings.Settings(tap_seconds=0.6), lambda: False, lambda to_box: None)
        self.press(1, 0.5)
        self.assertEqual(self.talk.mode, "tap")

    def test_a_pause_after_a_tap_ends_nothing_however_long(self):
        self.press(1, 0.1)
        self.take.quiet = 1500
        self.assertIsNone(self.talk.tick(1501))
        self.assertEqual(self.talk.mode, "tap")
        self.talk.down(1600)
        self.assertEqual((self.take.calls, self.take.why), (["start", "send"], gesture.TAP))

    def test_a_silence_ends_it_and_sends_nothing_when_he_set_one(self):
        self.talk = gesture.Gesture(self.take, settings.Settings(tap_silence_seconds=10), lambda: False, lambda to_box: None)
        self.press(1, 0.1)
        self.take.quiet = 9.9
        self.assertIsNone(self.talk.tick(20))
        self.take.quiet = 10
        self.talk.tick(21)
        self.assertEqual((self.take.calls, self.talk.mode, self.take.why), (["start", "keep"], None, gesture.SILENCE))

    def test_silence_does_not_end_a_hold(self):
        self.talk.down(1)
        self.take.quiet = 60
        self.talk.tick(61)
        self.assertEqual(self.talk.mode, "hold")

    def test_after_a_spoken_command_a_shorter_silence_is_enough(self):
        self.press(1, 0.1)
        self.take.quiet, self.take.is_command = gesture.AFTER_COMMAND, True
        self.talk.tick(9)
        self.assertEqual((self.take.calls, self.take.why), (["start", "keep"], gesture.COMMAND))

    def test_long_talk_after_a_tap_goes_on_where_a_held_key_counts_as_stuck(self):
        self.press(1, 0.1)
        self.talk.tick(1700)
        self.assertEqual(self.talk.mode, "tap")
        self.assertIn("30 minutes", self.talk.tick(1900))  # half an hour: ended, but kept
        self.assertEqual((self.take.calls, self.take.why), (["start", "keep"], gesture.LIMIT))
        self.talk.down(2000)
        self.assertIn("stuck", self.talk.tick(2181))
        self.assertEqual((self.take.calls, self.take.why), (["start", "keep", "start", "keep"], gesture.STUCK))
        self.talk.up(2200)  # the late release does nothing
        self.assertIsNone(self.talk.mode)

    def test_a_tap_sends_what_was_kept_and_a_hold_adds_to_it(self):
        self.unsent = True
        self.press(1, 0.1)
        self.assertEqual((self.take.calls, self.sent, self.talk.mode), (["start", "drop"], ["unsent"], None))
        self.press(5, 1)
        self.assertEqual((self.take.calls[2:], self.sent), (["start", "send"], ["unsent"]))

    def test_a_press_after_a_lost_release_ends_the_hold_and_keeps_it(self):
        self.talk.down(1)
        self.talk.tick(5)
        self.talk.down(9)
        self.assertEqual((self.take.calls, self.talk.mode), (["start", "keep"], None))

    def test_a_microphone_that_fails_ends_it_and_keeps_what_was_heard(self):
        self.press(1, 0.1)
        self.talk.fail(gesture.MICROPHONE)
        self.talk.fail(gesture.ENGINE)
        self.assertEqual((self.take.calls, self.talk.mode, self.take.why), (["start", "keep"], None, gesture.MICROPHONE))

    def test_a_stop_during_a_press_keeps_what_was_said_and_the_next_press_begins_anew(self):
        for seconds in (0.1, 1):
            self.take.calls.clear()
            self.talk.down(1)
            self.talk.tick(1 + seconds)
            self.talk.stop()
            self.talk.stop()                                   # a second tap of Space
            self.talk.up(3)
            self.assertEqual((self.take.calls, self.take.why, self.talk.mode), (["start", "keep"], gesture.STOP, None))
        self.assertNotIn(gesture.STOP, gesture.NOT_HIS)
        self.talk.down(5)
        self.assertEqual((self.take.calls[2:], self.talk.mode), (["start"], "pressed"))

    def test_a_stop_in_the_press_that_ends_a_tapped_listening_keeps_it(self):
        self.press(1, 0.1)
        self.talk.stop()                                       # Space came first: the press of the key is not told
        self.assertEqual((self.take.calls, self.talk.mode), (["start"], "tap"))
        self.talk.down(5)
        self.assertTrue(self.talk.is_ending)
        self.talk.stop()
        self.assertEqual((self.take.calls, self.talk.is_ending), (["start", "send", "keep after all"], False))
        self.talk.up(6)
        self.talk.stop()
        self.assertEqual(len(self.take.calls), 3)

    def test_a_tap_that_never_ends_is_a_stuck_key(self):
        self.press(1, 0.1)
        self.talk.down(5)
        self.assertIsNone(self.talk.tick(6))
        self.assertIn("stuck", self.talk.tick(5 + 181))
        self.assertEqual((self.take.calls[-1], self.talk.is_ending), ("keep after all", False))

    def test_what_he_did_himself_is_told_apart_from_what_he_did_not(self):
        self.press(1, 1)
        self.assertEqual(self.take.why, gesture.LET_GO)
        self.unsent = True
        self.press(5, 0.1)
        self.assertEqual(self.take.why, gesture.FOR_KEPT)
        self.assertFalse({gesture.LET_GO, gesture.FOR_KEPT, gesture.TAP, gesture.COMMAND} & gesture.NOT_HIS)
        self.talk.down(9)
        self.talk.down(20)  # the release was lost; he means to begin, and it ends
        self.assertIn(self.take.why, gesture.NOT_HIS)


class EndTests(unittest.TestCase):
    """What happens when a listening ends: the sound and the line in the file."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "voice/listening.log"

    def lines(self):
        return [json.loads(line) for line in self.file.read_text(encoding="utf-8").splitlines()]

    def test_it_is_not_heard_as_a_voice_also_with_an_echo_and_in_any_loudness(self):
        said = chime.samples()
        self.assertLess(len(said) / sound.RATE, 0.4)
        for loudness in (1, 0.2, 0.05):
            for echo in (0, 60, 133):
                heard = array.array("h", (int(loudness * (each + (said[n - echo] / 2 if echo and n >= echo else 0))) for n, each in enumerate(said)))
                with self.subTest(loudness=loudness, echo=echo):
                    self.assertFalse(recorded(quiet(0.2, 20), heard.tobytes(), quiet(0.5, 20)).has_speech())

    def test_a_tone_would_have_been(self):
        self.assertTrue(recorded(quiet(0.2, 20), tone(0.2, 3000, 880), quiet(0.5, 20)).has_speech())

    def end(self, why, **options):
        """Runs the program's own end of a listening; answers whether it made a sound."""
        played, before = [], chime.play
        chime.play = lambda: played.append(self.is_open)
        self.addCleanup(setattr, chime, "play", before)
        program = voice.Program(settings.Settings(journal_file=str(self.file), **options), None)
        program._conversation = type("Conversation", (), {"ended": lambda *_: None})()
        program._listener = type("Listener", (), {"since_voice": lambda _: 12.34, "release": lambda *_, **__: None, "write": lambda *_: None})()
        self.is_open = True
        program._recording = type("Recording", (), {"stop": lambda _: setattr(self, "is_open", False)})()
        program._began = time.monotonic() - 60
        program.end("keep", why)
        return played

    def test_a_sound_only_when_he_did_not_end_it_and_after_the_microphone_has_closed(self):
        for why in (gesture.LIMIT, gesture.STUCK, gesture.MICROPHONE, gesture.ENGINE, gesture.SILENCE):
            self.assertEqual(self.end(why), [False])
            self.assertEqual(self.end(why, end_sound=False), [])
        for why in (gesture.TAP, gesture.LET_GO, gesture.COMMAND, gesture.FOR_KEPT, gesture.STOP):
            self.assertEqual(self.end(why), [])

    def test_why_and_when_is_written_down_and_nothing_else(self):
        self.end(gesture.LIMIT)
        line, = self.lines()
        self.assertRegex(line.pop("at"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]")
        self.assertEqual(line, {"why": "limit", "words": "keep", "lasted": 60.0, "since_voice": 12.3})

    def test_the_file_stays_small_and_one_that_cannot_be_written_disturbs_nothing(self):
        book = journal.Journal(self.file)
        for number in range(2000):
            book.ended(f"tap {number}", "send", 1, None)
        self.assertLess(self.file.stat().st_size, 110_000)
        self.assertEqual((self.lines()[-1]["why"], self.lines()[-1]["since_voice"]), ("tap 1999", None))
        journal.Journal(self.file.parent).ended("tap", "send", 1, 1)


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.work = progress.Progress()

    def told(self, now, state, **more):
        self.work.told(now, {"now": state, **more})
        return self.work.line(now)

    def test_from_his_words_to_the_end(self):
        self.assertEqual((self.work.line(0), self.work.is_well(0)), ("", False))
        self.assertEqual(self.told(100, "began", seconds=0), "Waiting for Claude · 0:00")
        self.assertEqual(self.told(100, "his"), "Your message is in the conversation. Waiting for Claude · 0:00")
        self.assertEqual(self.told(102, "asked"), "Your message is in the conversation. Waiting for Claude · 0:02")
        self.assertEqual(self.told(104, "thinks"), "Claude thinks · 0:04")
        self.assertEqual(self.told(170, "writes"), "Claude writes · 1:10")
        self.assertEqual(self.told(171, "tool", name="Bash", count=1), "Claude runs Bash · 1:11")
        self.assertEqual(self.told(171, "tool", name="Bash", count=3), "Claude runs Bash and 2 more · 1:11")
        self.assertTrue(self.work.is_well(171 + 3600))                # a tool may take long, and it does run
        self.assertEqual(self.work.line(171 + 3600), "Claude runs Bash and 2 more · 1:01:11")
        self.assertEqual(self.told(3800, "answer"), "The reply is complete, after 1:01:40")
        self.assertEqual((self.work.is_running, self.work.is_well(3800)), (False, False))

    def test_a_good_end_fades_and_the_others_stay(self):
        for state in ("answer", "aborted", "error", "refusal"):
            self.told(0, "began")
            line = self.told(10, state)
            seen = [(now, self.work.line(now) == line, round(self.work.faded(now), 2)) for now in (15, 15.5, 15.9, 16, 999)]
            if state == "answer":
                self.assertEqual(seen, [(15, True, 0), (15.5, True, 0.5), (15.9, True, 0.9), (16, False, 1), (999, False, 1)])
            else:
                self.assertEqual(seen, [(now, True, 0) for now in (15, 15.5, 15.9, 16, 999)])
            self.work.forget_end()
            self.assertEqual(self.work.line(11), "")
        self.told(0, "began")
        self.work.forget_end()                                        # a reply that goes on is not forgotten
        self.assertTrue(self.work.is_running)

    def test_silence_is_named_with_its_length_and_nothing_moves(self):
        for state in ("asked", "thinks", "writes"):
            self.told(0, "began")
            self.told(10, state)
            self.assertTrue(self.work.is_well(24.9))
            self.assertNotIn("No sign", self.work.line(24.9))
            self.assertFalse(self.work.is_well(25))
            self.assertIn(". No sign for 0:15 · 0:25", self.work.line(25))
            self.told(30, state)
            self.assertTrue(self.work.is_well(30))

    def test_a_failed_request_names_what_it_can_be(self):
        self.told(0, "began")
        self.told(0, "his")
        line = self.told(1, "again", count=1)
        self.assertEqual(line, "No internet, or Claude is overloaded. Trying again (1) · 0:01")
        self.assertIn("Trying again (4)", self.told(5, "again", count=4))
        self.assertFalse(self.work.is_well(5))
        self.assertIn("Your message is in the conversation", self.told(9, "asked"))  # nothing came from Claude yet
        self.assertIn("error", self.told(9, "error"))

    def test_silence_after_his_message_still_says_that_it_is_in(self):
        self.told(0, "began")
        self.told(0, "his")
        self.assertEqual(self.work.line(20), "Your message is in. No sign for 0:20 · 0:20")

    def test_names_of_tools_are_short(self):
        self.assertEqual([progress.tool_name(name) for name in ("Bash", "mcp__munnin__get_memory", "mcp__claude_ai_Docs__apply_sensitive_label")],
                         ["Bash", "get_memory", "apply_sensitive_l…"])

    def test_a_tool_that_does_not_begin_may_wait_for_him(self):
        self.told(0, "began")
        self.assertEqual(self.told(1, "wants", name="Bash", count=1), "Claude works · 0:01")
        self.told(3, "wants", name="Bash", count=1)
        self.assertEqual(self.work.line(4), "Bash waits. Look at Claude's panel · 0:04")

    def test_news_of_a_turn_that_nobody_knows_of_shows_nothing(self):
        for state in ("thinks", "his", "answer", "again"):
            self.assertEqual(self.told(0, state), "")
        self.assertEqual(self.told(50, "began", seconds=30), "Waiting for Claude · 0:30")   # voice was switched on in the middle
        self.told(60, "answer")
        self.told(61, "thinks")
        self.assertFalse(self.work.is_running)

    def test_the_bar_stays_open_while_he_waits_and_only_then(self):
        view = bar.View(idle_seconds=12, reply_seconds=60)
        view.worked(0, {"now": "began"})
        view.worked(1, {"now": "thinks"})
        self.assertTrue(view.is_small(20))                            # he typed it in Claude's own panel
        view.worked(21, {"now": "his"})
        view.change(30, reply="I look first.")                        # said between two tools
        view.worked(31, {"now": "tool", "name": "Bash", "count": 1})
        self.assertFalse(view.is_small(5000))
        self.assertIsNotNone(view.ring(5000))
        view.worked(5000, {"now": "error"})
        self.assertEqual((view.is_small(5011), view.is_small(5013), view.ring(5001)), (False, True, None))

    def test_it_is_looked_at_often_only_while_something_moves(self):
        view = bar.View(idle_seconds=12, reply_seconds=60)
        for now, state in ((0, "began"), (0, "his"), (1, "thinks")):
            view.worked(now, {"now": state})
        self.assertEqual((view.pace(2), view.pace(20)), (0.125, 0.25))  # the ring turns; no sign, and it stands still
        view.change(30, reply="**Done**.")
        view.worked(30, {"now": "answer"})
        self.assertEqual([view.pace(now) for now in (31, 35.5, 36, 89, 91)], [0.25, 0.05, 0.25, 0.25, 0.25])
        self.assertEqual((view.is_small(89), view.is_small(91)), (False, True))   # the reply keeps its minute


class ListeningSettingsTests(unittest.TestCase):
    def load(self, **given):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text(json.dumps(given), encoding="utf-8")
            return settings.load(path)

    def test_a_pause_ends_nothing_unless_he_wants_it_and_the_old_name_is_ignored(self):
        self.assertEqual(self.load().tap_silence_seconds, 0)
        self.assertEqual(self.load(silence_seconds=10).tap_silence_seconds, 0)
        self.assertEqual(self.load(tap_silence_seconds=0).tap_silence_seconds, 0)
        self.assertEqual(self.load(tap_silence_seconds=8).tap_silence_seconds, 8)

    def test_values_that_cannot_be_used(self):
        self.assertFalse(self.load(end_sound=False).end_sound)
        for bad in ({"tap_silence_seconds": -1}, {"tap_silence_seconds": True}, {"idle_seconds": 0}, {"end_sound": 1}, {"end_sound": "no"}, {"talk_key": 3}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.load(**bad)


class SoundTests(unittest.TestCase):
    def test_silence_noise_and_clicks_are_not_speech(self):
        clicks = b"".join(quiet(0.2, 40, n) + quiet(0.01, 9000, n) for n in range(8))
        for name, take in {"silence": recorded(quiet(2)), "faint": recorded(quiet(2, 40)), "fan": recorded(quiet(2, 700)),
                           "loud": recorded(quiet(1, 4000)), "clicks": recorded(clicks), "nothing": recorded()}.items():
            with self.subTest(name):
                self.assertFalse(take.has_speech())

    def test_a_short_word_is_speech_also_in_a_noisy_room(self):
        self.assertTrue(recorded(quiet(0.3, 40), tone(0.16), quiet(0.2, 40)).has_speech())
        self.assertTrue(recorded(quiet(0.3, 400), tone(0.3), quiet(0.2, 400)).has_speech())

    def test_a_quiet_voice_that_begins_at_once_is_not_taken_for_the_room(self):
        syllables = b"".join(tone(0.18, 500, 120 + 5 * n) + quiet(0.04, 60, n) for n in range(8))
        for room in (0, 40, 90):
            with self.subTest(room):
                take = recorded(syllables, quiet(0.8, room))
                self.assertTrue(take.has_speech())
                self.assertAlmostEqual(take.rest(), 0.8, delta=0.08)

    def test_a_quick_word_without_a_sure_pitch_is_a_short_sound(self):
        take = recorded(quiet(5, 20), hasty(), quiet(0.4, 20))
        self.assertFalse(take.has_speech())
        self.assertAlmostEqual(take.short_sound() / sound.RATE, 5.2 - 3, delta=0.1)
        self.assertEqual(take.short_sound(4 * sound.RATE), 4 * sound.RATE)

    def test_silence_a_fan_clicks_and_long_noise_are_no_short_sound(self):
        clicks = b"".join(quiet(0.2, 40, n) + quiet(0.01, 9000, n) for n in range(8))
        for name, take in {"silence": recorded(quiet(2)), "faint": recorded(quiet(2, 40)), "fan": recorded(quiet(2, 700)), "clicks": recorded(clicks),
                           "nothing": recorded(), "long": recorded(quiet(0.3, 20), *[hasty()] * 12, quiet(0.3, 20))}.items():
            with self.subTest(name):
                self.assertIsNone(take.short_sound())

    def test_a_press_of_a_moment_is_not_speech(self):
        self.assertFalse(recorded(tone(0.1)).has_speech())

    def test_the_rest_since_the_last_sound(self):
        self.assertAlmostEqual(recorded(quiet(0.3), tone(0.5), quiet(0.7)).rest(), 0.7, delta=0.05)

    def test_silence_is_time_without_a_voice_and_noise_does_not_break_it(self):
        self.assertAlmostEqual(recorded(tone(0.5), quiet(1, 40), quiet(0.01, 9000), quiet(1, 40)).silence(), 2.0, delta=0.1)
        self.assertAlmostEqual(recorded(quiet(3, 40)).silence(), 3.0, delta=0.05)

    def test_an_hour_of_talk_costs_no_more_a_second_than_a_minute(self):
        def cost(take):
            begin = time.perf_counter()
            for at in range(0, len(second), sound.BUFFER):
                take.add(second[at:at + sound.BUFFER])
                take.has_speech(), take.rest(), take.silence()
            return time.perf_counter() - begin
        second = tone(0.6) + quiet(0.4, 40)
        young, old = recorded(second * 30), recorded(second * 30)
        frames = len(old.active)
        old.pcm = old.pcm * 60
        for name in ("active", "_levels", "_voiced", "_perhaps"):
            setattr(old, name, getattr(old, name) * 60)
        self.assertEqual(len(old.active), frames * 60)
        self.assertLess(min(cost(old) for _ in range(3)), 4 * min(cost(young) for _ in range(3)) + 0.01)

    def test_the_last_sound_and_voice_are_still_known_after_a_long_pause(self):
        take = recorded(tone(1), quiet(0.5), quiet(0.02, 9000), quiet(70))
        self.assertAlmostEqual(take.last_voice / sound.RATE, 1.0, delta=0.05)
        self.assertAlmostEqual(take.last_sound / sound.RATE, 1.52, delta=0.05)
        self.assertAlmostEqual(take.silence(), 70.5, delta=0.1)
        self.assertEqual(recorded(quiet(40)).last_voice, 0)

    def test_a_last_word_alone_after_a_pause(self):
        self.assertTrue(recorded(tone(1), quiet(0.6), tone(0.5), quiet(0.1)).is_last_alone())
        self.assertFalse(recorded(tone(1), quiet(0.6), tone(2)).is_last_alone())
        self.assertFalse(recorded(tone(1), quiet(0.1), tone(0.5)).is_last_alone())

    def test_sound_arrives_in_pieces_of_any_size(self):
        whole, take = quiet(0.3) + tone(0.4) + quiet(0.3), sound.Take()
        for start in range(0, len(whole), 1234):
            take.add(whole[start:start + 1234])
        self.assertEqual((bytes(take.pcm), take.has_speech()), (whole, True))

    def test_the_microphone_format(self):
        self.assertEqual(sound.ctypes.sizeof(sound.WaveHeader), 48)
        self.assertEqual(sound.ctypes.sizeof(sound.WaveFormat), 18)


class FakeDevice:
    """Stands for winmm: fills each buffer it is given, and one half when it is reset."""

    def __init__(self, full):
        self.full, self.calls, self.waiting = full, [], []

    def open(self, event):
        self.calls.append("open")

    def add(self, header):
        self.waiting.append(header)

    def start(self):
        self.calls.append("start")

    def wait(self, event):
        if self.full and self.waiting:
            self.full -= 1
            self.fill(self.waiting.pop(0), 1)
        else:
            time.sleep(0.002)

    @staticmethod
    def fill(header, part):
        header.recorded = int(header.length * part)
        header.flags |= sound.DONE

    def reset(self):
        self.calls.append("reset")
        for number, header in enumerate(self.waiting):
            self.fill(header, 0.5 if number == 0 else 0)
        self.waiting = []

    def close(self):
        self.calls.append("close")


class MicrophoneTests(unittest.TestCase):
    def test_every_buffer_arrives_with_the_unfinished_last_one_and_the_device_is_closed(self):
        device, got = FakeDevice(full=11), []
        recording = sound.Recording(got.append, lambda error: self.fail(error), lambda: device)
        while len(got) < 11:
            time.sleep(0.002)
        recording.stop()
        self.assertEqual(sum(map(len, got)), int(11.5 * sound.BUFFER))
        self.assertEqual(device.calls, ["open", "start", "reset", "close"])

    def test_a_missing_microphone_is_reported(self):
        def missing():
            raise OSError("no microphone")
        errors = []
        sound.Recording(lambda data: None, errors.append, missing).stop()
        self.assertEqual([str(error) for error in errors], ["no microphone"])


class CutTests(unittest.TestCase):
    def cut(self, *parts, start=0):
        return listen.next_cut(recorded(*parts), start)

    def test_short_speech_is_one_piece(self):
        self.assertIsNone(self.cut(tone(3), quiet(0.5), tone(2)))

    def test_long_speech_is_cut_in_the_middle_of_a_pause(self):
        cut = self.cut(tone(5), quiet(0.6), tone(4))
        self.assertFalse(cut.is_overlap)
        self.assertEqual(cut.next_start, cut.end)
        self.assertAlmostEqual(cut.end / sound.RATE, 5.3, delta=0.1)

    def test_speech_without_a_pause_is_cut_with_an_overlap_before_the_engine_limit(self):
        self.assertIsNone(self.cut(tone(13)))
        cut = self.cut(tone(16))
        self.assertTrue(cut.is_overlap)
        self.assertLess(cut.end / sound.RATE, 15)
        self.assertGreater((cut.end - cut.next_start) / sound.RATE, 2)


class FakeEngine:
    """Knows which word was said when, and answers the words that lie wholly in the sound it gets."""

    def __init__(self, script, delay=0.0):
        self.script, self.delay, self.asked, self.cancelled = script, delay, [], 0
        self._cancel = threading.Event()
        self.audio = None

    def recognize(self, pcm, hint, is_quick, seconds):
        start = self.audio.pcm.find(pcm) / 2 / sound.RATE if self.audio and pcm else 0
        end = start + len(pcm) / 2 / sound.RATE
        self.asked.append((round(start, 2), round(end, 2), is_quick))
        self._cancel.clear()
        if self._cancel.wait(self.delay):
            raise listen.Cancelled
        return " ".join(word for begin, stop, word in self.script if begin >= start - 0.01 and stop <= end + 0.01)

    def cancel(self):
        self.cancelled += 1
        self._cancel.set()


class ListenerTests(unittest.TestCase):
    def setUp(self):
        self.live, self.stops, self.results = [], [], []

    def listener(self, engine):
        listener = listen.Listener(engine, lambda: words.parse("Hermod: her mod"), self.live.append, self.stops.append, self.results.append)
        self.addCleanup(listener.close)
        return listener

    def hold(self, engine, *steps, pause=0.0):
        """Presses, feeds each step of sound, lets go, and waits for the result."""
        listener = self.listener(engine)
        take = listener.press()
        engine.audio = take
        for step in numbered(steps):
            listener.hear(step)
            time.sleep(pause)
        listener.release()
        end = time.time() + 5
        while not self.results and time.time() < end:
            time.sleep(0.005)
        self.assertEqual(len(self.results), 1)
        return self.results[0]

    def test_words_show_while_he_speaks_and_the_result_is_corrected(self):
        engine = FakeEngine([(0.1, 0.5, "Ask"), (0.6, 1.0, "her"), (1.1, 1.5, "mod.")])
        result = self.hold(engine, tone(1.05), tone(0.55), pause=0.15)
        self.assertEqual(result.text, "Ask Hermod.")
        self.assertEqual(self.live[0], "Ask her")

    def test_silence_asks_the_engine_nothing(self):
        engine = FakeEngine([(0, 1, "Amen.")])
        self.assertEqual(self.hold(engine, quiet(2, 60)), words.Meaning())
        self.assertEqual(engine.asked, [])

    def test_a_word_the_engine_likes_to_invent_needs_enough_voice(self):
        engine = FakeEngine([(0, 0.4, "You")])
        self.assertEqual(self.hold(engine, quiet(0.2), tone(0.1), quiet(0.3)), words.Meaning())

    def test_long_speech_without_a_pause_keeps_every_word_once(self):
        said = [(n * 0.4, n * 0.4 + 0.38, f"w{n}") for n in range(100)]
        result = self.hold(FakeEngine(said), *[tone(2)] * 20, pause=0.01)
        self.assertEqual(result.text.split(), [word for _, _, word in said])

    def test_long_speech_with_pauses_keeps_every_word_once(self):
        said, parts = [], []
        for block in range(8):
            said += [(block * 5 + n * 0.45, block * 5 + n * 0.45 + 0.4, f"b{block}w{n}") for n in range(10)]
            parts += [tone(4.5), quiet(0.5)]
        result = self.hold(FakeEngine(said), *parts, pause=0.01)
        self.assertEqual(result.text.split(), [word for _, _, word in said])

    def test_no_piece_is_longer_than_the_engine_hears(self):
        engine = FakeEngine([])
        self.hold(engine, tone(40))
        self.assertTrue(engine.asked and all(end - start <= 15 for start, end, _ in engine.asked))

    # ---- long pauses ---------------------------------------------------------------------------
    def think(self, *parts, script, invents="Thank you."):
        """Says the parts, long pauses among them. Answers the result and what the engine was asked for.
        Where none of the script was said, the engine invents words, as the real one does."""
        class Inventing(FakeEngine):
            def recognize(self, pcm, hint, is_quick, seconds):
                start = listener._holds[0].start / sound.RATE
                end = start + len(pcm) / 2 / sound.RATE
                self.asked.append((round(start, 1), round(end, 1)))
                return " ".join(word for begin, stop, word in self.script if begin >= start - 0.01 and stop <= end + 0.01) or invents
        engine = Inventing(script)
        listener = self.listener(engine)
        listener.press()
        for part in parts:
            for at in range(0, len(part), sound.RATE * 2):  # a second at a time
                listener.hear(part[at:at + sound.RATE * 2])
                time.sleep(0.004)
            time.sleep(0.08)
        self.silent_for = listener.since_voice()
        listener.release()
        end = time.time() + 5
        while not self.results and time.time() < end:
            time.sleep(0.005)
        return self.results.pop(), engine.asked

    def test_a_pause_of_minutes_adds_no_words_and_asks_the_engine_nothing(self):
        for room in (0, 40, 300):
            with self.subTest(room):
                result, asked = self.think(quiet(1, room), tone(2), quiet(120, room), tone(2), quiet(60, room),
                                           script=[(1, 3, "Open the map."), (123, 125, "Then start.")])
                self.assertEqual(result.text, "Open the map. Then start.")
                self.assertAlmostEqual(self.silent_for, 60, delta=1)
                self.assertTrue(all(start < 4 or 121 <= start < 126 for start, _ in asked), asked)
                self.assertLess(len(asked), 9)

    def test_clicks_and_a_fan_during_a_pause_add_no_words(self):
        clicks = b"".join(quiet(1.9, 40, n) + quiet(0.03, 7000, n) for n in range(20))
        result, asked = self.think(tone(2), quiet(5, 40), clicks, quiet(20, 700), quiet(5, 40), tone(2), quiet(1, 40), clicks,
                                   script=[(0, 2, "Open the map."), (70.6, 72.6, "Then start.")])
        self.assertEqual(result.text, "Open the map. Then start.")
        self.assertTrue(all(start < 1 or start > 67 for start, _ in asked), asked)

    def test_he_may_think_before_the_first_word(self):
        result, asked = self.think(quiet(90, 40), tone(2), quiet(1, 40), script=[(90, 92, "Open the map.")])
        self.assertEqual(result.text, "Open the map.")
        self.assertTrue(all(88 < start and end - start < 15 for start, end in asked), asked)

    def test_a_stop_after_a_long_pause_still_acts(self):
        result, _ = self.think(tone(2), quiet(30), tone(0.5), quiet(1), script=[(0, 2, "Open the map."), (32, 32.5, "Stop.")])
        self.assertEqual((self.stops, result.stop, result.dropped), (["reply"], "reply", "Open the map."))

    def test_a_cancel_after_a_long_pause_drops_all(self):
        result, _ = self.think(tone(2), quiet(30), tone(0.5), quiet(1), script=[(0, 2, "Open the map"), (32, 32.5, "cancel")])
        self.assertTrue(result.is_cancelled)
        self.assertEqual(result.text, "")

    def test_a_quiet_voice_after_a_long_pause_is_not_lost(self):
        syllables = b"".join(tone(0.18, 500, 120 + 5 * n) + quiet(0.04, 60, n) for n in range(8))
        result, _ = self.think(tone(2), quiet(60, 60), syllables, quiet(1, 60), script=[(0, 2, "Open the map."), (62, 63.7, "Then start.")])
        self.assertEqual(result.text, "Open the map. Then start.")

    def test_long_talk_with_long_pauses_keeps_every_word_once(self):
        said, parts, at = [], [], 0
        for block, (talk, rest) in enumerate(((9, 6), (13.5, 3), (3, 25), (20, 5), (11, 12), (1, 40), (16, 1))):
            said += [(at + n * 0.45, at + n * 0.45 + 0.4, f"b{block}w{n}") for n in range(int(talk / 0.45))]
            parts += [tone(talk), quiet(rest)]
            at += talk + rest
        result, asked = self.think(*parts, script=said, invents="")
        self.assertEqual(result.text.split(), [word for _, _, word in said])
        self.assertTrue(all(end - start <= 15.4 for start, end in asked), asked)

    def test_it_knows_that_there_was_no_voice_yet(self):
        listener = self.listener(FakeEngine([]))
        self.assertIsNone(listener.since_voice())
        listener.press()
        listener.hear(quiet(5, 40))
        self.assertIsNone(listener.since_voice())

    def test_stop_acts_while_the_key_is_still_held(self):
        engine = FakeEngine([(0.1, 0.5, "Stop.")])
        listener = self.listener(engine)
        engine.audio = listener.press()
        listener.hear(quiet(0.1) + tone(0.5))
        time.sleep(0.1)
        self.assertEqual(self.stops, [])  # more words may follow at once
        for _ in range(7):
            listener.hear(quiet(0.1))
            time.sleep(0.03)
        self.assertEqual(self.stops, ["reply"])
        listener.release()
        time.sleep(0.2)
        self.assertEqual((self.stops, self.results), (["reply"], [words.Meaning(stop="reply")]))

    def feed(self, engine, *steps):
        """Listens to 0.1 seconds after the other, and does not let go."""
        listener = self.listener(engine)
        engine.audio = listener.press()
        whole = b"".join(numbered(steps))
        for at in range(0, len(whole), sound.RATE // 5):
            listener.hear(whole[at:at + sound.RATE // 5])
            time.sleep(0.02)
        time.sleep(0.05)
        return listener

    def test_a_quick_stop_without_a_sure_voice_acts_at_the_end_and_while_it_listens(self):
        self.assertEqual(self.hold(FakeEngine([(0.3, 0.5, "Stop.")]), quiet(0.3), hasty(), quiet(0.3)), words.Meaning(stop="reply"))
        self.assertEqual(self.stops, ["reply"])
        self.stops.clear()
        self.results.clear()
        listener = self.feed(FakeEngine([(5.0, 5.2, "Stop.")]), quiet(5), hasty(), quiet(0.9))
        self.assertEqual(self.stops, ["reply"])
        seconds, is_command = listener.silence()   # since the command, and not since the beginning
        self.assertTrue(is_command)
        self.assertLess(seconds, 1.5)
        listener.release()
        time.sleep(0.1)
        self.assertEqual((self.stops, self.results), (["reply"], [words.Meaning(stop="reply")]))

    def test_a_quick_cancel_without_a_sure_voice_counts(self):
        self.assertTrue(self.hold(FakeEngine([(0.3, 0.5, "Cancel.")]), quiet(0.3), hasty(), quiet(0.3)).is_cancelled)

    def test_a_short_sound_never_becomes_words(self):
        for invented in ("You", "Thank you.", "Einherjar.", "Stop the server.", "Then.", ""):
            with self.subTest(invented):
                self.live.clear()
                self.results.clear()
                engine = FakeEngine([(0.3, 0.5, invented)])
                self.assertEqual(self.hold(engine, quiet(0.3), hasty(), *[quiet(0.1)] * 9, pause=0.02), words.Meaning())
                self.assertEqual((self.live, self.stops, len(engine.asked)), ([], [], 1))  # and it is asked about once

    def test_a_short_sound_in_a_pause_between_words_asks_nothing(self):
        engine = FakeEngine([(0.1, 0.9, "Open the map."), (6.0, 6.2, "Stop.")])
        listener = self.feed(engine, tone(1), quiet(5), hasty(), quiet(2))
        listener.release()
        time.sleep(0.1)
        self.assertEqual((self.stops, [result.text for result in self.results]), ([], ["Open the map."]))
        self.assertTrue(all(end < 6 for _, end, _ in engine.asked), engine.asked)

    def test_words_after_a_quick_stop_are_ordinary_text_again(self):
        engine = FakeEngine([(0.3, 0.5, "Stop"), (0.9, 1.6, "the server.")])
        listener = self.feed(engine, quiet(0.3), hasty(), quiet(0.4), tone(0.8), quiet(0.9))
        self.assertFalse(listener.silence()[1])
        listener.release()
        time.sleep(0.1)
        self.assertEqual((self.stops, [result.text for result in self.results]), ([], ["Stop the server."]))

    def test_with_shift_a_stop_is_a_word_and_a_cancel_still_counts(self):
        for spoken, heard, expected in (("Stop.", tone(0.5), "Stop."), ("Stop.", hasty(), "Stop."), ("Stop everything.", tone(0.5), "Stop everything."),
                                        ("Cancel.", tone(0.5), "")):
            with self.subTest(spoken, size=len(heard)):
                self.results.clear()
                listener = self.listener(FakeEngine([(0.1, 0.6, spoken)]))
                listener._engine.audio = listener.press()
                listener.write(True)
                for step in numbered((quiet(0.3), heard, quiet(1.5))):
                    listener.hear(step)
                time.sleep(0.15)
                self.assertEqual(listener.silence()[1], spoken == "Cancel.")     # only that ends a listening
                listener.release()
                time.sleep(0.15)
                self.assertEqual((self.stops, [(each.text, each.is_cancelled) for each in self.results]), ([], [(expected, spoken == "Cancel.")]))

    def test_a_stop_that_acted_before_shift_came_is_not_written_too(self):
        listener = self.feed(FakeEngine([(0.1, 0.6, "Stop.")]), tone(0.7), quiet(1.5))
        self.assertEqual(self.stops, ["reply"])
        listener.write(True)
        listener.release()
        time.sleep(0.15)
        self.assertEqual((self.stops, [each.text for each in self.results]), (["reply"], [""]))

    def test_an_engine_that_takes_too_long_about_a_short_sound_is_no_failure(self):
        class Slow(FakeEngine):
            def recognize(self, *_):
                self.asked.append(None)
                raise TimeoutError
        engine = Slow([])
        self.assertEqual(self.hold(engine, quiet(0.3), hasty(), quiet(0.3)), words.Meaning())
        self.assertEqual(len(engine.asked), 1)

    def test_a_stop_that_turns_into_stop_everything(self):
        engine = FakeEngine([(0.1, 0.5, "Stop"), (1.6, 2.1, "everything.")])
        self.hold(engine, quiet(0.1), tone(0.5), quiet(0.9), tone(0.6), pause=0.1)
        self.assertEqual(self.stops, ["reply", "everything"])

    def test_a_second_stop_in_the_same_listening_works_and_the_first_is_not_repeated(self):
        engine = FakeEngine([(0.1, 0.5, "Stop."), (1.6, 2.0, "Hello."), (3.1, 3.5, "Stop.")])
        listener = self.listener(engine)
        engine.audio = listener.press()
        parts = [quiet(0.1), tone(0.5), quiet(0.9), tone(0.6), quiet(0.9), tone(0.5), quiet(0.9)]
        for step in numbered([part for whole in parts for part in [whole[at:at + 3200] for at in range(0, len(whole), 3200)]]):
            listener.hear(step)
            time.sleep(0.02)
        time.sleep(0.05)
        self.assertEqual(self.stops, ["reply", "reply"])
        listener.release()
        time.sleep(0.2)
        self.assertEqual(self.stops, ["reply", "reply"])

    def test_a_spoken_command_is_known_while_it_listens(self):
        for said, expected in (("Cancel.", True), ("Stop.", True), ("Hello.", False)):
            with self.subTest(said):
                listener = self.listener(FakeEngine([(0.1, 0.5, said)]))
                listener.press()
                listener.hear(quiet(0.1) + tone(0.5) + quiet(0.8))
                time.sleep(0.15)
                seconds, is_command = listener.silence()
                self.assertAlmostEqual(seconds, 0.95, delta=0.2)
                self.assertEqual(is_command, expected)

    def test_silence_grows_also_when_the_microphone_delivers_nothing(self):
        listener = self.listener(FakeEngine([]))
        listener.press()
        time.sleep(0.2)
        self.assertGreater(listener.silence()[0], 0.15)

    def test_a_lone_word_that_was_a_stop_after_all(self):
        class Unsure(FakeEngine):
            hints = []

            def recognize(self, pcm, hint, is_quick, seconds):
                self.hints.append((hint, round(len(pcm) / 2 / sound.RATE, 1)))
                return "Stop." if hint == words.SECOND_HINT else "Then."
        engine = Unsure([])
        self.hold(engine, quiet(0.6), tone(0.4), *[quiet(0.1)] * 9, pause=0.05)
        self.assertEqual((self.stops, self.results), (["reply"], [words.Meaning(stop="reply")]))
        seconds = [length for hint, length in engine.hints if hint == words.SECOND_HINT]
        self.assertEqual(len(seconds), 1)
        self.assertAlmostEqual(seconds[0], 0.8, delta=0.11)  # only the word, not the silence around it

    def test_after_a_long_silence_it_does_not_look_at_the_first_scrap_of_a_word(self):
        engine = FakeEngine([(2.0, 2.5, "Stop.")])
        self.hold(engine, quiet(2.0), *[tone(0.1)] * 5, *[quiet(0.1)] * 9, pause=0.03)
        self.assertEqual(self.stops, ["reply"])
        self.assertGreater(engine.asked[0][1], 2.7)  # the first look already had the whole word

    def test_a_pause_drops_a_look_from_the_middle_of_a_word(self):
        class Looping(FakeEngine):
            def recognize(self, pcm, hint, is_quick, seconds):
                self.delay = 5 if len(self.asked) == 0 else 0  # it repeats itself on half a word
                return super().recognize(pcm, hint, is_quick, seconds)
        engine = Looping([(0, 1.1, "Open the map.")])
        listener = self.listener(engine)
        engine.audio = listener.press()
        listener.hear(tone(0.9))
        time.sleep(0.05)
        listener.hear(tone(0.25))
        listener.hear(quiet(0.3))
        time.sleep(0.15)
        self.assertEqual((engine.cancelled, self.live), (1, ["Open the map."]))

    def test_longer_speech_gets_no_second_look(self):
        class Unsure(FakeEngine):
            def recognize(self, pcm, hint, is_quick, seconds):
                return "Stop." if hint == words.SECOND_HINT else "Then"
        self.assertEqual(self.hold(Unsure([]), tone(2)).text, "Then")

    def test_the_start_of_another_sentence_is_not_a_stop(self):
        engine = FakeEngine([(0.1, 0.5, "Stop"), (0.7, 1.2, "the server.")])
        result = self.hold(engine, quiet(0.1), tone(0.5), quiet(0.2), tone(0.5), pause=0.15)
        self.assertEqual((self.stops, result.text), ([], "Stop the server."))

    def test_a_finished_look_during_a_pause_is_the_final_text(self):
        engine = FakeEngine([(0.1, 0.9, "Open the map.")])
        self.hold(engine, tone(1), quiet(0.4), quiet(0.1), pause=0.15)
        self.assertEqual([ask for ask in engine.asked if ask[1] > 1.35], [engine.asked[-1]])
        self.assertFalse(engine.asked[-1][2])

    def test_letting_go_drops_a_look_that_can_not_be_final(self):
        engine = FakeEngine([(0.1, 0.9, "Hello"), (1.0, 1.5, "you.")], delay=0.3)
        result = self.hold(engine, tone(1), tone(0.6), pause=0.05)
        self.assertEqual((result.text, engine.cancelled), ("Hello you.", 1))

    def test_a_look_that_takes_too_long_is_dropped(self):
        class Slow(FakeEngine):
            def recognize(self, pcm, hint, is_quick, seconds):
                if seconds < 10:
                    raise TimeoutError
                return super().recognize(pcm, hint, is_quick, seconds)
        result = self.hold(Slow([(0, 1, "Hello.")]), tone(1.1), quiet(0.4), pause=0.05)
        self.assertEqual((result.text, self.live), ("Hello.", []))

    def test_quick_mode_is_not_used_on_very_little_sound(self):
        engine = FakeEngine([])
        self.hold(engine, *[tone(0.5)] * 10, pause=0.05)
        self.assertTrue(any(quick for _, _, quick in engine.asked))
        self.assertTrue(all(2 <= end - start <= 6 for start, end, quick in engine.asked if quick))

    def test_a_failing_engine_is_reported_and_the_next_press_works(self):
        class Broken(FakeEngine):
            def recognize(self, *_):
                raise OSError("gone")
        result = self.hold(Broken([]), tone(1))
        self.assertIsInstance(result, OSError)

    def test_a_second_press_waits_for_the_first_text(self):
        engine = FakeEngine([(0, 1, "One.")], delay=0.05)
        listener = self.listener(engine)
        for _ in range(3):
            engine.audio = listener.press()
            listener.hear(tone(1.1))
            listener.release()
        time.sleep(0.6)
        self.assertEqual([result.text for result in self.results], ["One."] * 3)


class ApartTests(unittest.TestCase):
    """The tests that start the whole program can reach neither the real workers nor the real Bridge."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.own = apart.environment(self.folder)

    def test_a_program_of_a_test_sees_only_made_up_workers(self):
        apart.check(self.own, apart.NOWHERE)
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import workers; there = workers.Workers(); "
                  "print(workers.usual_folder(), there.stop_all())")
        done = subprocess.run([sys.executable, "-B", "-c", script, str(SPEECH)], env=self.own, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), f"{self.folder / 'einherjar'} (True, '')")
        self.assertEqual(apart.asked(self.folder), ["stop --all"])

    def test_it_refuses_the_real_folder_command_and_bridge(self):
        real = str(Path(self.own["APPDATA"]) / "einherjar")
        announced = str(connectors.usual_folder())
        self.assertTrue(announced.startswith(os.environ["LOCALAPPDATA"]))
        path = next(name for name in self.own if name.upper() == "PATH")
        for wrong, address in (({"EINHERJAR_CONFIG_DIR": ""}, apart.NOWHERE), ({"EINHERJAR_CONFIG_DIR": real}, apart.NOWHERE),
                               ({"EINHERJAR_CONFIG_DIR": real.upper() + "/"}, apart.NOWHERE), ({path: ""}, apart.NOWHERE),
                               ({path: os.environ["PATH"]}, apart.NOWHERE), ({}, bridge.USUAL), ({}, None),
                               *(({apart.VOICE: name}, apart.NOWHERE) for name in ("", " ", apart.USUAL_VOICE, apart.USUAL_VOICE.upper())),
                               *(({connectors.VARIABLE: where}, apart.NOWHERE) for where in ("", announced, announced.upper() + "/", announced + "/../connectors")),
                               *(({pages.VARIABLE: where}, apart.NOWHERE) for where in ("", str(pages.usual_folder()), str(pages.usual_folder()).upper() + "/"))):
            with self.subTest(wrong=list(wrong), address=address), self.assertRaises(RuntimeError):
                apart.check({**self.own, **wrong}, address)

    def test_each_folder_has_a_voice_of_its_own(self):
        with tempfile.TemporaryDirectory() as other:
            names = [apart.environment(folder, {**os.environ, "joro_voice_name": apart.USUAL_VOICE}) for folder in (self.folder, self.folder, other)]
        first, again, second = ([value for name, value in each.items() if name.upper() == apart.VOICE] for each in names)
        self.assertEqual((len(first), first), (1, again))   # an inherited one is gone, and two programs of one test share theirs
        self.assertNotEqual(first, second)
        self.assertNotIn(apart.USUAL_VOICE, first + second)
        self.assertEqual(names[0][connectors.VARIABLE], str(self.folder / "connectors"))
        self.assertIn(f'"{apart.VOICE}", "{apart.USUAL_VOICE}"', (SPEECH / "voice.py").read_text(encoding="utf-8"))

    def test_the_driven_program_refuses_his_voice_and_his_connectors(self):
        """With an empty program in the place of the real one, so that nothing could start if it did not refuse."""
        config = self.folder / "config.json"
        config.write_text(json.dumps({"bridge_url": apart.NOWHERE, "engine_folder": str(self.folder)}), encoding="utf-8")
        script = ("import runpy, sys, types; empty = types.ModuleType('voice'); empty.Program = type('Program', (), {'run': None}); "
                  "empty.main = lambda: print('STARTED'); sys.modules['voice'] = empty; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        voice, folder = "end his running voice", "start this PC's real connectors"
        for variable, value, why in ((apart.VOICE, None, voice), (apart.VOICE, "", voice), (apart.VOICE, apart.USUAL_VOICE, voice),
                                     (connectors.VARIABLE, None, folder), (connectors.VARIABLE, str(connectors.usual_folder()), folder),
                                     (apart.VOICE, self.own[apart.VOICE], None)):
            with self.subTest(variable, value=value):
                given = {key: each for key, each in {**self.own, variable: value}.items() if each is not None}
                done = subprocess.run([sys.executable, "-B", "-c", script, str(DRIVEN), str(config)], env=given, stdin=subprocess.DEVNULL,
                                      capture_output=True, text=True, timeout=20)
                self.assertEqual("STARTED" in done.stdout, why is None, done.stderr)
                self.assertIn(why or "", done.stderr)

    def test_a_session_does_not_switch_voice_on_when_the_stand_in_was_replaced(self):
        sys.path.insert(0, str(DRIVEN.parents[1]))
        import test_joro_voice_live as live
        written = []
        session = live.Session.__new__(live.Session)     # no Claude is started
        session.mod, session._write = self.folder / "mod", written.append
        (session.mod / "speech").mkdir(parents=True)
        program = session.mod / "speech/voice.py"
        program.write_bytes((DRIVEN.parent / "fake_speech.py").read_bytes())
        session.type("/talk on")
        self.assertEqual(len(written), 1)
        program.write_bytes((SPEECH / "voice.py").read_bytes())
        for text in ("/talk on", "/talk", " /talk off"):
            with self.assertRaisesRegex(RuntimeError, "not the stand-in"):
                session.type(text)
        session.type("Hello.")
        self.assertEqual(len(written), 2)

    def test_the_driven_program_does_not_start_without_it(self):
        config = self.folder / "config.json"
        config.write_text(json.dumps({"bridge_url": apart.NOWHERE, "engine_folder": str(self.folder)}), encoding="utf-8")
        given = {name: value for name, value in self.own.items() if name != "EINHERJAR_CONFIG_DIR"}
        done = subprocess.run([sys.executable, "-B", str(DRIVEN), str(config)], env=given, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("real Einherjar folder", done.stderr)


class WorkersTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "open").mkdir()

    def write(self, name, **worker):
        usual = {"state": "asking", "with_user": True, "task": "login fix", "folder": "C:/x/invintiry", "question": {"text": "Bash:  git push"}}
        (self.folder / "open" / f"{name}.json").write_text(json.dumps({**usual, **worker}), encoding="utf-8")

    def question(self, there):
        """What the bar would show."""
        known = agents.Agents()
        for message in there.look():
            contract.check(message)
            known.heard(workers.NAME, message)
        asked = known.question()
        return asked and f"{asked.who} asks: {asked.text}"

    def test_only_a_question_that_was_brought_to_the_user(self):
        there = workers.Workers(self.folder)
        self.assertIsNone(self.question(there))
        self.write("a", with_user=False)
        self.write("b", state="working", question=None)
        (self.folder / "open" / "c.json").write_text('{"state": "ask', encoding="utf-8")
        self.assertIsNone(self.question(there))
        self.assertEqual([agent["state"] for agent in there.look()[0]["agents"]], ["asking", "working"])
        self.write("d")
        self.assertEqual(self.question(there), "login fix asks: Bash: \u00a0git push")
        self.write("d", task="", question={"text": "x" * 500})
        self.assertTrue(self.question(there).startswith("invintiry asks: "))
        self.assertTrue(self.question(there).endswith("x" * 500))
        self.assertIsNone(self.question(workers.Workers(self.folder / "missing")))

    def test_a_worker_is_known_by_its_session_and_named_by_its_agent(self):
        """The same id that a connector and `einherjar` use; files of older versions have less."""
        self.write("7f3a", session_ref="aa750f2d-4bd1", agent="software-architect", platform="opencode")
        self.write("8b11", agent=None)
        first, second = workers.Workers(self.folder).look()[0]["agents"]
        self.assertEqual((first["id"], first["name"], first["platform"]), ("aa750f2d-4bd1", "Software Architect", "opencode"))
        self.assertEqual((second["id"], second["platform"], "name" in second), ("8b11", "claude", False))
        self.assertEqual(workers.Workers(self.folder).look()[1]["agent"], "aa750f2d-4bd1")

    def test_stopping(self):
        self.assertTrue(workers.Workers(self.folder, "no-such-program").stop_all()[0])  # nothing is open
        self.write("a")
        self.assertEqual(workers.Workers(self.folder, "no-such-program").stop_all(), (False, "Look at the tray icon."))
        script = self.folder / "einherjar-test.cmd"
        for code, is_done in ((0, True), (1, False)):
            script.write_text(f'@echo %* > "{self.folder / "said.txt"}"\n@exit /b {code}\n', encoding="utf-8")
            self.assertEqual(workers.Workers(self.folder, str(script)).stop_all()[0], is_done)
        self.assertEqual((self.folder / "said.txt").read_text().strip(), "stop --all")

    def test_it_tells_each_change_once(self):
        seen = []
        there = workers.Workers(self.folder)
        self.addCleanup(there.close)
        there.start(seen.append)
        self.write("a")
        time.sleep(1.3)
        (self.folder / "open" / "a.json").unlink()
        time.sleep(0.8)
        kinds = [(message["kind"], len(message.get("agents", []))) for message in seen]
        self.assertEqual(kinds[-3:], [("here", 1), ("question", 0), ("here", 0)])
        self.assertLessEqual(len(kinds), 4)          # and at most one look before the file was there


class AgentsTests(unittest.TestCase):
    def setUp(self):
        self.agents = agents.Agents()

    def here(self, connector, *ids, **more):
        self.agents.heard(connector, {"kind": "here", "agents": [{"id": each, "platform": "claude", "state": "asking", "task": f"task {each}", **more} for each in ids]})

    def asks(self, connector, agent, text):
        self.agents.heard(connector, {"kind": "question", "agent": agent, "question": text and {"id": text, "text": text, "for": "show"}})

    def question(self):
        asked = self.agents.question()
        return f"{asked.who} asks: {asked.text}" if asked else ""

    def test_he_is_at_home(self):
        self.assertEqual((self.agents.home.name, self.agents.home.connector), ("", agents.HOME))
        self.agents.at_home("s1", "Admiral")
        self.here("some", "a")
        self.assertEqual((self.agents.home.name, [agent.id for agent in self.agents.all()]), ("Admiral", ["s1", "a"]))

    def test_one_question_at_a_time_the_longest_open_first(self):
        self.here("some", "a", "b")
        self.asks("some", "b", "first")
        self.asks("some", "a", "second")
        self.assertEqual(self.question(), "task b asks: first")
        self.asks("some", "b", "another of b")
        self.assertEqual(self.question(), "task b asks: another of b")
        self.asks("some", "b", None)
        self.assertEqual(self.question(), "task a asks: second")
        self.here("some", "b")                       # a has closed, and its question with it
        self.assertEqual(self.question(), "")
        self.here("some", "c", name="Unreal")
        self.asks("some", "c", "Bash:\n git push")
        self.assertEqual(self.question(), "Unreal asks: Bash:\n\u00a0git push")

    def test_the_same_id_in_two_connectors_is_two_agents(self):
        self.here("one", "a")
        self.here("two", "a")
        self.asks("one", "a", "q")
        self.agents.gone("two")
        self.assertEqual((len(self.agents.all()), self.question()), (2, "task a asks: q"))

    def test_a_replaced_connector_is_silent_and_comes_back_with_what_it_knows(self):
        self.here("workers", "a")
        self.asks("workers", "a", "old way")
        self.agents.hide({"workers"})
        self.assertEqual((len(self.agents.all()), self.question()), (1, ""))
        self.asks("workers", "a", "newer")
        self.agents.hide(set())
        self.assertEqual(self.question(), "task a asks: newer")

    def test_what_is_not_as_agreed_changes_nothing(self):
        self.here("some", "a")
        self.asks("some", "a", "q")
        for odd in ({"kind": "here"}, {"kind": "here", "agents": {}}, {"kind": "question", "agent": "zz", "question": {"text": "x"}},
                    {"kind": "question", "agent": "a", "question": "x"}, {"kind": "question", "agent": "a", "question": {"text": 5}}, {"kind": "new"}, {}):
            self.agents.heard("some", odd)
        self.assertEqual(self.question(), "task a asks: q")
        self.agents.heard("some", {"kind": "here", "agents": [None, {}, {"id": 5}, {"id": "a", "task": 7}]})
        self.assertEqual([agent.task for agent in self.agents.all()], ["", ""])


class BridgeTests(unittest.TestCase):
    def test_colours(self):
        seen = {name: bridge.describe(control)[0] for name, control in {
            "his": {"state": "running"}, "prepares": {"state": "running", "owner": "Unreal test", "input_begun": False},
            "agent": {"state": "running", "owner": "Unreal test", "input_begun": True}, "older Bridge": {"state": "running", "owner": "Unreal test"},
            "stopped": {"state": "stopped"}, "stopped before its first input": {"state": "stopped", "owner": "x", "input_begun": False},
            "taken": {"state": "user_took_over", "owner": "x"}, "asking": {"state": "checking_with_user"}, "off": None,
            "unknown": {"state": "new"}}.items()}
        self.assertEqual(seen, {"his": "green", "prepares": "yellow", "agent": "red", "older Bridge": "red", "stopped": "pink",
                                "stopped before its first input": "pink", "taken": "pink", "asking": "pink",
                                "off": "grey", "unknown": "grey"})
        self.assertIn("not running", bridge.describe(None)[1])
        self.assertIn("Did you mean to take over?", bridge.describe({"state": "checking_with_user"})[1])
        self.assertEqual(bridge.describe({"state": "running"})[1], "Bridge connected - no agent using it")
        self.assertEqual(bridge.describe({"state": "running", "owner": "x", "input_begun": False})[1], "Bridge connected - agent preparing")
        self.assertEqual(bridge.describe({"state": "running", "owner": "Unreal test"})[1], "Bridge used - Unreal test")
        waiting = [bridge.describe({"state": state})[1] for state in ("stopped", "user_took_over", "checking_with_user")]
        self.assertTrue(all(words.startswith("Bridge connected - waiting for your answer") for words in waiting))
        self.assertEqual(len(set(waiting)), 3)

    def test_a_title_of_any_length_stays_short(self):
        def title(owner):
            return bridge.describe({"state": "running", "owner": owner})[1].removeprefix("Bridge used - ")
        self.assertEqual(title("x" * bridge.TITLE_MOST), "x" * bridge.TITLE_MOST)
        self.assertEqual(title("x" * (bridge.TITLE_MOST + 1)), "x" * (bridge.TITLE_MOST - 1) + "…")
        self.assertEqual(title("Joro:\n  fill in\tthe form"), "Joro: fill in the form")

    def test_only_an_address_on_this_pc(self):
        for bad in ("http://example.com:8110", "https://127.0.0.1:8110", "http://127.0.0.1@evil.test:1"):
            with self.subTest(bad), self.assertRaises(ValueError):
                bridge.Bridge(bad)

    def test_it_reads_the_state_and_sends_a_stop(self):
        import http.server
        calls = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def reply(self):
                calls.append((self.command, self.path, self.headers.get("Origin")))
                body = json.dumps({"state": "stopped"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            do_GET = do_POST = reply

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        there = bridge.Bridge(f"http://127.0.0.1:{server.server_port}")
        self.assertEqual(there.control(), {"state": "stopped"})
        self.assertTrue(there.send("stop"))
        self.assertEqual(calls, [("GET", "/control", None), ("POST", "/stop", None)])

    def test_no_bridge(self):
        there = bridge.Bridge("http://127.0.0.1:9")
        self.assertIsNone(there.control())
        self.assertFalse(there.send("stop"))


class BarTests(unittest.TestCase):
    def test_place_is_top_right_on_any_monitor_and_scale(self):
        self.assertEqual(bar.place((0, 0, 1920, 1040), 1.0, 400, 100), (1508, 12))
        self.assertEqual(bar.place((-2560, -300, 0, 1140), 2.0, 800, 200), (-824, -276))

    def test_it_shrinks_when_idle_but_not_while_asking_or_listening(self):
        view = bar.View(idle_seconds=10)
        view.change(0, said="Go on.")
        self.assertFalse(view.is_small(9))
        self.assertTrue(view.is_small(11))
        view.change(20, listening="tap")
        self.assertFalse(view.is_small(99))
        view.change(100, listening=None)
        self.assertTrue(view.is_small(111))
        view.change(120, control={"state": "checking_with_user"})
        self.assertFalse(view.is_small(999))
        view.change(1000, control=None)
        self.assertTrue(view.is_small(1011))
        view.change(1020, unsent="Open the map.")
        self.assertFalse(view.is_small(9999))

    def test_after_many_minutes_without_a_word_it_still_says_that_it_listens(self):
        view = bar.View(idle_seconds=12)
        view.change(0, listening="tap", is_open=True, said="Open the map")
        self.assertFalse(view.is_small(1700))
        self.assertIn("Listening until you tap again", view.listening_line())
        view.change(1700, listening=None, is_open=False)
        self.assertEqual(view.listening_line(), "")

    def test_a_reply_stays_long_enough_to_read(self):
        view = bar.View(idle_seconds=12, reply_seconds=60)
        view.change(0, reply="One.")
        self.assertEqual((view.is_small(59), view.is_small(60)), (False, True))
        view.change(100, reply="Two.")
        view.change(130, reply="Three.")  # a new one takes its place, and has its own time
        self.assertEqual((view.is_small(189), view.is_small(190)), (False, True))
        view.change(200, reply="Three.")
        self.assertTrue(view.is_small(200))

    def test_other_texts_do_not_stay_longer(self):
        for name in ("said", "note"):
            view = bar.View(idle_seconds=12, reply_seconds=60)
            view.change(0, **{name: "Stopped."})
            self.assertEqual((view.is_small(12), view.is_small(13)), (False, True))
        view.change(20, reply="Done.")
        view.change(75, note="Late.")  # it has its 12 seconds, also when the reply's time ends before
        self.assertEqual((view.is_small(86), view.is_small(88)), (False, True))

    def test_the_time_to_read_ends_when_he_speaks(self):
        view = bar.View(idle_seconds=12, reply_seconds=60)
        view.change(0, reply="Done.")
        view.change(5, listening="pressed", said="", note="")
        view.change(6, listening="hold")
        view.change(8, listening=None)
        self.assertEqual((view.is_small(19), view.is_small(21)), (False, True))
        view.change(30, listening="tap")
        view.change(31, reply="It came while he spoke.")
        view.change(32, listening=None)
        self.assertEqual((view.is_small(90), view.is_small(92)), (False, True))

    def test_it_says_in_which_way_it_listens(self):
        view = bar.View()
        self.assertEqual(view.listening_line(), "")
        lines = []
        for listening, is_open in (("pressed", False), ("pressed", True), ("hold", True), ("tap", True)):
            view.change(0, listening=listening, is_open=is_open)
            lines.append(view.listening_line())
        self.assertTrue(lines[0].startswith("Wait"))
        self.assertTrue(all(line.startswith("Listening") for line in lines[1:]))
        self.assertIn("Let go", lines[2])
        self.assertIn("tap", lines[3])
        view.change(0, listening=None, unsent="Open the map.")
        self.assertIn("Not sent", view.listening_line())
        self.assertEqual(view.said_line(), "Open the map.")

    def test_the_same_state_again_does_not_wake_it(self):
        view = bar.View(idle_seconds=10)
        view.change(0, control={"state": "running"})
        view.change(9, control={"state": "running", "look_needed": True})
        self.assertTrue(view.is_small(11))
        view.change(12, control=None)
        self.assertFalse(view.is_small(13))

    def test_his_long_text_keeps_its_newest_words(self):
        view = bar.View()
        view.change(0, said="start " + "word " * 200 + "end")
        said = view.said_line()
        self.assertTrue(said.startswith("…") and said.endswith("end") and len(said) <= bar.SAID_MOST)

    def reply(self, text):
        view = bar.View(read_key="Ctrl + Caps Lock")
        view.change(0, reply=text)
        return bar.words_of(view.reply_parts()), view.more_line()

    def test_a_reply_shows_its_first_paragraph_whole_and_says_when_there_is_more(self):
        first = "The test passed. " + "It ran for a long time and covered every map of the game. " * 6
        self.assertEqual(self.reply(first.strip()), (first.strip(), ""))
        shown, more = self.reply(first + "\nDetails follow.\n\n- one")
        self.assertEqual(shown, first.strip())
        self.assertIn("Ctrl + Caps Lock", more)

    def test_markdown_is_not_shown(self):
        self.assertEqual(self.reply("## Done: **two** files in `src`, [one](http://x)\n")[0], "Done: two files in src, one")

    def test_a_reply_that_begins_with_a_diagram_shows_its_first_words(self):
        shown, more = self.reply("```mermaid\nflowchart TD\n  A --> B\n```\n\nThis is the flow.")
        self.assertEqual(shown, "This is the flow.")
        self.assertNotEqual(more, "")
        self.assertNotEqual(self.reply("---\n```\ncode\n```")[1], "")

    def test_a_first_paragraph_that_would_fill_the_screen_has_a_limit(self):
        shown, more = self.reply("word " * 1000)
        self.assertTrue(len(shown) <= bar.REPLY_MOST and shown.endswith("…") and more)

    def parts(self, text):
        view = bar.View()
        view.change(0, reply=text)
        return view.reply_parts()

    def test_bold_words_of_a_reply_are_bold_wherever_they_stand(self):
        for text, parts in (("**Done**. It works.", (("Done", True), (". It works.", False))),
                            ("It is **half right**, and **late**", (("It is ", False), ("half right", True), (", and ", False), ("late", True))),
                            ("**All of it.**", (("All of it.", True),)),
                            ("## **Two**  **weights**", (("Two", True), (" ", False), ("weights", True))),
                            ("- **Run `stop --all`** in [**one**](http://x)", (("Run stop --all", True), (" in ", False), ("one", True)))):
            with self.subTest(text=text):
                self.assertEqual(self.parts(text), parts)

    def test_asterisks_that_are_no_pair_make_nothing_bold_and_are_not_shown(self):
        for text, plain in (("**Done. It works.", "Done. It works."), ("2 ** 3 ** 4", "2 3 4"), ("Give it `**options` and `**more`.", "Give it options and more."),
                            ("Nothing **** here", "Nothing here"), ("******Done", "Done")):
            with self.subTest(text=text):
                self.assertEqual(self.parts(text), ((plain, False),))

    def test_the_limit_inside_a_bold_part_leaves_no_asterisks(self):
        for before in range(bar.REPLY_MOST - 12, bar.REPLY_MOST + 3):  # the cut wanders through the whole bold part
            with self.subTest(before=before):
                parts = self.parts("x" * before + " **bold words** " + "and more " * 9)
                shown = bar.words_of(parts)
                self.assertTrue(len(shown) <= bar.REPLY_MOST and shown.endswith("…") and "*" not in shown, shown[-20:])
        self.assertEqual(self.parts("**" + "word " * 1000 + "end**"), ((("word " * 1000)[:bar.REPLY_MOST - 1].rstrip() + "…", True),))
        self.assertEqual(self.parts("x" * (bar.REPLY_MOST - 6) + " **bold words** and more")[-1], ("bold…", True))

    def test_waiting_words_keep_the_bar_open_and_nobody_says_they_were_read(self):
        view = bar.View(idle_seconds=10)
        view.change(0, waiting=1)
        self.assertFalse(view.is_small(300))
        self.assertIn("Received", view.waiting_line())
        self.assertIn("not yet with Claude", view.waiting_line())
        view.change(301, waiting=2)
        self.assertIn("2", view.waiting_line())
        view.change(302, waiting=0)
        self.assertEqual((view.waiting_line(), view.is_small(313)), ("", True))

    def test_it_says_that_the_words_go_to_the_text_box(self):
        view = bar.View()
        for listening in ("pressed", "hold", "tap"):
            view.change(0, listening=listening, is_open=True, to_box=True)
            self.assertIn("text box", view.listening_line())


class SettingsTests(unittest.TestCase):
    def test_usual_values_and_wrong_ones(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            self.assertEqual(settings.load(path).talk_key, "capslock")
            path.write_text('{"talk_key": "f13", "idle_seconds": 5, "reply_seconds": 90, "python": "x"}', encoding="utf-8")
            loaded = settings.load(path)
            self.assertEqual((loaded.talk_key, loaded.idle_seconds, loaded.reply_seconds), ("f13", 5, 90))
            self.assertEqual(loaded.cache_minutes, {"claude": 60})
            path.write_text('{"cache_minutes": {"opencode": 5}}', encoding="utf-8")
            self.assertEqual(settings.load(path).cache_minutes, {"claude": 60, "opencode": 5})
            for name, wrong in (("idle_seconds", '"soon"'), ("cache_minutes", "60"), ("cache_minutes", '{"claude": 0}'), ("cache_minutes", '{"claude": "1h"}')):
                path.write_text(f'{{"{name}": {wrong}}}', encoding="utf-8")
                with self.assertRaisesRegex(ValueError, name):
                    settings.load(path)


class BrowserTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("windows", mock.Mock()), ("subprocess", mock.Mock()), ("webbrowser", mock.Mock())):
            patch = mock.patch.object(browser, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_page_gets_a_window_of_its_own_and_no_leftovers_of_the_extension(self):
        with mock.patch.object(browser, "program", lambda: "C:/x/chrome.exe"), mock.patch.dict(os.environ, {"ELECTRON_RUN_AS_NODE": "1", "VSCODE_PID": "7", "NODE_OPTIONS": "x"}):
            browser.open_window("file:///C:/a/talk.html#1")
        (command,), more = browser.subprocess.Popen.call_args
        self.assertEqual(command, ["C:/x/chrome.exe", "--app=file:///C:/a/talk.html#1"])
        self.assertFalse({"ELECTRON_RUN_AS_NODE", "VSCODE_PID", "NODE_OPTIONS"} & set(more["env"]))
        self.assertIn("PATH", {name.upper() for name in more["env"]})

    def test_without_such_a_browser_windows_chooses(self):
        with mock.patch.object(browser, "program", lambda: ""):
            browser.open_window("file:///x")
            browser.webbrowser.open.assert_called_once_with("file:///x")
            browser.webbrowser.open.return_value = False
            with self.assertRaises(OSError):
                browser.open_window("file:///x")

    def test_his_browser_is_taken_when_it_can_do_that_and_edge_otherwise(self):
        with tempfile.TemporaryDirectory() as folder:
            chrome, edge = Path(folder) / "chrome.exe", Path(folder) / "msedge.exe"
            for each in (chrome, edge):
                each.write_bytes(b"")
            for command, expected in ((f'"{chrome}" --single-argument %1', chrome), (f"{chrome} %1", chrome), ('"C:/x/firefox.exe" "%1"', edge), ("", edge)):
                found = {browser._CHOICE: "SomeHtml", r"SomeHtml\shell\open\command": command, browser._EDGE: str(edge)}
                with self.subTest(command), mock.patch.object(browser, "_value", lambda root, key, name="": found.get(key, "")):
                    self.assertEqual(browser.program(), str(expected))

    def test_a_page_of_a_connector_goes_to_what_windows_uses_for_it(self):
        with mock.patch.object(browser.os, "startfile") as start:
            browser.open_file("C:/x/a.html")
        start.assert_called_once_with("C:\\x\\a.html")


class ProgramTests(unittest.TestCase):
    """What a finished sentence leads to."""

    def setUp(self):
        self.sent, self.posts, self.fresh, self.now = [], [], {"state": "running"}, 0.0
        test = self

        class Bridge:
            def control(self):
                return test.fresh

            def send(self, name):
                test.posts.append(name)
                return True
        self.view = bar.View()
        self.program = voice.Conversation(self.sent.append, Bridge(), self.view, settings.Settings(), clock=lambda: self.now)
        self.program.told({"kind": "hello", "session_id": "s1"})

    def finish(self, meaning, control=None, purpose="send"):
        self.program.saw(control or {"state": "running"})
        self.program.pressed()
        self.program.ended(purpose)
        self.program.finished(meaning)
        self.program.wait()

    def heard(self):
        return [message["text"] for message in self.sent if message["kind"] == "heard"]

    def told(self):
        return [message["text"] for message in self.sent if message["kind"] == "unsent"]

    def test_the_bar_names_the_agent_of_this_conversation(self):
        self.assertEqual(self.view.agent, "")
        self.program.told({"kind": "hello", "session_id": "s1", "name": "Admiral"})
        self.assertEqual(self.view.agent, "Admiral")

    def test_a_sentence_goes_to_the_session(self):
        self.finish(words.Meaning("Hello."))
        self.assertEqual(self.sent, [{"kind": "heard", "text": "Hello.", "session_id": "s1"}])
        self.assertEqual((self.view.said, self.posts), ("Hello.", []))

    def test_cancel_and_silence_send_nothing(self):
        self.finish(words.Meaning(is_cancelled=True))
        self.assertIn("Cancelled", self.view.said)
        self.finish(words.Meaning())
        self.assertEqual((self.sent, self.posts), ([], []))

    # ---- not sent --------------------------------------------------------------------------
    def test_what_silence_ended_waits_in_the_bar_and_a_tap_sends_it(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.assertEqual((self.sent, self.view.unsent), ([], "Open the map."))
        self.assertTrue(self.program.has_unsent())
        self.program.send_unsent(to_box=False)
        self.assertEqual((self.heard(), self.view.unsent, self.program.has_unsent()), (["Open the map."], "", False))

    def test_a_hold_adds_to_it(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.finish(words.Meaning("Then start."))
        self.assertEqual((self.heard(), self.view.unsent), (["Open the map. Then start."], ""))

    def test_cancel_drops_it_and_a_new_start_after_cancel_does_too(self):
        for meaning, heard in ((words.interpret("Cancel."), []), (words.interpret("Cancel. Close it."), ["Close it."])):
            with self.subTest(meaning):
                self.sent.clear()
                self.finish(words.Meaning("Open the map."), purpose="keep")
                self.finish(meaning)
                self.assertEqual((self.heard(), self.view.unsent, self.told()), (heard, "", []))

    def test_a_stop_or_silence_leaves_it_waiting(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.finish(words.interpret("Stop."))
        self.finish(words.Meaning())
        self.finish(OSError("gone"))
        self.finish(words.Meaning(), purpose="drop")
        self.assertEqual((self.heard(), self.view.unsent), ([], "Open the map."))

    def test_a_tap_that_comes_before_the_text_still_sends_it(self):
        self.program.pressed()
        self.program.ended("keep")
        self.assertTrue(self.program.has_unsent())
        self.program.send_unsent(to_box=False)
        self.program.finished(words.Meaning("Open the map."))
        self.assertEqual((self.heard(), self.view.unsent), (["Open the map."], ""))

    def test_after_some_minutes_it_goes_to_the_chat_as_a_notice(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.now = 299
        self.program.tick()
        self.assertEqual(self.told(), [])
        self.now = 301
        self.program.tick()
        self.assertEqual((self.told(), self.heard(), self.program.has_unsent()), (["Open the map."], [], False))

    def test_it_does_not_expire_while_he_adds_to_it(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.now = 299
        self.program.pressed()
        self.now = 400
        self.program.tick()
        self.assertEqual(self.told(), [])

    def test_when_voice_ends_nothing_is_lost_silently(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.program.pressed()
        self.program.live("Then sta")
        self.program.leave()
        self.assertEqual(self.told(), ["Open the map. Then sta"])
        self.program.leave()
        self.assertEqual(len(self.told()), 1)

    def test_what_a_stop_dropped_is_told(self):
        self.finish(words.interpret("Open the map. Stop. Close it."))
        self.assertEqual((self.told(), self.heard()), (["Open the map."], ["Close it."]))

    # ---- stop ------------------------------------------------------------------------------
    def stop(self, scope, fresh):
        self.sent.clear()
        self.posts.clear()
        self.fresh = fresh
        self.program.stopped(scope)
        self.program.wait()
        self.assertEqual(self.sent, [{"kind": "stop", "scope": scope, "session_id": "s1"}])
        return self.posts

    def test_a_plain_stop_goes_to_the_bridge_only_when_the_pc_is_reserved_or_nobody_knows(self):
        self.assertEqual(self.stop("reply", {"state": "running"}), [])
        self.assertEqual(self.stop("reply", {"state": "checking_with_user"}), [])
        self.assertEqual(self.stop("reply", {"state": "running", "owner": "Unreal test"}), ["stop"])
        self.assertEqual(self.stop("reply", None), ["stop"])
        self.assertEqual(self.stop("reply", {}), ["stop"])
        self.assertEqual(self.stop("reply", {"state": "new"}), ["stop"])

    def test_the_key_stops_like_the_word_and_the_bar_opens_each_time(self):
        self.program._reach = types.SimpleNamespace(stop_all=lambda: self.fail("only the reply"), stop_one=lambda *_: self.fail("he is at home"))
        for fresh, posts in (({"state": "running"}, []), ({"state": "user_took_over", "owner": "Unreal test"}, ["stop"]), (None, ["stop"])):
            self.sent.clear()
            self.posts.clear()
            self.fresh, self.now = fresh, self.now + 1000
            self.assertTrue(self.view.is_small(self.now))
            self.program.stop_pressed()
            self.program.wait()
            self.assertEqual((self.sent, self.posts), ([{"kind": "stop", "scope": "reply", "session_id": "s1"}], posts))
            self.assertEqual((self.view.note, self.view.is_small(self.now)), ("Stopped.", False))

    def test_what_he_said_before_the_key_stopped_it_waits_and_silence_leaves_nothing(self):
        self.finish(words.Meaning(), purpose="stopped")
        self.assertEqual((self.view.said, self.view.unsent, self.program.has_unsent()), ("", "", False))
        self.program.pressed()
        self.program.ended("stopped")
        self.assertTrue(self.program.has_unsent())                   # its text is still to come
        self.program.finished(words.Meaning("Open the map."))
        self.assertEqual((self.sent, self.view.unsent), ([], "Open the map."))
        self.finish(words.Meaning("Then start."))
        self.assertEqual(self.heard(), ["Open the map. Then start."])

    def test_the_words_of_a_second_tap_wait_until_he_lets_go_or_stops(self):
        for purpose in ("send", "edit"):
            self.with_box()
            for does_stop in (False, True):
                with self.subTest(purpose, does_stop=does_stop):
                    self.sent.clear()
                    self.program.is_ending = lambda: True
                    self.finish(words.Meaning("Open the map."), purpose=purpose)
                    self.program.tick()
                    self.assertEqual((self.sent, self.view.unsent, self.in_box), ([], "", "" if purpose == "send" or not does_stop else "Open the map."))
                    if does_stop:
                        self.program.keep()
                    self.program.is_ending = lambda: False
                    self.program.tick()
                    self.assertEqual(self.view.unsent, "Open the map." if does_stop else "")
                    self.assertEqual(self.heard(), ["Open the map."] if purpose == "send" and not does_stop else [])
                    self.assertEqual(self.in_box, "Open the map." if purpose == "edit" else "")
            self.program.typed("cancel")

    def test_words_that_wait_for_the_key_are_told_when_voice_ends(self):
        self.program.is_ending = lambda: True
        self.finish(words.Meaning("Open the map."))
        self.program.leave()
        self.assertEqual((self.heard(), self.told()), ([], ["Open the map."]))

    def test_stop_everything_always_goes_to_the_bridge(self):
        self.assertEqual(self.stop("everything", {"state": "running"}), ["stop"])

    def test_only_stop_everything_reaches_the_workers(self):
        calls = []
        self.program._reach = types.SimpleNamespace(stop_all=lambda: (not calls.append("agents"), ""))
        self.stop("reply", None)
        self.assertEqual(calls, [])
        self.stop("everything", {"state": "running"})
        self.assertEqual((calls, self.view.note), (["agents"], "Stopped everything."))
        self.program._reach = types.SimpleNamespace(stop_all=lambda: (False, "Look at the tray icon."))
        self.stop("everything", {"state": "running"})
        self.assertEqual(self.view.note, "Stopped, but not every agent answered. Look at the tray icon.")

    def test_a_question_of_a_worker_stays_until_it_is_answered(self):
        self.program.heard_from("some", {"kind": "here", "agents": [{"id": "a1", "name": "invintiry"}]})
        self.program.heard_from("some", {"kind": "question", "agent": "a1", "question": {"id": "q", "text": "Bash: git push", "for": "show"}})
        self.assertEqual(self.view.question, "invintiry asks: Bash: git push")
        self.program.pressed()
        self.finish(words.Meaning("Yes."))
        self.assertEqual([message["kind"] for message in self.sent], ["heard"])  # the conversation passes it on
        self.assertFalse(self.view.is_small(10 ** 9))
        self.assertIn("git push", self.view.question)
        self.program.heard_from("some", {"kind": "question", "agent": "a1", "question": None})
        self.assertTrue(self.view.is_small(10 ** 9))

    # ---- the text box and reading ----------------------------------------------------------
    def with_box(self, held=""):
        """The box at the bar, without a window."""
        self.in_box, self.opened = held, 0

        def add(text):
            before, self.in_box = self.in_box, f"{self.in_box} {text}".strip()
            return bool(before)

        def open_box():
            self.opened += 1
            self.program.writes(True)
        self.program.add_to_box, self.program.open_box = add, open_box

    def test_words_with_shift_go_into_the_box_and_are_not_sent(self):
        self.with_box()
        self.finish(words.Meaning("Hello."), purpose="edit")
        self.assertEqual((self.in_box, self.opened, self.sent, self.view.is_writing), ("Hello.", 1, [], True))
        self.finish(words.Meaning("And more."), purpose="edit")           # it is open already
        self.assertEqual((self.in_box, self.opened, self.sent), ("Hello. And more.", 1, []))
        self.assertFalse(self.program.has_unsent())
        self.assertEqual(self.view.said_line(), "")                       # the bar does not show it as sent

    def test_kept_words_go_into_the_box_with_shift_too(self):
        self.with_box()
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.program.send_unsent(to_box=True)
        self.assertEqual((self.in_box, self.view.unsent, self.sent), ("Open the map.", "", []))
        self.finish(words.Meaning("One."), purpose="keep")
        self.finish(words.Meaning("Two."), purpose="edit")
        self.assertEqual((self.in_box, self.view.unsent, self.sent), ("Open the map. One. Two.", "", []))

    def test_the_mod_tells_how_the_reply_goes_on(self):
        self.program.told({"kind": "work", "now": "began", "seconds": 5})
        self.program.told({"kind": "work", "now": "thinks"})
        self.assertEqual(self.view.work.line(self.now), "Claude thinks · 0:05")

    def test_words_that_wait_for_a_running_step_are_shown_until_they_are_in(self):
        self.finish(words.Meaning("Use the map."))
        self.program.told({"kind": "waiting", "count": 1})
        self.assertEqual(self.view.waiting, 1)
        self.program.pressed()                       # he goes on speaking
        self.assertEqual(self.view.waiting, 1)
        self.program.told({"kind": "waiting", "count": 0})
        self.assertEqual(self.view.waiting_line(), "")

    def test_a_yes_for_the_text_box_answers_nothing(self):
        self.with_box()
        self.finish(words.Meaning("Yes."), {"state": "checking_with_user"}, purpose="edit")
        self.assertEqual((self.posts, self.sent, self.in_box), ([], [], "Yes."))

    def test_a_cancel_with_shift_writes_nothing_and_opens_nothing(self):
        self.with_box()
        for text in ("Hello. Cancel.", "Cancel.", ""):
            self.finish(words.interpret(text), purpose="edit")
        self.assertEqual((self.sent, self.in_box, self.opened), ([], "", 0))

    def test_reading_asks_the_mod_and_the_talk_goes_to_the_page(self):
        self.program.pages = mock.Mock()
        self.program.read()
        self.assertEqual(self.sent, [{"kind": "open"}])
        for message in ({"kind": "talk", "talk": {"id": "1"}, "is_asked": True}, {"kind": "part", "id": "1"}):
            self.program.told(message)
            self.program.pages.told.assert_called_with(message)

    def test_the_reply_is_stopped_without_waiting_for_the_bridge(self):
        slow = threading.Event()
        self.program._bridge = type("Slow", (), {"control": lambda _: slow.wait(5) and None, "send": lambda *_: self.posts.append("stop")})()
        begin = time.perf_counter()
        self.program.stopped("reply")
        self.assertLess(time.perf_counter() - begin, 0.1)
        self.assertEqual([message["kind"] for message in self.sent], ["stop"])
        slow.set()
        self.program.wait()
        self.assertEqual(self.posts, ["stop"])

    # ---- what he types -----------------------------------------------------------------------
    def type(self, text):
        self.program.told({"kind": "hello", "session_id": "s1", "typed": True})
        self.program.typed(text)
        self.program.wait()

    def test_typed_words_go_out_as_typed(self):
        self.type("Yes.\nLook at a_b.py")
        self.assertEqual(self.sent, [{"kind": "typed", "text": "Yes.\nLook at a_b.py", "session_id": "s1"}])
        self.assertEqual(self.view.said_line(), "Yes. Look at a_b.py")

    def test_typed_commands_do_the_same_as_spoken_ones(self):
        for text, kinds in (("stop", ["stop"]), ("Stop.", ["stop"]), ("STOP EVERYTHING", ["stop"]), ("cancel", []), ("Cancel!", []),
                            ("Stop. Use the other file.", ["typed"]), ("Don't stop", ["typed"]), ("press cancel", ["typed"]), ("stop\nthe server", ["typed"])):
            with self.subTest(text):
                self.sent.clear()
                self.type(text)
                self.assertEqual([each["kind"] for each in self.sent], kinds)
        self.sent.clear()
        self.type("stop everything")
        self.assertEqual(self.sent[0]["scope"], "everything")

    def test_spoken_words_that_wait_go_on_waiting_unless_he_types_cancel(self):
        self.finish(words.Meaning("Open the map."), purpose="keep")
        self.type("Something else.")
        self.type("stop")
        self.assertEqual(([each["kind"] for each in self.sent], self.view.unsent), (["typed", "stop"], "Open the map."))
        self.type("cancel")
        self.assertEqual((self.view.unsent, self.told()), ("", []))
        self.assertIn("Cancelled", self.view.said)

    def test_typed_words_that_come_back_go_into_the_box_and_never_become_spoken(self):
        back = []
        self.program.put_back = back.append
        self.program.told({"kind": "undrafted", "text": "Open the map.", "typed": True, "why": "Claude was stopped."})
        self.assertEqual((back, self.view.unsent, self.view.note, self.view.has_draft), (["Open the map."], "", "Claude was stopped.", True))

    def test_the_bar_tells_of_words_in_the_closed_box(self):
        view = bar.View(idle_seconds=12, write_key="Alt + Caps Lock")
        view.change(0, is_writing=True)
        self.assertEqual((view.is_small(9999), view.draft_line()), (False, ""))
        view.change(10_000, is_writing=False, has_draft=True)
        self.assertIn("Alt + Caps Lock", view.draft_line())
        self.assertTrue(view.is_small(10_013))      # they wait without holding the bar open

    def test_when_voice_ends_the_typed_words_are_told(self):
        self.program.leave(" Half a thought\n")
        self.assertEqual(self.sent, [{"kind": "unsent", "text": "Half a thought", "typed": True}])

    # ---- the takeover question -------------------------------------------------------------
    def test_yes_and_no_answer_the_takeover_question_only_while_it_is_asked(self):
        asking = self.fresh = {"state": "checking_with_user"}
        self.finish(words.Meaning("Yes."), asking)
        self.finish(words.Meaning("No."), asking)
        self.assertEqual((self.posts, self.sent), (["takeover", "resume"], []))
        self.finish(words.Meaning("Yes."))
        self.assertEqual(self.sent[-1]["text"], "Yes.")

    def test_an_answer_that_comes_too_late_changes_nothing(self):
        self.program.saw({"state": "checking_with_user"})
        self.program.pressed()
        self.program.saw({"state": "stopped"})
        self.program.ended("send")
        self.program.finished(words.Meaning("No."))
        self.program.wait()
        self.assertEqual((self.posts, self.sent), ([], []))
        self.assertIn("no longer", self.view.said)

    # ---- the bar ---------------------------------------------------------------------------
    def test_the_bar_says_listening_only_when_the_microphone_delivers(self):
        self.program.pressed()
        self.assertEqual((self.view.listening, self.view.is_open), ("pressed", False))
        self.program.opened()
        self.assertTrue(self.view.is_open)
        self.program.ended("send")
        self.program.opened()  # the last sound may arrive late
        self.assertEqual((self.view.listening, self.view.is_open), (None, False))

    def test_a_problem_is_shown_and_told(self):
        self.finish(OSError("the engine ended"))
        self.assertEqual(self.sent[0]["kind"], "problem")
        self.assertIn("the engine ended", self.view.said)

    def test_replies_show_in_the_bar(self):
        self.program.told({"kind": "reply", "text": "Done.", "from": "Orchestrator"})
        self.assertEqual(self.view.reply_parts(), (("Done.", False),))
        self.program.told({"kind": "warning", "text": "Low disk."})
        self.assertEqual(self.view.note, "Low disk.")


if __name__ == "__main__":
    unittest.main()
