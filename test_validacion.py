"""Pruebas de regresion de los bugs encontrados en la version original.

Ejecutar:  python -m pytest test_validacion.py -v
       o:  python test_validacion.py
No requieren base de datos ni interfaz grafica.
"""

import pytest

from catalogo import SERVICIOS, menu_de_planes
from validacion import (
    ErrorValidacion,
    interpretar_confirmacion,
    normalizar_nombre,
    normalizar_telefono,
    sanear_para_excel,
)


# --- Bug 1: `"si" in texto` daba positivo dentro de otras palabras -----------

@pytest.mark.parametrize("texto", [
    "necesito una web", "casi listo", "quiero un analisis",
    "visitar la tienda", "siempre quise", "es imprescindible",
])
def test_palabras_que_contienen_si_no_son_afirmacion(texto):
    assert interpretar_confirmacion(texto) is not True


@pytest.mark.parametrize("texto", ["si", "sí", "Si, claro", "SÍ", "ok", "dale", "por supuesto"])
def test_afirmaciones_reales(texto):
    assert interpretar_confirmacion(texto) is True


@pytest.mark.parametrize("texto", ["no", "no gracias", "no, todavia no", "ahora no", "cancelar"])
def test_negaciones(texto):
    assert interpretar_confirmacion(texto) is False


def test_la_negacion_gana_sobre_la_afirmacion():
    assert interpretar_confirmacion("no, si me interesa pero despues") is False


@pytest.mark.parametrize("texto", ["", "tal vez", "mmm", "quiero informacion"])
def test_ambiguo_devuelve_none(texto):
    assert interpretar_confirmacion(texto) is None


# --- Bug 2: inyeccion de formulas en Excel -----------------------------------

@pytest.mark.parametrize("payload", [
    '=HYPERLINK("http://malicioso.com","Premio")',
    "+1+1", "-2+3", "@SUM(A1:A9)", "=cmd|'/c calc'!A1",
])
def test_payloads_de_formula_quedan_neutralizados(payload):
    assert sanear_para_excel(payload).startswith("'")


def test_texto_normal_no_se_altera():
    assert sanear_para_excel("Juan Perez") == "Juan Perez"
    assert sanear_para_excel(1200) == 1200
    assert sanear_para_excel(None) is None


# --- Bug 3: validacion de telefono -------------------------------------------

@pytest.mark.parametrize("bruto,esperado", [
    ("+51 987 654 321", "+51987654321"),
    ("987-654-321", "987654321"),
    ("(01) 456.7890", "014567890"),
    ("  987654321  ", "987654321"),
])
def test_telefonos_validos_se_normalizan(bruto, esperado):
    assert normalizar_telefono(bruto) == esperado


def test_digitos_no_ascii_se_rechazan():
    """str.isdigit() devuelve True para digitos arabigo-indicos; Postgres no los acepta."""
    with pytest.raises(ErrorValidacion, match="caracter no valido"):
        normalizar_telefono("٩٩٩٩٩٩٩٩٩")


@pytest.mark.parametrize("bruto", ["", "12345", "abcdefghij", "9876543210123456"])
def test_telefonos_invalidos(bruto):
    with pytest.raises(ErrorValidacion):
        normalizar_telefono(bruto)


# --- Nombre -------------------------------------------------------------------

def test_nombre_colapsa_espacios():
    assert normalizar_nombre("  Ana   Maria  Torres ") == "Ana Maria Torres"


@pytest.mark.parametrize("bruto", ["", "A", "12345", "   ", "x" * 121])
def test_nombres_invalidos(bruto):
    with pytest.raises(ErrorValidacion):
        normalizar_nombre(bruto)


def test_nombre_sin_caracteres_de_control():
    assert "\x00" not in normalizar_nombre("Ana\x00Torres")


# --- Catalogo -----------------------------------------------------------------

def test_todo_plan_tiene_codigo_unico():
    codigos = [p.codigo for s in SERVICIOS.values() for p in s.planes.values()]
    assert len(codigos) == len(set(codigos))


def test_periodicidad_coincide_con_el_check_de_postgres():
    for servicio in SERVICIOS.values():
        for plan in servicio.planes.values():
            assert plan.periodicidad in ("unico", "mensual")


def test_el_menu_incluye_todos_los_planes_y_sus_precios():
    for servicio in SERVICIOS.values():
        menu = menu_de_planes(servicio)
        for tecla, plan in servicio.planes.items():
            assert f"{tecla} = {plan.nombre}" in menu
            assert plan.precio_texto in menu


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v", "--no-header", "-q"]))
