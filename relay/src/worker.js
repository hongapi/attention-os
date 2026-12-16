/**
 * Attention OS · 零知识 E2EE 中继服务（Cloudflare Workers + Durable Objects）
 *
 * 铁律：服务器只转发端到端加密密文（ciphertext），不存代码、不存日志、不解密。
 * 每个配对房间（roomId）由一个 Durable Object 承载，连接本机 Daemon 与手机 Decision Surface。
 *
 * 部署：cd relay && npx wrangler deploy
 */

export class RelayRoom {
  constructor(state) {
    this.state = state;
    this.clients = new Map(); // ws -> { role: "host" | "mobile" }
    this.lastEncryptedState = null;
  }

  async fetch(request) {
    const url = new URL(request.url);
    // 轻量 Waitlist 持久化端点（复用 Durable Object 内置存储，零额外成本）
    if (url.pathname === "/__waitlist") {
      if (request.method === "POST") {
        let body = {};
        try { body = await request.json(); } catch {}
        const email = String(body.email || "").trim().toLowerCase();
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 160) {
          return new Response(JSON.stringify({ ok: false, error: "请输入有效邮箱" }), {
            status: 400, headers: { "Content-Type": "application/json" },
          });
        }
        const list = (await this.state.storage.get("emails")) || [];
        if (!list.some(x => x.email === email)) {
          list.push({ email, plan: String(body.plan || "pro").slice(0, 24), ts: Date.now() });
          await this.state.storage.put("emails", list);
        }
        return new Response(JSON.stringify({ ok: true, count: list.length }), {
          headers: { "Content-Type": "application/json" },
        });
      }
      if (request.method === "GET") {
        const list = (await this.state.storage.get("emails")) || [];
        return new Response(JSON.stringify({ ok: true, count: list.length, items: list }), {
          headers: { "Content-Type": "application/json" },
        });
      }
    }
    if (request.headers.get("Upgrade") !== "websocket") {
      return new Response(JSON.stringify({ ok: true, clients: this.clients.size }), {
        headers: { "Content-Type": "application/json" },
      });
    }
    const role = url.searchParams.get("role") === "host" ? "host" : "mobile";
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    server.accept();
    this.clients.set(server, { role });

    // 手机刚连上来时，立即推送最近一份加密状态密文
    if (role === "mobile" && this.lastEncryptedState) {
      server.send(this.lastEncryptedState);
    }

    server.addEventListener("message", evt => {
      const data = evt.data;
      if (role === "host") {
        // 本机广播密文状态给所有已连接的手机端
        this.lastEncryptedState = data;
        for (const [ws, meta] of this.clients) {
          if (meta.role === "mobile" && ws.readyState === 1) ws.send(data);
        }
      } else {
        // 手机发送密文决策指令给本机 Daemon
        for (const [ws, meta] of this.clients) {
          if (meta.role === "host" && ws.readyState === 1) ws.send(data);
        }
      }
    });

    const cleanup = () => this.clients.delete(server);
    server.addEventListener("close", cleanup);
    server.addEventListener("error", cleanup);

    return new Response(null, { status: 101, webSocket: client });
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const m = url.pathname.match(/^\/room\/([A-Za-z0-9_-]{12,64})$/);
    if (!m) {
      return new Response(
        JSON.stringify({ service: "attention-os-relay", e2ee: true, status: "ready" }),
        { headers: { "Content-Type": "application/json" } }
      );
    }
    const id = env.ROOMS.idFromName(m[1]);
    return env.ROOMS.get(id).fetch(request);
  },
};
