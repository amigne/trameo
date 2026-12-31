"""Public versioned API, served under `/api/v1`."""

from fastapi import APIRouter, Depends

from trameo.api.v1 import (
    activity,
    ai,
    ai_tools,
    ai_translation,
    auth,
    automations,
    backups,
    buttons,
    cleanup,
    comments,
    covers,
    databases,
    deleted_workspaces,
    exports,
    extensions,
    files,
    guidelines,
    history,
    hooks,
    imports,
    instance_settings,
    invitations,
    me,
    meta,
    notifications,
    oauth,
    page_writes,
    pages,
    reading_list,
    search,
    sessions,
    tasks,
    tokens,
    transfers,
    users,
    watches,
    workspaces,
)
from trameo.api.values import check_values

router = APIRouter(dependencies=[Depends(check_values)])
router.include_router(meta.router)
router.include_router(auth.router)
router.include_router(me.router)
router.include_router(sessions.router)
router.include_router(tokens.router)
router.include_router(instance_settings.router)
router.include_router(invitations.router)
router.include_router(users.router)
router.include_router(workspaces.router)
router.include_router(deleted_workspaces.router)
router.include_router(pages.router)
router.include_router(cleanup.router)
router.include_router(tasks.router)
router.include_router(page_writes.router)
router.include_router(guidelines.router)
router.include_router(oauth.router)
router.include_router(reading_list.router)
router.include_router(transfers.router)
router.include_router(history.router)
router.include_router(activity.router)
router.include_router(comments.router)
router.include_router(notifications.router)
router.include_router(databases.router)
router.include_router(files.router)
router.include_router(covers.router)
router.include_router(imports.router)
router.include_router(exports.router)
router.include_router(backups.router)
router.include_router(extensions.admin_router)
router.include_router(extensions.router)
router.include_router(search.router)
router.include_router(ai.router)
router.include_router(ai_tools.router)
router.include_router(ai_translation.router)
router.include_router(automations.router)
router.include_router(hooks.router)
router.include_router(buttons.router)
router.include_router(watches.router)
