import pytest
from unittest.mock import patch
from backend.services.search_service import perform_search, _extract_ddg_target_url

@pytest.mark.asyncio
async def test_perform_search_success():
    fake_results = [{
        "title": "FastAPI Web Framework",
        "snippet": "FastAPI framework, high performance, easy to learn, fast to code, ready for production",
        "link": "https://fastapi.tiangolo.com/"
    }]
    with patch("backend.services.search_service.perform_ddg_lite_search", return_value=fake_results):
        results = await perform_search("FastAPI")
        assert isinstance(results, list)
        assert len(results) >= 1
        assert results[0]["title"] == "FastAPI Web Framework"
        assert results[0]["link"] == "https://fastapi.tiangolo.com/"


def test_extract_ddg_target_url():
    # Redirect URL with uddg query parameter
    redirect_url = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpath%3Fa%3D1&rut=xyz"
    assert _extract_ddg_target_url(redirect_url) == "https://example.com/path?a=1"

    # Direct URL without uddg
    direct_url = "https://example.com/direct"
    assert _extract_ddg_target_url(direct_url) == direct_url

    # Missing or empty url
    assert _extract_ddg_target_url("") == ""
    assert _extract_ddg_target_url(None) is None


