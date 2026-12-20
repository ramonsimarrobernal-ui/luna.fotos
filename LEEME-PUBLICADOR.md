# Publicador de Luna (@lunasimarro)

- `fotos/`: fotos aprobadas por Ramón, tal cual se publican.
- `cola/`: fichas aprobadas esperando su hora. GitHub las revisa cada 15 minutos (puede retrasarse unos minutos).
- `publicadas/`: fichas ya publicadas, con su enlace.
- `errores/`: fichas que no se pudieron publicar. Claude avisa a Ramón.
- `AVISOS.md`: registro de lo que ha hecho el publicador.
- `PAUSA`: si existe este archivo, no se publica nada.

Nada entra en `cola/` sin la aprobación expresa de Ramón para esa foto. El token de Instagram es el secreto `META_TOKEN` del repositorio.
