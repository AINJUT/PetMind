import io
import json
from urllib.error import HTTPError

import pytest
from types import SimpleNamespace

from petmind.ai.provider import HttpAnalysisProvider, ProviderDispatchError


class Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, *args):
        return json.dumps({"accepted": True, "provider_job_id": "job-1"}).encode()


@pytest.fixture(autouse=True)
def provider_settings(monkeypatch):
    monkeypatch.setattr("petmind.ai.provider.get_settings", lambda: SimpleNamespace(
        provider_contract_version="provider-result-v1",
        public_api_base_url="http://api",
        provider_api_token="",
        provider_submit_url="http://provider/jobs",
        provider_request_timeout_seconds=1,
        provider_name="test-provider",
    ))


def test_http_provider_returns_accepted_dispatch(monkeypatch):
    captured = {}
    def open_request(outgoing, **kwargs):
        captured["idempotency_key"] = outgoing.get_header("Idempotency-key")
        return Response()
    monkeypatch.setattr("petmind.ai.provider.request.urlopen", open_request)
    result = HttpAnalysisProvider().dispatch(analysis_id="analysis-1", object_key="ignored")
    assert result.accepted is True
    assert result.provider_job_id == "job-1"
    assert captured["idempotency_key"] == "analysis-1"


@pytest.mark.parametrize("code,retryable", [(401, False), (429, True), (503, True)])
def test_http_provider_classifies_status(monkeypatch, code, retryable):
    def fail(*args, **kwargs):
        raise HTTPError("http://provider", code, "error", {}, io.BytesIO())
    monkeypatch.setattr("petmind.ai.provider.request.urlopen", fail)
    with pytest.raises(ProviderDispatchError) as error:
        HttpAnalysisProvider().dispatch(analysis_id="analysis-1", object_key="ignored")
    assert error.value.retryable is retryable
