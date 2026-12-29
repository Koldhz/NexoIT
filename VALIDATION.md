# Validação da RC21

O painel rodou em uma VM Linux com domínio próprio e HTTPS. A imagem passou nos 207 testes automatizados e nas verificações de dependências e migrações. A cópia de um arquivo de teste com o `rclone` também funcionou.

A análise de 29/12/2026 encontrou zero avisos críticos. As atualizações reduziram os avisos altos de 55 para 1 na aplicação e de 22 para 9 no proxy. Os avisos restantes estão nos executáveis do `rclone` e do Caddy. Ainda não há versões estáveis publicadas desses executáveis que incorporem todas as correções.

O HTTPS envia HSTS para o endereço do painel. A proteção dos subdomínios e a opção de preload foram testadas e podem ser ativadas quando o domínio atende aos requisitos. [Configuração de HTTPS](docs/INSTALACAO-VM.md#domínio-público-opcional)

Use uma VM de teste. A checagem de segurança do GitHub falha se houver avisos altos ou críticos.
