"""Which webhook subscriptions and deliveries somebody may see, and which they may change.

A project's subscriptions are managed by its editors and owners, an organisation's by its owners and the
install's administrators.
"""

from __future__ import annotations

from collections.abc import Iterable

from visiofirm.accounts.access import authorise_project, project_root, refuse_archived
from visiofirm.accounts.administrators import may_administer
from visiofirm.accounts.user import User
from visiofirm.core.actor import require_every_project, require_scope
from visiofirm.db import projects, webhook_deliveries
from visiofirm.db.organisations import OrganisationStore
from visiofirm.db.webhooks import Reach
from visiofirm.errors import AuthorizationFailed, NotFound, ValidationFailed, VisioFirmError
from visiofirm.schemas.webhooks import DeliveryStatus, WebhookCreate, WebhookDelivery, WebhookOut
from visiofirm.services.webhooks import endpoints


def _no_project_limit() -> None:
    """A token limited to some projects cannot see or manage organisation-wide subscriptions."""
    require_every_project("This token is limited to some projects; use the project's webhooks instead")


def organisation_id(orgs: OrganisationStore, slug: str, user_id: int, *, administer: bool) -> int:
    _no_project_limit()
    found = orgs.organisation_by_slug(slug)
    role = orgs.role_in(found.org_id, user_id)
    admin = may_administer(user_id)
    if role is None and not admin:
        raise NotFound("Workspace not found", org=slug)
    if administer:
        require_scope("admin")
        if not (admin or (role is not None and role.can_administer)):
            raise AuthorizationFailed(
                "Only an owner can manage this workspace's webhooks",
                role=str(role) if role else None,
            )
    return found.org_id


def _project(orgs: OrganisationStore, name: str, user_id: int, *, write: bool) -> tuple[int, int, str]:
    root = project_root(name)
    authorise_project(root.name, user_id, write=write, action="settings" if write else None)
    record = orgs.project_record(root.name)
    if record is None:
        raise NotFound("Project not found", project=name)
    project_id = projects.id_of(record.name)
    if project_id is None:
        raise NotFound("Project not found", project=name)
    org_slug = orgs.organisation(record.org_id).slug
    return project_id, record.org_id, org_slug


def _visible_projects(orgs: OrganisationStore, user_id: int) -> list[str]:
    """The project folders this account may see; hidden projects' hooks stay hidden."""
    return [record.name for record in orgs.projects_visible_to(user_id)]


def _require(orgs: OrganisationStore, found: WebhookOut, user_id: int, *, write: bool) -> None:
    """Refuse an account that may not see the subscription, or with ``write`` not manage it."""
    if found.project is not None:
        _project(orgs, found.project, user_id, write=write)
        return
    if write:
        require_scope("write")
    organisation_id(orgs, found.org, user_id, administer=write)


def _managed(orgs: OrganisationStore, found: Iterable[WebhookOut], user_id: int) -> set[int]:
    """Those of the subscriptions that this account may change."""
    manages: dict[tuple[str, str | None], bool] = {}
    for where, item in {(item.org, item.project): item for item in found}.items():
        try:
            _require(orgs, item, user_id, write=True)
            manages[where] = True
        except VisioFirmError:
            manages[where] = False
    return {item.id for item in found if manages[(item.org, item.project)]}


def _shown(orgs: OrganisationStore, found: list[WebhookOut], user_id: int) -> list[WebhookOut]:
    """The subscriptions as this account may read them.

    An address often carries its receiver's token, in the path or the query
    string, so it is whole only for those who may change the subscription.
    """
    managed = _managed(orgs, found, user_id)
    return [
        item if item.id in managed else item.model_copy(update={"url": endpoints.shown_url(item.url)})
        for item in found
    ]


def _shown_deliveries(
    orgs: OrganisationStore, found: list[WebhookDelivery], user_id: int
) -> list[WebhookDelivery]:
    """The same for a log: a receiver's answer may repeat the address it was sent to."""
    ids = {item.webhook_id for item in found}
    managed = _managed(orgs, endpoints.list_webhooks(Reach(ids=ids)), user_id)
    return [
        item if item.webhook_id in managed else item.model_copy(update={"response_excerpt": None})
        for item in found
    ]


def accessible(webhook_id: int, user_id: int, orgs: OrganisationStore, *, write: bool) -> WebhookOut:
    """The subscription, if this account may see it, or with ``write`` manage it.

    One of a project or organisation the caller may not see answers as one
    that does not exist: an id must not tell their names.
    """
    found = endpoints.get_webhook(webhook_id)
    try:
        _require(orgs, found, user_id, write=False)
    except (NotFound, AuthorizationFailed):
        raise NotFound("Webhook not found", webhook_id=webhook_id) from None
    if write:
        _require(orgs, found, user_id, write=True)
        if found.project is not None:
            refuse_archived(project_root(found.project).name)
        return found
    return _shown(orgs, [found], user_id)[0]


def subscriptions(
    orgs: OrganisationStore, user_id: int, *, project: str | None, org: str | None
) -> list[WebhookOut]:
    """Those that hear a project, its organisation's included; those of an organisation; or all this account may see."""
    if project is not None:
        _project_id, org_id, _slug = _project(orgs, project, user_id, write=False)
        heard_by = Reach(org_id=org_id, visible_projects=[project_root(project).name])
        return _shown(orgs, endpoints.list_webhooks(heard_by), user_id)
    admin = may_administer(user_id)
    if org is not None:
        org_id = organisation_id(orgs, org, user_id, administer=False)
        visible = None if admin else _visible_projects(orgs, user_id)
        found = endpoints.list_webhooks(Reach(org_id=org_id, visible_projects=visible))
        return _shown(orgs, found, user_id)
    _no_project_limit()
    if admin:
        return _shown(orgs, endpoints.list_webhooks(Reach()), user_id)
    visible = _visible_projects(orgs, user_id)
    merged: dict[int, WebhookOut] = {}
    for organisation, _role in orgs.organisations_for(user_id):
        for item in endpoints.list_webhooks(Reach(org_id=organisation.org_id, visible_projects=visible)):
            merged[item.id] = item
    newest_first = sorted(merged.values(), key=lambda item: item.id, reverse=True)
    return _shown(orgs, newest_first, user_id)


def _deliveries(
    orgs: OrganisationStore,
    user_id: int,
    *,
    webhook_id: int | None,
    project: str | None,
    org: str | None,
    status: DeliveryStatus | None,
    limit: int,
) -> list[WebhookDelivery]:
    if webhook_id is not None:
        accessible(webhook_id, user_id, orgs, write=False)
        return webhook_deliveries.newest(Reach(ids=[webhook_id]), status=status, limit=limit)
    if project is not None:
        project_id, _org_id, _slug = _project(orgs, project, user_id, write=False)
        return webhook_deliveries.newest(Reach(project_id=project_id), status=status, limit=limit)
    admin = may_administer(user_id)
    if org is not None:
        org_id = organisation_id(orgs, org, user_id, administer=False)
        visible = None if admin else _visible_projects(orgs, user_id)
        return webhook_deliveries.newest(
            Reach(org_id=org_id, visible_projects=visible), status=status, limit=limit
        )
    _no_project_limit()
    if admin:
        return webhook_deliveries.newest(Reach(), status=status, limit=limit)
    visible = _visible_projects(orgs, user_id)
    merged: dict[int, WebhookDelivery] = {}
    for organisation, _role in orgs.organisations_for(user_id):
        for delivery in webhook_deliveries.newest(
            Reach(org_id=organisation.org_id, visible_projects=visible), status=status, limit=limit
        ):
            merged[delivery.id] = delivery
    return sorted(merged.values(), key=lambda item: (item.created_at, item.id), reverse=True)[:limit]


def delivery_log(
    orgs: OrganisationStore,
    user_id: int,
    *,
    webhook_id: int | None = None,
    project: str | None = None,
    org: str | None = None,
    status: DeliveryStatus | None,
    limit: int,
) -> list[WebhookDelivery]:
    """Deliveries of one subscription, a project, an organisation, or all this account may see."""
    found = _deliveries(
        orgs, user_id, webhook_id=webhook_id, project=project, org=org, status=status, limit=limit
    )
    return _shown_deliveries(orgs, found, user_id)


def owner_of(body: WebhookCreate, user: User, orgs: OrganisationStore) -> tuple[int, int | None]:
    """The organisation and project a new subscription belongs to, if this account may add it there."""
    if body.project is not None:
        project_id, org_id, org_slug = _project(orgs, body.project, user.id, write=True)
        refuse_archived(project_root(body.project).name)
        if body.org is not None and body.org != org_slug:
            raise ValidationFailed(
                "The project belongs to another workspace", project=body.project, org=body.org
            )
    else:
        _no_project_limit()
        require_scope("admin")
        if body.org is not None:
            org_id = organisation_id(orgs, body.org, user.id, administer=True)
        else:
            personal = orgs.personal_organisation(user.id, user.username)
            org_id = personal.org_id
            role = orgs.role_in(org_id, user.id)
            if not may_administer(user.id) and (role is None or not role.can_administer):
                raise AuthorizationFailed("Only an owner can create workspace webhooks")
        project_id = None
    return org_id, project_id
