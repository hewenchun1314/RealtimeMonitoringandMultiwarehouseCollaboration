const { readFileSync, writeFileSync, renameSync, rmSync } = require('node:fs');
const { randomUUID } = require('node:crypto');
const { createRequire } = require('node:module');
const { join } = require('node:path');
const { Blocked, checkPage, scenarioResult } = require('./agentlimb_e2e.cjs');
const { loadScenario } = require('./agentlimb_scenario.cjs');

function savedSession(path) {
  if (!path) return undefined;
  try {
    const state = JSON.parse(readFileSync(path, 'utf8'));
    return Array.isArray(state.cookies) && Array.isArray(state.origins) ? state : undefined;
  } catch {
    return undefined;
  }
}

async function run(options) {
  let scenario;
  if (options.scenario) {
    try {
      scenario = loadScenario(options.scenario);
    } catch {
      throw new Blocked('scenario-profile');
    }
  }
  let chromium;
  try {
    if (options.projectDelivery) {
      ({ chromium } = require(options.playwrightModule || 'playwright'));
    } else {
      const projectRequire = createRequire(join(options.workspace, 'package.json'));
      ({ chromium } = projectRequire('playwright'));
    }
  } catch {
    throw new Blocked('playwright-install');
  }
  let browserProcess;
  try {
    browserProcess = await chromium.launch({ channel: options.channel || undefined, headless: true, timeout: 20000 });
  } catch (error) {
    const stage = /missing dependencies|shared libraries/.test(error.message) ? 'browser-dependencies' : 'browser-launch';
    if (options.projectDelivery) process.stderr.write(error.message + '\n');
    throw new Blocked(stage, options.channel || 'chromium');
  }
  try {
    const context = await browserProcess.newContext({ viewport: { width: 1440, height: 900 },
      storageState: savedSession(options.authState), ...(options.projectDelivery ? { serviceWorkers: 'block' } : {}) });
    const page = await context.newPage();
    const requestFailures = new Map();
    const pendingRequests = new Set();
    const resourceUrls = new Map();
    const diagnosticPrefixes = options.diagnosticPrefixes || ['/tet/'];
    const isDiagnostic = pathname => diagnosticPrefixes.some(prefix => pathname.startsWith(prefix));
    function recordRequest(url, problem) {
      const address = new URL(url);
      if (isDiagnostic(address.pathname) && requestFailures.size < 12) {
        requestFailures.set(address.pathname, problem);
      }
    }
    page.on('request', request => {
      if (isDiagnostic(new URL(request.url()).pathname)) pendingRequests.add(request);
    });
    page.on('requestfinished', request => pendingRequests.delete(request));
    page.on('requestfailed', request => {
      pendingRequests.delete(request);
      recordRequest(request.url(), request.failure()?.errorText);
    });
    page.on('response', response => {
      if (response.status() >= 400) recordRequest(response.url(), response.status());
      if (options.projectListeners && response.status() >= 200 && response.status() < 300 &&
          ['document', 'script', 'stylesheet'].includes(response.request().resourceType())) {
        const url = new URL(response.url());
        if (['http:', 'https:'].includes(url.protocol) && ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) {
          const port = Number(url.port || (url.protocol === 'https:' ? 443 : 80));
          if (Object.values(options.projectListeners).includes(port)) resourceUrls.set(port, url.href);
        }
      }
    });
    let tracing = false;
    async function locate(selector) {
      for (const frame of page.frames()) {
        const locator = frame.locator(selector).filter({ visible: true }).first();
        if (await locator.count().catch(() => 0)) return locator;
      }
      throw new Blocked('test-data', 'scenario-control');
    }
    const browser = {
      observedProjectResources(listeners) {
        const resources = Object.entries(listeners).map(([app, port]) => ({ app, url: resourceUrls.get(port) }));
        return resources.every(({ url }) => url) ? resources : null;
      },
      async evaluate(expression) {
        try {
          return await page.evaluate(expression);
        } catch (error) {
          // Login redirects can replace the context while inspecting the page.
          if (!/Execution context was destroyed|Cannot find context/.test(error.message)) throw error;
          await page.waitForLoadState('domcontentloaded', { timeout: 10000 });
          return page.evaluate(expression);
        }
      },
      async navigate(value) {
        const url = new URL(value, options.baseUrl);
        if (url.origin !== options.baseUrl) throw new Blocked('entry');
        await page.goto(url.href, { waitUntil: 'domcontentloaded', timeout: 25000 });
      },
      async click(selector) { await (await locate(selector)).click({ timeout: 5000 }); },
      async input(selector, value) { await (await locate(selector)).fill(value, { timeout: 5000 }); },
      async onReady() {
        if (options.authState) {
          const state = await context.storageState({ indexedDB: true });
          const pending = options.authState + '.' + randomUUID() + '.pending';
          try {
            writeFileSync(pending, JSON.stringify(state), { flag: 'wx', mode: 0o600 });
            renameSync(pending, options.authState);
          } finally {
            rmSync(pending, { force: true });
          }
        }
        if (options.trace) {
          await context.tracing.start({ screenshots: true, snapshots: true });
          tracing = true;
        }
      },
    };
    let result;
    try {
      result = await checkPage(browser, options, scenario);
    } catch (error) {
      result = scenarioResult(error);
    }
    if (tracing) {
      if (result.status === 'passed') await context.tracing.stop();
      else {
        await context.tracing.stop({ path: options.trace });
        result.trace = 'browser-trace.zip';
      }
    }
    if (result.status !== 'passed') {
      if (requestFailures.size) {
        result.request_failures = [...requestFailures].map(([path, problem]) => ({ path, problem }));
      }
      if (pendingRequests.size) {
        result.pending_requests = [...new Set([...pendingRequests].map(request => new URL(request.url()).pathname))]
          .slice(0, 12);
      }
    }
    return result;
  } finally {
    await browserProcess.close();
  }
}

if (require.main === module) {
  Promise.resolve().then(() => run(JSON.parse(readFileSync(0, 'utf8'))))
    .catch(scenarioResult).then(result => {
      process.stdout.write(JSON.stringify(result) + '\n');
      process.exitCode = Number(result.status !== 'passed');
    });
}

module.exports = { run };
