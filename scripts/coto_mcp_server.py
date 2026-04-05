#!/usr/bin/env python3
from __future__ import annotations

import http.cookiejar
import json
import os
import pathlib
import random
import sys
import traceback
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE_DIR = PLUGIN_ROOT / ".state"
CONFIG_DIR = PLUGIN_ROOT / "config"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "credentials.json"
CONFIG_EXAMPLE_PATH = CONFIG_DIR / "credentials.example.json"
CONFIG_ENV_VAR = "COTO_DIGITAL_CONFIG"
COOKIE_JAR_PATH = STATE_DIR / "cookies.txt"
SESSION_STATE_PATH = STATE_DIR / "session.json"

BASE_SITE = "https://www.cotodigital.com.ar"
BASE_REST = f"{BASE_SITE}/rest/model"
CONSTRUCTOR_BASE = "https://ac.cnstrc.com"
CONSTRUCTOR_KEY = "key_r6xzz4IAoTWcipni"
DEFAULT_STORE_ID = "200"
DEFAULT_RESULTS = 10
USER_AGENT = "Mozilla/5.0 (Codex Coto Digital Plugin)"
MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_VERSION = "0.2.0"

SESSION_CONFIRMATION_PATH = "/atg/rest/SessionConfirmationActor/getSessionConfirmationNumber"
PROFILE_INIT_PATH = "/atg/actors/cProfileActor/init"
PROFILE_SUMMARY_PATH = "/atg/actors/cProfileActor/summary"
PROFILE_LOGIN_PATH = "/atg/actors/cProfileActor/login"
PROFILE_LOGOUT_PATH = "/atg/actors/cProfileActor/logout"
ADDRESS_LIST_PATH = "/atg/actors/cProfileActor/getDireccionesEntrega"
PICKUP_BRANCHES_PATH = "/atg/actors/cCarritoActor/getSucursalesPickUp"
PICKUP_SET_PATH = "/atg/actors/cProfileActor/agregarSucursalParaPickUp"
ORDER_CART_PATH = "/atg/actors/cCarritoActor/getCarrito"
ORDER_ADD_REMOVE_PATH = "/atg/actors/cCarritoActor/addOrRemoveItemToOrderV2"
ORDER_CLEAR_PATH = "/atg/actors/cCarritoActor/limpiarCarrito"
ORDER_VALIDATE_PATH = "/atg/actors/cvActor/validarCarritoPreCheckout"
ORDER_SLOTS_PATH = "/atg/actors/cvActor/getGrillaCupos"


def ensure_state_dir() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)


def json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False)


def merge_query(url: str, params: dict[str, Any]) -> str:
    parsed = urllib.parse.urlsplit(url)
    current = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    query = dict(current)
    for key, value in params.items():
        if value is None:
            continue
        query[key] = str(value)
    return urllib.parse.urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            urllib.parse.urlencode(query, doseq=True),
            parsed.fragment,
        )
    )


def mask_login(login: str | None) -> str | None:
    if not login:
        return None
    if "@" in login:
        local, domain = login.split("@", 1)
        visible = local[:2]
        masked_local = visible + ("*" * max(1, len(local) - len(visible)))
        return f"{masked_local}@{domain}"
    if len(login) <= 2:
        return "*" * len(login)
    return login[:2] + ("*" * (len(login) - 2))


class CotoClient:
    def __init__(self) -> None:
        ensure_state_dir()
        self.state = self._load_state()
        self.cookie_jar = http.cookiejar.MozillaCookieJar(str(COOKIE_JAR_PATH))
        if COOKIE_JAR_PATH.exists():
            self.cookie_jar.load(ignore_discard=True, ignore_expires=True)
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookie_jar))
        self._ensure_constructor_ids()

    def _load_state(self) -> dict[str, Any]:
        if not SESSION_STATE_PATH.exists():
            return {}
        with SESSION_STATE_PATH.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def _save_state(self) -> None:
        ensure_state_dir()
        with SESSION_STATE_PATH.open("w", encoding="utf-8") as handle:
            json.dump(self.state, handle, indent=2, ensure_ascii=False)
            handle.write("\n")

    def _save_cookies(self) -> None:
        ensure_state_dir()
        self.cookie_jar.save(ignore_discard=True, ignore_expires=True)

    def _config_path(self) -> pathlib.Path:
        raw_path = os.environ.get(CONFIG_ENV_VAR)
        if raw_path:
            path = pathlib.Path(raw_path).expanduser()
            if not path.is_absolute():
                path = (PLUGIN_ROOT / path).resolve()
            return path
        return DEFAULT_CONFIG_PATH

    def _load_credentials_from_config(self) -> tuple[str, str, pathlib.Path]:
        path = self._config_path()
        if not path.exists():
            raise RuntimeError(
                "No existe el archivo de configuracion para Coto Digital. "
                f"Esperaba encontrarlo en {path}. Copia {CONFIG_EXAMPLE_PATH} a {path} "
                "y completa login + password."
            )

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"El archivo de configuracion {path} no es JSON valido: {exc.msg}.") from exc

        if not isinstance(raw, dict):
            raise RuntimeError(f"El archivo de configuracion {path} debe ser un objeto JSON.")

        login = raw.get("login") or raw.get("email")
        password = raw.get("password")

        if not isinstance(login, str) or not login.strip():
            raise RuntimeError(f"El archivo de configuracion {path} debe incluir 'login' o 'email'.")
        if not isinstance(password, str) or not password.strip():
            raise RuntimeError(f"El archivo de configuracion {path} debe incluir 'password'.")

        return login.strip(), password, path

    def config_status(self) -> dict[str, Any]:
        path = self._config_path()
        status = {
            "configured": False,
            "config_path": str(path),
            "example_path": str(CONFIG_EXAMPLE_PATH),
            "login": None,
            "errors": [],
        }

        if not path.exists():
            status["errors"].append(
                "No existe el archivo de configuracion. "
                f"Crea {path} a partir de {CONFIG_EXAMPLE_PATH}."
            )
            return status

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            status["errors"].append(f"JSON invalido en {path}: {exc.msg}.")
            return status

        if not isinstance(raw, dict):
            status["errors"].append(f"El archivo {path} debe contener un objeto JSON.")
            return status

        login = raw.get("login") or raw.get("email")
        password = raw.get("password")

        if not isinstance(login, str) or not login.strip():
            status["errors"].append("Falta 'login' o 'email'.")
        if not isinstance(password, str) or not password.strip():
            status["errors"].append("Falta 'password'.")

        status["configured"] = not status["errors"]
        status["login"] = mask_login(login.strip()) if isinstance(login, str) and login.strip() else None
        return status

    def _ensure_constructor_ids(self) -> None:
        changed = False
        if not self.state.get("constructor_client_id"):
            self.state["constructor_client_id"] = f"codex-{random.randrange(10**10, 10**11)}"
            changed = True
        if not self.state.get("constructor_session_id"):
            self.state["constructor_session_id"] = str(random.randrange(10**15, 10**16))
            changed = True
        if changed:
            self._save_state()

    def _base_headers(self, *, json_request: bool = False) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": USER_AGENT,
        }
        if json_request:
            headers["Content-Type"] = "application/json"
        return headers

    def _build_atg_url(self, path: str, params: dict[str, Any] | None = None) -> str:
        normalized = path.rstrip("?")
        url = normalized if normalized.startswith("http") else f"{BASE_REST}{normalized}"
        token = self.ensure_session_confirmation()
        final_params = {"pushSite": "CotoDigital", "_dynSessConf": token}
        if params:
            final_params.update(params)
        return merge_query(url, final_params)

    def ensure_session_confirmation(self, *, force: bool = False) -> str:
        if not force and self.state.get("session_confirmation"):
            return str(self.state["session_confirmation"])
        payload = self._request_json("GET", f"{BASE_REST}{SESSION_CONFIRMATION_PATH}")
        token = payload.get("sessionConfirmationNumber")
        if token is None:
            raise RuntimeError("No se pudo obtener _dynSessConf desde SessionConfirmationActor.")
        self.state["session_confirmation"] = str(token)
        self._save_state()
        return str(token)

    def _request(
        self,
        method: str,
        url: str,
        *,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        retry_on_409: bool = False,
    ) -> tuple[int, dict[str, str], str]:
        request_headers = headers or self._base_headers(json_request=payload is not None)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=data, headers=request_headers, method=method.upper())

        try:
            with self.opener.open(request, timeout=30) as response:
                status = response.getcode()
                body = response.read().decode("utf-8", errors="replace")
                response_headers = dict(response.headers.items())
        except urllib.error.HTTPError as exc:
            status = exc.code
            body = exc.read().decode("utf-8", errors="replace")
            response_headers = dict(exc.headers.items())
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Fallo de red contra Coto Digital: {exc}") from exc

        self._save_cookies()

        if retry_on_409 and status == 409:
            self.ensure_session_confirmation(force=True)
            refreshed_url = merge_query(url, {"_dynSessConf": self.state.get("session_confirmation")})
            return self._request(
                method,
                refreshed_url,
                payload=payload,
                headers=request_headers,
                retry_on_409=False,
            )

        return status, response_headers, body

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        payload: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        retry_on_409: bool = False,
    ) -> dict[str, Any]:
        status, _, body = self._request(
            method,
            url,
            payload=payload,
            headers=headers,
            retry_on_409=retry_on_409,
        )
        if not body.strip():
            return {"status": status}
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Respuesta no JSON de Coto Digital ({status}): {body[:240]}") from exc

    def _atg_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = self._build_atg_url(path, params)
        return self._request_json(method, url, payload=payload, retry_on_409=True)

    def session_status(self) -> dict[str, Any]:
        payload = self._atg_json("GET", PROFILE_INIT_PATH)
        security_status = int(payload.get("securityStatus") or 0)
        return {
            "logged_in": security_status > 2,
            "guest_session": security_status <= 2,
            "security_status": security_status,
            "id_cliente": payload.get("idCliente"),
            "order_id": payload.get("orderId"),
            "raw": payload,
        }

    def login(self) -> dict[str, Any]:
        login, password, config_path = self._load_credentials_from_config()
        payload = self._atg_json(
            "POST",
            PROFILE_LOGIN_PATH,
            payload={"login": login, "password": password, "IsAngular": True},
        )
        ok = str(payload.get("codigoError")) == "0"
        status = self.session_status()
        return {
            "ok": ok,
            "message": None if ok else "Credenciales invalidas o login rechazado por Coto Digital.",
            "config_path": str(config_path),
            "configured_login": mask_login(login),
            "login_response": payload,
            "session": status,
        }

    def logout(self) -> dict[str, Any]:
        try:
            response = self._atg_json("POST", PROFILE_LOGOUT_PATH, payload={})
        except Exception as exc:  # pragma: no cover
            response = {"warning": str(exc)}
        self.state.pop("session_confirmation", None)
        self.cookie_jar.clear()
        self._save_state()
        self._save_cookies()
        return {"ok": True, "logout_response": response}

    def search_products(self, query: str, limit: int = DEFAULT_RESULTS, store_id: str = DEFAULT_STORE_ID) -> dict[str, Any]:
        limit = max(1, min(int(limit), 50))
        url = (
            f"{CONSTRUCTOR_BASE}/search/{urllib.parse.quote(query)}?"
            + urllib.parse.urlencode(
                {
                    "key": CONSTRUCTOR_KEY,
                    "i": self.state["constructor_client_id"],
                    "s": self.state["constructor_session_id"],
                    "c": "codex-coto-digital",
                    "num_results_per_page": limit,
                }
            )
        )
        payload = self._request_json("GET", url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
        products: list[dict[str, Any]] = []
        for item in payload.get("response", {}).get("results", []):
            data = item.get("data", {})
            price_entries = data.get("price") or []
            selected_price = next((entry for entry in price_entries if entry.get("store") == store_id), None)
            if selected_price is None and price_entries:
                selected_price = price_entries[0]
            products.append(
                {
                    "product_id": data.get("id"),
                    "sku_id": data.get("sku_id"),
                    "name": data.get("sku_display_name") or data.get("sku_description"),
                    "brand": data.get("product_brand"),
                    "selected_store_id": store_id,
                    "available_in_selected_store": store_id in (data.get("store_availability") or []),
                    "selected_price": selected_price,
                    "list_price": data.get("product_list_price"),
                    "unit": data.get("product_unit_of_measure"),
                    "format": data.get("product_format"),
                    "format_quantity": data.get("product_format_quantity"),
                    "minimum_quantity": data.get("product_minimum_quantity"),
                    "quantity_step": data.get("product_quantity_step"),
                    "weighable": bool(data.get("product_weighable")),
                    "discounts": data.get("discounts") or [],
                    "sale_type": data.get("sale_type") or [],
                    "image_url": data.get("image_url") or data.get("product_large_image_url"),
                    "url_path": data.get("url"),
                }
            )
        return {
            "query": query,
            "store_id": store_id,
            "count": len(products),
            "products": products,
        }

    def _cart_summary(self, payload: dict[str, Any]) -> dict[str, Any]:
        output = payload.get("output") or {}
        raw_items = output.get("productoItems") or {}
        error = payload.get("error") or {}
        items: list[dict[str, Any]] = []
        if isinstance(raw_items, dict):
            for value in raw_items.values():
                commerce_item = value.get("commerceItem") or {}
                product = value.get("producto") or {}
                auxiliary_data = commerce_item.get("auxiliaryData") or {}
                catalog_ref = auxiliary_data.get("catalogRef") or {}
                price_info = commerce_item.get("priceInfo") or {}
                items.append(
                    {
                        "commerce_item_id": commerce_item.get("id"),
                        "product_id": commerce_item.get("productId"),
                        "sku_id": catalog_ref.get("repositoryId"),
                        "name": commerce_item.get("productDisplayName"),
                        "quantity": commerce_item.get("quantity"),
                        "list_price": price_info.get("listPrice"),
                        "amount": price_info.get("amount"),
                        "group": (product.get("tipoGrupo") or {}).get("descripcion"),
                        "pickup_branch_id": (product.get("tipoGrupo") or {}).get("sucursalPickUp")
                        or value.get("sucursalPickup"),
                        "weighable": ((product.get("unidad") or {}).get("esPesable")),
                    }
                )
        return {
            "codigoError": payload.get("codigoError"),
            "mensajeError": payload.get("mensajeError"),
            "requires_login": error.get("messageCode") == "USER_NOT_AUTHENTICATED",
            "cart_id": output.get("id"),
            "state": output.get("estado"),
            "total_items": output.get("totalCarro"),
            "total_amount": output.get("montoTotal"),
            "selected_address": output.get("domicilioSeleccionado"),
            "items": items,
            "raw": payload,
        }

    def get_cart(self) -> dict[str, Any]:
        payload = self._atg_json("GET", ORDER_CART_PATH, params={"grp": 0})
        return self._cart_summary(payload)

    def add_to_cart(
        self,
        sku_id: str,
        product_id: str,
        quantity: float = 1,
        pickup_branch_id: str | None = None,
        cambia_suc: bool = True,
    ) -> dict[str, Any]:
        action = self._atg_json(
            "POST",
            ORDER_ADD_REMOVE_PATH,
            payload={
                "skuId": sku_id,
                "quantity": quantity,
                "prodId": product_id,
                "sucPickUp": pickup_branch_id,
                "cambiaSuc": "true" if cambia_suc else "false",
            },
        )
        return {"action_response": action, "cart": self.get_cart()}

    def clear_cart(self) -> dict[str, Any]:
        action = self._atg_json("POST", ORDER_CLEAR_PATH, payload={})
        return {"action_response": action, "cart": self.get_cart()}

    def list_delivery_options(self) -> dict[str, Any]:
        payload = self._atg_json("GET", ADDRESS_LIST_PATH)
        return {
            "codigoError": payload.get("codigoError"),
            "default_shipping_address_id": payload.get("defaultShippingAddressId"),
            "pickup_enabled": payload.get("habilitadoPickUp"),
            "addresses": payload.get("domicilios") or [],
            "pickup_options": payload.get("domiciliosPickUp") or [],
            "raw": payload,
        }

    def get_delivery_slots(self, address_id: str) -> dict[str, Any]:
        payload = self._atg_json("GET", ORDER_SLOTS_PATH, params={"idDomicilio": address_id})
        return {"address_id": address_id, "raw": payload}

    def list_pickup_branches(self) -> dict[str, Any]:
        payload = self._atg_json("GET", PICKUP_BRANCHES_PATH)
        return {"raw": payload}

    def set_pickup_branch(self, branch_id: str) -> dict[str, Any]:
        payload = self._atg_json("POST", PICKUP_SET_PATH, payload={"idSucursal": branch_id})
        return {"branch_id": branch_id, "raw": payload}

    def precheckout_validate(self) -> dict[str, Any]:
        payload = self._atg_json("GET", ORDER_VALIDATE_PATH)
        return {"raw": payload}


TOOLS = [
    {
        "name": "coto_config_status",
        "description": "Valida si existe el archivo local de configuracion de Coto Digital sin exponer la password.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_search_products",
        "description": "Busca productos del catalogo publico de Coto Digital y devuelve product_id + sku_id listos para operar el carrito.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "store_id": {"type": "string", "default": DEFAULT_STORE_ID},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "coto_login",
        "description": "Inicia sesion en Coto Digital usando las credenciales guardadas en el archivo local de configuracion.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_logout",
        "description": "Cierra la sesion local persistida por el plugin y limpia las cookies guardadas.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_session_status",
        "description": "Devuelve si la sesion actual de Coto esta logueada y expone el order_id actual.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_get_cart",
        "description": "Lee el carrito actual del usuario autenticado y devuelve un resumen con items.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_add_to_cart",
        "description": "Agrega un item al carrito usando product_id y sku_id obtenidos desde la busqueda.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sku_id": {"type": "string", "minLength": 1},
                "product_id": {"type": "string", "minLength": 1},
                "quantity": {"type": "number", "default": 1},
                "pickup_branch_id": {"type": "string"},
                "cambia_suc": {"type": "boolean", "default": True},
            },
            "required": ["sku_id", "product_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "coto_clear_cart",
        "description": "Vacia el carrito completo del usuario autenticado.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_list_delivery_options",
        "description": "Lista domicilios y opciones pickup disponibles para la cuenta autenticada.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_get_delivery_slots",
        "description": "Consulta horarios y cupos de entrega para un domicilio especifico.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "address_id": {"type": "string", "minLength": 1}
            },
            "required": ["address_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "coto_list_pickup_branches",
        "description": "Lista las sucursales pickup disponibles para la cuenta actual.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "coto_set_pickup_branch",
        "description": "Selecciona una sucursal pickup por idSucursal para la sesion actual.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "branch_id": {"type": "string", "minLength": 1}
            },
            "required": ["branch_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "coto_precheckout_validate",
        "description": "Valida el estado del carrito antes del pre-checkout.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


TOOL_DISPATCH = {
    "coto_config_status": lambda client, args: client.config_status(),
    "coto_search_products": lambda client, args: client.search_products(**args),
    "coto_login": lambda client, args: client.login(),
    "coto_logout": lambda client, args: client.logout(),
    "coto_session_status": lambda client, args: client.session_status(),
    "coto_get_cart": lambda client, args: client.get_cart(),
    "coto_add_to_cart": lambda client, args: client.add_to_cart(**args),
    "coto_clear_cart": lambda client, args: client.clear_cart(),
    "coto_list_delivery_options": lambda client, args: client.list_delivery_options(),
    "coto_get_delivery_slots": lambda client, args: client.get_delivery_slots(**args),
    "coto_list_pickup_branches": lambda client, args: client.list_pickup_branches(),
    "coto_set_pickup_branch": lambda client, args: client.set_pickup_branch(**args),
    "coto_precheckout_validate": lambda client, args: client.precheckout_validate(),
}


def write_message(payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


def read_message() -> dict[str, Any] | None:
    headers: dict[str, str] = {}
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("utf-8").strip()
        if not decoded:
            continue
        name, value = decoded.split(":", 1)
        headers[name.lower().strip()] = value.strip()

    length = int(headers.get("content-length", "0"))
    if length <= 0:
        return None
    body = sys.stdin.buffer.read(length)
    return json.loads(body.decode("utf-8"))


def send_response(request_id: Any, result: dict[str, Any]) -> None:
    write_message({"jsonrpc": "2.0", "id": request_id, "result": result})


def send_error(request_id: Any, code: int, message: str, data: Any | None = None) -> None:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    write_message({"jsonrpc": "2.0", "id": request_id, "error": error})


def handle_request(client: CotoClient, message: dict[str, Any]) -> None:
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}

    if method == "initialize":
        requested_version = params.get("protocolVersion") or MCP_PROTOCOL_VERSION
        send_response(
            request_id,
            {
                "protocolVersion": requested_version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "coto-digital", "version": SERVER_VERSION},
                "instructions": "Use these tools to search Coto Digital, authenticate, inspect delivery options, and manage a shopper cart.",
            },
        )
        return

    if method == "ping":
        send_response(request_id, {})
        return

    if method == "tools/list":
        send_response(request_id, {"tools": TOOLS})
        return

    if method == "resources/list":
        send_response(request_id, {"resources": []})
        return

    if method == "prompts/list":
        send_response(request_id, {"prompts": []})
        return

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_DISPATCH.get(name)
        if handler is None:
            send_error(request_id, -32601, f"Herramienta desconocida: {name}")
            return
        try:
            result = handler(client, arguments)
            send_response(
                request_id,
                {
                    "content": [{"type": "text", "text": json_dumps(result)}],
                    "isError": False,
                },
            )
        except Exception as exc:  # pragma: no cover
            send_response(
                request_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json_dumps(
                                {
                                    "error": str(exc),
                                    "traceback": traceback.format_exc(),
                                }
                            ),
                        }
                    ],
                    "isError": True,
                },
            )
        return

    send_error(request_id, -32601, f"Metodo no soportado: {method}")


def main() -> int:
    client = CotoClient()
    while True:
        message = read_message()
        if message is None:
            return 0
        if "id" in message and "method" in message:
            handle_request(client, message)


if __name__ == "__main__":
    raise SystemExit(main())
