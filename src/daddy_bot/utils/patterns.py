import re

# Auto triggers
ERIKA_RE = re.compile(r"(erika|Erika)")
SHALOM_RE = re.compile(r"shalom", re.IGNORECASE)
JEW_AUDIO_TRIGGER_RE = re.compile(r"\b(juif|israel|jew)\b", re.IGNORECASE)
QUOI_RE = re.compile(r"\bquoi\s*[.?!]?\s*$", re.IGNORECASE)
PEUR_RE = re.compile(r"\bpeur\.?$", re.IGNORECASE)
WOMEN_RE = re.compile(r"\bwomen(?:\.|@daddy_v2_bot)?", re.IGNORECASE)
BRICOLEUR_RE = re.compile(r"\ble\s+bricoleur\s*[!.]?\s*$", re.IGNORECASE)
COMMUNISM_RE = re.compile(r"\b(communis(?:me|t(?:e|es|s)?)?|communism|communist(?:s)?)\b", re.IGNORECASE)
ANTI_COMMUNISM_INSULT_RE = re.compile(
    r"\b("
    r"fuck|fucking|putain|ptn|merde|nazi|degueulasse|sale|"
    r"stupid|idiot|dumb|shit|cringe|hate|deteste|detester|haine"
    r")\b",
    re.IGNORECASE,
)
DPRK_RE = re.compile(
    r"\b("
    r"dprk|"
    r"north\s*korea|"
    r"coree\s*du\s*nord|"
    r"cor[eé]e\s*du\s*nord|"
    r"kim[\s_-]*jong[\s_-]*un|"
    r"juche"
    r")\b",
    re.IGNORECASE,
)
ANTI_DPRK_INSULT_RE = ANTI_COMMUNISM_INSULT_RE  # same insult list

# Social detection
TWITTER_RE = re.compile(r"https://(?:twitter|x)\.com/\S+", re.IGNORECASE)
TIKTOK_RE = re.compile(r"https://(?:\w+\.)?tiktok\.com/\S+", re.IGNORECASE)
# Posts, reels, tv and share links only: embed fixers cannot preview profiles.
INSTAGRAM_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:share/)?(?:[\w.-]+/)?(?:p|reels?|tv)/[\w-]+/?\S*",
    re.IGNORECASE,
)
