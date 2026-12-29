from unittest import TestCase
from unittest.mock import patch
from panel.inventory_graph_queue import GraphQueue, QueueError, _json, QUEUE_TITLE
from uuid import uuid4

class QueueTests(TestCase):
    def fixture(self, status="Idle", request=None, job=None, result=None):
        return ({"Title": QUEUE_TITLE, "QueueState": status, "JobId": job,
                 "RequestJson": request, "ResultJson": result}, '"1"')

    def test_submit_and_correlate(self):
        q = GraphQueue.__new__(GraphQueue)
        job = str(uuid4())
        body = _json({"operation":"read","changes":[]})
        response = _json({"ok":True,"rows":[]})
        with patch.object(q, "get", side_effect=[self.fixture(), self.fixture("Complete", body, job, response)]), patch.object(q,"submit") as submit, patch.object(q,"patch") as clear, patch("panel.inventory_graph_queue.uuid4", return_value=job):
            self.assertEqual(q.execute("read", [], 0), {"ok":True,"rows":[]})
            submit.assert_called_once_with('"1"', job, body)
            clear.assert_called_once_with('"1"', {"QueueState":"Idle","JobId":"","RequestJson":"","ResultJson":""})

    def test_pending_other_job_is_not_overwritten(self):
        q = GraphQueue.__new__(GraphQueue)
        with patch.object(q,"get",return_value=self.fixture("Pending","different",str(uuid4()))), patch.object(q,"submit") as submit:
            with self.assertRaises(QueueError):
                q.execute("read", [], 0)
            submit.assert_not_called()

    def test_pending_same_request_is_resumed_without_duplicate_write(self):
        q = GraphQueue.__new__(GraphQueue)
        job = str(uuid4())
        body = _json({"operation":"apply","changes":[{"id":1}]})
        with patch.object(q,"get",side_effect=[self.fixture("Pending",body,job),self.fixture("Complete",body,job,_json({"ok":True}))]), patch.object(q,"submit") as submit, patch.object(q,"patch"):
            self.assertEqual(q.execute("apply",[{"id":1}],0),{"ok":True})
            submit.assert_not_called()

    def test_timeout_leaves_pending(self):
        q = GraphQueue.__new__(GraphQueue)
        job = str(uuid4())
        body = _json({"operation":"apply","changes":[]})
        with patch.object(q,"get",return_value=self.fixture("Pending",body,job)), patch.object(q,"submit") as submit:
            with self.assertRaises(QueueError):
                q.execute("apply",[],0)
            submit.assert_not_called()

    def test_response_mismatch_never_acknowledged(self):
        q = GraphQueue.__new__(GraphQueue)
        body = _json({"operation":"read","changes":[]})
        with patch.object(q,"get",side_effect=[self.fixture("Pending",body,str(uuid4())),self.fixture("Complete",body,str(uuid4()),_json({"ok":True}))]):
            with self.assertRaises(QueueError):
                q.execute("read",[],0)

    def test_payload_limit_and_failed_state(self):
        q = GraphQueue.__new__(GraphQueue)
        with patch.object(q,"get") as get:
            with self.assertRaises(QueueError):
                q.execute("apply",["x"*60001],0)
            get.assert_not_called()
        with patch.object(q,"get",return_value=self.fixture("Failed")),patch.object(q,"submit") as submit:
            with self.assertRaises(QueueError):
                q.execute("read",[],0)
            submit.assert_not_called()
