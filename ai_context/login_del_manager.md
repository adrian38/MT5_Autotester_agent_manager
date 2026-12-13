# El login del manager

Hasta el 2026-12-12 el manager no pedía nada a nadie. Publicado por el proxy
(`manager_https_desde_fuera.md`), cualquiera con la dirección veía las cuentas,
lanzaba o paraba trabajos, lo reiniciaba y leía las contraseñas guardadas de
los terminales: el ojo de las pantallas las pide a dos rutas `GET`
(`live-audit-password` y `live-account-alternate-password`).

Ahora hay una contraseña única y una sesión de 90 días por dispositivo. Está
**dentro del manager y no en Caddy** porque el 8750 también se publica y no pasa
por el proxy, y porque una contraseña básica de Caddy no funciona en la app
Android: su WebView no contesta a ese diálogo.

## Poner o cambiar la contraseña

```
docker exec -it mt5-autotester-manager python -m mt5_manager.manager.manager_auth
```

La pide dos veces sin enseñarla y guarda su `scrypt` en
`runtime/manager_login.json`. Vale en un par de segundos, sin reiniciar, y
**cierra las sesiones de todos los dispositivos**. Olvidada, se pone otra igual.

Para cerrar la sesión de un dispositivo: abrir `/login` en él.

## Cuándo se exige

| Situación | Qué pasa |
| --- | --- |
| hay contraseña | se exige |
| no la hay y `MANAGER_DOMAIN` está puesto | **cerrado**: `/login` dice cómo ponerla |
| el fichero está roto | cerrado, o con la última que leyó |
| no la hay y el equipo no publica nada | abierto, como siempre |

Borrar `manager_login.json` **no abre** un manager publicado.

## Lo que hay que saber al tocar rutas

- `manager_login_routes.guard` corre antes que cualquier ruta en `_route_get` y
  `_route_post`. Una ruta nueva nace cerrada; lo que se ve sin sesión es la
  lista `PUBLIC`, y sólo por `GET`. Un método nuevo (`do_PUT`...) tiene que
  llamarla también.
- Sin sesión, una pantalla recibe un 303 a `/login?next=...` y lo demás un 401
  con la cabecera `X-Manager-Login`. `main_nav.js` envuelve `fetch` y al verla
  lleva a la entrada. Un 401 sin esa cabecera viene de un agente.
- La pantalla de acceso está en el módulo y no en `static/`: allí cada `.html`
  es una pantalla y las guardas le exigen la navegación y la campana.
- El `HEALTHCHECK` pide `/`, sigue el 303 y acaba en `/login`, que contesta 200
  también sin contraseña puesta. Si devolviera otra cosa, el contenedor saldría
  `unhealthy`.
- `manager_server.py` está justo en el techo de 600 líneas.

## Límites conocidos

- 20 contraseñas malas en 15 minutos cierran la entrada **a todos**: Docker
  Desktop entrega cada conexión con la IP de su puerta de enlace, así que no se
  puede contar por dirección. Las sesiones abiertas no lo notan. Reiniciar el
  manager pone la cuenta a cero.
- Un `curl` a `localhost:8750` o un vigilante externo de `/api/pulse` recibe
  ahora un 401. Con sesión: `curl -H "Cookie: mt5_manager_session=..."`.
- Por el 8750 en `http` la contraseña y la cookie viajan sin cifrar. Desde
  fuera, sólo por el dominio; el reenvío del 8750 en el router sobra.
- Panel de pádel y Ring comparten el dominio, así que el navegador les manda
  también esta cookie (`HttpOnly`: su JavaScript no la lee).
- La API de Ring **no** está detrás de este login: Caddy la atiende antes.
