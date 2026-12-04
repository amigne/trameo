"""Assemblage des services au démarrage (racine de composition).

Les modules métier ne se connaissent pas entre eux : c'est ici qu'on les relie. Les
opérations qui en touchent plusieurs (créer un espace avec son propriétaire et sa page
d'accueil, accepter une invitation…) vivent donc ici aussi.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from pycrdt import Doc, XmlFragment
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access import AccessService, Role, allows
from trameo.blocks import BlockRegistry, collect_file_ids, fragment_to_json, installed_modules
from trameo.core.config import Settings
from trameo.documents import (
    CONTENT,
    DocumentService,
    TreeProjector,
    initial_workspace,
    page_in_tree,
    read_tags,
    read_tree,
)
from trameo.documents.covers import cover_file_ids, cover_ref_key
from trameo.documents.properties import property_file_ids
from trameo.documents.search_text import body_text, root_props, row_props
from trameo.files import AttachmentInfo, FileService, LocalStorage, ReferenceProjector
from trameo.identity import IdentityService, SessionUser, UserInfo
from trameo.search import DocumentTexts, SearchIndexer, SearchService
from trameo.sync import Decision, DocStore, SyncHub
from trameo.sync.hub import Action
from trameo.transfer import ImportJobs
from trameo.workspaces import WorkspaceInfo, WorkspaceService, parse_root_doc_id, root_doc_id

logger = logging.getLogger(__name__)

# Durée pendant laquelle un rôle lu en base sert sans être relu. La synchro vérifie le
# droit d'écriture à chaque mise à jour : sans cache, chaque frappe ferait une requête.
# Un changement de droits fait sur ce processus vide le cache et ferme les connexions
# concernées ; ce délai ne joue que pour les autres processus.
ROLE_TTL = 30.0
MAX_CACHED_PAGES = 50_000


@dataclass(slots=True)
class DocumentAuthorizer:
    """Décide qui peut lire ou écrire un document de synchro.

    - Document racine d'un espace (`space-<id>`) : rôle de l'utilisateur sur l'espace.
    - Document de page (`<uuid>`) : rôle sur l'espace qui contient la page, trouvé dans la
      projection de l'arbre, ou dans l'arbre en mémoire si la page vient d'être créée
      (la projection suit avec un léger retard).
    - Une page qu'aucun arbre accessible ne contient encore reste « en attente » : le
      client l'a peut-être créée hors ligne et l'arbre qui la contient arrive.
    - A page id is owned forever by the first workspace that held it (`PageOwner`): once
      the page is deleted for good, only that workspace's members may still open it, and
      an id reserved for nobody is refused.
    - Tout autre document est refusé.
    """

    access: AccessService
    documents: DocumentService
    projector: TreeProjector
    hub: SyncHub | None = None
    _roles: dict[tuple[UUID, UUID], tuple[float, Role | None]] = field(default_factory=dict)
    _pages: dict[UUID, UUID] = field(default_factory=dict)

    async def role(self, user_id: UUID, workspace_id: UUID) -> Role | None:
        key = (user_id, workspace_id)
        cached = self._roles.get(key)
        now = time.monotonic()
        if cached is not None and cached[0] > now:
            return cached[1]
        role = await self.access.workspace_role(user_id, workspace_id)
        self._roles[key] = (now + ROLE_TTL, role)
        return role

    def forget(self, user_id: UUID | None = None) -> None:
        if user_id is None:
            self._roles.clear()
        else:
            for key in [k for k in self._roles if k[0] == user_id]:
                del self._roles[key]

    def _remember(self, page_id: UUID, workspace_id: UUID) -> UUID:
        if len(self._pages) >= MAX_CACHED_PAGES:
            self._pages.clear()
        # Une page ne change jamais d'espace : la correspondance se garde.
        self._pages[page_id] = workspace_id
        return workspace_id

    async def _page_workspace(self, user: UserInfo, page_id: UUID) -> UUID | Literal[False] | None:
        """The workspace of a page, None while unknown (pending), False if nobody owns it."""
        known = self._pages.get(page_id)
        if known is not None:
            return known
        page = await self.documents.get_page(page_id)
        if page is not None:
            return self._remember(page_id, page.workspace_id)
        claim = await self.documents.page_owner(page_id)
        if claim is not None:
            if claim.workspace_id is None:
                return False
            return self._remember(page_id, claim.workspace_id)
        memberships = await self.access.memberships_of(user.id)
        if self.hub is not None:
            for membership in memberships:
                root = self.hub.loaded_doc(root_doc_id(membership.workspace_id))
                if root is not None and page_in_tree(root, page_id):
                    return membership.workspace_id
        # L'arbre n'est plus en mémoire mais sa projection n'est peut-être pas encore écrite.
        if any(self.projector.pending(m.workspace_id) for m in memberships):
            await self.projector.flush()
            page = await self.documents.get_page(page_id)
            if page is not None:
                return page.workspace_id
        return None

    async def __call__(self, principal: object, doc_id: str, action: Action) -> Decision:
        if not isinstance(principal, SessionUser):
            return "deny"
        user = principal.user
        workspace_id = parse_root_doc_id(doc_id)
        if workspace_id is None:
            try:
                page_id = UUID(doc_id)
            except ValueError:
                return "deny"
            if str(page_id) != doc_id:
                return "deny"
            found = await self._page_workspace(user, page_id)
            if found is False:
                return "deny"
            if found is None:
                return "pending"
            workspace_id = found
        role = await self.role(user.id, workspace_id)
        return "allow" if allows(role, action) else "deny"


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
    # Exécution des imports (ADR 0010), créée une fois les services réunis.
    importer: Any = None

    def revoke_user(self, user_id: UUID) -> None:
        """Ses droits ont changé : on oublie le cache et on ferme ses connexions de synchro."""
        self.authorizer.forget(user_id)
        self.hub.revoke(lambda p: isinstance(p, SessionUser) and p.user.id == user_id)

    def revoke_session(self, session: bytes) -> None:
        self.hub.revoke(lambda p: isinstance(p, SessionUser) and p.session == session)


def page_file_ids(doc: Doc[Any]) -> set[UUID]:
    """Fichiers joints cités par le contenu d'une page, ou par les valeurs des propriétés
    fichiers des lignes d'une base de données (#24)."""
    found = collect_file_ids(fragment_to_json(doc.get(CONTENT, type=XmlFragment)))
    return found | property_file_ids(doc)


def build_services(engine: AsyncEngine, settings: Settings) -> Services:
    store = DocStore(engine)
    documents = DocumentService(engine)
    projector = TreeProjector(documents)
    access = AccessService(engine)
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

    async def people(workspace_id: UUID) -> dict[str, str]:
        members = await access.members(workspace_id)
        users = await identity.users_by_ids([m.user_id for m in members])
        return {str(uid): (user.name or "").strip() or "Membre" for uid, user in users.items()}

    async def load_doc(doc_id: str) -> Doc[Any]:
        loaded = hub.loaded_doc(doc_id)
        return loaded if loaded is not None else (await store.load(doc_id)).doc

    registry = BlockRegistry(installed_modules())
    texts = DocumentTexts(
        body=lambda doc: body_text(doc, registry),
        root_props=root_props,
        row_props=row_props,
        root_doc_id=root_doc_id,
    )
    indexer = SearchIndexer(search, texts, people, workspace_of, load_doc)

    def on_change(doc_id: str, doc: Doc[Any], principal: object | None) -> None:
        writer = writer_of(principal)
        workspace_id = parse_root_doc_id(doc_id)
        if workspace_id is not None:
            projector.notify(workspace_id, doc)
            indexer.notify_root(workspace_id, doc)
            key = cover_ref_key(workspace_id)
            cover_keys[key] = workspace_id
            covers.notify(key, doc, writer)
            return
        try:
            page_id = UUID(doc_id)
        except ValueError:
            return
        references.notify(page_id, doc, writer)
        indexer.notify_page(page_id, doc)

    hub = SyncHub(store, authorizer, on_change)
    authorizer.hub = hub

    async def on_projected(workspace_id: UUID) -> None:
        await hub.retry_pending()
        # New pages (created offline, imported, restored) get their content indexed.
        indexer.start_catch_up(workspace_id)

    projector.on_projected = on_projected
    return Services(
        engine=engine,
        store=store,
        identity=identity,
        access=access,
        workspaces=WorkspaceService(engine),
        documents=documents,
        projector=projector,
        hub=hub,
        authorizer=authorizer,
        blocks=BlockRegistry(installed_modules()),
        files=files,
        references=references,
        covers=covers,
        settings=settings,
        imports=ImportJobs(engine),
        search=search,
        indexer=indexer,
    )


async def create_workspace(
    services: Services, name: str, owner: UserInfo, *, personal: bool
) -> WorkspaceInfo:
    """Crée un espace dont `owner` est propriétaire. Un espace personnel reçoit une page
    d'accueil ; un espace partagé commence vide."""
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
        await services.documents.replace_tree(workspace.id, read_tree(tree), read_tags(tree))
    services.authorizer.forget(owner.id)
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
    return NOBODY


async def readable_file(
    access: AccessService, files: FileService, user_id: UUID, attachment: AttachmentInfo
) -> bool:
    """Lisible si l'on peut lire son espace, ou un espace dont une page le cite avec une
    citation accordée (ADR 0008)."""
    readable = {
        m.workspace_id for m in await access.memberships_of(user_id) if allows(m.role, "read")
    }
    if attachment.workspace_id in readable:
        return True
    return not readable.isdisjoint(await files.referencing_workspaces(attachment.id))


async def can_read_file(services: Services, user: UserInfo, attachment: AttachmentInfo) -> bool:
    return await readable_file(services.access, services.files, user.id, attachment)


def personal_name(user: UserInfo) -> str:
    return f"Espace de {user.name}"[:200]


async def adopt_or_create_personal(services: Services, admin: UserInfo) -> None:
    """Premier compte : il devient propriétaire des espaces existants, qui n'avaient pas de
    membres (données créées avant les comptes). Le plus ancien devient son espace personnel ;
    s'il n'y en a aucun, on en crée un."""
    adopted = await services.access.workspaces_with_members()
    orphans = [w for w in await services.workspaces.list_all() if w.id not in adopted]
    for workspace in orphans:
        await services.access.grant(workspace.id, admin.id, "owner")
    if orphans:
        await services.workspaces.make_personal(orphans[0].id, admin.id)
        logger.info("%d espace(s) existant(s) confié(s) au premier compte", len(orphans))
    else:
        await create_workspace(services, personal_name(admin), admin, personal=True)
    services.authorizer.forget(admin.id)


async def prepare_instance(services: Services) -> None:
    """Au démarrage : reprojette les arbres, et si l'instance n'a aucun compte, émet un code
    de configuration à recopier depuis le journal pour créer le premier.

    Page content that no tree holds any more and no workspace owns gets reserved for
    nobody, so that no workspace can claim its id later."""
    for workspace in await services.workspaces.list_all():
        loaded = await services.store.load(workspace.root_doc_id)
        await services.documents.replace_tree(
            workspace.id, read_tree(loaded.doc), read_tags(loaded.doc)
        )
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
    code = await services.identity.issue_setup_code()
    if code is not None:
        announce_setup_code(code)


def announce_setup_code(code: str) -> None:
    logger.warning(
        "Aucun compte sur cette instance. Ouvrez Trameo dans le navigateur et saisissez "
        "ce code de configuration pour créer le compte administrateur : %s",
        code,
    )


__all__ = [
    "DocumentAuthorizer",
    "Services",
    "adopt_or_create_personal",
    "build_services",
    "can_read_file",
    "create_workspace",
    "page_file_ids",
    "personal_name",
    "prepare_instance",
    "readable_file",
    "writer_of",
]
