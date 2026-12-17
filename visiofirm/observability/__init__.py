"""Error tracing: request ids, structured logs, incidents and the optional exporters.

* :mod:`.context` gives every request an id, echoes it back and stamps it on
  every log record.
* :mod:`.logs` configures logging once: JSON lines to
  ``<cache>/logs/visiofirm.jsonl`` and readable lines on the console.
* :mod:`.incidents` groups unexpected errors from the server, jobs, agents and
  browsers into incidents an administrator reviews.
* :mod:`.redact` keeps secrets and personal data out of all of it.
* :mod:`.exporters` wires Sentry and OpenTelemetry when, and only when, they
  are configured.
* :mod:`.bundle` writes the redacted zip ``visiofirm support-bundle`` hands out.
"""
