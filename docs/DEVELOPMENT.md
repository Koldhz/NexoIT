# Guia do código — NexoIT

Este arquivo é o mapa para quem deseja estudar, contribuir ou adaptar o projeto.

## Como o sistema funciona

1. O usuário inicia `Iniciar NexoIT.cmd`. O script chama `scripts/launch_local.py`, que prepara o ambiente Python, aplica migrações e inicia o servidor e o worker no próprio computador.
2. O navegador solicita uma página. `config/urls.py` associa o endereço a uma função Python chamada view.
3. A view verifica a sessão e permissões, consulta os modelos Django e escolhe um template HTML. Formulários validam as entradas antes de gravar dados.
4. `templates/base.html` contém a navegação compartilhada; `static/panel.css` define o visual; `static/panel.js` cuida das interações.
5. O worker em `scripts/sync_loop.py` verifica tarefas a cada minuto, sem depender da página aberta. Conectores só executam quando configurados.

## Onde alterar

| Pasta/arquivo | Responsabilidade |
|---|---|
| config/settings.py | Configuração de segurança, banco, horários e variáveis de ambiente |
| config/urls.py | Mapa das rotas HTTP |
| panel/models.py | Entidades persistidas no SQLite e suas restrições |
| panel/views.py + forms.py | Inventário, rotinas, serviços, tickets e telas tradicionais |
| panel/nexo_assets.py | Licenças, dispositivos e manutenção |
| panel/nexo_ops.py | Rede, backup, histórico e estado dos registros |
| panel/backup_schedule.py | Calendário diário/semanal/quinzenal/mensal independente da interface |
| panel/backup_transport.py | Transporte cifrado, teste de pasta/rede/rclone e conferência SHA-256 |
| panel/backup_files.py | Bloqueio entre processos, hash e identificação de arquivos |
| panel/backup_errors.py | Diagnóstico de espaço, cota, acesso, rede e integridade sem vazar segredos |
| panel/nexo_workflows.py | Artigos locais e checklists de entrada/saída de colaboradores |
| panel/nexo_connectors.py | Formulários de configuração de integrações |
| panel/connector_config.py | Persistência criptografada de configurações e leitura comum entre processos |
| panel/nexo_setup.py + password_policy.py | Primeiro acesso local e proteção contra senha pública como senha definitiva |
| panel/nexo_mfa.py | Autenticação de dois fatores |
| panel/nexo_api.py | API REST de leitura |
| panel/management/commands/ | Operações agendadas, importações e backups |
| panel/migrations/ | Histórico da estrutura do banco |
| panel/test_*.py e panel/tests.py | Testes automatizados independentes de produção |

## Antes de contribuir

- Trabalhe em cópia separada, sem usar banco, credenciais ou volumes de uma instalação real.
- Prefira funções pequenas, nomes claros, comentários explicando o motivo das validações e regras, não repetindo cada linha de código.
- Não registre senhas, tokens, dados pessoais nem respostas de sistemas externos em logs.
- Altere modelos por novas migrações; não reescreva migrações já distribuídas.
- Execute `python manage.py check` e `python manage.py test` com DEBUG=true e dados isolados.
- Se alterar backup, verifique recuperação em arquivo novo. Se alterar conectores, teste com serviços simulados antes de usar credenciais reais.
- Não inclua `data/`, `.env`, `.venv/`, backups, chaves ou logs no pacote compartilhado.
- A publicação precisa de revisão da licença do código, dependências e recursos externos. O RC atual não é uma versão homologada.

## Proteção dos backups (RC3)

A conta administradora configura os destinos. O worker usa os privilégios do processo, sem incorporar senhas SMB nem segredos rclone na interface. A retenção só atua sobre BackupArtifact/BackupCopy com nome gerado e hash registrado. Alterações de configuração e execução compartilham um bloqueio para não associar resultados ao destino errado. A política padrão de migração mantém todos os arquivos anteriores, evitando excluir um dado que não pertence ao inventário de backup. Para nuvem, a verificação por download aumenta tráfego; o limite de cifragem é 256 MiB. Valide as permissões, a montagem de rede, a política do provedor e restauração com a chave original em instalação separada.
