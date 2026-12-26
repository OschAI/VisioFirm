"""Annotation writes with provenance, concurrency control and an undo journal.

The REST routes, the MCP tools and the chat agent all write through here, so
three rules hold everywhere:

* **Provenance.** Every row records who produced it (``origin``), taken from
  the current :mod:`visiofirm.core.actor`.
* **Optimistic concurrency.** :mod:`~visiofirm.services.etags` fingerprints an image's rows; a
  write that names a stale fingerprint is refused (412) instead of silently
  overwriting a colleague or an agent.
* **Undo.** The first time an agent session touches an image, the image's full
  state is journalled, so :func:`~visiofirm.services.annotating.undoing.undo_session` can put everything back.
"""
