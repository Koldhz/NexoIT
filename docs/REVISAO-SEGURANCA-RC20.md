# Revisão de segurança — RC20

Escopo: código do NexoIT, pacote de distribuição e testes locais. Não executa ataques contra uma VM pública. A homologação funcional do agente Linux 1.0.6, agente Windows, backup, restauração e reinicialização foi confirmada pelo operador na RC19/versões anteriores.

## Achados tratados

| Risco | Correção | Evidência |
|---|---|---|
| Todas as conexões via Caddy podiam utilizar o IP do proxy no contador de login, causando bloqueios coletivos. | Identifica o proxy pelo DNS fixo do serviço Compose e valida o IP encaminhado. | Teste de dois IPs diferentes, falsificação e proxy desconhecido. |
| O Django aceitava X-Forwarded-Proto sem verificar a origem do cabeçalho. | Middleware anterior ao SecurityMiddleware remove cabeçalhos encaminhados de origens não confiáveis; Caddy os sobrescreve. | Teste de HTTP falsamente marcado HTTPS e healthcheck local. |
| A rota de restauração aceita corpo grande; requisições sem privilégio podiam acionar o parser multipart antes da view. | Gate após auth/MFA, antes do processamento de CSRF e upload. | Teste garante a rejeição sem executar o parser. |
| Documento histórico incluía referência interna desnecessária. | Não incluído no pacote de distribuição público. | Inspeção do ZIP e verificação de padrões conhecidos. |

## Controles revisados

Resultado da suíte completa local: **207 testes aprovados**, sem falhas; `manage.py check` sem problemas.

- Sessões, login, MFA, reaproveitamento de código, tokens e escopos, CSRF, permissões, recuperação e download de backup: testes automatizados existentes.
- Configuração de produção: `manage.py check --deploy`; avisos W005/W021 (HSTS para todos os subdomínios e preload) permanecem intencionalmente desativados. A adesão deve ser decidida pelo proprietário de cada domínio; aplicar indiscriminadamente pode indisponibilizar outros subdomínios.
- `pip check` no ambiente local: sem conflitos registrados. Isso não é varredura de vulnerabilidades.
- Arquivo de distribuição: busca de IP da VM, domínio corporativo conhecido, marcadores de chave privada, credenciais AWS e tokens GitHub. Não substitui uma ferramenta de detecção de segredos nem verifica todos os tipos de credenciais.
- Caddy é o único serviço web com porta publicada; backend não é exposto diretamente. Os containers de aplicação não montam o socket Docker.

## Etapas ainda necessárias antes de publicar

1. Domínio público e HTTPS confirmados pelo operador na VM RC20 em 29/12/2026. Conferir acesso e agente após reiniciar com a configuração de domínio e verificar o retorno após falha de emissão em ambiente de teste.
2. Verificar login por IPs diferentes e cabeçalhos na instância realmente implantada, inclusive rejeição de técnico e anônimo na restauração.
3. Executar scanner de dependências atualizado (pip-audit e scanner de imagens/container) e scanner de segredos em um repositório limpo; tratar achados. Pip-audit/Bandit não estão instalados no ambiente local utilizado. Gunicorn e qrcode são dependências de Docker e não foram instalados no ambiente Windows de teste.
4. Confirmar autorização de distribuição do código e recursos, licença open source e avisos de terceiros; preparar CI com rastreabilidade, revisão de permissões e release.

Referência de configuração Django: https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/ . Este documento não representa auditoria independente, pentest ou certificação.
