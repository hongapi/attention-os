// Pages Function: POST /api/waitlist 将预约邮箱真实持久化到 Cloudflare Durable Object
export async function onRequestPost(context) {
  const stub = context.env.ROOMS.get(context.env.ROOMS.idFromName("__aos_waitlist_v1__"));
  const body = await context.request.text();
  return stub.fetch("https://internal/__waitlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
}
