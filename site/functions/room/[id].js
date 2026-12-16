// Pages Function: 将 wss://attention-os-73a.pages.dev/room/<id> 直接路由到 attention-os-relay 的 Durable Object
// 优势：同域访问，免除 workers.dev 在部分地区被 SNI 重置的问题，原生透传 WebSocket
export async function onRequest(context) {
  const id = String(context.params.id || "");
  if (!/^[A-Za-z0-9_-]{12,64}$/.test(id)) {
    return new Response(JSON.stringify({ error: "invalid room id" }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    });
  }
  const stub = context.env.ROOMS.get(context.env.ROOMS.idFromName(id));
  return stub.fetch(context.request);
}
