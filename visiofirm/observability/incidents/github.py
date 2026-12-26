"""An incident as a public bug report."""

from __future__ import annotations

from urllib.parse import urlencode

from visiofirm.config import get_settings
from visiofirm.observability.incidents.reading import get_incident
from visiofirm.observability.redact import redact_public
from visiofirm.schemas.incidents import (
    GithubIssue,
)

ISSUES_URL = "https://github.com/OschAI/VisioFirm/issues/new"


def github_issue(incident_id: str) -> GithubIssue:
    """A bug report without tokens, e-mails, cache paths or file names, and a link that opens it on GitHub."""
    found = get_incident(incident_id)
    cache = get_settings().cache_dir

    def public(text: str) -> str:
        return redact_public(text, cache)

    latest = found.latest
    lines = [
        "### What happened",
        "",
        f"`{found.title}` in `{public(found.culprit)}` ({found.source}).",
        "",
        f"> {public(found.message)}",
        "",
        f"- VisioFirm {found.release}" + (f" · {latest.context.get('server')}" if latest else ""),
        f"- Seen {found.count} times, first {found.first_seen:%Y-%m-%d}, last {found.last_seen:%Y-%m-%d}",
        f"- Incident `{found.id}`",
    ]
    if latest and latest.traceback:
        lines += [
            "",
            "<details><summary>Traceback</summary>",
            "",
            "```",
            public(latest.traceback),
            "```",
            "</details>",
        ]
    if latest and latest.breadcrumbs:
        lines += ["", "### Before it", "", "```"]
        lines += [f"{c.ts:%H:%M:%S} {c.kind:6} {public(c.message)}" for c in latest.breadcrumbs]
        lines += ["```"]
    title = public(f"{found.title}: {found.message}")[:120]
    body = "\n".join(lines)
    # Browsers and GitHub refuse very long addresses; the page shows the whole body to copy.
    return GithubIssue(
        title=title, body=body, url=f"{ISSUES_URL}?{urlencode({'title': title, 'body': body[:6000]})}"
    )
