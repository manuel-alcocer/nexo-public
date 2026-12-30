# Pasarela de la salida a Internet

ArenaScope no tiene credenciales del router. Para cambiar de línea o medir su velocidad llama a una
pasarela HTTP, que es la única que habla con él. Este repositorio no incluye ninguna. Si dejas
`GATEWAY_URL` vacío, los controles no aparecen.

Todas las acciones son `POST` con JSON y la cabecera `Authorization: Bearer <token>`. Las líneas se
llaman `mikrotik` (la principal) y `zte` (el respaldo).

| Acción | Cuerpo | Respuesta 200 | Límite |
| --- | --- | --- | --- |
| `/v1/actions/wan.status` | `{}` | `{"active": "mikrotik", "preferred": "mikrotik", "available": ["mikrotik", "zte"]}` | 12 s |
| `/v1/actions/wan.select` | `{"target": "zte", "user": "ana"}` | Como la anterior, tras el cambio | 20 s |
| `/v1/actions/wan.speed` | `{"target": "zte", "user": "ana"}` | `{"target": "zte", "down_mbps": 93.4, "latency_ms": 32}` | 40 s |

Con `409` la pasarela indica que está ocupada o, si la respuesta incluye `active`, que la línea pedida
no se activó. Cualquier otro código se muestra como falta de comunicación.

## Token

ArenaScope lee el token de `/secrets/gateway/token`. Kubernetes puede crear y renovar uno para la cuenta
de servicio de ArenaScope, que la pasarela valida con la API `TokenReview`. Añade a `deploy/k8s/nexo.yml`:

```yaml
          volumeMounts:
            - name: gateway
              mountPath: /secrets/gateway
              readOnly: true
      volumes:
        - name: gateway
          projected:
            sources:
              - serviceAccountToken:
                  audience: wan-gateway
                  expirationSeconds: 3600
                  path: token
```
