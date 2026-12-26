"""What people say about an image: review flags, comments and issues."""

from __future__ import annotations

import argparse
from typing import get_args

from visiofirm.cli import console
from visiofirm.cli.answers import print_json, report
from visiofirm.cli.arguments import Commands, UsedWrongly, common, number
from visiofirm.cli.server import handle
from visiofirm.schemas.comments import IssueCategory


def flags(args: argparse.Namespace) -> int:
    """Review flags: list them, add one to an image, or resolve one."""
    project = handle(args)
    if args.action == "add":
        if not args.target or not args.text:
            raise UsedWrongly("flags add needs an image and a reason")
        made = project.flag(args.target, args.text, annotation_id=args.annotation)
        return report(args, made, f"Flag {made.id} on {made.image}")
    if args.action == "resolve":
        done = project.resolve_flag(number(args.target, "flags resolve"), args.text or "")
        return report(args, done, f"Resolved flag {done.id}")
    found = project.flags(include_resolved=args.all, image=args.target)
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Image", "Annotation", "Reason", "Created", "Resolution"],
        [
            [
                item.id,
                item.image or "",
                item.annotation_id or "",
                item.reason,
                item.created_at,
                (item.resolution or "resolved") if item.resolved_at else "",
            ]
            for item in found
        ],
    )
    return 0


def comments(args: argparse.Namespace) -> int:
    """Comments and issues: list them, add one, reply, resolve or reopen."""
    project = handle(args)
    if args.action == "add":
        if not args.target or not args.text:
            raise UsedWrongly("comments add needs an image and a text")
        made = project.comment(args.target, args.text, parent_id=args.reply_to, issue=args.issue)
        return report(args, made, f"Comment {made.id} on {made.image}")
    if args.action in ("resolve", "reopen"):
        comment_id = number(args.target, f"comments {args.action}")
        done = project.resolve_comment(comment_id, resolved=args.action == "resolve")
        return report(args, done, f"Comment {done.id} is {'resolved' if done.resolved else 'open'}")
    found = project.comments(
        args.target, unresolved=args.unresolved, mentions_me=args.mentions_me, issues=args.issues
    )
    if args.json:
        print_json(found)
        return 0
    console.table(
        ["Id", "Image", "Author", "Kind", "State", "Text"],
        [
            [
                item.id,
                item.image,
                item.author,
                item.category or item.kind,
                "resolved" if item.resolved else "open",
                item.body,
            ]
            for item in found
        ],
    )
    return 0


def add_commands(sub: Commands) -> None:
    p = sub.add_parser("flags", help="Review flags: list, add, resolve.")
    common(p)
    p.add_argument("action", nargs="?", choices=["list", "add", "resolve"], default="list")
    p.add_argument("target", nargs="?", help="list, add: an image; resolve: the flag's id.")
    p.add_argument("text", nargs="?", help="add: the reason; resolve: the answer.")
    p.add_argument("--annotation", type=int, metavar="ID", help="add: flag this annotation.")
    p.add_argument("--all", action="store_true", help="list: the resolved ones too.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=flags)

    p = sub.add_parser("comments", help="Comments and issues: list, add, resolve, reopen.")
    common(p)
    p.add_argument("action", nargs="?", choices=["list", "add", "resolve", "reopen"], default="list")
    p.add_argument("target", nargs="?", help="list, add: an image; resolve, reopen: the comment's id.")
    p.add_argument("text", nargs="?", help="add: what to say; @username asks a member.")
    p.add_argument("--reply-to", type=int, metavar="ID", help="add: answer this comment.")
    p.add_argument("--issue", choices=get_args(IssueCategory), help="add: file it as an issue.")
    p.add_argument("--unresolved", action="store_true", help="list: the open ones.")
    p.add_argument("--mentions-me", action="store_true", help="list: those that name you.")
    p.add_argument("--issues", action="store_true", help="list: only issues.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=comments)
