# File Path: backend/app/core/password_multilingual.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.2
#
# Round 4 of the S1 root-cause fix (M0 audit round 9: Q9-2, R9-1, R9-3). The data and the readings that let the password
# policy see Chinese (and some other non-English) words.
#
# Root cause found in round 9: every word list of the policy was English (zxcvbn's lists, the role and product words),
# so a word in the language of this deployment was estimated as random letters: "Guanliyuan@2026" (管理員, "admin", in
# pinyin), "Ej03xu3m06@2026" (管理員 typed on a Zhuyin keyboard, the usual input method in Taiwan), "Chen-Chihwei-2026!"
# (a Taiwan name and a year) and "Laogong520@1314" (老公 and the "I love you forever" numbers) were all accepted for an
# ADMIN account. Adding the examples one by one would only move the problem to the next word, so this module gives the
# policy the means to read such text as words:
#   1. the Mandarin syllable inventory (Hanyu Pinyin, plus the Wade-Giles, Tongyong and passport spellings that Taiwan
#      names use): a run of letters made only of syllables is priced per syllable, not per letter
#      (app.core.password_composition);
#   2. the Zhuyin keyboard: text typed on a US keyboard while the Zhuyin (Bopomofo) layout was meant is read back as
#      pinyin ("Ej03xu3m06" -> "guanliyuan"), and numbered tones ("guan3li3yuan2") are read as plain pinyin
#      (app.core.password_forms);
#   3. words an attacker knows here, in Chinese characters, pinyin, Zhuyin keystrokes and several other languages and
#      keyboard layouts (role and administration words), the most common Taiwan surnames, and common Chinese password
#      words; keyboard spellings are computed from the words by the functions below, never typed by hand.
#
# Licence and sources: every table here is written for this project from public standards and is part of the
# project (no third-party data): the Hanyu Pinyin syllable table (ISO 7098), the Zhuyin (Bopomofo) symbols and the
# standard Zhuyin keyboard layout of Taiwan, the Wade-Giles and Tongyong Pinyin spellings, the Hangul syllable
# decomposition of the Unicode Standard (chapter 3.12, an algorithm, no data) with the standard Korean 2-set keyboard,
# and the Russian ЙЦУКЕН keyboard. The surname order follows the published surname statistics of Taiwan's Ministry of
# the Interior (approximate; only the order matters). Unit tests check the readings against the keyboard spellings the
# policy already refused by hand in round 2 ("ji32k7au4a83" is 我的密碼, "gfhjkm" is пароль, "qlalfqjsgh" is 비밀번호).

import re
from functools import lru_cache

# ---------------------------------------------------------------------------------------------------------------
# 1. Syllables.
# ---------------------------------------------------------------------------------------------------------------
_HANYU = """
a ai an ang ao
ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu
ca cai can cang cao ce cen ceng cha chai chan chang chao che chen cheng chi chong chou chu chua chuai chuan chuang chui
chun chuo ci cong cou cu cuan cui cun cuo
da dai dan dang dao de dei den deng di dia dian diao die ding diu dong dou du duan dui dun duo
e ei en eng er
fa fan fang fei fen feng fo fou fu
ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo
ha hai han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo
ji jia jian jiang jiao jie jin jing jiong jiu ju juan jue jun
ka kai kan kang kao ke kei ken keng kong kou ku kua kuai kuan kuang kui kun kuo
la lai lan lang lao le lei leng li lia lian liang liao lie lin ling liu lo long lou lu luan lun luo lv lve
ma mai man mang mao me mei men meng mi mian miao mie min ming miu mo mou mu
na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu nuan nuo nv nve
o ou
pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu
qi qia qian qiang qiao qie qin qing qiong qiu qu quan que qun
ran rang rao re ren reng ri rong rou ru rua ruan rui run ruo
sa sai san sang sao se sen seng sha shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui
shun shuo si song sou su suan sui sun suo
ta tai tan tang tao te teng ti tian tiao tie ting tong tou tu tuan tui tun tuo
wa wai wan wang wei wen weng wo wu
xi xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun
ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun
za zai zan zang zao ze zei zen zeng zha zhai zhan zhang zhao zhe zhei zhen zheng zhi zhong zhou zhu zhua zhuai zhuan
zhuang zhui zhun zhuo zi zong zou zu zuan zui zun zuo
"""
# Spellings used for names and places in Taiwan besides Hanyu Pinyin: Wade-Giles without apostrophes and umlauts
# (passports), Tongyong Pinyin, and common passport forms.
_OTHER_ROMANIZATIONS = """
chih chia chiang chiao chieh chien chin ching chiu chiung chuan chueh chun chung cho chou
hsi hsia hsiang hsiao hsieh hsien hsin hsing hsiung hsiu hsu hsuan hsueh hsun
jen jih jo jou jui jung kuei kung lung nung sung tung yung hung
tsai tsan tsang tsao tse tsen tseng tso tsou tsu tsuan tsui tsun tsung tzu tz ssu szu
shih yeh yen yuen yueh yun erh
tien tieh tiu lien lieh mien mieh nien nieh pien pieh
ko ho to no so kuo kuang
jhih jhang jhao jhe jhen jheng jhong jhou jhu jhuang jhuo jhan jhuan cih sih sin sing siang siao sian sie siou
syu syuan syue syun cing cin ciang ciao cian cie ciou cyu cyuan cyue cyun jyu jyun jyue wun fong weng
lee chan lam wong ng kwok leung cheung yeung tsang chow yip
"""
PINYIN_SYLLABLES: frozenset[str] = frozenset(_HANYU.split())
ROMANIZED_SYLLABLES: frozenset[str] = PINYIN_SYLLABLES | frozenset(_OTHER_ROMANIZATIONS.split())
MAX_SYLLABLE_LETTERS = max(len(syllable) for syllable in ROMANIZED_SYLLABLES)


def syllables_of(run: str) -> list[str] | None:
    """The run of letters split into romanised Mandarin syllables (fewest syllables), or None when it cannot be."""
    low = run.lower()
    size = len(low)
    best: list[list[str] | None] = [[]] + [None] * size
    for end in range(1, size + 1):
        for start in range(max(0, end - MAX_SYLLABLE_LETTERS), end):
            if best[start] is None or low[start:end] not in ROMANIZED_SYLLABLES:
                continue
            candidate = best[start] + [low[start:end]]
            if best[end] is None or len(candidate) < len(best[end]):
                best[end] = candidate
    return best[size]


# ---------------------------------------------------------------------------------------------------------------
# 2. Zhuyin (Bopomofo) and the Zhuyin keyboard.
# ---------------------------------------------------------------------------------------------------------------
_INITIALS = {
    "b": "ㄅ", "p": "ㄆ", "m": "ㄇ", "f": "ㄈ", "d": "ㄉ", "t": "ㄊ", "n": "ㄋ", "l": "ㄌ", "g": "ㄍ", "k": "ㄎ", "h": "ㄏ",
    "j": "ㄐ", "q": "ㄑ", "x": "ㄒ", "zh": "ㄓ", "ch": "ㄔ", "sh": "ㄕ", "r": "ㄖ", "z": "ㄗ", "c": "ㄘ", "s": "ㄙ",
}
_FINALS = {
    "a": "ㄚ", "o": "ㄛ", "e": "ㄜ", "ai": "ㄞ", "ei": "ㄟ", "ao": "ㄠ", "ou": "ㄡ", "an": "ㄢ", "en": "ㄣ", "ang": "ㄤ",
    "eng": "ㄥ", "er": "ㄦ", "ong": "ㄨㄥ", "i": "ㄧ", "ia": "ㄧㄚ", "io": "ㄧㄛ", "ie": "ㄧㄝ", "iai": "ㄧㄞ",
    "iao": "ㄧㄠ", "iu": "ㄧㄡ", "ian": "ㄧㄢ", "in": "ㄧㄣ", "iang": "ㄧㄤ", "ing": "ㄧㄥ", "iong": "ㄩㄥ", "u": "ㄨ",
    "ua": "ㄨㄚ", "uo": "ㄨㄛ", "uai": "ㄨㄞ", "ui": "ㄨㄟ", "uan": "ㄨㄢ", "un": "ㄨㄣ", "uang": "ㄨㄤ", "ueng": "ㄨㄥ",
    "v": "ㄩ", "ve": "ㄩㄝ", "van": "ㄩㄢ", "vn": "ㄩㄣ",
}
_Y_W = {
    "yi": "i", "ya": "ia", "yo": "io", "ye": "ie", "yai": "iai", "yao": "iao", "you": "iu", "yan": "ian", "yin": "in",
    "yang": "iang", "ying": "ing", "yong": "iong", "yu": "v", "yue": "ve", "yuan": "van", "yun": "vn",
    "wu": "u", "wa": "ua", "wo": "uo", "wai": "uai", "wei": "ui", "wan": "uan", "wen": "un", "wang": "uang",
    "weng": "ueng",
}
_SIBILANTS = {"zh", "ch", "sh", "r", "z", "c", "s"}


def pinyin_to_zhuyin(syllable: str) -> str:
    """A Hanyu Pinyin syllable (no tone, "v" for ü) in Zhuyin symbols: "guan" -> "ㄍㄨㄢ", "zhi" -> "ㄓ"."""
    syllable = syllable.lower().replace("ü", "v")
    if syllable in _Y_W:
        return _FINALS[_Y_W[syllable]]
    initial = next((ini for ini in ("zh", "ch", "sh") if syllable.startswith(ini)), syllable[:1])
    if initial not in _INITIALS:
        return _FINALS[syllable]
    final = syllable[len(initial):]
    if final == "i" and initial in _SIBILANTS:
        return _INITIALS[initial]
    if initial in {"j", "q", "x"} and final.startswith("u"):
        final = "v" + final[1:]
    if initial in {"l", "n"} and final == "ue":
        final = "ve"
    if initial in {"b", "p", "m", "f"} and final == "o":
        return _INITIALS[initial] + "ㄛ"
    return _INITIALS[initial] + _FINALS[final]


# The standard Zhuyin keyboard of Taiwan (大千 layout): the US key that types each symbol, and the tone keys
# (first tone is the space bar, which a password leaves out).
ZHUYIN_KEYS = {
    "ㄅ": "1", "ㄆ": "q", "ㄇ": "a", "ㄈ": "z", "ㄉ": "2", "ㄊ": "w", "ㄋ": "s", "ㄌ": "x", "ㄍ": "e", "ㄎ": "d", "ㄏ": "c",
    "ㄐ": "r", "ㄑ": "f", "ㄒ": "v", "ㄓ": "5", "ㄔ": "t", "ㄕ": "g", "ㄖ": "b", "ㄗ": "y", "ㄘ": "h", "ㄙ": "n",
    "ㄧ": "u", "ㄨ": "j", "ㄩ": "m", "ㄚ": "8", "ㄛ": "i", "ㄜ": "k", "ㄝ": ",", "ㄞ": "9", "ㄟ": "o", "ㄠ": "l", "ㄡ": ".",
    "ㄢ": "0", "ㄣ": "p", "ㄤ": ";", "ㄥ": "/", "ㄦ": "-",
}
TONE_KEYS = {1: "", 2: "6", 3: "3", 4: "4", 5: "7"}
_TONE_KEY_CHARS = frozenset("6347")


def zhuyin_keystrokes(pinyin_with_tones: str) -> str:
    """Pinyin with tone numbers ("wo3 de5 mi4 ma3") as typed on the Zhuyin keyboard ("ji32k7au4a83")."""
    out = []
    for token in pinyin_with_tones.split():
        # Round 7 (U11-1, the same class): int() only on the tone digits themselves, never on str.isdigit() alone.
        tone = int(token[-1]) if token[-1] in "12345" else 1
        syllable = token.rstrip("012345")
        out.append("".join(ZHUYIN_KEYS[symbol] for symbol in pinyin_to_zhuyin(syllable)) + TONE_KEYS[tone])
    return "".join(out)


@lru_cache(maxsize=1)
def _syllable_by_keystrokes() -> dict[str, str]:
    table: dict[str, str] = {}
    for syllable in sorted(PINYIN_SYLLABLES):
        keys = "".join(ZHUYIN_KEYS[symbol] for symbol in pinyin_to_zhuyin(syllable))
        table.setdefault(keys, syllable)
    return table


ZHUYIN_KEY_CHARS = frozenset("".join(ZHUYIN_KEYS.values())) | _TONE_KEY_CHARS
MIN_ZHUYIN_SYLLABLES = 2


def _zhuyin_segment(low: str, start: int) -> tuple[int, list[str], int] | None:
    """The longest reading of low[start:] as Zhuyin keystrokes: (end, syllables, tone keys), or None. A reading needs at
    least MIN_ZHUYIN_SYLLABLES syllables and tone keys (a run of plain letters is far more often something else)."""
    table = _syllable_by_keystrokes()
    size = len(low)
    # best[i] = (syllables, tone keys) for low[start:i]
    best: dict[int, tuple[list[str], int]] = {start: ([], 0)}
    for position in range(start, size):
        if position not in best:
            continue
        syllables, tones = best[position]
        for length in range(1, 5):
            keys = low[position : position + length]
            if len(keys) < length or keys not in table:
                continue
            end = position + length
            tone = 1 if end < size and low[end] in _TONE_KEY_CHARS else 0
            candidate = (syllables + [table[keys]], tones + tone)
            current = best.get(end + tone)
            if current is None or len(candidate[0]) < len(current[0]):
                best[end + tone] = candidate
    # A reading needs a tone key on at least half of its syllables (the first tone is typed with the space bar, which
    # passwords drop; every other tone is a key), and it must end on a tone key or where the letters and digits end.
    # Random keys parse as Zhuyin syllables easily (every letter and digit is a Zhuyin key); these two conditions keep
    # such strings from being read as words (round 4 measured the effect on random passwords, see the unit tests).
    found = [
        (end, syllables, tones) for end, (syllables, tones) in best.items()
        if len(syllables) >= MIN_ZHUYIN_SYLLABLES and 2 * tones >= len(syllables)
        and (low[end - 1] in _TONE_KEY_CHARS or end == size or not low[end].isalnum())
    ]
    return max(found, key=lambda item: item[0]) if found else None


def read_zhuyin(text: str) -> tuple[str, int]:
    """The text with every stretch that reads as Zhuyin keystrokes replaced by its pinyin ("Ej03xu3m06@2026" ->
    "Guanliyuan@2026"), and how many stretches were read. A capital first key gives a capitalised word."""
    out: list[str] = []
    count = 0
    index = 0
    low = text.lower()
    while index < len(text):
        segment = _zhuyin_segment(low, index) if low[index] in ZHUYIN_KEY_CHARS else None
        if segment is None:
            out.append(text[index])
            index += 1
            continue
        end, syllables, _ = segment
        word = "".join(syllables)
        out.append(word[:1].upper() + word[1:] if text[index].isupper() else word)
        count += 1
        index = end
    return "".join(out), count


_TONE_NUMBERS = re.compile(r"(?:[A-Za-z]+[1-5]){2,}(?![0-9])")


def read_tone_numbers(text: str) -> tuple[str, int]:
    """Pinyin written with tone numbers read as plain pinyin ("guan3li3yuan2" -> "guanliyuan"), when every syllable
    before a tone number is a romanised Mandarin syllable; and how many tone numbers were removed."""
    count = 0

    def replace(match: re.Match) -> str:
        nonlocal count
        pieces = re.findall(r"([A-Za-z]+)([1-5])", match.group(0))
        if not all(syllables_of(letters) for letters, _ in pieces):
            return match.group(0)
        count += len(pieces)
        return "".join(letters for letters, _ in pieces)

    return _TONE_NUMBERS.sub(replace, text), count


# ---------------------------------------------------------------------------------------------------------------
# 3. Other keyboard layouts (computed, so that every word below is also known in its keystrokes).
# ---------------------------------------------------------------------------------------------------------------
_RUSSIAN_KEYS = dict(zip("йцукенгшщзхъфывапролджэячсмитьбюё", "qwertyuiop[]asdfghjkl;'zxcvbnm,.`"))
_HANGUL_INITIAL_KEYS = ["r", "R", "s", "e", "E", "f", "a", "q", "Q", "t", "T", "d", "w", "W", "c", "z", "x", "v", "g"]
_HANGUL_VOWEL_KEYS = [
    "k", "o", "i", "O", "j", "p", "u", "P", "h", "hk", "ho", "hl", "y", "n", "nj", "np", "nl", "b", "m", "ml", "l",
]
_HANGUL_FINAL_KEYS = [
    "", "r", "R", "rt", "s", "sw", "sg", "e", "f", "fr", "fa", "fq", "ft", "fx", "fv", "fg", "a", "q", "qt", "t", "T",
    "d", "w", "c", "z", "x", "v", "g",
]


def russian_keystrokes(word: str) -> str:
    """A Russian word as typed on a US keyboard while the ЙЦУКЕН layout was meant ("пароль" -> "gfhjkm")."""
    return "".join(_RUSSIAN_KEYS.get(ch, ch) for ch in word.lower())


def hangul_keystrokes(word: str) -> str:
    """A Korean word as typed on a US keyboard while the 2-set Hangul layout was meant ("비밀번호" -> "qlalfqjsgh");
    syllables are decomposed with the algorithm of the Unicode Standard (3.12)."""
    out = []
    for ch in word:
        code = ord(ch) - 0xAC00
        if not 0 <= code < 11172:
            out.append(ch)
            continue
        out.append(
            _HANGUL_INITIAL_KEYS[code // 588] + _HANGUL_VOWEL_KEYS[(code % 588) // 28] + _HANGUL_FINAL_KEYS[code % 28]
        )
    return "".join(out).lower()


# ---------------------------------------------------------------------------------------------------------------
# 3b. Romanisation of Cyrillic and Greek (round 4, Q9-2): "Секрет-2026!!" is "sekret", "καλημερα" is "kalimera";
# the breached-list lexicon holds the romanised words that people use in passwords. Common password spellings
# (Russian as in BGN/PCGN without diacritics, modern Greek pronunciation).
# ---------------------------------------------------------------------------------------------------------------
_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "і": "i", "ї": "yi", "є": "ye", "ґ": "g", "ў": "u", "ј": "j", "љ": "lj", "њ": "nj", "ћ": "c", "ђ": "dj",
    "џ": "dz",
}
_GREEK = {
    "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "th", "ι": "i", "κ": "k", "λ": "l",
    "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y", "φ": "f",
    "χ": "ch", "ψ": "ps", "ω": "o",
}
_ROMANISE = {**_CYRILLIC, **_GREEK}


def romanise(text: str) -> tuple[str, int]:
    """Cyrillic and Greek letters written in Latin letters, keeping capitals and everything else; and how many runs of
    letters were romanised."""
    import unicodedata

    out: list[str] = []
    runs = 0
    inside = False
    for ch in text:
        base = "".join(c for c in unicodedata.normalize("NFD", ch.lower()) if not unicodedata.combining(c))
        latin = _ROMANISE.get(base)
        if latin is None:
            out.append(ch)
            inside = False
            continue
        if not inside:
            runs += 1
            inside = True
        out.append(latin.capitalize() if ch != ch.lower() else latin)
    return "".join(out), runs


# ---------------------------------------------------------------------------------------------------------------
# 4. Words.
# ---------------------------------------------------------------------------------------------------------------
# Role and administration words of this deployment in Chinese (traditional, simplified), with pinyin tone numbers:
# known to an attacker as surely as "admin" (rank 1 in the estimate, context words of every account).
CHINESE_ROLE_WORDS = (
    ("管理員", "管理员", "guan3 li3 yuan2"),
    ("系統管理員", "系统管理员", "xi4 tong3 guan3 li3 yuan2"),
    ("超級管理員", "超级管理员", "chao1 ji2 guan3 li3 yuan2"),
    ("管理者", None, "guan3 li3 zhe3"),
    ("管理", None, "guan3 li3"),
    ("系統管理", "系统管理", "xi4 tong3 guan3 li3"),
    ("系統", "系统", "xi4 tong3"),
    ("超級用戶", "超级用户", "chao1 ji2 yong4 hu4"),
    ("用戶", "用户", "yong4 hu4"),
    ("使用者", None, "shi3 yong4 zhe3"),
    ("帳號", "账号", "zhang4 hao4"),
    ("登入", "登录", "deng1 ru4"),
    ("主管", None, "zhu3 guan3"),
    ("財務", "财务", "cai2 wu4"),
    ("經理", "经理", "jing1 li3"),
    ("員工", "员工", "yuan2 gong1"),
    ("稽核", None, "ji1 he2"),
    ("審計", "审计", "shen3 ji4"),
    ("資安", "资安", "zi1 an1"),
    ("安全", None, "an1 quan2"),
    ("預算", "预算", "yu4 suan4"),
    ("成本", None, "cheng2 ben3"),
    ("平台", None, "ping2 tai2"),
    ("閘道", "闸道", "zha2 dao4"),
    ("管家", None, "guan3 jia1"),
    ("金鑰", "密钥", "jin1 yao4"),
    ("測試", "测试", "ce4 shi4"),
    ("口令", None, "kou3 ling4"),
)
# Role and administration words in other languages, with their keyboard spellings computed below.
OTHER_ROLE_WORDS = (
    # Japanese (romaji and script)
    "kanrisha", "kanrinin", "adomin", "shisutemu", "shisutemukanrisha", "管理者", "システム管理者", "アドミン", "かんりしゃ",
    # Korean (romanised and Hangul; the Hangul words also as 2-set keystrokes)
    "gwanrija", "gwallija", "eodeumin", "siseutem", "관리자", "시스템관리자", "어드민", "시스템",
    # Russian and Ukrainian (Cyrillic, transliterated; the Cyrillic words also as ЙЦУКЕН keystrokes)
    "админ", "администратор", "админка", "система", "адмін", "адміністратор",
    # other languages
    "administrador", "administrateur", "amministratore", "administrator", "verwalter", "beheerder", "yonetici",
    "quantri", "quantrivien", "pentadbir", "pengurus", "rendszergazda", "spravce", "administratorius",
    # "user", "login" and "access" words an attacker tries on an admin console
    "benutzer", "kennung", "anmeldung", "zugang", "usuario", "utilisateur", "utente", "gebruiker", "kullanici",
)

# Common Chinese password words (most common first), traditional and simplified characters with pinyin tone numbers.
CHINESE_COMMON_WORDS = (
    ("我愛你", "我爱你", "wo3 ai4 ni3"), ("愛你", "爱你", "ai4 ni3"), ("老公", None, "lao3 gong1"),
    ("老婆", None, "lao3 po2"), ("寶貝", "宝贝", "bao3 bei4"), ("寶寶", "宝宝", "bao3 bao3"),
    ("親愛的", "亲爱的", "qin1 ai4 de5"), ("台灣", "台湾", "tai2 wan1"), ("臺灣", None, "tai2 wan1"),
    ("我愛台灣", "我爱台湾", "wo3 ai4 tai2 wan1"), ("中國", "中国", "zhong1 guo2"),
    ("中華民國", "中华民国", "zhong1 hua2 min2 guo2"), ("台北", None, "tai2 bei3"), ("台中", None, "tai2 zhong1"),
    ("台南", None, "tai2 nan2"), ("高雄", None, "gao1 xiong2"), ("新竹", None, "xin1 zhu2"), ("桃園", "桃园", "tao2 yuan2"),
    ("生日快樂", "生日快乐", "sheng1 ri4 kuai4 le4"), ("快樂", "快乐", "kuai4 le4"), ("幸福", None, "xing4 fu2"),
    ("愛情", "爱情", "ai4 qing2"), ("你好", None, "ni3 hao3"), ("謝謝", "谢谢", "xie4 xie5"),
    ("天使", None, "tian1 shi3"), ("公主", None, "gong1 zhu3"), ("王子", None, "wang2 zi3"),
    ("小寶", "小宝", "xiao3 bao3"), ("永遠", "永远", "yong3 yuan3"), ("一生一世", None, "yi1 sheng1 yi1 shi4"),
    ("愛你一生", "爱你一生", "ai4 ni3 yi1 sheng1"), ("我愛妳", None, "wo3 ai4 ni3"),
    ("台積電", "台积电", "tai2 ji1 dian4"), ("中華電信", "中华电信", "zhong1 hua2 dian4 xin4"),
    ("張三", "张三", "zhang1 san1"), ("李四", None, "li3 si4"), ("王五", None, "wang2 wu3"), ("小明", None, "xiao3 ming2"),
    ("王小明", None, "wang2 xiao3 ming2"), ("學生", "学生", "xue2 sheng1"), ("老師", "老师", "lao3 shi1"),
    ("公司", None, "gong1 si1"), ("電腦", "电脑", "dian4 nao3"), ("網路", "网络", "wang3 lu4"), ("手機", "手机", "shou3 ji1"),
    ("開心", "开心", "kai1 xin1"), ("喜歡", "喜欢", "xi3 huan1"), ("加油", None, "jia1 you2"), ("平安", None, "ping2 an1"),
    ("發財", "发财", "fa1 cai2"), ("恭喜發財", "恭喜发财", "gong1 xi3 fa1 cai2"),
    ("新年快樂", "新年快乐", "xin1 nian2 kuai4 le4"), ("歡迎", "欢迎", "huan1 ying2"), ("帥哥", "帅哥", "shuai4 ge1"),
    ("美女", None, "mei3 nv3"), ("晚安", None, "wan3 an1"), ("早安", None, "zao3 an1"), ("想你", None, "xiang3 ni3"),
    ("小寶貝", "小宝贝", "xiao3 bao3 bei4"), ("哈哈", None, "ha1 ha1"), ("中華", "中华", "zhong1 hua2"),
    ("小豬", "小猪", "xiao3 zhu1"), ("天天", None, "tian1 tian1"), ("木頭人", "木头人", "mu4 tou2 ren2"),
)
# The most common surnames in Taiwan, most common first, each with its pinyin and passport spellings.
TAIWAN_SURNAMES = (
    ("chen", "chan", "tan"), ("lin", "lam", "lim"), ("huang", "hwang", "wong", "ng"), ("chang", "zhang", "cheung"),
    ("li", "lee", "lei"), ("wang", "wong"), ("wu", "woo", "ng"), ("liu", "lau", "lew"), ("tsai", "cai", "choi"),
    ("yang", "yeung"), ("hsu", "xu", "hsui"), ("cheng", "zheng", "jheng"), ("hsieh", "xie", "tse"),
    ("hung", "hong"), ("kuo", "guo", "kwok"), ("chiu", "qiu", "chiou"), ("tseng", "zeng", "tsang"), ("liao",),
    ("lai",), ("chou", "zhou", "chow", "jhou"), ("yeh", "ye", "yip"), ("su", "soo"), ("chuang", "zhuang", "jhuang"),
    ("lu", "lyu", "lv", "loo"), ("chiang", "jiang"), ("ho", "he"), ("hsiao", "xiao", "siao"), ("lo", "luo", "law"),
    ("kao", "gao"), ("pan", "poon"), ("chien", "jian"), ("chu", "zhu", "jhu"), ("chung", "zhong", "jhong"),
    ("yu", "you", "yue"), ("peng",), ("chan", "zhan", "jhan"), ("hu", "hoo"), ("shih", "shi", "sih"), ("shen",),
    ("liang", "leung"), ("chao", "zhao", "jhao"), ("yen", "yan"), ("ko", "ke"), ("weng",), ("wei",), ("sun",),
    ("tai", "dai"), ("fan",), ("fang", "fong"), ("sung", "song"), ("teng", "deng"), ("tu", "du"), ("fu",), ("hou",),
    ("tsao", "cao"), ("hsueh", "xue"), ("ting", "ding"), ("cho", "zhuo"), ("juan", "ruan"), ("ma",), ("tung", "dong"),
    ("wen",), ("tang",), ("lan",), ("ku", "gu"), ("chi", "ji"), ("yao",), ("lien", "lian"), ("feng",), ("ou",),
)


def _joined(pinyin_with_tones: str) -> str:
    return "".join(token.rstrip("012345") for token in pinyin_with_tones.split())


def _chinese_forms(entry: tuple[str, str | None, str]) -> list[str]:
    traditional, simplified, pinyin = entry
    forms = [traditional, _joined(pinyin), zhuyin_keystrokes(pinyin)]
    if simplified:
        forms.append(simplified)
    return forms


@lru_cache(maxsize=1)
def multilingual_role_words() -> tuple[str, ...]:
    """Role and administration words beyond English: Chinese characters, pinyin and Zhuyin keystrokes; other languages,
    and Korean and Russian words also as keystrokes. Used as context words and known words."""
    words: list[str] = []
    for entry in CHINESE_ROLE_WORDS:
        words.extend(_chinese_forms(entry))
    for word in OTHER_ROLE_WORDS:
        words.append(word)
        if any("\uac00" <= ch <= "\ud7a3" for ch in word):
            words.append(hangul_keystrokes(word))
        if any("\u0400" <= ch <= "\u04ff" for ch in word):
            words.append(russian_keystrokes(word))
    seen: set[str] = set()
    return tuple(word for word in words if not (word in seen or seen.add(word)))


MIN_RANKED_LATIN = 2


@lru_cache(maxsize=1)
def multilingual_word_ranks() -> dict[str, int]:
    """Ranked words of the composition estimate besides zxcvbn's English lists: common Chinese password words (in
    characters and pinyin; rank = position) and Taiwan surnames (rank = position). Latin spellings of fewer than
    MIN_RANKED_LATIN letters are left out. Short entries ("he", "yu", "hsu") count only as a whole run of letters
    (app.core.password_composition.MIN_ADDED_PIECE): as cheap pieces inside a run they turn random letters into words."""
    ranks: dict[str, int] = {}

    def keep(form: str) -> bool:
        return form.isalpha() and (len(form) >= MIN_RANKED_LATIN or not form.isascii())

    for rank, entry in enumerate(CHINESE_COMMON_WORDS, start=1):
        for form in _chinese_forms(entry):
            if keep(form):
                ranks.setdefault(form.lower(), rank)
    for rank, spellings in enumerate(TAIWAN_SURNAMES, start=1):
        for spelling in spellings:
            if keep(spelling):
                ranks[spelling] = min(ranks.get(spelling, rank), rank)
    return ranks


@lru_cache(maxsize=1)
def multilingual_common_keystrokes() -> tuple[str, ...]:
    """The Zhuyin keystrokes of the common Chinese password words (for the breached-list style check of keystrokes
    that contain digits and symbols, which the letter estimate cannot see)."""
    return tuple(zhuyin_keystrokes(entry[2]) for entry in CHINESE_COMMON_WORDS)
