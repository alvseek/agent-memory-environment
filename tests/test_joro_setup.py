"""The setup of a whole PC, only ever in a temporary home and without starting a real program."""

import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "setup-scripts"))
import build_joro_release as release  # noqa: E402
import setup_joro as setup  # noqa: E402

OFFER = {"version": "2.0.0", "filename": "einherjar-2.0.0-py3-none-any.whl", "sha256": "0" * 64, "download_url": "https://example.invalid/w.whl"}


class Answer(io.BytesIO):
    headers = {}


class Case(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="joro-setup-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.said = []  # every program that was started
        self.answers = {}  # what a program says, by a part of its command
        self.replace("run", self.fake_run)
        self.replace("powershell", lambda script, **_: self.fake_run("powershell", script))
        self.replace("find", lambda program, *places: f"C:/fake/{program}.exe")

    def replace(self, name, value):
        patch = mock.patch.object(setup, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def fake_run(self, *command, **options):
        line = " ".join(str(part) for part in command)
        self.said.append(line)
        code, text = next((answer for part, answer in self.answers.items() if part in line), (0, ""))
        if code and options.get("check"):
            raise RuntimeError(line)
        return mock.Mock(returncode=code, stdout=text, stderr="")

    def tool(self, *arguments):
        return setup.Setup(setup.options_from(arguments), self.home, self.home / "local")

    def settings(self, value=None):
        path = self.home / ".claude/settings.json"
        if value is not None:
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(value), encoding="utf-8")
        return json.loads(path.read_text(encoding="utf-8"))


class PermissionTests(Case):
    def test_bypass_becomes_the_default_and_nothing_else_changes(self):
        self.settings({"model": "opus", "permissions": {"allow": ["Read"]}})
        self.assertEqual(self.tool().permissions()[0], setup.CHANGED)
        self.assertEqual(self.settings(), {"model": "opus", "permissions": {"allow": ["Read"], "defaultMode": "bypassPermissions"}})
        self.assertEqual(self.tool().permissions()[0], setup.READY)

    def test_a_new_pc_has_no_settings_file_yet(self):
        self.tool().permissions()
        self.assertEqual(self.settings(), {"permissions": {"defaultMode": "bypassPermissions"}})

    def test_a_mode_chosen_before_stays_and_so_do_all_with_the_option(self):
        chosen = {"permissions": {"defaultMode": "plan"}}
        self.settings(chosen)
        self.assertIn("plan", self.tool().permissions()[1])
        self.assertEqual(self.settings(), chosen)
        self.settings({})
        self.tool("--keep-permissions").permissions()
        self.assertEqual(self.settings(), {})


class ServerTests(Case):
    def test_only_missing_servers_are_added_and_another_address_is_left(self):
        (self.home / ".claude.json").write_text(json.dumps({"mcpServers": {"munnin": {"url": "http://mine/mcp"}, "hermod": {"url": setup.SERVERS["hermod"]}}}))
        with self.assertRaisesRegex(setup.Left, "munnin is http://mine/mcp"):
            self.tool().servers()
        self.assertEqual([line.split(" mcp ")[1] for line in self.said],
                         [f"add --transport http --scope user einherjar {setup.SERVERS['einherjar']}"])

    def test_a_new_pc_gets_all_three(self):
        self.assertEqual(self.tool().servers(), (setup.CHANGED, "munnin, hermod, einherjar"))


class EinherjarTests(Case):
    def setUp(self):
        super().setUp()
        self.replace("download", lambda *_: self.said.append("download"))
        patch = mock.patch.object(setup.urllib.request, "urlopen", lambda *_, **__: Answer(json.dumps(OFFER).encode()))
        patch.start()
        self.addCleanup(patch.stop)
        self.answers = {"tool dir --bin": (0, r"C:\bin"), "tool dir": (0, r"C:\tools")}

    def processes(self, *found):
        self.answers["Win32_Process"] = (0, json.dumps([{"ProcessId": 7, "ExecutablePath": path, "CommandLine": line} for path, line in found]))

    def test_the_offered_version_is_left_alone(self):
        self.answers["tool list"] = (0, "einherjar v2.0.0\n- einherjar\n")
        self.assertEqual(self.tool().einherjar(), (setup.READY, "2.0.0"))
        self.assertNotIn("download", self.said)

    def test_voice_that_came_later_is_told_of_it_once(self):
        self.answers["tool list"] = (0, "einherjar v2.0.0\n- einherjar\n")
        tool = self.tool()
        tool.voice_wanted = True
        self.assertEqual(tool.einherjar()[0], setup.CHANGED)
        self.assertIn("install --harness joro-voice", self.said[-1])
        known = self.home / "local/Joro/voice/connectors/einherjar.json"
        known.parent.mkdir(parents=True)
        known.write_text("{}")
        self.assertEqual(tool.einherjar()[0], setup.READY)

    def test_an_open_worker_or_voice_stops_an_update_before_anything_is_touched(self):
        self.answers["tool list"] = (0, "einherjar v1.0.0\n- einherjar\n")
        voice = str(self.home / "local/Joro/voice/mod/speech/voice.py")
        self.processes((r"C:\Tools\einherjar\Scripts\python.exe", "python -m einherjar_cli.keeper x"), (r"C:\Python\pythonw.exe", f'pythonw "{voice}"'), (None, None))
        with self.assertRaises(setup.Left) as reason:
            self.tool().einherjar()
        self.assertIn("an open worker (process 7)", str(reason.exception))
        self.assertIn("Joro's voice", str(reason.exception))
        self.assertNotIn("download", self.said)

    def test_an_old_version_that_nobody_uses_is_replaced(self):
        self.answers["tool list"] = (0, "einherjar v1.0.0\n- einherjar\n")
        self.processes((r"C:\other\python.exe", "python einherjar_cli.keeper"))
        self.assertEqual(self.tool().einherjar(), (setup.CHANGED, "1.0.0 -> 2.0.0"))
        self.assertTrue(any("tool install --force" in line for line in self.said))


class VoiceTests(Case):
    def test_nobody_gets_voice_without_a_yes(self):
        with mock.patch.object(setup.sys, "stdin", io.StringIO("y\n")):  # not a person's keyboard
            self.assertEqual(self.tool().voice()[0], setup.READY)
        self.assertFalse((self.home / "local").exists())

    def test_an_installation_with_a_whole_engine_downloads_nothing(self):
        def fetch(url, sha256, target):
            self.said.append(url)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.suffix == ".zip":
                with zipfile.ZipFile(target, "w") as bundle:
                    for name in setup.install_joro_voice.ENGINE_FILES[:-1]:
                        bundle.writestr(name, "x")
            else:
                target.write_bytes(b"x")
        self.replace("download", fetch)
        self.assertEqual(self.tool("--voice", "yes").voice()[0], setup.CHANGED)
        self.assertEqual(self.said, [setup.ENGINE["url"], setup.MODEL["url"]])
        self.assertEqual(self.tool().voice(), (setup.READY, ""))  # it is installed, so nobody is asked
        self.assertEqual(len(self.said), 2)

    def test_the_model_is_the_one_that_the_build_script_and_the_program_name(self):
        script = (REPO / "setup-scripts/build_voice_engine.ps1").read_text(encoding="utf-8")
        for value in setup.MODEL.values():
            self.assertIn(value, script)
        self.assertTrue(setup.MODEL["url"].endswith("/" + setup.install_joro_voice.ENGINE_FILES[-1]))


class DownloadTests(Case):
    def test_only_the_expected_file_is_put_in_place(self):
        target = self.home / "new/file"
        setup.download("u", hashlib.sha256(b"right").hexdigest(), target, lambda *_, **__: Answer(b"right"))
        self.assertEqual(target.read_bytes(), b"right")
        with self.assertRaisesRegex(RuntimeError, "not the expected file"):
            setup.download("u", hashlib.sha256(b"right").hexdigest(), target, lambda *_, **__: Answer(b"wrong"))
        self.assertEqual([path.name for path in target.parent.iterdir()], ["file"])
        self.assertEqual(target.read_bytes(), b"right")


class WholeTests(Case):
    def test_a_failing_step_does_not_stop_the_others(self):
        tool = self.tool("--no-sign-in")
        tool.steps = lambda: (("one", lambda: 1 / 0), ("two", tool.sign_ins), ("three", lambda: (setup.READY, "")))
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            results = tool.go()
            self.assertFalse(setup.report(results))
        self.assertEqual([state for _, state, _ in results], [setup.FAILED, setup.LEFT, setup.READY])
        self.assertIn("Not all is ready", shown.getvalue())

    def test_status_changes_nothing_on_a_new_pc(self):
        self.answers = {"tool list": (0, ""), "auth status": (1, ""), "tool dir": (0, "C:/bin")}
        with mock.patch.object(setup.urllib.request, "urlopen", lambda *_, **__: Answer(json.dumps(OFFER).encode())), \
                contextlib.redirect_stdout(io.StringIO()):
            results = {name: state for name, state, _ in self.tool("status").go()}
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual({name for name, state in results.items() if state == setup.LEFT},
                         {"Joro keep-awake", "Joro context", "Einherjar", "Memory servers", "Permissions", "Sign-ins", "Always-on instructions"})
        self.assertFalse(any(word in line for line in self.said for word in (" install", " add ", "login", "irm")), self.said)


class ReleaseTests(unittest.TestCase):
    def test_the_archive_has_all_that_the_installers_copy_and_the_script_knows_it(self):
        with tempfile.TemporaryDirectory(prefix="joro-release-") as place, mock.patch.dict(setup.ENGINE, sha256="0" * 64):
            folder = release.build(place)
            first = {path.name: path.read_bytes() for path in folder.iterdir()}
            again = release.build(place)
            self.assertEqual(first, {path.name: path.read_bytes() for path in again.iterdir()})
            archive = next(folder.glob("joro-*.zip"))
            script = first["install.ps1"].decode("ascii")
            self.assertIn(hashlib.sha256(first[archive.name]).hexdigest(), script)
            self.assertNotIn("@VERSION@", script)
            with zipfile.ZipFile(archive) as bundle:
                names = {name.split("/", 1)[1] for name in bundle.namelist()}
        for name in (*release.awake.FILES, "setup-scripts/install_keep_awake.py"):
            self.assertIn(f"joro-awake/{name}", names)
        self.assertLessEqual({f"mods/joro-voice/{name}" for name in (*release.voice.FILES, "words.txt")}, names)
        self.assertEqual([name for name in names if "__pycache__" in name or ".git/" in name], [])

    def test_no_release_without_a_released_engine(self):
        with mock.patch.dict(setup.ENGINE, sha256="NOT-RELEASED"), self.assertRaises(SystemExit):
            release.build("never-written")


if __name__ == "__main__":
    unittest.main()
