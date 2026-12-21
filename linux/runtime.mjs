import { lookup } from "node:dns";
import { readFile } from "node:fs/promises";
import { request } from "node:https";
import { BlockList, isIP } from "node:net";
import { join } from "node:path";
import { newQuickJSWASMModuleFromVariant } from "quickjs-emscripten-core";
import variant from "@jitl/quickjs-singlefile-cjs-release-sync";

const blocked = new BlockList();
for (const [prefix, bits] of [
  ["0.0.0.0", 8], ["10.0.0.0", 8], ["100.64.0.0", 10], ["127.0.0.0", 8],
  ["169.254.0.0", 16], ["172.16.0.0", 12], ["192.0.0.0", 24], ["192.0.2.0", 24],
  ["192.168.0.0", 16], ["198.18.0.0", 15], ["198.51.100.0", 24],
  ["203.0.113.0", 24], ["224.0.0.0", 3],
]) blocked.addSubnet(prefix, bits);
const publicV6 = new BlockList();
publicV6.addSubnet("2000::", 3, "ipv6");
for (const [prefix, bits] of [["2001::", 23], ["2001:db8::", 32], ["2002::", 16], ["3fff::", 20]]) {
  blocked.addSubnet(prefix, bits, "ipv6");
}

function publicLookup(host, options, done) {
  lookup(host, { all: true }, (error, addresses) => {
    if (error) return done(error);
    const permitted = addresses.filter(({ address, family }) =>
      family === 4 ? !blocked.check(address) :
        publicV6.check(address, "ipv6") && !blocked.check(address, "ipv6"));
    if (!permitted.length) return done(new Error("The host has no public IP address."));
    if (options.all) return done(null, permitted);
    const { address, family } = permitted[0];
    done(null, address, family);
  });
}

function checkedURL(value, hosts) {
  if (typeof value !== "string" || value.length > 16384 || !/^https:\/\/[^/@?#\\]+(?:[/?#]|$)/i.test(value)) {
    throw new Error("Expected a public HTTPS URL.");
  }
  const url = new URL(value);
  const host = url.hostname;
  if (url.protocol !== "https:" || url.port || url.username || url.password || isIP(host) ||
      !/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*$/.test(host) ||
      /\.(?:local|localhost|internal|lan|home|test|invalid|example|onion|arpa)$/.test(host)) {
    throw new Error("Expected a public HTTPS host.");
  }
  if (hosts && !hosts.some(rule => rule.startsWith("*.") ? host.endsWith(rule.slice(1)) : host === rule)) {
    throw new Error("Host is outside the source permissions: " + host);
  }
  return url;
}

function download(value, hosts, limit, signal, referer, redirects = 0) {
  const url = checkedURL(value, hosts);
  const allowed = hosts ?? [url.hostname];
  return new Promise((resolve, reject) => {
    const headers = { "User-Agent": "Sumi-Linux/0.1.0", "Accept-Encoding": "identity" };
    if (referer) headers.Referer = referer;
    const req = request(url, { headers, lookup: publicLookup, signal, agent: false }, res => {
      res.on("error", reject);
      if ([301, 302, 303, 307, 308].includes(res.statusCode) && res.headers.location && redirects < 5) {
        res.destroy();
        Promise.resolve().then(() =>
          download(new URL(res.headers.location, url).href, allowed, limit, signal, referer, redirects + 1)
        ).then(resolve, reject);
        return;
      }
      if (res.statusCode < 200 || res.statusCode >= 300) {
        res.destroy();
        reject(new Error("HTTP " + res.statusCode + " from " + url.hostname));
        return;
      }
      let size = 0;
      const chunks = [];
      res.on("data", chunk => {
        size += chunk.length;
        if (size > limit) {
          res.destroy();
          reject(new Error("The download exceeds its size limit."));
          return;
        }
        chunks.push(chunk);
      });
      res.on("end", () => resolve(Buffer.concat(chunks)));
    });
    req.on("error", reject);
    req.end();
  });
}

async function invoke({ code, method, input, hosts }) {
  const engine = await newQuickJSWASMModuleFromVariant(variant);
  const vm = engine.newContext();
  const deadline = Date.now() + 35000;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(new Error("The extension timed out.")), 35000);
  const stopped = new Promise((_, reject) =>
    controller.signal.addEventListener("abort", () => reject(controller.signal.reason), { once: true }));
  stopped.catch(() => {});
  vm.runtime.setMemoryLimit(96 * 1024 * 1024);
  vm.runtime.setMaxStackSize(512 * 1024);
  vm.runtime.setInterruptHandler(() => Date.now() >= deadline);
  let count = 0;
  let active = 0;
  const requests = new Set();

  const runJobs = () => {
    const jobs = vm.runtime.executePendingJobs();
    if (jobs.error) {
      jobs.error.dispose();
      controller.abort(new Error("The extension exceeded its execution limits."));
    }
  };

  const requestHandle = vm.newFunction("sumiRequest", argument => {
    if (vm.typeof(argument) !== "string" || count >= 30 || active >= 4) {
      throw new Error("Invalid URL or extension request limit exceeded.");
    }
    const url = vm.getString(argument);
    count += 1;
    active += 1;
    const pending = vm.newPromise();
    const task = Promise.resolve().then(() => download(url, hosts, 4000000, controller.signal)).then(
      bytes => vm.newString(new TextDecoder("utf-8", { fatal: true }).decode(bytes)).consume(pending.resolve),
    ).catch(error => vm.newString(error.message).consume(pending.reject)).finally(() => {
      pending.dispose();
      active -= 1;
      requests.delete(task);
      if (!controller.signal.aborted) runJobs();
    });
    requests.add(task);
    return pending.handle;
  });

  try {
    vm.setProp(vm.global, "sumiRequest", requestHandle);
    requestHandle.dispose();
    vm.newFunction("atob", argument => {
      if (vm.typeof(argument) !== "string") throw new Error("Expected base64 text.");
      return vm.newString(globalThis.atob(vm.getString(argument)));
    }).consume(handle => vm.setProp(vm.global, "atob", handle));
    vm.unwrapResult(vm.evalCode(await readFile(join(__dirname, "dom.js"), "utf8"), "dom.js")).dispose();
    const operation = vm.unwrapResult(vm.evalCode(`
      globalThis.DOMParser = SumiDOM.DOMParser;
      globalThis.URL = SumiDOM.URL;
      globalThis.URLSearchParams = SumiDOM.URLSearchParams;
      (async (request, method, input, code) => {
        delete globalThis.sumiRequest;
        const parse = JSON.parse;
        const stringify = JSON.stringify;
        const api = Object.freeze({ request: async url => {
          const text = await request(url);
          return { text, json: () => parse(text) };
        }});
        const source = new Function('"use strict";\\n' + code + '\\n;return source;')();
        if (!source || !["search", "chapters", "pages"].every(key => typeof source[key] === "function")) {
          throw new Error("The source must implement search, chapters and pages.");
        }
        if (method === "validate") return "true";
        if (method === "filters" && typeof source.filters !== "function") return "{}";
        const result = stringify(await source[method](input, api));
        if (typeof result !== "string" || result.length > 4000000) throw new Error("Invalid extension result.");
        return result;
      })(sumiRequest, ${JSON.stringify(method)}, ${JSON.stringify(input)}, ${JSON.stringify(code)})
    `, "extension.js"));
    const result = vm.resolvePromise(operation);
    operation.dispose();
    runJobs();
    const answer = vm.unwrapResult(await Promise.race([result, stopped])).consume(handle => vm.getString(handle));
    if (Buffer.byteLength(answer) > 4000000) throw new Error("The extension result is too large.");
    return answer;
  } finally {
    clearTimeout(timeout);
    controller.abort();
    await Promise.allSettled(requests);
    // Each invocation has a dedicated process, which also reclaims any pending VM handles.
  }
}

async function main() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  const command = JSON.parse(Buffer.concat(chunks));
  if (command.method === "download") {
    const data = await download(command.url, command.hosts, command.limit,
      AbortSignal.timeout(15000), command.referer);
    process.stdout.write(data);
  } else {
    process.stdout.write(await invoke(command));
  }
}

main().catch(error => {
  process.stderr.write(String(error.message || error).slice(0, 1000));
  process.exitCode = 1;
});
