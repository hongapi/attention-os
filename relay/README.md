# Attention OS · E2EE 零知识中继

用于在离开家庭/办公室 Wi-Fi 后，仍能在咖啡馆/健身房通过手机接收决策卡并远程拍板。

## 隐私原则
- 所有决策卡与指令在离开本机前由对称密钥加密，中继服务器**只转发密文**；
- 服务器不持久化消息历史，只保留内存中最新一帧密文供手机重连恢复。

## 一键部署到自己的 Cloudflare 账号

```bash
cd relay
npx wrangler login
npx wrangler deploy
```

部署完成后将得到 `wss://<your-worker>.workers.dev/room/<room-id>?role=host|mobile`。
