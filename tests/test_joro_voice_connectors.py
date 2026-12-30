"""How joro-voice reaches agents through connectors: real child processes, a made-up connector, nobody's agents."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent / "joro_voice"
sys.path[:0] = [str(HERE.parents[1] / "mods/joro-voice/speech"), str(HERE)]
import apart  # noqa: E402
import connectors  # noqa: E402
import contract  # noqa: E402
import workers  # noqa: E402

READY = {"kind": "ready", "protocol": 1, "can": ["stop", "questions"], "replaces": ["workers"]}
UNREAL = {"id": "aa75", "name": "Unreal", "platform": "claude", "task": "build the arena", "state": "asking"}
ASKS = {"kind": "question", "agent": "aa75", "question": {"id": "q1", "text": "Bash: git push", "for": "show"}}


def until(ready, seconds=8):
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


class MadeUp:
    """One made-up connector that has announced itself in this test's folder."""

    def __init__(self, root, name="made-up", first=(READY, {"kind": "here", "agents": []}), on_stop=None):
        self.folder = Path(root) / f"of-{name}"
        self.folder.mkdir()
        (self.folder / "first.jsonl").write_text("".join(f"{each if isinstance(each, str) else json.dumps(each)}\n" for each in first), encoding="utf-8")
        if on_stop is not None:
            (self.folder / "on-stop.json").write_text(json.dumps(on_stop), encoding="utf-8")
        announcement = {"protocol": 1, "name": name, "command": [sys.executable, "-B", str(HERE / "made_up_connector.py"), str(self.folder)]}
        assert not contract.faults(announcement, contract.CONTRACT["$defs"]["announcement"])
        (Path(root) / "connectors").mkdir(exist_ok=True)
        (Path(root) / "connectors" / f"{name}.json").write_text(json.dumps(announcement), encoding="utf-8")

    def say(self, *lines):
        with open(self.folder / "more.jsonl", "a", encoding="utf-8", newline="\n") as file:
            file.write("".join(f"{each if isinstance(each, str) else json.dumps(each)}\n" for each in lines))

    def heard(self):
        path = self.folder / "heard.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class BuiltIn:
    def __init__(self):
        self.stops, self.answer = 0, (True, "")

    def start(self, on_message):
        on_message({"kind": "here", "agents": []})

    def stop_all(self):
        self.stops += 1
        return self.answer

    def close(self):
        pass


class ContractTests(unittest.TestCase):
    def test_its_own_examples_fit_it(self):
        for line in contract.CONTRACT["examples"]["announcement"]:
            self.assertEqual(contract.faults(json.loads(line), contract.CONTRACT["$defs"]["announcement"]), [])
        for line in contract.CONTRACT["conversation"]:
            contract.check(json.loads(line[2:]))
        for line in (*contract.CONTRACT["examples"]["to_connector"], *contract.CONTRACT["examples"]["from_connector"]):
            contract.check(json.loads(line))

    def test_it_finds_what_does_not_fit(self):
        for wrong in ({"kind": "hello"}, {"kind": "hello", "protocol": 2}, {"kind": "hello", "protocol": True}, {"kind": "new"}, {**READY, "can": ["fly"]},
                      {"kind": "here", "agents": [{"id": "a"}]}, {"kind": "here", "agents": {}}, {**ASKS, "question": {"id": "q", "text": "x"}},
                      {"kind": "stopped", "id": 7, "ok": True}):
            with self.subTest(wrong), self.assertRaises(AssertionError):
                contract.check(wrong)

    @unittest.skipUnless(os.environ.get("JORO_CONNECTOR_CONTRACT"), "set JORO_CONNECTOR_CONTRACT to the original to compare the copy with it")
    def test_the_copy_is_the_original(self):
        original = Path(os.environ["JORO_CONNECTOR_CONTRACT"]).read_text(encoding="utf-8")
        self.assertEqual(contract.FILE.read_text(encoding="utf-8"), original)


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        own = apart.environment(self.root)
        apart.check(own, apart.NOWHERE)
        before = os.environ.get(connectors.VARIABLE)
        os.environ[connectors.VARIABLE] = own[connectors.VARIABLE]
        self.addCleanup(lambda: os.environ.__setitem__(connectors.VARIABLE, before) if before else os.environ.pop(connectors.VARIABLE))
        self.built_in, self.messages, self.hidden, self.gone, self.problems, self.ready = BuiltIn(), [], [], [], [], []
        self.all = connectors.Connectors({"workers": self.built_in}, lambda name, message: self.messages.append((name, message["kind"])),
                                         lambda name, can: self.ready.append((name, can)), self.hidden.append,
                                         self.gone.append, self.problems.append)
        self.addCleanup(self.end)

    def end(self):
        self.all.close()
        self.all.wait()

    def start(self):
        self.all.start()
        return self.all

    def test_without_an_announcement_only_the_built_in_one_is_there(self):
        self.start()
        self.assertEqual((self.all.stop_all(), self.built_in.stops), ((True, ""), 1))
        os.environ[connectors.VARIABLE] = str(self.root / "missing")
        self.assertEqual((connectors.announced(connectors.folder(), self.problems.append), self.problems), ({}, []))

    def test_it_begins_as_agreed_and_takes_the_place_of_the_built_in_one(self):
        made_up = MadeUp(self.root, first=(READY, {"kind": "here", "agents": [UNREAL]}, ASKS, '{"kind": "new"}', "nonsense", "[]"), on_stop={"ok": True})
        self.start()
        self.assertTrue(until(lambda: ("made-up", "new") in self.messages))
        self.assertEqual(self.messages, [("workers", "here"), ("made-up", "here"), ("made-up", "question"), ("made-up", "new")])
        self.assertEqual((self.hidden, self.ready), ([{"workers"}], [("made-up", {"stop", "questions"})]))
        self.assertEqual((self.all.stop_all(), self.built_in.stops), ((True, ""), 0))
        self.assertEqual([message["kind"] for message in made_up.heard()], ["hello", "stop"])
        self.assertEqual((self.all.stop_one("made-up", "aa75"), self.all.stop_one("nobody", "aa75")[0]), ((True, ""), False))
        self.assertEqual({name: made_up.heard()[-1][name] for name in ("kind", "scope", "agent")}, {"kind": "stop", "scope": "reply", "agent": "aa75"})
        self.all.tell("made-up", {"kind": "join", "agent": "aa75"})
        self.all.tell("nobody", {"kind": "join", "agent": "aa75"})
        self.assertTrue(until(lambda: made_up.heard()[-1]["kind"] == "join"))
        for message in made_up.heard():
            contract.check(message)
        self.end()
        self.assertTrue((made_up.folder / "ended.txt").exists())       # it was told, and not killed
        self.assertEqual(self.problems, [])

    def test_when_it_ends_the_built_in_one_is_back(self):
        made_up = MadeUp(self.root, on_stop={"ok": True})
        self.start()
        self.assertTrue(until(lambda: self.hidden))
        made_up.say("END")
        self.assertTrue(until(lambda: self.gone and self.problems))
        self.assertEqual((self.hidden[-1], self.gone), (set(), ["made-up"]))
        self.assertIn("has stopped", self.problems[0])
        self.assertEqual((self.all.stop_all(), self.built_in.stops), ((True, ""), 1))

    def test_a_stop_that_it_does_not_carry_out_goes_the_old_way_too(self):
        for name, answer in (("silent", None), ("failing", {"ok": False, "why": "One did not answer."})):
            with self.subTest(name):
                self.built_in.stops = 0
                MadeUp(self.root, name, on_stop=answer)
                connector = connectors.Connector(name, connectors.announced(connectors.folder(), self.problems.append)[name],
                                                 lambda *_: None, lambda _: None, self.problems.append)
                connector.start()
                self.assertTrue(until(lambda ready=connector: ready.is_ready))
                self.all._running = [connector]
                before, connectors.STOPPED_IN = connectors.STOPPED_IN, 0.4
                try:
                    self.assertEqual((self.all.stop_all(), self.built_in.stops), ((True, ""), 1))
                    self.built_in.answer = False, "Look at the tray icon."
                    self.assertEqual(self.all.stop_all(), (False, (answer or {}).get("why") or "Look at the tray icon."))
                finally:
                    connectors.STOPPED_IN = before
                    self.built_in.answer = True, ""
                    connector.close()
                    connector.wait()

    def test_one_that_cannot_stop_or_ask_replaces_nothing_there(self):
        MadeUp(self.root, first=({**READY, "can": []},))
        self.start()
        self.assertTrue(until(lambda: self.hidden))
        self.assertEqual((self.hidden[-1], self.all.stop_all(), self.built_in.stops), (set(), (True, ""), 1))

    def test_a_stop_while_it_still_starts_goes_the_old_way(self):
        MadeUp(self.root, first=())
        self.start()
        self.assertEqual((self.all.stop_all(), self.built_in.stops), ((True, ""), 1))

    def test_wrong_beginnings_end_it(self):
        for name, first, why in (("old", ({**READY, "protocol": 2},), "another version"), ("rude", ({"kind": "here", "agents": []},), "another version"),
                                 ("long", (READY, json.dumps({"kind": "x", "text": "y" * connectors.MOST_BYTES})), "too long")):
            with self.subTest(name):
                self.problems.clear()
                MadeUp(self.root, name, first=first)
                self.all._running.clear()
                self.start()
                self.assertTrue(until(lambda text=why: any(text in each for each in self.problems)), self.problems)
                self.end()
                (self.root / "connectors" / f"{name}.json").unlink()

    def test_one_that_does_not_answer_is_ended(self):
        made_up = MadeUp(self.root, first=())
        command = connectors.announced(connectors.folder(), self.problems.append)["made-up"]
        connector = connectors.Connector("made-up", command, lambda *_: None, lambda _: None, self.problems.append, ready_in=0.6)
        connector.start()
        self.assertTrue(until(lambda: self.problems))
        self.assertIn("did not answer in time", self.problems[0])
        self.assertEqual(len(made_up.heard()), 1)
        self.assertIsNotNone(connector._process.poll())

    def test_announcements_that_are_not_as_agreed_are_told_and_not_started(self):
        folder = connectors.folder()
        script = self.root / "x.cmd"
        script.write_text("@echo off\n", encoding="utf-8")
        good = {"protocol": 1, "name": "n", "command": [sys.executable]}
        for number, wrong in enumerate(("{", "[]", {**good, "protocol": 2}, {**good, "name": "other"}, {**good, "command": []}, {**good, "command": "x"},
                                        {**good, "command": ["einherjar"]}, {**good, "command": [str(script)]}, {**good, "command": [str(self.root / "no.exe")]})):
            with self.subTest(wrong):
                self.problems.clear()
                text = wrong if isinstance(wrong, str) else json.dumps({**wrong, "name": wrong["name"].replace("n", f"n{number}")})
                (folder / f"n{number}.json").write_text(text, encoding="utf-8")
                self.assertEqual((connectors.announced(folder, self.problems.append), len(self.problems)), ({}, 1))
                (folder / f"n{number}.json").unlink()

    def test_it_ends_with_us_however_that_happens(self):
        made_up = MadeUp(self.root)
        script = ("import sys, time; sys.path.insert(0, sys.argv[1]); import connectors; "
                  "there = connectors.Connectors({}, lambda *_: None, lambda *_: None, lambda names: print('ready', there._running[0]._process.pid, flush=True), print, print); "
                  "there.start(); time.sleep(60)")
        ours = subprocess.Popen([sys.executable, "-B", "-c", script, str(HERE.parents[1] / "mods/joro-voice/speech")], stdout=subprocess.PIPE, text=True,
                                env=apart.environment(self.root))
        self.addCleanup(ours.stdout.close)
        pid = int(ours.stdout.readline().split()[1])
        ours.kill()
        ours.wait()
        self.assertTrue(until(lambda: str(pid) not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout))
        self.assertTrue(made_up.heard())


class BuiltInTests(unittest.TestCase):
    def test_the_real_one_fits_its_place(self):
        with tempfile.TemporaryDirectory() as folder:
            there, seen = workers.Workers(folder), []
            there.start(seen.append)
            self.assertTrue(until(lambda: seen))
            there.close()
            contract.check(seen[0])
            self.assertEqual(there.stop_all(), (True, ""))
            self.assertEqual(workers.NAME, READY["replaces"][0])
            self.assertTrue(until(lambda: not any(thread.name == workers.NAME for thread in threading.enumerate())))


if __name__ == "__main__":
    unittest.main()
