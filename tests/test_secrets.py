"""`${NAME}` placeholders: substitution and where the values come from."""

import json

import hegel
import pytest
from hegel import generators as gs

from mcp_gateway.main import ConfigError, fill_secrets
from support import (
    ENV_TEXT,
    NAMES,
    FakeDoppler,
    environment,
    json_values,
    placeholder_names,
    substitute,
    text_with_placeholders,
)


def canonical(value):
    """JSON text, so that NaN compares equal to NaN and key order counts."""
    return json.dumps(value)


def computed(values):
    """Doppler entries for `values`; `raw` holds an unresolved reference."""
    return {name: {"raw": "${UNRESOLVED}", "computed": v} for name, v in values.items()}


@hegel.test(test_cases=2000)
def test_substitution_replaces_each_placeholder_in_string_values(tc):
    # Whatever the strings and secret values hold (quotes, backslashes, NUL,
    # lone surrogates, placeholder syntax), every ${NAME} in a string value is
    # replaced by its secret and nothing else changes, keys included.
    pool = tc.draw(gs.lists(NAMES, min_size=1, max_size=4, unique=True))
    strings = text_with_placeholders(gs.sampled_from(pool))
    config = tc.draw(json_values(strings))
    values = {name: tc.draw(gs.one_of(gs.text(min_size=1), strings.filter(bool))) for name in placeholder_names(config)}
    with environment(doppler=FakeDoppler(computed(values))):
        result = fill_secrets(config)
    assert canonical(result) == canonical(substitute(config, values))


@hegel.test(test_cases=1000)
def test_keys_are_never_substituted_or_required(tc):
    # A ${NAME} in an object key stays as written and need not resolve, so a
    # key can never turn into another server's name or into "mcpServers".
    key = tc.draw(text_with_placeholders(NAMES))
    value = tc.draw(gs.one_of(gs.integers(), gs.none(), gs.text().filter(lambda s: not placeholder_names(s))))
    with environment():
        assert fill_secrets({"mcpServers": {key: value}}) == {"mcpServers": {key: value}}


@hegel.test(test_cases=1000)
def test_secret_values_are_inserted_verbatim(tc):
    # A value is never expanded again, even when it looks like a placeholder
    # of another secret that is defined.
    a, b = tc.draw(gs.lists(NAMES, min_size=2, max_size=2, unique=True))
    value = tc.draw(text_with_placeholders(gs.just(b)).filter(bool))
    with environment(doppler=FakeDoppler(computed({a: value, b: "other"}))):
        assert fill_secrets({"k": "${" + a + "}"}) == {"k": value}


@hegel.test(test_cases=1000)
def test_config_without_placeholders_is_unchanged_and_doppler_unused(tc):
    config = tc.draw(json_values(text_with_placeholders(NAMES)))
    tc.assume(not placeholder_names(config))
    fake = FakeDoppler(error=AssertionError("Doppler contacted"))
    with environment(doppler=fake):
        result = fill_secrets(config)
    assert canonical(result) == canonical(config) and fake.tokens == []


# A Doppler entry: absent, or raw and computed each None, empty or a value.
MAYBE = gs.one_of(gs.none(), gs.just(""), gs.text(min_size=1))
ENTRY = gs.one_of(gs.none(), gs.fixed_dicts({"raw": MAYBE, "computed": MAYBE}))
ENV_VALUE = gs.one_of(gs.none(), gs.just(""), ENV_TEXT.filter(bool))


def expected_value(entry, env_value, token):
    """The README's rule: Doppler's secret (its computed value), else the
    environment variable; an empty value counts as missing."""
    doppler = entry["computed"] if token and entry is not None else None
    return doppler or env_value or None


@hegel.test(test_cases=2000)
def test_each_secret_resolves_by_the_documented_rule(tc):
    names = tc.draw(gs.lists(NAMES.filter(lambda n: not n.startswith("DOPPLER_")), min_size=1, max_size=5, unique=True))
    token = tc.draw(gs.booleans())
    entries = {n: tc.draw(ENTRY) for n in names}
    env = {n: tc.draw(ENV_VALUE) for n in names}
    expected = {n: expected_value(entries[n], env[n], token) for n in names}
    missing = sorted(n for n, v in expected.items() if v is None)
    config = {"mcpServers": {"s": {"headers": {n: "${" + n + "}" for n in names}}}}
    fake = FakeDoppler({n: e for n, e in entries.items() if e is not None})
    with environment({n: v for n, v in env.items() if v is not None}, doppler=fake if token else None):
        if missing:
            with pytest.raises(ConfigError) as error:
                fill_secrets(config)
            assert str(error.value).split(" not found in ")[0].split(", ") == missing
        else:
            assert fill_secrets(config)["mcpServers"]["s"]["headers"] == expected


@hegel.test(test_cases=1000)
def test_malformed_doppler_response_is_a_config_error(tc):
    # Whatever shape the response has, the result is a value or ConfigError,
    # never another exception that would escape main() as a traceback.
    name = tc.draw(NAMES)
    listed = tc.draw(json_values(gs.one_of(gs.text(), gs.just(name), gs.just("computed"))))
    fake = FakeDoppler(entries=listed)
    with environment(doppler=fake):
        try:
            result = fill_secrets({"k": "${" + name + "}"})
        except ConfigError:
            return
    assert isinstance(result["k"], str) and result["k"]


def test_doppler_token_without_project_or_config_is_refused():
    with environment({"DOPPLER_TOKEN": "dp.test", "DOPPLER_PROJECT": "proj"}):
        with pytest.raises(ConfigError, match="DOPPLER_PROJECT and DOPPLER_CONFIG"):
            fill_secrets({"k": "${A}"})


def test_doppler_failure_is_reported_with_the_config_it_read():
    with environment(doppler=FakeDoppler(error=RuntimeError("401 Invalid Auth token"))):
        with pytest.raises(ConfigError, match=r"reading Doppler proj/cfg: RuntimeError\('401 Invalid Auth token'\)"):
            fill_secrets({"k": "${A}"})


def test_missing_secret_without_token_names_the_token():
    with environment():
        with pytest.raises(ConfigError, match=r"^A not found in the environment \(DOPPLER_TOKEN is not set\)$"):
            fill_secrets({"k": "${A}"})
