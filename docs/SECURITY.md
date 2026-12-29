# Modelo de ameaças (v0.1-dev)

**Ativos:** inventário, IPs internos, nomes de colaboradores, registros operacionais, autenticação, segredos e banco. Dados internos/pessoais, não públicos.
**Limites:** navegador autenticado -> proxy HTTPS -> Django -> SQLite; worker opcional -> integrações configuradas. Instância única por organização; sem multi-tenancy.
**Ameaças e controles:** 
- Acesso indevido: autenticação, CSRF, autorização server-side, administrador separado, auditoria, bloqueio de tentativas. Não usar flags do navegador como autorização.
- Entrada hostil: formulários Django, escape de texto, validações IP/VLAN/data/limites, constraints SQLite, POST para mutações.
- Falsificação de resultados: registros manuais vinculados ao usuário; trilha preservada; nenhuma alegação de comprovação automatizada.
- Exposição de rede: bind loopback, backend não publicado, TLS no proxy, segredo dedicado; não iniciar agente ou conexão externa sem configuração.
- Perda de dados: snapshot consistente SQLite, backup externo e restauração testada. Sem RPO/RTO garantido; definir por implantação.
- Dependências/recursos: versões fixadas no requirements, fontes com licenças preservadas, revisão adicional de terceiros e scanner de segredos antes de publicar.

**Riscos residuais:** MFA TOTP não é resistente a phishing; integrações legadas e Docker exigem validação em ambiente isolado; cabeçalhos do proxy confiáveis apenas quando backend restrito; auditoria não é imutável contra administrador do host. Não é uma certificação de segurança.

## Ampliação v0.2/v0.3

- Entrada de agente: HTTPS obrigatório, token aleatório individual de 256 bits, somente hash persistido, rotação/revogação por CLI do administrador. JSON estrito de até 8 KiB, somente modelo, hostname, SO, CPU, arquitetura e capacidades; um dispositivo não pode atualizar outro ou o patrimônio manual. A identidade do relatório não comprova a autenticidade física do hardware. Proteger o token no host agente. Limites no proxy e teste HTTPS real pendentes.
- Etiquetas: QR aponta para uma ficha protegida por autenticação, sem credenciais na URL. Impressão/generação PNG depende do pacote qrcode; validar antes da release.
- Intercâmbio: arquivo JSON limitado, CLI administrativa, simulação padrão, importação atômica e somente criação de estoque. Não transportar arquivos internos por meios públicos.
- Conhecimento e processos: dados restritos à equipe autenticada; conteúdo textual escapado, nenhuma automação de contas. Não guardar segredos nos dados do fluxo.
- Backup: validação SQLite verifica estrutura e chaves estrangeiras, registra resultado sem alegar teste de restauração. O arquivo permanece local; definir retenção, monitorar espaço e replicar externamente. A verificação automatizada se limita ao snapshot interno, não a backups de terceiros.

## RC1 — segurança e limites

- MFA implementa TOTP conforme RFC 6238 e truncamento HOTP (RFC 4226), testado contra os seis vetores SHA-1. Segredo aleatório de 160 bits cifrado com Fernet e chave derivada via HKDF-SHA256 a partir do segredo da instância. Código aceito uma vez por contador, janela de ±30s, desafio de cinco minutos e limitação persistente de tentativas. Oito códigos de recuperação aleatórios de 128 bits, somente hashes armazenados. A inscrição exige senha e código; redefinição presencial audita e revoga sessões. MFA obrigatório para administrador fora de DEBUG e do modo local. Proteger o primeiro cadastramento, que ainda depende do conhecimento da senha. Guardar backup protegido da chave da instância junto ao plano de recuperação; sua perda impede decriptar os segredos TOTP.
- API: tokens aleatórios de 256 bits, hashes persistidos, escopos de leitura, prazo de 1 a 90 dias, rotação e revogação. TLS obrigatório, limites de paginação, campos mínimos. Não há mutação pública de estoque. Informações de descrição/patrimônio podem conter dados internos.
- Inicializador local: somente loopback, DEBUG desabilitado, chave aleatória persistida, configuração de integrações descartada e bloqueada. Cookies sem flag Secure são intencionais exclusivamente no teste HTTP de loopback; não usar em LAN/internet. Não altera configurações de outras instalações nem instala dependências no ambiente original.
- QR offline usa código preservado do qrcode-terminal 0.12.0 / QRCode for JavaScript, com avisos Apache-2.0/MIT; geração e decodificação testadas. Não transmite para terceiros.
- Backup: o worker distingue snapshot real de registro manual, limita a uma rotina local ativa e evita solicitações duplicadas em janela de 15 minutos. Não apaga snapshots automaticamente. Armazenamento externo, retenção, testes de restauração e carga permanecem responsabilidade da implantação.
- A API e o agente foram testados em isolamento, inclusive agente Windows por HTTPS real e rejeição de credenciais inválidas. Não foi possível homologar Docker e Linux real neste Windows, nem SSO e integrações de produção. Antes de exposição em rede, revisar IPs confiáveis do proxy, configuração TLS, dependências com scanner atualizado, recuperação, controles de acesso e desempenho.

## RC17: alteração de domínio
Somente administradores autenticados por HTTPS podem solicitar alteração após verificar a própria senha, com limite persistente de tentativas e confirmação explícita. O executor do host aceita apenas um ID e nome DNS estritamente validados; não recebe comandos, caminhos ou opções, não monta o socket Docker no painel e compartilha o lock da manutenção. A configuração é preservada em arquivo privado antes da troca; a validação exige certificado público e endpoint saudável. DNS, NAT e portas são responsabilidade do administrador. Um processo interrompido não é repetido automaticamente. Testar emissão ACME e retorno ao endereço anterior na VM antes de publicar.

## RC18: configuração gráfica do agente Linux
A janela roda como usuário normal; Polkit solicita autenticação administrativa para o configurador fixo, sem shell e sem executar a interface como root. O código privado é encaminhado por stdin, não por argumentos, variáveis de ambiente ou logs. O ajudante valida novamente HTTPS, token e CA antes de atualizar a configuração root-owned; o serviço continua executando com usuário dedicado. O pacote recomenda Tk e Polkit; não depende de desktop no modo servidor. Testar a autorização Polkit e a interface no Mint real antes de distribuição.

## RC19: início automático no desktop
O postinst solicita a abertura por um tempo limitado apenas se não houver configuração existente. Somente uma sessão local, ativa, gráfica e não-root é selecionada, com o socket do usuário validado. O processo é executado pelo gerenciador do próprio usuário, sem repassar o ambiente privilegiado ou ler credenciais gráficas; a alteração continua protegida por Polkit. Não cria autostart permanente e não falha a instalação sem desktop. A abertura e autenticação reais ainda precisam ser homologadas no Mint.

## RC20: proxy e restauração
Caddy sobrescreve X-Real-IP e X-Forwarded-Proto; Django só aceita esses cabeçalhos do proxy identificado pelo DNS fixo da rede Compose ou de um proxy explicitamente configurado. Re-resolução periódica acompanha a recriação dos containers. Não publicar a porta Django diretamente. A verificação de saúde local é uma exceção apenas para /health/. A rota de upload grande rejeita sessões não autenticadas e não administrativas antes de interpretar multipart e CSRF. O limite de tamanho no Caddy continua ativo.
