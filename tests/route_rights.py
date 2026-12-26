"""Who may use which route: every route of the app, under the right it asks for.

``tests/test_route_rights.py`` calls each as nine callers. A new route needs a line here, under the
right it is meant to have; one that anybody may call is listed under ``open`` for all to see.
"""

from __future__ import annotations

PEOPLE = ("stranger", "viewer", "editor", "owner", "admin")  # with a browser's session
TOKENS = (
    "reading",
    "annotating",
    "elsewhere",
)  # the owner's: read only; no more than annotating; another project
SIGNED_IN = {*PEOPLE, *TOKENS}
CALLERS = ("nobody", *PEOPLE, *TOKENS)

# Whom each right lets in. The administrator belongs to no organisation: that they run the server gives
# them nobody's data.
ALLOWED: dict[str, set[str]] = {
    "open": set(CALLERS),
    "signed in": SIGNED_IN,
    "changes their own": SIGNED_IN - {"reading"},
    "a browser's session": set(PEOPLE),
    "every project": SIGNED_IN - {"reading", "elsewhere"},
    # Of a project.
    "reads": {"viewer", "editor", "owner", "reading", "annotating"},
    "reads, and says something of their own": {"viewer", "editor", "owner", "annotating"},
    "reads, in a browser": {"viewer", "editor", "owner"},
    "takes a copy out": {"viewer", "editor", "owner", "reading", "annotating"},
    "writes": {"editor", "owner", "annotating"},
    "adds and deletes files": {"editor", "owner", "annotating"},
    "changes the settings": {"editor", "owner", "annotating"},
    "decides": {"editor", "owner"},
    "owns": {"owner"},
    # Of an organisation.
    "belongs to it": {"viewer", "editor", "owner", "reading", "annotating"},
    "runs it": {"owner"},
    # Of something that is one person's: the owner's here.
    "it is theirs": {"owner", *TOKENS},
    "it is theirs, and changes": {"owner", "annotating", "elsewhere"},
    "it is theirs, and of a project": {"owner", "reading", "annotating"},
    "it is theirs, of a project, and changes": {"owner", "annotating"},
    "it is their team's": {"viewer", "editor", "owner", "reading", "annotating"},
    "it is theirs, in a browser": {"owner"},
    # Of the server.
    "administers the server": {"admin"},
}

# The action a right names to the plugins, which may refuse it to whoever may read or write.
NAMED = {"takes a copy out": "export", "adds and deletes files": "media", "changes the settings": "settings"}

RIGHTS: dict[str, str] = {
    "open": """
        GET /
        GET /api/v1/docs
        GET /api/v1/health
        GET /api/v1/openapi.json
        GET /api/v1/redoc
        GET /auth/2fa
        GET /auth/invite/{token}
        GET /auth/login
        GET /auth/logout
        GET /auth/profile
        GET /auth/register
        GET /auth/reset_password
        GET /settings
        GET /settings/admin
        POST /auth/2fa
        POST /auth/invite/{token}
        POST /auth/login
        POST /auth/passkey
        POST /auth/passkey/options
        POST /auth/register
        POST /auth/reset_password
    """,
    # A list is of what the caller may see, and of nothing else: other tests say so.
    "signed in": """
        GET /api/v1/agent/mcp
        GET /api/v1/agent/providers
        GET /api/v1/agent/sessions
        GET /api/v1/agent/status
        GET /api/v1/agent/tools
        GET /api/v1/agent/usage
        GET /api/v1/annotation-types
        GET /api/v1/devices
        GET /api/v1/jobs
        GET /api/v1/me
        GET /api/v1/me/2fa
        GET /api/v1/me/passkeys
        GET /api/v1/me/preferences
        GET /api/v1/me/sessions
        GET /api/v1/me/shortcuts
        GET /api/v1/me/tokens
        GET /api/v1/models
        GET /api/v1/orgs
        GET /api/v1/projects
        GET /api/v1/projects/suggest-name
        GET /api/v1/templates
        GET /api/v1/tracking
        GET /api/v1/webhooks/events
        POST /api/v1/agent/tools/{tool_name}
        POST /api/v1/client-errors
        POST /api/v1/segment/heartbeat
        POST /api/v1/segment/release
    """,
    "changes their own": """
        DELETE /api/v1/agent/mcp/clients/{client_id}
        DELETE /api/v1/me/preferences
        PATCH /api/v1/me/preferences
        PATCH /api/v1/me/shortcuts
        POST /api/v1/agent/providers
        POST /api/v1/uploads
        PUT /api/v1/me/shortcuts
    """,
    "a browser's session": """
        GET /auth/signed-in
        GET /dashboard/
        GET /projects/new
        GET /settings/account
        GET /settings/assistant
        GET /settings/organisations
        GET /settings/preferences
        GET /settings/security
        GET /settings/shortcuts
        POST /api/v1/agent/mcp/clients
        POST /api/v1/agent/mcp/snippets
        POST /api/v1/me/2fa/confirm
        POST /api/v1/me/2fa/disable
        POST /api/v1/me/2fa/enrol
        POST /api/v1/me/2fa/recovery-codes
        POST /api/v1/me/api-key
        POST /api/v1/me/passkeys
        POST /api/v1/me/passkeys/options
        POST /api/v1/me/password
        POST /api/v1/me/sessions/revoke-others
        POST /api/v1/me/tokens
        POST /auth/profile
        PUT /api/v1/agent/mcp
    """,
    "every project": """
        POST /api/v1/orgs
        POST /api/v1/projects
        POST /api/v1/projects/sample
    """,
    # Those that are no GET take a body and work something out of what may be read: a file to download,
    # or what a model sees, which is kept as a thumbnail is.
    "reads": """
        GET /api/v1/deliveries
        GET /api/v1/projects/{name}
        GET /api/v1/projects/{name}/analytics
        GET /api/v1/projects/{name}/class-balance
        GET /api/v1/projects/{name}/classes
        GET /api/v1/projects/{name}/classes/{class_name}/schema
        GET /api/v1/projects/{name}/columns
        GET /api/v1/projects/{name}/comments
        GET /api/v1/projects/{name}/depth/models
        GET /api/v1/projects/{name}/evaluations
        GET /api/v1/projects/{name}/evaluations/{evaluation_id}
        GET /api/v1/projects/{name}/flags
        GET /api/v1/projects/{name}/grid-view
        GET /api/v1/projects/{name}/guide
        GET /api/v1/projects/{name}/images
        GET /api/v1/projects/{name}/images/counts
        GET /api/v1/projects/{name}/images/page
        GET /api/v1/projects/{name}/images/position
        GET /api/v1/projects/{name}/images/{filename}/annotations
        GET /api/v1/projects/{name}/images/{filename}/camera
        GET /api/v1/projects/{name}/images/{filename}/comments
        GET /api/v1/projects/{name}/images/{filename}/compare
        GET /api/v1/projects/{name}/images/{filename}/depth
        GET /api/v1/projects/{name}/images/{filename}/depth/preview
        GET /api/v1/projects/{name}/images/{filename}/history
        GET /api/v1/projects/{name}/images/{filename}/mask
        GET /api/v1/projects/{name}/images/{filename}/pointcloud
        GET /api/v1/projects/{name}/images/{filename}/render
        GET /api/v1/projects/{name}/images/{filename}/sets
        GET /api/v1/projects/{name}/images/{filename}/thumbnail
        GET /api/v1/projects/{name}/items/{item_id}/response
        GET /api/v1/projects/{name}/queue
        GET /api/v1/projects/{name}/runs
        GET /api/v1/projects/{name}/runs/{run_id}
        GET /api/v1/projects/{name}/scenes/{filename}
        GET /api/v1/projects/{name}/scenes/{filename}/data
        GET /api/v1/projects/{name}/schema
        GET /api/v1/projects/{name}/schema/versions
        GET /api/v1/projects/{name}/sets/{set_id}/annotations
        GET /api/v1/projects/{name}/settings
        GET /api/v1/projects/{name}/statistics
        GET /api/v1/projects/{name}/tasks
        GET /api/v1/projects/{name}/text
        GET /api/v1/projects/{name}/uncertainty
        GET /api/v1/projects/{name}/versions
        GET /api/v1/projects/{name}/versions/commits
        GET /api/v1/projects/{name}/versions/commits/{sha}
        GET /api/v1/projects/{name}/versions/diff
        GET /api/v1/projects/{name}/versions/refs
        GET /api/v1/projects/{name}/videos
        GET /api/v1/projects/{name}/videos/{video_id}/annotations
        GET /api/v1/projects/{name}/videos/{video_id}/frames
        GET /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/picture
        GET /api/v1/projects/{name}/videos/{video_id}/tracks
        GET /api/v1/webhooks
        GET /api/v1/webhooks/{webhook_id}
        GET /api/v1/webhooks/{webhook_id}/deliveries
        POST /api/v1/agent/sessions
        POST /api/v1/projects/{name}/images/{filename}/box3d
        POST /api/v1/projects/{name}/images/{filename}/depth
        POST /api/v1/projects/{name}/images/{filename}/ocr
        POST /api/v1/projects/{name}/images/{filename}/segment
        POST /api/v1/projects/{name}/images/{filename}/segment/prepare
        POST /api/v1/projects/{name}/items/{item_id}/response:validate
        POST /api/v1/projects/{name}/scenes/{filename}/click-box
        POST /api/v1/projects/{name}/scenes/{filename}/fit-box
    """,
    "takes a copy out": """
        GET /api/v1/projects/{name}/exports/{token}/{filename}
        POST /api/v1/projects/{name}/exports
        POST /api/v1/projects/{name}/exports/contents
        POST /api/v1/projects/{name}/images/archive
    """,
    "reads, and says something of their own": """
        DELETE /api/v1/projects/{name}/comments/{comment_id}
        PATCH /api/v1/projects/{name}/comments/{comment_id}
        POST /api/v1/projects/{name}/guide/ack
        POST /api/v1/projects/{name}/images/{filename}/comments
        PUT /api/v1/projects/{name}/grid-view
    """,
    "reads, in a browser": """
        GET /annotation/{project_name}
        GET /projects/{filename:path}
        GET /projects/{name}/analytics
        GET /projects/{name}/runs
        GET /projects/{name}/settings
    """,
    "writes": """
        DELETE /api/v1/projects/{name}/annotations
        DELETE /api/v1/projects/{name}/annotations/{annotation_id}
        DELETE /api/v1/projects/{name}/predictions
        DELETE /api/v1/projects/{name}/sets/{set_id}
        PATCH /api/v1/projects/{name}/annotations/{annotation_id}
        PATCH /api/v1/projects/{name}/items/{item_id}/meta
        PATCH /api/v1/projects/{name}/tracks/{track_id}
        PATCH /api/v1/projects/{name}/tracks/{track_id}/attributes
        POST /api/v1/projects/{name}/depth
        POST /api/v1/projects/{name}/agent-sessions/{session_id}/undo
        POST /api/v1/projects/{name}/annotations/batch
        POST /api/v1/projects/{name}/annotations/delete
        POST /api/v1/projects/{name}/annotations/relabel
        POST /api/v1/projects/{name}/classes
        POST /api/v1/projects/{name}/classes/requests
        POST /api/v1/projects/{name}/flags/{flag_id}/resolve
        POST /api/v1/projects/{name}/images/bulk
        POST /api/v1/projects/{name}/images/{filename}/claim
        POST /api/v1/projects/{name}/images/{filename}/detect
        POST /api/v1/projects/{name}/images/{filename}/flags
        POST /api/v1/projects/{name}/images/{filename}/reading-order
        POST /api/v1/projects/{name}/images/{filename}/release
        POST /api/v1/projects/{name}/images/{filename}/sets
        POST /api/v1/projects/{name}/images/{filename}/skip
        POST /api/v1/projects/{name}/images/{filename}/time
        POST /api/v1/projects/{name}/items/meta
        POST /api/v1/projects/{name}/predictions
        POST /api/v1/projects/{name}/queue/next
        POST /api/v1/projects/{name}/runs/{run_id}/evaluate
        POST /api/v1/projects/{name}/scenes/{filename}/convert
        POST /api/v1/projects/{name}/scenes/{filename}/up
        POST /api/v1/projects/{name}/similarity/index
        POST /api/v1/projects/{name}/similarity/search
        POST /api/v1/projects/{name}/versions/commits
        POST /api/v1/projects/{name}/versions/tags
        POST /api/v1/projects/{name}/tracks/{track_id}/delete
        POST /api/v1/projects/{name}/tracks/{track_id}/merge
        POST /api/v1/projects/{name}/tracks/{track_id}/split
        POST /api/v1/projects/{name}/videos/{video_id}/tracking
        POST /api/v1/projects/{name}/videos/{video_id}/tracks
        POST /api/v1/templates
        PUT /api/v1/projects/{name}/images/{filename}/annotations
        PUT /api/v1/projects/{name}/images/{filename}/mask
        PUT /api/v1/projects/{name}/images/{filename}/predictions
        PUT /api/v1/projects/{name}/items/{item_id}/response
        PUT /api/v1/projects/{name}/sets/{set_id}/annotations
        PUT /api/v1/projects/{name}/videos/{video_id}/annotations
        PUT /api/v1/projects/{name}/videos/{video_id}/frames/{frame_number}/annotations
    """,
    "adds and deletes files": """
        DELETE /api/v1/projects/{name}/images
        POST /api/v1/projects/{name}/images
        POST /api/v1/projects/{name}/imports
    """,
    "changes the settings": """
        DELETE /api/v1/projects/{name}/versions/tags/{tag:path}
        DELETE /api/v1/webhooks/{webhook_id}
        PATCH /api/v1/projects/{name}/settings
        PATCH /api/v1/webhooks/{webhook_id}
        POST /api/v1/webhooks
        POST /api/v1/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver
        POST /api/v1/webhooks/{webhook_id}/secret
        POST /api/v1/webhooks/{webhook_id}/test
        PUT /api/v1/projects/{name}/style
    """,
    # What a token that may "read and annotate" is not given (docs/guides/account-security.md).
    "decides": """
        DELETE /api/v1/projects/{name}/classes/{class_name}
        DELETE /api/v1/projects/{name}/columns/{key}
        DELETE /api/v1/projects/{name}/tasks/{key}
        PATCH /api/v1/projects/{name}/columns/{key}
        PATCH /api/v1/projects/{name}/tasks/{key}
        POST /api/v1/projects/{name}/assignments
        POST /api/v1/projects/{name}/classes/delete
        POST /api/v1/projects/{name}/classes/merge
        POST /api/v1/projects/{name}/classes/rename
        POST /api/v1/projects/{name}/classes/{class_name}/rename
        POST /api/v1/projects/{name}/columns
        POST /api/v1/projects/{name}/images/{filename}/review
        POST /api/v1/projects/{name}/predictions/accept
        POST /api/v1/projects/{name}/tasks
        PUT /api/v1/projects/{name}/classes
        PUT /api/v1/projects/{name}/classes/{class_name}/schema
        PUT /api/v1/projects/{name}/guide
        PUT /api/v1/projects/{name}/schema
    """,
    "owns": """
        DELETE /api/v1/projects/{name}
        POST /api/v1/projects/{name}/archive
        POST /api/v1/projects/{name}/transfer
        POST /api/v1/projects/{name}/unarchive
        PUT /api/v1/projects/{name}/visibility
    """,
    "belongs to it": """
        GET /api/v1/orgs/{slug}/logo
        GET /api/v1/orgs/{slug}/members
    """,
    "runs it": """
        DELETE /api/v1/orgs/{slug}/invitations/{invitation_id}
        DELETE /api/v1/orgs/{slug}/logo
        DELETE /api/v1/orgs/{slug}/members/{username}
        GET /api/v1/orgs/{slug}/invitations
        POST /api/v1/orgs/{slug}/invitations
        PUT /api/v1/orgs/{slug}/logo
        PUT /api/v1/orgs/{slug}/members
    """,
    "it is theirs": """
        GET /api/v1/agent/providers/{provider_id}/models
        GET /api/v1/uploads/{upload_id}
        GET /api/v1/uploads/{upload_id}/annotations
        POST /api/v1/agent/providers/{provider_id}/test
    """,
    "it is theirs, and changes": """
        DELETE /api/v1/agent/providers/{provider_id}
        DELETE /api/v1/me/sessions/{session_id}
        DELETE /api/v1/uploads/{upload_id}
        PATCH /api/v1/agent/providers/{provider_id}
        PATCH /api/v1/me/passkeys/{passkey_id}
        POST /api/v1/uploads/{upload_id}/batch
        POST /api/v1/uploads/{upload_id}/files
        PUT /api/v1/uploads/{upload_id}/chunks
    """,
    "it is theirs, and of a project": """
        GET /api/v1/agent/sessions/{session_id}
        GET /api/v1/agent/sessions/{session_id}/messages
        GET /api/v1/jobs/{job_id}
        POST /api/v1/agent/sessions/{session_id}/messages
        POST /api/v1/agent/sessions/{session_id}/stop
    """,
    "it is their team's": """
        GET /api/v1/templates/{key}
    """,
    "it is theirs, of a project, and changes": """
        DELETE /api/v1/me/tokens/{token_id}
        DELETE /api/v1/agent/sessions/{session_id}
        DELETE /api/v1/jobs/{job_id}
        DELETE /api/v1/templates/{key}
        POST /api/v1/agent/sessions/{session_id}/approvals
    """,
    "it is theirs, in a browser": """
        DELETE /api/v1/me/passkeys/{passkey_id}
    """,
    "administers the server": """
        GET /admin
        DELETE /api/v1/admin/tokens/{token_id}
        GET /admin/{section}
        GET /api/v1/admin/audit
        GET /api/v1/admin/incidents
        GET /api/v1/admin/incidents/settings
        GET /api/v1/admin/incidents/summary
        GET /api/v1/admin/incidents/{incident_id}
        GET /api/v1/admin/incidents/{incident_id}/events
        GET /api/v1/admin/incidents/{incident_id}/github-issue
        GET /api/v1/admin/live
        GET /api/v1/admin/orgs
        GET /api/v1/admin/overview
        GET /api/v1/admin/projects
        GET /api/v1/admin/settings
        GET /api/v1/admin/storage
        GET /api/v1/admin/support-bundle
        GET /api/v1/admin/tokens
        GET /api/v1/admin/usage
        GET /api/v1/admin/users
        PATCH /api/v1/admin/incidents/{incident_id}
        POST /api/v1/admin/tokens
        POST /api/v1/admin/users/{user_id}
        POST /api/v1/agent/mcp/server
        PUT /api/v1/admin/incidents/settings
        PUT /api/v1/admin/settings/admins
        PUT /api/v1/admin/settings/agents
        PUT /api/v1/admin/settings/agents-administer
        PUT /api/v1/admin/signup
    """,
}


def right_of() -> dict[str, str]:
    """The right of each route, by its method and path."""
    found: dict[str, str] = {}
    for right, routes in RIGHTS.items():
        for route in filter(None, map(str.strip, routes.splitlines())):
            assert route not in found, f"{route} is listed twice"
            found[route] = right
    return found
