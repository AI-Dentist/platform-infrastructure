# n8n: automatización de alertas y notificaciones del ERP

Este directorio agrupa el entorno local de n8n y los tres workflows versionados
(siempre importados en estado inactivo `"active": false` y sin secretos en Git)
que consume MS1 (ERP):

| Workflow | Endpoint | Canal(es) | Uso |
|---|---|---|---|
| `workflows/cobranza-whatsapp.json` | `POST /webhook/erp-cobranza` | WhatsApp (legado) | Alertas puntuales de cobranza vía `dispararAlertaCobranzaWhatsapp` |
| `workflows/n8n-workflow-multicanal.json` | `POST /webhook/erp-notificaciones` | WhatsApp, Telegram, Gmail | Notificaciones multicanal de cobranza a pacientes |
| `workflows/supervisor-telegram.json` | `POST /webhook/erp-supervisor-alert` | Telegram | Alertas del Supervisor Autónomo de Negocio (deudas vencidas, caída de ingresos, falta de insumos) |

## Variables de entorno y credenciales

Guardar los secretos en el almacén correspondiente o en las credenciales de n8n, nunca en Git:

| Variable / Credencial | Workflow(s) | Descripción |
|---|---|---|
| `ERP_WEBHOOK_SECRET` | `cobranza-whatsapp` | Secreto compartido para cabecera `X-ERP-Webhook-Secret` |
| `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN` | `cobranza-whatsapp` | API de WhatsApp Business Cloud (local) |
| `META_PHONE_NUMBER_ID`, `META_ACCESS_TOKEN`, `GMAIL_FROM_ADDRESS`, `CHAT_ID` | `n8n-workflow-multicanal` | Canales Meta WhatsApp, Gmail SMTP y chat de Telegram |
| Credencial `ERP Webhook Secret` (`httpHeaderAuth`) | `n8n-workflow-multicanal` | Autenticación por cabecera en el webhook multicanal |
| Credencial `Clinic Gmail SMTP` (`smtp`) | `n8n-workflow-multicanal` | Envío SMTP de avisos de cobranza |
| Credencial `Clinic Telegram Bot` (`telegramApi`) | `n8n-workflow-multicanal` | Bot de notificaciones a pacientes |
| Credencial `ERP Supervisor Webhook Header` (`httpHeaderAuth`) | `supervisor-telegram` | Cabecera `X-ERP-Supervisor-Secret`, con el mismo secreto que `erp.supervisor.notification.webhook-secret` en MS1 |
| Credencial `ERP Supervisor Telegram Bot` (`telegramApi`) | `supervisor-telegram` | Bot dedicado al canal interno, separado del bot de pacientes |
| `ERP_SUPERVISOR_TELEGRAM_CHAT_ID` | `supervisor-telegram` | Chat interno dedicado; no usa `CHAT_ID` ni admite destinos en la solicitud |

## Levantar e importar en local

```powershell
$env:ERP_WEBHOOK_SECRET = "<secreto-local>"
docker compose -f automation/n8n/docker-compose.yml up -d
docker compose -f automation/n8n/docker-compose.yml exec n8n n8n import:workflow --input=/workflows/cobranza-whatsapp.json
docker compose -f automation/n8n/docker-compose.yml exec n8n n8n import:workflow --input=/workflows/n8n-workflow-multicanal.json
```

El Compose local no inyecta `ERP_SUPERVISOR_TELEGRAM_CHAT_ID`; no activar el
supervisor con esa configuración. En GCP (`deploy/gcp/compose.yml`), `n8n-import`
importa multicanal y supervisor en ese orden y solo escribe el marcador de cada
workflow tras una importación exitosa. Si falla una importación o un marcador,
se detiene; al reanudarse omite los workflows con marcador.

Antes de activar el supervisor, vincular ambas credenciales dedicadas en n8n y
verificar que el nodo Telegram puede leer `ERP_SUPERVISOR_TELEGRAM_CHAT_ID`.
El workflow canónico depende del acceso a `$env`; no ampliar ese acceso si la
política de la instancia lo bloquea. Después de verificar la configuración,
MS1 puede habilitar `erp.supervisor.notification.enabled` y configurar
`erp.supervisor.notification.webhook-url` con la URL HTTPS del webhook.

## Contratos de webhooks

### 1. Legado: `POST /webhook/erp-cobranza`

Cabecera `X-ERP-Webhook-Secret` y cuerpo JSON:

```json
{
  "pacienteNombre": "Ana Rojas",
  "telefono": "59170000000",
  "montoBs": 350.00,
  "concepto": "Cuota 2 de 4 - Ortodoncia",
  "fechaVencimiento": "2026-11-15"
}
```

- `200 {"enviado": true, "canal": "whatsapp"}`: Meta aceptó el mensaje.
- `401 {"enviado": false, "motivo": "SOLICITUD_RECHAZADA"}`: secreto inválido o teléfono vacío.

### 2. Multicanal: `POST /webhook/erp-notificaciones`

Autenticado mediante credencial `ERP Webhook Secret`; valida `tipoEvento: "NOTIFICACION_COBRANZA_MULTICANAL"`,
enruta a los canales solicitados en `canalesActivos` (`WHATSAPP`, `TELEGRAM`, `GMAIL`) y
devuelve `200` si todos los canales activos respondieron `ENVIADO` o `502` si alguno falló.

### 3. Supervisor Autónomo: `POST /webhook/erp-supervisor-alert`

El webhook exige la credencial Header Auth antes de validar el cuerpo. El
workflow es una copia del export publicado por `ms-erp` en `58b7737e1e02ca5e53946275715aa532f2439dc5`.
Acepta un UUID, un instante UTC y de uno a tres hechos agregados sin repetir
señales. Los conteos y montos con dos decimales se envían como cadenas. Rechaza
campos desconocidos, períodos desordenados e ingresos que no hayan disminuido.

```json
{
  "event": "supervisor.alert.detected.v1",
  "eventId": "550e8400-e29b-41d4-a716-446655440000",
  "evaluatedAt": "2026-12-22T18:00:00Z",
  "facts": [
    { "signal": "OVERDUE_DEBT", "cutoff": "2026-12-22", "count": "4", "amountBs": "1850.50" },
    { "signal": "FALLING_INCOME", "baselineStart": "2026-12-08", "currentStart": "2026-12-15", "endExclusive": "2026-12-22", "currentBs": "3200.00", "baselineBs": "5400.75" },
    { "signal": "STOCK_SHORTAGE", "count": "3" }
  ]
}
```

Si falla la autenticación o la validación, n8n detiene la ejecución antes de
responder `202` o llamar a Telegram. Solo tras validar devuelve
`202 {"status":"accepted"}` y **luego** intenta el envío. MS1 registra
`WEBHOOK_ACCEPTED`: no confirma entrega, lectura ni encolado duradero. Un fallo
posterior en Telegram no cambia la respuesta ni se comunica a MS1. No repetir
automáticamente un evento tras un intento.

## Verificación

Las pruebas en `scripts/tests/test_n8n_workflow.py` y `scripts/tests/test_gcp_deploy.py`
validan la paridad del export, ejecutan el nodo Code con Node.js y prueban el
importador con un sustituto local de n8n. No activan workflows ni verifican
las respuestas HTTP de n8n o el envío real a Telegram.
