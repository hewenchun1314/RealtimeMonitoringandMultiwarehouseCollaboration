"""Browser settings shared by the dispatcher, host and receipt validation."""


def browser_runner(e2e):
    runner = e2e.get('runner', 'agentlimb')
    if runner not in ('agentlimb', 'playwright'):
        raise ValueError('e2e.runner must be agentlimb or playwright')
    return runner


def browser_config(e2e):
    if browser_runner(e2e) == 'playwright':
        return e2e.get('playwright', {})
    return e2e.get('agentlimb', e2e.get('playwright', {}))
