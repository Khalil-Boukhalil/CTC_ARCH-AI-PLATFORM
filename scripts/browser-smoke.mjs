const debugUrl = process.env.CDP_URL || "http://127.0.0.1:9223";
const token = process.env.TEST_TOKEN;
const targetPath = process.env.TARGET_PATH || "/";
const clickDashboard = process.env.CLICK_DASHBOARD === "1";

if (!token) {
  throw new Error("TEST_TOKEN is required");
}

const targets = await fetch(`${debugUrl}/json/list`).then((response) => response.json());
const target = targets.find((item) => item.type === "page");
if (!target) throw new Error("No browser page target found");

const socket = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});

let messageId = 0;
const pending = new Map();
socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (!message.id || !pending.has(message.id)) return;
  const { resolve, reject } = pending.get(message.id);
  pending.delete(message.id);
  if (message.error) reject(new Error(message.error.message));
  else resolve(message.result);
});

function command(method, params = {}) {
  const id = ++messageId;
  socket.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

const wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));
const evaluate = async (expression) => {
  const result = await command("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  return result.result.value;
};

await command("Network.enable");
await command("Network.clearBrowserCookies");
await command("Network.clearBrowserCache");
const cookieResult = await command("Network.setCookie", {
  name: "token",
  value: token,
  url: "http://ai.ctc-arch.local/",
  httpOnly: true,
});
const browserCookies = await command("Network.getAllCookies");
await command("Page.navigate", { url: "http://ai.ctc-arch.local/" });
await wait(1500);
await command("Runtime.evaluate", {
  expression: `localStorage.setItem('token', ${JSON.stringify(token)})`,
});
await command("Page.navigate", {
  url: `http://ai.ctc-arch.local${targetPath}${targetPath.includes("?") ? "&" : "?"}smoke=${Date.now()}`,
});
await wait(7000);

let menuText = null;
let dashboardHref = null;
if (targetPath === "/") {
  await evaluate(`document.querySelector('button[aria-label="Open Sidebar"]')?.click()`);
  await wait(1000);
  await evaluate(`document.querySelector('button[aria-label="User menu"]')?.click()`);
  await wait(500);
  menuText = await evaluate("document.body.innerText");
  dashboardHref = await evaluate(
    `([...document.querySelectorAll('a')].find((link) => link.innerText.trim() === 'Admin Dashboard') || {}).getAttribute?.('href') || null`,
  );
  if (clickDashboard && dashboardHref) {
    await evaluate(
      `([...document.querySelectorAll('a')].find((link) => link.innerText.trim() === 'Admin Dashboard'))?.click()`,
    );
    await wait(9000);
  }
}

const page = await evaluate(`(async () => ({
  title: document.title,
  text: document.body.innerText,
  auth: await fetch('/api/v1/auths/', { credentials: 'include' }).then(async (response) => ({
    status: response.status,
    type: response.headers.get('content-type'),
    body: await response.json().catch(() => null)
  })),
  buttons: [...document.querySelectorAll('button')].map((button, index) => ({
    index,
    text: button.innerText,
    aria: button.getAttribute('aria-label'),
    title: button.getAttribute('title'),
    html: button.outerHTML.slice(0, 300)
  }))
}))()`);

page.cookieSet = cookieResult.success;
page.url = await evaluate("window.location.href");
page.menuText = menuText;
page.dashboardHref = dashboardHref;
page.cookies = browserCookies.cookies.map(({ name, domain, path, httpOnly }) => ({
  name,
  domain,
  path,
  httpOnly,
}));

process.stdout.write(JSON.stringify(page));
socket.close();
