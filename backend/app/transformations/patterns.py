"""Fixed atoms with an optional final run. No branching or nested repetition."""

import re

from .cleaning.common import invalid


class BoundedPattern:
    def __init__(self, source: str):
        if not 1 <= len(source) <= 96:
            raise invalid("Enter a pattern of 1 to 96 characters.")
        pattern = "^" if source.startswith("^") else ""
        body = source[len(pattern) :]
        end = body.endswith("$") and not body.endswith("\\$")
        if end:
            body = body[:-1]
        i = atoms = 0
        while i < len(body):
            char = body[i]
            if char == "\\":
                i += 1
                if i == len(body) or body[i] not in r"dswDSW.+*?()[]{}|^$\-":
                    raise invalid(
                        "Use a supported character class or escaped punctuation."
                    )
                pattern += "\\" + body[i]
            elif char == "[":
                j = body.find("]", i + 1)
                if j < 0 or not re.fullmatch(r"[a-zA-Z0-9 _-]+", body[i + 1 : j]):
                    raise invalid("Use simple character ranges such as [A-Z].")
                pattern += body[i : j + 1]
                i = j
            elif char in "^$*+?(){}|]":
                raise invalid("Only fixed atoms and a final + run are supported.")
            else:
                pattern += "." if char == "." else re.escape(char)
            i += 1
            atoms += 1
            if body[i:] == "+":
                # An unanchored greedy run followed by $ could rescan every suffix.
                if end and not source.startswith("^"):
                    raise invalid("Anchor a repeated end match with ^ as well.")
                pattern += "+"
                i += 1
        if not atoms:
            raise invalid("A pattern must consume at least one character.")
        try:
            self.regex = re.compile(pattern + (r"\Z" if end else ""))
        except re.error as exc:
            raise invalid("Check the character range.") from exc
        self.remaining = 8_000_000
        self.cost = atoms

    def matches(self, text):
        self.remaining -= self.cost * len(text)
        if self.remaining < 0:
            raise invalid(
                "Pattern work limit exceeded. Shorten the pattern or reduce rows."
            )
        return self.regex.search(text)

    def replace(self, text, replacement):
        if not self.matches(text):
            return text
        if len(text) * max(1, len(replacement)) > 65536:
            # Check actual expansion without allocating a large intermediate string.
            length = len(text)
            for m in self.regex.finditer(text):
                length += len(replacement) - (m.end() - m.start())
                if length > 65536:
                    raise invalid("Replacement exceeds the cell size limit.")
        return self.regex.sub(lambda _: replacement, text)
