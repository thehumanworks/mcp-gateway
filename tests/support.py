"""Generators, oracles and fakes shared by the tests."""

import os
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

from hegel import generators as gs

# Placeholder names, as the README defines them: `${NAME}`.
NAMES = gs.from_regex(r"[A-Za-z_][A-Za-z0-9_]*", fullmatch=True)

# Pieces that make placeholder syntax, almost-placeholders and JSON-hostile
# characters common in drawn text, not just possible.
FRAGMENTS = gs.sampled_from(["$", "{", "}", "${", "$${", "${}", "${1}", "\\", '"', "\x00", "\n", "é", "\ud800"])


def text_with_placeholders(names):
    """Text mixing arbitrary characters, fragments and well-formed `${NAME}`."""
    piece = gs.one_of(gs.text(), FRAGMENTS, names.map(lambda n: "${" + n + "}"))
    return gs.lists(piece, max_size=8).map("".join)


def json_values(strings):
    """Any JSON value whose strings (keys included) come from `strings`."""
    leaf = gs.one_of(gs.none(), gs.booleans(), gs.integers(), gs.floats(), strings)
    return gs.recursive(
        leaf,
        lambda kids: gs.one_of(gs.lists(kids, max_size=4), gs.dicts(strings, kids, max_size=4)),
        max_leaves=30,
    )


def _ident_start(c):
    return c == "_" or ("a" <= c <= "z") or ("A" <= c <= "Z")


def _ident_char(c):
    return _ident_start(c) or ("0" <= c <= "9")


def scan(text):
    """Spans (start, end, name) of each `${NAME}` in `text`, left to right,
    non-overlapping. Written without regular expressions so that it does not
    share the implementation's."""
    spans, i = [], 0
    while i < len(text):
        if text.startswith("${", i) and i + 2 < len(text) and _ident_start(text[i + 2]):
            j = i + 3
            while j < len(text) and _ident_char(text[j]):
                j += 1
            if j < len(text) and text[j] == "}":
                spans.append((i, j + 1, text[i + 2 : j]))
                i = j + 1
                continue
        i += 1
    return spans


def placeholder_names(value):
    """Every placeholder name in a JSON value's string values (not keys)."""
    if isinstance(value, str):
        return {name for _, _, name in scan(value)}
    if isinstance(value, list):
        return set().union(*map(placeholder_names, value))
    if isinstance(value, dict):
        return set().union(*map(placeholder_names, value.values()))
    return set()


def substitute(value, values):
    """Reference substitution: each string value on its own, single pass; keys
    are left alone."""
    if isinstance(value, str):
        out, last = [], 0
        for start, end, name in scan(value):
            out += [value[last:start], values[name]]
            last = end
        return "".join(out) + value[last:]
    if isinstance(value, list):
        return [substitute(v, values) for v in value]
    if isinstance(value, dict):
        return {k: substitute(v, values) for k, v in value.items()}
    return value


# Environment variables cannot hold NUL or lone surrogates; everything else can.
ENV_TEXT = gs.text(exclude_categories=["Cs"], exclude_characters=["\x00"])


class FakeDoppler:
    """Stands in for DopplerSDK, serving `entries` ({name: {"raw", "computed"}})
    for one project and config, and recording each construction."""

    PROJECT, CONFIG = "proj", "cfg"

    def __init__(self, entries=None, error=None):
        self.entries, self.error, self.tokens = ({} if entries is None else entries), error, []

    def __call__(self, access_token=""):
        self.tokens.append(access_token)
        return SimpleNamespace(secrets=SimpleNamespace(list=self._list))

    def _list(self, config, project):
        assert (project, config) == (self.PROJECT, self.CONFIG)
        if self.error:
            raise self.error
        return SimpleNamespace(secrets=self.entries)


@contextmanager
def environment(env=None, doppler=None):
    """Run with exactly `env` as the environment; with `doppler`, also a Doppler
    token, project and config, and `doppler` in place of the Doppler SDK."""
    env = dict(env or {})
    if doppler is not None:
        env |= {"DOPPLER_TOKEN": "dp.test", "DOPPLER_PROJECT": FakeDoppler.PROJECT, "DOPPLER_CONFIG": FakeDoppler.CONFIG}
    with mock.patch.dict(os.environ, env, clear=True), mock.patch("mcp_gateway.main.DopplerSDK", doppler or FakeDoppler()):
        yield
