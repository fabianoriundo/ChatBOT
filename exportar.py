"""Exportacion de prospectos a Excel."""

from __future__ import annotations

import io
import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from validacion import sanear_para_excel

log = logging.getLogger(__name__)

CABECERAS = ["ID", "Fecha de registro", "Nombre", "Telefono", "Servicio", "Plan", "Monto (S/)", "Periodicidad", "Estado"]
ANCHOS = [6, 20, 28, 16, 20, 24, 12, 14, 14]

ZONA_LOCAL = ZoneInfo("America/Lima")


def nombre_por_defecto() -> str:
    """Nombre con marca de tiempo: el original sobrescribia el archivo en silencio."""
    return f"Clientes_Digital_Buho_{datetime.now():%Y-%m-%d_%H%M}.xlsx"


def _para_celda(valor: object) -> object:
    """Excel no admite datetimes con zona horaria; Postgres devuelve timestamptz.

    Se convierte a hora de Lima y se le quita la zona, en vez de dejar que
    openpyxl lance ValueError al guardar.
    """
    if isinstance(valor, datetime) and valor.tzinfo is not None:
        return valor.astimezone(ZONA_LOCAL).replace(tzinfo=None)
    return sanear_para_excel(valor)


def _construir_libro(filas: list[tuple]) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Prospectos"

    ws.append(CABECERAS)
    encabezado = Font(bold=True, color="FFFFFF")
    relleno = PatternFill("solid", start_color="1F4E78")
    for celda in ws[1]:
        celda.font = encabezado
        celda.fill = relleno
        celda.alignment = Alignment(horizontal="center")

    for fila in filas:
        # _para_celda() evita que un nombre como
        # '=HYPERLINK("http://malicioso","Premio")' se escriba como formula viva.
        ws.append([_para_celda(v) for v in fila])

    for i, ancho in enumerate(ANCHOS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    for fila in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        for celda in fila:
            celda.number_format = "DD/MM/YYYY HH:MM"

    return wb


def exportar_leads(filas: list[tuple], destino: str | Path) -> Path:
    """Guarda en disco. Lo usa la app de escritorio, con ruta elegida por el usuario."""
    destino = Path(destino)
    _construir_libro(filas).save(destino)
    log.info("Exportadas %d filas a %s", len(filas), destino)
    return destino


def exportar_bytes(filas: list[tuple]) -> bytes:
    """Genera el .xlsx en memoria.

    La version web no puede escribir un temporal de nombre fijo: dos
    administradores exportando a la vez se pisan el archivo entre si.
    """
    buffer = io.BytesIO()
    _construir_libro(filas).save(buffer)
    log.info("Exportadas %d filas en memoria", len(filas))
    return buffer.getvalue()
