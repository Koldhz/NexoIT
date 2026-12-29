from .models import Branding

def branding(request):
    return {'branding': Branding.objects.first() or Branding()}
