"""把官网首页公开的站名目录用于新行程和改口，地名不能只靠字面前缀确定。"""

import re

from pypinyin import lazy_pinyin

from .booking import Directory, ordinal
from .trip import clean


def station_directory(script):
    entries = []
    for chunk in script.split("@")[1:]:
        fields = chunk.split("|")
        if len(fields) < 8 or not fields[1] or not re.fullmatch("[A-Z]{3}", fields[2]):
            return None
        entries.append((fields[1], fields[7], fields[3]))
    if not entries:
        return None
    return Directory(entries)


def match_places(t, old, text, directory):
    s = clean(text)
    t.place_error = ""
    if ordinal(s) is not None and sum(map(bool, (old.day_choices, old.src_options, old.dst_options))) > 1:
        t.day, t.day_choices = old.day, old.day_choices
        t.place_error = "有几组选项，请说站名或具体日期。"

    for key, side in (("src", "出发"), ("dst", "到达")):
        options = getattr(old, key + "_options")
        name = getattr(t, key)
        prev = getattr(old, key)
        fixed = getattr(old, key + "_fixed") and name == prev
        if not name:
            setattr(t, key + "_options", ())
            setattr(t, key + "_fixed", False)
            continue
        if not directory:
            t.place_error = "官网站名目录未加载。请点官网首页重新载入，已填写的行程会保留。"
            continue
        # 明确说出站名，或在当前展示的候选内选择。日期和站点都有选项时不猜序号的指向。
        if options:
            pos = ordinal(s)
            other = old.dst_options if key == "src" else old.src_options
            if pos is not None and not other and not old.day_choices and pos < len(options):
                name = options[pos]
                fixed = True
            else:
                for part in re.split("[，。！,；;]", s):
                    candidate = (
                        re.sub("^(?:就选|就去|那就|就|去|到|从|要|选|我选|我要去|目的地改成)", "", part)
                        .rstrip("吧呀啊呢啦")
                        .removesuffix("出发")
                        .removesuffix("站")
                    )
                    if candidate in options and not (candidate == prev and other and candidate in other):
                        if key == "src" and part.startswith(("去", "到")):
                            continue
                        if key == "dst" and (part.startswith("从") or part.endswith("出发")):
                            continue
                        name = candidate
                        fixed = True
                        break
        if name.endswith(("市", "县")) and name not in directory.names and directory.choices(name[:-1]):
            name = name[:-1]
        if name + "站" in s:
            fixed = True
        choices = directory.choices(name, fixed)
        if not choices:
            sounds = directory.sounds.get("".join(lazy_pinyin(name)), set())
            if len(sounds) == 1:
                name = next(iter(sounds))
                choices = directory.choices(name)
            elif sounds:
                choices = tuple(sorted(sounds))
        if len(choices) == 1:
            name = choices[0]
            fixed = True
        elif not choices:
            fixed = False
            t.place_error += f"官网目录中没有匹配到{side}地“{name}”，请核对地名。"
        setattr(t, key, name)
        setattr(t, key + "_fixed", fixed and len(choices) == 1)
        setattr(t, key + "_options", choices if len(choices) > 1 else ())
    if not old.src and old.dst_options and t.src == t.dst and t.dst_fixed and "从" not in s:
        t.src, t.src_fixed, t.src_options = "", False, ()
    return t
