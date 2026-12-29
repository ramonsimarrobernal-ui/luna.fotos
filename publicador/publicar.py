#!/usr/bin/env python3
"""Publicador de Luna Studio en GitHub Actions (funciona con el PC apagado).

Lee las fichas aprobadas de cola/*.json y publica en Instagram (@lunasimarro) las que ya han llegado a su hora.
- Solo publica fichas con aprobación expresa de Ramón (campo aprobacion) y con el texto y la foto sin cambios.
- Si la hora pasó hace más de 6 h, no publica: mueve la ficha a errores/.
- Tras publicar, mueve la ficha a publicadas/ con el enlace.
El token vive en el secreto META_TOKEN del repositorio, nunca en archivos.

Uso: python publicador/publicar.py ciclo | prueba-lectura
"""
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
COLA, PUBLICADAS, ERRORES = RAIZ / "cola", RAIZ / "publicadas", RAIZ / "errores"
COLA_REELS = RAIZ / "cola-reels"  # reels: cola aparte, se procesa con el modo "reels"
AVISOS = RAIZ / "AVISOS.md"
SEGUIDORES = RAIZ / "seguidores.csv"
GRAPH = os.environ.get("META_GRAPH", "https://graph.facebook.com")
IG_ID = os.environ.get("IG_USER_ID", "17841475001775157")
TOKEN = os.environ.get("META_TOKEN", "")
MADRID = dt.timezone(dt.timedelta(hours=1))  # diciembre-marzo; las fichas llevan su zona explícita


def ahora():
    return dt.datetime.now(MADRID)


def limpiar(t):
    return t.replace(TOKEN, "***") if TOKEN else t


def aviso(texto):
    with AVISOS.open("a", encoding="utf-8") as f:
        f.write(f"- {ahora():%Y-%m-%d %H:%M} · {texto}\n")
    print(texto)


def api(metodo, ruta, params=None):
    params = dict(params or {}, access_token=TOKEN)
    url = f"{GRAPH}/{ruta.lstrip('/')}"
    datos = None
    if metodo == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        datos = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=datos, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {limpiar(e.read().decode(errors='replace'))}") from None


def texto_final(ficha):
    tags = " ".join("#" + h.lstrip("#") for h in ficha.get("hashtags", []))
    return (ficha.get("texto", "").rstrip() + ("\n\n" + tags if tags else "")).strip()


def comprobar(ficha):
    ap = ficha.get("aprobacion") or {}
    if ap.get("por") != "Ramón" or not ap.get("referencia"):
        raise RuntimeError("sin aprobación expresa de Ramón")
    if hashlib.sha256(texto_final(ficha).encode()).hexdigest() != ap.get("texto_sha256"):
        raise RuntimeError("el texto ha cambiado después de la aprobación")
    foto = RAIZ / ficha["pieza"]["archivo_repo"]
    if hashlib.sha256(foto.read_bytes()).hexdigest() != ap.get("sha256"):
        raise RuntimeError("la foto ha cambiado después de la aprobación")
    if ficha.get("etiqueta_ia") is not True:
        raise RuntimeError("falta la etiqueta de IA")
    if ficha["pieza"].get("tipo") not in ("imagen", "reel") or not ficha["pieza"].get("urls"):
        raise RuntimeError("tipo de pieza no admitido (imagen o reel, con urls)")


def esperar(contenedor, intentos=30, pausa=5):
    for _ in range(intentos):
        estado = api("GET", contenedor, {"fields": "status_code"}).get("status_code")
        if estado == "FINISHED":
            return
        if estado in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram no pudo procesar la pieza ({estado})")
        time.sleep(pausa)
    raise RuntimeError("Instagram tardó demasiado en procesar la foto")


def publicar(ficha):
    if ficha["pieza"]["tipo"] == "reel":
        fallos = []
        for url in ficha["pieza"]["urls"]:  # se prueba cada dirección del vídeo hasta que Instagram lo procese
            p = {"media_type": "REELS", "video_url": url, "caption": texto_final(ficha),
                 "share_to_feed": "true", "is_ai_generated": "true"}
            if ficha["pieza"].get("portada_ms") is not None:
                p["thumb_offset"] = str(int(ficha["pieza"]["portada_ms"]))
            try:
                cont = api("POST", f"{IG_ID}/media", p)["id"]
                esperar(cont, intentos=60, pausa=10)
                break
            except Exception as exc:  # noqa: BLE001
                fallos.append(f"{url}: {limpiar(str(exc))}")
                print("No funcionó", fallos[-1])
        else:
            raise RuntimeError(" | ".join(fallos))
        media_id = api("POST", f"{IG_ID}/media_publish", {"creation_id": cont})["id"]
        enlace = api("GET", media_id, {"fields": "permalink"}).get("permalink", "")
        return {"media_id": media_id, "enlace": enlace, "publicado_en": ahora().isoformat(timespec="seconds"), "por": "GitHub Actions"}
    p = {"image_url": ficha["pieza"]["urls"][0], "caption": texto_final(ficha), "is_ai_generated": "true"}
    if ficha["pieza"].get("alt"):
        p["alt_text"] = ficha["pieza"]["alt"]
    if ficha.get("colaboracion_pagada"):
        p["is_paid_partnership"] = "true"
    cont = api("POST", f"{IG_ID}/media", p)["id"]
    esperar(cont)
    media_id = api("POST", f"{IG_ID}/media_publish", {"creation_id": cont})["id"]
    enlace = api("GET", media_id, {"fields": "permalink"}).get("permalink", "")
    return {"media_id": media_id, "enlace": enlace, "publicado_en": ahora().isoformat(timespec="seconds"), "por": "GitHub Actions"}


def mover(ruta, carpeta, ficha):
    carpeta.mkdir(exist_ok=True)
    (carpeta / ruta.name).write_text(json.dumps(ficha, ensure_ascii=False, indent=2), encoding="utf-8")
    ruta.unlink()


def anotar_seguidores(motivo):
    """Apunta en seguidores.csv cuántos seguidores tiene la cuenta en este momento."""
    try:
        perfil = api("GET", IG_ID, {"fields": "followers_count,media_count"})
    except Exception as exc:  # noqa: BLE001  (si falla, la publicación sigue valiendo)
        print(f"No se pudieron leer los seguidores: {limpiar(str(exc))}")
        return None
    nuevo = not SEGUIDORES.exists()
    with SEGUIDORES.open("a", encoding="utf-8") as f:
        if nuevo:
            f.write("fecha_hora_madrid,motivo,seguidores,publicaciones\n")
        f.write(f"{ahora().astimezone(MADRID).strftime('%Y-%m-%d %H:%M')},{motivo},{perfil.get('followers_count')},{perfil.get('media_count')}\n")
    return perfil.get("followers_count")


def ciclo(cola=COLA):
    if (RAIZ / "PAUSA").exists():
        print("En pausa (existe el archivo PAUSA).")
        return
    t = ahora()
    for ruta in sorted(cola.glob("*.json")):
        ficha = json.loads(ruta.read_text(encoding="utf-8"))
        cuando = dt.datetime.fromisoformat(ficha["publicar_en"])
        if cuando > t:
            continue
        if t - cuando > dt.timedelta(hours=6):
            aviso(f"{ficha['id']}: su hora pasó hace más de 6 h; no se publica (movida a errores/).")
            mover(ruta, ERRORES, ficha)
            continue
        try:
            comprobar(ficha)
            ficha["resultado"] = {"instagram": publicar(ficha)}
            seg = anotar_seguidores(ficha["id"])
            if seg is not None:
                ficha["resultado"]["seguidores"] = seg
            mover(ruta, PUBLICADAS, ficha)
            aviso(f"{ficha['id']} publicado en instagram: {ficha['resultado']['instagram']['enlace']}"
                  + (f" · seguidores: {seg}" if seg is not None else ""))
        except Exception as exc:  # noqa: BLE001
            ficha["error"] = limpiar(str(exc))
            mover(ruta, ERRORES, ficha)
            aviso(f"{ficha['id']}: ERROR al publicar · {limpiar(str(exc))}")


def prueba_lectura():
    perfil = api("GET", IG_ID, {"fields": "username,followers_count,media_count"})
    anotar_seguidores("lectura")
    medios = api("GET", f"{IG_ID}/media", {"fields": "timestamp,media_type,like_count,comments_count,permalink", "limit": "40"})
    for m in medios.get("data", []):
        print(f"{m.get('timestamp')} {m.get('media_type')} likes={m.get('like_count')} coment={m.get('comments_count')} {m.get('permalink')}")
    print(f"@{perfil.get('username')} · seguidores {perfil.get('followers_count')} · publicaciones {perfil.get('media_count')}")


if __name__ == "__main__":
    if not TOKEN:
        if not any(COLA.glob("*.json")) and not any(COLA_REELS.glob("*.json")):
            print("Sin token y sin fichas en cola: nada que hacer.")
            sys.exit(0)
        sys.exit("Falta el secreto META_TOKEN en el repositorio.")
    {"ciclo": ciclo, "reels": lambda: ciclo(COLA_REELS), "prueba-lectura": prueba_lectura}[sys.argv[1] if len(sys.argv) > 1 else "ciclo"]()
