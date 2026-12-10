# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

"""CSP headers for Trusted Types. Imports nothing from jupyterlab_server."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping

TRUSTED_TYPES_MODES = ("off", "report", "compatible", "strict")

#: Policies the JupyterLab frontend creates.
DEFAULT_TRUSTED_TYPES_POLICY_NAMES = (
    "default",
    "jupyterlab-loader",
    "jupyterlab-webpack",
    "jupyterlab-sanitizer",
    "jupyterlab-trusted-output",
    "jupyterlab-icons",
    "fast-html",
    "dompurify",
)

CSP_HEADER = "Content-Security-Policy"
CSP_REPORT_ONLY_HEADER = "Content-Security-Policy-Report-Only"

REQUIRE_TRUSTED_TYPES = "require-trusted-types-for 'script'"

_TRUSTED_TYPES_DIRECTIVES = frozenset({"require-trusted-types-for", "trusted-types"})

# https://w3c.github.io/trusted-types/dist/spec/#trusted-types-csp-directive
_POLICY_NAME = re.compile(r"[A-Za-z0-9\-#=_/@.%]+|'allow-duplicates'|'none'|\*")

_logger = logging.getLogger(__name__)

# Warn once per header value.
_warned: set[tuple[str, str]] = set()


def trusted_types_headers(
    mode: str,
    policy_names: Iterable[str],
    existing_headers: Mapping[str, str],
    log: logging.Logger | None = None,
) -> dict[str, str]:
    """Return the CSP headers to set for ``mode``, appended to ``existing_headers``.

    A header that already has Trusted Types directives is left alone, with a warning.
    """
    if mode not in TRUSTED_TYPES_MODES:
        msg = f"Unknown Trusted Types mode {mode!r}, expected one of {TRUSTED_TYPES_MODES}"
        raise ValueError(msg)
    if mode == "off":
        return {}

    if mode == "report":
        name = CSP_REPORT_ONLY_HEADER
        directives = REQUIRE_TRUSTED_TYPES
    else:
        name = CSP_HEADER
        directives = f"{REQUIRE_TRUSTED_TYPES}; {trusted_types_directive(policy_names)}"

    current = _get_header(existing_headers, name)
    if current is not None and has_trusted_types_directives(current):
        if (name, current) not in _warned:
            _warned.add((name, current))
            # Don't log the mode: CodeQL flags it as a secret.
            (log or _logger).warning(
                "%s already has Trusted Types directives, left unchanged: %s",
                name,
                current,
            )
        return {}

    return {name: append_directives(current, directives)}


def trusted_types_directive(policy_names: Iterable[str]) -> str:
    """Return a ``trusted-types`` directive for ``policy_names``."""
    names = list(dict.fromkeys(policy_names))
    for policy_name in names:
        if not _POLICY_NAME.fullmatch(policy_name):
            msg = f"Invalid Trusted Types policy name: {policy_name!r}"
            raise ValueError(msg)
    return " ".join(["trusted-types", *(names or ["'none'"])])


def has_trusted_types_directives(policy: str) -> bool:
    """Whether a CSP value has Trusted Types directives."""
    for directive in re.split(r"[;,]", policy):
        tokens = directive.split()
        if tokens and tokens[0].lower() in _TRUSTED_TYPES_DIRECTIVES:
            return True
    return False


def append_directives(policy: str | None, directives: str) -> str:
    """Append ``directives`` to a CSP value."""
    base = (policy or "").strip().rstrip(";").rstrip()
    return f"{base}; {directives}" if base else directives


def _get_header(headers: Mapping[str, str], name: str) -> str | None:
    """Case-insensitive header lookup; the last match wins."""
    value = None
    for key, item in headers.items():
        if key.lower() == name.lower():
            value = item
    return value
