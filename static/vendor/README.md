# Bibliothèques tierces servies par MetaKavita

Copiées telles quelles depuis le paquet npm de la version indiquée (seule la
ligne `sourceMappingURL` de fin est retirée). Elles étaient chargées depuis un
CDN : une instance sans accès à Internet perdait le journal en direct et la page
des statistiques, et une page d'administration exécutait un script tiers sans
contrôle d'intégrité.

| Fichier | Paquet npm | Fichier d'origine | Licence |
|---|---|---|---|
| `socket.io-4.0.1.min.js` | `socket.io-client@4.0.1` | `dist/socket.io.min.js` | MIT — © 2014-2021 Guillermo Rauch |
| `chart-4.4.7.umd.min.js` | `chart.js@4.4.7` | `dist/chart.umd.js` | MIT — © 2024 Chart.js Contributors |

Le nom du fichier porte la version : une mise à jour change le nom, donc
l'adresse, et aucun navigateur ne garde l'ancienne.
