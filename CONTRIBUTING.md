# Contribuindo com o NexoIT

Obrigado pelo interesse em melhorar o projeto. Faça mudanças em uma cópia de teste, nunca em um servidor de produção.

## Desenvolvimento local

1. Clone ou extraia o código e crie um ambiente Python separado.
2. Instale as dependências de `requirements-local.txt`.
3. Para avaliação no Windows, execute `Iniciar NexoIT.cmd`.
4. Para testes, configure uma chave aleatória separada e `NEXOIT_LOCAL_TEST=true`. O comando `python manage.py test` usa banco de testes. Execute também `python manage.py check`.

O [guia do código](docs/DEVELOPMENT.md) detalha pastas e responsabilidades. Não reutilize o banco, `.env` ou segredos de outra instalação.

## Envie uma mudança pequena e verificável

- Descreva o problema, como reproduzi-lo e o comportamento esperado.
- Para correções, inclua um teste de regressão quando possível.
- Use nomes claros e comentários para explicar decisões, limites e regras de negócio; não repita o que a linha já mostra.
- Para mudanças visuais, inclua capturas com dados fictícios. Para autenticação, dados e backups, descreva permissões, falhas e recuperação.
- Execute os testes aplicáveis e informe o que não foi possível validar.

Não inclua dados pessoais, tokens, certificados privados, backups, arquivos `.env`, logs ou dados de produção. Questões de segurança devem seguir a política em [SECURITY.md](SECURITY.md).
