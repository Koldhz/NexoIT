'use strict';
// Local, dependency-free adapter to the preserved QR encoder. No network or shell.
const fs = require('fs');
const QRCode = require('../vendor/qrcode-terminal/vendor/QRCode');
const level = require('../vendor/qrcode-terminal/vendor/QRCode/QRErrorCorrectLevel');
const text = fs.readFileSync(0, 'utf8');
if (text.length > 512 || !/^[\x20-\x7e]+$/.test(text)) process.exit(2);
const qr = new QRCode(-1, level.M);
qr.addData(text);
qr.make();
process.stdout.write(JSON.stringify(qr.modules));
