import asyncio
import io
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from pdd import Settings, load_settings
from pdd.api import create_app
from pdd.cli import main
from pdd.mcp_server import create_mcp
from pdd.models import ConfigurationError, Conflict, InvalidInput, ProviderError, TooLarge
from pdd.service import parse_metadata


def test_file_round_trip_and_atomic_destination(driver, tmp_path, monkeypatch):
    destination = tmp_path / "output.tsv"
    uploaded = driver.upload(
        io.BytesIO(b"a\tb\n"), name="sample.tsv", metadata={"fields": ["a", "b"]}
    )
    assert driver.describe(uploaded.id).metadata == {"fields": ["a", "b"]}
    assert driver.download_path(uploaded.id, destination).id == uploaded.id
    assert destination.read_bytes() == b"a\tb\n"
    with pytest.raises(Conflict):
        driver.download_path(uploaded.id, destination)

    def interrupted(file_id, target):
        target.write(b"partial")
        raise ProviderError("interrupted")

    monkeypatch.setattr(driver.provider, "download", interrupted)
    with pytest.raises(ProviderError):
        driver.download_path(uploaded.id, destination, overwrite=True)
    assert destination.read_bytes() == b"a\tb\n"
    assert list(tmp_path.iterdir()) == [destination]


@pytest.mark.parametrize("text", ["[]", '{"x":NaN}', '{"x":"\\ud800"}', b"\xff"])
def test_invalid_metadata(text):
    with pytest.raises(InvalidInput):
        parse_metadata(text, 100)


def test_validation_precedes_upload(driver):
    driver.settings.max_upload_bytes = 2
    with pytest.raises(TooLarge):
        driver.upload(io.BytesIO(b"abc"), name="file.txt")
    with pytest.raises(InvalidInput):
        driver.upload(io.BytesIO(b"ab"), name="../file.txt")
    with pytest.raises(InvalidInput):
        driver.list_files(page_size=101)
    with pytest.raises(InvalidInput, match="filename search query"):
        driver.search_files("  ")
    with pytest.raises(InvalidInput, match="page_size"):
        driver.search_files("abc", page_size=0)
    assert driver.list_files().items == []


def test_settings_paths_precedence_and_secret_errors(tmp_path, monkeypatch):
    other = tmp_path / "project"
    other.mkdir()
    config = other / "pdd.json"
    config.write_text('{"google_credentials":"adc.json","max_upload_bytes":123}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PDD_GOOGLE_CREDENTIALS", raising=False)
    monkeypatch.setenv("PDD_MCP_STAGE", "stage")
    monkeypatch.setenv("PDD_MAX_UPLOAD_BYTES", "456")
    settings = load_settings(config)
    assert settings.google_credentials == other / "adc.json"
    assert settings.mcp_stage == tmp_path / "stage"
    assert settings.max_upload_bytes == 456
    monkeypatch.setenv("PDD_MAX_UPLOAD_BYTES", "sensitive-string")
    with pytest.raises(ConfigurationError, match="max_upload_bytes") as error:
        load_settings(config)
    assert "sensitive-string" not in str(error.value)


def test_cli_exposes_json_and_downloads(driver, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("pdd.cli.create_driver", lambda settings: driver)
    source = tmp_path / "tiny.txt"
    source.write_bytes(b"abc")
    metadata = tmp_path / "metadata.json"
    metadata.write_text('{"name":"example"}')
    assert main(["upload", str(source), "--metadata", str(metadata)]) == 0
    uploaded = json.loads(capsys.readouterr().out)
    assert main(["search", "tiny.txt", "--exact", "--page-size", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["id"] == uploaded["id"]
    assert main(["describe", uploaded["id"]]) == 0
    assert json.loads(capsys.readouterr().out)["metadata"] == {"name": "example"}
    target = tmp_path / "received"
    assert main(["download", uploaded["id"], str(target)]) == 0
    assert target.read_bytes() == b"abc"
    capsys.readouterr()
    assert main(["download", uploaded["id"], str(target)]) == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "conflict"


def test_list_folders_and_browse_by_id(driver, monkeypatch, capsys):
    child = driver.upload(io.BytesIO(b"contents"), name="sample.ttl")
    folder = driver.upload(io.BytesIO(b""), name="KG")
    driver.provider.items[folder.id][0].is_folder = True
    driver.provider.parents[child.id] = folder.id
    monkeypatch.setattr("pdd.cli.create_driver", lambda settings: driver)

    assert main(["ls"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert [item["id"] for item in listing["items"]] == [folder.id]
    assert listing["items"][0]["is_folder"] is True
    assert main(["ls", folder.id]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["id"] == child.id

    with TestClient(create_app(driver)) as client:
        listing = client.get("/v1/files", params={"folder_id": folder.id}).json()
        assert [item["id"] for item in listing["items"]] == [child.id]
        matches = client.get("/v1/files", params={"folder_id": folder.id, "query": "sample"}).json()
        assert [item["id"] for item in matches["items"]] == [child.id]

    async def run():
        _, listing = await create_mcp(driver).call_tool("list_files", {"folder_id": folder.id})
        assert [item["id"] for item in listing["items"]] == [child.id]

    asyncio.run(run())


def test_http_surface_and_bearer(driver):
    driver.settings = Settings(http_token="http-secret", max_upload_bytes=10)
    with TestClient(create_app(driver)) as client:
        assert client.get("/", follow_redirects=False).status_code == 404
        docs = client.get("/docs")
        assert docs.status_code == 200 and "Swagger UI" in docs.text
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/v1/files").status_code == 401
        headers = {"Authorization": "Bearer http-secret"}
        file = ("é.csv", b"a,b", "text/csv")
        response = client.post(
            "/v1/files",
            headers=headers,
            files={"file": file, "metadata_file": ("info.json", b'{"rows":1}', "application/json")},
        )
        assert response.status_code == 201
        file_id = response.json()["id"]
        assert client.post("/v1/files", headers=headers, files={"file": file}).status_code == 201
        results = client.get(
            "/v1/files", params={"query": "é", "page_size": 1}, headers=headers
        ).json()
        assert results["items"][0]["id"] == file_id
        assert results["next_page_token"]
        second = client.get(
            "/v1/files",
            params={"query": "é", "page_size": 1, "page_token": results["next_page_token"]},
            headers=headers,
        ).json()
        assert second["items"][0]["id"] != file_id
        assert (
            client.get("/v1/files", params={"query": "é", "exact": True}, headers=headers).json()[
                "items"
            ]
            == []
        )
        assert client.get("/v1/files", params={"query": ""}, headers=headers).status_code == 400
        listing = client.get("/v1/files?page_size=1", headers=headers).json()
        assert listing["items"][0]["id"] == file_id
        page = client.get(
            "/v1/files", params={"page_token": listing["next_page_token"]}, headers=headers
        ).json()
        assert len(page["items"]) == 1
        assert client.get(f"/v1/files/{file_id}", headers=headers).json()["metadata"] == {"rows": 1}
        download = client.get(f"/v1/files/{file_id}/content", headers=headers)
        assert download.content == b"a,b"
        assert "%C3%A9.csv" in download.headers["Content-Disposition"]
        assert client.get("/v1/files/missing", headers=headers).status_code == 404
        assert (
            client.post(
                "/v1/files", headers=headers, files={"file": ("sample", b"x" * 11)}
            ).status_code
            == 413
        )
        bad = client.post(
            "/v1/files", headers=headers, files={"file": file}, data={"metadata": "[]"}
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "invalid_input"
        assert client.get("/openapi.json").status_code == 200


def test_mcp_tool_transfers_and_stage_boundaries(driver, tmp_path):
    (tmp_path / "data.bin").write_bytes(b"\0\1")
    (tmp_path / "details.json").write_text('{"tag":"rdf"}')
    (tmp_path / "outside").symlink_to(tmp_path.parent, target_is_directory=True)
    mcp = create_mcp(driver)

    async def run():
        names = {tool.name for tool in await mcp.list_tools()}
        assert names == {
            "list_files",
            "search_files",
            "describe_file",
            "upload_file",
            "download_file",
            "create_folder",
            "rename",
            "move",
            "delete",
        }
        _, uploaded = await mcp.call_tool(
            "upload_file", {"path": "data.bin", "metadata_path": "details.json"}
        )
        _, matches = await mcp.call_tool("search_files", {"query": "data"})
        assert matches["items"][0]["id"] == uploaded["id"]
        _, details = await mcp.call_tool("describe_file", {"file_id": uploaded["id"]})
        assert details["metadata"] == {"tag": "rdf"}
        await mcp.call_tool("download_file", {"file_id": uploaded["id"], "destination": "copy.bin"})
        assert (tmp_path / "copy.bin").read_bytes() == b"\0\1"
        for path in ("../outside.bin", "outside/file.bin", str(Path.cwd() / "data.bin")):
            with pytest.raises(Exception, match="PDD_MCP_STAGE"):
                await mcp.call_tool("upload_file", {"path": path})

    asyncio.run(run())


def test_folder_and_file_management(driver):
    folder = driver.create_folder("KG")
    assert folder.is_folder and folder.name == "KG"
    child = driver.upload(io.BytesIO(b"abc"), name="sample.txt")
    assert driver.move(child.id, folder.id).id == child.id
    assert driver.rename(child.id, "renamed.txt").name == "renamed.txt"
    assert [item.name for item in driver.list_files(folder_id=folder.id).items] == ["renamed.txt"]
    assert driver.delete(child.id).id == child.id
    assert driver.list_files(folder_id=folder.id).items == []


def test_management_cli_http_and_mcp(driver, monkeypatch, capsys):
    monkeypatch.setattr("pdd.cli.create_driver", lambda settings: driver)
    assert main(["mkdir", "KG"]) == 0
    folder = json.loads(capsys.readouterr().out)
    child = driver.upload(io.BytesIO(b"abc"), name="sample.txt")
    assert main(["move", child.id, folder["id"]]) == 0
    capsys.readouterr()
    assert main(["rename", child.id, "renamed.txt"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "renamed.txt"
    assert main(["delete", child.id]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == child.id

    with TestClient(create_app(driver)) as client:
        created = client.post("/v1/folders", params={"name": "HTTP"}).json()
        assert created["is_folder"] is True
        uploaded = driver.upload(io.BytesIO(b"abc"), name="http.txt")
        moved = client.post(f"/v1/files/{uploaded.id}/move", params={"folder_id": created["id"]})
        assert moved.status_code == 200
        assert (
            client.patch(f"/v1/files/{uploaded.id}", params={"name": "http2.txt"}).json()["name"]
            == "http2.txt"
        )
        assert client.delete(f"/v1/files/{uploaded.id}").json()["id"] == uploaded.id

    async def run():
        mcp = create_mcp(driver)
        names = {tool.name for tool in await mcp.list_tools()}
        assert {"create_folder", "rename", "move", "delete"} <= names
        _, made = await mcp.call_tool("create_folder", {"name": "MCP"})
        assert made["is_folder"] is True

    asyncio.run(run())


def test_mcp_stdio_handshake():
    source = Path(__file__).resolve().parents[1] / "src"
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from pdd.mcp_server import main; main()"],
        env={"PYTHONPATH": str(source)},
    )

    async def run():
        async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert "download_file" in {tool.name for tool in tools.tools}

    asyncio.run(asyncio.wait_for(run(), timeout=10))
