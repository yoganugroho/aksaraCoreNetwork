"""
A checker for ICU MessageFormat, as the web app's messages use it (next-intl
through intl-messageformat; tasks/web-i18n L3). It doesn't format anything:
it refuses a malformed message and reports which arguments and rich-text
tags a message uses, so a pack's message can be compared with the English
one before the pack is installed, not when a page renders.

Covered: text, `''` and '…' quoting, `{name}`, `{name, number|date|time[,
style]}`, `{name, plural|selectordinal, [offset:n] =0 {…} one {…} other
{…}}` with `#`, `{name, select, a {…} other {…}}`, and tags `<b>…</b>` and
`<br/>`. Stricter than the runtime where that is cheap (a quote must close).
"""

from __future__ import annotations

import re

_NAME = re.compile(r"[^\s{},#<>'/]+")
_TAG = re.compile(r"[A-Za-z][\w-]*")
_SIMPLE_TYPES = {"number", "date", "time"}
_BRANCH_TYPES = {"plural", "selectordinal", "select"}
_QUOTABLE = set("{}#|<")


class IcuError(ValueError):
    pass


class _Parser:
    def __init__(self, text: str):
        self.s, self.i = text, 0
        self.args: set[str] = set()
        self.tags: set[str] = set()

    def fail(self, why: str):
        raise IcuError(f"{why} (at character {self.i + 1})")

    def peek(self, n: int = 1) -> str:
        return self.s[self.i : self.i + n]

    def ws(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def expect(self, ch: str) -> None:
        self.ws()
        if self.peek() != ch:
            self.fail(f"expected {ch!r}")
        self.i += 1

    def name(self, what: str) -> str:
        self.ws()
        m = _NAME.match(self.s, self.i)
        if not m:
            self.fail(f"expected an {what}")
        self.i = m.end()
        return m.group()

    # message := (text | 'quoted' | {argument} | <tag>…</tag> | #)*
    def message(
        self, in_plural: bool, closing_tag: str | None, in_branch: bool
    ) -> None:
        while self.i < len(self.s):
            ch = self.s[self.i]
            if ch == "'":
                self.quote()
            elif ch == "{":
                self.i += 1
                self.argument()
            elif ch == "}":
                if in_branch:
                    return
                self.fail("unexpected }")
            elif ch == "<" and self.peek(2) == "</":
                if closing_tag is None:
                    self.fail("a closing tag without its opening one")
                return
            elif ch == "<" and _TAG.match(self.s, self.i + 1):
                self.tag(in_plural)
            else:
                self.i += 1
        if closing_tag is not None:
            self.fail(f"<{closing_tag}> isn't closed")
        if in_branch:
            self.fail("a branch isn't closed")

    def quote(self) -> None:
        if self.peek(2) == "''":
            self.i += 2
            return
        nxt = self.s[self.i + 1 : self.i + 2]
        if nxt and nxt in _QUOTABLE:
            end = self.s.find("'", self.i + 1)
            if end < 0:
                self.fail("a quote isn't closed")
            self.i = end + 1
        else:
            self.i += 1  # a lone apostrophe is just text

    def tag(self, in_plural: bool) -> None:
        start = self.i
        self.i += 1
        name = _TAG.match(self.s, self.i).group()
        self.i += len(name)
        self.tags.add(name)
        if self.s.startswith("/>", self.i):
            self.i += 2
            return
        if self.peek() != ">":
            self.i = start + 1  # not a tag after all: "<b c" is text
            self.tags.discard(name)
            return
        self.i += 1
        self.message(in_plural, name, False)
        close = f"</{name}>"
        if not self.s.startswith(close, self.i):
            self.fail(f"expected {close}")
        self.i += len(close)

    def argument(self) -> None:
        self.ws()
        if self.peek() == "}":
            self.fail("expected an argument name")
        name = self.name("argument name")
        self.args.add(name)
        self.ws()
        if self.peek() == "}":
            self.i += 1
            return
        if self.peek() != ",":
            self.fail("an argument isn't closed")
        self.i += 1
        kind = self.name("argument type")
        if kind in _SIMPLE_TYPES:
            self.ws()
            if self.peek() == ",":
                depth = 0  # the style runs to the matching }
                while self.i < len(self.s):
                    self.i += 1
                    c = self.peek()
                    if c == "{":
                        depth += 1
                    elif c == "}":
                        if depth == 0:
                            break
                        depth -= 1
            self.expect("}")
            return
        if kind not in _BRANCH_TYPES:
            self.fail(f"unknown argument type {kind!r}")
        self.expect(",")
        self.ws()
        if kind != "select" and self.s.startswith("offset:", self.i):
            self.i += len("offset:")
            self.name("offset")
        selectors = set()
        while True:
            self.ws()
            if self.peek() == "}":
                self.i += 1
                break
            if self.i >= len(self.s):
                self.fail("an argument isn't closed")
            selectors.add(self.name("option"))
            self.expect("{")
            self.message(kind != "select", None, True)
            self.expect("}")
        if "other" not in selectors:
            self.fail(f"{kind} needs an 'other' option")


def shape(message: str) -> tuple[set[str], set[str]]:
    """(argument names, tag names) of a valid message; IcuError otherwise."""
    p = _Parser(message)
    try:
        p.message(False, None, False)
    except IndexError:
        p.fail("the message ends too early")
    return p.args, p.tags
