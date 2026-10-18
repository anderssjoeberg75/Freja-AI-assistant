import os
from unittest.mock import MagicMock, patch
import pytest
from backend.services.search_service import (
    perform_search,
    perform_ddg_lite_search,
    _extract_ddg_target_url,
)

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


def test_perform_ddg_lite_search_http_mocked():
    html_content = """
    <table>
      <tr>
        <td><a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Ffastapi.tiangolo.com%2F">FastAPI</a></td>
      </tr>
      <tr>
        <td class="result-snippet">High performance web framework</td>
      </tr>
    </table>
    """
    mock_resp = MagicMock()
    mock_resp.text = html_content

    mock_client = MagicMock()
    mock_client.post.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = None

    with patch("backend.services.search_service.httpx.Client", return_value=mock_client):
        results = perform_ddg_lite_search("FastAPI")
        assert len(results) == 1
        assert results[0]["title"] == "FastAPI"
        assert results[0]["snippet"] == "High performance web framework"
        assert results[0]["link"] == "https://fastapi.tiangolo.com/"


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_NETWORK_TESTS") != "1",
    reason="Live network test skipped in standard CI; set RUN_LIVE_NETWORK_TESTS=1 to run",
)
async def test_perform_search_live_network():
    results = await perform_search("FastAPI")
    assert isinstance(results, list)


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


