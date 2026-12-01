import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from conftest import (
    API_KEY,
    CLIENT_OPERATION_ID,
    LEASE_TOKEN,
    LOCAL_VALIDATION_CASES,
    PROJECT_ID,
    WORK_ID,
    assert_validation_guidance,
)
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.testclient import TestClient

from mnemonic_mcp import __version__
from mnemonic_mcp.api import MnemonicAPI
from mnemonic_mcp.config import Settings
from mnemonic_mcp.server import create_app
from mnemonic_mcp.transport import MCP_REQUEST_MAX_BYTES

JSON_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Authorization": f"Bearer {API_KEY}",
}
INITIALIZE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "mnemonic-test", "version": "1.0"},
    },
}

CANONICAL_TOOL_NAMES = {
    "list_external_resources", "claim_external_lease", "renew_external_lease", "release_external_lease",
    "list_knowledge_domains", "create_knowledge_domain", "rename_knowledge_domain",
    "decision_get", "decision_put", "decision_scope_append", "decision_history", "decision_scope",
    "decision_impact", "decision_assessments", "decision_assessment_get",
    "decision_assessment_history", "decision_assessment_append", "decision_assessment_append_batch",
    "decision_commit_lookup", "decision_scope_reconcile",
        "decision_change_get", "decision_change_candidates", "decision_change_update",
    "generate_uuid",
    "help",
    "session_init",
    "authorize_artifact_download",
    "authorize_artifact_upload",
    "search",
    "list_transcripts", "search_transcript_contents", "get_transcript",
    "get_transcript_text", "download_transcript",
    "list_artifacts", "get_artifact", "get_artifact_text",
    "list_artifact_history", "download_artifact",
    "search_artifact_contents", "upload_artifact", "replace_artifact", "delete_artifact", "update_artifact",
    "list_code_reviews", "get_code_review", "complete_code_review",
    "list_work_follow_ups", "get_work_follow_up", "respond_to_work_follow_up",
    "get_activity",
    "query_activity",
    "get_project",
    "get_prompt",
    "list_job_completion_reports",
    "get_job_completion_report",
    "list_projects",
    "list_tags",
    "create_project",
    "create_work",
    "search_work",
    "list_ready_work",
    "get_work",
    "add_checkpoint",
    "list_checkpoints",
    "list_completion_evidence",
    "recall_work",
    "append_event",
    "list_work_events",
    "claim_work",
    "claim_and_recall",
    "renew_claim",
    "release_claim",
    "add_relationship",
    "get_relationship",
    "list_relationships",
    "remove_relationship",
    "update_work",
    "complete_work",
    "delete_work",
    "request_human_input",
    "list_human_attention",
    "list_work_gates",
    "merge_work",
    "suggest_duplicate_work",
}
PROTECTED_TOOL_NAMES = {
    "renew_external_lease", "release_external_lease",
    "create_knowledge_domain", "rename_knowledge_domain", "decision_put", "decision_scope_append",
    "decision_assessment_append", "decision_assessment_append_batch", "decision_scope_reconcile", "decision_change_update",
    "upload_artifact", "replace_artifact", "delete_artifact", "update_artifact",
    "respond_to_work_follow_up", "complete_code_review",
    "create_work",
    "add_checkpoint",
    "append_event",
    "add_relationship",
    "update_work",
    "complete_work",
    "delete_work",
    "remove_relationship",
    "release_claim",
    "request_human_input",
    "merge_work",
}
UNPROTECTED_MUTATION_TOOL_NAMES = {
    "claim_external_lease",
    "create_project",
    "claim_work",
    "claim_and_recall",
    "renew_claim",
}
READ_ONLY_TOOL_NAMES = (
    CANONICAL_TOOL_NAMES - PROTECTED_TOOL_NAMES - UNPROTECTED_MUTATION_TOOL_NAMES
)
DESTRUCTIVE_TOOL_NAMES = {
    "replace_artifact", "delete_artifact",
    "update_work",
    "complete_work",
    "delete_work",
    "remove_relationship",
    "merge_work",
}


def assert_serialized_tool_contract(tools: list[dict[str, object]]) -> None:
    """Assert the exact schema and annotation contract after transport serialization."""
    by_name = {tool["name"]: tool for tool in tools}
    assert len(PROTECTED_TOOL_NAMES) == 27
    assert set(by_name) == CANONICAL_TOOL_NAMES

    annotation_fields = {
        "readOnlyHint",
        "destructiveHint",
        "idempotentHint",
        "openWorldHint",
    }
    for name, tool in by_name.items():
        schema = tool["inputSchema"]
        assert isinstance(schema, dict)
        properties = schema.get("properties", {})
        required = set(schema.get("required", []))
        annotations = tool["annotations"]
        assert isinstance(annotations, dict)
        assert set(annotations) == annotation_fields
        assert annotations == {
            "readOnlyHint": name in READ_ONLY_TOOL_NAMES,
            "destructiveHint": name in DESTRUCTIVE_TOOL_NAMES,
            "idempotentHint": ((name in READ_ONLY_TOOL_NAMES and name != "generate_uuid")
                               and name != "authorize_artifact_download"),
            "openWorldHint": False,
        }
        if name in PROTECTED_TOOL_NAMES:
            assert "client_operation_id" not in required
            assert properties["client_operation_id"]["format"] == "uuid"
        else:
            assert "client_operation_id" not in required
            assert "client_operation_id" not in properties


def test_http_protocol_initialize_list_and_call(settings, work_context):
    seen = []

    def handler(request):
        if request.url.path == "/api/v1/external-resources/available":
            assert request.method == "GET"
            return httpx.Response(200, json={"items": [], "truncated": False})
        seen.append(request)
        assert request.url.path == f"/api/v1/projects/{PROJECT_ID}/work-items/{WORK_ID}/context"
        assert dict(request.url.params) == {"recent_limit": "5", "recent_event_limit": "10"}
        return httpx.Response(200, json=work_context)

    app = create_app(settings, MnemonicAPI(settings, httpx.MockTransport(handler)))
    with TestClient(app, base_url="http://localhost:8001") as client:
        initialized = client.post("/mcp", json=INITIALIZE, headers=JSON_HEADERS)
        assert initialized.status_code == 200
        assert initialized.json()["result"]["serverInfo"]["name"] == "Mnemonic"
        assert initialized.json()["result"]["serverInfo"]["version"] == __version__
        instructions = initialized.json()["result"]["instructions"]
        # The orientation is an explicit tool call, separate from protocol initialization.
        assert len(instructions) <= 900
        assert "session_init()" in instructions
        assert "get_project(project_id, settings_only=true)" in instructions
        assert "list_projects" in instructions
        assert 'help(topic="<command> usage")' in instructions
        assert "${CLAUDE_PLUGIN_ROOT}" not in instructions
        orientation = client.post("/mcp", json={"jsonrpc": "2.0", "id": 20,
            "method": "tools/call", "params": {"name": "session_init", "arguments": {}}},
            headers=JSON_HEADERS)
        assert orientation.status_code == 200
        result = orientation.json()["result"]
        assert not result.get("isError")
        assert len(result["content"]) == 1
        assert "query_activity" in result["content"][0]["text"]
        assert "No external resources currently have free units." in result["content"][0]["text"]
        assert "structuredContent" not in result
        assert seen == []
        listed = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=JSON_HEADERS)
        assert listed.status_code == 200
        listed_tools = listed.json()["result"]["tools"]
        assert len(listed_tools) == 85
        assert_serialized_tool_contract(listed_tools)
        assert all(
            tool["inputSchema"].get("additionalProperties") is False
            for tool in listed_tools
        )
        assert {
            "claim_work",
            "claim_and_recall",
            "renew_claim",
            "release_claim",
            "add_relationship",
            "get_relationship",
            "list_relationships",
            "remove_relationship",
            "list_ready_work",
            "append_event",
            "list_work_events",
            "suggest_duplicate_work",
        } <= {tool["name"] for tool in listed_tools}
        called = client.post("/mcp", json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {
                "name": "recall_work",
                "arguments": {"project_id": PROJECT_ID, "work_item_id": WORK_ID},
            },
        }, headers=JSON_HEADERS)
        assert called.status_code == 200
        result = called.json()["result"]
        assert result["isError"] is False
        # A single-checkpoint item carries its body once, on initial_checkpoint.
        assert result["structuredContent"]["current_context"] is None
        assert result["structuredContent"]["current_context_is_initial"] is True
        assert result["structuredContent"]["initial_checkpoint"]["prompt"] == (
            work_context["initial_checkpoint"]["prompt"]
        )
        assert result["structuredContent"]["initial_checkpoint"]["source_session_id"] == (
            work_context["initial_checkpoint"]["source_session_id"]
        )
    assert len(seen) == 1


def test_http_protected_call_makes_one_rest_attempt(settings):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"work_item_id": WORK_ID, "released": True})

    app = create_app(settings, MnemonicAPI(settings, httpx.MockTransport(handler)))
    with TestClient(app, base_url="http://localhost:8001") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=JSON_HEADERS).status_code == 200
        called = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "release_claim",
                    "arguments": {
                        "project_id": PROJECT_ID,
                        "work_item_id": WORK_ID,
                        "lease_token": LEASE_TOKEN,
                        "actor_client": "transport-test",
                        "actor_session_id": "raw-http-session",
                        "client_operation_id": CLIENT_OPERATION_ID,
                    },
                },
            },
            headers=JSON_HEADERS,
        )

    assert called.status_code == 200
    assert called.json()["result"]["structuredContent"] == {
        "work_item_id": WORK_ID,
        "released": True,
    }
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert seen[0].url.path == (
        f"/api/v1/projects/{PROJECT_ID}/work-items/{WORK_ID}/release-claim"
    )
    assert json.loads(seen[0].content) == {
        "client_operation_id": CLIENT_OPERATION_ID,
        "lease_token": LEASE_TOKEN,
        "actor": {
            "actor_client": "transport-test",
            "actor_session_id": "raw-http-session",
        },
    }


def test_http_tool_validation_is_strict_and_value_free(settings):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(500)

    app = create_app(settings, MnemonicAPI(settings, httpx.MockTransport(handler)))
    with TestClient(app, base_url="http://localhost:8001") as client:
        initialized = client.post("/mcp", json=INITIALIZE, headers=JSON_HEADERS)
        assert initialized.status_code == 200

        for request_id, (tool_name, arguments, fields, secrets, kinds) in enumerate(
            LOCAL_VALIDATION_CASES,
            start=10,
        ):
            response = client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                },
                headers=JSON_HEADERS,
            )
            assert response.status_code == 200
            payload = response.json()["result"]
            assert payload["isError"] is True
            message = payload["content"][0]["text"]
            assert_validation_guidance(message, tool_name, fields, kinds)
            for secret in secrets:
                assert secret not in response.text
            assert "input_value" not in response.text
            assert "input_type" not in response.text
            assert "errors.pydantic.dev" not in response.text

    assert seen == []


def test_malformed_http_envelope_is_value_free_in_response_and_logs(settings, caplog):
    secret = "malformed-envelope-secret-lease-token"
    app = create_app(settings)
    caplog.set_level("DEBUG")

    with TestClient(app, base_url="http://localhost:8001") as client:
        initialized = client.post("/mcp", json=INITIALIZE, headers=JSON_HEADERS)
        assert initialized.status_code == 200
        response = client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "release_claim",
                    "arguments": secret,
                },
            },
            headers=JSON_HEADERS,
        )

    assert response.status_code == 200
    assert response.json()["error"]["message"] == "Invalid request parameters"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "input_value" not in caplog.text
    assert "Invalid MCP request details were suppressed." in caplog.text
    assert "MCP request parameters were invalid." in caplog.text


@pytest.mark.parametrize("headers,expected", [
    ({"Accept": "application/json, text/event-stream"}, 401),
    ({**JSON_HEADERS, "Authorization": "Bearer bad-key"}, 401),
    ({**JSON_HEADERS, "Host": "evil.example:8001"}, 421),
    ({**JSON_HEADERS, "Host": "localhost.evil.example:8001"}, 421),
    ({**JSON_HEADERS, "Origin": "https://evil.example"}, 403),
    ({**JSON_HEADERS, "Origin": "null"}, 403),
    ({**JSON_HEADERS, "Origin": "http://localhost:9999"}, 403),
])
def test_http_security_rejects_untrusted_requests(settings, headers, expected):
    with TestClient(create_app(settings), base_url="http://localhost:8001") as client:
        response = client.post("/mcp", json=INITIALIZE, headers=headers)
    assert response.status_code == expected
    assert API_KEY not in response.text


def test_health_is_public_without_exposing_api_configuration(settings):
    with TestClient(create_app(settings), base_url="http://localhost:8001") as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_same_origin_and_explicit_additional_origin_work(settings):
    configured = Settings(
        api_key=API_KEY,
        allowed_hosts=("localhost:8001", "mnemonic.internal:443"),
        allowed_origins=("http://localhost:8001", "https://mnemonic.internal"),
    )
    with TestClient(create_app(configured), base_url="http://localhost:8001") as client:
        response = client.post("/mcp", json=INITIALIZE, headers={**JSON_HEADERS, "Origin": "http://localhost:8001"})
        assert response.status_code == 200
        response = client.post("/mcp", json=INITIALIZE, headers={
            **JSON_HEADERS, "Host": "mnemonic.internal:443", "Origin": "https://mnemonic.internal",
        })
        assert response.status_code == 200


def test_body_size_is_bounded(settings):
    with TestClient(create_app(settings), base_url="http://localhost:8001") as client:
        response = client.post(
            "/mcp",
            content=b"x" * (MCP_REQUEST_MAX_BYTES + 1),
            headers=JSON_HEADERS,
        )
    assert response.status_code == 413


def test_settings_reject_wildcards_and_hide_keys():
    with pytest.raises(ValueError, match="wildcards"):
        Settings(api_key=API_KEY, allowed_hosts=("*",))
    assert API_KEY not in repr(Settings(api_key=API_KEY))
    with pytest.raises(ValueError, match="MNEMONIC_API_KEY"):
        Settings(api_key="too-short")
    with pytest.raises(ValueError, match="HTTP") as caught:
        Settings(api_key=API_KEY, api_url=f"http://user:{API_KEY}@api:8000")
    assert API_KEY not in str(caught.value)


async def test_stdio_transport_handshake_and_catalog():
    requests: list[dict[str, object]] = []

    class ReleaseHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            requests.append(
                {
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "body": json.loads(self.rfile.read(length)),
                }
            )
            response = json.dumps(
                {"work_item_id": WORK_ID, "released": True}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, format, *args):
            pass

    rest_server = ThreadingHTTPServer(("127.0.0.1", 0), ReleaseHandler)
    rest_thread = threading.Thread(target=rest_server.serve_forever, daemon=True)
    rest_thread.start()
    source_dir = str(Path(__file__).parents[1] / "src")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mnemonic_mcp", "--transport", "stdio"],
        env={
            **os.environ, "PYTHONPATH": source_dir, "MNEMONIC_API_KEY": API_KEY,
            "MNEMONIC_API_URL": f"http://127.0.0.1:{rest_server.server_port}",
        },
    )
    try:
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as session,
        ):
            initialized = await session.initialize()
            assert initialized.serverInfo.name == "Mnemonic"
            assert initialized.serverInfo.version == __version__
            assert initialized.instructions is not None
            assert len(initialized.instructions) <= 1200
            assert "unimplemented" not in initialized.instructions.casefold()
            result = await session.list_tools()
            assert len(result.tools) == 85
            assert all(tool.outputSchema is not None for tool in result.tools if tool.name not in {"help", "session_init"})
            assert next(tool for tool in result.tools if tool.name == "help").outputSchema is None
            assert all(
                tool.inputSchema.get("additionalProperties") is False
                for tool in result.tools
            )
            assert_serialized_tool_contract(
                [
                    tool.model_dump(by_alias=True, exclude_none=True)
                    for tool in result.tools
                ]
            )

            for topic in ("", "complete_work checkpoint", "complete_work schema"):
                page = await session.call_tool("help", {"topic": topic})
                assert page.isError is False
                assert page.structuredContent is None
                assert len(page.content) == 1
                assert page.content[0].type == "text"
                if topic.endswith("schema"):
                    expected = next(tool for tool in result.tools if tool.name == "complete_work")
                    assert json.loads(page.content[0].text) == expected.inputSchema
                else:
                    assert len(page.content[0].text) < 2200

            for tool_name, arguments, fields, secrets, kinds in LOCAL_VALIDATION_CASES:
                invalid = await session.call_tool(tool_name, arguments)
                assert invalid.isError is True
                assert len(invalid.content) == 1
                text = invalid.content[0].text
                assert_validation_guidance(text, tool_name, fields, kinds)
                rendered = repr(invalid)
                for secret in secrets:
                    assert secret not in rendered
                assert "input_value" not in rendered
                assert "input_type" not in rendered
                assert "errors.pydantic.dev" not in rendered

            released = await session.call_tool(
                "release_claim",
                {
                    "project_id": PROJECT_ID,
                    "work_item_id": WORK_ID,
                    "lease_token": LEASE_TOKEN,
                    "actor_client": "transport-test",
                    "actor_session_id": "stdio-session",
                    "client_operation_id": CLIENT_OPERATION_ID,
                },
            )
            assert released.isError is False
            assert released.structuredContent == {
                "work_item_id": WORK_ID,
                "released": True,
            }
    finally:
        rest_server.shutdown()
        rest_server.server_close()
        rest_thread.join()

    assert requests == [
        {
            "path": f"/api/v1/projects/{PROJECT_ID}/work-items/{WORK_ID}/release-claim",
            "authorization": f"Bearer {API_KEY}",
            "body": {
                "client_operation_id": CLIENT_OPERATION_ID,
                "lease_token": LEASE_TOKEN,
                "actor": {
                    "actor_client": "transport-test",
                    "actor_session_id": "stdio-session",
                },
            },
        }
    ]


def test_help_http_returns_one_text_page_and_schema_only_on_request(settings):
    def handler(request):
        pytest.fail("Help must not call the REST API")

    app = create_app(settings, MnemonicAPI(settings, httpx.MockTransport(handler)))
    with TestClient(app, base_url="http://localhost:8001") as client:
        assert client.post("/mcp", json=INITIALIZE, headers=JSON_HEADERS).status_code == 200
        for request_id, topic in enumerate(("", "complete_work checkpoint", "complete_work schema"), 20):
            response = client.post("/mcp", headers=JSON_HEADERS, json={
                "jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                "params": {"name": "help", "arguments": {"topic": topic}},
            })
            assert response.status_code == 200
            result = response.json()["result"]
            assert result["isError"] is False
            assert result.get("structuredContent") is None
            assert len(result["content"]) == 1
            assert result["content"][0]["type"] == "text"
            page = result["content"][0]["text"]
            if topic.endswith("schema"):
                schema = json.loads(page)
                assert "checkpoint" in schema["required"]
                assert "CommandVerificationInput" in schema["$defs"]
            else:
                assert '"$defs"' not in page
                assert len(page) < 2200
