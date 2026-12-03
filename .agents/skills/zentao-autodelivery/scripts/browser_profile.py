"""Browser settings shared by the dispatcher, host and receipt validation."""

from project_delivery import uses_project_delivery


def browser_runner(e2e):
    runner = e2e.get('runner', 'agentlimb')
    if runner not in ('agentlimb', 'playwright'):
        raise ValueError('e2e.runner must be agentlimb or playwright')
    return runner


def browser_config(e2e):
    if browser_runner(e2e) == 'playwright':
        return e2e.get('playwright', {})
    return e2e.get('agentlimb', e2e.get('playwright', {}))


def receipt_runner(config):
    if uses_project_delivery(config):
        return 'playwright'
    return browser_runner(config.get('e2e', {}))


def intake_browser_gate(config):
    e2e = config.get('e2e', {})
    if uses_project_delivery(config):
        return e2e.get('intake_gate', False)
    return browser_config(e2e).get('intake_gate', False)
