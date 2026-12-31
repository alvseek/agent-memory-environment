"""The joro-voice installer, only ever against settings in a temporary folder."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "setup-scripts"))
import install_joro_voice as installer  # noqa: E402

OTHER_MOD = r"C:\Users\someone\Joro\context\mod"
SETTINGS = {"env": {"CLAUDE_CODE_PLUGIN_DIRS": OTHER_MOD, "MY_KEY": "é"}, "hooks": {"Stop": []}, "model": "opus"}


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="joro-voice-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = self.root / "claude/settings.json"
        self.settings.parent.mkdir()
        self.settings.write_text(json.dumps(SETTINGS, ensure_ascii=False), encoding="utf-8")
        self.tool = installer.Installer(self.settings, self.root / "install")

    def read(self):
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def add_engine(self):
        for name in installer.ENGINE_FILES:
            path = self.tool.folder / "engine" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")

    def test_install_adds_only_its_folder_and_says_what_is_missing(self):
        report = self.tool.install()
        self.assertEqual(report["engine_missing"], list(installer.ENGINE_FILES))
        self.assertEqual(self.read(), {**SETTINGS, "env": {**SETTINGS["env"], "CLAUDE_CODE_PLUGIN_DIRS": OTHER_MOD + os.pathsep + str(self.tool.mod)}})
        self.assertFalse(self.tool.status()["ok"])
        self.add_engine()
        self.assertTrue(self.tool.status()["ok"])
        for name in installer.FILES:
            self.assertEqual((self.tool.mod / name).read_bytes(), (installer.SOURCE / name).read_bytes())

    def test_the_model_that_the_program_uses_is_the_one_that_must_be_there(self):
        sys.path.insert(0, str(installer.SOURCE / "speech"))
        import engine
        script = (REPO / "setup-scripts/build_voice_engine.ps1").read_text(encoding="utf-8")
        self.assertEqual(engine.MODEL, installer.ENGINE_FILES[-1])
        self.assertIn(f"$Model = @{{ Name = '{engine.MODEL}'", script)
        self.add_engine()
        self.tool.install()
        config = {**json.loads(self.tool.config.read_text(encoding="utf-8")), "engine_model": "another.bin"}  # he chose another one
        self.tool.config.write_text(json.dumps(config), encoding="utf-8")
        self.assertEqual(self.tool.status()["engine_missing"], ["another.bin"])
        (self.tool.folder / "engine/another.bin").write_bytes(b"x")
        self.assertTrue(self.tool.install() and self.tool.status()["ok"])
        self.assertEqual(json.loads(self.tool.config.read_text(encoding="utf-8")), config)

    def test_every_file_of_the_mod_is_installed(self):
        present = {path.relative_to(installer.SOURCE).as_posix() for path in installer.SOURCE.rglob("*")
                   if path.is_file() and not path.name.endswith(".test.ts") and not {"types", "__pycache__"} & set(path.parts)
                   and path.name not in ("config.json", "words.txt", "tsconfig.json")}
        self.assertEqual(present, set(installer.FILES))

    def test_the_program_accepts_the_settings_it_writes(self):
        sys.path.insert(0, str(installer.SOURCE / "speech"))
        import settings
        self.tool.install()
        loaded = settings.load(self.tool.config)
        usual = settings.Settings()
        self.assertEqual((loaded.talk_key, loaded.bridge_url, loaded.idle_seconds, loaded.reply_seconds),
                         (usual.talk_key, usual.bridge_url, usual.idle_seconds, usual.reply_seconds))
        self.assertTrue(Path(json.loads(self.tool.config.read_text(encoding="utf-8"))["python"]).exists())

    def test_a_repeat_keeps_what_the_person_wrote(self):
        self.tool.install()
        once = self.settings.read_bytes()
        config = {**json.loads(self.tool.config.read_text(encoding="utf-8")), "talk_key": "f13"}
        self.tool.config.write_text(json.dumps(config), encoding="utf-8")
        self.tool.words.write_text("Asgard: as guard\n", encoding="utf-8")
        self.assertFalse(self.tool.install()["settings_changed"])
        self.assertEqual(self.settings.read_bytes(), once)
        self.assertEqual(json.loads(self.tool.config.read_text(encoding="utf-8")), config)
        report = self.tool.uninstall()
        self.assertEqual(sorted(report["changed_files_kept"]), sorted([str(self.tool.config), str(self.tool.words)]))
        self.assertEqual(self.tool.words.read_text(encoding="utf-8"), "Asgard: as guard\n")

    def test_an_update_writes_only_what_changed(self):
        self.tool.install()
        same, old = self.tool.mod / "hooks/register.ts", self.tool.mod / "speech/bar.py"
        os.utime(same, (1, 1))
        old.write_bytes(b"# an older version")
        manifest = json.loads(self.tool.manifest.read_text(encoding="utf-8"))
        manifest["files"]["speech/bar.py"] = installer.digest(b"# an older version")
        self.tool.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.tool.install()
        self.assertEqual(same.stat().st_mtime, 1)
        self.assertEqual(old.read_bytes(), (installer.SOURCE / "speech/bar.py").read_bytes())

    def test_a_python_that_is_gone_is_replaced(self):
        self.tool.install()
        config = {**json.loads(self.tool.config.read_text(encoding="utf-8")), "python": "C:/gone/pythonw.exe", "talk_key": "f13"}
        self.tool.config.write_text(json.dumps(config), encoding="utf-8")
        self.assertFalse(self.tool.status()["python_found"])
        self.tool.install()
        now = json.loads(self.tool.config.read_text(encoding="utf-8"))
        self.assertTrue(Path(now["python"]).exists())
        self.assertEqual(now["talk_key"], "f13")

    def test_an_update_from_the_time_of_vs_code_keeps_his_settings_and_drops_what_opened_it(self):
        self.tool.install()
        config = {**json.loads(self.tool.config.read_text(encoding="utf-8")), "editor": "C:/Apps/Code.exe", "talk_key": "f13"}
        self.tool.config.write_text(json.dumps(config), encoding="utf-8")
        old = self.tool.mod / "speech/editor.py"
        old.write_bytes(b"# opened VS Code")
        manifest = json.loads(self.tool.manifest.read_text(encoding="utf-8"))
        manifest["files"]["speech/editor.py"] = installer.digest(old.read_bytes())
        self.tool.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.tool.install()
        self.assertFalse(old.exists())
        self.assertEqual(json.loads(self.tool.config.read_text(encoding="utf-8")), config)
        sys.path.insert(0, str(installer.SOURCE / "speech"))
        import settings
        self.assertEqual(settings.load(self.tool.config).talk_key, "f13")

    def test_an_update_ends_the_old_silence_once_and_keeps_his_other_settings(self):
        for old, new in ((10, 0), (25, 25)):
            with self.subTest(old):
                self.tool.install()
                config = json.loads(self.tool.config.read_text(encoding="utf-8"))
                config.pop("tap_silence_seconds", None)
                config.update(silence_seconds=old, idle_seconds=30, monitor="front")
                self.tool.config.write_text(json.dumps(config), encoding="utf-8")
                self.tool.install()
                now = json.loads(self.tool.config.read_text(encoding="utf-8"))
                del config["silence_seconds"]
                self.assertEqual(now, {**config, "tap_silence_seconds": new})
        now["tap_silence_seconds"] = 10  # from now on that is his own wish
        self.tool.config.write_text(json.dumps(now), encoding="utf-8")
        self.tool.install()
        self.assertEqual(json.loads(self.tool.config.read_text(encoding="utf-8")), now)

    def test_uninstall_removes_the_log_of_why_a_listening_ended(self):
        self.tool.install()
        log = self.tool.folder / "listening.log"
        log.write_text("{}", encoding="utf-8")
        self.tool.uninstall()
        self.assertFalse(log.exists())

    def test_uninstall_removes_the_pages_for_reading_and_nothing_else_there(self):
        self.tool.install()
        pages = self.tool.folder / "reading"
        pages.mkdir()
        for name in ("joro-talk-1.md", "joro-talk-2.js", "live.js", "mine.md"):
            (pages / name).write_text("x", encoding="utf-8")
        self.tool.uninstall()
        self.assertEqual([path.name for path in pages.iterdir()], ["mine.md"])

    def test_the_mod_the_program_and_the_page_mean_the_same_files(self):
        sys.path.insert(0, str(installer.SOURCE / "speech"))
        import live
        import pages
        mod, page = ((installer.SOURCE / name).read_text(encoding="utf-8") for name in ("hooks/register.ts", "page/talk.js"))
        self.assertIn(f"const PREFIX = '{pages.PREFIX}'", mod)
        self.assertIn(f"load(`{pages.PREFIX}${{id}}`)", page)
        self.assertIn(f"load('{live.PLACE.removesuffix('.js')}')", page)
        beside = (self.tool.mod / "page" / page.split("READING = '")[1].split("'")[0]).resolve()
        self.assertEqual(beside, (self.tool.folder / "reading").resolve())

    def test_uninstall_restores_the_settings_and_leaves_the_engine(self):
        self.add_engine()
        self.tool.install()
        cache = self.tool.mod / "speech/__pycache__"
        cache.mkdir()
        (cache / "bar.cpython-314.pyc").write_bytes(b"x")
        report = self.tool.uninstall()
        self.assertEqual(self.read(), SETTINGS)
        self.assertEqual(report["changed_files_kept"], [])
        self.assertFalse(self.tool.mod.exists() or self.tool.words.exists())
        self.assertEqual(len(list((self.tool.folder / "engine").iterdir())), len(installer.ENGINE_FILES))
        self.assertFalse(self.tool.uninstall()["uninstalled"])

    def test_foreign_files_and_unreadable_settings_stop_it(self):
        foreign = self.tool.mod / "hooks/talk.ts"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("mine", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.tool.install()
        self.assertEqual((self.read(), foreign.read_text(encoding="utf-8")), (SETTINGS, "mine"))
        self.assertFalse(self.tool.config.exists())
        foreign.unlink()
        self.settings.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.tool.install()
        self.assertFalse(self.tool.manifest.exists())

    def test_command_line(self):
        where = ["--settings", str(self.settings), "--folder", str(self.root / "install")]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(installer.main(["status", *where]), 1)
            self.assertEqual(installer.main(where), 0)
            self.assertEqual(installer.main(["uninstall", *where]), 0)
        self.assertEqual(self.read(), SETTINGS)


if __name__ == "__main__":
    unittest.main()
