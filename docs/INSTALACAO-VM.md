# Instalação em VM Linux — NexoIT RC22

## Antes de iniciar

- VM Debian ou Ubuntu suportada pelo Docker Engine, com IPv4 fixo e acesso à internet para baixar dependências (não execute no host Proxmox).
- Sugestão inicial para homologação: 2 vCPU, 4 GB RAM e 25 GB de disco; ajuste conforme volume de dados e backups.
- A estação de teste precisa alcançar o IP da VM, pela rede local ou VPN, na porta TCP 9443.
- O instalador não altera o IP, roteador, firewall ou regras do Proxmox. Não faça encaminhamento público de porta durante a homologação.

## Instalar

Envie o ZIP para a VM por SFTP/SCP (por exemplo, WinSCP), entre na pasta onde o arquivo está e execute:

```bash
sudo apt-get install -y unzip  # somente se unzip ainda não estiver instalado
unzip NexoIT-v1.0.0-rc22.zip
cd NexoIT
sudo bash instalar.sh
```

Se mais de um IP for encontrado, o instalador pergunta qual usar. Também é possível informar `--ip IP_DA_VM` e `--port 9443` na linha de comando. Use a porta e o IP exibidos no final. O Docker publica apenas o proxy HTTPS no IP escolhido; o servidor Django não tem porta publicada.

O instalador cria uma chave exclusiva, prepara os três serviços, verifica HTTPS com a CA local e cria a conta `admin` somente em uma instalação vazia. Guarde a senha gerada no primeiro uso. A senha de instalação do modo Windows não funciona na VM. Escaneie o QR Code do MFA no primeiro login e guarde os códigos de recuperação.

## Certificado HTTPS sem domínio

O endereço é `https://IP_DA_VM:9443`. O Caddy cria uma CA privada e um certificado para o IP. No computador de teste, transfira o arquivo público `NexoIT-CA.crt` por SSH/SCP autenticado. Compare a impressão digital do arquivo com a mostrada pelo instalador (`openssl x509 -in NexoIT-CA.crt -noout -fingerprint -sha256` na VM). No Windows, importe em Autoridades de Certificação Raiz Confiáveis do usuário atual; em outros sistemas, use o armazenamento de confiança correspondente. Não instale uma CA que não tenha verificado, nem compartilhe a chave privada da CA. A confiança é específica à instância e precisa ser configurada nos clientes de teste. Remova a CA se abandonar a VM.

O acesso de fora da rede requer rota até a VM. Prefira VPN, sem exposição pública. A versão é candidata e ainda precisa de homologação antes de publicar na internet.

## Operação

Execute em `/opt/nexoit`:

```bash
sudo docker compose ps
sudo docker compose logs --tail=80
sudo docker compose stop
sudo docker compose start
```

Rodar `sudo bash instalar.sh` novamente preserva a configuração, o banco e as contas (não use `docker compose down -v`). Se perder a senha, use `sudo docker compose exec panel-web python manage.py changepassword admin` no console autenticado da VM; o MFA não é desativado por esse comando. Os serviços têm política de reinício automático. Não copie o arquivo `.env` nem a CA privada para o ZIP ou repositório. Guarde o `.env` separadamente e com segurança: a chave é necessária para recuperar os backups criptografados.

## Backup externo

- O backup local funciona no volume de dados. Configure agenda e retenção na interface.
- Para SMB/NFS, configure o compartilhamento no Linux e disponibilize-o a ambos os containers por montagem Docker, com acesso de escrita pelo UID 10001. Use o caminho do container na interface. A montagem precisa continuar disponível após reinício; não use uma pasta local vazia como destino de rede. Consulte `BACKUP.md`. Esta etapa depende da infraestrutura escolhida e não é executada automaticamente pelo instalador.
- Para nuvem, configure o remote com `sudo docker compose exec panel-sync rclone config`; o arquivo de configuração fica no volume privado de dados. Depois selecione o remote na interface. Use as credenciais próprias da instalação e teste a cópia e a restauração. O acesso real a nuvens e compartilhamentos deve ser homologado.

## Checklist mínimo

1. `docker compose ps`: confirme serviços em execução; painel saudável.
2. Abra o endereço HTTPS, login `admin`, configure MFA, faça novo login.
3. Cadastre um equipamento, um artigo e confira navegação e painéis.
4. Execute backup local e teste restauração em arquivo separado.
5. Se usar destino externo, teste conexão, cópia, erro de permissão/espaço e retenção conforme `ROTEIRO-HOMOLOGACAO.md`.
6. Reinicie a VM e confirme acesso, dados e agenda preservados.

Instalação real em Docker/Linux deve ser confirmada nesta VM; os testes locais não substituem essa validação.

## Atualizar uma VM RC4
Extraia o pacote de atualização em pasta separada e execute `sudo bash NexoIT-atualizacao-rc5/atualizar-rc5.sh /tmp/NexoIT` (substitua o caminho se necessário). O atualizador salva uma cópia privada do código e banco antes de recriar os serviços. A atualização não altera o IP, a chave SECRET_KEY, o MFA existente nem os volumes.

## Recuperação de RC4/RC5 e teste de reinício
O Ubuntu pode limpar `/tmp` no boot. Não instale uma nova instância sobre volumes existentes. Se os containers ainda existem, extraia RC6 em uma pasta separada (por exemplo `/root/nexoit-rc6`) e execute `sudo bash recuperar-rc6.sh`. A chave original é recuperada da configuração do container se `.env` foi perdido; não é mostrada no terminal. O banco é copiado e validado antes da reconstrução. O Compose mantém o nome de projeto `nexo-it` e os volumes originais.

Confirme `systemctl is-enabled nexoit`, `systemctl status nexoit` e `cd /opt/nexoit && docker compose ps`. Depois reinicie a VM e verifique o HTTPS. A execução real em Linux deve ser homologada. Guarde o `.env` em backup seguro fora da VM.

## Atualizar uma instalação existente
Extraia o pacote completo RC22 separadamente e execute `sudo bash atualizar-rc21.sh`. O script atualiza `/opt/nexoit`, verifica a chave original e preserva os volumes.

## Domínio público (opcional)
Aponte um registro DNS A ao IP público da VM, remova registros AAAA incorretos e encaminhe TCP 80 e 443 à VM. Não é necessário comprar certificado.
Instalação nova: `sudo bash instalar.sh --domain painel.exemplo.com`.
Instalação existente RC21: acesse **Administração > Endereço e domínio**, informe o domínio, verifique o DNS, confirme sua senha e clique em Aplicar domínio e HTTPS. Aguarde e acesse a nova URL. Se o painel não voltar, confira `sudo journalctl -u nexoit-restore.service -n 80 --no-pager` pelo SSH. Alternativa: `sudo bash /opt/nexoit/configurar-dominio.sh painel.exemplo.com`. Os agentes antigos precisam de nova configuração se a URL ou CA mudar.
O script usa a configuração ACME do Caddy, mantém a chave e o volume existentes, e verifica HTTPS com a CA pública. Se o DNS, portas ou emissão falharem, tenta retornar ao acesso anterior. O firewall e DNS não são modificados pelo NexoIT. Em instalações IP privadas, mantenha o modo TLS interno. Não publique uma versão candidata sem homologação de segurança.

O painel envia HSTS para o endereço que você usa. Se todos os subdomínios desse endereço também usam HTTPS permanentemente, você pode definir `NEXOIT_HSTS_INCLUDE_SUBDOMAINS=true` no `.env` e recriar o serviço web. Defina `NEXOIT_HSTS_PRELOAD=true` somente se você pretende [cadastrar o domínio na lista de preload](https://hstspreload.org/) e cumpre os requisitos. O cadastro é separado da configuração no painel.
