"""复核同片回放和窗口实测。仅使用标准库，按全部 20 局计分。"""

import argparse
import csv
import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
IDS = tuple(f"F{i}" for i in range(11, 31))
GROUPS = ("Jev", "Astra", "Agent", "Program")
CODES = dict(zip(GROUPS, ("C", "A", "B", "B0"), strict=True))
ARCHIVES = {
    "现场证据.zip": "6abb11319a7157a4548ca6dd342e210c9e4fa4edc8706719845ba3aad34e6495",
    "上版复算包.zip": "ed1817a4df7696c2e9188df80186b3897c8a16670ff479732eda8fd3318b9762",
}


def require(test, message):
    if not test:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def clock(wall):
    return datetime.fromtimestamp(wall, timezone(timedelta(hours=8))).isoformat(timespec="microseconds")


def rank(text, actual):
    nums = [int(n) for n in text.split()]
    require(
        not nums or len(set(nums)) == len(nums) == 5 and all(0 <= n <= 36 for n in nums),
        f"无效排序 {text}",
    )
    return nums.index(actual) + 1 if actual in nums else 6


def paired(a, b):
    wins = sum(x <= 5 < y for x, y in zip(a, b, strict=True))
    losses = sum(y <= 5 < x for x, y in zip(a, b, strict=True))
    n = wins + losses
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n)
    return wins, losses, p


def score(replay, live):
    require(
        [(r["round"], r["group"]) for r in replay] == [(k, g) for k in IDS for g in GROUPS],
        "历史分组、顺序或局号不完整",
    )
    require([r["round"] for r in live] == list(IDS), "窗口局号不完整")
    values = {g: [] for g in (*GROUPS, "Window")}
    valid = dict.fromkeys(values, 0)
    same = 0
    last_board = ""
    for j, k in enumerate(IDS):
        block = replay[j * 4 : j * 4 + 4]
        w = live[j]
        actual = int(w["actual"])
        require(
            0 <= actual <= 36 and all(int(r["actual"]) == actual for r in block),
            f"{k} 落点不一致",
        )
        require(
            len({(r["outer_s"], r["inner_s"], r["board_s"]) for r in block}) == 1,
            f"{k} 时钟不一致",
        )
        for r in block:
            g = r["group"]
            ready = float(r["available_s"])
            outer = float(r["outer_s"])
            require(
                0 < float(r["last_s"]) <= ready and outer < float(r["inner_s"]) < float(r["board_s"]),
                f"{k} {g} 时间异常",
            )
            n = rank(r["top5"], actual)
            ok = bool(r["top5"]) and ready < outer
            valid[g] += ok
            values[g].append(n if ok else 6)
        require(
            w["top5"] and last_board < w["locked_at"] < w["outer_witness_at"] < w["board_at"],
            f"{k} 窗口顺序异常",
        )
        last_board = w["board_at"]
        values["Window"].append(rank(w["top5"], actual))
        valid["Window"] += 1
        same += w["top5"] == block[0]["top5"]
    print("组别  有效锁定  主号  前三  前五  前五命中局")
    for g, vec in values.items():
        print(
            g,
            valid[g],
            *[sum(n <= i for n in vec) for i in (1, 3, 5)],
            *[k for k, n in zip(IDS, vec, strict=True) if n <= 5],
        )
    print("同段重新采集后前五排序相同的局数", same)
    for g in GROUPS[1:]:
        print(
            "Jev 对",
            g,
            "独中局数、对方独中局数和双侧精确 p 值",
            *paired(values["Jev"], values[g]),
        )
    return values, valid, same


def archive_rows(directory):
    for name, h in ARCHIVES.items():
        require(file_hash(directory / name) == h, f"{name} 校验值不符")
    replay, live = [], []
    with (
        ZipFile(directory / "现场证据.zip") as z,
        ZipFile(directory / "上版复算包.zip") as old,
    ):
        review = json.loads(z.read("phase30/review.json"))
        labels = json.loads(z.read("custody25/evidence/double.json"))
        observed = json.loads(z.read("phase30/board-read.json"))
        times = json.loads(z.read("custody25/evidence/index.json"))
        locks = {}
        prev = None
        for raw in z.read("phase30/screen/monitor.jsonl").splitlines(keepends=True):
            e = json.loads(raw)
            require(prev == e["prev"], "服务记录链断开")
            prev = sha(raw)
            if e["type"] == "lock":
                i = e["lock"]["spin"]
                require(i not in locks, "出现重复锁定")
                locks[i] = (e, prev)
        require(list(locks) == list(range(1, 21)), "窗口缺少锁定或顺序不一致")
        for i, k in enumerate(IDS, 1):
            n = observed[k]
            t = times[k]
            frames = t["frames"]
            require(n == labels[k]["latest"] == labels[k]["later"], f"{k} 读数不一致")
            for f in ("lastOuter", "firstInner", "board", "pocket", "later"):
                require(
                    sha(z.read(f"history/{k}/{f}.jpg")) == frames[f]["sha256"],
                    f"{k} 原帧不匹配",
                )
            for g, code in CODES.items():
                raw = z.read(f"phase28/{code}/{k}.json")
                x = json.loads(raw)
                require(
                    x["id"] == k and x["group"] == code and not x["error"],
                    f"{k} {g} 原提交异常",
                )
                if code == "C":
                    require(raw == old.read(f"sealed/{k}.json"), f"{k} 两包提交不同")
                ready = x.get("startup", 0)
                events = x["events"] if code in ("A", "B") else x["trace"]
                for event in events:
                    when, cost = event[:2]
                    require(cost >= 0, "耗时不能为负")
                    ready = max(ready, when) + cost
                require(abs(ready - x["ready"]) < 1e-8, f"{k} {g} 时间重算不符")
                replay.append(
                    [
                        k,
                        g,
                        n,
                        " ".join(map(str, x["top5"])),
                        *[
                            f"{v:.9f}"
                            for v in (
                                t["anchor"] + x["last"],
                                t["anchor"] + ready,
                                frames["lastOuter"]["time"],
                                frames["firstInner"]["time"],
                                frames["board"]["time"],
                            )
                        ],
                        sha(raw),
                    ]
                )
            e, h = locks[i]
            r = review[k]
            lock = json.loads(z.read(f"phase30/screen/lock-01-{i:03}.json"))
            require(
                lock["chain"] == h and lock["record"] == e["lock"] and not r["otherLocks"],
                f"{k} 锁定不匹配",
            )
            require(e["wall"] <= lock["wall"] < r["witness"]["wall"], f"{k} 保存过晚")
            for u in (r["witness"], r["board"], r["card"]):
                file = f"phase30/screen/trial01/source/{u['seq']:06}.jpg"
                require(sha(z.read(file)) == u["sha"], f"{k} 窗口图片不符")
            live.append(
                [
                    k,
                    n,
                    " ".join(p["outcome_id"] for p in e["lock"]["top5"]),
                    clock(e["wall"]),
                    clock(r["witness"]["wall"]),
                    clock(r["board"]["wall"]),
                    e["seq"],
                    r["witness"]["seq"],
                    r["card"]["seq"],
                    h,
                ]
            )
    return replay, live


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, help="同时包含现场证据和上版复算包的目录")
    args = parser.parse_args()
    for line in (HERE / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        require(file_hash(HERE / name) == expected, f"{name} 已变化")
    data = []
    for name in ("replay.csv", "window.csv"):
        with (HERE / name).open(encoding="utf-8", newline="") as file:
            data.append(list(csv.DictReader(file)))
    score(*data)
    if args.archives:
        for observed, original in zip(data, archive_rows(args.archives), strict=True):
            require(
                [list(x.values()) for x in observed] == [list(map(str, x)) for x in original],
                "归档与表格不符",
            )
        print("两份归档的 80 条回放记录和 20 条窗口记录均与表格相符。")


if __name__ == "__main__":
    main()
