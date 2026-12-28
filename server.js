const express = require("express");
const { ImapFlow } = require("imapflow");
const { simpleParser } = require("mailparser");
require("dotenv").config();

const app = express();
const port = Number(process.env.PORT || 3000);
const fetchLimit = Number(process.env.FETCH_LIMIT || 100);
const mailboxName = process.env.MAILBOX || "INBOX";

app.use(express.json({ limit: "64kb" }));
app.use(express.static("public"));
app.use((req, res, next) => {
  res.header("Access-Control-Allow-Origin", "*");
  res.header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-View-Token");
  res.header("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  if (req.method === "OPTIONS") {
    return res.sendStatus(204);
  }
  return next();
});

app.get("/healthz", (req, res) => {
  res.json({ ok: true });
});

function parseTargets(input) {
  return String(input || "")
    .split(/[\n,; ]+/)
    .map((value) => value.trim().toLowerCase())
    .filter(Boolean);
}

const recipientFields = [
  "to", "cc", "bcc", "delivered-to", "x-original-to", "envelope-to",
  "x-envelope-to", "x-forwarded-to", "resent-to", "resent-cc",
];

function findMatchedTarget(parsed, targets) {
  const recipients = new Set();
  for (const field of ["to", "cc", "bcc"]) {
    for (const entry of parsed[field]?.value || []) {
      for (const item of entry.group || [entry]) {
        if (item.address) recipients.add(item.address.toLowerCase());
      }
    }
  }
  for (const { key, line } of parsed.headerLines || []) {
    if (!recipientFields.slice(3).includes(key.toLowerCase())) continue;
    const addresses = line.toLowerCase().match(/[a-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[a-z0-9.-]+/g);
    for (const address of addresses || []) recipients.add(address);
  }
  return targets.find((target) => recipients.has(target)) || "";
}

async function findCandidates(client, targets) {
  const ids = new Set();
  for (const target of targets) {
    const or = recipientFields.map((field) => ({ header: { [field]: target } }));
    try {
      const hits = await client.search({ or }, { uid: true });
      if (!Array.isArray(hits)) return null;
      for (const uid of hits) ids.add(uid);
    } catch (error) {
      if (!["BAD", "NO"].includes(error.responseStatus)) throw error;
      return null;
    }
  }
  return [...ids].sort((a, b) => b - a);
}

function getRequestToken(req) {
  const authorization = req.get("authorization") || "";
  const bearer = authorization.match(/^Bearer\s+(.+)$/i)?.[1] || "";
  return (
    req.body?.token ||
    req.query.token ||
    req.query.view_token ||
    req.get("x-view-token") ||
    bearer ||
    ""
  );
}

function getRequestEmails(req) {
  return req.body?.emails || req.body?.mail || req.query.emails || req.query.email || req.query.mail || "";
}

function validateToken(req) {
  if (!process.env.VIEW_TOKEN) {
    return { status: 500, error: "Server chua cau hinh VIEW_TOKEN." };
  }

  if (getRequestToken(req) !== process.env.VIEW_TOKEN) {
    return { status: 401, error: "Sai ma truy cap." };
  }

  return null;
}

function getErrorField(error, field) {
  return typeof error?.[field] === "string" ? error[field] : "";
}

function buildMailErrorDetail(error) {
  const parts = [
    getErrorField(error, "message"),
    getErrorField(error, "code"),
    getErrorField(error, "response"),
    getErrorField(error, "responseText"),
    getErrorField(error, "serverResponse"),
  ]
    .map((value) => value.trim())
    .filter(Boolean);

  const raw = parts.join(" ").toLowerCase();
  if (raw.includes("auth") || raw.includes("login")) {
    return "Dang nhap iCloud IMAP that bai. Hay kiem tra ICLOUD_EMAIL va ICLOUD_APP_PASSWORD app-specific password.";
  }
  if (raw.includes("timeout") || raw.includes("timed out")) {
    return "Ket noi toi iCloud IMAP bi timeout. Thu lai sau hoac kiem tra Render co ra duoc imap.mail.me.com:993.";
  }
  if (raw.includes("mailbox") || raw.includes("select")) {
    return `Khong mo duoc mailbox ${mailboxName}. Hay kiem tra bien MAILBOX.`;
  }

  return [...new Set(parts)].join(" ");
}

async function fetchMailboxMessages(targets) {
  const accounts = [""];
  if (process.env.ICLOUD_EMAIL_2 || process.env.ICLOUD_APP_PASSWORD_2) accounts.push("_2");
  const credentials = accounts.map((suffix) => {
    const user = process.env[`ICLOUD_EMAIL${suffix}`];
    const pass = process.env[`ICLOUD_APP_PASSWORD${suffix}`];
    if (!user || !pass) {
      throw Object.assign(new Error(`Thieu ICLOUD_EMAIL${suffix} hoac ICLOUD_APP_PASSWORD${suffix}.`), { status: 500 });
    }
    return { user, pass };
  });
  const results = await Promise.all(credentials.map((auth) => scanMailbox(targets, auth)));
  const mails = results.flatMap((result) => result.mails);
  mails.sort((a, b) => new Date(b.date) - new Date(a.date));
  return {
    ...results[0],
    accounts: results.map(({ scanned, count }) => ({ scanned, count })),
    scanned: results.reduce((sum, result) => sum + result.scanned, 0),
    count: mails.length,
    mails,
  };
}

async function scanMailbox(targets, auth) {
  const client = new ImapFlow({
    host: "imap.mail.me.com",
    port: 993,
    secure: true,
    auth,
    logger: false,
  });

  try {
    await client.connect();
    const mailbox = await client.mailboxOpen(mailboxName, { readOnly: true });
    const total = mailbox.exists || 0;

    if (!total) {
      await client.logout();
      return {
        emails: targets,
        updatedAt: new Date().toISOString(),
        mailbox: mailboxName,
        scanned: 0,
        count: 0,
        mails: [],
      };
    }

    const candidates = await findCandidates(client, targets);
    const selected = new Set();
    let scanned = candidates ? total : 0;
    // If SEARCH is unsupported, walk headers from newest to oldest.
    for (let offset = 0; offset < (candidates?.length ?? total); offset += 200) {
      const end = total - offset;
      const range = candidates
        ? candidates.slice(offset, offset + 200).join(",")
        : Math.max(1, end - 199) + ":" + end;
      const batch = [];
      for await (const msg of client.fetch(range, { headers: true, uid: true }, { uid: !!candidates })) {
        if (!candidates) scanned++;
        const header = await simpleParser(msg.headers);
        if (findMatchedTarget(header, targets)) batch.push(msg.uid);
      }
      for (const uid of batch.sort((a, b) => b - a)) {
        selected.add(uid);
        if (selected.size >= fetchLimit) break;
      }
      if (selected.size >= fetchLimit) break;
    }

    const mails = [];
    const ids = [...selected].join(",");
    const messages = ids ? client.fetch(ids, { source: true, uid: true }, { uid: true }) : [];
    for await (const msg of messages) {
      const parsed = await simpleParser(msg.source);
      const matched = findMatchedTarget(parsed, targets);

      if (matched) {
        mails.push({
          uid: msg.uid,
          matched,
          from: parsed.from?.text || "",
          to: parsed.to?.text || "",
          cc: parsed.cc?.text || "",
          subject: parsed.subject || "(Khong co tieu de)",
          date: parsed.date ? parsed.date.toISOString() : "",
          bodyType: parsed.html ? "html" : "text",
          body: parsed.html || parsed.text || "",
          attachments: (parsed.attachments || []).map((attachment) => attachment.filename).filter(Boolean),
        });
      }
    }

    await client.logout();

    mails.sort((a, b) => new Date(b.date) - new Date(a.date));
    return {
      emails: targets,
      updatedAt: new Date().toISOString(),
      mailbox: mailboxName,
      scanned,
      count: mails.length,
      mails,
    };
  } catch (error) {
    try {
      await client.logout();
    } catch {}

    throw error;
  }
}

function sendMailError(res, error) {
  console.error("IMAP read failed", {
    message: error.message,
    code: error.code,
    response: error.response,
    responseText: error.responseText,
    serverResponse: error.serverResponse,
  });

  return res.status(error.status || 500).json({
    error: error.status ? error.message : "Khong doc duoc mail.",
    detail: error.status ? "" : buildMailErrorDetail(error),
    code: error.code || "",
  });
}

app.post("/api/mail", async (req, res) => {
  const tokenError = validateToken(req);
  if (tokenError) {
    return res.status(tokenError.status).json({ error: tokenError.error });
  }

  const targets = parseTargets(getRequestEmails(req));
  if (!targets.length) {
    return res.status(400).json({ error: "Chua nhap email can xem." });
  }

  try {
    return res.json(await fetchMailboxMessages(targets));
  } catch (error) {
    return sendMailError(res, error);
  }
});

async function logsHandler(req, res) {
  const targets = parseTargets(getRequestEmails(req));
  if (!targets.length) {
    return res.status(400).type("text/plain").send("mail is required");
  }

  const tokenError = validateToken(req);
  if (tokenError) {
    return res.status(tokenError.status).json({ error: tokenError.error });
  }

  try {
    const result = await fetchMailboxMessages(targets);
    return res.json({
      ok: true,
      ...result,
      logs: result.mails,
    });
  } catch (error) {
    return sendMailError(res, error);
  }
}

app.get("/logs", logsHandler);
app.post("/logs", logsHandler);

app.listen(port, () => {
  console.log(`Mail Viewer chay tai http://localhost:${port}`);
});
