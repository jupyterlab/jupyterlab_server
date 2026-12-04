# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

from jupyterlab_server import get_openapi_spec


def test_get_openapi_spec():
    assert "/lab/api/settings/{schema_name}" in get_openapi_spec() / "paths"
