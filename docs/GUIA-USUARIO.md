# Guia do usuário

## 1. Acesso e administração

A conta administrativa instala o sistema, cria técnicos, configura integrações, recupera backups e consulta auditoria. Uma conta técnica realiza o trabalho operacional a que tem acesso; não use a conta administrativa para tudo. Configure MFA em **Senha/MFA** e guarde códigos de recuperação separadamente.

## 2. Inventário e gestão

| Seção | Exemplo prático |
|---|---|
| Estoque | Cadastre um notebook ou uma peça; use as ações de movimentação para acompanhar sua situação. |
| Inventário | Associe equipamentos a colaboradores e setores. Utilize os filtros e a ficha de cada pessoa. |
| Dispositivos | Consulte hardware enviado automaticamente por agentes. Esse relatório não sobrescreve o inventário manual. |
| Manutenções | Cadastre a intervenção, estabeleça uma data e registre sua conclusão. |
| Licenças e serviços | Controle quantidade, uso e vencimentos. |
| Rotinas | Registre as atividades recorrentes e consulte o histórico. |
| Conhecimento | Escreva procedimentos internos diretamente no painel. |
| Colaboradores | Use os checklists de entrada e saída; o sistema não cria nem remove contas externas. |

O painel de visão geral consolida os dados cadastrados; os indicadores refletem os registros disponíveis.

## 3. Agente de inventário

1. Abra **Administração > Integrações e agentes > Cadastrar agente**.
2. Informe um nome reconhecível para a máquina e copie o código de instalação. Ele contém o token; trate-o como senha.
3. Baixe Windows (.exe) ou Linux (.deb), instale e cole o código. No Linux, a janela tenta abrir na sessão gráfica ativa; se não abrir, procure **NexoIT - Configurar agente** no menu. Em servidores sem desktop, execute `sudo nexoit-agent-configure`.
4. Aguarde o primeiro inventário e consulte **Dispositivos**. O envio periódico ocorre a cada 15 minutos. Excluir um dispositivo ou revogar o token impede novos envios, mas não desinstala o agente remoto.

Veja [agentes](../agents/README.md) para diagnóstico de TLS, configuração e desinstalação. Se o endereço ou a CA da instância mudar, gere um código atualizado e reconfigure o agente.

## 4. Backup e recuperação

- Em **Backups**, ative a rotina padrão para o banco do NexoIT. Edite a frequência, dias, horário e retenção. A rotina não inclui automaticamente dados de osTicket ou outros sistemas.
- Use **Executar agora** e verifique **Histórico**: resultado, horário, tamanho e mensagem de falha são exibidos quando disponíveis.
- Para guardar uma segunda cópia, configure uma pasta montada, compartilhamento de rede ou um destino rclone autorizado (por exemplo OneDrive, Google Drive, Dropbox ou S3). Teste a conexão antes de confiar no destino.
- Baixe uma cópia criptografada e guarde a chave de recuperação separadamente. A perda dessa chave pode impedir recuperar uma cópia criptografada em outra instalação.
- Em **Restaurar backup**, valide o arquivo, confirme a operação e aguarde. Teste em ambiente isolado primeiro. O serviço de manutenção da VM executa a restauração e registra o resultado.

Detalhes de limites, erros e retenção: [guia de backup](BACKUP.md).

## 5. Tickets e monitoramento

**osTicket:** mantenha seu sistema de tickets separado. No painel, abra Tickets e vincule a instância existente. Informe o endereço e uma conta do banco com permissão somente de leitura. A disponibilidade de SLA completo depende do conector complementar. Sem integração configurada, o módulo não inventa resultados de atendimento.

**Uptime Kuma:** crie uma página de status com os monitores desejados e cole o endereço em Configurar monitoramento. O NexoIT consulta essas informações; a supervisão é feita no Uptime Kuma.

**API:** gere uma credencial de leitura, limitada aos escopos e prazo necessários. Consulte os [endpoints](API.md). Não compartilhe o token nem o cole em URLs.

## 6. Domínio

Em **Administração > Endereço e domínio**, confira o endereço atual, informe o domínio desejado e verifique o DNS. Prepare um registro A que aponte ao IP público correto, libere TCP 80/443 na infraestrutura e confirme a alteração com sua senha. O configurador tenta emitir HTTPS e verifica o serviço; se falhar, tenta retornar ao endereço anterior. DNS e firewall não são alterados automaticamente. Mantenha acesso SSH para recuperação.

## 7. Dúvidas rápidas

| Situação | O que verificar |
|---|---|
| Não recebi inventário | Token ativo, URL HTTPS, certificado, rede e log do agente. |
| Backup não executou | Rotina ativa, worker, espaço e permissões do destino. |
| Destino externo indisponível | Conectividade, montagem, configuração rclone e autorização do provedor. |
| Painel não voltou após reboot | `systemctl status nexoit` e `cd /opt/nexoit && docker compose ps`. |
| Domínio não abriu | DNS, encaminhamento 80/443, logs Caddy e do executor de manutenção. |

O [guia de instalação](INSTALACAO-VM.md) detalha os comandos de recuperação. Não publique logs que contenham tokens, IPs privados ou dados pessoais.
