from django.core.checks import Error, register

from .conf import setting_problem


@register()
def offline_saving_check(app_configs, **kwargs):
    problem = setting_problem()
    return [Error(problem, id="dcm_offline.E001")] if problem else []
