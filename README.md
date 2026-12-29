# NexoIT

**Inventário, rotinas e backups de TI em um painel auto-hospedado.**

O NexoIT roda na sua VM e reúne equipamentos, licenças e manutenções num só painel.

Versão atual **1.0.0-rc21**, validada em Linux com domínio próprio e HTTPS.

## Instalar em uma VM

Use uma VM dedicada com Ubuntu ou Debian. Reserve 2 vCPUs, 4 GB de RAM e 25 GB de disco.

1. Baixe o código em **Code → Download ZIP**, copie o ZIP para a VM e extraia.
2. Dentro da pasta extraída, execute:

   ```bash
   sudo bash instalar.sh
   ```

3. Abra o endereço indicado no terminal, entre com a senha inicial e configure o segundo fator. Se o navegador não confiar no certificado, siga o guia de instalação para importar o certificado da VM.

[Guia de instalação e atualização](docs/INSTALACAO-VM.md) · [Guia de uso](docs/GUIA-USUARIO.md) · [Avaliação local no Windows](LEIA-ME-PRIMEIRO.md)

![Visão geral do NexoIT com dados fictícios](docs/painel.png)

## Status

Código aberto para avaliação e implantação em VM dedicada. Antes de uso em produção, valide no seu ambiente e consulte os [resultados dos testes](VALIDATION.md), que registram o que já foi verificado e as pendências conhecidas.

[Licença MIT](LICENSE) · [Avisos de terceiros](docs/THIRD-PARTY.md)
