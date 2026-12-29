from copy import deepcopy
from datetime import timedelta
import hashlib
from io import StringIO
import json
from pathlib import Path
import tempfile

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import ServerAccessSource, ServerAccessEvent


@override_settings(SECURE_SSL_REDIRECT=False, NEXO_LEGACY_SERVER_ACCESS=True)
class ServerAccessTests(TestCase):
    token = 'synthetic_token_0123456789_abcdefghijklmnopqrstuvwxyz'

    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser('access-admin',password='synthetic-Password-842!')
        cls.tech = get_user_model().objects.create_user('access-tech',password='synthetic-Password-842!')

    def setUp(self):
        self.source = ServerAccessSource.objects.create(name='SERVER-TEST',enabled=True,allowed_ip='192.0.2.10',
            token_hash=hashlib.sha256(self.token.encode()).hexdigest())
        self.other = ServerAccessSource.objects.create(name='OTHER-TEST',enabled=True,allowed_ip='192.0.2.11',
            token_hash=hashlib.sha256(('another_'+self.token).encode()).hexdigest())
        self.agent = Client(enforce_csrf_checks=True)

    def event(self, event_id=21, record_id=42, **overrides):
        value={'channel':'security' if event_id==4625 else 'session','record_id':record_id,
            'event_id':event_id,'occurred_at':timezone.now().isoformat(),
            'account':'SERVER-TEST\\synthetic-user','ip_address':'192.0.2.50',
            'session_id':'' if event_id==4625 else '1','logon_type':'3' if event_id==4625 else '',
            'failure_code':'0xc000006d' if event_id==4625 else ''}
        value.update(overrides)
        return value

    def send(self, events, token=None, source='SERVER-TEST', client=None, secure=True, gap=False, **options):
        return (client or self.agent).post(reverse('server_access_ingest'),
            data=json.dumps({'schema_version':1,'events':events,'gap_detected':gap}),
            content_type='application/json',secure=secure,
            HTTP_AUTHORIZATION='Bearer '+(token if token is not None else self.token),
            HTTP_X_ACCESS_SOURCE=source,REMOTE_ADDR=options.pop('REMOTE_ADDR','192.0.2.10'),**options)

    def test_real_ingest_and_retries_are_idempotent_and_bound_to_source(self):
        events=[self.event(21),self.event(4625)]  # record IDs can coincide in distinct channels.
        self.assertEqual(self.send(events).json(),{'accepted':2,'created':2})
        self.assertEqual(self.send(events).json(),{'accepted':2,'created':0})
        self.assertEqual(ServerAccessEvent.objects.count(),2)
        self.assertTrue(all(event.notify for event in ServerAccessEvent.objects.all()))
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_seen_at)
        self.assertEqual(self.send(events,source=self.other.name,REMOTE_ADDR='192.0.2.11').status_code,401)
        self.assertFalse(self.other.events.exists())

    def test_denials_do_not_write_events_or_heartbeat_even_with_admin_cookie(self):
        self.agent.force_login(self.admin)
        for token in ['', 'invalid', 'x'*50]:
            self.assertEqual(self.send([self.event()],token=token).status_code,401)
        self.assertEqual(self.send([self.event()],secure=False).status_code,400)
        self.source.enabled=False;self.source.save()
        self.assertEqual(self.send([self.event()]).status_code,401)
        self.source.refresh_from_db()
        self.assertIsNone(self.source.last_seen_at)
        self.assertFalse(ServerAccessEvent.objects.exists())

    def test_invalid_entire_batch_leaves_no_partial_changes(self):
        bad_values=[{'event_id':1149},{'channel':'unexpected'},{'record_id':True},
            {'record_id':0},{'ip_address':'invalid'},{'occurred_at':'2026-10-16T10:00:00'},
            {'occurred_at':(timezone.now()+timedelta(hours=1)).isoformat()},
            {'account':'x'*385},{'account':'bad\naccount'},{'failure_code':'invalid'},
            {'session_id':'x'},{'extra':'field'}]
        for bad in bad_values:
            with self.subTest(bad=bad):
                self.assertEqual(self.send([self.event(record_id=1),self.event(**{'record_id':2,**bad})]).status_code,400)
                self.assertFalse(ServerAccessEvent.objects.exists())
                self.source.refresh_from_db();self.assertIsNone(self.source.last_seen_at)
        self.assertEqual(self.send([self.event(record_id=i+1) for i in range(101)]).status_code,400)

    def test_conflicting_duplicate_rolls_back_whole_batch(self):
        original=self.event()
        self.assertEqual(self.send([original]).status_code,200)
        conflicting=deepcopy(original);conflicting['account']='changed'
        self.assertEqual(self.send([self.event(record_id=99),conflicting]).status_code,409)
        self.assertEqual(ServerAccessEvent.objects.count(),1)
        self.assertEqual(ServerAccessEvent.objects.get().account,original['account'])

    def test_old_imports_are_history_without_notifications_and_log_reset_is_distinct(self):
        old=self.event(25,occurred_at=(timezone.now()-timedelta(days=3)).isoformat())
        new=self.event(25)
        self.assertEqual(self.send([old,new]).status_code,200)
        self.assertEqual(ServerAccessEvent.objects.filter(notify=True).count(),1)
        self.assertEqual(ServerAccessEvent.objects.filter(record_id=42).count(),2)

    def test_admin_only_history_and_feed_escape_untrusted_account(self):
        value=self.event(account='<script>alert(1)</script>')
        self.assertEqual(self.send([value]).status_code,200)
        for user in (None,self.tech):
            if user:self.client.force_login(user)
            for name in ('server_access','server_access_notifications'):
                response=self.client.get(reverse(name))
                self.assertEqual(response.status_code,403 if user else 302)
                self.assertNotIn(value['account'].encode(),response.content)
        self.client.force_login(self.admin)
        response=self.client.get(reverse('server_access'))
        self.assertContains(response,'&lt;script&gt;')
        self.assertNotContains(response,value['account'])
        self.assertNotContains(response,'server-access.js')
        self.assertEqual(self.client.get(reverse('server_access_notifications')).json()['events'],[])
        feed=self.client.get(reverse('server_access_notifications'),{'after':0}).json()
        self.assertEqual(feed['events'][0]['kind'],'logon')

    def test_feed_pages_without_skipping_and_distinguishes_alert_kinds(self):
        self.client.force_login(self.admin)
        first=self.client.get(reverse('server_access_notifications')).json()['cursor']
        for event_id in (21,25,4625,24,23):
            self.assertEqual(self.send([self.event(event_id,event_id)]).status_code,200)
        response=self.client.get(reverse('server_access_notifications'),{'after':first}).json()
        self.assertEqual([x['kind'] for x in response['events']],['logon','reconnect','failure','disconnect','logoff'])
        self.assertEqual([x['notify'] for x in response['events']],[True,True,True,False,False])
        self.assertEqual(self.client.get(reverse('server_access_notifications'),{'after':response['cursor']}).json()['events'],[])
        self.assertEqual(self.client.get(reverse('server_access_notifications'),{'after':'invalid'}).status_code,400)

    def test_oversized_request_and_wrong_method_are_rejected(self):
        response=self.agent.post(reverse('server_access_ingest'),data='x'*131073,content_type='application/json',secure=True,
            HTTP_AUTHORIZATION='Bearer '+self.token,HTTP_X_ACCESS_SOURCE=self.source.name,REMOTE_ADDR='192.0.2.10')
        self.assertEqual(response.status_code,413)
        self.assertEqual(self.agent.get(reverse('server_access_ingest'),secure=True).status_code,405)
        self.assertFalse(ServerAccessEvent.objects.exists())

    def test_provisioning_does_not_print_secret_or_rotate_existing_credential(self):
        with tempfile.TemporaryDirectory() as temporary, override_settings(DATA_DIR=temporary):
            output=StringIO()
            call_command('configure_server_access',server='new-test',address='192.0.2.10',stdout=output)
            path=Path(temporary)/'private/server-access/NEW-TEST.json'
            config=json.loads(path.read_text())
            self.assertNotIn(config['token'],output.getvalue())
            source=ServerAccessSource.objects.get(name='NEW-TEST')
            self.assertEqual(source.token_hash,hashlib.sha256(config['token'].encode()).hexdigest())
            call_command('configure_server_access',server='new-test',address='192.0.2.10',stdout=output)
            self.assertEqual(json.loads(path.read_text())['token'],config['token'])
            with self.assertRaises(CommandError):
                call_command('configure_server_access',server='invalid-host',address='192.0.2.10',endpoint='https://example.com/')

    def test_feed_pagination_keeps_all_events(self):
        events=[self.event(record_id=i+1) for i in range(100)]
        self.assertEqual(self.send(events).status_code,200)
        self.assertEqual(self.send([self.event(record_id=101)]).status_code,200)
        self.client.force_login(self.admin)
        first=self.client.get(reverse('server_access_notifications'),{'after':0}).json()
        self.assertEqual(len(first['events']),100)
        self.assertTrue(first['more'])
        second=self.client.get(reverse('server_access_notifications'),{'after':first['cursor']}).json()
        self.assertEqual(len(second['events']),1)
        self.assertFalse(second['more'])
        self.assertGreater(second['events'][0]['id'],first['events'][-1]['id'])

    def test_heartbeat_and_log_gap_do_not_create_access_events(self):
        self.assertEqual(self.send([],gap=True).status_code,200)
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_seen_at)
        self.assertIsNotNone(self.source.last_gap_at)
        self.assertIsNone(self.source.last_event_at)
        self.assertFalse(ServerAccessEvent.objects.exists())

    def test_source_ip_binding_and_forwarded_header_spoofing(self):
        self.assertEqual(self.send([self.event()],REMOTE_ADDR='192.0.2.99',HTTP_X_REAL_IP='192.0.2.10').status_code,401)
        with override_settings(SERVER_ACCESS_PROXY_IPS=['192.0.2.200']):
            self.assertEqual(self.send([self.event()],REMOTE_ADDR='192.0.2.200',HTTP_X_REAL_IP='192.0.2.10').status_code,200)
            self.assertEqual(self.send([self.event(record_id=99)],REMOTE_ADDR='192.0.2.200',HTTP_X_REAL_IP='192.0.2.11').status_code,401)
        self.assertEqual(ServerAccessEvent.objects.count(),1)
