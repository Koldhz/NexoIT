from django.core.management.base import BaseCommand, CommandError
from panel import domain_queue

class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument('action', choices=['poll','success','failed'])
        parser.add_argument('job_id', nargs='?', default='')

    def handle(self,*args,**options):
        try:
            if options['action']=='poll':
                self.stdout.write(domain_queue.claim())
            else:
                domain_queue.finish(options['job_id'],options['action'])
        except (ValueError,OSError,KeyError):
            raise CommandError('Solicitação de domínio inválida.') from None
