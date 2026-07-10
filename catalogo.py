"""Catalogo comercial: servicios, planes y precios.

Los precios viven aqui y en ningun otro lugar. Cambiar una tarifa no debe
requerir tocar la logica de conversacion ni la base de datos.
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Plan:
    codigo: str
    nombre: str
    monto: Decimal | None
    periodicidad: str  # 'unico' | 'mensual'
    detalle: tuple[str, ...]

    @property
    def precio_texto(self) -> str:
        if self.monto is None:
            return "Precio a cotizar"
        sufijo = "pago unico" if self.periodicidad == "unico" else "mensuales"
        return f"S/{self.monto:,.0f} ({sufijo})"


@dataclass(frozen=True)
class Servicio:
    codigo: str
    nombre: str
    encabezado: str
    planes: dict[str, Plan]  # tecla = lo que teclea el cliente ("1", "2", ...)


def _plan(codigo, nombre, monto, periodicidad, *detalle) -> Plan:
    return Plan(codigo, nombre, Decimal(monto) if monto is not None else None, periodicidad, tuple(detalle))


SERVICIOS: dict[str, Servicio] = {
    "constructor": Servicio(
        codigo="constructor",
        nombre="Constructor Web",
        encabezado=(
            "CONSTRUCTOR WEB\n"
            "Creamos paginas web profesionales para empresas, tiendas online y restaurantes.\n"
            "Incluye: diseno personalizado, dominio, hosting y formulario.\n"
        ),
        planes={
            "1": _plan(
                "web_landing", "Landing Page", "600", "unico",
                "Diseno personalizado (una seccion larga)",
                "Dominio .com y hosting por 1 ano",
                "Enlace directo a WhatsApp y formulario",
            ),
            "2": _plan(
                "web_corporativa", "Web Corporativa", "1200", "unico",
                "Hasta 5 secciones (Inicio, Nosotros, Servicios, Blog, Contacto)",
                "Dominio .com y hosting de alta velocidad por 1 ano",
                "Correos corporativos y mapa interactivo",
            ),
            "3": _plan(
                "web_tienda", "Tienda Virtual", "2200", "unico",
                "Catalogo autogestionable",
                "Carrito de compras y pasarela de pagos (Culqi, Niubiz o MercadoPago)",
                "Dominio .com, hosting SSL y capacitacion de uso",
            ),
        },
    ),
    "facturacion": Servicio(
        codigo="facturacion",
        nombre="Facturacion",
        encabezado=(
            "FACTURACION ELECTRONICA\n"
            "Incluye: facturas, boletas, inventario e integracion con SUNAT.\n\n"
            "Cuantos comprobantes emite al mes?\n"
        ),
        planes={
            "1": _plan("fact_emprendedor", "Plan Emprendedor", "49", "mensual", "Menos de 100 comprobantes al mes"),
            "2": _plan("fact_empresarial", "Plan Empresarial", "149", "mensual", "Entre 100 y 500 comprobantes al mes"),
            "3": _plan("fact_corporativo", "Plan Corporativo", "299", "mensual", "Mas de 500 comprobantes al mes"),
        },
    ),
    "correos": Servicio(
        codigo="correos",
        nombre="Correos",
        encabezado="CORREOS CORPORATIVOS\n",
        planes={
            "1": _plan("correo_basico", "Plan Basico", "25", "mensual", "5 cuentas de correo"),
            "2": _plan("correo_empresarial", "Plan Empresarial", "80", "mensual", "20 cuentas de correo"),
        },
    ),
    "chat_buho": Servicio(
        codigo="chat_buho",
        nombre="Chat Buho",
        encabezado=(
            "CHAT BUHO - SISTEMA OMNICANAL\n"
            "Centraliza WhatsApp, Facebook e Instagram en una sola bandeja.\n"
        ),
        planes={
            "1": _plan(
                "buho_multioperador", "Licencia Multioperador", "180", "mensual",
                "Hasta 4 agentes en simultaneo",
                "Conexion unificada: WhatsApp, Facebook e Instagram",
                "Dashboard de estadisticas, reportes y bots de bienvenida",
            ),
        },
    ),
}


def menu_de_planes(servicio: Servicio) -> str:
    """Construye el menu numerado a partir del catalogo, sin texto duplicado."""
    lineas = [servicio.encabezado]
    for tecla, plan in servicio.planes.items():
        lineas.append(f"  {tecla} = {plan.nombre} - {plan.precio_texto}")
    lineas.append("\nResponda con el numero de la opcion que necesita.")
    return "\n".join(lineas)


def cotizacion(plan: Plan) -> str:
    detalle = "\n".join(f"  - {d}" for d in plan.detalle)
    return (
        f"COTIZACION ESTIMADA: {plan.nombre.upper()}\n"
        f"{detalle}\n"
        f"{'-' * 45}\n"
        f"Inversion: {plan.precio_texto}\n\n"
        "Desea que un asesor lo contacte para iniciar el proyecto? (responda 'si')"
    )
