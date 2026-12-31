/*! logloom 1.0.0 | MIT | Structured logging for browsers, extensions and Node.
 *
 * Works as a classic script, a content script, importScripts() or require().
 * Everything is on the global `Logloom` object. Records have the same shape as
 * those from the Python package, whose Loom.ingest() accepts them.
 */
(function (root) {
  "use strict";

  const VERSION = "1.0.0";
  const LEVELS = { trace: 5, debug: 10, info: 20, warning: 30, error: 40, critical: 50, off: 100 };
  const REDACTED = "[REDACTED]";
  const SENSITIVE_NAMES = [
    "password", "passwd", "pwd", "passcode", "otp", "secret", "token", "authorization",
    "cookie", "captcha", "apikey", "credential", "credentials",
  ];
  const MAX_DEPTH = 6;
  const MAX_ITEMS = 100;
  const MAX_TEXT = 4000;

  // --- levels: "info,user=off,network=trace" --------------------------------

  function parseLevels(spec) {
    const filter = { spec: String(spec), default: LEVELS.info, channels: new Map() };
    for (const part of filter.spec.toLowerCase().split(",").map((s) => s.trim()).filter(Boolean)) {
      const split = part.lastIndexOf("=");
      const level = part.slice(split + 1).trim();
      const channel = part.slice(0, Math.max(split, 0)).trim();
      if (!Object.hasOwn(LEVELS, level) || (split >= 0 && !channel)) {
        throw new Error(`Invalid level "${part}"`);
      }
      if (channel) filter.channels.set(channel, LEVELS[level]);
      else filter.default = LEVELS[level];
    }
    return filter;
  }

  function allows(filter, channel, level) {
    for (let name = channel; name; name = name.slice(0, Math.max(name.lastIndexOf("."), 0))) {
      if (filter.channels.has(name)) return LEVELS[level] >= filter.channels.get(name);
    }
    return LEVELS[level] >= filter.default;
  }

  // --- redaction ------------------------------------------------------------

  function createRedactor({ names = [], patterns = [] } = {}) {
    const sensitive = new Set([...SENSITIVE_NAMES, ...names.map((n) => n.toLowerCase())]);
    const globalPatterns = patterns.map(
      (p) => new RegExp(p.source, p.flags.includes("g") ? p.flags : p.flags + "g")
    );
    let secrets = [];

    function isSensitive(key) {
      const words = (key.match(/[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+/g) ?? []).map((w) => w.toLowerCase());
      return words.length > 0 && (sensitive.has(words.at(-1)) || sensitive.has(words.slice(-2).join("")));
    }

    function text(value) {
      for (const secret of secrets) value = value.replaceAll(secret, REDACTED);
      for (const pattern of globalPatterns) value = value.replace(pattern, REDACTED);
      // Shorten last: cutting first could leave part of a secret behind.
      return value.length <= MAX_TEXT ? value : value.slice(0, MAX_TEXT) + "…";
    }

    function clean(value, depth = 0) {
      if (value === null || value === undefined || typeof value === "boolean") return value ?? null;
      if (typeof value === "number") {
        if (!Number.isFinite(value)) return String(value);
        return text(String(value)) === String(value) ? value : REDACTED;
      }
      if (typeof value !== "object") return text(String(value));
      if (depth >= MAX_DEPTH) return "[TOO DEEP]";
      if (value instanceof Error) return clean(describeError(value), depth);
      if (Array.isArray(value)) return value.slice(0, MAX_ITEMS).map((v) => clean(v, depth + 1));
      return Object.fromEntries(
        Object.entries(value).slice(0, MAX_ITEMS).map(([key, item]) => [
          text(key),
          isSensitive(key) ? REDACTED : clean(item, depth + 1),
        ])
      );
    }

    function addSecret(value) {
      if (value.length < 4) throw new Error("Secrets shorter than 4 characters would hide unrelated text");
      secrets = [...new Set([...secrets, value])].sort((a, b) => b.length - a.length);
    }

    return { addSecret, clean, text };
  }

  const describeError = (error) => ({
    type: String(error?.name ?? "Error"),
    message: String(error?.message ?? error),
    stack: String(error?.stack ?? ""),
  });

  // --- logger ---------------------------------------------------------------

  const randomId = () =>
    [...crypto.getRandomValues(new Uint8Array(4))].map((b) => b.toString(16).padStart(2, "0")).join("");

  function createLoom({ source, levels = "info", sinks = [], redactor = createRedactor(), trace } = {}) {
    if (!source) throw new Error("createLoom needs a source name");
    let filter = parseLevels(levels);
    let sequence = 0;
    const loom = {
      session: randomId(),
      trace, // set this to tie together all records of one operation
      sinks: [...sinks],
      addSecret: redactor.addSecret,
      get levels() { return filter.spec; },
      setLevels(spec) { filter = parseLevels(spec); },
      enabled: (channel, level) => allows(filter, channel, level),
      channel: (name, data = {}) => createChannel(name, data),
      flush: () => Promise.all(loom.sinks.map((sink) => sink.flush?.())),
    };

    function emit(channel, level, event, data) {
      if (level === "off" || !allows(filter, channel, level)) return;
      try {
        const { msg, error, trace: ownTrace, ...rest } = data;
        const id = ownTrace ?? loom.trace;
        const record = redactor.clean({
          ts: new Date().toISOString(),
          level,
          channel,
          event,
          source,
          session: loom.session,
          seq: ++sequence,
          ...(msg !== undefined && { msg: String(msg) }),
          ...(id && { trace: id }),
          data: rest,
          ...(error !== undefined && { error: describeError(error) }),
        });
        for (const sink of loom.sinks) sink.write(record);
      } catch (failure) {
        console.warn("logloom: could not log", event, failure?.name); // never break the page
      }
    }

    // log.info(event, { any: "data", msg: "optional text", error: optionalError })
    function createChannel(name, bound) {
      const log = (level, event, data = {}) => emit(name, level, event, { ...bound, ...data });
      const channel = {
        log,
        enabled: (level) => allows(filter, name, level),
        bind: (data) => createChannel(name, { ...bound, ...data }),
        // Times an async function. It receives an object for extra result data.
        async span(event, run, { level = "debug", ...data } = {}) {
          const result = {};
          const started = performance.now();
          const duration = () => Math.round((performance.now() - started) * 10) / 10;
          log("trace", `${event}.start`, data);
          try {
            const value = await run(result);
            log(level, event, { ...data, ...result, duration_ms: duration(), ok: true });
            return value;
          } catch (error) {
            log("error", event, { ...data, ...result, duration_ms: duration(), ok: false, error });
            throw error;
          }
        },
      };
      for (const level of Object.keys(LEVELS)) {
        if (level !== "off") channel[level] = (event, data) => log(level, event, data);
      }
      return channel;
    }

    return loom;
  }

  // --- sinks: any object with write(record), and optionally flush() ---------

  function consoleSink({ levels = "trace" } = {}) {
    const filter = parseLevels(levels);
    const methods = { warning: "warn", error: "error", critical: "error", info: "info" };
    return {
      write(record) {
        if (!allows(filter, record.channel, record.level)) return;
        const method = methods[record.level] ?? "debug";
        console[method](`[${record.source}/${record.channel}] ${record.event}`, record.msg ?? "", record.data);
      },
    };
  }

  function memorySink(capacity = 1000) {
    const records = [];
    return {
      records,
      write(record) {
        records.push(record);
        if (records.length > capacity) records.shift();
      },
    };
  }

  // Queues records and hands them to `send(records)`, an async function that
  // must throw on failure. Failed batches stay queued and are retried on the
  // next write or flush. When the queue is full the oldest records are dropped.
  // `store` ({ load, save }, both async) keeps the queue across restarts.
  function batchSink({ send, intervalMs = 500, maxBatch = 100, maxQueue = 2000, store }) {
    let queue = [];
    let timer = null;
    let sending = null;
    let saving = Promise.resolve();
    const loaded = Promise.resolve(store?.load())
      .then((saved) => {
        if (Array.isArray(saved)) queue = [...saved, ...queue].slice(-maxQueue);
      })
      .catch(() => {});

    const save = () => {
      if (!store) return Promise.resolve();
      saving = saving.then(() => loaded).then(() => store.save(queue)).catch(() => {});
      return saving;
    };

    async function drain() {
      await loaded;
      try {
        while (queue.length) {
          const batch = queue.slice(0, maxBatch);
          await send(batch);
          // Remove by identity: the queue may have been trimmed while sending.
          const sent = new Set(batch);
          queue = queue.filter((record) => !sent.has(record));
        }
      } catch {
        // Keep the records for the next attempt.
      }
      await save();
    }

    function flush() {
      clearTimeout(timer);
      timer = null;
      sending ??= drain().finally(() => (sending = null));
      return sending;
    }

    return {
      get size() { return queue.length; },
      write(record) {
        queue.push(record);
        if (queue.length > maxQueue) queue.shift();
        timer ??= setTimeout(flush, intervalMs);
      },
      flush,
    };
  }

  // A `send` function for batchSink that POSTs { records } as JSON.
  function httpSender(url, { timeoutMs = 5000, headers = {} } = {}) {
    return async (records) => {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify({ records }),
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!response.ok) throw new Error(`Log server answered ${response.status}`);
    };
  }

  const Logloom = {
    VERSION, LEVELS, REDACTED, parseLevels, allows, createRedactor, createLoom,
    consoleSink, memorySink, batchSink, httpSender, randomId,
  };
  root.Logloom = Logloom;
  if (typeof module === "object" && module.exports) module.exports = Logloom;
})(globalThis);
