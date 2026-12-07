"""In-stack scheduler: runs an app's declared ``manage.py`` commands on a fixed cadence.

Start it as its own service in the app stack: ``python -m django_core_micha.scheduler``.
Configuration comes from the environment (see ``runner.py``); nothing in this package
needs ``INSTALLED_APPS``.
"""
