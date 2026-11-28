"""Contrôle d'accès centralisé : `can(principal, action, ressource)`.

PROVISOIRE : tant que les comptes (module identity) n'existent pas, tout est autorisé.
Le point de contrôle est déjà branché sur la synchro, il ne restera qu'à le remplir avec
la résolution des ACL décrite dans docs/architecture.md, section 4.3.
"""

from typing import Literal

Action = Literal["read", "write"]


async def can_access_document(principal: object, doc_id: str, action: Action) -> bool:
    del principal, doc_id, action
    return True
