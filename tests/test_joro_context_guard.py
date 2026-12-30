"""The guard of joro-context as Claude runs it: a shell command that gets the hook's input. Only in temporary folders."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "setup-scripts"))
import install_joro_context as installer  # noqa: E402

SESSION = "11111111-2222-4333-8444-555555555555"


def git_bash():
    """The shell that Claude Code uses on Windows; the bash of System32 is another one."""
    git = shutil.which("git")
    places = [parent / "bin/bash.exe" for parent in Path(git).resolve().parents] if git else []
    return next((str(place) for place in places if place.exists()), None) if os.name == "nt" else shutil.which("sh")


@unittest.skipUnless(git_bash(), "needs Git Bash")
class GuardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="joro guard's ")  # a blank and a quote, as a user's name can have
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.mod = self.root / "mod"
        shutil.copytree(installer.SOURCE / "guard", self.mod / "guard")
        self.home = self.root / "home"
        self.home.mkdir()
        self.data = self.home / ".joro/context"
        self.transcript = self.root / "transcript.jsonl"

    def refuse(self, worker=None, **given):
        command = installer.guard_for(self.mod)["hooks"][0]["command"]
        env = {name: value for name, value in os.environ.items() if not name.startswith(("EINHERJAR_", "JORO_"))}
        env.update(USERPROFILE=str(self.home), HOME=str(self.home), **({"EINHERJAR_WORKER": worker} if worker else {}))
        text = json.dumps({"session_id": SESSION, "transcript_path": str(self.transcript), "cwd": str(self.root), "hook_event_name": "PreCompact",
                           "trigger": "auto", "custom_instructions": None, **given})
        return subprocess.run([git_bash(), "-c", command], input=text, env=env, capture_output=True, text=True, timeout=30)

    def lines(self, data=None):
        path = (data or self.data) / SESSION / "trims.log"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def assert_refused(self, done):
        self.assertEqual((done.returncode, done.stderr.strip()), (2, "joro-context did not answer, so automatic compaction stays off."))

    def test_it_refuses_and_writes_who_why_and_the_size(self):
        usage = {"input_tokens": 5, "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 880000, "output_tokens": 77,
                 "cache_creation": {"ephemeral_1h_input_tokens": 1000}}
        rows = [{"type": "assistant", "message": {"usage": {**usage, "cache_read_input_tokens": 1}}},
                {"type": "user", "message": {"content": 'he wrote "usage":{"input_tokens":999999999} and a secret'}},
                {"type": "assistant", "message": {"usage": usage}},
                {"type": "assistant", "isApiErrorMessage": True, "message": {"usage": dict.fromkeys(usage, 0)}}]
        self.transcript.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
        self.assert_refused(self.refuse())
        line, = self.lines()
        self.assertLess(abs(time.time() - time.mktime(time.strptime(line.pop("at"), "%Y-%m-%dT%H:%M:%SZ")) + time.timezone), 60)
        self.assertEqual(line, {"result": "refused", "by": "guard", "tokens": 881005,
                                "why": "the mod did not answer; it never kept anything for this session, so it may not be loaded"})

    def test_it_says_when_the_mod_had_worked_in_this_session(self):
        (self.data / SESSION).mkdir(parents=True)
        (self.data / SESSION / "memory.json").write_text("{}", encoding="utf-8")
        self.assert_refused(self.refuse())
        self.assertEqual([(line["tokens"], line["why"]) for line in self.lines()],
                         [(None, "the mod did not answer, although it worked in this session before")])

    def test_it_writes_where_the_mod_keeps_its_files(self):
        other = self.root / "else where"
        (self.mod / "config.json").write_text(json.dumps({"keep_percent": 35, "data_folder": str(other)}, indent=2), encoding="utf-8")
        self.assert_refused(self.refuse())
        self.assertEqual((len(self.lines(other)), self.lines()), (1, []))

    def test_it_refuses_also_when_nothing_can_be_written(self):
        self.data.parent.mkdir(parents=True)
        self.data.write_text("a file where the folder should be", encoding="utf-8")
        self.assert_refused(self.refuse())
        shutil.rmtree(self.mod)
        self.assert_refused(self.refuse())

    def test_agents_in_the_background_and_odd_ids_are_not_written_down(self):
        self.assert_refused(self.refuse(agent_id="a1"))
        for odd in ("../elsewhere", "", "a b", "$(touch x)"):
            self.assert_refused(self.refuse(session_id=odd))
        self.assertFalse(self.data.exists())

    def test_a_worker_that_may_not_save_passes_and_one_that_may_does_not(self):
        self.assertEqual(self.refuse(worker="spawn").returncode, 0)
        self.assertEqual(self.lines(), [])
        self.assert_refused(self.refuse(worker="ask"))
        self.assertEqual(len(self.lines()), 1)

    def test_the_log_stays_short(self):
        path = self.data / SESSION / "trims.log"
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps({"n": n, "why": "x" * 100}) + "\n" for n in range(2000)), encoding="utf-8")
        self.assert_refused(self.refuse())
        lines = self.lines()
        self.assertEqual((len(lines), lines[0]["n"], lines[-1]["by"]), (201, 1800, "guard"))


if __name__ == "__main__":
    unittest.main()
