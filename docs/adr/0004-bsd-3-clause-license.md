# ADR 0004 — BSD 3-Clause license

- **Status**: accepted (replaces the AGPL planned in the roadmap)
- **Date**: 2026-11-28

## Context

Trameo must remain free software, but it must also be possible to take the project over for a closed version, outside contributions included. The authorship of the project must be credited, without the author's name being usable to promote a derivative.

The AGPL, planned at first, does not allow this. Each contributor keeps ownership of their code and licenses it under the AGPL. Without everyone's agreement, the project therefore cannot be closed, even by its main author.

## Decision

Trameo is published under the **BSD 3-Clause** license (`LICENSE` file, SPDX identifier `BSD-3-Clause`). Contributions are accepted under the same license.

| Requirement                          | What the license provides                                                                                                       |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| Remain free                          | License approved by the OSI and recognized as free by the FSF                                                                   |
| Be able to close the project         | Allowed for everyone, contributions included, without a contributor license agreement (CLA)                                     |
| Credit the origin                    | Clauses 1 and 2: keep the copyright notice in the source code, and reproduce it in the documentation of any binary distribution |
| Forbid use of the name for promotion | Clause 3: no use of the name of the author or contributors to promote a derivative without written permission                   |

## Consequences

- **Anyone** can make a closed derivative, including a commercial one.
- **Attribution is only required on redistribution** (code or binaries). An online service built on a closed derivative, but never distributed, does not have to credit Trameo. This is true of all permissive licenses; only the AGPL covers network use.
- The license says nothing about **patents**, unlike Apache 2.0. The risk is judged low for this project.
- It does not protect the **name "Trameo"** as a trademark: clause 3 covers the name of the author and contributors. If the product name must be protected, a trademark will have to be registered.
- All planned dependencies have a compatible license: MIT, BSD, Apache 2.0, and LGPL for psycopg, used as a library.
- Outside contributions are accepted without a CLA. A DCO (`Signed-off-by`) may be required to attest their origin.

## Rejected options

- **AGPL**: forbids closing the contributors' code.
- **AGPL + CLA**: only the author can close it, but every contributor must sign an agreement, which holds back contributions.
- **Apache 2.0**: stronger attribution (`NOTICE` file, notice of modified files) and a patent license, but heavier. It does not forbid using the author's name, only trademarks.
- **MIT**: does not forbid using the author's name to promote a derivative.
