"""Declared IFC single values and simple quantities. Never infer units from names."""
from fractions import Fraction
from math import isfinite

from .units import number_text

# SI unit, symbol, prefix exponent, normalized unit
DIMENSIONS = {
    "LENGTHUNIT": ("METRE", "m", 1, "m"),
    "AREAUNIT": ("SQUARE_METRE", "m²", 2, "m²"),
    "VOLUMEUNIT": ("CUBIC_METRE", "m³", 3, "m³"),
    "MASSUNIT": ("GRAM", "g", 1, "kg"),
    "TIMEUNIT": ("SECOND", "s", 1, "s"),
}
PREFIX = {None: ("", 0), "MILLI": ("m", -3), "CENTI": ("c", -2), "DECI": ("d", -1),
          "KILO": ("k", 3), "MICRO": ("µ", -6), "NANO": ("n", -9), "MEGA": ("M", 6)}
KINDS = {"Ifc"+name.title()+"Measure": name+"UNIT" for name in ("LENGTH","AREA","VOLUME","MASS","TIME")}
KINDS.update(IfcPositiveLengthMeasure="LENGTHUNIT", IfcNonNegativeLengthMeasure="LENGTHUNIT")
QUANTITIES = {k.replace("Measure","").replace("Ifc","IfcQuantity"): v for k,v in KINDS.items()}
QUANTITIES["IfcQuantityWeight"] = "MASSUNIT"


def _measure(prop, raw, units):
    if type(raw) not in (int, float) or not isfinite(raw):
        return
    explicit = getattr(prop, "Unit", None)
    dimension = QUANTITIES.get(prop.is_a())
    if prop.is_a("IfcPropertySingleValue") and prop.NominalValue is not None:
        kind = prop.NominalValue.is_a()
        dimension = KINDS.get(kind)
        if kind in ("IfcReal","IfcInteger") and explicit:
            dimension = getattr(explicit,"UnitType",None)
    if dimension not in DIMENSIONS:
        return
    candidates = [u for u in units if getattr(u, "UnitType", None) == dimension]
    unit = explicit or (candidates[0] if len(candidates)==1 else None)
    meta = dict(raw=raw, dimension=dimension, origin="property" if explicit else "project" if unit else "unknown")
    if not unit:
        return dict(meta, problem="ambiguous" if candidates else "missing")
    name, symbol, power, base_unit = DIMENSIONS[dimension]
    meta.update(step_id=unit.id(), name=getattr(unit,"Name",None), prefix=getattr(unit,"Prefix",None))
    if (not unit.is_a("IfcSIUnit") or unit.UnitType!=dimension or unit.Name!=name or unit.Prefix not in PREFIX):
        return dict(meta, problem="unsupported")
    prefix, exponent = PREFIX[unit.Prefix]
    scale = Fraction(10)**(power*exponent - (3 if dimension=="MASSUNIT" else 0))
    return dict(meta, symbol=prefix+symbol, base_unit=base_unit, base=number_text(Fraction(str(raw))*scale))


def extractor(model, summary):
    projects = model.by_type("IfcProject")
    assignment = projects[0].UnitsInContext if len(projects)==1 else None
    units = assignment.Units if assignment else ()
    def read(psets):
        result = {}
        for group, values in psets.items():
            if not isinstance(values,dict) or not values.get("id"):
                continue
            entity = model.by_id(values["id"])
            props = getattr(entity,"HasProperties",()) or getattr(entity,"Quantities",()) or ()
            for prop in props:
                if prop.Name=="id" or prop.Name not in values:
                    continue
                meta = _measure(prop, values[prop.Name], units)
                if meta:
                    result.setdefault(group,{})[prop.Name] = meta
                    summary["total"] += 1
                    summary["unknown"] += int("problem" in meta)
        return result
    return read


def difference(a,b):
    detail = dict(before_unit=a.get("symbol","?"), after_unit=b.get("symbol","?"))
    if a["dimension"]!=b["dimension"]:
        return dict(detail,status="dimension",label="Разные размерности")
    if "base" not in a or "base" not in b:
        return dict(detail,status="unknown",label="Единицы не определены")
    delta = Fraction(b["base"])-Fraction(a["base"])
    unit = a["base_unit"]
    value = number_text(delta)
    return dict(detail,status="changed" if delta else "equal",delta=value,unit=unit,
                label=f"Δ {value} {unit}" if delta else "Величина совпадает")
