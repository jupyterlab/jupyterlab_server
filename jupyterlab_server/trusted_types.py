# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

"""Content-Security-Policy headers for Trusted Types enforcement.

This module imports nothing from jupyterlab_server, so that other applications
(Notebook 7's page handlers, for example) can reuse it, and so that it could move
to jupyter_server unchanged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping

#: The values the Trusted Types setting accepts.
TRUSTED_TYPES_MODES = ("off", "report", "compatible", "strict")

#: Names of the Trusted Types policies the JupyterLab frontend creates. They go in the
#: ``trusted-types`` directive in the enforcing modes. The list belongs to the frontend:
#: an application that creates other policies passes its own list.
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

# tt-policy-name and tt-keyword in https://w3c.github.io/trusted-types/dist/spec/#trusted-types-csp-directive
_POLICY_NAME = re.compile(r"[A-Za-z0-9\-#=_/@.%]+|'allow-duplicates'|'none'|\*")

_logger = logging.getLogger(__name__)

# The admin headers already warned about, so a page load does not log the same warning again.
_warned: set[tuple[str, str]] = set()


def trusted_types_headers(
    mode: str,
    policy_names: Iterable[str],
    existing_headers: Mapping[str, str],
    log: logging.Logger | None = None,
) -> dict[str, str]:
    """Return the headers to set on a page for a Trusted Types mode.

    Parameters
    ----------
    mode : str
        One of :data:`TRUSTED_TYPES_MODES`.
    policy_names : iterable of str
        The names for the ``trusted-types`` directive in the ``compatible`` and
        ``strict`` modes, such as :data:`DEFAULT_TRUSTED_TYPES_POLICY_NAMES`.
    existing_headers : mapping
        The headers the response carries so far. Only ``Content-Security-Policy``
        and ``Content-Security-Policy-Report-Only`` are read, case-insensitively.
    log : logging.Logger, optional
        Where to warn when an existing header already has Trusted Types directives.

    Returns
    -------
    dict
        The complete value of each header to set, keyed by header name. It is empty
        when there is nothing to change.

    - ``off``: nothing.
    - ``report``: ``require-trusted-types-for 'script'`` in
      ``Content-Security-Policy-Report-Only``, appended to that header if it is set.
    - ``compatible`` and ``strict``: ``require-trusted-types-for 'script'`` and a
      ``trusted-types`` list of ``policy_names``, appended to
      ``Content-Security-Policy``. The two modes send the same header; they differ
      only in the frontend.

    A header that already has a ``require-trusted-types-for`` or ``trusted-types``
    directive is left as it is, and a warning is logged once for it.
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
            # The mode is left out of the message: CodeQL's name heuristics take
            # anything called "trusted" for a secret.
            (log or _logger).warning(
                "%s already has Trusted Types directives, so it is left unchanged "
                "by the Trusted Types setting: %s",
                name,
                current,
            )
        return {}

    return {name: append_directives(current, directives)}


def trusted_types_directive(policy_names: Iterable[str]) -> str:
    """Return the ``trusted-types`` directive that allows ``policy_names``.

    Names are kept in order and repeated names are dropped. A name that is not a
    valid policy name raises :class:`ValueError`, so it cannot add directives.
    """
    names = list(dict.fromkeys(policy_names))
    for policy_name in names:
        if not _POLICY_NAME.fullmatch(policy_name):
            msg = f"Invalid Trusted Types policy name: {policy_name!r}"
            raise ValueError(msg)
    return " ".join(["trusted-types", *(names or ["'none'"])])


def has_trusted_types_directives(policy: str) -> bool:
    """Whether a CSP header value has a ``require-trusted-types-for`` or
    ``trusted-types`` directive."""
    for directive in re.split(r"[;,]", policy):
        tokens = directive.split()
        if tokens and tokens[0].lower() in _TRUSTED_TYPES_DIRECTIVES:
            return True
    return False


def append_directives(policy: str | None, directives: str) -> str:
    """Append ``directives`` to a CSP header value, which may be empty or unset."""
    base = (policy or "").strip().rstrip(";").rstrip()
    return f"{base}; {directives}" if base else directives


def _get_header(headers: Mapping[str, str], name: str) -> str | None:
    """Get a header case-insensitively. The last match wins, as with tornado's
    ``set_header``."""
    value = None
    for key, item in headers.items():
        if key.lower() == name.lower():
            value = item
    return value
