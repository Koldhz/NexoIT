import re
from datetime import datetime
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
import pymysql
from django.conf import settings
from django.utils import timezone

def table_prefix():
    prefix = settings.OSTICKET_PREFIX
    if not re.fullmatch(r'[a-zA-Z0-9_]+', prefix):
        raise ValueError('Prefixo de tabelas inválido.')
    return prefix

def connect():
    ssl = {'ca': settings.OSTICKET_TLS_CA, 'check_hostname': True} if settings.OSTICKET_TLS_CA else None
    return pymysql.connect(host=settings.OSTICKET_HOST, port=settings.OSTICKET_PORT, user=settings.OSTICKET_USER, password=settings.OSTICKET_PASSWORD, database=settings.OSTICKET_NAME, charset='utf8mb4', cursorclass=pymysql.cursors.DictCursor, connect_timeout=10, read_timeout=30, write_timeout=10, ssl=ssl)

def local_datetime(value):
    if not isinstance(value, datetime):
        raise ValueError('Data inválida no osTicket')
    return timezone.make_aware(value, ZoneInfo(settings.OSTICKET_TIME_ZONE)) if timezone.is_naive(value) else value

class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ['script', 'style']:
            self.ignored += 1
        if not self.ignored and tag in ['p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'tr']:
            self.parts.append('\n' + ('• ' if tag == 'li' else ''))

    def handle_endtag(self, tag):
        if tag in ['script', 'style']:
            self.ignored = max(0, self.ignored - 1)
        if not self.ignored and tag in ['p', 'div', 'li', 'h1', 'h2', 'h3', 'tr']:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)

def article_text(html):
    if len(html) > 2_000_000:
        raise ValueError('Artigo muito grande.')
    parser = ArticleText()
    parser.feed(html)
    parser.close()
    return re.sub(r'\n{3,}', '\n\n', ''.join(parser.parts)).strip()
