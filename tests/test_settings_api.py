# Copyright (c) Jupyter Development Team.
# Distributed under the terms of the Modified BSD License.

"""Test the Settings service API.
"""
import json
from pathlib import Path

import json5  # type:ignore
import pytest
from strict_rfc3339 import rfc3339_to_timestamp  # type:ignore
from tornado.httpclient import HTTPClientError

from jupyterlab_server.test_utils import big_unicode_string, expected_http_error, validate_request


async def test_get_settings_overrides_dicts(jp_fetch, labserverapp):
    # Check that values that are dictionaries in overrides.json are
    # merged with the schema.
    id = "@jupyterlab/apputils-extension:themes"
    r = await jp_fetch("lab", "api", "settings", id)
    validate_request(r)
    res = r.body.decode()
    data = json.loads(res)
    assert data["id"] == id
    schema = data["schema"]
    # Check that overrides.json file is respected.
    assert schema["properties"]["codeCellConfig"]["default"]["lineNumbers"] is True
    assert len(schema["properties"]["codeCellConfig"]["default"]) == 15


@pytest.mark.parametrize("ext", ["json", "json5"])
async def test_get_settings_overrides_d_dicts(
    jp_fetch, jp_serverapp, make_labserver_extension_app, ext
):
    # Check that values that are dictionaries in overrides.d/*.json are
    # merged with the schema.
    labserverapp = make_labserver_extension_app()
    labserverapp._link_jupyter_server_extension(jp_serverapp)
    id = "@jupyterlab/apputils-extension:themes"
    overrides_d = Path(labserverapp.app_settings_dir) / "overrides.d"
    overrides_d.mkdir(exist_ok=True, parents=True)
    for i in range(10):
        text = json.dumps({id: {"codeCellConfig": {"cursorBlinkRate": 530 + i}}})
        if ext == "json5":
            text += "\n// a comment"
        (overrides_d / f"foo-{i}.{ext}").write_text(text, encoding="utf-8")
    # Initialize labserverapp only after the overrides were created
    labserverapp.initialize()
    r = await jp_fetch("lab", "api", "settings", id)
    validate_request(r)
    res = r.body.decode()
    data = json.loads(res)
    assert data["id"] == id
    schema = data["schema"]
    # Check that the last overrides.d/*.json file is respected.
    assert schema["properties"]["codeCellConfig"]["default"]["cursorBlinkRate"] == 539


@pytest.mark.parametrize("ext", ["json", "json5"])
async def test_get_settings_overrides_null(
    jp_fetch, jp_serverapp, make_labserver_extension_app, ext
):
    labserverapp = make_labserver_extension_app()
    labserverapp._link_jupyter_server_extension(jp_serverapp)
    themes_id = "@jupyterlab/apputils-extension:themes"
    federated_id = "@jupyterlab/apputils-extension-federated:themes"
    overrides_d = Path(labserverapp.app_settings_dir) / "overrides.d"
    overrides_d.mkdir(exist_ok=True, parents=True)
    # Set non-null overrides in overrides.d, then override with null in overrides.{ext}.
    # markdownCellConfig covers the reverse order: null first, then an object.
    (overrides_d / f"foo-0.{ext}").write_text(
        json.dumps(
            {
                themes_id: {
                    "theme": "Custom Theme",
                    "codeCellConfig": {"cursorBlinkRate": 600},
                    "markdownCellConfig": None,
                },
                federated_id: {
                    "codeCellConfig": {"cursorBlinkRate": 600},
                },
            }
        ),
        encoding="utf-8",
    )
    overrides_file = Path(labserverapp.app_settings_dir) / f"overrides.{ext}"
    overrides_file.write_text(
        json.dumps(
            {
                themes_id: {
                    "theme": None,
                    "codeCellConfig": {"cursorBlinkRate": None},
                    "markdownCellConfig": {"cursorBlinkRate": 700},
                },
                federated_id: {
                    "codeCellConfig": None,
                },
            }
        ),
        encoding="utf-8",
    )
    labserverapp.initialize()

    r = await jp_fetch("lab", "api", "settings", themes_id)
    validate_request(r)
    data = json.loads(r.body.decode())
    assert data["id"] == themes_id
    schema = data["schema"]
    assert schema["properties"]["theme"]["default"] is None
    assert schema["properties"]["codeCellConfig"]["default"]["cursorBlinkRate"] is None
    assert schema["properties"]["codeCellConfig"]["default"]["tabSize"] == 4
    assert schema["properties"]["markdownCellConfig"]["default"] == {"cursorBlinkRate": 700}

    r = await jp_fetch("lab", "api", "settings", federated_id)
    validate_request(r)
    federated_data = json.loads(r.body.decode())
    assert federated_data["schema"]["properties"]["codeCellConfig"]["default"] is None


async def test_get_settings(jp_fetch, labserverapp):
    id = "@jupyterlab/apputils-extension:themes"
    r = await jp_fetch("lab", "api", "settings", id)
    validate_request(r)
    res = r.body.decode()
    data = json.loads(res)
    assert data["id"] == id
    schema = data["schema"]
    # Check that overrides.json file is respected.
    assert schema["properties"]["theme"]["default"] == "JupyterLab Dark"
    assert "raw" in res


async def test_get_federated(jp_fetch, labserverapp):
    id = "@jupyterlab/apputils-extension-federated:themes"
    r = await jp_fetch("lab", "api", "settings", id)
    validate_request(r)
    res = r.body.decode()
    assert "raw" in res


async def test_get_bad(jp_fetch, labserverapp):
    with pytest.raises(HTTPClientError) as e:
        await jp_fetch("foo")
    assert expected_http_error(e, 404)


async def test_listing(jp_fetch, labserverapp):
    ids = [
        "@jupyterlab/apputils-extension:themes",
        "@jupyterlab/apputils-extension-federated:themes",
        "@jupyterlab/codemirror-extension:commands",
        "@jupyterlab/codemirror-extension-federated:commands",
        "@jupyterlab/shortcuts-extension:plugin",
        "@jupyterlab/translation-extension:plugin",
        "@jupyterlab/unicode-extension:plugin",
    ]
    versions = ["N/A", "N/A", "test-version"]
    r = await jp_fetch("lab", "api", "settings/")
    validate_request(r)
    res = r.body.decode()
    response = json.loads(res)
    response_ids = [item["id"] for item in response["settings"]]
    response_schemas = [item["schema"] for item in response["settings"]]
    response_versions = [item["version"] for item in response["settings"]]
    assert set(response_ids) == set(ids)
    assert all(response_schemas)
    assert set(response_versions) == set(versions)
    last_modifieds = [item["last_modified"] for item in response["settings"]]
    createds = [item["created"] for item in response["settings"]]
    assert {None} == set(last_modifieds + createds)


async def test_listing_ids(jp_fetch, labserverapp):
    ids = [
        "@jupyterlab/apputils-extension:themes",
        "@jupyterlab/apputils-extension-federated:themes",
        "@jupyterlab/codemirror-extension:commands",
        "@jupyterlab/codemirror-extension-federated:commands",
        "@jupyterlab/shortcuts-extension:plugin",
        "@jupyterlab/translation-extension:plugin",
        "@jupyterlab/unicode-extension:plugin",
    ]
    r = await jp_fetch("lab", "api", "settings/", params={"ids_only": "true"})
    validate_request(r)
    res = r.body.decode()
    response = json.loads(res)
    response_ids = [item["id"] for item in response["settings"]]
    # Checks the IDs list is correct
    assert set(response_ids) == set(ids)

    # Checks there is only the 'id' key in each item
    assert all(
        (len(item.keys()) == 1 and next(iter(item.keys())) == "id") for item in response["settings"]
    )


async def test_patch(jp_fetch, labserverapp):
    id = "@jupyterlab/shortcuts-extension:plugin"

    r = await jp_fetch(
        "lab", "api", "settings", id, method="PUT", body=json.dumps(dict(raw=json5.dumps(dict())))
    )
    validate_request(r)

    r = await jp_fetch(
        "lab",
        "api",
        "settings",
        id,
        method="GET",
    )
    validate_request(r)
    data = json.loads(r.body.decode())
    first_created = rfc3339_to_timestamp(data["created"])
    first_modified = rfc3339_to_timestamp(data["last_modified"])

    r = await jp_fetch(
        "lab", "api", "settings", id, method="PUT", body=json.dumps(dict(raw=json5.dumps(dict())))
    )
    validate_request(r)

    r = await jp_fetch(
        "lab",
        "api",
        "settings",
        id,
        method="GET",
    )
    validate_request(r)
    data = json.loads(r.body.decode())
    second_created = rfc3339_to_timestamp(data["created"])
    second_modified = rfc3339_to_timestamp(data["last_modified"])

    assert first_created <= second_created
    assert first_modified < second_modified

    r = await jp_fetch(
        "lab",
        "api",
        "settings/",
        method="GET",
    )
    validate_request(r)
    data = json.loads(r.body.decode())
    listing = data["settings"]
    list_data = next(item for item in listing if item["id"] == id)
    # TODO(@echarles) Check this...


#    assert list_data['created'] == data['created']
#    assert list_data['last_modified'] == data['last_modified']


async def test_patch_unicode(jp_fetch, labserverapp):
    id = "@jupyterlab/unicode-extension:plugin"
    settings = dict(comment=big_unicode_string[::-1])
    payload = dict(raw=json5.dumps(settings))

    r = await jp_fetch("lab", "api", "settings", id, method="PUT", body=json.dumps(payload))
    validate_request(r)

    r = await jp_fetch(
        "lab",
        "api",
        "settings",
        id,
        method="GET",
    )
    validate_request(r)
    data = json.loads(r.body.decode())
    assert data["settings"]["comment"] == big_unicode_string[::-1]


async def test_patch_wrong_id(jp_fetch, labserverapp):
    with pytest.raises(HTTPClientError) as e:
        await jp_fetch("foo", method="PUT", body=json.dumps(dict(raw=json5.dumps(dict()))))
    assert expected_http_error(e, 404)


async def test_patch_bad_data(jp_fetch, labserverapp):
    with pytest.raises(HTTPClientError) as e:
        settings = dict(keyMap=10)
        payload = dict(raw=json5.dumps(settings))
        await jp_fetch("foo", method="PUT", body=json.dumps(payload))
    assert expected_http_error(e, 404)


async def test_patch_invalid_payload_format(jp_fetch, labserverapp):
    id = "@jupyterlab/apputils-extension:themes"

    with pytest.raises(HTTPClientError) as e:
        settings = dict(keyMap=10)
        payload = dict(foo=json5.dumps(settings))
        await jp_fetch("lab", "api", "settings", id, method="PUT", body=json.dumps(payload))
    assert expected_http_error(e, 400)


async def test_patch_invalid_json(jp_fetch, labserverapp):
    id = "@jupyterlab/apputils-extension:themes"

    with pytest.raises(HTTPClientError) as e:
        payload_str = "eh"
        await jp_fetch("lab", "api", "settings", id, method="PUT", body=json.dumps(payload_str))
    assert expected_http_error(e, 400)
