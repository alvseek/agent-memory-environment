"""joro-voice's text box: runs joro_voice/box_unseen.py where nobody sees its windows and no key is anybody's."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent / "joro_voice"
sys.path.insert(0, str(HERE))
import unseen  # noqa: E402


class BoxTests(unittest.TestCase):
    def test_on_a_desktop_that_nobody_sees(self):
        names = "BoxTests", "ProgramTests"
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor() as pool:
            outputs = [Path(folder) / f"{name}.txt" for name in names]
            runs = [pool.submit(unseen.run, [HERE / "box_unseen.py", "-v", name], output) for name, output in zip(names, outputs, strict=True)]
            for name, output, run in zip(names, outputs, runs, strict=True):
                with self.subTest(name):
                    code, text = run.result(), output.read_text(encoding="utf-8", errors="replace")
                    self.assertEqual(code, 0, text)
                    print(f"\n{name}: {text.strip().splitlines()[-3]}", *(line for line in text.splitlines() if " ms, at most " in line), sep="\n")

    def test_it_refuses_the_desktop_he_works_on(self):
        with self.assertRaisesRegex(RuntimeError, "own desktop"):
            unseen.check()


if __name__ == "__main__":
    unittest.main()
