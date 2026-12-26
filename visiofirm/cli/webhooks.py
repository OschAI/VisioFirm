"""Webhooks of a project or a workspace."""

from __future__ import annotations

import argparse

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report
from visiofirm.cli.arguments import Commands, UsedWrongly, common, words
from visiofirm.cli.server import handle, remote_of
from visiofirm.schemas.webhooks import WebhookDelivery
from visiofirm.sdk._sync.webhooks import Webhooks


def _create(hooks: Webhooks, args: argparse.Namespace) -> int:
    if not args.url:
        raise UsedWrongly("webhooks create needs --url")
    events = words(args.events) or ["*"]
    made = hooks.create(args.url, events=events, name=args.name or "", enabled=args.enabled is not False)
    if args.json:
        print_json(made)
        return 0
    console.success(f"Created webhook {made.id} ({made.name or made.url})")
    console.info(f"Signing secret (shown once): {made.secret}")
    return 0


def _update(hooks: Webhooks, args: argparse.Namespace) -> int:
    changed = hooks.update(
        _hook(args), url=args.url, events=words(args.events), name=args.name, enabled=args.enabled
    )
    if args.json:
        print_json(changed)
        return 0
    console.success(f"Webhook {changed.id}: {', '.join(changed.events)} to {changed.url}")
    console.info("On" if changed.enabled else "Off")
    return 0


def _secret(hooks: Webhooks, args: argparse.Namespace) -> int:
    renewed = hooks.rotate_secret(_hook(args))
    if args.json:
        print_json(renewed)
        return 0
    console.success(f"Webhook {renewed.id} signs with a new secret; the old one no longer works")
    console.info(f"Signing secret (shown once): {renewed.secret}")
    return 0


def _delete(hooks: Webhooks, args: argparse.Namespace) -> int:
    hooks.delete(_hook(args))
    return report(args, None, f"Deleted webhook {args.webhook_id}")


def _test(hooks: Webhooks, args: argparse.Namespace) -> int:
    sent = hooks.test(_hook(args))
    if args.json:
        print_json(sent)
        return 0
    console.info(f"Test delivery {sent.id}: {sent.status} ({sent.response_status or sent.error})")
    return 0


def _redeliver(hooks: Webhooks, args: argparse.Namespace) -> int:
    webhook_id = _hook(args)
    if args.delivery_id is None:
        raise UsedWrongly("webhooks redeliver needs a delivery id")
    sent = hooks.redeliver(webhook_id, args.delivery_id)
    if args.json:
        print_json(sent)
        return 0
    console.info(f"Redelivery {sent.id}: {sent.status}")
    return 0


def _deliveries(hooks: Webhooks, args: argparse.Namespace) -> int:
    listed: list[WebhookDelivery] = hooks.deliveries(args.webhook_id, status=args.status, limit=args.limit)
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Id", "Webhook", "Event", "Status", "Attempts", "Response", "Ms"],
        [
            [
                item.id,
                item.webhook_id,
                item.event,
                item.status,
                item.attempts,
                item.response_status or item.error,
                item.duration_ms,
            ]
            for item in listed
        ],
    )
    return 0


def _list(hooks: Webhooks, args: argparse.Namespace) -> int:
    listed = hooks.list()
    if args.json:
        print_json(listed)
        return 0
    console.table(
        ["Id", "Name", "URL", "Events", "Enabled", "Last status"],
        [
            [
                item.id,
                item.name,
                item.url,
                ", ".join(item.events),
                "yes" if item.enabled else "no",
                item.last_status,
            ]
            for item in listed
        ],
    )
    return 0


ACTIONS = {
    "list": _list,
    "create": _create,
    "update": _update,
    "secret": _secret,
    "delete": _delete,
    "test": _test,
    "redeliver": _redeliver,
    "deliveries": _deliveries,
}


def _hook(args: argparse.Namespace) -> int:
    webhook_id: int | None = args.webhook_id
    if webhook_id is None:
        raise UsedWrongly(f"webhooks {args.action} needs a webhook id")
    return webhook_id


def webhooks(args: argparse.Namespace) -> int:
    """A project's or workspace's webhook subscriptions, and their delivery log."""
    if args.org and args.project:
        raise UsedWrongly("Name a --project or an --org, not both")
    hooks = remote_of(args).org_webhooks(args.org) if args.org else handle(args).webhooks
    return ACTIONS[args.action](hooks, args)


def add_commands(sub: Commands) -> None:
    p = sub.add_parser(
        "webhooks",
        help="A project's or workspace's webhook subscriptions: list, create, update, test...",
    )
    common(p)
    p.add_argument("--org", help="The workspace whose own subscriptions these are, instead of a project's.")
    p.add_argument(
        "action",
        nargs="?",
        default="list",
        choices=[*ACTIONS],
    )
    p.add_argument("webhook_id", nargs="?", type=int, help="The subscription's id.")
    p.add_argument("--url", help="create, update: the http(s) URL events are POSTed to.")
    p.add_argument("--events", help="create, update: comma-separated event names or globs.")
    p.add_argument("--name", help="create, update: a label for the subscription.")
    state = p.add_mutually_exclusive_group()
    state.add_argument(
        "--enable", dest="enabled", action="store_true", default=None, help="update: turn it on."
    )
    state.add_argument(
        "--disable", dest="enabled", action="store_false", default=None, help="create, update: turn it off."
    )
    p.add_argument("--status", choices=["pending", "success", "failed"], help="deliveries: filter by status.")
    p.add_argument("--delivery-id", dest="delivery_id", type=int, help="redeliver: the delivery to resend.")
    p.add_argument("--limit", type=int, default=50, help="deliveries: at most this many.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=webhooks)
