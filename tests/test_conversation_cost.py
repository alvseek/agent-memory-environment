"""The cost report, against made-up transcripts in a temporary folder."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/conversation_cost.py"
spec = importlib.util.spec_from_file_location("conversation_cost", SCRIPT)
cost = importlib.util.module_from_spec(spec)
sys.modules["conversation_cost"] = cost
spec.loader.exec_module(cost)

ID = "aaaaaaaa-1111-4222-8333-444444444444"
SECRET = "the words of a conversation"


def answer(key, at, read=0, written=0, new=0, output=0, model="claude-opus-5-6", minutes=60, **usage):
    made = {"ephemeral_5m_input_tokens": written if minutes == 5 else 0, "ephemeral_1h_input_tokens": written if minutes == 60 else 0}
    return {"type": "assistant", "timestamp": f"2026-12-28T{at}:00.000Z", "message": {
        "id": key, "model": model, "content": [{"type": "text", "text": SECRET}],
        "usage": {"input_tokens": new, "cache_read_input_tokens": read, "cache_creation_input_tokens": written, "output_tokens": output,
                  "cache_creation": made, "speed": "standard", "inference_geo": "global", **usage}}}


def again(row):
    """The same line as Claude Code writes it after a trim: zeros, but for the numbers further inside."""
    copy = json.loads(json.dumps(row))
    copy["message"]["usage"].update(input_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=0)
    return copy


def trim(at, before):
    return {"type": "system", "subtype": "compact_boundary", "timestamp": f"2026-12-28T{at}:00.000Z", "compactMetadata": {"preTokens": before}}


class CostTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="conversation-cost-")
        self.addCleanup(temporary.cleanup)
        self.projects = Path(temporary.name)
        self.first = answer("m1", "08:00", written=100_000, output=10)
        self.second = answer("m2", "08:10", read=100_000, written=500_000, new=5, output=1000)
        self.write(f"name-of-a-project/{ID}.jsonl", [
            {"type": "user", "message": {"content": SECRET}},
            {**self.first, "message": {**self.first["message"], "usage": {**self.first["message"]["usage"], "output_tokens": 1}}},
            self.first, self.second, self.second, trim("09:00", 600_000), again(self.first), again(self.second),
            answer("m3", "09:01", read=20_000, written=280_000, output=100), answer("m4", "09:02", read=300_000, written=1000, output=100)])
        self.agent("f1", "fork", cost.SAVE, [self.second, answer("s1", "08:59", read=600_000, written=2000, output=500, minutes=5)])
        self.agent("a1", "Explore", "look", [answer("e1", "08:20", new=1000, model="claude-haiku-5-5")])

    def write(self, name, rows):
        path = self.projects / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def agent(self, name, kind, description, rows):
        folder = f"name-of-a-project/{ID}/subagents/agent-{name}"
        self.write(f"{folder}.jsonl", rows)
        (self.projects / f"{folder}.meta.json").write_text(json.dumps({"agentType": kind, "description": description}), encoding="utf-8")

    def read(self):
        return cost.read_conversation(self.projects / f"name-of-a-project/{ID}.jsonl", set())

    def run_it(self, *arguments):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cost.main([*arguments, "--projects", str(self.projects)]), 0)
        return out.getvalue()

    def test_each_request_counts_once_where_it_first_stood_with_its_last_usage(self):
        c = self.read()
        self.assertEqual([[r.size for r in s.requests] for s in c.stretches], [[100_000, 600_005], [300_000, 301_000]])
        self.assertEqual(c.stretches[0].requests[0].tokens["output"], 10)
        self.assertEqual([[r.size for r in save] for save in c.saves], [[602_000]])
        self.assertEqual([r.size for r in c.others], [1000])

    def test_prices_by_hand(self):
        c = self.read()
        # 100,000 read at 0.20, 500,000 written for an hour at 8, 5 new at 4, 1,000 out at 20, per million.
        self.assertAlmostEqual(c.stretches[0].requests[1].price, 0.02 + 4 + 0.00002 + 0.02)
        self.assertAlmostEqual(c.saves[0][0].price, 0.12 + 0.01 + 0.01)  # 5-minute writes cost 5
        haiku = lambda size: cost.request_from(answer("h", "08:00", new=size, model="claude-haiku-5-5")).price
        self.assertAlmostEqual(haiku(100_000), 0.01)
        self.assertAlmostEqual(haiku(200_000), 0.10)  # a larger prompt has another price
        us = cost.request_from(answer("u", "08:00", new=1_000_000, inference_geo="us"))
        self.assertAlmostEqual(us.price, 4.4)

    def test_what_has_no_price_says_so(self):
        self.assertIsNone(cost.request_from(answer("x", "08:00", new=1, model="claude-next")).price)
        self.assertIsNone(cost.request_from(answer("x", "08:00", new=1, speed="fast")).price)
        self.agent("a2", "Explore", "look", [answer("e2", "08:20", new=1000, model="claude-next")])
        text = self.run_it(ID)
        self.assertIn("no price", text)
        self.assertIn("Without a price: claude-next", text)

    def test_a_trim_costs_its_save_and_what_is_written_again(self):
        (number, stretch, saves, after), = cost.trims(self.read(), lambda at: True)
        self.assertEqual((number, stretch.trimmed_at, len(saves), after.tokens["read"], after.tokens["write_1h"]), (1, 600_000, 1, 20_000, 280_000))
        line = next(each for each in self.run_it(ID).splitlines() if each.strip().startswith("1, 2026"))
        for part in ("600,000", "300,000", "280,000", "$2.24", "1 in 1", "$0.14", "$2.38"):
            self.assertIn(part, line)

    def test_what_fell_out_of_the_cache(self):
        rows = [cost.request_from(answer("a", "08:00", read=1000, written=100)), cost.request_from(answer("b", "08:01", read=1100, written=50)),
                cost.request_from(answer("c", "10:00", read=200, written=1000))]
        self.assertEqual(cost.lost_from_cache(rows), 950)

    def test_no_words_and_no_names_are_printed(self):
        text = self.run_it(ID, "--what-if", "80/35", "60/30") + self.run_it("--from", "2026-12-28")
        self.assertNotIn(SECRET, text)
        self.assertNotIn("name-of-a-project", text)

    def test_a_period_counts_only_its_days_and_a_copied_conversation_only_once(self):
        self.write("other/bbbbbbbb-1111-4222-8333-444444444444.jsonl", [self.first, self.second, answer("n1", "12:00", new=7)])
        text = self.run_it("--from", "2026-12-28", "--to", "2026-12-28")
        self.assertIn("2 sessions together", text)
        self.assertRegex(text.splitlines()[-1], r"^\s+7 ")  # four in the conversation, a save, another agent, and the new one
        self.assertIn("0 sessions together", self.run_it("--from", "2026-12-29"))

    def test_other_limits_are_calculated_from_what_was_measured(self):
        steps = [answer(f"g{n}", "10:00", read=100_000 + 4000 * n, written=4000, output=1000) for n in range(50)]
        self.write("other/cccccccc-1111-4222-8333-444444444444.jsonl", steps)
        text = self.run_it("cccccccc", "--what-if", "80/35", "60/30")
        self.assertIn("adds 4,000 tokens", text)
        self.assertRegex(text, r"80/35 .* \+0\.0%")
        self.assertRegex(text, r"60/30 .* -\d+\.\d%")

    def test_the_price_list_is_whole_and_says_where_it_is_from(self):
        self.assertRegex(cost.PRICES["read_on"], r"^\d{4}-\d\d-\d\d$")
        self.assertTrue(cost.PRICES["source"].startswith("https://platform.claude.com/"))
        for model, prices in cost.PRICES["models"].items():
            self.assertTrue(set(cost.KINDS) <= set(prices), model)


if __name__ == "__main__":
    unittest.main()
