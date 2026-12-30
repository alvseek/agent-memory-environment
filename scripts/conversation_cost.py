"""What Claude Code conversations would cost if they were paid per token.

    python scripts/conversation_cost.py <session id, or its beginning>
    python scripts/conversation_cost.py --from 2026-12-28 --to 2026-12-29 [--trimmed]
    python scripts/conversation_cost.py <session id> --what-if 80/35 60/30

It reads the transcripts that Claude Code keeps, and writes nothing. For each
stretch between two trims it prints the requests, their tokens and their price,
then what each trim cost by itself. It prints numbers, times, model names and
the beginnings of session ids, never a text of a conversation or a name of a
project. The prices, with their date and source, are in claude_prices.json.

How a request is counted: a transcript holds one line for each block of an answer,
all with the same message id. After a trim Claude Code writes the kept lines again,
with a usage of zeros. So an id counts once, where it first stands, with the last
usage that is not zero. The transcript of a fork begins with a line of the
conversation that it was copied from; that id is not counted again.
"""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

PRICES = json.loads(Path(__file__).with_name("claude_prices.json").read_text(encoding="utf-8"))
KINDS = ("input", "write_5m", "write_1h", "read", "output")
SAVE = "Save a checkpoint to Munnin"  # how joro-context names its forks


@dataclass
class Request:
    at: str
    model: str
    tokens: dict
    is_standard: bool = True
    factor: float = 1.0

    @property
    def size(self):
        return sum(self.tokens[kind] for kind in KINDS if kind != "output")

    def price_of(self, kind):
        """Dollars for one kind of token, or None when the price is not known."""
        prices = PRICES["models"].get(self.model)
        if prices is None or not self.is_standard:
            return None
        if "above" in prices and self.size > prices["above"]["prompt"]:
            prices = prices["above"]
        return self.tokens[kind] * prices[kind] * self.factor / 1e6

    @property
    def price(self):
        parts = [self.price_of(kind) for kind in KINDS]
        return None if None in parts else sum(parts)


@dataclass
class Stretch:
    requests: list = field(default_factory=list)
    """The size at the trim that ended it, as the client measured it; None for the last one."""
    trimmed_at: int | None = None
    trim_time: str | None = None


@dataclass
class Conversation:
    id: str
    stretches: list
    saves: list
    """Requests of each fork that saved, in the order in which the forks began."""
    others: list
    """Requests of all other agents in the background."""


def lines(path):
    with open(path, encoding="utf-8") as file:
        for line in file:
            try:
                row = json.loads(line)
            except ValueError:
                continue  # the last line of a conversation that is being written
            if isinstance(row, dict):
                yield row


def request_from(row):
    """The request that a line belongs to, or None when it holds no usage."""
    message = row.get("message") or {}
    usage = message.get("usage") or {}
    # A line that was written again after a trim has zeros here, but keeps its old numbers in cache_creation.
    if not any(usage.get(name) for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")):
        return None
    made = usage.get("cache_creation") or {}
    written = usage.get("cache_creation_input_tokens") or 0
    in_5m = made.get("ephemeral_5m_input_tokens") or 0
    in_1h = made.get("ephemeral_1h_input_tokens") or 0
    tokens = {"input": usage.get("input_tokens") or 0, "write_5m": in_5m if made else written, "write_1h": in_1h,
              "read": usage.get("cache_read_input_tokens") or 0, "output": usage.get("output_tokens") or 0}
    return Request(row.get("timestamp") or "", message.get("model") or "?", tokens, usage.get("speed") in (None, "standard"),
                   PRICES["us_only_factor"] if usage.get("inference_geo") == "us" else 1.0)


def read_transcript(path, seen):
    """The stretches of one transcript. Ids in `seen` were counted elsewhere; new ones are added to it."""
    stretches, own = [Stretch()], {}
    for row in lines(path):
        if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
            stretches[-1].trimmed_at = (row.get("compactMetadata") or {}).get("preTokens")
            stretches[-1].trim_time = row.get("timestamp") or ""
            stretches.append(Stretch())
        if row.get("type") != "assistant":
            continue
        key, request = (row.get("message") or {}).get("id"), request_from(row)
        if key is None or request is None:
            continue
        if key in own:
            own[key].tokens = request.tokens
        elif key not in seen:
            seen.add(key)
            own[key] = request
            stretches[-1].requests.append(request)
    return stretches


def read_conversation(path, seen):
    stretches = read_transcript(path, seen)
    saves, others = [], []
    for transcript in sorted((path.with_suffix("") / "subagents").rglob("*.jsonl")):
        described = transcript.with_name(f"{transcript.stem}.meta.json")
        about = json.loads(described.read_text(encoding="utf-8")) if described.exists() else {}
        requests = [request for stretch in read_transcript(transcript, seen) for request in stretch.requests]
        if about.get("agentType") == "fork" and about.get("description") == SAVE:
            saves.append(requests)
        else:
            others += requests
    return Conversation(path.stem, stretches, sorted((s for s in saves if s), key=lambda s: s[0].at), others)


def total(requests):
    """Sums over requests. The price is None when one of them has none."""
    prices = [request.price for request in requests]
    return {"requests": len(requests), "size": sum(r.size for r in requests),
            **{kind: sum(r.tokens[kind] for r in requests) for kind in KINDS},
            "price": None if None in prices else sum(prices)}


def lost_from_cache(requests):
    """Tokens that a request sent before this one had put into the cache and that were written or sent again."""
    return sum(max(0, min(before.size - now.tokens["read"], now.size - now.tokens["read"]))
               for before, now in zip(requests, requests[1:]))


def money(value, digits=2):
    return "no price" if value is None else f"${value:,.{digits}f}"


def table(head, rows):
    rows = [head, *[[each if isinstance(each, str) else f"{each:,.0f}" for each in row] for row in rows]]
    widths = [max(len(row[n]) for row in rows) for n in range(len(head))]
    for number, row in enumerate(rows):
        print("  " + "  ".join(each.ljust(width) if n == 0 else each.rjust(width) for n, (each, width) in enumerate(zip(row, widths))).rstrip())
        if number == 0:
            print("  " + "  ".join("-" * width for width in widths))


COLUMNS = ["", "requests", "average size", "from cache", "written 5 min", "written 1 h", "new input", "output", "price"]


def figures(name, some, per_request=False):
    count = max(some["requests"], 1)
    by = count if per_request else 1
    return [name, "1" if per_request else some["requests"], some["size"] / count, some["read"] / by, some["write_5m"] / by,
            some["write_1h"] / by, some["input"] / by, some["output"] / by,
            money(None if some["price"] is None else some["price"] / by, 4 if per_request else 2)]


def shares(requests):
    parts = {kind: [r.price_of(kind) for r in requests] for kind in KINDS}
    if not requests or any(None in each for each in parts.values()):
        return "not known, a price is missing"
    whole = sum(map(sum, parts.values())) or 1
    names = {"read": "from cache", "write_5m": "written 5 min", "write_1h": "written 1 h", "input": "new input", "output": "output"}
    return ", ".join(f"{names[kind]} {100 * sum(parts[kind]) / whole:.0f}%" for kind in ("read", "write_1h", "write_5m", "input", "output"))


def trims(conversation, within):
    """For each trim: its number, its stretch, the saves that belong to it, and the first request after it."""
    ends = [(n, stretch) for n, stretch in enumerate(conversation.stretches) if stretch.trim_time]

    def distance(save, stretch):
        return abs((datetime.fromisoformat(save[0].at) - datetime.fromisoformat(stretch.trim_time)).total_seconds())

    # A save begins just before its trim or with it, or waits a little for it. So it belongs to the nearest one.
    of = {n: [] for n, _ in ends}
    for save in conversation.saves if ends else []:
        of[min(ends, key=lambda end: distance(save, end[1]))[0]].append(save)
    for n, stretch in ends:
        if within(stretch.trim_time):
            yield n + 1, stretch, of[n], next((s.requests[0] for s in conversation.stretches[n + 1:] if s.requests), None)


def report(conversation, within):
    own = [[r for r in stretch.requests if within(r.at)] for stretch in conversation.stretches]
    saves = [r for save in conversation.saves for r in save if within(r.at)]
    others = [r for r in conversation.others if within(r.at)]
    every = [r for some in own for r in some] + saves + others
    if not every:
        return []
    models = sorted({r.model for r in every})
    print(f"\nSession {conversation.id[:8]}, {min(r.at for r in every)[:16]} to {max(r.at for r in every)[:16]} UTC, {', '.join(models)}")
    named = [(f"stretch {n}", some) for n, some in enumerate(own, 1) if some]
    rows = [*named, *([("saves in forks", saves)] if saves else []), *([("other agents", others)] if others else [])]
    print("\n All requests")
    table(COLUMNS, [*(figures(name, total(some)) for name, some in rows), figures("together", total(every))])
    print("\n Per request")
    table(COLUMNS, [figures(name, total(some), True) for name, some in rows])
    talk = [r for some in own for r in some]
    print(f"\n Share of the price, without the forks and other agents: {shares(talk)}")
    print(f" Fallen out of the cache within a stretch, for example in a pause: {sum(map(lost_from_cache, own)):,} tokens")
    done = list(trims(conversation, within))
    if done:
        print("\n Each trim by itself")
        rows = []
        for number, stretch, saves_of, after in done:
            fork = total([request for save in saves_of for request in save])
            again = None if after is None else after.tokens["write_5m"] + after.tokens["write_1h"] + after.tokens["input"]
            cost = None if after is None else sum(p for p in map(after.price_of, ("write_5m", "write_1h", "input")) if p is not None) \
                if after.price is not None else None
            whole = None if cost is None or fork["price"] is None else cost + fork["price"]
            rows.append([f"{number}, {stretch.trim_time[:16]}", stretch.trimmed_at or 0, "-" if after is None else after.size,
                         "-" if after is None else after.tokens["read"], "-" if again is None else again, "-" if after is None else money(cost),
                         f"{fork['requests']} in {len(saves_of)}", money(fork["price"]), "-" if after is None else money(whole)])
        table(["trim", "size before", "size after", "read after", "written after", "price", "requests in saves", "price", "together"], rows)
    return every


def what_if(conversation, pairs, window=1_000_000, reserve=20_000):
    """What a request costs with other limits, by calculation, from what this conversation measured."""
    talk = [r for stretch in conversation.stretches for r in stretch.requests]
    model = max({r.model for r in talk}, key=[r.model for r in talk].count) if talk else None
    prices = PRICES["models"].get(model)
    # How much a conversation grows with each request, where nothing was trimmed between the two.
    steps = [now.size - before.size for s in conversation.stretches for before, now in zip(s.requests, s.requests[1:])]
    if not steps or prices is None:
        print("\n No calculation: too few requests, or no price for the model.")
        return
    growth, output = sum(steps) / len(steps), sum(r.tokens["output"] for r in talk) / len(talk)
    if growth <= 0:
        print("\n No calculation: this conversation did not grow.")
        return
    after = [s.requests[0] for s in conversation.stretches[1:] if s.requests]
    system = sum(r.tokens["read"] for r in after) / len(after) if after else 0
    steps_of_save = [len(save) for save in conversation.saves]
    save_steps = sum(steps_of_save) / len(steps_of_save) if steps_of_save else 5
    save_output = sum(r.tokens["output"] for save in conversation.saves for r in save) / max(len(steps_of_save), 1)
    print(f"\n What if: {model}; each request adds {growth:,.0f} tokens and writes {output:,.0f}; a save takes {save_steps:.1f} requests; "
          f"{system:,.0f} tokens stay in the cache over a trim")
    # What a pause cost: this part of the conversation was written again at each request, on average.
    sent = sum(r.size for r in talk)
    lost = sum(lost_from_cache(s.requests) for s in conversation.stretches) / sent
    rows, first = [], None
    for trim_at, keep in pairs:
        top, bottom = (window - reserve) * trim_at / 100, window * keep / 100
        count = (top - bottom) / growth
        read = (top + bottom) / 2 * prices["read"] / 1e6
        written = growth * prices["write_1h"] / 1e6
        said = output * prices["output"] / 1e6
        again = max(bottom - system, 0) * (prices["write_1h"] - prices["read"]) / 1e6
        save = (save_steps * top * prices["read"] + save_output * prices["output"]) / 1e6
        pauses = (top + bottom) / 2 * lost * (prices["write_1h"] - prices["read"]) / 1e6
        whole = read + written + said + pauses + (again + save) / count
        first = first or whole
        rows.append([f"{trim_at:g}/{keep:g}", count, money(read, 4), money(written, 4), money(said, 4), money(pauses, 4), money((again + save) / count, 4),
                     money(whole, 4), f"{100 * (whole / first - 1):+.1f}%"])
    table(["trim at/keep", "requests per trim", "from cache", "new, written", "output", "after pauses", "share of the trim", "per request", "against the first"], rows)


def pair(text):
    try:
        trim_at, keep = map(float, text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError("two percentages, such as 60/30") from None
    if not 0 < keep < trim_at <= 100:
        raise argparse.ArgumentTypeError("the first has to be larger than the second")
    return trim_at, keep


def day(text):
    return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session", nargs="?", help="the id of one session, or its beginning")
    parser.add_argument("--from", dest="first", type=day, help="first day, UTC")
    parser.add_argument("--to", dest="last", type=day, help="last day, UTC")
    parser.add_argument("--trimmed", action="store_true", help="only conversations with a trim")
    parser.add_argument("--what-if", nargs="+", type=pair, metavar="TRIM/KEEP", help="with one session: calculate other limits from its measures")
    parser.add_argument("--projects", type=Path, default=Path.home() / ".claude/projects", help="where Claude Code keeps the transcripts")
    options = parser.parse_args(arguments)
    if not options.session and not (options.first or options.last):
        parser.error("name a session or a period")
    found = sorted(options.projects.glob(f"*/{options.session or ''}*.jsonl"))
    if options.session and len(found) != 1:
        parser.error(f"{len(found)} sessions begin with that id")
    if options.what_if and not options.session:
        parser.error("--what-if needs one session")

    def within(at):
        return (not options.first or at[:10] >= options.first) and (not options.last or at[:10] <= options.last)

    since = datetime.strptime(options.first, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() if options.first else 0
    print(f"Prices of {PRICES['read_on']}, {PRICES['source']}")
    seen, every, count = set(), [], 0
    # Oldest first: a conversation that was copied from another repeats its ids.
    for path in sorted((p for p in found if p.stat().st_mtime >= since), key=lambda p: (p.stat().st_ctime, p.name)):
        conversation = read_conversation(path, seen)
        if options.trimmed and len(conversation.stretches) < 2:
            continue
        counted = report(conversation, within)
        count += bool(counted)
        every += counted
        if options.what_if:
            what_if(conversation, options.what_if)
    if count != 1:
        print(f"\n{count} sessions together")
        table(COLUMNS, [figures("", total(every))])
    unknown = sorted({r.model for r in every if r.model not in PRICES["models"]})
    if unknown:
        print(f"\nWithout a price: {', '.join(unknown)}")
    if any(not r.is_standard for r in every):
        print("\nRequests at another speed have no price, because the page names none for their cache.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
