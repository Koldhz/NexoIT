# API REST NexoIT v1

API de consulta limitada a HTTPS. Gere uma credencial em Administração → Integrações e agentes. A senha da conta humana não é uma credencial API. O modo de avaliação em loopback HTTP intencionalmente não aceita tokens API nem agentes.

| Método e rota | Escopo necessário | Dados |
|---|---|---|
| GET `/api/v1/summary/` | `read:summary` | Indicadores agregados atuais |
| GET `/api/v1/assets/` | `read:assets` | Ativos, estado, quantidade, patrimônio e garantia; sem proprietário |
| GET `/api/v1/devices/` | `read:devices` | Identificação, status e último envio; sem token ou relatório completo |
| POST `/api/inventory/report/` | Token exclusivo de agente | Inventário do próprio dispositivo (esquema legado ou v2) |

Envie `Authorization: Bearer TOKEN` por TLS verificado. Tokens de consulta expiram entre 1 e 90 dias; rotacionar invalida a credencial anterior. O servidor persiste somente o hash. As rotas de listagem aceitam `after` (ID de cursor) e `limit` (1 a 100). Quando `next_after` for nulo, a consulta terminou. Respostas: 200, 400 para entrada inválida, 401 para token ausente/inválido/expirado, 403 para escopo insuficiente e 405 para método não aceito. Não há mutações de ativos via API pública nesta edição.

Exemplo PowerShell (apenas instância HTTPS dedicada, com certificado confiável):

```powershell
Invoke-RestMethod -Uri 'https://localhost:9443/api/v1/summary/' -Headers @{Authorization = "Bearer $env:NEXOIT_API_TOKEN"}
```

Não coloque token no histórico, repositório, URL, log ou código-fonte. Conectores osTicket/Uptime Kuma/SharePoint exigem configuração separada, privilégio mínimo e teste com instância não produtiva. Autenticação corporativa federada ainda não faz parte da RC local.

Relatório v2: mantém os sete campos legados e acrescenta schema_version=2, agent_version, identificação de firmware, detalhes de SO/CPU e listas limitadas (24 itens cada) de RAM, discos, GPUs e monitores. Capacidade é armazenada em bytes e convertida na interface. Campos não previstos são recusados; tamanho máximo 64 KiB. O inventário manual não é alterado.
