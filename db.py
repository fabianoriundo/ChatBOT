"""Acceso a datos sobre PostgreSQL (Neon).

Decisiones:
  * Una conexion por operacion. Neon cierra conexiones ociosas y esta app
    escribe pocas veces; un pool persistente solo traeria reconexiones fallidas.
  * Si la base no responde, el prospecto se encola en disco en lugar de perderse.
    El original dejaba que la excepcion subiera y el bot enmudecia sin avisar.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv

log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parent
COLA_PENDIENTES = RAIZ / "leads_pendientes.jsonl"

load_dotenv(RAIZ / ".env")

REINTENTOS = 3
ESPERA_BASE_S = 0.6


class SinConfiguracion(RuntimeError):
    pass


def _url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise SinConfiguracion(
            "Falta DATABASE_URL.\n\n"
            "Copie .env.example a .env y coloque alli la cadena de conexion de Neon."
        )
    return url


def _conectar() -> psycopg.Connection:
    """Conecta con reintentos: Neon despierta la instancia en frio (~1-2 s)."""
    ultimo_error: Exception | None = None
    for intento in range(REINTENTOS):
        try:
            return psycopg.connect(_url(), connect_timeout=15)
        except psycopg.OperationalError as e:
            ultimo_error = e
            if intento < REINTENTOS - 1:
                espera = ESPERA_BASE_S * (2**intento)
                log.warning("Conexion fallida (intento %d/%d), reintento en %.1fs", intento + 1, REINTENTOS, espera)
                time.sleep(espera)
    raise ultimo_error  # type: ignore[misc]


@dataclass
class Lead:
    nombre: str
    telefono: str
    servicio_codigo: str
    servicio_nombre: str
    plan_codigo: str
    plan_nombre: str
    monto: Decimal | None
    periodicidad: str
    consentimiento: bool
    moneda: str = "PEN"


def inicializar_esquema() -> None:
    """Aplica schema.sql. Idempotente."""
    sql = (RAIZ / "schema.sql").read_text(encoding="utf-8")
    with _conectar() as conn, conn.cursor() as cur:
        cur.execute(sql)
        conn.commit()
    log.info("Esquema aplicado")


_INSERTAR = """
INSERT INTO leads (nombre, telefono, servicio_codigo, servicio_nombre,
                   plan_codigo, plan_nombre, moneda, monto, periodicidad, consentimiento)
VALUES (%(nombre)s, %(telefono)s, %(servicio_codigo)s, %(servicio_nombre)s,
        %(plan_codigo)s, %(plan_nombre)s, %(moneda)s, %(monto)s, %(periodicidad)s, %(consentimiento)s)
ON CONFLICT (telefono, plan_codigo) DO UPDATE
   SET nombre         = EXCLUDED.nombre,
       consentimiento = EXCLUDED.consentimiento
RETURNING id, (xmax = 0) AS es_nuevo
"""
# `notas` queda libre para el equipo de ventas. Que el cliente haya vuelto a
# consultar ya se deduce de actualizado_en > creado_en, sin ensuciar el campo:
# concatenar una linea por reconsulta lo hacia crecer sin limite.


def registrar_lead(lead: Lead) -> tuple[int, bool]:
    """Inserta o refresca el prospecto. Devuelve (id, es_nuevo).

    Un cliente que vuelve a consultar el mismo plan actualiza su fila en vez de
    duplicarla; el original creaba una fila nueva en cada clic.
    """
    with _conectar() as conn, conn.cursor() as cur:
        cur.execute(_INSERTAR, asdict(lead))
        fila = cur.fetchone()
        conn.commit()
    log.info("Lead %s guardado (id=%s, nuevo=%s)", lead.telefono, fila[0], fila[1])
    return int(fila[0]), bool(fila[1])


def listar_leads(limite: int = 500) -> list[tuple]:
    """Columnas explicitas: `SELECT *` se rompe ante cualquier ALTER TABLE."""
    with _conectar() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, creado_en, nombre, telefono, servicio_nombre,
                   plan_nombre, monto, periodicidad, estado
              FROM leads
             ORDER BY creado_en DESC
             LIMIT %s
            """,
            (limite,),
        )
        return cur.fetchall()


def contar_leads() -> int:
    with _conectar() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM leads")
        return int(cur.fetchone()[0])


# ---------------------------------------------------------------------------
# Cola de respaldo: un prospecto nunca se pierde por una caida de red.
# ---------------------------------------------------------------------------

def encolar_pendiente(lead: Lead) -> None:
    registro = asdict(lead)
    registro["monto"] = str(lead.monto) if lead.monto is not None else None
    registro["_encolado_en"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with COLA_PENDIENTES.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    log.warning("Lead encolado localmente: %s", lead.telefono)


def reintentar_pendientes() -> tuple[int, int]:
    """Sube la cola local a Postgres. Devuelve (enviados, restantes)."""
    if not COLA_PENDIENTES.exists():
        return (0, 0)

    lineas = [l for l in COLA_PENDIENTES.read_text(encoding="utf-8").splitlines() if l.strip()]
    enviados, fallidos = 0, []

    for linea in lineas:
        try:
            datos = json.loads(linea)
            datos.pop("_encolado_en", None)
            if datos.get("monto") is not None:
                datos["monto"] = Decimal(datos["monto"])
            registrar_lead(Lead(**datos))
            enviados += 1
        except Exception:
            log.exception("No se pudo reenviar un lead pendiente")
            fallidos.append(linea)

    if fallidos:
        COLA_PENDIENTES.write_text("\n".join(fallidos) + "\n", encoding="utf-8")
    else:
        COLA_PENDIENTES.unlink(missing_ok=True)

    return (enviados, len(fallidos))


def hay_pendientes() -> int:
    if not COLA_PENDIENTES.exists():
        return 0
    return sum(1 for l in COLA_PENDIENTES.read_text(encoding="utf-8").splitlines() if l.strip())
