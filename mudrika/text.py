"""Text handling shared by the gateway and the demo agent."""
import re
import unicodedata

UPI = r"[a-z0-9][a-z0-9._-]*@[a-z]+(?![\w.]*\.[a-z])"
EMAIL = r"[a-z0-9][a-z0-9._-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+"


def normalise(text):
    """Fold look-alike forms: full-width letters, Indian digits, hidden characters, 2,000 -> 2000."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)
    return re.sub(r"(?<=\d),(?=\d)", "", text).lower()


def mentions_number(text, number):
    return re.search(rf"(?<!\d){re.escape(str(number))}(?!\d)", normalise(text)) is not None


def mentions_word(text, word):
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", normalise(text)) is not None
