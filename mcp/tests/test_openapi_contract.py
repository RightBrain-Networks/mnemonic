"""Pin strict MCP response models to the committed API schema."""

import inspect
import json
from pathlib import Path

import mnemonic_mcp.models as response_models

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_strict_response_models_match_openapi_properties_and_required_sets():
    document = json.loads(
        (REPOSITORY_ROOT / "docs" / "openapi.json").read_text(encoding="utf-8")
    )
    components = document["components"]["schemas"]
    metadata = document["x-mnemonic-schema-consumers"]["mcp"]
    assert metadata["compare"] == ["properties", "required"]
    overrides = metadata["component_overrides"]

    model_classes = {
        name: model
        for name, model in inspect.getmembers(response_models, inspect.isclass)
        if model is not response_models.CanonicalResponse
        and model.__module__ == response_models.__name__
        and issubclass(model, response_models.CanonicalResponse)
    }
    assert model_classes

    for name, model in sorted(model_classes.items()):
        component_name = overrides.get(name, name)
        assert component_name in components, (name, component_name)
        model_schema = model.model_json_schema()
        component_schema = components[component_name]
        assert set(model_schema.get("properties", {})) == set(
            component_schema.get("properties", {})
        ), name
        assert set(model_schema.get("required", [])) == set(
            component_schema.get("required", [])
        ), name


def test_completion_follow_up_cardinality_uses_array_keywords_on_both_surfaces():
    document = json.loads(
        (REPOSITORY_ROOT / "docs" / "openapi.json").read_text(encoding="utf-8")
    )
    mcp_schema = response_models.WorkCompletion.model_json_schema()["properties"][
        "agent_follow_ups"
    ]
    rest_schema = document["components"]["schemas"]["WorkCompletionRead"]["properties"][
        "agent_follow_ups"
    ]

    for schema in (mcp_schema, rest_schema):
        assert schema["type"] == "array"
        assert schema["minItems"] == 1
        assert schema["maxItems"] == 1
        assert "minLength" not in schema
        assert "maxLength" not in schema


def test_duplicate_suggestion_request_matches_openapi_shape():
    document = json.loads(
        (REPOSITORY_ROOT / "docs" / "openapi.json").read_text(encoding="utf-8")
    )
    component = document["components"]["schemas"]["DuplicateSuggestionRequest"]
    model_schema = response_models.DuplicateSuggestionRequest.model_json_schema()

    assert set(model_schema["properties"]) == set(component["properties"])
    assert set(model_schema["required"]) == set(component["required"])
    for name in model_schema["properties"]:
        # Pydantic and OpenAPI use different locations for the same nested component.
        expected = json.dumps(model_schema["properties"][name], sort_keys=True).replace(
            "#/$defs/", "#/components/schemas/"
        )
        assert json.loads(expected) == component["properties"][name]


def test_phase12_models_match_published_openapi_shape():
    """New focused models participate in the same independent shape inventory."""
    from mnemonic_mcp import phase12_models

    document = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())
    components = document["components"]["schemas"]
    for name in (
        "JobCompletionReportInput", "JobCompletionReportRead", "JobCompletionReportDetailRead",
        "HumanDismissalRead", "SourceWorkState", "JobCompletionReportEnvelope",
        "JobCompletionReportDetailEnvelope", "JobCompletionReportPage", "ProjectActivityRead",
        "ProjectActivityPage", "ProjectSettingsRead",
    ):
        schema = getattr(phase12_models, name).model_json_schema()
        assert name in components, name
        assert set(schema.get("properties", {})) == set(components[name].get("properties", {})), name
        assert set(schema.get("required", [])) == set(components[name].get("required", [])), name


def test_impact_projection_models_match_published_openapi_shape():
    from mnemonic_mcp import impact_models

    document = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())
    components = document["components"]["schemas"]
    for name in (
        "ImpactProjection", "ImpactScopeSummary", "ImpactCandidateRead", "ImpactAuthorRead",
        "ImpactDiffRead", "ImpactDispositionProjection", "ImpactRead", "ImpactAssessmentRead",
        "ImpactAssessmentDetail",
    ):
        schema = getattr(impact_models, name).model_json_schema()
        assert set(schema["properties"]) == set(components[name]["properties"]), name
        assert set(schema.get("required", [])) == set(components[name].get("required", [])), name


def test_external_nested_contracts_match_openapi_properties_and_required_sets():
    from mnemonic_mcp.external_records import (
        ExternalCandidateReference,
        ExternalDuplicateCandidate,
        ExternalDuplicateSuggestion,
        ExternalReference,
    )

    document = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())
    for model in (ExternalReference, ExternalCandidateReference, ExternalDuplicateCandidate,
                  ExternalDuplicateSuggestion):
        actual = model.model_json_schema()
        expected = document["components"]["schemas"][model.__name__]
        assert set(actual["properties"]) == set(expected["properties"]), model.__name__
        assert set(actual["required"]) == set(expected["required"]), model.__name__


def test_unified_search_models_match_published_openapi_shape():
    from mnemonic_mcp import search_models

    document = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())
    request = document["paths"]["/api/v1/projects/{project_id}/search"]["post"][
        "requestBody"
    ]["content"]["application/json"]["schema"]
    properties = request["properties"]
    components = {
        **document["components"]["schemas"], "SearchRequest": request,
        "SearchSort": properties["sort"], "FacetOrder": properties["facet_order"]["items"],
        "SearchFilters": properties["filters"],
        **{schema["title"]: schema for schema in properties["filters"]["properties"].values()},
    }
    components["SearchArtifactMatch"] = components["ArtifactSearchMatch"]
    for name in (
        "SearchArtifactMatch", "SearchSort", "FacetOrder", "WorkSearchFilters", "ArtifactSearchFilters",
        "TranscriptSearchFilters", "SearchFilters", "SearchRequest", "WorkFacetHit",
        "ArtifactFacetHit", "TranscriptFacetHit", "FacetTotals", "ArtifactSearchCoverage",
        "TranscriptSearchCoverage", "SearchCoverage", "SearchPage",
    ):
        schema = getattr(search_models, name).model_json_schema()
        assert name in components, name
        assert set(schema.get("properties", {})) == set(components[name].get("properties", {})), name
        assert set(schema.get("required", [])) == set(components[name].get("required", [])), name


def test_project_lease_settings_match_published_openapi_shape():
    from mnemonic_mcp.lease_models import LeaseSettingsRead

    document = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())
    expected = document["components"]["schemas"]["LeaseSettingsRead"]
    actual = LeaseSettingsRead.model_json_schema()
    assert set(actual["properties"]) == set(expected["properties"])
    assert set(actual["required"]) == set(expected["required"])


def test_transcript_response_contracts_match_the_current_api():
    from mnemonic_mcp import transcript_models

    components = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())[
        "components"]["schemas"]
    for model, component in [
        (transcript_models.TranscriptPage, "TranscriptPage"),
        (transcript_models.TranscriptRead, "TranscriptRead"),
        (transcript_models.TranscriptTextPage, "TranscriptText"),
    ]:
        actual, expected = model.model_json_schema(), components[component]
        assert set(actual["properties"]) == set(expected["properties"]), component
        # MCP deliberately requires diagnostics even where REST supplies a default.
        strict = {"term_diagnostics"} if component == "TranscriptPage" else set()
        assert set(actual.get("required", [])) == set(expected.get("required", [])) | strict


def test_external_resource_models_match_machine_responses():
    from mnemonic_mcp.external_lease_tools import (
        AvailableExternalResource,
        AvailableExternalResourceSummary,
        ExternalLease,
        ExternalLeaseClaim,
        ExternalLeaseRelease,
        ExternalResource,
        ExternalResourceList,
    )

    components = json.loads((REPOSITORY_ROOT / "docs/openapi.json").read_text())["components"]["schemas"]
    for model, component in [
        (AvailableExternalResource, "AvailableExternalResource"),
        (AvailableExternalResourceSummary, "AvailableExternalResourceSummary"),
        (ExternalResourceList, "ExternalResourceList"), (ExternalResource, "ExternalResourceRead"),
        (ExternalLease, "ExternalLeaseRead"), (ExternalLeaseClaim, "ExternalLeaseClaimReceipt"),
        (ExternalLeaseRelease, "ExternalLeaseReleased"),
    ]:
        actual = model.model_json_schema()
        assert set(actual["properties"]) == set(components[component]["properties"])
        assert set(actual["required"]) == set(components[component]["required"])
