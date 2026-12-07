import django

from .runner import main

if __name__ == "__main__":
    django.setup()  # DJANGO_SETTINGS_MODULE comes from the stack's environment
    raise SystemExit(main())
