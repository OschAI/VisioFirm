"""Webhooks: signed deliveries of what happens, with retries and a log.

``events.emit`` raises every action a webhook can ask for. Each webhook that
matches gets a ``webhook_delivery`` row carrying the JSON payload, and the
dispatcher sends what is due, on threads of its own: a receiver that is down
or slow takes no job worker. A 5xx or a transport failure is put off with
exponential backoff.

The rows are the queue. ``next_attempt_at`` says when one may be tried (null:
now), and trying it starts by moving that time ahead in one statement, so of
several processes only one makes an attempt. If that process dies, the row
falls due again once the time has passed.
"""
