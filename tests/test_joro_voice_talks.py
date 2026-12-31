"""Whom he is with, and what goes back and forth there. Without programs or windows: the connector's messages are written here."""

import json
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent / "joro_voice"
sys.path[:0] = [str(HERE.parents[1] / "mods/joro-voice/speech"), str(HERE)]
import bar  # noqa: E402
import agents  # noqa: E402
import contract  # noqa: E402
import said  # noqa: E402
import settings  # noqa: E402
import voice  # noqa: E402
import words  # noqa: E402

UNREAL = {"id": "aa750f2d", "name": "Unreal", "platform": "claude", "task": "build the arena", "state": "working"}
INVINTIRY = {"id": "aa91c0de", "name": "Invintiry", "platform": "claude", "task": "login fix", "state": "waiting"}
NAMELESS = {"id": "bb12", "platform": "claude", "task": "read the logs", "state": "waiting"}


class Reach:
    """What a connector was told. Everything that joro-voice says has to be as agreed."""

    def __init__(self):
        self.told, self.stops, self.answer = [], [], (True, "")

    def tell(self, connector, message):
        contract.check(message)
        self.told.append(message)

    def stop_one(self, *agent):
        self.stops.append(agent)
        return self.answer

    def stop_all(self):
        self.stops.append("all")
        return True, ""


class Bridge:
    def __init__(self):
        self.posts, self.state, self.fresh, self.asked_for = [], {"state": "running"}, None, 0

    def control(self):
        self.asked_for += 1
        return self.fresh or self.state

    def send(self, name):
        self.posts.append(name)


class TalksTests(unittest.TestCase):
    def setUp(self):
        self.home, self.now, self.reach, self.bridge, self.opened = [], 0.0, Reach(), Bridge(), []
        self.view = bar.View(read_key="Ctrl + Caps Lock", write_key="Alt + Caps Lock")
        self.program = voice.Conversation(self.home.append, self.bridge, self.view, settings.Settings(), clock=lambda: self.now, reach=self.reach, wall=lambda: 1000 + self.now)
        self.box = []
        self.program.put_back, self.program.open_file = self.box.append, self.opened.append
        self.program.told({"kind": "hello", "session_id": "s1", "typed": True, "name": "Admiral"})
        self.program.able("some", {"talk", "stop", "questions", "page"})
        self.here(UNREAL, INVINTIRY, NAMELESS)

    def here(self, *agents, connector="some"):
        self.hear("here", connector=connector, agents=list(agents))

    def hear(self, kind, connector="some", **more):
        message = {"kind": kind, **more} if kind == "here" else {"kind": kind, "agent": UNREAL["id"], **more}
        contract.check(message)
        self.program.heard_from(connector, message)

    def join(self):
        self.program.typed("/talk --switch claude unreal")
        self.hear("joined")
        self.reach.told.clear()

    def speak(self, text, meanwhile=lambda: None):
        self.look()
        self.program.pressed()
        meanwhile()
        self.program.ended("send")
        self.program.finished(words.interpret(text))
        self.program.wait()

    def look(self):
        """What the window does when it has drawn the bar: here there is room for everything."""
        self.view.seen = self.view.question

    def type(self, text):
        self.look()
        self.program.typed(text)

    def ask(self, number="q1", text="Bash: git push", **more):
        self.hear("question", question={"id": number, "text": text, "whole": True, "for": "user", **more})

    def said(self):
        return [(message["text"], message["spoken"], message["when"]) for message in self.reach.told if message["kind"] == "say"]

    def last(self):
        return self.reach.told[-1]["id"]

    def notes(self):
        """What home was told of his talks: from whom, the outcome, the text and the changed instructions."""
        return [(message["from"], message["outcome"], message["text"], message["changed"]) for message in self.home if message["kind"] == "note"]

    def to_home(self):
        return [message["text"] for message in self.home if message["kind"] in ("heard", "typed")]

    # ---- the agreement -----------------------------------------------------------------------
    def test_the_conversation_in_the_contract(self):
        """Its lines, one after the other: what we have to say comes from what he does, and nothing else is said."""
        self.here({**UNREAL, "id": "aa75"})
        does = iter((lambda: self.program.typed("/talk --switch claude aa75"), lambda: self.speak("Use the other map."), lambda: self.speak("Interrupt."),
                     lambda: self.speak("Yes, do it."), lambda: self.program.typed("/talk --switch admiral")))
        for line in contract.CONTRACT["conversation"]:
            side, message = line[0], json.loads(line[2:])
            if side == ">":
                self.program.heard_from("some", message)
                continue
            next(does)()
            self.assertEqual(self.reach.told, [message])
            self.reach.told.clear()
        self.assertEqual((self.reach.told, self.to_home(), self.view.agent), ([], [], "Admiral"))

    # ---- the page of a talk, and the way home that the agent takes ----------------------------
    def with_page(self, is_kept=False):
        """What the page is told, by its kind and as it stands at that moment."""
        self.page, self.program.pages = [], mock.Mock()
        self.program.pages.told = lambda message: self.page.append(json.loads(json.dumps(message)))
        self.program.pages.is_kept.return_value = is_kept
        self.program.able("some", {"talk", "stop", "questions", "page", "note", "said"})

    def says(self, number, who, text, **more):
        self.hear("said", number=number, who=who, text=text, **more)

    def test_the_conversation_on_the_page_in_the_contract(self):
        self.here({**UNREAL, "id": "aa75"})
        self.with_page()
        does = iter((lambda: self.program.typed("/talk --switch claude aa75"), self.program.read, lambda: self.speak("Bring me back, nothing to report.")))
        for line in contract.CONTRACT["conversation_on_the_page"]:
            message = json.loads(line[2:])
            if line[0] == ">":
                self.program.heard_from("some", message)
                continue
            if not self.reach.told:
                next(does)()
            self.assertEqual(self.reach.told, [message])
            self.reach.told.clear()
        self.assertEqual([each["kind"] for each in self.page], ["talk", "part", "part", "over"])
        self.assertTrue(self.page[0]["is_asked"])
        self.assertEqual(self.page[0]["talk"], {"id": "some-aa75", "name": "Unreal", "about": "build the arena", "is_home": False, "caller": "", "asks": None, "exchanges": [
            {"number": 1, "at": 1798689900000, "parts": [{"who": "other", "text": "Build the arena."}, {"who": "tools", "calls": [{"name": "Bash", "text": "git status"}]},
                                                         {"who": "claude", "text": "The arena is half built."}]}]})
        self.assertEqual([(each["number"], each["index"], each["part"]["text"]) for each in self.page[1:3]], [(2, 0, "Bring me back, nothing to report."), (2, 1, "You are on your way.")])
        self.assertEqual((self.notes(), self.view.agent, self.view.note), ([("Unreal", "nothing", "", None)], "Admiral", "Unreal: You are on your way."))

    def test_the_key_brings_the_page_and_asks_only_once(self):
        self.with_page()
        self.join()
        self.program.read()
        self.program.read()
        self.assertEqual([each["kind"] for each in self.reach.told], ["history"])
        self.says(1, "agent", "Half.", state="running")
        self.assertEqual(self.page, [])                        # not before all of it is there
        self.hear("history_ready")
        self.says(1, "agent", "Half. And whole.")
        self.program.read()
        self.assertEqual([(each["kind"], each.get("is_asked")) for each in self.page], [("talk", True), ("part", None), ("talk", True)])
        self.assertEqual(self.page[2]["talk"]["exchanges"][0]["parts"], [{"who": "claude", "text": "Half. And whole."}])
        self.assertEqual(self.reach.told[1:], [])

    def test_an_older_agent_or_a_silent_one_gives_no_talk(self):
        self.with_page()
        self.join()
        self.program.read()
        self.hear("refused", to="history", code="older", why="x")
        self.assertEqual([each["kind"] for each in self.reach.told], ["history", "page"])
        self.program.read()
        self.hear("refused", to="history", code="failed", why="There is nothing to read yet.")
        self.assertEqual(self.view.note, "There is nothing to read yet.")
        self.program.read()
        self.says(1, "agent", "One")
        self.now += 11
        self.program.tick()
        self.assertIn("did not give its conversation", self.view.note)
        # He asks again while the first answer is still on its way: it is one talk, in its order.
        self.says(2, "user", "Two")
        self.program.read()
        self.says(3, "agent", "Three")
        self.hear("history_ready")
        for number, who, text in ((1, "agent", "One"), (2, "user", "Two"), (3, "agent", "Three")):
            self.says(number, who, text)
        self.hear("history_ready")
        self.assertEqual([part["text"] for each in self.page[-1]["talk"]["exchanges"] for part in each["parts"]], ["One", "Two", "Three"])

    def test_a_page_that_he_has_read_goes_on_when_he_is_there_again(self):
        self.with_page(is_kept=True)
        self.program.typed("/talk --switch claude unreal")
        self.hear("joined")
        self.assertEqual(self.reach.told[-1]["kind"], "history")
        self.says(1, "other", "Build it.")
        self.hear("history_ready")
        self.assertEqual([(each["kind"], each["is_asked"]) for each in self.page], [("talk", False)])

    def test_its_question_stands_whole_on_the_page_until_it_is_answered(self):
        self.with_page()
        self.join()
        self.program.read()
        self.says(1, "agent", "I push.")
        self.ask(text="Bash: git push \u202e", whole=False)
        self.hear("history_ready")
        self.assertEqual(self.page[0]["talk"]["asks"], "Bash: git push <202E>")
        self.says(2, "user", "Now?")                            # his words come after it, though he said them before
        self.assertEqual([len(each["parts"]) for each in self.program._talks._talks["some", UNREAL["id"]].reading.talk()["exchanges"]], [1, 1])
        self.hear("question", question=None)
        self.hear("question", question=None)
        self.assertEqual([(each["kind"], each.get("text")) for each in self.page[1:]], [("part", None), ("asks", None)])
        self.ask(number="q2", text="Bash: x", **{"for": "show"})
        self.assertEqual(len(self.page), 3)                     # that one is answered by somebody else

    def test_the_page_names_the_one_who_gave_it_its_tasks_when_that_is_home(self):
        for caller, name in (("s1", "Admiral"), ("another", ""), ("", "")):
            self.here({**UNREAL, "caller": caller})
            self.with_page()
            self.join()
            self.program.read()
            self.hear("history_ready")
            self.assertEqual(self.page[0]["talk"]["caller"], name)
            self.program.typed("/talk --switch home")

    def test_the_agent_brings_him_home_with_or_without_a_note(self):
        for report, asks_note, outcome in (("note", True, []), ("nothing", False, ["nothing"])):
            with self.subTest(report):
                self.home.clear()
                self.with_notes()
                self.talk()
                self.hear("reply", text="**Bye**. Good luck.")
                self.reach.told.clear()
                self.hear("go_home", report=report)
                self.assertEqual([(each["kind"], each["note"]) for each in self.reach.told], [("leave", asks_note)])
                self.assertEqual(([each[1] for each in self.notes()], self.view.agent), (outcome, "Admiral"))

    def test_what_he_keeps_to_himself_stays_so_also_with_nothing_to_report(self):
        self.with_notes()
        self.talk()
        self.speak("Keep it between you.")
        self.hear("go_home", report="nothing")
        self.assertEqual([each[1] for each in self.notes()], ["private"])

    def test_he_stays_when_he_has_gone_on_meanwhile(self):
        for goes_on in (self.program.pressed, lambda: self.program.writes(True), lambda: self.program.typed("One more thing.")):
            self.with_notes()
            self.talk()
            goes_on()
            self.hear("go_home", report="note")
            self.assertEqual(self.view.agent, "Unreal")
            self.assertIn("You stay with Unreal", self.view.note)
            self.program.ended("drop")
            self.program.finished(words.interpret("x"))
            self.program.writes(False)
            self.leave()

    def test_he_stays_while_his_last_words_are_still_written_down(self):
        self.with_notes()
        self.talk()
        self.look()
        self.program.pressed()
        self.program.ended("send")                              # the engine still works on them
        self.hear("go_home", report="note")
        self.assertEqual(self.view.agent, "Unreal")
        self.program.finished(words.interpret("One more thing."))
        self.assertEqual((self.reach.told[-1]["kind"], self.reach.told[-1]["text"]), ("say", "One more thing."))
        self.hear("arrived", id=self.last())
        self.program.pressed()
        self.program.ended("drop")                              # a slip of the key is no word
        self.hear("go_home", report="note")
        self.assertEqual(self.view.agent, "Admiral")

    def test_the_way_home_that_the_bar_names_is_understood(self):
        for name in ("Admiral", ""):
            self.program.told({"kind": "hello", "session_id": "s1", "typed": True, "name": name})
            self.with_notes()
            self.talk()
            self.program.pressed()
            self.hear("go_home", report="note")
            self.program.ended("drop")
            self.program.finished(words.interpret("x"))
            self.speak(self.view.note.partition('"')[2].partition('"')[0])
            self.assertIsNone(self.program._talks.away)

    def test_a_time_that_the_connector_tells_goes_before_what_its_work_shows(self):
        self.join()
        self.hear("cache", at=1_000_000, lifetime=300)
        self.now = 240
        self.assertEqual(self.view.age(1240), (("4m",), False))
        self.hear("work", now="began", seconds=0)
        self.hear("work", now="answer")
        self.assertEqual(self.view.age(1240), (("4m",), False))
        self.now = 400
        self.assertEqual(self.view.age(1400), (("6m",), True))
        self.hear("cache", at=1_390_000)
        self.assertEqual(self.view.age(1400), ((), False))

    # ---- switching ---------------------------------------------------------------------------
    def test_he_switches_by_id_or_name_and_comes_back(self):
        for to in ("claude aa75", "claude unreal", " CLAUDE   Un-Real "):
            with self.subTest(to):
                self.program.told({"kind": "switch", "to": to})
                self.assertEqual(self.reach.told, [{"kind": "join", "agent": UNREAL["id"]}])
                self.assertEqual((self.view.agent, self.view.is_away), ("Admiral", False))   # not before it says so
                self.hear("joined")
                self.assertEqual((self.view.agent, self.view.is_away), ("Unreal", True))
                self.program.typed("/talk --switch " + ("admiral" if to != "claude aa75" else "home"))
                self.assertEqual(self.reach.told[1:], [{"kind": "leave", "agent": UNREAL["id"], "note": False}])
                self.assertEqual((self.view.agent, self.view.is_away), ("Admiral", False))
                self.reach.told.clear()

    def test_several_that_match_are_a_list_and_a_number_chooses(self):
        for choose in (lambda: self.speak("Number two."), lambda: self.program.typed("2")):
            self.program.typed("/talk --switch claude aa")
            self.assertEqual(self.view.choices, ("1   aa75   Unreal, build the arena", "2   aa91   Invintiry, login fix"))
            self.assertFalse(self.view.is_small(10 ** 9))
            choose()
            self.assertEqual((self.reach.told, self.view.choices), ([{"kind": "join", "agent": INVINTIRY["id"]}], ()))
            self.now += 10
            self.program.tick()                    # it did not answer
            self.assertIn("did not answer", self.view.note)
            self.assertEqual((self.reach.told[-1]["kind"], self.view.agent), ("leave", "Admiral"))
            self.reach.told.clear()

    def test_a_list_does_not_swallow_a_sentence(self):
        self.program.typed("/talk --switch claude")
        self.assertEqual(len(self.view.choices), 3)
        self.assertIn("read the logs", self.view.choices[2])
        self.speak("Two maps are missing.")
        self.assertEqual((self.to_home(), self.view.choices), (["Two maps are missing."], ()))
        self.speak("2")                            # there is no list any more
        self.assertEqual(self.to_home()[1:], ["2"])
        self.program.typed("/talk --switch claude aa")
        self.program.typed("cancel")
        self.assertEqual((self.view.choices, self.reach.told), ((), []))

    def test_who_cannot_be_reached_is_told(self):
        self.program.heard_from("inside", {"kind": "here", "agents": [{**NAMELESS, "id": "cc", "name": "Old"}]})
        for to, told in (("claude zz", "called zz"), ("opencode x", "No open agent of opencode"), ("claude old", "cannot be reached"), ("", "/talk --switch claude"),
                         ("unreal", "/talk --switch claude"), ("home", "at home already")):
            with self.subTest(to):
                self.program.told({"kind": "switch", "to": to})
                self.assertIn(told, self.view.note)
        self.assertEqual(self.reach.told, [])
        self.program.typed("/talk --switch claude aa75")
        self.hear("refused", to="join", code="older", why="Close it and start it again.")
        self.assertEqual((self.view.note, self.view.agent), ("Close it and start it again.", "Admiral"))
        self.hear("joined")                        # too late: he was told that it did not work
        self.assertEqual(self.view.agent, "Admiral")

    def test_from_one_agent_to_another_he_leaves_the_first(self):
        self.join()
        self.program.typed("/talk --switch claude aa91")
        self.assertEqual([(message["kind"], message["agent"]) for message in self.reach.told], [("leave", UNREAL["id"]), ("join", INVINTIRY["id"])])

    def test_an_agent_that_closes_brings_him_home(self):
        for close in (lambda: self.hear("left", why="Unreal has closed."), lambda: self.here(INVINTIRY), lambda: self.program.lost("some")):
            self.here(UNREAL, INVINTIRY)
            self.program.able("some", {"talk"})
            self.join()
            close()
            self.assertEqual((self.view.agent, self.view.note, self.view.is_away), ("Admiral", "Unreal has closed.", False))
            self.assertNotIn("leave", [message["kind"] for message in self.reach.told])

    def test_he_says_whom_he_wants_to_talk_to(self):
        architect = {"id": "cc31", "name": "Software Architect", "platform": "claude", "task": "build the text box", "state": "waiting"}
        self.here(UNREAL, INVINTIRY, architect)
        for text, agent in (("Talk to the architect.", architect), ("Let me speak with Unreal, please.", UNREAL), ("Switch to Invintiry.", INVINTIRY),
                            ("I want to talk to the software architect", architect), ("Okay, switch me over to Unreal now.", UNREAL), ("switch to cc31", architect),
                            ("talk to build the text box", architect)):
            for give in (self.speak, self.program.typed):
                with self.subTest(text, way=give.__name__):
                    self.reach.told.clear()
                    give(text)
                    self.assertEqual(self.reach.told, [{"kind": "join", "agent": agent["id"]}])
                    self.program.heard_from("some", {"kind": "joined", "agent": agent["id"]})
                    self.assertEqual(self.view.agent, agent["name"])
                    give("Back to Admiral.")
                    self.assertEqual((self.view.agent, self.to_home()), ("Admiral", []))

    def test_the_ways_home(self):
        for text in ("Back to Admiral.", "Go back to Admiral, please.", "Take me back to Admiral.", "talk to admiral", "Switch back to Admiral.", "Back home."):
            self.join()
            self.speak(text)
            self.assertEqual((self.view.agent, self.reach.told[0]["kind"]), ("Admiral", "leave"), text)

    def test_a_way_home_with_more_in_it_is_for_the_agent(self):
        for text in ("Okay, bring me back to Admiral, nothing to report.", "Bring me back to Admiral. Nothing to report.", "back to admiral. no need to report anything",
                     "take me back to admiral no report", "Bring me back to the admiral and write a note.", "bring me home, nothing to report"):
            for is_spoken in (True, False):
                with self.subTest(text, is_spoken=is_spoken):
                    self.join()
                    (self.speak if is_spoken else self.program.typed)(text)
                    self.assertEqual([(each["kind"], each.get("text")) for each in self.reach.told], [("say", text)])
                    self.assertEqual((self.view.agent, self.view.unsent, self.box), ("Unreal", "", []))
                    self.hear("arrived", id=self.last())
                    self.program.typed("/talk --switch home")

    def test_a_sentence_that_only_holds_such_words_is_a_message(self):
        for text in ("Switch to dark mode.", "Switch to the other map.", "Go back to the old version.", "Talk to the user about the bug we had.", "Tell the architect to switch to Unreal.",
                     "Switch to Unreal and run the test.", "I talked to Unreal.", "Let's talk about Unreal.", "Go to sleep.", "Talk to me.", "Back to the drawing board.", "switch to main", "Switch to the French version.",
                     "Talk to you later.", "Talk to you soon!", "Speak to you tomorrow.", "Talk to ya later.", "I will talk to you.", "Chat with you Monday.", "Talk to someone else.", "Back to you."):
            for give in (self.speak, self.program.typed):
                give(text)
                self.assertEqual((self.to_home()[-1:], self.reach.told, self.view.unsent), ([text], [], ""))

    def test_more_words_than_a_name_are_a_message(self):
        architect = {"id": "cc31", "name": "Software Architect", "platform": "claude", "task": "build the text box", "state": "waiting"}
        for there in ((UNREAL, architect), (UNREAL,)):
            self.here(*there)
            for text in ("Bring me to the point.", "Talk to the architect about it.", "Talk to Unreal about it", "Take me to the next step.", "talk to unreal first"):
                for give in (self.speak, self.program.typed):
                    with self.subTest(text, there=len(there), way=give.__name__):
                        give(text)
                        self.assertEqual((self.to_home()[-1:], self.reach.told, self.view.unsent), ([text], [], ""))

    def test_a_part_of_a_word_is_no_name(self):
        self.here(UNREAL, {"id": "cc31", "name": "Pages", "platform": "claude", "task": "fix main page", "state": "waiting"})
        for text in ("Switch to main.", "Switch to real", "switch to page"):
            self.speak(text)
            self.assertEqual((self.to_home()[-1:], self.reach.told), ([text], []))

    def test_a_name_that_fits_nobody_is_never_guessed(self):
        for text, name in (("Talk to Lunaport.", "Lunaport"), ("Switch to Unrear.", "Unrear"), ("Let me talk to the inventory.", "inventory")):
            self.speak(text)
            self.assertEqual((self.view.note, self.view.unsent), (f"Nobody who is open is called {name}. Open: Unreal, Invintiry, read the logs.", text))
            self.assertEqual((self.reach.told, self.to_home()), ([], []))
            self.program.typed("cancel")
        self.program.typed("talk to lunaport")
        self.assertEqual((self.box, self.to_home()), (["talk to lunaport"], []))
        self.program.told({"kind": "switch", "to": "claude lunaport"})
        self.assertIn("called lunaport. Open: Unreal", self.view.note)

    def test_a_word_is_not_taken_for_the_beginning_of_an_id(self):
        self.here({**UNREAL, "id": "beefcafe"})
        self.speak("Talk to beef.")
        self.assertEqual((self.reach.told, "Nobody" in self.view.note), ([], True))
        self.program.typed("/talk --switch claude beef")      # the command says that it is one
        self.assertEqual(self.reach.told, [{"kind": "join", "agent": "beefcafe"}])

    def test_a_wish_begun_with_somebody_who_closed_meanwhile_comes_back(self):
        self.join()
        self.speak("Talk to Invintiry.", meanwhile=lambda: self.hear("left", why="Unreal has closed."))
        self.assertEqual((self.reach.told, self.view.agent, self.view.unsent), ([], "Admiral", "Talk to Invintiry."))

    def test_without_anybody_to_reach_such_words_are_messages(self):
        """As long as no connector is there: nothing that he said until now may get lost or be held."""
        self.program.lost("some")
        self.program.heard_from("workers", {"kind": "here", "agents": [{**NAMELESS, "id": "cc"}]})
        for text in ("Talk to Lunaport.", "Switch to Unreal.", "Let me talk to the architect."):
            self.speak(text)
            self.assertEqual((self.to_home()[-1], self.view.unsent), (text, ""))

    def test_two_with_the_same_word_are_a_list(self):
        self.here({**UNREAL, "name": "Unreal Architect"}, {**INVINTIRY, "name": "Software Architect"})
        self.speak("Talk to the architect.")
        self.assertEqual((len(self.view.choices), self.reach.told), (2, []))
        self.speak("The second one.")
        self.assertEqual(self.reach.told, [{"kind": "join", "agent": INVINTIRY["id"]}])

    def test_he_changes_his_mind_while_the_agent_has_not_answered(self):
        self.speak("Talk to Unreal.")
        self.speak("Talk to Invintiry.")
        self.hear("joined")                                   # the first, too late
        self.assertEqual(self.view.agent, "Admiral")
        self.speak("Back to Admiral.")
        self.assertEqual([(message["kind"], message["agent"][:4]) for message in self.reach.told], [("join", "aa75"), ("leave", "aa75"), ("join", "aa91"), ("leave", "aa91")])
        self.assertEqual((self.view.agent, self.view.note), ("Admiral", "You stay at home."))

    # ---- home switches him -------------------------------------------------------------------
    def wish(self, to, number="7"):
        self.home.clear()
        self.program.told({"kind": "switch", "to": to, "id": number})
        return self.home[-1] if self.home else None

    def test_home_switches_him_and_the_bar_says_who_did(self):
        self.assertIsNone(self.wish("Unreal"))                # not before the agent has answered
        self.hear("joined")
        self.assertEqual((self.view.agent, self.view.note), ("Unreal", "Admiral switched you to Unreal."))
        self.assertEqual((self.home[-1]["kind"], self.home[-1]["id"], self.home[-1]["is_done"]), ("switched", "7", True))
        self.speak("Use the other map.")
        self.assertEqual(self.said(), [("Use the other map.", True, "ask")])
        self.assertIn("only they can leave", self.wish("Invintiry")["text"])
        self.assertEqual(self.view.agent, "Unreal")
        self.program.typed("/talk --switch home")
        self.program.typed("/talk --switch claude unreal")
        self.hear("joined")
        self.assertEqual(self.view.note, "")                  # this time it was he

    def test_home_hears_why_not_and_who_is_open(self):
        listed = self.wish("")
        self.assertTrue(listed["is_done"] and all(each in listed["text"] for each in (UNREAL["id"], "Unreal", "build the arena", "read the logs")))
        for to, why in (("Lunaport", "Nobody is called 'Lunaport'"), ("claude", "Nobody is called"), ("Unrea", "Nobody is called")):
            answer = self.wish(to)
            self.assertEqual((answer["is_done"], why in answer["text"], "Invintiry" in answer["text"]), (False, True, True), to)
        self.here({**UNREAL, "name": "Unreal Architect"}, {**INVINTIRY, "name": "Software Architect"})
        self.assertIn("Several are called 'architect'", self.wish("architect")["text"])
        self.assertEqual((self.view.choices, self.reach.told), ((), []))
        self.here(UNREAL)
        for end in (lambda: self.hear("refused", to="join", code="older", why="Too old."), lambda: self.here(), lambda: (setattr(self, "now", self.now + 6), self.program.tick()),
                    lambda: self.speak("Back to Admiral.")):
            self.here(UNREAL)
            self.assertIsNone(self.wish(UNREAL["id"]))
            end()
            answers = [message for message in self.home if message["kind"] == "switched"]
            self.assertEqual([(answer["id"], answer["is_done"]) for answer in answers], [("7", False)])

    def test_the_names_of_those_who_are_open_are_a_hint_for_the_engine(self):
        self.assertEqual(self.program.names(), ("Admiral", "Unreal", "Invintiry"))
        known = words.parse("Unreal\nHermod: her mod")
        hinted = known.with_names(self.program.names())
        self.assertEqual((hinted.hint, known.hint), ("Unreal, Hermod, Admiral, Invintiry.", "Unreal, Hermod."))
        self.assertEqual(hinted.correct("Ask her mod."), "Ask Hermod.")
        self.assertEqual(words.parse("").with_names(("A", "B")).hint, "A, B.")
        self.assertLessEqual(len(known.with_names([f"Name{number}" for number in range(500)]).hint), words.HINT_MOST)
        self.program.lost("some")
        self.assertEqual(self.program.names(), ("Admiral",))

    # ---- his words ---------------------------------------------------------------------------
    def test_words_stop_and_reading_go_to_the_agent_he_is_with(self):
        self.join()
        self.speak("Use the other map.")
        self.program.typed("/compact")
        self.assertEqual((self.said(), self.to_home()), ([("Use the other map.", True, "ask"), ("/compact", False, "ask")], []))
        self.program.read()
        self.assertEqual(self.reach.told[-1], {"kind": "page", "agent": UNREAL["id"]})
        self.hear("page_ready", path="C:\\x\\page.html")
        self.assertEqual(self.opened, ["C:\\x\\page.html"])
        self.program.heard_from("some", {"kind": "page_ready", "agent": UNREAL["id"], "path": "C:\\x\\evil.exe"})
        self.assertEqual((self.opened, "no page" in self.view.note), (["C:\\x\\page.html"], True))
        self.program.stopped("reply")
        self.program.wait()
        self.assertEqual((self.reach.stops, [message["kind"] for message in self.home]), ([("some", UNREAL["id"])], []))
        self.reach.answer = False, "It hangs."
        self.program.stopped("reply")
        self.program.wait()
        self.assertEqual(self.view.note, "It did not stop. It hangs.")
        self.program.stopped("everything")
        self.program.wait()
        self.assertEqual((self.reach.stops[-1], self.home[-1]["scope"]), ("all", "everything"))

    def test_words_never_go_to_somebody_he_was_not_with_when_he_began(self):
        self.join()
        self.speak("For Unreal.", meanwhile=lambda: self.hear("left", why="Unreal has closed."))
        self.assertEqual((self.said(), self.to_home(), self.view.unsent), ([], [], "For Unreal."))
        self.program.told({"kind": "switch", "to": "claude aa75"})
        self.program.typed("Too early.")
        self.assertEqual((self.said(), self.to_home(), self.box), ([], [], ["Too early."]))

    def shifted(self, text, meanwhile=lambda: None):
        """He speaks with Shift, and the box at the bar gets the words."""
        def open_box():
            self.program.writes(True)
        self.program.add_to_box, self.program.open_box = lambda text: self.box.append(text) or len(self.box) > 1, open_box
        self.look()
        self.program.pressed()
        self.program.ended("edit")
        meanwhile()
        self.program.finished(words.interpret(text))

    def enter(self):
        text, self.box[:] = " ".join(self.box), []
        self.program.typed(text)
        self.program.writes(False)

    def test_words_with_shift_go_to_the_one_he_is_with_when_he_presses_enter(self):
        self.shifted("Hello.")
        self.assertEqual((self.box, self.home, self.said()), (["Hello."], [], []))
        self.program.writes(False, "Hello.")                    # Esc
        self.join()
        self.program.writes(True)
        self.enter()
        self.assertEqual((self.to_home(), self.said()), ([], [("Hello.", False, "ask")]))      # not as spoken

    def test_a_yes_with_shift_answers_the_question_that_stood_there_when_he_spoke(self):
        self.join()
        self.ask()
        self.shifted("Yes.")
        self.enter()
        self.assertEqual([(each["question"], each["allow"]) for each in self.reach.told if each["kind"] == "answer"], [("q1", True)])
        self.reach.told.clear()
        self.ask("q2", "Bash: ls")
        self.shifted("Yes.", meanwhile=lambda: self.ask("q3", "Bash: rm -r /"))      # a newer one, before the words were written down
        self.look()
        self.enter()
        self.assertEqual([each for each in self.reach.told if each["kind"] == "answer"], [])

    def test_words_behind_a_draft_count_from_when_the_draft_was_begun(self):
        self.join()
        self.ask()
        self.look()
        self.program.writes(True)
        self.program.writes(False, "ye")
        self.box.append("ye")
        self.ask("q2", "Bash: rm -r /")
        self.shifted("yes")
        self.box[:] = ["yes"]                                   # he corrects it
        self.enter()
        self.assertEqual([each for each in self.reach.told if each["kind"] == "answer"], [])

    # ---- an agent at work --------------------------------------------------------------------
    def busy(self, state="working", task="build the arena"):
        self.hear("busy", id=self.last(), state=state, task=task)

    def test_he_chooses_what_happens_to_words_for_a_busy_agent(self):
        for word, when in (("Wait.", "after"), ("interrupt", "interrupt")):
            with self.subTest(word):
                self.join()
                self.speak("Use the other map.")
                self.busy()
                self.assertEqual(self.view.status_line(0), "Unreal works on build the arena. Say wait or interrupt")
                self.assertFalse(self.view.is_small(10 ** 9))
                self.speak(word)
                self.assertEqual(self.said()[1:], [("Use the other map.", True, when)])
                self.assertEqual(self.view.held, "")
                if when == "after":
                    self.hear("waiting", id=self.last())
                    self.assertEqual(self.view.status_line(0), "Not yet with Unreal. Waits until it has finished")
                self.hear("arrived", id=self.last())
                self.assertEqual(self.view.waiting, 0)
                self.program.typed("/talk --switch home")

    def test_more_words_join_those_that_are_held_and_cancel_drops_them(self):
        self.join()
        self.program.typed("One.")
        self.busy()
        self.program.typed("Two.")
        self.assertEqual(self.said()[1:], [("One.\nTwo.", False, "ask")])
        self.busy()
        self.speak("Cancel.")
        self.assertEqual((self.view.held, len(self.said()), self.box), ("", 2, []))

    def test_when_its_turn_ends_there_is_nothing_left_to_choose(self):
        self.join()
        self.hear("work", now="began", seconds=3)
        self.speak("Use the other map.")
        self.busy()
        self.hear("work", now="answer")
        self.assertEqual((self.said()[1:], self.view.held), ([("Use the other map.", True, "ask")], ""))

    def test_held_and_waiting_words_come_back_when_he_leaves_or_it_closes(self):
        self.join()
        self.speak("Held.")
        self.busy()
        self.program.typed("/talk --switch home")
        self.assertEqual((self.view.unsent, self.to_home()), ("Held.", []))
        self.program.typed("cancel")
        self.join()
        self.program.typed("Waits.")
        self.hear("waiting", id=self.last())
        number = self.last()
        self.program.typed("/talk --switch home")
        self.assertEqual(self.box, [])
        self.hear("returned", id=number, why="You left before it got these words.")
        self.assertEqual((self.box, self.view.note), (["Waits."], "You left before it got these words."))
        self.join()
        self.program.typed("Unknown.")
        self.program.lost("some")
        self.assertEqual(self.box[1:], ["Unknown."])
        self.assertIn("did not say whether", self.view.note)

    def test_words_on_their_way_come_back_also_when_he_is_already_home(self):
        for close in (lambda: self.program.lost("some"), lambda: self.here(INVINTIRY)):
            for is_waiting in (False, True):
                with self.subTest(is_waiting=is_waiting):
                    self.here(UNREAL, INVINTIRY)
                    self.program.able("some", {"talk"})
                    self.join()
                    self.speak("Use the other map.")
                    if is_waiting:
                        self.hear("waiting", id=self.last())
                    number = self.last()
                    self.program.typed("/talk --switch home")
                    self.assertEqual(self.view.unsent, "")        # the connector still has to say what became of them
                    close()
                    self.assertEqual((self.view.unsent, "did not say whether" in self.view.note), ("Use the other map.", True))
                    self.hear("returned", id=number, why="Late.")
                    self.assertEqual(self.view.unsent, "Use the other map.")      # and only once
                    self.program.typed("cancel")

    def test_a_connector_that_says_nothing_does_not_hide_his_words(self):
        self.join()
        self.program.typed("Use the other map.")
        self.now = 100.0                                          # long ago, while he was with it
        self.program.typed("/talk --switch home")
        self.program.tick()
        self.assertEqual(self.box, [])
        self.now += 11
        self.program.tick()
        self.program.tick()
        self.assertEqual((self.box, "did not say whether" in self.view.note), (["Use the other map."], True))

    def test_when_voice_ends_words_that_did_not_arrive_are_told(self):
        self.join()
        self.speak("Held.")
        self.busy()
        self.hear("work", now="began")
        self.program.leave()
        self.assertEqual([message for message in self.home if message["kind"] == "unsent"], [{"kind": "unsent", "text": "Held."}])

    def test_silence_about_his_words_is_shown(self):
        self.join()
        self.speak("Hello?")
        self.now = 2.5
        self.program.tick()
        self.assertIn("Not yet with Unreal", self.view.status_line(self.now))

    # ---- its questions -----------------------------------------------------------------------
    def test_any_word_of_yes_or_no_answers_when_it_is_all_he_said(self):
        self.join()
        for number, (text, allow) in enumerate((("Yes.", True), ("go", True), ("Okay, proceed!", True), ("allow it", True), ("No.", False), ("Don't.", False), ("deny", False))):
            for give in (self.speak, self.type):
                with self.subTest(text, way=give.__name__):
                    self.ask(f"q{number}")
                    self.assertEqual(self.view.question, "Unreal asks: Bash: git push · yes or no?")
                    self.reach.told.clear()
                    give(text)
                    self.assertEqual(self.reach.told, [{"kind": "answer", "agent": UNREAL["id"], "question": f"q{number}", "allow": allow}])
        self.hear("question", question=None)
        self.assertEqual(self.view.question, "")

    def test_a_longer_sentence_is_talk_and_approves_nothing(self):
        self.join()
        self.ask()
        self.speak("Yes, but use another branch.")
        self.assertEqual([message["kind"] for message in self.reach.told], ["say"])
        self.busy(state="asking", task="")
        self.assertEqual(self.view.status_line(0), "Unreal asks you first. Yes, no, or interrupt")
        self.speak("No.")
        self.assertEqual(self.reach.told[-1]["allow"], False)
        self.assertNotEqual(self.view.held, "")        # his sentence still waits for the end of its turn

    def test_an_answer_belongs_to_the_question_that_stood_there_when_he_began(self):
        self.join()
        self.speak("Yes.", meanwhile=self.ask)
        self.assertEqual((self.reach.told, self.view.note), ([], "This question came after you began, so nothing was done. Say it again."))
        self.speak("Yes.", meanwhile=lambda: self.ask("q2", "Bash: rm x"))
        self.assertEqual((self.reach.told, self.view.note), ([], "That question is no longer open, so nothing was done."))
        self.program.writes(True)
        self.hear("question", question=None)
        self.program.typed("yes")
        self.assertEqual((self.reach.told, "no longer open" in self.view.note), ([], True))
        self.program.writes(False)
        self.speak("Yes.")                             # nothing asks, so it is talk
        self.assertEqual(self.said(), [("Yes.", True, "ask")])

    def test_a_yes_for_one_agent_never_answers_another(self):
        """Also when both questions have the same id, because each connector gives its own."""
        def switched():
            self.hear("left", why="Unreal has closed.")
            self.program.typed("/talk --switch claude aa91")
            self.program.heard_from("some", {"kind": "joined", "agent": INVINTIRY["id"]})
            self.program.heard_from("some", {"kind": "question", "agent": INVINTIRY["id"], "question": {"id": "q1", "text": "Bash: rm x", "for": "user"}})
        self.join()
        self.ask()
        self.speak("Yes.", meanwhile=switched)
        self.assertEqual(([message["kind"] for message in self.reach.told], self.view.unsent), (["join"], "Yes."))

    def test_a_question_that_somebody_else_answers_is_not_his(self):
        self.join()
        self.hear("question", question={"id": "q1", "text": "Bash: git push", "for": "show"})
        self.speak("Yes.")
        self.assertEqual([message["kind"] for message in self.reach.told], ["say"])

    def test_a_list_that_came_while_he_spoke_is_not_chosen_from(self):
        self.speak("2", meanwhile=lambda: self.program.typed("/talk --switch claude aa"))
        self.assertEqual((self.to_home(), self.reach.told, len(self.view.choices)), (["2"], [], 2))

    def test_words_that_wait_for_a_tap_are_no_part_of_a_yes(self):
        self.join()
        self.ask()
        self.program.pressed()
        self.program.ended("keep")
        self.program.finished(words.interpret("Something else."))
        self.speak("Yes.")
        self.assertEqual(([message["kind"] for message in self.reach.told], self.view.unsent), (["answer"], "Something else."))

    def test_the_bridges_question_comes_first(self):
        self.join()
        self.ask()
        self.checking("1")
        self.speak("Yes.")
        self.assertEqual((self.bridge.posts, self.reach.told), (["takeover"], []))
        self.assertEqual(self.view.question, "Unreal asks: Bash: git push · yes or no?")      # that one still stands there

    # ---- an answer belongs to what stood there when he began ----------------------------------
    def checking(self, until):
        """The Bridge asks "did you mean to take over?". `quiet_until` is set once for each time it asks."""
        self.bridge.state = {"state": "checking_with_user", "quiet_until": until}
        self.program.saw(self.bridge.state)

    def keep(self, text, is_late=False, meanwhile=lambda: None):
        """A listening that ended by silence or by the limit: the words wait for a tap. `is_late`: he taps before the engine has them."""
        self.look()
        self.program.pressed()
        self.program.ended("keep")
        if not is_late:
            self.program.finished(words.interpret(text))
        meanwhile()
        self.look()
        self.program.send_unsent()
        if is_late:
            self.program.finished(words.interpret(text))
        self.program.wait()

    def answers(self):
        return [(message["question"], message["allow"]) for message in self.reach.told if message["kind"] == "answer"]

    def test_a_kept_yes_never_answers_a_newer_question(self):
        for is_late in (False, True):
            with self.subTest(is_late=is_late):
                self.join()
                self.ask("q1")
                self.keep("Yes.", is_late, meanwhile=lambda: self.ask("q2", "Bash: rm -r build"))
                self.assertEqual((self.reach.told, self.to_home(), self.view.unsent), ([], [], ""))
                self.assertIn("nothing was done", self.view.note)
                self.hear("question", question=None)
                self.keep("Yes.", is_late, meanwhile=lambda: self.ask("q3"))
                self.assertEqual(self.reach.told, [])
                self.program.typed("/talk --switch home")

    def test_a_kept_yes_answers_the_question_that_still_stands_there(self):
        for is_late in (False, True):
            self.join()
            self.ask("q1")
            self.keep("Yes.", is_late)
            self.assertEqual((self.answers(), self.said()), ([("q1", True)], []))
            self.hear("question", question=None)
            self.program.typed("/talk --switch home")

    def test_a_kept_yes_goes_to_nobody_else(self):
        for is_late in (False, True):
            with self.subTest(is_late=is_late):
                self.home.clear()
                self.join()
                self.ask("q1")
                self.keep("Yes.", is_late, meanwhile=lambda: self.program.typed("/talk --switch home"))
                self.assertEqual((self.answers(), self.to_home()), ([], []))
                self.keep("Yes.", is_late, meanwhile=lambda: self.program.told({"kind": "reply", "text": "Shall I delete the branch?"}))
                self.assertEqual(self.to_home(), [])              # the question at home came after his yes
                self.keep("Yes.", is_late)
                self.assertEqual(self.to_home(), ["Yes."])        # nothing has changed since

    def test_a_kept_yes_is_no_answer_to_a_later_question_of_the_bridge(self):
        for is_late in (False, True):
            self.home.clear()
            self.bridge.state = {"state": "running"}
            self.program.saw(self.bridge.state)
            self.keep("Yes.", is_late, meanwhile=lambda: self.checking("1"))
            self.assertEqual(self.bridge.posts, [])
            self.keep("Yes.", is_late, meanwhile=lambda: self.checking("2"))
            self.assertEqual(self.bridge.posts, [])
            self.keep("Yes.", is_late)
            self.assertEqual(self.bridge.posts, ["takeover"])     # the same question still stands
            self.bridge.posts.clear()

    def test_other_kept_words_go_to_the_one_he_is_with_when_he_taps(self):
        self.keep("Use the other map.", meanwhile=self.join)
        self.assertEqual((self.said(), self.to_home()), ([("Use the other map.", True, "ask")], []))

    def test_a_draft_or_words_that_came_back_answer_nothing_new(self):
        self.join()
        self.ask("q1")
        self.look()
        self.program.writes(True)
        self.program.writes(False, "yes")                         # typed, and the box closed with it
        self.ask("q2", "Bash: rm -r build")
        self.look()
        self.program.writes(True)
        self.program.typed("yes")
        self.program.writes(False, "")
        self.assertEqual((self.answers(), self.said(), "nothing was done" in self.view.note), ([], [], True))
        self.look()
        self.program.writes(True)                                 # an empty box is a new beginning
        self.program.typed("yes")
        self.program.writes(False, "")
        self.assertEqual(self.answers(), [("q2", True)])
        self.hear("question", question=None)
        self.program.typed("yes")
        self.hear("returned", id=self.last(), why="It was interrupted.")
        self.program.writes(False, "yes")
        self.ask("q3")
        self.look()
        self.program.writes(True)
        self.program.typed("yes")
        self.speak("Yes.", meanwhile=lambda: None)
        self.assertEqual(self.answers(), [("q2", True), ("q3", True)])      # only the spoken one, begun before q3

    def test_a_kept_yes_is_not_sent_after_the_agent_said_something_new(self):
        self.join()
        self.hear("reply", text="Shall I go on?")
        self.keep("Yes.", meanwhile=lambda: self.hear("reply", text="Shall I go on?"))      # the same words are another question
        self.assertEqual((self.reach.told, "nothing was done" in self.view.note), ([], True))

    def test_two_kept_yeses_are_no_answer(self):
        self.join()
        self.ask("q1")
        self.keep("Yes.", meanwhile=lambda: (self.ask("q2"), self.look(), self.program.pressed(), self.program.ended("keep"), self.program.finished(words.interpret("Yes."))))
        self.assertEqual((self.answers(), self.said()), ([], []))

    def test_words_that_come_back_into_the_open_box_answer_nothing(self):
        self.join()
        self.program.typed("yes")
        self.ask("q1")
        self.look()
        self.program.writes(True)
        self.hear("returned", id=self.last(), why="It was interrupted.")
        self.program.typed("yes")
        self.assertEqual(self.answers(), [])

    def test_a_newer_question_of_the_bridge_is_not_answered(self):
        for first, then in (("1", "2"), ("5", "6")):
            self.checking(first)
            self.speak("Yes.", meanwhile=lambda: self.checking(then))
            self.assertEqual((self.bridge.posts, "no longer open" in self.view.said), ([], True))
        self.checking("3")
        self.bridge.fresh = {"state": "checking_with_user", "quiet_until": "4"}   # voice asks twice a second, so it has not seen this one
        self.speak("Yes.")
        self.assertEqual((self.bridge.posts, "no longer open" in self.view.said), ([], True))
        self.bridge.fresh = None
        self.speak("No.")
        self.assertEqual(self.bridge.posts, ["resume"])

    def test_a_question_whose_text_changed_needs_a_new_yes(self):
        self.join()
        for change in ({"text": "Bash: git push --force"}, {"whole": False}):
            self.ask("q1")
            self.speak("Yes.", meanwhile=lambda more=change: self.ask("q1", **more))
            self.assertEqual((self.reach.told, "nothing was done" in self.view.note), ([], True))

    def test_at_home_a_yes_is_talk_and_a_question_is_only_shown(self):
        self.hear("question", question={"id": "q", "text": "Bash: git push", "for": "show"})
        self.assertEqual(self.view.question, "Unreal asks: Bash: git push")
        self.speak("Yes.")
        self.assertEqual((self.to_home(), self.reach.told), (["Yes."], []))

    def test_a_yes_counts_only_when_he_has_seen_all_of_it(self):
        self.join()
        for name, more, look in (("not drawn yet", {}, False), ("something is missing", {"whole": False}, True), ("nobody says that it is all", {"whole": None}, True)):
            with self.subTest(name):
                question = {"id": name, "text": "Edit: a.py", "whole": True, "for": "user", **more}
                self.hear("question", question={key: value for key, value in question.items() if value is not None})
                self.view.seen = self.view.question if look else ""
                self.reach.told.clear()
                self.program.typed("yes")
                self.assertEqual((self.reach.told, "not seen all of it" in self.view.note), ([], True))
                self.assertEqual("not all of it" in self.view.question, look)
                self.program.typed("no")                      # a no is always safe
                self.assertEqual([message["allow"] for message in self.reach.told], [False])

    def test_nothing_in_a_question_is_hidden(self):
        self.join()
        self.ask(text="Bash: echo a" + " " * 30 + "&& rm b\n\trm c \u202e\x07")
        self.assertEqual(self.view.question.replace("\u00a0", " "), "Unreal asks: Bash: echo a" + " " * 30 + "&& rm b\n    rm c <202E><0007> · yes or no?")
        self.ask("q2", "x" * 5000)
        self.assertIn("x" * 5000, self.view.question)
        self.assertIn("too long for the bar. Read it with Ctrl + Caps Lock. Here only no counts. For a yes, go back to Admiral", self.view.instead)

    def test_blanks_that_nobody_would_see_get_a_mark(self):
        self.join()
        for text, shown in (("Edit: a.py\n+x = 1  \n+", "Edit: a.py\n+x = 1\u2423\u2423\n+"), ("+x \t", "+x\u2423<0009>"), ("a\n  \nb", "a\n\u2423\u2423\nb"), ("  x", "\u00a0\u00a0x"),
                            ("a\n\n", "a\n\n"), ("rm a\u00a0b\u3000c", "rm a<00A0>b<3000>c"), ("Bash: git  push", "Bash: git \u00a0push"), ("Bash: git push", "Bash: git push")):
            with self.subTest(text):
                self.ask(text=text)
                self.assertEqual(self.view.question, f"Unreal asks: {shown} · yes or no?")

    # ---- home hears of it --------------------------------------------------------------------
    def with_notes(self):
        self.program.able("some", {"talk", "stop", "questions", "page", "note"})
        self.join()

    def talk(self, text="Use the other map."):
        self.speak(text)
        self.hear("arrived", id=self.last())

    def leave(self, to="home"):
        """The id of the note that is asked for, or None."""
        self.reach.told.clear()
        self.program.typed(f"/talk --switch {to}")
        self.assertEqual(self.reach.told[0]["kind"], "leave")
        return self.reach.told[0].get("id") if self.reach.told[0]["note"] else None

    def test_the_conversation_with_a_note_in_the_contract(self):
        self.here({**UNREAL, "id": "aa75"})
        self.program.able("some", {"talk", "note"})
        does = iter((lambda: self.program.typed("/talk --switch claude aa75"), lambda: self.speak("Use the other map."), lambda: self.program.typed("/talk --switch home")))
        for line in contract.CONTRACT["conversation_with_note"]:
            message = json.loads(line[2:])
            if line[0] == ">":
                self.program.heard_from("some", message)
                continue
            next(does)()
            self.assertEqual(self.reach.told, [message])
            self.reach.told.clear()
        self.assertEqual(self.notes(), [("Unreal", "note", "He wants the other map.", ["Map: the other one instead of the first"])])

    def test_a_note_comes_home_with_the_changed_instructions(self):
        for changed in ([], ["Map: the other one"], None):
            with self.subTest(changed):
                self.with_notes()
                self.talk()
                self.hear("note", id=self.leave(), text="He decided.", changed=changed)
                self.assertEqual(self.notes()[-1], ("Unreal", "note", "He decided.", changed))
        self.assertEqual({name: self.home[-1][name] for name in ("agent", "platform")}, {"agent": UNREAL["id"], "platform": "claude"})
        self.assertEqual(self.to_home(), [])                  # and never in his name

    def test_without_a_word_home_hears_nothing(self):
        self.with_notes()
        self.hear("reply", text="Half built.", earlier=True)
        self.assertIsNone(self.leave())
        self.join()
        self.program.typed("Too late.")
        self.hear("waiting", id=self.last())                  # it comes back to him, so it was not said
        self.assertIsNone(self.leave())
        self.assertEqual(self.notes(), [])

    def test_a_decision_or_a_stop_is_a_talk_too(self):
        self.with_notes()
        self.ask()
        self.speak("No.")
        self.assertIsNotNone(self.leave())
        self.join()
        self.program.stopped("reply")
        self.program.wait()
        self.assertIsNotNone(self.leave())

    def test_when_no_note_comes_home_hears_that_they_talked(self):
        self.with_notes()
        self.talk()
        self.hear("note", id=self.leave(), text=None, changed=None)
        self.assertEqual(self.notes(), [("Unreal", "none", "", None)])
        for close in (lambda: self.here(INVINTIRY), lambda: self.program.lost("some")):
            self.home.clear()
            self.here(UNREAL, INVINTIRY)
            self.with_notes()
            self.talk()
            number = self.leave()
            close()
            self.program.heard_from("some", {"kind": "note", "agent": UNREAL["id"], "id": number, "text": "Late.", "changed": []})
            self.assertEqual(self.notes(), [("Unreal", "none", "", None)])
        self.home.clear()
        self.here(UNREAL, INVINTIRY)
        self.program.able("some", {"talk"})                   # this connector writes no notes
        self.join()
        self.talk()
        self.assertIsNone(self.leave())
        self.assertEqual(self.notes(), [("Unreal", "none", "", None)])

    def test_a_note_is_awaited_while_the_agent_works_and_two_minutes_and_a_half_after(self):
        self.with_notes()
        self.talk()
        self.leave()
        for self.now in range(0, 2000, 10):                   # it works on
            self.program.tick()
        self.assertEqual(self.notes(), [])
        self.here({**UNREAL, "state": "waiting"})
        self.now += 149
        self.program.tick()
        self.assertEqual(self.notes(), [])
        self.now += 10
        self.program.tick()
        self.program.tick()
        self.assertEqual(self.notes(), [("Unreal", "none", "", None)])

    def test_two_talks_have_two_notes(self):
        self.with_notes()
        self.talk()
        first = self.leave()
        self.join()
        self.talk()
        second = self.leave()
        self.assertNotEqual(first, second)
        self.hear("note", id=second, text="Two.", changed=[])
        self.program.heard_from("some", {"kind": "note", "agent": INVINTIRY["id"], "id": first, "text": "Of another.", "changed": []})
        self.hear("note", id=first, text="One.", changed=[])
        self.hear("note", id=first, text="Again.", changed=[])
        self.assertEqual([note[2] for note in self.notes()], ["Two.", "One."])

    def test_what_he_keeps_to_himself_is_asked_from_nobody(self):
        for give in (self.speak, self.program.typed):
            self.home.clear()
            self.with_notes()
            self.talk()
            give("Keep it between you.")
            self.assertEqual((self.view.is_private, self.view.note), (True, "Admiral hears only that you talked."))
            self.assertEqual([message["kind"] for message in self.reach.told], ["say"])     # the agent does not hear it
            self.assertIsNone(self.leave())
            self.assertEqual((self.notes(), self.view.is_private), ([("Unreal", "private", "", None)], False))
        self.with_notes()                                     # the next talk is not private
        self.assertFalse(self.view.is_private)
        self.talk()
        self.speak("Keep it between you.")
        self.speak("It is not private any more.")
        self.assertFalse(self.view.is_private)
        self.assertIsNotNone(self.leave("claude aa91"))

    def test_at_home_these_words_are_talk(self):
        self.speak("Keep it between us.")
        self.assertEqual((self.to_home(), self.view.is_private), (["Keep it between us."], False))

    def test_an_agent_that_closes_or_the_end_of_voice_leaves_word_at_home(self):
        self.with_notes()
        self.talk()
        self.hear("left", why="Unreal has closed.")
        self.assertEqual(self.notes(), [("Unreal", "none", "", None)])
        self.home.clear()
        self.join()
        self.talk()
        self.leave()                                          # its note is still to come
        self.join()
        self.talk()
        self.speak("Keep it between you.")
        self.program.leave()
        self.assertEqual([note[1] for note in self.notes()], ["private", "none"])
        self.program.leave()
        self.assertEqual(len(self.notes()), 2)

    # ---- what the bar shows ------------------------------------------------------------------
    def test_only_a_finished_reply_at_home_is_news(self):
        self.join()

        def home(**message):
            self.program.told(message)
            return self.view.news
        self.assertEqual([home(kind="work", now="began"), home(kind="reply", text="I look first."), home(kind="work", now="tool", name="Bash", count=1),
                          home(kind="reply", text="Done.")], [""] * 4)
        self.assertEqual(home(kind="work", now="answer"), "Admiral has a new reply")
        self.leave()
        self.join()
        self.assertEqual([home(kind="work", now="began"), home(kind="work", now="answer"),                       # a turn without a word
                          home(kind="work", now="began"), home(kind="reply", text="I look."), home(kind="work", now="aborted")], [""] * 5)

    def test_a_question_at_home_stands_before_its_news(self):
        self.program.told({"kind": "asks", "is_open": True})
        self.assertEqual(self.view.news, "")                  # at home he sees it in Claude's panel, and the status says so
        self.join()
        self.assertEqual(self.view.news, "Admiral asks you something")
        for message in ({"now": "began"}, {"now": "answer"}):
            self.program.told({"kind": "reply", "text": "x"})
            self.program.told({"kind": "work", **message})
        self.program.told({"kind": "reply", "text": "x"})
        self.assertEqual(self.view.news, "Admiral asks you something")
        self.program.told({"kind": "asks", "is_open": False})
        self.assertNotIn("asks", self.view.news)

    def test_each_talk_keeps_its_reply_and_its_status(self):
        self.program.told({"kind": "reply", "text": "From home."})
        self.program.told({"kind": "work", "now": "began", "seconds": 0})
        self.join()
        self.assertEqual((self.view.reply, self.view.status_line(0)), ("", ""))
        self.hear("reply", text="The arena is half built.", earlier=True)
        self.hear("work", now="began", seconds=60)
        self.hear("work", now="tool", name="Bash", count=1)
        self.assertEqual((self.view.reply, self.view.status_line(0)), ("The arena is half built.", "Unreal runs Bash · 1:00"))
        self.assertEqual(self.view.news, "")
        self.program.told({"kind": "work", "now": "thinks"})
        self.program.told({"kind": "reply", "text": "Home again."})
        self.assertEqual((self.view.reply, self.view.news), ("The arena is half built.", ""))
        self.hear("work", now="answer")
        self.assertEqual((self.view.status_line(1), self.view.work.faded(5.5)), ("The reply is complete, after 1:00", 0.5))
        self.now = 2
        self.program.typed("/talk --switch home")
        self.assertEqual((self.view.reply, self.view.news, self.view.status_line(2)), ("Home again.", "", "Claude thinks · 0:02"))

    def test_the_age_of_the_prompt_cache_is_that_of_the_one_he_is_with(self):
        def age():
            return self.view.age(1000 + self.now)
        self.assertEqual(age(), ((), False))
        self.program.told({"kind": "cache", "at": 1_000_000, "lifetime": 300})
        self.now = 240
        self.assertEqual(age(), (("4m",), False))
        self.now = 300
        self.assertEqual(age(), (("5m",), True))                  # what the client tells goes before the usual hour
        self.join()
        self.assertEqual(age(), ((), False))                      # nobody told when its last request was
        self.hear("work", now="began", seconds=60)
        self.hear("work", now="asked")
        self.now = 310
        self.hear("work", now="writes")
        self.program.told({"kind": "cache", "at": 1_305_000, "lifetime": 3600})      # home goes on meanwhile
        self.now = 3700
        self.assertEqual(age(), ((), False))                      # a reply runs
        self.hear("work", now="answer")
        self.assertEqual(age(), (("56m",), False))
        self.now = 3900
        self.assertEqual(age(), (("1h",), True))                  # the hour that is usual for its platform
        self.hear("work", now="began", seconds=0)
        self.hear("work", now="asked")
        self.hear("work", now="again", count=1)
        self.hear("work", now="error")
        self.assertEqual(age(), (("1h",), True))                  # a request that nothing answered renewed nothing
        self.now = 4000
        self.program.typed("/talk --switch home")
        self.assertEqual(age(), (("1h 1m", "1h"), True))
        self.program.told({"kind": "hello", "session_id": "s1", "typed": True, "name": "Admiral"})
        self.assertEqual(age()[0], ("1h 1m", "1h"))
        self.program.told({"kind": "hello", "session_id": "s2", "typed": True, "name": "Admiral"})
        self.assertEqual(age(), ((), False))                      # /clear began another conversation

    def test_a_turn_without_the_time_of_its_request_gets_no_other_ones(self):
        def turn(*states, at):
            self.now = at
            for now in states:
                self.hear("work", now=now)
            self.now = at + 120
            return self.view.age(1000 + self.now)[0]
        self.join()
        self.assertEqual(turn("began", "asked", "writes", "answer", at=0), ("2m",))
        self.assertEqual(turn("began", "asked", "error", at=600), ("12m",))          # nothing answered, so it is as old as before
        self.assertEqual(turn("began", "asked", "aborted", at=1200), ("22m",))
        self.assertEqual(turn("began", "writes", "answer", at=1800), ())             # a request that nobody told: its time is not known
        self.assertEqual(turn("began", "asked", "answer", at=2400), ("2m",))
        self.assertEqual(turn("began", "answer", at=3000), ())
        self.assertEqual(turn("began", "asked", "tool", "asked", "error", at=3600), ("2m",))

    def test_without_a_known_lifetime_nothing_is_called_cold(self):
        other = {**UNREAL, "platform": "opencode"}
        self.here(other)
        self.program.typed("/talk --switch opencode unreal")
        self.hear("joined")
        for now in ("began", "asked", "writes", "answer"):
            self.hear("work", now=now)
        self.now = 9000
        self.assertEqual(self.view.age(1000 + self.now), (("2h 30m", "2h"), False))

    def test_what_comes_from_an_agent_that_he_is_not_with_changes_nothing(self):
        for kind, more in (("reply", {"text": "x"}), ("work", {"now": "began"}), ("joined", {}), ("left", {"why": "x"}), ("page_ready", {"path": "C:\\x.md"})):
            self.hear(kind, **more)
        self.assertEqual((self.view.reply, self.view.agent, self.view.status_line(0), self.opened), ("", "Admiral", "", []))


class SaidTests(unittest.TestCase):
    def setUp(self):
        self.said = said.Said("some", agents.Agent("some", "aa75", "Unreal", task="build"))

    def take(self, number, who, text="x", **more):
        return self.said.take({"kind": "said", "number": number, "who": who, "text": text, **more})

    def parts(self):
        return [[part["who"] for part in each["parts"]] for each in self.said.talk()["exchanges"]]

    def test_what_begins_an_exchange_and_what_is_one_part(self):
        for number, who in enumerate(("agent", "other", "tool", "tool", "agent", "tool", "user", "user", "agent"), 1):
            change = self.take(number, who)
        self.assertEqual(self.parts(), [["claude"], ["other", "tools", "claude", "tools"], ["you"], ["you", "claude"]])
        self.assertEqual({name: change[name] for name in ("id", "first", "number", "index")}, {"id": "some-aa75", "first": 1, "number": 4, "index": 1})

    def test_the_same_number_takes_the_place_of_the_older_one(self):
        self.take(1, "agent", "Half", state="running")
        self.take(2, "tool", "a")
        self.take(3, "tool", "b")
        self.assertEqual(self.take(1, "agent", "Whole")["part"], {"who": "claude", "text": "Whole"})
        self.assertEqual(self.take(2, "tool", "c", name="Bash")["part"]["calls"], [{"name": "Bash", "text": "c"}, {"name": "a tool", "text": "b"}])
        self.assertEqual(self.parts(), [["claude", "tools"]])

    def test_the_oldest_leave(self):
        for number in range(1, 451):
            change = self.take(number, "user" if number % 2 else "agent")
        self.assertEqual((len(self.parts()), change["first"], change["number"]), (200, 26, 225))
        self.assertLessEqual(len(self.said._places), 400)

    def test_what_is_not_as_agreed_changes_nothing(self):
        for wrong in ((None, "user"), ("1", "user"), (1, "god"), (1, "user", 7)):
            self.assertIsNone(self.take(*wrong))
        self.assertEqual(self.parts(), [])

    def test_a_talk_has_a_name_that_a_file_can_have(self):
        for agent in ("aa75", "../../x", "a" * 200, "é", "a.b"):
            self.assertRegex(said.talk_id("some", agent), r"^[A-Za-z0-9-]{1,80}$")
        self.assertNotEqual(said.talk_id("some", "a.b"), said.talk_id("some", "a/b"))


if __name__ == "__main__":
    unittest.main()
