import httpx
import pytest

from daddy_bot.modules import utility


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.0.0.5/admin",
        "http://169.254.169.254/latest/meta-data",
        "http://[::ffff:127.0.0.1]/",
        "file:///etc/passwd",
        "ftp://93.184.216.34/",
    ],
)
async def test_assert_public_url_rejects_internal_targets(url):
    with pytest.raises(ValueError):
        await utility._assert_public_url(url)


async def test_assert_public_url_accepts_public_ip():
    await utility._assert_public_url("https://93.184.216.34/page")


def _mock_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        utility.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )


async def test_fetch_page_refuses_redirect_to_internal_address(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "93.184.216.34":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
        pytest.fail("internal address was requested")

    _mock_http(monkeypatch, handler)

    with pytest.raises(ValueError):
        await utility._fetch_page("http://93.184.216.34/")


async def test_fetch_page_caps_body_size(monkeypatch):
    big = b"x" * (utility._PAGE_MAX_BYTES * 2)
    _mock_http(monkeypatch, lambda request: httpx.Response(200, content=big))

    page = await utility._fetch_page("http://93.184.216.34/")

    assert len(page) == utility._PAGE_MAX_BYTES


def test_split_transcription_escapes_html_and_respects_telegram_limit():
    assert "&lt;3" in utility._split_transcription("je t'aime <3")[0]

    parts = utility._split_transcription("mot " * 3000)

    assert len(parts) > 1
    assert all(len(part) <= utility._TG_MAX_LEN for part in parts)
