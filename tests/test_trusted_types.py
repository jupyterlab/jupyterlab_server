# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

"""Tests for the Trusted Types setting and its headers."""

import ast
import copy
import json
import logging
from pathlib import Path

import pytest
from jupyter_server.utils import url_path_join
from traitlets import TraitError
from traitlets.config import Config

from jupyterlab_server import LabServerApp, pytest_plugin
from jupyterlab_server import handlers as handlers_module
from jupyterlab_server import trusted_types as tt_module
from jupyterlab_server.trusted_types import (
    CSP_HEADER,
    CSP_REPORT_ONLY_HEADER,
    DEFAULT_TRUSTED_TYPES_POLICY_NAMES,
    trusted_types_directive,
    trusted_types_headers,
)

from .test_labapp import extract_page_config

REQUIRE = "require-trusted-types-for 'script'"
ENFORCE = f"{REQUIRE}; trusted-types {' '.join(DEFAULT_TRUSTED_TYPES_POLICY_NAMES)}"
MODES = ["off", "report", "compatible", "strict"]
PAGES = {
    "lab": ("lab",),
    "not-found": ("lab", "no", "such", "page"),
}
ADMIN_CSP = "default-src 'self'; frame-ancestors 'none';"
ADMIN_REPORT_ONLY = "script-src 'self'; report-uri /csp-reports"


@pytest.fixture(autouse=True)
def _reset_warnings():
    tt_module._warned.clear()
    yield
    tt_module._warned.clear()


@pytest.fixture
def tornado_settings(request):
    # page_config_data is updated in place by the handler: give each test its own copy.
    return copy.deepcopy(getattr(request, "param", {}))


@pytest.fixture
def jp_server_config(jp_server_config, tornado_settings):
    jp_server_config.ServerApp.tornado_settings = tornado_settings
    return jp_server_config


@pytest.fixture
def trusted_types(request):
    return getattr(request, "param", "off")


@pytest.fixture
def app_class():
    return LabServerApp


@pytest.fixture
def lab_app(jp_serverapp, make_labserver_extension_app, app_class, trusted_types, monkeypatch):
    """The labserverapp fixture, with a Trusted Types mode and an app class."""
    monkeypatch.setattr(pytest_plugin, "LabServerApp", app_class)
    app = make_labserver_extension_app()
    assert type(app) is app_class
    app.trusted_types = trusted_types
    app._link_jupyter_server_extension(jp_serverapp)
    app.initialize()
    return app


@pytest.fixture
def default_csp(jp_base_url):
    """The Content-Security-Policy that jupyter_server sends by default."""
    return f"frame-ancestors 'self'; report-uri {url_path_join(jp_base_url, 'api/security/csp-report')}"


class RecordsHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def server_log(lab_app):
    """Capture the log that lab handlers write to: the extension app's, which does not propagate."""
    handler = RecordsHandler()
    logger = lab_app.log
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)


def tt_warnings(handler):
    return [r for r in handler.records if "Trusted Types" in r.getMessage()]


async def fetch_page(jp_fetch, page="lab"):
    r = await jp_fetch(*PAGES[page])
    assert r.code == 200
    page_config = extract_page_config(r.body.decode())
    if page == "not-found":
        assert page_config["notFoundUrl"].endswith("/lab/no/such/page")
    else:
        assert "notFoundUrl" not in page_config
    return r.headers, page_config


# -----------------------------------------------------------------------------
# The setting, on the lab page and the not-found page
# -----------------------------------------------------------------------------


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", MODES, indirect=True)
async def test_modes(lab_app, jp_fetch, default_csp, trusted_types, page):
    headers, page_config = await fetch_page(jp_fetch, page)

    if trusted_types == "off":
        assert "trustedTypes" not in page_config
    else:
        assert page_config["trustedTypes"] == trusted_types

    assert headers.get_list(CSP_HEADER) == [
        f"{default_csp}; {ENFORCE}" if trusted_types in ("compatible", "strict") else default_csp
    ]
    if trusted_types == "report":
        assert headers.get_list(CSP_REPORT_ONLY_HEADER) == [REQUIRE]
    else:
        assert CSP_REPORT_ONLY_HEADER not in headers


@pytest.mark.parametrize(
    "tornado_settings",
    [
        {},
        {"headers": {CSP_HEADER: ADMIN_CSP, CSP_REPORT_ONLY_HEADER: ADMIN_REPORT_ONLY}},
        {"headers": {CSP_HEADER: f"{REQUIRE}; trusted-types a b"}},
    ],
    indirect=True,
)
@pytest.mark.parametrize("page", PAGES)
async def test_off_changes_nothing(
    lab_app, jp_fetch, monkeypatch, default_csp, tornado_settings, page
):
    """In "off", the headers are those jupyter_server sends, as on main.

    test_labapp.py::test_page_config checks the whole page config in "off".
    """

    def fail(*args, **kwargs):
        raise AssertionError

    monkeypatch.setattr(handlers_module, "trusted_types_headers", fail)
    headers, page_config = await fetch_page(jp_fetch, page)

    admin = tornado_settings.get("headers", {})
    assert headers.get_list(CSP_HEADER) == [admin.get(CSP_HEADER, default_csp)]
    if CSP_REPORT_ONLY_HEADER in admin:
        assert headers.get_list(CSP_REPORT_ONLY_HEADER) == [admin[CSP_REPORT_ONLY_HEADER]]
    else:
        assert CSP_REPORT_ONLY_HEADER not in headers
    assert "trustedTypes" not in page_config


@pytest.mark.parametrize("trusted_types", ["compatible"], indirect=True)
@pytest.mark.parametrize(
    "path",
    [
        ("lab", "tree", "some", "notebook.ipynb"),
        ("lab", "workspaces", "foo"),
        ("lab", "workspaces", "foo", "tree", "notebook.ipynb"),
        ("doc",),
        ("doc", "tree", "notebook.ipynb"),
    ],
)
async def test_other_lab_pages(lab_app, jp_fetch, default_csp, path):
    r = await jp_fetch(*path)
    assert r.code == 200
    assert extract_page_config(r.body.decode())["trustedTypes"] == "compatible"
    assert r.headers[CSP_HEADER] == f"{default_csp}; {ENFORCE}"


@pytest.mark.parametrize("trusted_types", ["compatible"], indirect=True)
async def test_api_handlers_unchanged(lab_app, jp_fetch):
    r = await jp_fetch("lab", "api", "settings")
    assert r.code == 200
    assert "trusted-types" not in r.headers[CSP_HEADER]


# -----------------------------------------------------------------------------
# An admin's own headers
# -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tornado_settings", [{"headers": {CSP_HEADER: ADMIN_CSP}}], indirect=True
)
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", MODES, indirect=True)
async def test_admin_csp_is_appended_to(lab_app, jp_fetch, trusted_types, page):
    headers, _ = await fetch_page(jp_fetch, page)
    if trusted_types in ("compatible", "strict"):
        assert headers[CSP_HEADER] == f"default-src 'self'; frame-ancestors 'none'; {ENFORCE}"
    else:
        assert headers[CSP_HEADER] == ADMIN_CSP


ADMIN_TT_CSP = "default-src 'self'; Trusted-Types my-policy; require-trusted-types-for 'script'"


@pytest.mark.parametrize(
    "tornado_settings", [{"headers": {CSP_HEADER: ADMIN_TT_CSP}}], indirect=True
)
@pytest.mark.parametrize("trusted_types", ["compatible", "strict"], indirect=True)
async def test_admin_csp_with_trusted_types_is_left_alone(
    lab_app, jp_fetch, server_log, trusted_types
):
    for page in ["lab", "not-found", "lab"]:
        headers, page_config = await fetch_page(jp_fetch, page)
        assert headers.get_list(CSP_HEADER) == [ADMIN_TT_CSP]
        assert page_config["trustedTypes"] == trusted_types

    warnings = tt_warnings(server_log)
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    assert "left unchanged" in warnings[0].getMessage()


@pytest.mark.parametrize(
    "tornado_settings",
    [{"headers": {CSP_HEADER: ADMIN_CSP, CSP_REPORT_ONLY_HEADER: ADMIN_REPORT_ONLY}}],
    indirect=True,
)
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", ["report"], indirect=True)
async def test_admin_report_only_is_appended_to(lab_app, jp_fetch, page):
    headers, _ = await fetch_page(jp_fetch, page)
    assert headers.get_list(CSP_HEADER) == [ADMIN_CSP]
    assert headers.get_list(CSP_REPORT_ONLY_HEADER) == [f"{ADMIN_REPORT_ONLY}; {REQUIRE}"]


@pytest.mark.parametrize(
    "tornado_settings",
    # What JupyterLab's Galata tests set today.
    [{"headers": {CSP_REPORT_ONLY_HEADER: REQUIRE}}],
    indirect=True,
)
@pytest.mark.parametrize("trusted_types", ["report"], indirect=True)
async def test_admin_report_only_with_trusted_types_is_left_alone(lab_app, jp_fetch, server_log):
    headers, _ = await fetch_page(jp_fetch)
    assert headers.get_list(CSP_REPORT_ONLY_HEADER) == [REQUIRE]
    assert len(tt_warnings(server_log)) == 1


# -----------------------------------------------------------------------------
# page_config.json, page_config_hook and page_config_data
# -----------------------------------------------------------------------------


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", MODES, indirect=True)
async def test_page_config_json_cannot_change_mode(
    lab_app, jp_fetch, app_settings_dir, default_csp, trusted_types, page
):
    other = "off" if trusted_types == "compatible" else "compatible"
    Path(app_settings_dir, "page_config.json").write_text(json.dumps({"trustedTypes": other}))

    headers, page_config = await fetch_page(jp_fetch, page)

    if trusted_types == "off":
        # Left alone in "off", as before this setting existed; no header either way.
        assert page_config["trustedTypes"] == other
        assert headers[CSP_HEADER] == default_csp
        assert CSP_REPORT_ONLY_HEADER not in headers
    else:
        assert page_config["trustedTypes"] == trusted_types
        assert (CSP_REPORT_ONLY_HEADER in headers) == (trusted_types == "report")
        assert (ENFORCE in headers[CSP_HEADER]) == (trusted_types in ("compatible", "strict"))


def change_trusted_types_hook(handler, page_config):
    # Return a new dict, as a hook may.
    return {**page_config, "trustedTypes": "strict"}


@pytest.mark.parametrize(
    "tornado_settings", [{"page_config_hook": change_trusted_types_hook}], indirect=True
)
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", ["report", "compatible"], indirect=True)
async def test_page_config_hook_cannot_change_mode(
    lab_app, jp_fetch, default_csp, trusted_types, page
):
    headers, page_config = await fetch_page(jp_fetch, page)
    assert page_config["trustedTypes"] == trusted_types
    if trusted_types == "report":
        assert headers[CSP_HEADER] == default_csp
        assert headers[CSP_REPORT_ONLY_HEADER] == REQUIRE
    else:
        assert headers[CSP_HEADER] == f"{default_csp}; {ENFORCE}"
        assert CSP_REPORT_ONLY_HEADER not in headers


# What JupyterLab's tests can do until they can use the setting: pass trustedTypes in
# page_config_data and set the header by hand.
WORKAROUND_CSP = f"frame-ancestors 'self'; {REQUIRE}; trusted-types default"
WORKAROUND = {
    "page_config_data": {"trustedTypes": "strict"},
    "headers": {CSP_HEADER: WORKAROUND_CSP},
}


@pytest.mark.parametrize("tornado_settings", [WORKAROUND], indirect=True)
@pytest.mark.parametrize("page", PAGES)
async def test_page_config_data_workaround_in_off_mode(lab_app, jp_fetch, server_log, page):
    for _ in range(2):
        headers, page_config = await fetch_page(jp_fetch, page)
        assert page_config["trustedTypes"] == "strict"
        assert headers.get_list(CSP_HEADER) == [WORKAROUND_CSP]
        assert CSP_REPORT_ONLY_HEADER not in headers
    assert tt_warnings(server_log) == []


@pytest.mark.parametrize("tornado_settings", [WORKAROUND], indirect=True)
@pytest.mark.parametrize("trusted_types", ["compatible"], indirect=True)
async def test_setting_wins_over_page_config_data(lab_app, jp_fetch):
    headers, page_config = await fetch_page(jp_fetch)
    assert page_config["trustedTypes"] == "compatible"
    # The hand-written header already has Trusted Types directives.
    assert headers.get_list(CSP_HEADER) == [WORKAROUND_CSP]


# -----------------------------------------------------------------------------
# Policy names and configuration
# -----------------------------------------------------------------------------


class CustomPolicyNamesApp(LabServerApp):
    trusted_types_policy_names = (*DEFAULT_TRUSTED_TYPES_POLICY_NAMES, "my-extension")


@pytest.mark.parametrize("app_class", [CustomPolicyNamesApp])
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("trusted_types", ["compatible", "strict"], indirect=True)
async def test_subclass_policy_names(lab_app, jp_fetch, default_csp, page):
    headers, page_config = await fetch_page(jp_fetch, page)
    assert headers[CSP_HEADER] == f"{default_csp}; {ENFORCE} my-extension"
    # The names are for the header only.
    assert not any("olicyNames" in key for key in page_config)


def test_policy_names_are_not_configurable():
    assert "trusted_types_policy_names" not in LabServerApp.class_trait_names()
    assert LabServerApp.trusted_types_policy_names == DEFAULT_TRUSTED_TYPES_POLICY_NAMES


@pytest.mark.parametrize("mode", MODES)
def test_setting_from_config(mode):
    app = LabServerApp(config=Config({"LabServerApp": {"trusted_types": mode}}))
    assert app.trusted_types == mode


def test_setting_defaults_to_off():
    assert LabServerApp().trusted_types == "off"


def test_setting_rejects_unknown_mode():
    with pytest.raises(TraitError):
        LabServerApp(trusted_types="enforce")


def test_setting_help_lists_every_mode():
    help_text = LabServerApp.class_traits()["trusted_types"].help
    for mode in MODES:
        assert f"- ``{mode}``:" in help_text


# -----------------------------------------------------------------------------
# The helper on its own
# -----------------------------------------------------------------------------

JUPYTER_CSP = "frame-ancestors 'self'; report-uri /api/security/csp-report"


@pytest.mark.parametrize(
    "existing",
    [{}, {CSP_HEADER: JUPYTER_CSP}, {CSP_HEADER: ADMIN_TT_CSP, CSP_REPORT_ONLY_HEADER: REQUIRE}],
)
def test_helper_off(existing):
    assert trusted_types_headers("off", DEFAULT_TRUSTED_TYPES_POLICY_NAMES, existing) == {}


def test_helper_unknown_mode():
    with pytest.raises(ValueError, match="enforce"):
        trusted_types_headers("enforce", [], {})


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        ({}, REQUIRE),
        ({CSP_HEADER: JUPYTER_CSP}, REQUIRE),
        ({CSP_REPORT_ONLY_HEADER: ""}, REQUIRE),
        ({CSP_REPORT_ONLY_HEADER: "default-src 'self'"}, f"default-src 'self'; {REQUIRE}"),
        ({CSP_REPORT_ONLY_HEADER: "default-src 'self' ; "}, f"default-src 'self'; {REQUIRE}"),
        ({"content-security-policy-report-only": "img-src *"}, f"img-src *; {REQUIRE}"),
    ],
)
def test_helper_report(existing, expected):
    assert trusted_types_headers("report", ["ignored"], existing) == {
        CSP_REPORT_ONLY_HEADER: expected
    }


@pytest.mark.parametrize("mode", ["compatible", "strict"])
@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        ({}, ENFORCE),
        ({CSP_HEADER: ""}, ENFORCE),
        ({CSP_HEADER: JUPYTER_CSP}, f"{JUPYTER_CSP}; {ENFORCE}"),
        ({CSP_HEADER: ADMIN_CSP}, f"default-src 'self'; frame-ancestors 'none'; {ENFORCE}"),
        # A report-only header is not the enforcing one.
        ({CSP_REPORT_ONLY_HEADER: REQUIRE}, ENFORCE),
        # Not a Trusted Types directive, only a URL that looks like one.
        (
            {CSP_HEADER: "report-uri /trusted-types/require-trusted-types-for"},
            f"report-uri /trusted-types/require-trusted-types-for; {ENFORCE}",
        ),
        ({"CONTENT-SECURITY-POLICY": "img-src *"}, f"img-src *; {ENFORCE}"),
    ],
)
def test_helper_enforcing(mode, existing, expected):
    headers = trusted_types_headers(mode, DEFAULT_TRUSTED_TYPES_POLICY_NAMES, existing)
    assert headers == {CSP_HEADER: expected}


@pytest.mark.parametrize(
    ("mode", "existing"),
    [
        ("compatible", {CSP_HEADER: ADMIN_TT_CSP}),
        ("strict", {CSP_HEADER: "trusted-types foo"}),
        ("strict", {CSP_HEADER: "REQUIRE-TRUSTED-TYPES-FOR 'script'"}),
        # A second policy in the same header, after a comma.
        ("compatible", {CSP_HEADER: "default-src 'self', trusted-types 'none'"}),
        ("report", {CSP_REPORT_ONLY_HEADER: f"img-src *; {REQUIRE}"}),
    ],
)
def test_helper_leaves_trusted_types_headers_alone(mode, existing, caplog):
    log = logging.getLogger("test_trusted_types")
    for _ in range(3):
        assert trusted_types_headers(mode, ["default"], existing, log=log) == {}
    records = [r for r in caplog.records if r.name == "test_trusted_types"]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert next(iter(existing.values())) in records[0].getMessage()


def test_helper_warns_through_module_logger_by_default(caplog):
    assert trusted_types_headers("strict", ["default"], {CSP_HEADER: "trusted-types a"}) == {}
    assert [r.name for r in caplog.records] == ["jupyterlab_server.trusted_types"]


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["default"], "trusted-types default"),
        (["a", "b", "a"], "trusted-types a b"),
        ([], "trusted-types 'none'"),
        (iter(["x-y_z/1@2.3%4#5=6"]), "trusted-types x-y_z/1@2.3%4#5=6"),
        (["default", "'allow-duplicates'"], "trusted-types default 'allow-duplicates'"),
        (["*"], "trusted-types *"),
    ],
)
def test_policy_directive(names, expected):
    assert trusted_types_directive(names) == expected


@pytest.mark.parametrize(
    "name", ["", "a b", "a;", "a; script-src *", "a,b", "a\r\nX-Injected: 1", "'self'"]
)
def test_policy_directive_rejects_invalid_names(name):
    with pytest.raises(ValueError, match="Invalid Trusted Types policy name"):
        trusted_types_directive(["default", name])
    with pytest.raises(ValueError, match="Invalid Trusted Types policy name"):
        trusted_types_headers("strict", ["default", name], {})


def test_helper_imports_nothing_from_jupyterlab_server():
    """The helper module could move to jupyter_server unchanged."""
    tree = ast.parse(Path(tt_module.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            assert not (node.module or "").startswith("jupyterlab_server")
        elif isinstance(node, ast.Import):
            assert not any(alias.name.startswith("jupyterlab_server") for alias in node.names)
