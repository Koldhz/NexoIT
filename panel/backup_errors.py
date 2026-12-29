"""Classificações seguras: não exibimos dados de conexão/credenciais vindos das exceções."""
import errno
import shutil
import sqlite3
import subprocess
from pathlib import Path

RESERVE = 16 * 1024 * 1024

class BackupFailure(Exception):
    pass


def error_code(notes):
    """Códigos públicos estáveis, inclusive para eventos gravados em versões anteriores."""
    text = (notes or '').casefold()
    for terms, code in (
        (('espaço', 'cota'), 'BKP-SPACE'),
        (('permissão', 'acesso negado', 'autenticação'), 'BKP-AUTH'),
        (('tempo limite',), 'BKP-TIMEOUT'),
        (('rede', 'destino não encontrado', 'montagem', 'conectividade'), 'BKP-NET'),
        (('integridade', 'corromp', 'sha-256'), 'BKP-INTEGRITY'),
        (('banco ocupado',), 'BKP-BUSY'),
    ):
        if any(term in text for term in terms):
            return code
    return 'BKP-FAIL'

def require_space(path, required):
    free = shutil.disk_usage(path).free
    if free < required + RESERVE:
        raise BackupFailure(f'Espaço insuficiente: {free//1048576} MiB livres; necessários ao menos {(required+RESERVE+1048575)//1048576} MiB. Libere espaço ou altere o destino.')

def explanation(exc):
    if isinstance(exc, BackupFailure):
        return str(exc)
    if isinstance(exc, subprocess.TimeoutExpired):
        return 'Tempo limite de conexão/transferência excedido. Verifique a rede e tente novamente.'
    if isinstance(exc, sqlite3.Error):
        code = getattr(exc, 'sqlite_errorcode', 0) or 0
        if code & 255 == sqlite3.SQLITE_FULL:
            return 'Espaço insuficiente no disco do banco de dados.'
        if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return 'Banco ocupado. Uma nova tentativa será feita.'
        return 'Falha ao ler ou verificar a integridade do banco SQLite.'
    if isinstance(exc, OSError):
        if exc.errno in (errno.ENOSPC, getattr(errno,'EDQUOT',122)) or getattr(exc,'winerror',None) in (39,112,1816):
            return 'Espaço insuficiente ou cota excedida no armazenamento.'
        if isinstance(exc, PermissionError) or getattr(exc,'winerror',None) in (5,86,1326):
            return 'Acesso negado. Confira a conta do serviço e as permissões de leitura, gravação e exclusão.'
        if isinstance(exc, FileNotFoundError) or exc.errno in (errno.ENETUNREACH,errno.EHOSTUNREACH,errno.ENETDOWN,errno.ETIMEDOUT) or getattr(exc,'winerror',None) in (53,64,67,121):
            return 'Destino não encontrado ou indisponível. Confira o caminho, compartilhamento e conexão de rede.'
        return 'Falha de entrada/saída. Verifique disco, permissões e conectividade.'
    return 'Falha de verificação ou configuração. Confira o destino e tente novamente.'

def rclone_error(stderr):
    detail = (stderr or '').lower()
    if any(word in detail for word in ('quota', 'insufficientstorage', 'disk full', 'no space', 'storage limit', '507')):
        return BackupFailure('Cota ou espaço insuficiente no destino remoto.')
    if any(word in detail for word in ('permission', 'access denied','forbidden','unauthorized','401','403','authentication','invalid_grant')):
        return BackupFailure('Autenticação ou permissão recusada pelo destino remoto. Revise a autorização do rclone.')
    if any(word in detail for word in ('timeout','connection','network','dns','unreachable')):
        return BackupFailure('Falha de conectividade com o destino remoto.')
    return BackupFailure('O rclone não concluiu a operação. Verifique o remote e as permissões.')
