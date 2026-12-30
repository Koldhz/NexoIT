# Segurança do NexoIT

## Versões e uso responsável

A versão 1.0.0-rc22 é experimental, sem manutenção futura planejada. Para avaliar em uma VM isolada, use HTTPS, senha exclusiva, MFA administrativo, backups verificados e permissões mínimas.

## Relatar vulnerabilidades

Não publique exploits, credenciais, bancos ou dados pessoais em issues públicas. Após a abertura do repositório, utilize o canal privado de relato de vulnerabilidades do GitHub, se habilitado. Se ainda não estiver disponível, procure o mantenedor por um canal privado antes de divulgar os detalhes.

Inclua versão, ambiente, passos para reproduzir em uma instalação própria, impacto observado e, se possível, uma sugestão de correção. Remova dados sensíveis. Nunca teste instâncias de terceiros sem autorização.

## Controles e riscos conhecidos

Consulte o [modelo de ameaças](docs/SECURITY.md), os detalhes da [revisão RC20](docs/REVISAO-SEGURANCA-RC20.md) e o [guia de implantação](docs/INSTALACAO-VM.md). Testes automatizados são evidências específicas, não prova de ausência de vulnerabilidades. A análise de dependências, imagens Docker e segredos precisa ser refeita a cada release.
