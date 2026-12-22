# -*- coding: utf-8 -*-
"""
DESCARGADOR DE DATOS DE FUTBOL
==============================
Junta en un solo archivo (datos/partidos.csv) los partidos de muchas ligas
con goles, medio tiempo, tiros, corners, faltas, tarjetas y arbitro.

Fuentes:
  1) football-data.co.uk  -> historial de ligas nacionales de Europa (gratis, sin clave)
  2) football-data.org    -> calendario: partidos de los proximos dias y recientes
                             (gratis, clave en clave_footballdata.txt)
  3) API-Football         -> Europa League, Conference, etc. SOLO con plan de pago
                             (desactivado; clave en clave_api.txt)

Como usarlo: abre una terminal en esta carpeta y escribe:
    py descargar_datos.py          (Windows)
    python3 descargar_datos.py     (Mac / Linux)

Puedes correrlo todos los dias: solo descarga lo nuevo.
No necesita instalar nada extra, solo Python.
"""

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# CONFIGURACION (puedes cambiar esto)
# ---------------------------------------------------------------------------

# Ligas de football-data.co.uk  ->  codigo: nombre
LIGAS_CSV = {
    "E0": "Premier League",
    "E1": "Championship (Inglaterra 2)",
    "SP1": "LaLiga",
    "I1": "Serie A",
    "D1": "Bundesliga",
    "F1": "Ligue 1",
    "N1": "Eredivisie",
    "P1": "Primeira Liga (Portugal)",
    "B1": "Pro League (Belgica)",
    "T1": "Super Lig (Turquia)",
    "SC0": "Premiership (Escocia)",
    "SP2": "LaLiga 2 (Espana 2)",
    "I2": "Serie B (Italia 2)",
    "D2": "2. Bundesliga (Alemania 2)",
    "F2": "Ligue 2 (Francia 2)",
    "E2": "League One (Inglaterra 3)",
    "E3": "League Two (Inglaterra 4)",
    "SC1": "Championship (Escocia 2)",
    "G1": "Super League (Grecia)",
}

# Temporadas a descargar (formato football-data: "2526" = 2025/2026)
TEMPORADAS_CSV = ["2425", "2526", "2627"]

# Competiciones de API-Football  ->  nombre: id de la liga en la API
COMPETICIONES_API = {
    "Champions League": 2,
    "Europa League": 3,
    "Conference League": 848,
}

# Usar API-Football (el plan gratis no da la temporada actual -> desactivado)
USAR_API_FOOTBALL = False

# Calendario de football-data.org (plan gratis). Codigo: nombre igual que en LIGAS_CSV
COMPETICIONES_CALENDARIO = {
    "PL": "Premier League",
    "ELC": "Championship (Inglaterra 2)",
    "PD": "LaLiga",
    "SA": "Serie A",
    "BL1": "Bundesliga",
    "FL1": "Ligue 1",
    "DED": "Eredivisie",
    "PPL": "Primeira Liga (Portugal)",
    "CL": "Champions League",
}
DIAS_ATRAS = 7       # partidos recientes que se muestran
DIAS_ADELANTE = 14   # partidos proximos que se muestran

# Si un equipo no se empareja bien, agregalo aqui:  "nombre en el calendario": "nombre en el historial"
ALIAS_MANUAL = {
    # "Club Atletico de Madrid": "Ath Madrid",
}

# Temporada en API-Football (el ano en que EMPIEZA: 2026 = 2026/2027)
TEMPORADA_API = 2026

# Plan gratis = 100 peticiones al dia. Dejamos margen.
MAX_PETICIONES_API_POR_DIA = 90
# Plan gratis = 10 peticiones por minuto -> esperar ~6.5 s entre cada una
ESPERA_ENTRE_PETICIONES = 6.5

# ---------------------------------------------------------------------------
# No hace falta tocar nada de aqui para abajo
# ---------------------------------------------------------------------------

CARPETA = os.path.dirname(os.path.abspath(__file__))
DATOS = os.path.join(CARPETA, "datos")
CARPETA_CSV = os.path.join(DATOS, "csv_originales")
CARPETA_API = os.path.join(DATOS, "api_cache")
ARCHIVO_CLAVE = os.path.join(CARPETA, "clave_api.txt")
ARCHIVO_CLAVE_FD = os.path.join(CARPETA, "clave_footballdata.txt")
SALIDA_CALENDARIO = os.path.join(DATOS, "calendario.csv")
ARCHIVO_CONTADOR = os.path.join(DATOS, "contador_api.json")
SALIDA_PARTIDOS = os.path.join(DATOS, "partidos.csv")
SALIDA_PROXIMOS = os.path.join(DATOS, "proximos_partidos.csv")

URL_CSV = "https://www.football-data.co.uk/mmz4281/{temporada}/{codigo}.csv"
URL_API = "https://v3.football.api-sports.io"
URL_FD = "https://api.football-data.org/v4/competitions/{codigo}/matches?dateFrom={desde}&dateTo={hasta}"

COLUMNAS = [
    "fuente", "liga", "temporada", "fecha", "arbitro",
    "local", "visitante",
    "goles_local", "goles_visitante", "resultado",
    "goles_local_ht", "goles_visitante_ht",
    "tiros_local", "tiros_visitante",
    "tiros_puerta_local", "tiros_puerta_visitante",
    "corners_local", "corners_visitante",
    "faltas_local", "faltas_visitante",
    "amarillas_local", "amarillas_visitante",
    "rojas_local", "rojas_visitante",
    "posesion_local", "posesion_visitante",
]


def crear_carpetas():
    for c in (DATOS, CARPETA_CSV, CARPETA_API):
        os.makedirs(c, exist_ok=True)


def descargar(url, cabeceras=None):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **(cabeceras or {})})
    with urllib.request.urlopen(pedido, timeout=30) as r:
        return r.read()


def numero(valor):
    """Convierte '5', '5.0', '55%' o None en numero (o vacio si no hay dato)."""
    if valor is None:
        return ""
    texto = str(valor).strip().replace("%", "")
    if texto == "":
        return ""
    try:
        n = float(texto)
        return int(n) if n.is_integer() else n
    except ValueError:
        return ""


def fecha_iso(texto):
    for formato in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto.strip()[:10], formato).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return texto


def resultado(gl, gv):
    if gl == "" or gv == "":
        return ""
    return "L" if gl > gv else ("V" if gv > gl else "E")


# ---------------------------------------------------------------------------
# PARTE 1: football-data.co.uk
# ---------------------------------------------------------------------------

def leer_csv_texto(contenido):
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            pass
    return contenido.decode("utf-8", errors="replace")


def descargar_ligas_csv():
    print("\n=== PARTE 1: ligas nacionales (football-data.co.uk) ===")
    temporada_actual = TEMPORADAS_CSV[-1]
    for codigo, nombre in LIGAS_CSV.items():
        for temporada in TEMPORADAS_CSV:
            destino = os.path.join(CARPETA_CSV, f"{codigo}_{temporada}.csv")
            # Las temporadas viejas ya no cambian: si ya estan, no se bajan otra vez
            if os.path.exists(destino) and temporada != temporada_actual:
                continue
            try:
                contenido = descargar(URL_CSV.format(temporada=temporada, codigo=codigo))
                with open(destino, "wb") as f:
                    f.write(contenido)
                print(f"  OK   {nombre} {temporada[:2]}/{temporada[2:]}")
            except urllib.error.HTTPError as e:
                print(f"  --   {nombre} {temporada[:2]}/{temporada[2:]}: no disponible ({e.code})")
            except Exception as e:
                print(f"  ERROR {nombre} {temporada}: {e}")
            time.sleep(1)


def partidos_de_csv():
    partidos = []
    for codigo, nombre in LIGAS_CSV.items():
        for temporada in TEMPORADAS_CSV:
            ruta = os.path.join(CARPETA_CSV, f"{codigo}_{temporada}.csv")
            if not os.path.exists(ruta):
                continue
            with open(ruta, "rb") as f:
                texto = leer_csv_texto(f.read())
            for fila in csv.DictReader(texto.splitlines()):
                local = (fila.get("HomeTeam") or "").strip()
                visitante = (fila.get("AwayTeam") or "").strip()
                gl, gv = numero(fila.get("FTHG")), numero(fila.get("FTAG"))
                if not local or not visitante or gl == "" or gv == "":
                    continue  # fila vacia o partido sin jugar
                partidos.append({
                    "fuente": "football-data.co.uk",
                    "liga": nombre,
                    "temporada": f"20{temporada[:2]}/20{temporada[2:]}",
                    "fecha": fecha_iso(fila.get("Date", "")),
                    "arbitro": (fila.get("Referee") or "").strip(),
                    "local": local, "visitante": visitante,
                    "goles_local": gl, "goles_visitante": gv,
                    "resultado": resultado(gl, gv),
                    "goles_local_ht": numero(fila.get("HTHG")),
                    "goles_visitante_ht": numero(fila.get("HTAG")),
                    "tiros_local": numero(fila.get("HS")),
                    "tiros_visitante": numero(fila.get("AS")),
                    "tiros_puerta_local": numero(fila.get("HST")),
                    "tiros_puerta_visitante": numero(fila.get("AST")),
                    "corners_local": numero(fila.get("HC")),
                    "corners_visitante": numero(fila.get("AC")),
                    "faltas_local": numero(fila.get("HF")),
                    "faltas_visitante": numero(fila.get("AF")),
                    "amarillas_local": numero(fila.get("HY")),
                    "amarillas_visitante": numero(fila.get("AY")),
                    "rojas_local": numero(fila.get("HR")),
                    "rojas_visitante": numero(fila.get("AR")),
                    "posesion_local": "", "posesion_visitante": "",
                })
    return partidos


# ---------------------------------------------------------------------------
# PARTE 2: API-Football
# ---------------------------------------------------------------------------

class SinPeticiones(Exception):
    pass


class ApiFootball:
    def __init__(self, clave):
        self.clave = clave
        hoy = datetime.now().strftime("%Y-%m-%d")
        self.contador = {"fecha": hoy, "usadas": 0}
        if os.path.exists(ARCHIVO_CONTADOR):
            with open(ARCHIVO_CONTADOR, encoding="utf-8") as f:
                guardado = json.load(f)
            if guardado.get("fecha") == hoy:
                self.contador = guardado

    def quedan(self):
        return MAX_PETICIONES_API_POR_DIA - self.contador["usadas"]

    def pedir(self, ruta):
        if self.quedan() <= 0:
            raise SinPeticiones()
        cuerpo = descargar(URL_API + ruta, {"x-apisports-key": self.clave})
        self.contador["usadas"] += 1
        with open(ARCHIVO_CONTADOR, "w", encoding="utf-8") as f:
            json.dump(self.contador, f)
        datos = json.loads(cuerpo)
        errores = datos.get("errors")
        if errores:
            raise RuntimeError(f"La API respondio con error: {errores}")
        time.sleep(ESPERA_ENTRE_PETICIONES)
        return datos


TERMINADO = {"FT", "AET", "PEN"}
POR_JUGAR = {"NS", "TBD"}

MAPA_ESTADISTICAS = {
    "Total Shots": "tiros",
    "Shots on Goal": "tiros_puerta",
    "Corner Kicks": "corners",
    "Fouls": "faltas",
    "Yellow Cards": "amarillas",
    "Red Cards": "rojas",
    "Ball Possession": "posesion",
}


def ruta_cache(nombre):
    return os.path.join(CARPETA_API, nombre)


def guardar_json(nombre, datos):
    with open(ruta_cache(nombre), "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False)


def leer_json(nombre):
    ruta = ruta_cache(nombre)
    if not os.path.exists(ruta):
        return None
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def descargar_api():
    print("\n=== PARTE 2: competiciones UEFA (API-Football) ===")
    if not os.path.exists(ARCHIVO_CLAVE):
        print("  No encontre clave_api.txt -> salto esta parte.")
        print("  (Crea ese archivo con tu clave de api-football.com para activarla.)")
        return
    with open(ARCHIVO_CLAVE, encoding="utf-8") as f:
        clave = f.read().strip()
    if not clave or "PEGA" in clave.upper():
        print("  clave_api.txt esta vacio -> salto esta parte.")
        return

    api = ApiFootball(clave)
    print(f"  Peticiones disponibles hoy: {api.quedan()}")
    try:
        # 1 peticion por competicion: lista de todos sus partidos
        for nombre, liga_id in COMPETICIONES_API.items():
            datos = api.pedir(f"/fixtures?league={liga_id}&season={TEMPORADA_API}")
            guardar_json(f"lista_{liga_id}_{TEMPORADA_API}.json", datos)
            print(f"  OK   lista de partidos de {nombre}: {len(datos.get('response', []))}")

        # 1 peticion por partido terminado que todavia no tengamos
        pendientes = []
        for liga_id in COMPETICIONES_API.values():
            lista = leer_json(f"lista_{liga_id}_{TEMPORADA_API}.json") or {}
            for p in lista.get("response", []):
                fid = p["fixture"]["id"]
                if p["fixture"]["status"]["short"] in TERMINADO and leer_json(f"stats_{fid}.json") is None:
                    pendientes.append(fid)
        print(f"  Partidos terminados sin estadisticas todavia: {len(pendientes)}")
        hechos = 0
        for fid in pendientes:
            guardar_json(f"stats_{fid}.json", api.pedir(f"/fixtures/statistics?fixture={fid}"))
            hechos += 1
            if hechos % 10 == 0:
                print(f"    ... {hechos} descargados")
        print(f"  OK   estadisticas descargadas hoy: {hechos}")
    except SinPeticiones:
        print("  Se acabaron las peticiones de hoy. Vuelve a correrlo manana y sigue donde quedo.")
    except urllib.error.HTTPError as e:
        print(f"  ERROR de conexion con la API ({e.code}). Revisa tu clave en clave_api.txt.")
    except RuntimeError as e:
        print(f"  {e}")
        print("  (Si dice algo de 'plan' o 'season', tu plan no permite esa temporada:"
              " prueba cambiando TEMPORADA_API arriba en el script.)")


def partidos_de_api():
    partidos, proximos = [], []
    for nombre, liga_id in COMPETICIONES_API.items():
        lista = leer_json(f"lista_{liga_id}_{TEMPORADA_API}.json") or {}
        for p in lista.get("response", []):
            fx, eq, goles = p["fixture"], p["teams"], p["goals"]
            estado = fx["status"]["short"]
            base = {
                "liga": nombre,
                "fecha": (fx.get("date") or "")[:10],
                "local": eq["home"]["name"], "visitante": eq["away"]["name"],
            }
            if estado in POR_JUGAR:
                proximos.append({**base, "ronda": p.get("league", {}).get("round", "")})
                continue
            if estado not in TERMINADO:
                continue
            gl, gv = numero(goles.get("home")), numero(goles.get("away"))
            mt = (p.get("score") or {}).get("halftime") or {}
            fila = {c: "" for c in COLUMNAS}
            fila.update(base)
            fila.update({
                "fuente": "api-football",
                "temporada": f"{TEMPORADA_API}/{TEMPORADA_API + 1}",
                "arbitro": fx.get("referee") or "",
                "goles_local": gl, "goles_visitante": gv,
                "resultado": resultado(gl, gv),
                "goles_local_ht": numero(mt.get("home")),
                "goles_visitante_ht": numero(mt.get("away")),
            })
            stats = leer_json(f"stats_{fx['id']}.json") or {}
            for bloque in stats.get("response", []):
                lado = "local" if bloque["team"]["id"] == eq["home"]["id"] else "visitante"
                for s in bloque.get("statistics", []):
                    campo = MAPA_ESTADISTICAS.get(s.get("type"))
                    if campo:
                        valor = s.get("value")
                        # La API pone null cuando hay 0 tarjetas
                        if valor is None and campo in ("amarillas", "rojas"):
                            valor = 0
                        fila[f"{campo}_{lado}"] = numero(valor)
            partidos.append(fila)
    return partidos, proximos


# ---------------------------------------------------------------------------
# PARTE 3: calendario (football-data.org) + emparejar nombres de equipos
# ---------------------------------------------------------------------------

import difflib
import unicodedata
from datetime import timedelta

PALABRAS_SOBRANTES = {
    "fc", "cf", "afc", "ac", "as", "ss", "ssc", "sc", "rc", "rcd", "ud", "cd", "sd", "ca", "sv",
    "vfl", "vfb", "tsg", "fk", "sk", "bk", "if", "club", "de", "del", "la", "le", "calcio", "1",
    "1899", "1904", "1909", "1846", "05", "04", "07", "1913", "and", "football", "futebol", "clube",
    "hotspur", "albion", "olympique", "stade", "losc", "real club", "sport", "sporting club",
}

# nombre en el historial (football-data.co.uk)  ->  palabras que lo identifican en el calendario
PISTAS = {
    "Man United": ["manchester united"], "Man City": ["manchester city"],
    "Nott'm Forest": ["nottingham"], "Wolves": ["wolverhampton"], "Sheffield Weds": ["sheffield wednesday"],
    "Sheffield United": ["sheffield united"], "West Brom": ["west bromwich"], "QPR": ["queens park"],
    "Ath Madrid": ["atletico", "atleti"], "Ath Bilbao": ["athletic"], "Betis": ["betis"],
    "Sociedad": ["sociedad"], "Celta": ["celta"], "Espanol": ["espanyol"], "Vallecano": ["rayo"],
    "Bayern Munich": ["bayern"], "Dortmund": ["dortmund"], "M'gladbach": ["monchengladbach", "gladbach"],
    "Ein Frankfurt": ["frankfurt"], "Leverkusen": ["leverkusen"], "FC Koln": ["koln"],
    "Paris SG": ["paris saint germain", "psg"], "St Etienne": ["etienne"],
    "Sp Lisbon": ["sporting cp", "sporting clube de portugal", "sporting lisbon"], "Sp Braga": ["braga"],
    "Inter": ["internazionale", "inter milan"], "Milan": ["ac milan"], "Verona": ["hellas"],
    "PSV Eindhoven": ["psv"], "For Sittard": ["fortuna sittard"], "Nijmegen": ["nec"], "AZ Alkmaar": ["az"],
    "Rennes": ["rennais"], "Brest": ["brestois"], "Lyon": ["lyonnais"], "Guimaraes": ["vitoria sc", "guimaraes"],
    "Hamburg": ["hamburger"],
}


def normalizar(texto, quitar=True):
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    for c in ".-'&/()":
        t = t.replace(c, " ")
    return " ".join(p for p in t.split() if not quitar or p not in PALABRAS_SOBRANTES)


def puntaje(equipo_cal, candidato):
    """Que tan parecido es un equipo del calendario a un nombre del historial (0 a 1)."""
    crudo = set(normalizar(equipo_cal.get("name", "") + " " + equipo_cal.get("shortName", ""), quitar=False).split())
    for pista in PISTAS.get(candidato, []):
        if set(pista.split()) <= crudo:
            return 1.0
    nombres = [normalizar(equipo_cal.get(k, "")) for k in ("name", "shortName")]
    nombres = [n for n in nombres if n]
    c = normalizar(candidato)
    if not c:
        return 0
    mejor = 0
    for n in nombres:
        if c == n:
            return 0.99
        if set(c.split()) <= set(n.split()):
            mejor = max(mejor, 0.95)
        mejor = max(mejor, difflib.SequenceMatcher(None, c, n).ratio())
    if (equipo_cal.get("tla") or "").lower() == c.replace(" ", ""):
        mejor = max(mejor, 0.9)
    return mejor


def emparejar(equipo_cal, candidatos):
    """candidatos: lista de (nombre_historial, liga). Devuelve (nombre, liga) o ("", "")."""
    for clave in (equipo_cal.get("name"), equipo_cal.get("shortName")):
        if clave in ALIAS_MANUAL:
            buscado = ALIAS_MANUAL[clave]
            for nombre, liga in candidatos:
                if nombre == buscado:
                    return nombre, liga
    mejor, elegido = 0, ("", "")
    for nombre, liga in candidatos:
        p = puntaje(equipo_cal, nombre)
        if p > mejor:
            mejor, elegido = p, (nombre, liga)
    return elegido if mejor >= 0.72 else ("", "")


def descargar_calendario():
    print("\n=== PARTE 2: calendario de partidos (football-data.org) ===")
    if not os.path.exists(ARCHIVO_CLAVE_FD):
        print("  No encontre clave_footballdata.txt -> salto esta parte.")
        return False
    with open(ARCHIVO_CLAVE_FD, encoding="utf-8") as f:
        clave = f.read().strip()
    if not clave or "PEGA" in clave.upper():
        print("  clave_footballdata.txt esta vacio -> salto esta parte.")
        return False
    hoy = datetime.now().date()
    desde = (hoy - timedelta(days=DIAS_ATRAS)).isoformat()
    hasta = (hoy + timedelta(days=DIAS_ADELANTE + 1)).isoformat()
    algo = False
    for codigo, nombre in COMPETICIONES_CALENDARIO.items():
        try:
            cuerpo = descargar(URL_FD.format(codigo=codigo, desde=desde, hasta=hasta), {"X-Auth-Token": clave})
            datos = json.loads(cuerpo)
            guardar_json(f"calendario_{codigo}.json", datos)
            print(f"  OK   {nombre}: {len(datos.get('matches', []))} partidos")
            algo = True
        except urllib.error.HTTPError as e:
            if e.code in (400, 401):
                print("  ERROR: la clave de football-data.org no es valida. Revisa clave_footballdata.txt")
                return algo
            if e.code == 403:
                print(f"  --   {nombre}: tu plan no incluye esta competicion")
            elif e.code == 429:
                print("  Demasiadas peticiones seguidas. Espera 1 minuto y vuelve a correrlo.")
                return algo
            else:
                print(f"  ERROR {nombre}: {e.code}")
        except Exception as e:
            print(f"  ERROR {nombre}: {e}")
        time.sleep(ESPERA_ENTRE_PETICIONES)
    return algo


def armar_calendario(partidos):
    # equipos del historial por liga (temporadas mas recientes primero)
    por_liga = {}
    for p in partidos:
        por_liga.setdefault(p["liga"], set()).update([p["local"], p["visitante"]])
    todos = [(e, liga) for liga, eqs in por_liga.items() for e in sorted(eqs)]

    filas, sin_pareja = [], set()
    for codigo, nombre in COMPETICIONES_CALENDARIO.items():
        datos = leer_json(f"calendario_{codigo}.json")
        if not datos:
            continue
        if nombre in por_liga:
            candidatos = [(e, nombre) for e in sorted(por_liga[nombre])]
        else:
            candidatos = todos  # Champions: se busca en todas las ligas
        for m in datos.get("matches", []):
            loc, vis = m.get("homeTeam") or {}, m.get("awayTeam") or {}
            if not loc.get("name") or not vis.get("name"):
                continue  # rival todavia por definir
            hl, ll = emparejar(loc, candidatos)
            hv, lv = emparejar(vis, candidatos)
            if not hl:
                sin_pareja.add(loc["name"])
            if not hv:
                sin_pareja.add(vis["name"])
            ft = (m.get("score") or {}).get("fullTime") or {}
            filas.append({
                "id": m.get("id"), "competicion": nombre,
                "escudo_competicion": (m.get("competition") or {}).get("emblem") or "",
                "fecha_utc": m.get("utcDate", ""), "estado": m.get("status", ""),
                "jornada": m.get("matchday") or "", "fase": m.get("stage") or "",
                "local": loc.get("shortName") or loc["name"], "visitante": vis.get("shortName") or vis["name"],
                "escudo_local": loc.get("crest") or "", "escudo_visitante": vis.get("crest") or "",
                "local_hist": hl, "liga_local": ll, "visitante_hist": hv, "liga_visitante": lv,
                "goles_local": "" if ft.get("home") is None else ft["home"],
                "goles_visitante": "" if ft.get("away") is None else ft["away"],
            })
    filas.sort(key=lambda f: f["fecha_utc"])
    if sin_pareja:
        print(f"\n  Equipos sin historial ({len(sin_pareja)}). Si alguno SI esta en tus ligas,")
        print("  agregalo en ALIAS_MANUAL dentro del script:")
        for n in sorted(sin_pareja):
            print(f"    - {n}")
    return filas


# ---------------------------------------------------------------------------
# GUARDAR TODO
# ---------------------------------------------------------------------------

def guardar_csv(ruta, filas, columnas):
    # Separador ";" y utf-8-sig para que Excel en espanol lo abra bien
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=columnas, delimiter=";")
        w.writeheader()
        w.writerows(filas)


def main():
    print("Descargador de datos de futbol")
    crear_carpetas()
    solo_calendario = "--solo-calendario" in sys.argv and any(n.endswith(".csv") for n in os.listdir(CARPETA_CSV))
    if solo_calendario:
        print("\n(Actualizacion rapida: solo calendario y marcadores; el historial se reutiliza)")
    else:
        descargar_ligas_csv()
    if USAR_API_FOOTBALL:
        descargar_api()
    descargar_calendario()

    partidos = partidos_de_csv()
    api_partidos, proximos = partidos_de_api() if USAR_API_FOOTBALL else ([], [])
    partidos += api_partidos
    partidos.sort(key=lambda p: (p["liga"], p["fecha"]))
    proximos.sort(key=lambda p: p["fecha"])

    guardar_csv(SALIDA_PARTIDOS, partidos, COLUMNAS)
    guardar_csv(SALIDA_PROXIMOS, proximos, ["liga", "fecha", "ronda", "local", "visitante"])

    calendario = armar_calendario(partidos)
    if calendario:
        guardar_csv(SALIDA_CALENDARIO, calendario, list(calendario[0].keys()))

    # Copia para el sitio web (index.html la lee con doble clic, sin servidor)
    with open(SALIDA_PARTIDOS, encoding="utf-8-sig") as f:
        texto = f.read()
    with open(os.path.join(DATOS, "partidos.js"), "w", encoding="utf-8") as f:
        f.write("window.PARTIDOS_CSV = " + json.dumps(texto).replace("<", "\\u003c") + ";\n")
        f.write("window.CALENDARIO = " + json.dumps(calendario, ensure_ascii=False).replace("<", "\\u003c") + ";\n")
        f.write("window.GENERADO = " + json.dumps(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")) + ";\n")

    print("\n=== RESUMEN ===")
    por_liga = {}
    for p in partidos:
        por_liga[p["liga"]] = por_liga.get(p["liga"], 0) + 1
    for liga, n in sorted(por_liga.items()):
        print(f"  {liga:32} {n:5} partidos")
    print(f"  {'TOTAL':32} {len(partidos):5} partidos")
    print(f"\nArchivo guardado en: {SALIDA_PARTIDOS}")
    if calendario:
        print(f"Calendario: {len(calendario)} partidos -> {SALIDA_CALENDARIO}")
    print("\nListo. Abre index.html para ver el sitio.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelado.")
    # En modo automatico (tarea programada) no se espera a que presiones Enter
    if os.name == "nt" and "--auto" not in sys.argv:
        input("\nPresiona Enter para cerrar...")
