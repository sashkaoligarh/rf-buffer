"""The supported, verified abilities and editable request presets."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Buff:
    id: str
    native_id: int
    name: str
    group: str
    code: int
    kind: int
    keywords: tuple[str, ...]


BUFFS = (
    Buff("speed", 1, "Ускорение", "Тьма · эксперт", 0xF0000005, 1,
         ("вв", "ускорение", "ускор", "скорость", "вело", "velocity", "velo", "speed",
          "acceleration", "haste", "dd", "мудщ")),
    Buff("force_source", 8, "Источник Силы", "Тьма · ученик", 0xF0000002, 1,
         ("источник силы", "источниксилы", "источник", "исток", "tempo", "темпо",
          "force source", "forcesource")),
    Buff("power", 3, "Мощь", "Тьма · эксперт", 0xF0000003, 1,
         ("мощь", "мощ", "сила", "power", "might", "strength")),
    Buff("vision", 4, "Обозрение", "Тьма · эксперт", 0xF0000004, 1,
         ("обозрение", "обозр", "обзор", "wide vision", "vision", "wide", "sight")),
    Buff("accuracy", 5, "Точность", "Тьма · элита", 0xF0000006, 1,
         ("точность", "точн", "меткость", "accuracy", "precision")),
    Buff("efficiency", 6, "Практичность", "Тьма · элита", 0xF0000008, 1,
         ("практичность", "практ", "экономия", "efficiency", "practicality", "economy")),
    Buff("dark_shield", 7, "Темный Щит", "Профессия", 0x228, 2,
         ("тёмный щит", "темный щит", "тёмныйщит", "темныйщит", "тщ",
          "dark shield", "darkshield", "darkness shield", "ds")),
)
BY_ID = {buff.id: buff for buff in BUFFS}
BY_CODE = {(buff.code, buff.kind): buff for buff in BUFFS}
ALL_KEYWORDS = ("баф", "бафф", "buff", "all", "все", "всё", "фул", "фулл", "full")


@dataclass(frozen=True)
class BuffRule:
    id: str
    enabled: bool = True
    keywords: tuple[str, ...] | None = None

    def __post_init__(self):
        if self.id not in BY_ID or type(self.enabled) is not bool:
            raise ValueError("Неизвестный бафф или некорректный переключатель")
        words = BY_ID[self.id].keywords if self.keywords is None else self.keywords
        if (not words or isinstance(words, str)
                or any(not isinstance(w, str) or not w.strip() or len(w) > 80 for w in words)):
            raise ValueError("Для каждого баффа нужны непустые слова-просьбы")
        object.__setattr__(self, "keywords", tuple(dict.fromkeys(w.strip() for w in words)))


def preset_rules():
    return tuple(BuffRule(buff.id) for buff in BUFFS)


def matched_buffs(body, rules):
    """Prefer a complete name over another buff's substring inside that name.

    A separate occurrence still counts: 'источник и точн' requests both.
    Disabled rules participate so 'источник' cannot fall through to Accuracy.
    Equal matches deliberately remain ambiguous for user-defined shared words.
    """
    folded = body.casefold()
    spans = set()
    for rule in rules:
        for word in rule.keywords:
            word = word.casefold()
            start = folded.find(word)
            while start >= 0:
                spans.add((start, start + len(word), rule.id))
                start = folded.find(word, start + 1)
    return {buff_id for start, end, buff_id in spans
            if not any(other_id != buff_id and left <= start and end <= right
                       and right - left > end - start for left, right, other_id in spans)}


def whole_phrase(body, phrase):
    return re.search(r"(?<!\w)" + re.escape(phrase.casefold()) + r"(?!\w)", body.casefold()) is not None


def request_key(author, buff_id="speed"):
    # Retain the legacy Speed key for existing callers and settings tools.
    return author.casefold() if buff_id == "speed" else author.casefold() + "\0" + buff_id
