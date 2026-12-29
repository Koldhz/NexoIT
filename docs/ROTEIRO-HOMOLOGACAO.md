# Roteiro de homologação — NexoIT RC3

Use uma instalação independente no computador de teste, somente com registros fictícios. Não conecte bancos, credenciais ou pastas de produção. Marque cada item como OK, Falha ou N/A. Os testes de nuvem e rede exigem acesso a destinos dedicados e autorizados.

## 1. Instalação e conta

- [ ] Extrair o pacote em uma pasta nova. Abrir Iniciar NexoIT.cmd. O navegador deve abrir no endereço local exibido pelo inicializador.
- [ ] Primeiro acesso: admin / NexoIT@Inicio2026. Criar uma senha privada de 12+ caracteres. A senha inicial não deve permitir entrar na conta existente.
- [ ] Sair e entrar novamente. Fechar/reabrir o inicializador; registros e senha devem persistir.
- [ ] Conferir a logo, ícones diferentes de Visão geral e Indicadores, espaçamento do dashboard, menu responsivo e ausência de Acesso aos servidores.
- [ ] Criar um técnico, conferir limites (não pode configurar destinos nem executar backups automáticos). Testar MFA e códigos de recuperação de uma conta de teste.

## 2. Cadastro e operações

- [ ] Criar setor, colaborador e computador fictícios; cadastrar RAM/SSD, monitor e patrimônio. Conferir detalhes e indicadores.
- [ ] Mover equipamento para estoque e devolver; verificar histórico. Gerar etiqueta QR e consultar ficha autenticada.
- [ ] Cadastrar serviço, licença com vencimento, manutenção, rotina diária e melhoria futura. Conferir alertas, filtros, conclusão e histórico.
- [ ] Criar checklist de entrada e saída de colaboradores e concluir uma etapa. Confirmar que não altera contas externas.
- [ ] Criar e editar artigo na Base de conhecimento local, buscar por título/categoria; verificar que não depende do osTicket.

## 3. Backup — mínimo obrigatório

- [ ] Em Backups, ativar padrão diário e aguardar o worker. Conferir último snapshot e histórico (sucesso, nome e tamanho).
- [ ] Editar rotina: semanal, marcar dois dias, alterar horário e retenção para 60 dias. Conferir próxima execução. Repetir com diário, quinzenal (data inicial), mensal (dia do mês) e 90 dias.
- [ ] Escolher um horário de teste alguns minutos à frente. Não deve executar antes; após o horário deve executar uma vez. Fechar o painel antes de outro horário previsto e reabrir depois: uma execução pendente deve ocorrer.
- [ ] Clicar Executar agora; aguardar o próximo ciclo. Não deve aparecer duas execuções automáticas para o mesmo horário.
- [ ] Configurar pasta adicional dedicada num disco de teste. Salvar e testar destino. Conferir “Destino testado”; nenhum arquivo de teste deve permanecer. Executar agora, confirmar arquivo .nexobak e histórico de cópia.
- [ ] Configurar pasta de rede dedicada (UNC ou montagem acessível). Salvar e testar. Repetir a execução e verificar o arquivo no compartilhamento. Não modificar ACLs corporativas.
- [ ] Opcional: configurar um remote rclone de teste (OneDrive, Google Drive, Dropbox ou S3); repetir teste, execução e confirmação no provedor; observar possíveis custos de egress. Para pasta sincronizada, verificar separadamente no cliente se enviou à nuvem.
- [ ] Desconectar somente o compartilhamento de teste ou configurar um caminho inexistente. Confirmar mensagem de destino indisponível e preservação do local. Restaurar acesso, testar novamente e confirmar nova cópia.
- [ ] Falta de espaço e retenção: NÃO encher um disco real nem envelhecer arquivos de produção. Execute o teste automatizado isolado abaixo. Ele simula disco cheio, cria arquivos antigos fictícios, verifica preservação do último, de terceiros e de cópias alteradas.
- [ ] Recuperar uma cópia em arquivo novo conforme docs/BACKUP.md, abrir em instância separada e conferir os registros fictícios. Registrar teste de restauração.

Comandos de validação local no diretório do projeto (Python do ambiente virtual):

```powershell
$env:DEBUG='true'
$env:NEXOIT_LOCAL_TEST='true'
python manage.py test panel.test_nexo_backup_v3 --noinput
python manage.py test --noinput
```

## 4. Integrações (somente ambientes de teste)

- [ ] Vincular osTicket com conta MySQL/MariaDB somente leitura; conferir sincronização, filtros, link para chamado e SLA (sem endpoint complementar aparece sem confirmação).
- [ ] Vincular página de status do Uptime Kuma; conferir disponibilidade e erro com link inválido.
- [ ] Cadastrar agente de inventário e emitir credencial REST de leitura; validar escopos, expiração, rotação/revogação e testar com HTTPS.
- [ ] Conferir auditoria de ações e que credenciais não são exibidas após a emissão ou nos logs.

## 5. Aprovação

- [ ] Nenhum erro inesperado, ação duplicada ou perda de dados.
- [ ] Evidência do snapshot, cópia externa e restauração real.
- [ ] Limites de segurança, retenção, tráfego e espaço aceitos.
- [ ] Registrar falhas e correções antes de uso real; revisar licença open source, dependências e implantação HTTPS/Docker antes da publicação.
