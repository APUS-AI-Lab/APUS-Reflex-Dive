"""中文车票回读。车次按位读，时间和金额分开读，合成在本机完成。"""

import base64
import hashlib
import json
import os
import platform
import re
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
from pypinyin import Style, lazy_pinyin

DIGITS = "零一二三四五六七八九"
RATE = 24000


def digits(s):
    return "".join(DIGITS[int(c)] for c in s)


def number(s):
    n = int(s)
    if not n:
        return "零"
    if n >= 100000000:
        return digits(s)
    if n >= 10000:
        q, r = divmod(n, 10000)
        return number(str(q)) + "万" + (("零" if r < 1000 else "") + number(str(r)) if r else "")
    out = ""
    for i, c in enumerate(str(n)):
        if c == "0":
            if not out.endswith("零"):
                out += "零"
        else:
            out += DIGITS[int(c)] + ("", "十", "百", "千")[len(str(n)) - 1 - i]
    out = out.rstrip("零")
    return out[1:] if out.startswith("一十") else out


def cash(m):
    whole, _, frac = m[1].partition(".")
    a, b = frac.ljust(2, "0")
    price = number(whole) + "块"
    if b != "0":
        return price + digits(a) + ("毛" if a != "0" else "") + digits(b) + "分"
    return price + (digits(a) if a != "0" else "")


def spoken(text):
    text = re.sub(r"([A-Z])(\d{1,6})(?!\d)", lambda m: m[1] + digits(m[2]), text)
    text = re.sub(r"(\d{4})(?=年)", lambda m: digits(m[1]), text)
    text = re.sub(r"(\d{1,2}):(\d\d)", r"\1点\2分", text)
    text = re.sub(r"点0([1-9])分", lambda m: "点零" + digits(m[1]) + "分", text)
    text = re.sub(r"点00分", "点整", text)
    text = re.sub(r"(\d+(?:\.\d{1,2})?)(?:元|块)", cash, text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: number(m[1]) + "点" + digits(m[2]), text)
    text = re.sub(r"(?<=\d)至", "到", text)
    return re.sub(r"\d+", lambda m: number(m[0]), text)


# Kokoro 中文 1.1 对声母、韵母和声调分别编码。
INITIAL = dict(
    zip(
        "b p m f d t n l g k h j q x zh ch sh r z c s".split(),
        "ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙ",
        strict=True,
    )
)
FINAL = dict(
    zip(
        "a o e ie ai ei ao ou an en ang eng er i u v ve ia ian iang iao in ing iong iou ong ua uai uan uang uei uen ueng uo van vn".split(),
        "ㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦㄧㄨㄩ月压言阳要阴应用又中穵外万王为文瓮我元云",
        strict=True,
    )
)
LETTER = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        (
            "ˈeɪ",
            "bˈi",
            "sˈi",
            "dˈi",
            "ˈi",
            "ˈɛf",
            "ʤˈi",
            "ˈeɪʧ",
            "ˈaɪ",
            "ʤˈeɪ",
            "kˈeɪ",
            "ˈɛl",
            "ˈɛm",
            "ˈɛn",
            "ˈoʊ",
            "pˈi",
            "kjˈu",
            "ˈɑɹ",
            "ˈɛs",
            "tˈi",
            "jˈu",
            "vˈi",
            "dˈʌbəljˌu",
            "ˈɛks",
            "wˈaɪ",
            "zˈi",
        ),
        strict=True,
    )
)
PUNCT = str.maketrans("，。！？、；：", ",.!?,;:")
WORDS = re.compile(r"[\u4e00-\u9fff]+|[A-Z]|[,;:.!?…]")
BREAKS = re.compile(
    r"二等座|一等座|特等座|商务座|硬座|软座|[零一二两三四五六七八九十百千万]+[块点分年月日趟张次]|[零一二三四五六七八九]+|出发|改成|你看|你想|你从|我们|我来|怎么|时候|第一趟|第二趟|第三趟|方便|合适|早上|上午|晚上|下午|今天|明天|后天|这个|哪个|哪里|还有|一下|那就|刚才|现在|官网|核对|下单|能选|这趟|那趟|可以|查到|的话|都是|[哪这那几一]个|[哪这那几一]趟|或者|还是|大概|[吗呢啊吧呀的了]|."
)


def chinese(phrase):
    initials = lazy_pinyin(phrase, style=Style.INITIALS)
    finals = lazy_pinyin(phrase, style=Style.FINALS_TONE3, neutral_tone_with_five=True)
    if len(initials) != len(phrase) or len(finals) != len(phrase):
        raise ValueError("读音不确定")
    syllables = []
    for i, (c, start, finish) in enumerate(zip(phrase, initials, finals, strict=True)):
        rhyme, tone = finish[:-1], finish[-1:]
        if c == "嗯":
            start, rhyme, tone = "", "en", "2"
        elif c in "吧吗呢呀啦啊嘛的了":
            tone = "5"
        elif c == "个" and i and phrase[i - 1] in "这那哪几一两":
            tone = "5"
        elif c == "不" and i + 1 < len(phrase) and finals[i + 1].endswith("4"):
            tone = "2"
        elif c == "一" and i + 1 < len(phrase) and (not i or phrase[i - 1] not in "第" + DIGITS + "十百千"):
            if phrase[i + 1] not in DIGITS + "十百千":
                tone = "2" if finals[i + 1].endswith("4") else "4"
        if tone == "3" and syllables and syllables[-1].endswith("3"):
            syllables[-1] = syllables[-1][:-1] + "2"
        end = FINAL[rhyme]
        if rhyme == "i" and start in ("z", "c", "s"):
            end = "ㄭ"
        if rhyme == "i" and start in ("zh", "ch", "sh", "r"):
            end = "十"
        syllables.append((INITIAL[start] if start else "") + end + tone)
    words = []
    for m in BREAKS.finditer(phrase):
        piece = "".join(syllables[m.start() : m.end()])
        if words and len(m[0]) == 1 and (m[0] in "嘛的吧吗呀呢了啊" or len(words[-1]) <= 3):
            words[-1] += piece
        else:
            words.append(piece)
    return "/".join(words)


def phonemes(text):
    result = ""
    for part in WORDS.findall(spoken(text).translate(PUNCT)):
        if part in LETTER:
            result += " " + LETTER[part] + " "
        elif part in ",.?!;:…":
            result += part + " "
        else:
            result += chinese(part)
    return result.strip()


def normalize(samples):
    # 清除两端过长的空白，保留辅音起音和韵尾。只调句子整体增益。
    x = np.ravel(samples).astype(np.float32)
    if not np.isfinite(x).all():
        raise ValueError("语音采样异常")
    peaks = np.flatnonzero(abs(x) > 0.008)
    if not len(peaks):
        raise ValueError("语音为空")
    x = x[max(0, peaks[0] - 1440) : peaks[-1] + 2400].copy()
    x -= x.mean()
    rms = float(np.sqrt(np.mean(x * x)))
    x *= min(0.115 / max(rms, 1e-6), 0.89 / max(abs(x)))
    n = min(160, len(x) // 2)
    x[:n] *= np.linspace(0, 1, n)
    x[-n:] *= np.linspace(1, 0, n)
    return x


class Reader:
    def __init__(self, root, voice):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(
            str(root / "onnx/model.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        self.vocab = json.loads((root / "tokenizer.json").read_text())["model"]["vocab"]
        self.root = root
        self.voice = voice

    def render(self, text, voice=None, speed=1.0):
        phones = phonemes(text)
        ids = [self.vocab[p] for p in phones]
        if not 1 <= len(ids) <= 500:
            raise ValueError("单次回读长度超出范围")
        bank = np.fromfile(self.root / "voices" / ((voice or self.voice) + ".bin"), dtype="<f4").reshape(
            -1, 256
        )
        style = bank[len(ids) : len(ids) + 1]
        args = {
            "input_ids": np.array([[0, *ids, 0]], dtype=np.int64),
            "style": style,
            "speed": np.array([speed], dtype=np.float32),
        }
        return normalize(self.net.run(None, args)[0])


class MetalReader:
    """Apple 芯片使用同一版 Kokoro 和同一份音色，直接接收现有的普通话音素。"""

    def __init__(self, root, voice):
        import mlx.core as mx
        from mlx_audio.tts.models.kokoro import Model, ModelConfig

        # 长短不同的句子会产生不同大小的临时数组。给识别器和浏览器留出内存。
        mx.set_cache_limit(128 * 1024**2)
        config = ModelConfig.from_dict(json.loads((root / "mlx/config.json").read_text()))
        self.model = Model(config)
        self.model.load_weights(str(root / "mlx/model.safetensors"), strict=True)
        self.model.eval()
        mx.eval(self.model.parameters())
        self.voice = voice
        self.bank = np.fromfile(root / "voices" / (voice + ".bin"), dtype="<f4").reshape(-1, 256)

    def render(self, text, speed):
        import mlx.core as mx

        phones = phonemes(text)
        if not 1 <= len(phones) <= 500 or set(phones).difference(self.model.vocab):
            raise ValueError("这句话包含不支持的音素或长度超限")
        style = mx.array(self.bank[len(phones) : len(phones) + 1])
        samples = normalize(np.asarray(self.model(phones, style, speed=speed)))
        if mx.get_cache_memory() > 128 * 1024**2:
            mx.clear_cache()
        return samples


METAL_URL = "https://huggingface.co/FluidInference/kokoro-82m-v1.1-zh-mlx/resolve/c9344dc63609cac20ee9e195d44a101eaff255be/"
METAL_FILES = {
    "mlx/config.json": "c316ba57a697282dd549021b1f5c523b9410d8d0190bfa62a00da4cfdba55520",
    "mlx/model.safetensors": "df2d523f2479c6864c7c2f079e2f4b2a50a8b6b5b45b444f85c09391e509d8a4",
}

# 已校验的语音资源
MODEL_URL = "https://huggingface.co/onnx-community/Kokoro-82M-v1.1-zh-ONNX/resolve/6cc0f0d2ebe369a68b0df87c2b65c1af8c0ac3e3/"
VOICE = "zf_003"
FILES = {
    "onnx/model.onnx": "94b973941b1852754f979be5d5e20be666d5c81d9bb886b88ae1dc85c9b895ca",
    "tokenizer.json": "5715a60b09d5e4b9074435d68c6ccd5675b9d48b220e109fdea3cda681e23d15",
    "voices/zf_003.bin": "a70654663d013a700f8afe42d57d1ce03ff49af8bdedbbb56c7e3da6e820b788",
}


def model_root():
    return Path(os.environ["REFLEXDIVE_MODELS_DIR"]) / "kokoro-zh-1.1"


def verified(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def install(root, metal=False):
    import subprocess
    from tempfile import TemporaryDirectory

    for name, expected in (METAL_FILES if metal else FILES).items():
        path = root / name
        if verified(path, expected):
            continue
        if path.exists():
            raise RuntimeError("语音文件校验失败，保留原文件。")
        path.parent.mkdir(exist_ok=True, parents=True)
        print("正在下载普通话语音资源", name, flush=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            dest = Path(tmp) / path.name
            subprocess.run(
                [
                    "/usr/bin/curl",
                    "-q",
                    "--proto",
                    "=https",
                    "--fail",
                    "--location",
                    "--retry",
                    "1",
                    "--connect-timeout",
                    "12",
                    "--max-time",
                    "1800",
                    "--progress-bar",
                    METAL_URL + name.removeprefix("mlx/") if metal else MODEL_URL + name,
                    "-o",
                    str(dest),
                ],
                check=True,
            )
            if not verified(dest, expected):
                raise RuntimeError("语音资源校验失败。")
            dest.replace(path)


class Narrator:
    """仅合成当前界面的回复，不把票务或语音数据发给外部服务。"""

    def __init__(self):
        self.lock = Lock()
        self.reader = None
        # 只在本次会话内复用整句。金额、时刻或车次不同就重新合成。
        self.cached = lru_cache(maxsize=32)(self._synthesize)

        self.ready = (
            "REFLEXDIVE_MODELS_DIR" in os.environ
            and os.environ.get("RAIL_SYSTEM_VOICE") != "1"
            and all((model_root() / name).is_file() for name in FILES)
        )

    def load(self):
        if not self.ready:
            raise RuntimeError("自然语音未安装")
        if self.reader is None:
            root = model_root()
            if not all(verified(root / name, digest) for name, digest in FILES.items()):
                self.ready = False
                raise RuntimeError("自然语音文件校验失败")
            if all(verified(root / name, digest) for name, digest in METAL_FILES.items()):
                try:
                    self.reader = MetalReader(root, VOICE)
                except Exception as exc:
                    print("图形加速不可用，改用本机处理器合成。", type(exc).__name__)
            if self.reader is None:
                self.reader = Reader(root, VOICE)
        return self.reader

    def _synthesize(self, text):
        with self.lock:
            reader = self.load()
            try:
                x = reader.render(text, speed=pace(text))
            except Exception:
                if not isinstance(reader, MetalReader):
                    raise
                self.reader = Reader(model_root(), VOICE)
                x = self.reader.render(text, speed=pace(text))
            return base64.b64encode((x * 32767).astype("<i2").tobytes()).decode("ascii")

    def read(self, text):
        return {"pcm": self.cached(text), "rate": RATE, "voice": VOICE}


def phrases(text):
    """按完整语句分段，保留同一班次的时间和金额。"""
    result = []
    for piece in re.findall(r"[^。！？]*[。！？]|[^。！？]+$", text):
        if result and len(result[-1]) < 6:
            result[-1] += piece
        else:
            result.append(piece)
    return result or [text]


def pace(text):
    if re.search(r"\d点|\d元|[A-Z]\d", text):
        return 1.04 if re.search(r"[A-Z]\d", text) else 1.075
    if text.endswith("？"):
        return 1.015
    return 1.02


if __name__ == "__main__":
    install(model_root())
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        try:
            install(model_root(), metal=True)
        except Exception as exc:
            print("图形加速资源未就绪，使用本机处理器合成。", type(exc).__name__)
