"""
High-throughput XML stream parser for SAT CFDI 4.0 and 3.3 vouchers.
Normalizes hierarchical XML into relational tabular tuples for Columnar storage.
"""

import hashlib
import xml.etree.ElementTree as ET
from typing import Tuple, List
from datetime import datetime
from .models import ComprobanteRow, ConceptoRow, ImpuestoRow


CFDI_NAMESPACES = {
    "cfdi4": "http://www.sat.gob.mx/cfd/4",
    "cfdi3": "http://www.sat.gob.mx/cfd/3",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
    "pago20": "http://www.sat.gob.mx/Pagos20",
    "nomina12": "http://www.sat.gob.mx/nomina12",
}


def _strip_tag_namespace(tag: str) -> str:
    """Removes XML namespace prefix from tag."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def parse_cfdi_xml(xml_content: str) -> Tuple[ComprobanteRow, List[ConceptoRow], List[ImpuestoRow]]:
    """
    Parses a single CFDI XML string into relational tabular data structures.
    
    Returns:
        Tuple of (ComprobanteRow, List[ConceptoRow], List[ImpuestoRow])
    """
    try:
        root = ET.fromstring(xml_content.encode("utf-8") if isinstance(xml_content, str) else xml_content)
    except Exception as e:
        raise ValueError(f"XML parse error: {str(e)}")

    # Extract version & root attributes
    version = root.attrib.get("Version", root.attrib.get("version", "4.0"))
    fecha_raw = root.attrib.get("Fecha", root.attrib.get("fecha", ""))
    
    try:
        fecha_dt = datetime.fromisoformat(fecha_raw.replace("Z", ""))
    except Exception:
        fecha_dt = datetime.now()

    año = fecha_dt.year
    mes = fecha_dt.month
    dia = fecha_dt.day

    tipo_de_comprobante = root.attrib.get("TipoDeComprobante", root.attrib.get("tipoDeComprobante", "I")).upper()
    metodo_pago = root.attrib.get("MetodoPago", root.attrib.get("metodoPago"))
    forma_pago = root.attrib.get("FormaPago", root.attrib.get("formaPago"))
    moneda = root.attrib.get("Moneda", root.attrib.get("moneda", "MXN"))
    tipo_cambio = float(root.attrib.get("TipoCambio", root.attrib.get("tipoCambio", "1.0")) or 1.0)
    
    subtotal = float(root.attrib.get("SubTotal", root.attrib.get("subTotal", "0.0")) or 0.0)
    descuento = float(root.attrib.get("Descuento", root.attrib.get("descuento", "0.0")) or 0.0)
    total = float(root.attrib.get("Total", root.attrib.get("total", "0.0")) or 0.0)

    # Find TimbreFiscalDigital UUID
    uuid = None
    for elem in root.iter():
        clean_tag = _strip_tag_namespace(elem.tag)
        if clean_tag == "TimbreFiscalDigital":
            uuid = elem.attrib.get("UUID") or elem.attrib.get("uuid")
            break

    if not uuid:
        # Fallback to Folio/Serie or generated hash if uncertified
        serie = root.attrib.get("Serie", "")
        folio = root.attrib.get("Folio", "")
        if folio:
            uuid = f"LOCAL-{serie}-{folio}"
        else:
            digest = hashlib.sha256(xml_content.encode("utf-8")).hexdigest()[:8].upper()
            uuid = f"UNKNOWN-{digest}"

    uuid = uuid.upper()

    # Emisor & Receptor
    rfc_emisor = "XAXX010101000"
    nombre_emisor = "EMISOR DESCONOCIDO"
    regimen_fiscal_emisor = None

    rfc_receptor = "XAXX010101000"
    nombre_receptor = "RECEPTOR DESCONOCIDO"
    uso_cfdi_receptor = None

    for elem in root:
        clean_tag = _strip_tag_namespace(elem.tag)
        if clean_tag == "Emisor":
            rfc_emisor = elem.attrib.get("Rfc", elem.attrib.get("rfc", rfc_emisor)).upper()
            nombre_emisor = elem.attrib.get("Nombre", elem.attrib.get("nombre", nombre_emisor))
            regimen_fiscal_emisor = elem.attrib.get("RegimenFiscal", elem.attrib.get("regimenFiscal"))
        elif clean_tag == "Receptor":
            rfc_receptor = elem.attrib.get("Rfc", elem.attrib.get("rfc", rfc_receptor)).upper()
            nombre_receptor = elem.attrib.get("Nombre", elem.attrib.get("nombre", nombre_receptor))
            uso_cfdi_receptor = elem.attrib.get("UsoCFDI", elem.attrib.get("usoCFDI"))

    # Conceptos and taxes (prefer document-level Impuestos to avoid double-counting)
    conceptos_rows: List[ConceptoRow] = []
    doc_impuestos_rows: List[ImpuestoRow] = []
    concepto_impuestos_rows: List[ImpuestoRow] = []

    def _parse_impuesto_node(node: ET.Element, tipo: str, default_imp: str, default_tasa: float) -> ImpuestoRow:
        return ImpuestoRow(
            uuid=uuid,
            tipo=tipo,
            base=float(node.attrib.get("Base", "0.0") or 0.0),
            impuesto=node.attrib.get("Impuesto", default_imp),
            tipo_factor=node.attrib.get("TipoFactor", "Tasa"),
            tasa_o_cuota=float(node.attrib.get("TasaOCuota", str(default_tasa)) or default_tasa),
            importe=float(node.attrib.get("Importe", "0.0") or 0.0),
        )

    for child in root:
        if _strip_tag_namespace(child.tag) == "Impuestos":
            for node in child.iter():
                nt = _strip_tag_namespace(node.tag)
                if nt == "Traslado" and ("Base" in node.attrib or "Importe" in node.attrib):
                    doc_impuestos_rows.append(_parse_impuesto_node(node, "TRASLADO", "002", 0.16))
                elif nt == "Retencion" and ("Base" in node.attrib or "Importe" in node.attrib):
                    doc_impuestos_rows.append(_parse_impuesto_node(node, "RETENCION", "001", 0.0))

    for elem in root.iter():
        clean_tag = _strip_tag_namespace(elem.tag)
        if clean_tag == "Concepto":
            cant = float(elem.attrib.get("Cantidad", elem.attrib.get("cantidad", "1.0")) or 1.0)
            val_unit = float(elem.attrib.get("ValorUnitario", elem.attrib.get("valorUnitario", "0.0")) or 0.0)
            imp = float(elem.attrib.get("Importe", elem.attrib.get("importe", str(cant * val_unit))) or 0.0)
            desc = float(elem.attrib.get("Descuento", elem.attrib.get("descuento", "0.0")) or 0.0)

            c_row = ConceptoRow(
                uuid=uuid,
                clave_prod_serv=elem.attrib.get("ClaveProdServ", elem.attrib.get("claveProdServ", "01010101")),
                no_identificacion=elem.attrib.get("NoIdentificacion", elem.attrib.get("noIdentificacion")),
                cantidad=cant,
                clave_unidad=elem.attrib.get("ClaveUnidad", elem.attrib.get("claveUnidad", "H87")),
                unidad=elem.attrib.get("Unidad", elem.attrib.get("unidad")),
                descripcion=elem.attrib.get("Descripcion", elem.attrib.get("descripcion", "")),
                valor_unitario=val_unit,
                importe=imp,
                descuento=desc,
                objeto_imp=elem.attrib.get("ObjetoImp", elem.attrib.get("objetoImp")),
            )
            conceptos_rows.append(c_row)
            for node in elem.iter():
                nt = _strip_tag_namespace(node.tag)
                if nt == "Traslado" and "Base" in node.attrib:
                    concepto_impuestos_rows.append(_parse_impuesto_node(node, "TRASLADO", "002", 0.16))
                elif nt == "Retencion" and "Base" in node.attrib:
                    concepto_impuestos_rows.append(_parse_impuesto_node(node, "RETENCION", "001", 0.0))

    impuestos_rows = doc_impuestos_rows if doc_impuestos_rows else concepto_impuestos_rows
    total_trasladados = sum(r.importe for r in impuestos_rows if r.tipo == "TRASLADO")
    total_retenidos = sum(r.importe for r in impuestos_rows if r.tipo == "RETENCION")

    comprobante_row = ComprobanteRow(
        uuid=uuid,
        version=version,
        fecha=fecha_raw,
        año=año,
        mes=mes,
        dia=dia,
        tipo_de_comprobante=tipo_de_comprobante,
        metodo_pago=metodo_pago,
        forma_pago=forma_pago,
        moneda=moneda,
        tipo_cambio=tipo_cambio,
        subtotal=subtotal,
        descuento=descuento,
        total=total,
        rfc_emisor=rfc_emisor,
        nombre_emisor=nombre_emisor,
        regimen_fiscal_emisor=regimen_fiscal_emisor,
        rfc_receptor=rfc_receptor,
        nombre_receptor=nombre_receptor,
        uso_cfdi_receptor=uso_cfdi_receptor,
        total_impuestos_trasladados=total_trasladados,
        total_impuestos_retenidos=total_retenidos,
    )

    return comprobante_row, conceptos_rows, impuestos_rows
