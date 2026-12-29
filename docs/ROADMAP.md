# Roadmap

## v0.1 — fundação
- [x] Cópia independente, marca, banco, configurações, setores sem dados iniciais.
- [x] Cadastro de backups com execuções e testes de restauração.
- [x] Inventário de rede (IP/VLAN).
- [ ] Revisão completa de licenças e segredos, autorização, testes Docker.
- [x] Inicialização Windows guiada, preparação e migrações automáticas; dados iniciais vazios.

## v0.2 — ativos
- [x] Agente opcional Windows/Linux, identidade de dispositivo e coleta mínima. Windows e HTTPS real testados; Linux coberto por simulação, execução em Linux real pendente.
- [x] Gestão quantitativa de licenças; importação/exportação JSON parcial de estoque com validação prévia.
- [x] QR Code autenticado: PNG gerado offline e conteúdo decodificado de forma independente.
- [x] Manutenção e garantia com histórico preservado mesmo após exclusão do ativo.

## v0.3 — operação
- [x] Base de conhecimento local e checklists de admissão/desligamento.
- [x] Snapshot SQLite agendado pelo worker, com integridade e registro de resultado; cópia externa e restauração integral ainda dependem da instalação.
- [x] Indicadores operacionais agregados e relatório CSV de snapshot atual.

## v0.4 - segurança, integração e instalação
- [x] MFA TOTP, recuperação de uso único, bloqueio, proteção e revogação de sessões.
- [x] API REST de leitura documentada e tela administrativa para credenciais/integrações.
- [x] Inicializador Windows local; backup anterior à atualização e migração guiada.
- [ ] Validação dos conectores em serviços externos dedicados e autenticação corporativa federada (opcional).

## v1.0
- [x] Revisão de regressões herdadas, verificação local, documentação e preparação da RC1.
- [ ] Homologação Linux/Docker, testes de carga, scanner de vulnerabilidades e CI externo; revisar licença definitiva e autorização antes de distribuição open source.
