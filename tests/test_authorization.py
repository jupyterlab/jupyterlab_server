# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

"""Test that the lab API handlers consult the server authorizer."""

import json
from typing import ClassVar

import pytest
from jupyter_server.auth.authorizer import Authorizer
from tornado.httpclient import HTTPClientError


class RecordingAuthorizer(Authorizer):
    """Records the authorization requests and denies the actions in `denied`."""

    denied: ClassVar[set[str]] = set()
    requests: ClassVar[list[tuple[str, str]]] = []

    def is_authorized(self, handler, user, action, resource):  # noqa: ARG002
        RecordingAuthorizer.requests.append((action, resource))
        return action not in RecordingAuthorizer.denied


@pytest.fixture
def jp_server_config():
    return {"ServerApp": {"authorizer_class": RecordingAuthorizer}}


@pytest.fixture(autouse=True)
def _reset_authorizer():
    RecordingAuthorizer.requests = []
    RecordingAuthorizer.denied = set()
    yield
    RecordingAuthorizer.denied = set()


workspace = json.dumps({"data": {}, "metadata": {"id": "new"}})
settings = json.dumps({"raw": "{}"})

# Method, path, body, and the action checked on the resource
REQUESTS = [
    ("GET", "lab/api/settings", None, "read", "jupyterlab:settings"),
    (
        "PUT",
        "lab/api/settings/@jupyterlab/shortcuts-extension:plugin",
        settings,
        "write",
        "jupyterlab:settings",
    ),
    ("GET", "lab/api/workspaces", None, "read", "jupyterlab:workspaces"),
    ("PUT", "lab/api/workspaces/new", workspace, "write", "jupyterlab:workspaces"),
    ("DELETE", "lab/api/workspaces/foo", None, "write", "jupyterlab:workspaces"),
    (
        "GET",
        "lab/api/listings/@jupyterlab/extensionmanager-extension/listings.json",
        None,
        "read",
        "jupyterlab:listings",
    ),
    ("GET", "lab/api/translations", None, "read", "jupyterlab:translations"),
    ("GET", "lab/api/licenses/", None, "read", "jupyterlab:licenses"),
]


@pytest.mark.parametrize("denied", ["read", "write"])
@pytest.mark.parametrize("method, path, body, action, resource", REQUESTS)
async def test_authorizer_is_consulted(
    jp_fetch, labserverapp, denied, method, path, body, action, resource
):
    RecordingAuthorizer.denied = {denied}
    request = jp_fetch(path, method=method, body=body)
    if action == denied:
        with pytest.raises(HTTPClientError) as e:
            await request
        assert e.value.code == 403
    else:
        response = await request
        assert response.code in (200, 204)
    assert RecordingAuthorizer.requests == [(action, resource)]
