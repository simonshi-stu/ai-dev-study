#!/usr/bin/env python3
"""A small, explainable ELIZA-style psychotherapist chatbot.

The program deliberately uses only Python's standard library.  Its goal is not
to understand language, but to make its rule-based decisions visible and easy
to extend.
"""

from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass
from typing import Pattern


REFLECTIONS = {
    "am": "are",
    "i": "you",
    "i'd": "you would",
    "i'll": "you will",
    "i'm": "you are",
    "i've": "you have",
    "me": "you",
    "mine": "yours",
    "my": "your",
    "myself": "yourself",
    "you'd": "I would",
    "you'll": "I will",
    "you've": "I have",
    "your": "my",
    "yours": "mine",
    "yourself": "myself",
}

# "you" can be a subject ("you hate me" -> "I hate you") or an object
# ("my friends hate you" -> "your friends hate me").  English word order gives
# a cheap hint, checked in this order:
#   1. followed by an auxiliary/common verb          -> subject ("I")
#   2. last word, or followed by "to"/"so"/"about"... -> object ("me")
#   3. first word of the fragment or of a new clause  -> subject ("I")
#   4. anything else (usually after a verb or preposition) -> object ("me")
# This is a heuristic, not a parser, and it will still get some sentences wrong
# (for example "you and me" becomes "I and you").
CLAUSE_STARTERS = frozenset(
    {"and", "but", "or", "so", "because", "if", "when", "that", "since",
     "while", "whether", "then", "until", "unless", "although", "though"}
)
SUBJECT_FOLLOWERS = frozenset(
    {"are", "were", "was", "do", "did", "don't", "didn't", "can", "can't",
     "could", "couldn't", "will", "won't", "would", "wouldn't", "should",
     "shouldn't", "have", "haven't", "had", "must", "might", "may", "never",
     "always", "really", "just", "also", "still", "think", "know", "want",
     "need", "feel", "seem", "say", "said", "hate", "love", "understand"}
)

# Verb forms are swapped only right after the pronoun they agree with, so
# "my friends are kind" keeps "are" instead of becoming "am".
VERB_AFTER_PRONOUN = {
    ("you", "are"): "am",
    ("you", "were"): "was",
    ("i", "was"): "were",
}


# Words that, right after "you", show it is an object: "I need you to listen",
# "I remember you well", "I miss you so much".
OBJECT_FOLLOWERS = frozenset(
    {"to", "too", "so", "very", "well", "again", "more", "much", "a", "the",
     "about", "for", "at", "in", "on", "with", "from", "as", "anymore"}
)


def _reflect_you(prev: str | None, nxt: str | None) -> str:
    if nxt in SUBJECT_FOLLOWERS:
        return "I"
    if nxt is None or nxt in OBJECT_FOLLOWERS:
        return "me"
    if prev is None or prev in CLAUSE_STARTERS:
        return "I"
    return "me"


def _reflect_word(word: str, prev: str | None, nxt: str | None) -> str:
    if word == "you":
        return _reflect_you(prev, nxt)
    if prev is not None and (prev, word) in VERB_AFTER_PRONOUN:
        return VERB_AFTER_PRONOUN[(prev, word)]
    return REFLECTIONS.get(word, word)


@dataclass(frozen=True)
class Rule:
    """One ordered language rule.

    ``pattern`` has normal regular-expression syntax.  Each response can use
    ``{0}``, ``{1}``, ... to insert a captured group after pronoun reflection.
    A response beginning with ``goto:`` delegates to another rule by name.
    """

    name: str
    pattern: Pattern[str]
    responses: tuple[str, ...]
    priority: int = 0


def normalize(text: str) -> str:
    """Lowercase input and remove punctuation that adds no rule information."""
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9'\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def reflect(text: str) -> str:
    """Switch first/second-person words without accidental partial replacements.

    Decisions look at the neighbouring words of the *original* text, so a
    word that was already swapped never influences the next one.
    """
    parts = re.split(r"([\w']+)", text.lower())
    words = parts[1::2]
    parts[1::2] = [
        _reflect_word(
            word,
            words[index - 1] if index > 0 else None,
            words[index + 1] if index + 1 < len(words) else None,
        )
        for index, word in enumerate(words)
    ]
    return "".join(parts)


def compile_rules() -> tuple[Rule, ...]:
    """Build the rule base in one place so it is simple to read and extend."""
    raw_rules = [
        (
            "apology",
            r"\b(?:sorry|apolog(?:y|ize))\b(?:\s+(.*))?",
            ("Please do not apologize.", "Apologies are not necessary. What feelings are you having?"),
            90,
        ),
        (
            "remember",
            r"\bi remember (.*)",
            ("Do you often think of {0}?", "What else do you recollect about {0}?", "Why do you remember {0} just now?"),
            85,
        ),
        (
            "dream",
            r"\bi dream(?:ed|t)? (.*)",
            ("What does dreaming about {0} suggest to you?", "Have you ever fantasized about {0} while awake?"),
            80,
        ),
        (
            "family",
            r"\b(?:mother|father|parent|sister|brother|family)\b(?:.*)",
            ("Tell me more about your family.", "How do you feel about your family?", "Who else in your family comes to mind?"),
            75,
        ),
        (
            "because",
            r"\bbecause (.*)",
            ("Is that the real reason?", "What other reasons might there be?", "Does that reason explain anything else?"),
            70,
        ),
        (
            "why_dont_you",
            r"\bwhy don't you (.*)",
            ("Do you really think I do not {0}?", "Perhaps eventually I will {0}.", "Do you really want me to {0}?"),
            65,
        ),
        (
            "why_cant_i",
            r"\bwhy can't i (.*)",
            ("Do you think you should be able to {0}?", "If you could {0}, what would you do?"),
            65,
        ),
        (
            "need",
            r"\bi need (.*)",
            ("Why do you need {0}?", "Would getting {0} really help you?", "Are you sure you need {0}?"),
            82,
        ),
        (
            "i_am",
            r"\bi am (.*)",
            ("How long have you been {0}?", "How do you feel about being {0}?", "Why do you tell me you are {0}?"),
            55,
        ),
        (
            "you_are",
            r"\byou are (.*)",
            ("What makes you think I am {0}?", "Does it please you to believe I am {0}?"),
            55,
        ),
        (
            "can_you",
            r"\bcan you (.*)",
            ("What makes you think I cannot {0}?", "If I could {0}, then what?"),
            50,
        ),
        (
            "yes",
            r"\b(?:yes|yeah|certainly|indeed)\b",
            ("You seem quite certain.", "I see. Please go on."),
            45,
        ),
        (
            "no",
            r"\b(?:no|nope|never)\b",
            ("Why not?", "Are you saying no just to be negative?", "You are being a little negative."),
            45,
        ),
        (
            "question",
            r"\b(?:what|how|when|where|who) (.*)",
            ("What do you think?", "Why do you ask?", "What answer would please you most?"),
            30,
        ),
        # This universal rule is reached only through ``goto:explore`` below.
        # Its lower priority keeps the default rule as the normal final fallback.
        (
            "explore",
            r"(.*)",
            (
                "What feels most important about that?",
                "Could you say a little more about it?",
                "What part of that would you like to explore?",
            ),
            -1,
        ),
        (
            "default",
            r"(.*)",
            ("Please tell me more.", "Can you elaborate on that?", "How does that make you feel?", "goto:explore"),
            0,
        ),
    ]
    rules = [Rule(name, re.compile(pattern), responses, priority) for name, pattern, responses, priority in raw_rules]
    return tuple(sorted(rules, key=lambda rule: rule.priority, reverse=True))


class Eliza:
    """A deterministic-by-seed ELIZA engine with a small deferred-topic memory."""

    def __init__(self, seed: int | None = None) -> None:
        self.rules = compile_rules()
        self.by_name = {rule.name: rule for rule in self.rules}
        self.random = random.Random(seed)
        self.memory: deque[str] = deque(maxlen=5)

    def respond(self, user_input: str) -> str:
        """Return one response, prioritising a deferred topic occasionally."""
        text = normalize(user_input)
        if not text:
            return "Please say a little more."

        if self.memory and self.random.random() < 0.20:
            return self.memory.popleft()
        return self._apply_rules(text)

    def _apply_rules(self, text: str, start_rule: str | None = None) -> str:
        rules = (self.by_name[start_rule],) if start_rule else self.rules
        for rule in rules:
            match = rule.pattern.search(text)
            if not match:
                continue
            captures = tuple(reflect(group or "") for group in match.groups())
            template = self.random.choice(rule.responses)
            if template.startswith("goto:"):
                return self._apply_rules(text, template.removeprefix("goto:"))
            response = template.format(*captures)
            # Save concrete prompts for later rather than a vague fallback.
            if rule.name in {"need", "remember", "dream"} and len(self.memory) < self.memory.maxlen:
                self.memory.append(response)
            return response
        return "Please tell me more."


def main() -> None:
    bot = Eliza()
    print("ELIZA: Hello. I am ELIZA. How are you feeling today?")
    while True:
        try:
            user_input = input("You: ")
        except (EOFError, KeyboardInterrupt):
            print("\nELIZA: Goodbye. Take care.")
            return
        if normalize(user_input) in {"quit", "exit", "bye", "goodbye"}:
            print("ELIZA: Goodbye. Take care.")
            return
        print(f"ELIZA: {bot.respond(user_input)}")


if __name__ == "__main__":
    main()
