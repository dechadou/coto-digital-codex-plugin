# Coto Digital Plugin for Codex

Plugin local para Codex que expone herramientas MCP sobre Coto Digital para buscar productos, abrir una sesion real del usuario y armar un carrito desde un LLM.

La autenticacion ya no requiere pasar email y password por el chat. El plugin toma las credenciales desde un archivo local de configuracion ignorado por git.

## Que resuelve

- Buscar productos del catalogo publico y devolver `product_id` + `sku_id`.
- Iniciar y cerrar sesion usando un archivo local de credenciales.
- Consultar estado de sesion y configuracion.
- Ver el carrito, agregar productos y vaciarlo.
- Listar domicilios, pickup y cupos de entrega.
- Validar el carrito antes del pre-checkout.

## Limitaciones

- No automatiza el pago ni la confirmacion final del pedido.
- Depende de endpoints y contratos que hoy usa el frontend de Coto. Si cambian, hay que ajustar el servidor MCP.
- La disponibilidad real la define la API del carrito, no siempre la busqueda publica.

## Requisitos

- Python 3.10 o superior.
- Codex con soporte de plugins locales.
- Una cuenta valida en Coto Digital.

## Instalacion

### 1. Clonar o copiar el plugin

Ubicalo en una carpeta estable, por ejemplo:

```bash
git clone <tu-repo> ~/plugins/coto-digital
```

Si no lo clonas desde GitHub, tambien podes copiar el contenido del repo a `~/plugins/coto-digital`.

### 2. Crear el archivo local de credenciales

Copia el ejemplo:

```bash
cp config/credentials.example.json config/credentials.json
```

Luego completa `config/credentials.json` con tus datos:

```json
{
  "login": "tu-email@ejemplo.com",
  "password": "tu-password"
}
```

Ese archivo esta ignorado por git y no se publica en el repo.

Si queres usar otra ubicacion, podes definir la variable de entorno `COTO_DIGITAL_CONFIG` apuntando a un JSON con el mismo formato.

### 3. Registrar el plugin en el marketplace local de Codex

En `~/.agents/plugins/marketplace.json` deberia existir una entrada como esta:

```json
{
  "name": "coto-digital",
  "source": {
    "source": "local",
    "path": "./plugins/coto-digital"
  },
  "policy": {
    "installation": "AVAILABLE",
    "authentication": "ON_INSTALL"
  },
  "category": "Productivity"
}
```

Si ya lo venias usando localmente, no hace falta cambiar nada salvo actualizar los archivos.

### 4. Reiniciar Codex

Reinicia la app para que vuelva a cargar el marketplace y el manifest del plugin.

## Como se usa

Una vez habilitado el plugin, el flujo recomendado es:

1. Verificar que el archivo de configuracion existe.
2. Iniciar sesion desde el archivo local.
3. Buscar productos.
4. Agregarlos al carrito.
5. Revisar carrito, entrega y pre-checkout.

## Herramientas MCP disponibles

- `coto_config_status`: valida si existe el archivo de configuracion y si tiene la forma correcta.
- `coto_login`: inicia sesion usando `config/credentials.json` o la ruta definida en `COTO_DIGITAL_CONFIG`.
- `coto_logout`: cierra la sesion local y limpia cookies persistidas.
- `coto_session_status`: muestra si la sesion actual sigue autenticada.
- `coto_search_products`: busca productos y devuelve IDs listos para carrito.
- `coto_get_cart`: lee el carrito actual.
- `coto_add_to_cart`: agrega o actualiza items del carrito.
- `coto_clear_cart`: vacia el carrito.
- `coto_list_delivery_options`: lista domicilios y pickup.
- `coto_get_delivery_slots`: consulta cupos por domicilio.
- `coto_list_pickup_branches`: lista sucursales pickup.
- `coto_set_pickup_branch`: selecciona sucursal pickup.
- `coto_precheckout_validate`: valida el carrito antes del checkout.

## Ejemplos de prompts

- `Usa Coto Digital para verificar mi configuracion y luego iniciar sesion.`
- `Usa Coto Digital para buscar yerba Playadito de 1kg y mostrarme product_id y sku_id.`
- `Usa Coto Digital para agregar 2 unidades de sku 502038 al carrito usando el product_id correcto.`
- `Usa Coto Digital para mostrarme mi carrito actual y validar precheckout.`

## Seguridad y archivos locales

- `config/credentials.json` contiene secretos y esta excluido de git.
- `.state/` guarda cookies y estado de sesion persistente del plugin.
- Si queres cerrar la sesion completamente, usa `coto_logout` y borra `.state/`.

## Archivos principales

- `.codex-plugin/plugin.json`: metadata del plugin.
- `.mcp.json`: definicion del servidor MCP local.
- `scripts/coto_mcp_server.py`: servidor MCP stdio sin dependencias externas.
- `config/credentials.example.json`: plantilla de configuracion.
- `.gitignore`: excluye credenciales, cookies y cache local.
