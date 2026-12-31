"""The joro-context installer, only ever against settings in a temporary folder."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("joro_context_installer", REPO / "setup-scripts/install_joro_context.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

OTHER_MOD = r"C:\Users\someone\Joro\keep-awake\mod"
SETTINGS = {
    "env": {"DISABLE_AUTO_COMPACT": "1", "CLAUDE_CODE_PLUGIN_DIRS": OTHER_MOD, "MY_KEY": "é"},
    "model": "opus",
    "autoCompactEnabled": False,
    "hooks": {"PreCompact": [{"matcher": "manual", "hooks": [{"type": "command", "command": "echo mine"}]}],
              "Stop": [{"hooks": [{"type": "command", "command": "echo stop"}]}]},
}


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="joro-context-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.settings = self.root / "claude/settings.json"
        self.settings.parent.mkdir()
        self.write(SETTINGS)
        self.tool = installer.Installer(self.settings, self.root / "install")

    def write(self, value):
        self.settings.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def read(self):
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def test_install_changes_only_its_own_settings(self):
        self.tool.install()
        value = self.read()
        guard = installer.guard_for(self.tool.mod)
        self.assertIn(f"sh '{self.tool.mod.as_posix()}/guard/refuse.sh'", guard["hooks"][0]["command"])
        self.assertEqual(value["env"], {
            "CLAUDE_CODE_PLUGIN_DIRS": OTHER_MOD + os.pathsep + str(self.tool.mod), "MY_KEY": "é",
            "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "60", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "1000000"})
        self.assertIs(value["autoCompactEnabled"], True)
        self.assertEqual(value["hooks"], {"PreCompact": [guard, *SETTINGS["hooks"]["PreCompact"]], "Stop": SETTINGS["hooks"]["Stop"]})
        self.assertEqual(value["model"], "opus")
        self.assertTrue(self.tool.status()["ok"])
        for name in installer.FILES:
            self.assertEqual((self.tool.mod / name).read_bytes(), (installer.SOURCE / name).read_bytes())

    def test_every_file_of_the_mod_is_installed(self):
        present = {p.relative_to(installer.SOURCE).as_posix() for p in installer.SOURCE.rglob("*")
                   if p.is_file() and not p.name.endswith(".test.ts") and "types" not in p.parts and p.name != "config.json"}
        self.assertEqual(present, set(installer.FILES))

    def test_repeat_changes_nothing_and_uninstall_restores(self):
        self.tool.install()
        once = self.settings.read_bytes()
        config = self.tool.mod / "config.json"
        config.write_text('{"keep_percent": 35}', encoding="utf-8")
        self.assertFalse(self.tool.install()["settings_changed"])
        self.assertEqual(self.settings.read_bytes(), once)
        self.assertEqual(json.loads(config.read_text(encoding="utf-8")), {"keep_percent": 35})
        report = self.tool.uninstall()
        self.assertEqual(self.read(), SETTINGS)
        self.assertEqual(report["changed_files_kept"], [str(config)])
        self.assertEqual([p for p in self.tool.mod.rglob("*")], [config])

    def older(self, level="85", limits=None, says_what_it_wrote=True):
        """An installation of the version with two levels: one in config.json, and a higher one in the settings."""
        value = json.loads(json.dumps(SETTINGS))
        value["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = "95"  # the user's own, before any installation
        self.write(value)
        self.tool.install()
        older = self.read()
        older["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = level
        self.write(older)
        self.tool.config.write_text(json.dumps(limits or {"trim_at_percent": 70, "keep_percent": 50}), encoding="utf-8")
        manifest = json.loads(self.tool.manifest.read_text(encoding="utf-8"))
        del manifest["one_level"]
        if says_what_it_wrote:
            manifest["written"] = [[path, "85" if path[-1] == installer.LEVEL[-1] else wanted] for path, wanted in manifest["written"]]
        else:
            del manifest["written"]
        self.tool.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        return value

    def level(self):
        return self.read()["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"]

    def test_an_update_leaves_one_level_and_keeps_what_the_person_changed(self):
        # What stood in the settings and in config.json, and the one level after the update.
        for settings, limits, wanted, kept in (
                ("85", {"trim_at_percent": 80, "keep_percent": 35}, "80", {"keep_percent": 35}),
                ("85", {"trim_at_percent": 65, "keep_percent": 50, "data_folder": "D:/x"}, "65", {"keep_percent": 50, "data_folder": "D:/x"}),
                ("85", {"trim_at_percent": 70, "keep_percent": 40}, "70", {"keep_percent": 40}),
                ("85", {"trim_at_percent": 70, "keep_percent": 50}, "60", {"keep_percent": 30}),
                ("75", {"trim_at_percent": 70, "keep_percent": 50}, "75", {"keep_percent": 30}),
                ("85", {"keep_percent": 40}, "60", {"keep_percent": 40})):
            with self.subTest(settings=settings, limits=limits):
                before = self.older(settings, limits)
                self.assertTrue(self.tool.install()["settings_changed"] or settings == wanted)
                self.assertEqual(self.level(), wanted)
                self.assertEqual(self.tool.limits(), kept)
                self.assertTrue(self.tool.status()["ok"])
                once = self.settings.read_bytes()
                self.tool.install()
                self.assertEqual(self.settings.read_bytes(), once)
                self.tool.uninstall()
                self.assertEqual(self.level(), wanted if settings == "75" else before["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"])
                self.tool.config.unlink(missing_ok=True)

    def test_an_update_from_before_the_manifest_said_what_was_written(self):
        before = self.older("90", says_what_it_wrote=False)
        self.tool.install()
        self.assertEqual(self.level(), "60")
        self.assertEqual(self.tool.uninstall()["settings_changed_by_someone_else_and_kept"], [])
        self.assertEqual(self.read(), before)

    def test_uninstall_without_an_update_restores_the_users_own_too(self):
        for level, says in (("90", False), ("85", True)):
            before = self.older(level, says_what_it_wrote=says)
            report = self.tool.uninstall()
            self.assertEqual((report["settings_changed_by_someone_else_and_kept"], report["changed_files_kept"]), ([], []))
            self.assertEqual(self.read(), before)

    def everything(self):
        return {str(p): p.read_bytes() for p in self.tool.folder.rglob("*") if p.is_file() and "backups" not in p.parts}

    def test_a_first_installation_that_could_not_write_the_settings_leaves_nothing(self):
        self.tool.save = lambda *_: (_ for _ in ()).throw(RuntimeError("changed while this ran"))
        with self.assertRaises(RuntimeError):
            self.tool.install()
        self.assertEqual(self.everything(), {})

    def test_an_update_that_could_not_write_the_settings_can_be_repeated(self):
        for limits, wanted in (({"trim_at_percent": 75, "keep_percent": 35}, "75"), (None, "60")):
            self.older("85", limits)
            old = self.tool.mod / "hooks/rule.ts"
            old.write_text("an older version", encoding="utf-8")
            manifest = json.loads(self.tool.manifest.read_text(encoding="utf-8"))
            manifest["files"]["hooks/rule.ts"] = installer.digest(old.read_bytes())
            self.tool.manifest.write_text(json.dumps(manifest), encoding="utf-8")
            before = self.everything()
            save, self.tool.save = self.tool.save, lambda *_: (_ for _ in ()).throw(RuntimeError("changed while this ran"))
            with self.assertRaises(RuntimeError):
                self.tool.install()
            self.tool.save = save
            self.assertEqual(self.level(), "85")
            self.assertEqual(self.everything(), before)
            self.tool.install()
            self.assertEqual(self.level(), wanted)
            self.tool.uninstall()
            self.tool.config.unlink(missing_ok=True)

    def test_a_level_that_is_no_use_is_reported(self):
        self.tool.install()
        for level in ("30", "0", "much"):  # 30 is what a trim leaves
            value = self.read()
            value["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = level
            self.write(value)
            self.assertFalse(self.tool.status()["ok"], level)
            with self.assertRaises(ValueError):
                self.tool.install()
            self.assertEqual(self.read(), value)

    def test_both_limits_can_be_set_and_stay(self):
        before = self.older("85", {"trim_at_percent": 80, "keep_percent": 35, "data_folder": "D:/x"})
        self.tool.install(trim_at=60.0, keep=30.0)
        for _ in range(2):  # also after an update that names none
            self.assertEqual((self.level(), self.tool.limits()), ("60", {"keep_percent": 30, "data_folder": "D:/x"}))
            self.assertTrue(self.tool.status()["ok"])
            self.tool.install()
        with self.assertRaises(ValueError):
            self.tool.install(trim_at=25.0)
        self.assertEqual(self.level(), "60")
        self.tool.uninstall()
        self.assertEqual(self.read(), before)

    def test_the_mod_and_the_installer_agree_on_the_usual_size_to_keep(self):
        text = (installer.SOURCE / "hooks/rule.ts").read_text(encoding="utf-8")
        self.assertIn(f"export const KEEP = {installer.LIMITS['keep_percent']}\n", text)

    def test_restores_settings_that_were_absent_or_empty(self):
        for value in ({}, {"model": "opus"}):
            self.write(value)
            self.tool.install()
            self.assertTrue(self.tool.status()["ok"])
            self.tool.uninstall()
            self.assertEqual(self.read(), value)
            self.assertFalse(self.tool.mod.exists())
        self.settings.unlink()
        self.tool.install()
        self.assertTrue(self.tool.status()["ok"])

    def test_a_value_changed_since_is_kept(self):
        self.tool.install()
        value = self.read()
        value["env"]["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = "75"
        value["env"]["CLAUDE_CODE_PLUGIN_DIRS"] += os.pathsep + r"C:\later"
        self.write(value)
        self.assertEqual((self.tool.status()["ok"], self.tool.status()["trims_at_percent"]), (True, 75))
        self.assertFalse(self.tool.install()["settings_changed"])
        report = self.tool.uninstall()
        self.assertEqual(report["settings_changed_by_someone_else_and_kept"], ["env.CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"])
        env = self.read()["env"]
        self.assertEqual(env["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"], "75")
        self.assertEqual(env["CLAUDE_CODE_PLUGIN_DIRS"], OTHER_MOD + os.pathsep + r"C:\later")
        self.assertEqual(env["DISABLE_AUTO_COMPACT"], "1")

    def test_status_before_installing_and_after_the_guard_was_lost(self):
        self.assertFalse(self.tool.status()["installed"])
        self.assertEqual(self.read(), SETTINGS)
        self.assertFalse(self.tool.uninstall()["uninstalled"])
        self.tool.install()
        value = self.read()
        value["hooks"]["PreCompact"].pop(0)
        self.write(value)
        status = self.tool.status()
        self.assertFalse(status["guard_present"] or status["ok"])

    def test_unreadable_settings_and_foreign_files_stop_it(self):
        self.settings.write_text("{ not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.tool.install()
        self.assertFalse(self.tool.mod.exists())
        self.write(SETTINGS)
        foreign = self.tool.mod / "hooks/rule.ts"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("mine", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            self.tool.install()
        self.assertEqual((self.read(), foreign.read_text(encoding="utf-8")), (SETTINGS, "mine"))

    def test_every_change_keeps_a_backup(self):
        before = self.settings.read_bytes()
        self.tool.install()
        self.tool.uninstall()
        backups = [p.read_bytes() for p in (self.root / "install/backups").iterdir()]
        self.assertEqual(len(backups), 2)
        self.assertIn(before, backups)

    def test_command_line(self):
        where = ["--settings", str(self.settings), "--folder", str(self.root / "install")]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(installer.main(["status", *where]), 1)
            self.assertEqual(installer.main([*where, "--trim-at", "61.5", "--keep", "25"]), 0)
            self.assertEqual((self.level(), self.tool.limits()), ("61.5", {"keep_percent": 25}))
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                installer.main(["status", *where, "--keep", "25"])
            self.assertEqual(installer.main(["status", *where]), 0)
            self.assertEqual(installer.main(["uninstall", *where]), 0)
        self.assertEqual(self.read(), SETTINGS)


if __name__ == "__main__":
    unittest.main()
