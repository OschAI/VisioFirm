"""What is taken out of incidents, logs and bundles."""

from __future__ import annotations

import sys
import time
import timeit
from pathlib import Path

import pytest

from tests.incident_server import SECRET_TOKEN


def test_redact_takes_out_secrets_and_e_mails():
    from visiofirm.observability.redact import redact, redact_public

    text = (
        f"Bearer abc.def.ghi {SECRET_TOKEN} password=hunter2 'api_key': 'sk-1234567890abcdefghij' "
        "postgresql+psycopg://vf:s3cret@db/vf ada@lab.example.org eyJhbGciOi.eyJzdWIiOiIx.c2lnbmF0dXJl"
    )
    clean = redact(text)
    for secret in (
        "abc.def.ghi",
        SECRET_TOKEN,
        "hunter2",
        "sk-1234567890",
        "s3cret",
        "ada@lab",
        "eyJhbGciOi",
    ):
        assert secret not in clean, (secret, clean)
    assert "<email>" in clean and "://***@db/vf" in clean

    # Compound key names, a password-only Redis URL, and what drivers and pydantic echo back.
    echoed = redact(
        "access_token=abc123 client_secret: 'zz9' token_id=5 redis://:s3cret@cache:6379/0\n"
        "[SQL: SELECT * FROM users WHERE sid = ?]\n[parameters: ('sid-42', '[x]')]\n"
        "(Background on this error at: https://sqlalche.me/e/20/e3q8)\n"
        "Input should be a valid integer [type=int_parsing, input_value='hunter2', input_type=str]"
    )
    for secret in ("abc123", "zz9", "s3cret", "sid-42", "hunter2"):
        assert secret not in echoed, (secret, echoed)
    assert "token_id=5" in echoed and "[SQL: SELECT * FROM users WHERE sid = ?]" in echoed

    public = redact_public(
        f"/srv/cache/projects/Cars/frame_0001.png at {Path.home()}/x.py and "
        "/usr/lib/python3/site-packages/torch/nn.py",
        Path("/srv/cache"),
    )
    assert public == "<cache>/projects/Cars/<file>.png at ~/x.py and torch/nn.py", public
    # Another account's home, as a server run under a service account shows it.
    assert redact_public('File "/home/alice/vf/x.py" or C:\\Users\\bob\\vf') == 'File "~/vf/x.py" or ~\\vf'


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (r"C:\Users\Ada Lovelace\AppData\Local\vf\x.py", r"~\AppData\Local\vf\x.py"),
        (r"c:\users\ada\vf", r"~\vf"),
        ("C:/Users/Ada Lovelace/vf", "~/vf"),
        (r'{"path": "C:\\Users\\Ada Lovelace\\vf"}', r'{"path": "~\\vf"}'),
        (r"\\server\Users\ada\vf", r"\\server~\vf"),
        (r"C:\Users\ada", "~"),
        ("GET /api/v1/admin/users/12", "GET /api/v1/admin/users/12"),
    ],
)
def test_a_windows_user_name_does_not_leave_the_install(text: str, shown: str) -> None:
    from visiofirm.observability.redact import redact_public

    assert redact_public(text) == shown


def test_the_cache_folder_is_hidden_however_it_is_written(tmp_path) -> None:
    from pathlib import PureWindowsPath

    from visiofirm.observability.redact import _written, redact_public

    cache = _written(PureWindowsPath(r"D:\data\VisioFirm"))
    for text in (r"D:\data\VisioFirm\logs", "d:/data/visiofirm/logs", r"D:\\data\\VisioFirm\\logs"):
        assert cache.sub("<cache>", text).startswith("<cache>") and "data" not in cache.sub("<cache>", text)
    # Media are stored under the resolved folder, which a link or a short Windows name does not show.
    real, link = tmp_path / "real", tmp_path / "link"
    real.mkdir()
    link.symlink_to(real, target_is_directory=True)
    assert (
        redact_public(f"{real.resolve()}/projects and {link}/logs", link)
        == "<cache>/projects and <cache>/logs"
    )


@pytest.mark.parametrize(
    ("said", "secret"),
    [
        ("signed with whsec_Zm9vYmFyYmF6cXV4", "Zm9vYmFy"),
        ("https://hooks.slack.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("https://discord.com/api/webhooks/123456/abcdefSECRET", "SECRET"),
        ("https://team.webhook.office.com/webhookb2/abcdefSECRET@1/IncomingWebhook/2", "SECRET"),
        ("https://chat.googleapis.com/v1/spaces/AAA/messages?key=abcdefSECRET&token=x", "SECRET"),
        ("http://hooks.slack.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("https://hooks.slack.com:443/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("https://hooks.slack-gov.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("HTTPS://Hooks.Slack.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("https://discord.com/api/v10/webhooks/123456/abcdefSECRET", "SECRET"),
        ("https://ptb.discord.com:443/api/webhooks/123456/abcdefSECRET", "SECRET"),
        ("https://outlook.office.com/webhook/abcdefSECRET@1/IncomingWebhook/2", "SECRET"),
        ("https://outlook.office365.com/webhook/abcdefSECRET@1/IncomingWebhook/2", "SECRET"),
        (
            "https://prod-12.westus.logic.azure.com:443/workflows/ab/triggers/manual/paths/invoke?sig=SECRET",
            "SECRET",
        ),
        (
            "https://default1.2.environment.api.powerplatform.com:443/powerautomate/workflows/a?sig=SECRET",
            "SECRET",
        ),
        (r"https:\/\/hooks.slack.com\/services\/T0AAA\/B0BBB\/abcdefSECRET", "SECRET"),
        ("https%3A%2F%2Fhooks.slack.com%2Fservices%2FT0AAA%2FB0BBB%2FabcdefSECRET", "SECRET"),
        ("https://user@hooks.slack.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("hooks.slack.com/services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        ("https://hooks.slack.com./services/T0AAA/B0BBB/abcdefSECRET", "SECRET"),
        (r"https:\u002F\u002Fhooks.slack.com\u002Fservices\u002FT0AAA\u002FabcdefSECRET", "SECRET"),
        (r"https:\\/\\/hooks.slack.com\\/services\\/T0AAA\\/abcdefSECRET", "SECRET"),
        ("https%253A%252F%252Fhooks.slack.com%252Fservices%252FT0AAA%252FabcdefSECRET", "SECRET"),
    ],
)
def test_what_a_webhook_is_known_by_is_taken_out(said: str, secret: str) -> None:
    from visiofirm.observability.redact import redact

    clean = redact(f"could not send to {said}, tried again")
    assert secret not in clean and clean.startswith("could not send to ") and "tried again" in clean


@pytest.mark.parametrize(
    "said",
    [
        "/data/a@2x.png",
        "icon@3x.webp is no picture",
        r"C:\data\button@2x.jpeg",
        "img@2X.PNG",
        "photo@2x.heic",
        "a@2x-1.png",
        "icon@1.5x.png",
        "cam1@front.jpg",
        "https://discord.com/channels/1/2",
        "https://outlook.office.com/mail/inbox",
    ],
)
def test_what_is_no_secret_stays(said: str) -> None:
    """A picture for screens of twice the density has an ``@`` in its name."""
    from visiofirm.observability.redact import redact

    assert redact(said) == said


@pytest.mark.parametrize(
    "address", ["ada@2x.example.org", "a@b.png.example.org", "ada@lab.zip", "ada@3x.io", "ada@lab.org.png"]
)
def test_an_address_that_looks_like_a_picture_is_still_one(address: str) -> None:
    from visiofirm.observability.redact import redact

    assert redact(f"sent to {address}.") == "sent to <email>."


@pytest.mark.parametrize(
    "word", ["https://", "https%3A%2F%2F", "a@2x.", "a", "aB3+", "a-", "a.", "ab@", "0f", "hooks.", "a@b-"]
)
def test_a_long_text_is_read_in_time_that_grows_with_it(word: str) -> None:
    """An error may quote a picture: twice the text takes about twice as long, and not four times.

    Its own processor time counts: a busy machine makes the clock on the wall useless.
    """
    from visiofirm.observability.redact import redact_public

    def seconds(length: int) -> float:
        text = word * (length // len(word))
        return min(timeit.repeat(lambda: redact_public(text), timer=time.thread_time, number=1, repeat=3))

    tick = 0.016 if sys.platform == "win32" else 0.001  # how finely this time is counted
    assert seconds(160_000) < 8 * max(seconds(40_000), tick)
