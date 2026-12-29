"""Single-slot SharePoint list transport. No Premium HTTP connector required."""
import json
import re
import os
import time
from uuid import UUID, uuid4
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

MAX_TEXT = 60000
QUEUE_TITLE = "PAINEL-TI-INVENTORY-V1"


class QueueError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _bounded(value):
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise QueueError("Dados da fila excedem o limite seguro.")
    return value


def _uuid(value):
    return str(UUID(value))


class GraphQueue:
    def __init__(self):
        tenant = _uuid(os.environ["INVENTORY_TENANT_ID"])
        client = _uuid(os.environ["INVENTORY_CLIENT_ID"])
        secret = os.environ["INVENTORY_CLIENT_SECRET"]
        site = os.environ["INVENTORY_QUEUE_SITE_ID"].split(",")
        host = os.getenv("INVENTORY_SHAREPOINT_HOST", "").lower()
        if not re.fullmatch(r"[a-z0-9-]+\.sharepoint\.com", host) or len(site) != 3 or site[0].lower() != host or not secret:
            raise QueueError("Identidade ou destino da fila invalido.")
        site_id = ",".join([site[0].lower(), _uuid(site[1]), _uuid(site[2])])
        list_id = _uuid(os.environ["INVENTORY_QUEUE_LIST_ID"])
        item = os.environ["INVENTORY_QUEUE_ITEM_ID"]
        if not item.isascii() or not item.isdecimal() or not 0 < int(item) < 2**31:
            raise QueueError("Item de fila invalido.")
        self.url = f"https://graph.microsoft.com/v1.0/sites/{site_id}/lists/{list_id}/items/{int(item)}"
        self.opener = build_opener(NoRedirect())
        data = urlencode({"grant_type": "client_credentials", "client_id": client,
                          "client_secret": secret, "scope": "https://graph.microsoft.com/.default"}).encode()
        token = self._open(Request(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                                   data=data, method="POST"))["access_token"]
        if not isinstance(token, str) or not token or len(token) > 100000:
            raise QueueError("Token invalido.")
        self.headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

    def _open(self, request):
        with self.opener.open(request, timeout=15) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise QueueError("Resposta Graph excessiva.")
        return json.loads(raw)

    def get(self):
        result = self._open(Request(self.url + "?$expand=fields", headers=self.headers))
        fields = result["fields"]
        etag = result.get("eTag") or result.get("@odata.etag")
        if fields.get("Title") != QUEUE_TITLE or not isinstance(etag, str) or not etag or etag == "*":
            raise QueueError("Fila inesperada ou sem ETag.")
        if fields.get("QueueState") not in ("Idle", "Pending", "Complete", "Failed"):
            raise QueueError("Estado da fila invalido.")
        return fields, etag

    def patch(self, etag, fields):
        return self._open(Request(self.url + "/fields", data=_json(fields).encode(),
                                  headers={**self.headers, "If-Match": etag}, method="PATCH"))

    def submit(self, etag, job, body):
        return self.patch(etag, {"QueueState": "Pending", "JobId": job,
                                 "RequestJson": body, "ResultJson": ""})

    def consume(self, fields, etag, job, body):
        result = self.result(fields, job, body)
        # Clear completed transient payload only after validating the correlated response.
        # A lost acknowledgement can cause replay; the Office Script guards idempotency.
        self.patch(etag, {"QueueState": "Idle", "JobId": "", "RequestJson": "", "ResultJson": ""})
        return result

    def execute(self, operation, changes, timeout):
        body = _bounded(_json({"operation": operation, "changes": changes or []}))
        fields, etag = self.get()
        status = fields["QueueState"]
        if status == "Pending":
            if fields.get("RequestJson") != body:
                raise QueueError("Fila ocupada por outro pedido; aguarde conclusao ou revisao.")
            job = _uuid(fields["JobId"])
        elif status == "Failed":
            raise QueueError("Fila bloqueada por falha anterior; revisar antes de reativar.")
        elif status == "Complete" and operation == "apply" and fields.get("RequestJson") == body:
            # Resume the acknowledgement of an identical committed request after a lost response.
            return self.consume(fields, etag, _uuid(fields["JobId"]), body)
        else:
            job = str(uuid4())
            self.submit(etag, job, body)
        deadline = time.monotonic() + timeout
        while True:
            fields, etag = self.get()
            if fields.get("JobId") != job or fields.get("RequestJson") != body:
                raise QueueError("Pedido substituido; resposta nao confiavel.")
            if fields["QueueState"] == "Complete":
                return self.consume(fields, etag, job, body)
            if fields["QueueState"] != "Pending":
                raise QueueError("Fila interrompida; revisar execucao no Power Automate.")
            if time.monotonic() >= deadline:
                raise QueueError("Pedido pendente no SharePoint; nenhuma nova escrita sera enviada enquanto estiver pendente.")
            time.sleep(min(5, max(0, deadline - time.monotonic())))

    @staticmethod
    def result(fields, job, body):
        if fields.get("JobId") != job or fields.get("RequestJson") != body:
            raise QueueError("Resposta nao corresponde ao pedido.")
        result = json.loads(_bounded(fields.get("ResultJson")))
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise QueueError("Retorno do Office Script invalido.")
        return result


def queue_flow(operation, changes=None):
    try:
        if operation not in ("read", "apply"):
            raise QueueError("Operacao invalida.")
        return GraphQueue().execute(operation, changes, timeout=300 if operation == "read" else 25)
    except QueueError:
        raise
    except (HTTPError, OSError, ValueError, TypeError, KeyError):
        # Never disclose tokens, Graph response bodies or employee data.
        raise QueueError("Falha na fila Graph; confira identidade, permissao e fluxo.") from None
