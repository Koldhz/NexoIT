# Comece aqui

## VM Linux no Proxmox (Debian ou Ubuntu)

1. Copie o ZIP para a VM com IP fixo e extraia dentro de uma pasta própria.
2. Entre na pasta `NexoIT` e execute: `sudo bash instalar.sh`.
3. O instalador copia os arquivos para `/opt/nexoit`, ativa a inicialização automática e detecta o IP (ou permite escolher), prepara Docker, inicia o painel e mostra a URL, a senha exclusiva de `admin` e o certificado público `NexoIT-CA.crt`.
4. Transfira o certificado por SSH/SCP e confira a impressão digital SHA-256 exibida na VM antes de confiar nele no computador de teste. Acesse a URL e configure MFA no primeiro login.

Para informar o IP diretamente, use `sudo bash instalar.sh --ip 192.168.1.50` (exemplo; substitua pelo seu IP). A porta padrão é 9443. Para detalhes de uso, rede, backup e recuperação, consulte `docs/INSTALACAO-VM.md`.

## Windows
1. Extraia o ZIP para uma pasta onde você tenha permissão de escrita.
2. Tenha o Python instalado. Clique duas vezes em **Iniciar NexoIT.cmd**. As dependências são preparadas na primeira execução; ela pode exigir internet.
3. O navegador abre em **http://127.0.0.1:8765** (ou na próxima porta livre).
4. No primeiro acesso: usuário **admin**, senha de instalação **NexoIT@Inicio2026**. Escolha imediatamente uma senha privada de no mínimo 12 caracteres. A senha de instalação não dá acesso ao painel.
5. Mantenha o inicializador aberto enquanto estiver utilizando o aplicativo. Para parar, feche o inicializador com Ctrl+C.

## Atualizar uma VM existente

Extraia o ZIP em outra pasta e execute `sudo bash atualizar-rc21.sh` dentro de NexoIT. O atualizador preserva o banco, volumes e chave da instalação.

## Configure apenas o necessário
- Cadastre equipamentos e pessoas sem precisar de conectores externos.
- Em Backups, ative a rotina padrão (diário às 02:00, 30 dias), configure o horário/dias/retenção e escolha uma segunda cópia se desejar. O guia de configuração e o roteiro completo estão em docs/BACKUP.md e docs/ROTEIRO-HOMOLOGACAO.md.
- Em Administração > Endereço e domínio, configure seu domínio público (opcional); prepare o DNS e as portas 80/443 antes.
- Em Integrações, vincule osTicket e Uptime Kuma somente se você já os utiliza.
- Em Base de conhecimento, escreva seus procedimentos diretamente no painel.

**Importante:** este pacote é uma versão candidata local. Nunca copie bancos, chaves e arquivos `.env` para o repositório. A configuração de produção e o Docker estão no README. Para contribuir, leia docs/DEVELOPMENT.md.
