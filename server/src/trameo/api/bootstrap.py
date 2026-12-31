"""Wiring of the services at startup (composition root).

The business modules do not know each other: they are joined here. Operations that touch
several of them (creating a workspace with its owner and its welcome page, accepting an
invitation…) therefore live here too.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal, cast
from uuid import UUID

from pycrdt import Doc, XmlFragment
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access import AccessService, Membership, Role, allows
from trameo.access import Action as RoleAction
from trameo.access.scope import cap_role
from trameo.ai import AiService, KeyBox
from trameo.api.page_transfer import TransferSlots
from trameo.api.print_tickets import PrintTickets
from trameo.api.reading_list import ReadingConnections
from trameo.api.sync_tickets import SyncTickets
from trameo.automations import AutomationService, Limits, StepError, full_registry
from trameo.automations.webhook import webhook_action
from trameo.blocks import (
    BlockRegistry,
    LoadSynced,
    collect_file_ids,
    collect_synced_ids,
    fragment_to_json,
    installed_modules,
)
from trameo.comments import (
    CommentProjector,
    CommentService,
    parse_comments_doc_id,
    review_stored,
    whole,
)
from trameo.core.actor import Acting
from trameo.core.config import Settings
from trameo.core.disk import keep_free
from trameo.core.i18n import tr
from trameo.documents import (
    CONTENT,
    PAGES,
    DocumentService,
    TreeProjector,
    initial_workspace,
    page_in_tree,
    projected_nodes,
    read_tags,
)
from trameo.documents.covers import cover_file_ids, cover_ref_key
from trameo.documents.page_links import page_doc_links, root_doc_links
from trameo.documents.properties import property_file_ids
from trameo.documents.row_template import has_template_content, template_rows
from trameo.documents.search_text import (
    body_text,
    page_content,
    page_levels,
    root_props,
    row_props,
)
from trameo.files import AttachmentInfo, FileService, LocalStorage, ReferenceProjector
from trameo.identity import IdentityService, SessionUser, UserInfo
from trameo.identity.oauth import OAuthService
from trameo.identity.tokens import TokenService
from trameo.instance import SettingsService
from trameo.jobs.notifications import build_notifications
from trameo.jobs.reading import (
    ExpandPage,
    RowTemplates,
    member_names,
    page_expander,
    readable_file,
    synced_loader,
)
from trameo.links import LinkProjector, LinkReaders, LinkService
from trameo.notifications import NotificationService
from trameo.pdf import PdfRenderer
from trameo.plugins.service import ExtensionService
from trameo.search import (
    DocumentTexts,
    IndexedBody,
    SearchIndexer,
    SearchService,
    SemanticIndex,
)
from trameo.sync import Decision, DocStore, SyncHub
from trameo.sync.hub import Action, DocumentRemoved
from trameo.transfer import ImportJobs
from trameo.transfer.workspace_archive import ROOT_TYPES
from trameo.workspaces import WorkspaceInfo, WorkspaceService, parse_root_doc_id, root_doc_id

logger = logging.getLogger(__name__)

# How long a role read from the database is used without reading it again. Sync checks
# the write right on every update: without a cache, every keystroke would make a query.
# A change of rights made in this process empties the cache and closes the connections
# concerned; this delay only matters for the other processes.
ROLE_TTL = 30.0
MAX_CACHED_PAGES = 50_000


@dataclass(slots=True)
class DocumentAuthorizer:
    """Decides who may read or write a sync document.

    - Root document of a workspace (`space-<id>`): the user's role on the workspace.
    - Page document (`<uuid>`): the role on the workspace that holds the page, found in
      the tree projection, or in the in-memory tree if the page was just created (the
      projection follows with a short delay).
    - A page that no accessible tree holds yet stays "pending": the client may have
      created it offline, and the tree that holds it is on its way.
    - A page id is owned forever by the first workspace that held it (`PageOwner`): once
      the page is deleted for good, only that workspace's members may still open it, and
      an id reserved for nobody is refused.
    - Comments of a page (`comments-<uuid>`, ADR 0031): read with the page, written with
      the `comment` right; `check` then verifies what each update changes.
    - Any other document is refused.
    """

    access: AccessService
    documents: DocumentService
    projector: TreeProjector
    hub: SyncHub | None = None
    _roles: dict[tuple[UUID, UUID], tuple[float, Role | None]] = field(default_factory=dict)
    _pages: dict[UUID, UUID] = field(default_factory=dict)

    async def role(self, principal: SessionUser, workspace_id: UUID) -> Role | None:
        """The role of a connection's account, capped by the connection's own token: a
        decision may be taken from another connection's task (pending subscriptions, #287),
        whose context holds another token."""
        user_id = principal.user.id
        key = (user_id, workspace_id)
        cached = self._roles.get(key)
        now = time.monotonic()
        if cached is not None and cached[0] > now:
            return cap_role(user_id, workspace_id, cached[1], principal.token)
        # The cache is shared by every request: it keeps the stored role, and each request
        # caps it with its own token (ADR 0037).
        role = await self.access.stored_role(user_id, workspace_id)
        self._roles[key] = (now + ROLE_TTL, role)
        return cap_role(user_id, workspace_id, role, principal.token)

    def forget(self, user_id: UUID | None = None) -> None:
        if user_id is None:
            self._roles.clear()
        else:
            for key in [k for k in self._roles if k[0] == user_id]:
                del self._roles[key]

    def _remember(self, page_id: UUID, workspace_id: UUID) -> UUID:
        if len(self._pages) >= MAX_CACHED_PAGES:
            self._pages.clear()
        # A page never changes workspace: the mapping is kept.
        self._pages[page_id] = workspace_id
        return workspace_id

    async def _page_workspace(
        self, principal: SessionUser, page_id: UUID
    ) -> UUID | Literal[False] | None:
        """The workspace of a page, None while unknown (pending), False if nobody owns it."""
        known = self._pages.get(page_id)
        if known is not None:
            return known
        claim = await self.documents.page_workspace(page_id)
        if claim is not None:
            if claim.workspace_id is None:
                return False
            return self._remember(page_id, claim.workspace_id)
        memberships = await self.access.memberships_of(principal.user.id, principal.token)
        if self.hub is not None:
            for membership in memberships:
                root = self.hub.loaded_doc(root_doc_id(membership.workspace_id))
                if root is not None and page_in_tree(root, page_id):
                    # Reserved at once, without waiting for the tree projection: a page
                    # deleted for good before it would otherwise leave its id free (#192).
                    owner = await self.documents.claim_page(page_id, membership.workspace_id)
                    if owner.workspace_id is None:
                        return False
                    return self._remember(page_id, owner.workspace_id)
        # The tree is no longer in memory, but its projection may not be written yet.
        if any(self.projector.pending(m.workspace_id) for m in memberships):
            await self.projector.flush()
            page = await self.documents.get_page(page_id)
            if page is not None:
                return page.workspace_id
        return None

    async def __call__(self, principal: object, doc_id: str, action: Action) -> Decision:
        if not isinstance(principal, SessionUser):
            return "deny"
        needed: Literal["read", "comment", "write"] = action
        workspace_id = parse_root_doc_id(doc_id)
        if workspace_id is None:
            page_id = parse_comments_doc_id(doc_id)
            if page_id is not None:
                if action == "write":
                    needed = "comment"
            else:
                try:
                    page_id = UUID(doc_id)
                except ValueError:
                    return "deny"
                if str(page_id) != doc_id:
                    return "deny"
            found = await self._page_workspace(principal, page_id)
            if found is False:
                return "deny"
            if found is None:
                return "pending"
            workspace_id = found
        role = await self.role(principal, workspace_id)
        return "allow" if allows(role, needed) else "deny"

    async def check(
        self, principal: object, doc_id: str, doc: Doc[Any], update: bytes
    ) -> bytes | None:
        """The update to apply for a connection's one, None if what it changes is refused
        (ADR 0031): only comments documents are checked; the write right was granted just
        before."""
        page_id = parse_comments_doc_id(doc_id)
        if page_id is None:
            return update
        if not isinstance(principal, SessionUser):
            return None
        workspace_id = await self._page_workspace(principal, page_id)
        if not workspace_id:
            return None
        role = await self.role(principal, workspace_id)
        # Away from the loop: the check reads all the comments of the page. It is given their
        # bytes, not the document, which others read meanwhile. The room stays locked, so
        # nothing is added to it before the answer.
        actor, may_manage = str(principal.user.id), allows(role, "manage")
        reason, checked = await asyncio.to_thread(
            review_stored, doc.get_update(), update, actor, may_manage
        )
        if reason is not None:
            logger.warning("comments of page %s: update refused (%s)", page_id, reason)
            return None
        return checked


async def load_held_doc(hub: SyncHub, store: DocStore, doc_id: str) -> Doc[Any]:
    """A document as held in memory by the hub, else as stored."""
    loaded = hub.loaded_doc(doc_id)
    return loaded if loaded is not None else (await store.load(doc_id)).doc


@dataclass(slots=True)
class Services:
    engine: AsyncEngine
    store: DocStore
    identity: IdentityService
    access: AccessService
    workspaces: WorkspaceService
    documents: DocumentService
    projector: TreeProjector
    hub: SyncHub
    authorizer: DocumentAuthorizer
    blocks: BlockRegistry
    files: FileService
    references: ReferenceProjector
    # Cover files of the root documents (#15).
    covers: ReferenceProjector
    settings: Settings
    imports: ImportJobs
    # Full-text search (ADR 0021).
    search: SearchService
    indexer: SearchIndexer
    # Links between pages (#98, ADR 0056).
    links: LinkService
    link_projector: LinkProjector
    # Index by meaning (ADR 0033), filled by the worker.
    semantic: SemanticIndex
    # Comments (ADR 0031).
    comments: CommentService
    comment_projector: CommentProjector
    # Notifications (ADR 0037).
    notifications: NotificationService
    # AI providers and chatbot (ADR 0032).
    ai: AiService
    # Automations (ADR 0038); runs advanced by `AutomationRunner`.
    automations: AutomationService
    # Personal access tokens (ADR 0037).
    tokens: TokenService
    # OAuth for MCP connectors (#498, ADR 0059).
    oauth: OAuthService
    # Settings of the instance, and the PDF made by the server (ADR 0038).
    instance: SettingsService
    pdf: PdfRenderer
    print_tickets: PrintTickets
    # How the native clients open the sync WebSocket (ADR 0041).
    sync_tickets: SyncTickets
    # The clients waiting to be connected to the reading list (ADR 0060).
    reading: ReadingConnections
    # Extension modules installed from the interface (#108).
    extensions: ExtensionService
    # Import runner (ADR 0010), created once the services are gathered.
    importer: Any = None
    # Moves and copies between workspaces, a few at a time.
    transfers: TransferSlots = field(default_factory=TransferSlots)

    async def load_doc(self, doc_id: str) -> Doc[Any]:
        """A document as held in memory by the hub, else as stored."""
        return await load_held_doc(self.hub, self.store, doc_id)

    def synced_loader(self, workspace_id: UUID) -> LoadSynced:
        """Content of the synced blocks shown in a page of this workspace (ADR 0028)."""
        return synced_loader(self.documents, self.load_doc, workspace_id)

    async def people(self, workspace_id: UUID) -> dict[str, str]:
        """Account id → name of the members of a workspace (never an e-mail)."""
        return await member_names(self.access, self.identity, workspace_id)

    def page_expander(
        self, workspace_id: UUID, levels: tuple[str, ...] | None = None
    ) -> ExpandPage:
        """What pages of this workspace show from elsewhere, for every read but the editor:
        template content of rows (#347), synced blocks (ADR 0028). With `levels` (a model
        reads it), only what comes from pages whose AI access is one of them (#670)."""

        async def people() -> dict[str, str]:
            return await self.people(workspace_id)

        return page_expander(self.documents, self.load_doc, workspace_id, people, levels)

    def revoke_user(self, user_id: UUID) -> None:
        """Their rights changed: forget the cache and close their sync connections."""
        self.authorizer.forget(user_id)
        self.hub.revoke(lambda p: isinstance(p, SessionUser) and p.user.id == user_id)

    def revoke_session(self, session: bytes) -> None:
        self.hub.revoke(lambda p: isinstance(p, SessionUser) and p.session == session)


def page_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Attached files cited by the content of a page, or by the values of the file
    properties of a database's rows (#24)."""
    found = collect_file_ids(fragment_to_json(doc.get(CONTENT, type=XmlFragment)))
    return found | property_file_ids(doc)


def build_services(engine: AsyncEngine, settings: Settings) -> Services:
    keep_free(settings.min_free_disk_bytes)
    store = DocStore(engine)
    documents = DocumentService(engine)
    projector = TreeProjector(documents)
    access = AccessService(engine, IdentityService.active_among)
    authorizer = DocumentAuthorizer(access, documents, projector)
    files = FileService(engine, LocalStorage(settings.files_dir), settings.max_upload_bytes)

    async def workspace_of(page_id: UUID) -> UUID | None:
        page = await documents.get_page(page_id)
        return None if page is None else page.workspace_id

    async def may_read(user_id: UUID, attachment: AttachmentInfo) -> bool:
        return await readable_file(access, files, user_id, attachment)

    references = ReferenceProjector(files, page_file_ids, workspace_of, may_read)
    # Cover files (#15) are read from the root document, one reference key per workspace.
    cover_keys: dict[UUID, UUID] = {}

    async def cover_workspace(key: UUID) -> UUID | None:
        return cover_keys.get(key)

    covers = ReferenceProjector(files, cover_file_ids, cover_workspace, may_read)

    identity = IdentityService(engine)
    search = SearchService(engine)

    # The same as `Services.people` and `Services.load_doc`, for what is built before them.
    people = partial(member_names, access, identity)

    async def load_doc(doc_id: str) -> Doc[Any]:
        return await load_held_doc(hub, store, doc_id)  # the hub is made further down

    # One registry for the indexing and the services (#558).
    registry = BlockRegistry(installed_modules())

    # Kept between the rows indexed one after the other.
    row_templates = RowTemplates()

    async def page_body(page_id: UUID, doc: Doc[Any]) -> IndexedBody:
        # Read at once: no update can come in between.
        content = page_content(doc)
        ids = collect_synced_ids(content)
        if ids or has_template_content(content):
            workspace_id = await workspace_of(page_id)

            async def names() -> dict[str, str]:
                return await people(workspace_id) if workspace_id is not None else {}

            # The indexed text is also what is embedded for search by meaning (#112): what the
            # page shows from pages more restricted than itself is left out (#670); the
            # source pages are indexed on their own.
            page = await documents.get_page(page_id)
            level = page.ai_access if page is not None else "all"
            levels = {"all": ("all",), "local": ("all", "local")}.get(level)
            expand = page_expander(documents, load_doc, workspace_id, names, levels, row_templates)
            content = await expand(content, page_id)
        return IndexedBody(body_text(content, registry), tuple(ids))

    texts = DocumentTexts(
        body=page_body,
        root_props=root_props,
        row_props=row_props,
        ai_levels=page_levels,
        root_doc_id=root_doc_id,
        template_rows=template_rows,
    )
    indexer = SearchIndexer(search, texts, people, workspace_of, load_doc)
    links = LinkService(engine)
    link_projector = LinkProjector(
        links, LinkReaders(page_doc_links, root_doc_links, root_doc_id), workspace_of, load_doc
    )
    notifications = build_notifications(engine, settings, identity, access, documents)
    comments = CommentService(engine, notifications)

    async def page_readers(page_id: UUID) -> set[str] | None:
        workspace_id = await workspace_of(page_id)
        if workspace_id is None:
            return None
        members = await access.members(workspace_id)
        return {str(m.user_id) for m in members if allows(m.role, "read")}

    comment_projector = CommentProjector(comments, page_readers)

    def on_change(doc_id: str, doc: Doc[Any], principal: object | None, update: bytes) -> None:
        commented = parse_comments_doc_id(doc_id)
        if commented is not None:
            comment_projector.notify(commented, doc)
            return
        writer = writer_of(principal)
        row_templates.changed(doc_id)
        workspace_id = parse_root_doc_id(doc_id)
        if workspace_id is not None:
            projector.notify(workspace_id, doc)
            indexer.notify_root(workspace_id, doc)
            link_projector.notify_root(workspace_id, doc)
            key = cover_ref_key(workspace_id)
            cover_keys[key] = workspace_id
            covers.notify(key, doc, writer, update)
            return
        try:
            page_id = UUID(doc_id)
        except ValueError:
            return
        references.notify(page_id, doc, writer, update)
        indexer.notify_page(page_id, doc)
        link_projector.notify_page(page_id, doc)

    def author_of(principal: object | None) -> UUID | None:
        writer = writer_of(principal)
        return None if writer == NOBODY else writer

    hub = SyncHub(
        store,
        authorizer,
        on_change,
        authorizer.check,
        author_of=author_of,
        item_map=PAGES,
        roots=ROOT_TYPES,
        # Nothing of a comments document waits for a change that is still to come: it would
        # take effect without a check (ADR 0031).
        prepare=lambda doc_id, doc: whole(doc) if parse_comments_doc_id(doc_id) else doc,
    )
    authorizer.hub = hub

    async def on_projected(workspace_id: UUID) -> None:
        try:
            # Only the members of this workspace may gain a page from its tree (#542).
            members = await access.members(workspace_id)
            await hub.retry_pending({member.user_id for member in members})
        finally:
            # New pages (created offline, imported, restored) get their content indexed.
            indexer.start_catch_up(workspace_id)
            # And their links read (#98).
            link_projector.start_catch_up(workspace_id)

    projector.on_projected = on_projected
    automations = AutomationService(
        engine,
        full_registry(),
        AutomationRights(access, documents, identity),
        notifier=notifications,
        writer=HubWriter(hub),
        box=secrets_box(settings),
        pages=PageOrigins(documents, store),
        limits=Limits(
            max_depth=settings.automation_max_depth,
            per_minute=settings.automation_per_minute,
            per_day=settings.automation_per_day,
            max_seconds=settings.automation_max_seconds,
        ),
    )
    tokens = TokenService(engine)
    services = Services(
        engine=engine,
        store=store,
        identity=identity,
        access=access,
        workspaces=WorkspaceService(engine),
        documents=documents,
        projector=projector,
        hub=hub,
        authorizer=authorizer,
        blocks=registry,
        extensions=ExtensionService(
            engine,
            settings.modules_dir,
            max_mb=settings.modules_max_mb,
            trusted=settings.modules_trusted_keys,
        ),
        files=files,
        references=references,
        covers=covers,
        settings=settings,
        imports=ImportJobs(engine),
        search=search,
        indexer=indexer,
        links=links,
        link_projector=link_projector,
        semantic=SemanticIndex(engine),
        comments=comments,
        comment_projector=comment_projector,
        notifications=notifications,
        ai=AiService(engine, secrets_box(settings)),
        automations=automations,
        tokens=tokens,
        oauth=OAuthService(engine, tokens),
        instance=SettingsService(engine),
        pdf=PdfRenderer(settings.pdf_renderer_url, settings.pdf_page_url),
        print_tickets=PrintTickets(),
        sync_tickets=SyncTickets(),
        reading=ReadingConnections(),
    )
    automations.module_allowed = services.extensions.allows
    # The core actions on pages need the services themselves (#249).
    from trameo.api.ai_agent import ai_agent_action
    from trameo.api.automation_actions import PageActions, page_actions

    for action in page_actions(services):
        automations.registry.add_action(action)
    automations.registry.add_action(ai_agent_action(services, PageActions(services)))
    automations.registry.add_action(webhook_action(settings.automation_policy))
    return services


class PageOrigins:
    """Who created a page, from the sync updates that added it to its workspace (#374)."""

    def __init__(self, documents: DocumentService, store: DocStore) -> None:
        self._documents = documents
        self._store = store

    async def created_by(self, workspace_id: UUID, page_id: UUID, user_id: UUID) -> bool | None:
        claim = await self._documents.page_owner(page_id)
        if claim is not None and claim.workspace_id != workspace_id:
            return False
        page = await self._documents.get_page(page_id)
        if page is None:
            # Not in the tree yet: a page the device created, still on its way.
            return None
        return user_id in await self._store.creators(root_doc_id(workspace_id), str(page_id))


class AutomationRights:
    """Rights of the accounts automations act for (ADR 0038), from the workspace roles."""

    def __init__(
        self, access: AccessService, documents: DocumentService, identity: IdentityService
    ) -> None:
        self._access = access
        self._documents = documents
        self._identity = identity

    async def _role(self, user_id: UUID, workspace_id: UUID) -> Role | None:
        """A disabled account keeps its roles, but nothing acts for it."""
        user = await self._identity.get_user(user_id)
        if user is None or user.disabled:
            return None
        return await self._access.workspace_role(user_id, workspace_id)

    async def manages(self, user_id: UUID, workspace_id: UUID) -> bool:
        return allows(await self._role(user_id, workspace_id), "manage")

    async def can(
        self, user_id: UUID, page_id: UUID, action: str, workspace_id: UUID | None = None
    ) -> bool:
        page = await self._documents.get_page(page_id)
        if page is None or action not in ("read", "write"):
            return False
        if workspace_id is not None and page.workspace_id != workspace_id:
            return False
        role = await self._role(user_id, page.workspace_id)
        return allows(role, "write" if action == "write" else "read")

    async def workspace_of(self, page_id: UUID) -> UUID | None:
        page = await self._documents.get_page(page_id)
        return page.workspace_id if page is not None else None

    async def allows(self, user_id: UUID, workspace_id: UUID, action: str) -> bool:
        role = await self._role(user_id, workspace_id)
        return action in ("read", "comment", "write", "manage") and allows(
            role, cast(RoleAction, action)
        )

    async def members(self, workspace_id: UUID) -> list[UUID]:
        return [m.user_id for m in await self._access.members(workspace_id)]

    async def managers(self, workspace_id: UUID) -> list[UUID]:
        return [
            m.user_id for m in await self._access.members(workspace_id) if allows(m.role, "manage")
        ]


class HubWriter:
    """An automation's page changes go through the sync hub: stored with their author and
    automation, sent to the connected devices, projected."""

    def __init__(self, hub: SyncHub) -> None:
        self._hub = hub

    async def write(
        self, doc_id: str, update: bytes, acting: Acting, item: UUID | None = None
    ) -> None:
        try:
            await self._hub.apply_server_update(doc_id, update, acting, item=item)
        except DocumentRemoved as exc:
            raise StepError("The page was moved to another workspace.") from exc


def secrets_box(settings: Settings) -> KeyBox | None:
    """The master key of the stored secrets; None (AI unavailable) without one."""
    return KeyBox.from_settings(settings.master_key, settings.master_key_previous)


async def create_workspace(
    services: Services, name: str, owner: UserInfo, *, personal: bool
) -> WorkspaceInfo:
    """Creates a workspace owned by `owner`. A personal workspace gets a welcome page; a
    shared workspace starts empty."""
    workspace = await services.workspaces.create(
        name, personal_owner_id=owner.id if personal else None
    )
    await services.access.grant(workspace.id, owner.id, "owner")
    if personal:
        page_id, tree_update, page_update = initial_workspace()
        await services.store.append(str(page_id), page_update)
        await services.store.append(workspace.root_doc_id, tree_update)
        tree: Doc[Any] = Doc()
        tree.apply_update(tree_update)
        await services.documents.replace_tree(workspace.id, projected_nodes(tree), read_tags(tree))
    services.authorizer.forget(owner.id)
    return workspace


async def delete_workspace(services: Services, workspace: WorkspaceInfo, by: UserInfo) -> bool:
    """Deletes a shared workspace (#42): its members lose access at once, and their open
    connections close. An administrator may restore it until it is erased."""
    if not await services.workspaces.mark_deleted(workspace.id, by.id):
        return False
    for user_id in await services.access.suspend(workspace.id):
        services.revoke_user(user_id)
    return True


async def restore_workspace(
    services: Services, workspace_id: UUID, admin: UserInfo
) -> WorkspaceInfo | None:
    """Gives a deleted workspace back to its members whose account still exists. If none
    of them is an owner any more, the administrator who restores it becomes one."""
    workspace = await services.workspaces.restore(workspace_id)
    if workspace is None:
        return None
    suspended = await services.access.suspended_members(workspace_id)
    existing = await services.identity.users_by_ids([m.user_id for m in suspended])
    members = await services.access.resume(workspace_id, existing.keys())
    if not any(m.role == "owner" for m in members):
        await services.access.grant(workspace_id, admin.id, "owner")
        members.append(Membership(workspace_id, admin.id, "owner"))
    for member in members:
        services.revoke_user(member.user_id)
    return workspace


# Writer of a server update made for nobody in particular: may read no file.
NOBODY = UUID(int=0)


def writer_of(principal: object | None) -> UUID | None:
    """The account behind a change, for file citations: None is the server itself."""
    if principal is None:
        return None
    if isinstance(principal, SessionUser):
        return principal.user.id
    if isinstance(principal, UUID):
        return principal
    if isinstance(principal, Acting):
        return principal.user_id
    return NOBODY


async def can_read_file(services: Services, user: UserInfo, attachment: AttachmentInfo) -> bool:
    return await readable_file(services.access, services.files, user.id, attachment)


def personal_name(user: UserInfo) -> str:
    return tr("{name}'s workspace", name=user.name)[:200]


async def adopt_or_create_personal(services: Services, admin: UserInfo) -> None:
    """First account: it becomes the owner of the existing workspaces, which had no members
    (data created before accounts). The oldest becomes its personal workspace; if there is
    none, one is created."""
    adopted = await services.access.workspaces_with_members()
    orphans = [w for w in await services.workspaces.list_all() if w.id not in adopted]
    for workspace in orphans:
        await services.access.grant(workspace.id, admin.id, "owner")
    if orphans:
        await services.workspaces.make_personal(orphans[0].id, admin.id)
        logger.info("%d existing workspace(s) handed to the first account", len(orphans))
    else:
        await create_workspace(services, personal_name(admin), admin, personal=True)
    services.authorizer.forget(admin.id)


async def prepare_instance(services: Services) -> None:
    """At startup: projects the trees again and, if the instance has no account, issues a
    setup code to copy from the log to create the first one.

    Page content that no tree holds any more and no workspace owns gets reserved for
    nobody, so that no workspace can claim its id later."""
    for workspace in await services.workspaces.list_all(include_deleted=True):
        try:
            loaded = await services.store.load(workspace.root_doc_id)
            await services.documents.replace_tree(
                workspace.id, projected_nodes(loaded.doc), read_tags(loaded.doc)
            )
        except Exception:
            # The other workspaces do not wait for this one to be repaired.
            logger.exception("workspace %s: its tree cannot be projected", workspace.id)
    orphans = []
    for doc_id in await services.store.stored_doc_ids():
        try:
            page_id = UUID(doc_id)
        except ValueError:
            continue
        if str(page_id) == doc_id:
            orphans.append(page_id)
    reserved = await services.documents.claim_orphans(orphans)
    if reserved:
        logger.info("%d page id(s) without a workspace reserved", reserved)
    instance = await services.instance.get()
    if instance.oauth_policy != "off" and not services.settings.public_url:
        logger.warning(
            "OAuth is turned on but TRAMEO_PUBLIC_URL is not set: OAuth connectors cannot "
            "connect until it is configured (#686)."
        )
    code = await services.identity.issue_setup_code()
    if code is not None:
        announce_setup_code(code)


def announce_setup_code(code: str) -> None:
    logger.warning(
        "No account on this instance. Open Trameo in the browser and enter "
        "this setup code to create the administrator account: %s",
        code,
    )


__all__ = [
    "DocumentAuthorizer",
    "Services",
    "adopt_or_create_personal",
    "build_services",
    "can_read_file",
    "create_workspace",
    "delete_workspace",
    "page_file_ids",
    "personal_name",
    "prepare_instance",
    "readable_file",
    "restore_workspace",
    "secrets_box",
    "synced_loader",
    "writer_of",
]
