"""Sing-along spelling: Korean and Japanese lyrics written with our letters.

Korean is exact arithmetic on the letters. Japanese kana is too, but kanji need a dictionary to know how
they're read. The reader (SudachiPy, open source) comes with Pulsar; its dictionary is a 40 MB download that
takes 110 MB once unpacked, so it's only fetched when you ask for it. After that it all happens on this PC.
"""
from __future__ import annotations

import logging
import re
import shutil
import threading
from pathlib import Path

import httpx

log = logging.getLogger("pulsar.spelling")

HANGUL = re.compile(r"[\uac00-\ud7a3]")
KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
KANJI = re.compile(r"[\u4e00-\u9fff\u3005]")
SIZE = "about 40 MB, 110 MB on the disk"

# ---- Korean (the Revised Romanization, with the sound changes between syllables that matter most) ----
_FIRST = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_VOWEL = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
# the last letter: (how it sounds alone, what stays, what moves over to a vowel after it)
_LAST = [("", "", ""), ("k", "", "g"), ("k", "", "kk"), ("k", "k", "s"), ("n", "", "n"), ("n", "n", "j"), ("n", "", "n"), ("t", "", "d"), ("l", "", "r"),
         ("k", "l", "g"), ("m", "l", "m"), ("l", "l", "b"), ("l", "l", "s"), ("l", "l", "t"), ("p", "l", "p"), ("l", "", "r"), ("m", "", "m"),
         ("p", "", "b"), ("p", "p", "s"), ("t", "", "s"), ("t", "", "ss"), ("ng", "ng", ""), ("t", "", "j"), ("t", "", "ch"), ("k", "", "k"),
         ("t", "", "t"), ("p", "", "p"), ("", "", "")]
_NOSE = {"k": "ng", "t": "n", "p": "m"}


def korean(text: str) -> str:
    out: list[str] = []
    codes = [ord(ch) - 0xAC00 if HANGUL.match(ch) else None for ch in text]
    carry = None  # what the syllable before left for this one to start with
    for i, code in enumerate(codes):
        if code is None:
            out.append(text[i])
            carry = None
            continue
        first, vowel, last = code // 588, code % 588 // 28, code % 28
        start = _FIRST[first] if carry is None else carry
        carry = None
        nxt = codes[i + 1] if i + 1 < len(codes) else None
        end, stays, moves = _LAST[last]
        if last and nxt is not None:
            n = nxt // 588
            if n == 11 and last != 21:            # a vowel comes next: the sound moves over
                end, carry = stays, moves
                if last in (7, 25) and nxt % 588 // 28 == 20:
                    carry = "j" if last == 7 else "ch"   # 같이 is gachi
            elif n == 18 and last in (1, 7, 17, 22):      # with ㅎ after it: 축하 is chuka
                end, carry = "", {1: "k", 7: "t", 17: "p", 22: "ch"}[last]
            elif last in (6, 15, 27) and n in (0, 3, 12):  # ㅎ first: 좋다 is jota
                end, carry = {6: "n", 15: "l", 27: ""}[last], {0: "k", 3: "t", 12: "ch"}[n]
            elif n in (2, 6) and end in _NOSE:            # 합니다 is hamnida
                end = _NOSE[end]
            elif n == 5:
                if end in ("l", "n"):
                    end, carry = "l", "l"                 # 신라 is silla
                elif end in ("m", "ng"):
                    carry = "n"
            elif n == 2 and end == "l":
                carry = "l"
        out.append(start + _VOWEL[vowel] + end)
    return "".join(out)


# ---- Japanese ----
_ROWS = {"ア": "a i u e o", "カ": "ka ki ku ke ko", "サ": "sa shi su se so", "タ": "ta chi tsu te to", "ナ": "na ni nu ne no",
         "ハ": "ha hi fu he ho", "マ": "ma mi mu me mo", "ラ": "ra ri ru re ro", "ガ": "ga gi gu ge go", "ザ": "za ji zu ze zo",
         "ダ": "da ji zu de do", "バ": "ba bi bu be bo", "パ": "pa pi pu pe po"}
_LINES = {"ア": "アイウエオ", "カ": "カキクケコ", "サ": "サシスセソ", "タ": "タチツテト", "ナ": "ナニヌネノ", "ハ": "ハヒフヘホ", "マ": "マミムメモ",
          "ラ": "ラリルレロ", "ガ": "ガギグゲゴ", "ザ": "ザジズゼゾ", "ダ": "ダヂヅデド", "バ": "バビブベボ", "パ": "パピプペポ"}
_ONE = {k: r for row, ks in _LINES.items() for k, r in zip(ks, _ROWS[row].split())}
_ONE |= dict(zip("ヤユヨワヲンヴヰヱ", ["ya", "yu", "yo", "wa", "o", "n", "vu", "i", "e"])) | dict(zip("ァィゥェォャュョヮ", ["a", "i", "u", "e", "o", "ya", "yu", "yo", "wa"]))
_TWO = {k + y: r[:-1] + ("" if r[:-1] in ("sh", "ch", "j") else "y") + v for k, r in _ONE.items() if r.endswith("i") and len(r) > 1 for y, v in zip("ャュョ", "auo")}
_TWO |= {"シェ": "she", "ジェ": "je", "チェ": "che", "ティ": "ti", "ディ": "di", "トゥ": "tu", "ドゥ": "du", "デュ": "dyu", "テュ": "tyu", "イェ": "ye",
         "ファ": "fa", "フィ": "fi", "フェ": "fe", "フォ": "fo", "フュ": "fyu", "ウィ": "wi", "ウェ": "we", "ウォ": "wo", "ヴァ": "va", "ヴィ": "vi", "ヴェ": "ve",
         "ヴォ": "vo", "ツァ": "tsa", "ツェ": "tse", "ツォ": "tso", "クァ": "kwa"}
_MARKS = {"、": ", ", "。": ". ", "「": '"', "」": '"', "『": '"', "』": '"', "！": "!", "？": "?", "・": " ", "　": " ", "〜": "~", "～": "~", "（": "(", "）": ")", "…": "..."}


def kana(text: str) -> str:
    """Kana with our letters (Hepburn, the usual one). Anything else stays."""
    k = "".join(chr(ord(ch) + 96) if "\u3041" <= ch <= "\u3096" else ch for ch in text)
    out, i, double = "", 0, False
    while i < len(k):
        two, one = _TWO.get(k[i:i + 2]), _ONE.get(k[i])
        if k[i] == "ッ":
            double, i = True, i + 1
            continue
        if k[i] == "ー":
            if out and out[-1] in "aeiou":
                out += out[-1]
            i += 1
            continue
        got = two or one
        if got:
            if double and got[0] not in "aeioun":
                got = ("t" if got.startswith("ch") else got[0]) + got
            if one == "n" and i + 1 < len(k) and (_ONE.get(k[i + 1]) or "x")[0] in "aeiouy":
                got = "n'"
            out += got
        else:
            out += _MARKS.get(k[i], k[i])
        double, i = False, i + (2 if two else 1)
    return out


def japanese(text: str, tokens) -> str:
    """tokens: [(as written, how it's read in katakana, what kind of word)] from the dictionary."""
    words: list[str] = []
    glue = False
    for surface, reading, kind in tokens:
        if not (KANA.search(surface) or KANJI.search(surface)):
            piece, reading = "".join(_MARKS.get(ch, ch) for ch in surface), None
        elif kind == "助詞" and surface in ("は", "へ"):
            piece = "ワ" if surface == "は" else "エ"
        else:
            piece = surface if not KANJI.search(surface) else reading
        stick = glue or (words and (kind in ("助動詞", "接尾辞") or (kind == "助詞" and surface in ("て", "ちゃ", "ば", "たり"))) and reading is not None)
        if reading is None and not piece.strip(" ,.!?\"~()"):
            words.append(piece)
            glue = piece.endswith('"')
            continue
        if stick and words:
            words[-1] += piece
        else:
            words.append(piece)
        glue = piece.endswith(("ッ", "っ"))
    s = " ".join(kana(w) for w in words)
    return re.sub(r"\s+([,.!?)])", r"\1", re.sub(r"\s+", " ", s)).strip()


def language(lines: list[str]) -> str | None:
    """'korean' or 'japanese' when enough of the song is, else None. Kanji without kana is Chinese."""
    hangul, kanas = (sum(bool(p.search(x)) for x in lines) for p in (HANGUL, KANA))
    if not hangul and not kanas:
        return None
    return "korean" if hangul >= kanas else "japanese"


class Spelling:
    def __init__(self, data_dir: Path):
        self.folder = Path(data_dir) / "helpers"
        self._lock = threading.Lock()
        self._reader = None

    def _dictionary(self) -> Path | None:
        return next(iter(sorted(self.folder.glob("japanese-*/system_small.dic"), reverse=True)), None) if self.folder.is_dir() else None

    @property
    def has_dictionary(self) -> bool:
        return self._dictionary() is not None

    def _tokens(self, text: str) -> list[tuple[str, str, str]]:
        with self._lock:
            if not self._reader:
                from sudachipy import Dictionary
                self._reader = Dictionary(dict=str(self._dictionary())).create()
            return [(m.surface(), m.reading_form(), m.part_of_speech()[0]) for m in self._reader.tokenize(text)]

    def lines(self, lines: list[str]) -> dict:
        """Each line spelled out ('' when it's in our letters already), and what's missing if it can't be."""
        lang = language(lines)
        if not lang:
            return {"language": None, "lines": [], "needs": None}
        if lang == "korean":
            return {"language": lang, "lines": [korean(x) if HANGUL.search(x) else "" for x in lines], "needs": None}
        if any(KANJI.search(x) for x in lines) and not self.has_dictionary:
            return {"language": lang, "lines": [], "needs": SIZE}
        out = []
        for x in lines:
            if KANJI.search(x) or (KANA.search(x) and self.has_dictionary):
                out.append(japanese(x, self._tokens(x)))
            else:
                out.append(kana(x) if KANA.search(x) else "")
        return {"language": lang, "lines": out, "needs": None}

    def download(self, client: httpx.Client | None = None) -> None:
        """Gets the Japanese dictionary from PyPI, and keeps only the dictionary itself."""
        from .helpers import _unpack, _wheel
        if self.has_dictionary:
            return
        own = client is None
        client = client or httpx.Client(follow_redirects=True, timeout=120)
        making = self.folder / "making-japanese"
        try:
            version, url, sha, _ = _wheel(client, "sudachidict-small")
            shutil.rmtree(making, ignore_errors=True)
            making.mkdir(parents=True)
            _unpack(client, url, sha, making)
            found = next(making.rglob("system*.dic"), None)
            if not found:
                raise RuntimeError("The dictionary wasn't in that download")
            to = self.folder / f"japanese-{version}"
            to.mkdir(exist_ok=True)
            found.replace(to / "system_small.dic")
            for p in making.rglob("LICENSE*"):
                shutil.copy(p, to / p.name)
        finally:
            shutil.rmtree(making, ignore_errors=True)
            if own:
                client.close()
