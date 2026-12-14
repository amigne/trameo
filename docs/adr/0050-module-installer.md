# ADR 0050 — Installing extension modules from the interface

- **Status**: accepted
- **Date**: 2026-12-13
- Implements [amigne/trameo#108](https://github.com/amigne/trameo/issues/108). Builds on [ADR 0048](0048-module-api.md) (module API, manifest) and [ADR 0049](0049-block-migrations.md) (block migrations). Isolation comes later: [amigne/trameo#244](https://github.com/amigne/trameo/issues/244).

## Context

Trameo ships as one Docker image for everyone. Until now a module was compiled into it: adding one meant rebuilding the images. An administrator must be able to install, update and remove modules from the interface, the module running exactly like a native one: in the browser (blocks, offline included) and on the server (conversions, automations, in the server and the worker).

## Decision

1. **A package is a zip** with the manifest at its root, the client files and wheels for the image's Python. It is checked before anything is stored or run (`trameo.plugins.package`): safe paths, no links, limits on the number of files and on the unpacked size, manifest and API range, wheel tags and entry points, client imports, signature. The files of the wheels pass the same path, link and limit checks (#363), at install and again when they are unpacked at start. Built with `trameo module pack`, signed with `trameo module sign`.
2. **Only instance administrators** install, update, configure and remove modules, after a warning that states the full access a module gets, its identity, checksum, signature status, declared permissions and imports of the core, confirmed by typing its id. The same review shows on update, with the permissions it adds.
3. **The packages live on a volume** (`/data/modules`), outside the image. `state.json` lists the modules to load with their checksum. At every start, the server and the worker verify each package, unpack its wheels into a folder of their own and add it to `sys.path`; the entry points of ADR 0005 and ADR 0044 then find the module. No `pip install`, no network. A package whose checksum changed is not loaded and the administration says so.
4. **A change restarts the processes.** Python cannot unload code: after each change, `state.json` changes, both processes notice it and stop, and Docker starts them again. Connections are restored by the clients.
5. **Devices load client code served by Trameo**, under `/api/v1/modules/files/<id>/<checksum>/…`: same origin, so the strict CSP (`script-src 'self'`) holds, in the browser and through the native applications' relay. The bundles leave React and the module API external; since an import map would need an inline script, the server rewrites those static imports into reads of `globalThis.__trameoShared`, which the application sets before loading modules. Other bare imports are refused at install. The list of modules is kept for a start without network, and the native relay keeps the files (their address never changes). The list needs no sign-in (the sign-in screen loads it), but a module limited to some workspaces is listed only to their members, with only those of its workspaces they belong to (#362); the application loads the list again after a sign-in.
6. **Scope**: a module is enabled for the instance or for chosen workspaces. Outside them its entries ("/" menu, toolbar) are hidden and its automation steps refused; its blocks keep rendering everywhere, since content moves between workspaces.
7. **Removal and disabling** keep the blocks (shown as unsupported, ADR 0005) and suspend the automations that use the module (`suspended_reason = "module"`). An update migrates blocks (ADR 0049).
8. **Audit log** (`extension_events`): install, update, enable, disable, scope and removal, with who, when, version and checksum.
9. **Safe mode** (`TRAMEO_MODULES_SAFE_MODE`) starts without any extension module, to recover from one that breaks the start.
10. **Trust**: a package may carry an Ed25519 signature of its content digest. Keys listed in `TRAMEO_MODULES_TRUSTED_KEYS` are trusted; another valid signature or none gets a stronger warning; an invalid one is refused. Declared permissions are shown and recorded, not enforced, until #244 runs modules isolated.

## Consequences

- The example module `progress` leaves the image: it is the reference package, installed like any other; tests still load it.
- Module packages are not in the backups: after a restore on a new server, modules are installed again (their rows say what was there).
- A module scoped to some workspaces is still loaded on every device: hiding its entries is not a security boundary.
