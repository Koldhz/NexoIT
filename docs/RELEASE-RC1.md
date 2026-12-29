# NexoIT 1.0.0-rc1 — candidato para avaliação local

Data: 28/12/2026. Escopo exclusivo: `artifacts/NexoIT`, sem implantação no servidor ou alteração do painel original.

## Verificações executadas

- 147 testes Django aprovados, zero falhas; `manage.py check` sem problemas, `makemigrations --check --dry-run` sem alterações.
- Atualização da base NexoIT com migrações 0029 e 0030, snapshots anteriores preservados.
- Inicializador `--check-only`: preparação validada com runtime existente; não iniciou conta ou navegador do operador.
- HTTP loopback real com conta descartável e banco temporário: login com CSRF, inventário, administração de integrações, MFA, conhecimento local, manutenção, CSS e PNG QR.
- Decodificação independente do PNG usando ZXing: endereço esperado confirmado.
- Agente Windows com TLS real, CA de teste temporária, autenticação individual e rejeição de token/certificado inválidos. Ramo Linux testado com filesystem/`sysconf` simulados.
- Snapshot automático: geração, validação SQLite, registro de origem verificada e ausência de repetição imediata.
- MFA: seis vetores RFC 6238, bloqueio, rejeição de replay, recuperação de uso único, expiração de desafio e revogação de sessão.
- API: escopo, expiração, paginação, TLS e ciclo de credencial administrativa.
- `pip check`: sem incompatibilidades detectadas no runtime utilizado (não equivale a scanner de CVEs).

## Alterações de contrato

Os seis testes da base anterior divergiam do comportamento mais recente do painel: ações de equipamento foram movidas para a edição; cadastro de pessoa exige permissão e o computador é cadastrado separadamente; exclusão explícita remove os itens ainda vinculados e preserva registro histórico. Os testes foram reconciliados com esse contrato mantido, incluindo negações de acesso, POST/CSRF, revisões obsoletas, devolução, desmontagem e histórico. Nenhuma permissão foi ampliada para fazê-los passar.

## Limites da RC1

Versão destinada ao teste funcional no Windows, em `127.0.0.1`. Não é uma homologação de uso corporativo em rede, não depende de dados reais e não deve ser publicada ou migrada para produção. Linux/Docker, SSO federado, conectores com credenciais reais, capacidade/carga, scanner de vulnerabilidades, política de retenção e autorização de licenciamento/distribuição seguem como gates de produção. Antes de uso real, valide especialmente os fluxos de exclusão e recuperação.
