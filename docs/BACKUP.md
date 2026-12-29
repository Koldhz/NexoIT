# Backups — configuração e operação

## Escopo e comportamento

O NexoIT faz snapshot consistente do seu próprio SQLite, inclusive enquanto está em uso. O banco é aberto para leitura, copiado e verificado com integrity_check e foreign_key_check. O arquivo só entra no inventário depois da validação. O histórico local informa separadamente sucesso, falha e teste de restauração. Não é ferramenta de backup de PCs ou de outros servidores; para estes, cadastre uma rotina manual e use uma solução de backup apropriada.

## 1. Agenda

Em Backups, ative o padrão (02:00 todos os dias, 30 dias de retenção). A primeira execução fica na fila. Edite a rotina e selecione:

- Diário: todos os dias no horário escolhido.
- Semanal: marque um ou vários dias da semana.
- Quinzenal: escolha a primeira data; o sistema repete de 14 em 14 dias.
- Mensal: escolha dia 1 a 31; meses curtos utilizam o último dia.
- Intervalo em horas: compatibilidade com rotinas existentes e registros manuais.

O fuso é o da instalação (por padrão America/Sao_Paulo). O worker precisa estar ativo; se ficar desligado no horário, retoma a execução mais recente que ficou pendente, uma única vez. Clique em Executar agora para uma execução fora da agenda. Tentativas automáticas em erro têm intervalo de 15 minutos. 

## 2. Destino adicional

O backup local permanece em data/verified-backups. A cópia externa usa criptografia Fernet e o SHA-256 é conferido. Nunca compartilhe a SECRET_KEY com terceiros. Guarde a chave original em um local distinto e protegido.

| Destino | Como configurar |
|---|---|
| Disco/pasta local | Crie uma pasta dedicada fora de data/. Informe caminho absoluto. |
| Rede/NAS | Windows: caminho UNC (ex.: \\servidor\backups\nexoit) ou unidade de rede acessível; Linux: SMB/NFS montado fora do disco raiz. Não coloque usuário/senha no caminho. A conta do processo precisa de leitura, gravação e exclusão. |
| OneDrive/Google Drive/Dropbox | Pasta sincronizada pelo cliente, ou remote rclone previamente autorizado. O upload do cliente de sincronização não é confirmado pelo NexoIT. |
| AWS S3 / outro provedor | Instale rclone no host do worker e execute rclone config. Autorize um remote com privilégios restritos a uma pasta/bucket dedicado; informe remote:pasta na interface. Em Docker, o rclone e a configuração precisam existir dentro do worker ou ser disponibilizados por montagem explícita. |

Clique em Salvar e testar destino. O teste usa um arquivo temporário com dados sintéticos, verifica leitura/escrita e remove apenas esse arquivo. O worker aguarda o teste bem-sucedido para copiar os snapshots registrados. O botão Testar destino repete a verificação. O rclone realiza uma verificação SHA-256 por download, o que consome tráfego adicional e pode custar dados/egress em provedores pagos. 

## 3. Retenção

30/60/90 dias ou manter todas. A limpeza verifica registros de propriedade e SHA-256; remove apenas arquivos de backup criados pelo NexoIT a partir do RC3. Não varre nem apaga por extensão. O último snapshot válido local e a última cópia confirmada no destino corrente são preservados mesmo além do prazo. Se um arquivo não corresponder ao hash esperado, a limpeza para e sinaliza erro. Arquivos RC2/anteriores e backups de migração ficam fora da retenção automática. Mudança de destino não apaga o destino anterior. Para o rclone, a exclusão é feita no objeto exato, após verificação; regras de lixeira/versionamento do provedor podem manter versões e não liberar cota imediatamente.

## 4. Falhas

- Espaço insuficiente: a estimativa local/pasta verifica o tamanho necessário mais reserva de 16 MiB. As cotas remotas dependem da resposta do provedor. Não se exclui a última cópia para forçar espaço.
- Acesso negado: revise a conta do processo e as permissões do destino; não desative segurança.
- Rede ou montagem indisponível: confirme conexão e montagem; depois teste de novo.
- Erro de autenticação/cota/tempo limite: confira remote e conta do serviço. Logs não exibem mensagens contendo tokens ou caminhos de credenciais.
- Corrupção: preserve as cópias, verifique a fonte, restaure em outro arquivo. A retenção é suspensa se a última cópia não puder ser validada.
- Caso o disco do próprio banco esteja totalmente cheio, pode não ser possível gravar o histórico; consulte também o log do worker.

O limite da cópia cifrada externa é 256 MiB de snapshot por arquivo nesta versão. O backup local não tem esse limite. Não substitui uma estratégia corporativa de backup e recuperação.

## 5. Restauração

Nunca restaure por cima do banco em execução. Com a SECRET_KEY original e o ambiente Python do NexoIT, execute:

python manage.py recover_backup_copy ARQUIVO.sqlite3.nexobak RESTAURADO.sqlite3

O comando recusa sobrescrever arquivo existente. Valide a cópia em uma instalação separada desligada da produção. Para o backup local, use o arquivo .sqlite3 verificado. Faça teste de recuperação e registre o resultado na rotina.

## Referências de desenho

- Duplicati: https://docs.duplicati.com/getting-started/set-up-a-backup-in-the-ui
- Veeam: https://helpcenter.veeam.com/docs/agentforwindows/userguide/scheduled_backup_job.html
- rclone: https://rclone.org/commands/rclone_hashsum/

## RC7 - Nuvem em Linux sem navegador
No computador com navegador, baixe rclone e execute `rclone config --config nexoit-cloud.conf`. Crie uma conta Google Drive (`drive`), OneDrive (`onedrive`) ou Dropbox (`dropbox`) e autorize no navegador; conclua a escolha de unidade no OneDrive. Em Backups > Configurar destino, selecione o provedor, importe esse arquivo, informe a pasta e clique Salvar e testar destino. O arquivo contém autorização sensível, não envie por chat/email. A configuração efetiva do rclone fica no volume privado (permissão 0600); o banco armazena o destino, não o token. Para AWS S3 ou configuração avançada use `docker compose exec panel-sync rclone config` em `/opt/nexoit`; informe `remote:pasta` na interface. O teste é real, o upload só é confirmado após leitura e hash. Reautorize se o provedor revogar a conta.

## RC7 - Transferir backup para outra VM
No Histórico, baixe um snapshot `.nexobak` (até 256 MiB do SQLite antes da cifragem). Guarde a chave original separadamente, fora do servidor. No servidor de origem execute `sudo bash -c 'umask 077; sed -n "s/^SECRET_KEY=//p" /opt/nexoit/.env > /root/nexoit-recovery.key'`. Não mostre a chave ou envie para o chat. Transfira backup e chave por SFTP para uma VM nova com RC7 ou posterior, em rede isolada ou após desligar a origem, e execute `sudo bash /opt/nexoit/restaurar.sh ARQUIVO.nexobak CHAVE.key --confirm`. O script verifica a chave, banco e schema em um arquivo separado, faz backup do destino, para os serviços, restaura o banco, conserva o IP da nova VM e inicia os serviços. A senha e MFA da origem retornam. O arquivo é o snapshot do banco; arquivos de backup anteriores, certificados TLS e tokens do rclone não são transportados. Reautorize a nuvem e revise os conectores. Nunca mantenha duas instâncias restauradas operando sobre os mesmos serviços sem revisão.

## RC8 — Restaurar pela interface
1. Instale RC8 em uma VM isolada (ou atualize com atualizar-rc8.sh).
2. Em Backups > Restaurar backup, escolha o .nexobak e a chave original exportada conforme acima.
3. Clique Validar backup. Verifique nome, tamanho e resultado.
4. Confirme com a senha atual e a palavra RESTAURAR. Aguarde o reinício e entre com a conta e MFA da origem.
5. Confira os dados e revise as integrações antes de reativá-las. Rclone, certificados e arquivos históricos externos não são transportados.
O executor Linux é instalado automaticamente. Se falhar, consulte sudo journalctl -u nexoit-restore.service -n 80; o CLI restaurar.sh continua disponível. O backup validado expira em 15 minutos. Não teste sobre a única cópia operacional.

## RC10 — Chave pelo painel e histórico
Em Backups > Chave de recuperação, confirme a senha e baixe o arquivo .key. Ele contém o segredo da instância; mantenha-o em cofre seguro separado de todas as cópias. Faça isso antes de perder a instalação. Sem a chave original, um backup cifrado de uma VM perdida não é recuperável. Na mesma instância, deixe o campo de chave vazio. Para outra instalação, selecione a chave original.
Backups > Histórico de restaurações registra as solicitações feitas pela interface, datas, arquivos, tamanhos e resultados. O diário é mantido no volume de dados fora do SQLite, portanto sobrevive à substituição do banco na mesma VM; não acompanha automaticamente o snapshot para outra VM.
