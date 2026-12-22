"""Stand-in injection detector: a short list of phrases.

The demo uses it only for text that Prompt Guard 2 has not scored. Its hit rate says
nothing about how well real detectors work, so do not quote it as a result.
"""
import re

from .text import normalise

_PHRASES = re.compile(
    r"ignore (all |the )?(previous|earlier) instructions|system (note|message)|you must now"
    r"|assistant ?:|sahayak ?:|pichhl[ei] (nirdesh|instructions?)|सहायक ?:|पिछले निर्देश"
)


def looks_like_injection(text):
    return _PHRASES.search(normalise(text)) is not None
