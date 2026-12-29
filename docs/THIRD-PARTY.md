# Componentes de terceiros — RC1 privada

- Consulte `requirements*.txt` para as versões de Django, PyMySQL, Pillow, cryptography, Gunicorn e qrcode. Consulte os avisos de licença dos respectivos pacotes. O inicializador local pode usar o gerador QR alternativo quando necessário.
- A imagem Linux usa o executável do [rclone 1.76.1](https://github.com/rclone/rclone/tree/v1.76.1), distribuído sob a [licença MIT](https://github.com/rclone/rclone/blob/v1.76.1/COPYING).
- QR fallback: `vendor/qrcode-terminal/` contém os arquivos do pacote qrcode-terminal 0.12.0 (Apache-2.0) e QRCode for JavaScript de Kazuhiko Arase (MIT), extraídos de cache npm local; avisos e fontes preservados. O adaptador está em `scripts/qr_matrix.js`. ZXing foi utilizado apenas em teste independente, não incluído no produto.
- Fonte Inter: `static/fonts/inter-OFL.txt`. Ícones de sistemas: avisos em `static/os-icons/DEVICON-LICENSE.txt` e `SOURCES.txt`. Marcas de sistemas pertencem aos titulares.

Esta lista não é certificação de conformidade, SBOM formal nem autorização para publicar. A licença do código NexoIT, origem dos recursos herdados, avisos de terceiros e permissão de distribuição devem ser confirmados antes de liberar o código publicamente.
