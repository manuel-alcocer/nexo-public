<picture>
  <source media="(prefers-color-scheme: dark)" srcset="web/arenascope-logo.svg">
  <img src="web/arenascope-logo-light.svg" alt="" width="96" height="96">
</picture>

# ArenaScope

Panel para una red doméstica con Kubernetes. Muestra en un mapa el tráfico en directo desde Internet
hasta cada servicio, y permite consultar los Ingress, editar los DNS y cambiar la salida a Internet.

![Mapa de la red con el tráfico de cada enlace](docs/img/topology.png)

- **Topología e Interfaces**: tráfico, CPU, RAM y consumo eléctrico leídos de Prometheus, con historial de 15 minutos a 24 horas.
- **Ingress y Servicios**: qué dominio llega a qué pod. Admite Ingress e IngressRoute de Traefik.
- **DNS**: registros de un PowerDNS interno y de las zonas públicas en [he.net](https://dns.he.net). Opcional.
- **Salida a Internet**: cambio de línea y prueba de velocidad a través de una pasarela propia. Opcional.
- **Acceso**: los administradores entran con [Authentik](https://goauthentik.io). Los invitados solo ven la topología.

> [!IMPORTANT]
> El mapa describe una instalación concreta. Las secciones de Ingress, Servicios y DNS funcionan en
> cualquier clúster, pero para que la topología sea la tuya hay que [editar el código](#adaptar-el-mapa).

La interfaz está en español. Las capturas son de la demo con el nombre anterior, Nexo.
El repositorio, la imagen de contenedor y los nombres de configuración conservan `nexo`
para mantener la compatibilidad con las instalaciones existentes.

## Probarlo sin clúster

Con [uv](https://docs.astral.sh/uv/) instalado:

```sh
uv run python -m demo
```

Abre <http://127.0.0.1:8099>. Todos los datos son inventados, no hace falta contraseña y los cambios se
pierden al cerrar. Las capturas de esta página salen de ahí.

| | |
| --- | --- |
| ![Gráficas de una línea y botones para cambiarla o medirla](docs/img/chart.png) | ![Reglas de un Ingress con su servicio y su pod](docs/img/ingress.png) |
| ![Registros de una zona pública](docs/img/dns.png) | ![Edición de un registro MX](docs/img/dns-edit.png) |

## Instalarlo en Kubernetes

Necesitas:

- Traefik como Ingress y un certificado TLS. Las cookies de sesión exigen HTTPS.
- Prometheus. Los manifiestos suponen `kube-prometheus-stack` en el namespace `monitoring`.
- Una clase de almacenamiento por defecto para el PostgreSQL incluido (1 GiB).
- Authentik, si quieres entrar como administrador. Sin él solo funciona el acceso de invitado.

**1. Copia los ficheros de configuración.** Git los ignora, así que tus contraseñas no acaban en un commit.

```sh
git clone https://github.com/manuel-alcocer/nexo-public.git && cd nexo-public/deploy/k8s
cp nexo.env.example nexo.env
cp secrets.env.example secrets.env
```

**2. Crea el acceso en Authentik.** Añade un proveedor OAuth2/OpenID y una aplicación con el slug `nexo`:

| Campo | Valor |
| --- | --- |
| Tipo de cliente | Confidencial |
| URI de redirección | `https://nexo.example.com/oidc/callback/` |
| Clave de firma | Una clave RSA (los tokens se validan con RS256) |
| Scopes | `openid`, `email` y `profile`, que incluye los grupos |

Solo entra quien pertenezca al grupo de `OIDC_ADMIN_GROUP`.

**3. Rellena los dos ficheros.** Como mínimo, `PUBLIC_ORIGIN` y `OIDC_OP_BASE_URL` en `nexo.env`, y en
`secrets.env` el identificador y el secreto de Authentik y dos valores aleatorios
(`openssl rand -hex 32`) para `SECRET_KEY` y `POSTGRES_PASSWORD`.

**4. Ajusta los manifiestos a tu clúster.**

- `ingress.yml`: tu dominio, en los dos sitios, y el emisor de cert-manager si lo usas.
- `networkpolicy.yml`: el namespace de Traefik. En k3s es `kube-system`.

**5. Aplícalos.**

```sh
kubectl apply -k .
kubectl -n nexo rollout status deployment/nexo
```

Para probarlo antes de tener el dominio, pon `PUBLIC_ORIGIN=http://localhost:8080`, ejecuta
`kubectl -n nexo port-forward service/nexo 8080` y abre <http://localhost:8080>.

Para actualizar, cambia `newTag` en `kustomization.yml` y vuelve a aplicar. Las migraciones se ejecutan
al arrancar el pod. Si cambias `nexo.env` o `secrets.env`, aplicar de nuevo reinicia ArenaScope solo. La
excepción es `POSTGRES_PASSWORD`: PostgreSQL solo la lee al crear el volumen, así que después hay que
cambiarla también con `ALTER ROLE`.

### Si algo no funciona

| Síntoma | Causa probable |
| --- | --- |
| Error 400 al abrir la página | El dominio no es el de `PUBLIC_ORIGIN`. Añade otros en `ALLOWED_HOSTS` |
| «No se pudo iniciar sesión» | La cuenta no está en `OIDC_ADMIN_GROUP`, o el proveedor no firma con RSA |
| Error 502 o 504 en Traefik | `networkpolicy.yml` no corresponde a tu Traefik |
| El mapa muestra guiones | Prometheus no tiene esas series. Mira [Adaptar el mapa](#adaptar-el-mapa) |
| «No se ha autorizado la acción» | La página se ha abierto con una dirección distinta de `PUBLIC_ORIGIN` |

## Configuración

| Variable | Uso | Por defecto |
| --- | --- | --- |
| `PUBLIC_ORIGIN` | Dirección con la que se abre ArenaScope. Solo desde ella se aceptan cambios | `https://nexo.example.com` |
| `ALLOWED_HOSTS` | Otros nombres admitidos, separados por comas | |
| `SECRET_KEY` | Firma de las sesiones | Obligatoria |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Base de datos | `127.0.0.1`, `5432`, `nexo`, `nexo` |
| `PROMETHEUS_URL` | API de Prometheus | El de `kube-prometheus-stack` |
| `OIDC_OP_BASE_URL` | `https://<authentik>/application/o` | |
| `OIDC_APP_SLUG` | Slug de la aplicación en Authentik | `nexo` |
| `OIDC_RP_CLIENT_ID`, `OIDC_RP_CLIENT_SECRET` | Cliente OIDC | |
| `OIDC_ADMIN_GROUP` | Grupo de los administradores | `authentik Admins` |
| `PDNS_URL`, `PDNS_API_KEY` | API de PowerDNS. Sin la URL no aparece **Interna** | |
| `DNS_SINKHOLE` | Nombre al que apuntan los dominios bloqueados. Sin él no aparece **Bloqueos** | |
| `HENET_USERNAME`, `HENET_PASSWORD` | Acceso al panel de he.net. Sin ellos no aparece **Pública** | |
| `GATEWAY_URL` | [Pasarela](docs/wan-gateway.md) del router. Sin ella no aparecen sus controles | |

### DNS interna

Activa la API de PowerDNS (`api=yes`, `api-key`, `webserver-address` y `webserver-allow-from`) para que
la alcancen los pods. La clave da acceso total al servidor. ArenaScope solo la usa para editar registros: no
crea ni borra zonas, y no toca el SOA ni los NS de la zona.

La columna Origen reconoce los registros de ExternalDNS por su TXT de control y los del DHCP por un
comentario de PowerDNS con la cuenta `mikrotik`. Su dueño puede deshacer lo que cambies en ellos.

Una lista de bloqueo se espera como una zona por dominio, con un comodín CNAME a `DNS_SINKHOLE`.
ArenaScope la muestra aparte y sin permitir cambios.

### DNS pública en he.net

he.net no tiene API, así que ArenaScope entra en su panel web con tu usuario y tu contraseña. Esas credenciales
dan acceso a toda la cuenta. Un guardado tarda varios segundos, y ArenaScope vuelve a leer la zona para
comprobar que ha quedado como pediste. Si he.net cambia sus páginas, esta parte dejará de funcionar.

Las zonas leídas se guardan en memoria mientras no cambie el número de serie de su SOA, como mucho 10
minutos. Para consultarlo, el pod necesita llegar a `ns1.he.net` por el puerto 53 UDP.

## Seguridad

- **Cualquiera que llegue a la página puede entrar como invitado** y ver la topología, sus gráficas y la
  dirección de los servicios del mapa. Publica ArenaScope solo en tu red o tu VPN si eso te importa.
- `/api/traffic/{15m,1h,6h,24h}` responde sin sesión, para poder usarla desde otras pantallas.
- Los administradores vuelven a pasar por Authentik cada 24 horas, y cada hora para guardar DNS o cambiar de línea.
- ArenaScope confía en `X-Forwarded-Proto`. Mantén la NetworkPolicy, y comprueba que tu CNI las aplica.
- El permiso en Kubernetes es solo de lectura: servicios, EndpointSlices, Ingress e IngressRoute.

## Adaptar el mapa

El mapa está escrito a mano. Cámbialo con la demo abierta, que no necesita clúster.

| Fichero | Contenido |
| --- | --- |
| `web/app.js` | `points`: nombre y texto de cada punto de medida. `devices`: icono y posición. `edges`: los cables |
| `web/index.html` | Nodos de Kubernetes, servicios destacados (`data-service="namespace/nombre"`), discos, red mesh y ayuda |
| `apps/network/metrics.py` | Consultas a Prometheus. `KUBE_HOSTS` y `SYSTEM_HOSTS` son los nombres de tus equipos |
| `apps/network/inventory.py` | `JELLYFIN` y `HALO_UNITS`: usuarios activos y unidades de la red mesh |
| `demo/data.py` | Datos inventados para los mismos puntos |

La clave de un punto es la misma en `points`, en `devices` y en la respuesta de `/api/traffic`. Los
puntos sin datos muestran un guion y el resto sigue funcionando.

Estas son las métricas que usa el mapa original:

| Datos | Exportador |
| --- | --- |
| Nodos, NAS, NFS y VPS | `node_exporter` |
| Router, puertos y túneles | [MKTXP](https://github.com/akpw/mktxp) para MikroTik |
| Pods | cAdvisor, a través del kubelet |
| Accesos web | Traefik, con las métricas de Prometheus activadas |
| Consultas DNS | PowerDNS Auth y Recursor |
| Red mesh, línea activa, consumo eléctrico y usuarios de Jellyfin | Exportadores propios, no incluidos |

## Desarrollo

Django con gunicorn (`apps/network`) sirve la web de `web/`, que no se compila.

```sh
docker run -d --rm --name nexo-pg -e POSTGRES_USER=nexo -e POSTGRES_PASSWORD=nexo -p 127.0.0.1:5432:5432 postgres:17
SECRET_KEY=test POSTGRES_PASSWORD=nexo uv run manage.py test
```

Cada etiqueta `v1.2.3` publica la imagen para amd64 y arm64 en `ghcr.io/manuel-alcocer/nexo-public`.
Para usar una propia, `docker build -t <registro>/nexo .` y cambia `images` en `deploy/k8s/kustomization.yml`.

## Licencia

[MIT](LICENSE)
