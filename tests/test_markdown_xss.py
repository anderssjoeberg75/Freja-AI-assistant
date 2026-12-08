"""Regression tests for the HUD markdown renderer (client/markdown.js).

The renderer used String.replace with a plain replacement string to restore code
placeholders, so `$&`, `$'` and `` $` `` inside code were expanded. Combined with a link
URL that swallowed a placeholder, `` $` `` injected earlier HTML (with a `"`) into an
href and turned the rest of the code block into attributes such as onanimationstart:
a zero-click XSS from any LLM reply. These tests run the real file under Node.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MARKDOWN_JS = Path(__file__).resolve().parent.parent / "client" / "markdown.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

_HARNESS = """
global.window = { location: { origin: "http://localhost:8888" } };
global.document = { addEventListener() {} };
require(process.argv[1]);
const inputs = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(inputs.map(t => window.FrejaMarkdown.parseMarkdown(t))));
"""


def render(*texts):
    proc = subprocess.run(
        ["node", "-e", _HARNESS, str(MARKDOWN_JS)],
        input=json.dumps(list(texts)),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(proc.stdout)


def test_dollar_backtick_in_code_inside_link_does_not_inject_attributes():
    payload = (
        "[y](/x/```$` style=animation-name:ambientBreathe;animation-duration:1s "
        "onanimationstart=alert(1) x=```)"
    )
    (html,) = render(payload)
    # The code block may render, but never as attributes of an <a> tag.
    assert "<a " not in html
    assert 'onanimationstart=alert(1) x=</code>' in html


def test_replacement_patterns_in_code_render_literally():
    (html,) = render("`s/x/$&/` and `$'` and ```a $` b```")
    assert "<code>s/x/$&amp;/</code>" in html
    assert "<code>$&#039;</code>" in html
    assert "<code>a $` b</code>" in html


def test_forged_placeholders_are_neutralised():
    (html,) = render("`real` \u0000INLINE_CODE_0\u0000 __INLINE_CODE_0__")
    assert html.count("<code>real</code>") == 1


def test_protocol_relative_links_are_not_rendered_as_relative_links():
    html_a, html_b, html_ok = render(
        "[bad](//evil.example/login)", "[bad](/\\evil.example)", "[doc](/api/docs/r.md)"
    )
    assert "<a " not in html_a
    assert "<a " not in html_b
    assert 'data-doc-url="/api/docs/r.md"' in html_ok


def test_image_url_cannot_break_out_into_script():
    """An image URL with a quote must never end up inside an inline JS handler."""
    (html,) = render("![x](https://a.example/');alert(1)//)")
    assert "onclick" not in html
    assert "<img " in html
