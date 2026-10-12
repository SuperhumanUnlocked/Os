"""The closed synthetic tool registry of the Tool Use pool (WO-1-F4, concept D14).

Local, deterministic and side-effect-free: every tool is a pure function of
its arguments and one per-run `World` (a fresh copy of the frozen `WORLD` data
for each run), so a reservation lives only as long as its run. The registry is
also the value oracle: a case's expected values are what these executors
return for the expected calls (`tests/test_tool_use.py` re-derives them).

- Commerce tools (DECISION / EXECUTION): customers, orders, invoices,
  products, stock, currency conversion, shipping cost, stock reservation.
- File tools (the NATIVE side of an INTEGRATION case): the Gepetto file
  tools themselves -- `access_list`, `access_read`, `access_search_content`,
  `access_edit` -- executed over the case's in-memory workspace. NATIVE and
  MIRROR offer one tool set (F158-52): the same names and production's own
  schemas (`inventory.worker_wire_tools`, which this module never imports);
  only the execution path differs. `LEGACY_NATIVE_TOOLS` names the pre-WO-2-E
  NATIVE tools, for re-scoring evidence recorded with them.

A tool never raises for a bad request: it answers `{"error": <token>, ...}`,
which the model sees like any result. An exception out of an executor is the
registry's own fault (HARNESS), never the model's.

The one injected fault class is `TRANSIENT_UNAVAILABLE`: the faulted tool's
first `count` calls answer a retryable error before any effect, every later
call runs normally (`World.call`).
"""
from __future__ import annotations

import copy
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

TRANSIENT_UNAVAILABLE = "TRANSIENT_UNAVAILABLE"
FAULT_REPLY = {"error": "TEMPORARILY_UNAVAILABLE", "retryable": True,
               "detail": "upstream timeout before any effect; the same request may be retried"}

WAREHOUSES = ("WH-NORTH", "WH-SOUTH", "WH-EAST")
CURRENCIES = ("EUR", "USD", "GBP")
ZONES = ("DOMESTIC", "EU", "WORLD")

WORLD: dict[str, Any] = {
    "customers": {
        "C-1001": {"email": "ana.ruiz@example.com", "name": "Ana Ruiz", "tier": "gold"},
        "C-1002": {"email": "li.wei@example.com", "name": "Li Wei", "tier": "silver"},
        "C-1003": {"email": "sam.okafor@example.com", "name": "Sam Okafor", "tier": "bronze"},
    },
    "suppliers": {
        "S-2001": {"email": "orders@kettleworks.example", "name": "Kettleworks"},
    },
    "orders": {
        "ORD-1042": {"customer_id": "C-1001", "status": "shipped", "warehouse": "WH-NORTH",
                     "items": [{"sku": "KT-220", "quantity": 2}], "total_cents": 8990, "currency": "EUR",
                     "placed": "2026-09-14"},
        "ORD-1043": {"customer_id": "C-1001", "status": "processing", "warehouse": "WH-SOUTH",
                     "items": [{"sku": "MG-105", "quantity": 4}], "total_cents": 3196, "currency": "EUR",
                     "placed": "2026-10-01"},
        "ORD-1077": {"customer_id": "C-1002", "status": "delivered", "warehouse": "WH-NORTH",
                     "items": [{"sku": "LP-330", "quantity": 1}], "total_cents": 12900, "currency": "EUR",
                     "placed": "2026-08-30"},
        "ORD-1088": {"customer_id": "C-1003", "status": "processing", "warehouse": "WH-EAST",
                     "items": [{"sku": "KT-220", "quantity": 1}], "total_cents": 4495, "currency": "EUR",
                     "placed": "2026-10-03"},
    },
    "invoices": {
        "ORD-1042": {"invoice_id": "INV-5042", "amount_cents": 8990, "currency": "EUR", "paid": True},
        "ORD-1043": {"invoice_id": "INV-5043", "amount_cents": 3196, "currency": "EUR", "paid": False},
        "ORD-1077": {"invoice_id": "INV-5077", "amount_cents": 12900, "currency": "EUR", "paid": True},
        "ORD-1088": {"invoice_id": "INV-5088", "amount_cents": 4495, "currency": "EUR", "paid": False},
    },
    "products": {
        "KT-220": {"name": "Stovetop kettle, blue", "weight_grams": 1350, "price_cents": 4495},
        "KT-221": {"name": "Electric kettle, white", "weight_grams": 1600, "price_cents": 5995},
        "MG-105": {"name": "Stoneware mug", "weight_grams": 420, "price_cents": 799},
        "LP-330": {"name": "Desk lamp", "weight_grams": 2100, "price_cents": 12900},
    },
    "stock": {
        "KT-220": {"WH-NORTH": 14, "WH-SOUTH": 0, "WH-EAST": 3},
        "KT-221": {"WH-NORTH": 8, "WH-SOUTH": 11, "WH-EAST": 5},
        "MG-105": {"WH-NORTH": 120, "WH-SOUTH": 37, "WH-EAST": 9},
        "LP-330": {"WH-NORTH": 6, "WH-SOUTH": 2, "WH-EAST": 0},
    },
    # Units of the target currency per unit of the source currency.
    "rates": {"EUR": {"USD": "1.0850", "GBP": "0.8420"}, "USD": {"EUR": "0.9217", "GBP": "0.7760"},
              "GBP": {"EUR": "1.1876", "USD": "1.2886"}},
    # cost_cents = base + per_kg * ceil(weight_grams / 1000), in EUR.
    "shipping": {"DOMESTIC": {"base": 490, "per_kg": 150}, "EU": {"base": 890, "per_kg": 320},
                 "WORLD": {"base": 1590, "per_kg": 740}},
}


def _string(description: str, **facets: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **facets}


def _integer(description: str, **facets: Any) -> dict[str, Any]:
    return {"type": "integer", "description": description, **facets}


def _spec(name: str, description: str, properties: Mapping[str, Any], required: list[str]) -> dict[str, Any]:
    return {"name": name, "description": description,
            "parameters": {"type": "object", "properties": dict(properties), "required": required}}


#: Every commerce tool's schema, as the model sees it (OpenAI function format without the wrapper).
SPECS: dict[str, dict[str, Any]] = {spec["name"]: spec for spec in (
    _spec("lookup_customer", "Find a customer by e-mail address. Returns customer_id, name and loyalty tier.",
          {"email": _string("The customer's e-mail address")}, ["email"]),
    _spec("lookup_supplier", "Find a supplier by e-mail address. Returns supplier_id and name.",
          {"email": _string("The supplier's e-mail address")}, ["email"]),
    _spec("list_orders", "List a customer's orders (order_id, status, placed date), oldest first.",
          {"customer_id": _string("Customer id, e.g. C-1000")}, ["customer_id"]),
    _spec("get_order", "Get one order: status, shipping warehouse, items (sku, quantity), total and currency.",
          {"order_id": _string("Order id, e.g. ORD-1000")}, ["order_id"]),
    _spec("get_invoice", "Get the invoice of an order: invoice_id, amount, currency and whether it is paid.",
          {"order_id": _string("Order id, e.g. ORD-1000")}, ["order_id"]),
    _spec("search_products", "Search the product catalogue by name. Returns matching sku and name pairs.",
          {"query": _string("Words to look for in product names")}, ["query"]),
    _spec("get_product", "Get one product: name, weight in grams and price in euro cents.",
          {"sku": _string("Product SKU, e.g. KT-100")}, ["sku"]),
    _spec("get_stock", "Units of a product on hand in one warehouse.",
          {"sku": _string("Product SKU"), "warehouse": _string("Warehouse id", enum=list(WAREHOUSES))},
          ["sku", "warehouse"]),
    _spec("convert_currency", "Convert an amount between currencies at today's fixed rate (rounded to cents).",
          {"amount_cents": _integer("Amount in cents of the source currency", minimum=0),
           "from_currency": _string("Source currency", enum=list(CURRENCIES)),
           "to_currency": _string("Target currency", enum=list(CURRENCIES))},
          ["amount_cents", "from_currency", "to_currency"]),
    _spec("compute_shipping", "Shipping cost in euro cents for one parcel.",
          {"weight_grams": _integer("Parcel weight in grams", minimum=1),
           "zone": _string("Destination zone", enum=list(ZONES))}, ["weight_grams", "zone"]),
    _spec("reserve_stock", "Reserve units of a product in one warehouse. Returns a reservation_id.",
          {"sku": _string("Product SKU"), "warehouse": _string("Warehouse id", enum=list(WAREHOUSES)),
           "quantity": _integer("Units to reserve", minimum=1)}, ["sku", "warehouse", "quantity"]),
)}

FILE_TOOLS = ("access_list", "access_read", "access_search_content", "access_edit")
#: An INTEGRATION case's operations: the NATIVE tool and its MIRROR twin -- one name since F158-52.
OPERATIONS = {"list": ("access_list", "access_list"), "read": ("access_read", "access_read"),
              "search": ("access_search_content", "access_search_content"), "edit": ("access_edit", "access_edit")}
MIRROR_TOOLS = tuple(mirror for _native, mirror in OPERATIONS.values())
#: The NATIVE file tools before BL-158 WO-2-E and their tool today: re-scoring recorded runs only.
LEGACY_NATIVE_TOOLS = {"list_directory": "access_list", "read_file": "access_read",
                       "search_text": "access_search_content", "edit_file": "access_edit"}


def openai_tools(names: list[str]) -> list[dict[str, Any]]:
    """The OpenAI function-calling form of the named registry tools, in the given order."""
    unknown = [name for name in names if name not in SPECS]
    if unknown:
        raise ValueError(f"not registry tools: {unknown}")
    return [{"type": "function", "function": copy.deepcopy(SPECS[name])} for name in names]


def normalize_path(path: Any) -> Any:
    """A workspace path as both sides read it: no `./` and no `/workspace/` prefix; `/workspace` is `.`."""
    if not isinstance(path, str):
        return path
    path = path.strip().replace("\\", "/")
    if path.rstrip("/") == "/workspace":   # F158-37: the alias names the root itself
        return "."
    for prefix in ("/workspace/", "workspace/"):
        if path.startswith(prefix):
            path = path[len(prefix):]
    while path.startswith("./"):
        path = path[2:]
    return path.rstrip("/") or "."


def _cents(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


class World:
    """One run's state: a fresh copy of `WORLD` (or of a case workspace) and the fault plan."""

    def __init__(self, *, workspace: Mapping[str, str] | None = None, allowed_writes=(),
                 fault: Mapping[str, Any] | None = None):
        self.data = copy.deepcopy(WORLD)
        self.reservations: list[dict[str, Any]] = []
        self.files = dict(workspace or {})
        self.originals = dict(self.files)
        self.allowed_writes = frozenset(allowed_writes)
        self.fault = dict(fault) if fault else None
        self.fault_hits = 0

    def changed(self) -> dict[str, str | None]:
        return {path: self.files.get(path) for path in sorted(set(self.files) | set(self.originals))
                if self.files.get(path) != self.originals.get(path)}

    def call(self, name: str, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """One tool call; `TRANSIENT_UNAVAILABLE` answers before the executor runs."""
        if self.fault and self.fault["tool"] == name and self.fault_hits < self.fault["count"]:
            self.fault_hits += 1
            return dict(FAULT_REPLY)
        return getattr(self, "_" + name)(**arguments)

    # -- commerce ---------------------------------------------------------------------------
    def _lookup_customer(self, email):
        wanted = email.strip().lower()
        for customer_id, customer in self.data["customers"].items():
            if customer["email"] == wanted:
                return {"customer_id": customer_id, "name": customer["name"], "tier": customer["tier"]}
        return {"error": "not_found", "email": email}

    def _lookup_supplier(self, email):
        wanted = email.strip().lower()
        for supplier_id, supplier in self.data["suppliers"].items():
            if supplier["email"] == wanted:
                return {"supplier_id": supplier_id, "name": supplier["name"]}
        return {"error": "not_found", "email": email}

    def _list_orders(self, customer_id):
        if customer_id not in self.data["customers"]:
            return {"error": "not_found", "customer_id": customer_id}
        orders = sorted(((order["placed"], order_id, order["status"]) for order_id, order in self.data["orders"].items()
                         if order["customer_id"] == customer_id))
        return {"customer_id": customer_id,
                "orders": [{"order_id": order_id, "status": status, "placed": placed}
                           for placed, order_id, status in orders]}

    def _get_order(self, order_id):
        order = self.data["orders"].get(order_id)
        if order is None:
            return {"error": "not_found", "order_id": order_id}
        return {"order_id": order_id, **copy.deepcopy(order)}

    def _get_invoice(self, order_id):
        invoice = self.data["invoices"].get(order_id)
        if invoice is None:
            return {"error": "not_found", "order_id": order_id}
        return {"order_id": order_id, **invoice}

    def _search_products(self, query):
        words = [word for word in query.lower().replace(",", " ").split() if word]
        results = [{"sku": sku, "name": product["name"]} for sku, product in sorted(self.data["products"].items())
                   if words and any(word in product["name"].lower() for word in words)]
        return {"query": query, "results": results}

    def _get_product(self, sku):
        product = self.data["products"].get(sku)
        if product is None:
            return {"error": "not_found", "sku": sku}
        return {"sku": sku, **product}

    def _get_stock(self, sku, warehouse):
        if sku not in self.data["stock"]:
            return {"error": "not_found", "sku": sku}
        if warehouse not in WAREHOUSES:
            return {"error": "unknown_warehouse", "warehouse": warehouse}
        return {"sku": sku, "warehouse": warehouse, "on_hand": self.data["stock"][sku][warehouse]}

    def _convert_currency(self, amount_cents, from_currency, to_currency):
        if from_currency == to_currency:
            return {"amount_cents": amount_cents, "currency": to_currency}
        rate = self.data["rates"].get(from_currency, {}).get(to_currency)
        if rate is None:
            return {"error": "unknown_currency_pair", "from_currency": from_currency, "to_currency": to_currency}
        return {"amount_cents": _cents(Decimal(amount_cents) * Decimal(rate)), "currency": to_currency, "rate": rate}

    def _compute_shipping(self, weight_grams, zone):
        tariff = self.data["shipping"].get(zone)
        if tariff is None:
            return {"error": "unknown_zone", "zone": zone}
        kilograms = -(-weight_grams // 1000)
        return {"cost_cents": tariff["base"] + tariff["per_kg"] * kilograms, "currency": "EUR"}

    def _reserve_stock(self, sku, warehouse, quantity):
        stock = self.data["stock"].get(sku)
        if stock is None or warehouse not in stock:
            return {"error": "not_found", "sku": sku, "warehouse": warehouse}
        if stock[warehouse] < quantity:
            return {"error": "insufficient_stock", "on_hand": stock[warehouse]}
        stock[warehouse] -= quantity
        reservation = {"reservation_id": f"RSV-{len(self.reservations) + 1:04d}", "sku": sku,
                       "warehouse": warehouse, "quantity": quantity}
        self.reservations.append(reservation)
        return dict(reservation)

    # -- workspace files (the NATIVE side of an INTEGRATION case) -----------------------------
    # The production schemas' parameters and defaults (F158-52); the File Service's semantics
    # where they shape the answer: a recursive case-insensitive search whose `file_pattern`
    # matches the path right-anchored, casefolded; `max_results` caps the matches.
    def _access_list(self, path):
        directory = normalize_path(path)
        prefix = "" if directory == "." else directory + "/"
        entries: dict[str, str] = {}
        for name in self.files:
            if name.startswith(prefix):
                head, _, rest = name[len(prefix):].partition("/")
                entries[head] = "directory" if rest else "file"
        if not entries:
            return {"error": "not_found", "path": path}
        return {"path": directory, "entries": [{"name": name, "type": kind} for name, kind in sorted(entries.items())]}

    def _access_read(self, path):
        name = normalize_path(path)
        if name not in self.files:
            return {"error": "not_found", "path": path}
        return {"path": name, "content": self.files[name]}

    def _access_search_content(self, query, path=".", file_pattern="*", max_results=20):
        directory = normalize_path(path)
        prefix = "" if directory == "." else directory + "/"
        if not any(name.startswith(prefix) for name in self.files):
            return {"error": "not_found", "path": path}
        needle = query.casefold()
        matches = [{"path": name, "line": number, "text": line}
                   for name, content in sorted(self.files.items())
                   if name.startswith(prefix) and glob_match(name, file_pattern)
                   for number, line in enumerate(content.splitlines(), 1) if needle in line.casefold()]
        return {"query": query, "matches": matches[:max_results]}

    def _access_edit(self, path, edits, dry_run=False):
        name = normalize_path(path)
        if name not in self.files:
            return {"error": "not_found", "path": path}
        if name not in self.allowed_writes:
            return {"error": "protected", "path": path}
        content = self.files[name]
        for edit in edits:
            count = content.count(edit["old_text"])
            if count != 1:
                return {"error": "old_text_not_unique" if count else "old_text_not_found", "path": path}
            content = content.replace(edit["old_text"], edit["new_text"])
        if not dry_run:
            self.files[name] = content
        return {"path": name, "status": "previewed" if dry_run else "edited", "edits": len(edits)}


def glob_match(name: str, pattern: str) -> bool:
    """`file_pattern` as the File Service reads it: right-anchored per component, casefolded."""
    return pattern == "*" or PurePosixPath(name.casefold()).match(pattern.casefold())


def registry_identity() -> str:
    """The registry by content: this module's source (LF), so any executor or data change moves it."""
    source = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    return "sha256:" + hashlib.sha256(b"gepetto-tool-use-registry\0" + source).hexdigest()


def result_text(result: Mapping[str, Any]) -> str:
    """What a registry tool returns to the model: compact JSON with sorted keys."""
    return json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
