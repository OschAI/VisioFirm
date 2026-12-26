"""Incidents: unexpected errors from the server, jobs, agents and browsers, grouped by where they happen.

An incident is one bug in one place. Its fingerprint hashes the source, the
error's type, where it happened (a route template, a job kind, a tool, a page)
and the frames of VisioFirm's own code with their line numbers left out, so an
upgrade that moves a line keeps the group. Its id is the fingerprint's start,
known before anything is written, so a client is told the id even when the
database is the thing that failed.

Expected refusals (400, 403, 404, 409...) are not incidents. Everything stored
is redacted first (:mod:`visiofirm.observability.redact`); only the newest
``max_events`` occurrences of an incident are kept, for ``retention_days``.
"""
