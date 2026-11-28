# ADR 0004 — Licence BSD 3-Clause

- **Statut** : accepté (remplace l'AGPL prévue dans la feuille de route)
- **Date** : 2026-11-28

## Contexte

Trameo doit rester un logiciel libre, mais il doit aussi être possible de reprendre le projet pour une version fermée, contributions extérieures comprises. La paternité du projet doit être citée, sans que le nom de l'auteur puisse servir à promouvoir un dérivé.

L'AGPL, prévue au départ, ne le permet pas. Chaque contributeur reste propriétaire de son code et le concède sous AGPL. Sans accord de chacun, on ne peut donc pas fermer le projet, même en étant son auteur principal.

## Décision

Trameo est publié sous la licence **BSD 3-Clause** (fichier `LICENSE`, identifiant SPDX `BSD-3-Clause`). Les contributions sont reçues sous la même licence.

| Exigence                                   | Ce que prévoit la licence                                                                                                                 |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- |
| Rester libre                               | Licence approuvée par l'OSI et reconnue libre par la FSF                                                                                  |
| Pouvoir fermer le projet                   | Autorisé à tous, contributions comprises, sans accord de contribution (CLA)                                                               |
| Citer l'origine                            | Clauses 1 et 2 : garder la mention de copyright dans le code source, et la reproduire dans la documentation de toute distribution binaire |
| Interdire l'usage du nom pour la promotion | Clause 3 : pas d'utilisation du nom de l'auteur ni des contributeurs pour promouvoir un dérivé sans autorisation écrite                   |

## Conséquences

- **N'importe qui** peut faire un dérivé fermé, y compris commercial.
- **L'attribution ne s'impose qu'en cas de redistribution** (code ou binaires). Un service en ligne bâti sur un dérivé fermé, mais jamais distribué, n'a pas à citer Trameo. C'est le cas de toutes les licences permissives ; seule l'AGPL couvre l'usage en réseau.
- La licence ne dit rien des **brevets**, contrairement à Apache 2.0. Le risque est jugé faible pour ce projet.
- Elle ne protège pas le **nom « Trameo »** en tant que marque : la clause 3 vise le nom de l'auteur et des contributeurs. Si le nom du produit doit être protégé, il faudra déposer une marque.
- Toutes les dépendances prévues ont une licence compatible : MIT, BSD, Apache 2.0, et LGPL pour psycopg, utilisé comme bibliothèque.
- Les contributions extérieures sont acceptées sans CLA. Un DCO (`Signed-off-by`) pourra être demandé pour attester leur origine.

## Alternatives écartées

- **AGPL** : interdit de fermer le code des contributeurs.
- **AGPL + CLA** : seul l'auteur peut fermer, mais un accord est à faire signer à chaque contributeur, ce qui freine les contributions.
- **Apache 2.0** : attribution renforcée (fichier `NOTICE`, signalement des fichiers modifiés) et licence sur les brevets, mais plus lourde. Elle n'interdit pas d'utiliser le nom de l'auteur, seulement les marques.
- **MIT** : n'interdit pas d'utiliser le nom de l'auteur pour promouvoir un dérivé.
